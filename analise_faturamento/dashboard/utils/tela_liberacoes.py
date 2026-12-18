"""Telas da liberação de pedidos (11/12): aviso da logística, área "para não deixar nada para trás" e procurar pedido.

- `alerta()`: chamado pelo `ui.page_header` (todas as páginas). Para quem tem a permissão `aviso_liberacoes`
  (perfil Logística): a cada `ATUALIZAR_S` s confere os pedidos liberados que a logística ainda não tratou e mostra
  uma caixa no canto (pedidos novos; "Depois" esconde até chegar outro) e, para URGENTE sem ciente, uma caixa
  vermelha no meio da tela que só sai com o ciente. Para o faturamento (página Faturar), o menu lateral avisa os
  pedidos atrasados na separação.
- `area_logistica()`: topo da página Separação: urgentes, novos sem ciente (botão Ciente) e cientes não separados.
- `procurar()`: campo "Procurar pedido" com a linha do tempo (Liberação e Separação).
Regras em `liberacoes.py`. O aviso nunca derruba uma página (erro vira uma linha discreta).
"""
from __future__ import annotations

import html
import sqlite3
from contextlib import closing
from datetime import datetime

import pandas as pd
import streamlit as st

from . import liberacoes as lib
from .paths import DB_PATH

ATUALIZAR_S = 30
PERMISSAO_AVISO = "aviso_liberacoes"
PERMISSAO_LIBERAR = "liberar_pedidos"
PAGINA_SEPARACAO = "pages/15_Separacao_de_Pedidos.py"
PAGINA_LIBERACAO = "pages/25_Liberacao_de_Pedidos.py"
LINK_SEPARACAO = "/faturamento/Separacao_de_Pedidos"   # endereço (o Ver grava o cookie e abre)

