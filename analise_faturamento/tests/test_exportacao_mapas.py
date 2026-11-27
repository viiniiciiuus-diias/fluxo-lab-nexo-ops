"""Exportação (CFOP 7xxx) e mapa do Brasil por UF (12/11)."""
import pandas as pd

from dashboard.utils import exportacao, mapas


def test_notas_de_exportacao_pelo_cfop():
    notas = pd.DataFrame({"numero": [1, 2, 3], "data": ["2026-08-05", "2026-08-20", "2026-09-01"],
                          "valor_total": [100.0, 50.0, 70.0]})
    itens = pd.DataFrame({"numero": [1, 2, 3, 3], "cfop": ["7101", "5102", "7551", "7101"]})
    exp = exportacao.notas_exportacao(notas, itens)
    assert list(exp["numero"]) == [1, 3]
    mes = exportacao.por_mes(exp)
    assert list(zip(mes["mes"], mes["valor_total"])) == [("2026-08", 100.0), ("2026-09", 70.0)]
    assert len(exportacao.itens_exportacao(itens, {3})) == 2


def test_mapa_do_brasil_por_uf(monkeypatch, tmp_path):
    df = pd.DataFrame({"uf_dest": ["SP", "BA", "EX", "N/I"], "valor_total": [10.0, 5.0, 3.0, 1.0]})
    tab = mapas.tabela_por_uf(df)
    assert list(tab["uf_dest"]) == ["SP", "BA"]                 # exportação e sem UF ficam fora do mapa
    assert len(mapas.CENTRO_UF) == 27
    monkeypatch.setattr(mapas, "ARQUIVO_ESTADOS", tmp_path / "nao_existe.geojson")   # sem contorno: bolhas
    fig = mapas.mapa_brasil(df)
    assert fig is not None and len(fig.data[0]["lat"]) == 2
    assert mapas.mapa_brasil(df[df["uf_dest"] == "EX"]) is None


def test_mapa_com_divisas_dos_estados(monkeypatch, tmp_path):
    """26/11 (item 7): com o contorno do IBGE, estados pintados com divisas. O IBGE grava o contorno externo no sentido
    anti-horário; o Plotly espera horário (senão pinta o mundo inteiro): a leitura vira o sentido."""
    import json
    feats = []
    for uf, cod in mapas.CODIGO_IBGE.items():
        lat, lon = mapas.CENTRO_UF[uf]
        anel = [[lon - 1, lat - 1], [lon + 1, lat - 1], [lon + 1, lat + 1], [lon - 1, lat + 1], [lon - 1, lat - 1]]
        feats.append({"type": "Feature", "properties": {"codarea": str(cod)},
                      "geometry": {"type": "Polygon", "coordinates": [anel]}})        # anti-horário, como o IBGE
    arq = tmp_path / "br_estados.geojson"
    arq.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    monkeypatch.setattr(mapas, "ARQUIVO_ESTADOS", arq)
    gj = mapas.contorno_estados()
    assert all(mapas._area(f["geometry"]["coordinates"][0]) < 0 for f in gj["features"])   # virou horário
    fig = mapas.mapa_brasil(pd.DataFrame({"uf_dest": ["SP", "BA"], "valor_total": [10.0, 5.0]}))
    assert [t.type for t in fig.data] == ["choropleth", "choropleth", "scattergeo"]
    assert len(fig.data[1].locations) == 2 and len(fig.data[0].locations) == 25          # com venda x sem venda
    arq.write_text("{}", encoding="utf-8")                                                  # estragado: bolhas
    assert mapas.mapa_brasil(pd.DataFrame({"uf_dest": ["SP"], "valor_total": [1.0]})).data[0].type == "scattergeo"


def test_cidades_de_sp_no_mapa():
    cid = pd.DataFrame({"cidade": ["SAO PAULO", "MAIRIPORA", "MOJI DAS CRUZES", "EMBU", "CIDADE INVENTADA"],
                        "notas": [5, 3, 1, 1, 1]})
    d, faltando = mapas.com_coordenadas(cid)
    assert faltando == ["CIDADE INVENTADA"] and len(d) == 4         # grafias antigas também acham
    assert -24 < d.set_index("cidade").loc["SAO PAULO", "lat"] < -23
    assert mapas.mapa_cidades(cid) is not None
