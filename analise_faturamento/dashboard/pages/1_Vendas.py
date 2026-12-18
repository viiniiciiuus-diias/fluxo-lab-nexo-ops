import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Vendas", page_icon="💰", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils.auth import require_login
from utils.data_loader import carregar_dados
from utils.filters import aplicar_filtros
from utils.operation_pages import cabecalho_operacao, render_operacao_page


require_login("vendas")

notas, itens, _, _ = carregar_dados()
inicio_base = notas["data"].min() if not notas.empty else None   # 08/12: 1º dia do banco (mês incompleto fica fora da projeção)
cabecalho_operacao("Vendas")   # 14/12: cabeçalho, depois a barra de filtros
from utils.operation_pages import _condicoes_das_nfs  # noqa: E402
_cond_nf, _codigos = _condicoes_das_nfs()     # 16/12 (usuário): filtro por condição de pagamento
notas, itens, _ = aplicar_filtros(notas, itens, condicoes=_cond_nf, codigos=_codigos)

render_operacao_page("Vendas", "VENDA", "Faturamento", notas, itens, mostrar_total=True, inicio_base=inicio_base, cabecalho=False)
