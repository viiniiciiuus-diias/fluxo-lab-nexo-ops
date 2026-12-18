"""Central de Análises (17/12): contas puras de utils/central.py, com dados fictícios."""
from datetime import date

import pandas as pd

from dashboard.utils import central as C


def _base():
    nfs = pd.DataFrame({
        "numero": ["1", "2", "3"], "nf": [1, 2, 3],
        "data": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-10"]),
        "destinatario": ["ALFA", "BETA", "ALFA"], "documento_destinatario": ["11", "22", "11"],
        "uf_dest": ["SP", "BA", "SP"], "valor": [100.0, 300.0, 600.0],
        "vendedor": ["ANA", "BRUNO", C.SEM_VENDEDOR], "origem_vendedor": ["pedido", "pedido", ""]})
    itens = pd.DataFrame({"nf": [1, 1, 2, 3], "tipo": ["Whey", "Creatina", "Whey", "Creatina"],
                          "valor_liquido": [60.0, 40.0, 300.0, 600.0]})
    fretes = pd.DataFrame({"nf": [2, 3], "transportadora": ["KRONOS", "TEX"], "valor": [30.0, 12.0]})
    return nfs, itens, fretes


def test_periodo_anterior_e_granularidade():
    assert C.periodo_anterior(date(2026, 12, 1), date(2026, 12, 17)) == (date(2026, 11, 14), date(2026, 11, 30))
    assert C.granularidade(date(2026, 12, 1), date(2026, 12, 31)) == "dia"
    assert C.granularidade(date(2026, 7, 1), date(2026, 12, 31)) == "semana"
    assert C.granularidade(date(2026, 1, 1), date(2026, 12, 31)) == "mes"


def test_indicadores_sem_filtro_e_frete_pelas_nfs_com_frete():
    nfs, itens, fretes = _base()
    k = C.indicadores(nfs, itens, fretes, {})
    assert k["faturamento"] == 1000 and k["notas"] == 3 and k["clientes"] == 2 and k["ticket"] == 1000 / 3
    assert k["frete"] == 42 and k["nfs_com_frete"] == 2 and k["base_frete"] == 900
    assert round(k["pct_frete"], 4) == round(42 / 900 * 100, 4)          # sobre as NFs que tiveram frete
    assert round(k["pct_frete_total"], 4) == round(42 / 1000 * 100, 4)   # sobre todo o faturamento


def test_filtro_cruzado_uf_vendedor_tipo_e_transportadora():
    nfs, itens, fretes = _base()
    n, i, f = C.aplicar_selecao(nfs, itens, fretes, {"uf": "SP"})
    assert list(n["nf"]) == [1, 3] and set(i["nf"]) == {1, 3} and list(f["nf"]) == [3]
    n, i, f = C.aplicar_selecao(nfs, itens, fretes, {"vendedor": "BRUNO"})
    assert list(n["nf"]) == [2]
    # tipo: as notas com itens do tipo; o faturamento vira o valor dos itens desse tipo
    sel = {"tipo": "Creatina"}
    n, i, f = C.aplicar_selecao(nfs, itens, fretes, sel)
    k = C.indicadores(n, i, f, sel)
    assert list(n["nf"]) == [1, 3] and k["faturamento"] == 640 and k["por_tipo"]
    # transportadora: só o frete muda
    sel = {"transportadora": "TEX"}
    n, i, f = C.aplicar_selecao(nfs, itens, fretes, sel)
    k = C.indicadores(n, i, f, sel)
    assert k["faturamento"] == 1000 and k["frete"] == 12


def test_evolucao_zera_os_dias_sem_nota_e_variacao():
    nfs, _, _ = _base()
    serie, gran = C.evolucao(nfs, date(2026, 12, 1), date(2026, 12, 10))
    assert gran == "dia" and len(serie) == 10 and serie["valor"].sum() == 1000 and serie["valor"].iloc[4] == 0
    assert C.variacao(110, 100) == 10 and C.variacao(5, 0) is None
