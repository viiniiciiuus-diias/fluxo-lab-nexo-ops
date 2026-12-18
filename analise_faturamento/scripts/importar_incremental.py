"""Importação incremental de XMLs (TEMP BKP + data/) para o banco do dashboard.

Uso:
    venv\\Scripts\\python.exe -m scripts.importar_incremental             (grava)
    venv\\Scripts\\python.exe -m scripts.importar_incremental --simular   (DRY_RUN)

Como funciona (resumo didático):
1. As fontes são SOMENTE LEITURA: nada é movido, renomeado ou apagado nelas.
2. Cada arquivo visto fica em `documentos_importados` com nome, tamanho, data de
   modificação e hash SHA-256. Na próxima execução, arquivo com o mesmo nome,
   tamanho e data é pulado sem nem ser aberto (é isso que deixa rodar a cada
   5 minutos desde 17/11; antes 15). Arquivo novo ou alterado é lido; se o hash já foi processado
   (mesmo conteúdo com outro nome), é marcado como duplicado.
3. NF-e cuja chave já está no banco NÃO é regravada: só cStat/protocolo vazios
   são completados. Cancelamentos e inutilizações vão para tabelas próprias.
4. Cada execução vira uma linha em `execucoes_importacao` (início, fim,
   contagens, erros) e uma linha em logs/importacao.log.
5. Um arquivo-trava (data/importacao.lock) impede duas execuções ao mesmo tempo
   (agendador + botão do dashboard).
6. --simular: copia o banco para uma pasta temporária, roda tudo nela e mostra
   o resultado. O banco real e o Excel de output não são tocados.
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils.db import get_connection, migrar_schema, now_iso
from dashboard.utils import paths
from dashboard.utils.paths import DATA_DIR, DB_PATH, EXCEL_PATH, LOG_DIR, pasta_temp_bkp
from scripts.processar_xml import exportar_excel, parse_xml_bytes, processar_documento
from scripts.ler_cce import atualizar_cce
from scripts.ler_pedidos import atualizar_pedidos

# CNPJ(s) cujas NF-e entram no banco. TEMP BKP também recebe algumas notas da
# filial 0002 (FITORA); hoje o banco é só da matriz. Decisão de negócio
# pendente: enquanto isso, notas da filial são registradas como "ignorado".
CNPJS_IMPORTAR = {"11444777000161"}
# tpAmb 2 = homologação (nota de teste da SEFAZ, sem valor fiscal).
IMPORTAR_HOMOLOGACAO = False

LOCK_PATH = DATA_DIR / "importacao.lock"
LOCK_EXPIRA_SEGUNDOS = 30 * 60
# Arquivo modificado há menos tempo que isso pode estar sendo copiado: espera.
ESPERA_ARQUIVO_RECENTE = 15
# 24/11: arquivo com data NO FUTURO (caso 281230/281240: +16 min; o relógio DESTE PC estava ~23 min atrasado,
# sem sincronizar com servidor de hora) não está
# "sendo copiado": era pulado até o relógio daqui alcançar. Agora confere se o arquivo parou de mudar
# (tamanho e data iguais depois de ESPERA_ESTAVEL s) e importa, com aviso.
ESPERA_ESTAVEL = 2


def _estavel(caminho, tamanho, mtime_ns, espera=None):
    import time
    time.sleep(ESPERA_ESTAVEL if espera is None else espera)
    try:
        s = caminho.stat()
    except OSError:
        return False
    return (s.st_size, s.st_mtime_ns) == (tamanho, mtime_ns)
COMMIT_A_CADA = 200

RESULTADOS_QUE_CONTAM = {
    "nota_nova": "notas_novas",
    "nota_atualizada": "notas_novas",
    "evento_novo": "eventos_novos",
    "inutilizacao_nova": "inutilizacoes_novas",
}


class ImportacaoEmAndamento(Exception):
    pass


# =========================================================
# TRAVA (uma execução por vez)
# =========================================================

def adquirir_trava(caminho=LOCK_PATH):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    if caminho.exists() and time.time() - caminho.stat().st_mtime > LOCK_EXPIRA_SEGUNDOS:
        caminho.unlink(missing_ok=True)  # trava esquecida por uma execução que caiu
    try:
        fd = os.open(caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ImportacaoEmAndamento("Outra importação está em andamento; tente em alguns minutos.") from exc
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"pid": os.getpid(), "inicio": now_iso()}))
    return caminho


def liberar_trava(caminho=LOCK_PATH):
    Path(caminho).unlink(missing_ok=True)


# =========================================================
# FONTES
# =========================================================

# Fontes lidas também nas subpastas (o download em lote pode vir em pastas).
PREFIXO_FONTE_RECURSIVA = "CANCELADAS/INUTILIZADAS"


def fontes_padrao(hoje=None):
    """TEMP BKP + pasta de canceladas/inutilizadas do ano (e as do ano anterior
    em janeiro, por causa da virada) + data/."""
    hoje = hoje or datetime.now()
    anos = [hoje.year] + ([hoje.year - 1] if hoje.month == 1 else [])
    fontes = []
    for ano in anos:
        sufixo = "" if ano == hoje.year else f" {ano}"
        fontes.append((f"TEMP BKP{sufixo}", pasta_temp_bkp(ano)))
        fontes.append((f"{PREFIXO_FONTE_RECURSIVA}{sufixo}", paths.pasta_canceladas_inutilizadas(ano)))
    fontes.append(("data", DATA_DIR))
    return fontes


def garantir_pasta_canceladas(ano=None):
    """Cria a pasta de canceladas/inutilizadas do ano, se faltar (virada de ano).

    Só cria o último nível, e só se a pasta FATURAMENTO do ano já existir: nunca
    inventa a estrutura da rede. Devolve uma mensagem quando criou, senão None.
    """
    pasta = paths.pasta_canceladas_inutilizadas(ano)
    try:
        if pasta.is_dir() or not pasta.parent.is_dir():
            return None
        pasta.mkdir()
    except OSError as exc:
        return f"Não foi possível criar {pasta}: {exc.strerror or exc}"
    return f"Pasta criada para o ano: {pasta}"


def listar_xmls(pasta, recursivo=False):
    """[(nome, tamanho, modificado_ns, caminho)] — no Windows o scandir já traz
    tamanho e data sem abrir cada arquivo (rápido na rede). Com `recursivo`,
    entra nas subpastas e o nome vira o caminho relativo (subpasta + barra + arquivo)."""
    itens = []
    pendentes = [(Path(pasta), "")]
    while pendentes:
        atual, prefixo = pendentes.pop()
        with os.scandir(atual) as it:
            for entrada in it:
                if entrada.is_dir() and recursivo:
                    pendentes.append((Path(entrada.path), f"{prefixo}{entrada.name}\\"))
                    continue
                if not entrada.is_file() or not entrada.name.lower().endswith(".xml"):
                    continue
                st = entrada.stat()
                itens.append((prefixo + entrada.name, st.st_size, st.st_mtime_ns, Path(entrada.path)))
    itens.sort(key=lambda x: x[0])
    return itens


# =========================================================
# EXECUÇÃO
# =========================================================

def _registrar_documento(conn, fonte, nome, tamanho, mtime_ns, sha, r, execucao_id):
    conn.execute(
        """
        INSERT INTO documentos_importados (
            fonte, nome, tamanho, modificado_ns, sha256, tipo, chave, resultado,
            mensagem, execucao_id, processado_em
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(fonte, nome) DO UPDATE SET
            tamanho=excluded.tamanho, modificado_ns=excluded.modificado_ns,
            sha256=excluded.sha256, tipo=excluded.tipo, chave=excluded.chave,
            resultado=excluded.resultado, mensagem=excluded.mensagem,
            execucao_id=excluded.execucao_id, processado_em=excluded.processado_em
        """,
        (fonte, nome, tamanho, mtime_ns, sha, r.get("tipo"), r.get("chave"),
         r["resultado"], r.get("mensagem"), execucao_id, now_iso()),
    )


def _filtrar_nfe(parsed):
    """Regras de quais NF-e entram no banco. Retorna motivo para ignorar ou None."""
    if parsed["kind"] != "nfe":
        return None
    nota = parsed["nota"]
    if nota["tp_amb"] == "2" and not IMPORTAR_HOMOLOGACAO:
        return f"NF-e {nota['numero']} de homologação (teste, sem valor fiscal)"
    if CNPJS_IMPORTAR and nota["cnpj_emitente"] not in CNPJS_IMPORTAR:
        return f"NF-e {nota['numero']} de outro emitente (CNPJ {nota['cnpj_emitente']})"
    return None


def processar_fontes(conn, fontes, execucao_id, contagem, avisos, agora=None):
    agora = agora or time.time()
    conhecidos = {
        (r["fonte"], r["nome"]): (r["tamanho"], r["modificado_ns"])
        for r in conn.execute("SELECT fonte, nome, tamanho, modificado_ns FROM documentos_importados")
    }
    hashes = {r["sha256"] for r in conn.execute("SELECT DISTINCT sha256 FROM documentos_importados")}
    pendentes_commit = 0

    for fonte, pasta in fontes:
        try:
            arquivos = listar_xmls(pasta, recursivo=fonte.startswith(PREFIXO_FONTE_RECURSIVA))
        except OSError as exc:
            avisos.append(f"Fonte {fonte} inacessível ({pasta}): {exc.strerror or exc}")
            continue

        for nome, tamanho, mtime_ns, caminho in arquivos:
            contagem["arquivos_vistos"] += 1
            if conhecidos.get((fonte, nome)) == (tamanho, mtime_ns):
                continue
            idade = agora - mtime_ns / 1e9
            if idade < -ESPERA_ARQUIVO_RECENTE and _estavel(caminho, tamanho, mtime_ns):
                avisos.append(f"{fonte}/{nome}: data do arquivo {(-idade) / 60:.0f} min à frente do relógio deste "
                              "computador (relógio fora de hora); importado porque não está mais mudando")
            elif idade < ESPERA_ARQUIVO_RECENTE:
                avisos.append(f"{fonte}/{nome}: modificado agora há pouco, fica para a próxima execução")
                continue

            contagem["arquivos_novos"] += 1
            try:
                conteudo = caminho.read_bytes()
            except OSError as exc:
                contagem["erros"] += 1
                avisos.append(f"{fonte}/{nome}: não foi possível ler ({exc.strerror or exc})")
                continue
            sha = hashlib.sha256(conteudo).hexdigest()

            conn.execute("SAVEPOINT arquivo")
            try:
                if sha in hashes:
                    r = {"resultado": "duplicado", "tipo": None, "chave": None,
                         "mensagem": "Mesmo conteúdo já processado (outro nome ou outra fonte)"}
                else:
                    parsed = parse_xml_bytes(conteudo, nome)
                    motivo = _filtrar_nfe(parsed)
                    if motivo:
                        r = {"resultado": "ignorado", "tipo": "nfe",
                             "chave": parsed["nota"]["chave_nfe"], "mensagem": motivo}
                    else:
                        r = processar_documento(conn, parsed, sobrescrever_nota=False)
                _registrar_documento(conn, fonte, nome, tamanho, mtime_ns, sha, r, execucao_id)
                conn.execute("RELEASE SAVEPOINT arquivo")
            except Exception as exc:  # um XML ruim não derruba a execução
                conn.execute("ROLLBACK TO SAVEPOINT arquivo")
                conn.execute("RELEASE SAVEPOINT arquivo")
                r = {"resultado": "erro", "tipo": None, "chave": None, "mensagem": f"{type(exc).__name__}: {exc}"}
                _registrar_documento(conn, fonte, nome, tamanho, mtime_ns, sha, r, execucao_id)

            hashes.add(sha)
            conhecidos[(fonte, nome)] = (tamanho, mtime_ns)
            if r["resultado"] == "erro":
                contagem["erros"] += 1
            elif r["resultado"] in ("ignorado", "duplicado"):
                contagem["ignorados"] += 1
            campo = RESULTADOS_QUE_CONTAM.get(r["resultado"])
            if campo:
                contagem[campo] += 1

            pendentes_commit += 1
            if pendentes_commit >= COMMIT_A_CADA:
                conn.execute("COMMIT")
                conn.execute("BEGIN IMMEDIATE")
                pendentes_commit = 0


def _excel_pendente(conn, execucao_id):
    ultima = conn.execute(
        "SELECT excel FROM execucoes_importacao WHERE id < ? AND excel IS NOT NULL ORDER BY id DESC LIMIT 1",
        (execucao_id,),
    ).fetchone()
    return ultima is not None and str(ultima["excel"]).startswith("pendente")


def _subir_foto_qualidade():
    """Sobe scripts/foto_qualidade.py sem janela e sem esperar (16/12)."""
    import subprocess
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    executavel = str(pythonw if pythonw.exists() else sys.executable)
    subprocess.Popen([executavel, "-m", "scripts.foto_qualidade"], cwd=str(PROJECT_ROOT),
                     creationflags=0x00000008 | 0x00000200,   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def _escrever_log(linha):
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / "importacao.log", "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


def executar(acionado_por="manual", fontes=None, db_path=None, excel_path=None,
             exportar=True, lock_path=None, log=True, backup_antes_migrar=True,
             pasta_pedidos=None, criar_pastas=True, pasta_cce=None, fitora=True,
             copia_excel=True):
    """Roda uma importação. Retorna um dicionário com o resumo da execução.

    `pasta_pedidos`: pasta dos PDFs de pedido. Sem `fontes` (uso normal), vale a
    pasta PEDIDOS da rede; com `fontes` explícitas (testes), só se for passada.
    `criar_pastas`: no uso normal, cria a pasta de canceladas/inutilizadas do
    ano novo (a simulação passa False: não mexe em nada).
    """
    db_path = Path(db_path or DB_PATH)
    lock_path = Path(lock_path or LOCK_PATH)
    padrao = fontes is None
    if pasta_pedidos is None and padrao:
        pasta_pedidos = paths.pasta_pedidos()
    if pasta_cce is None and padrao:
        pasta_cce = paths.pasta_cce()
    fontes = fontes if fontes is not None else fontes_padrao()
    adquirir_trava(lock_path)
    resumo = {"situacao": "falhou", "avisos": []}
    try:
        if padrao and criar_pastas:
            criada = garantir_pasta_canceladas()
            if criada:
                resumo["avisos"].append(criada)
        backup = migrar_schema(db_path, fazer_backup=backup_antes_migrar)
        if backup:
            resumo["avisos"].append(f"Banco migrado; backup em {backup}")

        conn = get_connection(db_path)
        conn.isolation_level = None
        try:
            inicio = now_iso()
            cur = conn.execute(
                "INSERT INTO execucoes_importacao (inicio, origem, acionado_por) VALUES (?, ?, ?)",
                (inicio, "; ".join(f"{n}={p}" for n, p in fontes), acionado_por),
            )
            execucao_id = cur.lastrowid
            contagem = {k: 0 for k in ("arquivos_vistos", "arquivos_novos", "notas_novas",
                                       "eventos_novos", "inutilizacoes_novas", "ignorados", "erros",
                                       "pedidos_novos", "cce_novas")}
            avisos = resumo["avisos"]

            # 16/12: IMMEDIATE = pega a vez de gravar já no início. Com BEGIN simples a importação lia (trava de leitura) e,
            # quando ia gravar, o robô já estava esperando para gravar: o SQLite desfaz o impasse derrubando um dos dois na hora
            # ("database is locked" em 4 s, sem usar os 30 s de espera). Com o lote de pedidos antigos o robô grava a cada ~10 s
            # e TODA importação falhava. Agora quem espera é o robô (até 30 s).
            conn.execute("BEGIN IMMEDIATE")
            try:
                processar_fontes(conn, fontes, execucao_id, contagem, avisos)
                if pasta_pedidos:
                    novos, erros_pedidos, avisos_pedidos = atualizar_pedidos(conn, pasta_pedidos)
                    contagem["pedidos_novos"] += novos
                    contagem["erros"] += erros_pedidos
                    avisos.extend(avisos_pedidos)
                if pasta_cce:
                    novas, erros_cce, avisos_cce = atualizar_cce(conn, pasta_cce)
                    contagem["cce_novas"] += novas
                    contagem["erros"] += erros_cce
                    avisos.extend(avisos_cce)
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

            mudou = contagem["notas_novas"] + contagem["eventos_novos"] + contagem["inutilizacoes_novas"]
            excel = None
            if exportar:
                destino = Path(excel_path or EXCEL_PATH)
                if mudou or _excel_pendente(conn, execucao_id) or not destino.exists():
                    excel = exportar_excel(db_path=db_path, caminho=destino)
                else:
                    excel = "sem mudanças"
                if excel.startswith("pendente"):
                    avisos.append("Excel de output aberto: será gerado na próxima atualização.")

            # Painel Fitora (10/11): lê as DANFEs novas da filial (banco próprio,
            # data/fitora.db). Uma falha aqui vira aviso, não derruba a importação.
            if padrao and fitora:
                try:
                    from scripts.ler_danfe_fitora import varrer as varrer_fitora

                    lido = varrer_fitora(log=lambda *_: None)
                    resumo["fitora_novas"] = lido["novas"]
                    if lido["erros"]:
                        avisos.append(f"Fitora: {lido['erros']} DANFE(s) com erro de leitura.")
                except Exception as exc:
                    avisos.append(f"Fitora: leitura das DANFEs falhou ({type(exc).__name__}: {exc}).")

            # 25/11 (usuário): cópia diária em Excel da separação e dos romaneios na rede ("caso perca o sistema").
            # Uma vez por dia, a partir de HORA_COPIA; nunca sobrescreve. Falha vira aviso.
            if padrao and copia_excel:
                try:
                    from dashboard.utils.exportar_logistica import copia_diaria

                    gravada = copia_diaria(conn)
                    if gravada:
                        resumo["copia_excel"] = str(gravada)
                except Exception as exc:
                    avisos.append(f"Cópia diária em Excel (separação e romaneios) falhou ({type(exc).__name__}: {exc}).")
                # 14/12 (usuário): cópia diária também dos PEDIDOS e das NOTAS FISCAIS, e limpeza das cópias antigas
                # (fica o último de cada mês e os últimos 7 dias; só apaga o que o arquivo que fica já tem).
                try:
                    from dashboard.utils import exportar_registros

                    novos = exportar_registros.copia_diaria(conn)
                    if novos:
                        resumo["copia_excel_registros"] = [str(x) for x in novos]
                        limpeza = exportar_registros.limpar_copias()
                        if limpeza["apagados"] or limpeza["mantidos"]:
                            resumo["limpeza_excel"] = {"apagados": len(limpeza["apagados"]),
                                                       "mantidos": len(limpeza["mantidos"])}
                except Exception as exc:
                    avisos.append(f"Cópia diária em Excel (pedidos e notas) falhou ({type(exc).__name__}: {exc}).")

            situacao = "com erros" if contagem["erros"] else "ok"
            fontes_fora = [a for a in avisos if a.startswith("Fonte ")]
            if fontes_fora and situacao == "ok":
                situacao = "fonte inacessível"
            conn.execute(
                f"""
                UPDATE execucoes_importacao SET fim = ?, situacao = ?, excel = ?, mensagem = ?,
                    {", ".join(f"{k} = ?" for k in contagem)}
                WHERE id = ?
                """,
                (now_iso(), situacao, excel, "\n".join(avisos)[:4000], *contagem.values(), execucao_id),
            )
            resumo.update(contagem)
            resumo.update({"execucao_id": execucao_id, "inicio": inicio, "fim": now_iso(),
                           "situacao": situacao, "excel": excel})
        finally:
            conn.close()
    except ImportacaoEmAndamento:
        raise
    except Exception as exc:
        resumo["avisos"].append(f"Falha: {type(exc).__name__}: {exc}")
        resumo["situacao"] = "falhou"
        _registrar_falha(db_path, acionado_por, resumo["avisos"])
    finally:
        liberar_trava(lock_path)
        if log:
            _escrever_log(json.dumps({"em": now_iso(), "acionado_por": acionado_por, "db": str(db_path),
                                      **{k: v for k, v in resumo.items() if k != "avisos"},
                                      "avisos": len(resumo["avisos"])}, ensure_ascii=False))
    return resumo


def _registrar_falha(db_path, acionado_por, avisos):
    """Se a execução caiu antes de registrar o fim, deixa a falha anotada."""
    try:
        with get_connection(db_path) as conn:
            aberta = conn.execute(
                "SELECT id FROM execucoes_importacao WHERE fim IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if aberta:
                conn.execute(
                    "UPDATE execucoes_importacao SET fim = ?, situacao = 'falhou', mensagem = ? WHERE id = ?",
                    (now_iso(), "\n".join(avisos)[:4000], aberta["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO execucoes_importacao (inicio, fim, acionado_por, situacao, mensagem) VALUES (?, ?, ?, 'falhou', ?)",
                    (now_iso(), now_iso(), acionado_por, "\n".join(avisos)[:4000]),
                )
    except Exception:
        pass


def simular(acionado_por="simulação", fontes=None, manter_copia=False):
    """DRY_RUN: roda numa cópia temporária do banco; o banco real não muda."""
    pasta = Path(tempfile.mkdtemp(prefix="simulacao_importacao_"))
    copia = pasta / "faturamento_simulacao.db"
    src = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(copia)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    resumo = executar(acionado_por=acionado_por, fontes=fontes, db_path=copia,
                      excel_path=pasta / "faturamento_completo_simulacao.xlsx",
                      exportar=False, lock_path=pasta / "importacao.lock", log=False,
                      backup_antes_migrar=False, criar_pastas=False)
    resumo["copia_simulacao"] = str(copia)
    if not manter_copia:
        shutil.rmtree(pasta, ignore_errors=True)
    return resumo


def main(argv=None):
    parser = argparse.ArgumentParser(description="Importação incremental de XMLs de NF-e.")
    parser.add_argument("--simular", action="store_true", help="DRY_RUN: roda numa cópia do banco")
    parser.add_argument("--manter-copia", action="store_true", help="com --simular, não apaga a cópia")
    parser.add_argument("--origem", default="manual", help="quem acionou (manual, agendador, dashboard)")
    parser.add_argument("--sem-excel", action="store_true", help="não regera o Excel de output")
    args = parser.parse_args(argv)

    try:
        if args.simular:
            resumo = simular(manter_copia=args.manter_copia)
        else:
            resumo = executar(acionado_por=args.origem, exportar=not args.sem_excel)
    except ImportacaoEmAndamento as exc:
        print(exc)
        return 0

    # 07/12 (usuário): arquivo do banco de títulos liquidados -> TÍTULOS LIQUIDADOS, no mesmo ciclo de 5 min. Falha
    # aqui não muda o resultado da importação (tem log e registro próprios: logs/liquidados_banco.log, financeiro.db).
    # Desligada pelo usuário em 07/12 (liquidados_banco.AUTOMATICO_LIGADO = False): não lê nem grava nada.
    if args.origem == "agendador" and not args.simular:
        try:
            from dashboard.utils.liquidados_banco import AUTOMATICO_LIGADO
            if AUTOMATICO_LIGADO:
                from scripts.liquidados_banco import executar as liquidados_do_banco
                liquidados_do_banco()
        except Exception as exc:  # noqa: BLE001
            _escrever_log(json.dumps({"em": now_iso(), "liquidados_banco": f"{type(exc).__name__}: {exc}"},
                                     ensure_ascii=False))

    # 14/12 (usuário: tela inicial "centro de comando"): retrato para o portal (data/painel_inicio.json), com as contas
    # das páginas. Falha vai para o log e não muda o resultado da importação.
    if args.origem == "agendador" and not args.simular:
        try:
            from dashboard.utils.painel_inicio import gravar as gravar_painel
            gravar_painel()
        except Exception as exc:  # noqa: BLE001
            _escrever_log(json.dumps({"em": now_iso(), "painel_inicio": f"{type(exc).__name__}: {exc}"},
                                     ensure_ascii=False))

    # 08/12 (usuário: "Feriados + registro"): previsão de faturamento do dia gravada em data/previsoes.db, uma vez por
    # dia útil (conferência barata antes; só lê o banco de notas quando ainda não gravou). Falha vai para o log.
    if args.origem == "agendador" and not args.simular:
        try:
            from dashboard.utils.previsoes_db import registrar_do_dia
            gravadas = registrar_do_dia()
            if gravadas:
                _escrever_log(json.dumps({"em": now_iso(), "previsao_do_dia": gravadas}, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            _escrever_log(json.dumps({"em": now_iso(), "previsao_do_dia": f"{type(exc).__name__}: {exc}"},
                                     ensure_ascii=False))

    # 15/12 (usuário: qualidade de clientes, 1ª versão): foto do dia em data/qualidade_clientes.db, uma vez por dia útil
    # a partir das 10h (o financeiro atualiza as planilhas de manhã). Só lê planilhas e banco; falha vai para o log.
    # 16/12 (usuário: "Sim, separar"): o cálculo (~1 min) roda em segundo plano (scripts/foto_qualidade.py); aqui só a
    # conferência rápida, para a importação de 5 em 5 min não esperar.
    if args.origem == "agendador" and not args.simular:
        try:
            from dashboard.utils.qualidade_db import precisa_foto
            if precisa_foto():
                _subir_foto_qualidade()
        except Exception as exc:  # noqa: BLE001
            _escrever_log(json.dumps({"em": now_iso(), "qualidade_clientes": f"{type(exc).__name__}: {exc}"},
                                     ensure_ascii=False))

    print("SIMULAÇÃO (banco real não alterado)" if args.simular else "IMPORTAÇÃO")
    for chave in ("situacao", "arquivos_vistos", "arquivos_novos", "notas_novas", "eventos_novos",
                  "inutilizacoes_novas", "pedidos_novos", "cce_novas", "ignorados", "erros", "excel",
                  "copia_simulacao"):
        if chave in resumo:
            print(f"  {chave}: {resumo[chave]}")
    for aviso in resumo["avisos"][:30]:
        print(f"  aviso: {aviso}")
    if len(resumo["avisos"]) > 30:
        print(f"  ... mais {len(resumo['avisos']) - 30} avisos")
    return 1 if resumo["situacao"] == "falhou" else 0


if __name__ == "__main__":
    sys.exit(main())
