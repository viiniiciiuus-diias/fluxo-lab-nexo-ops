"""Aviso de pedido liberado PARA FATURAR em qualquer PC (14/12, pedido do usuário: "temos a mensagem de quando um
pedido é liberado para separação; precisamos de uma de quando é liberado para faturamento. Até o momento só a minha
máquina tem a notificação do Windows e todos precisamos").

Duas partes, para quem tem a permissão de portal `aviso_faturar`:
- **Caixa verde no canto** (todas as páginas dos dois painéis, menos o Faturar, que já tem a lista): "Pedido N
  liberado para faturar", com Ver (abre o pedido no Faturar) e ✕. Os já vistos ficam num cookie deste navegador
  (`cr_fat_vistos`, como o aviso da logística), então trocar de tela não traz o aviso de volta.
- **Notificação do Windows pelo navegador**: no menu da pessoa (nome, no menu do topo; até 17/12 no fim do menu lateral), "Ativar notificações do Windows neste
  computador" pede a permissão do próprio navegador (Chrome/Edge). Com ela, cada liberação nova vira uma
  notificação do Windows enquanto houver uma aba do portal aberta (mesmo minimizada). Nada é instalado; a lista do
  que já foi notificado fica no próprio navegador (localStorage). Na 1ª ativação não avisa o que já estava liberado.
  A notificação do computador do faturamento (`scripts/avisar_liberados.py`) continua: ela funciona sem navegador.

Regra (só leitura do banco do faturamento): liberação = etapa "entregue" da separação (não desfeita) nas últimas
`JANELA_H` horas, de pedido que ainda não foi faturado: sem encerramento ativo, sem NF lida do Protheus e sem NF
autorizada com o CNPJ e o valor do pedido emitida desde a data do pedido; pedido "aguardando agendamento" sem data
também fica fora (não é para faturar agora).

CÓPIA IGUAL nos dois painéis: analise_faturamento/dashboard/utils/aviso_faturar.py (LF) e
frete_analytics/src/utils/aviso_faturar.py (CRLF). MUDAR NOS DOIS.
"""
from __future__ import annotations

import html
import inspect
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import streamlit as st

PERMISSAO = "aviso_faturar"
ATUALIZAR_S = 30
JANELA_H = 36                 # liberações mais antigas que isso não avisam (o Faturar continua mostrando)
NOTIFICAR_ATE_MIN = 180       # a notificação do Windows só sai para liberação com até 3 h
LINK_FATURAR = "/faturamento/Faturar"
COOKIE_VISTOS = "cr_fat_vistos"
MAX_VISTOS = 80
ENVIO = {"NOSSO CARRO": "Nosso carro", "TRANSPORTADORA": "Transportadora", "CORREIOS": "Correios",
         "RETIRADA": "Retirada", "A DEFINIR": "Transporte a definir"}

CSS = """<style>
.st-key-cr_fat_novos { position: fixed; z-index: 1000050; right: 18px; bottom: 18px; width: min(380px, 90vw);
  background: var(--cr-chapa, #1b1e26); border: 1px solid #12B76A; border-left: 6px solid #12B76A; border-radius: 10px;
  padding: 12px 14px 8px; box-shadow: 0 10px 34px rgba(0,0,0,.45); }
body:has(.st-key-cr_lib_novos) .st-key-cr_fat_novos { bottom: 176px; }   /* as duas caixas: uma em cima da outra */
.cr-notif { margin: 4px 0 2px; font-size: .82rem; line-height: 1.35; }
.cr-notif button { width: 100%; min-height: 34px; border-radius: 8px; cursor: pointer; font: inherit;
  border: 1px solid rgba(18,183,106,.55); background: transparent; color: inherit; }
.cr-notif button:hover { background: rgba(18,183,106,.12); }
.cr-notif button:focus-visible { outline: 2px solid #12B76A; outline-offset: 2px; }
.cr-notif .cr-notif-txt { display: block; opacity: .8; margin-top: 4px; }
</style>"""

