"""Robô de faturamento, Etapa 1 (09/12): regras de funcionário/influencer e fila de tarefas do robô (sem gerar nota)."""
from datetime import datetime, timedelta

import pytest

from dashboard.utils import fila_pedidos as fila
from dashboard.utils import nf_protheus
from dashboard.utils import robo_faturar as rf
from dashboard.utils import separacao as sep
from dashboard.utils.db import get_connection


@pytest.mark.parametrize("tipo, envio, vol, transp", [
    ("FUNCIONARIO", "RETIRADA", 1, ""), ("Funcionário", "retirada", "1", ""),
    ("INFLUENCER", "CORREIOS", 1, "000019"),
])
def test_regras_aptas(tipo, envio, vol, transp):
    r = rf.regras_do_pedido(tipo, envio, vol)
    assert r["apto"] and r["motivo"] == ""
    assert (r["serie"], r["especie"], r["volume"], r["transportadora"]) == ("01", "CX", 1, transp)


@pytest.mark.parametrize("tipo, envio, vol, liberado, nf, trecho", [
    ("B2B", "TRANSPORTADORA", 1, True, None, "só fatura funcionário e influencer"),
    ("INFLUENCER", "NOSSO CARRO", 1, True, None, "esperado é CORREIOS"),
    ("FUNCIONARIO", "A DEFINIR", 1, True, None, "esperado é RETIRADA"),
    ("FUNCIONARIO", None, 1, True, None, "transporte não lançado"),
    ("INFLUENCER", "CORREIOS", None, True, None, "volumes não lançados"),
    ("INFLUENCER", "CORREIOS", 2, True, None, "2 volumes"),
    ("INFLUENCER", "CORREIOS", 1, False, None, "ainda não liberado"),
    ("INFLUENCER", "CORREIOS", 1, True, 281999, "já tem NF"),
])
def test_regras_fora(tipo, envio, vol, liberado, nf, trecho):
    r = rf.regras_do_pedido(tipo, envio, vol, liberado, nf)
    assert not r["apto"] and trecho in r["motivo"]
    assert r["transportadora"] == "" and r["serie"] == ""


def _pedido(conn, numero, tipo, envio, volumes, liberar=True):
    fila.adicionar(conn, [{"numero": numero, "tipo_envio": tipo, "influencer": tipo == "INFLUENCER"}])
    agora = datetime.now().replace(microsecond=0) - timedelta(minutes=30)
    sep.anotar(conn, [numero], sep.FIM, agora, "teste")
    sep.registrar_caixas(conn, numero, [], volumes, por="teste", envio=envio)
    if liberar:
        sep.entregar_agora(conn, [numero], "teste")


def test_lote_do_banco(banco):
    with get_connection(banco) as conn:
        _pedido(conn, 900001, "FUNCIONARIO", "RETIRADA", 1)
        _pedido(conn, 900002, "INFLUENCER", "CORREIOS", 1)
        _pedido(conn, 900003, "INFLUENCER", "CORREIOS", 3)
        _pedido(conn, 900004, "INFLUENCER", "CORREIOS", 1, liberar=False)
        _pedido(conn, 900005, "B2B", "TRANSPORTADORA", 1)
        _pedido(conn, 900006, "INFLUENCER", "CORREIOS", 1)
        nf_protheus.registrar(conn, 900006, 281999, "01")      # o robô já leu a NF na lista do Protheus
        df = rf.lote(conn)
    por = df.set_index("pedido")
    assert 900005 not in por.index                              # B2B nem aparece
    assert list(df[df["apto"]]["pedido"]) == [900001, 900002]
    assert por.loc[900002, "transportadora"] == "000019" and por.loc[900001, "transportadora"] == ""
    assert "3 volumes" in por.loc[900003, "motivo"]
    assert "não liberado" in por.loc[900004, "motivo"]
    assert "já tem NF" in por.loc[900006, "motivo"]


