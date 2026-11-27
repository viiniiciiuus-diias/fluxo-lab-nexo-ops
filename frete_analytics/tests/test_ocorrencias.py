"""Ocorrências com transportadoras e o histórico de eventos (dados sintéticos)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import ocorrencias as oc  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    with oc.conectar(tmp_path / "cotacoes.db") as c:
        yield c


def test_registro_e_historico(conn):
    oid = oc.registrar(conn, "kronos", "Extravio", "2026-11-05", nf=281300, pedido=356433,
                       descricao="2 de 6 volumes não chegaram", prejuizo=850)
    oc.adicionar_evento(conn, oid, "Cobrado no WhatsApp", oc.EM_ANDAMENTO, "2026-11-06")
    oc.adicionar_evento(conn, oid, "Transportadora vai indenizar", data_evento="2026-11-07")
    oc.adicionar_evento(conn, oid, "Indenização paga", oc.RESOLVIDA, "2026-11-09", ressarcido=850)

    o = oc.listar(conn)[0]
    assert (o["transportadora"], o["situacao"], o["eventos"], o["ressarcido"]) == ("KRONOS", "resolvida", 4, 850)
    assert o["encerrada_em"] and o["ultimo_evento"] == "Indenização paga"
    hist = oc.eventos(conn, oid)
    assert [h["data"] for h in hist] == ["2026-11-05", "2026-11-06", "2026-11-07", "2026-11-09"]
    assert hist[0]["texto"].startswith("Registrada: Extravio") and hist[2]["situacao"] is None

    oc.adicionar_evento(conn, oid, "Reaberta.", oc.ABERTA)        # reabrir limpa o encerramento
    assert oc.listar(conn)[0]["encerrada_em"] is None
    assert len(oc.eventos(conn, oid)) == 5                       # nada é apagado


def test_validacoes(conn):
    with pytest.raises(ValueError):
        oc.registrar(conn, "", "Atraso na entrega")
    with pytest.raises(ValueError):
        oc.registrar(conn, "TEX", "Tipo inventado")
    with pytest.raises(ValueError):
        oc.registrar(conn, "TEX", "Outro")                        # "Outro" precisa de descrição
    with pytest.raises(ValueError):
        oc.registrar(conn, "TEX", "Avaria", prejuizo=-1)
    oid = oc.registrar(conn, "TEX", "Atraso na entrega")
    with pytest.raises(ValueError):
        oc.adicionar_evento(conn, oid, "  ")
    with pytest.raises(ValueError):
        oc.adicionar_evento(conn, 999, "x")
    with pytest.raises(ValueError):
        oc.adicionar_evento(conn, oid, "x", "sumiu")


def test_resumo_e_filtros(conn):
    oc.registrar(conn, "KRONOS", "Atraso na entrega", "2026-11-01")
    oc.registrar(conn, "KRONOS", "Avaria", "2026-11-03", prejuizo=100.5)
    oc.registrar(conn, "GAIVOTA", "Falta de volume", "2026-11-02")
    engano = oc.registrar(conn, "GAIVOTA", "Extravio", "2026-11-04")
    oc.adicionar_evento(conn, engano, "Lançada na transportadora errada", oc.ANULADA)

    resumo = {r["transportadora"]: r for r in oc.resumo_por_transportadora(conn)}
    assert resumo["KRONOS"]["ocorrencias"] == 2 and resumo["KRONOS"]["atrasos"] == 1
    assert resumo["KRONOS"]["prejuizo"] == 100.5 and resumo["KRONOS"]["ultima"] == "2026-11-03"
    assert resumo["GAIVOTA"]["ocorrencias"] == 1 and resumo["GAIVOTA"]["outras"] == 1   # anulada fora
    assert [o["tipo"] for o in oc.listar(conn, "kronos")] == ["Avaria", "Atraso na entrega"]
    assert len(oc.listar(conn, situacoes=[oc.ABERTA])) == 3


def test_desconto_prometido(conn):
    oid = oc.registrar(conn, "KRONOS", "Extravio", "2026-11-05", nf=281300)
    outra = oc.registrar(conn, "TEX", "Atraso na entrega", "2026-11-06")
    with pytest.raises(ValueError):
        oc.prometer_desconto(conn, oid)                          # sem valor nem texto
    with pytest.raises(ValueError):
        oc.usar_desconto(conn, outra)                            # não tem desconto
    oc.prometer_desconto(conn, oid, 50, "na próxima para RS")
    assert [d["id"] for d in oc.descontos_pendentes(conn)] == [oid]
    assert oc.descontos_pendentes(conn, "tex") == []
    oc.usar_desconto(conn, oid, pedido=356500)
    assert oc.descontos_pendentes(conn) == []
    with pytest.raises(ValueError):
        oc.usar_desconto(conn, oid)                              # já usado
    textos = [e["texto"] for e in oc.eventos(conn, oid)]
    assert textos[-2:] == ["Desconto prometido: R$ 50,00 · na próxima para RS", "Desconto usado no pedido 356500"]


def test_colunas_novas_em_banco_antigo(tmp_path):
    """Banco criado antes de 10/11 (sem as colunas de desconto) ganha as colunas, sem perder nada."""
    import sqlite3
    caminho = tmp_path / "antigo.db"
    with oc.conectar(caminho) as c:
        oc.registrar(c, "KRONOS", "Avaria", "2026-11-01")
    velho = sqlite3.connect(caminho)
    colunas = [r[1] for r in velho.execute("PRAGMA table_info(ocorrencias)") if not r[1].startswith("credito_")]
    velho.executescript(f"""CREATE TABLE o2 AS SELECT {", ".join(colunas)} FROM ocorrencias;
                            DROP TABLE ocorrencias; ALTER TABLE o2 RENAME TO ocorrencias;""")
    velho.close()
    with oc.conectar(caminho) as c:
        assert len(oc.listar(c)) == 1
        assert {"credito_valor", "credito_usado_em"} <= {r[1] for r in c.execute("PRAGMA table_info(ocorrencias)")}

