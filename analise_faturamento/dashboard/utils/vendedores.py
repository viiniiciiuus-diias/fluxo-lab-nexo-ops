"""Análise por vendedor (27/11, pedido do usuário: "como temos os dados de vendedores salvos, uma página em Faturamento
com análise por vendedor e também em Relatórios").

De onde vem o vendedor de cada NF de venda:
1. **pedido**: o vendedor do PDF do pedido ligado à NF (`pedidos_pdf.vendedor`, banco v16), pelo mesmo vínculo do resto do
   sistema (`consulta.vinculos`: à mão > lido do Protheus > CNPJ + valor + data);
2. **histórico do cliente**: NF sem pedido ligado (as antigas, de antes da pasta PEDIDOS ter tudo) recebe o vendedor que
   mais atendeu aquele CNPJ (ou a mesma raiz de CNPJ) nos pedidos lidos. A carteira de cliente costuma ser fixa;
3. **sem vendedor**: nenhum pedido daquele cliente foi lido.
A origem fica em cada linha e os cards mostram a cobertura, para ninguém tirar conclusão de um número incompleto.
O faturamento é o mesmo do resto do sistema: valor COBRADO das notas de venda (vNF − itens bonificados).
"""
import pandas as pd

from . import consulta
from . import relatorios as rel

SEM_VENDEDOR = "(sem vendedor)"
ORIGEM_PEDIDO = "pedido"
ORIGEM_CLIENTE = "histórico do cliente"
ORIGEM_SEM = "sem vendedor"


def _tem_coluna(conn, tabela, coluna):
    return any(r[1] == coluna for r in conn.execute(f"PRAGMA table_info({tabela})"))


def vendedores_dos_pedidos(conn):
    """Uma linha por pedido (última versão lida, sem erro): pedido, vendedor, cnpj."""
    if not _tem_coluna(conn, "pedidos_pdf", "vendedor"):
        return pd.DataFrame(columns=["pedido", "vendedor", "cnpj"])
    df = pd.read_sql_query(
        """SELECT numero AS pedido, vendedor, COALESCE(cnpj_cliente, '') AS cnpj FROM pedidos_pdf p
           WHERE erro IS NULL AND numero IS NOT NULL AND COALESCE(vendedor, '') <> ''
             AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""", conn)
    df["vendedor"] = df["vendedor"].str.strip().str.upper()
    return df


def _mais_frequente(serie):
    return serie.value_counts().index[0]


def atribuir(conn, docs, vinculos=None):
    """Acrescenta a `docs` (uma linha por NF, colunas numero e documento_destinatario) as colunas pedido, vendedor e
    origem_vendedor. `vinculos`: {nf: pedido} (padrão: consulta.vinculos)."""
    out = docs.copy()
    if vinculos is None:
        vinculos, _ = consulta.vinculos(conn)
    ped = vendedores_dos_pedidos(conn)
    vend_ped = dict(zip(ped["pedido"].astype(int), ped["vendedor"]))
    por_cnpj = ped[ped["cnpj"] != ""].groupby("cnpj")["vendedor"].agg(_mais_frequente).to_dict()
    por_raiz = ped[ped["cnpj"].str.len() == 14].assign(raiz=lambda d: d["cnpj"].str[:8]) \
        .groupby("raiz")["vendedor"].agg(_mais_frequente).to_dict()
    pedidos, vendedores, origens = [], [], []
    for nf, doc in zip(out["numero"], out["documento_destinatario"].fillna("").astype(str)):
        p = vinculos.get(int(nf))
        pedidos.append(p)
        doc = "".join(ch for ch in doc if ch.isdigit())
        if p is not None and int(p) in vend_ped:
            vendedores.append(vend_ped[int(p)]); origens.append(ORIGEM_PEDIDO)
        elif doc in por_cnpj:
            vendedores.append(por_cnpj[doc]); origens.append(ORIGEM_CLIENTE)
        elif len(doc) == 14 and doc[:8] in por_raiz:
            vendedores.append(por_raiz[doc[:8]]); origens.append(ORIGEM_CLIENTE)
        else:
            vendedores.append(SEM_VENDEDOR); origens.append(ORIGEM_SEM)
    out["pedido"] = pd.array(pedidos, dtype="Int64")
    out["vendedor"] = vendedores
    out["origem_vendedor"] = origens
    return out


