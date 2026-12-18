"""Separação de pedidos (23/11, pedido do usuário). Desde 24/11 é a página da LOGÍSTICA: o controle do faturamento
(marcar como faturado, encerrar, clientes fora do aviso) foi para a aba Controle da página Faturar
(`utils/tela_controle.py`, usado pelas duas).

- Pedidos liberados (Fila de pedidos) que ainda não têm NF, com os dias úteis em aberto: aviso
  quando passa do limite, para nenhum pedido ficar esquecido.
- A logística anota início e fim da separação/conferência e a entrega ao faturamento, de
  qualquer PC (permissão de portal "separar_pedidos"); a conta por dia mostra quantos pedidos
  foram liberados, separados, entregues e faturados.
- 25/11 (usuário: "mais simples, sem etapas"): lançar = separado, conferido e liberado numa tela só
  (um pedido por vez, com as caixas); "Cancelar" ao lado de cada liberado desfaz tudo num clique
  (`separacao.cancelar_liberacao`) e o pedido volta para "aguardando separação".
"""

import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import separacao as sep, tela_controle as tc  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.portal import pode, usuario  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Separação de pedidos", page_icon="📦", layout="wide")
inject_card_css()
page_header(
    "Separação de pedidos",
    "Pedidos liberados ainda sem nota fiscal, e o andamento da separação e conferência pela logística.",
    "Análise Faturamento",
)

pode_separar = pode("separar_pedidos") or esta_maquina()
quem = (usuario() or {}).get("login", "") or "este computador"


hoje = date.today()
# 25/11 (usuário: o faturamento e a logística precisam ver o que o outro fez): as listas "Lançados" e "Pedidos sem NF"
# se atualizam sozinhas a cada ATUALIZAR_S segundos (st.fragment; o formulário não é interrompido) e o botão
# "Atualizar agora" refaz a página inteira (inclusive a lista de pedidos do formulário).
ATUALIZAR_S = 30


def ler_quadro():
    with tc.conectar_leitura() as conn:
        return sep.quadro(conn, hoje, tc.provaveis(conn, hoje))


with tc.conectar_leitura() as conn:
    tem_tabelas = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'separacao_eventos'").fetchone()
    nomes_separadores = sep.separadores(conn)      # 25/11: lista do campo "Quem separou"
quadro = ler_quadro()

if not tem_tabelas:
    st.info("O banco ainda não tem as tabelas da separação: elas são criadas pela próxima importação "
            "automática (a cada 5 minutos). Até lá dá para ver, mas não anotar.")
    pode_separar = False

st.button("🔄 Atualizar agora", key="sep_atualizar",
          help=f"Relê tudo agora. As listas de baixo também se atualizam sozinhas a cada {ATUALIZAR_S} s.")

# 11/12 (usuário): pedidos liberados pelo portal: urgentes, novos sem ciente e cientes não separados + procurar pedido
from utils import liberacoes as lib, tela_liberacoes as tl  # noqa: E402
# 14/12 (usuário: "a logística tem que descer muito a tela para começar a colocar a separação"): no topo só o que pede
# ação (urgentes e novos sem ciente); a lista "Cientes, ainda não separados" saiu (os mesmos pedidos estão no formulário)
tl.area_logistica(quem, pode_separar, compacta=True)
with tc.conectar_leitura() as _c:
    _lib = lib.lista(_c)
_urgentes = {int(p) for p, u in zip(_lib["numero"], _lib["urgente"]) if u}

# 14/12: o aviso de pedidos parados (dias, "Exibir todos", cards) e a lista "Pedidos sem NF" desceram para o
# "Acompanhamento", recolhido, no fim da página; o formulário vem logo depois dos avisos
aberto = sep.em_aberto(quadro)
COLS = tc.COLS

# =========================================================
# LIBERAR PARA FATURAMENTO (25/11, usuário: "mais simples e intuitiva, sem etapas")
# Lançar no sistema = separado, conferido E liberado. Errou? Um clique em Cancelar e o pedido volta
# para "aguardando separação" (nada é apagado: fica no histórico como desfeito).
# =========================================================
st.subheader("Liberar para faturamento")
a_liberar = aberto[aberto["situacao"] != sep.NO_FATURAMENTO]
# 11/12: urgentes primeiro na lista do formulário, com 🔴
a_liberar = a_liberar.assign(_urg=a_liberar["pedido"].isin(_urgentes)).sort_values("_urg", ascending=False, kind="stable")
if not pode_separar:
    st.info("Só consulta: liberar pedidos precisa da permissão \"Separar e conferir pedidos\" no portal.")
