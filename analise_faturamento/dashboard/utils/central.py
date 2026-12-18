"""Central de Análises (17/12, pedido do usuário: "uma tela tipo Power BI"; proposta aprovada com "menu e tema primeiro",
depois "pode seguir com a Central").

Nenhuma regra nova: cada número sai das funções que as outras páginas já usam.
- Faturamento = valor COBRADO das notas de venda (relatorios.notas_de_venda + valor_cobrado_por_nota, definição de 09/11),
  com o vendedor de vendedores.notas_com_vendedor (pedido > histórico do cliente). Mesmo número da página Vendas.
- Tipo de produto = produtos.classificar (código PA do XML). Com um tipo escolhido, o faturamento vira "valor dos itens
  desse tipo" (valor líquido dos itens, como na página Produtos) e a tela diz isso.
- Frete = aba Fretes da FRETES MENSAIS (relatorios.preparar_fretes), ligado à NF pelo número. A % principal divide o frete
  pelo valor das NFs de venda que TÊM frete lançado (proposta de 17/12, pergunta 4); a % sobre o faturamento inteiro (a
  conta da página Fretes x faturamento) aparece junto, porque as duas respondem perguntas diferentes.

Filtro cruzado (clicar numa barra filtra a tela): vendedor, UF e tipo filtram as notas; transportadora só filtra o frete
(uma NF não "é" de uma transportadora no faturamento). O que não se aplica a um bloco aparece escrito nele.
"""
from datetime import date, timedelta

import pandas as pd

from . import relatorios as rel

SEM_VENDEDOR = "(sem vendedor)"
FILTROS = ("vendedor", "uf", "tipo", "transportadora")
ROTULOS = {"vendedor": "Vendedor", "uf": "UF", "tipo": "Tipo de produto", "transportadora": "Transportadora"}


def periodo_anterior(inicio, fim):
    """O período do mesmo tamanho logo antes (01-17/12 -> 14-30/11)."""
    dias = (fim - inicio).days + 1
    return inicio - timedelta(days=dias), inicio - timedelta(days=1)


def granularidade(inicio, fim):
    """Por dia até ~2 meses, por semana até ~6 meses, por mês acima disso."""
    dias = (fim - inicio).days + 1
    return "dia" if dias <= 62 else ("semana" if dias <= 186 else "mes")


def notas_do_periodo(conn, notas_n, itens_n, inicio, fim):
    """Uma linha por NF de venda do período: numero, data, destinatario, documento_destinatario, uf_dest, cidade_dest,
    valor (cobrado), vendedor, origem_vendedor. notas_n/itens_n já normalizados (relatorios._normalizar_*)."""
    from . import vendedores as V
    n, i = rel._filtrar_periodo(notas_n, itens_n, inicio, fim)
    df = V.notas_com_vendedor(conn, n, i)
    df["vendedor"] = df["vendedor"].fillna("").astype(str).replace("", SEM_VENDEDOR)
    df["uf_dest"] = df["uf_dest"].fillna("").astype(str)
    df["nf"] = rel._chave_nf(df["numero"])
    return df


def itens_do_periodo(conn, notas_n, itens_n, inicio, fim, vendedor_por_nf=None):
    """Itens de VENDA do período com o tipo de produto (produtos.classificar)."""
    from . import produtos as P
    n, i = rel._filtrar_periodo(notas_n, itens_n, inicio, fim)
    i = i[i["tipo_operacao"] == "VENDA"]
    if i.empty:
        return pd.DataFrame(columns=["numero", "produto", "tipo", "valor_liquido", "nf"])
    df = P.classificar(i, n, conn, vendedor_por_nf)
    df["nf"] = rel._chave_nf(df["numero"])
    return df


def fretes_das_nfs(fretes_prep, nfs):
    """Linhas da aba Fretes cujas NFs estão em `nfs` (chaves de relatorios._chave_nf): nf, transportadora, valor."""
    if fretes_prep is None or fretes_prep.empty:
        return pd.DataFrame(columns=["nf", "transportadora", "valor"])
    f = fretes_prep[fretes_prep["_nf"].isin(set(nfs))]
    return pd.DataFrame({"nf": f["_nf"].values, "transportadora": f["TRANSPORTADORA"].astype(str).values,
                         "valor": pd.to_numeric(f["_valor"], errors="coerce").fillna(0.0).values})


