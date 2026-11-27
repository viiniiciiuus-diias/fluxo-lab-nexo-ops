"""Pedido provável quando o valor da NF não bate com o pedido (13/11).

Casos reais que inspiraram (dados sintéticos aqui): NF que junta itens de pedidos
diferentes, faturamento parcial (item cortado), descrição cortada em pontos
diferentes no PDF do pedido e no XML.
"""
import sqlite3
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import atualizador as at  # noqa: E402

CH = "35261111444777000161550010002812871000000000"   # chave sintética da matriz
ISO_COOKIES = "ISO PROTEIN 2 KG COOKIES - LINHA AMARELA"
ISO_BAUNILHA = "ISO PROTEIN 2 KG BAUNILHA - LINHA AMARELA"
CREME = "CREME DE AMENDOIM CHOCOTINE 600G"
CREATINA = "CREATINA 100% PURE 300G"


def _banco(caminho, pedidos, itens):
    c = sqlite3.connect(caminho)
    c.executescript("""
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, data TEXT, cnpj_cliente TEXT, valor_total REAL,
            erro TEXT);
        CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT, chave_nfe TEXT);
        CREATE TABLE itens (nota_id INTEGER, produto TEXT, qtd REAL, tipo_operacao TEXT);
    """)
    c.executemany("INSERT INTO pedidos_pdf VALUES (?, 1, ?, ?, ?, NULL)", pedidos)
    for i, (nf, lista) in enumerate(itens.items(), start=1):
        c.execute("INSERT INTO notas VALUES (?, ?, ?)", (i, f"{nf:09d}", CH))
        c.executemany("INSERT INTO itens VALUES (?, ?, ?, 'VENDA')", [(i, d, q) for d, q in lista])
    c.commit()
    return c


def _nfs(linhas):
    return pd.DataFrame(linhas, columns=["numero", "data", "documento_destinatario", "valor_total"])


def test_nf_que_junta_pedidos_e_faturamento_parcial(tmp_path):
    cnpj = "11222333000144"
    pedidos = [(900, "2026-11-06", cnpj, 999999.0),   # pedido grande da semana
               (901, "2026-11-09", cnpj, 2200.0),     # pedido do dia
               (902, "2026-11-09", cnpj, 1200.0)]
    itens_ped = {900: {ISO_COOKIES: 347, ISO_BAUNILHA: 347, CREME: 250, CREATINA: 81},
                 901: {ISO_COOKIES: 347, CREME: 250, CREATINA: 81},
                 902: {ISO_COOKIES: 347}}
    fat = _banco(tmp_path / "f.db", pedidos, {
        1: [(ISO_COOKIES, 347), (CREME, 250)],        # 901 sem a creatina (cortada): sobra menos que no 900
        2: [(ISO_BAUNILHA, 347), (CREATINA, 81)],     # só o 900 tem o baunilha
        3: [("PRODUTO QUE NENHUM PEDIDO TEM", 1)],
    })
    nfs = _nfs([(1, "2026-11-13", cnpj, 1700.0), (2, "2026-11-13", cnpj, 900.0), (3, "2026-11-13", cnpj, 5.0)])
    r = at.vincular_pedidos_provaveis(fat, nfs, {}, ler_itens=itens_ped.get)
    assert r == {1: (901, at.PROVAVEL_ITENS), 2: (900, at.PROVAVEL_ITENS)}
    assert "confira" in at.aviso_provavel(901, at.PROVAVEL_ITENS)


def test_descricao_cortada_em_pontos_diferentes(tmp_path):
    cnpj = "11222333000144"
    fat = _banco(tmp_path / "f.db", [(910, "2026-11-06", cnpj, 100.0)], {
        5: [("WHEY EXEMPLO DUPLO CHOCOLATE 900 G ORLAV", 12),
            ("ISO X PROTEIN BLEND COMPLEX 900G COOKIES AND CREAM - LINHA A", 60)]})
    no_pdf = {910: {"WHEY EXEMPLO DUPLO CHOCOLATE 900 G ORLAVUN": 12,     # unidade colada
                    "ISO X PROTEIN BLEND COMPLEX 900G COOKIES AND CREAM -": 60,  # cortado antes
                    "TERMO 6 ULTRA 30 CAPSULAS": 20}}                            # item cortado na NF
    r = at.vincular_pedidos_provaveis(fat, _nfs([(5, "2026-11-11", cnpj, 90.0)]), {}, ler_itens=no_pdf.get)
    assert r == {5: (910, at.PROVAVEL_ITENS)}


