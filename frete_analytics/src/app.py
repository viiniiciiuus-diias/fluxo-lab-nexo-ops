from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o Frete Analytics
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from datetime import date

import pandas as pd
import streamlit as st

from charts.freight_charts import (
    grafico_cotacoes_por_motivo,
    grafico_taxa_escolha_transportadora,
    grafico_diferenca_media_transportadora,
    grafico_preco_prazo_decisoes,
    grafico_percentual_frete_nf_por_mes,
)

from utils.data_loader import (
    carregar_fretes,
    carregar_historico_cotacoes,
    preparar_dados,
    preparar_historico_cotacoes,
)

from analysis.metrics import (
    percentual_frete_sobre_nf_por_mes,
    analisar_cotacoes_por_pedido,
    quantidade_pedidos_cotados,
    quantidade_melhores_precos,
    taxa_melhor_preco,
    valor_total_acima_menor_cotacao,
    resumo_decisoes_cotacao,
    valor_pago_a_mais_por_prazo,
    valor_pago_a_mais_sem_beneficio,
    quantidade_cotacoes_por_motivo,
    valor_pago_a_mais_por_motivo,
    comparar_transportadoras,
    diferenca_para_menor_cotacao,
    analisar_decisoes_por_transportadora,
)

from utils.filters import obter_opcoes_filtros
from utils.formato import brl, pct, tabela


st.set_page_config(
    page_title="Frete Analytics",
    page_icon="🚚",
    layout="wide",
)


from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Frete Analytics", "Análise dos fretes e das cotações")


# ============================================================
# CARREGAMENTO DOS DADOS
# ============================================================

df = carregar_fretes()
if df.attrs.get("origem") == "cópia local":
    st.warning("Pasta ITENS PARA CONSULTA inacessível: mostrando a cópia automática da planilha FRETES MENSAIS, que pode estar desatualizada.")
st.caption(f"Fonte: {df.attrs.get('caminho', '')}")
df = preparar_dados(df)

df_cotacoes = carregar_historico_cotacoes()
df_cotacoes = preparar_historico_cotacoes(df_cotacoes)


# ============================================================
# FILTROS
# ============================================================

opcoes = obter_opcoes_filtros(df)

lista_anos = ["Todos"] + opcoes["anos"]
lista_meses = ["Todos"] + opcoes["meses"]
lista_ufs = ["Todos"] + opcoes["ufs"]
lista_cidades = ["Todos"] + opcoes["cidades"]
lista_transportadoras = ["Todos"] + opcoes["transportadoras"]


st.sidebar.title("Filtros")

# 17/11 (usuário): período por datas (de/até), além de ano e mês
_datas = pd.to_datetime(df["DATA"], errors="coerce")
_primeira, _ultima = _datas.min(), _datas.max()
if pd.notna(_primeira):
    # 24/11 (usuário): começa no mês atual, com atalhos Mês atual / Hoje / Todos
    from utils.periodo import filtro_periodo
    st.sidebar.caption("Período (data do faturamento)")
    periodo = filtro_periodo("fretes_periodo", primeira=_primeira.date(), ultima=_ultima.date(),
                             onde=st.sidebar, compacto=True)
    _de, _ate = pd.Timestamp(periodo[0]), pd.Timestamp(periodo[1]) + pd.Timedelta(days=1)
    df = df[(_datas >= _de) & (_datas < _ate)]
    st.caption(f"Período: {periodo[0]:%d/%m/%Y} a {periodo[1]:%d/%m/%Y}")


ano_selecionado = st.sidebar.selectbox(
    label="Ano",
    options=lista_anos
)

if ano_selecionado != "Todos":
    df = df[df["ANO"] == ano_selecionado]


mes_selecionado = st.sidebar.selectbox(
    label="Mês",
    options=lista_meses
)

if mes_selecionado != "Todos":
    df = df[df["MÊS"] == mes_selecionado]


uf_selecionada = st.sidebar.selectbox(
    label="UF",
    options=lista_ufs
)

if uf_selecionada != "Todos":
    df = df[df["UF"] == uf_selecionada]


cidade_selecionada = st.sidebar.selectbox(
    label="Cidade",
    options=lista_cidades
)

if cidade_selecionada != "Todos":
    df = df[df["CIDADE"] == cidade_selecionada]


transportadora_selecionada = st.sidebar.selectbox(
    label="Transportadora",
    options=lista_transportadoras
)

if transportadora_selecionada != "Todos":
    df = df[df["TRANSPORTADORA"] == transportadora_selecionada]

# ============================================================
# FILTRANDO HISTÓRICO DE COTAÇÕES PELOS PEDIDOS
# ============================================================

pedidos_filtrados = df["PEDIDO"].unique()

df_cotacoes_filtrado = df_cotacoes[
    df_cotacoes["Pedido"].isin(pedidos_filtrados)
].copy()

comparativo_transportadoras = comparar_transportadoras(
    df_cotacoes_filtrado
)

decisoes_por_transportadora = analisar_decisoes_por_transportadora(
    df_cotacoes_filtrado
)

diferenca_transportadoras = diferenca_para_menor_cotacao(
    df_cotacoes_filtrado
)

# ============================================================
# ANÁLISE DAS COTAÇÕES
# ============================================================

analise_cotacoes = analisar_cotacoes_por_pedido(
    df_cotacoes_filtrado
)

