"""Registro e acompanhamento dos arquivos CNAB (14/12, pedido do usuário: área própria na página Financeiro).

Por que existe: até 14/12 cada tela relia a pasta e só "via" os arquivos com nome de 4 a 8 dígitos; a remessa salva
como `012a014.txt` sumia sem aviso. Agora:
- o arquivo é reconhecido pelo CONTEÚDO (`cnab.identificar`) e registrado em `financeiro.db` pela impressão digital
  do conteúdo (SHA-256): o mesmo arquivo com dois nomes é um registro só (o 2º nome vai em `outros_nomes`), e um
  arquivo com o mesmo nome e conteúdo diferente é outro registro;
- cada título é conciliado com as parcelas do XML (`cnab.conciliar_titulos`) e gravado em `cnab_registros` pela
  chave (arquivo, linha): processar de novo ATUALIZA a situação, nunca duplica;
- cada processamento manual vira uma linha em `cnab_processamentos` (as tentativas antigas ficam). O automático
  (abrir a página) só grava uma linha quando o resultado muda, para o histórico não encher de repetições.

Status do arquivo: "conciliado" (todos os títulos ok), "pendente" (sem erro, mas com título a confirmar),
"com erros", "não lido" (não é remessa CNAB 400 legível: retorno, outro layout, outro arquivo), "fora da pasta"
(o arquivo saiu da pasta depois de registrado; o registro fica).

Nada aqui cancela, baixa ou emite boleto: é só leitura dos arquivos e registro no banco do painel.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from . import cnab
from . import financeiro_db as fdb

STATUS_OK, STATUS_PENDENTE, STATUS_ERRO = "conciliado", "pendente", "com erros"
STATUS_NAO_LIDO, STATUS_FORA = "não lido", "fora da pasta"
ICONES = {STATUS_OK: "✅", STATUS_PENDENTE: "🟡", STATUS_ERRO: "🔴", STATUS_NAO_LIDO: "⚫", STATUS_FORA: "📦"}
REPROCESSAR_AUTOMATICO_H = 1      # abrir a página reconfere sozinho os arquivos recentes a cada 1 h
DIAS_RECENTES = 45                # ... só os gerados nos últimos 45 dias (os antigos: botão Reprocessar)


def _status(resumo):
    if resumo["erros"]:
        return STATUS_ERRO
    if resumo["pendentes"]:
        return STATUS_PENDENTE
    return STATUS_OK


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") and v is not None else (v or None)


def _registrar_arquivo(cf, info, nome, recebido_em, tamanho, agora):
    """id do arquivo em cnab_arquivos (cria na 1ª vez; mesmo conteúdo com outro nome = mesmo id + outros_nomes)."""
    r = cf.execute("SELECT id, nome_original, outros_nomes FROM cnab_arquivos WHERE sha256 = ?",
                   (info["sha256"],)).fetchone()
    if r:
        nomes = [n for n in (r["outros_nomes"] or "").split("|") if n]
        if nome != r["nome_original"] and nome not in nomes:
            nomes.append(nome)
            cf.execute("UPDATE cnab_arquivos SET outros_nomes = ? WHERE id = ?", ("|".join(nomes), r["id"]))
        cf.execute("UPDATE cnab_arquivos SET visto_na_pasta_em = ? WHERE id = ?", (agora, r["id"]))
        return r["id"], False
    cur = cf.execute(
        """INSERT INTO cnab_arquivos (sha256, nome_original, nome_identificado, layout, tipo, banco, agencia, conta,
               carteiras, gerado_em, recebido_em, tamanho, status, visto_na_pasta_em)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'aguardando', ?)""",
        (info["sha256"], nome, info.get("nome_identificado", ""), info.get("layout", ""), info.get("tipo", ""),
         info.get("banco", ""), info.get("agencia", ""), info.get("conta", ""), ",".join(info.get("carteiras") or []),
         _iso(info.get("gerado_em")), _iso(recebido_em), tamanho, agora))
    return cur.lastrowid, True


def processar(cf, conn_fat, pasta, origem="automático", por="", reprocessar=None, agora=None):
    """Lê a pasta, registra os arquivos novos e (re)concilia. `reprocessar`: None = só os novos e os recentes que
    não foram conferidos na última hora; "todos" = todos; conjunto de ids = só esses (manual).
    Devolve {'novos', 'processados', 'falhas', 'nao_lidos', 'lacunas', 'pasta_ok'}."""
    agora_dt = agora or datetime.now()
    agora_txt = agora_dt.isoformat(timespec="seconds")
    por = (por.get("login") or "") if isinstance(por, dict) else str(por or "")   # usuario() do portal é um dict
    varredura = cnab.varrer_pasta(pasta)
    if varredura is None:
        return {"pasta_ok": False, "novos": 0, "processados": 0, "falhas": 0, "nao_lidos": 0, "lacunas": []}
    remessas, outros = varredura
    _, repetidos = cnab.duplicidades(remessas)
    vistos = set()
    novos = processados = falhas = 0
    tratativas = fdb.ultima_tratativa_por_boleto(cf)
    nfs = {t["nf"] for r in remessas for t in r["titulos"] if t["nf"]}
    try:
        notas, recusadas = cnab.dados_para_conciliar(conn_fat, nfs)
    except Exception as erro:                      # banco do faturamento indisponível: registra e não concilia
        notas, recusadas, erro_banco = None, set(), str(erro)
    else:
        erro_banco = ""
    limite = agora_dt - timedelta(hours=REPROCESSAR_AUTOMATICO_H)
    recentes = (agora_dt - timedelta(days=DIAS_RECENTES)).date()
    for r in remessas:
        arq_id, novo = _registrar_arquivo(cf, r, r["arquivo"], r["recebido_em"], r["tamanho"], agora_txt)
        vistos.add(arq_id)
        novos += novo
        cf.commit()
        linha = cf.execute("SELECT ultimo_processamento, registros, conciliados, pendentes, erros, motivos, status "
                           "FROM cnab_arquivos WHERE id = ?", (arq_id,)).fetchone()
        manual = reprocessar == "todos" or (isinstance(reprocessar, (set, list, tuple)) and arq_id in reprocessar)
        ultimo = linha["ultimo_processamento"]
        automatico = reprocessar is None and (novo or ultimo is None or (
            (r["gerado_em"] is None or r["gerado_em"] >= recentes) and datetime.fromisoformat(ultimo) < limite))
        if not (manual or automatico):
            continue
        inicio = time.perf_counter()
        try:
            if notas is None:
                raise RuntimeError(f"banco do faturamento indisponível: {erro_banco}")
            linhas = cnab.conciliar_titulos(r, notas, recusadas, repetidos, tratativas)
            for nl, msg in r["linhas_invalidas"]:
                if not any(l["linha"] == nl for l in linhas):
                    linhas.append({"linha": nl, "nf": None, "documento": "", "nosso_numero": "", "carteira": "",
                                   "vencimento": None, "valor": None, "emissao": None, "ocorrencia": "",
                                   "situacao": cnab.ERRO, "motivo": msg})
            resumo = cnab.resumo_conciliacao(linhas)
            status = _status(resumo)
            mensagem = "" if r.get("tem_trailer", True) else "arquivo sem o registro final (tipo 9): pode estar cortado"
            if mensagem and status == STATUS_OK:
                status = STATUS_PENDENTE
            ms = int((time.perf_counter() - inicio) * 1000) + int(r.get("ms_leitura") or 0)
            for l in linhas:
                cf.execute(
                    """INSERT INTO cnab_registros (arquivo_id, linha, nosso_numero, documento, nf, vencimento, valor,
                           emissao, ocorrencia, carteira, situacao, motivo, atualizado_em)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (arquivo_id, linha) DO UPDATE SET situacao = excluded.situacao,
                           motivo = excluded.motivo, nf = excluded.nf, atualizado_em = excluded.atualizado_em""",
                    (arq_id, l["linha"], l["nosso_numero"], l["documento"], l["nf"], _iso(l["vencimento"]), l["valor"],
                     _iso(l["emissao"]), l["ocorrencia"], l["carteira"], l["situacao"], l["motivo"], agora_txt))
            motivos = json.dumps(resumo["motivos"], ensure_ascii=False, sort_keys=True)
            mudou = (linha["registros"], linha["conciliados"], linha["pendentes"], linha["erros"], linha["motivos"],
                     linha["status"]) != (resumo["registros"], resumo["conciliados"], resumo["pendentes"],
                                          resumo["erros"], motivos, status)
            cf.execute(
                """UPDATE cnab_arquivos SET registros = ?, conciliados = ?, pendentes = ?, erros = ?, motivos = ?,
                       status = ?, mensagem = ?, tempo_ms = ?, ultimo_processamento = ?,
                       primeiro_processamento = COALESCE(primeiro_processamento, ?),
                       processamentos = processamentos + ? WHERE id = ?""",
                (resumo["registros"], resumo["conciliados"], resumo["pendentes"], resumo["erros"], motivos, status,
                 mensagem, ms, agora_txt, agora_txt, 1 if (manual or mudou) else 0, arq_id))
            if manual or mudou:
                cf.execute(
                    """INSERT INTO cnab_processamentos (arquivo_id, iniciado_em, tempo_ms, resultado, mensagem, registros,
                           conciliados, pendentes, erros, motivos, origem, por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (arq_id, agora_txt, ms, status, mensagem, resumo["registros"], resumo["conciliados"],
                     resumo["pendentes"], resumo["erros"], motivos, "manual" if manual else origem, por or ""))
            cf.commit()
            processados += 1
        except Exception as erro:
            cf.rollback()
            ms = int((time.perf_counter() - inicio) * 1000)
            cf.execute("UPDATE cnab_arquivos SET status = ?, mensagem = ?, ultimo_processamento = ?, tempo_ms = ?, "
                       "processamentos = processamentos + 1 WHERE id = ?",
                       (STATUS_ERRO, f"falhou: {erro}", agora_txt, ms, arq_id))
            cf.execute("INSERT INTO cnab_processamentos (arquivo_id, iniciado_em, tempo_ms, resultado, mensagem, origem, por) "
                       "VALUES (?, ?, ?, 'falhou', ?, ?, ?)", (arq_id, agora_txt, ms, str(erro), origem, por or ""))
            cf.commit()
            falhas += 1
    for o in outros:                               # não lidos: registrados (pelo conteúdo, se deu para ler)
        if not o["sha256"]:
            continue
        info = {"sha256": o["sha256"], "tipo": o["tipo"], "nome_identificado": (
            f"{o['tipo'].capitalize()} {o['banco_nome']}".strip() if o["tipo"] else "arquivo não reconhecido")}
        arq_id, novo = _registrar_arquivo(cf, info, o["arquivo"], o["recebido_em"], o["tamanho"], agora_txt)
        vistos.add(arq_id)
        novos += novo
        if novo:
            cf.execute("UPDATE cnab_arquivos SET status = ?, mensagem = ?, ultimo_processamento = ?, "
                       "primeiro_processamento = ?, processamentos = 1 WHERE id = ?",
                       (STATUS_NAO_LIDO, o["motivo"], agora_txt, agora_txt, arq_id))
            cf.execute("INSERT INTO cnab_processamentos (arquivo_id, iniciado_em, tempo_ms, resultado, mensagem, origem, por) "
                       "VALUES (?, ?, 0, ?, ?, ?, ?)", (arq_id, agora_txt, STATUS_NAO_LIDO, o["motivo"], origem, por or ""))
    cf.commit()
    return {"pasta_ok": True, "novos": novos, "processados": processados, "falhas": falhas,
            "nao_lidos": len(outros), "lacunas": cnab.lacunas(remessas, desde=recentes), "vistos": vistos}


