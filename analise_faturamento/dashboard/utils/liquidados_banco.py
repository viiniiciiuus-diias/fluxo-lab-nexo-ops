"""Arquivo do banco de títulos baixados/liquidados -> planilha TÍTULOS LIQUIDADOS <ano>.xlsx (pedido do usuário, 07/12).

Como era: o financeiro baixa do Banco o "TitulosBaixadosLiquidados" (.xls), copia as linhas para a TÍTULOS LIQUIDADOS à
mão e depois apaga o arquivo do banco. Usuário (07/12): "assim que cai na rede atualizar o arquivo e após atualizar
excluir o do banco [...] apenas essa de liquidado".

O que o sistema faz (a cada 5 min, junto com a importação dos XMLs, e pelo botão na página Financeiro):
1. procura o arquivo do banco na pasta CONTAS A RECEBER do ano (e na subpasta PASTA_ENTRADA). O .xls do banco é, por
   dentro, uma página HTML com uma tabela (Pagador, Vencimento, Data de Baixa/Liquidação, Valor, Carteira, Nosso
   número, Seu número, Situação, Tipo de Cobrança): é reconhecido pelo CONTEÚDO, o nome não importa;
2. converte cada linha para as colunas da planilha, do mesmo jeito que o financeiro lançava (conferido em 07/12 nas 70
   linhas de dezembro, 70 de 70 iguais): CLIENTE = Pagador; NFE = Seu número sem os zeros da frente (número; "279102E"
   da Exemplar fica texto); SITUAÇÃO L / LC / B; STATUS = PAGO para L e LC; para B (baixado) o STATUS fica VAZIO: na
   planilha a baixa tem muitos motivos (protestado, devolução, acordo, pago via PIX...) e o banco não diz qual, então
   quem sabe preenche; CONTA = CONTA 072 (carteiras 109 e 157, as duas da NEXO OPS no arquivo);
3. só acrescenta as linhas que AINDA NÃO estão na planilha. Chave: NF + vencimento + baixa + valor, contando
   repetições (a Bazar Estrela tem duas parcelas iguais da mesma NF). O arquivo do banco é acumulado do mês: baixar de
   novo no dia seguinte não duplica nada, e o que o financeiro já lançou à mão também não;
4. grava com as mesmas travas do "Marcar como pago" (planilha_financeiro): planilha aberta (~$) = espera e tenta de
   novo no próximo ciclo; backup antes; salva num temporário; relê e compara célula por célula com o backup (só as
   linhas novas podem mudar); só então troca o arquivo;
5. depois de gravar (ou se não havia nada novo), o arquivo do banco NÃO é apagado: vai para PASTA_ENTRADA\\PROCESSADOS
   com a data e a hora no nome (regra do projeto: nada é apagado). Some da pasta, como o financeiro fazia;
6. cada arquivo lido vira uma linha em financeiro.db (tabela liquidados_banco, com sha256: o mesmo arquivo não é
   processado duas vezes) e no log logs/liquidados_banco.log.

Carteira ou situação desconhecida (ex.: arquivo da filial, conta 998): o arquivo inteiro NÃO é gravado e fica na
pasta, com o motivo no painel. Não presumimos a conta.
"""

import hashlib
import os
import re
import shutil
import time
from collections import Counter
from copy import copy
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

from .financeiro import cabecalho
from .planilha_financeiro import NaoGravou, arquivo_trava, conferir

# 07/12 (usuário, depois de promovido): "não vamos editar nenhum arquivo automaticamente, vamos deixar elas editarem e
# excluir, só deixa essa automação inativa para quando elas se alinharem". DESLIGADA: não grava a planilha nem move o
# arquivo (nem pelo ciclo de 5 min, nem pelo botão). A simulação (--simular) continua lendo, sem gravar. Para religar,
# com o OK do usuário: True aqui (e promover).
AUTOMATICO_LIGADO = False

