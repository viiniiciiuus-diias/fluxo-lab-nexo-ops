import html
import textwrap

import pandas as pd
import streamlit as st

from .visual import FUNDO, PRIMARIA


# =========================================================
# PALETA / SISTEMA VISUAL
# =========================================================

_COLORS = {
    # Visual Nexo Ops (23/11/2026): mesmos tons do Portal Nexo Ops e de utils/visual.py.
    "bg": "#0B1626",
    "surface": "#12223A",
    "surface_2": "#1a1f29",
    "surface_3": "#1f2531",
    "border": "#24395A",
    "border_hover": "#34496B",
    "text": "#F4F7FA",
    "muted": "#9FB0C6",
    "muted_2": "#6b7483",
    "accent": "#0B7383",
    "accent_soft": "rgba(11, 115, 131,0.10)",
}


# =========================================================
# CSS GLOBAL
# =========================================================

# Visual Nexo Ops (23/11/2026). A assinatura é a inclinação da faixa do logo (-20 graus): um
# traço azul-marinho e ciano inclinado no topo dos cards e sob o título. Sem MAIÚSCULAS espaçadas,
# sem brilhos nem cards que "pulam" no hover: linhas de 1px e o azul-marinho e ciano como destaque.
_GLOBAL_CSS = """
<style>

:root {
    color-scheme: dark; /* barras de rolagem, calendário e listas do navegador também em escuro */

    --af-bg: #0B1626;
    --af-surface: #12223A;
    --af-surface-2: #1a1f29;
    --af-border: #24395A;
    --af-border-hover: #34496B;
    --af-text: #F4F7FA;
    --af-muted: #9FB0C6;
    --af-accent: #0B7383;
    --af-accent-claro: #20C5D8;
    --af-forte: #fff;           /* 25/11: números e títulos grandes (no claro, quase preto: visual.py) */
    --af-apoio: #b4bbc6;        /* texto de apoio dos cards e do menu */
    --af-cabecalho: rgba(11,22,38,0.82);
    --af-display: "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
}

html, body, .stApp, [data-testid="stAppViewContainer"] { background: var(--af-bg); }
.stApp { color: var(--af-text); }

.block-container { max-width: 1500px; padding-top: 2.2rem; padding-bottom: 5rem; }
[data-testid="stHeader"] { background: var(--af-cabecalho); }

/* ---- barra lateral (o menu é estilizado em utils/visual.py) */
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] .stMarkdown p { color: var(--af-apoio); }
section[data-testid="stSidebar"] hr { border-color: var(--af-border); }

/* ---- botões secundários (o primário já é azul-marinho e ciano pelo tema) */
.stButton > button[kind="secondary"],
.stFormSubmitButton > button[kind="secondaryFormSubmit"] {
    min-height: 40px;
    border: 1px solid var(--af-border-hover);
    background: transparent;
    color: var(--af-text);
}
.stButton > button[kind="secondary"]:hover,
.stFormSubmitButton > button[kind="secondaryFormSubmit"]:hover {
    border-color: var(--af-accent-claro);
    color: var(--af-forte);
}

/* ---- títulos */
h1, h2, h3 { color: var(--af-text); font-family: var(--af-display); letter-spacing: -0.01em; }
hr { border-color: var(--af-border); }

/* ---- cabeçalho da página */
.dashboard-hero { position: relative; padding: 6px 0 30px; }
.dashboard-kicker { color: var(--af-muted); font-size: 14px; margin-bottom: 6px; }
.dashboard-title {
    color: var(--af-forte);
    font-family: var(--af-display);
    font-size: clamp(36px, 4.2vw, 56px);
    line-height: 1;
    font-weight: 600;
    letter-spacing: -0.015em;
    margin: 0;
}
.dashboard-subtitle { color: var(--af-muted); font-size: 15px; line-height: 1.55; max-width: 70ch; margin-top: 12px; }
.dashboard-rule { position: relative; height: 1px; width: 100%; margin-top: 26px; background: var(--af-border); }
.dashboard-rule::before {
    content: ""; position: absolute; left: 0; top: -1px; width: 72px; height: 3px;
    background: var(--af-accent); border-radius: 2px;
}

/* ---- seções */
.section-label { display: none; } /* rótulos antigos em maiúsculas: o título da seção já diz */
.section-title {
    color: var(--af-text);
    font-family: var(--af-display);
    font-size: 24px;
    line-height: 1.2;
    font-weight: 600;
    margin: 18px 0 16px;
}

[data-testid="stHorizontalBlock"] { gap: 1.25rem; }

/* ---- card de indicador (KPI) */
.kpi-card {
    position: relative;
    min-height: 128px;
    padding: 18px 20px 16px;
    border-radius: 3px;
    background: var(--af-surface);
    border: 1px solid var(--af-border);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 14px;
    container-type: inline-size;   /* 24/11: o valor mede-se pela largura do card, não da tela */
    overflow: hidden;
}
.kpi-card::before { /* traço azul-marinho e ciano inclinado, como a faixa do logo */
    content: ""; position: absolute; left: 18px; top: -1px; width: 36px; height: 3px;
    background: var(--af-accent); border-radius: 2px;
}
.kpi-title { color: var(--af-muted); font-size: 13.5px; line-height: 1.3; font-weight: 500; }
.kpi-title::first-letter { text-transform: uppercase; } /* alguns títulos estão em minúsculas no código */
.kpi-card[title] { cursor: help; }
.kpi-ajuda { opacity: .55; font-size: 11px; margin-left: 2px; }
/* 24/11 (usuário: valor saindo do card com 5 cards na linha): valor em cima, texto de apoio embaixo, à esquerda */
.kpi-row { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; min-width: 0; }
.kpi-value {
    color: var(--af-forte);
    font-family: var(--af-display);
    font-size: clamp(24px, 20cqi, 38px);     /* número curto ("120", "1 / 1"): grande */
    line-height: 1.05;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    max-width: 100%;
}
.kpi-value.longo { font-size: clamp(17px, 12.5cqi, 34px); }   /* "R$ 1.897.617,48" cabe no card mais estreito */
.kpi-detail { color: var(--af-apoio); font-size: 12.5px; line-height: 1.35; text-align: left; overflow-wrap: anywhere; }

/* ---- tabelas, alertas, legendas */
[data-testid="stDataFrame"] { margin-top: 8px; border: 1px solid var(--af-border); border-radius: 3px; overflow: hidden; }
div[data-testid="stAlert"] { border-radius: 3px; }
.stCaption, [data-testid="stCaptionContainer"] { color: var(--af-muted) !important; font-size: 13px !important; }

@media (max-width: 900px) {
    .block-container { padding-left: 1rem; padding-right: 1rem; }
    .dashboard-title { font-size: 36px; }
    .kpi-card { min-height: 116px; }
}

</style>
"""


