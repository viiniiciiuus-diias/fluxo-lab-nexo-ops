"""Visual Nexo Ops dos painéis (23/11/2026), o mesmo do Portal Nexo Ops.

- Tema dos gráficos Plotly ("nexo"): fundo transparente, fonte do sistema (Segoe UI no
  Windows, Roboto/Helvetica nos outros), separadores brasileiros e a paleta abaixo. O plotly express usa o
  `colorway` do tema padrão para pintar as séries; por isso um gráfico de uma
  série só sai no azul-marinho e ciano Nexo Ops sem precisar mudar a página.
- CSS dos elementos do Streamlit que o config.toml não alcança: menu lateral,
  cards do st.metric, títulos.
- `aplicar()` é chamado por `portal.exigir_acesso` no começo de toda página.
- Tema claro ou escuro (25/11, pedido do usuário: "tem pessoas com dificuldades no tema escuro"): a escolha
  fica no cookie `cr_tema` (vale para os dois painéis e para todas as páginas, neste navegador) e é trocada no
  fim do menu lateral (`seletor_tema`). O Streamlit guarda o tema ativo no navegador POR PÁGINA
  (localStorage `stActiveTheme-<caminho>-v2`, visto no código do Streamlit 1.66): `aplicar()` copia a escolha
  do cookie para a página aberta e recarrega uma vez se o tema ativo for o outro. Ao atualizar o Streamlit,
  conferir se a chave mudou. As cores do Streamlit vêm do config.toml ([theme.dark] e [theme.light]); as
  nossas (CSS e gráficos), daqui.

Paleta categórica (ordem fixa, nunca reciclada): azul-marinho e ciano Nexo Ops + os 7 tons da paleta
de referência da skill dataviz (modo escuro), reordenados e conferidos em 23/11 com
um porte do validate_palette.js: pares vizinhos com distância >= 15 em visão normal
e >= 8 com protanopia, deuteranopia e tritanopia; os 3 primeiros passam também em
todos os pares (gráfico de dispersão). Portfólio: o vermelho da marca original virou
azul-marinho e ciano e os verdes saíram da paleta (se confundiriam com ele).

Arquivo copiado de propósito nos dois painéis (um projeto não importa o outro).
"""
import os
import re
from pathlib import Path

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

COOKIE_TEMA = "cr_tema"      # "claro" ou "escuro" (padrão: escuro, como era)
VERMELHO = "#168FA0"         # vermelho Nexo Ops (planos, barras, linha principal)
VINHO = "#0B7383"            # vermelho escuro Nexo Ops
VERMELHO_CLARO = "#20C5D8"   # texto vermelho com contraste no fundo escuro
FUNDO = "#0d0d10"             # 08/12 (Traço Nexo Ops): preto neutro (era #0B1626, azulado)
CHAPA = "#16161b"
LINHA = "#2a2a31"
TEXTO = "#F4F7FA"
FRACO = "#9FB0C6"
NEUTRO = "#8A9BB2"           # barras de "sai do total" (cascata), referência
CINZA_GRAFICO = "#8e919b"    # 08/12 (Traço Nexo Ops): cor das séries comuns; contraste 3:1 no escuro e no claro

# 08/12 (Traço Nexo Ops, etapa 2, aprovado pelo usuário): o vermelho Nexo Ops saiu da paleta das séries. Ele marca
# só UM elemento por gráfico (o maior do ranking, a linha principal, o total): destacar_maior() abaixo.
# Gráfico de uma série só sai cinza. As outras cores continuam as conferidas em 23/11.
PALETA = ["#8e919b", "#3987e5", "#c98500", "#199e70", "#d95926", "#9085e9", "#d55181", "#0ca30c"]
# Sequencial (magnitude): um tom só, do quase-fundo ao vermelho claro.
# 08/12: do cinza ao vermelho (antes era todo vermelho): os maiores valores aparecem, o resto fica quieto.
SEQUENCIAL = [[0.0, "#2a2a31"], [0.4, "#5d5f69"], [0.75, "#0B7383"], [1.0, "#20C5D8"]]
SEQUENCIAL_CLARO = [[0.0, "#eceef2"], [0.4, "#b9bcc5"], [0.75, "#168FA0"], [1.0, "#0F3D5C"]]
FONTE = "Bahnschrift, 'Segoe UI', system-ui, sans-serif"
LOGO = Path(__file__).with_name("logo-nexo-ops.svg")

_eixo = dict(gridcolor="rgba(255,255,255,0.05)", linecolor=LINHA, tickcolor=LINHA, zeroline=False,
             color=FRACO, title_font=dict(size=12), tickfont=dict(size=11))
pio.templates["nexo"] = go.layout.Template(layout=dict(
    colorway=PALETA,
    font=dict(family=FONTE, color="#dce1e8", size=12),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    separators=",.",
    title=dict(font=dict(family=FONTE, size=16, color=TEXTO), x=0, xanchor="left"),
    hoverlabel=dict(bgcolor="#121216", bordercolor="rgba(255,255,255,0.22)", font=dict(family=FONTE, color=TEXTO, size=13),
                    align="left"),
    legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color="#c9ced6")),
    colorscale=dict(sequential=SEQUENCIAL, sequentialminus=SEQUENCIAL),
    xaxis=_eixo, yaxis=_eixo,
    bargap=0.3, barcornerradius=3,
))
# 24/11 (velocidade): "plotly_dark+nexo" fazia o Plotly misturar os dois temas a CADA gráfico (~240 ms cada;
# o clique na página Vendas gastava ~2 s nisso). Misturado uma vez e guardado com nome: ~60 ms por gráfico.
pio.templates["nexo_escuro"] = pio.templates["plotly_dark+nexo"]
pio.templates.default = "nexo_escuro"

# 25/11: o mesmo tema para o fundo claro (texto escuro, grade cinza clara)
_eixo_claro = dict(gridcolor="rgba(0,0,0,0.07)", linecolor="#C9D3E0", tickcolor="#C9D3E0", zeroline=False,
                   color="#4F6378", title_font=dict(size=12), tickfont=dict(size=11))
pio.templates["nexo_claro_base"] = go.layout.Template(layout=dict(
    colorway=PALETA,
    font=dict(family=FONTE, color="#1E3554", size=12),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    separators=",.",
    title=dict(font=dict(family=FONTE, size=16, color="#142B4A"), x=0, xanchor="left"),
    hoverlabel=dict(bgcolor="#ffffff", bordercolor="#C9D3E0", font=dict(family=FONTE, color="#142B4A", size=12)),
    legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color="#3b4352")),
    colorscale=dict(sequential=SEQUENCIAL_CLARO, sequentialminus=SEQUENCIAL_CLARO),
    xaxis=_eixo_claro, yaxis=_eixo_claro,
    bargap=0.3, barcornerradius=3,
))
pio.templates["nexo_claro"] = pio.templates["plotly_white+nexo_claro_base"]


def destacar_maior(fig, cor_base=CINZA_GRAFICO, cor_destaque=VERMELHO):
    """08/12 (Traço Nexo Ops): barras em cinza e só a maior em vermelho. Para gráfico de barras de UMA série
    (rankings: top clientes, produtos, UFs). Gráfico com mais de uma série fica como está."""
    barras = [t for t in fig.data if getattr(t, "type", None) == "bar"]
    if len(barras) != 1:
        return fig
    t = barras[0]
    valores = t.x if t.orientation == "h" else t.y
    try:
        valores = [float(v) if v is not None else float("-inf") for v in list(valores)]
    except (TypeError, ValueError):
        return fig
    if not valores:
        return fig
    maior = valores.index(max(valores))
    t.marker.color = [cor_destaque if i == maior else cor_base for i in range(len(valores))]
    return fig


def _destaque_automatico(fig):
    """08/12 (Traço Nexo Ops): gráfico de barras de UMA série que ficou no cinza padrão da paleta ganha o destaque
    vermelho na maior barra, em todas as páginas, sem mexer em cada uma. Gráfico com cor escolhida no código
    (outra cor, lista de cores, várias séries) não é tocado."""
    barras = [t for t in fig.data if getattr(t, "type", None) == "bar"]
    if len(barras) == 1 and len(fig.data) == 1:
        cor = barras[0].marker.color
        if isinstance(cor, str) and cor.lower() == CINZA_GRAFICO:
            destacar_maior(fig)
    return fig


def tema_escolhido():
    """"claro" ou "escuro": o que a pessoa escolheu (cookie), padrão claro."""
    try:
        valor = st.context.cookies.get(COOKIE_TEMA)
    except Exception:
        valor = None
    return valor if valor in ("claro", "escuro") else "claro"   # portfólio: padrão claro (paleta Nexo Ops)


def tema_ativo():
    """O tema que o navegador está mostrando agora ("claro"/"escuro"); sem a informação, o escolhido."""
    try:
        tipo = st.context.theme.type
    except Exception:
        tipo = None
    return {"light": "claro", "dark": "escuro"}.get(tipo) or tema_escolhido()


