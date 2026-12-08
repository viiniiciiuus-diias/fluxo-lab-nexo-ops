"""Arquivo do banco (títulos baixados/liquidados) -> TÍTULOS LIQUIDADOS (07/12). Dados fictícios."""

import sys
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.utils import financeiro_db as FDB  # noqa: E402
from dashboard.utils import liquidados_banco as LB  # noqa: E402

CAB = ("<tr><td>Pagador</td><td>Vencimento</td><td>Data de Baixa/Liquida&ccedil;&atilde;o</td><td>Valor(R$)</td>"
       "<td>Carteira</td><td>Nosso n&uacute;mero</td><td>Seu&nbsp;n&uacute;mero</td><td>Situa&ccedil;&atilde;o</td>"
       "<td>Tipo de Cobran&ccedil;a</td></tr>")


def html_banco(linhas):
    corpo = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in l) + "</tr>" for l in linhas)
    return ('<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "x"><html><body><table>'
            f"<tr><td></td></tr>{CAB}{corpo}<tr><td></td></tr></table></body></html>").encode("cp1252")


LINHAS = [
    ["FULANO FICTICIO LTDA", "20/11/2026", "01/12/2026", "1.500,00", "109", "00000001", "0002900010", "Liquidado",
     "Cobrança Simples"],
    ["LOJA EXEMPLO", "01/12/2026", "01/12/2026", "300,00", "109", "00000002", "0002900020", "Liquidado",
     "Cobrança Simples"],
    ["LOJA EXEMPLO", "01/12/2026", "01/12/2026", "300,00", "109", "00000003", "0002900020", "Liquidado",
     "Cobrança Simples"],
    ["CLIENTE TESTE ME", "10/11/2026", "02/12/2026", "800,00", "157", "00000004", "000290003", "Baixado",
     "Cobrança Simples"],
    ["OUTRO TESTE", "11/11/2026", "03/12/2026", "1.234,56", "157", "00000005", "290004", "LC", "Cobrança Simples"],
]


def planilha(caminho, linhas):
    wb = Workbook()
    ws = wb.active
    ws.title = "LIQUIDADOS "
    ws.append(["CLIENTE", "VENC", "BAIXA", "VALOR", "NFE", "SITUAÇÃO", "TIPO DE COBRANÇA", "STATUS", "CONTA"])
    for l in linhas:
        ws.append(l)
    wb.save(caminho)


@pytest.fixture
def pasta(tmp_path):
    p = tmp_path / "CONTAS A RECEBER"
    p.mkdir()
    planilha(p / "TÍTULOS LIQUIDADOS 2026.xlsx", [
        ["FULANO FICTICIO LTDA", datetime(2026, 11, 20), datetime(2026, 12, 1), 1500, 2900010, "L",
         "Cobrança Simples", "PAGO", "CONTA 072"],
        ["LOJA EXEMPLO", datetime(2026, 12, 1), datetime(2026, 12, 1), 300, 2900020, "L", "Cobrança Simples", "PAGO",
         "CONTA 072"],
    ])
    return p


@pytest.fixture
def ligado(monkeypatch):
    """A automação está desligada desde 07/12 (usuário); os testes do ciclo ligam só aqui dentro."""
    monkeypatch.setattr(LB, "AUTOMATICO_LIGADO", True)


@pytest.fixture
def conn(tmp_path):
    c = FDB.conectar(tmp_path / "financeiro.db")
    yield c
    c.close()


def test_le_e_converte_como_o_financeiro(tmp_path):
    arq = tmp_path / "TitulosBaixadosLiquidados.xls"
    arq.write_bytes(html_banco(LINHAS))
    assert LB.e_arquivo_do_banco(arq)
    l = LB.ler_arquivo_banco(arq)
    assert len(l) == 5
    assert l[0]["NFE"] == 2900010 and l[0]["SITUACAO"] == "L" and l[0]["STATUS"] == "PAGO"
    assert l[0]["CONTA"] == "CONTA 072" and l[0]["VALOR"] == 1500.0
    assert l[3]["NFE"] == 290003 and l[3]["SITUACAO"] == "B" and l[3]["STATUS"] is None   # baixado: quem sabe preenche
    assert l[4]["SITUACAO"] == "LC" and l[4]["STATUS"] == "PAGO" and l[4]["VALOR"] == 1234.56


def test_nf_da_exemplar_fica_texto():
    assert LB.nf_planilha("279102E") == "279102E"
    assert LB.nf_planilha("000280602") == 280602


def test_outra_planilha_nao_e_arquivo_do_banco(tmp_path):
    vencidos = tmp_path / "VENCIDOS BANCO.xls"
    vencidos.write_bytes(b"<!DOCTYPE html><html><table><tr><td>Pagador</td><td>Vencimento</td></tr></table></html>")
    assert not LB.e_arquivo_do_banco(vencidos)


def test_carteira_desconhecida_nao_grava_nada(tmp_path):
    arq = tmp_path / "b.xls"
    arq.write_bytes(html_banco([LINHAS[0][:4] + ["999"] + LINHAS[0][5:]]))
    with pytest.raises(LB.ArquivoInvalido, match="carteira"):
        LB.ler_arquivo_banco(arq)


def test_so_as_linhas_que_faltam_contando_repetidas():
    banco = [{"NFE": 1, "VENC": datetime(2026, 12, 1).date(), "BAIXA": datetime(2026, 12, 1).date(), "VALOR": 10.0,
              "CLIENTE": "A"}] * 2
    ja = [LB.chave("0001", datetime(2026, 12, 1), datetime(2026, 12, 1), 10)]
    novas, existiam = LB.linhas_novas(banco, ja)
    assert len(novas) == 1 and existiam == 1


