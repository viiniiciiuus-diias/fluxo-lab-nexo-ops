"""Liberação de pedidos (11/12, desenho aprovado pelo usuário). Substitui, aos poucos, a mensagem "Pedido B2B liberado: N"
do WhatsApp: quem libera usa esta página, o pedido entra na Fila (o robô baixa o PDF na hora), aparece na Separação e
no Faturar, e a logística recebe o aviso (urgente em vermelho, até o ciente). Regras em `utils/liberacoes.py`.
"""
from contextlib import closing
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import fila_pedidos as fila  # noqa: E402
from utils import liberacoes as lib  # noqa: E402
from utils import separacao as sep  # noqa: E402
from utils import tela_controle as tc  # noqa: E402
from utils import tela_liberacoes as tl  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.paths import DATA_DIR  # noqa: E402
from utils.portal import pode, usuario  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Liberação de pedidos", page_icon="🚦", layout="wide")
inject_card_css()
page_header("Liberação de pedidos",
            "Liberou aqui, o pedido entra na fila do robô e aparece para a logística (urgente em vermelho).",
            "Análise Faturamento")

pode_liberar = esta_maquina() or pode(tl.PERMISSAO_LIBERAR)
quem = (usuario() or {}).get("login", "") or "este computador"
SINAL_AGORA = DATA_DIR / "robo_baixar_agora.flag"

for k in ("lib_msg", "lib_erro"):
    if st.session_state.get(k):
        (st.success if k == "lib_msg" else st.error)(st.session_state.pop(k))

# =========================================================
# LIBERAR
# =========================================================
hoje = date.today()


def ler_quadro():
    with tc.conectar_leitura() as conn:
        return sep.quadro(conn, hoje)


def opcoes_principal(quadro_):
    """Pedidos para escolher como principal: liberados nos últimos 30 dias + os do quadro da separação (mais novos
    primeiro), com o cliente no rótulo. Outro número pode ser digitado."""
    with tc.conectar_leitura() as conn:
        libs = lib.lista(conn, desde=hoje - timedelta(days=30))
    nomes = dict(zip(quadro_["pedido"], quadro_["cliente"])) if not quadro_.empty else {}
    numeros = list(dict.fromkeys([int(x) for x in libs["numero"]] + [int(x) for x in quadro_["pedido"]][::-1]))
    return numeros, nomes


# 11/12 (usuário): "às vezes um pedido é complemento de outro": marcar abre uma janela para escolher o pedido principal
@st.dialog("🔗 Complemento de outro pedido")
def janela_complemento(n_form):
    numeros, nomes = opcoes_principal(ler_quadro())
    st.write("Este pedido **completa** qual pedido? Escolha na lista ou digite o número.")
    st.selectbox("Pedido principal", numeros, index=None, key=f"lib_comp_sel_{n_form}", accept_new_options=True,
                 placeholder="número do pedido principal",
                 format_func=lambda x: f"{x} · {nomes.get(int(x)) or 'cliente ainda não lido'}" if str(x).isdigit() else str(x))
    if st.session_state.get("lib_comp_erro"):
        st.error(st.session_state.pop("lib_comp_erro"))
    c1, c2 = st.columns(2)
    if c1.button("🔗 Vincular", type="primary", width="stretch", key=f"lib_comp_ok_{n_form}"):
        try:
            principal = lib._principal(st.session_state.get(f"lib_comp_sel_{n_form}"),
                                       lib.numeros_do_texto(st.session_state.get(f"lib_numeros_{n_form}", "")))
            if principal is None:
                raise ValueError("Escolha o pedido principal.")
            st.session_state[f"lib_comp_{n_form}"] = principal
            st.rerun()
        except ValueError as erro:
            st.session_state["lib_comp_erro"] = str(erro)
            st.rerun(scope="fragment")
    if c2.button("Não é complemento", width="stretch", key=f"lib_comp_nao_{n_form}"):
        st.session_state[f"lib_comp_{n_form}"] = None
        st.session_state[f"lib_comp_desmarcar_{n_form}"] = True
        st.rerun()


if not pode_liberar:
    st.info("Só consulta: liberar pedidos precisa da permissão \"Liberar pedidos\" no portal.")
