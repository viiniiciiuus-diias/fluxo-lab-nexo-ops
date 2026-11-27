"""Números no formato brasileiro (1.234,56) para cards, tabelas e gráficos.

O Python e o Plotly usam o formato americano (1,234.56) por padrão. Aqui fica
um lugar só para trocar: cards usam `brl`/`pct`, tabelas usam `tabela` (o
Streamlit mostra o texto formatado e continua ordenando pelo número) e os
gráficos usam `SEPARADORES` no `update_layout`.
"""

import pandas as pd

# Plotly: primeiro o separador decimal, depois o de milhar.
SEPARADORES = ",."


def numero(valor, casas=2):
    """1234.5 -> '1.234,50'."""
    if valor is None or pd.isna(valor):
        return ""
    texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def brl(valor):
    """1234.5 -> 'R$ 1.234,50'."""
    return f"R$ {numero(valor)}"


def pct(valor, casas=1):
    """12.34 -> '12,3%' (o valor já vem em %)."""
    return f"{numero(valor, casas)}%"


def _formato_coluna(nome, serie):
    nome = str(nome).upper()
    if pd.api.types.is_bool_dtype(serie):
        return None
    if pd.api.types.is_integer_dtype(serie):
        return lambda v: numero(v, 0)
    if not pd.api.types.is_float_dtype(serie):
        return None
    if "TAXA" in nome or "%" in nome:
        return lambda v: pct(v)
    if "PRAZO" in nome:
        return lambda v: numero(v, 1)
    return lambda v: numero(v, 2)


def tabela(df):
    """Styler com os números no formato brasileiro, para st.dataframe."""
    formatos = {c: f for c in df.columns if (f := _formato_coluna(c, df[c])) is not None}
    return df.style.format(formatos)
