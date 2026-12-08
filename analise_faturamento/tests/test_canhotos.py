"""Canhotos na pasta da rede (27/11, usuário: arquivo colado direto com "NF 281476" no nome)."""
import os
import time

from dashboard.utils import canhotos


def test_nome_livre_colado_na_pasta(tmp_path):
    assert canhotos.nf_do_arquivo("CTE- NOSSO CARRO-CLIENTE EXEMPLO LTDA - NF 281476.pdf") == 281476
    assert canhotos.nf_do_arquivo("CANHOTO 000281234_v2.jpg") == 281234
    assert canhotos.nf_do_arquivo("NF Nº 281302.pdf") == 281302
    for nome in ("Thumbs.db", "CNPJ 12345678.pdf", "PEDIDO 402870.pdf", "NF 281476.txt", "INFO 281476.pdf"):
        assert canhotos.nf_do_arquivo(nome) is None
    (tmp_path / "CANHOTO 000281476.pdf").write_bytes(b"%PDF antigo")
    novo = tmp_path / "CTE- NOSSO CARRO- CLIENTE - NF 281476.pdf"
    novo.write_bytes(b"%PDF novo")
    os.utime(novo, (time.time() + 60, time.time() + 60))                   # o mais recente vale
    (tmp_path / "CTE- NOSSO CARRO- OUTRO - NF 281455.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "Thumbs.db").write_bytes(b"x")
    achados = canhotos.na_pasta(tmp_path, segundos=0)
    assert set(achados) == {281476, 281455} and achados[281476].endswith("NF 281476.pdf")


def test_nome_do_canhoto_pelo_transporte_e_funcionario(tmp_path, monkeypatch):
    """02/12 (usuário): "NF 281455 - NOSSO CARRO", "NF 281455 - FUNCIONARIO" ou o nome do transporte."""
    import sqlite3
    from dashboard.utils import consulta
    assert canhotos.nome_canhoto(281455, "nosso carro") == "NF 281455 - NOSSO CARRO"
    assert canhotos.nome_canhoto(281455, "") == "NF 281455"
    assert canhotos.nome_canhoto(1, 'A/B:C') == "NF 1 - A B C"
    assert canhotos.transporte_curto("") == "NOSSO CARRO"
    assert canhotos.transporte_curto("TTEX TRANSPORTES E LOGISTICA LTDA") == "TEX"
    assert canhotos.transporte_curto("ECT CORREIOS") == "CORREIOS"
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE fila_pedidos (id INTEGER PRIMARY KEY, numero INTEGER, tipo_envio TEXT);
        CREATE TABLE separacao_mensagens (id INTEGER PRIMARY KEY, numero INTEGER, envio TEXT, desfeito_em TEXT);
        CREATE TABLE v_frete_nf (numero INTEGER, transportadora TEXT);
        INSERT INTO fila_pedidos (numero, tipo_envio) VALUES (900, 'FUNCIONARIO'), (901, 'B2B'), (902, 'B2B');
        INSERT INTO separacao_mensagens (numero, envio) VALUES (902, 'RETIRADA');
        INSERT INTO v_frete_nf VALUES (210000, NULL), (210010, 'KRONOS TRANSPORTES E LOGISTICA LTDA'), (210020, NULL), (210030, NULL);
    """)
    monkeypatch.setattr(consulta, "vinculos", lambda c: ({210000: 900, 210010: 901, 210020: 902}, {}))
    assert canhotos.sufixo_canhoto(conn, 210000) == "FUNCIONARIO"
    assert canhotos.sufixo_canhoto(conn, 210010) == "KRONOS"
    assert canhotos.sufixo_canhoto(conn, 210020) == "RETIRADA"
    assert canhotos.sufixo_canhoto(conn, 210030) == "NOSSO CARRO"      # sem pedido e sem transportadora no XML
    conn.execute("CREATE TABLE canhotos_recebidos (nf INTEGER, arquivo TEXT, enviado_em TEXT, enviado_por TEXT)")
    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    a = canhotos.salvar(conn, 210000, b"%PDF x", "maria", pasta)
    b = canhotos.salvar(conn, 210000, b"\xff\xd8\xff foto", "maria", pasta)
    assert (a.name, b.name) == ("NF 210000 - FUNCIONARIO.pdf", "NF 210000 - FUNCIONARIO_v2.jpg")
    assert canhotos.nf_do_arquivo(b.name) == 210000 and canhotos.na_pasta(pasta, segundos=0)[210000].endswith("_v2.jpg")