def notas_com_vendedor(conn, notas, itens):
    """NFs de venda (uma linha por NF) com o valor cobrado e o vendedor. `notas`/`itens` já filtrados (período)."""
    vendas = rel.notas_de_venda(notas, itens)
    if vendas.empty:
        return pd.DataFrame(columns=["numero", "data", "destinatario", "documento_destinatario", "uf_dest",
                                     "cidade_dest", "valor", "pedido", "vendedor", "origem_vendedor"])
    cobrado = rel.valor_cobrado_por_nota(vendas, itens)
    base = vendas[["numero", "data", "destinatario", "documento_destinatario", "uf_dest", "cidade_dest"]].copy()
    base["valor"] = base["numero"].map(cobrado).astype(float)
    base["data"] = pd.to_datetime(base["data"], errors="coerce")
    try:
        base["data"] = base["data"].dt.tz_localize(None)
    except (TypeError, AttributeError):
        pass
    return atribuir(conn, base)


def resumo(df):
    """Uma linha por vendedor: faturamento, notas, clientes, ticket médio, % do total, última venda, % pelo pedido."""
    if df.empty:
        return pd.DataFrame(columns=["Vendedor", "Faturamento", "% do total", "Notas", "Clientes", "Ticket médio",
                                     "Última venda", "Pelo pedido (%)"])
    total = float(df["valor"].sum()) or 1.0
    g = df.groupby("vendedor")
    r = pd.DataFrame({
        "Vendedor": g.size().index,
        "Faturamento": g["valor"].sum().values,
        "Notas": g["numero"].nunique().values,
        "Clientes": g["documento_destinatario"].nunique().values,
        "Última venda": g["data"].max().values,
        "Pelo pedido (%)": (g["origem_vendedor"].apply(lambda s: (s == ORIGEM_PEDIDO).mean() * 100)).values,
    })
    r["% do total"] = r["Faturamento"] / total * 100
    r["Ticket médio"] = r["Faturamento"] / r["Notas"].where(r["Notas"] > 0)
    r = r.sort_values("Faturamento", ascending=False).reset_index(drop=True)
    return r[["Vendedor", "Faturamento", "% do total", "Notas", "Clientes", "Ticket médio", "Última venda",
              "Pelo pedido (%)"]]


def por_mes(df):
    """Faturamento por vendedor e mês (linhas = mês "AAAA-MM", colunas = vendedor)."""
    if df.empty:
        return pd.DataFrame()
    d = df.assign(mes=df["data"].dt.to_period("M").astype(str))
    return d.pivot_table(index="mes", columns="vendedor", values="valor", aggfunc="sum", fill_value=0.0).sort_index()


def abc_vendedores(res):
    """10/12 (usuário): curva ABC dos vendedores. Devolve (res com a coluna "ABC" depois de "Vendedor", resumo por
    classe). "(sem vendedor)" fica de fora da curva (coluna vazia)."""
    from . import curva_abc as ABC
    com = res[res["Vendedor"] != SEM_VENDEDOR]
    c = ABC.classificar(com, "Faturamento")
    mapa = dict(zip(c["Vendedor"], c["classe"]))
    out = res.copy()
    out.insert(1, "ABC", out["Vendedor"].map(mapa).fillna(""))
    return out, ABC.resumo(c, "Faturamento")


def _com_abc(r, valor="Faturamento"):
    """Coluna "ABC" (primeira) numa lista de clientes já ordenada do maior para o menor (a curva ordena do mesmo
    jeito, com ordenação estável, então as linhas batem)."""
    from . import curva_abc as ABC
    r = r.reset_index(drop=True).copy()
    r.insert(0, "ABC", ABC.classificar(r, valor)["classe"].values if not r.empty else pd.Series(dtype=object))
    return r


