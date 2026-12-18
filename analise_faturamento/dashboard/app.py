import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


# =========================================================
# PATH DO PROJETO
# =========================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =========================================================
# IMPORTS DO PROJETO
# =========================================================

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from scripts.processar_xml import processar_arquivos

from utils.acesso import esta_maquina
from utils.atualizacao import bloco_atualizar
from utils.data_loader import carregar_dados
from utils.db import get_connection
from utils.filters import aplicar_filtros
from utils.operation_pages import preparar_documentos
from utils.visual import destacar_maior  # 08/12 (Traço Nexo Ops): cinza + a maior em vermelho
from utils.ui import (
    aplicar_tema,
    formatar_eixo_datas,
    granularidade_periodo,
    inject_card_css,
    mes_para_data,
    metric_card,
    page_header,
)


# =========================================================
# CONFIGURAÇÃO DA PÁGINA
# =========================================================

st.set_page_config(
    page_title="Análise Faturamento",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)


# =========================================================
# TEMA VISUAL DO DASHBOARD
# =========================================================

inject_card_css()

# Pendências da Saúde dos dados (10/11). 17/12: com o menu no topo, a faixa de avisos logo abaixo dele já mostra
# (antes: uma caixa grande aqui e outra no menu lateral; as duas juntas repetiam o mesmo aviso)
from utils.pendencias import aviso as aviso_pendencias  # noqa: E402

aviso_pendencias("lateral")


# =========================================================
# FUNÇÕES AUXILIARES
# =========================================================