elif a_liberar.empty:
    st.caption("Nenhum pedido esperando separação.")
else:
    # 16/12 (usuário: "a logística diz que não aparecem os pedidos", ex. 900708): depois do Ciente o pedido só ficava dentro da
    # caixa "Pedido". Lista visível de tudo o que falta separar, a mesma da caixa.
    st.markdown(f"**📦 A separar ({len(a_liberar)})**")
    st.dataframe(pd.DataFrame({
        "Pedido": a_liberar["pedido"].astype(int),
        "": a_liberar["_urg"].map({True: "🔴 URGENTE", False: ""}),
        "Cliente": a_liberar["cliente"].fillna(""),
        "Tipo": a_liberar["tipo_envio"].fillna(""),
        "Liberado em": pd.to_datetime(a_liberar["liberado_em"], errors="coerce").dt.strftime("%d/%m %H:%M"),
        "Situação": a_liberar["situacao"],
    }), hide_index=True, width="stretch", height=min(38 + 35 * len(a_liberar), 400),
        column_config={"Pedido": st.column_config.NumberColumn("Pedido", format="%d")}, key="sep_a_separar")
    st.caption("Escolha o pedido, preencha os horários e as caixas e clique em **Liberar para faturamento**.")

    def rotulo(p):
        r = a_liberar[a_liberar["pedido"] == p].iloc[0]
        return f"{'🔴 URGENTE · ' if r['_urg'] else ''}{p} · {r['cliente'] or 'cliente ?'}"

    # 25/11: o Enter não envia mais o formulário (teclar Enter no nome novo ou no horário mandava tudo pela metade) e um
    # erro não apaga o que foi digitado. Depois de gravar, o formulário ganha outro número (n): os campos nascem de
    # novo, vazios (apagar as chaves do session_state não limpa campos de dentro de um st.form).
    n = st.session_state.setdefault("sep_form_n", 0)
    with st.form(f"sep_liberar_{n}", clear_on_submit=False, enter_to_submit=False):
        p1, p2 = st.columns(2)
        pedido = p1.selectbox("Pedido", list(a_liberar["pedido"]), index=None, format_func=rotulo, key=f"sep_pedido_{n}",
                              placeholder="escolha o pedido (pode digitar o número)")
        # 25/11 (usuário): quem separou, escolhido na lista; nome novo é digitado no próprio campo e passa a aparecer
        # na lista depois de gravado (vai para separacao_mensagens.separador, a coluna "Separou" do Faturar)
        separador = p2.selectbox("Quem conferiu", nomes_separadores, index=None, accept_new_options=True,
                                 key=f"sep_separador_{n}", placeholder="escolha, ou digite um nome novo e tecle Enter")
        agora = datetime.now()
        f1, f2, f3 = st.columns(3)
        dia = f1.date_input("Dia", value=agora.date(), max_value=agora.date(), format="DD/MM/YYYY", key=f"sep_dia_{n}")
        h_ini = f2.time_input("Início da separação", value=None, step=60, key=f"sep_ini_{n}")
        h_fim = f3.time_input("Término", value=agora.time().replace(second=0, microsecond=0), step=60, key=f"sep_fim_{n}")
        c1, c2 = st.columns([3, 1])
        linhas_cx = c1.data_editor(
            pd.DataFrame({"caixa": sep.CAIXAS, "quantidade": [0] * len(sep.CAIXAS)}),
            hide_index=True, width="stretch", height=283, key=f"sep_caixas_{n}", disabled=["caixa"],
            column_config={"caixa": st.column_config.TextColumn("Caixa"),
                           "quantidade": st.column_config.NumberColumn("Quantidade", min_value=0, step=1, format="%d")})
        volumes = c2.number_input("Volumes (total)", min_value=1, step=1, value=None, key=f"sep_vol_{n}",
                                  help="Vazio = soma das caixas. Preencha se tiver volume que não é caixa (fardo, pacote).")
        obs = c2.text_input("Observação (opcional)", max_chars=200, placeholder="ex.: faltou 1 caixa", key=f"sep_obs_{n}")
        # 26/11 (usuário): o transporte escolhido aqui vira a coluna "Transporte" do Faturar
        envio = c2.radio("Transporte", ["Nosso carro", "Transportadora", "Correios", "Retirada", "A definir"], index=4,
                         key=f"sep_envio_{n}")
        if st.form_submit_button("✅ Liberar para faturamento", type="primary", width="stretch"):
            try:
                if pedido is None:
                    raise ValueError("Escolha o pedido.")
                if not sep.nome_separador(separador):
                    raise ValueError("Informe quem conferiu (escolha na lista ou digite o nome).")
                if h_ini is None:
                    raise ValueError("Informe a hora de início da separação.")
                caixas, vols = sep.normalizar_caixas(zip(linhas_cx["caixa"], linhas_cx["quantidade"]), volumes)
                with closing(get_connection()) as conn_rw:
                    quando = sep.registrar_separacao(conn_rw, [pedido], datetime.combine(dia, h_ini),
                                                     datetime.combine(dia, h_fim), True, quem, obs)
                    sep.registrar_caixas(conn_rw, pedido, caixas, vols, quem, separador=separador,
                                         envio=envio.upper())
                st.session_state["sep_form_n"] = n + 1          # formulário novo, vazio
                st.session_state["sep_msg"] = (
                    f"Pedido {pedido} conferido por {sep.nome_separador(separador)} ({envio.lower()}), liberado para "
                    f"faturamento às "
                    f"{quando:%H:%M}"
                    + (f" · {vols} volume(s)" + (f": {', '.join(f'{q} {t}' for q, t in caixas)}" if caixas else "")
                       if vols else "") + ".")
            except ValueError as erro:
                st.session_state["sep_erro"] = str(erro)
            st.rerun()