def clientes_do_vendedor(df, vendedor):
    """Clientes de um vendedor: classe ABC na carteira dele, faturamento, notas, última compra, cidade/UF."""
    d = df[df["vendedor"] == vendedor]
    if d.empty:
        return pd.DataFrame(columns=["ABC", "Cliente", "Faturamento", "Notas", "Última compra", "Cidade"])
    g = d.groupby("documento_destinatario")
    r = pd.DataFrame({
        "Cliente": g["destinatario"].agg(_mais_frequente).values,
        "Faturamento": g["valor"].sum().values,
        "Notas": g["numero"].nunique().values,
        "Última compra": g["data"].max().values,
        "Cidade": (g["cidade_dest"].agg(_mais_frequente) + "/" + g["uf_dest"].agg(_mais_frequente)).values,
    })
    return _com_abc(r.sort_values("Faturamento", ascending=False).reset_index(drop=True))


def comparar(atual, anterior):
    """Variação do faturamento de cada vendedor contra o período anterior do mesmo tamanho (% ou None)."""
    a = atual.groupby("vendedor")["valor"].sum()
    b = anterior.groupby("vendedor")["valor"].sum() if not anterior.empty else pd.Series(dtype=float)
    return {v: ((a[v] - b.get(v, 0.0)) / b[v] * 100 if b.get(v, 0.0) else None) for v in a.index}


def cobertura(df):
    """(% do faturamento pelo pedido, % pelo histórico do cliente, % sem vendedor)."""
    total = float(df["valor"].sum()) or 1.0
    soma = df.groupby("origem_vendedor")["valor"].sum()
    return tuple(float(soma.get(o, 0.0)) / total * 100 for o in (ORIGEM_PEDIDO, ORIGEM_CLIENTE, ORIGEM_SEM))


# ---------------------------------------------------------------- desempenho fraco (04/12, usuário)
QUEDA_PADRAO = 30          # % de queda contra o período anterior (ajustável na tela)


def desempenho(historico, atual, anterior, fim, queda_min=QUEDA_PADRAO):
    """(sem_vendas, em_queda) para a página Vendedores.

    - sem_vendas: vendedor que já vendeu (histórico até `fim`) e não tem nenhuma nota no período: última venda, dias sem
      vender, faturamento do período anterior e do histórico;
    - em_queda: vendedor com venda no período e faturamento pelo menos `queda_min`% abaixo do período anterior do mesmo
      tamanho (o limite é escolhido na tela: não é regra do negócio)."""
    cols_sem = ["Vendedor", "Última venda", "Dias sem vender", "Período anterior", "Faturamento (histórico)",
                "Clientes (histórico)"]
    cols_queda = ["Vendedor", "Faturamento", "Período anterior", "Variação", "Notas", "Clientes"]
    h = historico[historico["vendedor"] != SEM_VENDEDOR] if not historico.empty else historico
    if h.empty:
        return pd.DataFrame(columns=cols_sem), pd.DataFrame(columns=cols_queda)
    no_periodo = set(atual["vendedor"]) if not atual.empty else set()
    ant = anterior.groupby("vendedor")["valor"].sum() if not anterior.empty else pd.Series(dtype=float)
    g = h.groupby("vendedor")
    sem = pd.DataFrame({"Vendedor": g.size().index, "Última venda": g["data"].max().values,
                        "Faturamento (histórico)": g["valor"].sum().values,
                        "Clientes (histórico)": g["documento_destinatario"].nunique().values})
    sem = sem[~sem["Vendedor"].isin(no_periodo)].copy()
    sem["Dias sem vender"] = (pd.Timestamp(fim) - pd.to_datetime(sem["Última venda"])).dt.days
    sem["Período anterior"] = sem["Vendedor"].map(ant).fillna(0.0)
    sem = sem.sort_values("Última venda", ascending=False).reset_index(drop=True)[cols_sem]
    a = atual[atual["vendedor"] != SEM_VENDEDOR] if not atual.empty else atual
    if a.empty or ant.empty:
        return sem, pd.DataFrame(columns=cols_queda)
    ga = a.groupby("vendedor")
    q = pd.DataFrame({"Vendedor": ga.size().index, "Faturamento": ga["valor"].sum().values,
                      "Notas": ga["numero"].nunique().values, "Clientes": ga["documento_destinatario"].nunique().values})
    q["Período anterior"] = q["Vendedor"].map(ant).fillna(0.0)
    q = q[q["Período anterior"] > 0].copy()
    q["Variação"] = (q["Faturamento"] - q["Período anterior"]) / q["Período anterior"] * 100
    q = q[q["Variação"] <= -abs(queda_min)].sort_values("Variação").reset_index(drop=True)[cols_queda]
    return sem, q


