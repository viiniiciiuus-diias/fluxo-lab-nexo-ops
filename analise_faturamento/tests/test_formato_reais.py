"""Tabelas do Financeiro em reais no padrão brasileiro (07/12)."""

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.utils import operation_pages as OP  # noqa: E402


def test_coluna_de_reais_vira_styler_brasileiro(monkeypatch):
    visto = {}
    monkeypatch.setattr(OP.st, "dataframe", lambda data, *a, **k: visto.update(data=data, cfg=k["column_config"]))
    df = pd.DataFrame({"Cliente": ["A", "B"], "Valor": [1226852.12, None], "Títulos": [3, 4]}, index=[0, 0])
    OP.dataframe_brl(df, column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f"),
                                        "Cliente": st.column_config.TextColumn("Nome")})
    assert "Valor" not in visto["cfg"] and "Cliente" in visto["cfg"]      # o formato do Streamlit sairia americano
    html = visto["data"].to_html()
    assert "R$ 1.226.852,12" in html
    assert visto["data"].data["Valor"].iloc[0] == 1226852.12            # continua número (ordena certo)


def test_sem_coluna_de_reais_nao_muda_nada(monkeypatch):
    visto = {}
    monkeypatch.setattr(OP.st, "dataframe", lambda data, *a, **k: visto.update(data=data))
    df = pd.DataFrame({"Mês": ["2026-12"], "Títulos": [3]})
    OP.dataframe_brl(df, column_config={"Títulos": st.column_config.NumberColumn(format="%d")})
    assert visto["data"] is df