# 26/11 (usuário: "fizeram certo mas não apareceu"): o resultado do clique aparece AQUI, logo abaixo do botão (antes
# ficava no topo da página e um erro, como faltar o horário de início, passava despercebido: nada era gravado)
if st.session_state.get("sep_erro"):
    st.error("❌ NÃO foi gravado: " + st.session_state.pop("sep_erro"))
if st.session_state.get("sep_msg"):
    _msg = st.session_state.pop("sep_msg")
    st.success("✅ " + _msg)
    st.toast(_msg, icon="✅")

# 08/12 (usuário): tirar nomes da lista "Quem conferiu" (o histórico não muda; dá para voltar)
if pode_separar:
    with st.expander("👥 Nomes da lista \"Quem conferiu\""):
        st.caption("Tira da lista um nome que não deve mais aparecer (escrito diferente ou pessoa que saiu). Os pedidos "
                   "já lançados continuam com o nome que tinham; dá para voltar o nome para a lista depois.")
        with tc.conectar_leitura() as conn:
            todos_nomes = sep.separadores(conn, todos=True)
            ocultos_nomes = sep.separadores_ocultos(conn)
        o1, o2 = st.columns(2)
        tirar_nomes = o1.multiselect("Tirar da lista", [x for x in todos_nomes if x not in ocultos_nomes],
                                     key="sep_ocultar_nomes", placeholder="escolha os nomes")
        if o1.button("🗑️ Tirar da lista", key="sep_ocultar_btn", disabled=not tirar_nomes):
            with closing(get_connection()) as conn_rw:
                saiu = sep.ocultar_separadores(conn_rw, tirar_nomes, quem)
            st.session_state.pop("sep_ocultar_nomes", None)
            st.session_state["sep_msg"] = f"Saíram da lista: {', '.join(saiu) or 'nenhum (já estavam fora)'}."
            st.rerun()
        voltar_nomes = o2.multiselect("Fora da lista", ocultos_nomes, key="sep_mostrar_nomes",
                                      placeholder="nenhum" if not ocultos_nomes else "escolha para voltar")
        if o2.button("↩️ Voltar para a lista", key="sep_mostrar_btn", disabled=not voltar_nomes):
            with closing(get_connection()) as conn_rw:
                sep.mostrar_separadores(conn_rw, voltar_nomes)
            st.session_state.pop("sep_mostrar_nomes", None)
            st.session_state["sep_msg"] = f"Voltaram para a lista: {', '.join(voltar_nomes)}."
            st.rerun()

