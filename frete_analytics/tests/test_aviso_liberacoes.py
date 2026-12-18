"""Aviso de pedido liberado nas páginas de fretes (11/12): cópia da regra do faturamento, só leitura."""
import sqlite3
from datetime import datetime, timedelta

from utils import aviso_liberacoes as av


def test_pendentes_sem_ciente_e_sem_os_que_andaram(tmp_path):
    conn = sqlite3.connect(tmp_path / "fat.db")
    conn.executescript("""
        CREATE TABLE pedidos_liberados (id INTEGER PRIMARY KEY, numero INTEGER, tipo TEXT, observacao TEXT DEFAULT '',
            urgente INTEGER DEFAULT 0, origem TEXT, liberado_em TEXT, liberado_por TEXT, ciente_em TEXT, ciente_por TEXT,
            desfeito_em TEXT, desfeito_por TEXT, motivo_desfeito TEXT);
        CREATE TABLE separacao_eventos (id INTEGER PRIMARY KEY, numero INTEGER, etapa TEXT, quando TEXT, desfeito_em TEXT);
    """)
    agora = datetime(2026, 12, 11, 10, 0)
    t = (agora - timedelta(minutes=20)).isoformat(timespec="seconds")
    linhas = [(900001, 0, None, None), (900002, 1, None, None), (900003, 0, t, None), (900004, 0, None, t),
              (900005, 1, None, None)]
    for n, urg, ciente, desfeito in linhas:
        conn.execute("INSERT INTO pedidos_liberados (numero, urgente, liberado_em, ciente_em, desfeito_em) VALUES (?, ?, ?, ?, ?)",
                     (n, urg, t, ciente, desfeito))
    conn.execute("INSERT INTO separacao_eventos (numero, etapa, quando) VALUES (900005, 'inicio', ?)", (t,))
    novos, urgentes = av.pendentes(conn, agora)
    assert [r["numero"] for r in novos] == [900001]
    assert [r["numero"] for r in urgentes] == [900002]
    vazio = sqlite3.connect(tmp_path / "vazio.db")
    assert av.pendentes(vazio, agora) == ([], [])
