"""Produtos (09/12, pedido do usuário): análise de vendas por produto, marca, tipo, tamanho e embalagem, com filtros de
cliente, vendedor e UF. Cálculos e a explicação de onde vêm marca e tipo em utils/produtos.py."""
import io
import sqlite3
from contextlib import closing
from datetime import timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Produtos", page_icon="📦", layout="wide")

from utils import curva_abc as ABC, produtos as P, relatorios as rel, vendedores as V  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.data_loader import carregar_dados  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.periodo import filtro_periodo  # noqa: E402
from utils.portal import abas_da_pagina, usuario  # noqa: E402
from utils.ui import aplicar_tema, inject_card_css, metric_card, page_header  # noqa: E402
from utils.visual import destacar_maior  # noqa: E402

inject_card_css()
page_header("Produtos", "Vendas por produto, marca, tipo, tamanho e embalagem. Valor = valor dos produtos vendidos "
            "(com o desconto do item, sem IPI/ST e frete da nota).", "Análise Faturamento")


def conectar():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def inteiro(v):
    return f"{float(v or 0):,.0f}".replace(",", ".")


def pct(v):
    return "" if v is None or pd.isna(v) else f"{v:,.1f}%".replace(",", "X").replace(".", ",").replace("X", ".")


REAIS = st.column_config.NumberColumn(format="R$ %.2f")
UNID = st.column_config.NumberColumn(format="%d")
PCT = st.column_config.NumberColumn(format="%.1f%%")
DATA = st.column_config.DatetimeColumn(format="DD/MM/YYYY")

# ------------------------------------------------------------------ dados e filtros
notas_todas, itens_todos, _, _ = carregar_dados()
_n, _i = rel._normalizar_notas(notas_todas), rel._normalizar_itens(itens_todos)
_datas = _n["data"].dropna()
ini, fim = filtro_periodo("prod", primeira=_datas.min().date() if not _datas.empty else None,
                          ultima=_datas.max().date() if not _datas.empty else None)


@st.cache_data(ttl=300, show_spinner="Organizando os produtos...")
def _base(versao, ini_h, fim_h):
    """Itens de VENDA e de BONIFICAÇÃO de todo o histórico até `fim_h`, já com marca, tipo e vendedor."""
    n, i = rel._filtrar_periodo(_n, _i, ini_h, fim_h)
    i = i[i["tipo_operacao"].isin(["VENDA", "BONIFICACAO"])]
    with conectar() as conn:
        vend = V.notas_com_vendedor(conn, n, i)
        por_nf = dict(zip(vend["numero"], vend["vendedor"]))
        return P.classificar(i, n, conn, por_nf)


_versao = (len(_i), float(_i["valor_liquido"].sum()), len(_n))
historico = _base(_versao, _datas.min() if not _datas.empty else ini, fim)
venda_hist = historico[historico["tipo_operacao"] == "VENDA"]

with st.container(border=True):
    st.caption("Filtros (vazio = todos)")
    c1, c2, c3, c4 = st.columns(4)
    f_marca = c1.multiselect("Marca", sorted(venda_hist["marca"].unique()), key="prod_marca", placeholder="todas")
    f_tipo = c2.multiselect("Tipo", sorted(venda_hist["tipo"].unique()), key="prod_tipo", placeholder="todos")
    f_emb = c3.multiselect("Embalagem", sorted(venda_hist["embalagem"].unique()), key="prod_emb", placeholder="todas")
    f_tam = c4.multiselect("Tamanho", sorted(t for t in venda_hist["tamanho"].unique() if t), key="prod_tam",
                           placeholder="todos")
    c5, c6, c7, c8 = st.columns(4)
    f_prod = c5.text_input("Produto contém", key="prod_texto", placeholder="ex.: CREATINE, 900G, BAUNILHA")
    f_cli = c6.multiselect("Cliente", sorted(venda_hist["cliente"].unique()), key="prod_cliente", placeholder="todos")
    f_vend = c7.multiselect("Vendedor", sorted(venda_hist["vendedor"].unique()), key="prod_vendedor",
                            placeholder="todos")
    f_uf = c8.multiselect("UF", sorted(u for u in venda_hist["uf"].unique() if u), key="prod_uf", placeholder="todas")


