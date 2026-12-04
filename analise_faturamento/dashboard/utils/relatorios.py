"""
Geração de relatórios de Vendas/Faturamento e Fretes (Excel e PDF).

Este módulo NÃO depende do Streamlit: recebe DataFrames e devolve bytes,
o que facilita testes e reaproveitamento em scripts.

Fluxo:
    montar_vendas(...)  /  montar_fretes(...)  ->  Relatorio
    gerar_excel([Relatorio, ...], ...)         ->  bytes (.xlsx)
    gerar_pdf([Relatorio, ...], ...)           ->  bytes (.pdf)
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

import numpy as np
import pandas as pd


# =========================================================
# ESTRUTURAS
# =========================================================

@dataclass
class Tabela:
    nome: str
    df: pd.DataFrame
    fmt: dict = field(default_factory=dict)      # coluna -> moeda|int|num|pct|data
    grafico: Optional[tuple] = None              # (tipo, coluna_categoria, coluna_valor)
    pdf_linhas: Optional[int] = 15               # None = todas as linhas no PDF
    detalhe: bool = False                        # detalhe só vai para o Excel
    pdf_grafico: bool = True                     # False = gráfico só no Excel


@dataclass
class Relatorio:
    prefixo: str                                 # "Vendas" ou "Fretes"
    titulo: str
    kpis: list = field(default_factory=list)     # (rótulo, valor, tipo, detalhe)
    destaques: list = field(default_factory=list)
    tabelas: list = field(default_factory=list)
    vazio: bool = False
    avisos: list = field(default_factory=list)
    mostrar_kpis: bool = True
    mostrar_destaques: bool = True
    # 26/11 (usuário): sugestões e possíveis erros, "como um analista de dados faria" (utils/analise_relatorio.py)
    analises: list = field(default_factory=list)


MESES_ABREV = {
    "JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6,
    "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10, "NOV": 11, "DEZ": 12,
}

NOMES_OPERACAO = {
    "VENDA": "Vendas",
    "BONIFICACAO": "Bonificações",
    "TRANSFERENCIA": "Transferências",
    "DEVOLUCAO": "Devoluções",
    "VENDA DEVOLVIDA": "Vendas devolvidas (recusa)",
    "CANCELADA": "Canceladas",
    "OUTROS": "Outros",
}


# =========================================================
# FORMATAÇÃO
# =========================================================

def _br(texto):
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def moeda(valor):
    try:
        if valor is None or pd.isna(valor):
            return "-"
        return _br(f"R$ {float(valor):,.2f}")
    except (TypeError, ValueError):
        return "-"


def formatar_valor(valor, tipo=None):
    """Formata um valor para exibição (tela e PDF) no padrão brasileiro."""
    if valor is None:
        return "-"
    try:
        if not isinstance(valor, str) and pd.isna(valor):
            return "-"
    except (TypeError, ValueError):
        pass

    if tipo == "moeda":
        return moeda(valor)
    if tipo == "int":
        return _br(f"{int(round(float(valor))):,}")
    if tipo == "num":
        return _br(f"{float(valor):,.2f}")
    if tipo == "pct":
        return _br(f"{float(valor):.1f}%")
    if tipo == "data":
        return pd.Timestamp(valor).strftime("%d/%m/%Y")
    if tipo == "datahora":
        return pd.Timestamp(valor).strftime("%d/%m/%Y %H:%M")
    return str(valor)


def _abreviar(valor, moeda_=False):
    """Rótulo curto para eixos/gráficos (ex.: 1,2 mi / 350 mil)."""
    prefixo = "R$ " if moeda_ else ""
    v = float(valor)
    if abs(v) >= 1_000_000:
        txt = f"{v / 1_000_000:.1f} mi"
    elif abs(v) >= 1_000:
        txt = f"{v / 1_000:.0f} mil"
    else:
        txt = f"{v:.0f}"
    return prefixo + txt.replace(".", ",")


def _p(valor):
    """Número com 1 casa decimal e vírgula (ex.: 12,3)."""
    return f"{float(valor):.1f}".replace(".", ",")


def _pct(parte, total):
    return (parte / total * 100) if total else 0.0


def _variacao(atual, anterior):
    if not anterior:
        return None
    return (atual - anterior) / anterior * 100


def _num(serie):
    """Converte para número aceitando textos no padrão brasileiro (1.234,56)."""
    if serie.dtype == object or str(serie.dtype).startswith(("string", "str")):
        limpo = (
            serie.astype(str)
            .str.replace("R$", "", regex=False)
            .str.replace(" ", "", regex=False)
        )
        tem_virgula = limpo.str.contains(",", regex=False)
        limpo = limpo.where(
            ~tem_virgula,
            limpo.str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
        )
        return pd.to_numeric(limpo, errors="coerce").fillna(0.0)
    return pd.to_numeric(serie, errors="coerce").fillna(0.0)


# =========================================================
# VENDAS / FATURAMENTO
# =========================================================

def _normalizar_notas(notas):
    n = notas.copy()
    n["data"] = pd.to_datetime(n["data"], errors="coerce")
    try:
        n["data"] = n["data"].dt.tz_localize(None)
    except (TypeError, AttributeError):
        pass
    for col in ("valor_total", "frete", "desconto"):
        if col in n.columns:
            n[col] = _num(n[col])
    return n


def _normalizar_itens(itens):
    i = itens.copy()
    for col in ("qtd", "valor_bruto", "desconto_item", "valor_liquido"):
        if col in i.columns:
            i[col] = _num(i[col])
    return i


def _filtrar_periodo(notas, itens, inicio, fim, ufs=None, clientes=None):
    n = notas
    ini = pd.Timestamp(inicio)
    fim_ts = pd.Timestamp(fim) + pd.Timedelta(days=1)
    n = n[(n["data"] >= ini) & (n["data"] < fim_ts)]
    if ufs:
        n = n[n["uf_dest"].astype(str).isin(ufs)]
    if clientes:
        n = n[n["destinatario"].astype(str).isin(clientes)]
    i = itens[itens["numero"].isin(n["numero"])]
    return n, i


def notas_de_venda(notas, itens):
    """Notas que têm ao menos um item de venda (canceladas já não têm: os itens
    delas são marcados CANCELADA). Uma linha por nota."""
    numeros = itens.loc[itens["tipo_operacao"] == "VENDA", "numero"].unique()
    return notas[notas["numero"].isin(numeros)].drop_duplicates("numero")


def composicao_faturamento(notas_venda, itens, impostos=None):
    """Caminho do valor bruto até o faturamento e a receita sem impostos.

    Definição do usuário (09/11, revisando a de 05/11): **faturamento = valor
    COBRADO** das notas de venda autorizadas = valor total da NF (vNF) menos os
    itens bonificados que vêm dentro dessas notas, que não entram no boleto
    (conferido no CNAB em 06/11). É o mesmo número na página principal, na
    página Vendas e nos relatórios.
    `itens`/`impostos` podem conter outras notas: só os das `notas_venda` contam.
    """
    numeros = set(notas_venda["numero"])
    i = itens[itens["numero"].isin(numeros)]
    venda = i[i["tipo_operacao"] == "VENDA"]
    bruto = float(_num(venda["valor_bruto"]).sum())
    descontos = float(_num(venda["desconto_item"]).sum())
    liquido_produtos = float(_num(venda["valor_liquido"]).sum())
    bonificados = float(_num(i.loc[i["tipo_operacao"] == "BONIFICACAO", "valor_liquido"]).sum())
    valor_nfe = float(_num(notas_venda["valor_total"]).sum())
    faturamento = valor_nfe - bonificados
    # vNF também soma frete, seguro, outras despesas, IPI e ST e desconta o ICMS
    # desonerado (ex.: vendas para a Zona Franca, CFOP 6109)
    acrescimos = faturamento - liquido_produtos
    linhas = [
        ("Valor bruto dos produtos vendidos (preço de tabela)", bruto),
        ("(-) Descontos concedidos", -descontos),
        ("(=) Valor líquido dos produtos vendidos", liquido_produtos),
        ("(+/-) Ajustes da NF: frete, IPI, ST, outras despesas, ICMS desonerado", acrescimos),
        ("(=) Faturamento: valor cobrado (boletos)", faturamento),
    ]
    grafico = [("Bruto (tabela)", bruto, "absolute"), ("Descontos", -descontos, "relative"),
               ("Líquido vendido", liquido_produtos, "total"), ("Ajustes da NF", acrescimos, "relative"),
               ("Faturamento", faturamento, "total")]
    resultado = {
        "bruto": bruto, "descontos": descontos, "liquido_produtos": liquido_produtos,
        "acrescimos": acrescimos, "faturamento": faturamento, "bonificados": bonificados,
        "valor_nfe": valor_nfe, "notas": len(numeros), "impostos": None, "receita_sem_impostos": None,
    }
    if impostos is not None:
        imp = impostos[impostos["numero"].isin(numeros)]
        detalhe = {c: float(_num(imp[c]).sum()) for c in ("icms", "ipi", "pis", "cofins") if c in imp}
        total_imp = sum(detalhe.values())
        resultado.update(impostos=total_imp, impostos_detalhe=detalhe,
                         receita_sem_impostos=faturamento - total_imp)
        linhas += [
            ("(-) Impostos destacados na NF (ICMS, IPI, PIS, COFINS)", -total_imp),
            ("(=) Receita líquida de impostos", faturamento - total_imp),
        ]
        grafico += [("Impostos", -total_imp, "relative"), ("Receita s/ impostos", faturamento - total_imp, "total")]
    linhas += [
        ("Informativo: (+) itens bonificados dentro das notas de venda (não cobrados)", bonificados),
        ("Informativo: (=) valor total das NF-e de venda (vNF)", valor_nfe),
    ]
    resultado["linhas"] = linhas
    resultado["grafico"] = grafico
    return resultado


def valor_cobrado_por_nota(notas_venda, itens):
    """{numero: vNF - itens bonificados da nota} (o valor que vai para o boleto)."""
    bon = itens[(itens["tipo_operacao"] == "BONIFICACAO") & itens["numero"].isin(notas_venda["numero"])]
    bon = bon.groupby("numero")["valor_liquido"].sum()
    return {r.numero: float(r.valor_total) - float(bon.get(r.numero, 0.0)) for r in notas_venda.itertuples()}


def _faturamento_periodo(notas, itens, inicio, fim, ufs, clientes):
    n, i = _filtrar_periodo(notas, itens, inicio, fim, ufs, clientes)
    return composicao_faturamento(notas_de_venda(n, i), i)["faturamento"]


def faturamento_do_periodo(notas, itens, inicio, fim, ufs=None, clientes=None):
    """Faturamento (valor cobrado das notas de venda) no período (usado também no % frete/venda)."""
    return _faturamento_periodo(
        _normalizar_notas(notas), _normalizar_itens(itens),
        inicio, fim, ufs, clientes,
    )


def montar_vendas(notas, itens, inicio, fim, ufs=None, clientes=None):
    notas = _normalizar_notas(notas)
    itens = _normalizar_itens(itens)

    n, i = _filtrar_periodo(notas, itens, inicio, fim, ufs, clientes)
    iv = i[i["tipo_operacao"] == "VENDA"].copy()

    rel = Relatorio(prefixo="Vendas", titulo="Vendas e Faturamento")
    if iv.empty:
        rel.vazio = True
        return rel

    iv["produto"] = iv["produto"].fillna("N/I")

    docs = (
        iv.groupby("numero")
        .agg(
            valor_liquido=("valor_liquido", "sum"),
            valor_bruto=("valor_bruto", "sum"),
            desconto=("desconto_item", "sum"),
            qtd=("qtd", "sum"),
            produtos=("produto", "nunique"),
            cfops=("cfop", lambda s: ", ".join(sorted({str(x) for x in s if str(x).strip()}))),
        )
        .reset_index()
    )
    base = n.drop_duplicates("numero")[
        ["numero", "data", "destinatario", "documento_destinatario",
         "cidade_dest", "uf_dest", "frete", "valor_total"]
    ].rename(columns={"valor_total": "valor_nf"})
    docs = docs.merge(base, on="numero", how="left")
    docs["destinatario"] = docs["destinatario"].fillna("N/I").replace("", "N/I")
    docs["uf_dest"] = docs["uf_dest"].fillna("N/I").replace("", "N/I")
    docs["cidade_dest"] = docs["cidade_dest"].fillna("N/I").replace("", "N/I")

    # Faturamento = valor COBRADO (vNF - itens bonificados da nota), igual aos
    # boletos e à página principal (definição do usuário, 09/11).
    vendas_n = notas_de_venda(n, i)
    comp = composicao_faturamento(vendas_n, i)
    cobrado = valor_cobrado_por_nota(vendas_n, i)
    docs["valor_cobrado"] = docs["numero"].map(cobrado).fillna(docs["valor_nf"])
    fat = docs["valor_cobrado"].sum()
    bruto = comp["bruto"]
    desc = comp["descontos"]
    qtd_notas = docs["numero"].nunique()
    qtd_clientes = docs["destinatario"].nunique()
    ticket = fat / qtd_notas if qtd_notas else 0

    # --- comparação com o período anterior (mesma duração) ---
    dias = (pd.Timestamp(fim) - pd.Timestamp(inicio)).days + 1
    fim_ant = pd.Timestamp(inicio) - pd.Timedelta(days=1)
    ini_ant = fim_ant - pd.Timedelta(days=dias - 1)
    fat_ant = _faturamento_periodo(notas, itens, ini_ant, fim_ant, ufs, clientes)
    var = _variacao(fat, fat_ant)
    det_fat = f"{qtd_notas} notas"
    if var is not None:
        sinal = "+" if var >= 0 else ""
        det_fat = f"{sinal}{_p(var)}% vs período anterior"

    rel.kpis = [
        ("Faturamento (valor cobrado)", fat, "moeda", det_fat),
        ("Notas fiscais", qtd_notas, "int", f"{int(docs['produtos'].sum())} itens distintos"),
        ("Clientes", qtd_clientes, "int", f"{docs['uf_dest'].nunique()} UFs"),
        ("Ticket médio", ticket, "moeda", "por nota"),
        ("Valor bruto", bruto, "moeda", "antes dos descontos"),
        ("Descontos", desc, "moeda", f"{_p(_pct(desc, bruto))}% do bruto"),
        ("Frete cobrado nas NFs", docs["frete"].fillna(0).sum(), "moeda", "campo frete da NF-e"),
    ]

    # --- por tipo de operação (todas as operações do período) ---
    ops = (
        i.groupby("tipo_operacao")
        .agg(notas=("numero", "nunique"), valor=("valor_liquido", "sum"))
        .reset_index()
    )
    ordem = list(NOMES_OPERACAO)
    ops["_o"] = ops["tipo_operacao"].map(lambda x: ordem.index(x) if x in ordem else 99)
    ops = ops.sort_values("_o")
    ops["Operação"] = ops["tipo_operacao"].map(lambda x: NOMES_OPERACAO.get(x, x))
    ops = ops.rename(columns={"notas": "Notas", "valor": "Valor líquido"})[
        ["Operação", "Notas", "Valor líquido"]
    ]

    # --- evolução mensal ---
    docs_dt = docs.dropna(subset=["data"]).copy()
    docs_dt["periodo"] = docs_dt["data"].dt.to_period("M")
    mensal = (
        docs_dt.groupby("periodo")
        .agg(Notas=("numero", "nunique"), Faturamento=("valor_cobrado", "sum"))
        .reset_index()
        .sort_values("periodo")
    )
    mensal["Ticket médio"] = mensal["Faturamento"] / mensal["Notas"].replace(0, np.nan)
    mensal["Var. %"] = mensal["Faturamento"].pct_change() * 100
    mensal["Mês"] = mensal["periodo"].dt.strftime("%m/%Y")
    mensal = mensal[["Mês", "Notas", "Faturamento", "Ticket médio", "Var. %"]]

    # --- top clientes ---
    clientes_df = (
        docs.groupby("destinatario")
        .agg(UF=("uf_dest", "first"), Notas=("numero", "nunique"),
             Faturamento=("valor_cobrado", "sum"))
        .reset_index()
        .sort_values("Faturamento", ascending=False)
        .rename(columns={"destinatario": "Cliente"})
    )
    clientes_df["% do total"] = clientes_df["Faturamento"] / fat * 100 if fat else 0

    # --- por UF ---
    uf_df = (
        docs.groupby("uf_dest")
        .agg(Notas=("numero", "nunique"), Clientes=("destinatario", "nunique"),
             Faturamento=("valor_cobrado", "sum"))
        .reset_index()
        .sort_values("Faturamento", ascending=False)
        .rename(columns={"uf_dest": "UF"})
    )
    uf_df["Ticket médio"] = uf_df["Faturamento"] / uf_df["Notas"].replace(0, np.nan)
    uf_df["% do total"] = uf_df["Faturamento"] / fat * 100 if fat else 0

    # --- por cidade ---
    cid_df = (
        docs.groupby(["cidade_dest", "uf_dest"])
        .agg(Notas=("numero", "nunique"), Faturamento=("valor_cobrado", "sum"))
        .reset_index()
        .sort_values("Faturamento", ascending=False)
        .rename(columns={"cidade_dest": "Cidade", "uf_dest": "UF"})
    )
    cid_df["% do total"] = cid_df["Faturamento"] / fat * 100 if fat else 0

    # --- top produtos ---
    prod_df = (
        iv.groupby("produto")
        .agg(Quantidade=("qtd", "sum"), Faturamento=("valor_liquido", "sum"),
             Notas=("numero", "nunique"))
        .reset_index()
        .sort_values("Faturamento", ascending=False)
        .rename(columns={"produto": "Produto"})
    )
    total_itens = iv["valor_liquido"].sum()
    prod_df["% do total"] = prod_df["Faturamento"] / total_itens * 100 if total_itens else 0

    # --- CFOP ---
    cfop_df = (
        iv.assign(cfop=iv["cfop"].fillna("N/I").astype(str))
        .groupby("cfop")
        .agg(Notas=("numero", "nunique"), Faturamento=("valor_liquido", "sum"))
        .reset_index()
        .sort_values("Faturamento", ascending=False)
        .rename(columns={"cfop": "CFOP"})
    )
    cfop_df["% do total"] = cfop_df["Faturamento"] / total_itens * 100 if total_itens else 0

    # --- detalhe (só Excel) ---
    detalhe = docs.sort_values(["data", "numero"], ascending=[False, False])[
        ["numero", "data", "destinatario", "documento_destinatario", "cidade_dest",
         "uf_dest", "cfops", "produtos", "qtd", "valor_bruto", "desconto",
         "valor_liquido", "frete", "valor_nf", "valor_cobrado"]
    ].rename(columns={
        "numero": "Nota", "data": "Data", "destinatario": "Cliente",
        "documento_destinatario": "Documento", "cidade_dest": "Cidade",
        "uf_dest": "UF", "cfops": "CFOPs", "produtos": "Produtos",
        "qtd": "Quantidade", "valor_bruto": "Valor bruto", "desconto": "Desconto",
        "valor_liquido": "Valor líquido (itens de venda)", "frete": "Frete NF",
        "valor_nf": "Valor da NF", "valor_cobrado": "Valor cobrado",
    })

    # --- destaques automáticos ---
    d = rel.destaques
    d.append(
        f"Faturamento de {moeda(fat)} (valor cobrado) em {qtd_notas} notas, "
        f"para {qtd_clientes} clientes (ticket médio de {moeda(ticket)})."
    )
    if var is not None:
        sentido = "acima" if var >= 0 else "abaixo"
        d.append(
            f"{_p(abs(var))}% {sentido} do período anterior equivalente "
            f"({moeda(fat_ant)})."
        )
    top = clientes_df.iloc[0]
    d.append(
        f"Maior cliente: {top['Cliente']} com {moeda(top['Faturamento'])} "
        f"({_p(top['% do total'])}% do faturamento)."
    )
    if len(clientes_df) >= 5:
        conc = clientes_df["% do total"].head(5).sum()
        d.append(f"Os 5 maiores clientes concentram {_p(conc)}% do faturamento.")
    topuf = uf_df.iloc[0]
    d.append(
        f"UF líder: {topuf['UF']} ({_p(topuf['% do total'])}% do faturamento, "
        f"{moeda(topuf['Faturamento'])})."
    )
    if len(mensal) > 1:
        melhor = mensal.loc[mensal["Faturamento"].idxmax()]
        d.append(f"Melhor mês: {melhor['Mês']} com {moeda(melhor['Faturamento'])}.")
    topprod = prod_df.iloc[0]
    d.append(
        f"Produto com maior faturamento: {topprod['Produto']} "
        f"({moeda(topprod['Faturamento'])}, {_p(topprod['% do total'])}% do total)."
    )
    if desc > 0:
        d.append(f"Descontos concedidos somam {moeda(desc)} ({_p(_pct(desc, bruto))}% do valor bruto).")

    f_moeda = {"Faturamento": "moeda", "Ticket médio": "moeda", "% do total": "pct",
               "Notas": "int", "Clientes": "int"}
    composicao = pd.DataFrame(comp["linhas"], columns=["Etapa", "Valor"])
    rel.tabelas = [
        Tabela("Composição", composicao, {"Valor": "moeda"}, pdf_linhas=None),
        Tabela("Por operação", ops, {"Valor líquido": "moeda", "Notas": "int"}, pdf_linhas=None),
        Tabela("Evolução mensal", mensal,
               {**f_moeda, "Var. %": "pct"},
               grafico=("coluna", "Mês", "Faturamento"), pdf_linhas=None),
        Tabela("Top clientes", clientes_df, f_moeda,
               grafico=("barra", "Cliente", "Faturamento"), pdf_linhas=15),
        Tabela("Por UF", uf_df, f_moeda,
               grafico=("barra", "UF", "Faturamento"), pdf_linhas=15, pdf_grafico=False),
        Tabela("Top cidades", cid_df, f_moeda, pdf_linhas=10),
        Tabela("Top produtos", prod_df,
               {**f_moeda, "Quantidade": "num"},
               grafico=("barra", "Produto", "Faturamento"), pdf_linhas=15, pdf_grafico=False),
        Tabela("CFOP", cfop_df, f_moeda, pdf_linhas=10),
        Tabela("Notas", detalhe,
               {"Data": "data", "Quantidade": "num", "Valor bruto": "moeda",
                "Desconto": "moeda", "Valor líquido (itens de venda)": "moeda",
                "Frete NF": "moeda", "Valor da NF": "moeda", "Valor cobrado": "moeda", "Produtos": "int"},
               pdf_linhas=None, detalhe=True),
    ]
    from . import analise_relatorio
    rel.analises = analise_relatorio.vendas(rel)
    return rel


# =========================================================
# FRETES
# =========================================================

COLUNAS_FRETE = ["ANO", "MÊS", "REGIAO", "TRANSPORTADORA", "ESTADO",
                 "CLIENTE", "CIDADE", "NF", "VOLUME DO FRETE", "VALOR DO FRETE"]

_CANDIDATAS_DATA = {"DATA", "DATA EMISSAO", "DATA EMISSÃO", "DATA NF", "DATA DA NF",
                    "EMISSAO", "EMISSÃO", "DATA DE EMISSAO", "DATA DE EMISSÃO"}


def _chave_nf(serie):
    return (
        serie.astype(str).str.strip()
        .str.replace(r"\.0+$", "", regex=True)
        .str.lstrip("0")
        .replace({"nan": np.nan, "None": np.nan, "": np.nan})
    )


def _mes_num(valor):
    if valor is None or (not isinstance(valor, str) and pd.isna(valor)):
        return None
    if isinstance(valor, (int, float, np.integer, np.floating)):
        m = int(valor)
        return m if 1 <= m <= 12 else None
    txt = unicodedata.normalize("NFKD", str(valor)).encode("ascii", "ignore").decode().upper().strip()
    if txt.isdigit():
        m = int(txt)
        return m if 1 <= m <= 12 else None
    return MESES_ABREV.get(txt[:3])


def preparar_fretes(df_fretes, notas=None):
    """
    Normaliza a planilha de fretes e cria as colunas de data de referência.

    A planilha só traz ANO e MÊS. Para o filtro por data usamos, em ordem:
      1. uma coluna de data da própria planilha (se existir);
      2. a data de emissão da NF-e, cruzando NF com o banco de notas;
      3. o mês/ano (a linha entra se o mês tocar o período filtrado).
    """
    df = df_fretes.copy()
    df.columns = [str(c).strip() for c in df.columns]

    for col in COLUNAS_FRETE:
        if col not in df.columns:
            df[col] = np.nan

    df["_valor"] = _num(df["VALOR DO FRETE"])
    df["_vol"] = _num(df["VOLUME DO FRETE"])
    df["_nf"] = _chave_nf(df["NF"])

    inicio = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns]")
    fim = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns]")
    origem = pd.Series("", index=df.index, dtype=object)

    # 1) coluna de data na planilha
    col_data = next((c for c in df.columns if c.upper() in _CANDIDATAS_DATA), None)
    if col_data:
        d = pd.to_datetime(df[col_data], errors="coerce", dayfirst=True)
        ok = d.notna()
        inicio[ok] = d[ok]
        fim[ok] = d[ok]
        origem[ok] = "data da planilha"

    # 2) data da NF-e via cruzamento
    if notas is not None and not notas.empty:
        nn = _normalizar_notas(notas)
        nn["_nf"] = _chave_nf(nn["numero"])
        mapa = nn.dropna(subset=["_nf", "data"]).groupby("_nf")["data"].min()
        d = df["_nf"].map(mapa)
        ok = d.notna() & inicio.isna()
        inicio[ok] = d[ok]
        fim[ok] = d[ok]
        origem[ok] = "data da NF-e"

    # 3) mês/ano
    ano = pd.to_numeric(df["ANO"], errors="coerce")
    mes = df["MÊS"].map(_mes_num)
    ok = inicio.isna() & ano.notna() & mes.notna()
    if ok.any():
        ini_mes = pd.to_datetime(
            {"year": ano[ok].astype(int), "month": mes[ok].astype(int), "day": 1}
        )
        inicio[ok] = ini_mes
        fim[ok] = ini_mes + pd.offsets.MonthEnd(0)
        origem[ok] = "mês/ano"

    df["_ini"] = inicio
    df["_fim"] = fim
    df["_origem"] = origem.replace("", "sem data")

    for col in ("REGIAO", "TRANSPORTADORA", "ESTADO", "CLIENTE", "CIDADE"):
        df[col] = df[col].fillna("N/I").astype(str).str.strip().replace("", "N/I")
    return df


def filtrar_fretes(df, inicio, fim, regioes=None, ufs=None, transportadoras=None):
    """Aplica período + filtros. Retorna (df_filtrado, qtd_sem_data)."""
    sem_data = int(df["_ini"].isna().sum())
    ini = pd.Timestamp(inicio)
    fim_ts = pd.Timestamp(fim) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    f = df[df["_ini"].notna() & (df["_ini"] <= fim_ts) & (df["_fim"] >= ini)]
    if regioes:
        f = f[f["REGIAO"].isin(regioes)]
    if ufs:
        f = f[f["ESTADO"].isin(ufs)]
    if transportadoras:
        f = f[f["TRANSPORTADORA"].isin(transportadoras)]
    return f, sem_data


def filtrar_fretes_globais(df, notas_todas, notas_filtradas, inicio, fim,
                           ufs=None, clientes=None):
    """
    Aplica aos fretes os mesmos filtros globais do dashboard (período, UF,
    mês, cliente, produto).

    - Fretes cuja NF existe no banco: valem os filtros aplicados às notas.
    - Fretes sem NF correspondente: período + UF + cliente pelas colunas da planilha.
    """
    todas = set(_chave_nf(notas_todas["numero"]).dropna())
    filtradas = set(_chave_nf(notas_filtradas["numero"]).dropna())

    casou = df["_nf"].isin(todas)
    por_nf = df[casou & df["_nf"].isin(filtradas)]

    sem_nf, _ = filtrar_fretes(df[~casou], inicio, fim)
    if ufs:
        sem_nf = sem_nf[sem_nf["ESTADO"].isin(ufs)]
    if clientes:
        sem_nf = sem_nf[sem_nf["CLIENTE"].isin(clientes)]

    return pd.concat([por_nf, sem_nf]).sort_index()


def _agrupar_frete(df, col, rotulo, total):
    g = (
        df.groupby(col)
        .agg(nfs=("_nf", "nunique"), volume=("_vol", "sum"), frete=("_valor", "sum"))
        .reset_index()
        .sort_values("frete", ascending=False)
    )
    g["frete_medio"] = g["frete"] / g["nfs"].replace(0, np.nan)
    g["custo_caixa"] = g["frete"] / g["volume"].replace(0, np.nan)
    g["part"] = g["frete"] / total * 100 if total else 0
    return g.rename(columns={
        col: rotulo, "nfs": "NFs", "volume": "Volume", "frete": "Frete",
        "frete_medio": "Frete médio/NF", "custo_caixa": "Custo/caixa", "part": "% do frete",
    })


def montar_fretes(df_prep, inicio, fim, faturamento=None, regioes=None, ufs=None,
                  transportadoras=None):
    """
    df_prep: saída de preparar_fretes().
    faturamento: faturamento líquido de vendas do mesmo período (para % frete/venda).
    """
    f, sem_data = filtrar_fretes(df_prep, inicio, fim, regioes, ufs, transportadoras)

    rel = Relatorio(prefixo="Fretes", titulo="Fretes")
    if sem_data:
        rel.avisos.append(f"{sem_data} registro(s) de frete sem ANO/MÊS válidos foram ignorados.")
    if f.empty:
        rel.vazio = True
        return rel

    origens = f["_origem"].value_counts()
    if (origens.get("mês/ano", 0)) > 0:
        rel.avisos.append(
            "Parte dos fretes não tem data exata (só mês/ano); "
            "esses registros entram quando o mês toca o período escolhido."
        )

    total = f["_valor"].sum()
    nfs = f["_nf"].nunique()
    vol = f["_vol"].sum()
    medio = total / nfs if nfs else 0
    caixa = total / vol if vol else 0

    rel.kpis = [
        ("Valor total de frete", total, "moeda", f"{len(f)} lançamentos"),
        ("NFs com frete", nfs, "int", f"{f['TRANSPORTADORA'].nunique()} transportadoras"),
        ("Volume total", vol, "int", "caixas/volumes"),
        ("Frete médio por NF", medio, "moeda", ""),
        ("Custo por caixa", caixa, "moeda", ""),
    ]
    if faturamento:
        rel.kpis.append((
            "Frete / Faturamento", _pct(total, faturamento), "pct",
            f"sobre {moeda(faturamento)} de vendas",
        ))

    transp = _agrupar_frete(f, "TRANSPORTADORA", "Transportadora", total)
    regiao = _agrupar_frete(f, "REGIAO", "Região", total)
    uf = _agrupar_frete(f, "ESTADO", "UF", total)
    cli = _agrupar_frete(f, "CLIENTE", "Cliente", total)
    cid = (
        f.groupby(["CIDADE", "ESTADO"])
        .agg(nfs=("_nf", "nunique"), volume=("_vol", "sum"), frete=("_valor", "sum"))
        .reset_index()
        .sort_values("frete", ascending=False)
        .rename(columns={"CIDADE": "Cidade", "ESTADO": "UF", "nfs": "NFs",
                         "volume": "Volume", "frete": "Frete"})
    )
    cid["Custo/caixa"] = cid["Frete"] / cid["Volume"].replace(0, np.nan)
    cid["% do frete"] = cid["Frete"] / total * 100 if total else 0

    f_dt = f.assign(periodo=f["_ini"].dt.to_period("M"))
    mensal = (
        f_dt.groupby("periodo")
        .agg(nfs=("_nf", "nunique"), volume=("_vol", "sum"), frete=("_valor", "sum"))
        .reset_index()
        .sort_values("periodo")
    )
    mensal["Custo/caixa"] = mensal["frete"] / mensal["volume"].replace(0, np.nan)
    mensal["Var. %"] = mensal["frete"].pct_change() * 100
    mensal["Mês"] = mensal["periodo"].dt.strftime("%m/%Y")
    mensal = mensal.rename(columns={"nfs": "NFs", "volume": "Volume", "frete": "Frete"})[
        ["Mês", "NFs", "Volume", "Frete", "Custo/caixa", "Var. %"]
    ]

    # detalhe: colunas originais + data de referência
    originais = [c for c in COLUNAS_FRETE if c in f.columns]
    extras = [c for c in f.columns if not c.startswith("_") and c not in originais]
    detalhe = f[originais + extras].copy()
    detalhe.insert(0, "Data ref.", f["_ini"])
    detalhe["Origem da data"] = f["_origem"]
    detalhe["VALOR DO FRETE"] = f["_valor"]
    detalhe["VOLUME DO FRETE"] = f["_vol"]
    detalhe = detalhe.sort_values("Data ref.", ascending=False)

    # destaques
    d = rel.destaques
    txt = f"Frete total de {moeda(total)} em {nfs} NFs ({formatar_valor(vol, 'int')} volumes)"
    if faturamento:
        txt += f" — {_p(_pct(total, faturamento))}% do faturamento de vendas no período"
    d.append(txt + ".")
    t0 = transp.iloc[0]
    d.append(
        f"Transportadora com maior gasto: {t0['Transportadora']} "
        f"({moeda(t0['Frete'])}, {_p(t0['% do frete'])}% do frete)."
    )
    com_vol = transp[transp["Custo/caixa"].notna() & (transp["NFs"] >= 1)]
    if len(com_vol) >= 2:
        cara = com_vol.sort_values("Custo/caixa", ascending=False).iloc[0]
        barata = com_vol.sort_values("Custo/caixa").iloc[0]
        d.append(
            f"Custo por caixa: mais caro com {cara['Transportadora']} ({moeda(cara['Custo/caixa'])}), "
            f"mais barato com {barata['Transportadora']} ({moeda(barata['Custo/caixa'])})."
        )
    u0 = uf.iloc[0]
    d.append(
        f"UF com maior frete: {u0['UF']} ({moeda(u0['Frete'])}, {_p(u0['% do frete'])}%)."
    )
    c0 = cli.iloc[0]
    d.append(f"Cliente com maior frete: {c0['Cliente']} ({moeda(c0['Frete'])}).")
    if len(mensal) > 1:
        pico = mensal.loc[mensal["Frete"].idxmax()]
        d.append(f"Mês de maior gasto com frete: {pico['Mês']} ({moeda(pico['Frete'])}).")

    base = {"NFs": "int", "Volume": "int", "Frete": "moeda", "Frete médio/NF": "moeda",
            "Custo/caixa": "moeda", "% do frete": "pct"}
    rel.tabelas = [
        Tabela("Por transportadora", transp, base,
               grafico=("barra", "Transportadora", "Frete"), pdf_linhas=15),
        Tabela("Evolução mensal", mensal, {**base, "Var. %": "pct"},
               grafico=("coluna", "Mês", "Frete"), pdf_linhas=None),
        Tabela("Por região", regiao, base,
               grafico=("barra", "Região", "Frete"), pdf_linhas=None),
        Tabela("Por UF", uf, base, grafico=("barra", "UF", "Frete"), pdf_linhas=15, pdf_grafico=False),
        Tabela("Top clientes", cli, base,
               grafico=("barra", "Cliente", "Frete"), pdf_linhas=15, pdf_grafico=False),
        Tabela("Top cidades", cid, base, pdf_linhas=10),
        Tabela("Detalhe", detalhe,
               {"Data ref.": "data", "VALOR DO FRETE": "moeda", "VOLUME DO FRETE": "num"},
               pdf_linhas=None, detalhe=True),
    ]
    from . import analise_relatorio
    rel.analises = analise_relatorio.fretes(rel)
    return rel


# =========================================================
# SELEÇÃO DE CONTEÚDO (resumido / completo / personalizado)
# =========================================================

OPCAO_KPIS = "Indicadores (KPIs)"
OPCAO_DESTAQUES = "Destaques automáticos"

# nomes das tabelas de cada relatório, na ordem em que aparecem
TABELAS_DISPONIVEIS = {
    "Vendas": ["Por operação", "Evolução mensal", "Top clientes", "Por UF",
               "Top cidades", "Top produtos", "CFOP", "Notas"],
    "Fretes": ["Por transportadora", "Evolução mensal", "Por região", "Por UF",
               "Top clientes", "Top cidades", "Detalhe"],
    # 26/11: relatório de logística (utils/relatorio_logistica.py)
    "Logística": ["Por dia", "Por conferente", "Por transporte", "Romaneios por transportadora", "Saídas por dia",
                  "Nosso carro por motorista", "Nosso carro por veículo", "Canhotos do nosso carro",
                  "Fretes por transportadora", "Pedidos parados", "Pedidos", "Entregas"],
}
# tabelas que são listagem nota a nota (só vão para o Excel)
TABELAS_DETALHE = {"Notas", "Detalhe", "Pedidos", "Entregas"}

# conteúdo do relatório resumido
RESUMIDO_TABELAS = {
    "Vendas": ["Evolução mensal", "Top clientes"],
    "Fretes": ["Por transportadora", "Evolução mensal"],
    "Logística": ["Por dia", "Por conferente", "Nosso carro por motorista", "Fretes por transportadora"],
}
RESUMIDO_TOP_N = 5


def rotulo_opcao(prefixo, nome):
    """Rótulo amigável (usado na tela) para uma tabela."""
    if nome in TABELAS_DETALHE:
        return f"{nome} - detalhamento linha a linha (só no Excel)"
    return nome


def selecao_padrao_resumido(prefixo):
    return [OPCAO_KPIS, OPCAO_DESTAQUES] + RESUMIDO_TABELAS.get(prefixo, [])


def selecao_completa(prefixo):
    return [OPCAO_KPIS, OPCAO_DESTAQUES] + TABELAS_DISPONIVEIS.get(prefixo, [])


def filtrar_relatorio(relatorio, selecao, top_n=None):
    """
    Devolve uma cópia do relatório apenas com o conteúdo escolhido.

    selecao: lista com OPCAO_KPIS, OPCAO_DESTAQUES e/ou nomes de tabelas.
    top_n:   limita rankings (top clientes, top UFs...) às N primeiras linhas;
             evolução mensal, por operação, por região e detalhes não são cortados.
    """
    escolhidas = set(selecao)
    tabelas = []
    for t in relatorio.tabelas:
        if t.nome not in escolhidas:
            continue
        if top_n and not t.detalhe and t.pdf_linhas is not None:
            t = Tabela(
                nome=t.nome, df=t.df.head(top_n), fmt=t.fmt, grafico=t.grafico,
                pdf_linhas=None, detalhe=t.detalhe, pdf_grafico=t.pdf_grafico,
            )
        tabelas.append(t)
    return Relatorio(
        prefixo=relatorio.prefixo, titulo=relatorio.titulo, kpis=relatorio.kpis,
        destaques=relatorio.destaques, tabelas=tabelas, vazio=relatorio.vazio,
        avisos=relatorio.avisos, analises=relatorio.analises,
        mostrar_kpis=OPCAO_KPIS in escolhidas,
        mostrar_destaques=OPCAO_DESTAQUES in escolhidas,
    )


def tem_conteudo(relatorios):
    """True se há algo a exibir/exportar nos relatórios já filtrados."""
    return any(
        not r.vazio and (r.mostrar_kpis or r.mostrar_destaques or r.tabelas)
        for r in relatorios
    )


# =========================================================
# EXCEL
# =========================================================

_FMT_EXCEL = {
    "moeda": '"R$" #,##0.00',
    "int": "#,##0",
    "num": "#,##0.00",
    "pct": '0.0"%"',
    "data": "dd/mm/yyyy",
    "datahora": "dd/mm/yyyy hh:mm",     # 25/11: exportação da separação e dos romaneios
}

# 26/11 (usuário): identidade visual do portal (azul-marinho e ciano Nexo Ops, tema claro) no lugar do azul. COR_ESCURA = cabeçalhos e
# títulos (azul-marinho, o branco fica legível em cima), COR_CLARA = fundo das linhas alternadas e dos cards,
# COR_BARRA = barras dos gráficos (o azul-marinho e ciano do portal, #0B7383).
COR_ESCURA = "142B4A"
COR_CLARA = "E6F6F9"
COR_BARRA = "168FA0"


def _py(v):
    """Converte para tipo nativo aceito pelo openpyxl (NaN/NaT -> None)."""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if isinstance(v, np.generic):
        return v.item()
    return v


def _nome_aba(nome, usados):
    limpo = re.sub(r"[\[\]\:\*\?\/\\]", "-", nome)[:31]
    base, k = limpo, 2
    while limpo.lower() in usados:
        sufixo = f" {k}"
        limpo = base[: 31 - len(sufixo)] + sufixo
        k += 1
    usados.add(limpo.lower())
    return limpo


def _escrever_tabela(ws, tabela):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    df = tabela.df
    cab_font = Font(bold=True, color="FFFFFF")
    cab_fill = PatternFill("solid", fgColor=COR_ESCURA)

    for j, col in enumerate(df.columns, start=1):
        c = ws.cell(row=1, column=j, value=str(col))
        c.font, c.fill = cab_font, cab_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for r, linha in enumerate(df.itertuples(index=False), start=2):
        for j, (col, valor) in enumerate(zip(df.columns, linha), start=1):
            c = ws.cell(row=r, column=j, value=_py(valor))
            formato = _FMT_EXCEL.get(tabela.fmt.get(col))
            if formato:
                c.number_format = formato

    for j, col in enumerate(df.columns, start=1):
        amostra = df[col].head(200).map(
            lambda v: formatar_valor(v, tabela.fmt.get(col)) if tabela.fmt.get(col) else str(v)
        )
        larg = max([len(str(col))] + [len(x) for x in amostra]) + 3
        ws.column_dimensions[get_column_letter(j)].width = min(max(larg, 10), 48)

    ws.freeze_panes = "A2"
    if len(df) > 0:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(df.columns))}{len(df) + 1}"
    ws.row_dimensions[1].height = 22


def _adicionar_grafico(ws, tabela):
    from openpyxl.chart import BarChart, Reference

    tipo, col_cat, col_val = tabela.grafico
    cols = list(tabela.df.columns)
    if col_cat not in cols or col_val not in cols or tabela.df.empty:
        return
    n = min(len(tabela.df), 12 if tipo == "coluna" else 10) if tipo == "barra" else len(tabela.df)
    if tipo == "coluna":
        n = min(len(tabela.df), 36)
    c_cat, c_val = cols.index(col_cat) + 1, cols.index(col_val) + 1

    ch = BarChart()
    ch.type = "bar" if tipo == "barra" else "col"
    ch.style = 10
    ch.title = f"{col_val} por {col_cat}".replace("Faturamento por Mês", "Faturamento mensal")
    ch.legend = None
    ch.add_data(Reference(ws, min_col=c_val, min_row=1, max_row=n + 1), titles_from_data=True)
    try:                                   # 26/11: barras no azul-marinho e ciano do portal (antes, azul do estilo do Excel)
        ch.series[0].graphicalProperties.solidFill = COR_BARRA
        ch.series[0].graphicalProperties.line.solidFill = COR_BARRA
    except (AttributeError, IndexError):
        pass
    ch.set_categories(Reference(ws, min_col=c_cat, min_row=2, max_row=n + 1))
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    if tipo == "barra":
        ch.x_axis.scaling.orientation = "maxMin"
    ch.height, ch.width = 9, 20
    ws.add_chart(ch, f"{chr(ord('A') + min(len(cols), 20) + 1)}2")


def gerar_excel(relatorios, titulo, periodo_txt, filtros_txt=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    usados = {"resumo"}

    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=16, color=COR_ESCURA)
    ws["A2"] = f"Período: {periodo_txt}"
    ws["A3"] = f"Gerado em: {datetime.now():%d/%m/%Y %H:%M}"
    ws["A4"] = f"Filtros: {filtros_txt or 'nenhum filtro adicional'}"
    for r in (2, 3, 4):
        ws[f"A{r}"].font = Font(color="555555")

    linha = 6
    secao_fill = PatternFill("solid", fgColor=COR_ESCURA)
    for rel in relatorios:
        ws.cell(row=linha, column=1, value=rel.titulo.upper())
        for c in range(1, 4):
            ws.cell(row=linha, column=c).fill = secao_fill
            ws.cell(row=linha, column=c).font = Font(bold=True, color="FFFFFF")
        linha += 1

        if rel.vazio:
            ws.cell(row=linha, column=1, value="Sem dados para o período/filtros selecionados.")
            linha += 2
            continue

        for rotulo, valor, tipo, detalhe in (rel.kpis if rel.mostrar_kpis else []):
            ws.cell(row=linha, column=1, value=rotulo).font = Font(bold=True)
            c = ws.cell(row=linha, column=2, value=_py(valor))
            c.alignment = Alignment(horizontal="right")
            if _FMT_EXCEL.get(tipo):
                c.number_format = _FMT_EXCEL[tipo]
            ws.cell(row=linha, column=3, value=detalhe).font = Font(color="777777")
            for col in (1, 2, 3):
                ws.cell(row=linha, column=col).fill = PatternFill("solid", fgColor=COR_CLARA)
            linha += 1

        linha += 1
        if rel.mostrar_destaques:
            ws.cell(row=linha, column=1, value="Destaques").font = Font(bold=True, color=COR_ESCURA)
            linha += 1
            for texto in rel.destaques:
                ws.cell(row=linha, column=1, value=f"• {texto}")
                linha += 1
        for aviso in rel.avisos:
            ws.cell(row=linha, column=1, value=f"Atenção: {aviso}").font = Font(italic=True, color="B45309")
            linha += 1
        if rel.mostrar_destaques and rel.analises:
            linha += 1
            ws.cell(row=linha, column=1, value="Análise e sugestões").font = Font(bold=True, color=COR_ESCURA)
            linha += 1
            for texto in rel.analises:
                ws.cell(row=linha, column=1, value=f"• {texto}")
                linha += 1
        linha += 1

    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 42
    ws.sheet_view.showGridLines = False

    for rel in relatorios:
        if rel.vazio:
            continue
        for tabela in rel.tabelas:
            if tabela.df.empty:
                continue
            nome = f"{rel.prefixo} - {tabela.nome}"
            aba = wb.create_sheet(_nome_aba(nome, usados))
            _escrever_tabela(aba, tabela)
            if tabela.grafico:
                _adicionar_grafico(aba, tabela)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# =========================================================
# PDF
# =========================================================

def gerar_pdf(relatorios, titulo, periodo_txt, filtros_txt=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    azul = colors.HexColor("#" + COR_ESCURA)
    azul_claro = colors.HexColor("#" + COR_CLARA)
    cinza = colors.HexColor("#6B7280")

    base = getSampleStyleSheet()
    s_titulo = ParagraphStyle("t", parent=base["Title"], fontSize=20, textColor=azul,
                              alignment=0, spaceAfter=2)
    s_sub = ParagraphStyle("s", parent=base["Normal"], fontSize=9, textColor=cinza, leading=12)
    s_h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=12, textColor=azul,
                          spaceBefore=12, spaceAfter=4, keepWithNext=1)
    s_txt = ParagraphStyle("p", parent=base["Normal"], fontSize=9, leading=12.5)
    s_aviso = ParagraphStyle("a", parent=s_txt, textColor=colors.HexColor("#B45309"), fontSize=8)
    s_cel = ParagraphStyle("c", parent=base["Normal"], fontSize=7.5, leading=9)
    s_cel_d = ParagraphStyle("cd", parent=s_cel, alignment=2)
    s_kl = ParagraphStyle("kl", parent=base["Normal"], fontSize=7.5, textColor=cinza, leading=9)
    s_kv = ParagraphStyle("kv", parent=base["Normal"], fontSize=14, textColor=azul,
                          leading=17, fontName="Helvetica-Bold")
    s_kd = ParagraphStyle("kd", parent=base["Normal"], fontSize=7, textColor=cinza, leading=9)

    def esc(t):
        return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def cabecalho_rodape(canvas, doc_):
        canvas.saveState()
        w, h = landscape(A4)
        canvas.setFillColor(azul)
        canvas.rect(0, h - 22, w, 22, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(28, h - 15, titulo)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(w - 28, h - 15, periodo_txt)
        canvas.setFillColor(cinza)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(28, 18, f"Gerado em {datetime.now():%d/%m/%Y %H:%M}")
        canvas.drawRightString(w - 28, 18, f"Página {doc_.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4), leftMargin=28, rightMargin=28,
        topMargin=40, bottomMargin=32, title=titulo, author="Análise Faturamento",
    )
    largura = landscape(A4)[0] - 56
    story = []

    story.append(Paragraph(esc(titulo), s_titulo))
    story.append(Paragraph(f"Período: <b>{esc(periodo_txt)}</b>", s_sub))
    story.append(Paragraph(f"Filtros: {esc(filtros_txt or 'nenhum filtro adicional')}", s_sub))
    story.append(Spacer(1, 6))

    for idx, rel in enumerate(relatorios):
        if idx > 0:
            story.append(PageBreak())
        story.append(Paragraph(esc(rel.titulo), s_h2))

        if rel.vazio:
            story.append(Paragraph("Sem dados para o período/filtros selecionados.", s_txt))
            continue

        # ---- KPIs em grade ----
        if rel.mostrar_kpis and rel.kpis:
            por_linha = 4
            celulas = []
            for rotulo, valor, tipo, detalhe in rel.kpis:
                celulas.append([
                    Paragraph(esc(rotulo.upper()), s_kl),
                    Paragraph(esc(formatar_valor(valor, tipo)), s_kv),
                    Paragraph(esc(detalhe), s_kd),
                ])
            while len(celulas) % por_linha:
                celulas.append("")
            linhas = [celulas[k:k + por_linha] for k in range(0, len(celulas), por_linha)]
            grade = Table(linhas, colWidths=[largura / por_linha] * por_linha)
            estilo_grade = [
                ("BACKGROUND", (c, r), (c, r), azul_claro)
                for r, linha_k in enumerate(linhas)
                for c, cel in enumerate(linha_k) if cel != ""
            ]
            grade.setStyle(TableStyle(estilo_grade + [
                ("INNERGRID", (0, 0), (-1, -1), 3, colors.white),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]))
            story.append(grade)

        # ---- Destaques ----
        if rel.mostrar_destaques and rel.destaques:
            story.append(Paragraph("Destaques", s_h2))
            for texto in rel.destaques:
                story.append(Paragraph(f"•&nbsp;&nbsp;{esc(texto)}", s_txt))
        for aviso in rel.avisos:
            story.append(Paragraph(f"Atenção: {esc(aviso)}", s_aviso))
        if rel.mostrar_destaques and rel.analises:
            story.append(Paragraph("Análise e sugestões", s_h2))
            for texto in rel.analises:
                story.append(Paragraph(f"•&nbsp;&nbsp;{esc(texto)}", s_txt))

        # ---- Tabelas ----
        for tabela in rel.tabelas:
            if tabela.detalhe or tabela.df.empty:
                continue
            story.append(Paragraph(esc(tabela.nome), s_h2))
            df = tabela.df if tabela.pdf_linhas is None else tabela.df.head(tabela.pdf_linhas)

            if tabela.grafico and tabela.pdf_grafico:
                desenho = _desenho_grafico(df, tabela, largura)
                if desenho is not None:
                    story.append(desenho)
                    story.append(Spacer(1, 4))

            cols = list(df.columns)
            dados = [[Paragraph(f"<b>{esc(c)}</b>", ParagraphStyle(
                "h", parent=s_cel, textColor=colors.white,
                alignment=0 if c not in tabela.fmt else 2)) for c in cols]]
            for linha in df.itertuples(index=False):
                dados.append([
                    Paragraph(
                        esc(formatar_valor(v, tabela.fmt.get(c)) if tabela.fmt.get(c) else
                            ("-" if (not isinstance(v, str) and pd.isna(v)) else v)),
                        s_cel_d if c in tabela.fmt else s_cel,
                    )
                    for c, v in zip(cols, linha)
                ])

            pesos = []
            for c in cols:
                if c in tabela.fmt:
                    pesos.append(1.0)
                else:
                    tam = df[c].astype(str).str.len().quantile(0.9) if len(df) else 10
                    pesos.append(min(max(tam / 10, 1.2), 4.0))
            tot = sum(pesos)
            larguras = [largura * p / tot for p in pesos]

            t = Table(dados, colWidths=larguras, repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), azul),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, azul_claro]),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#D1D5DB")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            story.append(t)
            if tabela.pdf_linhas is not None and len(tabela.df) > tabela.pdf_linhas:
                story.append(Paragraph(
                    f"Exibindo {tabela.pdf_linhas} de {len(tabela.df)} linhas. "
                    "Lista completa no arquivo Excel.", s_aviso))

        if any(t.detalhe for t in rel.tabelas):
            story.append(Spacer(1, 8))
            story.append(Paragraph(
                "O detalhamento nota a nota está disponível no arquivo Excel.", s_sub))

    doc.build(story, onFirstPage=cabecalho_rodape, onLaterPages=cabecalho_rodape)
    return buf.getvalue()


def _rotulo(valor, tipo=None):
    """Rótulo do eixo do gráfico: data sempre dd/mm/aaaa (26/11, usuário: saía 2026-11-23 00:00:00)."""
    import datetime as _dt
    if tipo in ("data", "datahora") or isinstance(valor, (pd.Timestamp, _dt.date)):
        try:
            return formatar_valor(valor, "datahora" if tipo == "datahora" else "data")
        except (TypeError, ValueError):
            pass
    return str(valor)


def _desenho_grafico(df, tabela, largura):
    from reportlab.graphics.charts.barcharts import HorizontalBarChart, VerticalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors

    tipo, col_cat, col_val = tabela.grafico
    if col_cat not in df.columns or col_val not in df.columns or df.empty:
        return None

    eh_moeda = tabela.fmt.get(col_val) == "moeda"
    cor = colors.HexColor("#" + COR_BARRA)
    valores = [float(v) if not pd.isna(v) else 0.0 for v in df[col_val]]
    rotulos = [_rotulo(x, tabela.fmt.get(col_cat)) for x in df[col_cat]]

    if tipo == "barra":
        n = min(len(valores), 10)
        valores, rotulos = valores[:n], [r[:34] + ("…" if len(r) > 34 else "") for r in rotulos[:n]]
        altura = 24 + n * 17
        d = Drawing(largura, altura)
        ch = HorizontalBarChart()
        ch.x, ch.y = 200, 8
        ch.width, ch.height = largura - 290, n * 17
        ch.data = [valores]
        ch.categoryAxis.categoryNames = rotulos
        ch.categoryAxis.reverseDirection = 1
        ch.categoryAxis.labels.fontSize = 7
        ch.categoryAxis.labels.fontName = "Helvetica"
        ch.categoryAxis.labels.boxAnchor = "e"
        ch.categoryAxis.labels.dx = -4
        ch.categoryAxis.strokeColor = colors.HexColor("#9CA3AF")
        ch.categoryAxis.visibleTicks = 0
        ch.valueAxis.visible = 0
        ch.valueAxis.valueMin = 0
        ch.valueAxis.valueMax = (max(valores) or 1) * 1.28
        ch.bars[0].fillColor = cor
        ch.bars[0].strokeColor = None
        ch.barWidth = 9
        ch.groupSpacing = 4
        ch.barLabelFormat = lambda v: _abreviar(v, eh_moeda)
        ch.barLabels.nudge = 22
        ch.barLabels.fontSize = 7
        ch.barLabels.fontName = "Helvetica"
        ch.barLabels.boxAnchor = "w"
        ch.barLabels.dx = -18
        d.add(ch)
        return d

    # colunas (evolução mensal)
    n = len(valores)
    d = Drawing(largura, 165)
    ch = VerticalBarChart()
    ch.x, ch.y = 50, 38
    ch.width, ch.height = largura - 70, 105
    ch.data = [valores]
    ch.categoryAxis.categoryNames = rotulos
    ch.categoryAxis.labels.fontSize = 7
    ch.categoryAxis.labels.fontName = "Helvetica"
    ch.valueAxis.labels.fontName = "Helvetica"
    if n > 8:
        ch.categoryAxis.labels.angle = 45
        ch.categoryAxis.labels.boxAnchor = "ne"
    ch.categoryAxis.strokeColor = colors.HexColor("#9CA3AF")
    ch.valueAxis.valueMin = 0
    ch.valueAxis.valueMax = (max(valores) or 1) * 1.2
    ch.valueAxis.labels.fontSize = 7
    ch.valueAxis.labelTextFormat = lambda v: _abreviar(v, False)
    ch.valueAxis.gridStrokeColor = colors.HexColor("#E5E7EB")
    ch.valueAxis.visibleGrid = 1
    ch.bars[0].fillColor = cor
    ch.bars[0].strokeColor = None
    ch.groupSpacing = 6
    if n <= 14:
        ch.barLabelFormat = lambda v: _abreviar(v, False)
        ch.barLabels.fontSize = 7
        ch.barLabels.fontName = "Helvetica"
        ch.barLabels.nudge = 7
    d.add(ch)
    return d


# =========================================================
# UTILIDADES DE PERÍODO / NOMES
# =========================================================

def periodo_texto(inicio, fim):
    return f"{pd.Timestamp(inicio):%d/%m/%Y} a {pd.Timestamp(fim):%d/%m/%Y}"


def nome_arquivo(prefixo, inicio, fim, extensao):
    return f"{prefixo}_{pd.Timestamp(inicio):%Y-%m-%d}_a_{pd.Timestamp(fim):%Y-%m-%d}.{extensao}"
