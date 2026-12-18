import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="CFOPs", page_icon="🧾", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils.auth import require_login
from utils.data_loader import carregar_dados
from utils.filters import aplicar_filtros
from utils.operation_pages import moeda
from utils.ui import aplicar_tema, inject_card_css, metric_card, page_header


require_login("cfops")
inject_card_css()

notas, itens, _, _ = carregar_dados()
# 14/12: cabeçalho antes da barra de filtros (os filtros saíram do menu lateral e ficam no topo da página)
page_header("CFOPs", "Distribuição do faturamento e volume por código fiscal.", "Análise Faturamento")
_, itens, _ = aplicar_filtros(notas, itens)


# 17/11: itens de nota cancelada não são operação: ficam fora (antes entravam no total)
itens = itens[itens["tipo_operacao"] != "CANCELADA"]
if itens.empty:
    st.info("Sem dados de CFOP para os filtros selecionados.")
    st.stop()

cfops = (
    itens.assign(cfop=itens["cfop"].fillna("N/I").replace("", "N/I").astype(str))
    .groupby("cfop")
    .agg(
        valor_liquido=("valor_liquido", "sum"),
        valor_bruto=("valor_bruto", "sum"),
        descontos=("desconto_item", "sum"),
        notas=("numero", "nunique"),
        produtos=("produto", "nunique"),
        quantidade=("qtd", "sum"),
    )
    .reset_index()
    .sort_values("valor_liquido", ascending=False)
)

por_operacao = (
    itens.groupby("tipo_operacao")["valor_liquido"]
    .sum()
    .sort_values(ascending=False)
    .reset_index()
)

col1, col2, col3, col4 = st.columns(4)
with col1:
    _vendas = itens.loc[itens["tipo_operacao"] == "VENDA", "valor_liquido"].sum()
    metric_card("todas as operações", moeda(cfops["valor_liquido"].sum()),
                f"vendas {moeda(_vendas)} · o resto é transferência, bonificação etc.")
with col2:
    metric_card("cfops", f"{cfops['cfop'].nunique():,}".replace(",", "."), "códigos")
with col3:
    metric_card("notas", f"{itens['numero'].nunique():,}".replace(",", "."), "documentos")
with col4:
    metric_card("produtos", f"{itens['produto'].nunique():,}".replace(",", "."), "SKUs")

max_cfops = int(min(30, max(1, len(cfops))))
default_cfops = int(min(15, max_cfops))
# 03/12: com 5 CFOPs ou menos o controle teria mínimo = máximo, e o Streamlit dá erro ("min_value e max_value iguais");
# nesse caso o gráfico mostra todos, sem o controle.
if max_cfops <= 5:
    top_n = max_cfops
else:
    top_n = st.slider(
        "Quantidade de CFOPs no gráfico",
        min_value=5,
        max_value=max_cfops,
        value=default_cfops,
        step=1,
    )
top_cfops = cfops.head(top_n).sort_values("valor_liquido", ascending=True).copy()
top_cfops["cfop_label"] = top_cfops["cfop"].astype(str)

st.subheader("Ranking de CFOPs")
fig = px.bar(
    top_cfops,
    x="valor_liquido",
    y="cfop_label",
    orientation="h",
    text=top_cfops["valor_liquido"].map(moeda),
)
fig.update_layout(
    height=max(360, min(560, top_n * 34 + 120)),
    xaxis_title="Valor líquido",
    yaxis_title="CFOP",
    margin=dict(l=20, r=150, t=20, b=40),
    showlegend=False,
)
fig.update_xaxes(tickprefix="R$ ", separatethousands=True)
fig.update_yaxes(type="category")
fig.update_traces(textposition="outside", cliponaxis=False)
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

col_a, col_b = st.columns(2)
with col_a:
    st.subheader("Valor por tipo de operação")
    fig_operacao = px.bar(
        por_operacao,
        x="valor_liquido",
        y="tipo_operacao",
        orientation="h",
        text=por_operacao["valor_liquido"].map(moeda),
    )
    fig_operacao.update_yaxes(autorange="reversed", title="")
    fig_operacao.update_layout(height=420, xaxis_title="Valor líquido", margin=dict(l=20, r=150, t=20, b=40))
    fig_operacao.update_traces(textposition="outside", cliponaxis=False)
    st.plotly_chart(fig_operacao, width="stretch")

with col_b:
    st.subheader("Participação por CFOP")
    top_part = cfops.head(12)
    fig_part = px.treemap(top_part, path=["cfop"], values="valor_liquido")
    fig_part.update_layout(height=420, margin=dict(l=0, r=0, t=20, b=20))
    st.plotly_chart(fig_part, width="stretch")

st.subheader("Tabela detalhada")
st.dataframe(
    cfops.rename(
        columns={
            "cfop": "CFOP",
            "valor_liquido": "Valor líquido",
            "valor_bruto": "Valor bruto",
            "descontos": "Descontos",
            "notas": "Notas",
            "produtos": "Produtos",
            "quantidade": "Quantidade",
        }
    ),
    width="stretch",
    hide_index=True,
    column_config={
        "Valor líquido": st.column_config.NumberColumn(format="R$ %.2f"),
        "Valor bruto": st.column_config.NumberColumn(format="R$ %.2f"),
        "Descontos": st.column_config.NumberColumn(format="R$ %.2f"),
        "Quantidade": st.column_config.NumberColumn(format="%.2f"),
    },
)
