"""Mapas (12/11): Brasil por estado, sem baixar nada da internet (26/11: divisas dos estados com o contorno do IBGE
salvo em config/br_estados.geojson, quando existir).

O centro aproximado de cada estado fica aqui no código (latitude, longitude),
e o Plotly desenha o contorno do Brasil com os mapas que já vêm nele. Nenhum
dado sai do computador e nenhum mapa é buscado em serviço externo.
"""
from pathlib import Path

import pandas as pd
import plotly.express as px

from .visual import SEQUENCIAL  # escala do azul-marinho e ciano Nexo Ops (23/11; antes "Blues")

CENTRO_UF = {
    "AC": (-9.0, -70.5), "AL": (-9.6, -36.6), "AP": (1.4, -51.8), "AM": (-4.1, -64.7), "BA": (-12.5, -41.7),
    "CE": (-5.2, -39.5), "DF": (-15.8, -47.9), "ES": (-19.6, -40.6), "GO": (-15.9, -49.9), "MA": (-5.0, -45.3),
    "MT": (-12.9, -55.9), "MS": (-20.5, -54.8), "MG": (-18.5, -44.6), "PA": (-3.8, -52.5), "PB": (-7.1, -36.8),
    "PR": (-24.6, -51.6), "PE": (-8.4, -37.9), "PI": (-7.4, -42.7), "RJ": (-22.3, -42.6), "RN": (-5.8, -36.6),
    "RS": (-29.7, -53.3), "RO": (-10.8, -63.0), "RR": (2.1, -61.4), "SC": (-27.3, -50.4), "SP": (-22.2, -48.8),
    "SE": (-10.6, -37.4), "TO": (-10.2, -48.3),
}


def tabela_por_uf(df, uf="uf_dest", valor="valor_total"):
    """Junta as coordenadas; UF desconhecida (EX, N/I) fica de fora do mapa."""
    d = df[df[uf].isin(CENTRO_UF)].copy()
    d["lat"] = d[uf].map(lambda u: CENTRO_UF[u][0])
    d["lon"] = d[uf].map(lambda u: CENTRO_UF[u][1])
    return d


# 26/11 (usuário, item 7: "muito simples, não tem nem linhas dividindo os estados"). O Plotly não traz a divisa dos
# estados do Brasil (só dos EUA). Com o contorno oficial do IBGE salvo em config/br_estados.geojson (malha por UF da API
# pública de malhas do IBGE, baixada uma vez com autorização do usuário), o mapa pinta cada estado pelo valor, com as
# divisas e a sigla em cima. Sem o arquivo, continua o mapa de bolhas (nada é buscado na internet pelo painel).
ARQUIVO_ESTADOS = Path(__file__).resolve().parents[2] / "config" / "br_estados.geojson"
CODIGO_IBGE = {
    "RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23, "RN": 24,
    "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35, "PR": 41, "SC": 42,
    "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53,
}
_GEO = {}


def _area(anel):
    """Área com sinal do anel (lon, lat): positiva = sentido anti-horário."""
    return sum(x1 * y2 - x2 * y1 for (x1, y1, *_), (x2, y2, *_) in zip(anel, anel[1:] + anel[:1])) / 2


def _sentido_do_plotly(gj):
    """O GeoJSON do IBGE segue o padrão (contorno externo anti-horário); o desenho do Plotly (d3) espera o externo no
    sentido HORÁRIO e, sem isso, pinta o mundo inteiro menos o estado (visto em 26/11). Vira cada anel quando preciso:
    externo horário, buracos anti-horários."""
    for f in gj.get("features", []):
        geo = f.get("geometry") or {}
        poligonos = geo.get("coordinates", []) if geo.get("type") == "MultiPolygon" else [geo.get("coordinates", [])]
        for poligono in poligonos:
            for i, anel in enumerate(poligono):
                externo = i == 0
                if (externo and _area(anel) > 0) or (not externo and _area(anel) < 0):
                    anel.reverse()
    return gj


def contorno_estados(arquivo=None):
    """GeoJSON dos estados (IBGE) ou None se o arquivo não existir/estiver estragado. Lido uma vez por processo."""
    import json
    arquivo = Path(arquivo or ARQUIVO_ESTADOS)
    chave = (str(arquivo), arquivo.stat().st_mtime if arquivo.exists() else None)
    if chave not in _GEO:
        try:
            gj = json.loads(arquivo.read_text(encoding="utf-8"))
            codigos = {str((f.get("properties") or {}).get("codarea")) for f in gj.get("features", [])}
            _GEO[chave] = _sentido_do_plotly(gj) if {str(c) for c in CODIGO_IBGE.values()} <= codigos else None
        except (OSError, ValueError):
            _GEO[chave] = None
    return _GEO[chave]


