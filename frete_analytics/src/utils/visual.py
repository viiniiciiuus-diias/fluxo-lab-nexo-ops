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

COOKIE_TEMA = "cr_tema"      # "claro" ou "escuro" (portfólio: padrão claro)
PRIMARIA = "#0B7383"         # azul-marinho e ciano Nexo Ops (planos, barras, linha principal)
PRIMARIA_ESCURA = "#142B4A"            # azul-marinho Nexo Ops
PRIMARIA_CLARA = "#20C5D8"   # texto azul-marinho e ciano com contraste no fundo escuro
FUNDO = "#0B1626"
CHAPA = "#12223A"
LINHA = "#24395A"
TEXTO = "#F4F7FA"
FRACO = "#9FB0C6"
NEUTRO = "#8A9BB2"           # barras de "sai do total" (cascata), referência

PALETA = ["#168FA0", "#9085e9", "#c98500", "#d55181", "#3987e5", "#d95926", "#a3b33a", "#8d6e63"]
# Sequencial (magnitude): um tom só, do quase-fundo ao azul-marinho e ciano claro.
SEQUENCIAL = [[0.0, "#0F2236"], [0.35, "#0F3D5C"], [0.7, "#0B7383"], [1.0, "#8FE3EE"]]
SEQUENCIAL_CLARO = [[0.0, "#DDF4F8"], [0.35, "#8ED8E3"], [0.7, "#0B7383"], [1.0, "#0F3D5C"]]
FONTE = "'Segoe UI', Roboto, 'Helvetica Neue', system-ui, sans-serif"
LOGO = Path(__file__).with_name("logo-nexo-ops.svg")

_eixo = dict(gridcolor="rgba(255,255,255,0.05)", linecolor=LINHA, tickcolor=LINHA, zeroline=False,
             color=FRACO, title_font=dict(size=12), tickfont=dict(size=11))
pio.templates["nexo"] = go.layout.Template(layout=dict(
    colorway=PALETA,
    font=dict(family=FONTE, color="#dce1e8", size=12),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    separators=",.",
    title=dict(font=dict(family=FONTE, size=16, color=TEXTO), x=0, xanchor="left"),
    hoverlabel=dict(bgcolor=CHAPA, bordercolor=LINHA, font=dict(family=FONTE, color=TEXTO, size=12)),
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


def _com_tema(fig):
    try:
        if fig is not None and hasattr(fig, "update_layout"):
            nome = template()
            if getattr(fig, "_cr_tema", None) != nome:      # aplicar_tema já pôs este tema: pula
                fig.update_layout(template=nome)
                marcar_tema(fig, nome)
            _datas_brasileiras(fig)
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
:root { --cr-primaria: #0B7383; --cr-primaria-escura: #142B4A; --cr-primaria-clara: #20C5D8; --cr-fundo: #0B1626;
  --cr-chapa: #12223A; --cr-linha: #24395A; --cr-texto: #F4F7FA; --cr-fraco: #9FB0C6; color-scheme: dark;
  --cr-lateral: #0D1B2F; --cr-link: #c9ced6; --cr-forte: #fff; }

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
.cr-sair { margin-top: 8px; }
.st-key-cr_menu [data-testid="stExpander"] details { border: 0; background: none; }
.st-key-cr_menu [data-testid="stExpander"] summary { padding: 7px 4px; font-size: 13px; color: var(--cr-fraco);
  border-top: 1px solid var(--cr-linha); border-radius: 0; }
.st-key-cr_menu [data-testid="stExpander"] summary:hover { color: var(--cr-texto); }
.st-key-cr_menu [data-testid="stExpander"] summary p { font-size: 13px; font-weight: 600; }
.st-key-cr_menu [data-testid="stExpanderDetails"] { padding: 0 0 6px; }

/* ---- indicadores do st.metric (Frete Analytics e outras páginas) */
[data-testid="stMetric"] { position: relative; background: var(--cr-chapa); border: 1px solid var(--cr-linha);
  border-radius: 3px; padding: 14px 16px 12px; height: 100%; }
[data-testid="stMetric"]::before { content: ""; position: absolute; left: 14px; top: -1px; width: 34px; height: 3px;
  background: var(--cr-primaria); border-radius: 2px; }
[data-testid="stMetricLabel"] p { color: var(--cr-fraco); font-size: 13px; white-space: normal; }
[data-testid="stMetricValue"] { font-family: "Segoe UI", Roboto, "Helvetica Neue", sans-serif; font-weight: 600;
  font-size: clamp(22px, 1.9vw, 30px); font-variant-numeric: tabular-nums; }
[data-testid="stMetricValue"] > div { white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.15; }

/* ---- títulos */
h1, h2, h3 { font-family: "Segoe UI", Roboto, "Helvetica Neue", sans-serif !important; letter-spacing: -0.01em; }
</style>
"""


# Setinha das listas (st.multiselect / st.selectbox): no Streamlit 1.66 clicar na setinha com a lista
# aberta não fecha (testado num app puro em 23/11; Esc e clique fora fecham). Este script, só nosso e
# sem nada de fora, faz o clique na setinha aberta agir como Esc. Instala uma vez por aba do navegador.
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
  --cr-primaria-clara: #142B4A; --cr-lateral: #EAF0F6; --cr-link: #1E3554; --cr-forte: #0F2036;
  --af-bg: #F4F7FA; --af-surface: #ffffff; --af-surface-2: #f0f2f5; --af-border: #D3DCE7; --af-border-hover: #B3C0D1;
  --af-text: #142B4A; --af-muted: #4F6378; --af-accent-claro: #142B4A; --af-forte: #0F2036; --af-apoio: #3b4352;
  --af-cabecalho: rgba(244,247,250,0.85); }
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
    st.html(_JS_VERSAO, unsafe_allow_javascript=True)        # 26/11: aviso "Portal atualizado"
    if LOGO.exists():
        st.logo(str(LOGO), size="large")
