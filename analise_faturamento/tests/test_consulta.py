"""Consulta de pedido ou NF (24/11). Dados sintéticos."""
from dashboard.utils import consulta
from dashboard.utils.db import get_connection

A = "11222333000144"


def _ch(n):
    return f"352611{consulta.CNPJ_MATRIZ}55001{n:09d}1{n:08d}0"[:44]


def _dados(conn):
    conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                 "cnpj_cliente, valor_total, condicao_codigo, condicao_descricao, lido_em) "
                 "VALUES ('pedido_400001.pdf', 1, 1, 400001, 1, '2026-11-18', 'CLIENTE A', ?, 100.0, '001', "
                 "'30 DIAS', 'x')", (A,))
    conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                 "cnpj_cliente, valor_total, lido_em) VALUES ('pedido_400002.pdf', 1, 1, 400002, 1, '2026-11-18', "
                 "'CLIENTE A', ?, 55.0, 'x')", (A,))
    conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (281001, '2026-11-18T09:00', 1)")
    conn.execute("INSERT INTO notas (numero, chave_nfe, data, destinatario, documento_destinatario, valor_total, "
                 "status, imported_at) VALUES ('281001', ?, '2026-11-19T10:00:00-03:00', 'CLIENTE A', ?, 100.0, "
                 "'AUTORIZADA', 'x')", (_ch(281001), A))
    conn.commit()


def _texto(_caminho):
    return "Vendedor : (000016) ANA TESTE\nTransportadora : (000026) TEX TRANSPORTES\nCidade : SANTOS/SP CEP : 1"


def test_pedido_faturado_e_nf_com_o_pedido(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        r = consulta.buscar(conn, "400001", ler_texto=_texto)
        assert r["como_achou"] == "pedido" and [n["numero"] for n in r["nfs"]] == [281001]
        assert r["pedido"]["vendedor"] == "ANA TESTE" and r["pedido"]["transportadora_pedido"] == "TEX TRANSPORTES"
        assert r["nfs"][0]["data"][:10] == "2026-11-19" and r["vinculo"].startswith("regra")
        # 281001 foi colado por engano na fila (ignorado): é só NF, com o pedido 400001
        r = consulta.buscar(conn, "281001", ler_texto=_texto)
        assert r["como_achou"] == "nf" and r["pedido"]["numero"] == 400001


def test_pedido_sem_nf_marcado_a_mao_e_inexistente(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        r = consulta.buscar(conn, "400002", ler_texto=_texto)
        assert r["como_achou"] == "pedido" and r["nfs"] == []
        conn.execute("INSERT INTO pedidos_encerrados (numero, motivo, nf, marcado_em) "
                     "VALUES (400002, 'faturado na NF 281001 (marcado à mão)', 281001, 'x')")
        conn.commit()
        r = consulta.buscar(conn, "400002", ler_texto=_texto)
        assert [n["numero"] for n in r["nfs"]] == [281001] and "marcado" in r["vinculo"]
        assert consulta.buscar(conn, "999999")["como_achou"] is None
        assert consulta.buscar(conn, "000281001", ler_texto=_texto)["como_achou"] == "nf"


def test_media_diaria_ou_mensal():
    """Card de média da página Vendas (24/11): um mês -> por dia com faturamento; vários -> por mês."""
    import pandas as pd

    from dashboard.utils.operation_pages import media_do_periodo

    docs = pd.DataFrame({"data": pd.to_datetime(["2026-10-05", "2026-10-05", "2026-10-06", "2026-11-03"]),
                         "valor_liquido": [100.0, 50.0, 30.0, 120.0]})
    assert media_do_periodo(docs.iloc[:3], "dia") == (90.0, "por dia · 2 dia(s) com faturamento")
    assert media_do_periodo(docs, "mes") == (150.0, "por mês · 2 mês(es) com faturamento")


def test_pedido_de_transportadora():
    r = {"pedido": {"transportadora_pedido": None}, "nfs": [{"transportadora": "KRONOS TRANSPORTES"}]}
    assert consulta.vai_por_transportadora(r)
    r = {"pedido": {"transportadora_pedido": "NOSSO CARRO"}, "nfs": []}
    assert not consulta.vai_por_transportadora(r)
    assert not consulta.vai_por_transportadora({"pedido": {}, "nfs": [{"transportadora": None}]})


def test_link_de_rastreio():
    assert consulta.rastreio("TTEX TRANSPORTES E LOGISTICA LTDA")[0] == "TEX"
    assert consulta.rastreio("J.C. LIMA & CIA LTDA")[0] == "Gaivota"
    assert consulta.rastreio("KRONOS TRANSPORTES")[1].startswith("https://")
    assert consulta.rastreio("CORREIOS") is None and consulta.rastreio(None) is None
    # 25/11: nomes como vêm no XML
    assert [consulta.rastreio(n)[0] for n in ("RODOMAX TRANSPORTES E ENCOMENDAS LTDA", "ROTAX LOGISTICA LTDA",
                                              "JATOBA TRANSPORTE LTDA")] == ["Rodomax", "Rotax", "Jatoba"]
