import html
import textwrap

import pandas as pd
import streamlit as st

from .visual import FUNDO, VERMELHO


# =========================================================
# PALETA / SISTEMA VISUAL
# =========================================================

_COLORS = {
    # Visual Nexo Ops (23/11/2026): mesmos tons do Portal Nexo Ops e de utils/visual.py.
    "bg": "#0d0d10",          # 08/12 (Traço Nexo Ops): preto neutro
    "surface": "#16161b",
    "surface_2": "#1d1d23",
    "surface_3": "#222229",
    "border": "#2a2a31",
    "border_hover": "#3a3a44",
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

    --af-bg: #0d0d10;
    --af-surface: #16161b;
    --af-surface-2: #1d1d23;
    --af-border: #2a2a31;
    --af-border-hover: #3a3a44;
    --af-text: #F4F7FA;
    --af-muted: #9FB0C6;
    --af-accent: #0B7383;
    --af-accent-claro: #20C5D8;
    --af-forte: #fff;           /* 25/11: números e títulos grandes (no claro, quase preto: visual.py) */
    --af-apoio: #b4bbc6;        /* texto de apoio dos cards e do menu */
    --af-cabecalho: rgba(13,13,16,0.82);
    --af-display: "Bahnschrift SemiCondensed", Bahnschrift, "Segoe UI", sans-serif;
}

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

/* ---- card de indicador (KPI): 14/12 o padrão de card passou para o design system (utils/visual.py), igual nos
   dois painéis. A "faixa" de 08/12 (cards colados numa barra só) saiu: o Faturar e os fretes usavam cards
   separados e os dois jeitos conviviam; agora todo card é separado, com o mesmo acabamento. */

/* ---- tabelas, alertas, legendas */
[data-testid="stDataFrame"] { margin-top: 8px; }
.stCaption, [data-testid="stCaptionContainer"] { color: var(--af-muted) !important; font-size: 13px !important; }

