"""Boletos pendentes: pagamento no XML, cabeçalho do pedido e pasta de boletos."""

import os
from datetime import date

from dashboard.utils import saude
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from scripts.ler_pedidos import ler_cabecalho
from scripts.processar_xml import parse_xml_bytes
from tests.conftest import gravar, nfe_xml

CLIENTE_A = "11222333000144"
CLIENTE_B = "55666777000188"

TEXTO_PEDIDO = """NEXO OPS DISTRIBUIDORA LTDA
CNPJ: 11.444.777/0001-61 - IE: 433.138.014.119
Pedido N° {numero} Data: {data}
Cliente : 11222333 - CLIENTE TESTE LTDA
Cidade : CAMPINAS/SP CEP : 13000-000
CNPJ : {cnpj}
Valor Frete 0,00 Valor Produtos {valor}
Valor Total ICM 0,00 Valor Total + IPI {valor}
Forma de Pagamento : {condicao}
Transportadora : ( )
"""


def _pedido(numero, valor="1.500,00", condicao="020 - 30/60/90 DDL", data="03/11/2026",
            cnpj="11.222.333/0001-44"):
    return TEXTO_PEDIDO.format(numero=numero, valor=valor, condicao=condicao, data=data, cnpj=cnpj)


def test_parse_pagamento_e_cabecalho_do_pedido():
    nota = parse_xml_bytes(nfe_xml(1001, tpag="15", parcelas=3))["nota"]
    assert (nota["forma_pagamento"], nota["qtd_parcelas"], nota["primeiro_vencimento"]) == ("15", 3, "2026-12-01")
    sem = parse_xml_bytes(nfe_xml(1002))["nota"]
    assert (sem["forma_pagamento"], sem["qtd_parcelas"]) == ("99", 0)

    cab = ler_cabecalho(_pedido(356433, condicao="035 - LINK PGTO 3X"))
    assert cab["numero"] == 356433 and cab["data"] == "2026-11-03"
    assert cab["cnpj_cliente"] == CLIENTE_A  # o CNPJ da empresa (linha com IE) não é confundido
    assert (cab["valor_total"], cab["condicao_codigo"], cab["condicao_descricao"]) == (1500.0, "035", "LINK PGTO 3X")


def test_boletos_por_nf_entende_nomes_antigos():
    nomes = ["CLIENTE A LTDA NF 281234 3B.pdf", "GOLDEN NF 277872 873 5B.pdf",
             "E C PUPPIN NF 277827E 5B.pdf", "ACOSTA NF 277891.pdf", "Thumbs.db", "NF 1 2B.txt"]
    assert saude.boletos_por_nf(nomes) == {281234: 3, 277872: 5, 277873: 5, 277827: 5, 277891: 0}


def test_condicoes_sem_boleto(tmp_path):
    arq = tmp_path / "c.txt"
    arq.write_text("# comentário\n035\n37  # outro\n\n", encoding="utf-8")
    assert saude.ler_condicoes_sem_boleto(arq) == {"035", "037"}
    assert saude.ler_condicoes_sem_boleto(tmp_path / "nao_existe.txt") == set()