else:
    n = st.session_state.setdefault("lib_form_n", 0)
    if st.session_state.pop(f"lib_comp_desmarcar_{n}", False):
        st.session_state[f"lib_comp_chk_{n}"] = False          # antes de desenhar o checkbox (o Streamlit exige)

    def _ao_marcar_complemento():
        if st.session_state.get(f"lib_comp_chk_{n}"):
            st.session_state["lib_abrir_janela"] = True
        else:
            st.session_state[f"lib_comp_{n}"] = None

    principal = st.session_state.get(f"lib_comp_{n}")
    cc1, cc2 = st.columns([1, 1], vertical_alignment="center")
    cc1.checkbox("🔗 É complemento de outro pedido?", key=f"lib_comp_chk_{n}", on_change=_ao_marcar_complemento)
    if st.session_state.get(f"lib_comp_chk_{n}"):
        if principal:
            cc2.info(f"🔗 Complemento do pedido **{principal}**")
        elif cc2.button("⚠️ Falta escolher o pedido principal", key=f"lib_comp_escolher_{n}"):
            st.session_state["lib_abrir_janela"] = True
    if st.session_state.pop("lib_abrir_janela", False):
        janela_complemento(n)
    with st.form(f"lib_form_{n}", enter_to_submit=False):
        c1, c2 = st.columns([2, 1])
        numeros_txt = c1.text_input("Pedido(s)", key=f"lib_numeros_{n}",
                                    placeholder="ex.: 367824 (vários: separe por vírgula ou espaço)")
        tipo = c2.selectbox("Tipo", lib.TIPOS, index=None, format_func=lambda t: lib.ROTULO_TIPO[t],
                            key=f"lib_tipo_{n}", placeholder="escolha o tipo")
        obs = st.text_input("Observação (opcional, aparece no Faturar)", max_chars=200, key=f"lib_obs_{n}",
                            placeholder="ex.: cliente Suframa, faturar sem frete")
        urgente = st.checkbox("🔴 Urgente (a logística recebe um aviso vermelho até dar ciente)", key=f"lib_urg_{n}")
        if st.form_submit_button("🚦 Liberar pedido", type="primary"):
            try:
                numeros = lib.numeros_do_texto(numeros_txt)
                if st.session_state.get(f"lib_comp_chk_{n}") and not principal:
                    raise ValueError("Marcado como complemento, mas falta escolher o pedido principal.")
                with closing(get_connection()) as conn_rw:
                    r = lib.liberar(conn_rw, numeros, tipo, obs, urgente, quem, complemento_de=principal)
                if r["novos"]:
                    fila.pedir_baixar_agora(SINAL_AGORA)      # o robô baixa o PDF em segundos (se estiver ligado)
                partes = []
                if r["novos"]:
                    partes.append(f"Liberado(s): {', '.join(map(str, r['novos']))}"
                                  + (" · 🔴 URGENTE" if urgente else "")
                                  + (f" · 🔗 complemento do pedido {principal}" if principal else "")
                                  + ". O robô vai baixar o PDF e a logística já vê.")
                if r["ja_liberados"]:
                    partes.append(f"Já estavam liberados: {', '.join(map(str, r['ja_liberados']))}"
                                  + (" (marcados como urgente agora)" if r["urgentes"] else "") + ".")
                if r["fila"].get("reabertos"):
                    partes.append(f"Estavam encerrados e voltaram: {', '.join(map(str, r['fila']['reabertos']))}.")
                st.session_state["lib_msg"] = " ".join(partes)
                st.session_state["lib_form_n"] = n + 1
            except ValueError as erro:
                st.session_state["lib_erro"] = "❌ NÃO foi liberado: " + str(erro)
            st.rerun()

# =========================================================
# PROCURAR + LIBERADOS
# =========================================================
quadro = ler_quadro()
tl.procurar("lib", quadro)


