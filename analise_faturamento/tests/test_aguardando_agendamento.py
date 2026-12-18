"""03/12 (usuário): pedido da Bazar Estrela pronto para faturar, mas esperando o agendamento: sai da lista e volta com a data."""
import sqlite3
from datetime import date

import pytest

from dashboard.utils import aguardando_agendamento as ag


def test_mover_agendar_e_tirar(tmp_path):
    banco = tmp_path / "faturamento.db"
    conn = sqlite3.connect(banco)
    conn.execute("CREATE TABLE notas (id INTEGER)")
    assert ag.ativos(conn) == {}                                     # sem a tabela: nada marcado
    assert ag.mover(conn, [111, 222, 111], "teste") == [111, 222]
    assert list((tmp_path / "backups").glob("faturamento_antes_aguardando_agendamento_*.db"))   # backup na 1ª vez
    assert ag.mover(conn, [111], "teste") == []                       # já estava: não repete
    assert ag.texto(ag.ativos(conn)[111]) == "⏳ Aguardando agendamento"
    ag.agendar(conn, 111, date(2026, 12, 5), "9", "teste")
    a = ag.ativos(conn)[111]
    assert (a["data_agendada"], a["hora"]) == ("2026-12-05", "09:00")
    assert ag.texto(a) == "📅 05/12 09:00"
    with pytest.raises(ValueError):
        ag.agendar(conn, 222, None)
    with pytest.raises(ValueError):
        ag.agendar(conn, 222, date(2026, 12, 5), "25:00")
    assert ag.tirar(conn, 222) == 1 and 222 not in ag.ativos(conn)
    ag.agendar(conn, 333, "2026-12-08")                               # data direto, sem ter movido antes
    assert ag.ativos(conn)[333]["data_agendada"] == "2026-12-08"
    # movido de novo depois de agendado (data caiu): volta a esperar, a linha antiga fica guardada
    assert ag.mover(conn, [111]) == [111] and ag.ativos(conn)[111]["data_agendada"] is None
    assert conn.execute("SELECT COUNT(*) FROM aguardando_agendamento WHERE pedido = 111").fetchone()[0] == 2


def test_agendado_so_aparece_dois_dias_uteis_antes():
    """07/12 (usuário): pedido agendado só entra nas listas de faturar 2 dias úteis antes da entrega."""
    assert ag.DIAS_ANTES == 2
    assert ag.aparece_em("2026-12-16") == date(2026, 12, 14)          # quarta -> segunda
    assert ag.aparece_em(date(2026, 12, 14)) == date(2026, 12, 10)    # segunda -> quinta anterior
    assert ag.aparece_em(None) is None and ag.aparece_em("") is None
    segunda = date(2026, 12, 7)
    assert ag.cedo_demais("2026-12-10", segunda)                      # quinta: 3 dias úteis, ainda fora
    assert not ag.cedo_demais("2026-12-09", segunda)                  # quarta: 2 dias úteis, aparece
    assert not ag.cedo_demais("2026-12-04", segunda)                  # data passada: aparece
    assert not ag.cedo_demais(None, segunda)                          # sem data: aparece
    assert not ag.cedo_demais("2026-12-14", date(2026, 12, 10))       # entrega segunda, hoje quinta: aparece
    assert ag.cedo_demais("2026-12-14", date(2026, 12, 9))            # quarta: ainda não


def test_pedido_cancelado_sai_do_aguardando_agendamento():
    """17/12 (usuário): pedido cancelado não fica em "Aguardando agendamento" nem em "Agendados para depois"."""
    import pandas as pd
    from dashboard.utils import separacao as sep
    from dashboard.utils.etapas_faturar import montar_etapas

    quadro = pd.DataFrame({"pedido": [1, 2, 3, 4], "tipo_envio": ["TRANSPORTADORA"] * 4, "data_nf": [None] * 4,
                           "cnpj": ["11222333000144"] * 4,
                           "situacao": [sep.NO_FATURAMENTO, sep.ENCERRADO, sep.NO_FATURAMENTO, sep.ENCERRADO]})
    esperando = {1: {"marcado_em": "2026-12-10T10:00:00", "data_agendada": None, "hora": ""},
                 2: {"marcado_em": "2026-12-10T10:00:00", "data_agendada": None, "hora": ""}}
    datas = {3: "2026-12-30", 4: "2026-12-30"}                        # entrega longe: "para depois"
    r = montar_etapas(quadro, {}, {}, {}, esperando=esperando, datas=datas, dia=date(2026, 12, 17))
    esperando_ag, depois_ag = r[5], r[6]
    assert list(esperando_ag["pedido"]) == [1] and list(depois_ag["pedido"]) == [3]
