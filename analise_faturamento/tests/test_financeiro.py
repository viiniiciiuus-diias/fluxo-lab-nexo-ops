"""Painel financeiro, fase 1 (02/12): leitura das planilhas do financeiro, atrasos, à vista/link e parcelas do XML.
Tudo com planilhas e XMLs sintéticos (nenhum dado real; nomes fictícios)."""

import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from tests.conftest import gravar, nfe_xml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from utils import financeiro as F  # noqa: E402

CAB_COBRANCA = ["\xa0Pagador\xa0", "Vencimento\xa0", "Valor(R$)", "Seu\xa0Número", "Observação", "Representante",
                "Retorno / Status", "Conta"]


def _xlsx(caminho, abas):
    """abas: {nome: [linhas]} (a 1ª linha é o cabeçalho; None = linha vazia)."""
    wb = Workbook()
    wb.remove(wb.active)
    for nome, linhas in abas.items():
        ws = wb.create_sheet(nome)
        for linha in linhas:
            ws.append(list(linha) if linha else [])
    wb.save(caminho)
    return caminho


def test_numero_da_nf_nos_documentos_das_planilhas():
    assert F.nfs_do_documento("0002815230") == [281523]       # CNAB: 9 dígitos + 1
    assert F.nfs_do_documento("2786361") == [278636]          # NF + parcela
    assert F.nfs_do_documento(281523) == [281523]
    assert F.nfs_do_documento("271910911E") == [271910, 271911]
    assert F.nfs_do_documento("000280101E") == [280101]
    assert F.nfs_do_documento("207713 714") == [207713, 207714]
    assert F.nfs_do_documento("270450/452") == [270450, 270452]
    assert F.nfs_do_documento("248513-E") == [248513]
    assert F.nfs_do_documento("PEDIDOCX") == []
    assert F.nfs_do_documento("10123") == []                  # numeração da filial
    assert F.nfs_do_documento(None) == []


def test_encargos_faixas_contas_e_textos(tmp_path, monkeypatch):
    assert F.encargos(1000, 30) == (20.0, 10.0, 1030.0)      # multa 2% + 1% ao mês pro rata
    assert F.encargos(1000, 0) == (0.0, 0.0, 1000.0)
    assert [F.faixa_atraso(d) for d in (0, 1, 15, 16, 45, 90, 91)] == [
        "a vencer", "1 a 15 dias", "1 a 15 dias", "16 a 30 dias", "31 a 60 dias", "61 a 90 dias", "mais de 90 dias"]
    assert [F.conta_normalizada(c) for c in (72, "62", "CONTA 072", "NEXO OPS FILIAL - CENTRO", "NEXO OPS SUPLEMENTOS",
                                              None)] == ["72", "62", "72", "998", "NX", ""]
    assert F.nome_conta("998") == "FILIAL - CENTRO" and F.nome_conta("62") == "NEXO OPS"
    # nomes de pessoas do financeiro viram a função (lista local, nomes fictícios aqui); erro de digitação corrigido
    arq = tmp_path / "nomes.txt"
    arq.write_text("# nome = função\nFULANO = advogado\nBELTRANA=ANALISTA\nlinha sem igual\n", encoding="utf-8")
    monkeypatch.setattr(F, "_FUNCOES", F.ler_funcoes(arq))
    assert F.status_sem_nomes("aguardando protestar para enviar ao Fulano") == "AGUARDANDO PROTESTAR PARA ENVIAR AO ADVOGADO"
    assert F.status_sem_nomes("BELTRANA ENVIOU BOLETO") == "ANALISTA ENVIOU BOLETO"
    assert F.ler_funcoes(tmp_path / "nao_existe.txt") == []
    assert F.status_sem_nomes("AGURDANDO RETORNO") == "AGUARDANDO RETORNO"
    assert F.tipo_condicao("035 - LINK PGTO 3X") == F.LINK
    assert F.tipo_condicao("001 - À VISTA") == F.AVISTA
    assert F.tipo_condicao("020 - 30/60/90 DDL") is None


