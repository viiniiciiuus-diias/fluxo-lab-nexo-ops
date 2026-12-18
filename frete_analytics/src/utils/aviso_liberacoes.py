"""Aviso de pedido liberado também nas páginas de fretes (11/12, pedido do usuário: a logística usa Saídas do dia,
Romaneio e Agendamentos e não pode deixar passar um pedido liberado, principalmente o URGENTE).

Só leitura do banco do analise_faturamento (tabela `pedidos_liberados`). A regra é CÓPIA de
`analise_faturamento/dashboard/utils/liberacoes.py` (`avisos`/`andaram`) e a caixa é cópia da de
`tela_liberacoes.py`: MUDAR NOS DOIS. Aqui não há botão de ciente (o ciente é gravado no banco do faturamento,
que este painel só lê): a caixa leva para a Separação de pedidos, onde a logística dá o ciente.
Para quem tem a permissão de portal `aviso_liberacoes`.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

ATUALIZAR_S = 30
PERMISSAO_AVISO = "aviso_liberacoes"
LINK_SEPARACAO = "/faturamento/Separacao_de_Pedidos"
CSS = """<style>
.st-key-cr_lib_urgente { position: fixed; z-index: 1000060; top: 22vh; left: 50%; transform: translateX(-50%);
  width: min(560px, 92vw); background: #B42318; color: #fff; border-radius: 12px; padding: 18px 20px 14px;
  box-shadow: 0 18px 60px rgba(0,0,0,.55); border: 2px solid #FDA29B; }
.st-key-cr_lib_urgente p, .st-key-cr_lib_urgente span, .st-key-cr_lib_urgente a { color: #fff !important; }
.st-key-cr_lib_novos { position: fixed; z-index: 1000050; right: 18px; bottom: 18px; width: min(360px, 90vw);
  background: var(--cr-chapa, #1b1e26); border: 1px solid #F79009; border-left: 6px solid #F79009; border-radius: 10px;
  padding: 12px 14px 8px; box-shadow: 0 10px 34px rgba(0,0,0,.45); }
</style>"""


# 14/12 (usuário: "a mensagem não some, não tem um X, mesmo clicando em Ver ela continua quando troca de tela"):
# o "Depois" ficava só na memória da página aberta; trocar de tela ou de painel abre outra sessão e o aviso voltava.
# Agora os pedidos já vistos (✕ ou Ver) ficam num cookie deste navegador, que vale nos dois painéis (caminho "/").
# Pedido NOVO liberado depois volta a avisar. O urgente continua até o ciente (decisão do usuário, 11/12).
# MUDAR NOS DOIS: analise_faturamento/dashboard/utils/tela_liberacoes.py e frete_analytics/src/utils/aviso_liberacoes.py
COOKIE_VISTOS = "cr_lib_vistos"
MAX_VISTOS = 80            # guarda os últimos 80 números (o cookie fica pequeno)
_JS_VISTOS = """<script>
(() => {
  const seguro = location.protocol === 'https:' ? '; Secure' : '';
  document.cookie = '%(cookie)s=%(valor)s; path=/; max-age=1209600; SameSite=Lax' + seguro;
  %(ir)s
})();
</script>"""


def numeros_do_cookie(texto):
    """'101,102' -> [101, 102] (ignora lixo; a ordem é a de quando foram vistos)."""
    return [int(x) for x in str(texto or "").split(",") if x.strip().isdigit()]


def _vistos():
    """Pedidos já vistos neste navegador: o cookie (lido na abertura da página) + os desta página."""
    sessao = st.session_state.setdefault("cr_lib_vistos_lista", [])
    if not st.session_state.get("cr_lib_vistos_lido"):
        try:
            do_cookie = numeros_do_cookie(st.context.cookies.get(COOKIE_VISTOS))
        except Exception:
            do_cookie = []
        sessao[:0] = [n for n in do_cookie if n not in sessao]
        st.session_state["cr_lib_vistos_lido"] = True
    return sessao


def _marcar_vistos(numeros, ir_para=None):
    """Callback do ✕ e do Ver: guarda na sessão; o cookie é gravado na volta seguinte (_gravar_cookie)."""
    lista = _vistos()
    for n in numeros:
        if int(n) in lista:
            lista.remove(int(n))
        lista.append(int(n))
    del lista[:-MAX_VISTOS]
    st.session_state["cr_lib_vistos_gravar"] = True
    if ir_para:
        st.session_state["cr_lib_ir_para"] = ir_para


def _gravar_cookie():
    """Grava o cookie quando algo foi marcado (e, no Ver, abre a página depois de gravar)."""
    if not st.session_state.pop("cr_lib_vistos_gravar", False):
        return
    ir = st.session_state.pop("cr_lib_ir_para", None)
    st.html(_JS_VISTOS % {"cookie": COOKIE_VISTOS, "valor": ",".join(map(str, _vistos())),
                          "ir": f"location.href = {ir!r};" if ir else ""}, unsafe_allow_javascript=True)

def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def pendentes(conn, agora=None):
    """(novos sem ciente, urgentes sem ciente) que ainda não andaram (cópia da regra do faturamento)."""
    if not _tem(conn, "pedidos_liberados"):
        return [], []
    agora = agora or datetime.now()
    linhas = [dict(zip(["numero", "urgente", "liberado_em", "observacao"], r)) for r in conn.execute(
        "SELECT numero, urgente, liberado_em, observacao FROM pedidos_liberados WHERE desfeito_em IS NULL AND "
        "ciente_em IS NULL AND liberado_em >= ? ORDER BY liberado_em",
        ((agora - timedelta(days=30)).isoformat(timespec="seconds"),))]
    numeros = [int(r["numero"]) for r in linhas]
    feitos = set()
    if numeros:
        marcas = ",".join("?" * len(numeros))
        for tabela, sql in (
                ("separacao_eventos", f"SELECT numero FROM separacao_eventos WHERE desfeito_em IS NULL AND numero IN ({marcas})"),
                ("pedidos_encerrados", f"SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL AND numero IN ({marcas})"),
                ("pedidos_nf_protheus", f"SELECT pedido FROM pedidos_nf_protheus WHERE nf IS NOT NULL AND pedido IN ({marcas})"),
                ("fila_pedidos", f"SELECT numero FROM fila_pedidos WHERE ignorado = 1 AND numero IN ({marcas})")):
            if _tem(conn, tabela):
                feitos |= {int(r[0]) for r in conn.execute(sql, numeros)}
    abertas = [r for r in linhas if int(r["numero"]) not in feitos]
    return [r for r in abertas if not r["urgente"]], [r for r in abertas if r["urgente"]]


def _ha(quando):
    m = int((datetime.now() - pd.Timestamp(quando).to_pydatetime()).total_seconds() // 60)
    return "agora" if m < 1 else f"há {m} min" if m < 60 else f"há {m // 60} h {m % 60:02d} min"


def alerta():
    from utils.portal import area, login_ligado, pode
    if not login_ligado() or not pode(PERMISSAO_AVISO):
        return
    try:
        _caixas()
    except Exception as erro:   # o aviso nunca derruba uma página
        area("avisos").caption(f"Aviso de pedidos liberados indisponível agora ({type(erro).__name__})")


@st.fragment(run_every=ATUALIZAR_S)
def _caixas():
    from cotacao import atualizador
    with atualizador.conectar_faturamento() as cf:
        novos, urgentes = pendentes(cf)
    st.html(CSS)
    link = f'<a href="{LINK_SEPARACAO}" target="_self">Abrir a Separação para dar o ciente</a>'
    if urgentes:
        with st.container(key="cr_lib_urgente"):
            st.markdown(f"### 🔴 {'PEDIDO URGENTE' if len(urgentes) == 1 else f'{len(urgentes)} PEDIDOS URGENTES'}")
            for r in urgentes:
                st.markdown(f"**{r['numero']}** · liberado {_ha(r['liberado_em'])}"
                            + (f" · {html.escape(r['observacao'])}" if r["observacao"] else ""))
            st.markdown(link, unsafe_allow_html=True)
        return
    _gravar_cookie()
    vistos = set(_vistos())
    mostrar = [r for r in novos if int(r["numero"]) not in vistos]
    if mostrar:
        with st.container(key="cr_lib_novos"):
            n = len(mostrar)
            nums = [int(r["numero"]) for r in mostrar]
            st.markdown(f"**🔔 {n} pedido{'s' if n > 1 else ''} novo{'s' if n > 1 else ''} liberado{'s' if n > 1 else ''}**"
                        f"  \n:gray[{', '.join(str(r['numero']) for r in mostrar[:6])}{' ...' if n > 6 else ''}]")
            c1, c2 = st.columns([3, 1])
            c1.button("Ver", key="cr_lib_ver_bt", icon=":material/inventory_2:", width="stretch",
                      on_click=_marcar_vistos, args=(nums, LINK_SEPARACAO),
                      help="Abre a Separação de pedidos. O aviso destes pedidos não volta.")
            c2.button("✕", key="cr_lib_depois_bt", width="stretch", on_click=_marcar_vistos, args=(nums,),
                      help="Fechar. O aviso destes pedidos não volta (pedido novo liberado avisa de novo).")
