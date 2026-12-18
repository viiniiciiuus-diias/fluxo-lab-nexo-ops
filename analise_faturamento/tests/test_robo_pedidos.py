"""Robô de pedidos: partes que não dependem do Protheus + tela falsa com shadow DOM."""

import json
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright", reason="robô do ERP: opcional na demonstração")

from scripts import robo_pedidos as robo


def test_perfil_imprime_direto_em_pdf_e_preserva_o_resto(tmp_path):
    perfil = tmp_path / "perfil"
    (perfil / "Default").mkdir(parents=True)
    (perfil / "Default" / "Preferences").write_text(json.dumps({"outra": {"coisa": 1}}), encoding="utf-8")
    arq = robo.preparar_perfil(perfil, tmp_path / "pdf")
    prefs = json.loads(arq.read_text(encoding="utf-8"))
    estado = json.loads(prefs["printing"]["print_preview_sticky_settings"]["appState"])
    assert estado["selectedDestinationId"] == "Save as PDF"
    assert prefs["savefile"]["default_directory"] == str(tmp_path / "pdf")
    assert prefs["download"]["prompt_for_download"] is False
    assert prefs["outra"] == {"coisa": 1}          # não apaga o resto do perfil
    assert (tmp_path / "pdf").is_dir()


def test_mover_nunca_sobrescreve(tmp_path):
    destino = tmp_path / "PEDIDOS"
    destino.mkdir()
    (destino / "pedido_123.pdf").write_bytes(b"antigo")
    novo = tmp_path / "TOTVS Manufatura (TOTVS) 02.9.0005.pdf"
    novo.write_bytes(b"novo")
    final = robo.mover_para_pedidos(novo, 123, destino)
    assert final.name == "pedido_123_v2.pdf"
    assert (destino / "pedido_123.pdf").read_bytes() == b"antigo"


def test_espera_pdf_novo(tmp_path):
    antes = set()

    def gravar_depois():
        time.sleep(1)
        (tmp_path / "saida.pdf").write_bytes(b"%PDF-1.4 conteudo")

    threading.Thread(target=gravar_depois).start()
    assert robo.esperar_pdf_novo(tmp_path, antes, tempo=10).name == "saida.pdf"
    assert robo.esperar_pdf_novo(tmp_path, {"saida.pdf"}, tempo=2) is None


@pytest.mark.parametrize("texto", ["Excluir", "Alterar", "Incluir", "Copiar", "Prep.Doc.saída", "Confirmar"])
def test_cliques_proibidos(texto):
    with pytest.raises(PermissionError):
        robo.clicar(page=None, texto=texto)


# ---------------------------------------------------------------------------
# Tela falsa imitando o Protheus (componentes wa-* com shadow DOM)
# ---------------------------------------------------------------------------

TELA_FALSA = """
<html><body>
<script>
class Comp extends HTMLElement {
  constructor() { super(); const s = this.attachShadow({mode: 'open'});
    const tag = this.tagName.toLowerCase();
    if (tag === 'wa-text-input') { s.innerHTML = '<input placeholder="Pesquisar (Coluna): Numero*">'; }
    else if (tag === 'wa-tgrid') { s.innerHTML = '<table><tr><th></th><th>Numero</th><th>Cliente</th></tr>'
        + '<tr><td></td><td id="num">000021</td><td>1</td></tr></table>'; }
    else if (tag === 'wa-dialog' || tag === 'wa-panel') { s.innerHTML = '<slot></slot>'; }
    else { s.innerHTML = '<button style="width:80px;height:20px">' + (this.getAttribute('caption') || 'o') + '</button>'; }
    if (tag === 'wa-button') this.addEventListener('click', () => {
        window.cliques = (window.cliques || []).concat([this.getAttribute('caption') || this.id]);
        if (this.id === 'lupa') { const v = document.querySelector('#busca').shadowRoot.querySelector('input').value;
            document.querySelector('wa-tgrid').shadowRoot.querySelector('#num').textContent = v.padStart(6, '0'); }
    });
  }
}
['wa-button', 'wa-text-input', 'wa-tgrid', 'wa-dialog', 'wa-panel', 'wa-text-view'].forEach(t => customElements.define(t, class extends Comp {}));
</script>
<!-- como no Protheus real: a janela principal e a de Pedidos de Venda também são
     wa-dialog, e a principal tem o "Sair" que fecha o sistema -->
<wa-dialog id="principal" style="display:block;z-index:3000">
  <wa-panel style="display:block"><wa-button caption="  Sair" id="sair_topo"></wa-button></wa-panel>
  <wa-dialog id="browse" style="display:block;z-index:3000">
    <wa-panel style="display:block">
      <wa-button id="colunas" caption=""></wa-button><wa-text-input id="busca" style="display:inline-block;width:200px;height:20px"></wa-text-input><wa-button id="lupa" caption=""></wa-button>
    </wa-panel>
    <wa-button caption="<u>O</u>utras Ações"></wa-button>
    <wa-tgrid style="display:block;width:400px;height:60px"></wa-tgrid>
  </wa-dialog>
</wa-dialog>
<wa-dialog id="relatorio" style="display:block;width:300px;height:60px;z-index:6000" title="Pedido de Vendas">
  <wa-text-view caption="Relatório de Pedido de Vendas"></wa-text-view>
  <wa-button caption="Imprimir"></wa-button><wa-button caption="Sair" id="sair_dialogo"></wa-button>
</wa-dialog>
</body></html>
"""