def template():
    """Nome do tema Plotly para o tema da tela."""
    return "nexo_claro" if tema_ativo() == "claro" else "nexo_escuro"


FORMATO_DATA = "%d/%m/%Y"
_RE_DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?$")


def _parece_data(valores):
    """Os valores de um eixo são datas? (datetime, date, numpy datetime64 ou texto aaaa-mm-dd)."""
    import datetime as _dt
    try:
        import numpy as np
        if isinstance(valores, np.ndarray) and np.issubdtype(valores.dtype, np.datetime64):
            return True
    except Exception:
        pass
    try:
        amostra = [v for v in list(valores)[:20] if v is not None and v == v]
    except TypeError:
        return False
    if not amostra:
        return False
    if all(isinstance(v, (_dt.date, _dt.datetime)) or type(v).__name__ in ("Timestamp", "datetime64") for v in amostra):
        return True
    return all(isinstance(v, str) and _RE_DATA_ISO.match(v) for v in amostra)


def _datas_brasileiras(fig):
    """26/11 (usuário): eixo de data em dd/mm/aaaa (o Plotly mostrava "Nov 23, 2026" ou "2026-11-23"), também na
    caixinha do mouse. Só mexe em eixo que já tem formato definido? Não: só onde não há formato escolhido no código."""
    eixos = set()
    for tr in getattr(fig, "data", []) or []:
        for letra in ("x", "y"):
            valores = getattr(tr, letra, None)
            if valores is not None and _parece_data(valores):
                nome = getattr(tr, letra + "axis", None) or letra
                eixos.add(nome.replace(letra, letra + "axis", 1))
    for nome, eixo in fig.layout.to_plotly_json().items():
        if (nome.startswith("xaxis") or nome.startswith("yaxis")) and isinstance(eixo, dict) and eixo.get("type") == "date":
            eixos.add(nome)
    for nome in eixos:
        atual = fig.layout[nome] if nome in fig.layout else None
        ajuste = {}
        if atual is None or not atual.tickformat:
            ajuste["tickformat"] = FORMATO_DATA
        if atual is None or not atual.hoverformat:
            ajuste["hoverformat"] = FORMATO_DATA
        if ajuste:
            fig.update_layout({nome: ajuste})


def marcar_tema(fig, nome):
    """03/12 (velocidade): anota no gráfico o tema já aplicado, para não aplicar de novo (cada aplicação do tema custa
    ~60 ms no Plotly; a página principal aplicava duas vezes em cada gráfico, ~1,3 s por clique)."""
    try:
        object.__setattr__(fig, "_cr_tema", nome)
    except Exception:
        pass


def _rgba(cor, alfa):
    """'#168FA0' ou 'rgb(1,2,3)' -> 'rgba(r,g,b,alfa)'; outra coisa -> None."""
    cor = str(cor or "").strip()
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", cor)
    if m:
        r, g, b = (int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))
        return f"rgba({r},{g},{b},{alfa})"
    m = re.fullmatch(r"rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*[\d.]+)?\)", cor)
    return f"rgba({m.group(1)},{m.group(2)},{m.group(3)},{alfa})" if m else None


def _acabamento(fig):
    """14/12 (design system, pedido do usuário: gráficos com mais presença). Só a APARÊNCIA; dados, séries e eixos
    ficam como a página fez:
    - linhas: curva suave (spline) e 2,5 px; pontos com contorno escuro (parecem acesos sobre o fundo);
    - gráfico de linha com 1 ou 2 séries, sem preenchimento escolhido e sem valor negativo: área com degradê da
      própria cor (forte junto à linha, some no zero). Com valor negativo não preenche (o zero ficaria enganoso);
    - o brilho da linha vermelha e a profundidade das barras são CSS (visual._CSS), para não pesar o Plotly."""
    linhas = [t for t in fig.data if getattr(t, "type", None) == "scatter" and "lines" in str(t.mode or "lines")]
    cores = list(fig.layout.template.layout.colorway or PALETA) if fig.layout.template else PALETA
    for i, t in enumerate(linhas):
        n = len(t.x) if t.x is not None else 0
        if t.line.shape is None and n <= 400:
            t.line.shape = "spline"
            t.line.smoothing = 0.35      # curva leve: passa pelos pontos sem inventar picos entre eles
        if t.line.width is None:
            t.line.width = 2.5
        if "markers" in str(t.mode or ""):
            if t.marker.line.width is None:
                t.marker.line.width = 1.5
                t.marker.line.color = "rgba(11,11,14,.9)"
            if t.marker.size is None:
                t.marker.size = 7
    if 1 <= len(linhas) <= 2 and len(fig.data) == len(linhas):
        for i, t in enumerate(linhas):
            if t.fill not in (None, "none") or t.stackgroup:
                continue
            try:
                ys = [float(v) for v in (t.y if t.y is not None else []) if v is not None]
            except (TypeError, ValueError):
                continue
            if not ys or min(ys) < 0:
                continue
            cor = t.line.color or cores[i % len(cores)]
            topo, base = _rgba(cor, .26 if i == 0 else .14), _rgba(cor, 0)
            if not topo:
                continue
            t.line.color = cor
            t.fill = "tozeroy"
            t.fillgradient = dict(type="vertical", colorscale=[[0, base], [1, topo]])
    return fig


def _com_tema(fig):
    try:
        if fig is not None and hasattr(fig, "update_layout"):
            nome = template()
            if getattr(fig, "_cr_tema", None) != nome:      # aplicar_tema já pôs este tema: pula
                fig.update_layout(template=nome)
                marcar_tema(fig, nome)
            _datas_brasileiras(fig)
            _destaque_automatico(fig)
            _acabamento(fig)
            cores = cores_da_pessoa()          # 17/12: cor da pessoa no lugar do vermelho Nexo Ops
            if cores:
                _recolorir(fig, cores)
    except Exception:
        pass
    return fig


def _config_datas(dados, column_config, converter_texto):
    """26/11 (usuário): colunas de data das tabelas em dd/mm/aaaa (o Streamlit mostra aaaa-mm-dd). Só nas colunas sem
    configuração no código. `converter_texto`: texto aaaa-mm-dd vira data (só em tabela de leitura, st.dataframe)."""
    import datetime as _dt
    import pandas as pd
    df = getattr(dados, "data", dados) if type(dados).__name__ == "Styler" else dados
    if not isinstance(df, pd.DataFrame) or df.empty:
        return dados, column_config
    config = dict(column_config or {})
    novo = None
    for col in df.columns:
        if col in config or not isinstance(col, str):
            continue
        serie = df[col]
        if converter_texto and (serie.dtype == object or pd.api.types.is_string_dtype(serie)) and type(dados).__name__ != "Styler":
            amostra = serie.dropna().head(50)
            if len(amostra) and all(isinstance(v, str) and _RE_DATA_ISO.match(v) for v in amostra):
                convertida = pd.to_datetime(serie, errors="coerce", format="ISO8601")
                if convertida.notna().sum() == serie.notna().sum():
                    novo = df.copy() if novo is None else novo
                    novo[col] = convertida
                    serie = convertida
        if pd.api.types.is_datetime64_any_dtype(serie):
            s_ = serie.dropna()
            if getattr(s_.dt, "tz", None) is not None:
                s_ = s_.dt.tz_localize(None)
            com_hora = bool(len(s_)) and bool((s_ != s_.dt.normalize()).any())
            config[col] = (st.column_config.DatetimeColumn(col, format="DD/MM/YYYY HH:mm") if com_hora
                           else st.column_config.DateColumn(col, format="DD/MM/YYYY"))
        elif serie.dtype == object:
            amostra = serie.dropna().head(20)
            if len(amostra) and all(isinstance(v, _dt.date) and not isinstance(v, _dt.datetime) for v in amostra):
                config[col] = st.column_config.DateColumn(col, format="DD/MM/YYYY")
    return (novo if novo is not None else dados), (config or column_config)


def _instalar_tabelas_com_data():
    from streamlit.delta_generator import DeltaGenerator
    if getattr(DeltaGenerator.dataframe, "_cr_datas", False):
        return
    orig_df, orig_ed = DeltaGenerator.dataframe, DeltaGenerator.data_editor

    def dataframe(self, data=None, *args, **kwargs):
        try:
            data, kwargs["column_config"] = _config_datas(data, kwargs.get("column_config"), True)
        except Exception:
            pass
        return orig_df(self, data, *args, **kwargs)

    def data_editor(self, data, *args, **kwargs):
        try:
            _, kwargs["column_config"] = _config_datas(data, kwargs.get("column_config"), False)
        except Exception:
            pass
        return orig_ed(self, data, *args, **kwargs)

    dataframe._cr_datas = data_editor._cr_datas = True
    DeltaGenerator.dataframe, DeltaGenerator.data_editor = dataframe, data_editor
    st.dataframe, st.data_editor = st._main.dataframe, st._main.data_editor