# ---------------------------------------------------------------- leitura para a tela

def arquivos(cf, vistos=None):
    """DataFrame dos arquivos registrados (mais novo primeiro), com o status de exibição."""
    df = pd.read_sql_query("SELECT * FROM cnab_arquivos ORDER BY COALESCE(gerado_em, '') DESC, recebido_em DESC", cf)
    if df.empty:
        return df
    if vistos is not None:
        df.loc[~df["id"].isin(vistos), "status"] = STATUS_FORA
    df["icone"] = df["status"].map(ICONES).fillna("⏳")
    for c in ("gerado_em",):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in ("recebido_em", "primeiro_processamento", "ultimo_processamento"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df["motivos_txt"] = df["motivos"].map(
        lambda m: "; ".join(f"{k} ({v})" for k, v in sorted(json.loads(m or "{}").items(), key=lambda x: -x[1])))
    return df


def registros(cf, arquivo_id):
    df = pd.read_sql_query("SELECT * FROM cnab_registros WHERE arquivo_id = ? ORDER BY linha", cf,
                           params=(int(arquivo_id),))
    for c in ("vencimento", "emissao"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def processamentos(cf, arquivo_id=None):
    sql = ("SELECT p.*, a.nome_original FROM cnab_processamentos p JOIN cnab_arquivos a ON a.id = p.arquivo_id")
    params = ()
    if arquivo_id is not None:
        sql += " WHERE p.arquivo_id = ?"
        params = (int(arquivo_id),)
    df = pd.read_sql_query(sql + " ORDER BY p.id DESC", cf, params=params)
    df["iniciado_em"] = pd.to_datetime(df["iniciado_em"], errors="coerce")
    return df


def titulos_da_nf(cf, nfs):
    """Títulos registrados nos arquivos CNAB para estas NFs (com o arquivo): para a ficha da recusa."""
    nfs = [int(n) for n in nfs if n]
    if not nfs:
        return pd.DataFrame(columns=["nf", "nosso_numero", "vencimento", "valor", "situacao", "motivo", "arquivo",
                                     "gerado_em"])
    df = pd.read_sql_query(
        f"""SELECT r.nf, r.nosso_numero, r.vencimento, r.valor, r.situacao, r.motivo, a.nome_original AS arquivo,
                   a.gerado_em, a.conta FROM cnab_registros r JOIN cnab_arquivos a ON a.id = r.arquivo_id
            WHERE r.nf IN ({','.join('?' * len(nfs))}) ORDER BY r.nf, r.vencimento""", cf, params=nfs)
    return df.drop_duplicates(subset=["nosso_numero", "nf", "vencimento", "valor"])


def indicadores(df, cf):
    """Números do topo: arquivos ok / com falha / aguardando / não lidos, títulos não conciliados, tempo médio."""
    if df is None or df.empty:
        return {"ok": 0, "erro": 0, "pendente": 0, "nao_lido": 0, "fora": 0, "aguardando": 0, "nao_conciliados": 0,
                "tempo_medio_ms": None, "reprocessamentos": 0}
    reproc = cf.execute("SELECT COUNT(*) FROM cnab_processamentos WHERE origem = 'manual'").fetchone()[0]
    lidos = df[df["status"].isin([STATUS_OK, STATUS_PENDENTE, STATUS_ERRO])]
    return {"ok": int((df["status"] == STATUS_OK).sum()), "erro": int((df["status"] == STATUS_ERRO).sum()),
            "pendente": int((df["status"] == STATUS_PENDENTE).sum()),
            "nao_lido": int((df["status"] == STATUS_NAO_LIDO).sum()),
            "fora": int((df["status"] == STATUS_FORA).sum()),
            "aguardando": int((df["status"] == "aguardando").sum()),
            "nao_conciliados": int((lidos["pendentes"] + lidos["erros"]).sum()),
            "tempo_medio_ms": float(lidos["tempo_ms"].dropna().mean()) if lidos["tempo_ms"].notna().any() else None,
            "reprocessamentos": int(reproc)}