@pytest.fixture
def pagina_falsa():
    if not robo.CHROME.exists():
        pytest.skip("Chrome não instalado")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        nav = pw.chromium.launch(executable_path=str(robo.CHROME), headless=True)
        page = nav.new_page()
        page.set_content(TELA_FALSA)
        yield page
        nav.close()


def test_tela_falsa_pesquisa_confere_e_so_clica_no_permitido(pagina_falsa, monkeypatch):
    page = pagina_falsa
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    assert robo.tela_pronta(page)[0] is True
    r = robo.pesquisar(page, 356433, tempo=3)
    assert r["linha"][1] == "356433"
    r = robo.pesquisar(page, 21, tempo=3)              # 16/12: o Protheus só acha com 6 dígitos ("000021")
    assert page.evaluate("document.querySelector('#busca').shadowRoot.querySelector('input').value") == "000021"
    assert r["linha"][1] == "000021"
    robo.clicar(page, "Outras Ações")
    robo.clicar(page, "Sair")                       # o "Sair" do diálogo, nunca o do topo
    cliques = page.evaluate("window.cliques")
    assert "<u>O</u>utras Ações" in cliques
    assert "Sair" in cliques and "  Sair" not in cliques


def test_sem_dialogo_do_relatorio_nao_clica_em_sair(pagina_falsa, monkeypatch):
    """O erro que quase aconteceu em 06/11: com o relatório fechado, o "Sair"
    achado era o do topo (fecha o Protheus). Agora o robô não acha nada."""
    page = pagina_falsa
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    page.evaluate("document.querySelector('#relatorio').remove()")
    assert robo.achar(page, "texto_dialogo", "Sair") is None
    with pytest.raises(robo.TelaInesperada):
        robo.clicar(page, "Sair", tempo=0)
    with pytest.raises(robo.TelaInesperada):
        robo.clicar(page, "Imprimir", tempo=0)
    assert not page.evaluate("window.cliques || []")


def test_tela_falsa_pedido_que_nao_aparece_vira_erro(pagina_falsa, monkeypatch):
    page = pagina_falsa
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    page.evaluate("document.querySelector('#lupa').id = 'lupa_quebrada'")  # a busca não muda a lista
    with pytest.raises(robo.TelaInesperada):
        robo.pesquisar(page, 999999, tempo=1)



def test_tela_falsa_le_a_nf_do_pedido(pagina_falsa, monkeypatch, banco):
    """24/11: a pesquisa só lê a coluna Nota Fiscal; sem a coluna, para na 1ª e não grava nada."""
    from contextlib import closing

    from dashboard.utils import nf_protheus
    from dashboard.utils.db import get_connection
    page = pagina_falsa
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    monkeypatch.setattr(robo, "get_connection", lambda: get_connection(banco))
    monkeypatch.setattr(robo, "log", lambda m: None)
    assert robo.conferir_nfs(page, [21, 22]) == {"nf_conferidas": 0, "nf_achadas": 0}
    page.evaluate("""() => { const g = document.querySelector('wa-tgrid').shadowRoot;
        g.querySelector('tr').insertAdjacentHTML('beforeend', '<th>Nota Fiscal</th>');
        g.querySelectorAll('tr')[1].insertAdjacentHTML('beforeend', '<td>000281458</td>'); }""")
    assert robo.conferir_nfs(page, [21]) == {"nf_conferidas": 1, "nf_achadas": 1}
    assert page.evaluate("window.cliques").count("Imprimir") == 0          # só pesquisou
    with closing(get_connection(banco)) as conn:
        assert nf_protheus.nf_dos_pedidos(conn) == {21: 281458}

