"""Pedidos sem NF e separação pela logística (23/11). Dados sintéticos."""
from datetime import date, datetime

import pandas as pd
import pytest

from dashboard.utils import separacao as sep
from dashboard.utils.db import get_connection

A, A_FILIAL, B = "11222333000144", "11222333000225", "55666777000188"


def _ch(n, cnpj="11444777000161"):
    return f"3526{11}{cnpj}55001{n:09d}1{n:08d}0"[:44]


def _dados(conn):
    fila = [(101, "2026-11-13T09:00:00"),   # sexta: NF exata
            (102, "2026-11-13T09:00:00"),   # sexta: sem NF
            (103, "2026-11-19T10:00:00"),   # quinta: sem NF
            (104, "2026-11-17T10:00:00"),   # NF com o CNPJ de outra filial do cliente
            (105, "2026-11-10T10:00:00"),   # encerrado à mão
            (106, "2026-11-10T10:00:00")]   # ignorado na fila: não entra
    for n, quando in fila:
        conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (?, ?, ?)",
                     (n, quando, int(n == 106)))
    for n, data, cnpj, valor in [(101, "2026-11-13", A, 100.0), (102, "2026-11-13", B, 50.0),
                                 (103, "2026-11-19", A, 70.0), (104, "2026-11-17", A, 80.0),
                                 (105, "2026-11-10", B, 10.0)]:
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                     "cnpj_cliente, valor_total, lido_em) VALUES (?, 1, 1, ?, 1, ?, 'CLIENTE', ?, ?, 'x')",
                     (f"pedido_{n}.pdf", n, data, cnpj, valor))
    for nf, data, doc, valor, status in [(281001, "2026-11-14", A, 100.0, "AUTORIZADA"),
                                         (281002, "2026-11-18", A_FILIAL, 80.0, "AUTORIZADA"),
                                         (281003, "2026-11-20", B, 50.0, "CANCELADA"),   # cancelada não vale
                                         (281004, "2026-11-12", A, 70.0, "AUTORIZADA")]:  # antes do pedido 103
        conn.execute("INSERT INTO notas (numero, chave_nfe, data, documento_destinatario, valor_total, status, "
                     "imported_at) VALUES (?, ?, ?, ?, ?, ?, 'x')", (str(nf), _ch(nf), data, doc, valor, status))
    conn.commit()


def test_dias_uteis_sem_fim_de_semana():
    assert sep.dias_uteis("2026-11-13T09:00:00", date(2026, 11, 16)) == 1     # sexta -> segunda
    assert sep.dias_uteis("2026-11-16", date(2026, 11, 16)) == 0
    assert sep.dias_uteis("2026-11-10", date(2026, 11, 17)) == 5


