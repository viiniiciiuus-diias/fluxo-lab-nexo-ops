"""Vínculo exato pedido -> NF em rodadas (23/11). Dados sintéticos."""
import pandas as pd

from cotacao.atualizador import _vinculo_em_rodadas


def test_pedido_repetido_nao_trava_a_nf_nova():
    cand = pd.DataFrame({"numero": [281323, 281458, 281458, 900, 900],
                         "numero_ped": [375269, 375269, 396626, 1, 2]})
    assert _vinculo_em_rodadas(cand) == {281323: 375269, 281458: 396626}