def test_cobranca_diaria_ignora_aba_copiada_de_outro_mes(tmp_path):
    """Caso real de 02/12: as abas 19 a 30 de novembro eram cópias das de outubro."""
    novembro = [CAB_COBRANCA,
                ["CLIENTE A LTDA", datetime(2026, 11, 10), 1000.0, "0002815230", "\xa0VENCIDO", "VENDEDOR X",
                 "AGURDANDO RETORNO", 72],
                ["CLIENTE B LTDA", datetime(2026, 10, 1), "2.500,50", "279102E", "TIT CARTORIO", "", "EXEMPLAR", 62],
                ["TOTAL", None, 3500.5, None, None, None, None, None]]
    copia_outubro = [CAB_COBRANCA, ["CLIENTE C LTDA", datetime(2026, 10, 30), 50.0, "0002800000", "VENCIDO", "", "", 72]]
    arq = _xlsx(tmp_path / "COBRANÇA DIÁRIA NOVEMBRO 2026.xlsx",
                {"16": novembro, "17": novembro, "30": copia_outubro, "CALCULO ENCARGOS": [["Valor do Titulo"]]})
    data_aba, df = F.ler_cobranca(arq)
    assert data_aba == date(2026, 11, 17)
    assert df["nf"].tolist() == [281523, 279102]
    assert df["valor"].tolist() == [1000.0, 2500.5]
    assert df["situacao"].tolist() == ["AGUARDANDO RETORNO", "EXEMPLAR"]
    assert [F.documento_exemplar(x) for x in ("279102E", "000280101E", "248513-E", "0002815230", "PEDIDOCX")] == [
        True, True, True, False, False]
    assert F.eh_exemplar("CLIENTE X", "AGUARDANDO RETORNO", "280459E")      # só pelo "E" (usuário, 02/12)
    assert df["observacao"].tolist() == ["VENCIDO", "TIT CARTORIO"]
    assert df["conta"].tolist() == ["72", "62"]

    a = F.atrasos(df, hoje=date(2026, 12, 2))
    assert a["dias"].tolist() == [22, 62]
    assert a["exemplar"].tolist() == [False, True]
    assert a["em_cartorio"].tolist() == [False, True]
    r = F.resumo_atrasos(a[~a["exemplar"]])
    assert (r["valor"], r["titulos"], r["clientes"]) == (1000.0, 1, 1)


def test_vale_a_lista_mais_atualizada(tmp_path):
    arq = _xlsx(tmp_path / "TÍTULOS VENCIDOS E PROTESTADOS 2025 Á 2026.xlsx", {
        "PROTESTADO": [["Pagador", "Vencimento", "Valor(R$)"], ["X", datetime(2026, 1, 1), 1.0]],
        "COBRANCA DIARIA BANCO ATIVO": [CAB_COBRANCA, ["CLIENTE D", datetime(2026, 12, 1), 300.0, "0002815400", "VENCIDO",
                                                         "", "", 72]]})
    ativo = F.ler_banco_ativo(arq)
    assert ativo["nf"].tolist() == [281540]
    assert F.ler_protestados(arq)["valor"].tolist() == [1.0]
    antiga = pd.DataFrame({"vencimento": [date(2026, 11, 17)], "valor": [1.0]})
    rot, ref, df = F.escolher_lista([("dia 17/11", date(2026, 11, 17), antiga), ("banco ativo", date(2026, 12, 2), ativo)])
    assert rot == "banco ativo" and len(df) == 1
    assert F.escolher_lista([("vazia", None, pd.DataFrame(columns=F.COLS_COBRANCA))])[0] is None


def test_liquidados_e_pagamentos(tmp_path):
    liq = _xlsx(tmp_path / "TÍTULOS LIQUIDADOS 2026.xlsx", {"LIQUIDADOS ": [
        ["CLIENTE", "VENC", "BAIXA", "VALOR", "NFE", "SITUAÇÃO", "TIPO DE COBRANÇA", "STATUS", "CONTA"],
        ["CLIENTE A", datetime(2026, 11, 3), datetime(2026, 11, 4), 100.0, 2815231, "L", "Cobrança Simples", "PAGO",
         "CONTA 072"],
        ["CLIENTE B", datetime(2026, 11, 3), datetime(2026, 11, 5), 50.0, "281524", "LC", "PROTESTO", "PAGO",
         "NEXO OPS FILIAL - CENTRO"],
        None, None,
        ["CLIENTE C", datetime(2026, 11, 3), None, 10.0, "281525", "B", "", "", "CONTA 062"]]})   # sem baixa: fora
    df = F.ler_liquidados(liq)
    assert df["nfs"].tolist() == [[281523], [281524]]
    assert df["situacao"].tolist() == ["Liquidado", "Liquidado em cartório"]
    assert df["conta"].tolist() == ["72", "998"]
    rec = F.recebido_por_mes(df, 2026)
    assert rec.set_index("Conta")["Valor"].to_dict() == {"NEXO OPS": 100.0, "FILIAL - CENTRO": 50.0}

    av = _xlsx(tmp_path / "Entradas a vista BANCO 2026.xlsx", {"NOVEMBRO": [
        ["ENTRADAS"], ["Data ", "Cliente  ", "Pedido ", "Valor", "NFE", "VENDEDOR"],
        [datetime(2026, 11, 3), "CLIENTE A", 400001, 1000.0, 281523, "V"],
        [datetime(2026, 11, 4), "CLIENTE B", "PEDIDO 400002", "1.234,50", None, "V"]]})
    cartao = _xlsx(tmp_path / "Pagamentos Via Link Cartão.xlsx", {"NOVEMBRO": [
        ["LINK"], ["PAGO DATA", "1º VENCIMENTO", "PEDIDO", "NF", "CLIENTE", "VALOR", "REDE/CIELO"],
        ["05/11/2026", datetime(2026, 12, 5), 400003, 281530, "CLIENTE C", 300.0, "REDE"],
        [None, None, None, None, None, None, None]]})
    cielo = _xlsx(tmp_path / "Pagamentos Via Link Cielo.xlsx", {"Link Cartão Cielo": [
        ["Cliente", "Data de pag", "Pedido", "Valor", "Parcelas"],
        ["CLIENTE D", datetime(2026, 11, 6), "400004", 99.9, "3x"]]})
    pg = F.juntar_pagamentos(F.ler_entradas_a_vista(av), F.ler_link_cartao(cartao), F.ler_link_cielo(cielo))
    assert pg["pedido"].tolist() == [400001, 400002, 400003, 400004]    # "PEDIDO 400002": o único número
    assert pg["nf"].tolist()[:1] == [281523] and pd.isna(pg.loc[1, "nf"])
    assert pg.loc[1, "valor"] == 1234.5 and pg.loc[2, "data"] == date(2026, 11, 5)
    assert pg.loc[2, "meio"] == "Rede" and pg.loc[3, "parcelas"] == 3


