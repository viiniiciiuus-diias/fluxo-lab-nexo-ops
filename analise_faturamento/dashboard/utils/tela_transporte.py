"""Quadro "Trocar o transporte" (26/11, usuário, item 9): Separação e ficha do pedido no Faturar.

A logística às vezes troca o transporte antes de faturar, e às vezes depois (há NFs já faturadas com "A DEFINIR").
"""
from contextlib import closing

import streamlit as st

from . import separacao as sep
from .db import get_connection

ROTULOS = {"NOSSO CARRO": "Nosso carro", "TRANSPORTADORA": "Transportadora", "CORREIOS": "Correios",
           "RETIRADA": "Retirada", "A DEFINIR": "A definir"}


def trocar(chave, quem, numero=None, atual=None, chave_msg=None):
    """Formulário. `numero`: pedido fixo (ficha do Faturar); sem ele, a pessoa digita. `chave_msg`: chave do
    session_state onde a mensagem de sucesso é guardada para aparecer depois do rerun."""
    with st.form(f"{chave}_form", enter_to_submit=False, border=False):
        if numero is None:
            digitado = st.text_input("Pedido", key=f"{chave}_num", max_chars=10, placeholder="ex.: 402870")
        else:
            digitado = str(numero)
        opcoes = list(ROTULOS)
        idx = opcoes.index(atual) if atual in opcoes else opcoes.index("A DEFINIR")
        novo = st.radio("Novo transporte", opcoes, index=idx, horizontal=True, key=f"{chave}_envio",
                        format_func=ROTULOS.get)
        if st.form_submit_button("Salvar o transporte", type="primary"):
            if not str(digitado).strip().isdigit():
                st.error("Digite o número do pedido.")
                return
            try:
                with closing(get_connection()) as conn:
                    antes, depois = sep.trocar_transporte(conn, int(str(digitado).strip()), novo, quem)
                texto = f"Pedido {int(str(digitado).strip())}: transporte {ROTULOS[antes].lower()} -> {ROTULOS[depois].lower()}."
                if chave_msg:
                    st.session_state[chave_msg] = texto
                    st.rerun()
                st.success(texto)
            except ValueError as erro:
                st.error(str(erro))