def _instalar_plotly_com_tema():
    """Todo gráfico Plotly sai com o tema da tela de quem está vendo (o padrão do Plotly vale para o servidor
    inteiro e serve várias pessoas ao mesmo tempo; por isso a troca é feita na hora de desenhar)."""
    from streamlit.delta_generator import DeltaGenerator
    if getattr(DeltaGenerator.plotly_chart, "_cr_tema", False):
        return
    original = DeltaGenerator.plotly_chart

    def plotly_chart(self, figure_or_data=None, *args, **kwargs):
        return original(self, _com_tema(figure_or_data), *args, **kwargs)

    plotly_chart._cr_tema = True
    DeltaGenerator.plotly_chart = plotly_chart

    st.plotly_chart = st._main.plotly_chart     # o st.plotly_chart guardava o método antigo


def _instalar_metric_com_ajuda():
    """26/11 (usuário, item 10): todo st.metric ganha a explicação do número (o "?" ao lado do título, com o texto ao
    passar o mouse), pelo título, em utils/ajuda_cards.py. `help=` escrito no código continua valendo."""
    from streamlit.delta_generator import DeltaGenerator
    if getattr(DeltaGenerator.metric, "_cr_ajuda", False):
        return
    try:
        from .ajuda_cards import explicar
    except ImportError:
        from utils.ajuda_cards import explicar
    original = DeltaGenerator.metric

    def metric(self, label, *args, **kwargs):
        if not kwargs.get("help"):
            try:
                texto = explicar(label)
                if texto:
                    kwargs["help"] = texto
            except Exception:
                pass
        return original(self, label, *args, **kwargs)

    metric._cr_ajuda = True
    DeltaGenerator.metric = metric
    st.metric = st._main.metric


_instalar_plotly_com_tema()
_instalar_tabelas_com_data()
_instalar_metric_com_ajuda()