def test_avista_e_link_situacoes():
    pedidos = pd.DataFrame([
        {"numero": 1, "data": date(2026, 11, 25), "cliente": "A", "cnpj": "", "valor": 100.0, "condicao": "A VISTA",
         "tipo": F.AVISTA},
        {"numero": 2, "data": date(2026, 11, 25), "cliente": "B", "cnpj": "", "valor": 200.0, "condicao": "LINK PGTO",
         "tipo": F.LINK},
        {"numero": 3, "data": date(2026, 11, 25), "cliente": "C", "cnpj": "", "valor": 300.0, "condicao": "A VISTA",
         "tipo": F.AVISTA},
        {"numero": 4, "data": date(2026, 11, 25), "cliente": "D", "cnpj": "", "valor": 400.0, "condicao": "A VISTA",
         "tipo": F.AVISTA},
        {"numero": 5, "data": date(2026, 11, 25), "cliente": "E", "cnpj": "", "valor": 500.0, "condicao": "A VISTA",
         "tipo": F.AVISTA},
        {"numero": 6, "data": date(2026, 11, 25), "cliente": "F", "cnpj": "", "valor": 600.0, "condicao": "A VISTA",
         "tipo": F.AVISTA}])
    pagamentos = F.juntar_pagamentos(pd.DataFrame([
        {"origem": "Entradas à vista Banco", "data": date(2026, 11, 26), "pedido": 1, "nf": None, "valor": 100.0},
        {"origem": "Link (planilha Cartão)", "data": date(2026, 11, 26), "pedido": None, "nf": 902, "valor": 150.0},
        {"origem": "Entradas à vista Banco", "data": date(2026, 11, 26), "pedido": 6, "nf": None, "valor": 600.0}],
        columns=F.COLS_PAGAMENTOS))
    notas = pd.DataFrame({"numero": [901, 902, 903, 904, 905], "valor_total": [100, 200, 300, 400, 500],
                          "data": [date(2026, 11, 26), date(2026, 11, 26), date(2026, 11, 27), date(2026, 12, 2),
                                   date(2026, 11, 27)]})
    nfs = {1: [901], 2: [902], 3: [903], 4: [904], 5: [905]}
    av = F.avista_e_link(pedidos, pagamentos, nfs, notas, hoje=date(2026, 12, 2), conferidas={905: "pago por PIX"})
    sit = dict(zip(av["pedido"], av["situacao"]))
    assert sit == {1: F.SIT_PAGO,               # pelo número do pedido
                   2: F.SIT_PAGO,               # pela NF (link)
                   3: F.SIT_SEM_PAGAMENTO,      # NF de 27/11, 3 dias úteis sem pagamento
                   4: F.SIT_TOLERANCIA,         # NF de hoje: ainda no prazo
                   5: F.SIT_CONFERIDO,          # OK dado na tela
                   6: F.SIT_PAGO_SEM_NF}
    assert av.set_index("pedido").loc[2, "diferenca"] == -50.0
    soltos = F.pagamentos_sem_pedido_conhecido(
        F.juntar_pagamentos(pd.DataFrame([{"origem": "x", "data": date(2026, 11, 26), "pedido": 999, "nf": None,
                                           "valor": 1.0}], columns=F.COLS_PAGAMENTOS)),
        set(av["pedido"]), {901}, date(2026, 11, 1), date(2026, 11, 30))
    assert soltos["pedido"].tolist() == [999]