def test_quadro_acha_nf_e_aponta_parados(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        sep.encerrar(conn, 105, "pedido cancelado no Protheus", por="teste")
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
    assert 106 not in q.index
    assert q.loc[101, "situacao"] == sep.FATURADO and q.loc[101, "nf"] == 281001
    assert q.loc[104, "situacao"] == sep.FATURADO and q.loc[104, "nf"] == 281002       # pela raiz
    assert q.loc[105, "situacao"] == sep.ENCERRADO
    assert q.loc[102, "situacao"] == sep.AGUARDANDO and q.loc[102, "dias_uteis"] == 6
    assert q.loc[103, "dias_uteis"] == 2                                                # qui -> seg
    parados = sep.parados(q.reset_index(), 2)
    assert list(parados["pedido"]) == [102, 103]
    assert list(sep.parados(q.reset_index(), 3)["pedido"]) == [102]
    assert sep.DIAS_ALERTA == 5


def test_etapas_da_separacao_e_ordem(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        sep.anotar(conn, [102, 103], sep.INICIO, datetime(2026, 11, 23, 8, 10), "logistica")
        with pytest.raises(ValueError, match="antes"):
            sep.anotar(conn, [102], sep.FIM, datetime(2026, 11, 23, 8, 0))
        with pytest.raises(ValueError, match="separado e conferido"):
            sep.anotar(conn, [103], sep.ENTREGUE, datetime(2026, 11, 23, 9, 0))
        sep.anotar(conn, [102], sep.FIM, datetime(2026, 11, 23, 8, 40), "logistica", "ok")
        sep.anotar(conn, [102], sep.ENTREGUE, datetime(2026, 11, 23, 8, 45), "logistica")
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[102, "situacao"] == sep.NO_FATURAMENTO and q.loc[102, "minutos_separacao"] == 30
        assert q.loc[103, "situacao"] == sep.EM_SEPARACAO and q.loc[102, "por"] == "logistica"
        # anotar de novo a mesma etapa troca a hora; desfazer volta uma etapa (nada é apagado)
        sep.anotar(conn, [103], sep.INICIO, datetime(2026, 11, 23, 8, 20))
        assert sep.desfazer_ultima(conn, 102) == sep.ENTREGUE
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[102, "situacao"] == sep.SEPARADO
        assert q.loc[103, "inicio"] == datetime(2026, 11, 23, 8, 20)
        assert conn.execute("SELECT COUNT(*) FROM separacao_eventos").fetchone()[0] == 5
        dia = sep.por_dia(q.reset_index(), 3, date(2026, 11, 23)).set_index("dia")
    assert dia.loc[date(2026, 11, 23), "inicio_separacao"] == 2
    assert dia.loc[date(2026, 11, 23), "separados_conferidos"] == 1
    assert dia.loc[date(2026, 11, 23), "minutos_medios_separacao"] == 30


def test_encerrar_pede_motivo_e_reabrir_volta(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        with pytest.raises(ValueError):
            sep.encerrar(conn, 102, "  ")
        sep.encerrar(conn, 102, "faturado na NF 281400 com corte", nf=281400)
        assert sep.quadro(conn, date(2026, 11, 23)).set_index("pedido").loc[102, "situacao"] == sep.ENCERRADO
        sep.reabrir(conn, 102)
        assert sep.quadro(conn, date(2026, 11, 23)).set_index("pedido").loc[102, "situacao"] == sep.AGUARDANDO


def test_vinculo_exato_em_rodadas():
    """Cliente repete o mesmo pedido (23/11): o já usado sai da NF seguinte."""
    import pandas as pd
    from dashboard.utils.saude import vinculo_exato
    cand = pd.DataFrame({"numero": [281323, 281458, 281458, 900, 900],
                         "numero_ped": [375269, 375269, 900626, 1, 2]})
    assert vinculo_exato(cand) == {281323: 375269, 281458: 900626}   # 900: empate verdadeiro, sem vínculo


def test_marcar_faturado_com_nf_de_valor_diferente(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        with pytest.raises(ValueError, match="ainda não está"):
            sep.marcar_faturado(conn, 102, 299999)
        with pytest.raises(ValueError, match="autorizada"):
            sep.marcar_faturado(conn, 102, 281003)                 # cancelada
        sep.marcar_faturado(conn, 102, 281004, por="teste")        # valor diferente, ligada à mão
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[102, "situacao"] == sep.FATURADO and q.loc[102, "nf"] == 281004
        assert q.loc[102, "data_nf"] == "2026-11-12" and pd.isna(q.loc[102, "dias_uteis"])
        assert 102 not in set(sep.parados(q.reset_index(), 0)["pedido"])
        sep.reabrir(conn, 102)
        assert sep.quadro(conn, date(2026, 11, 23)).set_index("pedido").loc[102, "situacao"] == sep.AGUARDANDO


def test_registrar_separacao_de_uma_vez(banco):
    agora = datetime(2026, 11, 23, 10, 0)
    with get_connection(banco) as conn:
        _dados(conn)
        with pytest.raises(ValueError, match="antes do início"):
            sep.registrar_separacao(conn, [102], datetime(2026, 11, 23, 9, 0), datetime(2026, 11, 23, 8, 0), agora=agora)
        with pytest.raises(ValueError, match="ainda não chegou"):
            sep.registrar_separacao(conn, [102], datetime(2026, 11, 23, 9, 0), datetime(2026, 11, 23, 11, 0), agora=agora)
        assert conn.execute("SELECT COUNT(*) FROM separacao_eventos").fetchone()[0] == 0   # nada pela metade
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 23, 8, 0), datetime(2026, 11, 23, 8, 25),
                                entregue=True, por="logistica", agora=agora)
        sep.registrar_separacao(conn, [103], datetime(2026, 11, 23, 8, 30), datetime(2026, 11, 23, 9, 0), agora=agora)
        with pytest.raises(ValueError, match="separado e conferido"):
            sep.entregar_agora(conn, [101, 103])
        sep.entregar_agora(conn, [103], "logistica", agora=datetime(2026, 11, 23, 9, 40))
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[102, "situacao"] == sep.NO_FATURAMENTO and q.loc[102, "minutos_separacao"] == 25
        assert q.loc[102, "entregue"] == datetime(2026, 11, 23, 10, 0)
        assert q.loc[103, "entregue"] == datetime(2026, 11, 23, 9, 40)
        # registrar de novo troca as horas (as antigas ficam desfeitas)
        sep.registrar_separacao(conn, [103], datetime(2026, 11, 23, 8, 35), datetime(2026, 11, 23, 9, 5), agora=agora)
        assert sep.quadro(conn, date(2026, 11, 23)).set_index("pedido").loc[103, "minutos_separacao"] == 30


def test_cliente_fora_do_aviso(banco):
    with get_connection(banco) as conn:
        assert set(sep.clientes_sem_aviso(conn)) == {"52345678", "07333444"}   # agendamento, já na migração
        _dados(conn)
        with pytest.raises(ValueError):
            sep.desconsiderar_cliente(conn, "123")
        assert sep.desconsiderar_cliente(conn, "55.666.777/0001-88", "cliente b", "agendamento", "teste") == "55666777"
        with pytest.raises(ValueError, match="já está"):
            sep.desconsiderar_cliente(conn, "55666777")
        q = sep.quadro(conn, date(2026, 11, 23))
        assert list(sep.parados(q, 2)["pedido"]) == [103]                    # 102 (cliente B) saiu do aviso
        assert 102 in set(sep.em_aberto(q)["pedido"])                        # mas continua na lista
        assert set(sep.parados(q, 2, todos=True)["pedido"]) == {102, 103, 105}   # "Exibir todos"
        sep.voltar_ao_aviso(conn, "55666777")
        assert set(sep.parados(sep.quadro(conn, date(2026, 11, 23)), 2)["pedido"]) == {102, 103, 105}


def test_caixas_e_volumes_pela_separacao(banco):
    """25/11: caixas anotadas na separação vão para o mesmo registro da mensagem (o Faturar mostra)."""
    import math
    assert sep.normalizar_caixas([("CX 10", 6), ("cx 2", 2), (None, None), ("CX 2", 1)]) == (
        [(3, "CX 2"), (6, "CX 10")], 9)
    with pytest.raises(ValueError):                                       # 26/11: CX 4R saiu da lista da tela
        sep.normalizar_caixas([("CX 4R", 1)])
    assert sep.normalizar_caixas([("CX 3", 2)], 3) == ([(2, "CX 3")], 3)          # 1 volume que não é caixa
    assert sep.normalizar_caixas([(None, math.nan)], 4) == ([], 4)                # só o total
    assert sep.normalizar_caixas([(None, pd.NA)], 4) == ([], 4)                  # linha vazia do quadro da tela
    assert sep.normalizar_caixas([]) == ([], None)
    assert sep.normalizar_caixas([("CX 1", 0), ("CX 2", 2)]) == ([(2, "CX 2")], 2)  # 0 = não usou (tabela da tela)
    for linhas, vol in (([("CX 3", None)], None), ([("CX 99", 1)], None), ([("CX 3", -1)], None),
                        ([("CX 3", 5)], 4)):
        with pytest.raises(ValueError):
            sep.normalizar_caixas(linhas, vol)
    with get_connection(banco) as conn:
        _dados(conn)
        msg = {"pedido": 101, "ordem": "005137", "tipo": "MARKETING", "envio": "TRANSPORTADORA",
               "caixas": [(1, "CX 2")], "volumes": 1, "separador": "JULIANA", "dia": date(2026, 11, 23),
               "inicio": None, "fim": None}
        sep.registrar_mensagem(conn, msg, agora=datetime(2026, 11, 23, 12, 0))
        with pytest.raises(ValueError):
            sep.registrar_caixas(conn, 101, [], None)
        sep.registrar_caixas(conn, 101, [(2, "CX 3"), (6, "CX 10")], 8, "logistica.demo")
        m = sep.mensagens(conn)[101]
        assert (m["caixas"], m["volumes"], m["por"]) == ("2 CX 3, 6 CX 10", 8, "logistica.demo")
        assert (m["tipo"], m["envio"], m["separador"], m["ordem"]) == ("MARKETING", "TRANSPORTADORA", "JULIANA", "005137")
        assert conn.execute("SELECT COUNT(*) FROM separacao_mensagens WHERE numero = 101").fetchone()[0] == 2
        sep.registrar_caixas(conn, 102, [(1, "CX 1")], 1, "logistica.demo")          # sem mensagem antes
        assert sep.mensagens(conn)[102]["caixas"] == "1 CX 1"


def test_cancelar_liberacao_volta_para_aguardando(banco):
    """25/11 (usuário): um clique desfaz a separação inteira (etapas e caixas); nada é apagado."""
    with get_connection(banco) as conn:
        _dados(conn)
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 102, [(2, "CX 3")], 2, "logistica.demo")
        situacao = lambda: sep.quadro(conn, date(2026, 11, 20)).set_index("pedido").loc[102, "situacao"]  # noqa: E731
        assert situacao() == sep.NO_FATURAMENTO
        assert sep.cancelar_liberacao(conn, 102) == 4                 # início, término, liberação e caixas
        assert situacao() == sep.AGUARDANDO
        assert 102 not in sep.mensagens(conn)                          # Faturar não mostra mais as caixas
        assert conn.execute("SELECT COUNT(*) FROM separacao_eventos WHERE numero = 102").fetchone()[0] == 3
        assert sep.cancelar_liberacao(conn, 102) == 0                  # nada mais a desfazer
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 10, 0), datetime(2026, 11, 20, 10, 20), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 10, 30))
        assert situacao() == sep.NO_FATURAMENTO                        # lançado de novo


def test_quem_separou_e_lista_de_nomes(banco):
    """25/11 (usuário): campo "Quem separou"; nome novo digitado passa a aparecer na lista."""
    with get_connection(banco) as conn:
        _dados(conn)
        assert sep.separadores(conn) == []
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 102, [], None, "logistica.demo", separador="  ana   paula ")   # só o nome, sem caixas
        assert sep.mensagens(conn)[102]["separador"] == "Ana Paula"
        sep.registrar_caixas(conn, 102, [(2, "CX 3")], 2, "logistica.demo")                        # mantém o nome
        assert sep.mensagens(conn)[102]["separador"] == "Ana Paula"
        sep.registrar_separacao(conn, [103], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 103, [], None, "logistica.demo", separador="Bruno")
        assert sep.separadores(conn) == ["Ana Paula", "Bruno"]
        sep.registrar_caixas(conn, 103, [], None, "logistica.demo", separador="Brunno")          # digitou errado
        assert sep.separadores(conn) == ["Ana Paula", "Brunno"]
        sep.cancelar_liberacao(conn, 103)                                                       # cancelou
        assert sep.separadores(conn) == ["Ana Paula"]                                           # nome errado sumiu
        with pytest.raises(ValueError):
            sep.registrar_caixas(conn, 102, [], None, "logistica.demo", separador="   ")


