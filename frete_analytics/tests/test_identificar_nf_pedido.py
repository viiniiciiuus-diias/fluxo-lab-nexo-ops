"""08/12 (usuário, Saídas do dia): procurar pela NF mostra o pedido; pelo pedido mostra a NF."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import atualizador, registro  # noqa: E402


def _fat():
    f = sqlite3.connect(":memory:")
    f.executescript("""
        CREATE TABLE pedidos_nf_protheus (id INTEGER PRIMARY KEY, pedido INTEGER, nf INTEGER);
        CREATE TABLE pedidos_encerrados (id INTEGER PRIMARY KEY, numero INTEGER, nf INTEGER, desfeito_em TEXT);
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, erro TEXT, cnpj_cliente TEXT, data TEXT,
                                  valor_total REAL);
        CREATE TABLE v_frete_nf (numero TEXT, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
            documento_destinatario TEXT, cidade_dest TEXT, uf_dest TEXT, cep TEXT, valor_total REAL, transportadora TEXT,
            transportadora_xml TEXT, mod_frete INTEGER, volumes INTEGER, volumes_xml INTEGER, cce_sequencia INTEGER,
            chave_nfe TEXT);
        INSERT INTO pedidos_nf_protheus (pedido, nf) VALUES (501, 101);
        INSERT INTO pedidos_encerrados (numero, nf) VALUES (502, 102);
        INSERT INTO pedidos_pdf VALUES (500, 1, NULL, '11', '2026-12-01', 10), (501, 1, NULL, '11', '2026-12-01', 20),
                                       (502, 1, NULL, '11', '2026-12-01', 30), (503, 1, NULL, '22', '2026-12-01', 40);
        INSERT INTO v_frete_nf (numero, data, status, venda, documento_destinatario, valor_total) VALUES
            ('100', '2026-12-02', 'AUTORIZADA', 1, '11', 10), ('101', '2026-12-02', 'AUTORIZADA', 1, '11', 20);
    """)
    return f


def test_nf_mostra_o_pedido_e_pedido_mostra_a_nf(tmp_path):
    with closing(_fat()) as f, closing(registro.conectar(tmp_path / "cot.db")) as c:
        registro.vincular_pedido(c, 100, 500)
        assert atualizador.nf_do_pedido(f, c, 500) == (100, "digitado à mão")
        assert atualizador.nf_do_pedido(f, c, 501) == (101, "lido do Protheus")
        assert atualizador.nf_do_pedido(f, c, 502) == (102, "marcado como faturado")
        assert atualizador.nf_do_pedido(f, c, 503) == (None, None)
        assert atualizador.texto_identificacao(atualizador.identificar_numero(f, c, 101)) == [
            "NF 101 = pedido **501** (lido do Protheus)"]
        assert atualizador.texto_identificacao(atualizador.identificar_numero(f, c, 503)) == ["Pedido 503: ainda sem NF"]
        assert atualizador.identificar_numero(f, c, 999) == []
