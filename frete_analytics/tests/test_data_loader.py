"""Leitura da planilha FRETES MENSAIS pela página principal (dados sintéticos)."""
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utils import data_loader  # noqa: E402


def test_le_planilha_real_com_titulos_com_espaco(monkeypatch, tmp_path):
    caminho = tmp_path / "FRETES MENSAIS - 2026.xlsx"
    wb = openpyxl.Workbook()
    f = wb.active
    f.title = "Fretes"
    f.append(["Pedido", "DATA ", "MÊS", "ANO", "CLIENTE ", "CIDADE ", "UF", "REGIAO",
              "NF", "VALOR DA NF", "QTDE VOLUME", "VALOR DO FRETE", "TRANSPORTADORA"])
    f.append([342180, "03/11/2026", "NOV", 2026, "CLIENTE", "RECIFE", "PE", "NORDESTE",
              281236, 3096.24, 8, 350.0, "Kronos"])
    f.append([None, "02/04/2026", "ABR", 2026, "OUTRO", "SAO PAULO", "SP", "SUDESTE",
              278000, 1000, 2, 50.0, "TEX"])
    h = wb.create_sheet("historico_cotacoes")
    h.append(["Pedido", "Cliente", "Transportadora", "Valor Frete", "Prazo", "Escolhida"])
    h.append([342180, "CLIENTE", "Kronos", 350, 5, "Sim"])
    wb.save(caminho)
    monkeypatch.setenv("FRETE_PLANILHA_FRETES", str(caminho))

    df = data_loader.preparar_dados(data_loader.carregar_fretes())
    hist = data_loader.preparar_historico_cotacoes(data_loader.carregar_historico_cotacoes())
    assert list(df["PEDIDO"]) == ["342180", ""]
    assert df["CLIENTE"].iloc[0] == "CLIENTE"
    assert set(hist["Pedido"]) & set(df["PEDIDO"]) == {"342180"}