def moeda(valor):
    """
    Formata valores monetários no padrão brasileiro.
    """
    return (
        f"R$ {float(valor or 0):,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def carregar_logs():
    """
    Retorna as últimas importações registradas no banco.
    """

    with get_connection() as conn:
        return pd.read_sql_query(
            """
            SELECT
                filename,
                status,
                message,
                documents_imported,
                created_at
            FROM import_logs
            ORDER BY id DESC
            LIMIT 30
            """,
            conn,
        )


# =========================================================
# CARREGAMENTO DOS DADOS
# =========================================================

notas, itens, impostos, clientes = carregar_dados()


# =========================================================
# ESTADO VAZIO
# =========================================================

if notas.empty or itens.empty:

    st.html(
        """
        <div class="dashboard-hero">

            <div class="dashboard-title">
                Dashboard de Faturamento
            </div>

            <div class="dashboard-subtitle">
                Nenhum dado disponível. Importe os arquivos XML
                pela barra lateral para alimentar a análise.
            </div>

        </div>
        """,
    )

    st.html(
        '<div class="section-title">Últimas importações</div>',
    )

    st.dataframe(
        carregar_logs(),
        width="stretch",
        hide_index=True,
    )

    st.stop()


# =========================================================
# PREPARAÇÃO DAS DATAS
# =========================================================

notas["data"] = pd.to_datetime(
    notas["data"],
    errors="coerce",
)

notas["mes"] = notas["data"].dt.strftime("%Y-%m")


# =========================================================
# HEADER PRINCIPAL (14/12: antes da barra de filtros, que saiu do menu lateral)
# =========================================================

st.html(
    """
<div class="dashboard-hero">

    <div class="dashboard-title">
        Visão geral
    </div>

    <div class="dashboard-subtitle">
        Faturamento, receita, produtos, clientes e distribuição
        geográfica das vendas.
    </div>

    <div class="dashboard-rule"></div>

</div>
""",
)

# =========================================================
# FILTROS
# =========================================================

notas_filtradas, itens_filtrados, mes = aplicar_filtros(
    notas,
    itens,
)


# =========================================================
# SIDEBAR
# =========================================================

with st.sidebar:

    st.divider()

    bloco_atualizar()

    st.divider()

if esta_maquina():
  with st.sidebar:

    st.header("Importar XML")

    xml_files = st.file_uploader(
        "Selecione um ou mais XMLs",
        type=["xml"],
        accept_multiple_files=True,
    )

    if st.button(
        "Processar XMLs",
        width="stretch",
        disabled=not xml_files,
    ):

        resultados, total = processar_arquivos(
            xml_files,
            imported_by=None,
            salvar_upload=True,
            exportar=True,
        )

        erros = sum(
            1
            for item in resultados
            if item["status"] == "erro"
        )

        if erros:

            st.warning(
                f"{total} documento(s) processado(s), "
                f"com {erros} erro(s)."
            )

        else:

            st.success(
                f"{total} documento(s) processado(s)."
            )

        st.dataframe(
            pd.DataFrame(resultados),
            width="stretch",
            hide_index=True,
        )

    st.divider()



# =========================================================
# FILTRO DE OPERAÇÃO
# =========================================================

itens_venda = itens_filtrados[
    itens_filtrados["tipo_operacao"] == "VENDA"
]

numeros_venda = itens_venda["numero"].unique()

notas_venda = notas_filtradas[
    notas_filtradas["numero"].isin(numeros_venda)
]


# =========================================================
# REMOÇÃO DE NOTAS CANCELADAS
# =========================================================

numeros_cancelados = itens[
    itens["tipo_operacao"] == "CANCELADA"
]["numero"].unique()

notas_venda = notas_venda[
    ~notas_venda["numero"].isin(numeros_cancelados)
]


# =========================================================
# MÉTRICAS
# =========================================================

# Faturamento = soma do valor total das NF-e de venda (vNF), que bate com os
# boletos (definição confirmada pelo usuário em 05/11). Bruto e descontos são o
# caminho até ele; ver rel.composicao_faturamento.
from utils import relatorios as rel

composicao = rel.composicao_faturamento(notas_venda, itens_filtrados, impostos, notas=notas_filtradas)

faturamento = composicao["faturamento"]

valor_bruto = composicao["bruto"]

descontos = composicao["descontos"]


# =========================================================
# FRETES
# =========================================================

from utils.data_loader import carregar_fretes

# frete do MESMO período dos filtros (antes somava a planilha inteira)
frete = 0.0

try:
    df_fretes = rel.preparar_fretes(carregar_fretes(), notas)
    periodo = st.session_state.get("periodo_efetivo")

    if periodo:
        df_fretes, _ = rel.filtrar_fretes(df_fretes, periodo[0], periodo[1])

    frete = float(df_fretes["_valor"].sum())

except FileNotFoundError:
    st.sidebar.warning("Planilha de fretes não encontrada (fretes_2026.xlsx).")


# =========================================================
# IMPOSTOS
# =========================================================

impostos_total = composicao["impostos"] or 0.0


# =========================================================
# KPIs — BLOCO PRINCIPAL
# =========================================================

st.html(
    '<div class="section-title">Indicadores principais</div>',
)


col1, col2, col3 = st.columns(
    3,
    gap="large",
)


with col1:

    metric_card(
        "Faturamento (valor cobrado)",
        moeda(faturamento),
        f"{len(notas_venda)} notas · bate com os boletos",
    )


with col2:

    metric_card(
        "Valor bruto (tabela)",
        moeda(valor_bruto),
        "antes dos descontos",
    )


with col3:

    percentual_descontos = (
        descontos / valor_bruto * 100
        if valor_bruto
        else 0
    )

    metric_card(
        "Descontos",
        moeda(descontos),
        f"{percentual_descontos:.1f}% do valor bruto",
    )


st.html(
    "<div style='height: 16px'></div>",
)


col4, col5 = st.columns(
    2,
    gap="large",
)


with col4:

    percentual_frete = (
        frete / faturamento * 100
        if faturamento
        else 0
    )

    metric_card(
        "Frete",
        moeda(frete),
        f"{percentual_frete:.1f}% do faturamento",
    )


with col5:

    percentual_impostos = (
        impostos_total / faturamento * 100
        if faturamento
        else 0
    )

    metric_card(
        "Impostos destacados",
        moeda(impostos_total),
        f"{percentual_impostos:.1f}% do faturamento",
    )

# 04/12 (usuário): o aviso azul de Devolução/Troca saiu da Visão geral; a informação fica só na página Devoluções
# (e na linha informativa do caminho do bruto ao faturamento / relatórios).


# =========================================================
# DO BRUTO AO FATURAMENTO
# =========================================================

st.html(
    '<div class="section-title">Do valor bruto ao faturamento</div>',
)

if faturamento:

    etapas = composicao["linhas"]
    grafico = composicao["grafico"]
    fig_comp = go.Figure(
        go.Waterfall(
            x=[r for r, _, _ in grafico],
            y=[v if m != "total" else 0 for _, v, m in grafico],
            measure=[m for _, _, m in grafico],
            text=[moeda(v) for _, v, _ in grafico],
            textposition="outside",
            connector={"line": {"color": "rgba(255,255,255,0.15)"}},
            increasing={"marker": {"color": "#3987e5"}},
            decreasing={"marker": {"color": "#8A9BB2"}},
            totals={"marker": {"color": "#0B7383"}},
        )
    )
    aplicar_tema(fig_comp, height=380)
    st.plotly_chart(fig_comp, width="stretch")

    tabela_comp = pd.DataFrame(etapas, columns=["Etapa", "Valor"])
    tabela_comp["% do bruto"] = tabela_comp["Valor"] / valor_bruto * 100 if valor_bruto else 0
    st.dataframe(
        tabela_comp,
        hide_index=True,
        width="stretch",
        column_config={
            "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
            "% do bruto": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )
    st.caption(
        "Faturamento = valor cobrado das notas de venda autorizadas, o mesmo valor dos boletos "
        "e da página Vendas. Itens bonificados dentro de notas de venda não são cobrados: aparecem "
        f"à parte ({moeda(composicao['bonificados'])} no período) e somados dão o valor total das "
        f"NF-e ({moeda(composicao['valor_nfe'])}). Notas canceladas, transferências e bonificações "
        "avulsas ficam fora. Impostos destacados = ICMS + IPI + PIS + COFINS informados nas notas."
    )


# =========================================================
# EVOLUÇÃO DO FATURAMENTO
# =========================================================

st.html(
    '<div class="section-title">Faturamento ao longo do tempo</div>',
)


# dentro de um único mês: um ponto por dia; mais de um mês: um ponto por mês
periodo_grafico = st.session_state.get("periodo_efetivo")

if periodo_grafico:
    usar_dias = granularidade_periodo(*periodo_grafico) == "dia"
elif not notas_venda.empty:
    usar_dias = granularidade_periodo(
        notas_venda["data"].min(), notas_venda["data"].max()
    ) == "dia"
else:
    usar_dias = True

if usar_dias:

    # um ponto por dia
    fat_data = (
        notas_venda
        .groupby(
            notas_venda["data"].dt.normalize()
        )["valor_total"]
        .sum()
        .reset_index()
    )

    granularidade = "dia"
    hover_label = "Data"
    hover_fmt = "%d/%m/%Y"

else:

    # um ponto por mês (1º dia do mês, exibido como mm/aaaa)
    fat_data = (
        notas_venda
        .groupby(
            notas_venda["data"].dt.to_period("M")
        )["valor_total"]
        .sum()
        .reset_index()
    )

    fat_data["data"] = mes_para_data(fat_data["data"])

    granularidade = "mes"
    hover_label = "Mês"
    hover_fmt = "%m/%Y"


if not fat_data.empty:

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=fat_data["data"],
            y=fat_data["valor_total"],
            mode="lines+markers",
            line=dict(
                color="#0B7383",
                width=2.5,
                shape="spline",
            ),
            marker=dict(
                size=6,
                color="#0B7383",
                line=dict(
                    color="#0d0d10",
                    width=2,
                ),
            ),
            fill="tozeroy",
            fillcolor="rgba(11, 115, 131,0.08)",
            hovertemplate=(
                f"<b>{hover_label}</b>: %{{x|{hover_fmt}}}"
                "<br>"
                "<b>Faturamento</b>: "
                "R$ %{y:,.2f}"
                "<extra></extra>"
            ),
        )
    )

    fig.update_layout(
        xaxis_title="",
        yaxis_title="",
        hovermode="x",
        margin=dict(
            l=15,
            r=15,
            t=10,
            b=15,
        ),
    )

    aplicar_tema(
        fig,
        height=430,
    )

    fig.update_yaxes(
        tickprefix="R$ ",
        separatethousands=True,
    )

    fig.update_xaxes(
        showgrid=False,
    )

    formatar_eixo_datas(fig, fat_data["data"], granularidade)

    st.plotly_chart(
        fig,
        width="stretch",
        config={
            "displayModeBar": False,
        },
    )