def test_boletos_pendentes_ponta_a_ponta(banco, pasta_xml, tmp_path):
    d = "2026-11-03T10:00:00-03:00"
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=1500, tpag="15", parcelas=3, data=d))  # boleto ok
    gravar(pasta_xml, "2.xml", nfe_xml(1002, valor=900, tpag="15", parcelas=2, data=d))   # sem boleto, sem pedido
    gravar(pasta_xml, "3.xml", nfe_xml(1003, valor=700, tpag="15", parcelas=3, data=d,
                                       cnpj_dest=CLIENTE_B))                               # LINK PGTO
    gravar(pasta_xml, "4.xml", nfe_xml(1004, valor=500, tpag="15", parcelas=4, data=d))   # 2 boletos de 4
    gravar(pasta_xml, "5.xml", nfe_xml(1005, valor=300, tpag="15", parcelas=0, data=d))   # sem parcelas: fora
    gravar(pasta_xml, "6.xml", nfe_xml(1006, valor=200, tpag="99", parcelas=1, data=d))   # não é boleto: fora
    gravar(pasta_xml, "7.xml", nfe_xml(1007, valor=100, tpag="15", parcelas=1,
                                       data="2026-11-05T09:00:00-03:00"))                  # emitida hoje: fora

    pasta_pedidos = tmp_path / "pedidos"
    pasta_pedidos.mkdir()
    textos = {
        "pedido_5001.pdf": _pedido(5001, valor="1.500,00"),
        "pedido_5003.pdf": _pedido(5003, valor="700,00", condicao="035 - LINK PGTO", cnpj="55.666.777/0001-88"),
        "pedido_5003_v2.pdf": _pedido(5003, valor="700,00", condicao="037 - LINK PGTO 2X", cnpj="55.666.777/0001-88"),
        "pedido_5009.pdf": "isto não é um pedido",
    }
    for nome in textos:
        (pasta_pedidos / nome).write_bytes(b"%PDF-falso")
    leitor = lambda caminho: textos[os.path.basename(caminho)]

    import scripts.ler_pedidos as lp
    original = lp._texto_pdf
    lp._texto_pdf = leitor
    try:
        r = imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                         excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock",
                         exportar=False, log=False, pasta_pedidos=pasta_pedidos)
        # segunda execução: nenhum pedido relido
        r2 = imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                          excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock",
                          exportar=False, log=False, pasta_pedidos=pasta_pedidos)
    finally:
        lp._texto_pdf = original
    assert (r["pedidos_novos"], r["erros"]) == (3, 1)  # pedido_5009 não é pedido
    assert (r2["pedidos_novos"], r2["erros"]) == (0, 0)

    boletos = ["CLIENTE TESTE NF 1001 3B.pdf", "CLIENTE TESTE NF 1004 2B.pdf"]
    with get_connection(banco) as conn:
        df = saude.boletos_pendentes(conn, boletos, {"035", "037"}, date(2026, 11, 1), date(2026, 11, 30),
                                     hoje=date(2026, 11, 5))
    por_nf = df.set_index("numero")
    assert set(por_nf.index) == {1001, 1002, 1003, 1004}
    assert por_nf.loc[1001, "situacao"] == "ok" and por_nf.loc[1001, "pedido"] == "5001"
    assert por_nf.loc[1002, "situacao"] == "sem boleto"
    assert por_nf.loc[1002, "condicao"] == "pedido não encontrado"
    assert por_nf.loc[1003, "situacao"] == "condição sem boleto"
    assert por_nf.loc[1003, "condicao"] == "037 - LINK PGTO 2X"  # vale a versão mais nova do PDF
    assert por_nf.loc[1004, "situacao"] == "quantidade diferente"
    assert por_nf.loc[1004, "boletos_na_pasta"] == 2


def test_texto_a_vista_dispensa_boleto_mesmo_sem_codigo(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=50, tpag="15", parcelas=1, data="2026-11-03T10:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                 excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        conn.execute(
            "INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, data, cnpj_cliente, valor_total, "
            "condicao_codigo, condicao_descricao, lido_em) VALUES ('pedido_1.pdf', 1, 1, 1, '2026-11-03', ?, 50, "
            "'001', 'À VISTA', 'x')", (CLIENTE_A,))
        conn.commit()
        df = saude.boletos_pendentes(conn, [], set(), date(2026, 11, 1), date(2026, 11, 30), hoje=date(2026, 11, 5))
    assert list(df["situacao"]) == ["condição sem boleto"]


def test_boletos_de_hoje_so_com_incluir_hoje(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=100, tpag="15", parcelas=2, data="2026-11-05T09:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                 excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock", exportar=False, log=False)
    hoje = date(2026, 11, 5)
    with get_connection(banco) as conn:
        padrao = saude.boletos_pendentes(conn, [], set(), hoje, hoje, hoje)
        do_dia = saude.boletos_pendentes(conn, [], set(), hoje, hoje, hoje, incluir_hoje=True)
        impresso = saude.boletos_pendentes(conn, ["CLIENTE NF 1001 2B.pdf"], set(), hoje, hoje, hoje, incluir_hoje=True)
    assert padrao.empty                                   # o card "até ontem" não acusa a nota de hoje
    assert list(do_dia["situacao"]) == ["sem boleto"]     # a conferência do dia mostra
    assert list(impresso["situacao"]) == ["ok"]