# =========================================================
# APLICA O CSS GLOBAL
# =========================================================

def inject_card_css():
    """
    Injeta o sistema visual global do dashboard.

    Deve ser chamado uma vez no início de cada página.
    """

    st.html(_GLOBAL_CSS)


# =========================================================
# DATAS NOS GRÁFICOS (padrão brasileiro: dd/mm/aaaa)
# =========================================================

# Use estes formatos nos hovertemplates:  f"... %{{x|{HOVER_MES}}}"
HOVER_MES = "%m/%Y"
HOVER_DIA = "%d/%m/%Y"


def granularidade_periodo(inicio, fim):
    """
    Regra única para todos os gráficos de evolução:
    período dentro de um único mês -> "dia"; mais de um mês -> "mes".
    """
    inicio, fim = pd.Timestamp(inicio), pd.Timestamp(fim)
    return "dia" if (inicio.year, inicio.month) == (fim.year, fim.month) else "mes"


def estilizar_linha_suave(fig, cor=PRIMARIA):
    """Mesmo estilo do gráfico principal: linha, marcadores e área suave (azul-marinho e ciano Nexo Ops)."""
    fig.update_traces(
        mode="lines+markers",
        line=dict(color=cor, width=2.5, shape="spline"),
        marker=dict(size=8, color=cor, line=dict(color=FUNDO, width=2)),
        fill="tozeroy",
        fillcolor="rgba(11, 115, 131,0.08)",
    )
    fig.update_layout(hovermode="x")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(rangemode="tozero")
    return fig


def mes_para_data(periodos):
    """Converte uma série de Period('M') em datas (1º dia do mês) para o eixo X."""
    return pd.PeriodIndex(periodos).to_timestamp()


