"""Leitura das mensagens do grupo de separação (24/11). Os 4 exemplos reais mandados pelo usuário."""
from datetime import date, time

from dashboard.utils.mensagem_separacao import ler_mensagens

M1 = """Pedido 400193/Ordem 005137 mkt
Nosso carro 
1 cx 02 
1 vol 
Maria Teste 23/11/2026"""

M2 = """Pedido:394627/Ordem:005121
Nosso carro 
1 cx n4r
1 cx n2
2 cx n3
4 vol.
12:30-12:40
19/11/2026
JOANA"""

M3 = """Pedido mkt:
394164 
18/11/2026
JOANA"""

M4 = """Pedido 375338/Ordem 005033
Funcionario  
1 vol 
Maria Teste 12/11/2026"""


def test_quatro_formatos():
    a, = ler_mensagens(M1)
    assert (a["pedido"], a["ordem"], a["tipo"], a["envio"]) == (400193, "005137", "MARKETING", "NOSSO CARRO")
    assert (a["caixas"], a["volumes"], a["dia"], a["separador"]) == ([(1, "CX 2")], 1, date(2026, 11, 23),
                                                                    "Maria Teste")
    b, = ler_mensagens(M2)
    assert (b["pedido"], b["ordem"], b["tipo"], b["envio"]) == (394627, "005121", None, "NOSSO CARRO")
    assert b["caixas"] == [(1, "CX 4R"), (1, "CX 2"), (2, "CX 3")] and b["volumes"] == 4
    assert (b["inicio"], b["fim"], b["dia"], b["separador"]) == (time(12, 30), time(12, 40), date(2026, 11, 19),
                                                                 "Joana")
    c, = ler_mensagens(M3)
    assert (c["pedido"], c["tipo"], c["dia"], c["separador"], c["volumes"]) == (394164, "MARKETING",
                                                                                 date(2026, 11, 18), "Joana", None)
    d, = ler_mensagens(M4)
    assert (d["pedido"], d["ordem"], d["tipo"], d["envio"], d["volumes"], d["separador"]) == (
        375338, "005033", "FUNCIONARIO", None, 1, "Maria Teste")


def test_varias_coladas_juntas_e_sem_pedido():
    r = ler_mensagens(M1 + "\n" + M2 + "\n\n" + M4)
    assert [x["pedido"] for x in r] == [400193, 394627, 375338]
    assert ler_mensagens("bom dia pessoal") == []
    e, = ler_mensagens("Pedido 400999/Ordem 1\nTransportadora\n49 CXS - N°03\nTOTAL DE VOLS:49")
    assert (e["envio"], e["caixas"], e["volumes"], e["dia"]) == ("TRANSPORTADORA", [(49, "CX 3")], 49, None)
    assert any("sem data" in a for a in e["avisos"])


def test_registrar_mensagem_grava_separacao_e_fila(banco):
    from datetime import datetime

    from dashboard.utils import separacao as sep
    from dashboard.utils.db import get_connection

    agora = datetime(2026, 11, 24, 15, 0)
    with get_connection(banco) as conn:
        b, = ler_mensagens(M2)                    # com horário
        txt = sep.registrar_mensagem(conn, b, "teste", agora=agora)
        assert "12:30 às 12:40" in txt and "entrou na Fila" in txt
        a, = ler_mensagens(M1)                    # sem horário, de ontem: 12:00 do dia da mensagem
        sep.registrar_mensagem(conn, a, "teste", agora=agora)
        ev = sep.eventos(conn)
        assert ev[394627][sep.INICIO]["quando"] == "2026-11-19T12:30:00" and ev[394627][sep.FIM]["quando"].endswith("12:40:00")
        assert ev[400193][sep.FIM]["quando"] == "2026-11-23T12:00:00" and sep.INICIO not in ev[400193]
        assert conn.execute("SELECT tipo_envio FROM fila_pedidos WHERE numero = 400193").fetchone()[0] == "MARKETING"
        msg = sep.mensagens(conn)
        assert msg[394627]["caixas"] == "1 CX 4R, 1 CX 2, 2 CX 3" and msg[400193]["separador"] == "Maria Teste"
        # colar de novo o mesmo pedido: vale a última, a anterior fica desfeita (não apaga)
        sep.registrar_mensagem(conn, a, "teste", agora=agora)
        assert tuple(conn.execute("SELECT COUNT(*), SUM(desfeito_em IS NULL) FROM separacao_mensagens "
                            "WHERE numero = 400193").fetchone()) == (2, 1)
        q = sep.quadro(conn, agora.date()).set_index("pedido")
        assert q.loc[394627, "situacao"] == sep.SEPARADO
        sep.entregar_agora(conn, [394627], "teste", agora=agora)       # "Liberado para faturamento"
        assert sep.quadro(conn, agora.date()).set_index("pedido").loc[394627, "situacao"] == sep.NO_FATURAMENTO


