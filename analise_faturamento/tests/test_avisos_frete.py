"""Avisos de canhoto do nosso carro e de NF sem agendamento (25/11, item 10). Dados sintéticos."""
import sqlite3
from datetime import date

from dashboard.utils import avisos_frete as av


def _frete(c):
    c.executescript("""
        CREATE TABLE romaneios (id INTEGER PRIMARY KEY, transportadora TEXT, dia TEXT, cancelado_em TEXT);
        CREATE TABLE romaneio_notas (romaneio_id INTEGER, nf INTEGER, nao_entregue_em TEXT);
        CREATE TABLE romaneio_saidas (id INTEGER PRIMARY KEY, romaneio_id INTEGER, saiu_em TEXT, desfeita_em TEXT);
        CREATE TABLE romaneio_retornos (id INTEGER PRIMARY KEY, romaneio_id INTEGER, retornou_em TEXT, desfeita_em TEXT);
        CREATE TABLE canhotos (id INTEGER PRIMARY KEY, nf INTEGER, arquivo TEXT);
        CREATE TABLE canhotos_ausentes (id INTEGER PRIMARY KEY, nf INTEGER, desfeito_em TEXT);
        CREATE TABLE agendamentos (id INTEGER PRIMARY KEY, nf INTEGER, situacao TEXT);
        CREATE TABLE agendamentos_pedido (id INTEGER PRIMARY KEY, pedido INTEGER, situacao TEXT);
        INSERT INTO romaneios VALUES (1, 'NOSSO CARRO', '2026-11-06', NULL),   -- antes do controle
                                     (2, 'NOSSO CARRO', '2026-11-24', NULL),
                                     (3, 'TEX', '2026-11-24', NULL),
                                     (4, 'NOSSO CARRO', '2026-11-24', '2026-11-24T10:00'),   -- cancelado
                                     (5, 'NOSSO CARRO', '2026-11-25', NULL);
        INSERT INTO romaneio_notas VALUES (1, 100, NULL), (2, 101, NULL), (2, 102, NULL), (2, 103, NULL),
                                          (2, 104, '2026-11-24T15:00'), (3, 105, NULL), (4, 106, NULL), (5, 107, NULL);
        INSERT INTO romaneio_saidas VALUES (1, 5, '2026-11-25T08:00', NULL);
        INSERT INTO romaneio_retornos VALUES (1, 5, '2026-11-26T18:00', NULL);
        INSERT INTO canhotos VALUES (1, 102, 'x.jpg');
        INSERT INTO canhotos_ausentes VALUES (1, 103, NULL);
    """)


def test_canhoto_atrasado_so_do_nosso_carro():
    c = sqlite3.connect(":memory:")
    _frete(c)
    assert av.canhotos_atrasados(c, date(2026, 12, 1), None) is None              # pasta da rede sem resposta
    # 101: 5 dias úteis (24/11 -> 01/12); 102 com canhoto; 103 sem canhoto; 104 não entregue; 105 TEX; 106 cancelado;
    # 107: conta do retorno (26/11) = 3 dias
    assert av.canhotos_atrasados(c, date(2026, 12, 1), {}) == [
        {"nf": 101, "romaneio": 2, "desde": date(2026, 11, 24), "dias": 5}]
    assert av.canhotos_atrasados(c, date(2026, 12, 1), {101: "CANHOTO 000000101.jpg"}) == []
    assert [x["nf"] for x in av.canhotos_atrasados(c, date(2026, 12, 3), {})] == [101, 107]
    assert av.canhotos_atrasados(sqlite3.connect(":memory:"), date(2026, 12, 1), {}) == []   # banco sem romaneios


def test_nf_sem_agendamento():
    c = sqlite3.connect(":memory:")
    _frete(c)
    fat = sqlite3.connect(":memory:")
    fat.executescript("""
        CREATE TABLE v_frete_nf (numero INTEGER, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
                                 cidade_dest TEXT, documento_destinatario TEXT);
        INSERT INTO v_frete_nf VALUES
            (200, '2026-11-17T10:00:00', 'AUTORIZADA', 1, 'LOJA A', 'SAO PAULO', '52345678000101'),  -- antes
            (201, '2026-11-20T10:00:00', 'AUTORIZADA', 1, 'LOJA B', 'OSASCO', '52345678000202'),
            (202, '2026-11-20T10:00:00', 'AUTORIZADA', 1, 'MEGAMAX', 'GUARULHOS', '07333444000303'),
            (203, '2026-11-20T10:00:00', 'AUTORIZADA', 1, 'LOJA C', 'SAO PAULO', '52345678000404'),
            (204, '2026-11-20T10:00:00', 'AUTORIZADA', 1, 'OUTRO', 'SAO PAULO', '11111111000111'),
            (205, '2026-11-20T10:00:00', 'CANCELADA', 1, 'LOJA D', 'SAO PAULO', '52345678000505'),
            (206, '2026-11-23T10:00:00', 'AUTORIZADA', 1, 'LOJA E', 'SAO PAULO', '52345678000606');
    """)
    c.executescript("""INSERT INTO agendamentos VALUES (1, 202, 'Agendado'), (2, 203, 'Agendado'), (3, 203, 'Reagendar');
                       INSERT INTO agendamentos_pedido VALUES (1, 900, 'Agendado');""")
    # 201 herda o agendamento do pedido 900; 202 agendada; 203 voltou para Reagendar; 206 de segunda
    assert [x["nf"] for x in av.sem_agendamento(c, fat, date(2026, 11, 23), vinculo={201: 900})] == [203]
    r = av.sem_agendamento(c, fat, date(2026, 11, 24), vinculo={})
    assert [(x["nf"], x["dias"]) for x in r] == [(201, 2), (203, 2), (206, 1)]
    assert r[0]["cliente"] == "BAZAR ESTRELA" and r[0]["cidade"] == "OSASCO"
