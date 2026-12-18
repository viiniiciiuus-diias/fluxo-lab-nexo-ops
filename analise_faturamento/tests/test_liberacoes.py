"""Liberação de pedidos pelo portal (11/12): fila, urgente, ciente, cancelar, avisos da logística e linha do tempo."""
from datetime import datetime, timedelta

import pytest

from dashboard.utils import fila_pedidos as fila
from dashboard.utils import liberacoes as lib
from dashboard.utils import separacao as sep
from dashboard.utils.db import get_connection


def test_numeros_do_texto():
    assert lib.numeros_do_texto("367824, 367825\n367824") == [367824, 367825]
    assert lib.numeros_do_texto("") == []
    with pytest.raises(ValueError):
        lib.numeros_do_texto("12")


def test_liberar_poe_na_fila_com_backup_e_nao_duplica(banco):
    with get_connection(banco) as conn:
        with pytest.raises(ValueError):
            lib.liberar(conn, [900001], "QUALQUER")
        r = lib.liberar(conn, [900001, 900002], "INFLUENCER", "  cliente  suframa ", por="ana")
        assert r["novos"] == [900001, 900002] and r["fila"]["novos"] == [900001, 900002]
        assert list((banco.parent / "backups").glob("faturamento_antes_liberacoes_*.db"))
        assert set(fila.pedidos_influencer(conn)) >= {900001, 900002}
        assert fila.observacoes(conn, [900001])[900001] == ["cliente suframa"]
        r2 = lib.liberar(conn, [900001], "B2B", urgente=True, por="bia")      # já liberado: só marca o urgente
        assert r2["novos"] == [] and r2["ja_liberados"] == [900001] and r2["urgentes"] == [900001]
        df = lib.lista(conn)
    assert len(df) == 2 and bool(df.set_index("numero").loc[900001, "urgente"])


def test_ciente_urgente_e_avisos(banco):
    agora = datetime(2026, 12, 11, 10, 0)          # sexta-feira
    with get_connection(banco) as conn:
        lib.liberar(conn, [900001], "B2B", por="ana", agora=agora - timedelta(hours=3))
        lib.liberar(conn, [900002], "B2B", urgente=True, por="ana", agora=agora - timedelta(hours=3))
        lib.liberar(conn, [900003], "B2B", urgente=True, por="ana", agora=agora - timedelta(minutes=30))
        a = lib.avisos(conn, agora)
        assert [r["numero"] for r in a["novos"]] == [900001, 900002, 900003]
        assert [r["numero"] for r in a["urgentes"]] == [900002, 900003]
        assert [r["numero"] for r in a["atrasados"]] == [900002]          # urgente há 3 h; o normal é de hoje
        assert lib.dar_ciente(conn, [900002, 900002], "logistica.demo") == [900002]
        assert lib.dar_ciente(conn, [900002], "outro") == []
        a = lib.avisos(conn, agora)
        assert [r["numero"] for r in a["novos"]] == [900001, 900003]
        assert 900002 in [r["numero"] for r in a["urgentes"]]              # urgente com ciente continua até andar
        # separação anotada = andou: sai de tudo
        sep.anotar(conn, [900002], sep.INICIO, datetime.now() - timedelta(minutes=5), "logistica.demo")
        a = lib.avisos(conn, agora)
        assert 900002 not in [r["numero"] for r in a["urgentes"] + a["atrasados"]]
        # normal liberado ontem e não separado = atrasado na segunda
        assert lib.atrasado("2026-12-11T09:00:00", False, datetime(2026, 12, 14, 8, 0))
        assert not lib.atrasado("2026-12-11T09:00:00", False, datetime(2026, 12, 11, 18, 0))
        assert lib.marcar_urgente(conn, 900003, False, "ana") and not lib.marcar_urgente(conn, 900003, False, "ana")


def test_cancelar_tira_da_fila_e_liberar_de_novo(banco):
    with get_connection(banco) as conn:
        lib.liberar(conn, [900001], "MARKETING", por="ana")
        with pytest.raises(ValueError):
            lib.cancelar(conn, 900001, "")
        lib.cancelar(conn, 900001, "cliente desistiu", por="ana")
        assert lib.avisos(conn)["novos"] == [] and lib.lista(conn).empty
        assert conn.execute("SELECT ignorado FROM fila_pedidos WHERE numero = 900001").fetchone()[0] == 1
        r = lib.liberar(conn, [900001], "MARKETING", por="ana")             # nova liberação, volta para a fila
        assert r["novos"] == [900001]
        assert conn.execute("SELECT ignorado FROM fila_pedidos WHERE numero = 900001").fetchone()[0] == 0
        assert len(lib.lista(conn, todos=True)) == 2
        x = lib.para_excel(conn)
    assert set(x["Motivo do cancelamento"]) == {"cliente desistiu", ""}