def _mapa_estados(d, gj, uf, valor, rotulo_valor, altura):
    import numpy as np
    import plotly.graph_objects as go
    from .visual import SEQUENCIAL_CLARO, tema_ativo

    claro = tema_ativo() == "claro"
    todos = pd.DataFrame({uf: list(CODIGO_IBGE)})
    todos = todos.merge(d[[uf, valor, "_texto"]], on=uf, how="left")
    todos["_cod"] = todos[uf].map(lambda u: str(CODIGO_IBGE[u]))
    com = todos[todos[valor].notna()].copy()
    # cor pela ordem de grandeza (log): com SP perto de 70% do total, numa escala comum todos os outros estados
    # ficariam com a mesma cor. O valor no mouse continua o real.
    com["_z"] = np.log10(pd.to_numeric(com[valor], errors="coerce").clip(lower=1))
    sem = todos[todos[valor].isna()]
    linha = "rgba(255,255,255,0.9)" if not claro else "rgba(255,255,255,1)"
    fig = go.Figure()
    # estados sem venda: cinza, só com a divisa
    fig.add_trace(go.Choropleth(
        geojson=gj, featureidkey="properties.codarea", locations=sem["_cod"], z=[0] * len(sem),
        colorscale=[[0, "#d9dce1" if claro else "#1E3554"], [1, "#d9dce1" if claro else "#1E3554"]],
        showscale=False, marker_line_color=linha, marker_line_width=0.8, text=sem[uf],
        hovertemplate="<b>%{text}</b><br>sem vendas no período<extra></extra>"))
    fig.add_trace(go.Choropleth(
        geojson=gj, featureidkey="properties.codarea", locations=com["_cod"], z=com["_z"],
        colorscale=SEQUENCIAL_CLARO if claro else SEQUENCIAL, showscale=False, marker_line_color=linha, marker_line_width=0.8,
        text=com[uf], customdata=com["_texto"],
        hovertemplate="<b>%{text}</b><br>" + rotulo_valor + ": %{customdata}<extra></extra>"))
    # sigla no centro de cada estado; branca nos estados mais escuros
    # sigla: no tema claro, branca nos estados escuros (valores altos); no escuro, clara sempre e escura no rosa
    zmin, zmax = (float(com["_z"].min()), float(com["_z"].max())) if not com.empty else (0.0, 1.0)
    faixa = (zmax - zmin) or 1.0
    zs = dict(zip(com[uf], com["_z"]))
    cores = []
    for u in todos[uf]:
        pos = (zs[u] - zmin) / faixa if u in zs else None
        if claro:
            cores.append("white" if pos is not None and pos > 0.55 else "#1f2430")
        else:
            cores.append("#1f2430" if pos is not None and pos > 0.85 else "#e6e8ec")
    fig.add_trace(go.Scattergeo(
        lat=[CENTRO_UF[u][0] for u in todos[uf]], lon=[CENTRO_UF[u][1] for u in todos[uf]], text=todos[uf],
        mode="text", textfont=dict(size=10, color=cores), hoverinfo="skip", showlegend=False))
    fig.update_geos(fitbounds="geojson", visible=False, bgcolor="rgba(0,0,0,0)", projection_type="mercator")
    fig.update_layout(height=altura, margin=dict(l=0, r=0, t=10, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      showlegend=False)
    return fig


def mapa_brasil(df, uf="uf_dest", valor="valor_total", rotulo_valor="Faturamento", texto_valor=None, altura=560):
    """Estados pintados pelo valor, com as divisas (26/11, com o contorno do IBGE); sem o contorno, bolhas por estado
    (tamanho e cor pelo valor)."""
    d = tabela_por_uf(df, uf, valor)
    if d.empty:
        return None
    gj = contorno_estados()
    if gj is not None:
        d["_texto"] = d[valor].map(texto_valor) if texto_valor else d[valor].astype(str)
        return _mapa_estados(d, gj, uf, valor, rotulo_valor, altura)
    d["_texto"] = d[valor].map(texto_valor) if texto_valor else d[valor].astype(str)
    fig = px.scatter_geo(
        d, lat="lat", lon="lon", size=valor, color=valor, text=uf, size_max=48,
        hover_name=uf, hover_data={"_texto": True, "lat": False, "lon": False, valor: False, uf: False},
        labels={"_texto": rotulo_valor}, color_continuous_scale=SEQUENCIAL,
    )
    fig.update_traces(textposition="middle center", textfont=dict(size=11, color="white"),
                      marker=dict(line=dict(width=1, color="rgba(255,255,255,0.6)")))
    fig.update_geos(scope="south america", fitbounds="locations", showcountries=True,
                    countrycolor="rgba(150,160,180,0.6)", showland=True, landcolor="rgba(18,34,58,1)",
                    showocean=False, showlakes=False, bgcolor="rgba(0,0,0,0)", showframe=False,
                    lataxis_range=[-34, 6], lonaxis_range=[-75, -33])
    fig.update_layout(height=altura, margin=dict(l=0, r=0, t=10, b=0), coloraxis_showscale=False,
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig


def contagem_por_uf(notas):
    """Notas por UF (para mapas sem valor)."""
    if notas.empty:
        return pd.DataFrame(columns=["uf_dest", "notas"])
    return notas.groupby("uf_dest")["numero"].nunique().rename("notas").reset_index()


# ---------------------------------------------------------------- cidades (12/11)
# Coordenadas dos municípios: config/municipios.csv (lista pública com dados do
# IBGE, projeto kelvins/municipios-brasileiros, licença MIT; baixada uma vez em
# 12/11 com autorização do usuário). Só dados: nome, latitude, longitude.
from pathlib import Path  # noqa: E402
import unicodedata  # noqa: E402

ARQUIVO_MUNICIPIOS = Path(__file__).resolve().parents[2] / "config" / "municipios.csv"
CODIGO_UF = {"SP": 35}


# nomes antigos/grafias que aparecem nos XMLs -> nome oficial do IBGE
APELIDOS = {"EMBU": "EMBU DAS ARTES", "MOJI DAS CRUZES": "MOGI DAS CRUZES", "MOJI MIRIM": "MOGI MIRIM",
            "MOJI GUACU": "MOGI GUACU", "SANTA BARBARA D OESTE": "SANTA BARBARA D OESTE"}


def _chave(nome):
    sem = "".join(c for c in unicodedata.normalize("NFKD", str(nome or "")) if not unicodedata.combining(c))
    chave = " ".join(sem.upper().replace("'", " ").replace("-", " ").split())
    return APELIDOS.get(chave, chave)


_MUNICIPIOS = {}


def coordenadas(uf="SP"):
    """{NOME NORMALIZADO: (lat, lon)} dos municípios da UF."""
    if uf not in _MUNICIPIOS:
        try:
            m = pd.read_csv(ARQUIVO_MUNICIPIOS)
        except OSError:
            return {}
        m = m[m["codigo_uf"] == CODIGO_UF.get(uf, -1)]
        _MUNICIPIOS[uf] = {_chave(n): (la, lo) for n, la, lo in zip(m["nome"], m["latitude"], m["longitude"])}
    return _MUNICIPIOS[uf]


def com_coordenadas(cidades, uf="SP", coluna="cidade"):
    """Acrescenta lat/lon; cidade que não achou fica de fora (devolve também a lista)."""
    coords = coordenadas(uf)
    d = cidades.copy()
    d["_c"] = d[coluna].map(lambda c: coords.get(_chave(c)))
    faltando = sorted(d.loc[d["_c"].isna(), coluna].astype(str))
    d = d[d["_c"].notna()].copy()
    d["lat"] = d["_c"].map(lambda c: c[0])
    d["lon"] = d["_c"].map(lambda c: c[1])
    return d.drop(columns="_c"), faltando


def mapa_cidades(cidades, uf="SP", valor="notas", coluna="cidade", altura=520):
    """Bolhas por cidade, enquadradas no estado (sem mapa de fundo de serviço externo)."""
    d, _ = com_coordenadas(cidades, uf, coluna)
    if d.empty:
        return None
    d["_rotulo"] = d[coluna].str.title()
    fig = px.scatter_geo(d, lat="lat", lon="lon", size=valor, color=valor, hover_name="_rotulo",
                         hover_data={valor: True, "lat": False, "lon": False}, size_max=30,
                         color_continuous_scale=SEQUENCIAL, text="_rotulo")
    fig.update_traces(textposition="top center", textfont=dict(size=10, color="#dfe6f0"),
                      marker=dict(line=dict(width=1, color="rgba(255,255,255,0.6)"), sizemin=6))
    fig.update_geos(scope="south america", showcountries=True, countrycolor="rgba(150,160,180,0.6)",
                    showland=True, landcolor="rgba(18,34,58,1)", bgcolor="rgba(0,0,0,0)", showframe=False,
                    lataxis_range=[-25.5, -19.5], lonaxis_range=[-53.5, -44])
    fig.update_layout(height=altura, margin=dict(l=0, r=0, t=10, b=0), coloraxis_showscale=False,
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig
