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


def test_email_nao_enviado_da_bazar_estrela():
    """15/12 (usuário): NF da Bazar Estrela (venda ou com bonificação) desde 01/12 sem o e-mail marcado como enviado."""
    fat = sqlite3.connect(":memory:")
    fat.executescript("""
        CREATE TABLE v_frete_nf (numero TEXT, data TEXT, status TEXT, venda INTEGER, documento_destinatario TEXT);
        CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT);
        CREATE TABLE itens (nota_id INTEGER, tipo_operacao TEXT);""")
    fat.executemany("INSERT INTO v_frete_nf VALUES (?, ?, ?, ?, ?)", [
        ("100", "2026-11-30", "AUTORIZADA", 1, CNPJ_AF),     # antes do início
        ("101", "2026-12-02", "AUTORIZADA", 1, CNPJ_AF),
        ("102", "2026-12-02", "AUTORIZADA", 0, CNPJ_AF),     # bonificação: entra
        ("103", "2026-12-02", "AUTORIZADA", 0, CNPJ_AF),     # outra remessa: fora
        ("104", "2026-12-02", "CANCELADA", 1, CNPJ_AF),
        ("105", "2026-12-02", "AUTORIZADA", 1, CNPJ_OUTRO)])
    fat.executemany("INSERT INTO notas VALUES (?, ?)", [(1, "102"), (2, "103")])
    fat.executemany("INSERT INTO itens VALUES (?, ?)", [(1, "BONIFICACAO"), (2, "OUTROS")])
    fr = _banco()
    assert af.sem_email(fr, fat) == [101, 102]                 # sem a tabela no frete: todas pendentes
    assert af.sem_email(None, fat) == [101, 102]
    fr.execute("CREATE TABLE agendamento_emails (id INTEGER PRIMARY KEY, nf INTEGER, enviado INTEGER, "
               "registrado_em TEXT, registrado_por TEXT)")
    fr.executemany("INSERT INTO agendamento_emails (nf, enviado, registrado_em) VALUES (?, ?, 'x')",
                   [(101, 1), (102, 1), (102, 0)])              # 102 marcado e desfeito
    assert af.sem_email(fr, fat) == [102]