# ---------------------------------------------------------------- relatório (Relatórios > Vendedores)
DIAS_CARTEIRA_PARADA = 60     # cliente que comprava e está sem comprar há 60+ dias = carteira para reativar


def carteira_parada(conn, notas_todas, itens_todos, fim, dias=DIAS_CARTEIRA_PARADA):
    """Clientes de cada vendedor (todo o histórico até `fim`) cuja última compra foi há `dias` dias ou mais."""
    n = rel._normalizar_notas(notas_todas)
    i = rel._normalizar_itens(itens_todos)
    n, i = rel._filtrar_periodo(n, i, n["data"].min(), fim)
    hist = notas_com_vendedor(conn, n, i)
    hist = hist[hist["vendedor"] != SEM_VENDEDOR]
    if hist.empty:
        return pd.DataFrame(columns=["Vendedor", "Cliente", "Última compra", "Dias sem comprar", "Faturamento (histórico)"])
    g = hist.groupby(["vendedor", "documento_destinatario"])
    r = pd.DataFrame({
        "Vendedor": [k[0] for k in g.size().index],
        "Cliente": g["destinatario"].agg(_mais_frequente).values,
        "Última compra": g["data"].max().values,
        "Faturamento (histórico)": g["valor"].sum().values,
    })
    r["Dias sem comprar"] = (pd.Timestamp(fim) - pd.to_datetime(r["Última compra"])).dt.days
    r = r[r["Dias sem comprar"] >= dias]
    return r.sort_values(["Faturamento (histórico)"], ascending=False).reset_index(drop=True)[
        ["Vendedor", "Cliente", "Última compra", "Dias sem comprar", "Faturamento (histórico)"]]