@st.fragment(run_every=tl.ATUALIZAR_S)
def liberados():
    agora = datetime.now()
    q = ler_quadro()
    periodo = st.segmented_control("Período", ["Hoje", "7 dias", "30 dias"], default="Hoje", key="lib_periodo")
    dias = {"Hoje": 0, "7 dias": 7, "30 dias": 30}.get(periodo or "Hoje", 0)
    with tc.conectar_leitura() as conn:
        df = lib.lista(conn, desde=hoje - timedelta(days=dias), todos=True)
        a = lib.avisos(conn, agora)
        filhos = lib.complementos(conn)
    sit = q.set_index("pedido")
    valendo = df[df["desfeito_em"].isna()]
    c = st.columns(4)
    with c[0]:
        metric_card("Liberados no período", len(valendo))
    with c[1]:
        metric_card("Urgentes", int(valendo["urgente"].sum()))
    with c[2]:
        metric_card("Sem ciente da logística", len(a["novos"]))
    with c[3]:
        metric_card("Atrasados na separação", len(a["atrasados"]))
    st.caption(f"Atualizado às {agora:%H:%M:%S} · atualiza sozinho a cada {tl.ATUALIZAR_S} s.")
    if df.empty:
        st.info("Nenhuma liberação no período.")
        return

    def situacao(r):
        if pd.notna(r["desfeito_em"]):
            return f"❌ cancelada: {r['motivo_desfeito']}"
        if r["numero"] in sit.index:
            s_ = sit.loc[r["numero"]]
            return f"faturado (NF {int(s_['nf'])})" if pd.notna(s_["nf"]) else s_["situacao"]
        return "aguardando separação"

    vis = pd.DataFrame({
        "urg": df["urgente"].map({True: "🔴", False: ""}),
        "pedido": df["numero"],
        "cliente": df["numero"].map(lambda p: sit["cliente"].get(p) if p in sit.index else None).fillna("(PDF ainda não lido)"),
        "tipo": df["tipo"].map(lambda t: lib.ROTULO_TIPO.get(t, t)),
        "liberado": pd.to_datetime(df["liberado_em"], errors="coerce"),
        "por": df["liberado_por"] + df["origem"].map({lib.MENSAGEM: " (mensagem)"}).fillna(""),
        "ciente": [f"{pd.Timestamp(c_):%d/%m %H:%M} · {p_}" if pd.notna(c_) else "⏳ sem ciente"
                   for c_, p_ in zip(df["ciente_em"], df["ciente_por"])],
        "situacao": [situacao(r) for r in df.to_dict("records")],
        "comp": [lib.texto_complemento(r, filhos.get(int(r["numero"])))[3:] for r in df.to_dict("records")],
        "obs": df["observacao"],
    })
    atras = {r["numero"] for r in a["atrasados"]}
    vis["situacao"] = [("⚠️ atrasado · " + s_) if p in atras else s_ for p, s_ in zip(vis["pedido"], vis["situacao"])]
    st.dataframe(vis, hide_index=True, width="stretch",
                 column_config={"urg": st.column_config.TextColumn("", width=30),
                                "pedido": st.column_config.NumberColumn("Pedido", format="%d"), "cliente": "Cliente",
                                "tipo": "Tipo", "liberado": st.column_config.DatetimeColumn("Liberado", format="DD/MM HH:mm"),
                                "por": "Liberado por", "ciente": "Logística", "situacao": "Situação agora",
                                "comp": "Complemento", "obs": "Observação"})

    if not pode_liberar or valendo.empty:
        return
    abertos = [int(p) for p in valendo["numero"]]
    with st.expander("🔴 Marcar ou tirar o urgente"):
        u1, u2 = st.columns([3, 1], vertical_alignment="bottom")
        p_urg = u1.selectbox("Pedido", abertos, index=None, key="lib_urg_sel", placeholder="escolha o pedido",
                             format_func=lambda p: f"{'🔴 ' if valendo.set_index('numero').loc[p, 'urgente'] else ''}{p}")
        if p_urg is not None:
            eh = bool(valendo.set_index("numero").loc[p_urg, "urgente"])
            if u2.button("Tirar o urgente" if eh else "🔴 Marcar urgente", key="lib_urg_bt", width="stretch"):
                with closing(get_connection()) as conn_rw:
                    lib.marcar_urgente(conn_rw, p_urg, not eh, quem)
                st.session_state["lib_msg"] = f"Pedido {p_urg}: " + ("urgente tirado." if eh else "marcado como URGENTE.")
                st.rerun()
    with st.expander("🔗 Ligar como complemento de outro pedido (já liberado)"):
        numeros_p, nomes_p = opcoes_principal(q)
        k1, k2 = st.columns(2)
        p_comp = k1.selectbox("Pedido (o complemento)", abertos, index=None, key="lib_vc_sel", placeholder="escolha o pedido")
        atual = None
        if p_comp is not None:
            atual = valendo.set_index("numero").loc[p_comp, "complemento_de"]
            atual = int(atual) if pd.notna(atual) else None
        p_princ = k2.selectbox("Complemento de qual pedido?", [x for x in numeros_p if x != p_comp], index=None,
                               key="lib_vc_princ", accept_new_options=True, placeholder="pedido principal",
                               format_func=lambda x: f"{x} · {nomes_p.get(int(x)) or 'cliente ainda não lido'}"
                               if str(x).isdigit() else str(x))
        if atual:
            st.caption(f"Hoje o {p_comp} está ligado como complemento do {atual}.")
        b1, b2 = st.columns(2)
        if b1.button("🔗 Vincular", key="lib_vc_ok", disabled=p_comp is None or p_princ is None):
            try:
                with closing(get_connection()) as conn_rw:
                    lib.vincular_complemento(conn_rw, p_comp, p_princ, quem)
                st.session_state["lib_msg"] = f"Pedido {p_comp} ligado como complemento do {int(str(p_princ).strip())}."
            except ValueError as erro:
                st.session_state["lib_erro"] = str(erro)
            st.rerun()
        if atual and b2.button("Desligar o complemento", key="lib_vc_tirar"):
            with closing(get_connection()) as conn_rw:
                lib.vincular_complemento(conn_rw, p_comp, None, quem)
            st.session_state["lib_msg"] = f"Pedido {p_comp} não é mais complemento do {atual}."
            st.rerun()
    with st.expander("❌ Cancelar uma liberação"):
        st.caption("Tira o pedido da fila e dos avisos. Nada é apagado: fica no histórico com o motivo. Para liberar de "
                   "novo, é só liberar outra vez.")
        k1, k2 = st.columns([1, 2])
        p_can = k1.selectbox("Pedido", abertos, index=None, key="lib_can_sel", placeholder="escolha o pedido")
        motivo = k2.text_input("Motivo", key="lib_can_motivo", max_chars=200, placeholder="ex.: cliente desistiu")
        if p_can is not None and p_can in sit.index and sit.loc[p_can, "situacao"] != sep.AGUARDANDO:
            st.warning(f"O pedido {p_can} já está \"{sit.loc[p_can, 'situacao']}\". Cancelar a liberação não desfaz a "
                       "separação nem a nota: avise a logística e o faturamento.")
        if st.button("❌ Cancelar a liberação", key="lib_can_bt", disabled=p_can is None):
            try:
                with closing(get_connection()) as conn_rw:
                    lib.cancelar(conn_rw, p_can, motivo, quem)
                st.session_state["lib_msg"] = f"Liberação do pedido {p_can} cancelada ({motivo.strip()})."
                st.session_state.pop("lib_can_motivo", None)
            except ValueError as erro:
                st.session_state["lib_erro"] = str(erro)
            st.rerun()


