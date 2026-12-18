import plotly.express as px
import streamlit as st

from analysis.metrics import (
    custo_por_caixa,
    frete_medio_nf,
    quantidade_nfs,
    valor_total_frete,
    volume_total,
)
from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import relatorios as rel
from utils.auth import require_login
from utils.data_loader import carregar_dados, carregar_fretes
from utils.filters import aplicar_filtros, filtros_fretes
from utils.ui import (
    aplicar_tema,
    estilizar_linha_suave,
    formatar_eixo_datas,
    granularidade_periodo,
    inject_card_css,
    page_header,
)


def moeda(valor):
    return (
        f"R$ {float(valor or 0):,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def inteiro(valor):
    return f"{float(valor or 0):,.0f}".replace(",", ".")


st.set_page_config(
    page_title="Fretes",
    page_icon="🚚",
    layout="wide"
)

require_login("fretes")
inject_card_css()

page_header(
    "Análise de Fretes",
    "Análise consolidada por transportadora, região, UF, cliente e período.",
    "Análise Faturamento",
)

# =====================
# DADOS E FILTROS (mesma barra lateral das outras páginas)
# =====================

notas, itens, _, _ = carregar_dados()

if notas.empty:
    st.info("Nenhuma nota importada. Importe os XMLs na página inicial.")
    st.stop()

# período, UF, mês, cliente e produto: iguais às demais páginas
notas_filtradas, itens_filtrados, _ = aplicar_filtros(notas, itens)

try:
    fretes = rel.preparar_fretes(carregar_fretes(), notas)
except FileNotFoundError:
    st.warning(
        "Planilha de fretes não encontrada. Coloque o arquivo fretes_2026.xlsx "
        "na raiz do projeto."
    )
    st.stop()

# filtros próprios de frete
regioes_sel, transportadoras_sel = filtros_fretes(fretes)

inicio, fim = st.session_state["periodo_efetivo"]
_efetivos = st.session_state.get("filtros_efetivos", {})   # 14/12: filtros da barra desta página
ufs_sel = _efetivos.get("uf", [])
clientes_sel = _efetivos.get("cliente", [])

df = rel.filtrar_fretes_globais(
    fretes, notas, notas_filtradas, inicio, fim, ufs_sel, clientes_sel
).copy()

if regioes_sel:
    df = df[df["REGIAO"].isin(regioes_sel)]

if transportadoras_sel:
    df = df[df["TRANSPORTADORA"].isin(transportadoras_sel)]

if df.empty:
    st.warning("Nenhum registro de frete encontrado para os filtros selecionados.")
    if ufs_sel:
        st.caption(
            "Dica: o filtro de UF compara com a coluna ESTADO da planilha de fretes; "
            "confira se ela usa a sigla (SP, RJ...)."
        )
    st.stop()

# números limpos (a planilha pode trazer texto) para as funções de métricas
df["VALOR DO FRETE"] = df["_valor"]
df["VOLUME DO FRETE"] = df["_vol"]

st.caption(f"{inteiro(len(df))} registros encontrados")

if (df["_origem"] == "mês/ano").any():
    st.caption(
        "Parte dos fretes não tem data exata (só mês/ano) e entra quando o mês "
        "toca o período filtrado."
    )

# =====================
# KPIs
# =====================

c1, c2, c3, c4, c5 = st.columns(5)

with c1:
    st.metric("Valor Total Frete", moeda(valor_total_frete(df)))

with c2:
    st.metric("NFs", inteiro(quantidade_nfs(df)))

with c3:
    st.metric("Volume Total", inteiro(volume_total(df)))

with c4:
    st.metric("Frete Médio/NF", moeda(frete_medio_nf(df)))

with c5:
    st.metric("Custo por Caixa", moeda(custo_por_caixa(df)))

# =====================
# TRANSPORTADORAS
# =====================

st.divider()
st.subheader("Frete por Transportadora")

por_transportadora = (
    df.groupby("TRANSPORTADORA")["VALOR DO FRETE"]
    .sum()
    .reset_index()
)

fig = px.bar(por_transportadora, x="TRANSPORTADORA", y="VALOR DO FRETE")
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

# =====================
# REGIÕES
# =====================

st.divider()
st.subheader("Frete por Região")

por_regiao = df.groupby("REGIAO")["VALOR DO FRETE"].sum().reset_index()

fig = px.pie(por_regiao, names="REGIAO", values="VALOR DO FRETE")
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

# =====================
# UF
# =====================

st.divider()
st.subheader("Frete por UF")

por_uf = df.groupby("ESTADO")["VALOR DO FRETE"].sum().reset_index()

fig = px.bar(por_uf, x="ESTADO", y="VALOR DO FRETE")
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

# =====================
# CLIENTES
# =====================

st.divider()
st.subheader("Top Clientes por Frete")

por_cliente = (
    df.groupby("CLIENTE")["VALOR DO FRETE"]
    .sum()
    .sort_values(ascending=False)
    .head(20)
    .reset_index()
)

fig = px.bar(por_cliente, x="VALOR DO FRETE", y="CLIENTE", orientation="h")
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

# =====================
# EVOLUÇÃO (diária dentro de um mês; mensal quando passa de um mês)
# =====================

st.divider()

granularidade = granularidade_periodo(inicio, fim)
datas_exatas = not (df["_origem"] == "mês/ano").any()

if granularidade == "dia" and not datas_exatas:
    # sem data exata não dá para abrir por dia
    granularidade = "mes"
    st.caption("Fretes sem data exata (só mês/ano): evolução exibida por mês.")

st.subheader("Evolução Diária" if granularidade == "dia" else "Evolução Mensal")

if granularidade == "dia":
    df["_periodo"] = df["_ini"].dt.normalize()
    fmt_hover, rotulo_hover = "%d/%m/%Y", "Data"
else:
    df["_periodo"] = df["_ini"].dt.to_period("M").dt.to_timestamp()
    fmt_hover, rotulo_hover = "%m/%Y", "Mês"

evolucao = (
    df.groupby("_periodo")["VALOR DO FRETE"]
    .sum()
    .reset_index()
    .sort_values("_periodo")
)

fig = px.line(evolucao, x="_periodo", y="VALOR DO FRETE")
fig.update_traces(
    hovertemplate=(
        f"<b>{rotulo_hover}</b>: %{{x|{fmt_hover}}}"
        "<br><b>Frete</b>: R$ %{y:,.2f}<extra></extra>"
    )
)
fig.update_layout(xaxis_title="", yaxis_title="")

aplicar_tema(fig)
estilizar_linha_suave(fig)
formatar_eixo_datas(fig, evolucao["_periodo"], granularidade)
fig.update_yaxes(tickprefix="R$ ", separatethousands=True)
st.plotly_chart(fig, width="stretch")

# =====================
# DETALHAMENTO
# =====================

st.divider()
st.subheader("Tabela Detalhada")

tabela = df.drop(columns=[c for c in df.columns if c.startswith("_")])
tabela.insert(0, "DATA REF.", df["_ini"])

st.dataframe(
    tabela,
    width="stretch",
    height=500,
    column_config={
        "DATA REF.": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
        "VALOR DO FRETE": st.column_config.NumberColumn(format="R$ %.2f"),
    },
)

# =====================
# RANKING E CIDADES
# =====================

st.divider()
st.subheader("Ranking de Transportadoras")

ranking = (
    df.groupby("TRANSPORTADORA")["VALOR DO FRETE"]
    .sum()
    .sort_values(ascending=False)
    .reset_index()
)

ranking["VALOR DO FRETE"] = ranking["VALOR DO FRETE"].map(moeda)

st.dataframe(ranking, width="stretch")

st.divider()
st.subheader("Frete por Cidade")

por_cidade = (
    df.groupby("CIDADE")["VALOR DO FRETE"]
    .sum()
    .sort_values(ascending=False)
    .head(20)
    .reset_index()
)

fig = px.bar(por_cidade, x="VALOR DO FRETE", y="CIDADE", orientation="h")
aplicar_tema(fig)
st.plotly_chart(fig, width="stretch")

# =====================
# FRETE x FATURAMENTO (mesmo período e filtros)
# =====================

st.divider()
st.subheader("Frete x Faturamento")

faturamento = rel.faturamento_do_periodo(
    notas, itens, inicio, fim, ufs_sel or None, clientes_sel or None
)
frete_total = df["VALOR DO FRETE"].sum()
percentual = (frete_total / faturamento * 100) if faturamento else 0

c1, c2, c3 = st.columns(3)

with c1:
    st.metric("Faturamento (vendas)", moeda(faturamento))

with c2:
    st.metric("Frete", moeda(frete_total))

with c3:
    st.metric("% Frete/Venda", f"{percentual:.2f}%".replace(".", ","))