def montar_relatorio(conn, notas, itens, inicio, fim):
    """Relatório de Vendedores do período (mesmo motor de Excel/PDF dos outros relatórios)."""
    from datetime import timedelta

    r = rel.Relatorio(prefixo="Vendedores", titulo="Vendedores")
    nn, ii = rel._normalizar_notas(notas), rel._normalizar_itens(itens)
    n, i = rel._filtrar_periodo(nn, ii, inicio, fim)
    df = notas_com_vendedor(conn, n, i)
    if df.empty:
        r.vazio = True
        return r
    dias = (pd.Timestamp(fim) - pd.Timestamp(inicio)).days + 1
    fim_a = pd.Timestamp(inicio) - timedelta(days=1)
    na, ia = rel._filtrar_periodo(nn, ii, fim_a - timedelta(days=dias - 1), fim_a)
    anterior = notas_com_vendedor(conn, na, ia)
    res = resumo(df)
    var = comparar(df, anterior)
    res["Variação %"] = res["Vendedor"].map(var)
    res, res_abc = abc_vendedores(res)          # 10/12: curva ABC dos vendedores
    com = res[res["Vendedor"] != SEM_VENDEDOR]
    pedido_pct, historico_pct, sem_pct = cobertura(df)
    total = float(df["valor"].sum())
    r.kpis = [
        ("Faturamento (valor cobrado)", total, "moeda", f"{df['numero'].nunique()} notas de venda"),
        ("Vendedores com venda", len(com), "int", ""),
        ("Maior vendedor", com.iloc[0]["Vendedor"] if not com.empty else "-", None,
         (rel.moeda(com.iloc[0]["Faturamento"]) if not com.empty else "")),
        ("Vendedor identificado", pedido_pct + historico_pct, "pct",
         f"{pedido_pct:.1f}% pelo pedido · {historico_pct:.1f}% pelo histórico do cliente".replace(".", ",")),
    ]
    for _, v in com.head(3).iterrows():
        pct = f"{v['% do total']:.1f}".replace(".", ",")
        r.destaques.append(f"{v['Vendedor']}: {rel.moeda(v['Faturamento'])} ({pct}% do total, {int(v['Notas'])} notas, "
                           f"{int(v['Clientes'])} clientes).")
    parada = carteira_parada(conn, notas, itens, fim)
    from . import curva_abc as ABC
    if not com.empty:
        r.destaques.append(ABC.destaque(res_abc, "vendedores"))
    # análise e sugestões
    a = r.analises
    if not com.empty and com.iloc[0]["% do total"] >= 30:
        a.append(f"{com.iloc[0]['Vendedor']} responde por " + f"{com.iloc[0]['% do total']:.1f}".replace(".", ",")
                 + "% do faturamento: dependência alta de "
                 "uma carteira; vale acompanhar os grandes clientes dela de perto.")
    # comparação só vale se o período anterior também tem o vendedor identificado (antes de nov/26 quase não há PDF)
    sem_ant = cobertura(anterior)[2] if not anterior.empty else 0.0
    comparavel = sem_ant < 20
    if not comparavel:
        a.append(f"No período anterior {sem_ant:.0f}% do faturamento está sem vendedor (poucos pedidos lidos): a "
                 "comparação de cada vendedor com ele não é confiável e ficou de fora.")
        var = {v: None for v in var}
        res["Variação %"] = None
    quedas = [(v, x) for v, x in var.items() if x is not None and x <= -30 and v != SEM_VENDEDOR]
    if quedas:
        a.append("Queda de 30% ou mais contra o período anterior: " + ", ".join(f"{v} ({x:.0f}%)" for v, x in quedas[:6])
                 + ". Ver se é sazonal, pedido atrasado ou cliente grande que não comprou.")
    novos = [v for v, x in var.items() if x is None and v != SEM_VENDEDOR and not anterior.empty and comparavel
             and v not in set(anterior["vendedor"])]
    if novos:
        a.append("Venderam neste período e não no anterior: " + ", ".join(novos[:6]) + ".")
    if not com.empty:
        t = com.dropna(subset=["Ticket médio"])
        if len(t) >= 3:
            med = t["Ticket médio"].median()
            baixos = t[t["Ticket médio"] < med / 2]
            if not baixos.empty:
                a.append("Ticket médio abaixo da metade do típico da equipe (" + rel.moeda(med) + "): "
                         + ", ".join(baixos["Vendedor"].head(5)) + ". Muitos pedidos pequenos custam frete e separação.")
    if not parada.empty:
        por_v = parada.groupby("Vendedor").size().sort_values(ascending=False)
        a.append(f"{len(parada)} cliente(s) que compravam estão há {DIAS_CARTEIRA_PARADA}+ dias sem comprar ("
                 + ", ".join(f"{v}: {n}" for v, n in por_v.head(5).items())
                 + "). Lista na aba Carteira parada: oportunidade de reativação.")
    if sem_pct >= 5:
        a.append(f"{sem_pct:.1f}".replace(".", ",") + "% do faturamento está sem vendedor (clientes sem pedido lido): os números por vendedor "
                 "ficam incompletos neste período.")
    mensal = por_mes(df)
    if not mensal.empty:
        mensal = mensal.copy()
        mensal.index = pd.to_datetime(mensal.index).strftime("%m/%Y")
        mensal = mensal.reset_index().rename(columns={"mes": "Mês"})
    clientes = pd.concat([clientes_do_vendedor(df, v).assign(Vendedor=v) for v in res["Vendedor"]], ignore_index=True)
    clientes = clientes[["Vendedor", "ABC", "Cliente", "Faturamento", "Notas", "Última compra", "Cidade"]]
    detalhe = df.rename(columns={"numero": "NF", "data": "Data", "destinatario": "Cliente", "uf_dest": "UF",
                                 "cidade_dest": "Cidade", "valor": "Valor cobrado", "pedido": "Pedido",
                                 "vendedor": "Vendedor", "origem_vendedor": "Origem do vendedor"})[
        ["NF", "Data", "Pedido", "Vendedor", "Origem do vendedor", "Cliente", "Cidade", "UF", "Valor cobrado"]]
    fmt = {"Faturamento": "moeda", "% do total": "pct", "Notas": "int", "Clientes": "int", "Ticket médio": "moeda",
           "Última venda": "data", "Pelo pedido (%)": "pct", "Variação %": "pct"}
    r.tabelas = [
        rel.Tabela("Por vendedor", res, fmt, grafico=("barra", "Vendedor", "Faturamento"), pdf_linhas=None),
        rel.Tabela("Curva ABC de vendedores", ABC.tabela_relatorio(res_abc, "vendedores"),
                   ABC.formato_relatorio("vendedores"), pdf_linhas=None, pdf_grafico=False),
        rel.Tabela("Por vendedor e mês", mensal, {c: "moeda" for c in mensal.columns if c != "Mês"},
                   pdf_linhas=None, pdf_grafico=False) if not mensal.empty else None,
        rel.Tabela("Clientes por vendedor", clientes, {"Faturamento": "moeda", "Notas": "int", "Última compra": "data"},
                   pdf_linhas=20),
        rel.Tabela("Carteira parada", parada, {"Última compra": "data", "Dias sem comprar": "int",
                                               "Faturamento (histórico)": "moeda"}, pdf_linhas=20),
        rel.Tabela("Notas", detalhe, {"Data": "data", "Valor cobrado": "moeda"}, pdf_linhas=None, detalhe=True),
    ]
    r.tabelas = [t for t in r.tabelas if t is not None]
    return r