def test_condicao_com_ato_espera_um_boleto_a_menos(banco, pasta_xml, tmp_path):
    """"ATO + BOLETO" (12/11): a 1ª parcela é paga no ato; boleto só da 2ª em diante."""
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=1000, tpag="15", parcelas=10, data="2026-11-03T10:00:00-03:00"))
    gravar(pasta_xml, "2.xml", nfe_xml(1002, valor=200, tpag="15", parcelas=1, data="2026-11-03T11:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                 excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        for numero, valor in ((1, 1000), (2, 200)):
            conn.execute(
                "INSERT INTO pedidos_pdf (arquivo, tamanho, modificado_ns, numero, data, cnpj_cliente, valor_total, "
                "condicao_codigo, condicao_descricao, lido_em) VALUES (?, 1, 1, ?, '2026-11-03', ?, ?, "
                "'160', 'ATO + BOLETO ATE 10 PARCELAS', 'x')", (f"pedido_{numero}.pdf", numero, CLIENTE_A, valor))
        conn.commit()
        nove = saude.boletos_pendentes(conn, ["CLIENTE NF 1001 9B.pdf"], set(), date(2026, 11, 1),
                                       date(2026, 11, 30), hoje=date(2026, 11, 5)).set_index("numero")
        dez = saude.boletos_pendentes(conn, ["CLIENTE NF 1001 10B.pdf"], set(), date(2026, 11, 1),
                                      date(2026, 11, 30), hoje=date(2026, 11, 5)).set_index("numero")
    assert (nove.loc[1001, "boletos_esperados"], nove.loc[1001, "situacao"]) == (9, "ok")
    assert dez.loc[1001, "situacao"] == "quantidade diferente"      # 10 impressos = um a mais
    assert nove.loc[1002, "situacao"] == "condição sem boleto"      # 1 parcela, paga no ato


def test_ato_e_palavra_inteira():
    assert saude.RE_ATO.search(saude._sem_acento("160 - ATO + BOLETO ATE 10 PARCELAS"))
    assert not saude.RE_ATO.search(saude._sem_acento("CONTATO / 30 DDL"))


def test_conferido_a_mao_sai_das_pendencias(banco, pasta_xml, tmp_path):
    """13/11: boleto gerado direto no banco: o usuário marca OK e a NF sai das pendências."""
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=100, tpag="15", parcelas=1, data="2026-11-03T10:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco,
                 excel_path=tmp_path / "s.xlsx", lock_path=tmp_path / "x.lock", exportar=False, log=False)
    periodo = (date(2026, 11, 1), date(2026, 11, 30))
    with get_connection(banco) as conn:
        antes = saude.boletos_pendentes(conn, ["CLIENTE NF 1001 2B.pdf"], set(), *periodo, hoje=date(2026, 11, 5))
        assert list(antes["situacao"]) == ["quantidade diferente"]
        assert saude.marcar_conferido(conn, "boleto", [1001], "gerado no banco", "chefe") == 1
        assert saude.marcar_conferido(conn, "boleto", [1001]) == 0                # não marca duas vezes
        depois = saude.boletos_pendentes(conn, ["CLIENTE NF 1001 2B.pdf"], set(), *periodo, hoje=date(2026, 11, 5))
        assert list(depois["situacao"]) == ["conferido"]
        assert saude.conferidos(conn, "cnab") == {}                               # tipos separados
        saude.desfazer_conferido(conn, "boleto", 1001)
        assert saude.conferidos(conn, "boleto") == {}
        linhas = conn.execute("SELECT COUNT(*) FROM conferencias_manuais").fetchone()[0]
    assert linhas == 1                                                            # desfazer não apaga
