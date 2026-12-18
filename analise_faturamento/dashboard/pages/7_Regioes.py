import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Regiões", page_icon="🗺️", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils.auth import require_login
from utils.data_loader import carregar_dados
from utils.filters import aplicar_filtros
from utils.operation_pages import moeda
from utils import relatorios as rel
from utils.ui import aplicar_tema, inject_card_css, metric_card, page_header


require_login("regioes")
inject_card_css()

notas, itens, _, _ = carregar_dados()
# 14/12: cabeçalho antes da barra de filtros (os filtros saíram do menu lateral e ficam no topo da página)
page_header("Regiões", "Distribuição do faturamento por estado e cidade.", "Análise Faturamento")
notas, itens, _ = aplicar_filtros(notas, itens)


if notas.empty:
    st.info("Sem dados de região para os filtros selecionados.")
    st.stop()

# 17/11 (usuário: "valores não batem"): antes somava TODAS as notas (transferências,
# bonificações, outras operações e canceladas; out/26 dava R$ 4,0 mi). Agora só o
# faturamento, pela mesma regra da página principal e da Vendas: notas de venda,
# valor COBRADO (vNF - bonificados dentro da nota).
notas = rel.notas_de_venda(notas, itens).copy()
if notas.empty:
    st.info("Sem notas de venda para os filtros selecionados.")
    st.stop()
_cobrado = rel.valor_cobrado_por_nota(notas, itens)
notas["valor_total"] = notas["numero"].map(_cobrado).fillna(notas["valor_total"])
st.caption("Só notas de venda, pelo valor cobrado (o mesmo faturamento da página principal). "
           "Transferências e bonificações têm páginas próprias.")
notas["uf_dest"] = notas["uf_dest"].fillna("N/I").replace("", "N/I")
notas["cidade_dest"] = notas["cidade_dest"].fillna("N/I").replace("", "N/I")

regioes = (
    notas.groupby("uf_dest")
    .agg(
        valor_total=("valor_total", "sum"),
        notas=("numero", "nunique"),
        clientes=("destinatario", "nunique"),
        frete=("frete", "sum"),
    )
    .reset_index()
    .sort_values("valor_total", ascending=False)
)
regioes["ticket_medio"] = regioes["valor_total"] / regioes["notas"].replace(0, 1)
regioes["participacao"] = regioes["valor_total"] / regioes["valor_total"].sum() * 100

cidades = (
    notas.groupby(["uf_dest", "cidade_dest"])["valor_total"]
    .sum()
    .reset_index()
    .sort_values("valor_total", ascending=False)
    .head(20)
)
cidades["local"] = cidades["cidade_dest"] + " / " + cidades["uf_dest"]

col1, col2, col3, col4 = st.columns(4)
with col1:
    metric_card("faturamento", moeda(regioes["valor_total"].sum()), f"{notas['numero'].nunique()} notas de venda")
with col2:
    metric_card("ufs atendidas", f"{regioes['uf_dest'].nunique():,}".replace(",", "."), "estados")
with col3:
    metric_card("clientes", f"{notas['destinatario'].nunique():,}".replace(",", "."), f"{notas['cidade_dest'].nunique()} cidades")
with col4:
    metric_card("ticket médio", moeda(notas["valor_total"].sum() / max(notas["numero"].nunique(), 1)), "por nota")

st.subheader("Mapa do Brasil")
from utils.mapas import CENTRO_UF, mapa_brasil  # noqa: E402

fig_mapa = mapa_brasil(regioes, texto_valor=moeda)
if fig_mapa is None:
    st.caption("Sem estados para mostrar no mapa.")
else:
    st.plotly_chart(fig_mapa, width="stretch")
    fora = regioes[~regioes["uf_dest"].isin(CENTRO_UF)]
    if not fora.empty:
        st.caption("Fora do mapa: " + ", ".join(f"{u} ({moeda(v)})" for u, v in zip(fora["uf_dest"], fora["valor_total"]))
                   + ". EX = exportação.")

st.subheader("Ranking por UF")
rank_uf = regioes.sort_values("valor_total", ascending=True)
fig_uf = px.bar(
    rank_uf,
    x="valor_total",
    y="uf_dest",
    orientation="h",
    text=rank_uf.apply(lambda row: f"{moeda(row['valor_total'])} ({row['participacao']:.1f}%)", axis=1),
)
fig_uf.update_layout(
    height=max(560, len(rank_uf) * 30),
    xaxis_title="Faturamento",
    yaxis_title="UF",
    margin=dict(l=20, r=190, t=20, b=40),
)
fig_uf.update_xaxes(tickprefix="R$ ", separatethousands=True)
fig_uf.update_traces(textposition="outside", cliponaxis=False)
aplicar_tema(fig_uf)
st.plotly_chart(fig_uf, width="stretch")

col_a, col_b = st.columns(2)
with col_a:
    st.subheader("Top cidades")
    rank_cidades = cidades.sort_values("valor_total", ascending=True)
    fig_cidades = px.bar(
        rank_cidades,
        x="valor_total",
        y="local",
        orientation="h",
        text=rank_cidades["valor_total"].map(moeda),
    )
    fig_cidades.update_layout(height=620, xaxis_title="Faturamento", yaxis_title="", margin=dict(l=20, r=150, t=20, b=40))
    fig_cidades.update_traces(textposition="outside", cliponaxis=False)
    aplicar_tema(fig_cidades)
    st.plotly_chart(fig_cidades, width="stretch")

with col_b:
    st.subheader("Participação por UF")
    top_part = regioes.head(12)
    fig_part = px.treemap(top_part, path=["uf_dest"], values="valor_total", color="participacao")
    fig_part.update_layout(height=620, margin=dict(l=0, r=0, t=20, b=20))
    st.plotly_chart(fig_part, width="stretch")

st.subheader("Tabela por UF")
st.dataframe(
    regioes.rename(
        columns={
            "uf_dest": "UF",
            "valor_total": "Faturamento",
            "notas": "Notas",
            "clientes": "Clientes",
            "frete": "Frete",
            "ticket_medio": "Ticket médio",
            "participacao": "Participação %",
        }
    ),
    width="stretch",
    hide_index=True,
    column_config={
        "Faturamento": st.column_config.NumberColumn(format="R$ %.2f"),
        "Frete": st.column_config.NumberColumn(format="R$ %.2f"),
        "Ticket médio": st.column_config.NumberColumn(format="R$ %.2f"),
        "Participação %": st.column_config.NumberColumn(format="%.2f%%"),
    },
)