# ---------------------------------------------------------------- um vendedor: Excel/PDF e DANFEs (01/12)
# Usuário (01/12): na página Vendedores, em "Clientes de um vendedor", exportar para Excel e PDF uma análise por cliente
# daquele vendedor e baixar as DANFEs pela lista. DANFE = `NF 000281234.pdf` na TEMP BKP do ano da nota (nome do
# renomeador; só leitura: o arquivo é copiado para dentro do .zip, nada é movido).
DIAS_SEM_COMPRAR = 30        # cliente do vendedor sem comprar há 30+ dias (até o fim do período) entra na análise


def formatar_cnpj(doc):
    d = "".join(ch for ch in str(doc or "") if ch.isdigit())
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return d


def analise_clientes(df, vendedor):
    """Clientes de um vendedor com o documento (para achar as notas): Cliente, CNPJ, Cidade, Faturamento, % do vendedor,
    Notas, Ticket médio, Primeira compra, Última compra, documento (sem formatar)."""
    colunas = ["ABC", "Cliente", "CNPJ", "Cidade", "Faturamento", "% do vendedor", "Notas", "Ticket médio",
               "Primeira compra", "Última compra", "documento"]
    d = df[df["vendedor"] == vendedor]
    if d.empty:
        return pd.DataFrame(columns=colunas)
    g = d.groupby("documento_destinatario")
    total = float(d["valor"].sum()) or 1.0
    r = pd.DataFrame({
        "documento": list(g.size().index),
        "Cliente": g["destinatario"].agg(_mais_frequente).values,
        "Cidade": (g["cidade_dest"].agg(_mais_frequente) + "/" + g["uf_dest"].agg(_mais_frequente)).values,
        "Faturamento": g["valor"].sum().values,
        "Notas": g["numero"].nunique().values,
        "Primeira compra": g["data"].min().values,
        "Última compra": g["data"].max().values,
    })
    r["CNPJ"] = r["documento"].map(formatar_cnpj)
    r["% do vendedor"] = r["Faturamento"] / total * 100
    r["Ticket médio"] = r["Faturamento"] / r["Notas"].clip(lower=1)
    r = _com_abc(r.sort_values("Faturamento", ascending=False).reset_index(drop=True))   # 10/12: ABC na carteira
    return r[colunas]


def notas_do_vendedor(df, vendedor):
    """NFs de venda do vendedor no período (mais nova primeiro)."""
    d = df[df["vendedor"] == vendedor].copy()
    return d.sort_values(["data", "numero"], ascending=False).reset_index(drop=True)


