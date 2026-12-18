"""NF recusada com substituta já lançada na aba Fretes (14/12): troca só o número da NF, sem linha nova."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import atualizador as at  # noqa: E402
from cotacao import registro  # noqa: E402
from tests.test_atualizador import CH, _banco_faturamento  # noqa: E402


def _com_recusa(fat, recusada=1000, substituta=1001):
    fat.executescript("""
        CREATE TABLE notas (numero TEXT, status TEXT, valor_total REAL, chave_nfe TEXT);
        CREATE TABLE devolucoes_sem_xml (id INTEGER PRIMARY KEY, nf_venda INTEGER, nf_devolucao INTEGER, motivo TEXT,
            registrada_em TEXT, desfeita_em TEXT, nf_substituta INTEGER, somente_recusa INTEGER, atualizada_em TEXT);
    """)
    fat.executemany("INSERT INTO notas VALUES (?, 'AUTORIZADA', ?, ?)", [("1000", 10.0, CH), ("1001", 8572.23, CH)])
    fat.execute("INSERT INTO devolucoes_sem_xml (nf_venda, nf_substituta, somente_recusa) VALUES (?, ?, 0)",
                (recusada, substituta))
    fat.commit()


def test_substituta_troca_o_numero_e_nao_vira_linha_nova(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    _com_recusa(fat)
    cot = registro.conectar(tmp_path / "cot.db")
    fretes = pd.DataFrame({"Pedido": [4000], "NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "CLIENTE": ["Z"],
                           "TRANSPORTADORA": ["TEX"], "VALOR DO FRETE": [669.0], "VALOR DA NF": [10.0]})
    s = at.substituidas_na_planilha(fretes, fat)
    linha = s.iloc[0]
    assert (linha["NF"], linha["nf_nova"], linha["VALOR DO FRETE"], linha["incluir"]) == (1000, 1001, 669.0, True)
    assert "VALOR DA NF também muda" in linha["aviso"]          # valores diferentes no exemplo sintético
    lf, _, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": []}), fat, cot,
                                desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    assert 1001 not in set(lf["NF"])                           # sem frete em dobro


def test_substituta_ja_na_planilha_nao_troca(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    _com_recusa(fat)
    fretes = pd.DataFrame({"NF": [1000, 1001], "TRANSPORTADORA": ["TEX", "TEX"], "VALOR DO FRETE": [669.0, 669.0]})
    s = at.substituidas_na_planilha(fretes, fat).iloc[0]
    assert not s["incluir"] and "dobro" in s["aviso"]


def test_sem_estrutura_de_recusas_nao_propoe(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    assert at.substituidas_na_planilha(pd.DataFrame({"NF": [1000]}), fat).empty
