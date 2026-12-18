"""08/12 (tema Traço Nexo Ops, etapa 2): gráficos com séries em cinza e só um destaque em vermelho."""
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio

from dashboard.utils import visual


def test_paleta_nao_comeca_mais_pelo_vermelho():
    assert visual.PALETA[0] == visual.CINZA_GRAFICO
    assert visual.VERMELHO not in visual.PALETA
    assert pio.templates["nexo_escuro"].layout.colorway[0] == visual.CINZA_GRAFICO


def test_destacar_maior_ranking_horizontal():
    fig = px.bar(x=[10, 30, 20], y=["A", "B", "C"], orientation="h")
    visual.destacar_maior(fig)
    assert list(fig.data[0].marker.color) == [visual.CINZA_GRAFICO, visual.VERMELHO, visual.CINZA_GRAFICO]


def test_destacar_maior_vertical_com_vazio():
    fig = go.Figure(go.Bar(x=["jan", "fev"], y=[None, 5]))
    visual.destacar_maior(fig)
    assert list(fig.data[0].marker.color) == [visual.CINZA_GRAFICO, visual.VERMELHO]


def test_destacar_maior_nao_mexe_em_mais_de_uma_serie():
    fig = go.Figure([go.Bar(y=[1, 2]), go.Bar(y=[3, 4])])
    visual.destacar_maior(fig)
    assert fig.data[0].marker.color is None and fig.data[1].marker.color is None


def test_destaque_automatico_so_na_serie_cinza_padrao():
    padrao = px.bar(x=["SP", "BA"], y=[5, 9])               # cor da paleta (cinza): ganha o destaque
    visual._com_tema(padrao)
    assert list(padrao.data[0].marker.color) == [visual.CINZA_GRAFICO, visual.VERMELHO]
    escolhida = go.Figure(go.Bar(x=["a", "b"], y=[1, 2], marker_color="#3987e5"))   # cor do código: fica
    visual._com_tema(escolhida)
    assert escolhida.data[0].marker.color == "#3987e5"


def test_destacar_maior_figura_sem_barras():
    fig = go.Figure(go.Scatter(y=[1, 2]))
    assert visual.destacar_maior(fig) is fig