_CSS = """
<style>
:root { --cr-vermelho: #168FA0; --cr-vinho: #0B7383; --cr-vermelho-claro: #20C5D8; --cr-fundo: #0d0d10;
  --cr-chapa: #16161b; --cr-linha: #2a2a31; --cr-texto: #F4F7FA; --cr-fraco: #959eac; color-scheme: dark;
  --cr-lateral: #0b0b0e; --cr-link: #c9ced6; --cr-forte: #fff;
  --cr-erro: #f04438; --cr-erro-texto: #ff8e8e; --cr-erro-fundo: #2a1215; }  /* 08/12: erro != vermelho Nexo Ops */
/* 14/12 (piloto UX): blocos só com script ou estilo (tema, avisos, correções) têm altura 0 mas cada um somava
   16 px de espaçamento no topo de toda página (~80 px). Escondidos depois de carregados; o script já rodou. */
[data-testid="stElementContainer"]:has(> [data-testid="stHtml"] > script:only-child),
[data-testid="stElementContainer"]:has(> [data-testid="stHtml"] > style:only-child) { display: none; }
/* o espaço do topo passa a ser só o da barra do Streamlit (60 px) + 1rem, em vez de depender desses blocos */
.stMainBlockContainer.block-container { padding-top: calc(60px + 1rem); }

/* 10/12 (usuário: "a tela fica mais escura carregando sem eu nem ter terminado de selecionar"): enquanto a página
   roda de novo, o Streamlit apaga (opacidade 0,33) o que ainda não foi redesenhado. Fica normal; o "Running" do canto
   superior continua avisando que está carregando. */
.stElementContainer[data-stale="true"], [data-testid="stElementContainer"][data-stale="true"] {
  opacity: 1 !important; transition: none !important; }

/* ---- menu lateral */
section[data-testid="stSidebar"] { background: var(--cr-lateral); border-right: 1px solid var(--cr-linha); }
.st-key-cr_menu, .st-key-cr_menu [data-testid="stVerticalBlock"] { gap: 0; }
.st-key-cr_menu .stElementContainer { margin: 0; }
.cr-quem { margin: 0 0 6px; line-height: 1.3; }
.cr-quem b { display: block; color: var(--cr-texto); font-size: 14px; font-weight: 600; }
.cr-quem span { color: var(--cr-fraco); font-size: 12.5px; }
.cr-link, .st-key-cr_menu a[data-testid="stPageLink-NavLink"] {
  display: block; position: relative; padding: 5px 10px 5px 14px; margin: 1px 0; border-radius: 2px;
  color: var(--cr-link) !important; text-decoration: none !important; font-size: 14px; line-height: 1.35; background: none; }
.st-key-cr_menu a[data-testid="stPageLink-NavLink"] p { font-size: 14px; color: inherit; }
.cr-link:hover, .st-key-cr_menu a[data-testid="stPageLink-NavLink"]:hover { background: var(--cr-chapa);
  color: var(--cr-texto) !important; }
.cr-link.ativo { color: var(--cr-forte) !important; background: var(--cr-chapa); font-weight: 600; }
.cr-link.ativo::before { content: ""; position: absolute; left: 3px; top: 6px; bottom: 6px; width: 3px;
  background: var(--cr-primaria); border-radius: 2px; }
.cr-link:focus-visible, .st-key-cr_menu a[data-testid="stPageLink-NavLink"]:focus-visible {
  outline: 2px solid var(--cr-primaria-clara); outline-offset: 1px; }
.cr-quem + .cr-link { margin-bottom: 8px; }
.cr-filtros-ativos { margin: -6px 0 6px; font-size: 12.5px; color: var(--cr-fraco); }
.cr-filtros-ativos span { margin-right: 4px; }
.cr-filtros-ativos b { color: var(--cr-texto); font-weight: 600; }
.cr-filtros-ativos i { font-style: normal; }
.cr-sair-area { margin: 14px 0 2px; padding-top: 12px; border-top: 1px solid var(--cr-linha); }
.cr-sair { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 40px; padding: 8px 14px;
  border: 1px solid var(--cr-linha); border-radius: 8px; color: var(--cr-link) !important; text-decoration: none !important;
  font-size: 14px; font-weight: 600; background: transparent; transition: border-color .15s, color .15s, background-color .15s; }
.cr-sair:hover { border-color: rgba(240,68,56,.55); color: var(--cr-forte) !important; background: rgba(240,68,56,.06); }
.cr-sair:focus-visible { outline: 2px solid var(--cr-vermelho-claro); outline-offset: 2px; }
.cr-sair span { font-size: 15px; opacity: .75; }
.st-key-cr_menu [data-testid="stExpander"] details { border: 0; background: none; }
.st-key-cr_menu [data-testid="stExpander"] summary { padding: 7px 4px; font-size: 13px; color: var(--cr-fraco);
  border-top: 1px solid var(--cr-linha); border-radius: 0; }
.st-key-cr_menu [data-testid="stExpander"] summary:hover { color: var(--cr-texto); }
.st-key-cr_menu [data-testid="stExpander"] summary p { font-size: 13px; font-weight: 600; }
.st-key-cr_menu [data-testid="stExpanderDetails"] { padding: 0 0 6px; }

/* =====================================================================================================
   DESIGN SYSTEM "TRAÇO Nexo Ops — SALA DE CONTROLE" (14/12, pedido do usuário: identidade própria, cards iguais em
   todas as páginas, gráficos com mais presença). Um lugar só para os dois painéis (este arquivo é copiado nos
   dois). Regra da luz: a marca é o traço vermelho inclinado; brilho só onde há o que olhar (indicador
   principal, pendência, linha principal do gráfico). Nada pisca e nada se move sozinho depois de carregar.
   ===================================================================================================== */
:root {
  --ds-fundo: #0b0b0e; --ds-camada-1: #121216; --ds-camada-2: #17171c; --ds-camada-3: #1e1e24;
  --ds-borda: rgba(255,255,255,.075); --ds-borda-forte: rgba(255,255,255,.15); --ds-reflexo: rgba(255,255,255,.06);
  --ds-texto: #F4F7FA; --ds-apoio: #a3abb8; --ds-fraco: #7d8594;
  --ds-vermelho: #168FA0; --ds-vermelho-luz: color-mix(in srgb, var(--ds-vermelho) 42%, transparent);
  --ds-ambar: #f5a524; --ds-ambar-luz: rgba(245,165,36,.38); --ds-verde: #46c48a; --ds-erro: #f04438;
  --ds-raio: 10px; --ds-raio-p: 7px;
  --ds-sombra: inset 0 1px 0 var(--ds-reflexo), 0 18px 36px -24px rgba(0,0,0,.95);
  --ds-display: "Bahnschrift SemiCondensed", Bahnschrift, "Segoe UI", sans-serif;
  --ds-grade: rgba(255,255,255,.022);
}

/* ---- fundo: preto com profundidade (um halo vermelho quase invisível no alto e uma grade técnica que some
   para baixo). Só CSS, fixo, sem imagem e sem custo de desenho ao rolar. */
html, body { background: var(--ds-fundo) !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background: transparent !important; }
.stApp {
  background:
    radial-gradient(1100px 460px at 18% -6%, color-mix(in srgb, var(--ds-vermelho) 8%, transparent), transparent 62%),
    radial-gradient(900px 520px at 105% -10%, rgba(120,130,160,.07), transparent 60%),
    var(--ds-fundo) !important;
}
.stApp::before { content: ""; position: fixed; inset: 0; pointer-events: none; z-index: 0;
  background-image: linear-gradient(var(--ds-grade) 1px, transparent 1px),
                    linear-gradient(90deg, var(--ds-grade) 1px, transparent 1px);
  background-size: 44px 44px;
  -webkit-mask-image: linear-gradient(180deg, #000 0, transparent 62%); mask-image: linear-gradient(180deg, #000 0, transparent 62%); }
[data-testid="stHeader"] { background: rgba(11,11,14,.72) !important; backdrop-filter: blur(10px); }

/* ---- cabeçalho de página (o mesmo nos dois painéis: ui.page_header e visual.cabecalho) */
.cr-topo { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 18px; padding: 0 0 8px;
  border-bottom: 1px solid var(--ds-borda); margin-bottom: 6px; position: relative; }
.cr-topo::after { content: ""; position: absolute; left: 0; bottom: -2px; width: 56px; height: 3px;
  background: var(--ds-vermelho); transform: skewX(-20deg); transform-origin: left;
  box-shadow: 0 0 14px var(--ds-vermelho-luz); }
h1.cr-topo-titulo { margin: 0; padding: 0; color: var(--cr-forte); font-family: var(--ds-display) !important;
  font-size: 30px; line-height: 1.1; font-weight: 600; letter-spacing: -0.01em; }
.cr-topo-sub { color: var(--ds-apoio); font-size: 13.5px; line-height: 1.4; max-width: 90ch; }

/* ---- CARD (um só padrão: metric_card do faturamento, st.metric dos fretes e cards de estado do Faturar).
   Camada mais clara em cima (reflexo), borda fina, traço Nexo Ops no canto, sombra longa e baixa. */
.kpi-card, [data-testid="stMetric"] {
  position: relative; overflow: hidden; height: 100%; min-height: 118px;
  padding: 16px 18px 14px; border-radius: var(--ds-raio);
  background: linear-gradient(180deg, var(--ds-camada-2) 0%, var(--ds-camada-1) 100%);
  border: 1px solid var(--ds-borda); border-top-color: var(--ds-borda-forte);
  box-shadow: var(--ds-sombra);
  transition: border-color .18s ease, box-shadow .18s ease;
}
.kpi-card { display: flex; flex-direction: column; justify-content: flex-start; gap: 10px; container-type: inline-size; }
.kpi-card:hover, [data-testid="stMetric"]:hover { border-color: var(--ds-borda-forte); }
.kpi-card::before, [data-testid="stMetric"]::before {   /* o traço do logo, no canto */
  content: ""; position: absolute; left: 18px; top: -1px; width: 34px; height: 3px;
  background: var(--ds-vermelho); transform: skewX(-20deg); }
.kpi-title, [data-testid="stMetricLabel"] p { color: var(--ds-apoio) !important; font-size: 13px !important;
  line-height: 1.3; font-weight: 500; white-space: normal; }
.kpi-title::first-letter { text-transform: uppercase; }
.kpi-card[title] { cursor: help; }
.kpi-ajuda { opacity: .55; font-size: 11px; margin-left: 2px; }
.kpi-row { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; min-width: 0; }
.kpi-value, [data-testid="stMetricValue"] { color: var(--cr-forte); font-family: var(--ds-display) !important;
  font-weight: 600; line-height: 1.05; font-variant-numeric: tabular-nums; }
.kpi-value { font-size: clamp(24px, 19cqi, 34px); white-space: nowrap; max-width: 100%; }
.kpi-value.longo { font-size: clamp(17px, 12.5cqi, 30px); }
[data-testid="stMetricValue"] { font-size: clamp(22px, 1.9vw, 30px) !important; }
[data-testid="stMetricValue"] > div { white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.12; }
.kpi-detail { color: var(--ds-fraco); font-size: 12.5px; line-height: 1.35; overflow-wrap: anywhere; }
/* estados (ui.metric_card(..., estado=)): a luz diz onde olhar */
.kpi-card.destaque { border-color: color-mix(in srgb, var(--ds-vermelho) 32%, transparent);
  box-shadow: var(--ds-sombra), 0 0 0 1px color-mix(in srgb, var(--ds-vermelho) 8%, transparent), 0 0 34px -14px var(--ds-vermelho-luz);
  background: radial-gradient(120% 90% at 0% 0%, color-mix(in srgb, var(--ds-vermelho) 10%, transparent), transparent 55%),
              linear-gradient(180deg, var(--ds-camada-2), var(--ds-camada-1)); }
.kpi-card.atencao { border-color: rgba(245,165,36,.5);
  box-shadow: var(--ds-sombra), 0 0 30px -12px var(--ds-ambar-luz);
  background: radial-gradient(120% 90% at 100% 0%, rgba(245,165,36,.10), transparent 55%),
              linear-gradient(180deg, var(--ds-camada-2), var(--ds-camada-1)); }
.kpi-card.atencao .kpi-value { color: var(--ds-ambar); }
.kpi-card.alerta { border-color: rgba(240,68,56,.55); box-shadow: var(--ds-sombra), 0 0 30px -12px rgba(240,68,56,.45); }
.kpi-card.alerta .kpi-value { color: #ff8e86; }
.kpi-card.ok .kpi-value { color: var(--ds-verde); }
.kpi-card.apagado .kpi-value { color: var(--ds-fraco); }
[data-testid="stHorizontalBlock"]:has(.kpi-card) { gap: 14px; }
/* 14/12 (usuário: "cards com tamanhos diferentes"): cards da mesma linha com a MESMA altura. A coluna já estica até a
   mais alta; faltava o invólucro do Streamlit (stElementContainer/stHtml) esticar junto, senão cada card ficava do
   tamanho do próprio texto. Vale para o metric_card e para o st.metric dos fretes. */
[data-testid="stElementContainer"]:has(> [data-testid="stHtml"] > .kpi-card),
[data-testid="stElementContainer"]:has(> [data-testid="stMetric"]),
[data-testid="stElementContainer"]:has(> div > [data-testid="stMetric"]) { flex: 1 1 auto; }
[data-testid="stHtml"]:has(> .kpi-card) { height: 100%; }
.kpi-card { min-height: 128px; }
/* título: se algum card da linha tem título de 2 linhas, todos reservam 2 linhas (valor na mesma altura) */
[data-testid="stHorizontalBlock"]:has(.kpi-title.duas-linhas) .kpi-title { min-height: 2.6em; }
.kpi-title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.kpi-detail { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }

/* ---- carregando: o esqueleto do Streamlit com um reflexo que passa devagar */
[data-testid="stSkeleton"] { border-radius: var(--ds-raio) !important;
  background: linear-gradient(100deg, var(--ds-camada-1) 30%, var(--ds-camada-3) 50%, var(--ds-camada-1) 70%) !important;
  background-size: 300% 100% !important; animation: dsBrilho 1.6s linear infinite; }
@keyframes dsBrilho { from { background-position: 100% 0; } to { background-position: 0 0; } }

/* ---- painéis: gráficos, tabelas, expansores e alertas com o mesmo raio e a mesma borda */
.stPlotlyChart { border: 1px solid var(--ds-borda); border-radius: var(--ds-raio); padding: 8px 6px 2px;
  background: linear-gradient(180deg, rgba(255,255,255,.018), rgba(255,255,255,0) 40%); box-shadow: var(--ds-sombra);
  animation: dsEntra .5s cubic-bezier(.2,.7,.2,1) both; }
@keyframes dsEntra { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
[data-testid="stDataFrame"], [data-testid="stTable"] { border: 1px solid var(--ds-borda) !important;
  border-radius: var(--ds-raio) !important; overflow: hidden; }
[data-testid="stExpander"] details { border-radius: var(--ds-raio) !important; border-color: var(--ds-borda) !important;
  background: rgba(255,255,255,.012); }
div[data-testid="stAlert"] { border-radius: var(--ds-raio) !important; }
[data-testid="stForm"] { border-radius: var(--ds-raio) !important; border-color: var(--ds-borda) !important;
  background: rgba(255,255,255,.012); }
/* gráficos: a linha principal (vermelho Nexo Ops) e a barra em destaque brilham; o resto ganha só profundidade */
.stPlotlyChart .scatterlayer .js-line { filter: drop-shadow(0 0 2px rgba(255,255,255,.10)); }
.stPlotlyChart .scatterlayer .js-line[style*="22, 143, 160"], .stPlotlyChart .scatterlayer .js-line[style*="32, 197, 216"] {
  filter: drop-shadow(0 0 5px color-mix(in srgb, var(--ds-vermelho) 65%, transparent)); }
.stPlotlyChart .barlayer .point path { filter: drop-shadow(0 6px 8px rgba(0,0,0,.35)); }
.stPlotlyChart .barlayer .point path[style*="22, 143, 160"] { filter: drop-shadow(0 0 10px color-mix(in srgb, var(--ds-vermelho) 50%, transparent)); }
.stPlotlyChart .scatterlayer .point { filter: drop-shadow(0 0 4px rgba(0,0,0,.6)); }
.stPlotlyChart .hoverlayer .hovertext path { filter: drop-shadow(0 10px 20px rgba(0,0,0,.55)); }

/* ---- botões, campos e abas */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button, .stLinkButton > a {
  border-radius: var(--ds-raio-p) !important; transition: box-shadow .18s ease, border-color .18s ease, background .18s ease; }
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"], .stDownloadButton > button[kind="primary"] {
  background: linear-gradient(180deg, color-mix(in srgb, var(--ds-vermelho) 88%, #fff), var(--ds-vermelho)) !important;
  border: 1px solid color-mix(in srgb, var(--ds-vermelho) 60%, #fff) !important; color: var(--cr-sobre, #fff) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.18), 0 8px 20px -12px var(--ds-vermelho-luz); }
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primaryFormSubmit"]:hover {
  box-shadow: inset 0 1px 0 rgba(255,255,255,.22), 0 10px 26px -10px color-mix(in srgb, var(--ds-vermelho) 60%, transparent); }
[data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"], [data-testid="stDateInput"] [data-baseweb="input"] {
  border-radius: var(--ds-raio-p) !important; }
.stTabs [data-baseweb="tab-list"] { gap: 2px; border-bottom: 1px solid var(--ds-borda); }
.stTabs [data-baseweb="tab-highlight"] { background: var(--ds-vermelho) !important; box-shadow: 0 0 10px var(--ds-vermelho-luz); height: 2px; }
.stTabs [aria-selected="true"] p { color: var(--cr-forte) !important; }

/* ---- menu lateral: grupos com ícone, página atual com o traço aceso */
section[data-testid="stSidebar"] { background: linear-gradient(180deg, #0e0e12 0%, #09090c 100%) !important;
  border-right: 1px solid var(--ds-borda) !important; }
section[data-testid="stSidebar"]::after { content: ""; position: absolute; top: 0; right: -1px; width: 1px; height: 180px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--ds-vermelho) 70%, transparent), transparent); pointer-events: none; }
.st-key-cr_menu [data-testid="stExpander"] details { border: 0 !important; background: none !important; }
.st-key-cr_menu [data-testid="stExpander"] summary { padding: 8px 6px; border-top: 1px solid rgba(255,255,255,.05); border-radius: 0; }
.st-key-cr_menu [data-testid="stExpander"] summary p { font-size: 12.5px; font-weight: 600; color: var(--ds-apoio);
  letter-spacing: .01em; }
.st-key-cr_menu [data-testid="stExpander"] summary [data-testid="stIconMaterial"] { color: var(--ds-fraco); font-size: 18px; }
.st-key-cr_menu [data-testid="stExpander"] details[open] > summary p,
.st-key-cr_menu [data-testid="stExpander"] details[open] > summary [data-testid="stIconMaterial"] { color: var(--cr-forte); }
.cr-link, .st-key-cr_menu a[data-testid="stPageLink-NavLink"] { border-radius: var(--ds-raio-p) !important; margin: 1px 0 1px 8px !important;
  padding: 5px 10px 5px 14px !important; }
.cr-link:hover, .st-key-cr_menu a[data-testid="stPageLink-NavLink"]:hover { background: rgba(255,255,255,.045) !important; }
.cr-link.ativo { background: linear-gradient(90deg, color-mix(in srgb, var(--ds-vermelho) 16%, transparent), color-mix(in srgb, var(--ds-vermelho) 0%, transparent) 85%) !important; color: var(--cr-forte) !important; }
.cr-link.ativo::before { box-shadow: 0 0 10px var(--ds-vermelho-luz); }
.cr-quem { padding: 10px 12px; border: 1px solid var(--ds-borda); border-radius: var(--ds-raio);
  background: linear-gradient(180deg, var(--ds-camada-2), var(--ds-camada-1)); margin-bottom: 10px !important; }

/* ---- 17/12 (usuário: menu de volta ao topo, sem lateral permanente): o mesmo menu do portal. Módulos = st.popover
   (key cr_mod_N, o atual termina em _ativo), 2ª linha com as páginas do módulo (cr_subnav), faixa de avisos (cr_avisos).
   A barra do Streamlit fica fina e transparente; o menu gruda no alto ao rolar. */
[data-testid="stHeader"] { height: 2.25rem !important; min-height: 2.25rem !important; background: transparent !important; }
.stMainBlockContainer.block-container { padding-top: 2.5rem !important; }
/* o Streamlit embrulha cada bloco numa div própria: quem gruda no alto é essa div (senão gruda só dentro dela) */
div:has(> .st-key-cr_topo) { position: sticky; top: 0; z-index: 990; }
body:has(.cr-faixa-homologacao) div:has(> .st-key-cr_topo) { top: 30px; }
.st-key-cr_topo { z-index: 990; gap: 2px !important; padding: 4px 10px; margin: 0 0 -6px;
  background: color-mix(in srgb, var(--ds-fundo) 88%, transparent); backdrop-filter: blur(10px);
  border: 1px solid var(--ds-borda); border-radius: var(--ds-raio); }
.cr-marca { display: flex; align-items: center; padding: 0 10px 0 4px; }
.cr-marca img { height: 26px; width: auto; display: block; }
.st-key-cr_topo [data-testid="stPopover"] button, .st-key-cr_ferramentas .stButton button {
  min-height: 36px; padding: 0 9px !important; border: 0 !important; border-bottom: 2px solid transparent !important;
  border-radius: 0 !important; background: none !important; box-shadow: none !important; color: var(--ds-apoio) !important; }
.st-key-cr_topo [data-testid="stPopover"] button p, .st-key-cr_ferramentas .stButton button p { font-size: 13.5px; font-weight: 600; white-space: nowrap; }
.st-key-cr_topo [data-testid="stPopover"] button:hover, .st-key-cr_ferramentas .stButton button:hover { color: var(--cr-forte) !important; }
.st-key-cr_topo [class*="st-key-cr_mod_"][class*="_ativo"] button { color: var(--cr-forte) !important;
  border-bottom-color: var(--ds-vermelho) !important; }
.st-key-cr_topo [data-testid="stPopover"] button [data-testid="stIconMaterial"] { font-size: 18px; }
.st-key-cr_ferramentas { margin-left: auto; }
a.cr-botao-topo { display: inline-flex !important; align-items: center; gap: 7px; white-space: nowrap; margin: 0 !important;
  padding: 6px 11px !important; border: 1px solid var(--ds-borda) !important; font-size: 13px !important; }
a.cr-aparencia::before { content: ""; width: 13px; height: 13px; border-radius: 50%;
  background: linear-gradient(135deg, var(--ds-vermelho), var(--cr-destaque-2, var(--cr-vinho))); }
[data-testid="stPopoverBody"] { min-width: 250px; }
[data-testid="stPopoverBody"] .cr-link, [data-testid="stPopoverBody"] a[data-testid="stPageLink-NavLink"] {
  display: block; margin: 1px 0 !important; padding: 7px 10px !important; border-radius: 8px !important; font-size: 13.5px; }
[data-testid="stPopoverBody"] .cr-link.ativo::before { display: none; }
[data-testid="stPopoverBody"] .cr-link.ativo { background: color-mix(in srgb, var(--ds-vermelho) 16%, transparent) !important; }
[data-testid="stPopoverBody"] [data-testid="stVerticalBlock"] { gap: 0 !important; }
.st-key-cr_subnav { gap: 2px !important; padding: 2px 10px; margin-top: 6px; overflow-x: auto; flex-wrap: nowrap !important;
  border-bottom: 1px solid var(--ds-borda); }
.st-key-cr_subnav .stElementContainer { width: auto !important; flex: none; }
.cr-subnav-modulo { font-size: 12.5px; color: var(--ds-fraco); padding: 0 10px 0 4px; margin-right: 2px;
  border-right: 1px solid var(--ds-borda); white-space: nowrap; }
.st-key-cr_subnav .cr-link, .st-key-cr_subnav a[data-testid="stPageLink-NavLink"] { margin: 0 !important;
  padding: 5px 10px !important; font-size: 13px; white-space: nowrap; border-radius: 7px !important; }
.st-key-cr_subnav a[data-testid="stPageLink-NavLink"] p { font-size: 13px; color: var(--ds-apoio); }
.st-key-cr_subnav .cr-link.ativo { color: var(--cr-vermelho-claro) !important;
  background: color-mix(in srgb, var(--ds-vermelho) 14%, transparent) !important; }
.st-key-cr_subnav .cr-link.ativo::before { display: none; }
/* 17/12 (usuário: "muita informação na tela"): os avisos ficam numa caixa escondida que abre pelo sino (.cr-sino) */
.cr-sino { position: relative; display: inline-grid; place-items: center; width: 36px; height: 34px; padding: 0; cursor: pointer;
  border: 1px solid var(--ds-borda); border-radius: 9px; background: none; color: var(--ds-apoio); }
.cr-sino:hover, .cr-sino[aria-expanded="true"] { color: var(--cr-forte); border-color: var(--ds-borda-forte, var(--ds-borda)); background: var(--ds-camada-2); }
.cr-sino:focus-visible { outline: 2px solid var(--ds-vermelho); outline-offset: 2px; }
.cr-sino-ic { position: relative; width: 14px; height: 13px; margin-top: -3px; border: 1.8px solid currentColor;
  border-bottom-width: 1.8px; border-radius: 7px 7px 2px 2px; }  /* sino em CSS puro: o st.html tira desenho svg e data URI (e texto com sinal de menor/maior aqui apaga o bloco todo) */
.cr-sino-ic::after { content: ""; position: absolute; left: 50%; bottom: -6px; width: 5px; height: 3px; margin-left: -2.5px;
  border: 1.8px solid currentColor; border-top: 0; border-radius: 0 0 3px 3px; }
.cr-pop-titulo { margin: 0 0 4px; padding: 2px 10px 6px; font-weight: 700; font-size: .95rem; color: var(--cr-forte);
  border-bottom: 1px solid var(--ds-borda); }
.cr-sino-n { position: absolute; top: -7px; right: -7px; min-width: 19px; height: 19px; padding: 0 5px; border-radius: 10px;
  display: grid; place-items: center; font-size: 11px; font-weight: 700; background: #F5A524; color: #1a1205; }
.cr-sino-n[hidden] { display: none; }
.cr-rotulo-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.st-key-cr_avisos { display: none !important; }
body.cr-avisos-aberto .st-key-cr_avisos { display: flex !important; flex-direction: column !important; flex-wrap: nowrap !important;
  position: fixed; z-index: 995; top: var(--cr-sino-topo, 100px); right: var(--cr-sino-dir, 24px);
  width: min(420px, calc(100vw - 20px)) !important; max-height: min(72vh, 640px); overflow-y: auto; padding: 12px; gap: 8px !important;
  background: var(--ds-camada-1); border: 1px solid var(--ds-borda); border-radius: var(--ds-raio);
  box-shadow: 0 24px 60px -18px rgba(0,0,0,.55); }
body.cr-avisos-aberto .st-key-cr_avisos::before { content: "Avisos"; font-weight: 600; font-size: 14px; padding: 0 2px; }
body.cr-avisos-aberto .st-key-cr_avisos[data-vazio="1"]::after { content: "Nenhum aviso agora."; color: var(--ds-fraco); font-size: 13.5px; }
.st-key-cr_avisos > div { flex: none !important; width: 100% !important; }
.st-key-cr_avisos > div:not(:has(*:not(script, style, [data-testid="stHtml"]))) { display: none; }
.st-key-cr_avisos [data-testid="stVerticalBlockBorderWrapper"], .st-key-cr_avisos > [data-testid="stVerticalBlock"] {
  padding: 8px 12px !important; border-radius: var(--ds-raio-p) !important; }
.st-key-cr_avisos p, .st-key-cr_avisos a { font-size: 13px !important; }
.st-key-cr_topo > .stElementContainer:first-child { width: auto !important; flex: none; }
@media (min-width: 1100px) {  /* a barra usa também a margem da página (5rem de cada lado no layout largo) */
  .st-key-cr_topo { margin-left: -3.5rem; margin-right: -3.5rem; width: calc(100% + 7rem) !important;
    max-width: none !important; }
}
.st-key-cr_topo [data-testid="stPopover"] { width: auto !important; }
@media (max-width: 1640px) {   /* telas comuns (1366-1600): ferramentas só com o ícone; o nome aparece ao parar o mouse */
  .cr-botao-topo .cr-rotulo, .st-key-cr_consultar_pedido button p { position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .st-key-cr_topo [data-testid="stPopover"] button, .st-key-cr_ferramentas .stButton button { padding: 0 6px !important; }
  .st-key-cr_topo [data-testid="stPopover"] button p { font-size: 13px; }
}
@media (max-width: 1660px) { .st-key-cr_topo [class*="st-key-cr_mod_"]:not([class*="_ativo"]) button p { position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; } }
@media (max-width: 1360px) { .st-key-cr_topo [class*="st-key-cr_mod_"] button p { position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; } }
body:has(section[data-testid="stSidebar"][data-collapsed="false"]) .st-key-cr_topo [class*="st-key-cr_mod_"] button p { position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 760px) {
  .st-key-cr_topo { flex-wrap: wrap !important; position: static; }
  .st-key-cr_ferramentas { margin-left: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .stPlotlyChart, [data-testid="stSkeleton"] { animation: none !important; }
  .kpi-card, [data-testid="stMetric"] { transition: none; }
}

/* ---- títulos */
h1, h2, h3 { font-family: "Segoe UI", Roboto, "Helvetica Neue", sans-serif !important; letter-spacing: -0.01em; }
</style>
"""