def formatar_eixo_datas(fig, datas, granularidade="mes", max_ticks=12):
    """
    Padroniza o eixo X de gráficos de tempo.

    - granularidade="mes": um rótulo por mês no formato mm/aaaa (ex.: 05/2026);
      com muitos meses, mostra de 2 em 2, 3 em 3 ou 6 em 6.
    - granularidade="dia": rótulos dd/mm (dd/mm/aa se o período passar de 4 meses),
      sem repetição nem horas.

    O eixo X do gráfico precisa receber datas reais (datetime), não texto.
    """
    datas = pd.to_datetime(pd.Series(list(datas)), errors="coerce").dropna()
    if datas.empty:
        return fig

    if granularidade == "mes":
        n = datas.dt.to_period("M").nunique()
        passo = 1 if n <= max_ticks else 2 if n <= 24 else 3 if n <= 36 else 6
        fig.update_xaxes(
            type="date", tickformat="%m/%Y", dtick=f"M{passo}",
            tickangle=0, hoverformat=HOVER_MES,
        )
    else:
        dias = (datas.max() - datas.min()).days
        fig.update_xaxes(
            type="date",
            tickformat="%d/%m" if dias <= 120 else "%d/%m/%y",
            nticks=max(2, min(max_ticks, datas.nunique())),
            tickangle=0, hoverformat=HOVER_DIA,
        )
    return fig


# =========================================================
# TEMA DOS GRÁFICOS
# =========================================================

def _template_da_tela():
    try:
        from .visual import template
    except ImportError:          # página aberta sem o pacote utils (testes antigos)
        from utils.visual import template
    return template()


def aplicar_tema(fig, height=None):
    """
    Aplica o padrão visual dos gráficos Plotly (tema "nexo" de utils/visual.py:
    fonte do sistema, fundo transparente, grade discreta, paleta Nexo Ops, 1.234,56).

    Mantida aqui porque outras páginas do projeto
    podem importar esta função diretamente.
    """

    nome = _template_da_tela()
    fig.update_layout(
        template=nome,                  # nexo_escuro ou nexo_claro, já misturados em visual.py (25/11)
        height=height,
        margin=dict(l=20, r=20, t=20, b=20),
        transition=dict(duration=250, easing="cubic-in-out"),
        separators=",.",  # padrão brasileiro: 1.234.567,89
    )
    try:                                # 03/12: o st.plotly_chart não aplica o tema de novo
        object.__setattr__(fig, "_cr_tema", nome)
    except Exception:
        pass
    return fig


# =========================================================
# KPI CARD
# =========================================================

def metric_card(
    title,
    value,
    detail="",
    ajuda=None,
):
    """
    Renderiza um KPI visual em HTML.

    O conteúdo é escapado antes de ser inserido
    no HTML para evitar interpretação indevida.
    """

    # 26/11 (usuário, item 10): explicação do número ao passar o mouse (utils/ajuda_cards.py)
    from .ajuda_cards import explicar
    ajuda = ajuda or explicar(title)
    dica = f' title="{html.escape(ajuda, quote=True)}"' if ajuda else ""
    marca = ' <span class="kpi-ajuda">ⓘ</span>' if ajuda else ""

    title = html.escape(
        str(title)
    )

    value = html.escape(
        str(value)
    )

    detail = html.escape(
        str(detail)
    )

    st.html(
        textwrap.dedent(
            f"""
        <div class="kpi-card"{dica}>

            <div class="kpi-title">
                {title}{marca}
            </div>

            <div class="kpi-row">

                <div class="kpi-value{' longo' if len(value) > 9 else ''}">
                    {value}
                </div>

                <div class="kpi-detail">
                    {detail}
                </div>

            </div>


        </div>
            """
        )
    )


# =========================================================
# CABEÇALHO DE PÁGINA
# =========================================================

def page_header(
    title,
    subtitle=None,
    kicker=None,
):
    """
    Renderiza um cabeçalho visual consistente.
    """

    parts = []

    if kicker:

        parts.append(
            f"""
            <div class="dashboard-kicker">
                {html.escape(str(kicker))}
            </div>
            """
        )

    parts.append(
        f"""
        <div class="dashboard-title">
            {html.escape(str(title))}
        </div>
        """
    )

    if subtitle:

        parts.append(
            f"""
            <div class="dashboard-subtitle">
                {html.escape(str(subtitle))}
            </div>
            """
        )

    parts.append(
        """
        <div class="dashboard-rule"></div>
        """
    )

    st.html(
        f"""
        <div class="dashboard-hero">
            {"".join(parts)}
        </div>
        """
    )

    # Aviso de pendências da Saúde dos dados no menu lateral de todas as páginas
    # (pedido do usuário, 10/11). Import aqui dentro para não criar ciclo.
    from .pendencias import aviso, aviso_pedidos_parados

    aviso("lateral")
    aviso_pedidos_parados()   # 23/11: pedido liberado parado sem NF
    from .avisos_frete import lateral as aviso_canhoto_e_agenda
    aviso_canhoto_e_agenda()  # 25/11 (item 10): canhoto do nosso carro atrasado e NF sem agendamento
