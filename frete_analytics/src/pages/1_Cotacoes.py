"""Cotações (24/11, pedido do usuário: juntar páginas repetidas). Uma página com três partes:
Nova cotação (era a página Cotação), Em aberto (era Cotações em aberto) e Indicadores (era Indicadores de cotação).
O código de cada parte está em src/telas/; esta página só escolhe qual mostrar.

Endereço direto: /fretes/Cotacoes?aba=aberto&pedido=396124 (usado pela página Faturar do faturamento).
"""
import runpy
import sys
from pathlib import Path

import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from utils.recarga import recarregar_modulos_alterados  # noqa: E402
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o Frete Analytics
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

st.set_page_config(page_title="Cotações", page_icon="🚚", layout="wide")
st.title("Cotações")

ABAS = {"nova": "Nova cotação", "aberto": "Em aberto", "indicadores": "Indicadores"}
TELAS = {"nova": "nova_cotacao.py", "aberto": "em_aberto.py", "indicadores": "indicadores.py"}
if "cot_aba" not in st.session_state:
    pedida = str(st.query_params.get("aba", ""))
    st.session_state["cot_aba"] = pedida if pedida in ABAS else ("aberto" if st.query_params.get("pedido") else "nova")
aba = st.segmented_control("Parte", list(ABAS), format_func=ABAS.get, key="cot_aba", label_visibility="collapsed")
aba = aba or "nova"

runpy.run_path(str(SRC / "telas" / TELAS[aba]), run_name="__main__")