CSS = """<style>
.st-key-cr_lib_urgente { position: fixed; z-index: 1000060; top: 22vh; left: 50%; transform: translateX(-50%);
  width: min(560px, 92vw); background: #B42318; color: #fff; border-radius: 12px; padding: 18px 20px 14px;
  box-shadow: 0 18px 60px rgba(0,0,0,.55); border: 2px solid #FDA29B; }
.st-key-cr_lib_urgente p, .st-key-cr_lib_urgente span, .st-key-cr_lib_urgente a { color: #fff !important; }
/* 14/12 (piloto UX, página Faturar): os mesmos avisos em linha, no topo, sem cobrir a tabela */
.st-key-cr_lib_urgente_linha { border: 1px solid color-mix(in srgb, #F04438 55%, transparent); border-left: 4px solid #F04438;
  background: color-mix(in srgb, #F04438 10%, transparent); border-radius: 8px; padding: 8px 12px 4px; }
.st-key-cr_lib_novos_linha { border: 1px solid color-mix(in srgb, #F79009 45%, transparent); border-radius: 8px;
  padding: 6px 12px 2px; }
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

def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10))


def _quem():
    from .portal import usuario
    return (usuario() or {}).get("login", "") or "este computador"


def _pode_ciente():
    from .acesso import esta_maquina
    from .portal import pode
    return pode("separar_pedidos") or esta_maquina()


def _ha(quando, agora=None):
    t = pd.Timestamp(quando).to_pydatetime()
    m = int(((agora or datetime.now()) - t).total_seconds() // 60)
    if m < 1:
        return "agora"
    if m < 60:
        return f"há {m} min"
    if m < 60 * 24:
        return f"há {m // 60} h {m % 60:02d} min"
    return f"desde {t:%d/%m %H:%M}"


def _clientes(conn, numeros):
    """{pedido: cliente} pelo PDF já lido (vazio enquanto o robô não baixou)."""
    numeros = [int(n) for n in numeros]
    if not numeros or not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_pdf'").fetchone():
        return {}
    marcas = ",".join("?" * len(numeros))
    return {int(n): c for n, c in conn.execute(
        f"SELECT numero, nome_cliente FROM pedidos_pdf WHERE erro IS NULL AND numero IN ({marcas}) ORDER BY versao",
        numeros) if c}


def _gravar_ciente(numeros):
    from .db import get_connection
    with closing(get_connection()) as conn_rw:
        return lib.dar_ciente(conn_rw, numeros, _quem())


# ---------------------------------------------------------------- aviso em todas as páginas
def area(nome):
    """17/12: lugar do aviso no menu do topo (antes, menu lateral)."""
    from .portal import area as _area
    return _area(nome)

def alerta(em_linha=False):
    """em_linha=True (14/12, piloto UX no Faturar): urgente e novos aparecem em linha no topo da página, sem a caixa
    flutuante (que cobria a tabela) nem a vermelha no meio da tela. O ciente continua igual."""
    from .portal import login_ligado, pode
    if not login_ligado():
        return
    try:
        if pode(PERMISSAO_AVISO):
            _caixas(em_linha)
        elif pode("faturamento/Faturar") or pode("faturamento/Liberacao_de_Pedidos"):
            _lateral_atrasados()
    except Exception as erro:   # o aviso nunca derruba uma página
        area("avisos").caption(f"Aviso de pedidos liberados indisponível agora ({type(erro).__name__})")


def _lateral_atrasados():
    with _ro() as conn:
        a = lib.avisos(conn)
    n = len(a["atrasados"])
    if not n:
        return
    with area("avisos").container(border=True):
        urg = sum(1 for r in a["atrasados"] if r["urgente"])
        st.markdown(f"**:red-badge[{n}] pedido(s) liberado(s) atrasado(s) na separação**"
                    + (f"  \n:red[{urg} urgente(s)]" if urg else ""))
        try:
            st.page_link(PAGINA_LIBERACAO, label="Abrir Liberação de pedidos", icon="⏰")
        except Exception:
            pass


@st.fragment(run_every=ATUALIZAR_S)
def _caixas(em_linha=False):
    with _ro() as conn:
        a = lib.avisos(conn)
        nomes = _clientes(conn, [r["numero"] for r in a["novos"] + a["urgentes"]])
        filhos = lib.complementos(conn)
    st.html(CSS)
    urgentes = [r for r in a["urgentes"] if not r["ciente_em"]]
    if urgentes:
        with st.container(key="cr_lib_urgente_linha" if em_linha else "cr_lib_urgente"):
            titulo = "Pedido urgente" if len(urgentes) == 1 else f"{len(urgentes)} pedidos urgentes"
            st.markdown(f"**:red[{titulo}] sem ciente da logística**" if em_linha else f"### 🔴 {titulo.upper()}")
            for r in urgentes:
                st.markdown(f"**{r['numero']}** · {html.escape(nomes.get(r['numero'], 'cliente ainda não lido'))} · "
                            f"liberado {_ha(r['liberado_em'])}" + lib.texto_complemento(r, filhos.get(r["numero"]))
                            + (f" · {r['observacao']}" if r["observacao"] else ""))
            c1, c2 = st.columns([1, 1, 4] if em_linha else 2)[:2]
            if _pode_ciente():
                if c1.button("✅ Ciente", key="cr_lib_ciente_urg", type="secondary", width="stretch"):
                    _gravar_ciente([r["numero"] for r in urgentes])
                    st.rerun()
            else:
                c1.caption("O ciente é dado pela logística.")
            try:
                c2.page_link(PAGINA_SEPARACAO, label="Abrir a Separação", icon="📦")
            except Exception:
                pass
    _gravar_cookie()
    vistos = set(_vistos())
    novos = [r for r in a["novos"] if not r["urgente"] and r["numero"] not in vistos]
    if novos and not urgentes:
        with st.container(key="cr_lib_novos_linha" if em_linha else "cr_lib_novos"):
            n = len(novos)
            nums = [r["numero"] for r in novos]
            texto = (f"**🔔 {n} pedido{'s' if n > 1 else ''} novo{'s' if n > 1 else ''} liberado{'s' if n > 1 else ''}**"
                     + (" · " if em_linha else "  \n")
                     + f":gray[{', '.join(str(r['numero']) for r in novos[:6])}{' ...' if n > 6 else ''}]")
            if em_linha:
                t, c1, c2 = st.columns([6, 1, 0.45], vertical_alignment="center")
                t.markdown(texto)
            else:
                st.markdown(texto)
                c1, c2 = st.columns([3, 1])
            c1.button("Ver", key="cr_lib_ver_bt", icon=":material/inventory_2:", width="stretch",
                      on_click=_marcar_vistos, args=(nums, LINK_SEPARACAO),
                      help="Abre a Separação de pedidos. O aviso destes pedidos não volta.")
            c2.button("✕", key="cr_lib_depois_bt", width="stretch", on_click=_marcar_vistos, args=(nums,),
                      help="Fechar. O aviso destes pedidos não volta (pedido novo liberado avisa de novo).")
    falta = len([r for r in a["novos"] if r["numero"] not in vistos])   # 14/12: os já vistos (✕ ou Ver) não contam
    if falta and not (em_linha and (novos or urgentes)):
        st.caption(f"🔔 {falta} pedido(s) liberado(s) sem ciente da logística.")


# ---------------------------------------------------------------- procurar pedido
def procurar(chave, quadro=None):
    """Campo "Procurar pedido" + linha do tempo. quadro = `separacao.quadro` (situação, cliente, NF), se já lido."""
    txt = st.text_input("🔎 Procurar pedido", key=f"{chave}_procurar", placeholder="número do pedido",
                        max_chars=12)
    if not txt.strip():
        return
    try:
        numeros = lib.numeros_do_texto(txt)
    except ValueError as erro:
        st.warning(str(erro))
        return
    if not numeros:
        return
    n = numeros[0]
    linha = None
    if quadro is not None and not quadro.empty:
        m = quadro[quadro["pedido"] == n]
        linha = m.iloc[0].to_dict() if not m.empty else None
    with _ro() as conn:
        valendo = lib.lista(conn, todos=False)
        tempo = lib.linha_do_tempo(conn, n, linha)
        nomes = _clientes(conn, [n])
        filhos = lib.complementos(conn)
    v = valendo[valendo["numero"] == n]
    with st.container(border=True):
        cab = f"**Pedido {n}** · {nomes.get(n) or (linha or {}).get('cliente') or 'cliente ainda não lido'}"
        if linha:
            cab += f" · situação: **{linha['situacao']}**"
        if not v.empty and bool(v.iloc[0]["urgente"]):
            cab = "🔴 **URGENTE** · " + cab
        cab += lib.texto_complemento(v.iloc[0].to_dict() if not v.empty else {}, filhos.get(n))
        st.markdown(cab)
        if not tempo:
            st.caption("Nada registrado para este pedido (não foi liberado nem colado na Fila).")
            return
        st.dataframe(pd.DataFrame(tempo, columns=["Quando", "O quê", "Detalhe"]), hide_index=True, width="stretch")


# ---------------------------------------------------------------- topo da Separação
def area_logistica(quem, pode_separar, compacta=False):
    """compacta (14/12, página Separação): só urgentes e novos sem ciente, sem título; nada quando não há nenhum.
    A lista "Cientes, ainda não separados" fica só na versão completa."""
    @st.fragment(run_every=ATUALIZAR_S)
    def _area():
        agora = datetime.now()
        with _ro() as conn:
            a = lib.avisos(conn, agora)
            cientes = [r for r in lib.lista(conn, desde=(agora - pd.Timedelta(days=30)).date()).to_dict("records")]
            feitos = lib.andaram(conn, [r["numero"] for r in cientes])
            nomes = _clientes(conn, [r["numero"] for r in cientes])
            filhos = lib.complementos(conn)
        urg = sorted(a["urgentes"], key=lambda r: r["liberado_em"])
        novos = [r for r in a["novos"] if not r["urgente"]]
        if compacta and not urg and not novos:
            return
        if not compacta:
            st.markdown("#### Pedidos liberados: para não deixar nada para trás")
        st.caption(f"Atualizado às {agora:%H:%M:%S} · atualiza sozinho a cada {ATUALIZAR_S} s. Urgente atrasa depois de "
                   f"{lib.LIMITE_URGENTE_H} h; normal, depois de {lib.LIMITE_NORMAL_DU} dia útil sem separação.")
        if urg:
            st.markdown(f"**🔴 Urgentes ({len(urg)})**")
            for r in urg:
                with st.container(border=True):
                    c1, c2 = st.columns([5, 1], vertical_alignment="center")
                    ciente = (f"ciente {pd.Timestamp(r['ciente_em']):%H:%M} ({r['ciente_por']})" if r["ciente_em"]
                              else "**sem ciente**")
                    c1.markdown(f":red[**🔴 {r['numero']}**] · {nomes.get(r['numero'], 'cliente ainda não lido')} · "
                                f"liberado {_ha(r['liberado_em'], agora)} · {ciente}"
                                + (" · :red[**ATRASADO**]" if r["atrasado"] else "")
                                + lib.texto_complemento(r, filhos.get(r["numero"]))
                                + (f"  \n:gray[{r['observacao']}]" if r["observacao"] else ""))
                    if pode_separar and not r["ciente_em"] and c2.button("✅ Ciente", key=f"lib_ciente_u_{r['numero']}",
                                                                         width="stretch"):
                        _gravar_ciente([r["numero"]])
                        st.rerun(scope="fragment")
        if not (compacta and not novos):
            st.markdown(f"**🆕 Novos, sem ciente ({len(novos)})**")
        if not novos and not compacta:
            st.caption("Nenhum pedido novo esperando ciente.")
        else:
            if pode_separar and len(novos) > 1 and st.button(f"✅ Ciente em todos ({len(novos)})", key="lib_ciente_todos"):
                _gravar_ciente([r["numero"] for r in novos])
                st.rerun(scope="fragment")
            for r in novos:
                with st.container(border=True):
                    c1, c2 = st.columns([5, 1], vertical_alignment="center")
                    c1.markdown(f"**{r['numero']}** · {nomes.get(r['numero'], 'cliente ainda não lido')} · "
                                f"{lib.ROTULO_TIPO.get(r['tipo'], r['tipo'] or 'tipo ?')} · liberado "
                                f"{_ha(r['liberado_em'], agora)} por {r['liberado_por'] or '?'}"
                                + (" · :orange[**atrasado**]" if r["atrasado"] else "")
                                + lib.texto_complemento(r, filhos.get(r["numero"]))
                                + (f"  \n:gray[{r['observacao']}]" if r["observacao"] else ""))
                    if pode_separar and c2.button("✅ Ciente", key=f"lib_ciente_{r['numero']}", width="stretch"):
                        _gravar_ciente([r["numero"]])
                        st.rerun(scope="fragment")
        espera = [r for r in cientes if r["ciente_em"] and not r["urgente"] and r["numero"] not in feitos]
        if espera and not compacta:
            st.markdown(f"**⏳ Cientes, ainda não separados ({len(espera)})**")
            df = pd.DataFrame([{"Pedido": r["numero"], "Cliente": nomes.get(r["numero"], ""),
                                "Liberado": _ha(r["liberado_em"], agora), "Ciente": f"{pd.Timestamp(r['ciente_em']):%d/%m %H:%M}"
                                f" ({r['ciente_por']})", "Atrasado": "⚠️ sim" if lib.atrasado(r["liberado_em"], False, agora)
                                else "", "Complemento": lib.texto_complemento(r, filhos.get(r["numero"]))[3:]}
                               for r in sorted(espera, key=lambda x: x["liberado_em"])])
            st.dataframe(df, hide_index=True, width="stretch",
                         column_config={"Pedido": st.column_config.NumberColumn("Pedido", format="%d")})
    _area()