# Setinha das listas (st.multiselect / st.selectbox): no Streamlit 1.66 clicar na setinha com a lista
# aberta não fecha (testado num app puro em 23/11; Esc e clique fora fecham). Este script, só nosso e
# sem nada de fora, faz o clique na setinha aberta agir como Esc. Instala uma vez por aba do navegador.
# 17/12 (usuário: "os ícones precisam ter o nome do lado, ou ao passar o mouse mostrar o nome e abrir as opções"):
# com mouse, parar 0,18 s em cima de um módulo do menu abre a caixa dele (com o nome no título); sair do botão e da caixa
# fecha em 0,35 s. Toque e teclado continuam pelo clique. Só simula o clique no botão do próprio Streamlit.
_JS_MENU_PASSAR = """
<script>
(function () {
  if (window.__crMenuPassar) return; window.__crMenuPassar = true;
  const BOTAO = '.st-key-cr_topo [class*="st-key-cr_mod_"] button';
  const CAIXA = '[data-testid="stPopoverBody"]';
  let abrir = null, fechar = null;
  const temMouse = () => matchMedia("(hover: hover) and (pointer: fine)").matches;
  const botao = el => el && el.closest ? el.closest(BOTAO) : null;
  const caixa = el => el && el.closest ? el.closest(CAIXA) : null;
  const aberto = () => document.querySelector(BOTAO + '[aria-expanded="true"]');
  document.addEventListener("mouseover", e => {
    if (!temMouse()) return;
    const b = botao(e.target);
    if (b) {
      clearTimeout(fechar); clearTimeout(abrir);
      abrir = setTimeout(() => { if (b.getAttribute("aria-expanded") !== "true") b.click(); }, 180);
    } else if (caixa(e.target) && aberto()) {
      clearTimeout(fechar);
    }
  });
  document.addEventListener("mouseout", e => {
    if (!temMouse() || !(botao(e.target) || caixa(e.target))) return;
    const para = e.relatedTarget;
    if (para && (botao(para) || caixa(para))) return;
    clearTimeout(abrir); clearTimeout(fechar);
    fechar = setTimeout(() => { const a = aberto(); if (a && !document.querySelector(BOTAO + ":hover, " + CAIXA + ":hover")) a.click(); }, 350);
  });
})();
</script>
"""

