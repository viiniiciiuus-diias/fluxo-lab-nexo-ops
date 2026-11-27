"""Indicadores de cotação: de onde veio o frete gravado e taxa de resposta (10/11)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import atualizador as at  # noqa: E402
from cotacao import registro  # noqa: E402


def test_origem_do_frete():
    assert at.origem_do_frete(130.0, 130, at.ORIGEM_COTACAO) == "cotação"
    assert at.origem_do_frete(55.5, 55.5, at.ORIGEM_RATEIO) == "rateio"
    assert at.origem_do_frete(140.0, 130, at.ORIGEM_COTACAO) == "digitado"     # mudou na prévia
    assert at.origem_do_frete(90.0, None, "") == "digitado"                    # sem sugestão
    assert at.origem_do_frete(None, 130, at.ORIGEM_COTACAO) == "vazio"


def test_indicadores_por_mes(tmp_path):
    conn = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(conn, 5001, ["KRONOS", "TEX", "GAIVOTA"])
    registro.anotar(conn, 5001, "KRONOS", registro.RESPONDEU, valor=150, prazo=6)
    registro.anotar(conn, 5001, "TEX", registro.SEM_RESPOSTA)
    registro.anotar(conn, 5001, "GAIVOTA", registro.NAO_COTEI)
    mes = registro.cotacao(conn, 5001)["criada_em"][:7]
    linhas = [
        {"NF": 1, "Pedido": 5001, "DATA": f"{mes}-05", "TRANSPORTADORA": "KRONOS", "VALOR DO FRETE": 150,
         "origem_frete": "cotação"},
        {"NF": 2, "Pedido": None, "DATA": f"{mes}-06", "TRANSPORTADORA": "TEX", "VALOR DO FRETE": 80,
         "origem_frete": "digitado"},
    ]
    registro.registrar_gravacoes(conn, linhas, "teste")                 # cópia de teste não conta
    assert registro.indicadores_por_mes(conn)[0]["nfs_gravadas"] == 0
    registro.registrar_gravacoes(conn, linhas, "oficial")
    registro.registrar_gravacoes(conn, linhas[:1], "oficial")           # regravada: conta uma vez
    m = registro.indicadores_por_mes(conn)[0]
    assert (m["cotacoes"], m["pedidas"], m["nfs_gravadas"], m["da_cotacao"], m["digitado"]) == (1, 3, 2, 1, 1)
    assert m["taxa_resposta"] == 33.3 and m["pct_cotacao"] == 50.0
    t = {r["transportadora"]: r for r in registro.resposta_por_transportadora_mes(conn)}
    assert set(t) == {"KRONOS", "TEX"}                                   # "não cotei" fica fora
    assert (t["KRONOS"]["taxa"], t["KRONOS"]["valor_medio"], t["TEX"]["taxa"]) == (100.0, 150.0, 0.0)
