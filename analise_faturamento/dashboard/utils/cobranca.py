"""Cobrança do dia (pedido do usuário, 07/12: "uma página focada em cobranças diárias, pois é uma das maiores dores do
financeiro"). Respostas do usuário (07/12):
1. o retorno do contato: a meta é registrar no portal, mas no início continuam na planilha (o sistema lê a coluna
   "Retorno / Status" e também aceita o retorno registrado no portal, em financeiro.db);
2. a lista do dia vem do arquivo do banco (VENCIDOS BANCO.xls), que elas só salvam na pasta: some o copiar e colar
   para a aba COBRANCA DIARIA BANCO ATIVO. O arquivo é só LIDO (nada é movido nem apagado);
3. página Financeiro mais enxuta: "Vencidos ontem" e "Texto de cobrança" vieram para cá;
4. só o perfil Financeiro.

Como era o dia delas (visto nas planilhas em 07/12): baixar o VENCIDOS BANCO, colar na aba COBRANCA DIARIA BANCO
ATIVO, ligar/mandar mensagem a cada cliente, anotar o retorno ("AGUARDANDO RETORNO", "PAGA COM ATRASO", data
prometida) e montar o resumo por vendedor.

A fila é por CLIENTE (um contato cobra todos os títulos dele), na ordem de prioridade PRIORIDADES.
"""

import re
from collections import Counter
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pandas as pd

from . import financeiro as F
from .paths import pasta_cobranca, pasta_contas_receber

COLUNAS_VENCIDOS_BANCO = ["PAGADOR", "VENCIMENTO", "VALOR(R$)", "CARTEIRA", "NOSSO NUMERO", "SEU NUMERO",
                          "OBSERVACAO", "DDA"]
CONTA_POR_CARTEIRA = {"109": "72", "157": "72"}       # as duas carteiras da NEXO OPS no arquivo (07/12)
EXTENSOES = {".xls", ".htm", ".html"}

# prioridade da fila (0 = primeiro)
P_PROMESSA_VENCIDA = "promessa vencida"
P_PROMESSA_HOJE = "promessa vence hoje (ou na folga)"
P_NOVO = "venceu agora (sem contato)"
P_SEM_RETORNO = "sem retorno"
P_AGUARDANDO = "aguardando retorno"
P_PROMESSA_PRAZO = "promessa no prazo"
P_PAGO = "pago, aguardando baixa"
PRIORIDADES = [P_PROMESSA_VENCIDA, P_PROMESSA_HOJE, P_NOVO, P_SEM_RETORNO, P_AGUARDANDO, P_PROMESSA_PRAZO, P_PAGO]
ICONES = {P_PROMESSA_VENCIDA: "🔴", P_PROMESSA_HOJE: "🟠", P_NOVO: "🆕", P_SEM_RETORNO: "⚪", P_AGUARDANDO: "🔵",
          P_PROMESSA_PRAZO: "🟢", P_PAGO: "✅"}


