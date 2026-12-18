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
    "TROCA": "Devolução/Troca (não soma)",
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


def composicao_faturamento(notas_venda, itens, impostos=None, notas=None):
    """Caminho do valor bruto até o faturamento e a receita sem impostos.

    Definição do usuário (09/11, revisando a de 05/11): **faturamento = valor
    COBRADO** das notas de venda autorizadas = valor total da NF (vNF) menos os
    itens bonificados que vêm dentro dessas notas, que não entram no boleto
    (conferido no CNAB em 06/11). É o mesmo número na página principal, na
    página Vendas e nos relatórios.
    `itens`/`impostos` podem conter outras notas: só os das `notas_venda` contam.
    04/12: notas de DEVOLUÇÃO/TROCA (itens "TROCA", utils/trocas.py) não somam; com `notas` (as do período) a composição
    mostra a linha informativa com o valor delas (vNF), para quem lê o relatório entender a diferença.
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
    # 04/12: notas de devolução/troca do período (não somam no faturamento)
    nfs_troca = sorted(set(pd.to_numeric(itens.loc[itens["tipo_operacao"] == "TROCA", "numero"], errors="coerce")
                           .dropna().astype(int)))
    valor_troca = 0.0
    if nfs_troca:
        if notas is not None and not notas.empty:
            nn = pd.to_numeric(notas["numero"], errors="coerce")
            valor_troca = float(_num(notas.loc[nn.isin(nfs_troca), "valor_total"]).sum())
        else:
            valor_troca = float(_num(itens.loc[itens["tipo_operacao"] == "TROCA", "valor_liquido"]).sum())
        linhas.append((f"Informativo: devolução/troca, não soma (NF {', '.join(map(str, nfs_troca))})", valor_troca))
    resultado["troca"] = valor_troca
    resultado["troca_nfs"] = nfs_troca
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


def _cond_sem_codigo(cond):
    """Condição sem o código do Protheus ("040 - 30 +40 DDL" -> "30 +40 DDL"; 03/12, usuário)."""
    from .vendas_condicao import sem_codigo
    return sem_codigo(cond) if cond else cond


def montar_vendas(notas, itens, inicio, fim, ufs=None, clientes=None, condicoes_nf=None, codigos_sem_boleto=()):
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
    comp = composicao_faturamento(vendas_n, i, notas=n)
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
    # 10/12 (usuário): curva ABC dos clientes (A = até 80% do faturamento, B = até 95%, C = o resto)
    from . import curva_abc as ABC
    _abc = ABC.classificar(clientes_df, "Faturamento")
    res_abc_cli = ABC.resumo(_abc, "Faturamento")
    clientes_df = clientes_df.merge(_abc[["Cliente", "classe", "pct_acum"]], on="Cliente", how="left").rename(
        columns={"classe": "ABC", "pct_acum": "% acumulado"})
    clientes_df = clientes_df[["ABC", "Cliente", "UF", "Notas", "Faturamento", "% do total", "% acumulado"]]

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
    # 03/12 (usuário): condição de pagamento (do PDF do pedido ligado à NF), logo depois do cliente
    if condicoes_nf is not None:
        detalhe.insert(detalhe.columns.get_loc("Cliente") + 1, "Condição de pagamento",
                       [_cond_sem_codigo(condicoes_nf.get(int(n), "pedido não encontrado")) or "não lida"
                        for n in detalhe["Nota"]])

    # --- destaques automáticos ---
    d = rel.destaques
    d.append(
        f"Faturamento de {moeda(fat)} (valor cobrado) em {qtd_notas} notas, "
        f"para {qtd_clientes} clientes (ticket médio de {moeda(ticket)})."
    )
    if comp.get("troca"):       # 04/12 (usuário): deixar claro para quem lê que a nota de troca não soma
        rel.avisos.append(f"Devolução/Troca: {moeda(comp['troca'])} em nota(s) refeita(s) depois de uma devolução "
                          f"(NF {', '.join(map(str, comp['troca_nfs']))}) NÃO somam no faturamento (a primeira nota já foi "
                          "faturada).")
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
    d.append(ABC.destaque(res_abc_cli, "clientes"))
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
    # 03/12 (usuário): vendas por condição de pagamento (do PDF do pedido ligado à NF) e por forma de pagamento
    forma_df = cond_df = None
    if condicoes_nf is not None:
        from . import vendas_condicao
        forma_df, cond_df = vendas_condicao.tabelas(
            docs.rename(columns={"valor_cobrado": "valor"}), condicoes_nf, codigos_sem_boleto)
    rel.tabelas = [
        Tabela("Composição", composicao, {"Valor": "moeda"}, pdf_linhas=None),
        Tabela("Por operação", ops, {"Valor líquido": "moeda", "Notas": "int"}, pdf_linhas=None),
        Tabela("Evolução mensal", mensal,
               {**f_moeda, "Var. %": "pct"},
               grafico=("coluna", "Mês", "Faturamento"), pdf_linhas=None),
        Tabela("Por forma de pagamento", forma_df, f_moeda,
               grafico=("rosca", "Forma de pagamento", "Faturamento"), pdf_linhas=None)
        if forma_df is not None else None,
        Tabela("Por condição de pagamento", cond_df, f_moeda, pdf_linhas=15) if cond_df is not None else None,
        Tabela("Top clientes", clientes_df, {**f_moeda, "% acumulado": "pct"},
               grafico=("barra", "Cliente", "Faturamento"), pdf_linhas=15),
        Tabela("Curva ABC de clientes", ABC.tabela_relatorio(res_abc_cli, "clientes"),
               ABC.formato_relatorio("clientes"), grafico=("rosca", "Classe", "Faturamento"), pdf_linhas=None),
        Tabela("Por UF", uf_df, f_moeda,
               grafico=("barra", "UF", "Faturamento"), pdf_linhas=15),
        Tabela("Top cidades", cid_df, f_moeda, pdf_linhas=10),
        Tabela("CFOP", cfop_df, f_moeda, pdf_linhas=10),
        Tabela("Top produtos", prod_df,
               {**f_moeda, "Quantidade": "num"},
               grafico=("barra", "Produto", "Faturamento"), pdf_linhas=15, pdf_grafico=False),
        Tabela("Notas", detalhe,
               {"Data": "data", "Quantidade": "num", "Valor bruto": "moeda",
                "Desconto": "moeda", "Valor líquido (itens de venda)": "moeda",
                "Frete NF": "moeda", "Valor da NF": "moeda", "Valor cobrado": "moeda", "Produtos": "int"},
               pdf_linhas=None, detalhe=True),
    ]
    rel.tabelas = [t for t in rel.tabelas if t is not None]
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
    "Vendas": ["Por operação", "Evolução mensal", "Por forma de pagamento", "Por condição de pagamento", "Top clientes",
               "Curva ABC de clientes", "Por UF", "Top cidades", "Top produtos", "CFOP", "Notas"],
    "Fretes": ["Por transportadora", "Evolução mensal", "Por região", "Por UF",
               "Top clientes", "Top cidades", "Detalhe"],
    # 26/11: relatório de logística (utils/relatorio_logistica.py)
    # 27/11: relatório de vendedores (utils/vendedores.py)
    "Vendedores": ["Por vendedor", "Curva ABC de vendedores", "Por vendedor e mês", "Clientes por vendedor",
                   "Carteira parada", "Notas"],
    "Logística": ["Por dia", "Por conferente", "Por transporte", "Romaneios por transportadora", "Saídas por dia",
                  "Nosso carro por motorista", "Nosso carro por veículo", "Canhotos do nosso carro",
                  "Fretes por transportadora", "Pedidos parados", "Pedidos", "Entregas"],
}
# tabelas que são listagem nota a nota (só vão para o Excel)
TABELAS_DETALHE = {"Notas", "Detalhe", "Pedidos", "Entregas"}
# Abas que vão logo depois do Resumo no Excel, nesta ordem (as outras seguem na ordem de sempre). Cada relatório
# pode acrescentar as suas (o Financeiro registra as dele em relatorio_financeiro.registrar).
ABAS_LOGO_APOS_RESUMO = ["Notas"]

# conteúdo do relatório resumido
RESUMIDO_TABELAS = {
    "Vendas": ["Evolução mensal", "Por forma de pagamento", "Top clientes", "Curva ABC de clientes"],
    "Fretes": ["Por transportadora", "Evolução mensal"],
    "Logística": ["Por dia", "Por conferente", "Nosso carro por motorista", "Fretes por transportadora"],
    "Vendedores": ["Por vendedor", "Curva ABC de vendedores", "Carteira parada"],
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
    top_n:   limita rankings (top clientes, top UFs...) às N primeiras linhas NO PDF;
             evolução mensal, por operação, por região e detalhes não são cortados.
             14/12 (usuário: "na curva ABC só tem os produtos A; o Excel deveria ter A, B e C"): antes a tabela
             inteira era cortada e o Excel saía só com os N maiores (todos A). Agora o Excel leva todas as linhas.
    """
    escolhidas = set(selecao)
    tabelas = []
    for t in relatorio.tabelas:
        if t.nome not in escolhidas:
            continue
        if top_n and not t.detalhe and t.pdf_linhas is not None:
            t = Tabela(
                nome=t.nome, df=t.df, fmt=t.fmt, grafico=t.grafico,
                pdf_linhas=top_n, detalhe=t.detalhe, pdf_grafico=t.pdf_grafico,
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


# Formato do eixo dos gráficos do Excel: sem centavos e abreviado (o código usa "," de milhar e "." decimal do Excel em inglês;
# a vírgula no fim divide por mil). 03/12, usuário: "R$ 30.000 R$ 35.000" encostavam uns nos outros.
FORMATO_EIXO_MOEDA = '[>=1000000]"R$ "0.0,," mi";[>=1000]"R$ "0," mil";"R$ "0'
FORMATO_EIXO_NUM = '[>=1000000]0.0,," mi";[>=1000]0," mil";0'


def _passo_redondo(maximo, divisoes=4):
    """Intervalo "redondo" (1, 2, 2,5 ou 5 x 10^k) para o eixo ter umas 4-5 marcas. None se não der para calcular."""
    try:
        m = float(maximo)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(m) or m <= 0:
        return None
    bruto = m / divisoes
    base = 10 ** np.floor(np.log10(bruto))
    for f in (1, 2, 2.5, 5, 10):
        if f * base >= bruto:
            return float(f * base)
    return float(10 * base)


def titulo_grafico(tabela, n):
    """Título que diz o que o gráfico mostra (03/12, usuário: "Top 10 clientes", não "Faturamento por Cliente").
    "Top clientes" com 10 barras -> "Top 10 clientes"; tabela cortada no gráfico -> "Top 10 por UF"; métrica que não
    é faturamento vai entre parênteses ("Top 10 clientes (frete)")."""
    nome = tabela.nome
    total = len(tabela.df)
    tipo, _, col_val = tabela.grafico
    if nome.lower().startswith("top "):
        titulo = f"Top {n} {nome[4:]}"
    elif tipo != "coluna" and total > n:
        titulo = f"Top {n} {nome[0].lower() + nome[1:]}" if nome.lower().startswith("por ") else f"{nome} (top {n})"
    else:
        titulo = nome
    if col_val and col_val.lower() not in ("faturamento", "valor") and col_val.lower() not in titulo.lower():
        titulo += f" ({col_val.lower()})"
    return titulo


def _adicionar_grafico(ws, tabela):
    from openpyxl.chart import BarChart, Reference

    tipo, col_cat, col_val = tabela.grafico
    cols = list(tabela.df.columns)
    if col_cat not in cols or col_val not in cols or tabela.df.empty:
        return
    n = min(len(tabela.df), 10) if tipo != "coluna" else len(tabela.df)
    if tipo == "coluna":
        n = min(len(tabela.df), 36)
    c_cat, c_val = cols.index(col_cat) + 1, cols.index(col_val) + 1

    ch = BarChart()
    ch.type = "col" if tipo == "coluna" else "bar"     # rosca (só no PDF) vira barra no Excel
    ch.style = 10
    ch.title = titulo_grafico(tabela, n)
    try:
        ch.title.overlay = False             # título acima do gráfico, não por cima das barras
    except AttributeError:
        pass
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
    if tipo != "coluna":
        ch.x_axis.scaling.orientation = "maxMin"
        ch.y_axis.crosses = "max"           # números do eixo embaixo, longe do título (com maxMin iam para cima)
    # 03/12 (usuário): eixo sem casas decimais e curto ("R$ 35 mil"), para os números não encostarem uns nos outros
    ch.y_axis.number_format = FORMATO_EIXO_MOEDA if tabela.fmt.get(col_val) == "moeda" else FORMATO_EIXO_NUM
    passo = _passo_redondo(pd.to_numeric(tabela.df[col_val].head(n), errors="coerce").max())
    if passo:                               # no máximo ~5 números no eixo, com espaço entre eles
        ch.y_axis.majorUnit = passo
        ch.y_axis.scaling.min = 0
    ch.height, ch.width = 9, 24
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

    # 03/12 (usuário): a aba das notas ("Vendas - Notas") logo depois do Resumo e, no Financeiro, "Boletos a vencer"
    # e "Títulos vencidos" (ABAS_LOGO_APOS_RESUMO); as outras na ordem de sempre
    todas = [(rel, tab) for rel in relatorios if not rel.vazio for tab in rel.tabelas]
    primeiro = {nome: i for i, nome in enumerate(ABAS_LOGO_APOS_RESUMO)}
    em_ordem = sorted([x for x in todas if x[1].nome in primeiro], key=lambda x: primeiro[x[1].nome]) +         [x for x in todas if x[1].nome not in primeiro]
    for rel, tabela in em_ordem:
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

# Paleta categórica da rosca: vermelho Nexo Ops primeiro, depois tons distintos (ordem fixa).
PALETA_PDF = ["E30613", "1F4E79", "F59E0B", "10B981", "6366F1", "9CA3AF", "EC4899", "14B8A6"]


def gerar_pdf(relatorios, titulo, periodo_txt, filtros_txt=None):
    """PDF do relatório (03/12, usuário: "gráficos muito simples e informações amontoadas").

    Página 1: KPIs em cartões + Destaques e Análise lado a lado. Depois, uma seção por tabela: gráfico e tabela lado a
    lado quando a tabela é estreita (senão gráfico em cima); tabelas pequenas sem gráfico vão em pares; cada seção
    curta fica inteira na mesma página (não quebra o título longe da tabela)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import (
        KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    escura = colors.HexColor("#" + COR_ESCURA)
    vermelho = colors.HexColor("#" + COR_BARRA)
    clara = colors.HexColor("#" + COR_CLARA)
    cinza = colors.HexColor("#6B7280")
    linha_cinza = colors.HexColor("#E5E7EB")
    fundo_card = colors.HexColor("#F9FAFB")

    base = getSampleStyleSheet()
    s_titulo = ParagraphStyle("t", parent=base["Title"], fontSize=22, leading=26, textColor=escura,
                              alignment=0, spaceAfter=4)
    s_sub = ParagraphStyle("s", parent=base["Normal"], fontSize=9, textColor=cinza, leading=12)
    s_h1 = ParagraphStyle("h1", parent=base["Heading1"], fontSize=15, leading=18, textColor=escura,
                          spaceBefore=4, spaceAfter=6)
    s_h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, leading=14, textColor=escura,
                          spaceBefore=0, spaceAfter=0)
    s_caixa_t = ParagraphStyle("ct", parent=base["Normal"], fontSize=10, leading=13, textColor=escura,
                               fontName="Helvetica-Bold", spaceAfter=4)
    s_txt = ParagraphStyle("p", parent=base["Normal"], fontSize=8.5, leading=12, spaceAfter=3,
                           leftIndent=9, bulletIndent=0)
    s_aviso = ParagraphStyle("a", parent=base["Normal"], textColor=colors.HexColor("#B45309"), fontSize=8, leading=11)
    s_nota = ParagraphStyle("n", parent=base["Normal"], textColor=cinza, fontSize=7.5, leading=10,
                            fontName="Helvetica-Oblique", spaceBefore=3)
    s_cel = ParagraphStyle("c", parent=base["Normal"], fontSize=7.5, leading=9.5)
    s_leg = ParagraphStyle("leg", parent=base["Normal"], fontSize=8, leading=10, textColor=cinza,
                           fontName="Helvetica-Bold", spaceAfter=4)
    s_cel_d = ParagraphStyle("cd", parent=s_cel, alignment=2)
    s_cab = ParagraphStyle("h", parent=s_cel, textColor=colors.white, fontName="Helvetica-Bold")
    s_cab_d = ParagraphStyle("hd", parent=s_cab, alignment=2)
    s_kl = ParagraphStyle("kl", parent=base["Normal"], fontSize=7.5, textColor=cinza, leading=9.5)
    s_kv = ParagraphStyle("kv", parent=base["Normal"], fontSize=15, textColor=escura,
                          leading=19, fontName="Helvetica-Bold")
    s_kd = ParagraphStyle("kd", parent=base["Normal"], fontSize=7, textColor=cinza, leading=9)

    def esc(t):
        return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def cabecalho_rodape(canvas, doc_):
        canvas.saveState()
        w, h = landscape(A4)
        canvas.setFillColor(escura)
        canvas.rect(0, h - 22, w, 22, stroke=0, fill=1)
        canvas.setFillColor(vermelho)
        canvas.rect(0, h - 25, w, 3, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(28, h - 15, titulo)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(w - 28, h - 15, periodo_txt)
        canvas.setStrokeColor(linha_cinza)
        canvas.setLineWidth(0.5)
        canvas.line(28, 28, w - 28, 28)
        canvas.setFillColor(cinza)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(28, 17, f"Gerado em {datetime.now():%d/%m/%Y %H:%M}")
        canvas.drawRightString(w - 28, 17, f"Página {doc_.page}")
        canvas.restoreState()

    def titulo_secao(texto, larg):
        """Título com um traço vermelho embaixo."""
        t = Table([[Paragraph(esc(texto), s_h2)]], colWidths=[larg])
        t.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 1.2, vermelho),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return t

    def tabela_pdf(tabela, df, larg):
        cols = list(df.columns)
        dados = [[Paragraph(esc(c), s_cab_d if c in tabela.fmt else s_cab) for c in cols]]
        for linha in df.itertuples(index=False):
            dados.append([
                Paragraph(
                    esc(formatar_valor(v, tabela.fmt.get(c)) if tabela.fmt.get(c) else
                        ("-" if (not isinstance(v, str) and pd.isna(v)) else v)),
                    s_cel_d if c in tabela.fmt else s_cel,
                )
                for c, v in zip(cols, linha)
            ])
        # largura pelo tamanho do texto: número nunca quebra (usa o maior valor formatado); texto até 45 caracteres
        pesos = []
        for c in cols:
            if c in tabela.fmt:
                maior = max((len(formatar_valor(v, tabela.fmt[c])) for v in df[c]), default=4)
                pesos.append(max(maior, len(str(c)) * 0.85, 4) + 1.5)
            else:
                tam = df[c].astype(str).str.len().quantile(0.9) if len(df) else 10
                pesos.append(min(max(tam, len(str(c)) * 0.85, 6), 45))
        tot = sum(pesos)
        t = Table(dados, colWidths=[larg * p / tot for p in pesos], repeatRows=1)
        estilo = [
            ("BACKGROUND", (0, 0), (-1, 0), escura),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, clara]),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, linha_cinza),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        # linha de total / resultado ("(=) ...") em negrito na composição
        primeira = cols[0] if cols else None
        if primeira is not None:
            for k, v in enumerate(df[primeira].tolist(), start=1):
                if isinstance(v, str) and v.startswith("(=)"):
                    estilo.append(("BACKGROUND", (0, k), (-1, k), colors.HexColor("#F3D3D5")))
        t.setStyle(TableStyle(estilo))
        return t

    def conteudo_tabela(tabela, larg, com_grafico=True):
        """Flowables de uma seção (título + gráfico + tabela + aviso de linhas)."""
        df = tabela.df if tabela.pdf_linhas is None else tabela.df.head(tabela.pdf_linhas)
        partes = [titulo_secao(tabela.nome, larg), Spacer(1, 6)]
        desenho = None
        if com_grafico and tabela.grafico and tabela.pdf_grafico:
            ncols = len(df.columns)
            lado = tabela.grafico[0] == "rosca" or ncols <= 6
            larg_g = larg * (0.42 if lado else 1.0)
            desenho = _desenho_grafico(df, tabela, larg_g)
        legenda = None
        if desenho is not None:                  # título do gráfico: "Top 10 clientes" (03/12, usuário)
            n_g = min(len(df), 10) if tabela.grafico[0] == "barra" else len(df)
            tit_g = titulo_grafico(tabela, n_g)
            legenda = Paragraph(esc(tit_g), s_leg) if tit_g != tabela.nome else Spacer(1, 2)
        if desenho is not None and lado:
            larg_t = larg - larg_g - 14
            lado_a_lado = Table([[[legenda, desenho], tabela_pdf(tabela, df, larg_t)]], colWidths=[larg_g + 14, larg_t])
            lado_a_lado.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            partes.append(lado_a_lado)
        else:
            if desenho is not None:
                partes += [legenda, desenho, Spacer(1, 6)]
            partes.append(tabela_pdf(tabela, df, larg))
        if tabela.pdf_linhas is not None and len(tabela.df) > tabela.pdf_linhas:
            partes.append(Paragraph(
                f"Mostrando as {tabela.pdf_linhas} primeiras de {len(tabela.df)} linhas. "
                "A lista completa está no arquivo Excel.", s_nota))
        return partes

    def pequena(tabela):
        """Tabela curta e estreita sem gráfico: vai em par com a seguinte."""
        tem_grafico = tabela.grafico and tabela.pdf_grafico and _grafico_util(tabela)
        n = len(tabela.df) if tabela.pdf_linhas is None else min(len(tabela.df), tabela.pdf_linhas)
        return not tem_grafico and len(tabela.df.columns) <= 5 and n <= 12

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4), leftMargin=28, rightMargin=28,
        topMargin=42, bottomMargin=36, title=titulo, author="Análise Faturamento",
    )
    largura = landscape(A4)[0] - 56
    story = []

    story.append(Paragraph(esc(titulo), s_titulo))
    story.append(Paragraph(f"Período: <b>{esc(periodo_txt)}</b> &nbsp;·&nbsp; "
                           f"Filtros: {esc(filtros_txt or 'nenhum filtro adicional')}", s_sub))
    story.append(Spacer(1, 10))

    for idx, rel in enumerate(relatorios):
        if idx > 0:
            story.append(PageBreak())
        story.append(Paragraph(esc(rel.titulo), s_h1))

        if rel.vazio:
            story.append(Paragraph("Sem dados para o período/filtros selecionados.", s_txt))
            continue

        # ---- KPIs em cartões (faixa vermelha à esquerda) ----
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
            estilo_grade = []
            for r, linha_k in enumerate(linhas):
                for c, cel in enumerate(linha_k):
                    if cel != "":
                        estilo_grade += [("BACKGROUND", (c, r), (c, r), fundo_card),
                                         ("LINEBEFORE", (c, r), (c, r), 3, vermelho),
                                         ("BOX", (c, r), (c, r), 0.4, linha_cinza)]
            grade.setStyle(TableStyle(estilo_grade + [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ]))
            story.append(grade)
            story.append(Spacer(1, 12))

        # ---- Destaques e Análise lado a lado ----
        caixas = []
        if rel.mostrar_destaques and rel.destaques:
            caixas.append(("Destaques", rel.destaques))
        if rel.mostrar_destaques and rel.analises:
            caixas.append(("Análise e sugestões", rel.analises))
        if caixas:
            larg_c = (largura - 12 * (len(caixas) - 1)) / len(caixas)
            celulas = []
            for nome, textos in caixas:
                conteudo = [Paragraph(esc(nome), s_caixa_t)]
                conteudo += [Paragraph(esc(t), s_txt, bulletText="•") for t in textos]
                celulas.append(conteudo)
            larguras_c = []
            linha_c = []
            for k, cel in enumerate(celulas):
                if k:
                    linha_c.append("")
                    larguras_c.append(12)
                linha_c.append(cel)
                larguras_c.append(larg_c)
            caixa = Table([linha_c], colWidths=larguras_c)
            estilo_c = [("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]
            for k in range(0, len(linha_c), 2):
                estilo_c += [("BOX", (k, 0), (k, 0), 0.5, linha_cinza),
                             ("LINEABOVE", (k, 0), (k, 0), 2, vermelho)]
            caixa.setStyle(TableStyle(estilo_c))
            story.append(caixa)
        for aviso in rel.avisos:
            story.append(Spacer(1, 4))
            story.append(Paragraph(f"Atenção: {esc(aviso)}", s_aviso))

        # ---- Tabelas: seções; as pequenas em pares ----
        visiveis = [t for t in rel.tabelas if not t.detalhe and not t.df.empty]
        if visiveis and (rel.mostrar_kpis or rel.mostrar_destaques):
            story.append(PageBreak())
        k = 0
        while k < len(visiveis):
            tabela = visiveis[k]
            if pequena(tabela) and k + 1 < len(visiveis) and pequena(visiveis[k + 1]):
                larg_m = (largura - 18) / 2
                par = Table([[conteudo_tabela(tabela, larg_m), "",
                              conteudo_tabela(visiveis[k + 1], larg_m)]],
                            colWidths=[larg_m, 18, larg_m])
                par.setStyle(TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]))
                story += [par, Spacer(1, 16)]
                k += 2
                continue
            partes = conteudo_tabela(tabela, largura, com_grafico=_grafico_util(tabela))
            n = len(tabela.df) if tabela.pdf_linhas is None else min(len(tabela.df), tabela.pdf_linhas)
            story += ([KeepTogether(partes)] if n <= 25 else partes) + [Spacer(1, 16)]
            k += 1

        if any(t.detalhe for t in rel.tabelas):
            story.append(Paragraph(
                "O detalhamento nota a nota está disponível no arquivo Excel.", s_nota))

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


def _grafico_util(tabela):
    """Gráfico de colunas com uma categoria só (ex.: evolução de um mês) não diz nada: fica de fora."""
    if not tabela.grafico:
        return False
    tipo, col_cat, _ = tabela.grafico
    if tipo == "coluna" and col_cat in tabela.df.columns and tabela.df[col_cat].nunique() < 2:
        return False
    return True


def _cortar(texto, n):
    return texto[:n - 1] + "…" if len(texto) > n else texto


def _desenho_grafico(df, tabela, largura):
    """Gráfico do PDF. barra: horizontal, top 10, rótulo com valor e % do total; coluna: evolução com o último
    período em destaque; rosca: participação (forma de pagamento) com legenda e %."""
    from reportlab.graphics.charts.barcharts import HorizontalBarChart, VerticalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors

    tipo, col_cat, col_val = tabela.grafico
    if col_cat not in df.columns or col_val not in df.columns or df.empty:
        return None

    eh_moeda = tabela.fmt.get(col_val) == "moeda"
    cor = colors.HexColor("#" + COR_BARRA)
    escura = colors.HexColor("#" + COR_ESCURA)
    cinza = colors.HexColor("#6B7280")
    valores = [float(v) if not pd.isna(v) else 0.0 for v in df[col_val]]
    rotulos = [_rotulo(x, tabela.fmt.get(col_cat)) for x in df[col_cat]]
    # % sobre a tabela inteira (não só as linhas que cabem no gráfico)
    total = float(pd.to_numeric(tabela.df[col_val], errors="coerce").fillna(0).sum()) or 0.0

    if tipo == "rosca":
        from reportlab.graphics.charts.doughnut import Doughnut
        pares = [(r, v) for r, v in zip(rotulos, valores) if v > 0]
        if not pares:
            return None
        altura = max(150, 22 + len(pares) * 15)
        d = Drawing(largura, altura)
        diam = min(130, altura - 16, largura * 0.45)
        ch = Doughnut()
        ch.x, ch.y = 4, (altura - diam) / 2
        ch.width = ch.height = diam
        ch.data = [v for _, v in pares]
        ch.labels = None
        ch.innerRadiusFraction = 0.58
        ch.strokeColor = colors.white
        ch.strokeWidth = 1
        for i in range(len(pares)):
            ch.slices[i].fillColor = colors.HexColor("#" + PALETA_PDF[i % len(PALETA_PDF)])
            ch.slices[i].strokeColor = colors.white
        d.add(ch)
        soma = sum(v for _, v in pares) or 1.0
        # no centro: % da maior fatia
        cx, cy = ch.x + diam / 2, ch.y + diam / 2
        d.add(String(cx, cy + 1, f"{pares[0][1] / soma * 100:.0f}%".replace(".", ","), fontName="Helvetica-Bold",
                     fontSize=15, fillColor=escura, textAnchor="middle"))
        d.add(String(cx, cy - 11, _cortar(pares[0][0], 16), fontName="Helvetica", fontSize=6.5,
                     fillColor=cinza, textAnchor="middle"))
        # legenda à direita: quadradinho, nome, % e valor
        lx = ch.x + diam + 14
        topo = altura / 2 + len(pares) * 15 / 2 - 10
        largura_txt = max(60, largura - lx)
        for i, (r, v) in enumerate(pares):
            y = topo - i * 15
            from reportlab.graphics.shapes import Rect
            d.add(Rect(lx, y - 1, 8, 8, fillColor=colors.HexColor("#" + PALETA_PDF[i % len(PALETA_PDF)]),
                       strokeColor=None))
            d.add(String(lx + 12, y, _cortar(r, int(largura_txt / 5.2) - 12), fontName="Helvetica", fontSize=7.5,
                         fillColor=colors.black))
            d.add(String(largura - 2, y, f"{_p(v / soma * 100)}%  ·  {_abreviar(v, eh_moeda)}", fontName="Helvetica",
                         fontSize=7.5, fillColor=cinza, textAnchor="end"))
        return d

    if tipo == "barra":
        n = min(len(valores), 10)
        # coluna dos nomes: o necessário para o maior nome (Helvetica 7 em maiúsculas: ~4,8 pt por letra), até 42%
        maior = max((len(r) for r in rotulos[:n]), default=4)
        larg_rot = min(max(40, largura * 0.42), maior * 4.8 + 12)
        car = max(4, int((larg_rot - 10) / 4.8))
        valores, rotulos = valores[:n], [_cortar(r, car) for r in rotulos[:n]]
        passo = 18
        altura = 14 + n * passo
        d = Drawing(largura, altura)
        ch = HorizontalBarChart()
        ch.x, ch.y = larg_rot, 6
        ch.width, ch.height = largura - larg_rot - 88, n * passo
        ch.data = [valores]
        ch.categoryAxis.categoryNames = rotulos
        ch.categoryAxis.reverseDirection = 1
        ch.categoryAxis.labels.fontSize = 7
        ch.categoryAxis.labels.fontName = "Helvetica"
        ch.categoryAxis.labels.boxAnchor = "e"
        ch.categoryAxis.labels.dx = -5
        ch.categoryAxis.strokeColor = colors.HexColor("#D1D5DB")
        ch.categoryAxis.visibleTicks = 0
        ch.valueAxis.visible = 0
        ch.valueAxis.valueMin = 0
        ch.valueAxis.valueMax = (max(valores) or 1) * 1.02
        ch.bars[0].fillColor = colors.HexColor("#F08A8F")
        ch.bars[0].strokeColor = None
        ch.bars[(0, 0)].fillColor = cor          # o maior em vermelho cheio
        ch.barWidth = 11
        ch.groupSpacing = passo - 11
        ch.barSpacing = 0

        def rotulo_barra(v):
            txt = _abreviar(v, eh_moeda)
            if total and v:
                txt += f"  ({_p(v / total * 100)}%)"
            return txt
        ch.barLabelFormat = rotulo_barra
        ch.barLabels.fontSize = 7
        ch.barLabels.fontName = "Helvetica"
        ch.barLabels.fillColor = colors.HexColor("#374151")
        ch.barLabels.boxAnchor = "w"
        ch.barLabels.dx = 4
        ch.barLabels.nudge = 0
        ch.barLabelArray = None
        d.add(ch)
        return d

    # colunas (evolução)
    n = len(valores)
    d = Drawing(largura, 170)
    ch = VerticalBarChart()
    ch.x, ch.y = 44, 34
    ch.width, ch.height = largura - 54, 115
    ch.data = [valores]
    ch.categoryAxis.categoryNames = rotulos
    ch.categoryAxis.labels.fontSize = 7
    ch.categoryAxis.labels.fontName = "Helvetica"
    ch.valueAxis.labels.fontName = "Helvetica"
    if n > 8:
        ch.categoryAxis.labels.angle = 45
        ch.categoryAxis.labels.boxAnchor = "ne"
    ch.categoryAxis.strokeColor = colors.HexColor("#D1D5DB")
    ch.categoryAxis.visibleTicks = 0
    ch.valueAxis.valueMin = 0
    ch.valueAxis.valueMax = (max(valores) or 1) * 1.18
    ch.valueAxis.labels.fontSize = 7
    ch.valueAxis.labels.fillColor = cinza
    ch.valueAxis.labelTextFormat = lambda v: _abreviar(v, False)
    ch.valueAxis.strokeColor = None
    ch.valueAxis.visibleTicks = 0
    ch.valueAxis.gridStrokeColor = colors.HexColor("#EEF0F3")
    ch.valueAxis.visibleGrid = 1
    ch.bars[0].fillColor = colors.HexColor("#F08A8F")
    ch.bars[0].strokeColor = None
    ch.bars[(0, n - 1)].fillColor = cor          # o período mais recente em vermelho cheio
    ch.groupSpacing = 6 if n > 12 else 14
    if n <= 18:
        ch.barLabelFormat = lambda v: _abreviar(v, False)
        ch.barLabels.fontSize = 7
        ch.barLabels.fontName = "Helvetica"
        ch.barLabels.fillColor = colors.HexColor("#374151")
        ch.barLabels.nudge = 7
    d.add(ch)
    return d


# =========================================================
# UTILIDADES DE PERÍODO / NOMES
# =========================================================

def periodo_texto(inicio, fim):
    return f"{pd.Timestamp(inicio):%d/%m/%Y} a {pd.Timestamp(fim):%d/%m/%Y}"


def nome_arquivo(prefixo, inicio, fim, extensao):
    """Nome do arquivo baixado: "Relatorio Vendas 01-11-2026 a 30-11-2026.xlsx" (03/12, usuário; antes
    relatorio_vendas_2026-11-01_a_2026-11-30). Sem acento e sem os caracteres que o Windows não aceita no nome."""
    base = unicodedata.normalize("NFKD", str(prefixo)).encode("ascii", "ignore").decode()
    base = re.sub(r'[\\/:*?"<>|]+', " ", base)
    base = re.sub(r"\s+", " ", base).strip()
    return f"{base} {pd.Timestamp(inicio):%d-%m-%Y} a {pd.Timestamp(fim):%d-%m-%Y}.{extensao}"
