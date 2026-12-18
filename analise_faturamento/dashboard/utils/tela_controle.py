"""Blocos de tela do controle dos pedidos sem NF (24/11: saíram da página Separação de pedidos para a aba
"Controle" da página Faturar, a pedido do usuário; a Separação de pedidos ficou só com o que a logística usa).

Cada função desenha um bloco. As mensagens de sucesso/erro vão para `st.session_state[f"{chave}_msg"]` /
`[f"{chave}_erro"]`, que a página mostra no topo depois do `st.rerun()`.
"""
import sqlite3
from contextlib import closing
from datetime import timedelta

import pandas as pd
import streamlit as st

from . import saude, separacao as sep
from .db import get_connection
from .paths import DB_PATH
from .ui import metric_card

COLS = {
    "pedido": st.column_config.NumberColumn("Pedido", format="%d"),
    "cliente": "Cliente", "tipo_envio": "Envio",
    "liberado_em": st.column_config.DatetimeColumn("Liberado em", format="DD/MM HH:mm"),
    "dias_uteis": st.column_config.NumberColumn("Dias úteis sem NF", format="%d"),
    "situacao": "Situação",
    "inicio": st.column_config.DatetimeColumn("Início", format="DD/MM HH:mm"),
    "fim": st.column_config.DatetimeColumn("Separado/conferido", format="DD/MM HH:mm"),
    "entregue": st.column_config.DatetimeColumn("Liberado para faturamento", format="DD/MM HH:mm"),
    "minutos_separacao": st.column_config.NumberColumn("Tempo de separação (min)", format="%d"),
    "por": "Quem anotou",
    "nf": st.column_config.NumberColumn("NF", format="%d"),
    "data_nf": "Data da NF",
    "nf_provavel": st.column_config.TextColumn(
        "NF provável (conferir)", help="NF do mesmo cliente com valor diferente do pedido (Saúde dos dados, aba "
                                       "Pedido x NF). Se for ela, marque como faturado na aba Controle do Faturar."),
    "valor_pedido": st.column_config.NumberColumn("Valor do pedido", format="R$ %.2f"),
    "sem_aviso": st.column_config.CheckboxColumn("Fora do aviso", help="Cliente que agenda a entrega antes de "
                                                                      "faturar: não entra no aviso de pedido parado."),
}


def conectar_leitura():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def provaveis(conn, hoje):
    """{pedido: [NFs]}: NF sem pedido exato que tem este pedido como candidato (aba Pedido x NF)."""
    try:
        px = saude.pedidos_x_nf(conn, hoje - timedelta(days=60), hoje)
    except Exception:
        return {}
    r = {}
    for nf, cand in zip(px["numero"], px["candidatos"]):
        for p in cand or []:
            r.setdefault(int(p), []).append(int(nf))
    return r


def parados(quadro, hoje, chave):
    """Aviso de pedido sem NF há X dias úteis + cards. Devolve (aberto, dias, exibir_todos)."""
    dias = st.number_input("Avisar pedido sem NF há quantos dias úteis (seg a sex, desde a liberação)?",
                           min_value=0, max_value=30, value=sep.DIAS_ALERTA, step=1, key=f"{chave}_dias")
    aberto = sep.em_aberto(quadro)
    exibir_todos = st.toggle("Exibir todos (inclusive os clientes fora do aviso, como os de agendamento)", value=False,
                             key=f"{chave}_exibir_todos")
    lista = sep.parados(quadro, dias, todos=exibir_todos)
    hoje_q = quadro[quadro["liberado_em"].dt.date == hoje]
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        n_fora = int(aberto["sem_aviso"].fillna(False).astype(bool).sum())
        metric_card("Sem NF (em aberto)", len(aberto), f"{len(lista)} há {dias}+ dia(s) útil(eis)"
                    + (f" · {n_fora} de clientes fora do aviso" if n_fora else ""))
    with c2:
        # 27/11 (usuário): sem contar os clientes de agendamento (fora do aviso: Bazar Estrela, MEGAMAX), que ficam
        # esperando a data combinada e não são trabalho da separação agora
        fora = aberto["sem_aviso"].fillna(False).astype(bool)
        aguardando = aberto["situacao"] == sep.AGUARDANDO
        n_agend = int((aguardando & fora).sum())
        metric_card("Aguardando separação", int((aguardando & ~fora).sum()),
                    f"{int((aberto['situacao'] == sep.EM_SEPARACAO).sum())} em separação agora"
                    + (f" · {n_agend} de agendamento fora da conta" if n_agend else ""),
                    ajuda="Pedidos liberados que a logística ainda não separou, sem contar os clientes de agendamento "
                          "(Bazar Estrela, MEGAMAX e outros marcados como fora do aviso), que esperam a data combinada.")
    with c3:
        metric_card("Separados hoje", int((quadro["fim"].dt.date == hoje).sum()), f"de {len(hoje_q)} liberados hoje")
    with c4:
        metric_card("No faturamento sem NF", int((aberto["situacao"] == sep.NO_FATURAMENTO).sum()),
                    "liberados, esperando a nota")
    if lista.empty:
        st.success(f"Nenhum pedido sem NF há {dias} dia(s) útil(eis) ou mais.")
    else:
        st.error(f"⏰ {len(lista)} pedido(s) liberado(s) há {dias} dia(s) útil(eis) ou mais sem nota fiscal.")
        st.dataframe(lista[["pedido", "cliente", "tipo_envio", "liberado_em", "dias_uteis", "situacao",
                            "nf_provavel"]], hide_index=True, width="stretch", column_config=COLS)
    return aberto, dias, exibir_todos