_JS_FECHAR_LISTA = """
<script>
(() => {
  if (window.__crFecharLista) return;
  window.__crFecharLista = true;
  document.addEventListener('pointerdown', (ev) => {
    const btn = ev.target.closest && ev.target.closest('button[aria-haspopup="listbox"][aria-expanded="true"]');
    const inp = btn && btn.closest('.react-aria-ComboBox')?.querySelector('input[role="combobox"]');
    if (!inp) return;
    ev.preventDefault(); ev.stopPropagation();
    for (const tipo of ['keydown', 'keyup'])
      inp.dispatchEvent(new KeyboardEvent(tipo, {key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true,
                                                  cancelable: true}));
  }, true);
})();
</script>
"""


# 26/11 (usuário): "Portal atualizado, recarregue a página". A página guarda a versão do sistema que viu ao abrir
# (/versao do portal: impressão digital do código, não dos dados) e pergunta de novo a cada 60 s. Se mudou (uma
# promoção da homologação trocou o código), a tela fica borrada com o aviso e o botão Recarregar. Não recarrega
# sozinho: a pessoa pode estar digitando. Sem o portal (/versao não responde) não faz nada.
_JS_VERSAO = """
<script>
(() => {
  if (window.__crVersao) return;
  const estado = window.__crVersao = {base: null};
  const mostrar = () => {
    if (document.getElementById('cr-atualizado')) return;
    const fundo = document.createElement('div');
    fundo.id = 'cr-atualizado';
    fundo.setAttribute('role', 'alertdialog');
    fundo.setAttribute('aria-label', 'Portal atualizado');
    fundo.style.cssText = 'position:fixed;inset:0;z-index:1000003;display:flex;align-items:center;' +
      'justify-content:center;backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);' +
      'background:rgba(11,22,38,.45);font-family:"Segoe UI",Roboto,sans-serif;';
    const caixa = document.createElement('div');
    caixa.style.cssText = 'max-width:420px;margin:16px;padding:24px 26px;border-radius:4px;' +
      'background:var(--cr-chapa,#12223A);color:var(--cr-texto,#F4F7FA);border:1px solid var(--cr-linha,#24395A);' +
      'border-top:3px solid var(--cr-primaria,#0B7383);box-shadow:0 20px 60px rgba(0,0,0,.35);';
    const titulo = document.createElement('div');
    titulo.textContent = 'Portal atualizado';
    titulo.style.cssText = 'font-size:20px;font-weight:600;margin-bottom:8px;';
    const texto = document.createElement('div');
    texto.textContent = 'O sistema recebeu uma atualização. Recarregue a página para continuar com a versão nova ' +
      '(o que estiver digitado e ainda não foi salvo nesta tela se perde).';
    texto.style.cssText = 'font-size:14px;line-height:1.5;opacity:.85;margin-bottom:18px;';
    const botao = document.createElement('button');
    botao.textContent = 'Recarregar agora';
    botao.style.cssText = 'cursor:pointer;border:0;border-radius:3px;padding:10px 18px;font:600 14px inherit;' +
      'font-family:inherit;color:#fff;background:var(--cr-primaria,#0B7383);';
    botao.onclick = () => location.reload();
    caixa.append(titulo, texto, botao);
    fundo.append(caixa);
    document.body.append(fundo);
    botao.focus();
  };
  const checar = async () => {
    try {
      const r = await fetch('/versao', {cache: 'no-store', credentials: 'same-origin'});
      if (!r.ok) return;
      const v = (await r.json()).versao;
      if (!v) return;
      if (estado.base === null) { estado.base = v; return; }
      if (v !== estado.base) mostrar();
    } catch (e) {}
  };
  checar();
  setInterval(checar, 60000);
})();
</script>
"""


