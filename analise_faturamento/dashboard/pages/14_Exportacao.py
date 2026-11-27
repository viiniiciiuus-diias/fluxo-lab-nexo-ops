"""Exportação: notas de venda para o exterior (CFOP 7xxx), países e produtos (12/11)."""

import sqlite3
from contextlib import closing

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import exportacao  # noqa: E402
from utils.auth import require_login  # noqa: E402
from utils.operation_pages import moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Exportação", page_icon="🌎", layout="wide")
require_login()
inject_card_css()
page_header("Exportação", "Notas com CFOP 7xxx: clientes, países, embarque e produtos. Valor = valor da NF.",
            "Análise Faturamento")


def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


@st.cache_data(ttl=300, show_spinner="Lendo as notas de exportação...")
def carregar(versao):
    with _ro() as conn:
        notas = pd.read_sql_query(
            """SELECT n.numero, n.data, n.destinatario, n.cidade_dest, n.valor_total, n.status
               FROM notas n WHERE substr(n.chave_nfe, 7, 14) = '11444777000161' AND EXISTS (
                   SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.cfop LIKE '7%')""", conn)
        itens = pd.read_sql_query(
            """SELECT n.numero, i.produto, i.qtd, i.unidade, i.valor_liquido, i.cfop
               FROM itens i JOIN notas n ON n.id = i.nota_id
               WHERE substr(n.chave_nfe, 7, 14) = '11444777000161' AND i.cfop LIKE '7%'""", conn)
        xml = exportacao.dados_xml(conn, list(notas["numero"]))
    notas["pais"] = notas["numero"].map(lambda n: xml.get(int(n), {}).get("pais") or "?")
    notas["embarque"] = notas["numero"].map(
        lambda n: " / ".join(x for x in (xml.get(int(n), {}).get("local_embarque"),
                                         xml.get(int(n), {}).get("uf_embarque")) if x) or "?")
    return notas, itens


versao = DB_PATH.stat().st_mtime if DB_PATH.exists() else 0
notas, itens = carregar(versao)
if notas.empty:
    st.info("Nenhuma nota de exportação no banco.")
    st.stop()

notas["data"] = pd.to_datetime(notas["data"].astype(str).str[:19], errors="coerce")
anos = sorted(notas["data"].dt.year.dropna().astype(int).unique(), reverse=True)
ano = st.selectbox("Ano", anos)
autorizadas = notas[(notas["status"] == "AUTORIZADA") & (notas["data"].dt.year == ano)]
canceladas = notas[(notas["status"] != "AUTORIZADA") & (notas["data"].dt.year == ano)]

c1, c2, c3, c4 = st.columns(4)
with c1:
    metric_card("Exportado no ano", moeda(autorizadas["valor_total"].sum()), f"{len(autorizadas)} notas autorizadas")
with c2:
    metric_card("Clientes", autorizadas["destinatario"].nunique(), "no exterior")
with c3:
    metric_card("Países", autorizadas["pais"].nunique(), ", ".join(sorted(autorizadas["pais"].unique()))[:60])
with c4:
    metric_card("Canceladas", len(canceladas), moeda(canceladas["valor_total"].sum()) if len(canceladas) else "nenhuma")

col1, col2 = st.columns(2)
with col1:
    st.subheader("Por mês")
    mes = exportacao.por_mes(autorizadas)
    fig = px.bar(mes, x="mes", y="valor_total", text=mes["valor_total"].map(moeda))
    fig.update_layout(height=320, xaxis_title="", yaxis_title="Valor", margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig, width="stretch")
with col2:
    st.subheader("Por cliente e país")
    por_cliente = (autorizadas.groupby(["destinatario", "pais"])
                   .agg(valor=("valor_total", "sum"), notas=("numero", "nunique")).reset_index()
                   .sort_values("valor", ascending=False))
    st.dataframe(por_cliente.assign(valor=por_cliente["valor"].map(moeda)).rename(columns={
        "destinatario": "Cliente", "pais": "País", "valor": "Valor", "notas": "Notas"}),
        hide_index=True, width="stretch")

st.subheader("Notas")
tabela = notas[notas["data"].dt.year == ano].sort_values("data", ascending=False)
st.dataframe(tabela.assign(valor_total=tabela["valor_total"].map(moeda)).rename(columns={
    "numero": "NF", "data": "Emissão", "destinatario": "Cliente", "cidade_dest": "Cidade", "valor_total": "Valor",
    "status": "Situação", "pais": "País", "embarque": "Embarque"}),
    hide_index=True, width="stretch",
    column_config={"Emissão": st.column_config.DatetimeColumn(format="DD/MM/YYYY")})

st.subheader("Produtos exportados (notas autorizadas)")
prod = exportacao.itens_exportacao(itens, set(autorizadas["numero"]))
if prod.empty:
    st.caption("Sem itens.")
else:
    resumo = (prod.groupby(["produto", "unidade"]).agg(qtd=("qtd", "sum"), valor=("valor_liquido", "sum"))
              .reset_index().sort_values("valor", ascending=False))
    st.dataframe(resumo.assign(valor=resumo["valor"].map(moeda)).rename(columns={
        "produto": "Produto", "unidade": "Un.", "qtd": "Quantidade", "valor": "Valor"}),
        hide_index=True, width="stretch")
st.caption("Notas com CFOP 3xxx (entrada vinda do exterior) não entram aqui.")