def test_quantidade_maior_que_o_pedido_nao_liga(tmp_path):
    cnpj = "11222333000144"
    fat = _banco(tmp_path / "f.db", [(920, "2026-11-06", cnpj, 100.0)], {6: [(CREME, 300)]})
    r = at.vincular_pedidos_provaveis(fat, _nfs([(6, "2026-11-11", cnpj, 90.0)]), {}, ler_itens={920: {CREME: 250}}.get)
    assert r == {}


def test_regras_de_data_filial_e_pedido_sem_itens(tmp_path):
    cnpj, filial = "11222333000144", "11222333000225"
    fat = _banco(tmp_path / "f.db", [
        (930, "2026-11-12", cnpj, 50.0),      # depois da NF 7: não serve
        (931, "2026-08-01", cnpj, 50.0),      # mais de 45 dias antes: não serve
        (940, "2026-11-05", filial, 80.0),    # outra filial do mesmo cliente, PDF sem itens lidos
        (950, "2026-11-05", "99888777000166", 70.0),   # único do cliente, mas já usado por outra NF
    ], {7: [(CREME, 1)], 8: [(CREME, 1)], 9: [(CREME, 1)]})
    nfs = _nfs([(7, "2026-11-10", cnpj, 10.0), (8, "2026-11-10", cnpj, 10.0), (9, "2026-11-10", "99888777000166", 1.0)])
    # 18/11: 7 e 8 (CNPJ 0001) não ficam mais com o 940, que é de OUTRA filial (antes valia a raiz e
    # errava na Bazar Estrela); 9 tem o 950 já usado pela NF 77 (exato)
    r = at.vincular_pedidos_provaveis(fat, nfs, {77: 950}, ler_itens=lambda p: None)
    assert r == {}
    assert at.vincular_pedidos_provaveis(fat, nfs, {7: 1, 8: 1, 9: 1}, ler_itens=lambda p: None) == {}


def test_lojas_diferentes_pedido_da_exata_e_pedido_repetido(tmp_path):
    """Caso real de 18/11 (Bazar Estrela, dados sintéticos): cada loja tem o próprio pedido com os
    mesmos itens. O provável não pode pegar o pedido de outra loja, nem o pedido que já é de
    outra NF pela regra exata, nem dar o mesmo pedido a duas NFs."""
    loja_a, loja_b = "48000000000191", "48000000002992"
    fat = _banco(tmp_path / "f.db", [
        (317770, "2026-10-13", loja_b, 3600.0),   # da loja B, já é da NF 49 pela regra exata
        (317665, "2026-10-13", loja_b, 4680.0),   # da loja B, livre
        (299337, "2026-09-28", loja_a, 1080.0),   # da loja A
    ], {65: [(CREME, 2)], 66: [(CREME, 2)], 67: [(CREME, 2)], 68: [(CREME, 2)]})
    itens = {317770: {CREME: 10}, 317665: {CREME: 10}, 299337: {CREME: 10}}
    nfs = _nfs([(65, "2026-10-16", loja_a, 10.0), (66, "2026-10-16", loja_a, 20.0),
                (67, "2026-10-16", loja_b, 30.0), (68, "2026-10-20", "11111111000111", 1.0)])
    r = at.vincular_pedidos_provaveis(fat, nfs, {49: 317770}, ler_itens=itens.get)
    # 65 e 66 (loja A) apontariam as duas para o 299337: nenhuma fica com ele.
    # 67 (loja B): o 317770 é da NF exata; sobra o 317665, da mesma loja.
    assert r == {67: (317665, at.PROVAVEL_ITENS)}