def test_tirar_nome_da_lista_sem_mexer_no_historico(banco):
    """08/12 (usuário): tirar um nome curto da lista "Quem conferiu" (fica o nome completo)."""
    with get_connection(banco) as conn:
        _dados(conn)
        for ped, nome in [(102, "Ana"), (103, "Ana Paula")]:
            sep.registrar_separacao(conn, [ped], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                    "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
            sep.registrar_caixas(conn, ped, [], None, "logistica.demo", separador=nome)
        assert sep.separadores(conn) == ["Ana", "Ana Paula"]
        assert sep.ocultar_separadores(conn, [" ana "], "logistica.demo") == ["Ana"]
        assert sep.ocultar_separadores(conn, ["Ana"]) == []                       # já estava fora: não repete
        assert sep.separadores(conn) == ["Ana Paula"]
        assert sep.separadores(conn, todos=True) == ["Ana", "Ana Paula"]
        assert sep.separadores_ocultos(conn) == ["Ana"]
        assert sep.mensagens(conn)[102]["separador"] == "Ana"                       # histórico intacto
        assert sep.mostrar_separadores(conn, ["Ana"]) == 1
        assert sep.separadores(conn) == ["Ana", "Ana Paula"]
        assert conn.execute("SELECT COUNT(*) FROM separadores_ocultos").fetchone()[0] == 1   # nada apagado


def test_transporte_escolhido_na_separacao(banco):
    """26/11 (usuário): Nosso carro / Transportadora / A definir vai para a coluna Transporte do Faturar."""
    with get_connection(banco) as conn:
        _dados(conn)
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30), True,
                                "logistica.demo", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 102, [(2, "CX 3")], 2, "logistica.demo", separador="Ana", envio="nosso carro")
        assert (sep.mensagens(conn)[102]["envio"], sep.mensagens(conn)[102]["separador"]) == ("NOSSO CARRO", "Ana")
        sep.registrar_caixas(conn, 102, [], None, "logistica.demo", separador="Ana")               # mantém o transporte
        assert sep.mensagens(conn)[102]["envio"] == "NOSSO CARRO"
        sep.registrar_caixas(conn, 102, [], None, "logistica.demo", separador="Ana", envio="Retirada")   # 26/11
        assert sep.mensagens(conn)[102]["envio"] == "RETIRADA"
        with pytest.raises(ValueError):
            sep.registrar_caixas(conn, 102, [], None, "logistica.demo", separador="Ana", envio="avião")
        assert "cnpj" in sep.quadro(conn, date(2026, 11, 20)).columns
        assert sep.CAIXAS == ["CX 1", "CX 2", "CX 3", "CX 4", "CX 10", "CX COQ", "CX 1 ANTIGA"]


