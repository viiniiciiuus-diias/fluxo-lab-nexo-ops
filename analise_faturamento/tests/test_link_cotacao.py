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
