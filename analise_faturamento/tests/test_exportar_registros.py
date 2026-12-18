"""Cópia diária em Excel dos pedidos e das notas fiscais + limpeza das cópias antigas (14/12). Dados fictícios."""
import io
from datetime import date, datetime

import pandas as pd
from openpyxl import load_workbook

from dashboard.utils import consulta
from dashboard.utils import exportar_logistica as exl
from dashboard.utils import exportar_registros as er
from dashboard.utils import liberacoes as lib
from dashboard.utils.db import get_connection

A = "11222333000144"


def _ch(n):
    return f"352611{consulta.CNPJ_MATRIZ}55001{n:09d}1{n:08d}0"[:44]


def _dados(conn):
    conn.execute("INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, versao, data, nome_cliente, "
                 "cnpj_cliente, valor_total, condicao_codigo, condicao_descricao, lido_em, vendedor) "
                 "VALUES ('pedido_400001.pdf', 1, 1, 400001, 1, '2026-11-18', 'CLIENTE A', ?, 100.0, '001', "
                 "'30 DIAS', 'x', 'VENDEDOR TESTE')", (A,))
    cur = conn.execute("INSERT INTO notas (numero, chave_nfe, data, destinatario, documento_destinatario, valor_total, "
                       "status, imported_at, forma_pagamento, qtd_parcelas, primeiro_vencimento) VALUES "
                       "('281001', ?, '2026-11-19T10:00:00-03:00', 'CLIENTE A', ?, 100.0, 'AUTORIZADA', 'x', '15', 1, "
                       "'2026-12-19')", (_ch(281001), A))
    nid = cur.lastrowid
    conn.execute("INSERT INTO itens (nota_id, numero, produto, qtd, valor_liquido, cfop, tipo_operacao) "
                 "VALUES (?, '281001', 'PRODUTO TESTE', 2, 90.0, '5101', 'VENDA')", (nid,))
    conn.execute("INSERT INTO itens (nota_id, numero, produto, qtd, valor_liquido, cfop, tipo_operacao) "
                 "VALUES (?, '281001', 'BRINDE TESTE', 1, 10.0, '5910', 'BONIFICACAO')", (nid,))
    conn.execute("INSERT INTO duplicatas (nota_id, posicao, n_dup, vencimento, valor) VALUES (?, 1, '001', "
                 "'2026-12-19', 90.0)", (nid,))
    conn.commit()
    lib.liberar(conn, [400001], "B2B", "observação teste", urgente=True, por="ana",
                agora=datetime(2026, 11, 18, 9, 0))
    lib.liberar(conn, [400002], "INFLUENCER", por="bia", agora=datetime(2026, 11, 18, 10, 0))


def test_tabela_de_pedidos_e_de_notas(banco):
    with get_connection(banco) as conn:
        _dados(conn)
        ped = er.tabela_pedidos(conn).set_index("Pedido")
        notas = er.tabela_notas(conn).set_index("NF")
        b_ped, b_not = er.planilha_pedidos(conn), er.planilha_notas(conn)
    p = ped.loc[400001]
    assert p["Situação"] == "Faturado" and p["NF"] == "281001" and p["Urgente"] == "SIM"
    assert p["Cliente"] == "CLIENTE A" and p["Vendedor"] == "VENDEDOR TESTE" and p["Valor do pedido"] == 100.0
    assert p["Liberado por"] == "ana" and p["Origem da liberação"] == "portal"
    assert ped.loc[400002, "Situação"] == "Liberado, aguardando separação" and pd.isna(ped.loc[400002, "Cliente"])
    n = notas.loc[281001]
    assert n["Operação"] == "BONIFICACAO, VENDA" and n["Valor bonificado"] == 10.0 and n["Valor cobrado"] == 90.0
    assert n["Forma de pagamento"] == "Boleto" and n["Pedido"] == 400001 and n["Vendedor (pedido)"] == "VENDEDOR TESTE"
    assert load_workbook(io.BytesIO(b_ped)).sheetnames == ["Sobre", "Pedidos", "Liberações (histórico)"]
    assert load_workbook(io.BytesIO(b_not)).sheetnames == ["Sobre", "Notas", "Itens", "Parcelas"]