def relatorio_do_vendedor(df, vendedor, inicio, fim):
    """Relatório (Excel/PDF pelo mesmo motor dos Relatórios) da carteira de UM vendedor no período."""
    r = rel.Relatorio(prefixo=f"Vendedor {vendedor}", titulo=f"Vendedor: {vendedor}")
    cli = analise_clientes(df, vendedor)
    notas = notas_do_vendedor(df, vendedor)
    if cli.empty:
        r.vazio = True
        return r
    total = float(cli["Faturamento"].sum())
    total_geral = float(df["valor"].sum()) or 1.0
    r.kpis = [
        ("Faturamento (valor cobrado)", total, "moeda", f"{total / total_geral * 100:.1f}% do total do período"
         .replace(".", ",")),
        ("Clientes atendidos", len(cli), "int", f"{len(notas)} notas de venda"),
        ("Ticket médio", total / max(len(notas), 1), "moeda", "por nota de venda"),
        ("Maior cliente", cli.iloc[0]["Cliente"], None, rel.moeda(cli.iloc[0]["Faturamento"])),
    ]
    for _, c in cli.head(3).iterrows():
        r.destaques.append(f"{c['Cliente']} ({c['Cidade']}): {rel.moeda(c['Faturamento'])}, "
                           + f"{c['% do vendedor']:.1f}".replace(".", ",") + f"% da carteira, {int(c['Notas'])} nota(s).")
    # análise e sugestões (regras simples, ditas no texto)
    a = r.analises
    top3 = float(cli.head(3)["% do vendedor"].sum())
    if len(cli) > 3 and top3 >= 60:
        a.append("Os 3 maiores clientes fazem " + f"{top3:.0f}% da carteira no período: perder um deles pesa muito. "
                 "Vale acompanhar esses clientes de perto.")
    uma = cli[cli["Notas"] == 1]
    if len(cli) >= 3 and len(uma) / len(cli) >= 0.5:
        a.append(f"{len(uma)} de {len(cli)} clientes compraram uma vez só no período: oportunidade de recompra.")
    fim_ts = pd.Timestamp(fim) if fim is not None else notas["data"].max()
    parados = cli[(fim_ts - pd.to_datetime(cli["Última compra"])).dt.days >= DIAS_SEM_COMPRAR]
    if not parados.empty:
        a.append(f"{len(parados)} cliente(s) sem comprar há {DIAS_SEM_COMPRAR}+ dias até o fim do período: "
                 + ", ".join(parados["Cliente"].head(5)) + ("..." if len(parados) > 5 else "") + ".")
    med = float(cli["Ticket médio"].median())
    baixos = cli[cli["Ticket médio"] < med / 2]
    if len(cli) >= 4 and not baixos.empty:
        a.append(f"{len(baixos)} cliente(s) com ticket abaixo da metade do típico da carteira ({rel.moeda(med)}): "
                 "pedidos pequenos custam frete e separação.")
    hist = notas[notas["origem_vendedor"] == ORIGEM_CLIENTE]
    if not hist.empty:
        a.append(f"{len(hist)} nota(s) sem pedido ligado receberam este vendedor pelo histórico do cliente (não pelo "
                 "pedido): confira se a carteira mudou.")
    por_uf = cli.assign(UF=cli["Cidade"].str.split("/").str[-1]).groupby("UF").agg(
        Clientes=("Cliente", "count"), Faturamento=("Faturamento", "sum")).sort_values("Faturamento", ascending=False)
    por_uf["% do vendedor"] = por_uf["Faturamento"] / (total or 1.0) * 100
    por_uf = por_uf.reset_index()
    detalhe = notas.rename(columns={"numero": "NF", "data": "Data", "pedido": "Pedido", "destinatario": "Cliente",
                                    "cidade_dest": "Cidade", "uf_dest": "UF", "valor": "Valor cobrado",
                                    "origem_vendedor": "Origem do vendedor"})
    detalhe["CNPJ"] = detalhe["documento_destinatario"].map(formatar_cnpj)
    detalhe = detalhe[["NF", "Data", "Pedido", "Cliente", "CNPJ", "Cidade", "UF", "Valor cobrado", "Origem do vendedor"]]
    fmt_cli = {"Faturamento": "moeda", "% do vendedor": "pct", "Notas": "int", "Ticket médio": "moeda",
               "Primeira compra": "data", "Última compra": "data"}
    from . import curva_abc as ABC
    res_abc = ABC.resumo(ABC.classificar(cli, "Faturamento"), "Faturamento")
    r.destaques.append(ABC.destaque(res_abc, "clientes"))
    r.tabelas = [
        rel.Tabela("Clientes", cli.drop(columns="documento"), fmt_cli, grafico=("barra", "Cliente", "Faturamento"),
                   pdf_linhas=None),
        rel.Tabela("Curva ABC da carteira", ABC.tabela_relatorio(res_abc, "clientes"), ABC.formato_relatorio("clientes"),
                   grafico=("rosca", "Classe", "Faturamento"), pdf_linhas=None),
        rel.Tabela("Por estado", por_uf, {"Clientes": "int", "Faturamento": "moeda", "% do vendedor": "pct"},
                   pdf_linhas=None, pdf_grafico=False),
        rel.Tabela("Notas", detalhe, {"Data": "data", "Valor cobrado": "moeda"}, pdf_linhas=None, detalhe=True),
    ]                                    # notas só no Excel: o PDF fica na análise por cliente
    return r