def test_condicao_de_pagamento_e_boleto(banco):
    from dashboard.utils import separacao as sep
    from dashboard.utils.db import get_connection

    with get_connection(banco) as conn:
        for n, cod, desc in [(1, "145", "40 DDL"), (2, "035", "LINK PGTO 3X"), (3, "038", "BONIFICACAO"), (4, None, None)]:
            conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, condicao_codigo, "
                         "condicao_descricao, lido_em) VALUES (?, 1, 1, ?, 1, ?, ?, 'x')", (f"p{n}.pdf", n, cod, desc))
        conn.commit()
        r = sep.condicoes_dos_pedidos(conn, {"038"})
    assert r[1] == ("145 - 40 DDL", True) and r[2][1] is False and r[3][1] is False and r[4] == ("", None)


def test_canhoto_na_pasta_comum(banco, tmp_path, monkeypatch):
    """24/11: canhoto enviado pelo Faturar vai para a mesma pasta do Saídas do dia; nunca sobrescreve."""
    import pytest

    from dashboard.utils import canhotos, consulta
    monkeypatch.setattr(consulta, "DB_FRETE", tmp_path / "sem_frete.db")   # portfólio: não depende do banco de fretes
    from dashboard.utils.db import get_connection

    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    (pasta / "CANHOTO 000281400.jpg").write_bytes(b"\xff\xd8\xff antigo")     # enviado pelo Saídas do dia
    with get_connection(banco) as conn:
        with pytest.raises(ValueError):
            canhotos.salvar(conn, 281401, b"texto qualquer", "teste", pasta)
        d1 = canhotos.salvar(conn, 281401, b"%PDF-1.4 x", "teste", pasta)
        d2 = canhotos.salvar(conn, 281401, b"\x89PNG x", "teste", pasta)
        assert (d1.name, d2.name) == ("NF 281401 - NOSSO CARRO.pdf", "NF 281401 - NOSSO CARRO_v2.png")   # 02/12: nome novo (sem transportadora)
        assert conn.execute("SELECT COUNT(*) FROM canhotos_recebidos WHERE nf = 281401").fetchone()[0] == 2
    achados = canhotos.na_pasta(pasta, segundos=0)
    assert set(achados) == {281400, 281401} and achados[281401].endswith("_v2.png")


def test_aviso_de_backup(tmp_path, monkeypatch):
    """24/11: Saúde dos dados avisa sem backup ou com o último há mais de 7 dias."""
    import os
    import time

    from dashboard.utils import pendencias as p

    pasta = tmp_path / "SISTEMA (BACKUP)"
    monkeypatch.setenv("FATURAMENTO_BACKUP", str(pasta))
    assert p.ultimo_backup() == (None, None) and p.backup_atrasado({"backup": (None, None)})   # pasta ainda não existe
    pasta.mkdir()
    arq = pasta / "backup_semanal_20261124_150000.rar"
    arq.write_bytes(b"x")
    assert not p.backup_atrasado({"backup": p.ultimo_backup()})
    velho = time.time() - 9 * 86400
    os.utime(arq, (velho, velho))
    assert p.backup_atrasado({"backup": p.ultimo_backup()})
    assert not p.backup_atrasado({"backup": None})        # rede fora do ar não acusa
