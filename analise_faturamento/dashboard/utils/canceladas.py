"""Notas canceladas e inutilizadas (10/12, pedido do usuário: "não aparece um lugar específico para as canceladas";
escolheu página própria no menu Controle).

Só leitura. Para cada NF cancelada (pela data do CANCELAMENTO, não da emissão: a nota de ontem cancelada hoje é de hoje):
cliente, valor, justificativa, o pedido (o que o Protheus mostrou para a NF > CNPJ + valor do PDF do pedido), o que
aconteceu com o pedido (refaturado em outra NF, cancelado, ainda em aberto), condição de pagamento e boleto.
As inutilizações entram à parte (às vezes o cancelamento sai como inutilização: usuário, 10/12); a que tem um pedido
apontando para o número (lido do Protheus) é marcada como provável cancelamento.
"""
from __future__ import annotations

import pandas as pd

from . import saude
from . import separacao as sep

CNPJ_MATRIZ = "11444777000161"

COLUNAS = ["NF", "Cancelada em", "Valor", "Pedido", "Situação do pedido", "Boleto", "Boletos na pasta", "Cliente",
           "Emissão", "Condição de pagamento", "Parcelas no XML", "Justificativa", "Protocolo", "Origem do pedido"]
COLUNAS_INUT = ["NF", "Inutilizada em", "Faixa", "Pedido (Protheus)", "Situação do pedido", "Provável cancelamento",
                "Justificativa", "Protocolo"]


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (nome,)).fetchone()