def marcar_faturado(aberto, quem, chave):
    """Liga o pedido à NF de valor diferente (corte, desconto, frete)."""
    if aberto.empty:
        return
    with st.container(border=True):
        st.markdown("**Marcar como faturado** (a NF saiu com valor diferente do pedido: corte, desconto, frete)")
        m1, m2, m3 = st.columns([3, 1, 1], vertical_alignment="bottom")
        info = {int(p): (c if isinstance(c, str) else "cliente ?", nf) for p, c, nf in
                zip(aberto["pedido"], aberto["cliente"], aberto["nf_provavel"])}
        com_prov = [p for p, (_, nf) in info.items() if nf]
        ordem = com_prov + [p for p in info if p not in com_prov]
        ped_fat = m1.selectbox("Pedido", ordem, index=None, placeholder="escolha", key=f"{chave}_fat_pedido",
                               format_func=lambda p: f"{p} · {info[int(p)][0]}"
                               + (f" · NF provável {info[int(p)][1]}" if info[int(p)][1] else ""))
        sugestao = 0
        if ped_fat:
            prov = str(info[int(ped_fat)][1]).split(",")[0].strip()
            sugestao = int(prov) if prov.isdigit() else 0
        nf_fat = m2.number_input("NF", min_value=0, step=1, value=sugestao, key=f"{chave}_fat_nf_{ped_fat}")
        if m3.button("Marcar como faturado", type="primary", disabled=not ped_fat, key=f"{chave}_fat_botao"):
            try:
                with closing(get_connection()) as conn_rw:
                    sep.marcar_faturado(conn_rw, ped_fat, nf_fat, quem)
                st.session_state[f"{chave}_msg"] = f"Pedido {ped_fat} marcado como faturado na NF {int(nf_fat)}."
            except ValueError as erro:
                st.session_state[f"{chave}_erro"] = str(erro)
            st.rerun()
        st.caption("Pedidos com NF provável aparecem primeiro, com a NF já preenchida. Errou? \"Reabrir\" em "
                   "\"Encerrar ou reabrir\" (nada é apagado).")


def encerrar(quadro, aberto, quem, chave):
    with st.expander("Encerrar pedido que não vai ter NF (cancelado, juntado em outro) ou reabrir", key=f"exp_encerrar_{chave}", on_change="rerun"):
        st.caption("O pedido sai do aviso e da lista de pedidos sem NF. Nada é apagado e dá para reabrir.")
        with st.form(f"{chave}_encerrar", clear_on_submit=True):
            e1, e2, e3 = st.columns([2, 1, 3])
            ped = e1.selectbox("Pedido", [int(p) for p in aberto["pedido"]], index=None, placeholder="escolha")
            nf = e2.number_input("NF (se houver)", min_value=0, step=1, value=0)
            motivo = e3.text_input("Motivo", max_chars=200, placeholder="ex.: pedido cancelado no Protheus")
            if st.form_submit_button("Encerrar"):
                try:
                    if not ped:
                        raise ValueError("Escolha o pedido.")
                    with closing(get_connection()) as conn_rw:
                        sep.encerrar(conn_rw, ped, motivo, nf or None, quem)
                    st.session_state[f"{chave}_msg"] = f"Pedido {ped} encerrado."
                except ValueError as erro:
                    st.session_state[f"{chave}_erro"] = str(erro)
                st.rerun()
        enc = quadro[quadro["motivo_encerrado"] != ""]       # encerrados e marcados como faturado à mão
        if not enc.empty:
            motivos = {int(p): m for p, m in zip(enc["pedido"], enc["motivo_encerrado"])}
            r1, r2 = st.columns([3, 1])
            reab = r1.selectbox("Reabrir", [None] + list(motivos), key=f"{chave}_reabrir",
                                format_func=lambda p: "escolha" if p is None else f"{p} · {motivos[int(p)]}")
            if reab and r2.button("Reabrir", key=f"{chave}_reabrir_botao"):
                with closing(get_connection()) as conn_rw:
                    sep.reabrir(conn_rw, reab)
                st.session_state[f"{chave}_msg"] = f"Pedido {reab} reaberto."
                st.rerun()