PLANILHA = "T*TULOS LIQUIDADOS*.xlsx"
PASTA_ENTRADA = "LIQUIDADOS DO BANCO"          # subpasta de CONTAS A RECEBER (também lê a própria CONTAS A RECEBER)
PASTA_PROCESSADOS = "PROCESSADOS"
EXTENSOES = {".xls", ".htm", ".html"}
# Carteira do arquivo do banco -> CONTA da planilha (07/12: 109 e 157 viraram "CONTA 072" nas 70 linhas de dezembro).
CONTA_POR_CARTEIRA = {"109": "CONTA 072", "157": "CONTA 072"}
SITUACOES = {"LIQUIDADO": "L", "LC": "LC", "BAIXADO": "B"}
STATUS_POR_SITUACAO = {"L": "PAGO", "LC": "PAGO", "B": None}
COLUNAS_BANCO = ["PAGADOR", "VENCIMENTO", "DATA DE BAIXA/LIQUIDACAO", "VALOR(R$)", "CARTEIRA", "NOSSO NUMERO",
                 "SEU NUMERO", "SITUACAO", "TIPO DE COBRANCA"]
COLUNAS_PLANILHA = ["CLIENTE", "VENC", "BAIXA", "VALOR", "NFE", "SITUACAO", "TIPO DE COBRANCA", "STATUS", "CONTA"]
ESPERA_ESTAVEL = 2      # s: o arquivo precisa parar de mudar (pode estar sendo copiado)


class ArquivoInvalido(Exception):
    """O arquivo é do banco, mas tem algo que o sistema não sabe converter (nada é gravado)."""