def filtrar(d):
    if f_marca:
        d = d[d["marca"].isin(f_marca)]
    if f_tipo:
        d = d[d["tipo"].isin(f_tipo)]
    if f_emb:
        d = d[d["embalagem"].isin(f_emb)]
    if f_tam:
        d = d[d["tamanho"].isin(f_tam)]
    if f_prod.strip():
        for palavra in f_prod.upper().split():
            d = d[d["produto"].str.upper().str.contains(palavra, regex=False)]
    if f_cli:
        d = d[d["cliente"].isin(f_cli)]
    if f_vend:
        d = d[d["vendedor"].isin(f_vend)]
    if f_uf:
        d = d[d["uf"].isin(f_uf)]
    return d


hist_f = filtrar(historico)
_ini_ts, _fim_ts = pd.Timestamp(ini), pd.Timestamp(fim) + pd.Timedelta(days=1)
no_periodo = hist_f[(hist_f["data"] >= _ini_ts) & (hist_f["data"] < _fim_ts)]
venda = no_periodo[no_periodo["tipo_operacao"] == "VENDA"]
bonif = no_periodo[no_periodo["tipo_operacao"] == "BONIFICACAO"]
_dias = (pd.Timestamp(fim) - pd.Timestamp(ini)).days + 1
_fim_a = pd.Timestamp(ini) - timedelta(days=1)
_ini_a = _fim_a - timedelta(days=_dias - 1)
anterior = hist_f[(hist_f["tipo_operacao"] == "VENDA") & (hist_f["data"] >= _ini_a)
                  & (hist_f["data"] < _fim_a + pd.Timedelta(days=1))]

# ------------------------------------------------------------------ cards
total, total_ant = venda["valor_liquido"].sum(), anterior["valor_liquido"].sum()
var = f"{pct((total - total_ant) / total_ant * 100)} x período anterior" if total_ant else "sem período anterior"
k = st.columns(5)
with k[0]:
    metric_card("valor vendido", moeda(total), var, ajuda="Soma do valor dos produtos vendidos (com o desconto do "
                "item). Não inclui IPI, ST e frete da nota, por isso é um pouco menor que o faturamento.")
with k[1]:
    metric_card("unidades", inteiro(venda["qtd"].sum()), "vendidas")
with k[2]:
    pm = total / venda["qtd"].sum() if venda["qtd"].sum() else 0
    metric_card("preço médio", moeda(pm), "por unidade")
with k[3]:
    metric_card("produtos", inteiro(venda["produto"].nunique()), f"{venda['marca'].nunique()} marcas")
with k[4]:
    metric_card("clientes", inteiro(venda["documento"].nunique()), f"{venda['numero'].nunique()} notas")

if venda.empty:
    st.info("Nenhuma venda no período e filtros escolhidos.")

ABAS = [("geral", "Visão geral"), ("ranking", "Ranking de produtos"), ("abc", "Curva ABC"), ("ficha", "Ficha do produto"),
        ("alertas", "Parados e em queda"), ("bonificacao", "Bonificação"), ("nomes", "Nomes de marcas e tipos")]
abas = abas_da_pagina("faturamento/Produtos", ABAS)


def barras(tabela, coluna, titulo):
    if tabela.empty:
        return
    t = tabela.head(15)
    fig = px.bar(t, x="valor", y=coluna, orientation="h", text=t["valor"].map(moeda), title=titulo)
    fig.update_yaxes(autorange="reversed", title="")
    aplicar_tema(fig, height=max(300, 32 * len(t) + 80))
    fig.update_layout(xaxis_title="", margin=dict(l=10, r=130, t=40, b=20))
    fig.update_traces(textposition="outside", cliponaxis=False)
    destacar_maior(fig)
    st.plotly_chart(fig, width="stretch")


