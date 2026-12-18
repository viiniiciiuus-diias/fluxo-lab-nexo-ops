"""Bloco de tela das observações do pedido (16/12). Usado na ficha do Faturar e na Consulta de pedido: as duas leem e
gravam pela mesma função (utils/observacoes_pedido.py), na mesma tabela.

- abertas que exigem atenção: caixa vermelha, logo no topo da ficha (antes dos cartões);
- abertas só informativas: caixa amarela;
- resolvidas e o histórico de cada mudança: num expansor, nunca apagados.
Quem grava: quem já pode gravar no Faturar (`separar_pedidos` ou este computador). Observação não trava o faturamento.
"""
from __future__ import annotations

import html
import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

from . import observacoes_pedido as OP
from .db import get_connection
from .paths import DB_PATH


def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def _hora(texto):
    try:
        return pd.Timestamp(texto).strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return texto or "—"


def _rodape(o):
    partes = [OP.CATEGORIAS.get(o["categoria"], o["categoria"]), f"registrada por {OP.quem_registrou(o)} em {_hora(o['registrada_em'])}"]
    if o.get("editada_em"):
        partes.append(f"editada em {_hora(o['editada_em'])}")
    return " · ".join(partes)


def _gravar(funcao, *args, sucesso="", chave_msg="fat_msg", **kw):
    try:
        with closing(get_connection()) as conn:
            funcao(conn, *args, **kw)
        if sucesso:
            st.session_state[chave_msg] = sucesso
    except ValueError as erro:
        st.session_state[chave_msg.replace("msg", "erro")] = str(erro)
    st.rerun()


def painel(numero, quem, pode_editar, chave="obs", chave_msg="fat_msg", liberado=False, ocultar_financeiras=False):
    """Mostra e (com permissão) grava as observações do pedido `numero`. `liberado`: o pedido está liberado para
    faturar (a caixa diz isso, para quem fatura ler antes de continuar). `ocultar_financeiras` (16/12, usuário: a
    logística vê a consulta, mas não as questões financeiras): tira as de categoria "financeira" e o histórico delas."""
    numero = int(numero)
    with _ro() as conn:
        todas = OP.listar(conn, numero)
        hist = OP.historico(conn, numero)
    if ocultar_financeiras:
        fora = {o["id"] for o in todas if o["categoria"] == "financeira"}
        todas = [o for o in todas if o["id"] not in fora]
        hist = [h for h in hist if h.get("observacao_id") not in fora]
        if fora:
            st.caption(f"🔒 {len(fora)} observação(ões) financeira(s): só Faturamento e Financeiro veem.")
    abertas = [o for o in todas if o["aberta"]]
    resolvidas = [o for o in todas if not o["aberta"]]
    for o in sorted(abertas, key=lambda o: not o["atencao"]):
        texto = html.escape(o["texto"])
        if o["atencao"]:
            topo = "⚠️ **LEIA ANTES DE FATURAR**" if liberado else "⚠️ **Observação que exige atenção**"
            st.error(f"{topo}  \n**{texto}**  \n:small[{_rodape(o)}]")
        else:
            st.warning(f"📝 {texto}  \n:small[{_rodape(o)}]")
        if pode_editar:
            b1, b2, _ = st.columns([1, 1, 4])
            with b1.popover("✏️ Editar", width="stretch"):
                with st.form(f"{chave}_ed_{o['id']}", enter_to_submit=False):
                    novo = st.text_area("Texto", o["texto"], max_chars=OP.LIMITE)
                    cat = st.selectbox("Tipo", list(OP.CATEGORIAS), index=list(OP.CATEGORIAS).index(o["categoria"]),
                                       format_func=OP.CATEGORIAS.get)
                    at = st.checkbox("Exige atenção antes de faturar", value=o["atencao"])
                    if st.form_submit_button("Salvar a alteração", type="primary"):
                        _gravar(OP.editar, o["id"], novo, por=quem, atencao=at, categoria=cat,
                                sucesso=f"Observação do pedido {numero} alterada (o texto anterior fica no histórico).",
                                chave_msg=chave_msg)
            if b2.button("✅ Resolvida", key=f"{chave}_res_{o['id']}", width="stretch",
                         help="Sai do destaque. Continua no histórico e na consulta do pedido."):
                _gravar(OP.resolver, o["id"], por=quem, sucesso=f"Observação do pedido {numero} marcada como resolvida.",
                        chave_msg=chave_msg)
    if pode_editar:
        with st.expander("➕ Adicionar observação ao pedido", key=f"{chave}_exp_novo", on_change="rerun",
                         expanded=False):
            n_form = st.session_state.get(f"{chave}_n", 0)
            with st.form(f"{chave}_novo_{numero}_{n_form}", enter_to_submit=False):
                texto = st.text_area("Observação", max_chars=OP.LIMITE,
                                     placeholder="ex.: Perguntar para o financeiro se está tudo correto")
                c1, c2 = st.columns(2)
                cat = c1.selectbox("Tipo", list(OP.CATEGORIAS), format_func=OP.CATEGORIAS.get)
                at = c2.checkbox("Exige atenção antes de faturar", value=True,
                                 help="Aparece em vermelho na ficha e na lista do Faturar. Não trava o faturamento.")
                if st.form_submit_button("Salvar observação", type="primary"):
                    st.session_state[f"{chave}_n"] = n_form + 1
                    _gravar(OP.adicionar, numero, texto, categoria=cat, atencao=at, por=quem,
                            sucesso=f"Observação gravada no pedido {numero}. Ela acompanha o pedido em todas as etapas.",
                            chave_msg=chave_msg)
    if resolvidas or hist:
        with st.expander(f"🕓 Histórico das observações ({len(todas)} registrada(s), {len(resolvidas)} resolvida(s))",
                         key=f"{chave}_exp_hist", on_change="rerun"):
            for o in resolvidas:
                st.markdown(f"~~{html.escape(o['texto'])}~~  \n:small[{_rodape(o)} · resolvida por "
                            f"{o['resolvida_por'] or '—'} em {_hora(o['resolvida_em'])}]")
                if pode_editar and st.button("↩️ Reabrir", key=f"{chave}_reab_{o['id']}"):
                    _gravar(OP.reabrir, o["id"], por=quem, sucesso=f"Observação do pedido {numero} reaberta.",
                            chave_msg=chave_msg)
            if hist:
                st.dataframe(pd.DataFrame([{
                    "Quando": _hora(h["quando"]), "O que": OP.ROTULO_ACAO.get(h["acao"], h["acao"]), "Por": h["por"] or "—",
                    "Antes": h["texto_antes"] or "", "Depois": h["texto_depois"] or ""} for h in hist]),
                    hide_index=True, width="stretch")
    if not todas and not pode_editar:
        st.caption("Sem observações neste pedido.")