def _pedido_pela_regra(conn, notas):
    """{nf: pedido} pelo PDF do pedido: mesmo CNPJ e mesmo valor, pedido de antes da NF (o mais recente)."""
    if notas.empty or not _tem(conn, "pedidos_pdf"):
        return {}
    ped = pd.read_sql_query(
        """SELECT numero, data, COALESCE(cnpj_cliente, '') AS doc, valor_total FROM pedidos_pdf p
           WHERE erro IS NULL AND numero IS NOT NULL
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn)
    if ped.empty:
        return {}
    ped["centavos"] = (ped["valor_total"].fillna(-1) * 100).round().astype("int64")
    r = {}
    for nf, doc, valor, data in zip(notas["NF"], notas["doc"], notas["Valor"], notas["Emissão"]):
        cand = ped[(ped["doc"] == doc) & (ped["centavos"] == int(round(float(valor or 0) * 100)))
                   & (ped["data"].astype(str) <= str(data)[:10])]
        if len(cand):
            r[int(nf)] = int(cand.sort_values("data").iloc[-1]["numero"])
    return r


def _situacao_pedidos(conn):
    """{pedido: texto} do que aconteceu com o pedido depois (quadro da separação/Faturar)."""
    try:
        q = sep.quadro(conn)
    except Exception:          # banco sem as tabelas da separação
        return {}
    r = {}
    for p, situ, nf, motivo in zip(q["pedido"], q["situacao"], q["nf"], q["motivo_encerrado"]):
        if situ == sep.FATURADO:
            r[int(p)] = f"faturado na NF {int(nf)}" if pd.notna(nf) else "faturado"
        elif situ == sep.ENCERRADO:
            r[int(p)] = "pedido cancelado" + (f" ({motivo})" if motivo else "")
        else:
            r[int(p)] = f"em aberto ({situ})"
    return r


def _parcelas(conn):
    if not _tem(conn, "duplicatas"):
        return {}
    rows = conn.execute(
        """SELECT CAST(n.numero AS INTEGER), COUNT(d.id), SUM(d.valor) FROM duplicatas d JOIN notas n ON n.id = d.nota_id
           WHERE substr(n.chave_nfe, 7, 14) = ? GROUP BY CAST(n.numero AS INTEGER)""", (CNPJ_MATRIZ,))
    return {int(nf): (int(q), float(v or 0)) for nf, q, v in rows}


def _moeda(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def lista(conn, inicio, fim, codigos_sem_boleto=None, boletos_por_nf=None):
    """Canceladas no período (pela data do cancelamento), da mais recente para a mais antiga."""
    from . import nf_protheus

    base = saude.canceladas(conn, inicio, fim)
    if base.empty:
        return pd.DataFrame(columns=COLUNAS)
    docs = dict(conn.execute("SELECT CAST(numero AS INTEGER), COALESCE(documento_destinatario, '') FROM notas "
                             "WHERE status = 'CANCELADA' AND substr(chave_nfe, 7, 14) = ?", (CNPJ_MATRIZ,)).fetchall())
    df = pd.DataFrame({
        "NF": base["numero"].astype(int).values, "Emissão": base["data"].values,
        "Cancelada em": base["data_cancelamento"].values, "Cliente": base["destinatario"].fillna("").values,
        "Valor": base["valor_total"].values, "Justificativa": base["justificativa"].fillna("").values,
        "Protocolo": base["protocolo_cancelamento"].fillna("").values})
    df["doc"] = df["NF"].map(lambda n: docs.get(int(n), ""))
    do_erp = {}
    for p, nf in nf_protheus.nf_dos_pedidos(conn).items():
        do_erp.setdefault(int(nf), p)          # a NF cancelada continua na última leitura do Protheus do pedido
    regra = _pedido_pela_regra(conn, df)
    situ = _situacao_pedidos(conn)
    cond = sep.condicoes_dos_pedidos(conn, codigos_sem_boleto or set())
    parc = _parcelas(conn)
    pedidos, origens, situs, conds, bols, parcs, pastas = [], [], [], [], [], [], []
    for nf in df["NF"]:
        nf = int(nf)
        if nf in do_erp:
            p, o = do_erp[nf], "lido do Protheus"
        elif nf in regra:
            p, o = regra[nf], "CNPJ + valor do pedido"
        else:
            p, o = None, ""
        pedidos.append(p)
        origens.append(o)
        s = situ.get(int(p), "") if p else ""
        if s.startswith("faturado na NF") and s.endswith(str(nf)):
            s = "faturado nesta NF (ainda sem a NF nova)"
        situs.append(s or ("—" if p is None else "fora da fila de pedidos"))
        txt, gera = cond.get(int(p), ("", None)) if p else ("", None)
        conds.append(txt)
        if gera is None:
            bols.append("provável (parcelas no XML)" if nf in parc else "?")
        else:
            bols.append("gera boleto" if gera else "sem boleto")
        parcs.append(f"{parc[nf][0]} ({_moeda(parc[nf][1])})" if nf in parc else "nenhuma")
        if boletos_por_nf is None:
            pastas.append("não conferido")
        else:
            q = boletos_por_nf.get(nf)
            pastas.append("nenhum" if q is None else (f"{q} boleto(s)" if q else "sim"))
    df["Pedido"] = pd.array(pedidos, dtype="Int64")
    df["Origem do pedido"] = origens
    df["Situação do pedido"] = situs
    df["Condição de pagamento"] = conds
    df["Boleto"] = bols
    df["Parcelas no XML"] = parcs
    df["Boletos na pasta"] = pastas
    df["Emissão"] = pd.to_datetime(df["Emissão"], errors="coerce")
    df["Cancelada em"] = pd.to_datetime(df["Cancelada em"], errors="coerce")
    ref = df["Cancelada em"].fillna(df["Emissão"])
    return df.assign(_ref=ref).sort_values(["_ref", "NF"], ascending=False)[COLUNAS].reset_index(drop=True)


def inutilizadas(conn, inicio, fim, limite_faixa=50):
    """Números inutilizados no período (data da inutilização), um por linha (faixas grandes: só o 1º e o último)."""
    from . import nf_protheus

    if not _tem(conn, "inutilizacoes"):
        return pd.DataFrame(columns=COLUNAS_INUT)
    inu = pd.read_sql_query(
        "SELECT n_ini, n_fin, data, protocolo, COALESCE(justificativa, '') AS justificativa FROM inutilizacoes "
        "WHERE cnpj = ? AND substr(data, 1, 10) BETWEEN ? AND ? ORDER BY n_ini DESC",
        conn, params=(CNPJ_MATRIZ, str(inicio), str(fim)))
    if inu.empty:
        return pd.DataFrame(columns=COLUNAS_INUT)
    do_erp = {}
    for p, nf in nf_protheus.nf_dos_pedidos(conn).items():
        do_erp.setdefault(int(nf), p)
    situ = _situacao_pedidos(conn)
    linhas = []
    for r in inu.itertuples(index=False):
        a, b = int(r.n_ini), int(r.n_fin)
        numeros = list(range(a, b + 1)) if b - a < limite_faixa else [a, b]
        faixa = str(a) if a == b else f"{a} a {b}"
        for nf in numeros:
            p = do_erp.get(nf)
            linhas.append({"NF": nf, "Inutilizada em": r.data, "Faixa": faixa, "Pedido (Protheus)": p,
                           "Situação do pedido": situ.get(int(p), "fora da fila de pedidos") if p else "",
                           "Provável cancelamento": "sim (o Protheus ligou um pedido a este número)" if p else "",
                           "Justificativa": r.justificativa, "Protocolo": r.protocolo or ""})
    df = pd.DataFrame(linhas, columns=COLUNAS_INUT)
    df["Pedido (Protheus)"] = pd.array(df["Pedido (Protheus)"], dtype="Int64")
    df["Inutilizada em"] = pd.to_datetime(df["Inutilizada em"].astype(str).str.slice(0, 19), errors="coerce")
    return df.sort_values(["Inutilizada em", "NF"], ascending=False).reset_index(drop=True)
