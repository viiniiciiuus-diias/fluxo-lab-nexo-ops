"""Robô que baixa do Protheus os PDFs dos pedidos pendentes da Fila de pedidos.

Como funciona
-------------
1. `iniciar_robo_pedidos.bat` abre um Chrome com PERFIL PRÓPRIO (pasta
   data\\robo_chrome), já configurado para imprimir direto em PDF, sem janela
   ("kiosk printing"), numa pasta de trabalho (data\\robo_pdf).
2. O usuário faz o login nessa janela e deixa a tela em Faturamento →
   Pedidos de Venda, com a pesquisa por **Número**. A senha nunca passa pelo robô.
3. A cada 30 minutos (no horário de trabalho) o robô pega os pendentes da fila
   e, para cada um: pesquisa o número, confere que a linha encontrada é o
   pedido certo, vai em Outras Ações → "# Imprimir PV" → "Imprimir", espera o
   PDF, confere o número DENTRO do PDF e move para a pasta PEDIDOS como
   pedido_<n>.pdf (nunca sobrescreve). Erros ficam anotados na fila.

Segurança
---------
- Só clica em itens de uma LISTA FECHADA (CLIQUES_PERMITIDOS), comparando o
  texto exato. Excluir, Alterar, Copiar, Incluir etc. nunca são clicados; tela
  inesperada = para e anota o erro.
- `--simular` (DRY_RUN): só pesquisa e confere a linha; não imprime nada.
- A porta de controle do Chrome (9333) só aceita conexões desta máquina.
- O log tem só números de pedido (nada de cliente).

Uso
---
    venv\\Scripts\\python.exe -m scripts.robo_pedidos --abrir        (abre o Chrome do robô)
    venv\\Scripts\\python.exe -m scripts.robo_pedidos --simular --uma-vez
    venv\\Scripts\\python.exe -m scripts.robo_pedidos --uma-vez       (um ciclo real)
    venv\\Scripts\\python.exe -m scripts.robo_pedidos                 (fica rodando, a cada 30 min)
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils import fila_pedidos as fila  # noqa: E402
from dashboard.utils import nf_protheus  # noqa: E402
from dashboard.utils.db import get_connection, migrar_schema  # noqa: E402
from dashboard.utils.paths import DATA_DIR, LOG_DIR, pasta_pedidos  # noqa: E402

# =========================================================
# CONFIGURAÇÃO
# =========================================================

URL_PROTHEUS = "https://erp.exemplo.com.br/webapp/index.html"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PERFIL = DATA_DIR / "robo_chrome"
PASTA_TRABALHO = DATA_DIR / "robo_pdf"
PORTA = 9333
INTERVALO_MIN = 30
# Sessão do Protheus: a cada VERIFICAR_MIN o robô olha a tela (só leitura) e,
# se o Windows está DESBLOQUEADO, refaz a pesquisa (ação de leitura) para a
# sessão não expirar. Windows bloqueado (Win+L, proteção de tela com senha) ou
# computador desligado = a sessão expira como a empresa definiu.
# Histórico: 06/11 (opção B) exigia também teclado/mouse nos últimos 10 min; em
# 11/11 o usuário pediu para manter enquanto o Windows estiver desbloqueado, porque
# a sessão caía várias vezes por dia e ele precisava logar de novo.
VERIFICAR_MIN = 2      # o Protheus encerra após 5–10 min parado (usuário, 06/11)
STATUS_PATH = DATA_DIR / "robo_status.json"
# Botão "Baixar pedidos agora" (página Fila de pedidos): a página cria este
# arquivo; o robô vê em até 5 s, apaga o sinal e roda o ciclo na hora. Só o robô
# mexe no Chrome, então nunca há dois "clicando" ao mesmo tempo.
SINAL_AGORA = DATA_DIR / "robo_baixar_agora.flag"
# Botão "Desligar o robô" (17/11): desde que o robô roda sem janela (pythonw), não há
# janela para fechar. A página cria este arquivo; o robô vê em até 5 s e termina.
SINAL_PARAR = DATA_DIR / "robo_parar.flag"
HORARIO = (7, 19)            # só roda entre 7h e 19h
MAX_TENTATIVAS = 3           # depois disso o pedido fica para o usuário olhar
ESPERA_PDF_S = 90
# 18/11: depois que a tela fica pronta (login feito ou sessão de volta), o robô espera este
# tempo antes do 1º ciclo, para a pessoa terminar de mexer na tela.
ESPERA_INICIO_S = 30
LOG_PATH = LOG_DIR / "robo_pedidos.log"

# Únicos textos de botão/menu que o robô pode clicar (além da caixa de pesquisa
# e da lupa ao lado dela). Os marcados com True só valem DENTRO de um diálogo:
# "Sair" também é o botão do topo que fecha o Protheus e nunca pode ser clicado.
CLIQUES_PERMITIDOS = {"Outras Ações": False, "# Imprimir PV": False, "Imprimir": True, "Sair": True}


class TelaInesperada(Exception):
    """A tela do Protheus não está como o robô espera: ele para e avisa."""


def log(msg):
    linha = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(linha, flush=True)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


# =========================================================
# CHROME DO ROBÔ
# =========================================================

def preparar_perfil(perfil=PERFIL, pasta_pdf=PASTA_TRABALHO):
    """Grava as preferências do perfil: imprimir em "Salvar como PDF" na pasta de
    trabalho, sem perguntar. Só mexe nas chaves de impressão/download."""
    pasta_pdf = Path(pasta_pdf)
    pasta_pdf.mkdir(parents=True, exist_ok=True)
    arq = Path(perfil) / "Default" / "Preferences"
    arq.parent.mkdir(parents=True, exist_ok=True)
    prefs = {}
    if arq.exists():
        try:
            prefs = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
    estado = {
        "recentDestinations": [{"id": "Save as PDF", "origin": "local", "account": ""}],
        "selectedDestinationId": "Save as PDF",
        "version": 2,
        "isHeaderFooterEnabled": False,
        "isCssBackgroundEnabled": True,
    }
    prefs.setdefault("printing", {}).setdefault("print_preview_sticky_settings", {})["appState"] = json.dumps(estado)
    prefs.setdefault("savefile", {})["default_directory"] = str(pasta_pdf)
    prefs.setdefault("download", {}).update({"default_directory": str(pasta_pdf), "prompt_for_download": False})
    arq.write_text(json.dumps(prefs), encoding="utf-8")
    return arq


def chrome_aberto():
    import urllib.request

    # sem proxy: a conexão é com esta própria máquina (o proxy da rede atrapalha)
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(3):
        try:
            with abridor.open(f"http://127.0.0.1:{PORTA}/json/version", timeout=5):
                return True
        except OSError:
            time.sleep(1)
    return False


_pids_chrome = set()


def icone_do_robo():
    """Ícone de robô na janela do Chrome do robô (18/11). Reaplicado a cada volta, porque o
    Chrome às vezes volta ao ícone dele. Os PIDs só são procurados de novo se nada trocou."""
    global _pids_chrome
    from scripts import icone_robo

    if _pids_chrome and icone_robo.aplicar(PERFIL, _pids_chrome):
        return
    _pids_chrome = icone_robo.pids_chrome_do_robo(PERFIL)
    icone_robo.aplicar(PERFIL, _pids_chrome)


def abrir_chrome():
    if chrome_aberto():
        log("Chrome do robô já está aberto.")
        icone_do_robo()
        return
    preparar_perfil()
    subprocess.Popen([
        str(CHROME), f"--user-data-dir={PERFIL}", f"--remote-debugging-port={PORTA}",
        "--remote-debugging-address=127.0.0.1", "--kiosk-printing", "--no-first-run",
        "--no-default-browser-check", URL_PROTHEUS,
    ])
    for _ in range(30):
        if chrome_aberto():
            log("Chrome do robô aberto: faça o login e deixe em Pedidos de Venda, pesquisa por Número.")
            time.sleep(2)                 # a janela aparece logo depois da porta
            icone_do_robo()
            return
        time.sleep(1)
    raise RuntimeError("O Chrome do robô não abriu.")


# =========================================================
# TELA DO PROTHEUS
# =========================================================

# Procura elementos dentro dos "shadow roots" dos componentes do Protheus (wa-*)
JS_ACHAR = r"""
([modo, alvo, MARCA]) => {
  const limpa = s => (s || '').replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
  const visivel = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const todos = [];
  const walk = root => root.querySelectorAll('*').forEach(e => { todos.push(e); if (e.shadowRoot) walk(e.shadowRoot); });
  walk(document);
  const centro = e => { const r = e.getBoundingClientRect(); return {x: r.x + r.width / 2, y: r.y + r.height / 2}; };
  if (modo === 'pesquisa') {
    // caixa de pesquisa do browse: wa-text-input entre dois wa-button (colunas e lupa)
    for (const e of todos) {
      if (e.tagName.toLowerCase() !== 'wa-text-input' || !visivel(e)) continue;
      const p = e.parentElement; if (!p) continue;
      const irm = [...p.children];
      const i = irm.indexOf(e);
      if (i > 0 && i < irm.length - 1 && irm[i - 1].tagName.toLowerCase() === 'wa-button'
          && irm[i + 1].tagName.toLowerCase() === 'wa-button') {
        const inp = e.shadowRoot ? e.shadowRoot.querySelector('input') : null;
        return {caixa: centro(e), lupa: centro(irm[i + 1]),
                placeholder: (inp && inp.placeholder) || e.getAttribute('placeholder') || '',
                valor: inp ? inp.value : ''};
      }
    }
    return null;
  }
  if (modo === 'primeira_linha') {
    const g = todos.find(e => e.tagName.toLowerCase() === 'wa-tgrid' && visivel(e));
    if (!g || !g.shadowRoot) return null;
    const trs = [...g.shadowRoot.querySelectorAll('tr')];
    const cab = trs.length ? [...trs[0].querySelectorAll('th,td')].map(c => limpa(c.textContent)) : [];
    const lin = trs.length > 1 ? [...trs[1].querySelectorAll('td')].map(c => limpa(c.textContent)) : [];
    return {cabecalho: cab, linha: lin, linhas: Math.max(trs.length - 1, 0)};
  }
  if (modo === 'texto' || modo === 'texto_dialogo') {
    // elemento visível cujo texto/caption é exatamente `alvo` (o mais interno);
    // em 'texto_dialogo', só dentro de um wa-dialog visível
    let base = todos;
    if (modo === 'texto_dialogo') {
      // Só dentro do diálogo do RELATÓRIO: um wa-dialog visível que mostra o
      // texto "Relatório de Pedido de Vendas" e NÃO tem lista (wa-tgrid) dentro.
      // Atenção: a janela principal e a de Pedidos de Venda também são wa-dialog
      // (com o mesmo z-index), e a principal contém o "Sair" que fecha o Protheus.
      const conteudo = d => { const l = []; const sub = root => root.querySelectorAll('*').forEach(e => { l.push(e); if (e.shadowRoot) sub(e.shadowRoot); }); if (d.shadowRoot) sub(d.shadowRoot); sub(d); return l; };
      const ehRelatorio = d => { const l = conteudo(d);
        return !l.some(e => e.tagName.toLowerCase() === 'wa-tgrid')
          && l.some(e => visivel(e) && (limpa(e.getAttribute && e.getAttribute('caption')) === MARCA
                                        || (e.children.length === 0 && limpa(e.textContent) === MARCA))); };
      const rel = todos.filter(e => e.tagName.toLowerCase() === 'wa-dialog' && visivel(e) && ehRelatorio(e));
      if (rel.length !== 1) return null;        // nenhum (ou mais de um): não clica em nada
      base = conteudo(rel[0]);
    }
    let achado = null;
    for (const e of base) {
      if (!visivel(e)) continue;
      const cap = limpa(e.getAttribute && e.getAttribute('caption'));
      const txt = e.children.length === 0 ? limpa(e.textContent) : '';
      if (cap === alvo || txt === alvo) achado = e;
    }
    return achado ? centro(achado) : null;
  }
  if (modo === 'sessao_encerrada') {
    // aviso do Protheus: "...esta sessão foi encerrada por inatividade." (fica POR CIMA
    // da lista de pedidos, que continua no DOM: não basta achar a lista)
    return todos.some(e => visivel(e) && e.children.length === 0
                           && /sess[aã]o foi encerrada|encerrada por inatividade/i.test(e.textContent || ''))
        || /encerrada por inatividade/i.test(document.body ? document.body.innerText || '' : '');
  }
  if (modo === 'dialogo') {
    return todos.filter(e => e.tagName.toLowerCase() === 'wa-dialog' && visivel(e))
                .map(e => limpa(e.getAttribute('title') || e.getAttribute('caption') || ''));
  }
  return null;
}
"""


# Texto que identifica o diálogo do relatório do pedido (único lugar onde
# "Imprimir" e "Sair" podem ser clicados).
MARCA_DIALOGO_RELATORIO = "Relatório de Pedido de Vendas"


def achar(page, modo, alvo=None):
    return page.evaluate(JS_ACHAR, [modo, alvo, MARCA_DIALOGO_RELATORIO])


def clicar(page, texto, espera=1.0, tempo=10):
    """Clica num botão/menu pelo texto exato, SÓ se ele estiver na lista permitida
    (e, para "Imprimir"/"Sair", só dentro de um diálogo)."""
    if texto not in CLIQUES_PERMITIDOS:
        raise PermissionError(f"Clique em '{texto}' não é permitido ao robô.")
    modo = "texto_dialogo" if CLIQUES_PERMITIDOS[texto] else "texto"
    pos = None
    fim = time.time() + tempo
    while True:                      # a tela do Protheus demora a abrir: espera até `tempo` s
        pos = achar(page, modo, texto)
        if pos or time.time() >= fim:
            break
        time.sleep(0.5)
    if not pos:
        raise TelaInesperada(f"Não achei '{texto}' na tela.")
    page.mouse.click(pos["x"], pos["y"])
    time.sleep(espera)


def tela_pronta(page):
    """True se está em Pedidos de Venda com a pesquisa por Número (e a sessão ativa)."""
    if achar(page, "sessao_encerrada"):
        return False, "O Protheus encerrou a sessão por inatividade."
    p = achar(page, "pesquisa")
    linha = achar(page, "primeira_linha")
    if not p or not linha or "Numero" not in linha["cabecalho"]:
        return False, "A tela não está em Pedidos de Venda (lista com a coluna Numero)."
    # 18/11 (usuário): o robô começava a pesquisar logo que a lista abria, antes de a pessoa
    # trocar a pesquisa para Número (a coluna Numero já existe na lista). Agora exige o
    # placeholder "Pesquisar (Coluna): Numero*", que só aparece com a pesquisa por Número.
    if not pesquisa_por_numero(p.get("placeholder", "")):
        return False, "A pesquisa ainda não está por Número (menu das três barrinhas → Coluna → Número)."
    return True, ""


def pesquisa_por_numero(placeholder):
    """True se o texto da caixa de pesquisa diz que ela está por Número (com ou sem acento)."""
    sem_acento = unicodedata.normalize("NFKD", placeholder or "").encode("ascii", "ignore").decode().lower()
    return "numero" in sem_acento


def pesquisar(page, numero, tempo=15):
    p = achar(page, "pesquisa")
    if not p:
        raise TelaInesperada("Caixa de pesquisa não encontrada.")
    page.mouse.click(p["caixa"]["x"], p["caixa"]["y"])
    time.sleep(1.5)                       # o Protheus pede dois cliques com intervalo
    page.mouse.click(p["caixa"]["x"], p["caixa"]["y"])
    page.keyboard.press("Control+A")
    page.keyboard.type(str(numero), delay=40)
    time.sleep(1.5)                       # o Protheus precisa registrar o número antes da lupa
    page.mouse.click(p["lupa"]["x"], p["lupa"]["y"])
    inicio = time.time()
    fim = inicio + tempo
    clicou_de_novo = False
    while time.time() < fim:
        time.sleep(1)
        if not clicou_de_novo and time.time() - inicio > 6:
            page.mouse.click(p["lupa"]["x"], p["lupa"]["y"])   # 2ª e última tentativa na lupa
            clicou_de_novo = True
        r = achar(page, "primeira_linha")
        if r and r["cabecalho"]:
            idx = r["cabecalho"].index("Numero") if "Numero" in r["cabecalho"] else 1
            valor = r["linha"][idx] if len(r["linha"]) > idx else ""
            if valor.lstrip("0") == str(int(numero)):
                return r
    raise TelaInesperada(f"Pedido {numero} não apareceu na pesquisa (confira se a pesquisa está por Número).")


# =========================================================
# PDF
# =========================================================

def esperar_pdf_novo(pasta, antes, tempo=ESPERA_PDF_S):
    """Espera um PDF novo e estável (tamanho parado) aparecer na pasta."""
    pasta = Path(pasta)
    fim = time.time() + tempo
    while time.time() < fim:
        novos = [p for p in pasta.glob("*.pdf") if p.name not in antes]
        if novos:
            arq = max(novos, key=lambda p: p.stat().st_mtime)
            t1 = arq.stat().st_size
            time.sleep(1.5)
            if t1 > 0 and arq.stat().st_size == t1:
                return arq
        time.sleep(1)
    return None


def numero_no_pdf(arquivo):
    from scripts.ler_pedidos import _texto_pdf, ler_cabecalho

    return ler_cabecalho(_texto_pdf(arquivo))["numero"]


def mover_para_pedidos(arquivo, numero, destino_pasta):
    """Move para PEDIDOS como pedido_<n>.pdf; se já existir, _v2, _v3... (nunca sobrescreve)."""
    destino_pasta = Path(destino_pasta)
    destino = destino_pasta / f"pedido_{numero}.pdf"
    v = 2
    while destino.exists():
        destino = destino_pasta / f"pedido_{numero}_v{v}.pdf"
        v += 1
    shutil.move(str(arquivo), str(destino))
    return destino


# =========================================================
# CICLO
# =========================================================

def guardar_nf(r, numero, simular=False):
    """Lê a coluna da NF na linha do pedido pesquisado e grava (24/11). Devolve o texto para o log.
    Só leitura no Protheus: usa a linha que a pesquisa já mostrou."""
    tem, nf, serie = nf_protheus.ler_nf(r.get("cabecalho"), r.get("linha"))
    if not tem:
        return "lista sem a coluna Nota Fiscal (colunas: " + ", ".join(c for c in r.get("cabecalho") or [] if c) + ")"
    if not simular:
        with closing(get_connection()) as conn:
            nf_protheus.registrar(conn, numero, nf, serie)
    return f"NF {nf}" + (f" série {serie}" if serie else "") if nf else "ainda sem NF"


def baixar_pedido(page, numero, simular=False, mover=True):
    r = pesquisar(page, numero)
    try:
        log(f"Pedido {numero}: {guardar_nf(r, numero, simular)}")
    except Exception as exc:          # a NF é um extra: nunca atrapalha o download
        log(f"Pedido {numero}: não consegui guardar a NF ({type(exc).__name__}: {exc})")
    if simular:
        return f"simulação: pedido {numero} encontrado"
    antes = {p.name for p in PASTA_TRABALHO.glob("*.pdf")}
    clicar(page, "Outras Ações", espera=1.5)
    clicar(page, "# Imprimir PV", espera=2.5)
    clicar(page, "Imprimir", espera=2.0)
    arq = esperar_pdf_novo(PASTA_TRABALHO, antes)
    if achar(page, "texto_dialogo", "Sair"):   # fecha o diálogo do relatório, se ficou aberto
        clicar(page, "Sair")
    if arq is None:
        raise TelaInesperada("O PDF não foi gerado (a impressão direta para PDF não funcionou).")
    lido = numero_no_pdf(arq)
    if lido != int(numero):
        raise TelaInesperada(f"O PDF gerado é do pedido {lido}, não do {numero}: deixei em {arq.name}.")
    if not mover:
        return f"teste: PDF conferido e deixado em {arq}"
    destino = mover_para_pedidos(arq, numero, pasta_pedidos())
    return f"salvo {destino.name}"


def conectar_pagina(pw):
    if not chrome_aberto():
        raise TelaInesperada("O Chrome do robô não está aberto (use iniciar_robo_pedidos.bat).")
    navegador = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORTA}")
    for ctx in navegador.contexts:
        for page in ctx.pages:
            if "erp.exemplo.com.br" in page.url:
                return navegador, page
    raise TelaInesperada("Nenhuma aba do Protheus aberta no Chrome do robô.")


def ciclo(simular=False):
    from playwright.sync_api import sync_playwright

    migrar_schema()
    with closing(get_connection()) as conn:
        nomes = fila.listar_pasta(pasta_pedidos())
        # 17/11 (usuário): antes de baixar a próxima remessa, confere a anterior. O que deu
        # problema vai para o log e para a página (status); nada é rebaixado sozinho.
        conferencia = fila.conferir_downloads(conn, nomes, desde=datetime.now().date() - timedelta(days=7),
                                              max_tentativas=MAX_TENTATIVAS)
        problemas = conferencia[conferencia["gravidade"] == fila.PROBLEMA]
        for p in problemas.itertuples():
            log(f"Conferência: pedido {p.numero}: {p.problema}")
        pend = fila.pendentes(conn, nomes)
        tentativas = {r[0]: r[1] for r in conn.execute("SELECT numero, tentativas FROM fila_pedidos")}
        from dashboard.utils import consulta
        conferir = nf_protheus.a_conferir(conn, ja_com_nf=set(consulta.vinculos(conn)[0].values()))
    pend = [n for n in pend if tentativas.get(n, 0) < MAX_TENTATIVAS]
    conferir = [n for n in conferir if n not in pend]   # quem vai ser baixado já tem a NF lida no download
    if not pend and not conferir:
        log("Nenhum pedido pendente na fila.")
        return {"pendentes": 0, "ok": 0, "erros": 0}
    if pend:
        log(f"{len(pend)} pedido(s) pendente(s){' (SIMULAÇÃO)' if simular else ''}: {pend}")
    ok = erros = 0
    with sync_playwright() as pw:
        navegador, page = conectar_pagina(pw)
        pronta, motivo = tela_pronta(page)
        if not pronta:
            log(f"Parado: {motivo}")
            return {"pendentes": len(pend), "ok": 0, "erros": 0, "motivo": motivo}
        for numero in pend:
            if not tela_pronta(page)[0]:          # sessão caiu no meio do ciclo: para tudo
                log("Parado no meio do ciclo: a sessão do Protheus caiu.")
                break
            try:
                msg = baixar_pedido(page, numero, simular=simular)
                ok += 1
                log(f"Pedido {numero}: {msg}")
                if not simular:
                    with closing(get_connection()) as conn:
                        fila.registrar_tentativa(conn, numero)
            except (TelaInesperada, PermissionError) as exc:
                erros += 1
                log(f"Pedido {numero}: ERRO {exc}")
                if not simular:
                    with closing(get_connection()) as conn:
                        fila.registrar_tentativa(conn, numero, str(exc))
                if isinstance(exc, PermissionError):
                    break
        nfs = conferir_nfs(page, conferir, simular) if conferir else {}
    return {"pendentes": len(pend), "ok": ok, "erros": erros, **nfs}


def conferir_nfs(page, numeros, simular=False):
    """Pesquisa cada pedido só para ler a NF na lista (24/11). Nenhum clique além da pesquisa.
    Sem a coluna Nota Fiscal na lista, para na 1ª (não adianta pesquisar as outras)."""
    log(f"Conferindo a NF de {len(numeros)} pedido(s) no Protheus: {numeros}")
    lidas = novas = 0
    for numero in numeros:
        if not tela_pronta(page)[0]:
            log("Conferência de NF parada: a sessão do Protheus caiu.")
            break
        try:
            texto = guardar_nf(pesquisar(page, numero), numero, simular)
        except TelaInesperada as exc:
            log(f"Pedido {numero}: NF não conferida ({exc})")
            continue
        log(f"Pedido {numero}: {texto}")
        if texto.startswith("lista sem a coluna"):
            break
        lidas += 1
        novas += texto.startswith("NF ")
    return {"nf_conferidas": lidas, "nf_achadas": novas}


# =========================================================
# SESSÃO: verificar, manter viva (só com o usuário presente), avisar
# =========================================================

def proximas_acoes(agora, ultimo_ciclo, ultima_verificacao, presente, no_horario, pedido_agora=False):
    """Decide o que fazer neste minuto (função pura, testada).

    - "ciclo": baixar os pendentes (a cada INTERVALO_MIN, no horário);
    - "verificar": olhar se a sessão está viva (a cada VERIFICAR_MIN, no horário);
    - "manter": refazer a pesquisa para a sessão não expirar, só se o usuário
      está presente e não vai haver ciclo agora (o ciclo já é atividade real).
    """
    acoes = []
    if pedido_agora:                      # botão "Baixar pedidos agora": vale até fora do horário
        return ["verificar", "ciclo"]
    if not no_horario:
        return acoes
    if ultimo_ciclo is None or agora - ultimo_ciclo >= INTERVALO_MIN * 60:
        acoes.append("ciclo")
    if ultima_verificacao is None or agora - ultima_verificacao >= VERIFICAR_MIN * 60:
        acoes.append("verificar")
        if presente and "ciclo" not in acoes:
            acoes.append("manter")
    return acoes


def manter_viva(page):
    """Refaz a pesquisa atual (só leitura) para o Protheus registrar atividade."""
    p = achar(page, "pesquisa")
    if not p:
        raise TelaInesperada("Caixa de pesquisa não encontrada.")
    page.mouse.click(p["lupa"]["x"], p["lupa"]["y"])
    time.sleep(2)


def trava_unica(nome=r"Local\CR_RoboPedidos"):
    """Um robô só por vez (mutex do Windows, como o renomeador). Devolve o handle ou None se
    já existe outro robô rodando. O Windows solta o mutex sozinho quando o processo termina."""
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, nome)
    if not h or ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
        return None
    return h


def gravar_status(estado, mensagem, **extra):
    """Situação do robô para a página Fila de pedidos (data/robo_status.json)."""
    dados = {"estado": estado, "mensagem": mensagem, "atualizado_em": datetime.now().isoformat(timespec="seconds"), **extra}
    try:
        STATUS_PATH.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def verificar_sessao(simular=False, manter=False):
    """Olha a tela (só leitura) e, se pedido, mantém a sessão. Devolve (estado, mensagem)."""
    from playwright.sync_api import sync_playwright

    if not chrome_aberto():
        return "sem_chrome", "O Chrome do robô está fechado. Abra pelo iniciar_robo_pedidos.bat."
    with sync_playwright() as pw:
        try:
            _, page = conectar_pagina(pw)
        except TelaInesperada as exc:
            return "sem_sessao", str(exc)
        pronta, motivo = tela_pronta(page)
        if not pronta:
            return "sem_sessao", ("A sessão do Protheus caiu ou a tela saiu de Pedidos de Venda. "
                                  "Faça o login no Chrome do robô e volte para Pedidos de Venda (pesquisa por Número).")
        if manter and not simular:
            manter_viva(page)
            return "ok", "Sessão mantida (Windows desbloqueado)."
    return "ok", "Sessão ativa."


def main(argv=None):
    ap = argparse.ArgumentParser(description="Robô de download dos pedidos do Protheus.")
    ap.add_argument("--abrir", action="store_true", help="só abre o Chrome do robô")
    ap.add_argument("--simular", action="store_true", help="DRY_RUN: pesquisa e confere, não imprime")
    ap.add_argument("--uma-vez", action="store_true", help="um ciclo e termina")
    ap.add_argument("--teste", type=int, metavar="PEDIDO",
                    help="baixa só este pedido e deixa o PDF em data/robo_pdf (não mexe em PEDIDOS nem na fila)")
    args = ap.parse_args(argv)

    abrir_chrome()
    if args.abrir:
        return 0
    if args.teste:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            _, page = conectar_pagina(pw)
            pronta, motivo = tela_pronta(page)
            if not pronta:
                log(f"Parado: {motivo}")
                return 1
            log(f"TESTE pedido {args.teste}: {baixar_pedido(page, args.teste, simular=args.simular, mover=False)}")
        return 0
    if args.uma_vez:
        log(f"Resultado: {ciclo(simular=args.simular)}")
        return 0
    from scripts import presenca

    trava = trava_unica()
    if trava is None:
        log("Já existe um robô rodando: este não começa (só um mexe no Chrome).")
        return 0
    SINAL_PARAR.unlink(missing_ok=True)   # sinal velho de um desligar anterior não vale
    log(f"Robô rodando: pedidos a cada {INTERVALO_MIN} min, sessão verificada a cada {VERIFICAR_MIN} min "
        f"(mantida enquanto o Windows estiver desbloqueado), das {HORARIO[0]}h às {HORARIO[1]}h. "
        "Para parar: botão Desligar o robô na Fila de pedidos.")
    ultimo_ciclo = ultima_verificacao = None
    # 11/11: ao abrir, o Chrome ainda está sem login. Isso não é "queda": o robô
    # espera o login sem caixa de aviso e confere a cada 15 s até a tela ficar pronta.
    estado_anterior = "aguardando_login"
    gravar_status("aguardando_login", "Aguardando o login no Chrome do robô (Pedidos de Venda, pesquisa por Número).")
    presente_anterior = None
    while True:
        if SINAL_PARAR.exists():
            SINAL_PARAR.unlink(missing_ok=True)
            log("Robô desligado pelo botão da página.")
            gravar_status("parado", "Robô desligado pela página.")
            return 0
        agora = time.time()
        no_horario = HORARIO[0] <= datetime.now().hour < HORARIO[1]
        presente = not presenca.windows_bloqueado()
        pedido_agora = SINAL_AGORA.exists()
        if pedido_agora:
            SINAL_AGORA.unlink(missing_ok=True)
            log("Botão 'Baixar pedidos agora' acionado na página.")
            gravar_status("baixando", "Baixando pedidos agora (pedido pela página).")
        acoes = proximas_acoes(agora, ultimo_ciclo, ultima_verificacao, presente, no_horario, pedido_agora)
        if estado_anterior != "ok" and "verificar" not in acoes:
            acoes.append("verificar")      # sem sessão: confere de novo a cada volta (15 s)
        acabou_de_ficar_pronta = False
        icone_do_robo()
        try:
            if "verificar" in acoes:
                ultima_verificacao = agora
                # 11/11: anota quando a manutenção para ou volta (presença), para
                # cada queda dizer se o usuário estava no computador ou não.
                if presente != presente_anterior:
                    if presente:
                        log("Windows desbloqueado: a sessão do Protheus volta a ser mantida.")
                    elif presente_anterior is not None:
                        log("Windows bloqueado: a sessão do Protheus deixa de ser mantida e cai em 5–10 min.")
                    presente_anterior = presente
                # só mantém (clica na lupa) se a tela JÁ estava pronta: não mexer enquanto a pessoa configura
                estado, msg = verificar_sessao(simular=args.simular,
                                               manter="manter" in acoes and estado_anterior == "ok")
                if estado != "ok" and estado_anterior == "aguardando_login":
                    estado, msg = "aguardando_login", ("Aguardando o login no Chrome do robô "
                                                       "(Pedidos de Venda, pesquisa por Número).")
                elif estado != "ok" and estado_anterior == "ok":      # avisa uma vez por queda
                    log(f"AVISO: {msg} (no momento: "
                        + ("Windows desbloqueado; a manutenção não segurou a sessão)"
                           if presente else "Windows bloqueado)"))
                    presenca.avisar("Robô de pedidos", msg)
                elif estado == "ok" and estado_anterior == "aguardando_login":
                    log(f"Login feito: tela de Pedidos de Venda pronta, o robô começa em {ESPERA_INICIO_S} s.")
                    acabou_de_ficar_pronta = True
                elif estado == "ok" and estado_anterior != "ok":
                    log(f"Sessão do Protheus de volta: o robô continua em {ESPERA_INICIO_S} s.")
                    acabou_de_ficar_pronta = True
                estado_anterior = estado
                gravar_status(estado, msg, presente=presente)
            if "ciclo" in acoes and acabou_de_ficar_pronta:
                gravar_status("ok", f"Tela pronta: o robô começa em {ESPERA_INICIO_S} s.", presente=presente)
            elif "ciclo" in acoes:
                if estado_anterior == "ok":
                    ultimo_ciclo = agora   # sem sessão o ciclo não conta: roda assim que a tela voltar
                    resultado = ciclo(simular=args.simular)
                    log(f"Resultado: {resultado}")
                    gravar_status("ok", "Último ciclo concluído.", ultimo_ciclo=datetime.now().isoformat(timespec="seconds"),
                                  **{k: v for k, v in resultado.items() if k in ("pendentes", "ok", "erros")})
            if not no_horario and not pedido_agora:
                gravar_status("fora_do_horario", f"Fora do horário ({HORARIO[0]}h–{HORARIO[1]}h).")
        except Exception as exc:  # o robô não pode morrer por um erro: anota e segue
            log(f"ERRO: {type(exc).__name__}: {exc}")
            gravar_status("erro", f"{type(exc).__name__}: {exc}")
        voltas = 12 if estado_anterior == "ok" else 3   # sem sessão: volta em 15 s
        if acabou_de_ficar_pronta:
            voltas = ESPERA_INICIO_S // 5        # 1º ciclo depois da espera (e da tela conferida de novo)
        for _ in range(voltas):           # espera 1 min, olhando o botão a cada 5 s
            if SINAL_AGORA.exists() or SINAL_PARAR.exists():
                break
            time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
