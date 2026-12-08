"""03/12 (usuário): coluna de agendamento só nos pedidos da Bazar Estrela (Faturar)."""
import sqlite3

from dashboard.utils import avisos_frete as af

CNPJ_AF = "52345678000199"          # raiz da Bazar Estrela; filial fictícia
CNPJ_OUTRO = "11222333000181"


def _banco():
    c = sqlite3.connect(":memory:")
    for t, ch in (("agendamentos", "nf"), ("agendamentos_pedido", "pedido")):
        c.execute(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, {ch} INTEGER, situacao TEXT, data_agendada TEXT, hora TEXT)")
    c.execute("INSERT INTO agendamentos_pedido (pedido, situacao, data_agendada, hora) VALUES (1, 'A agendar', NULL, '')")
    c.execute("INSERT INTO agendamentos_pedido (pedido, situacao, data_agendada, hora) VALUES (1, 'Agendado', '2026-12-05', '09:00')")
    c.execute("INSERT INTO agendamentos (nf, situacao, data_agendada, hora) VALUES (900, 'Reagendar', '2026-12-04', '')")
    return c


def test_agendamento_so_da_bazar_estrela():
    c = _banco()
    r = af.agendamento_dos_pedidos(c, [(1, CNPJ_AF, None), (2, CNPJ_AF, None), (3, CNPJ_AF, 900.0),
                                       (4, CNPJ_OUTRO, None)])
    assert r == {1: "📅 05/12 09:00", 2: "⚠️ A agendar", 3: "⚠️ Reagendar (era 04/12)"}
    assert af.agendamento_dos_pedidos(None, [(2, CNPJ_AF, None)]) == {2: "⚠️ A agendar"}
    assert af.agendamento_dos_pedidos(c, [(4, CNPJ_OUTRO, None)]) == {}
    assert af.texto_agendamento("Entregue", "2026-12-05") == "✅ Entregue"


def test_datas_dos_pedidos_so_agendados_com_data():
    """07/12: a data combinada (NF > pedido) só para quem está agendado; Reagendar e A agendar ficam sem data."""
    c = _banco()
    r = af.datas_dos_pedidos(c, [(1, CNPJ_AF, None), (2, CNPJ_AF, None), (3, CNPJ_AF, 900.0), (4, CNPJ_OUTRO, None)])
    assert r == {1: "2026-12-05"}
    assert af.datas_dos_pedidos(c, [(4, CNPJ_OUTRO, None)]) == {}
