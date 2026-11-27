from utils.formato import brl, numero, pct, tabela
import pandas as pd


def test_formato_brasileiro():
    assert brl(1234567.891) == "R$ 1.234.567,89"
    assert pct(12.345) == "12,3%"
    assert numero(None) == "" and numero(3, 0) == "3"
    df = pd.DataFrame({"Transportadora": ["Kronos"], "Cotações": [1200], "Valor_Médio": [1500.5],
                       "Prazo_Médio": [3.25], "Taxa de Escolha": [40.0], "Melhor Preço": [True]})
    html = tabela(df).to_html()
    for esperado in ("1.200", "1.500,50", "3,2", "40,0%", "True"):
        assert esperado in html, esperado