# Homologação (23/11): portal\homologacao.py liga CR_HOMOLOGACAO=1. Faixa âmbar fixa no topo, moldura
# e "[HOMOLOGAÇÃO]" no título da aba, para a cópia de teste nunca ser confundida com a produção.
_FAIXA_HOMOLOGACAO = """
<style>
.cr-faixa-homologacao { position: fixed; top: 0; left: 0; right: 0; height: 30px; z-index: 1000002;
  display: flex; align-items: center; justify-content: center; gap: .4em; pointer-events: none;
  font: 600 14px/1 'Segoe UI', Roboto, sans-serif; color: #111; letter-spacing: .02em;
  background: repeating-linear-gradient(-45deg, #ffb547 0 18px, #ffc96e 18px 36px); }
.cr-faixa-homologacao b { letter-spacing: .08em; }
.cr-moldura-homologacao { position: fixed; inset: 0; border: 4px solid #ffb547; pointer-events: none;
  z-index: 1000001; }
header[data-testid="stHeader"] { top: 30px; }
section[data-testid="stSidebar"] { top: 30px; height: calc(100vh - 30px); }
[data-testid="stMain"] { padding-top: 30px; }
</style>
<div class="cr-faixa-homologacao" role="note"><b>HOMOLOGAÇÃO</b> – dados de teste. Nada aqui vale para a produção.</div>
<div class="cr-moldura-homologacao"></div>
"""
_JS_TITULO_HOMOLOGACAO = """
<script>
(() => {
  const marcar = () => { if (!document.title.startsWith('[HOMOLOGAÇÃO]')) document.title = '[HOMOLOGAÇÃO] ' + document.title; };
  marcar();
  if (!window.__crTituloHomologacao) {
    window.__crTituloHomologacao = true;
    new MutationObserver(marcar).observe(document.querySelector('title') || document.head,
                                         {childList: true, subtree: true, characterData: true});
  }
})();
</script>
"""


# Tema claro (25/11): as mesmas variáveis com os tons claros. "html:root" ganha do ":root" do ui.py, que é
# desenhado depois (o CSS dos cards do faturamento).
_CSS_CLARO = """
<style>
html:root { color-scheme: light;
  --cr-fundo: #F4F7FA; --cr-chapa: #ffffff; --cr-linha: #D3DCE7; --cr-texto: #142B4A; --cr-fraco: #4F6378;
  --cr-vermelho-claro: #0B7383; --cr-lateral: #EAF0F6; --cr-link: #2b3240; --cr-forte: #11151c;
  --cr-erro: #d92d20; --cr-erro-texto: #b42318; --cr-erro-fundo: #feeceb;
  --af-bg: #F4F7FA; --af-surface: #ffffff; --af-surface-2: #f0f2f5; --af-border: #D3DCE7; --af-border-hover: #b9c0cb;
  --af-text: #142B4A; --af-muted: #4F6378; --af-accent-claro: #0B7383; --af-forte: #11151c; --af-apoio: #3b4352;
  --af-cabecalho: rgba(246,247,249,0.85);
  --ds-fundo: #f3f4f7; --ds-camada-1: #ffffff; --ds-camada-2: #ffffff; --ds-camada-3: #eceef2;
  --ds-borda: rgba(16,24,40,.09); --ds-borda-forte: rgba(16,24,40,.16); --ds-reflexo: rgba(255,255,255,.9);
  --ds-texto: #142B4A; --ds-apoio: #475162; --ds-fraco: #667085; --ds-grade: rgba(16,24,40,.035);
  --ds-sombra: 0 1px 2px rgba(16,24,40,.05), 0 14px 30px -22px rgba(16,24,40,.35);
  --ds-ambar: #b54708; --ds-verde: #067647; }
html:root .stApp { background: radial-gradient(1100px 460px at 18% -6%, color-mix(in srgb, var(--ds-vermelho) 5%, transparent), transparent 62%), var(--ds-fundo) !important; }
html:root [data-testid="stHeader"] { background: rgba(243,244,247,.8) !important; }
html:root section[data-testid="stSidebar"] { background: linear-gradient(180deg, #f7f8fa, #EAF0F6) !important; }
html:root .cr-link:hover, html:root .st-key-cr_menu a[data-testid="stPageLink-NavLink"]:hover { background: rgba(16,24,40,.05) !important; }
html:root .stPlotlyChart .barlayer .point path { filter: drop-shadow(0 4px 6px rgba(16,24,40,.12)); }
html:root .stPlotlyChart .scatterlayer .js-line { filter: none; }
</style>
"""

# Copia a escolha (cookie) para a chave do Streamlit desta página e recarrega UMA vez se a tela estiver no outro
# tema. A trava em sessionStorage evita recarregar sem parar se o navegador recusar guardar.
_JS_SINCRONIZAR_TEMA = """
<script>
(() => {
  const quero = JSON.stringify(%(quero)s), chave = `stActiveTheme-${location.pathname}-v2`;
  try {
    if (localStorage.getItem(chave) !== quero) localStorage.setItem(chave, quero);
    const trava = 'crTemaRecarregou' + location.pathname;
    if (%(recarregar)s) {
      if (!sessionStorage.getItem(trava)) { sessionStorage.setItem(trava, '1'); location.reload(); }
    } else { sessionStorage.removeItem(trava); }
  } catch (e) {}
})();
</script>
"""

# Troca feita pela pessoa: grava o cookie (1 ano, todo o site) e a chave desta página, e recarrega.
_JS_TROCAR_TEMA = """
<script>
(() => {
  const seguro = location.protocol === 'https:' ? '; Secure' : '';
  document.cookie = '%(cookie)s=%(tema)s; path=/; max-age=31536000; SameSite=Lax' + seguro;
  try { localStorage.setItem(`stActiveTheme-${location.pathname}-v2`, JSON.stringify(%(quero)s)); } catch (e) {}
  location.reload();
})();
</script>
"""


def _quero(tema):
    return "Light" if tema == "claro" else "Dark"


def seletor_tema(onde=None):
    """Escolha do tema no fim do menu lateral (25/11). Vale para este navegador, nos dois painéis."""
    onde = onde or st.sidebar
    atual = tema_escolhido()
    escolha = onde.segmented_control("Tema", ["Escuro", "Claro"], default=atual.capitalize(), key="cr_tema_escolha",
                                     help="Tema claro ou escuro. Fica guardado neste navegador.")
    novo = (escolha or atual.capitalize()).lower()
    if novo != atual:
        st.html(_JS_TROCAR_TEMA % {"cookie": COOKIE_TEMA, "tema": novo, "quero": '"%s"' % _quero(novo)},
                unsafe_allow_javascript=True)


def cabecalho(titulo, subtitulo=None):
    """14/12 (design system): o mesmo cabeçalho de uma linha em todas as páginas dos dois painéis (título e
    descrição lado a lado, traço Nexo Ops embaixo). No faturamento quem chama é ui.page_header."""
    import html as _html
    st.html(f'<div class="cr-topo"><h1 class="cr-topo-titulo">{_html.escape(str(titulo))}</h1>'
            + (f'<span class="cr-topo-sub">{_html.escape(str(subtitulo))}</span>' if subtitulo else "") + "</div>")


def homologacao():
    return os.environ.get("CR_HOMOLOGACAO") == "1"


