import pandas as pd
import plotly.express as px
from utils.formato import SEPARADORES

def grafico_cotacoes_por_motivo(
    dados: pd.DataFrame
):
    """
    Mostra a quantidade de cotações escolhidas
    por motivo da decisão.
    """

    fig = px.bar(
        dados,
        x="Motivo",
        y="Quantidade",
        title="Quantidade de Cotações Escolhidas por Motivo",
        text="Quantidade"
    )

    fig.update_traces(
        textposition="outside"
    )

    fig.update_layout(
        separators=SEPARADORES,
        xaxis_title="Motivo",
        yaxis_title="Quantidade"
    )

    return fig

def grafico_taxa_escolha_transportadora(dados: pd.DataFrame):
    dados = dados.sort_values(
        "Taxa de Escolha",
        ascending=False
    )

    fig = px.bar(
        dados,
        x="Transportadora",
        y=[
            "Taxa de Escolha",
            "Taxa de Escolha entre Cotações",
        ],
        title="Taxa de Escolha por Transportadora",
        barmode="group",
        text_auto=".1f",
    )

    fig.update_layout(
        separators=SEPARADORES,
        xaxis_title="Transportadora",
        yaxis_title="Percentual (%)",
        legend_title="Métrica",
    )

    fig.update_traces(
        texttemplate="%{y:.1f}%",
        textposition="outside",
    )

    return fig

def grafico_diferenca_media_transportadora(dados: pd.DataFrame):
    dados = dados.sort_values("Diferença_Média", ascending=True)

    fig = px.bar(
        dados,
        x="Transportadora",
        y="Diferença_Média",
        title="Diferença Média para a Menor Cotação",
        text="Diferença_Média"
    )

    fig.update_traces(
        texttemplate="R$ %{text:.2f}",
        textposition="outside"
    )

    fig.update_layout(
        separators=SEPARADORES,
        xaxis_title="Transportadora",
        yaxis_title="Diferença Média (R$)"
    )

    return fig

def grafico_preco_prazo_decisoes(dados: pd.DataFrame):
    fig = px.scatter(
        dados,
        x="Diferença",
        y="Diferença Prazo",
        title="Preço × Prazo nas Decisões",
        color="Justificativa",
        hover_data=[
            "Pedido",
            "Menor Cotação",
            "Valor Escolhido",
        ],
    )

    fig.update_layout(
        separators=SEPARADORES,
    xaxis_title="Diferença de preço (R$)",
    yaxis_title="Diferença de prazo (dias)",
)

    return fig

def grafico_percentual_frete_nf_por_mes(dados: pd.DataFrame):
    """
    Cria um gráfico de linha com a evolução
    do percentual de frete sobre o valor das NFs.
    """

    dados = dados.copy()

    dados["PERIODO"] = (
        dados["ANO"].astype(str)
        + " - "
        + dados["MÊS"]
    )

    fig = px.line(
        dados,
        x="PERIODO",
        y="Frete / NF (%)",
        title="Evolução do Frete / NF por Mês",
        markers=True,
    )

    fig.update_layout(
        separators=SEPARADORES,
        xaxis_title="Período",
        yaxis_title="Frete / NF (%)",
    )

    fig.update_traces(
        texttemplate="%{y:.2f}%",
        textposition="top center",
    )

    return fig