else:

    st.info(
        "Sem vendas para o período selecionado."
    )


# =========================================================
# RANKINGS
# =========================================================

st.html(
    '<div class="section-title">Principais resultados</div>',
)


col_graf1, col_graf2 = st.columns(
    2,
    gap="large",
)


# =========================================================
# TOP PRODUTOS
# =========================================================

with col_graf1:

    st.caption("TOP PRODUTOS")

    top_produtos = (
        itens_venda
        .groupby("produto")["valor_liquido"]
        .sum()
        .sort_values(ascending=False)
        .head(10)
        .reset_index()
    )

    if not top_produtos.empty:

        fig_prod = px.bar(
            top_produtos.sort_values(
                "valor_liquido",
                ascending=True,
            ),
            x="valor_liquido",
            y="produto",
            orientation="h",
        )

        destacar_maior(fig_prod)   # 08/12: cinza, só a maior em vermelho
        fig_prod.update_traces(
            marker=dict(
                line=dict(width=0),
            ),
            hovertemplate=(
                "<b>%{y}</b>"
                "<br>"
                "Valor líquido: "
                "R$ %{x:,.2f}"
                "<extra></extra>"
            ),
        )

        fig_prod.update_layout(
            xaxis_title="",
            yaxis_title="",
            margin=dict(
                l=10,
                r=15,
                t=10,
                b=10,
            ),
        )

        aplicar_tema(
            fig_prod,
            height=470,
        )

        fig_prod.update_xaxes(
            visible=False,
        )

        st.plotly_chart(
            fig_prod,
            width="stretch",
            config={
                "displayModeBar": False,
            },
        )

    else:

        st.info(
            "Sem produtos para exibir."
        )


# =========================================================
# TOP CLIENTES
# =========================================================

