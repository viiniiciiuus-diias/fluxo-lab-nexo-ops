"""Validador de pedidos (13/11): NF de venda que não bate com o pedido baixado."""
import os
import sqlite3
from datetime import date

from dashboard.utils import saude

CH = "35261111444777000161550010002812871000000000"   # chave sintética da matriz
CH_FILIAL = "35261111444777000242550010000000011000000000"


def _banco(tmp_path):
    c = sqlite3.connect(tmp_path / "f.db")
    c.executescript("""
        CREATE TABLE v_frete_nf (numero INTEGER, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
            documento_destinatario TEXT, valor_total REAL, chave_nfe TEXT);
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, data TEXT, cnpj_cliente TEXT, valor_total REAL,
            erro TEXT);
        CREATE TABLE conferencias_manuais (id INTEGER PRIMARY KEY, tipo TEXT, nf INTEGER, motivo TEXT,
            marcada_em TEXT, marcada_por TEXT, desfeita_em TEXT);
    """)
    a, b, filial_a = "11222333000144", "55666777000188", "11222333000225"
    c.executemany("INSERT INTO v_frete_nf VALUES (?,?,?,?,?,?,?,?)", [
        (1, "2026-11-10", "AUTORIZADA", 1, "A", a, 100.0, CH),         # bate com o 10 (exato)
        (2, "2026-11-10", "AUTORIZADA", 1, "A", a, 93.0, CH),          # A tem o 11 (diferente)
        (3, "2026-11-10", "AUTORIZADA", 1, "B", b, 50.0, CH),          # B sem pedido
        (4, "2026-11-10", "AUTORIZADA", 1, "A2", filial_a, 70.0, CH),  # pedido com o CNPJ de outra filial
        (5, "2026-11-10", "CANCELADA", 1, "A", a, 1.0, CH),            # fora: cancelada
        (6, "2026-11-10", "AUTORIZADA", 0, "A", a, 1.0, CH),           # fora: não é venda (ou devolvida)
        (7, "2026-11-10", "AUTORIZADA", 1, "A", a, 1.0, CH_FILIAL),    # fora: filial
        (8, "2026-10-20", "AUTORIZADA", 1, "B", b, 9.0, CH),           # fora: antes de VALIDAR_DESDE
        (9, "2026-11-10", "AUTORIZADA", 1, "B", b, 12.0, CH),          # conferida à mão
    ])
    c.executemany("INSERT INTO pedidos_pdf VALUES (?, ?, ?, ?, ?, NULL)", [
        (10, 1, "2026-11-09", a, 100.0),
        (11, 1, "2026-11-09", a, 90.0), (11, 2, "2026-11-09", a, 95.0),   # vale a versão mais nova
        (12, 1, "2026-11-12", a, 93.0),           # depois da NF: não serve
        (13, 1, "2026-08-01", a, 92.0),           # mais de 45 dias antes: não serve
    ])
    c.execute("INSERT INTO conferencias_manuais (tipo, nf, motivo, marcada_em) VALUES ('pedido', 9, 'parcial', 'x')")
    c.commit()
    return c


def test_validador_de_pedidos(tmp_path):
    c = _banco(tmp_path)
    df = saude.pedidos_x_nf(c, date(2026, 10, 1), date(2026, 11, 30)).set_index("numero")
    assert sorted(df.index) == [2, 3, 4, 9]
    assert df.loc[2, "situacao"] == saude.PEDIDO_DIFERENTE
    assert df.loc[2, "candidatos"] == [11] and df.loc[2, "diferenca"] == -2.0    # 93 - 95 (versão 2)
    assert "R$ 95,00" in df.loc[2, "pedidos"]
    assert df.loc[3, "situacao"] == saude.PEDIDO_NAO_BAIXADO and df.loc[3, "candidatos"] == []
    assert df.loc[4, "situacao"] == saude.PEDIDO_DIFERENTE and df.loc[4, "candidatos"] == [11]  # pela raiz
    assert df.loc[9, "situacao"] == saude.PEDIDO_CONFERIDO


def test_pedido_baixando_de_novo_e_pedido_ja_usado(tmp_path):
    c = _banco(tmp_path)
    df = saude.pedidos_x_nf(c, date(2026, 11, 1), date(2026, 11, 30), rebaixando=[11]).set_index("numero")
    assert df.loc[2, "situacao"] == saude.PEDIDO_BAIXANDO
    # o pedido 10 já é da NF 1 (exato): não vira candidato da NF 2
    assert 10 not in df.loc[2, "candidatos"]
    # o PDF novo chegou e bate: a NF sai do validador
    c.execute("INSERT INTO pedidos_pdf VALUES (11, 3, '2026-11-09', '11222333000144', 93.0, NULL)")
    df2 = saude.pedidos_x_nf(c, date(2026, 11, 1), date(2026, 11, 30))
    assert 2 not in set(df2["numero"])


def test_marcar_conferido_aceita_pedido(tmp_path):
    c = _banco(tmp_path)
    saude.marcar_conferido(c, "pedido", [3], "pedido de amostra", "teste")
    assert 3 in saude.conferidos(c, "pedido")


def test_pedido_lido_sem_valor_e_relido(tmp_path):
    """13/11: pedido de duas páginas ficou sem valor (só a 1ª página era lida). Relido até ter valor."""
    from dashboard.utils import db
    from scripts import ler_pedidos as lp

    banco = tmp_path / "f.db"
    db.migrar_schema(banco, fazer_backup=False)
    pasta = tmp_path / "PEDIDOS"
    pasta.mkdir()
    for n in (7001, 7002):
        (pasta / f"pedido_{n}.pdf").write_bytes(b"%PDF-falso")
    cab = ("Pedido N° {n} Data: 03/11/2026\nCliente: 123 - CLIENTE\nCNPJ: 11.222.333/0001-44\n"
           "Forma de Pagamento: 001 - BOLETO\n")
    paginas = {"pedido_7001.pdf": cab.format(n=7001) + "Valor Total + IPI 100,00",
               "pedido_7002.pdf": cab.format(n=7002)}            # 1ª leitura: total não veio
    lidos = []

    def ler(caminho):
        nome = os.path.basename(caminho)
        lidos.append(nome)
        return paginas[nome]

    with db.get_connection(banco) as conn:
        assert lp.atualizar_pedidos(conn, pasta, ler)[0] == 2
        paginas["pedido_7002.pdf"] += "\nValor Total + IPI 2.500,00"   # agora com a última página
        lidos.clear()
        lp.atualizar_pedidos(conn, pasta, ler)
        assert lidos == ["pedido_7002.pdf"]                             # só o que estava sem valor
        assert conn.execute("SELECT valor_total FROM pedidos_pdf WHERE numero = 7002").fetchone()[0] == 2500.0
        lidos.clear()
        lp.atualizar_pedidos(conn, pasta, ler)
        assert lidos == []