def tabela_resumo(t, coluna, rotulo):
    dataframe_brl(t.rename(columns={coluna: rotulo}), hide_index=True, width="stretch", column_config={
        "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
        "pct": st.column_config.NumberColumn("% do total", format="%.1f%%"),
        "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
        "preco_medio": st.column_config.NumberColumn("Preço médio", format="R$ %.2f"),
        "produtos": "Produtos", "clientes": "Clientes", "notas": "Notas"})


# ------------------------------------------------------------------ visão geral
if "geral" in abas:
    with abas["geral"]:
        por_marca, por_tipo = P.resumo_por(venda, "marca"), P.resumo_por(venda, "tipo")
        a, b = st.columns(2)
        with a:
            barras(por_marca, "marca", "Por marca")
        with b:
            barras(por_tipo, "tipo", "Por tipo")
        st.subheader("Evolução por mês")
        abrir = st.radio("Separar por", ["marca", "tipo", "embalagem"], horizontal=True, key="prod_evol")
        ev = P.evolucao(venda, abrir)
        if not ev.empty:
            fig = px.bar(ev, x="mes", y="valor", color=abrir, labels={"mes": "", "valor": "", abrir: abrir.title()})
            aplicar_tema(fig, height=420)
            fig.update_xaxes(tickformat="%m/%Y", dtick="M1")
            st.plotly_chart(fig, width="stretch")
        a, b = st.columns(2)
        with a:
            st.markdown("**Marcas**")
            tabela_resumo(por_marca, "marca", "Marca")
        with b:
            st.markdown("**Tipos**")
            tabela_resumo(por_tipo, "tipo", "Tipo")
        a, b = st.columns(2)
        with a:
            st.markdown("**Embalagem**")
            tabela_resumo(P.resumo_por(venda, "embalagem"), "embalagem", "Embalagem")
        with b:
            st.markdown("**Tamanho** (lido da descrição)")
            tabela_resumo(P.resumo_por(venda[venda["tamanho"] != ""], "tamanho"), "tamanho", "Tamanho")

# ------------------------------------------------------------------ ranking
ranking = P.ranking_produtos(venda)
# 10/12: classe ABC de cada produto no ranking (limites padrão 80/95; a aba Curva ABC deixa trocar)
if not ranking.empty:
    ranking = ranking.merge(ABC.classificar(ranking, "valor")[["produto", "classe"]], on="produto", how="left")
    ranking.insert(0, "classe", ranking.pop("classe"))
if "ranking" in abas:
    with abas["ranking"]:
        comp = P.comparar_periodos(venda, anterior)
        r = ranking.merge(comp[["produto", "anterior", "variacao"]], on="produto", how="left")
        st.caption(f"{len(r)} produtos. Período anterior: {_ini_a:%d/%m/%Y} a {_fim_a:%d/%m/%Y} (mesmo tamanho).")
        dataframe_brl(r, hide_index=True, width="stretch", height=520, column_config={
            "classe": st.column_config.TextColumn("ABC", width="small", help="Curva ABC: A = produtos que somam até 80% "
                                                  "do valor, B = até 95%, C = o resto (aba Curva ABC)."),
            "produto": "Produto", "codigo": "Código", "marca": "Marca", "tipo": "Tipo", "tamanho": "Tamanho",
            "embalagem": "Embalagem", "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
            "pct": st.column_config.NumberColumn("% do total", format="%.2f%%"),
            "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
            "preco_medio": st.column_config.NumberColumn("Preço médio", format="R$ %.2f"),
            "desconto_pct": st.column_config.NumberColumn("Desconto médio", format="%.1f%%"),
            "clientes": "Clientes", "notas": "Notas",
            "ultima_venda": st.column_config.DatetimeColumn("Última venda", format="DD/MM/YYYY"),
            "anterior": st.column_config.NumberColumn("Período anterior", format="R$ %.2f"),
            "variacao": st.column_config.NumberColumn("Variação", format="%.1f%%")})
        if st.button("Preparar o Excel", key="prod_excel"):
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine="openpyxl") as w:
                r.to_excel(w, sheet_name="Produtos", index=False)
                P.resumo_por(venda, "marca").to_excel(w, sheet_name="Marcas", index=False)
                P.resumo_por(venda, "tipo").to_excel(w, sheet_name="Tipos", index=False)
                venda[["data", "numero", "cliente", "uf", "vendedor", "codigo", "produto", "marca", "tipo", "tamanho",
                       "embalagem", "qtd", "valor_bruto", "desconto_item", "valor_liquido"]] \
                    .assign(data=lambda d: pd.to_datetime(d["data"]).dt.strftime("%d/%m/%Y")) \
                    .to_excel(w, sheet_name="Itens vendidos", index=False)
            st.download_button("⬇️ Baixar o Excel", buf.getvalue(), width="content",
                               file_name=f"Relatorio Produtos {pd.Timestamp(ini):%d-%m-%Y} a {pd.Timestamp(fim):%d-%m-%Y}.xlsx")