def test_fila_de_tarefas_com_backup_e_sem_repetir(banco):
    with get_connection(banco) as conn:
        assert rf.pendentes(conn) == [] and rf.historico(conn) == []
        assert rf.pedir(conn, [900001, 900002, 900001], por="ana") == [900001, 900002]
        assert list((banco.parent / "backups").glob("faturamento_antes_robo_faturamento_*.db"))
        assert rf.pedir(conn, [900001]) == []                   # já na fila
        with pytest.raises(ValueError):
            rf.pedir(conn, [900003], tarefa="faturar")          # 1c não liberada
        t1, t2 = rf.pendentes(conn)
        rf.iniciar(conn, t1["id"])
        rf.concluir(conn, t1["id"], rf.AGUARDANDO_ESTORNO, "Pedido 900001 possui ordem(ns)...", arquivo_print="x.png")
        rf.concluir(conn, t1["id"], rf.ENSAIO_OK)               # já concluída: não muda
        assert rf.desistir(conn, [900002]) == 1
        ult = rf.ultimo_por_pedido(conn)
        assert ult[900001]["resultado"] == rf.AGUARDANDO_ESTORNO and ult[900001]["arquivo_print"] == "x.png"
        assert ult[900002]["resultado"] == rf.DESISTIU
        # tentar de novo: nova linha, a antiga fica
        assert rf.pedir(conn, [900001]) == [900001]
        rf.pedir(conn, [900007])
        assert rf.pausar_restantes(conn, "erro no pedido 900001") == 2
        assert {t["resultado"] for t in rf.historico(conn)[:2]} == {rf.PAUSADO}
        assert len(rf.historico(conn)) == 4
        with pytest.raises(ValueError):
            rf.concluir(conn, 1, "qualquer")


# ---------------------------------------------------------------------------
# Ensaio no robô (fase 1b) com a tela falsa do Protheus (a mesma do robô de pedidos)
# ---------------------------------------------------------------------------
from scripts import robo_pedidos as robo  # noqa: E402
from tests.test_robo_pedidos import pagina_falsa  # noqa: E402,F401

PREPARAR = """(qual) => {
  document.querySelector('#relatorio').remove();
  const g = document.querySelector('wa-tgrid').shadowRoot;
  g.querySelector('tr').insertAdjacentHTML('beforeend', '<th>Nota Fiscal</th>');
  g.querySelectorAll('tr')[1].insertAdjacentHTML('beforeend', '<td></td>');
  document.querySelector('#browse').insertAdjacentHTML('beforeend', '<wa-button id="prep" caption="Prep.<u>D</u>oc.saída"></wa-button>');
  document.querySelector('#prep').addEventListener('click', () => {
    const html = qual === 'erro'
      ? '<wa-dialog id="aviso" style="display:block;width:300px;height:60px;z-index:7000" title="Ajuda">'
        + '<wa-text-view caption="Pedido 000021 possui ordem(ns) de separação não concluída(s)"></wa-text-view>'
        + '<wa-button id="fechar" caption="Fechar"></wa-button></wa-dialog>'
      : '<wa-dialog id="assist" style="display:block;width:300px;height:60px;z-index:7000">'
        + '<wa-text-view caption="Preparação dos documentos de saída"></wa-text-view>'
        + '<wa-button caption="Cancelar" id="cancelar"></wa-button><wa-button caption="<u>A</u>vançar >>"></wa-button></wa-dialog>';
    document.body.insertAdjacentHTML('beforeend', html);
    const b = document.querySelector(qual === 'erro' ? '#fechar' : '#cancelar');
    b.addEventListener('click', () => b.closest('wa-dialog').remove());
  });
}"""


@pytest.fixture
def ensaio(pagina_falsa, monkeypatch, banco, tmp_path):  # noqa: F811
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    monkeypatch.setattr(robo, "get_connection", lambda: get_connection(banco))
    monkeypatch.setattr(robo, "log", lambda m: None)
    monkeypatch.setattr(robo, "PASTA_PRINTS", tmp_path / "prints")
    return pagina_falsa