def aplicar_selecao(nfs, itens, fretes, sel):
    """(nfs, itens, fretes) com os filtros do clique. `sel` = {filtro: valor ou None}."""
    if sel.get("vendedor"):
        nfs = nfs[nfs["vendedor"] == sel["vendedor"]]
    if sel.get("uf"):
        nfs = nfs[nfs["uf_dest"] == sel["uf"]]
    if sel.get("tipo"):
        nfs = nfs[nfs["nf"].isin(set(itens.loc[itens["tipo"] == sel["tipo"], "nf"]))]
    itens = itens[itens["nf"].isin(set(nfs["nf"]))]
    if sel.get("tipo"):
        itens = itens[itens["tipo"] == sel["tipo"]]
    fretes = fretes[fretes["nf"].isin(set(nfs["nf"]))]
    if sel.get("transportadora"):
        fretes = fretes[fretes["transportadora"] == sel["transportadora"]]
    return nfs, itens, fretes


def indicadores(nfs, itens, fretes, sel):
    """Números dos cartões. Com tipo escolhido, 'faturamento' = valor dos itens desse tipo."""
    por_tipo = bool(sel.get("tipo"))
    faturamento = float(itens["valor_liquido"].sum()) if por_tipo else float(nfs["valor"].sum())
    notas = int(nfs["nf"].nunique())
    clientes = int(nfs["documento_destinatario"].astype(str).replace("", pd.NA).dropna().nunique())
    frete = float(fretes["valor"].sum())
    com_frete = set(fretes["nf"])
    base_frete = float(nfs.loc[nfs["nf"].isin(com_frete), "valor"].sum())
    total_vendas = float(nfs["valor"].sum())
    return {
        "faturamento": faturamento, "por_tipo": por_tipo, "notas": notas, "clientes": clientes,
        "ticket": (faturamento / notas) if notas else 0.0,
        "frete": frete, "nfs_com_frete": int(nfs["nf"].isin(com_frete).sum()), "base_frete": base_frete,
        "pct_frete": (frete / base_frete * 100) if base_frete else None,
        "pct_frete_total": (frete / total_vendas * 100) if total_vendas else None,
    }


def variacao(atual, anterior):
    """% de mudança; None sem base de comparação."""
    if atual is None or anterior is None or not anterior:
        return None
    return (atual - anterior) / abs(anterior) * 100


def evolucao(nfs, inicio, fim, valor="valor"):
    """Série do período (dia, semana ou mês), com os buracos zerados. Colunas: periodo, valor."""
    gran = granularidade(inicio, fim)
    d = pd.to_datetime(nfs["data"], errors="coerce")
    if gran == "dia":
        chave, passo = d.dt.normalize(), "D"
        eixo = pd.date_range(pd.Timestamp(inicio), pd.Timestamp(fim), freq="D")
    elif gran == "semana":
        chave = (d - pd.to_timedelta(d.dt.weekday, unit="D")).dt.normalize()
        ini = pd.Timestamp(inicio) - pd.Timedelta(days=pd.Timestamp(inicio).weekday())
        eixo = pd.date_range(ini, pd.Timestamp(fim), freq="7D")
    else:
        chave = d.dt.to_period("M").dt.to_timestamp()
        eixo = pd.date_range(pd.Timestamp(inicio).replace(day=1), pd.Timestamp(fim), freq="MS")
    s = nfs.assign(_p=chave).groupby("_p")[valor].sum()
    s = s.reindex(eixo, fill_value=0.0)
    return pd.DataFrame({"periodo": s.index, "valor": s.values}), gran


def ranking(df, coluna, valor, n=10):
    """Os n maiores de `coluna` por `valor` (do maior para o menor)."""
    if df.empty:
        return pd.DataFrame(columns=[coluna, valor])
    r = df.groupby(coluna, dropna=False)[valor].sum().reset_index()
    return r.sort_values(valor, ascending=False).head(n)


def hoje():
    return date.today()
