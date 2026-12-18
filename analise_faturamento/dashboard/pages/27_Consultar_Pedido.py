"""Consultar pedido (16/12, pedido do usuário): procura por número do pedido OU da NF e mostra a ficha completa
(identificação, situação, comercial, financeiro, fiscal, separação/expedição, observações e linha do tempo).

A mesma tela abre numa janela pelo botão "🔎 Consultar pedido" do menu lateral (utils/portal.py), em qualquer página
do painel. Só leitura, menos as observações, que são as mesmas do Faturar (utils/observacoes_pedido.py).
Endereço direto: Consultar_Pedido?numero=900549.
"""
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import tela_consulta_pedido  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.portal import pode, usuario  # noqa: E402
from utils.ui import inject_card_css, page_header  # noqa: E402

st.set_page_config(page_title="Consultar pedido", page_icon="🔎", layout="wide")
inject_card_css()
page_header("Consultar pedido", "Pedido ou NF, antigos ou de hoje: tudo o que o sistema sabe deles numa tela só.",
            compacto=True)

quem = (usuario() or {}).get("login", "") or "este computador"
pode_editar = pode("separar_pedidos") or esta_maquina()    # a mesma regra do Faturar para gravar observação
inicial = str(st.query_params.get("numero", "")).strip()
tela_consulta_pedido.mostrar("cons", quem, pode_editar, numero_inicial=inicial if inicial.isdigit() else "")