liberados()

with st.expander("Histórico das liberações (últimas 200 ações)"):
    with tc.conectar_leitura() as conn:
        h = lib.historico(conn)
    if h.empty:
        st.caption("Nada ainda.")
    else:
        h["acao"] = h["acao"].map(lambda a_: lib.ACOES.get(a_, a_))
        st.dataframe(h, hide_index=True, width="stretch",
                     column_config={"numero": st.column_config.NumberColumn("Pedido", format="%d"), "acao": "Ação",
                                    "quando": "Quando", "por": "Quem", "detalhe": "Detalhe"})

st.subheader("Exportar para Excel")
st.caption("Todas as liberações, inclusive as canceladas. A cópia diária da pasta FATURAMENTO\\SISTEMA (EXCEL) também "
           "tem a aba Liberações.")
if st.button("Preparar o Excel das liberações", key="lib_exportar"):
    from utils import exportar_logistica as exl
    with tc.conectar_leitura() as conn:
        st.session_state["lib_xlsx"] = exl.planilha({"Liberações": lib.para_excel(conn)}, "Liberações de pedidos")
if st.session_state.get("lib_xlsx"):
    st.download_button("⬇️ Baixar o Excel", st.session_state["lib_xlsx"], type="primary", key="lib_baixar_xlsx",
                       file_name=f"Relatorio Liberacoes de pedidos {datetime.now():%d-%m-%Y}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