# ---------------------------------------------------------------------------
# Sessão do Protheus: manter viva só com o usuário presente (opção B, 06/11)
# ---------------------------------------------------------------------------

def test_proximas_acoes():
    min_ = 60
    # começo do dia: ciclo + verificação; com ciclo, não precisa "manter"
    assert robo.proximas_acoes(0, None, None, presente=True, no_horario=True) == ["ciclo", "verificar"]
    # alguns minutos depois, usuário presente: verifica e mantém viva
    assert robo.proximas_acoes(5 * min_, 0, 0, presente=True, no_horario=True) == ["verificar", "manter"]
    # usuário ausente (ou Windows bloqueado): só olha, não mantém -> a sessão expira normalmente
    assert robo.proximas_acoes(5 * min_, 0, 0, presente=False, no_horario=True) == ["verificar"]
    # entre verificações (a cada VERIFICAR_MIN): nada
    assert robo.proximas_acoes(1 * min_, 0, 0, presente=True, no_horario=True) == []
    assert robo.VERIFICAR_MIN * 60 < 5 * min_     # abaixo do limite de inatividade do Protheus (5–10 min)
    # 30 min: ciclo de novo
    assert "ciclo" in robo.proximas_acoes(30 * min_, 0, 25 * min_, presente=False, no_horario=True)
    # fora do horário: nada
    assert robo.proximas_acoes(10 ** 6, None, None, presente=True, no_horario=False) == []


def test_status_robo_parado_ou_ativo(tmp_path):
    from datetime import datetime, timedelta

    from dashboard.utils import fila_pedidos as fila
    arq = tmp_path / "robo_status.json"
    assert fila.status_robo(arq)["estado"] == "parado"            # nunca rodou
    agora = datetime(2026, 11, 6, 14, 0)
    arq.write_text(json.dumps({"estado": "sem_sessao", "mensagem": "caiu",
                               "atualizado_em": (agora - timedelta(minutes=1)).isoformat()}), encoding="utf-8")
    assert fila.status_robo(arq, agora)["estado"] == "sem_sessao"
    assert fila.status_robo(arq, agora + timedelta(minutes=30))["estado"] == "parado"   # janela fechada


def test_verificar_sessao_sem_chrome(monkeypatch):
    monkeypatch.setattr(robo, "chrome_aberto", lambda: False)
    estado, msg = robo.verificar_sessao(manter=True)
    assert estado == "sem_chrome" and "iniciar_robo_pedidos" in msg


def test_aviso_de_inatividade_por_cima_da_lista(pagina_falsa):
    """Print do usuário (06/11): o aviso aparece POR CIMA da lista, que continua
    na página. O robô tem que ver o aviso e não tentar pesquisar."""
    page = pagina_falsa
    assert robo.tela_pronta(page)[0] is True
    page.evaluate("""() => { const d = document.createElement('div');
        d.innerHTML = '<b>Workspace 1</b><p>Conforme configuração realizada pelo Administrador do sistema, '
                    + 'esta sessão foi encerrada por inatividade.</p><p>Clique <u>aqui</u> para voltar ao início.</p>';
        document.body.appendChild(d); }""")
    pronta, motivo = robo.tela_pronta(page)
    assert pronta is False and "inatividade" in motivo


def test_botao_baixar_agora(tmp_path):
    """Botão da página: vira ciclo imediato, até fora do horário."""
    from dashboard.utils import fila_pedidos as fila
    sinal = tmp_path / "robo_baixar_agora.flag"
    fila.pedir_baixar_agora(sinal)
    assert sinal.exists()
    acoes = robo.proximas_acoes(100, ultimo_ciclo=90, ultima_verificacao=95, presente=False,
                                no_horario=False, pedido_agora=True)
    assert acoes == ["verificar", "ciclo"]      # verifica a sessão antes de baixar


def test_pesquisa_por_numero():
    assert robo.pesquisa_por_numero("Pesquisar (Coluna): Numero*")
    assert robo.pesquisa_por_numero("Pesquisar (Coluna): Número*")
    assert not robo.pesquisa_por_numero("Pesquisar (Coluna): Filial*")
    assert not robo.pesquisa_por_numero("")
    assert not robo.pesquisa_por_numero(None)