def test_nf_vale_para_um_pedido_so_e_cancelar_com_substitutos(banco):
    """26/11 (usuário): 401391 (loja 0416) e 401393 (loja 0254), mesmo cliente e valor, ficavam os dois "faturados" na
    mesma NF. E cancelar o 401393, substituído pelos 403774 e 403779, já põe os dois na fila."""
    with get_connection(banco) as conn:
        _dados(conn)
        # pedido 107: mesma raiz e mesmo valor do 101 (outra loja), sem NF própria
        conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (107, '2026-11-13T09:05:00', 0)")
        conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                     "cnpj_cliente, valor_total, lido_em) VALUES ('pedido_107.pdf', 1, 1, 107, 1, '2026-11-13', "
                     "'CLIENTE', ?, 100.0, 'x')", (A_FILIAL,))
        conn.commit()
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[101, "nf"] == 281001 and q.loc[101, "situacao"] == sep.FATURADO
        assert pd.isna(q.loc[107, "nf"]) and q.loc[107, "situacao"] != sep.FATURADO       # a 281001 já é do 101
        novos = sep.cancelar_pedido(conn, 107, "cliente dividiu", "403774, 403779", "teste")
        assert novos == [403774, 403779]
        q = sep.quadro(conn, date(2026, 11, 23)).set_index("pedido")
        assert q.loc[107, "situacao"] == sep.ENCERRADO
        assert "substituído pelo(s) pedido(s) 403774, 403779" in q.loc[107, "motivo_encerrado"]
        assert {403774, 403779} <= set(q.index)                                               # entraram na fila
        assert sep.cancelar_pedido(conn, 102, "", "", "teste") == []                         # sem substituto
        assert sep.quadro(conn, date(2026, 11, 23)).set_index("pedido").loc[102, "motivo_encerrado"] == "pedido cancelado"


def test_trocar_transporte_antes_ou_depois_da_nf(banco):
    """26/11 (usuário, itens 9 e 12): trocar "A DEFINIR" pelo transporte certo, mesmo depois da NF; Correios aceito."""
    assert "CORREIOS" in sep.TRANSPORTES
    with get_connection(banco) as conn:
        _dados(conn)
        sep.registrar_caixas(conn, 101, [(2, "CX 3")], 2, "logistica.demo", separador="Maria Teste", envio="A DEFINIR")
        assert sep.trocar_transporte(conn, 101, "nosso carro", "usuario.teste") == ("A DEFINIR", "NOSSO CARRO")
        m = sep.mensagens(conn)[101]
        assert (m["envio"], m["caixas"], m["volumes"], m["separador"]) == ("NOSSO CARRO", "2 CX 3", 2, "Maria Teste")
        with pytest.raises(ValueError):
            sep.trocar_transporte(conn, 101, "NOSSO CARRO")          # igual: nada a trocar
        with pytest.raises(ValueError):
            sep.trocar_transporte(conn, 101, "AVIÃO")
        assert sep.trocar_transporte(conn, 102, "CORREIOS") == ("A DEFINIR", "CORREIOS")   # sem registro antes
        assert sep.mensagens(conn)[102]["envio"] == "CORREIOS"
        assert conn.execute("SELECT COUNT(*) FROM separacao_mensagens WHERE numero = 101").fetchone()[0] == 2  # histórico


def test_peso_bruto_pelos_volumes():
    from dashboard.utils import separacao as S
    assert S.peso_bruto(17) == 153 and S.texto_peso(17) == "153 kg (17 volumes x 9 kg)"
    assert S.texto_peso(1) == "9 kg (1 volume x 9 kg)"
    assert S.peso_bruto(None) is None and S.texto_peso(None) == "—" and S.texto_peso(0) == "—"