# ---------------------------------------------------------------- leitura do arquivo do banco
class _Tabela(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.linhas, self._linha, self._celula = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._linha = []
        elif tag in ("td", "th"):
            self._celula = ""

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._linha is not None and self._celula is not None:
            self._linha.append(re.sub(r"\s+", " ", self._celula.replace("\xa0", " ")).strip())
            self._celula = None
        elif tag == "tr" and self._linha is not None:
            self.linhas.append(self._linha)
            self._linha = None

    def handle_data(self, data):
        if self._celula is not None:
            self._celula += data


def _texto(bruto):
    for cod in ("utf-8", "cp1252"):
        try:
            return bruto.decode(cod)
        except UnicodeDecodeError:
            continue
    return bruto.decode("latin-1")


def _linhas_html(caminho):
    bruto = Path(caminho).read_bytes()
    inicio = bruto[:400].lstrip().lower()
    if not (inicio.startswith(b"<!doctype html") or inicio.startswith(b"<html")):
        return None
    p = _Tabela()
    p.feed(_texto(bruto))
    return p.linhas


def e_arquivo_do_banco(caminho):
    """É o relatório de títulos baixados/liquidados do banco? (pelo conteúdo)"""
    try:
        linhas = _linhas_html(caminho)
    except OSError:
        return False
    return bool(linhas) and any([cabecalho(c) for c in l] == COLUNAS_BANCO for l in linhas)


def _data(texto):
    return datetime.strptime(texto.strip(), "%d/%m/%Y").date()


def _valor(texto):
    return round(float(texto.strip().replace(".", "").replace(",", ".")), 2)


def nf_planilha(seu_numero):
    """'0002811260' -> 2811260; '000280602' -> 280602; '279102E' -> '279102E' (Exemplar, texto)."""
    s = str(seu_numero).strip().replace(" ", "")
    return int(s) if s.isdigit() else s.upper()


def ler_arquivo_banco(caminho):
    """Linhas do arquivo do banco já no formato da planilha (dicts com as COLUNAS_PLANILHA). ArquivoInvalido se tem
    carteira/situação desconhecida ou linha que não dá para ler."""
    linhas = _linhas_html(caminho)
    if not linhas:
        raise ArquivoInvalido("o arquivo não é uma tabela do banco (HTML)")
    cab = next((i for i, l in enumerate(linhas) if [cabecalho(c) for c in l] == COLUNAS_BANCO), None)
    if cab is None:
        raise ArquivoInvalido("não achei o cabeçalho Pagador / Vencimento / Data de Baixa/Liquidação / ... no arquivo")
    saida, problemas = [], []
    for n, l in enumerate(linhas[cab + 1:], start=cab + 2):
        if not any(c.strip() for c in l):
            continue
        if len(l) != len(COLUNAS_BANCO):
            problemas.append(f"linha {n}: {len(l)} colunas")
            continue
        pagador, venc, baixa, valor, carteira, _nosso, seu, situacao, tipo = l
        sit = SITUACOES.get(cabecalho(situacao))
        conta = CONTA_POR_CARTEIRA.get(carteira.strip())
        if sit is None:
            problemas.append(f"linha {n}: situação '{situacao}' desconhecida")
        if conta is None:
            problemas.append(f"linha {n}: carteira '{carteira}' desconhecida (só sei 109 e 157 = CONTA 072)")
        try:
            v, b, val = _data(venc), _data(baixa), _valor(valor)
        except ValueError:
            problemas.append(f"linha {n}: data ou valor ilegível")
            continue
        if sit is None or conta is None:
            continue
        saida.append({"CLIENTE": pagador.strip(), "VENC": v, "BAIXA": b, "VALOR": val, "NFE": nf_planilha(seu),
                      "SITUACAO": sit, "TIPO DE COBRANCA": tipo.strip(), "STATUS": STATUS_POR_SITUACAO[sit],
                      "CONTA": conta})
    if problemas:
        raise ArquivoInvalido("; ".join(problemas[:5]) + (f" (e mais {len(problemas) - 5})" if len(problemas) > 5 else ""))
    if not saida:
        raise ArquivoInvalido("o arquivo não tem nenhum título")
    return saida


# ---------------------------------------------------------------- comparação com a planilha
def _dia(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return _data(v)
        except ValueError:
            return None
    return None


def _nf_chave(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip().replace(" ", "").upper().lstrip("0")


def _valor_chave(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def chave(nfe, venc, baixa, valor):
    return (_nf_chave(nfe), _dia(venc), _dia(baixa), _valor_chave(valor))


def linhas_novas(do_banco, chaves_planilha):
    """Linhas do banco que ainda não estão na planilha (multiconjunto: duas parcelas iguais contam duas vezes).
    Devolve (novas, ja_existiam)."""
    resto = Counter(chaves_planilha)
    novas, existiam = [], 0
    for l in do_banco:
        k = chave(l["NFE"], l["VENC"], l["BAIXA"], l["VALOR"])
        if resto[k] > 0:
            resto[k] -= 1
            existiam += 1
        else:
            novas.append(l)
    novas.sort(key=lambda l: (l["BAIXA"], l["VENC"], str(l["CLIENTE"])))
    return novas, existiam


def _colunas(ws):
    """{nome normalizado: coluna} do cabeçalho (linha 1 a 10) e a linha do cabeçalho."""
    for r in range(1, 11):
        nomes = {cabecalho(ws.cell(r, c).value): c for c in range(1, 30) if ws.cell(r, c).value not in (None, "")}
        if all(n in nomes for n in COLUNAS_PLANILHA):
            return r, {n: nomes[n] for n in COLUNAS_PLANILHA}
    return None, None


def _ultima_linha(ws, cols):
    usadas = set(cols)
    ultima = 0
    for (r, c), cel in ws._cells.items():
        if c in usadas and cel.value not in (None, "") and r > ultima:
            ultima = r
    return ultima


def _chaves_da_aba(ws, hdr, col, ultima):
    out = []
    for r in range(hdr + 1, ultima + 1):
        g = lambda n: ws._cells[(r, col[n])].value if (r, col[n]) in ws._cells else None  # noqa: E731
        if _dia(g("BAIXA")) is None:
            continue
        out.append(chave(g("NFE"), g("VENC"), g("BAIXA"), g("VALOR")))
    return out


def gravar_linhas(caminho, do_banco, pasta_backup, simular=False):
    """Acrescenta à planilha as linhas do banco que faltam. Devolve {'novas', 'ja_existiam', 'linhas', 'backup',
    'valor', 'simulacao'}. Não gravou: NaoGravou (planilha intacta)."""
    from openpyxl import load_workbook

    caminho = Path(caminho)
    if arquivo_trava(caminho).exists():
        raise NaoGravou("aberta", f"A planilha {caminho.name} está aberta no Excel de alguém; o arquivo do banco ficou "
                                  "na pasta e será lançado quando ela for fechada.")
    wb = load_workbook(caminho)
    try:
        ws = wb.worksheets[0]
        hdr, col = _colunas(ws)
        if hdr is None:
            raise NaoGravou("formato", f"A 1ª aba de {caminho.name} não tem o cabeçalho "
                                       "CLIENTE / VENC / BAIXA / VALOR / NFE / SITUAÇÃO / TIPO DE COBRANÇA / STATUS / CONTA.")
        ultima = _ultima_linha(ws, col.values())
        novas, existiam = linhas_novas(do_banco, _chaves_da_aba(ws, hdr, col, ultima))
        res = {"novas": len(novas), "ja_existiam": existiam, "linhas": "", "backup": "", "simulacao": simular,
               "valor": round(sum(l["VALOR"] for l in novas), 2)}
        if not novas:
            return res
        modelo = ultima if ultima > hdr else None
        escritas = list(range(ultima + 1, ultima + 1 + len(novas)))
        for r, l in zip(escritas, novas):
            for nome, c in col.items():
                if ws.cell(r, c).value not in (None, ""):
                    raise NaoGravou("formato", f"A linha {r} da planilha não está vazia: nada foi gravado.")
                cel = ws.cell(r, c)
                if modelo is not None:
                    ant = ws.cell(modelo, c)
                    if ant.has_style:
                        cel._style = copy(ant._style)
                if l[nome] not in (None, ""):
                    cel.value = l[nome]
                    if isinstance(l[nome], date) and "d" not in (cel.number_format or "").lower():
                        cel.number_format = "dd/mm/yyyy"
        pasta_backup = Path(pasta_backup)
        pasta_backup.mkdir(parents=True, exist_ok=True)
        backup = pasta_backup / f"{caminho.stem}_antes_banco_{datetime.now():%Y%m%d_%H%M%S}{caminho.suffix}"
        shutil.copy2(caminho, backup)
        temporario = (pasta_backup if simular else caminho.parent) / f"~tmp_{caminho.stem}_{os.getpid()}{caminho.suffix}"
        try:
            wb.save(temporario)
            problemas = conferir(backup, temporario, ws.title, set(escritas))
            if problemas:
                raise NaoGravou("conferencia", "A conferência depois de gravar achou diferença fora das linhas novas; "
                                               "nada foi salvo. " + "; ".join(problemas[:3]))
            if not simular:
                if arquivo_trava(caminho).exists():
                    raise NaoGravou("aberta", f"A planilha {caminho.name} foi aberta por alguém enquanto o sistema "
                                              "gravava; nada foi salvo. Tento de novo no próximo ciclo.")
                try:
                    os.replace(temporario, caminho)
                except PermissionError:
                    raise NaoGravou("aberta", f"A planilha {caminho.name} está em uso por outro computador; nada foi "
                                              "salvo. Tento de novo no próximo ciclo.") from None
        finally:
            if temporario.exists():
                temporario.unlink()
        res.update(linhas=f"{escritas[0]}-{escritas[-1]}" if len(escritas) > 1 else str(escritas[0]),
                   backup=str(backup))
        return res
    finally:
        wb.close()


# ---------------------------------------------------------------- ciclo: pasta -> planilha -> PROCESSADOS
def _estavel(caminho):
    a = caminho.stat()
    time.sleep(ESPERA_ESTAVEL)
    b = caminho.stat()
    return (a.st_size, a.st_mtime_ns) == (b.st_size, b.st_mtime_ns)


def _sha256(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


def arquivos_do_banco(pasta_contas):
    """Arquivos do banco esperando na pasta CONTAS A RECEBER ou na subpasta PASTA_ENTRADA (não olha PROCESSADOS)."""
    pasta_contas = Path(pasta_contas)
    achados = []
    for pasta in (pasta_contas, pasta_contas / PASTA_ENTRADA):
        try:
            itens = list(pasta.iterdir())
        except OSError:
            continue
        for p in itens:
            if p.is_file() and p.suffix.lower() in EXTENSOES and not p.name.startswith("~$") and e_arquivo_do_banco(p):
                achados.append(p)
    return sorted(achados, key=lambda p: p.stat().st_mtime)


def planilha_liquidados(pasta_contas):
    try:
        achados = [p for p in Path(pasta_contas).glob(PLANILHA) if not p.name.startswith("~$")]
    except OSError:
        return None
    return max(achados, key=lambda p: p.stat().st_mtime) if achados else None


def mover_para_processados(arquivo, pasta_contas, quando=None):
    destino_dir = Path(pasta_contas) / PASTA_ENTRADA / PASTA_PROCESSADOS
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / f"{(quando or datetime.now()):%Y%m%d_%H%M%S} {Path(arquivo).name}"
    n = 2
    while destino.exists():
        destino = destino_dir / f"{(quando or datetime.now()):%Y%m%d_%H%M%S}_{n} {Path(arquivo).name}"
        n += 1
    shutil.move(str(arquivo), str(destino))
    return destino


def _ultimo_registro(conn, sha):
    r = conn.execute("SELECT situacao, mensagem FROM liquidados_banco WHERE sha256 = ? ORDER BY id DESC LIMIT 1",
                     (sha,)).fetchone()
    return (r["situacao"], r["mensagem"]) if r else (None, None)


def processar(pasta_contas, conn, pasta_backup, simular=False, log=None, esperar=True):
    """Um ciclo. Devolve a lista de resultados (um dict por arquivo). Nunca levanta por causa de um arquivo: o motivo
    fica no resultado, no financeiro.db e no log."""
    from . import financeiro_db as FDB

    log = log or (lambda texto: None)
    resultados = []
    if not AUTOMATICO_LIGADO and not simular:
        return resultados
    arquivos = arquivos_do_banco(pasta_contas)
    if not arquivos:
        return resultados
    planilha = planilha_liquidados(pasta_contas)
    for arq in arquivos:
        r = {"arquivo": arq.name, "situacao": "", "mensagem": "", "linhas_novas": 0}
        resultados.append(r)
        try:
            if esperar and not _estavel(arq):
                r.update(situacao="aguardando", mensagem="arquivo ainda sendo copiado")
                continue
            sha = _sha256(arq)
        except OSError as e:
            r.update(situacao="aguardando", mensagem=f"não consegui ler o arquivo ({type(e).__name__})")
            continue

        def registrar(situacao, mensagem, **extra):
            r.update(situacao=situacao, mensagem=mensagem, **{k: v for k, v in extra.items() if k == "linhas_novas"})
            log(f"{arq.name}: {situacao} - {mensagem}")
            if simular:
                return
            # pendente/erro repetido a cada 5 min não enche o banco: só registra quando muda
            if situacao in ("pendente", "erro") and _ultimo_registro(conn, sha) == (situacao, mensagem):
                return
            FDB.registrar_liquidados(conn, sha256=sha, arquivo=arq.name, situacao=situacao, mensagem=mensagem,
                                     planilha=str(planilha or ""), **extra)

        def mover():
            if simular:
                return ""
            try:
                return str(mover_para_processados(arq, pasta_contas))
            except OSError as e:
                log(f"{arq.name}: não consegui mover para {PASTA_PROCESSADOS} ({type(e).__name__}); tento de novo")
                return ""

        if FDB.liquidados_ja_gravado(conn, sha):
            destino = mover()
            registrar("repetido", "mesmo arquivo já lançado antes; só movido para PROCESSADOS", movido_para=destino)
            continue
        try:
            do_banco = ler_arquivo_banco(arq)
        except (ArquivoInvalido, OSError) as e:
            registrar("erro", f"arquivo não lançado (fica na pasta): {e}")
            continue
        if planilha is None:
            registrar("pendente", "não achei a TÍTULOS LIQUIDADOS na pasta CONTAS A RECEBER (rede fora do ar?)",
                      linhas_arquivo=len(do_banco))
            continue
        try:
            res = gravar_linhas(planilha, do_banco, pasta_backup, simular=simular)
        except NaoGravou as e:
            registrar("erro" if e.motivo in ("formato", "conferencia") else "pendente", str(e),
                      linhas_arquivo=len(do_banco))
            continue
        except OSError as e:
            registrar("pendente", f"não consegui abrir/gravar a planilha ({type(e).__name__})",
                      linhas_arquivo=len(do_banco))
            continue
        if simular:
            registrar("simulacao", f"{res['novas']} linha(s) nova(s), {res['ja_existiam']} já estavam na planilha",
                      linhas_novas=res["novas"])
            continue
        destino = mover()
        if res["novas"]:
            valor = f"{res['valor']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            msg = (f"{res['novas']} linha(s) lançada(s) na planilha (linhas {res['linhas']}, R$ {valor}); "
                   f"{res['ja_existiam']} já estavam lá")
            situacao = "gravado"
        else:
            msg = f"nada novo: as {res['ja_existiam']} linhas já estavam na planilha"
            situacao = "nada_novo"
        registrar(situacao, msg, linhas_arquivo=len(do_banco), linhas_novas=res["novas"],
                  ja_existiam=res["ja_existiam"], valor_novo=res["valor"], linhas_planilha=res["linhas"],
                  backup=res["backup"], movido_para=destino)
    return resultados