@media (max-width: 900px) {
    .block-container { padding-left: 1rem; padding-right: 1rem; }
    .dashboard-title { font-size: 36px; }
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


def estilizar_linha_suave(fig, cor=VERMELHO):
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

# 14/12 (design system): a luz do card diz onde olhar. Sem `estado=` no código, o título decide (só apresentação:
# nenhum número muda). "destaque" = o indicador principal da página; "atencao" = pendência com valor maior que zero.
_TITULOS_DESTAQUE = ("faturamento", "faturamento (valor cobrado)", "faturamento do dia")   # um por página
_TITULOS_PENDENCIA = ("pendências", "boletos pendentes", "valor pendente", "notas pendentes", "urgentes",
                      "vendas sem transportadora", "sem tratamento no sistema", "valor das nfs sem tratamento",
                      "total vencido", "erros da importação", "canceladas hoje", "pedidos parados")


def _tem_valor(valor):
    """Zero ("0", "R$ 0,00", "0 / 3") ou sem número = não tem; qualquer outro número = tem."""
    import re
    numeros = re.findall(r"\d+(?:[.,]\d+)*", str(valor))
    return bool(numeros) and bool(numeros[0].strip("0.,"))


def estado_do_card(titulo, valor):
    t = str(titulo).strip().lower()
    if t in _TITULOS_DESTAQUE:
        return "destaque"
    if t in _TITULOS_PENDENCIA:
        return "atencao" if _tem_valor(valor) else "apagado"
    return ""


def metric_card(
    title,
    value,
    detail="",
    ajuda=None,
    estado=None,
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
    marca = '&nbsp;<span class="kpi-ajuda">ⓘ</span>' if ajuda else ""   # 14/12: o ⓘ não desce sozinho para a 2ª linha

    estado = estado_do_card(title, value) if estado is None else estado
    classe = f" {estado}" if estado in ("destaque", "atencao", "alerta", "ok", "apagado") else ""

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
        <div class="kpi-card{classe}"{dica}>

            <div class="kpi-title{' duas-linhas' if len(title) > 24 else ''}">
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
    compacto=True,
    direita=None,
):
    """
    Renderiza um cabeçalho visual consistente.

    compacto=True (14/12, piloto da revisão de UX na página Faturar): título e descrição numa linha só, sem o
    rótulo de cima nem o traço (devolve ~250 px de altura ao trabalho); o aviso de pedidos liberados aparece em
    linha logo abaixo, em vez da caixa flutuante que cobria a tabela.
    """

    if compacto:
        # direita: função que desenha a ação principal da página (ex.: um botão) na mesma linha do título
        topo = f"""
            <div class="cr-topo">
                <h1 class="cr-topo-titulo">{html.escape(str(title))}</h1>
                {f'<span class="cr-topo-sub">{html.escape(str(subtitle))}</span>' if subtitle else ''}
            </div>
            """
        if direita:
            c1, c2 = st.columns([5, 1.25], vertical_alignment="center")
            with c1:
                st.html(topo)
            with c2:
                direita()
        else:
            st.html(topo)
        _avisos_do_cabecalho(liberacoes_em_linha=True)
        return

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

    _avisos_do_cabecalho()


def _avisos_do_cabecalho(liberacoes_em_linha=False):
    # Aviso de pendências da Saúde dos dados no menu lateral de todas as páginas
    # (pedido do usuário, 10/11). Import aqui dentro para não criar ciclo.
    from .pendencias import aviso, aviso_pedidos_parados

    aviso("lateral")
    aviso_pedidos_parados()   # 23/11: pedido liberado parado sem NF
    from .avisos_frete import lateral as aviso_canhoto_e_agenda
    aviso_canhoto_e_agenda()  # 25/11 (item 10): canhoto do nosso carro atrasado e NF sem agendamento
    from .tela_liberacoes import alerta as aviso_liberacoes
    aviso_liberacoes(em_linha=liberacoes_em_linha)   # 11/12: pedido liberado pelo portal (caixa para a logística; atrasados para o faturamento)
    from .aviso_faturar import alerta as aviso_faturar
    aviso_faturar()   # 14/12: pedido liberado para faturar (caixa + notificação do Windows); no Faturar só a notificação


# =========================================================
# CARDS DE ESTADO CLICÁVEIS (14/12, piloto da revisão de UX)
# =========================================================
# Faixa de cards que também é o seletor da lista (substitui o 2º nível de abas). Por baixo é um
# st.segmented_control: um clique troca a lista, a escolha fica guardada pela chave e sobrevive à atualização
# automática. Regra de luz: só o card com algo a fazer acende (âmbar); zero fica apagado; concluído em verde.

def _css_estados(chave, estados):
    claro = False
    try:
        from .visual import tema_ativo
        claro = tema_ativo() == "claro"
    except Exception:
        pass
    ambar = "#B54708" if claro else "#F5A524"
    verde = "#067647" if claro else "#46C48A"
    base = f".st-key-{chave}"
    regras = [f"""
{base} [data-testid="stButtonGroup"] {{ display: grid; grid-template-columns: repeat({len(estados)}, minmax(0, 1fr));
    gap: 10px; width: 100%; }}
{base} [data-testid="stButtonGroup"] > div {{ display: contents; }}
{base} button {{ all: unset; box-sizing: border-box; cursor: pointer; position: relative; display: block; text-align: left;
    padding: 14px 16px 13px; border-radius: var(--ds-raio); border: 1px solid var(--ds-borda);
    border-top-color: var(--ds-borda-forte); box-shadow: var(--ds-sombra);
    background: linear-gradient(180deg, var(--ds-camada-2), var(--ds-camada-1));
    transition: border-color .18s ease, box-shadow .18s ease; min-height: 104px; }}
{base} button > div, {base} button [data-testid="stMarkdownContainer"] {{ display: block !important; width: 100%;
    text-align: left; justify-content: flex-start !important; align-items: flex-start !important; }}
{base} button {{ display: flex !important; flex-direction: column; justify-content: flex-start !important;
    align-items: stretch !important; }}
{base} button > div {{ margin: 0 !important; }}
{base} button span {{ display: block !important; }}
{base} button:hover {{ border-color: var(--ds-borda-forte); }}
{base} button:focus-visible {{ outline: 2px solid {ambar}; outline-offset: 2px; }}
{base} button p {{ margin: 0; color: var(--ds-apoio); font-size: 13px; line-height: 1.35; text-align: left; }}
{base} button strong {{ display: block; margin: 8px 0 6px; color: var(--af-forte); font-family: var(--ds-display);
    font-size: 30px; line-height: 1; font-weight: 600; font-variant-numeric: tabular-nums; }}
{base} button em {{ font-style: normal; font-size: 12.5px; color: var(--ds-fraco); }}
{base} button:focus:not(:focus-visible), {base} button:active {{ border-color: var(--ds-borda) !important;
    box-shadow: none; outline: none; }}
{base} button[aria-checked="true"], {base} button[aria-checked="true"]:focus {{
    border-color: color-mix(in srgb, var(--af-forte) 34%, transparent) !important;
    background: linear-gradient(180deg, var(--ds-camada-3), var(--ds-camada-2)); }}
{base} button[aria-checked="true"]::after {{ content: ""; position: absolute; left: 12px; right: 12px; bottom: 0; height: 3px;
    background: var(--ds-vermelho); transform: skewX(-20deg); box-shadow: 0 0 12px var(--ds-vermelho-luz); }}
@media (prefers-reduced-motion: reduce) {{ {base} button {{ transition: none; }} }}
@media (max-width: 900px) {{ {base} [data-testid="stButtonGroup"] {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
"""]
    for i, e in enumerate(estados, start=1):
        b = f'{base} [data-testid="stButtonGroup"] button:nth-of-type({i})'
        if e.get("estado") == "atencao" and e.get("valor"):
            regras.append(f"""
{b}, {b}:focus {{ border-color: color-mix(in srgb, {ambar} 60%, transparent) !important;
    box-shadow: 0 0 0 1px color-mix(in srgb, {ambar} 22%, transparent), 0 0 22px -8px color-mix(in srgb, {ambar} 60%, transparent);
    background: radial-gradient(120% 90% at 0% 0%, color-mix(in srgb, {ambar} 13%, transparent), transparent 60%),
                linear-gradient(180deg, var(--ds-camada-2), var(--ds-camada-1)); }}
{b} strong {{ color: {ambar}; }}""")
        elif e.get("estado") == "ok" and e.get("valor"):
            regras.append(f"{b} strong {{ color: {verde}; }}")
        elif not e.get("valor"):
            regras.append(f"{b} strong {{ color: var(--ds-fraco); }}")
    return "<style>" + "\n".join(regras) + "</style>"


def cards_de_estado(chave, estados, padrao=None):
    """Faixa de cards clicáveis; devolve a chave do card escolhido.

    estados = [{"chave", "rotulo", "valor", "apoio", "estado": "atencao"|"ok"|"neutro"}]. Card com estado
    "atencao" e valor > 0 acende em âmbar. Clicar no card já escolhido não o desmarca.
    """
    por_chave = {e["chave"]: e for e in estados}
    if not por_chave:
        return None
    padrao = padrao if padrao in por_chave else estados[0]["chave"]
    if st.session_state.get(chave) not in por_chave:
        st.session_state[chave] = padrao

    def rotulo(k):
        e = por_chave[k]
        apoio = str(e.get("apoio") or "").replace("*", "")
        return f"{e['rotulo']}  \n**{e.get('valor', 0)}**  \n*{apoio}*" if apoio else f"{e['rotulo']}  \n**{e.get('valor', 0)}**"

    st.html(_css_estados(chave, estados))
    ultimo = chave + "__ultimo"

    def _manter():   # clicar no card já escolhido desmarcaria (o segmented_control permite nenhum): fica o mesmo
        if st.session_state.get(chave) is None:
            st.session_state[chave] = st.session_state.get(ultimo, padrao)
        st.session_state[ultimo] = st.session_state[chave]

    escolha = st.segmented_control("Situação", list(por_chave), format_func=rotulo, key=chave, on_change=_manter,
                                   label_visibility="collapsed", width="stretch")
    return escolha or padrao