def aplicar():
    """CSS e logo da Nexo Ops; chamar no começo de toda página (portal.exigir_acesso já chama)."""
    st.html(_CSS)
    escolhido = tema_escolhido()
    if tema_ativo() == "claro":
        st.html(_CSS_CLARO)
    try:
        tipo = st.context.theme.type          # None na 1ª execução: aí não recarrega
    except Exception:
        tipo = None
    recarregar = tipo in ("light", "dark") and {"light": "claro", "dark": "escuro"}[tipo] != escolhido
    st.html(_JS_SINCRONIZAR_TEMA % {"quero": '"%s"' % _quero(escolhido), "recarregar": "true" if recarregar else "false"},
            unsafe_allow_javascript=True)
    if homologacao():
        st.html(_FAIXA_HOMOLOGACAO)
        st.html(_JS_TITULO_HOMOLOGACAO, unsafe_allow_javascript=True)
    st.html(_JS_FECHAR_LISTA, unsafe_allow_javascript=True)
    st.html(_JS_MENU_PASSAR, unsafe_allow_javascript=True)   # 17/12: módulo abre ao passar o mouse
    st.html(_JS_VERSAO, unsafe_allow_javascript=True)        # 26/11: aviso "Portal atualizado"
    # 17/12: o logo fica no menu do topo (utils/portal.menu_superior); st.logo saiu (ficava sozinho na barra do Streamlit)


# ------------------------------------------------------------------------------------------------- 17/12: tema global
# A cor que a pessoa escolheu no portal (Aparência) vale também aqui. O portal manda as cores PRONTAS dos dois modos em
# /interno/sessao ("cores", da mesma conta do /tema.css, servidor/temas.py); o painel só aplica, não calcula cor.
# Tela: as variáveis --cr-*/--ds-* deste arquivo. Gráficos: o vermelho Nexo Ops que o código põe vira a cor da pessoa na hora
# de desenhar (_com_tema). Cores de situação (verde, âmbar, erro) e relatórios PDF/Excel (marca da empresa) não mudam.
# Limite: a cor-base do Streamlit (primaryColor do config.toml) é do servidor inteiro; o que ainda vier dela é coberto
# por CSS nos componentes mais usados (_CSS_CORES).
_VERMELHOS = {"#168FA0": "--destaque", "#20C5D8": "--destaque-texto", "#0B7383": "--vinho", "#0B7383": "--vinho",
              "#0F3D5C": "--vinho", "#c90512": "--destaque", "#f01422": "--destaque"}


def cores_da_pessoa():
    """Tokens do tema da pessoa para o modo da tela, ou None (sem login, portal antigo)."""
    dados = st.session_state.get("_portal") or {}
    cores = (dados.get("cores") or {}).get(tema_ativo())
    return cores if isinstance(cores, dict) and cores.get("--destaque") else None


def _hex_rgb(cor):
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(cor or "").strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else None


def _trocar(valor, cores):
    """Uma cor (ou lista/escala) do código -> a cor da pessoa, se for um dos vermelhos Nexo Ops; o resto fica igual."""
    if isinstance(valor, str):
        v = valor.strip().lower()
        if v in _VERMELHOS:
            return cores.get(_VERMELHOS[v], valor)
        m = re.fullmatch(r"rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)", v)
        if m:
            chave = "#%02x%02x%02x" % tuple(int(x) for x in m.groups()[:3])
            if chave in _VERMELHOS:
                rgb = _hex_rgb(cores.get(_VERMELHOS[chave]))
                if rgb:
                    return f"rgba({rgb[0]},{rgb[1]},{rgb[2]},{m.group(4) or 1})"
        return valor
    if isinstance(valor, (list, tuple)):
        return type(valor)(_trocar(x, cores) for x in valor)
    return valor


_CAMINHOS = (("marker", "color"), ("marker", "line", "color"), ("line", "color"), ("fillcolor",),
             ("increasing", "marker", "color"), ("decreasing", "marker", "color"), ("totals", "marker", "color"),
             ("marker", "colorscale"), ("colorscale",), ("fillgradient", "colorscale"))


def _recolorir(fig, cores):
    """Troca, em cada série, os vermelhos Nexo Ops (cor, contorno, linha, preenchimento, escala) pela cor da pessoa."""
    for t in fig.data:
        for caminho in _CAMINHOS:
            obj = t
            try:
                for parte in caminho[:-1]:
                    obj = getattr(obj, parte)
                atual = getattr(obj, caminho[-1])
            except Exception:
                continue
            if atual is None:
                continue
            if not isinstance(atual, str):
                try:
                    atual = [list(x) if isinstance(x, (list, tuple)) else x for x in atual]
                except TypeError:
                    continue
            novo = _trocar(atual, cores)
            if novo != atual:
                try:
                    setattr(obj, caminho[-1], novo)
                except Exception:
                    pass
    return fig


def aplicar_cores(dados=None):
    """CSS com as cores da pessoa (chamado por portal.exigir_acesso depois de saber quem é)."""
    c = cores_da_pessoa()
    if not c:
        return
    d, txt, vinho = c["--destaque"], c.get("--destaque-texto", c["--destaque"]), c.get("--vinho", c["--destaque"])
    rgb = _hex_rgb(d) or (22, 143, 160)
    var = {"--cr-vermelho": d, "--ds-vermelho": d, "--cr-vinho": vinho, "--cr-vermelho-claro": txt,
           "--cr-destaque-2": c.get("--destaque-2", vinho), "--cr-sobre": c.get("--sobre-destaque", "#fff"),
           "--af-accent-claro": txt, "--af-accent": d}
    if tema_ativo() == "escuro" and c.get("--asfalto"):      # fundo e camadas com o matiz da cor, como no portal
        var.update({"--ds-fundo": c["--asfalto"], "--cr-fundo": c["--asfalto"], "--af-bg": c["--asfalto"],
                    "--ds-camada-1": c.get("--fundo-2", c["--asfalto"]), "--ds-camada-2": c.get("--chapa", c["--asfalto"]),
                    "--ds-camada-3": c.get("--chapa-2", c["--asfalto"]), "--cr-chapa": c.get("--chapa", c["--asfalto"]),
                    "--cr-lateral": c.get("--lateral", c["--asfalto"])})
    corpo = "; ".join(f"{k}: {v}" for k, v in var.items())
    r, g, b = rgb
    st.html(f"""<style>
html:root, html:root .stApp {{ {corpo}; }}
.stApp {{ background-color: var(--ds-fundo) !important; }}
section[data-testid="stSidebar"] {{ background: var(--cr-lateral) !important; }}
.stPlotlyChart .scatterlayer .js-line[style*="{r}, {g}, {b}"] {{ filter: drop-shadow(0 0 5px rgba({r},{g},{b},.65)); }}
.stPlotlyChart .barlayer .point path[style*="{r}, {g}, {b}"] {{ filter: drop-shadow(0 0 10px rgba({r},{g},{b},.5)); }}
{_CSS_CORES}
</style>""")


# Componentes do Streamlit que pintam com a primaryColor do servidor (vermelho): passam a usar a cor da pessoa.
_CSS_CORES = """
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: var(--ds-vermelho) !important; border-color: var(--ds-vermelho) !important; color: var(--cr-sobre) !important; }
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primaryFormSubmit"] p { color: var(--cr-sobre) !important; }
[data-baseweb="tab-highlight"] { background: var(--ds-vermelho) !important; }
[data-testid="stTab"][aria-selected="true"], [data-testid="stTab"][aria-selected="true"] [data-testid="stMarkdownContainer"] {
  color: var(--cr-vermelho-claro) !important; }
[data-testid="stTab"] .react-aria-SelectionIndicator { background-color: var(--ds-vermelho) !important;
  color: var(--ds-vermelho) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"],
[data-testid="stButtonGroup"] button[aria-checked="true"] > div, [data-testid="stButtonGroup"] button[aria-checked="true"] > div > span,
[data-testid="stButtonGroup"] button[aria-checked="true"] [data-testid="stMarkdownContainer"] { color: var(--cr-vermelho-claro) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"]:not(:has(strong)) {   /* os cards do Faturar (com número) têm estilo próprio */
  background-color: color-mix(in srgb, var(--ds-vermelho) 14%, transparent) !important; border-color: var(--ds-vermelho) !important; }
[data-testid="stCheckbox"] label[data-baseweb="checkbox"] > span:first-of-type[style], label[data-baseweb="checkbox"] input:checked + div,
label[data-baseweb="checkbox"] > div:first-child { border-color: var(--ds-vermelho); }
[data-baseweb="slider"] [role="slider"] { background-color: var(--ds-vermelho) !important; box-shadow: none !important; }
[data-baseweb="tag"] { background-color: color-mix(in srgb, var(--ds-vermelho) 85%, #000) !important; }
[data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within, [data-baseweb="textarea"]:focus-within {
  border-color: var(--ds-vermelho) !important; }
[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] { color: var(--cr-vermelho-claro) !important;
  border-color: var(--ds-vermelho) !important; }
[data-testid="stRadio"] [role="radiogroup"] label > div:first-child[class] { border-color: var(--ds-vermelho); }
"""