# ------------------------------------------------------------------ curva ABC (10/12)
if "abc" in abas:
    with abas["abc"]:
        st.caption("Curva ABC: do maior para o menor valor vendido no período (com os filtros acima). A = os que somam "
                   "até 80% do valor, B = até 95%, C = o resto. Serve para decidir onde pôr atenção: estoque, preço e "
                   "negociação nos A; revisar os C (muitos itens que vendem pouco).")
        de = st.segmented_control("Curva de", ["Produtos", "Marcas", "Clientes"], default="Produtos", key="prod_abc_de")
        if de == "Marcas":
            ABC.mostrar(P.resumo_por(venda, "marca"), "marca", "valor", "marcas", "prod_abc_marca",
                        colunas=["unidades", "produtos", "clientes"],
                        column_config={"marca": "Marca", "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
                                       "produtos": "Produtos", "clientes": "Clientes"})
        elif de == "Clientes":
            cli = (venda.groupby("documento").agg(cliente=("cliente", "first"), uf=("uf", "first"),
                                                  valor=("valor_liquido", "sum"), produtos=("produto", "nunique"),
                                                  notas=("numero", "nunique")).reset_index())
            ABC.mostrar(cli, "cliente", "valor", "clientes", "prod_abc_cli", colunas=["uf", "produtos", "notas"],
                        column_config={"cliente": "Cliente", "uf": "UF", "produtos": "Produtos", "notas": "Notas"})
        else:
            ABC.mostrar(ranking.drop(columns="classe", errors="ignore"), "produto", "valor", "produtos", "prod_abc_prod",
                        colunas=["marca", "tipo", "unidades", "clientes"],
                        column_config={"produto": "Produto", "marca": "Marca", "tipo": "Tipo",
                                       "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
                                       "clientes": "Clientes"})

