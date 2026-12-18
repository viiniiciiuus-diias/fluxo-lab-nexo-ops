"""Fila de pedidos: o que chegou no grupo de expedição e ainda não tem PDF (robô, conferência, colar, influencer).

Era a página 11_Fila_de_Pedidos; em 25/11 (item 4 da lista de recomendações: "Fila de pedidos dentro do Faturar")
virou a aba "Fila de pedidos" da página Faturar. A página antiga foi para o arquivo morto.
"""
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pandas as pd
import streamlit as st

from . import fila_pedidos as fila
from .acesso import esta_maquina
from .db import get_connection
from .paths import DATA_DIR, DB_PATH, PROJECT_ROOT, pasta_pedidos
from .portal import pode, usuario
from .rede_cache import em_segundo_plano
from .ui import metric_card



# 15/12 (rede lenta travava o Faturar: listar a pasta PEDIDOS levava 21 s): lista lida em segundo plano, a tela usa a
# última guardada (utils/rede_cache.py). None = a rede ainda não respondeu.
_nomes_pedidos = em_segundo_plano(validade=60, espera=3)(lambda pasta: fila.listar_pasta(pasta))

def conectar_leitura():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def mostrar():
    robo = fila.status_robo(DATA_DIR / "robo_status.json")
    # Ligar/desligar o robô pela página (17/11, pedidos do usuário). O robô roda SEM janela do CMD
    # (pythonw): só o Chrome dele aparece, para o login. Só nesta máquina (é aqui que o Chrome abre).
    PROJETO = PROJECT_ROOT
    SINAL_LIGANDO = DATA_DIR / "robo_ligando.flag"
    SINAL_PARAR = DATA_DIR / "robo_parar.flag"
    SINAL_AGORA = DATA_DIR / "robo_baixar_agora.flag"
    if st.session_state.get("robo_msg"):
        st.success(st.session_state.pop("robo_msg"))
    parado = robo["estado"] == "parado"
    # 26/11 (usuário): a Carla liga o robô, manda baixar e alimenta a fila (colar mensagem, baixar de novo, tirar da fila,
    # influencer) do PC dela (permissão de portal "robo_pedidos"). O robô e o
    # Chrome dele continuam NESTE computador: se a sessão do Protheus caiu (Windows daqui bloqueado), só aqui se entra.
    aqui = esta_maquina()
    pode_robo = aqui or pode("robo_pedidos")

    if parado:
        if not pode_robo:
            st.info("Robô de pedidos não está rodando. Ele só pode ser ligado no computador do faturamento.")
        elif fila.robo_iniciando(SINAL_LIGANDO):
            st.info("Robô sendo ligado: o Chrome do robô abre no computador do faturamento. Se o Protheus pedir login, "
                    "ele é feito lá. Atualize a página em alguns segundos.")
        else:
            c_lig, c_txt = st.columns([1, 3])
            ligar = c_lig.button("▶ Ligar o robô", type="primary",
                                 help="Liga o robô sem janela do CMD e abre o Chrome dele neste computador. "
                                      "Para parar, use \"Desligar o robô\".")
            c_txt.info("Robô de pedidos não está rodando.")
            if ligar:
                if fila.robo_rodando():
                    st.warning("O robô já está rodando, só ainda não avisou a página. Não liguei outro.")
                else:
                    try:
                        fila.ligar_robo(PROJETO, SINAL_LIGANDO)
                    except OSError as erro:
                        st.error(f"Não consegui ligar o robô: {erro}")
                    else:
                        st.session_state["robo_msg"] = (
                            "Robô ligado. Ele começa sozinho quando a tela de Pedidos de Venda ficar pronta no Chrome do "
                            "robô" + ("." if aqui else ", no computador do faturamento (se pedir login, é lá)."))
                        st.rerun()
    else:
        if robo["estado"] == "aguardando_login":
            st.warning(f"Robô ligado, esperando você: {robo['mensagem']} Ele confere a cada 15 s e começa sozinho.")
        elif robo["estado"] == "sem_sessao":
            st.warning(f"Robô ligado, mas sem a tela do Protheus: {robo['mensagem']} Ele confere a cada 15 s."
                       + ("" if aqui else " A sessão do Protheus do robô só volta com alguém entrando no computador do "
                                          "faturamento; enquanto isso, baixe pelo seu Protheus e salve na pasta PEDIDOS."))
        elif robo["estado"] in ("sem_chrome", "erro"):
            st.error(f"Robô de pedidos com problema: {robo['mensagem']}")
        else:
            st.caption(f"Robô de pedidos: {robo['mensagem']} (atualizado {robo['atualizado_em']:%H:%M})")

    if pode_robo and not parado:
        col_botao, col_parar, col_info = st.columns([1, 1, 2])
        agora_clicado = col_botao.button(
            "Baixar pedidos agora", type="primary", disabled=SINAL_AGORA.exists(),
            help="O robô baixa os pendentes em até 5 segundos, sem esperar os 30 minutos.",
        )
        parar = col_parar.button("⏹ Desligar o robô", disabled=SINAL_PARAR.exists(),
                                 help="O robô termina em até 5 segundos. O Chrome dele fica aberto.")
        if SINAL_PARAR.exists():
            col_info.info("Desligando o robô (até 5 segundos). Atualize a página.")
        elif SINAL_AGORA.exists():
            col_info.info("Pedido enviado ao robô: ele começa em até 5 segundos. Atualize a página para acompanhar.")
        if agora_clicado:
            fila.pedir_baixar_agora(SINAL_AGORA)
            st.rerun()
        if parar:
            fila.desligar_robo(SINAL_PARAR)
            st.session_state["robo_msg"] = "Pedido para desligar enviado: o robô para em até 5 segundos."
            st.rerun()

    nomes = _nomes_pedidos(str(pasta_pedidos()))
    if nomes is None:
        st.warning("A pasta PEDIDOS da rede não respondeu ainda (rede lenta?): a lista é lida por trás e aparece na "
                   "próxima atualização. Pedidos baixados agora podem aparecer como pendentes.")

    # =========================================================
    # CONFERÊNCIA DOS DOWNLOADS (17/11: "validar se todos foram realmente baixados")
    # Roda sempre que a página abre e também no robô, antes de cada remessa.
    # =========================================================

    if pode_robo and st.button("🔎 Conferir downloads agora",
                                    help="Lê já os PDFs novos da pasta PEDIDOS (sem esperar a importação) e confere "
                                         "os pedidos da fila dos últimos 7 dias."):
        from scripts.ler_pedidos import atualizar_pedidos

        with closing(get_connection()) as conn_rw:
            _novos, _erros, _avisos = atualizar_pedidos(conn_rw, pasta_pedidos())
            conn_rw.commit()
        _nomes_pedidos.clear()
        st.session_state["conf_msg"] = f"Conferido agora: {_novos} PDF(s) novo(s) lido(s)" + (
            f", {_erros} com erro" if _erros else "") + "."
        st.rerun()
    if st.session_state.get("conf_msg"):
        st.success(st.session_state.pop("conf_msg"))

    with conectar_leitura() as conn:
        conferencia = fila.conferir_downloads(conn, nomes, desde=datetime.now().date() - pd.Timedelta(days=7))
    problemas = conferencia[conferencia["gravidade"] == fila.PROBLEMA]
    aguardando = conferencia[conferencia["gravidade"] == fila.AGUARDANDO]
    if nomes is None:
        pass
    elif problemas.empty:
        st.success("Conferência dos downloads (últimos 7 dias): tudo baixado e lido"
                   + (f"; {len(aguardando)} aguardando o robô ou a importação." if len(aguardando) else "."))
    else:
        with st.expander(f"⚠️ Conferência dos downloads: {len(problemas)} pedido(s) com problema", expanded=False):
            st.dataframe(problemas[["numero", "adicionado_em", "problema", "arquivo"]], hide_index=True, width="stretch",
                         column_config={"numero": st.column_config.NumberColumn("Pedido", format="%d"),
                                        "adicionado_em": "Colado em", "problema": "O que houve",
                                        "arquivo": "PDF"})
            st.caption("Erro na última tentativa: o robô tenta de novo sozinho (até 3 vezes). Confira no Protheus se o "
                       "número está certo. \"Baixar de novo\" zera as tentativas e baixa já.")
            if pode_robo:
                with st.form("conf_rebaixar"):
                    sel = st.multiselect("Baixar de novo", list(problemas["numero"]), default=list(problemas["numero"]))
                    if st.form_submit_button("Baixar de novo os selecionados") and sel:
                        with closing(get_connection()) as conn_rw:
                            fila.baixar_de_novo(conn_rw, sel)
                        if not parado:
                            fila.pedir_baixar_agora(SINAL_AGORA)
                        st.session_state["conf_msg"] = (f"{len(sel)} pedido(s) marcado(s) para baixar de novo"
                                                        + ("" if not parado else "; ligue o robô") + ".")
                        st.rerun()

    # =========================================================
    # COLAR MENSAGENS (só neste computador)
    # =========================================================

    if pode_robo:
        with st.form("colar", clear_on_submit=True):
            texto = st.text_area(
                "Mensagens do grupo",
                height=180,
                placeholder="Cole aqui uma ou várias mensagens (ex.: PEDIDO: 353693 / ORDEM: 004956 ...). "
                            "Vale lista: \"Pedido influencer liberado: 126154, 126164\" ou um número por linha.",
                help="Ficam guardados o número do pedido, a ordem, o tipo de envio e a observação (o que vem depois do número na mesma linha, ex.: \"(Obs faturamento: Cliente Suframa)\"), que aparece no Faturar. O resto do texto é descartado.",
            )
            enviar = st.form_submit_button("Adicionar à fila", type="primary")
        if enviar:
            achados = fila.extrair_pedidos(texto)
            if not achados:
                st.warning("Nenhum número de pedido encontrado no texto colado.")
            else:
                with closing(get_connection()) as conn_rw:
                    r = fila.adicionar(conn_rw, achados)
                    # 11/12: o colado também vira liberação (a logística recebe o mesmo aviso do portal)
                    from . import liberacoes
                    novos_r = set(r["novos"])
                    liberacoes.registrar_da_mensagem(conn_rw, [p for p in achados if p["numero"] in novos_r],
                                                     (usuario() or {}).get("login", "") or "este computador")
                st.session_state["fila_msg"] = (
                    f"{len(r['novos'])} pedido(s) adicionado(s)"
                    + (f"; {len(r['ja_na_fila'])} já estavam na fila" if r["ja_na_fila"] else "")
                    + (f"; marcado(s) como influencer: {', '.join(map(str, r['influencer']))}"
                       if r.get("influencer") else "")
                    + (f"; estava(m) encerrado(s) e foi(ram) reaberto(s): {', '.join(map(str, r['reabertos']))}"
                       if r.get("reabertos") else "")
                    + (f"; observação guardada (aparece no Faturar): {', '.join(map(str, r['observacoes']))}"
                       if r.get("observacoes") else "")
                    + "."
                )
                st.rerun()
        if st.session_state.get("fila_msg"):
            st.success(st.session_state.pop("fila_msg"))
    else:
        st.info("Só consulta: colocar pedidos na fila precisa da permissão \"Ligar/desligar o robô de pedidos\" (ou o computador do faturamento).")

    # =========================================================
    # SITUAÇÃO
    # =========================================================

    with conectar_leitura() as conn:
        df = fila.situacao(conn, nomes)

    if df.empty:
        st.info("A fila está vazia.")
        return

    df = df.copy()
    df["adicionado_em"] = pd.to_datetime(df["adicionado_em"], errors="coerce")
    agora = datetime.now()
    df["esperando_min"] = ((agora - df["adicionado_em"]).dt.total_seconds() // 60).astype("Int64")

    pend = df[df["situacao"] == "pendente"]
    hoje = df[df["adicionado_em"].dt.date == agora.date()]

    c1, c2, c3 = st.columns(3)
    with c1:
        metric_card("Pendentes", len(pend),
                    f"mais antigo há {int(pend['esperando_min'].max())} min" if len(pend) else "nada a baixar")
    with c2:
        metric_card("Baixados hoje", int((hoje["situacao"] == "baixado").sum()), f"de {len(hoje)} colados hoje")
    with c3:
        metric_card("Na fila (total)", len(df), f"{int((df['situacao'] == 'ignorado').sum())} ignorado(s)")

    config = {
        "numero": st.column_config.NumberColumn("Pedido", format="%d"),
        "ordem": "Ordem",
        "tipo_envio": "Envio",
        "adicionado_em": st.column_config.DatetimeColumn("Colado em", format="DD/MM/YYYY HH:mm"),
        "esperando_min": st.column_config.NumberColumn("Esperando (min)", format="%d"),
        "situacao": "Situação",
        "tentativas": st.column_config.NumberColumn("Tentativas do robô", format="%d"),
        "ultimo_erro": "Último erro",
        "de_novo": st.column_config.CheckboxColumn("Baixar de novo"),
    }

    st.subheader("Pendentes")
    if pend.empty:
        st.success("Todos os pedidos da fila já têm PDF na pasta.")
    else:
        st.dataframe(pend[["numero", "ordem", "tipo_envio", "adicionado_em", "esperando_min",
                           "tentativas", "ultimo_erro", "de_novo"]],
                     hide_index=True, width="stretch", column_config=config)
        if pode_robo:
            with st.form("ignorar"):
                tirar = st.multiselect("Tirar da fila (não precisa de PDF)", list(pend["numero"]))
                if st.form_submit_button("Tirar da fila") and tirar:
                    with closing(get_connection()) as conn_rw:
                        fila.ignorar(conn_rw, tirar)
                    st.rerun()

    if pode_robo:
        with st.expander("Baixar de novo: pedido que aparece como baixado mas o PDF está errado ou faltando", key="exp_fila_baixar_de_novo", on_change="rerun"):
            st.caption("O robô baixa outra vez e salva como pedido_<n>_v2.pdf (o PDF anterior não é apagado). "
                       "Pode digitar um pedido que nem está na fila.")
            with st.form("baixar_de_novo", clear_on_submit=True):
                escolhidos = st.multiselect("Pedidos da fila", sorted(df.loc[df["situacao"] != "pendente", "numero"],
                                                                       reverse=True))
                outros = st.text_input("Outros números (opcional)", placeholder="ex.: 361121, 353694")
                agora_tambem = st.checkbox("Baixar agora (sem esperar os 30 min)", value=True,
                                           disabled=robo["estado"] == "parado")
                if st.form_submit_button("Baixar de novo"):
                    import re as _re

                    numeros = sorted({int(n) for n in escolhidos} | {int(n) for n in _re.findall(r"\d{4,9}", outros)})
                    if numeros:
                        with closing(get_connection()) as conn_rw:
                            fila.baixar_de_novo(conn_rw, numeros)
                        if agora_tambem and robo["estado"] != "parado":
                            fila.pedir_baixar_agora(SINAL_AGORA)
                        st.session_state["fila_msg"] = (f"{len(numeros)} pedido(s) voltaram para pendente: "
                                                        + ", ".join(map(str, numeros)) + ".")
                        st.rerun()

    # =========================================================
    # INFLUENCER (17/11, pedido do usuário)
    # =========================================================
    st.subheader("Pedidos de influencer")
    st.caption("Nem o XML nem o PDF do pedido dizem que é influencer: marque aqui. Mensagem colada com a palavra "
               "\"influencer\" no bloco do pedido já marca sozinha. Desmarcar não apaga (fica no histórico).")
    with conectar_leitura() as conn:
        inf = fila.influencers_com_nf(conn)
    if pode_robo:
        with st.form("influencer", clear_on_submit=True):
            i1, i2 = st.columns([2, 3])
            numeros_inf = i1.text_input("Número(s) do pedido", placeholder="ex.: 372357, 372360")
            nome_inf = i2.text_input("Nome do influencer (opcional)", max_chars=60)
            if st.form_submit_button("Marcar como influencer") and numeros_inf.strip():
                lista = [int(x) for x in re.findall(r"\d{4,9}", numeros_inf)]
                with closing(get_connection()) as conn_rw:
                    feitos = fila.marcar_influencer(conn_rw, lista, nome_inf, "manual",
                                                    (usuario() or {}).get("login", ""))
                st.session_state["fila_msg"] = (f"Marcado(s) como influencer: {', '.join(map(str, feitos))}."
                                                if feitos else "Esses pedidos já estavam marcados.")
                st.rerun()
    if inf.empty:
        st.caption("Nenhum pedido marcado ainda.")
    else:
        st.dataframe(inf, hide_index=True, width="stretch", column_config={
            "pedido": st.column_config.NumberColumn("Pedido", format="%d"), "influencer": "Influencer",
            "cliente": "Cliente (no pedido)", "data_pedido": "Data do pedido",
            "valor_pedido": st.column_config.NumberColumn("Valor do pedido", format="R$ %.2f"),
            "nf": st.column_config.NumberColumn("NF", format="%d", help="Vazia: ainda não faturado ou sem PDF do pedido"),
            "data_nf": "Data da NF", "origem": "Marcado por", "marcado_em": "Quando", "marcado_por": "Quem"})
        if pode_robo:
            tirar = st.selectbox("Marcou errado? Desmarcar o pedido", [None] + list(inf["pedido"]), key="inf_tirar")
            if tirar and st.button("Desmarcar"):
                with closing(get_connection()) as conn_rw:
                    fila.desmarcar_influencer(conn_rw, tirar)
                st.rerun()

    with st.expander(f"Histórico da fila ({len(df)})"):
        st.dataframe(df[["numero", "ordem", "tipo_envio", "adicionado_em", "situacao"]],
                     hide_index=True, width="stretch", column_config=config)
