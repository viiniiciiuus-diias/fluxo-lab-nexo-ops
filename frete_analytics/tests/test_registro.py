"""Registro das cotações (Etapa 4, Fase 1) com banco temporário."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import registro  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = registro.conectar(tmp_path / "cotacoes.db")
    yield c
    c.close()


def test_fluxo_completo(conn):
    novas = registro.registrar_cotacao(conn, 351147, ["Kronos", "GAIVOTA", "tex", "Mistral"], ordem="004956",
                                       cidade="ALTAMIRA", uf="PA", volumes=75, peso_kg=675, valor_pedido=58169.09)
    assert novas == ["KRONOS", "GAIVOTA", "TEX", "MISTRAL"]
    aberta = registro.cotacoes(conn, abertas=True)[0]
    assert (aberta["pedidas"], aberta["aguardando"], aberta["responderam"]) == (4, 4, 0)

    registro.anotar(conn, 351147, "KRONOS", registro.RESPONDEU, valor=5089.19, prazo=21)
    registro.anotar(conn, 351147, "GAIVOTA", registro.RESPONDEU, valor=4100, prazo=19)
    registro.anotar(conn, 351147, "TEX", registro.SEM_RESPOSTA, valor=999, prazo=9)   # valor ignorado
    registro.anotar(conn, 351147, "MISTRAL", registro.NAO_COTEI)
    registro.escolher(conn, 351147, "Gaivota")

    assert registro.cotacoes(conn, abertas=True) == []
    fechada = registro.cotacoes(conn, abertas=False)[0]
    assert fechada["escolhida"] == "GAIVOTA" and fechada["fechada_em"]
    tex = next(p for p in registro.propostas(conn, 351147) if p["transportadora"] == "TEX")
    assert tex["valor"] is None and tex["prazo"] is None

    # historico_cotacoes: só quem respondeu, com o nome como na planilha
    assert registro.linhas_historico(conn, 351147) == [
        {"Pedido": 351147, "Transportadora": "Gaivota", "Valor Frete": 4100.0, "Prazo": 19, "Escolhida": "Sim"},
        {"Pedido": 351147, "Transportadora": "Kronos", "Valor Frete": 5089.19, "Prazo": 21, "Escolhida": "Não"},
    ]
    taxa = {r["transportadora"]: r for r in registro.taxa_de_resposta(conn)}
    assert taxa["TEX"]["nao_respondeu"] == 1 and taxa["MISTRAL"]["nao_cotei"] == 1


def test_regras_de_anotacao(conn):
    registro.registrar_cotacao(conn, 1, ["KRONOS", "TEX"])
    with pytest.raises(ValueError):
        registro.anotar(conn, 1, "KRONOS", registro.RESPONDEU, valor=None, prazo=5)     # sem valor
    with pytest.raises(ValueError):
        registro.anotar(conn, 1, "KRONOS", registro.RESPONDEU, valor=100, prazo=0)      # sem prazo
    with pytest.raises(ValueError):
        registro.anotar(conn, 1, "JATOBA", registro.RESPONDEU, valor=100, prazo=3)      # não foi pedida
    with pytest.raises(ValueError):
        registro.escolher(conn, 1, "TEX")                                              # ainda aguardando
    registro.anotar(conn, 1, "TEX", registro.RESPONDEU, valor=130, prazo=8)
    registro.escolher(conn, 1, "TEX")
    registro.anotar(conn, 1, "TEX", registro.SEM_RESPOSTA)          # mudou de ideia: deixa de ser escolhida
    assert not any(p["escolhida"] for p in registro.propostas(conn, 1))
    assert registro.cotacao(conn, 1)["escolhida"] is None             # e a cotação volta a ficar em aberto
    assert [c["pedido"] for c in registro.cotacoes(conn, abertas=True)] == [1]


def test_registrar_de_novo_nao_apaga_respostas(conn):
    registro.registrar_cotacao(conn, 2, ["KRONOS"])
    registro.anotar(conn, 2, "KRONOS", registro.RESPONDEU, valor=200, prazo=5)
    assert registro.registrar_cotacao(conn, 2, ["KRONOS", "JATOBA"]) == ["JATOBA"]
    kronos = next(p for p in registro.propostas(conn, 2) if p["transportadora"] == "KRONOS")
    assert kronos["valor"] == 200 and kronos["situacao"] == registro.RESPONDEU
    with pytest.raises(ValueError):
        registro.registrar_cotacao(conn, 3, [])


def test_editar_cotacao_guarda_o_antes_e_o_depois(conn):
    """23/11 (usuário): editar uma cotação já feita."""
    registro.registrar_cotacao(conn, 396124, ["KRONOS"], cidade="Campinas", uf="SP", volumes=5, peso_kg=45)
    mudou = registro.editar_cotacao(conn, 396124, volumes=7, cidade="campinas", uf="sp", tipo_envio="")
    assert mudou == {"volumes": (5, 7), "cidade": ("Campinas", "CAMPINAS")}
    c = registro.cotacao(conn, 396124)
    assert c["volumes"] == 7 and c["peso_kg"] == 7 * 9
    assert registro.editar_cotacao(conn, 396124, volumes=7) == {}            # nada mudou: nada anotado
    assert [(e["campo"], e["antes"], e["depois"]) for e in registro.edicoes(conn, 396124)] == [
        ("cidade", "Campinas", "CAMPINAS"), ("volumes", "5", "7")]      # mais nova primeiro
    with pytest.raises(ValueError):
        registro.editar_cotacao(conn, 396124, uf="SAO PAULO")
    with pytest.raises(ValueError):
        registro.editar_cotacao(conn, 1, volumes=1)
    assert not registro.ja_gravada(conn, 396124)


def test_custos_adicionais_lancar_anular_e_total(tmp_path):
    """24/11: taxas que a transportadora passa depois da cotação."""
    import pytest
    conn = registro.conectar(tmp_path / "c.db")
    registro.registrar_cotacao(conn, 500001, ["KRONOS", "TEX"])
    with pytest.raises(ValueError):
        registro.lancar_custo(conn, 500001, "", 10)
    with pytest.raises(ValueError):
        registro.lancar_custo(conn, 500001, "TDE", 0)
    with pytest.raises(ValueError):
        registro.lancar_custo(conn, 999, "TDE", 10)                  # sem cotação
    a = registro.lancar_custo(conn, 500001, "taxa de agendamento", 85.5, "kronos", "teste")
    registro.lancar_custo(conn, 500001, "TDE", "30")
    assert registro.total_custos(conn) == {500001: 115.5}
    registro.anular_custo(conn, a, "errei")
    assert registro.total_custos(conn) == {500001: 30.0}
    assert len(registro.custos(conn, 500001)) == 1 and len(registro.custos(conn, 500001, com_anulados=True)) == 2
    assert registro.custos(conn, 500001, com_anulados=True)[0]["transportadora"] == "KRONOS"


def test_excluir_transportadora_com_motivo(tmp_path):
    """24/11: tirar uma transportadora da cotação com motivo; nada é apagado e incluir de novo a devolve."""
    import pytest
    conn = registro.conectar(tmp_path / "c.db")
    registro.registrar_cotacao(conn, 500002, ["KRONOS", "TEX", "MISTRAL"])
    registro.anotar(conn, 500002, "KRONOS", registro.RESPONDEU, valor=100, prazo=5)
    with pytest.raises(ValueError, match="motivo"):
        registro.excluir_transportadora(conn, 500002, "TEX", " ")
    with pytest.raises(ValueError):
        registro.excluir_transportadora(conn, 500002, "JATOBA", "não está")
    registro.excluir_transportadora(conn, 500002, "tex", "não atende a cidade")
    assert [p["transportadora"] for p in registro.propostas(conn, 500002)] == ["KRONOS", "MISTRAL"]
    assert registro.excluidas(conn, 500002)[0]["motivo_exclusao"] == "não atende a cidade"
    c = next(x for x in registro.cotacoes(conn) if x["pedido"] == 500002)
    assert (c["pedidas"], c["aguardando"]) == (2, 1)
    assert "TEX" not in {r["transportadora"] for r in registro.taxa_de_resposta(conn)}
    with pytest.raises(ValueError):
        registro.anotar(conn, 500002, "TEX", registro.RESPONDEU, valor=1, prazo=1)   # excluída não recebe resposta
    assert registro.registrar_cotacao(conn, 500002, ["TEX"]) == ["TEX"]               # incluir de novo devolve
    assert [p["transportadora"] for p in registro.propostas(conn, 500002)] == ["KRONOS", "MISTRAL", "TEX"]
    assert conn.execute("SELECT COUNT(*) FROM propostas WHERE pedido = 500002").fetchone()[0] == 3


def test_sem_resposta_ha_2_horas_e_mensagem_de_cobranca(conn):
    """25/11: quem não respondeu em 2 h aparece para cobrar; uma mensagem por transportadora."""
    from datetime import datetime
    registro.registrar_cotacao(conn, 1001, ["Kronos", "TEX"], cidade="ALTAMIRA", uf="PA", volumes=10)
    registro.registrar_cotacao(conn, 1002, ["Kronos"], cidade="SANTOS", uf="SP", volumes=3)
    registro.registrar_cotacao(conn, 1003, ["Kronos"], cidade="X", uf="SP", volumes=1)
    conn.execute("UPDATE propostas SET atualizada_em = '2026-11-25T08:00:00'")
    conn.execute("UPDATE propostas SET atualizada_em = '2026-11-25T09:30:00' WHERE pedido = 1002")   # só 1,5 h
    conn.commit()
    registro.anotar(conn, 1001, "TEX", registro.RESPONDEU, valor=100, prazo=3)                    # respondeu
    registro.cancelar_cotacao(conn, 1003, "teste")                                                # cancelada
    agora = datetime(2026, 11, 25, 11, 0)
    r = registro.sem_resposta(conn, agora_=agora)
    assert [(x["pedido"], x["transportadora"], x["horas"]) for x in r] == [(1001, "KRONOS", 3.0)]
    r = registro.sem_resposta(conn, horas=1, agora_=agora)
    assert {x["pedido"] for x in r} == {1001, 1002}
    texto = registro.mensagem_cobranca("KRONOS", r)
    assert texto == ("Olá, Kronos! Ainda estou aguardando a cotação destes pedidos:\n"
                     "- Pedido 1001 · ALTAMIRA/PA · 10 vol\n- Pedido 1002 · SANTOS/SP · 3 vol\n"
                     "Consegue me passar o valor e o prazo? Obrigado!")
    assert "deste pedido:" in registro.mensagem_cobranca("KRONOS", r[:1])
    assert registro.mensagem_cobranca("TEX", r[:1]).startswith("Olá, TEX!")


def test_corrigir_valor_digitado_errado(conn):
    """26/11 (usuário, item 13): valor errado corrigido pelo sistema, com o antes/depois e o motivo guardados."""
    registro.registrar_cotacao(conn, 400001, ["KRONOS", "TEX"], cidade="SANTOS", uf="SP", volumes=4)
    registro.anotar(conn, 400001, "KRONOS", registro.RESPONDEU, valor=1850, prazo=3)
    mudou = registro.corrigir_valor(conn, 400001, "kronos", "185.00", motivo="vírgula no lugar errado", por="usuario.teste")
    assert mudou == {"valor KRONOS": (1850.0, 185.0)}
    kronos = next(p for p in registro.propostas(conn, 400001) if p["transportadora"] == "KRONOS")
    assert (kronos["valor"], kronos["prazo"]) == (185.0, 3)                  # prazo vazio = continua o mesmo
    e = registro.edicoes(conn, 400001)[0]
    assert e["campo"] == "valor KRONOS" and e["antes"] == "1850.0" and "vírgula" in e["depois"] and "usuario.teste" in e["depois"]
    assert registro.corrigir_valor(conn, 400001, "KRONOS", 185) == {}       # igual: nada muda
    assert registro.corrigir_valor(conn, 400001, "KRONOS", 190, prazo=4) == {"valor KRONOS": (185.0, 190.0),
                                                                            "prazo KRONOS": (3, 4)}
    for args in (("TEX", 100), ("KRONOS", 0), ("KRONOS", None), ("MISTRAL", 100)):
        with pytest.raises(ValueError):                                     # TEX não respondeu; zero; vazio; fora
            registro.corrigir_valor(conn, 400001, *args)


def test_trocar_numero_do_pedido_da_cotacao(conn):
    """27/11 (usuário): cotação registrada com o pedido errado passa inteira para o número certo, com histórico."""
    registro.registrar_cotacao(conn, 400001, ["KRONOS", "TEX"], cidade="SANTOS", uf="SP", volumes=4)
    registro.anotar(conn, 400001, "KRONOS", registro.RESPONDEU, valor=185, prazo=3)
    registro.lancar_custo(conn, 400001, "taxa de agendamento", 30, "KRONOS", "usuario.teste")
    registro.editar_cotacao(conn, 400001, volumes=5)
    assert registro.trocar_pedido(conn, 400001, " 400010 ", "digitei errado", "usuario.teste") is False
    assert registro.cotacao(conn, 400001) is None and registro.cotacao(conn, 400010)["volumes"] == 5
    assert {p["transportadora"] for p in registro.propostas(conn, 400010)} == {"KRONOS", "TEX"}
    assert registro.total_custos(conn).get(400010) == 30
    hist = registro.edicoes(conn, 400010)
    assert hist[0]["campo"] == "pedido" and hist[0]["antes"] == "400001" and "digitei errado" in hist[0]["depois"]
    assert any(h["campo"] == "volumes" for h in hist)                      # o histórico antigo veio junto
    registro.registrar_cotacao(conn, 400020, ["TEX"])
    for antigo, novo in ((400010, 400020), (400010, 400010), (400010, "abc"), (999, 400030)):
        with pytest.raises(ValueError):                                     # já tem cotação, igual, texto, sem cotação
            registro.trocar_pedido(conn, antigo, novo)


def test_escolhida_antes_da_nf_com_historico(conn):
    """15/12 (usuário): marcar a transportadora escolhida nas cotadas sem NF; cada troca fica no histórico."""
    registro.registrar_cotacao(conn, 9001, ["KRONOS", "GAIVOTA", "TEX"], cidade="CIDADE", uf="MG", volumes=26)
    registro.anotar(conn, 9001, "KRONOS", registro.RESPONDEU, valor=775, prazo=9)
    registro.anotar(conn, 9001, "GAIVOTA", registro.RESPONDEU, valor=822.68, prazo=3)
    with pytest.raises(ValueError):
        registro.escolher(conn, 9001, "TEX")                       # ainda aguardando: não dá para escolher
    registro.escolher(conn, 9001, "kronos")
    registro.escolher(conn, 9001, "KRONOS")                         # mesma: não repete no histórico
    registro.escolher(conn, 9001, "GAIVOTA")
    assert registro.cotacao(conn, 9001)["escolhida"] == "GAIVOTA"
    assert [p["transportadora"] for p in registro.propostas(conn, 9001) if p["escolhida"]] == ["GAIVOTA"]
    registro.desfazer_escolha(conn, 9001)
    assert registro.cotacao(conn, 9001)["escolhida"] is None
    hist = [(r["campo"], r["antes"], r["depois"]) for r in conn.execute(
        "SELECT campo, antes, depois FROM cotacao_edicoes WHERE pedido = 9001 ORDER BY id")]
    assert hist == [("escolhida", None, "KRONOS"), ("escolhida", "KRONOS", "GAIVOTA"), ("escolhida", "GAIVOTA", None)]
    # a planilha continua pela transportadora da NF: a marca não vira "Sim" no historico_cotacoes
    registro.escolher(conn, 9001, "KRONOS")
    linhas = registro.linhas_historico(conn, 9001, escolhida_curta="GAIVOTA")
    assert {l["Transportadora"].upper(): l["Escolhida"] for l in linhas} == {"KRONOS": "Não", "GAIVOTA": "Sim"}