# ------------------------------------------------------------------ ficha
if "ficha" in abas:
    with abas["ficha"]:
        if ranking.empty:
            st.info("Nenhum produto vendido no período e filtros escolhidos.")
        else:
            produto = st.selectbox("Produto (do mais vendido ao menos vendido)", ranking["produto"].tolist(),
                                   key="prod_ficha")
            linha = ranking[ranking["produto"] == produto].iloc[0]
            k = st.columns(4)
            with k[0]:
                metric_card("valor", moeda(linha["valor"]), pct(linha["pct"]) + " do total")
            with k[1]:
                metric_card("unidades", inteiro(linha["unidades"]), f"preço médio {moeda(linha['preco_medio'])}")
            with k[2]:
                metric_card("clientes", inteiro(linha["clientes"]), f"{int(linha['notas'])} notas")
            with k[3]:
                metric_card("marca e tipo", str(linha["marca"]), f"{linha['tipo']} · {linha['codigo'] or 'sem código'}")
            clientes, ufs, vendedores, _ = P.ficha(venda, produto)
            _, _, _, mensal = P.ficha(hist_f[hist_f["tipo_operacao"] == "VENDA"], produto)
            if not mensal.empty:
                st.markdown("**Histórico completo: valor e preço médio por mês**")
                a, b = st.columns(2)
                with a:
                    fig = px.bar(mensal, x="mes", y="valor", labels={"mes": "", "valor": ""})
                    aplicar_tema(fig, height=300)
                    fig.update_xaxes(tickformat="%m/%Y", dtick="M1")
                    st.plotly_chart(fig, width="stretch")
                with b:
                    fig = px.line(mensal, x="mes", y="preco_medio", markers=True, labels={"mes": "", "preco_medio": ""})
                    aplicar_tema(fig, height=300)
                    fig.update_xaxes(tickformat="%m/%Y", dtick="M1")
                    st.plotly_chart(fig, width="stretch")
            st.markdown("**Quem comprou no período**")
            dataframe_brl(clientes, hide_index=True, width="stretch", column_config={
                "cliente": "Cliente", "documento": "CNPJ/CPF", "valor": st.column_config.NumberColumn(
                    "Valor", format="R$ %.2f"), "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
                "notas": "Notas", "ultima": st.column_config.DatetimeColumn("Última compra", format="DD/MM/YYYY")})
            a, b = st.columns(2)
            with a:
                st.markdown("**Por UF**")
                dataframe_brl(ufs, hide_index=True, width="stretch", column_config={
                    "uf": "UF", "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
                    "unidades": st.column_config.NumberColumn("Unidades", format="%d")})
            with b:
                st.markdown("**Por vendedor**")
                dataframe_brl(vendedores, hide_index=True, width="stretch", column_config={
                    "vendedor": "Vendedor", "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
                    "unidades": st.column_config.NumberColumn("Unidades", format="%d"), "clientes": "Clientes"})

# ------------------------------------------------------------------ alertas
if "alertas" in abas:
    with abas["alertas"]:
        dias = st.number_input("Sem venda há mais de (dias)", 15, 365, 60, step=15, key="prod_dias")
        hist_venda = hist_f[(hist_f["tipo_operacao"] == "VENDA") & (hist_f["data"] < _fim_ts)]
        par = P.parados(hist_venda, fim, int(dias))
        st.subheader(f"Pararam de vender ({len(par)})")
        st.caption("Produtos que já venderam e não aparecem em nenhuma nota de venda há mais dias que o escolhido, "
                   "até o fim do período. Pode ser produto descontinuado, sem estoque ou cliente que deixou de pedir.")
        dataframe_brl(par, hide_index=True, width="stretch", column_config={
            "produto": "Produto", "marca": "Marca", "tipo": "Tipo",
            "ultima_venda": st.column_config.DatetimeColumn("Última venda", format="DD/MM/YYYY"),
            "dias_sem_venda": "Dias sem venda",
            "valor_historico": st.column_config.NumberColumn("Vendido no histórico", format="R$ %.2f"),
            "clientes": "Clientes"})
        st.subheader("Maiores quedas x período anterior")
        comp = P.comparar_periodos(venda, anterior)
        queda = comp[comp["diferenca"] < 0].sort_values("diferenca").head(30)
        st.caption(f"Período anterior: {_ini_a:%d/%m/%Y} a {_fim_a:%d/%m/%Y}. Em períodos curtos (poucos dias) a "
                   "variação oscila muito: compare de preferência meses fechados.")
        dataframe_brl(queda, hide_index=True, width="stretch", column_config={
            "produto": "Produto", "valor": st.column_config.NumberColumn("No período", format="R$ %.2f"),
            "anterior": st.column_config.NumberColumn("Período anterior", format="R$ %.2f"),
            "variacao": st.column_config.NumberColumn("Variação", format="%.1f%%"),
            "diferenca": st.column_config.NumberColumn("Diferença", format="R$ %.2f")})
        st.subheader("Maiores altas")
        alta = comp[comp["diferenca"] > 0].sort_values("diferenca", ascending=False).head(30)
        dataframe_brl(alta, hide_index=True, width="stretch", column_config={
            "produto": "Produto", "valor": st.column_config.NumberColumn("No período", format="R$ %.2f"),
            "anterior": st.column_config.NumberColumn("Período anterior", format="R$ %.2f"),
            "variacao": st.column_config.NumberColumn("Variação", format="%.1f%%"),
            "diferenca": st.column_config.NumberColumn("Diferença", format="R$ %.2f")})

