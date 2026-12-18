"""Relatório de Produtos e as tabelas de produto do relatório de Vendas (09/12, pedido do usuário: "coloque essas
informações de produtos em relatórios, no de venda e um próprio").

Mesmas contas da página Produtos (`utils/produtos.py`): marca e tipo pelo código do produto no Protheus, valor = valor
dos produtos vendidos (`valor_liquido` dos itens de VENDA, sem IPI/ST/frete da nota), bonificação à parte.
Devolve `relatorios.Relatorio` (prefixo "Produtos"): a página Relatórios mostra e o mesmo motor gera Excel e PDF.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd

from . import curva_abc as ABC
from . import produtos as P
from . import relatorios as rel

PREFIXO = "Produtos"
TABELAS = ["Por marca", "Por tipo", "Evolução mensal por marca", "Por embalagem", "Por tamanho", "Curva ABC de produtos",
           "Ranking de produtos",
           "Maiores quedas", "Maiores altas", "Parados há 60 dias", "Bonificação por produto", "Itens vendidos"]
DETALHE = {"Itens vendidos"}
RESUMIDO = ["Por marca", "Por tipo", "Curva ABC de produtos", "Ranking de produtos"]
DIAS_PARADO = 60

# tabelas de produto que entram também no relatório de Vendas (logo depois de "Top produtos")
TABELAS_NA_VENDA = ["Por marca", "Por tipo"]


def registrar():
    """Põe as seções nas listas do motor de relatórios (idempotente)."""
    rel.TABELAS_DISPONIVEIS.setdefault(PREFIXO, TABELAS)
    rel.RESUMIDO_TABELAS.setdefault(PREFIXO, RESUMIDO)
    rel.TABELAS_DETALHE.update(DETALHE)
    vendas = rel.TABELAS_DISPONIVEIS["Vendas"]
    for nome in reversed(TABELAS_NA_VENDA):
        if nome not in vendas:
            vendas.insert(vendas.index("Top produtos") + 1 if "Top produtos" in vendas else len(vendas), nome)


registrar()

F_RESUMO = {"Valor": "moeda", "% do total": "pct", "Unidades": "int", "Preço médio": "moeda", "Produtos": "int",
            "Clientes": "int", "Notas": "int"}


def classificados(conn, notas, itens, inicio, fim, ufs=None, clientes=None, com_historico=False):
    """Itens de VENDA e BONIFICAÇÃO com marca/tipo/vendedor. `notas`/`itens` crus (carregar_dados).
    com_historico=True: do início do banco até `fim` (para período anterior e parados)."""
    from . import vendedores as V
    n, i = rel._normalizar_notas(notas), rel._normalizar_itens(itens)
    ini = n["data"].min() if com_historico else inicio
    n, i = rel._filtrar_periodo(n, i, ini, fim, ufs, clientes)
    i = i[i["tipo_operacao"].isin(["VENDA", "BONIFICACAO"])]
    vend = V.notas_com_vendedor(conn, n, i)
    return P.classificar(i, n, conn, dict(zip(vend["numero"], vend["vendedor"])))


def tabela_resumo(df, coluna, rotulo):
    t = P.resumo_por(df, coluna)
    return t.rename(columns={coluna: rotulo, "valor": "Valor", "pct": "% do total", "unidades": "Unidades",
                             "preco_medio": "Preço médio", "produtos": "Produtos", "clientes": "Clientes",
                             "notas": "Notas"}).reset_index(drop=True)


def tabelas_para_vendas(df_venda):
    """Tabelas "Por marca" e "Por tipo" para o relatório de Vendas."""
    return [rel.Tabela("Por marca", tabela_resumo(df_venda, "marca", "Marca"), F_RESUMO,
                       grafico=("barra", "Marca", "Valor"), pdf_linhas=15),
            rel.Tabela("Por tipo", tabela_resumo(df_venda, "tipo", "Tipo"), F_RESUMO,
                       grafico=("barra", "Tipo", "Valor"), pdf_linhas=15)]


def acrescentar_ao_de_vendas(relatorio, conn, notas, itens, inicio, fim, ufs=None, clientes=None):
    """Relatório de Vendas: marca e tipo na tabela "Top produtos" e as tabelas Por marca / Por tipo depois dela."""
    if relatorio.vazio:
        return relatorio
    df = classificados(conn, notas, itens, inicio, fim, ufs, clientes)
    venda = df[df["tipo_operacao"] == "VENDA"]
    if venda.empty:
        return relatorio
    marca = venda.groupby("produto")["marca"].first()
    tipo = venda.groupby("produto")["tipo"].first()
    novas = []
    for t in relatorio.tabelas:
        if t.nome == "Top produtos" and "Produto" in t.df.columns:
            d = t.df.copy()
            d.insert(1, "Marca", d["Produto"].map(marca).fillna(""))
            d.insert(2, "Tipo", d["Produto"].map(tipo).fillna(""))
            t = rel.Tabela(t.nome, d, t.fmt, t.grafico, t.pdf_linhas, t.detalhe, t.pdf_grafico)
            novas.append(t)
            novas.extend(tabelas_para_vendas(venda))
        else:
            novas.append(t)
    relatorio.tabelas = novas
    m = tabela_resumo(venda, "marca", "Marca")
    if not m.empty:
        relatorio.destaques.append(f"Marca líder: {m.iloc[0]['Marca']} ({rel._p(m.iloc[0]['% do total'])}% do valor "
                                   f"dos produtos vendidos).")
    return relatorio


def montar(conn, notas, itens, inicio, fim, ufs=None, clientes=None):
    r = rel.Relatorio(prefixo=PREFIXO, titulo="Produtos")
    hist = classificados(conn, notas, itens, inicio, fim, ufs, clientes, com_historico=True)
    ini_ts, fim_ts = pd.Timestamp(inicio), pd.Timestamp(fim) + pd.Timedelta(days=1)
    periodo = hist[(hist["data"] >= ini_ts) & (hist["data"] < fim_ts)]
    venda = periodo[periodo["tipo_operacao"] == "VENDA"]
    bonif = periodo[periodo["tipo_operacao"] == "BONIFICACAO"]
    if venda.empty:
        r.vazio = True
        return r
    dias = (pd.Timestamp(fim) - pd.Timestamp(inicio)).days + 1
    fim_a = pd.Timestamp(inicio) - timedelta(days=1)
    ini_a = fim_a - timedelta(days=dias - 1)
    anterior = hist[(hist["tipo_operacao"] == "VENDA") & (hist["data"] >= ini_a) & (hist["data"] < fim_a + timedelta(days=1))]

    total, total_a = float(venda["valor_liquido"].sum()), float(anterior["valor_liquido"].sum())
    unidades = float(venda["qtd"].sum())
    var = rel._variacao(total, total_a)
    r.kpis = [
        ("Valor vendido", total, "moeda", "produtos, com o desconto do item (sem IPI/ST/frete)"),
        ("Unidades", unidades, "int", "vendidas"),
        ("Preço médio", total / unidades if unidades else 0, "moeda", "por unidade"),
        ("Produtos", venda["produto"].nunique(), "int", f"{venda['marca'].nunique()} marcas"),
        ("Clientes", venda["documento"].nunique(), "int", f"{venda['numero'].nunique()} notas"),
        ("Bonificado", float(bonif["valor_liquido"].sum()), "moeda", "fora do valor vendido"),
    ]

    por_marca = tabela_resumo(venda, "marca", "Marca")
    por_tipo = tabela_resumo(venda, "tipo", "Tipo")
    ev = P.evolucao(venda, "marca")
    mensal = ev.pivot_table(index="mes", columns="marca", values="valor", aggfunc="sum", fill_value=0).reset_index()
    mensal.insert(0, "Mês", mensal.pop("mes").dt.strftime("%m/%Y"))
    mensal.columns.name = None
    mensal["Total"] = mensal.drop(columns="Mês").sum(axis=1)

    rk = P.ranking_produtos(venda)
    comp = P.comparar_periodos(venda, anterior)
    rk = rk.merge(comp[["produto", "anterior", "variacao"]], on="produto", how="left")
    abc = ABC.classificar(rk, "valor")                     # 10/12: curva ABC (mesma ordem do ranking: maior valor)
    res_abc = ABC.resumo(abc, "valor")
    rk = rk.merge(abc[["produto", "classe", "pct_acum"]], on="produto", how="left")
    rk.insert(0, "Posição", range(1, len(rk) + 1))
    rk.insert(1, "ABC", rk.pop("classe"))
    rk.insert(rk.columns.get_loc("pct") + 1, "% acumulado", rk.pop("pct_acum"))
    ranking = rk.rename(columns={
        "produto": "Produto", "codigo": "Código", "marca": "Marca", "tipo": "Tipo", "tamanho": "Tamanho",
        "embalagem": "Embalagem", "valor": "Valor", "pct": "% do total", "unidades": "Unidades",
        "preco_medio": "Preço médio", "desconto_pct": "Desconto médio %", "clientes": "Clientes", "notas": "Notas",
        "ultima_venda": "Última venda", "anterior": "Período anterior", "variacao": "Variação %"})
    f_rank = {**F_RESUMO, "Desconto médio %": "pct", "Última venda": "data", "Período anterior": "moeda",
              "Variação %": "pct", "Posição": "int", "% acumulado": "pct"}

    def _variacoes(d):
        return d.rename(columns={"produto": "Produto", "valor": "No período", "anterior": "Período anterior",
                                 "variacao": "Variação %", "diferenca": "Diferença"}).reset_index(drop=True)
    f_var = {"No período": "moeda", "Período anterior": "moeda", "Variação %": "pct", "Diferença": "moeda"}
    quedas = _variacoes(comp[comp["diferenca"] < 0].sort_values("diferenca"))
    altas = _variacoes(comp[comp["diferenca"] > 0].sort_values("diferenca", ascending=False))

    par = P.parados(hist[(hist["tipo_operacao"] == "VENDA") & (hist["data"] < fim_ts)], fim, DIAS_PARADO).rename(
        columns={"produto": "Produto", "marca": "Marca", "tipo": "Tipo", "ultima_venda": "Última venda",
                 "dias_sem_venda": "Dias sem venda", "valor_historico": "Vendido no histórico",
                 "clientes": "Clientes"}).reset_index(drop=True)

    bon = P.ranking_produtos(bonif)[["produto", "marca", "tipo", "valor", "unidades", "clientes", "notas"]].rename(
        columns={"produto": "Produto", "marca": "Marca", "tipo": "Tipo", "valor": "Valor", "unidades": "Unidades",
                 "clientes": "Clientes", "notas": "Notas"})

    itens_v = venda.sort_values(["data", "numero"], ascending=[False, False])
    detalhe = pd.DataFrame({
        "Data": pd.to_datetime(itens_v["data"]),
        "Nota": itens_v["numero"], "Cliente": itens_v["cliente"], "UF": itens_v["uf"], "Vendedor": itens_v["vendedor"],
        "Código": itens_v["codigo"], "Produto": itens_v["produto"], "Marca": itens_v["marca"], "Tipo": itens_v["tipo"],
        "Quantidade": itens_v["qtd"], "Valor bruto": itens_v["valor_bruto"], "Desconto": itens_v["desconto_item"],
        "Valor": itens_v["valor_liquido"]}).reset_index(drop=True)

    r.tabelas = [
        rel.Tabela("Por marca", por_marca, F_RESUMO, grafico=("barra", "Marca", "Valor"), pdf_linhas=15),
        rel.Tabela("Por tipo", por_tipo, F_RESUMO, grafico=("barra", "Tipo", "Valor"), pdf_linhas=15),
        rel.Tabela("Evolução mensal por marca", mensal, {c: "moeda" for c in mensal.columns if c != "Mês"},
                   pdf_linhas=None, pdf_grafico=False),
        rel.Tabela("Por embalagem", tabela_resumo(venda, "embalagem", "Embalagem"), F_RESUMO, pdf_linhas=None),
        rel.Tabela("Por tamanho", tabela_resumo(venda[venda["tamanho"] != ""], "tamanho", "Tamanho"), F_RESUMO,
                   pdf_linhas=10),
        rel.Tabela("Curva ABC de produtos", ABC.tabela_relatorio(res_abc, "produtos", "Valor"),
                   ABC.formato_relatorio("produtos", "Valor"), grafico=("rosca", "Classe", "Valor"), pdf_linhas=None),
        rel.Tabela("Ranking de produtos", ranking, f_rank, grafico=("barra", "Produto", "Valor"), pdf_linhas=20,
                   pdf_grafico=False),
        rel.Tabela("Maiores quedas", quedas, f_var, pdf_linhas=10),
        rel.Tabela("Maiores altas", altas, f_var, pdf_linhas=10),
        rel.Tabela(f"Parados há {DIAS_PARADO} dias", par,
                   {"Última venda": "data", "Dias sem venda": "int", "Vendido no histórico": "moeda", "Clientes": "int"},
                   pdf_linhas=15),
        rel.Tabela("Bonificação por produto", bon, {"Valor": "moeda", "Unidades": "int", "Clientes": "int",
                                                    "Notas": "int"}, pdf_linhas=10),
        rel.Tabela("Itens vendidos", detalhe, {"Data": "data", "Quantidade": "num", "Valor bruto": "moeda",
                                               "Desconto": "moeda", "Valor": "moeda"}, pdf_linhas=None, detalhe=True),
    ]

    d = r.destaques
    d.append(f"Valor vendido de {rel.moeda(total)} em {f"{int(unidades):,}".replace(",", ".")} unidades de {venda['produto'].nunique()} "
             f"produtos ({venda['marca'].nunique()} marcas), preço médio de {rel.moeda(total / unidades if unidades else 0)}.")
    if var is not None:
        d.append(f"{rel._p(abs(var))}% {'acima' if var >= 0 else 'abaixo'} do período anterior equivalente "
                 f"({rel.moeda(total_a)}, {ini_a:%d/%m/%Y} a {fim_a:%d/%m/%Y}).")
    d.append(f"Marca líder: {por_marca.iloc[0]['Marca']} ({rel._p(por_marca.iloc[0]['% do total'])}% do valor); "
             f"tipo líder: {por_tipo.iloc[0]['Tipo']} ({rel._p(por_tipo.iloc[0]['% do total'])}%).")
    d.append(f"Produto mais vendido: {ranking.iloc[0]['Produto']} ({rel.moeda(ranking.iloc[0]['Valor'])}).")
    d.append(ABC.destaque(res_abc, "produtos"))
    if len(ranking) >= 10:
        d.append(f"Os 10 maiores produtos somam {rel._p(ranking['% do total'].head(10).sum())}% do valor.")
    if not quedas.empty:
        q = quedas.iloc[0]
        d.append(f"Maior queda: {q['Produto']} ({rel.moeda(q['Diferença'])} x período anterior).")
    if not par.empty:
        d.append(f"{len(par)} produto(s) sem venda há mais de {DIAS_PARADO} dias (veja \"Parados\").")
    r.avisos.append("Valor = valor dos produtos vendidos (com o desconto do item). Não inclui IPI, ST e frete da nota, "
                    "por isso fica um pouco abaixo do faturamento do relatório de Vendas.")
    return r