with col_graf2:

    st.caption("TOP CLIENTES")

    top_clientes = (
        notas_venda
        .groupby("destinatario")["valor_total"]
        .sum()
        .sort_values(ascending=False)
        .head(10)
        .reset_index()
    )

    if not top_clientes.empty:

        fig_cli = px.bar(
            top_clientes.sort_values(
                "valor_total",
                ascending=True,
            ),
            x="valor_total",
            y="destinatario",
            orientation="h",
        )

        destacar_maior(fig_cli)   # 08/12: cinza, só a maior em vermelho
        fig_cli.update_traces(
            marker=dict(
                line=dict(width=0),
            ),
            hovertemplate=(
                "<b>%{y}</b>"
                "<br>"
                "Faturamento: "
                "R$ %{x:,.2f}"
                "<extra></extra>"
            ),
        )

        fig_cli.update_layout(
            xaxis_title="",
            yaxis_title="",
            margin=dict(
                l=10,
                r=15,
                t=10,
                b=10,
            ),
        )

        aplicar_tema(
            fig_cli,
            height=470,
        )

        fig_cli.update_xaxes(
            visible=False,
        )

        st.plotly_chart(
            fig_cli,
            width="stretch",
            config={
                "displayModeBar": False,
            },
        )

    else:

        st.info(
            "Sem clientes para exibir."
        )


# =========================================================
# DISTRIBUIÇÃO POR UF
# =========================================================

st.html(
    '<div class="section-title">Distribuição do faturamento</div>',
)


uf_data = (
    notas_venda
    .groupby("uf_dest")["valor_total"]
    .sum()
    .reset_index()
    .sort_values(
        by="valor_total",
        ascending=False,
    )
)


if (
    not uf_data.empty
    and uf_data["valor_total"].sum() > 0
):

    total_geral = uf_data["valor_total"].sum()

    uf_data["percentual"] = (
        uf_data["valor_total"]
        / total_geral
        * 100
    )

    uf_rank = (
        uf_data
        .head(15)
        .sort_values(
            "valor_total",
            ascending=True,
        )
    )

    fig_uf = px.bar(
        uf_rank,
        x="valor_total",
        y="uf_dest",
        orientation="h",
    )

    destacar_maior(fig_uf)   # 08/12: cinza, só a maior em vermelho
    fig_uf.update_traces(
        marker=dict(
            line=dict(width=0),
        ),
        hovertemplate=(
            "<b>UF %{y}</b>"
            "<br>"
            "Faturamento: "
            "R$ %{x:,.2f}"
            "<br>"
            "% da receita: "
            "%{customdata:.1f}%"
            "<extra></extra>"
        ),
        customdata=uf_rank["percentual"],
    )

    fig_uf.update_layout(
        xaxis_title="",
        yaxis_title="",
        margin=dict(
            l=15,
            r=15,
            t=10,
            b=15,
        ),
    )

    aplicar_tema(
        fig_uf,
        height=500,
    )

    fig_uf.update_xaxes(
        visible=False,
    )

    st.plotly_chart(
        fig_uf,
        width="stretch",
        config={
            "displayModeBar": False,
        },
    )

else:

    st.info(
        "Sem UF para exibir."
    )


# =========================================================
# DADOS DETALHADOS
# =========================================================

st.html(
    '<div class="section-title">Notas fiscais</div>',
)


_, documentos_venda = preparar_documentos(
    notas_venda,
    itens_venda,
    "VENDA",
)


if documentos_venda.empty:

    st.info(
        "Sem notas para exibir nos filtros selecionados."
    )

else:

    tabela_documentos = documentos_venda[
        [
            "numero",
            "data",
            "destinatario",
            "documento_destinatario",
            "cidade_dest",
            "uf_dest",
            "valor_liquido",
            "qtd_total",
            "qtd_produtos",
            "cfops",
        ]
    ].rename(
        columns={
            "numero": "Nota",
            "data": "Data",
            "destinatario": "Cliente",
            "documento_destinatario": "Documento",
            "cidade_dest": "Cidade",
            "uf_dest": "UF",
            "valor_liquido": "Valor",
            "qtd_total": "Quantidade",
            "qtd_produtos": "Produtos",
            "cfops": "CFOPs",
        }
    )

    st.dataframe(
        tabela_documentos,
        width="stretch",
        height=400,
        hide_index=True,
        column_config={
            "Data": st.column_config.DateColumn(
                format="DD/MM/YYYY"
            ),
            "Valor": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Quantidade": st.column_config.NumberColumn(
                format="%.2f"
            ),
        },
    )


# =========================================================
# HISTÓRICO DE IMPORTAÇÕES
# =========================================================

st.html(
    '<div class="section-title">Últimas importações</div>',
)

st.dataframe(
    carregar_logs(),
    width="stretch",
    hide_index=True,
)