# Botão do menu lateral: pede a permissão do navegador (só no clique, como o navegador exige) e diz a situação.
_JS_ATIVAR = """<div class="cr-notif"><button type="button" class="cr-notif-bt" hidden>🔔 Ativar notificações do
Windows neste computador</button><span class="cr-notif-txt"></span></div>
<script>
(() => {
  const situacao = () => {
    if (!('Notification' in window)) return ['', 'Este navegador não mostra notificações.'];
    if (!window.isSecureContext) return ['', 'Notificações do Windows indisponíveis neste endereço (certificado do portal não instalado neste PC).'];
    if (Notification.permission === 'granted') return ['', '🔔 Notificações do Windows ligadas neste computador (pedido liberado para faturar).'];
    if (Notification.permission === 'denied') return ['', 'Notificações bloqueadas no navegador: clique no cadeado ao lado do endereço > Notificações > Permitir.'];
    return ['botao', 'Avisa no Windows quando a logística liberar um pedido para faturar (com o portal aberto).'];
  };
  const pintar = () => document.querySelectorAll('.cr-notif').forEach(caixa => {
    const [modo, texto] = situacao();
    const bt = caixa.querySelector('.cr-notif-bt');
    bt.hidden = modo !== 'botao';
    caixa.querySelector('.cr-notif-txt').textContent = texto;
    if (!bt.dataset.ligado) {
      bt.dataset.ligado = '1';
      bt.addEventListener('click', async () => {
        const r = await Notification.requestPermission();
        if (r === 'granted') {
          localStorage.setItem('cr_fat_base', '1');   // não avisa o que já estava liberado
          new Notification('Portal Nexo Ops', {body: 'Notificações ligadas. Pedido liberado para faturar vai aparecer aqui.',
                                         tag: 'cr-fat-teste'});
        }
        pintar();
      });
    }
  });
  pintar();
})();
</script>"""

# Roda a cada atualização da caixa: notifica o que ainda não foi notificado neste navegador.
_JS_NOTIFICAR = """<script>
(() => {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  const K = 'cr_fat_notificados';
  let feitos = [];
  try { feitos = JSON.parse(localStorage.getItem(K) || '[]'); } catch (e) { feitos = []; }
  const itens = %(itens)s;
  if (localStorage.getItem('cr_fat_base') === '1') {          // acabou de ativar: começa do que já existe
    feitos = feitos.concat(itens.map(i => i.id));
    localStorage.removeItem('cr_fat_base');
  } else {
    for (const i of itens) {
      if (feitos.includes(i.id)) continue;
      feitos.push(i.id);
      try {
        const n = new Notification(i.titulo, {body: i.corpo, tag: 'cr-fat-' + i.pedido});
        n.onclick = () => { window.focus(); location.href = i.url; n.close(); };
      } catch (e) { /* o navegador recusou: a caixa na tela continua */ }
    }
  }
  localStorage.setItem(K, JSON.stringify(feitos.slice(-300)));
  /* %(marca)s */
})();
</script>"""

_JS_VISTOS = """<script>
(() => {
  const seguro = location.protocol === 'https:' ? '; Secure' : '';
  document.cookie = '%(cookie)s=%(valor)s; path=/; max-age=1209600; SameSite=Lax' + seguro;
  %(ir)s
})();
</script>"""


