"""14/12 (piloto UX): cards de estado clicáveis (ui.cards_de_estado), usados no Faturar no lugar das 5 abas."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

DASH = Path(__file__).resolve().parents[1] / "dashboard"

SCRIPT = f"""
import sys
sys.path.insert(0, {str(DASH)!r})
import streamlit as st
from utils.ui import cards_de_estado
escolha = cards_de_estado("teste_estado", [
    {{"chave": "a", "rotulo": "Aguardando", "valor": 3, "apoio": "liberados", "estado": "neutro"}},
    {{"chave": "p", "rotulo": "Prontos", "valor": 4, "apoio": "esperando a NF", "estado": "atencao"}},
    {{"chave": "f", "rotulo": "Faturados", "valor": 0, "apoio": "", "estado": "ok"}},
], padrao="p")
st.write("escolha:" + str(escolha))
"""


def _app():
    return AppTest.from_string(SCRIPT, default_timeout=30)


def test_comeca_no_padrao_e_troca_no_clique():
    at = _app().run()
    assert not at.exception
    assert "escolha:p" in at.markdown[-1].value
    at.button_group[0].set_value("a").run()
    assert "escolha:a" in at.markdown[-1].value


def test_clicar_no_card_ja_escolhido_nao_desmarca():
    at = _app().run()
    at.button_group[0].set_value(None).run()
    assert "escolha:p" in at.markdown[-1].value
    assert at.button_group[0].value == "p"


def test_card_de_atencao_com_valor_acende():
    from dashboard.utils.ui import _css_estados
    css = _css_estados("k", [{"chave": "a", "valor": 0, "estado": "atencao"},
                             {"chave": "b", "valor": 2, "estado": "atencao"}])
    assert "nth-of-type(2)" in css and "radial-gradient" in css
    assert css.count("radial-gradient") == 1   # zero não acende


def test_pedidos_vistos_no_cookie():
    """14/12 (usuário): o aviso de liberados fechado (✕) ou visto (Ver) não volta ao trocar de tela."""
    from dashboard.utils.tela_liberacoes import MAX_VISTOS, numeros_do_cookie
    assert numeros_do_cookie("101, 102,abc,,103") == [101, 102, 103]
    assert numeros_do_cookie(None) == []
    assert MAX_VISTOS >= 50