def test_ciclo_grava_move_e_nao_repete(pasta, conn, tmp_path, ligado):
    (pasta / "TitulosBaixadosLiquidados DEZEMBRO.xls").write_bytes(html_banco(LINHAS))
    res = LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)
    assert [r["situacao"] for r in res] == ["gravado"]
    ws = load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0]
    assert ws.max_row == 1 + 2 + 3                          # 2 que já estavam + 3 novas (1 parcela repetida + B + LC)
    assert [ws.cell(r, 5).value for r in (4, 5, 6)] == [2900020, 290003, 290004]
    assert ws.cell(5, 8).value is None and ws.cell(6, 8).value == "PAGO"
    assert not (pasta / "TitulosBaixadosLiquidados DEZEMBRO.xls").exists()
    processados = list((pasta / LB.PASTA_ENTRADA / LB.PASTA_PROCESSADOS).iterdir())
    assert len(processados) == 1                             # movido, não apagado
    assert len(list((tmp_path / "bkp").iterdir())) == 1     # backup antes de gravar
    # o financeiro baixa de novo o mesmo arquivo: só é movido
    (pasta / "outro nome.xls").write_bytes(html_banco(LINHAS))
    res = LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)
    assert [r["situacao"] for r in res] == ["repetido"]
    assert load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0].max_row == 6


def test_arquivo_acumulado_do_dia_seguinte_so_acrescenta_o_novo(pasta, conn, tmp_path, ligado):
    (pasta / "a.xls").write_bytes(html_banco(LINHAS))
    LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)
    novo = ["NOVO CLIENTE", "04/12/2026", "04/12/2026", "50,00", "109", "9", "0002900050", "Liquidado",
            "Cobrança Simples"]
    (pasta / "a.xls").write_bytes(html_banco(LINHAS + [novo]))
    res = LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)
    assert res[0]["situacao"] == "gravado" and res[0]["linhas_novas"] == 1
    assert load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0].max_row == 7


def test_planilha_aberta_espera_e_deixa_o_arquivo(pasta, conn, tmp_path, ligado):
    (pasta / "a.xls").write_bytes(html_banco(LINHAS))
    (pasta / "~$TÍTULOS LIQUIDADOS 2026.xlsx").write_bytes(b"x")
    res = LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)
    assert res[0]["situacao"] == "pendente"
    assert (pasta / "a.xls").exists()
    assert load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0].max_row == 3
    LB.processar(pasta, conn, tmp_path / "bkp", esperar=False)     # 2º ciclo igual: não repete o registro
    assert len(FDB.leituras_liquidados(conn)) == 1


def test_simulacao_nao_grava_nem_move(pasta, conn, tmp_path):
    (pasta / "a.xls").write_bytes(html_banco(LINHAS))
    res = LB.processar(pasta, conn, tmp_path / "bkp", simular=True, esperar=False)
    assert res[0]["situacao"] == "simulacao" and res[0]["linhas_novas"] == 3
    assert (pasta / "a.xls").exists()
    assert load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0].max_row == 3
    assert len(FDB.leituras_liquidados(conn)) == 0


def test_desligada_nao_grava_nem_move(pasta, conn, tmp_path):
    assert LB.AUTOMATICO_LIGADO is False                      # usuário, 07/12: "deixa essa automação inativa"
    (pasta / "a.xls").write_bytes(html_banco(LINHAS))
    assert LB.processar(pasta, conn, tmp_path / "bkp", esperar=False) == []
    assert (pasta / "a.xls").exists()
    assert load_workbook(pasta / "TÍTULOS LIQUIDADOS 2026.xlsx").worksheets[0].max_row == 3
    assert len(FDB.leituras_liquidados(conn)) == 0


def test_quem_pagou_marca_quem_tinha_promessa():
    import pandas as pd
    from datetime import date
    from dashboard.utils import financeiro as F

    liq = pd.DataFrame([
        {"cliente": "FULANO FICTICIO", "vencimento": date(2026, 11, 20), "baixa": date(2026, 12, 3), "valor": 100.0,
         "documento": "290001", "nfs": [290001], "situacao": "Liquidado", "tipo_cobranca": "", "status": "PAGO",
         "conta": "072"},
        {"cliente": "LOJA EXEMPLO", "vencimento": date(2026, 12, 5), "baixa": date(2026, 12, 4), "valor": 50.0,
         "documento": "290002", "nfs": [290002], "situacao": "Liquidado", "tipo_cobranca": "", "status": "PAGO",
         "conta": "072"}], columns=F.COLS_LIQUIDADOS)
    prom = pd.DataFrame([{"origem": "Lista de cobrança", "cliente": "FULANO FICTICIO", "nf": 290001,
                          "vencimento": date(2026, 11, 20), "valor": 100.0, "status": "PAGARA DIA 02/12",
                          "data_promessa": date(2026, 12, 2), "dias_uteis": 1, "situacao_promessa": "",
                          "vendedor": ""}], columns=F.COLS_PROMESSAS)
    qp = F.quem_pagou(liq, prom)
    assert qp["cliente"].tolist() == ["LOJA EXEMPLO", "FULANO FICTICIO"]          # mais recente primeiro
    assert qp.set_index("nf").loc["290001", "promessa"] == date(2026, 12, 2)
    assert pd.isna(qp.set_index("nf").loc["290002", "promessa"])
    assert qp.set_index("nf").loc["290001", "dias_atraso"] == 13 and qp.set_index("nf").loc["290002", "dias_atraso"] == 0
