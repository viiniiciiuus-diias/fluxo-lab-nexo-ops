"""Relatório de logística (26/11). Dados sintéticos."""
import sqlite3
from datetime import date, datetime

from dashboard.utils import relatorio_logistica as rl
from dashboard.utils import relatorios as rel
from dashboard.utils import separacao as sep
from dashboard.utils.db import get_connection
from tests.test_separacao import _dados


def _frete():
    c = sqlite3.connect(":memory:")
    c.executescript("""
        CREATE TABLE romaneios (id INTEGER PRIMARY KEY, transportadora TEXT, dia TEXT, cancelado_em TEXT,
                                veiculo_id INTEGER, motorista_id INTEGER);
        CREATE TABLE romaneio_notas (romaneio_id INTEGER, nf INTEGER, pedido INTEGER, volumes INTEGER,
                                     nao_entregue_em TEXT);
        CREATE TABLE romaneio_saidas (id INTEGER PRIMARY KEY, romaneio_id INTEGER, saiu_em TEXT, desfeita_em TEXT);
        CREATE TABLE romaneio_retornos (id INTEGER PRIMARY KEY, romaneio_id INTEGER, retornou_em TEXT, desfeita_em TEXT);
        CREATE TABLE motoristas (id INTEGER PRIMARY KEY, nome TEXT);
        CREATE TABLE veiculos (id INTEGER PRIMARY KEY, nome TEXT);
        INSERT INTO motoristas VALUES (1, 'MOTORISTA A');
        INSERT INTO veiculos VALUES (1, 'VAN - AAA1A11');
        INSERT INTO romaneios VALUES (1, 'NOSSO CARRO', '2026-11-20', NULL, 1, 1), (2, 'KRONOS', '2026-11-20', NULL, NULL, NULL),
                                     (3, 'NOSSO CARRO', '2026-11-20', '2026-11-20T10:00', 1, 1);
        INSERT INTO romaneio_notas VALUES (1, 281001, 101, 5, NULL), (1, 281002, 104, 3, '2026-11-20T18:00'),
                                          (2, 281004, NULL, 7, NULL), (3, 281009, NULL, 9, NULL);
        INSERT INTO romaneio_saidas VALUES (1, 1, '2026-11-20T08:00', NULL);
        INSERT INTO romaneio_retornos VALUES (1, 1, '2026-11-20T12:30', NULL);
    """)
    return c


def test_relatorio_de_logistica(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 102, [(2, "CX 3")], 2, "logistica.demo", separador="Ana", envio="RETIRADA")
        r = rl.montar(conn, date(2026, 11, 1), date(2026, 11, 30), _frete(), None, {281001: "x.jpg"},
                      hoje=date(2026, 11, 23))
    kpis = {k[0]: k[1] for k in r.kpis}
    assert kpis["Pedidos liberados"] == 1 and kpis["Tempo de separação"] == 30
    assert kpis["Entregas do nosso carro"] == 2 and kpis["Não entregues"] == 1          # romaneio cancelado fora
    assert abs(kpis["Tempo médio na rua"] - 4.5) < 0.01                                 # 08:00 -> 12:30
    t = {tb.nome: tb.df for tb in r.tabelas}
    assert t["Por conferente"].iloc[0]["Conferiu"] == "Ana" and t["Por transporte"].iloc[0]["Transporte"] == "RETIRADA"
    assert set(t["Romaneios por transportadora"]["Transportadora"]) == {"NOSSO CARRO", "KRONOS"}
    assert t["Nosso carro por motorista"].iloc[0]["Entregas (NFs)"] == 2
    assert dict(zip(t["Canhotos do nosso carro"]["Situação"], t["Canhotos do nosso carro"]["NFs"])) == {"com canhoto": 1}
    assert "Pedidos parados" in t and "Pedidos" in t and "Entregas" in t
    assert any("Ana" in d for d in r.destaques)
    xlsx = rel.gerar_excel([r], "Relatório de Logística", "01/11/2026 a 30/11/2026")
    pdf = rel.gerar_pdf([r], "Relatório de Logística", "01/11/2026 a 30/11/2026")
    assert xlsx[:2] == b"PK" and pdf[:4] == b"%PDF"
    assert rl.montar(conn, date(2026, 1, 1), date(2026, 1, 2), None, None, {}, hoje=date(2026, 11, 23)).vazio
