"""30/11: cotação a partir da separação lançada no faturamento (botão Cotar do Faturar)."""
import sqlite3

from cotacao import mensagem, separacao_faturamento as sf


def _banco(tmp_path):
    db = tmp_path / "faturamento.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE separacao_mensagens (id INTEGER PRIMARY KEY, numero INTEGER, ordem TEXT, tipo TEXT, "
              "envio TEXT, caixas TEXT, volumes INTEGER, separador TEXT, dia TEXT, inicio TEXT, fim TEXT, "
              "registrado_em TEXT, por TEXT, desfeito_em TEXT)")
    c.execute("INSERT INTO separacao_mensagens (numero, envio, caixas, volumes, separador, desfeito_em) VALUES "
              "(500001, 'NOSSO CARRO', '1 CX 2', 1, 'Fulano', '2026-11-30T08:00:00')")
    c.execute("INSERT INTO separacao_mensagens (numero, envio, caixas, volumes, separador) VALUES "
              "(500001, 'TRANSPORTADORA', '3 CX 2, 1 CX COQ, 2 CX 1 ANTIGA', 6, 'Maria Teste')")
    c.execute("INSERT INTO separacao_mensagens (numero, envio, caixas, volumes) VALUES (500002, 'A DEFINIR', '', NULL)")
    c.commit()
    c.close()
    return db


def test_caixas_do_texto():
    cx = sf.caixas_do_texto("3 CX 2, 1 CX COQ, 2 CX 1 ANTIGA")
    assert [(c["quantidade"], c["codigo"]) for c in cx] == [(3, "CX 2"), (1, "CX COQ"), (2, "CX 1 ANTIGA")]
    assert sf.caixas_do_texto("") == [] and sf.caixas_do_texto(None) == []


def test_grupo_do_pedido_usa_a_linha_valendo(tmp_path):
    g = sf.grupo_do_pedido(500001, _banco(tmp_path))
    assert g["tipo"] == "TRANSPORTADORA" and g["total_volumes"] == 6 and g["separador"] == "Maria Teste"
    assert g["avisos"] == []
    medidas = {"CX 2": {"altura": 0.3, "largura": 0.4, "comprimento": 0.5}}
    pedido = {"numero_pedido": 500001, "cidade": "CIDADE", "uf": "SP", "valor_total": 1000.0, "cep": "01000000",
              "nome_cliente": "CLIENTE FICTICIO", "cnpj": "00000000000000"}
    texto, avisos = mensagem.montar(pedido, g, medidas)
    assert "3 VOL" in texto


def test_grupo_sem_caixas_avisa_e_sem_separacao_e_none(tmp_path):
    db = _banco(tmp_path)
    g = sf.grupo_do_pedido(500002, db)
    assert g["tipo"] is None and g["total_volumes"] == 0 and g["avisos"]
    assert sf.grupo_do_pedido(999999, db) is None
    assert sf.grupo_do_pedido(500001, tmp_path / "nao_existe.db") is None


def test_escolher_grupo_so_com_o_numero_do_pedido(tmp_path):
    db = _banco(tmp_path)
    buscar = lambda n: sf.grupo_do_pedido(n, db)
    colado = {"pedido": 500001, "total_volumes": 9}
    # só o número: separação
    g, sep = sf.escolher_grupo(None, 500001, buscar)
    assert sep and g["total_volumes"] == 6
    # mensagem colada do mesmo pedido manda
    assert sf.escolher_grupo(colado, 500001, buscar) == (colado, False)
    assert sf.escolher_grupo({"pedido": None, "total_volumes": 2}, 500001, buscar)[1] is False
    # número trocado depois de colar: vale a separação do número digitado
    g, sep = sf.escolher_grupo({"pedido": 400000}, 500001, buscar)
    assert sep and g["pedido"] == 500001
    # sem separação / sem número
    assert sf.escolher_grupo(None, 999999, buscar) == (None, False)
    assert sf.escolher_grupo(None, 0, buscar) == (None, False)
