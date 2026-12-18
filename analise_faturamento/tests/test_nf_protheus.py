"""NF do pedido lida da lista de Pedidos de Venda do Protheus pelo robô (24/11). Dados sintéticos."""
from contextlib import closing
from datetime import date, datetime

import pytest

from dashboard.utils import consulta, nf_protheus as nfp, saude, separacao as sep
from dashboard.utils.db import get_connection
from scripts import robo_pedidos as robo

CAB = ["", "Status", "Numero", "Cliente", "Nota Fiscal", "Série"]
A = "11222333000144"


def _ch(n, cnpj="11444777000161"):
    return f"3526{11}{cnpj}55001{n:09d}1{n:08d}0"[:44]


@pytest.mark.parametrize("cab,linha,esperado", [
    (CAB, ["", "", "000396626", "X", "000281458", "1"], (True, 281458, "1")),
    (CAB, ["", "", "000396626", "X", "", ""], (True, None, "")),
    (CAB, ["", "", "000396626", "X", "000000000", "1"], (True, None, "")),
    (["Numero", "NOTA FISCAL"], ["1", "281458"], (True, 281458, "")),
    (["Numero", "Nota"], ["1", "281458"], (True, 281458, "")),
    (["Numero", "Cliente"], ["1", "X"], (False, None, "")),
    (["Numero", "Tipo Nota"], ["1", "N"], (False, None, "")),
])
def test_ler_nf_da_linha(cab, linha, esperado):
    assert nfp.ler_nf(cab, linha) == esperado


def test_registrar_so_grava_quando_muda(banco):
    with closing(get_connection(banco)) as conn:
        assert nfp.registrar(conn, 10, None, quando="2026-11-24T09:00:00")
        assert not nfp.registrar(conn, 10, None, quando="2026-11-24T09:30:00")      # igual: só conferido_em
        assert nfp.registrar(conn, 10, 281458, "1", quando="2026-11-24T10:00:00")
        assert conn.execute("SELECT COUNT(*) FROM pedidos_nf_protheus").fetchone()[0] == 2
        assert nfp.nf_dos_pedidos(conn) == {10: 281458}
        lido = nfp.leituras(conn).iloc[0]
        assert lido["lido_em"] == lido["conferido_em"] == "2026-11-24T10:00:00"


def test_a_conferir(banco):
    agora = datetime(2026, 11, 24, 12, 0)
    with closing(get_connection(banco)) as conn:
        for n, quando, ign in [(1, "2026-11-24T08:00:00", 0), (2, "2026-11-23T08:00:00", 0),
                               (3, "2026-10-01T08:00:00", 0),     # velho demais
                               (4, "2026-11-24T08:00:00", 1),     # ignorado
                               (5, "2026-11-24T07:00:00", 0),     # já tem NF pelo Protheus
                               (6, "2026-11-24T07:00:00", 0),     # lido há 10 min
                               (7, "2026-11-24T07:00:00", 0),     # NF pela regra do sistema
                               (8, "2026-11-24T06:00:00", 0)]:    # lido há 1 h, ainda sem NF
            conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (?, ?, ?)", (n, quando, ign))
        conn.commit()
        nfp.registrar(conn, 5, 281000, quando="2026-11-24T09:00:00")
        nfp.registrar(conn, 6, None, quando="2026-11-24T11:50:00")
        nfp.registrar(conn, 8, None, quando="2026-11-24T11:00:00")
        assert nfp.a_conferir(conn, ja_com_nf={7}, agora=agora) == [1, 8, 2]          # os mais novos primeiro
        assert nfp.a_conferir(conn, ja_com_nf={7}, agora=agora, limite=1) == [1]


def _base(conn):
    """Pedido 101 e 102: mesmo cliente, mesmo valor. A regra liga a NF 281001 ao 101 (o mais antigo
    disponível) e deixa 281002 empatada; o Protheus diz que 281001 é do 102."""
    for n in (101, 102):
        conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em) VALUES (?, '2026-11-20T09:00:00')", (n,))
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                     "cnpj_cliente, valor_total, lido_em) VALUES (?, 1, 1, ?, 1, '2026-11-20', 'CLIENTE', ?, 100.0, 'x')",
                     (f"pedido_{n}.pdf", n, A))
    conn.execute("INSERT INTO notas (numero, chave_nfe, data, documento_destinatario, destinatario, valor_total, "
                 "status, imported_at) VALUES ('281001', ?, '2026-11-21', ?, 'CLIENTE', 100.0, 'AUTORIZADA', 'x')",
                 (_ch(281001), A))
    conn.commit()