def clientes_fora_do_aviso(aberto, quem, chave, pode_alterar):
    with conectar_leitura() as conn:
        fora = sep.clientes_sem_aviso(conn)
        tem_tabela = sep._tem_tabela(conn, "clientes_sem_aviso")
    with st.expander(f"Clientes fora do aviso ({len(fora)}): os que agendam a entrega antes de faturar"):
        st.caption("Os pedidos desses clientes não entram no alerta de pedido parado nem no aviso do menu lateral "
                   "(\"Exibir todos\" traz de volta). Vale para todas as lojas (raiz do CNPJ).")
        if fora:
            st.dataframe(pd.DataFrame([{"Raiz do CNPJ": r, "Cliente": v["nome"], "Motivo": v["motivo"],
                                        "Desde": v["marcado_em"][:10], "Por": v["marcado_por"]}
                                       for r, v in fora.items()]), hide_index=True, width="stretch")
        if not tem_tabela:
            st.info("A tabela é criada pela próxima importação automática (a cada 5 minutos).")
            return
        if not pode_alterar:
            st.caption("Tirar ou devolver cliente: só neste computador.")
            return
        clientes = (aberto[(aberto["raiz"] != "") & ~aberto["raiz"].isin(list(fora))].drop_duplicates("raiz"))
        nomes = {r: (c if isinstance(c, str) else "") for r, c in zip(clientes["raiz"], clientes["cliente"])}
        k1, k2, k3 = st.columns([3, 2, 1], vertical_alignment="bottom")
        escolha = k1.selectbox("Tirar do aviso", list(nomes), index=None, placeholder="cliente com pedido em aberto",
                               format_func=lambda r: f"{nomes[r]} ({r})", key=f"{chave}_fora_cliente")
        motivo_fora = k2.text_input("Motivo", value="agendamento", max_chars=200, key=f"{chave}_fora_motivo")
        if k3.button("Tirar do aviso", disabled=not escolha, key=f"{chave}_fora_botao"):
            try:
                with closing(get_connection()) as conn_rw:
                    sep.desconsiderar_cliente(conn_rw, escolha, nomes[escolha], motivo_fora, quem)
                st.session_state[f"{chave}_msg"] = f"{nomes[escolha]}: pedidos fora do aviso."
            except ValueError as erro:
                st.session_state[f"{chave}_erro"] = str(erro)
            st.rerun()
        if fora:
            v1, v2 = st.columns([4, 1], vertical_alignment="bottom")
            volta = v1.selectbox("Voltar ao aviso", list(fora), index=None, placeholder="escolha",
                                 format_func=lambda r: f"{fora[r]['nome']} ({r})", key=f"{chave}_fora_volta")
            if v2.button("Voltar ao aviso", disabled=not volta, key=f"{chave}_volta_botao"):
                with closing(get_connection()) as conn_rw:
                    sep.voltar_ao_aviso(conn_rw, volta)
                st.session_state[f"{chave}_msg"] = f"{fora[volta]['nome']}: pedidos de volta ao aviso."
                st.rerun()


def por_dia(quadro, hoje):
    st.subheader("Por dia (últimos 14 dias)")
    diario = sep.por_dia(quadro, 14, hoje)
    st.dataframe(diario, hide_index=True, width="stretch", column_config={
        "dia": st.column_config.DateColumn("Dia", format="DD/MM/YYYY"),
        "liberados": st.column_config.NumberColumn("Liberados", format="%d"),
        "inicio_separacao": st.column_config.NumberColumn("Início de separação", format="%d"),
        "separados_conferidos": st.column_config.NumberColumn("Separados e conferidos", format="%d"),
        "entregues_faturamento": st.column_config.NumberColumn("Liberados para faturamento", format="%d"),
        "faturados": st.column_config.NumberColumn("Faturados (NF)", format="%d"),
        "minutos_medios_separacao": st.column_config.NumberColumn("Tempo médio de separação (min)", format="%d"),
    })
    grafico = diario.sort_values("dia").set_index("dia")[["liberados", "separados_conferidos", "faturados"]]
    grafico.index = pd.to_datetime(grafico.index).strftime("%d/%m")
    st.bar_chart(grafico.rename(columns={"liberados": "Liberados", "separados_conferidos": "Separados e conferidos",
                                         "faturados": "Faturados"}), stack=False)
    st.caption("Liberados = colados na Fila de pedidos. Faturados = pedidos da fila cuja NF saiu naquele dia. "
               "Só entram pedidos que passaram pela Fila de pedidos.")


def historico(quadro):
    with st.expander("Faturados e encerrados (histórico)"):
        feitos = quadro[quadro["situacao"].isin([sep.FATURADO, sep.ENCERRADO])]
        st.dataframe(feitos[["pedido", "cliente", "liberado_em", "situacao", "nf", "data_nf", "inicio", "fim",
                             "entregue", "minutos_separacao", "motivo_encerrado"]], hide_index=True, width="stretch",
                     column_config={**COLS, "motivo_encerrado": "Motivo (encerrado)"})
