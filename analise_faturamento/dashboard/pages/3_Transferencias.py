import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Transferências", page_icon="🔁", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils.auth import require_login
from utils.data_loader import carregar_dados
from utils.filters import aplicar_filtros
from utils.operation_pages import cabecalho_operacao, render_operacao_page


require_login("transferencias")

notas, itens, _, _ = carregar_dados()
cabecalho_operacao("Transferências")   # 14/12: cabeçalho, depois a barra de filtros
notas, itens, _ = aplicar_filtros(notas, itens)

render_operacao_page("Transferências", "TRANSFERENCIA", "Total transferido", notas, itens, cabecalho=False)