# ---------------------------------------------------------------- regra (só leitura)
def _conectar():
    try:                                   # painel do faturamento
        from .paths import DB_PATH
        return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10))
    except ImportError:                    # painel de fretes (lê o banco do faturamento só para leitura)
        from cotacao import atualizador
        return atualizador.conectar_faturamento()


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def liberados(conn, agora=None, janela_h=JANELA_H):
    """Pedidos liberados para faturar nas últimas `janela_h` horas que ainda não têm NF (mais novo primeiro).
    Cada item: id (do evento), pedido, quando, idade_min, cliente, envio, conferiu."""
    agora = agora or datetime.now()
    if not _tem(conn, "separacao_eventos"):
        return []
    desde = (agora - timedelta(hours=janela_h)).isoformat(timespec="seconds")
    tem_pdf, tem_msg = _tem(conn, "pedidos_pdf"), _tem(conn, "separacao_mensagens")
    pdf = ("(SELECT {c} FROM pedidos_pdf p WHERE p.numero = e.numero AND p.erro IS NULL ORDER BY p.versao DESC LIMIT 1)"
           if tem_pdf else "NULL")
    msg = ("(SELECT {c} FROM separacao_mensagens m WHERE m.numero = e.numero AND m.desfeito_em IS NULL "
           "ORDER BY m.id DESC LIMIT 1)" if tem_msg else "NULL")
    linhas = conn.execute(
        f"""SELECT e.id, e.numero, e.quando, {pdf.format(c='nome_cliente')}, {pdf.format(c='cnpj_cliente')},
                   {pdf.format(c='valor_total')}, {pdf.format(c='data')}, {msg.format(c='envio')},
                   {msg.format(c='separador')}
            FROM separacao_eventos e
            WHERE e.etapa = 'entregue' AND e.desfeito_em IS NULL AND e.quando >= ?
              AND e.id = (SELECT MAX(x.id) FROM separacao_eventos x WHERE x.numero = e.numero AND x.etapa = 'entregue'
                          AND x.desfeito_em IS NULL)
            ORDER BY e.quando DESC""", (desde,)).fetchall()
    fora = set()
    numeros = [int(r[1]) for r in linhas]
    if numeros:
        marcas = ",".join("?" * len(numeros))
        for tabela, sql in (
                ("pedidos_encerrados", f"SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL AND numero IN ({marcas})"),
                ("pedidos_nf_protheus", f"SELECT pedido FROM pedidos_nf_protheus WHERE nf IS NOT NULL AND pedido IN ({marcas})"),
                ("aguardando_agendamento", f"SELECT pedido FROM aguardando_agendamento WHERE desfeito_em IS NULL "
                                           f"AND data_agendada IS NULL AND pedido IN ({marcas})")):
            if _tem(conn, tabela):
                fora |= {int(x[0]) for x in conn.execute(sql, numeros)}
    saida = []
    for ev, num, quando, cliente, cnpj, valor, data_ped, envio, conferiu in linhas:
        num = int(num)
        if num in fora:
            continue
        if cnpj and valor and _tem(conn, "notas") and conn.execute(
                "SELECT 1 FROM notas WHERE documento_destinatario = ? AND ABS(valor_total - ?) < 0.005 "
                "AND status = 'AUTORIZADA' AND substr(data, 1, 10) >= ? LIMIT 1",
                (str(cnpj), float(valor), str(data_ped or "")[:10])).fetchone():
            continue                                    # já faturado (mesma regra CNPJ + valor do vínculo)
        try:
            idade = int((agora - datetime.fromisoformat(str(quando)[:19])).total_seconds() // 60)
        except ValueError:
            idade = 0
        saida.append({"id": int(ev), "pedido": num, "quando": str(quando), "idade_min": max(idade, 0),
                      "cliente": (cliente or "").strip(), "envio": ENVIO.get((envio or "").upper(), envio or ""),
                      "conferiu": conferiu or ""})
    return saida


def texto_notificacao(item):
    """(título, corpo) da notificação do Windows."""
    corpo = " · ".join(x for x in (item["cliente"] or "cliente ainda não lido",
                                   item["envio"], f"conferido por {item['conferiu']}" if item["conferiu"] else "") if x)
    return f"Pedido {item['pedido']} liberado para faturar", corpo


def link(pedidos):
    return f"{LINK_FATURAR}?numero={pedidos[0]}" if len(pedidos) == 1 else LINK_FATURAR


# ---------------------------------------------------------------- vistos (cookie, como o aviso da logística)
def numeros_do_cookie(texto):
    return [int(x) for x in str(texto or "").split(",") if x.strip().isdigit()]


def _vistos():
    sessao = st.session_state.setdefault("cr_fat_vistos_lista", [])
    if not st.session_state.get("cr_fat_vistos_lido"):
        try:
            do_cookie = numeros_do_cookie(st.context.cookies.get(COOKIE_VISTOS))
        except Exception:
            do_cookie = []
        sessao[:0] = [n for n in do_cookie if n not in sessao]
        st.session_state["cr_fat_vistos_lido"] = True
    return sessao


def _marcar_vistos(numeros, ir_para=None):
    lista = _vistos()
    for n in numeros:
        if int(n) in lista:
            lista.remove(int(n))
        lista.append(int(n))
    del lista[:-MAX_VISTOS]
    st.session_state["cr_fat_vistos_gravar"] = True
    if ir_para:
        st.session_state["cr_fat_ir_para"] = ir_para


def _gravar_cookie():
    if not st.session_state.pop("cr_fat_vistos_gravar", False):
        return
    ir = st.session_state.pop("cr_fat_ir_para", None)
    st.html(_JS_VISTOS % {"cookie": COOKIE_VISTOS, "valor": ",".join(map(str, _vistos())),
                          "ir": f"location.href = {json.dumps(ir)};" if ir else ""}, unsafe_allow_javascript=True)


# ---------------------------------------------------------------- tela
def _na_faturar():
    """A página aberta é o Faturar? (lá a lista já está na tela: só a notificação, sem a caixa)"""
    return any(f.filename.replace("\\", "/").endswith("pages/17_Faturar.py") for f in inspect.stack(0))


def alerta(sem_caixa=None):
    """Chamado em todas as páginas. sem_caixa: None = automático (sem caixa só no Faturar)."""
    if sem_caixa is None:
        sem_caixa = _na_faturar()
    try:
        from utils.portal import area, login_ligado, pode
    except ImportError:
        from .portal import area, login_ligado, pode
    if not login_ligado() or not pode(PERMISSAO):
        return
    try:
        st.html(CSS)
        # 17/12: o botão das notificações do Windows fica no menu da pessoa (nome, no canto do menu do topo)
        area("conta").html(_JS_ATIVAR, unsafe_allow_javascript=True)
        _caixa(sem_caixa)
    except Exception as erro:   # o aviso nunca derruba uma página
        area("avisos").caption(f"Aviso de pedido liberado para faturar indisponível agora ({type(erro).__name__})")


@st.fragment(run_every=ATUALIZAR_S)
def _caixa(sem_caixa=False):
    agora = datetime.now()
    with _conectar() as conn:
        lista = liberados(conn, agora)
    st.html(CSS)
    recentes = [r for r in lista if r["idade_min"] <= NOTIFICAR_ATE_MIN]
    itens = []
    for r in recentes:
        titulo, corpo = texto_notificacao(r)
        itens.append({"id": r["id"], "pedido": r["pedido"], "titulo": titulo, "corpo": corpo,
                      "url": link([r["pedido"]])})
    # o comentário com a hora muda o conteúdo a cada volta, para o navegador rodar o script de novo
    st.html(_JS_NOTIFICAR % {"itens": json.dumps(itens, ensure_ascii=False).replace("</", "<\\/"),
                             "marca": f"{agora:%H%M%S}"}, unsafe_allow_javascript=True)
    _gravar_cookie()
    if sem_caixa:
        return
    vistos = set(_vistos())
    mostrar = [r for r in lista if r["pedido"] not in vistos]
    if not mostrar:
        return
    with st.container(key="cr_fat_novos"):
        n = len(mostrar)
        nums = [r["pedido"] for r in mostrar]
        if n == 1:
            r = mostrar[0]
            st.markdown(f"**🧾 Pedido {r['pedido']} liberado para faturar**  \n"
                        f":gray[{html.escape(texto_notificacao(r)[1])}]")
        else:
            st.markdown(f"**🧾 {n} pedidos liberados para faturar**  \n"
                        f":gray[{', '.join(str(x) for x in nums[:6])}{' ...' if n > 6 else ''}]")
        c1, c2 = st.columns([3, 1])
        c1.button("Ver no Faturar", key="cr_fat_ver_bt", icon=":material/receipt_long:", width="stretch",
                  on_click=_marcar_vistos, args=(nums, link(nums)),
                  help="Abre o pedido no Faturar. O aviso destes pedidos não volta.")
        c2.button("✕", key="cr_fat_fechar_bt", width="stretch", on_click=_marcar_vistos, args=(nums,),
                  help="Fechar. O aviso destes pedidos não volta (pedido novo liberado avisa de novo).")