# ------------------------------------------------------------------ bonificação
if "bonificacao" in abas:
    with abas["bonificacao"]:
        st.caption("Itens bonificados (vão dentro das notas de venda ou em notas próprias). Não entram no valor vendido.")
        k = st.columns(3)
        with k[0]:
            metric_card("bonificado", moeda(bonif["valor_liquido"].sum()), "valor dos itens")
        with k[1]:
            metric_card("unidades", inteiro(bonif["qtd"].sum()), "bonificadas")
        with k[2]:
            proporcao = bonif["valor_liquido"].sum() / total * 100 if total else 0
            metric_card("bonificação x venda", pct(proporcao), "do valor vendido")
        a, b = st.columns(2)
        with a:
            barras(P.resumo_por(bonif, "marca"), "marca", "Bonificado por marca")
        with b:
            barras(P.resumo_por(bonif, "cliente"), "cliente", "Clientes que mais receberam")
        dataframe_brl(P.ranking_produtos(bonif)[["produto", "marca", "tipo", "valor", "unidades", "clientes", "notas"]],
                      hide_index=True, width="stretch", column_config={
                          "produto": "Produto", "marca": "Marca", "tipo": "Tipo",
                          "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
                          "unidades": st.column_config.NumberColumn("Unidades", format="%d"),
                          "clientes": "Clientes", "notas": "Notas"})

# ------------------------------------------------------------------ nomes
if "nomes" in abas:
    with abas["nomes"]:
        st.caption("Marca e tipo vêm do código do produto no Protheus: PA **29** **CHEF** .0004 = grupo 29, marca CHEF. "
                   "Os nomes abaixo são uma sugestão tirada das descrições; corrija o que estiver errado e salve. "
                   "Nada é apagado: cada correção fica registrada.")
        pode_editar = esta_maquina()
        if not pode_editar:
            st.info("Consulta: só este computador (com a permissão de alterar dados) corrige os nomes.")
        with conectar() as conn:
            atuais = P.nomes(conn)
        vistos = historico.assign(valor=historico["valor_liquido"])
        for tipo, coluna, rotulo in (("grupo", "grupo", "Grupo"), ("marca", "sigla", "Sigla")):
            usados = vistos[vistos[coluna] != ""].groupby(coluna).agg(
                exemplo=("produto", "first"), itens=("produto", "size")).reset_index()
            usados["nome"] = usados[coluna].map(lambda c: atuais[tipo].get(c, ""))
            usados = usados.sort_values(coluna)[[coluna, "nome", "exemplo", "itens"]]
            st.markdown(f"**{'Tipos (grupo do código)' if tipo == 'grupo' else 'Marcas (sigla do código)'}**")
            editado = st.data_editor(usados, hide_index=True, width="stretch", disabled=not pode_editar,
                                     key=f"prod_nomes_{tipo}", column_config={
                                         coluna: st.column_config.TextColumn(rotulo, disabled=True),
                                         "nome": st.column_config.TextColumn("Nome"),
                                         "exemplo": st.column_config.TextColumn("Exemplo de produto", disabled=True),
                                         "itens": st.column_config.NumberColumn("Itens", disabled=True)})
            if pode_editar and st.button("💾 Salvar nomes", key=f"prod_salvar_{tipo}"):
                mudou = {c: n for c, n, o in zip(editado[coluna], editado["nome"], usados["nome"]) if (n or "") != o}
                with closing(get_connection()) as rw:
                    n = P.salvar_nomes(rw, tipo, mudou, (usuario() or {}).get("login", ""))
                _base.clear()
                st.success(f"{n} nome(s) gravado(s).")
                st.rerun()
