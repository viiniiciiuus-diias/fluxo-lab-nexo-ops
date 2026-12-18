"""30/11: link da cotação nas listas do Faturar."""
from dashboard.utils import consulta


def test_link_cotacao():
    assert consulta.link_cotacao(400210, "TRANSPORTADORA", None) == "/fretes/Cotacoes?aba=nova&pedido=400210#🚚 Cotar"
    assert consulta.link_cotacao(400210, "NOSSO CARRO", None) is None
    assert consulta.link_cotacao(400210, None, None) is None
    cot = {"situacao": "aguardando resposta", "pedidas": 3, "responderam": 1}
    assert consulta.link_cotacao(400210, "NOSSO CARRO", cot).endswith("aba=aberto&pedido=400210#Ver (1 de 3 responderam)")


def test_cotacoes_dos_pedidos_vazio():
    assert consulta.cotacoes_dos_pedidos([]) == {}


def test_pedido_junto_aponta_para_a_cotacao_principal(tmp_path, monkeypatch):
    """01/12 (usuário): pedido juntado à cotação de outro não aparece como "sem cotação" (sem botão Cotar)."""
    import sqlite3
    db = tmp_path / "cotacoes.db"
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE cotacoes (pedido INTEGER, criada_em TEXT, cancelada_em TEXT);
        CREATE TABLE propostas (pedido INTEGER, situacao TEXT, excluida_em TEXT, id INTEGER PRIMARY KEY);
        CREATE TABLE cotacoes_juntas (pedido INTEGER, principal INTEGER, desfeita_em TEXT);
        INSERT INTO cotacoes VALUES (5001, '2026-11-30T10:00', NULL), (5002, '2026-12-01T10:00', NULL);
        INSERT INTO propostas (pedido, situacao) VALUES (5001, 'respondeu'), (5001, 'respondeu'), (5002, 'aguardando');
        INSERT INTO cotacoes_juntas VALUES (5002, 5001, NULL);
    """)
    c.commit()
    c.close()
    monkeypatch.setattr(consulta, "DB_FRETE", db)
    cots = consulta.cotacoes_dos_pedidos([5002, 5001])
    assert cots[5001]["situacao"] == "finalizada"
    assert cots[5002]["principal"] == 5001 and cots[5002]["situacao"].startswith("junto à cotação do pedido 5001")
    assert consulta.link_cotacao(5002, "TRANSPORTADORA", cots[5002]) == "/fretes/Cotacoes?aba=aberto&pedido=5001#🔗 Junto ao 5001"
    assert consulta.cotacao_do_pedido(5002)["principal"] == 5001


def test_link_mostra_a_transportadora_escolhida(tmp_path, monkeypatch):
    """15/12 (usuário): com a escolhida marcada na cotação, o Faturar mostra ela no lugar de "Ver (...)"."""
    import sqlite3
    db = tmp_path / "cotacoes.db"
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE cotacoes (pedido INTEGER, criada_em TEXT, cancelada_em TEXT, escolhida TEXT);
        CREATE TABLE propostas (pedido INTEGER, transportadora TEXT, situacao TEXT, valor REAL, prazo INTEGER,
                                escolhida INTEGER DEFAULT 0, excluida_em TEXT, id INTEGER PRIMARY KEY);
        INSERT INTO cotacoes VALUES (7001, '2026-12-15T10:00', NULL, 'KRONOS'), (7002, '2026-12-15T10:00', NULL, NULL);
        INSERT INTO propostas (pedido, transportadora, situacao, valor, prazo, escolhida) VALUES
            (7001, 'KRONOS', 'respondeu', 1775, 9, 1), (7001, 'GAIVOTA', 'respondeu', 822.68, 3, 0),
            (7002, 'KRONOS', 'respondeu', 100, 2, 0), (7002, 'TEX', 'respondeu', 120, 4, 0);
    """)
    c.commit()
    c.close()
    monkeypatch.setattr(consulta, "DB_FRETE", db)
    cots = consulta.cotacoes_dos_pedidos([7001, 7002])
    assert cots[7001]["escolhida"] == "KRONOS" and cots[7001]["valor_escolhida"] == 1775
    assert consulta.link_cotacao(7001, "TRANSPORTADORA", cots[7001]).endswith("pedido=7001#✅ KRONOS · R$ 1.775,00")
    assert consulta.link_cotacao(7002, "TRANSPORTADORA", cots[7002]).endswith("#Ver (2 de 2 responderam)")
    assert [p["escolhida"] for p in consulta.propostas_do_pedido(7001)] == [0, 1]       # ordem do valor