def _nomes_na_pasta(pasta):
    try:
        import os
        return {e.name for e in os.scandir(pasta) if e.is_file()}
    except OSError:
        return None


def _arquivos_das_notas(notas, pasta_do_ano, modelo, nomes_por_pasta=None):
    """{nf: caminho} dos arquivos `modelo.format(nf)` que existem na TEMP BKP do ano de cada nota. `nomes_por_pasta`:
    cache {pasta: set de nomes} (uma listagem por pasta, não um acesso à rede por nota)."""
    cache = nomes_por_pasta if nomes_por_pasta is not None else {}
    achadas = {}
    for n in notas.itertuples():
        pasta = pasta_do_ano(int(pd.Timestamp(n.data).year))
        if pasta not in cache:
            cache[pasta] = _nomes_na_pasta(pasta)
        nome = modelo.format(int(n.numero))
        if cache[pasta] and nome in cache[pasta]:
            achadas[int(n.numero)] = pasta / nome
    return achadas


def danfes_das_notas(notas, pasta_do_ano, nomes_por_pasta=None):
    """{nf: caminho} das DANFEs (`NF 000281234.pdf`) que existem. `pasta_do_ano(ano)` -> Path."""
    return _arquivos_das_notas(notas, pasta_do_ano, "NF {:09d}.pdf", nomes_por_pasta)


def xmls_das_notas(notas, pasta_do_ano, nomes_por_pasta=None):
    """{nf: caminho} dos XMLs (`XML 000281234.xml`) que existem (01/12: ZIP com DANFEs e XMLs)."""
    return _arquivos_das_notas(notas, pasta_do_ano, "XML {:09d}.xml", nomes_por_pasta)


def zip_danfes_e_xmls(nfs, danfes, xmls):
    """Bytes de um .zip com as pastas DANFE/ e XML/ das NFs pedidas (cópia; os originais não mudam). Devolve
    (bytes, faltando) com faltando = {"DANFE": [nfs], "XML": [nfs]}."""
    import io
    import zipfile
    buf = io.BytesIO()
    faltando = {"DANFE": [], "XML": []}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nf in nfs:
            for tipo, achados in (("DANFE", danfes), ("XML", xmls)):
                caminho = achados.get(int(nf))
                try:
                    if caminho is None:
                        raise FileNotFoundError
                    z.write(caminho, arcname=f"{tipo}/{caminho.name}")
                except OSError:
                    faltando[tipo].append(int(nf))
    return buf.getvalue(), faltando


def zip_das_danfes(caminhos):
    """Bytes de um .zip com os PDFs (cópia; os originais não mudam). Arquivo que sumiu no meio fica de fora."""
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for caminho in caminhos:
            try:
                z.write(caminho, arcname=caminho.name)
            except OSError:
                continue
    return buf.getvalue()