def test_copia_diaria_uma_por_dia_e_nunca_sobrescreve(banco, tmp_path):
    pasta = tmp_path / "SISTEMA (EXCEL)"
    with get_connection(banco) as conn:
        _dados(conn)
        assert er.copia_diaria(conn, datetime(2026, 11, 20, 15, 0), pasta) == []          # antes das 16h
        feitos = er.copia_diaria(conn, datetime(2026, 11, 20, 16, 5), pasta)
        assert sorted(f.name for f in feitos) == ["NOTAS FISCAIS 2026-11-20.xlsx", "PEDIDOS 2026-11-20.xlsx"]
        antes = (pasta / "PEDIDOS 2026-11-20.xlsx").read_bytes()
        assert er.copia_diaria(conn, datetime(2026, 11, 20, 17, 0), pasta) == []          # já tem: não refaz
    assert (pasta / "PEDIDOS 2026-11-20.xlsx").read_bytes() == antes


def _xlsx(caminho, pedidos):
    caminho.write_bytes(exl.planilha({"Pedidos": pd.DataFrame({"Pedido": pedidos})}, "teste"))


def test_manter_ultimos_dias_e_ultimo_de_cada_mes():
    dias = [date(2026, 10, d) for d in (1, 15, 31)] + [date(2026, 11, d) for d in (2, 20, 30)] \
        + [date(2026, 12, d) for d in (1, 5, 8, 13)]
    fica = er.manter(dias, date(2026, 12, 14))
    assert fica == {date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 8), date(2026, 12, 13)}


def test_limpeza_so_apaga_o_que_o_arquivo_que_fica_tem(tmp_path):
    pasta = tmp_path / "SISTEMA (EXCEL)"
    pasta.mkdir()
    log = tmp_path / "limpeza.log"
    _xlsx(pasta / "PEDIDOS 2026-11-02.xlsx", [1, 2])
    _xlsx(pasta / "PEDIDOS 2026-11-10.xlsx", [1, 2, 3, 99])          # o 99 não está no último de novembro
    _xlsx(pasta / "PEDIDOS 2026-11-30.xlsx", [1, 2, 3, 4])
    _xlsx(pasta / "PEDIDOS 2026-12-13.xlsx", [1, 2, 3, 4, 5])
    (pasta / "PEDIDOS 2026-11-03 copia.xlsx").write_bytes(b"x")        # nome que não é da cópia: não mexe
    (pasta / "outra planilha.xlsx").write_bytes(b"x")
    r = er.limpar_copias(pasta, date(2026, 12, 14), simular=True, log=log)
    assert [a.name for a in r["apagados"]] == ["PEDIDOS 2026-11-02.xlsx"] and (pasta / "PEDIDOS 2026-11-02.xlsx").exists()
    r = er.limpar_copias(pasta, date(2026, 12, 14), log=log)
    assert [a.name for a in r["apagados"]] == ["PEDIDOS 2026-11-02.xlsx"]
    assert [a.name for a, _ in r["mantidos"]] == ["PEDIDOS 2026-11-10.xlsx"] and "99" in r["mantidos"][0][1]
    assert sorted(a.name for a in pasta.iterdir()) == [
        "PEDIDOS 2026-11-03 copia.xlsx", "PEDIDOS 2026-11-10.xlsx", "PEDIDOS 2026-11-30.xlsx",
        "PEDIDOS 2026-12-13.xlsx", "outra planilha.xlsx"]
    texto = log.read_text(encoding="utf-8")
    assert "APAGADO PEDIDOS 2026-11-02.xlsx" in texto and "MANTIDO PEDIDOS 2026-11-10.xlsx" in texto


def test_limpeza_nao_apaga_se_nao_consegue_conferir(tmp_path):
    pasta = tmp_path / "x"
    pasta.mkdir()
    _xlsx(pasta / "NOTAS FISCAIS 2026-11-02.xlsx", [1])
    (pasta / "NOTAS FISCAIS 2026-11-30.xlsx").write_bytes(b"isto nao e um xlsx")
    r = er.limpar_copias(pasta, date(2026, 12, 14), log=tmp_path / "l.log")
    assert r["apagados"] == [] and (pasta / "NOTAS FISCAIS 2026-11-02.xlsx").exists()
