"""Visão geral das devoluções (10/12): recusa e troca numa tabela só, com pedido, pedido novo, notas, valores e boleto."""
from dashboard.utils import devolucoes_visao as DV
from dashboard.utils import recusas as R
from dashboard.utils import trocas as T
from dashboard.utils.db import get_connection
from tests.test_recusas import BASE, _importar


def test_visao_junta_recusa_e_troca(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path, *BASE,
              (3010, 250.0, "6101", "2026-10-01T10:00:00-03:00", "11222333000144"),    # original da troca
              (3011, 250.0, "6101", "2026-12-03T10:00:00-03:00", "11222333000144"))    # nota de troca
    with get_connection(banco) as conn:
        R.migrar(conn, por="teste")
        R.salvar(conn, 3001, 3005, 3008, motivo="Cliente recusou (pedido 555001); reenvio", por="ana")
        T.marcar(conn, 3011, 3010, T.MOTIVOS[0], "original", False, "refeita sem desconto", "ana")
        v = DV.visao(conn, set(), {3001: 2})
        sem_pasta = DV.visao(conn, set(), None)
    assert list(v["Tipo"]) == ["Recusa", "Troca"]                     # mais nova primeiro (emissão da original: nov x out)
    rec = v[v["Tipo"] == "Recusa"].iloc[0]
    assert (int(rec["NF original"]), int(rec["NF nova"]), int(rec["NF de entrada"])) == (3001, 3005, 3008)
    assert int(rec["Pedido"]) == 555001 and rec["Origem do pedido"] == "escrito no motivo"
    assert rec["Valor"] == 500 and rec["Valor da nova"] == 500 and rec["Boletos na pasta"] == "2 boleto(s)"
    tro = v[v["Tipo"] == "Troca"].iloc[0]
    assert (int(tro["NF original"]), int(tro["NF nova"])) == (3010, 3011) and tro["Valor"] == 250
    assert tro["Boleto da nova"].startswith("Continua o boleto") and tro["Boletos na pasta"] == "nenhum"
    assert sem_pasta["Boletos na pasta"].eq("não conferido").all()