# 26/11 (usuário, item 9): trocar o transporte depois de lançado (antes ou depois da NF)
if pode_separar:
    from utils import tela_transporte  # noqa: E402
    with st.expander("🚚 Trocar o transporte de um pedido (também depois de faturado)"):
        st.caption("Ex.: lançado como \"A definir\" e depois ficou certo que vai no nosso carro. Caixas, volumes e "
                   "quem conferiu continuam como estavam; a troca fica no histórico.")
        tela_transporte.trocar("sep_troca", quem, chave_msg="sep_msg")


@st.fragment(run_every=ATUALIZAR_S)
def listas():
    quadro_f = ler_quadro()
    aberto = sep.em_aberto(quadro_f)
    exibir_todos = st.session_state.get("sep_exibir_todos", False)
    # 25/11 (usuário: "um pedido em separação não consegue voltar"): o Cancelar vale para tudo que já foi anotado,
    # não só para os liberados (início anotado sozinho, ou separado pela mensagem colada no Faturar)
    liberados = aberto[aberto["situacao"].isin([sep.NO_FATURAMENTO, sep.SEPARADO, sep.EM_SEPARACAO])]
    st.caption(f"Listas abaixo atualizadas às {datetime.now():%H:%M:%S} · atualizam sozinhas a cada {ATUALIZAR_S} s.")
    # liberados esperando a NF: um clique em Cancelar desfaz tudo
    st.subheader(f"Lançados, esperando a nota ({len(liberados)})")
    if liberados.empty:
        st.caption("Nenhum pedido lançado esperando a nota.")
    else:
        with tc.conectar_leitura() as conn:
            msgs = sep.mensagens(conn)
        if pode_separar:
            st.caption("Lançou errado ou ficou pela metade? Clique em **Cancelar**: o pedido volta para \"aguardando "
                       "separação\" e pode ser lançado de novo.")
        for r in liberados.sort_values(["entregue", "inicio"], ascending=False).itertuples():
            m = msgs.get(int(r.pedido)) or {}
            cx = (f"{m['volumes']} vol" + (f" ({m['caixas']})" if m.get("caixas") else "")) if m.get("volumes") else "sem caixas"
            hora = pd.to_datetime(r.entregue, errors="coerce")
            with st.container(border=True):
                l1, l2 = st.columns([5, 1], vertical_alignment="center")
                if r.situacao == sep.NO_FATURAMENTO:
                    estado = ":gray[" + (f"liberado {hora:%d/%m %H:%M}" if pd.notna(hora) else "liberado") + "]"
                else:               # ficou pela metade: ainda não liberado para faturamento
                    ini = pd.to_datetime(r.inicio, errors="coerce")
                    estado = f":orange[{r.situacao}" + (f" desde {ini:%d/%m %H:%M}" if pd.notna(ini) else "") \
                        + ", não liberado]"
                quem_sep = m.get("separador") or r.por      # 25/11: quem separou; sem ele, quem lançou
                resto = cx + (f" · {quem_sep}" if quem_sep else "")
                l1.markdown(f"**{r.pedido}** · {r.cliente or 'cliente ?'}  \n{estado} :gray[· {resto}]")
                if pode_separar and l2.button("Cancelar", key=f"sep_cancelar_{r.pedido}", width="stretch"):
                    with closing(get_connection()) as conn_rw:
                        sep.cancelar_liberacao(conn_rw, r.pedido)
                    st.session_state["sep_msg"] = (f"Pedido {r.pedido}: lançamento cancelado, voltou para "
                                                   "\"aguardando separação\" (fica no histórico).")
                    st.rerun()

    # =========================================================
    # LIBERADOS NO DIA (26/11, usuário: a logística precisa ver o que já liberou; o que vira NF sai de "Lançados")
    # =========================================================
    st.subheader("Liberados no dia")
    dia_lib = st.date_input("Dia", value=date.today(), max_value=date.today(), format="DD/MM/YYYY", key="sep_dia_lib")
    lib = quadro_f[pd.to_datetime(quadro_f["entregue"], errors="coerce").dt.date == dia_lib].copy()
    if lib.empty:
        st.caption(f"Nenhum pedido liberado para faturamento em {dia_lib:%d/%m/%Y}.")
    else:
        with tc.conectar_leitura() as conn:
            msgs_lib = sep.mensagens(conn)
        lib["conferiu"] = lib["pedido"].map(lambda p: (msgs_lib.get(int(p)) or {}).get("separador") or "")
        lib["transporte"] = lib["pedido"].map(lambda p: (msgs_lib.get(int(p)) or {}).get("envio") or "")
        lib["caixas"] = lib["pedido"].map(lambda p: (msgs_lib.get(int(p)) or {}).get("caixas") or "")
        lib["situacao_txt"] = [("faturado na NF " + str(int(nf))) if pd.notna(nf) else s_
                               for nf, s_ in zip(lib["nf"], lib["situacao"])]
        st.caption(f"{len(lib)} pedido(s) liberado(s) em {dia_lib:%d/%m/%Y}, inclusive os que já viraram nota. "
                   "Se um pedido que você lançou não está aqui, ele não foi gravado: lance de novo.")
        st.dataframe(lib.sort_values("entregue", ascending=False)[
            ["pedido", "cliente", "entregue", "conferiu", "transporte", "caixas", "situacao_txt", "por"]],
            hide_index=True, width="stretch",
            column_config={"pedido": st.column_config.NumberColumn("Pedido", format="%d"), "cliente": "Cliente",
                           "entregue": st.column_config.DatetimeColumn("Liberado às", format="HH:mm"),
                           "conferiu": "Conferiu", "transporte": "Transporte", "caixas": "Caixas",
                           "situacao_txt": "Situação agora", "por": "Lançado por"})