def test_parcelas_sem_baixa_para_conferir():
    dups = pd.DataFrame([
        {"numero": 100, "n_dup": "001", "vencimento": date(2026, 10, 3), "valor": 10.0},   # baixa 2 dias depois: ok
        {"numero": 100, "n_dup": "002", "vencimento": date(2026, 11, 3), "valor": 10.0},   # sem baixa: conferir
        {"numero": 200, "n_dup": "001", "vencimento": date(2026, 10, 3), "valor": 20.0},   # NF na cobrança: fora
        {"numero": 300, "n_dup": "001", "vencimento": date(2026, 10, 3), "valor": 30.0},   # Exemplar ("E"): fora
        {"numero": 400, "n_dup": "001", "vencimento": date(2026, 11, 30), "valor": 40.0}])  # venceu há pouco: fora
    liq = pd.DataFrame([
        {"documento": "1001", "nfs": [100], "vencimento": date(2026, 10, 5)},
        {"documento": "300E", "nfs": [300], "vencimento": date(2026, 12, 1)}], columns=F.COLS_LIQUIDADOS)
    sobra, reneg = F.parcelas_sem_baixa(dups, liq, [200], hoje=date(2026, 12, 2))
    assert sobra[["numero", "n_dup"]].values.tolist() == [[100, "002"]]
    assert reneg == {300}


def test_duplicatas_gravadas_pela_importacao(banco, pasta_xml, tmp_path):
    import scripts.importar_incremental as imp
    from dashboard.utils.db import get_connection

    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=3, tpag="15", parcelas=3))
    gravar(pasta_xml, "2.xml", nfe_xml(1002, valor=5, tpag="99"))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False, pasta_pedidos=tmp_path / "sem_pedidos")
    with get_connection(banco) as conn:
        linhas = conn.execute("SELECT n.numero, d.posicao, d.n_dup, d.vencimento, d.valor FROM duplicatas d "
                              "JOIN notas n ON n.id = d.nota_id ORDER BY 1, 2").fetchall()
        assert [tuple(l) for l in linhas] == [("1001", 1, "001", "2026-12-01", 1.0), ("1001", 2, "002", "2026-12-02", 1.0),
                                             ("1001", 3, "003", "2026-12-03", 1.0)]
        df = F.duplicatas_do_banco(conn, "11444777000161")
        assert df["vencimento"].tolist() == [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)]


def test_completar_grava_duplicatas_de_nota_antiga(banco, pasta_xml, tmp_path):
    """Nota importada antes da v17: o completar_pagamento relê o XML e grava as parcelas (uma vez)."""
    import scripts.completar_pagamento as cp
    import scripts.importar_incremental as imp
    from dashboard.utils.db import get_connection

    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=2, tpag="15", parcelas=2))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False, pasta_pedidos=tmp_path / "sem_pedidos")
    with get_connection(banco) as conn:
        conn.execute("DELETE FROM duplicatas")      # como uma nota de antes da v17
        conn.commit()
    r = cp.completar(banco, fontes=[("fonte", pasta_xml)])
    assert r["preenchidas"] == 1 and not r["erros"]
    assert cp.completar(banco, fontes=[("fonte", pasta_xml)])["pendentes"] == 0
    with get_connection(banco) as conn:
        assert conn.execute("SELECT COUNT(*) FROM duplicatas").fetchone()[0] == 2


def test_copia_local_usa_o_cache_se_a_rede_cair(tmp_path):
    rede = tmp_path / "rede" / "planilha.xlsx"
    rede.parent.mkdir()
    rede.write_bytes(b"v1")
    cache = tmp_path / "cache"
    caminho, origem, _ = F.copia_local(rede, cache)
    assert origem == "rede" and caminho.read_bytes() == b"v1"
    rede.unlink()
    caminho, origem, _ = F.copia_local(rede, cache)
    assert origem == "cópia local" and caminho.read_bytes() == b"v1"
    assert F.copia_local(tmp_path / "nada.xlsx", tmp_path / "vazio")[1] == "indisponível"


@pytest.mark.parametrize("nome,esperado", [("30", 30), ("04-05", 5), ("CALCULO ENCARGOS", None)])
def test_dia_da_aba(nome, esperado):
    assert F.dia_da_aba(nome) == esperado
