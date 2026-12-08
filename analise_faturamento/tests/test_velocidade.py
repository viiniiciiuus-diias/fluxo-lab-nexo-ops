"""03/12 (varredura de velocidade): cache dos dados pela assinatura das tabelas e cabecalho guardado."""
import sqlite3


def test_assinatura_muda_com_nota_e_nao_com_fila(tmp_path, monkeypatch):
    from dashboard.utils import data_loader, paths

    banco = tmp_path / "faturamento.db"
    c = sqlite3.connect(banco)
    c.executescript("""
        CREATE TABLE notas (id INTEGER PRIMARY KEY, valor_total REAL, status TEXT, imported_at TEXT);
        CREATE TABLE itens (id INTEGER PRIMARY KEY, valor_liquido REAL);
        CREATE TABLE impostos (id INTEGER PRIMARY KEY);
        CREATE TABLE clientes (id INTEGER PRIMARY KEY, updated_at TEXT);
        CREATE TABLE fila_pedidos (id INTEGER PRIMARY KEY, numero INTEGER);
        INSERT INTO notas VALUES (1, 100.0, 'AUTORIZADA', '2026-12-01');
    """)
    c.commit()
    monkeypatch.setattr(paths, "DB_PATH", banco)
    v1 = data_loader._versao_do_banco()
    c.execute("INSERT INTO fila_pedidos (numero) VALUES (123)"); c.commit()       # gravação que não muda os dados
    assert data_loader._versao_do_banco() == v1
    c.execute("UPDATE notas SET status = 'CANCELADA' WHERE id = 1"); c.commit()  # cancelamento muda
    v2 = data_loader._versao_do_banco()
    assert v2 != v1
    c.execute("INSERT INTO notas VALUES (2, 50.0, 'AUTORIZADA', '2026-12-02')"); c.commit()
    assert data_loader._versao_do_banco() != v2
    c.close()


def test_cabecalho_guardado_da_o_mesmo_resultado():
    from dashboard.utils import financeiro as F

    for texto, esperado in (("\xa0Seu\xa0Número", "SEU NUMERO"), (None, ""), ("  paga  com atraso ", "PAGA COM ATRASO"),
                            (281523.0, "281523.0")):
        assert F.cabecalho(texto) == esperado
        assert F.cabecalho(texto) == esperado          # 2ª vez vem da memória
    assert F.documento_exemplar("279102E") and not F.documento_exemplar("0002815230")
