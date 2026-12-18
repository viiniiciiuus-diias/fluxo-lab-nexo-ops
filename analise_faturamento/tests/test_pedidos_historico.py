"""16/12: pedidos antigos do grupo, baixados fora da fila do dia (números fictícios)."""

from contextlib import closing

import pytest

from dashboard.utils import fila_pedidos as fila
from dashboard.utils import pedidos_historico as ph
from dashboard.utils.db import get_connection

TEXTO = """### B2B (3)
Pedido B2B liberado: 001234
Pedido B2B liberado: 200001
Pedido B2B liberado: 200002
### Influencer (2)
Pedido influencer liberado: 200003
Pedido influencer liberado: 200004
"""


def test_numero_com_seis_digitos():
    assert ph.numero_protheus(1717) == "001717"
    assert ph.numero_protheus("426561") == "426561"


def test_carrega_so_o_que_falta_e_nao_repete(banco):
    with closing(get_connection(banco)) as conn:
        fila.adicionar(conn, fila.extrair_pedidos("Pedido B2B liberado: 200002"))   # já na fila do dia
        pedidos = fila.extrair_pedidos(TEXTO)
        with pytest.raises(ValueError):
            ph.carregar(conn, pedidos, None, "teste")                              # sem a pasta não carrega
        r = ph.carregar(conn, pedidos, ["pedido_200001.pdf"], "teste")
        assert sorted(r["novos"]) == [1234, 200003, 200004]
        assert r["com_pdf"] == [200001] and r["na_fila"] == [200002]
        assert sorted(fila.pedidos_influencer(conn)) == [200003, 200004]
        again = ph.carregar(conn, pedidos, ["pedido_200001.pdf"], "teste")
        assert again["novos"] == [] and sorted(again["ja_no_historico"]) == [1234, 200003, 200004]
        # o histórico não entra na fila do dia
        assert {r[0] for r in conn.execute("SELECT numero FROM fila_pedidos")} == {200002}


def test_pendentes_tentativas_e_resumo(banco):
    with closing(get_connection(banco)) as conn:
        ph.carregar(conn, fila.extrair_pedidos(TEXTO), [], "teste")
        assert ph.pendentes(conn, []) == [200004, 200003, 200002, 200001, 1234]        # mais novos primeiro
        assert ph.pendentes(conn, [], limite=2) == [200004, 200003]
        assert ph.pendentes(conn, None) == []                                          # pasta fora: nada
        for _ in range(ph.MAX_TENTATIVAS):
            ph.registrar_tentativa(conn, 200004, "não apareceu na pesquisa")
        ph.registrar_tentativa(conn, 200003)
        nomes = ["pedido_200003.pdf", "pedido_1234_v2.pdf"]
        assert ph.pendentes(conn, nomes) == [200002, 200001]
        fila.adicionar(conn, fila.extrair_pedidos("Pedido B2B liberado: 200002"))      # entrou na fila: sai daqui
        assert ph.pendentes(conn, nomes) == [200001]
        assert ph.resumo(conn, nomes) == {"total": 5, "baixados": 2, "desistidos": 1, "pendentes": 2}


def test_robo_baixa_historico_e_pedido_liberado_entra_na_frente(banco, monkeypatch, tmp_path):
    """Usuário (16/12): pedido da Liberação de pedidos (sinal "baixar agora") passa na frente dos antigos."""
    from scripts import robo_pedidos as robo

    with closing(get_connection(banco)) as conn:
        ph.carregar(conn, fila.extrair_pedidos(TEXTO), [], "teste")
    monkeypatch.setattr(robo, "get_connection", lambda: get_connection(banco))
    monkeypatch.setattr(robo, "log", lambda m: None)
    monkeypatch.setattr(robo, "tela_pronta", lambda page: (True, ""))
    for nome in ("SINAL_AGORA", "SINAL_PARAR", "SINAL_TAREFA"):
        monkeypatch.setattr(robo, nome, tmp_path / f"{nome}.flag")
    fila_do_dia = []
    monkeypatch.setattr(robo, "pendentes_do_dia", lambda: [fila_do_dia.pop()] if fila_do_dia else [])
    baixados = []

    def baixar(page, n, simular=False):
        if n == 200003:
            raise robo.TelaInesperada("não apareceu")
        baixados.append(n)
        if n == 200004:                                    # liberaram um pedido enquanto baixava o 1º antigo
            fila_do_dia.append(426999)
            robo.SINAL_AGORA.touch()
        if n == 200002:
            robo.SINAL_PARAR.touch()                       # desligar: para o histórico
        return "ok"

    monkeypatch.setattr(robo, "baixar_pedido", baixar)
    r = robo.baixar_historico(None, [200004, 200003, 200002, 200001])
    assert baixados == [200004, 426999, 200002]            # o liberado antes do próximo antigo; parou no desligar
    assert r == {"historico_ok": 2, "historico_erros": 1, "fila_ok": 1, "fila_erros": 0}
    assert not robo.SINAL_AGORA.exists()
    with closing(get_connection(banco)) as conn:
        t = dict(conn.execute("SELECT numero, tentativas FROM pedidos_historico"))
        baixado = {r[0] for r in conn.execute("SELECT numero FROM pedidos_historico WHERE baixado_em IS NOT NULL")}
    assert t[200003] == 1 and baixado == {200004, 200002}
