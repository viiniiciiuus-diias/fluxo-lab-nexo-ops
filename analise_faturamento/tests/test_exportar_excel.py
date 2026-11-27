"""Excel de output: tabelas formatadas, tipos certos e arquivo aberto."""

import datetime as dt

from openpyxl import load_workbook

from scripts import exportar_excel as exp
from scripts import importar_incremental as imp
from tests.conftest import evento_xml, gravar, nfe_xml


def _importar(banco, pasta, tmp_path, exportar=True):
    return imp.executar(acionado_por="teste", fontes=[("fonte", pasta)], db_path=banco,
                        excel_path=tmp_path / "saida.xlsx", lock_path=tmp_path / "x.lock",
                        exportar=exportar, log=False)


def test_excel_tem_tabelas_datas_e_numeros(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", nfe_xml(1001, valor=1234.5))
    gravar(pasta_xml, "c.xml", evento_xml(1001))
    r = _importar(banco, pasta_xml, tmp_path)
    assert r["excel"].startswith("gerado")

    wb = load_workbook(tmp_path / "saida.xlsx")
    assert {"Notas", "Itens", "Impostos", "Clientes", "Transporte", "Eventos", "Inutilizacoes"} <= set(wb.sheetnames)
    for ws in wb.worksheets:
        assert len(ws.tables) == 1, ws.title

    ws = wb["Notas"]
    cab = [c.value for c in ws[1]]
    linha = {c: ws.cell(row=2, column=i + 1) for i, c in enumerate(cab)}
    assert isinstance(linha["data"].value, dt.datetime)
    assert linha["data"].value == dt.datetime(2026, 11, 4, 10, 0)
    assert linha["valor_total"].value == 1234.5 and linha["valor_total"].number_format == "#,##0.00"
    assert linha["numero"].value == 1001
    assert linha["status"].value == "CANCELADA"
    assert linha["transportadora"].value == "KRONOS TRANSPORTES"


def test_excel_aberto_fica_pendente_e_sai_na_proxima(banco, pasta_xml, tmp_path, monkeypatch):
    gravar(pasta_xml, "a.xml", nfe_xml(1001))

    def recusa(*_):
        raise PermissionError("arquivo em uso")

    monkeypatch.setattr(exp.os, "replace", recusa)
    r1 = _importar(banco, pasta_xml, tmp_path)
    assert r1["excel"].startswith("pendente")
    assert r1["situacao"] == "ok"  # não falha por causa do Excel
    assert not (tmp_path / ".tmp_saida.xlsx").exists()

    monkeypatch.undo()
    r2 = _importar(banco, pasta_xml, tmp_path)  # nada novo, mas o Excel estava pendente
    assert r2["arquivos_novos"] == 0
    assert r2["excel"].startswith("gerado")
    assert (tmp_path / "saida.xlsx").exists()
