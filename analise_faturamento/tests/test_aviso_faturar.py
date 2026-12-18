"""Aviso de pedido liberado para faturar (14/12): só liberação recente e ainda sem NF."""
import sqlite3
from datetime import datetime

from dashboard.utils import aviso_faturar as af

AGORA = datetime(2026, 12, 14, 15, 0)


def _banco():
    c = sqlite3.connect(":memory:")
    c.executescript("""
    CREATE TABLE separacao_eventos (id INTEGER PRIMARY KEY, numero INTEGER, etapa TEXT, quando TEXT, registrado_em TEXT,
        por TEXT, obs TEXT, desfeito_em TEXT);
    CREATE TABLE pedidos_pdf (id INTEGER PRIMARY KEY, numero INTEGER, versao INTEGER, nome_cliente TEXT, cnpj_cliente TEXT,
        valor_total REAL, data TEXT, erro TEXT);
    CREATE TABLE separacao_mensagens (id INTEGER PRIMARY KEY, numero INTEGER, envio TEXT, separador TEXT, desfeito_em TEXT);
    CREATE TABLE pedidos_encerrados (id INTEGER PRIMARY KEY, numero INTEGER, desfeito_em TEXT);
    CREATE TABLE pedidos_nf_protheus (id INTEGER PRIMARY KEY, pedido INTEGER, nf TEXT);
    CREATE TABLE notas (id INTEGER PRIMARY KEY, documento_destinatario TEXT, valor_total REAL, status TEXT, data TEXT);
    """)
    for ev, (num, quando, desfeito) in enumerate([
            (1001, "2026-12-14T14:30:00", None),     # liberado agora: avisa
            (1002, "2026-12-14T09:00:00", None),     # tem NF autorizada com CNPJ + valor: não avisa
            (1003, "2026-12-14T10:00:00", None),     # NF lida do Protheus: não avisa
            (1004, "2026-12-14T11:00:00", None),     # encerrado: não avisa
            (1005, "2026-12-10T11:00:00", None),     # antigo (fora da janela)
            (1006, "2026-12-14T12:00:00", "2026-12-14T12:05:00")], 1):   # liberação desfeita
        c.execute("INSERT INTO separacao_eventos VALUES (?,?,?,?,?,?,?,?)", (ev, num, "entregue", quando, quando, "x", "",
                                                                             desfeito))
        c.execute("INSERT INTO pedidos_pdf VALUES (?,?,?,?,?,?,?,?)", (ev, num, 1, f"CLIENTE {num}", f"1122233300{num}",
                                                                       100.0 + num, "2026-12-13", None))
    c.execute("INSERT INTO separacao_mensagens VALUES (1, 1001, 'NOSSO CARRO', 'Fulana', NULL)")
    c.execute("INSERT INTO notas VALUES (1, '11222333001002', 1102.0, 'AUTORIZADA', '2026-12-14T13:00:00-03:00')")
    c.execute("INSERT INTO pedidos_nf_protheus VALUES (1, 1003, '281999')")
    c.execute("INSERT INTO pedidos_encerrados VALUES (1, 1004, NULL)")
    return c


def test_so_liberado_recente_e_sem_nf():
    r = af.liberados(_banco(), AGORA)
    assert [x["pedido"] for x in r] == [1001]
    assert r[0]["idade_min"] == 30 and r[0]["envio"] == "Nosso carro" and r[0]["conferiu"] == "Fulana"
    titulo, corpo = af.texto_notificacao(r[0])
    assert titulo == "Pedido 1001 liberado para faturar" and "CLIENTE 1001" in corpo and "Fulana" in corpo
    assert af.link([1001]) == "/faturamento/Faturar?numero=1001" and af.link([1, 2]) == "/faturamento/Faturar"


def test_banco_sem_as_tabelas_nao_quebra():
    assert af.liberados(sqlite3.connect(":memory:"), AGORA) == []


def test_script_nao_guarda_nem_manda_nada_alem_do_navegador():
    js = af._JS_ATIVAR + af._JS_NOTIFICAR
    assert "fetch(" not in js and "XMLHttpRequest" not in js and "document.cookie" not in js