def test_protheus_vale_mais_que_a_regra(banco):
    with closing(get_connection(banco)) as conn:
        _base(conn)
        q = sep.quadro(conn, date(2026, 11, 24)).set_index("pedido")
        assert q.loc[101, "nf"] == 281001                    # só a regra: o primeiro pedido pega a NF
        nfp.registrar(conn, 102, 281001, "1")
        nfp.registrar(conn, 103, 999999, "1")               # NF ainda não importada: não conta
        q = sep.quadro(conn, date(2026, 11, 24)).set_index("pedido")
        assert q.loc[102, "nf"] == 281001 and q.loc[102, "situacao"] == sep.FATURADO
        assert q.loc[101, "situacao"] != sep.FATURADO
        mapa, origem = consulta.vinculos(conn)
        assert mapa[281001] == 102 and "Protheus" in origem[281001]
        assert 999999 not in mapa
        assert nfp.validas(conn, sep.CNPJ_MATRIZ) == {102: (281001, "2026-11-21")}


def test_pedidos_x_nf_aceita_o_protheus(banco):
    """Pedido alterado (valor diferente da NF): a regra não liga, o Protheus liga."""
    with closing(get_connection(banco)) as conn:
        _base(conn)
        conn.execute("UPDATE pedidos_pdf SET valor_total = 93.0")
        # v_frete_nf (venda = 1) depende dos itens da nota: no teste vira uma tabela simples
        conn.execute("DROP VIEW v_frete_nf")
        conn.execute("CREATE TABLE v_frete_nf AS SELECT CAST(numero AS INTEGER) AS numero, data, status, 1 AS venda, "
                     "destinatario, documento_destinatario, valor_total, chave_nfe FROM notas")
        conn.commit()
        antes = saude.pedidos_x_nf(conn, date(2026, 11, 1), date(2026, 11, 30))
        assert 281001 in set(antes["numero"])
        nfp.registrar(conn, 101, 281001)
        depois = saude.pedidos_x_nf(conn, date(2026, 11, 1), date(2026, 11, 30))
        assert 281001 not in set(depois["numero"])


def test_robo_guarda_a_nf_lida(banco, monkeypatch):
    monkeypatch.setattr(robo, "get_connection", lambda: get_connection(banco))
    r = {"cabecalho": CAB, "linha": ["", "", "000396626", "X", "000281458", "1"]}
    assert robo.guardar_nf(r, 900626, simular=True) == "NF 281458 série 1"
    with closing(get_connection(banco)) as conn:
        assert nfp.nf_dos_pedidos(conn) == {}                    # simulação não grava
    assert robo.guardar_nf(r, 900626) == "NF 281458 série 1"
    assert robo.guardar_nf({"cabecalho": ["Numero"], "linha": ["1"]}, 1).startswith("lista sem a coluna")
    with closing(get_connection(banco)) as conn:
        assert nfp.nf_dos_pedidos(conn) == {900626: 281458}


def test_nf_cancelada_do_pedido(banco):
    """10/12 (usuário: pedido 900341, NF cancelada e sem entrega): a ficha avisa quando a NF do Protheus foi cancelada."""
    with closing(get_connection(banco)) as conn:
        _base(conn)
        nfp.registrar(conn, 102, 281001, "1")
        assert nfp.nf_cancelada(conn, 102) is None                   # NF autorizada
        conn.execute("UPDATE notas SET status = 'CANCELADA' WHERE CAST(numero AS INTEGER) = 281001")
        assert nfp.nf_cancelada(conn, 102) == 281001
        q = sep.quadro(conn, date(2026, 11, 24)).set_index("pedido")
        assert q.loc[102, "situacao"] != sep.FATURADO                # volta para a lista: dá para cancelar
        sep.cancelar_pedido(conn, 102, "NF cancelada, sem entrega")
        assert sep.quadro(conn, date(2026, 11, 24)).set_index("pedido").loc[102, "situacao"] == sep.ENCERRADO
        assert nfp.nf_cancelada(conn, 999) is None


def test_nf_inutilizada_conta_como_cancelada(banco):
    """10/12 (usuário): às vezes o cancelamento sai como inutilização: NF sem nota e dentro de uma inutilização da matriz."""
    with closing(get_connection(banco)) as conn:
        _base(conn)
        nfp.registrar(conn, 102, 281700, "1")                       # NF que não existe como nota
        assert nfp.nf_sem_efeito(conn, 102) is None                  # sem inutilização: só não importada ainda
        conn.execute("INSERT INTO inutilizacoes (cnpj, modelo, serie, ano, n_ini, n_fin, data, cstat, arquivo, importado_em) "
                     "VALUES ('11444777000161', '55', '1', '26', 281699, 281701, '2026-12-01', '102', 'INUT.xml', '2026-12-01')")
        assert nfp.nf_sem_efeito(conn, 102) == (281700, "inutilizada") and nfp.nf_cancelada(conn, 102) == 281700
        nfp.registrar(conn, 102, 281001, "1")                       # leitura nova com NF autorizada: vale a nova
        assert nfp.nf_sem_efeito(conn, 102) is None