def test_tela_nao_pronta_antes_da_pesquisa_por_numero(pagina_falsa):
    """Usuário (18/11): mal entrava em Pedidos de Venda e o robô já pesquisava, antes de a
    pesquisa estar por Número. A lista já tem a coluna Numero; só o placeholder muda."""
    page = pagina_falsa
    trocar = """(t) => { const e = [...document.querySelectorAll('wa-text-input')][0];
                         e.shadowRoot.querySelector('input').placeholder = t; }"""
    page.evaluate(trocar, "Pesquisar (Coluna): Filial*")
    pronta, motivo = robo.tela_pronta(page)
    assert pronta is False and "Número" in motivo
    page.evaluate(trocar, "Pesquisar (Coluna): Numero*")
    assert robo.tela_pronta(page)[0] is True


def test_icone_do_robo(tmp_path, monkeypatch):
    from scripts import icone_robo

    ico = icone_robo.gerar_icone(tmp_path / "robo.ico")
    assert ico.stat().st_size > 1000 and ico.read_bytes()[:4] == bytes([0, 0, 1, 0])   # cabeçalho .ico
    monkeypatch.setattr(icone_robo, "ICONE", ico)
    assert icone_robo.aplicar(tmp_path, pids=set()) == 0          # sem Chrome do robô: não mexe em nada
    assert icone_robo.aplicar(tmp_path, pids={999999999}) == 0    # PID inexistente: nenhuma janela


def test_pode_reiniciar_no_maximo_a_cada_30_min(tmp_path):
    """14/12: o reinício automático não pode virar um laço (erro que continua no processo novo)."""
    arq = tmp_path / "robo_reinicio.txt"
    assert robo.pode_reiniciar(1000.0, arq)                       # nunca reiniciou
    arq.write_text("1000.0", encoding="utf-8")
    assert not robo.pode_reiniciar(1000.0 + 29 * 60, arq)
    assert robo.pode_reiniciar(1000.0 + 30 * 60, arq)
    arq.write_text("lixo", encoding="utf-8")
    assert robo.pode_reiniciar(1000.0, arq)


def test_erros_seguidos_reiniciam_o_robo(tmp_path, monkeypatch):
    """14/12 (PermissionError ... aswMonFltProxy em toda volta, por dias): com 3 erros seguidos o robô sobe um
    processo novo e termina; o log guarda onde foi o erro (uma vez por sequência)."""
    from scripts import presenca

    for nome, arq in {"LOG_PATH": "robo.log", "STATUS_PATH": "status.json", "REINICIO_PATH": "reinicio.txt",
                      "SINAL_PARAR": "parar.flag", "SINAL_AGORA": "agora.flag", "SINAL_TAREFA": "tarefa.flag"}.items():
        monkeypatch.setattr(robo, nome, tmp_path / arq)
    monkeypatch.setattr(robo, "abrir_chrome", lambda: None)
    monkeypatch.setattr(robo, "trava_unica", lambda: 1)
    monkeypatch.setattr(robo, "icone_do_robo", lambda: None)
    monkeypatch.setattr(presenca, "windows_bloqueado", lambda: False)
    monkeypatch.setattr(robo.time, "sleep", lambda s: None)
    chamadas = []

    def falha(**_):
        chamadas.append(1)
        raise PermissionError(13, "Permission denied", r"\\.\aswMonFltProxy\teste")

    monkeypatch.setattr(robo, "verificar_sessao", falha)
    lancados = []
    monkeypatch.setattr(robo.subprocess, "Popen", lambda args, **kw: lancados.append((args, kw)))
    assert robo.main([]) == 0
    assert len(chamadas) == robo.ERROS_PARA_REINICIAR
    assert len(lancados) == 1 and lancados[0][0][-1] == "--reinicio"
    assert lancados[0][1]["cwd"] == str(robo.PROJECT_ROOT)
    log = (tmp_path / "robo.log").read_text(encoding="utf-8")
    assert log.count("Detalhe do erro") == 1 and "Traceback" in log and "falha" in log
    assert "o robô se reinicia sozinho" in log
    assert not robo.pode_reiniciar()                              # anotou a hora do reinício
    # já reiniciou há pouco: o próximo processo NÃO reinicia de novo (anota e segue até alguém olhar)
    lancados.clear()
    monkeypatch.setattr(robo, "SINAL_PARAR", tmp_path / "parar.flag")
    contador = {"n": 0}

    def falha_e_para(**_):
        contador["n"] += 1
        if contador["n"] == 5:
            (tmp_path / "parar.flag").write_text("", encoding="utf-8")
        raise PermissionError(13, "Permission denied", r"\\.\aswMonFltProxy\teste")

    monkeypatch.setattr(robo, "verificar_sessao", falha_e_para)
    assert robo.main(["--reinicio"]) == 0
    assert lancados == [] and contador["n"] == 5
    assert "Robô reiniciado sozinho" in (tmp_path / "robo.log").read_text(encoding="utf-8")