def test_ensaio_abre_o_assistente_e_cancela(ensaio):
    ensaio.evaluate(PREPARAR, "assistente")
    resultado, detalhe, nf, arq = robo.ensaiar_pedido(ensaio, 21, espera=3)
    assert resultado == rf.ENSAIO_OK and nf is None and arq.endswith(".png")
    cliques = ensaio.evaluate("window.cliques")
    assert cliques[-1] == "Cancelar" and "<u>A</u>vançar >>" not in cliques      # nunca avança
    assert robo.tela_pronta(ensaio)[0]


def test_ensaio_reconhece_o_erro_da_ordem_de_separacao(ensaio):
    ensaio.evaluate(PREPARAR, "erro")
    resultado, detalhe, nf, arq = robo.ensaiar_pedido(ensaio, 21, espera=3)
    assert resultado == rf.AGUARDANDO_ESTORNO and "ordem(ns) de separação" in detalhe
    assert ensaio.evaluate("window.cliques")[-1] == "Fechar" and arq


def test_ensaio_com_nf_na_lista_nao_abre_nada(ensaio):
    ensaio.evaluate(PREPARAR, "assistente")
    ensaio.evaluate("() => document.querySelector('wa-tgrid').shadowRoot.querySelectorAll('tr')[1].lastChild.textContent = '000281458'")
    resultado, detalhe, nf, _ = robo.ensaiar_pedido(ensaio, 21, espera=3)
    assert (resultado, nf) == (rf.JA_FATURADO, 281458)
    assert "Prep.<u>D</u>oc.saída" not in (ensaio.evaluate("window.cliques") or [])


def test_ensaio_sem_assistente_nem_aviso_para(ensaio):
    ensaio.evaluate(PREPARAR, "assistente")
    ensaio.evaluate("() => { const b = document.querySelector('#prep'); b.replaceWith(b.cloneNode()); }")  # clique sem efeito
    with pytest.raises(robo.TelaInesperada):
        robo.ensaiar_pedido(ensaio, 21, espera=1)


def test_botao_fora_da_lista_do_dialogo_e_recusado():
    with pytest.raises(PermissionError):
        robo.clicar_no_dialogo(None, robo.MARCA_ASSISTENTE, ("Avançar",))
    with pytest.raises(PermissionError):
        robo.clicar_no_dialogo(None, robo.MARCA_ASSISTENTE, ("Finalizar",))


def test_processar_tarefas_para_no_erro_e_pausa_o_resto(ensaio, banco, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def pw_falso():
        yield None
    import playwright.sync_api as pws
    monkeypatch.setattr(pws, "sync_playwright", pw_falso)
    monkeypatch.setattr(robo, "conectar_pagina", lambda pw: (None, ensaio))
    from scripts import presenca
    avisos = []
    monkeypatch.setattr(presenca, "avisar", lambda t, m: avisos.append(m))
    monkeypatch.setattr(robo, "ESPERA_PREP_DOC_S", 1)
    ensaio.evaluate(PREPARAR, "assistente")
    with get_connection(banco) as conn:
        rf.pedir(conn, [21, 999999, 21000])
    monkeypatch.setattr(robo, "pesquisar", lambda page, n, tempo=15: (_ for _ in ()).throw(robo.TelaInesperada("não achei"))
                        if n == 999999 else robo.achar(page, "primeira_linha"))
    assert robo.processar_tarefas() == {"ensaios": 1, "ensaios_erro": 1}
    with get_connection(banco) as conn:
        res = {t["pedido"]: t["resultado"] for t in rf.historico(conn)}
    assert res == {21: rf.ENSAIO_OK, 999999: rf.ERRO, 21000: rf.PAUSADO}
    assert avisos and "999999" in avisos[0]