# ---------------------------------------------------------------- arquivo do banco (HTML com extensão .xls)
class _Tabela(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.linhas, self._l, self._c = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._l = []
        elif tag in ("td", "th"):
            self._c = ""

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._l is not None and self._c is not None:
            self._l.append(re.sub(r"\s+", " ", self._c.replace("\xa0", " ")).strip())
            self._c = None
        elif tag == "tr" and self._l is not None:
            self.linhas.append(self._l)
            self._l = None

    def handle_data(self, data):
        if self._c is not None:
            self._c += data


def _linhas_html(caminho):
    bruto = Path(caminho).read_bytes()
    inicio = bruto[:400].lstrip().lower()
    if not (inicio.startswith(b"<!doctype html") or inicio.startswith(b"<html")):
        return None
    for cod in ("utf-8", "cp1252", "latin-1"):
        try:
            texto = bruto.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    p = _Tabela()
    p.feed(texto)
    return p.linhas


def _cabecalho_banco(linhas):
    return next((i for i, l in enumerate(linhas or []) if [F.cabecalho(c) for c in l] == COLUNAS_VENCIDOS_BANCO), None)


def e_vencidos_banco(caminho):
    try:
        return _cabecalho_banco(_linhas_html(caminho)) is not None
    except OSError:
        return False


def ler_vencidos_banco(caminho):
    """Títulos do VENCIDOS BANCO.xls no formato das listas de cobrança (F.COLS_COBRANCA + dda, carteira). Sem
    representante e sem Retorno/Status (o banco não tem): vêm da planilha por `juntar_retornos`."""
    linhas = _linhas_html(caminho)
    cab = _cabecalho_banco(linhas)
    if cab is None:
        return pd.DataFrame(columns=F.COLS_COBRANCA + ["dda", "carteira"])
    dados = []
    for l in linhas[cab + 1:]:
        if len(l) != len(COLUNAS_VENCIDOS_BANCO):
            continue
        pagador, venc, valor, carteira, _nosso, seu, obs, dda = l
        try:
            v = datetime.strptime(venc.strip(), "%d/%m/%Y").date()
            val = round(float(valor.strip().replace(".", "").replace(",", ".")), 2)
        except ValueError:
            continue
        sn = seu.strip()
        nfs = F.nfs_do_documento(sn)
        dados.append({"cliente": pagador.strip().upper(), "vencimento": v, "valor": val, "seu_numero": sn,
                      "nf": nfs[0] if nfs else None, "observacao": F.cabecalho(obs), "representante": "",
                      "situacao": "", "conta": CONTA_POR_CARTEIRA.get(carteira.strip(), carteira.strip()),
                      "dda": F.cabecalho(dda) == "SIM", "carteira": carteira.strip()})
    df = pd.DataFrame(dados, columns=F.COLS_COBRANCA + ["dda", "carteira"])
    df["nf"] = df["nf"].astype("Int64")
    return df


def localizar_vencidos_banco(hoje=None, pastas=None):
    """O VENCIDOS BANCO mais novo (pelo conteúdo, o nome não importa) na pasta COBRANÇA DIÁRIA ou em CONTAS A RECEBER.
    Copiado para o cache como as outras planilhas. Devolve (caminho, origem, modificado_em, nome)."""
    hoje = hoje or date.today()
    pastas = pastas or [pasta_cobranca(hoje.year), pasta_contas_receber(hoje.year)]
    achados = []
    for p in pastas:
        try:
            itens = list(Path(p).iterdir())
        except OSError:
            continue
        for a in itens:
            if a.is_file() and a.suffix.lower() in EXTENSOES and not a.name.startswith("~$") and e_vencidos_banco(a):
                achados.append(a)
    if achados:
        arq = max(achados, key=lambda a: a.stat().st_mtime)
        caminho, origem, mod = F.copia_local(arq, Path(F.PASTA_CACHE_FIN) / "vencidos_banco")
        return caminho, origem, mod, arq.name
    cache = Path(F.PASTA_CACHE_FIN) / "vencidos_banco"
    locais = [a for a in (cache.iterdir() if cache.exists() else []) if a.suffix.lower() in EXTENSOES]
    if locais:
        arq = max(locais, key=lambda a: a.stat().st_mtime)
        return arq, "cópia local", datetime.fromtimestamp(arq.stat().st_mtime), arq.name
    return None, "indisponível", None, None


# ---------------------------------------------------------------- banco + retorno anotado na planilha
def _k(sn, venc, valor):
    return (F.cabecalho(sn).replace(" ", "").lstrip("0"), venc, round(float(valor or 0), 2))


def juntar_retornos(banco, planilha):
    """Põe em cada título do banco o "Retorno / Status" e o Representante anotados na planilha (aba BANCO ATIVO ou
    cobrança diária) para o mesmo título (Seu Número + vencimento + valor; repetidos contam um a um). Coluna nova
    `na_planilha` (o título já foi colado na planilha)."""
    df = banco.copy()
    df["na_planilha"] = False
    if df.empty or planilha is None or planilha.empty:
        return df
    fila = {}
    for r in planilha.itertuples(index=False):
        fila.setdefault(_k(r.seu_numero, r.vencimento, r.valor), []).append((r.situacao, r.representante, r.conta))
    sit, rep, na = [], [], []
    for r in df.itertuples(index=False):
        lst = fila.get(_k(r.seu_numero, r.vencimento, r.valor))
        if lst:
            s, rp, _c = lst.pop(0)
            sit.append(s or "")
            rep.append(rp or "")
            na.append(True)
        else:
            sit.append("")
            rep.append("")
            na.append(False)
    df["situacao"], df["representante"], df["na_planilha"] = sit, rep, na
    return df


# ---------------------------------------------------------------- fila por cliente
COLS_FILA = ["cli", "cliente", "vendedor", "prioridade", "ordem", "titulos", "valor", "total", "maior_atraso",
             "venc_mais_antigo", "venc_mais_novo", "retorno_planilha", "retorno_portal", "retorno_portal_em",
             "promessa", "em_cartorio", "exemplar", "dda"]


def _promessa_situacao(dp, hoje, tolerancia=F.TOLERANCIA_PROMESSA):
    if dp is None:
        return None
    if dp > hoje:
        return P_PROMESSA_PRAZO
    if dp == hoje:
        return P_PROMESSA_HOJE
    return P_PROMESSA_VENCIDA if int(np.busday_count(dp, hoje)) >= tolerancia else P_PROMESSA_HOJE


def fila_do_dia(titulos, retornos_portal=None, hoje=None, novo_desde=None):
    """Uma linha por cliente, na ordem de prioridade. `titulos`: saída de F.atrasos (+ `cli`, de F.com_cliente).
    `retornos_portal`: último retorno de cada cliente no portal (cli, texto, data_promessa, registrado_em).
    `novo_desde`: vencimento a partir do qual o título é "novo" (o último dia útil)."""
    hoje = hoje or date.today()
    if titulos is None or titulos.empty:
        return pd.DataFrame(columns=COLS_FILA)
    novo_desde = novo_desde or F.janela_ontem(hoje)[0]
    port = {}
    if retornos_portal is not None and not retornos_portal.empty:
        for r in retornos_portal.itertuples(index=False):
            port[r.cli] = r
    linhas = []
    for cli, g in titulos.groupby("cli", sort=False):
        status = [s for s in g["situacao"] if isinstance(s, str) and s.strip()]
        ret_pl = " / ".join(s for s, _ in Counter(status).most_common(3))
        p = port.get(cli)
        p_em = str(p.registrado_em)[:16] if p is not None else ""
        p_txt = str(p.texto) if p is not None else ""
        p_prom = date.fromisoformat(str(p.data_promessa)[:10]) if p is not None and p.data_promessa else None
        # promessa: a data mais nova entre a do portal e as escritas no Status da planilha
        datas = [F.data_da_promessa(s, hoje) for s in status if F.eh_promessa(s)]
        datas = [d for d in datas if d] + ([p_prom] if p_prom else [])
        dp = max(datas) if datas else None
        todos_pagos = bool(len(g)) and bool(g["pago_aguardando"].all())
        if todos_pagos:
            prio = P_PAGO
        elif dp is not None:
            prio = _promessa_situacao(dp, hoje)
        elif not status and p is None:
            prio = P_NOVO if max(g["vencimento"]) >= novo_desde else P_SEM_RETORNO
        else:
            prio = P_AGUARDANDO
        vend = next((v for v in g["vendedor"] if isinstance(v, str) and v.strip()), "")
        linhas.append({"cli": cli, "cliente": g["cliente"].iloc[0], "vendedor": vend, "prioridade": prio,
                       "ordem": PRIORIDADES.index(prio), "titulos": len(g), "valor": float(g["valor"].sum()),
                       "total": float(g["total"].sum()), "maior_atraso": int(g["dias"].max() or 0),
                       "venc_mais_antigo": min(g["vencimento"]), "venc_mais_novo": max(g["vencimento"]),
                       "retorno_planilha": ret_pl, "retorno_portal": p_txt, "retorno_portal_em": p_em,
                       "promessa": dp, "em_cartorio": bool(g["em_cartorio"].any()), "exemplar": bool(g["exemplar"].any()),
                       "dda": bool(g["dda"].any()) if "dda" in g else False})
    df = pd.DataFrame(linhas, columns=COLS_FILA)
    return df.sort_values(["ordem", "valor"], ascending=[True, False], ignore_index=True)


def resumo_fila(fila):
    """{prioridade: (clientes, valor)} + 'total'."""
    out = {p: (0, 0.0) for p in PRIORIDADES}
    for p, g in fila.groupby("prioridade"):
        out[p] = (len(g), float(g["valor"].sum()))
    out["total"] = (len(fila), float(fila["valor"].sum()) if not fila.empty else 0.0)
    return out


def resumo_por_vendedor(titulos):
    """Como a aba RESUMO COBRANCA DIARIA: por vendedor, valor vencido, com encargos, títulos e clientes."""
    if titulos is None or titulos.empty:
        return pd.DataFrame(columns=["Vendedor", "Clientes", "Títulos", "Valor", "Total com encargos"])
    t = titulos.assign(Vendedor=[v if isinstance(v, str) and v.strip() else "(sem vendedor)" for v in titulos["vendedor"]])
    g = t.groupby("Vendedor").agg(Clientes=("cli", "nunique"), Títulos=("valor", "size"), Valor=("valor", "sum"),
                                  **{"Total com encargos": ("total", "sum")}).reset_index()
    return g.sort_values("Valor", ascending=False, ignore_index=True)