def test_mensagem_colada_vira_liberacao_e_linha_do_tempo(banco):
    with get_connection(banco) as conn:
        achados = fila.extrair_pedidos("Pedido B2B liberado: 367824\nPedido MKT liberado: 359206")
        fila.adicionar(conn, achados)
        assert lib.registrar_da_mensagem(conn, achados, "faturamento") == [367824, 359206]
        assert lib.registrar_da_mensagem(conn, achados, "faturamento") == []
        assert {r["origem"] for r in lib.lista(conn).to_dict("records")} == {lib.MENSAGEM}
        lib.dar_ciente(conn, [367824], "logistica.demo")
        sep.anotar(conn, [367824], sep.INICIO, datetime.now(), "logistica.demo")
        tempo = lib.linha_do_tempo(conn, 367824)
    oque = [o for _, o, _ in tempo]
    assert oque.index("Liberado") < oque.index("Logística ciente") and "Separação começou" in oque
    assert "Entrou na Fila de pedidos" in oque


def test_panorama_atacamax_e_complemento(banco):
    """11/12 (usuário): tipos Panorama e Atacamax; pedido complemento de outro (ao liberar, depois e pela mensagem colada)."""
    assert {"PANORAMA", "ATACAMAX"} <= set(lib.TIPOS)
    achados = fila.extrair_pedidos("Pedido Panorama liberado: 900010\nPedido Atacamax liberado: 900011 (complemento do pedido 900010)")
    assert [(p["numero"], p["tipo_envio"]) for p in achados] == [(900010, "PANORAMA"), (900011, "ATACAMAX")]
    with get_connection(banco) as conn:
        lib.liberar(conn, [900001], "PANORAMA", por="ana")
        with pytest.raises(ValueError):
            lib.liberar(conn, [900002], "ATACAMAX", complemento_de=900002)        # complemento dele mesmo
        with pytest.raises(ValueError):
            lib.liberar(conn, [900002], "ATACAMAX", complemento_de="12a")
        lib.liberar(conn, [900002], "ATACAMAX", "faturar junto", por="ana", complemento_de="900001")
        assert fila.observacoes(conn, [900002])[900002] == ["Complemento do pedido 900001 · faturar junto"]
        assert lib.complementos(conn) == {900001: [900002]}
        lib.liberar(conn, [900003], "B2B", por="ana")
        assert lib.vincular_complemento(conn, 900003, 900001, "bia") is True
        assert lib.vincular_complemento(conn, 900003, 900001, "bia") is False      # igual: não muda
        assert lib.complementos(conn) == {900001: [900002, 900003]}
        assert lib.vincular_complemento(conn, 900003, None, "bia") is True
        assert lib.complementos(conn) == {900001: [900002]}
        lib.registrar_da_mensagem(conn, achados, "colou")
        assert lib.complementos(conn)[900010] == [900011]
        r = lib.lista(conn).set_index("numero")
        assert "complemento do pedido 900001" in lib.texto_complemento(r.loc[900002].to_dict())
        assert "tem complemento: 900002" in lib.texto_complemento(r.loc[900001].to_dict(), [900002])
        tempo = [o for _, o, _ in lib.linha_do_tempo(conn, 900001)]
        assert "Recebeu o complemento: pedido 900002" in tempo
        h = lib.historico(conn, 900003)
        assert {"complemento", "sem_complemento"} <= set(h["acao"])
        assert int(lib.para_excel(conn).set_index("Pedido").loc[900002, "Complemento do pedido"]) == 900001


def test_tabela_antiga_ganha_a_coluna_complemento(banco):
    """Tabela criada antes do complemento (produção desde 11/12): leitura não altera; a 1ª gravação acrescenta a coluna."""
    with get_connection(banco) as conn:
        conn.execute(lib.SQL[0].replace(",\n    complemento_de INTEGER", ""))
        conn.execute(lib.SQL[1])
        conn.execute(lib.SQL[2])
        conn.execute("INSERT INTO pedidos_liberados (numero, liberado_em) VALUES (900001, '2026-12-11T10:00:00')")
        conn.commit()
        assert not lib._tem_coluna(conn, "complemento_de")
        assert lib.lista(conn)["complemento_de"].isna().all() and lib.complementos(conn) == {}
        assert not lib._tem_coluna(conn, "complemento_de")                         # ler não mexe no banco
        lib.liberar(conn, [900002], "B2B", complemento_de=900001)
        assert lib._tem_coluna(conn, "complemento_de") and lib.complementos(conn) == {900001: [900002]}