cotacoes_por_motivo = quantidade_cotacoes_por_motivo(
    analise_cotacoes
)

valor_por_motivo = valor_pago_a_mais_por_motivo(
    analise_cotacoes
)

valor_prazo_menor = valor_pago_a_mais_por_prazo(
    analise_cotacoes
)

valor_sem_beneficio = valor_pago_a_mais_sem_beneficio(
    analise_cotacoes
)

valor_total_acima_menor = valor_total_acima_menor_cotacao(
    analise_cotacoes
)

resumo_decisoes = resumo_decisoes_cotacao(
    analise_cotacoes
)

pedidos_cotados = quantidade_pedidos_cotados(
    analise_cotacoes
)

melhores_precos = quantidade_melhores_precos(
    analise_cotacoes
)

taxa_melhor = taxa_melhor_preco(
    analise_cotacoes
)

# ============================================================
# KPIs
# ============================================================

valor_total_frete = df["VALOR DO FRETE"].sum()

col1, col2, col3, col4, col5, col6 = st.columns(6)

with col1:
    st.metric("Pedidos Cotados", pedidos_cotados)

with col2:
    st.metric("Menor Preço Escolhido", melhores_precos)

with col3:
    st.metric("Taxa de Melhor Preço", pct(taxa_melhor))

with col4:
    st.metric("Pago a Mais por Prazo", brl(valor_prazo_menor))

with col5:
    st.metric("Pago a Mais sem Benefício", brl(valor_sem_beneficio))

with col6:
    st.metric("Valor Total do Frete", brl(valor_total_frete))

col1, col2 = st.columns(2)

with col1:
    st.metric(
        "Acima da Menor Cotação",
        brl(valor_total_acima_menor)
    )

# ============================================================
# RESUMO DAS DECISÕES
# ============================================================

st.subheader("Resumo das Decisões")

st.dataframe(
    tabela(resumo_decisoes),
    hide_index=True
)

# ============================================================
# ANÁLISE DETALHADA DAS COTAÇÕES
# ============================================================

st.subheader("Análise das Cotações")

st.dataframe(
    tabela(analise_cotacoes),
    hide_index=True
)

# ============================================================
# COTAÇÕES ESCOLHIDAS POR MOTIVO
# ============================================================

st.subheader("Cotações Escolhidas por Motivo")

fig = grafico_cotacoes_por_motivo(
    cotacoes_por_motivo
)

st.plotly_chart(
    fig,
    width="stretch"
)

# ============================================================
# EFICIÊNCIA DAS COTAÇÕES
# ============================================================

st.subheader("Distribuição das Decisões")

taxa_valor = (
    len(
        analise_cotacoes[
            analise_cotacoes["Diferença"] == 0
        ]
    )
    / pedidos_cotados * 100
    if pedidos_cotados > 0
    else 0
)

taxa_prazo = (
    len(
        analise_cotacoes[
            (
                analise_cotacoes["Diferença"] > 0
            )
            & (
                analise_cotacoes["Diferença Prazo"] < 0
            )
        ]
    )
    / pedidos_cotados * 100
    if pedidos_cotados > 0
    else 0
)

taxa_sem_beneficio = (
    len(
        analise_cotacoes[
            ~(
                (analise_cotacoes["Diferença"] == 0)
                |
                (
                    (analise_cotacoes["Diferença"] > 0)
                    & (
                        analise_cotacoes["Diferença Prazo"] < 0
                    )
                )
            )
        ]
    )
    / pedidos_cotados * 100
    if pedidos_cotados > 0
    else 0
)

col1, col2, col3 = st.columns(3)

with col1:
    st.metric(
        label="Escolhido por Valor",
        value=pct(taxa_valor)
    )

with col2:
    st.metric(
        label="Escolhido por Prazo",
        value=pct(taxa_prazo)
    )

with col3:
    st.metric(
        label="Sem Benefício",
        value=pct(taxa_sem_beneficio)
    )

st.dataframe(
    tabela(valor_por_motivo),
    hide_index=True
)

# ============================================================
# COMPARATIVO DE TRANSPORTADORAS
# ============================================================

st.subheader("Comparativo de Transportadoras")

st.dataframe(
    tabela(comparativo_transportadoras),
    hide_index=True
)

st.subheader("Distância para a Menor Cotação")

st.dataframe(
    tabela(diferenca_transportadoras),
    hide_index=True
)

st.subheader("Decisões por Transportadora")

st.dataframe(
    tabela(decisoes_por_transportadora),
    hide_index=True
) 

st.subheader("Taxa de Escolha por Transportadora")

fig = grafico_taxa_escolha_transportadora(
    comparativo_transportadoras
)

st.plotly_chart(fig, width="stretch")

st.subheader("Distância Média para a Menor Cotação")
fig = grafico_diferenca_media_transportadora(diferenca_transportadoras)
st.plotly_chart(fig, width="stretch")

st.subheader("Preço × Prazo nas Decisões")
fig = grafico_preco_prazo_decisoes(
    analise_cotacoes
)
st.plotly_chart(fig, width="stretch")

# ============================================================
# MÉTRICAS DE FRETE
# ============================================================

percentual_mensal = percentual_frete_sobre_nf_por_mes(df)

st.subheader("Evolução do Frete / NF")

fig = grafico_percentual_frete_nf_por_mes(
    percentual_mensal
)

st.plotly_chart(
    fig,
    width="stretch"
)