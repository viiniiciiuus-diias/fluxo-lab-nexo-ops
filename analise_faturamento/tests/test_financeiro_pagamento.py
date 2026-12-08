"""Marcar como pago (02/12, pedido do usuário): registro em financeiro.db e UMA linha na planilha do financeiro.
Planilhas sintéticas (nenhum dado real)."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.table import Table

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from utils import financeiro as F, financeiro_db as FDB, planilha_financeiro as P  # noqa: E402


def _entradas(caminho, com_total_em_outubro=True):
    wb = Workbook()
    wb.remove(wb.active)
    for aba in ("OUTUBRO", "NOVEMBRO"):
        ws = wb.create_sheet(aba)
        ws.append(["ENTRADAS À VISTA"])
        ws.append(["Data ", "Cliente  ", "Pedido ", "Valor", "NFE", "VENDEDOR"])
        ws.append([datetime(2026, 10 if aba == "OUTUBRO" else 11, 3), "CLIENTE A", 400001, 100.0, 281001, "V1"])
        ws["A3"].number_format = "dd/mm/yyyy"
        ws.merge_cells("A1:F1")
    if com_total_em_outubro:
        wb["OUTUBRO"].append(["TOTAL", None, None, "=SUM(D3:D3)", None, None])
    wb.save(caminho)
    return caminho


def _link(caminho):
    wb = Workbook()
    ws = wb.active
    ws.title = "NOVEMBRO"
    ws.append(["LINK"])
    ws.append(["PAGO DATA", "1º VENCIMENTO", "PEDIDO", "NF", "CLIENTE", "VALOR", "REDE/CIELO", "OBS"])
    ws.append([datetime(2026, 11, 5), datetime(2026, 12, 5), 400003, 281003, "CLIENTE C", 300.0, "REDE", None])
    ws.append([None] * 8)                          # linha vazia dentro da tabela, como na planilha real
    ws.add_table(Table(displayName="Tabela1", ref="A2:H4"))
    wb.save(caminho)
    return caminho


DADOS = {"data": date(2026, 11, 28), "pedido": 400010, "nf": 281010, "valor": 1234.56, "cliente": "CLIENTE Z",
         "vendedor": "V2", "meio": "CIELO", "primeiro_vencimento": date(2026, 12, 28), "observacao": None}


def test_grava_avista_no_fim_da_aba_do_mes(tmp_path):
    arq = _entradas(tmp_path / "Entradas a vista BANCO 2026.xlsx")
    r = P.gravar_linha(arq, P.AVISTA, DADOS, tmp_path / "bkp")
    assert (r["aba"], r["linha"]) == ("NOVEMBRO", 4)
    assert Path(r["backup"]).exists()
    ws = load_workbook(arq)["NOVEMBRO"]
    assert [c.value for c in ws[4]] == [datetime(2026, 11, 28), "CLIENTE Z", 400010, 1234.56, 281010, "V2"]
    assert ws["A4"].number_format == "dd/mm/yyyy"            # formato da linha de cima
    assert "A1:F1" in [str(m) for m in ws.merged_cells.ranges]
    lidos = F.ler_entradas_a_vista(arq)
    assert 400010 in lidos["pedido"].tolist()
    # de novo: não duplica
    with pytest.raises(P.NaoGravou) as e:
        P.gravar_linha(arq, P.AVISTA, DADOS, tmp_path / "bkp")
    assert e.value.motivo == "ja_existe"


def test_nao_grava_sem_aba_aba_fechada_ou_planilha_aberta(tmp_path):
    arq = _entradas(tmp_path / "Entradas a vista BANCO 2026.xlsx")
    antes = arq.read_bytes()
    casos = [({**DADOS, "data": date(2026, 12, 2)}, "sem_aba"),       # usuário: avisa e espera
             ({**DADOS, "data": date(2026, 10, 20)}, "aba_fechada")]  # TOTAL no fim de outubro
    for dados, motivo in casos:
        with pytest.raises(P.NaoGravou) as e:
            P.gravar_linha(arq, P.AVISTA, dados, tmp_path / "bkp")
        assert e.value.motivo == motivo
    P.arquivo_trava(arq).write_text("x")
    with pytest.raises(P.NaoGravou) as e:
        P.gravar_linha(arq, P.AVISTA, DADOS, tmp_path / "bkp")
    assert e.value.motivo == "aberta"
    assert arq.read_bytes() == antes                                   # planilha intacta


def test_grava_link_dentro_da_tabela_do_excel(tmp_path):
    arq = _link(tmp_path / "Pagamentos Via Link Cartão.xlsx")
    r = P.gravar_linha(arq, P.LINK, DADOS, tmp_path / "bkp")
    assert r["linha"] == 4                                             # a linha vazia da tabela
    r2 = P.gravar_linha(arq, P.LINK, {**DADOS, "pedido": 400011}, tmp_path / "bkp")
    assert r2["linha"] == 5
    ws = load_workbook(arq)["NOVEMBRO"]
    assert ws.tables["Tabela1"].ref == "A2:H5"                       # tabela estendida
    assert [c.value for c in ws[4]] == [datetime(2026, 11, 28), datetime(2026, 12, 28), 400010, 281010, "CLIENTE Z",
                                        1234.56, "CIELO", None]
    lidos = F.ler_link_cartao(arq)
    assert sorted(lidos["pedido"].tolist()) == [400003, 400010, 400011]


def test_conferencia_acusa_mudanca_fora_da_linha(tmp_path):
    a = _entradas(tmp_path / "a.xlsx")
    b = tmp_path / "b.xlsx"
    wb = load_workbook(a)
    wb["NOVEMBRO"]["B3"] = "OUTRO NOME"
    wb["NOVEMBRO"]["A9"] = "linha nova"
    wb.save(b)
    problemas = P.conferir(a, b, "NOVEMBRO", 9)
    assert len(problemas) == 1 and "B" not in problemas[0][:3] and "(3, 2)" in problemas[0]


def test_previa_e_nome_da_aba():
    assert P.nome_aba(date(2026, 3, 1)) == "MARÇO"
    assert P.previa(P.AVISTA, DADOS) == [("DATA", date(2026, 11, 28)), ("CLIENTE", "CLIENTE Z"), ("PEDIDO", 400010),
                                         ("VALOR", 1234.56), ("NF", 281010), ("VENDEDOR", "V2")]
    assert dict(P.previa(P.LINK, DADOS))["REDE/CIELO"] == "CIELO"


def test_registro_no_banco_e_ida_para_a_planilha(tmp_path):
    conn = FDB.conectar(tmp_path / "financeiro.db")
    arq = _entradas(tmp_path / "Entradas a vista BANCO 2026.xlsx")
    id_ = FDB.registrar(conn, 400010, P.AVISTA, date(2026, 11, 28), 1234.56, "BANCO", "281010", "CLIENTE Z", "V2", por="t")
    with pytest.raises(ValueError):                                   # um pagamento ativo por pedido
        FDB.registrar(conn, 400010, P.AVISTA, date(2026, 11, 28), 1.0, "BANCO")
    with pytest.raises(ValueError):                                   # data futura
        FDB.registrar(conn, 400099, P.AVISTA, date(2099, 1, 1), 1.0, "BANCO")
    # ainda não está na planilha: conta como pago pelo portal
    pg = FDB.como_pagamentos(FDB.ativos(conn))
    assert pg["pedido"].tolist() == [400010] and pg["origem"].iloc[0].startswith("Portal")
    # planilha aberta: fica pendente com o motivo
    P.arquivo_trava(arq).write_text("x")
    ok, msg = P.gravar_registro(conn, id_, tmp_path / "bkp", caminho=arq)
    assert not ok and "aberta" in msg
    assert FDB.ativos(conn)["situacao"].tolist() == ["pendente"]
    P.arquivo_trava(arq).unlink()
    ok, msg = P.gravar_registro(conn, id_, tmp_path / "bkp", caminho=arq)
    assert ok and "linha 4" in msg
    reg = FDB.ativos(conn).iloc[0]
    assert (reg["situacao"], reg["aba"], reg["linha"]) == ("gravado", "NOVEMBRO", 4)
    assert FDB.como_pagamentos(FDB.ativos(conn)).empty               # agora vem da própria planilha (sem dobrar)
    with pytest.raises(ValueError):                                   # já na planilha: não desfaz
        FDB.desfazer(conn, id_)
    # outro pedido, pendente, pode ser desfeito
    id2 = FDB.registrar(conn, 400020, P.AVISTA, date(2026, 12, 1), 50.0, "BANCO")
    assert not P.gravar_registro(conn, id2, tmp_path / "bkp", caminho=arq)[0]   # sem aba de dezembro
    assert FDB.desfazer(conn, id2, "t")
    assert 400020 not in FDB.ativos(conn)["pedido"].tolist()
    conn.close()