listas()

# 14/12: procurar pedido, acompanhamento e relatórios recolhidos (a logística quase não usa; ficam a um clique)
with st.expander("🔎 Procurar pedido (linha do tempo)"):
    tl.procurar("sep", quadro)

with st.expander("⏰ Acompanhamento: pedidos parados e pedidos sem NF"):
    tc.parados(quadro, hoje, "sep")
    exibir_todos = st.session_state.get("sep_exibir_todos", False)
    lista = aberto if exibir_todos else aberto[~aberto["sem_aviso"].fillna(False).astype(bool)]
    ocultos = len(aberto) - len(lista)
    st.markdown(f"**Pedidos sem NF ({len(lista)})**")
    if ocultos:
        st.caption(f"{ocultos} pedido(s) de clientes fora do aviso não aparecem aqui: ligue \"Exibir todos\" acima.")
    if lista.empty:
        st.success("Nenhum pedido sem NF fora dos clientes de agendamento." if ocultos
                   else "Todos os pedidos liberados já têm NF.")
    else:
        st.dataframe(lista[["pedido", "cliente", "tipo_envio", "liberado_em", "dias_uteis", "situacao", "sem_aviso",
                             "inicio", "fim", "entregue", "minutos_separacao", "por", "nf_provavel"]],
                     hide_index=True, width="stretch", column_config=COLS)

# =========================================================
# RELATÓRIOS (por dia, histórico) e EXPORTAR, recolhidos para a tela ficar simples (25/11)
# =========================================================
from utils import exportar_logistica as exl  # noqa: E402

with st.expander("Pedidos por dia (liberados, separados, faturados)"):
    tc.por_dia(quadro, hoje)
tc.historico(quadro)
_exp_excel = st.expander("Exportar para Excel")
_exp_excel.caption("Todos os pedidos da fila com a separação (etapas, horários, quem anotou, caixas e volumes, NF) e o "
           "histórico de todas as anotações, inclusive as desfeitas. Uma cópia com a separação e os romaneios é "
           f"gravada todo dia a partir das {exl.HORA_COPIA}h na pasta da rede FATURAMENTO\\SISTEMA (EXCEL).")
_arq, _quando = exl.ultima_copia()
_exp_excel.caption(f"Última cópia diária: {_arq.name} ({_quando:%d/%m %H:%M})." if _arq else
           "Ainda não há cópia diária na pasta (ou a rede não respondeu).")
if _exp_excel.button("Preparar o Excel da separação", key="sep_exportar"):
    with tc.conectar_leitura() as conn:
        st.session_state["sep_xlsx"] = exl.planilha_separacao(conn, hoje)
if st.session_state.get("sep_xlsx"):
    _exp_excel.download_button("⬇️ Baixar o Excel", st.session_state["sep_xlsx"], type="primary", key="sep_baixar_xlsx",
                       file_name=f"Relatorio Separacao de pedidos {datetime.now():%d-%m-%Y}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
st.caption("Marcar como faturado, encerrar pedido e clientes fora do aviso ficam na página Faturar, aba Controle.")
