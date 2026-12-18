"""Análise por vendedor (27/11). Dados sintéticos."""
import sqlite3

import pandas as pd

from dashboard.utils import vendedores as V
from scripts import ler_pedidos as L


def test_vendedor_lido_do_pedido():
    texto = ("Pedido N° 400001   Data: 20/11/2026\nCliente : 000123 - CLIENTE TESTE\nCNPJ : 11.222.333/0001-44\n"
             "Vendedor : (000016) MARIA  TESTE\nForma de Pagamento : 035 - LINK PGTO\nValor Total + IPI 1.000,00")
    c = L.ler_cabecalho(texto)
    assert (c["vendedor_codigo"], c["vendedor"]) == ("000016", "MARIA TESTE")
    assert L.ler_cabecalho(texto.replace("Vendedor : (000016) MARIA  TESTE\n", ""))["vendedor"] == ""


def test_atribuir_pelo_pedido_e_pelo_historico():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, cnpj_cliente TEXT, erro TEXT, vendedor TEXT);
        INSERT INTO pedidos_pdf VALUES (1, 1, '11222333000144', NULL, 'maria teste');
        INSERT INTO pedidos_pdf VALUES (2, 1, '11222333000144', NULL, 'MARIA TESTE');
        INSERT INTO pedidos_pdf VALUES (3, 1, '55666777000188', NULL, 'JOAO TESTE');
    """)
    docs = pd.DataFrame({"numero": [9001, 9002, 9003, 9004],
                         "documento_destinatario": ["55666777000188", "11222333000144", "11222333000225", "99"]})
    r = V.atribuir(conn, docs, vinculos={9001: 3})
    assert list(r["vendedor"]) == ["JOAO TESTE", "MARIA TESTE", "MARIA TESTE", V.SEM_VENDEDOR]
    assert list(r["origem_vendedor"]) == [V.ORIGEM_PEDIDO, V.ORIGEM_CLIENTE, V.ORIGEM_CLIENTE, V.ORIGEM_SEM]  # 3ª: raiz
    r["valor"] = [300.0, 100.0, 100.0, 500.0]
    r["data"] = pd.to_datetime(["2026-11-01", "2026-11-02", "2026-10-03", "2026-11-04"])
    r["destinatario"] = ["B", "A", "A2", "C"]
    res = V.resumo(r)
    assert list(res["Vendedor"]) == [V.SEM_VENDEDOR, "JOAO TESTE", "MARIA TESTE"]
    assert res.set_index("Vendedor").loc["MARIA TESTE", "Clientes"] == 2
    ped, hist, sem = V.cobertura(r)
    assert round(ped) == 30 and round(hist) == 20 and round(sem) == 50
    assert list(V.por_mes(r).index) == ["2026-10", "2026-11"]
    assert V.comparar(r, r.iloc[0:0])["JOAO TESTE"] is None


def _notas_ficticias():
    return pd.DataFrame({
        "numero": [9101, 9102, 9103, 9104, 9105],
        "data": pd.to_datetime(["2026-11-03", "2026-11-20", "2026-11-05", "2026-11-25", "2025-12-30"]),
        "destinatario": ["CLIENTE A", "CLIENTE A", "CLIENTE B", "CLIENTE C", "CLIENTE D"],
        "documento_destinatario": ["11222333000144", "11222333000144", "55666777000188", "12345678901", "99888777000166"],
        "cidade_dest": ["CIDADE UM", "CIDADE UM", "CIDADE DOIS", "CIDADE TRES", "CIDADE UM"],
        "uf_dest": ["SP", "SP", "RJ", "SC", "SP"],
        "valor": [1000.0, 500.0, 300.0, 200.0, 50.0],
        "pedido": [1, 2, None, 4, 5],
        "vendedor": ["MARIA TESTE"] * 4 + ["JOAO TESTE"],
        "origem_vendedor": [V.ORIGEM_PEDIDO, V.ORIGEM_PEDIDO, V.ORIGEM_CLIENTE, V.ORIGEM_PEDIDO, V.ORIGEM_PEDIDO],
    })


def test_analise_de_um_vendedor_excel_e_pdf():
    """01/12 (usuário): análise por cliente de um vendedor, exportada para Excel e PDF."""
    from dashboard.utils import relatorios as rel
    df = _notas_ficticias()
    cli = V.analise_clientes(df, "MARIA TESTE")
    assert list(cli["Cliente"]) == ["CLIENTE A", "CLIENTE B", "CLIENTE C"]
    a = cli.iloc[0]
    assert (a["Notas"], a["Faturamento"], a["Ticket médio"], a["CNPJ"]) == (2, 1500.0, 750.0, "11.222.333/0001-44")
    assert round(cli["% do vendedor"].sum()) == 100 and cli.iloc[2]["CNPJ"] == "123.456.789-01"
    r = V.relatorio_do_vendedor(df, "MARIA TESTE", pd.Timestamp("2026-11-01"), pd.Timestamp("2026-12-10"))
    assert not r.vazio and [t.nome for t in r.tabelas] == ["Clientes", "Curva ABC da carteira", "Por estado", "Notas"]
    assert list(cli["ABC"]) == ["A", "A", "B"]       # 10/12: 1500+300+200: A começa em 0, B em 75%, C em 90% da carteira
    assert any("histórico do cliente" in x for x in r.analises)           # a 9103 veio pelo histórico
    assert any("sem comprar" in x and "CLIENTE B" in x and "CLIENTE C" not in x for x in r.analises)  # última compra 05/11, fim 10/12 (35 dias)
    assert rel.gerar_excel([r], "teste", "nov/26")[:2] == b"PK"
    assert rel.gerar_pdf([r], "teste", "nov/26")[:4] == b"%PDF"
    assert V.relatorio_do_vendedor(df, "NINGUEM", None, None).vazio


def test_danfes_das_notas_e_zip(tmp_path):
    import zipfile
    import io
    p26, p25 = tmp_path / "2026", tmp_path / "2025"
    p26.mkdir()
    p25.mkdir()
    (p26 / "NF 000009101.pdf").write_bytes(b"%PDF a")
    (p26 / "XML 000009102.xml").write_bytes(b"<x/>")          # XML não é DANFE
    (p25 / "NF 000009105.pdf").write_bytes(b"%PDF d")
    df = _notas_ficticias()
    achadas = V.danfes_das_notas(df, lambda ano: tmp_path / str(ano))
    assert sorted(achadas) == [9101, 9105]                     # a 9105 é de 2025: pasta do ano da nota
    z = zipfile.ZipFile(io.BytesIO(V.zip_das_danfes(achadas.values())))
    assert sorted(z.namelist()) == ["NF 000009101.pdf", "NF 000009105.pdf"]
    assert (p26 / "NF 000009101.pdf").exists()                 # original fica
    assert V.danfes_das_notas(df, lambda ano: tmp_path / "nao_existe") == {}


def test_zip_com_danfes_e_xmls_de_todas_as_notas(tmp_path):
    """01/12 (usuário): um ZIP com todas as DANFEs e XMLs do vendedor, nas pastas DANFE/ e XML/."""
    import io
    import zipfile
    pasta = tmp_path / "2026"
    pasta.mkdir()
    (pasta / "NF 000009101.pdf").write_bytes(b"%PDF a")
    (pasta / "XML 000009101.xml").write_bytes(b"<a/>")
    (pasta / "XML 000009102.xml").write_bytes(b"<b/>")
    df = _notas_ficticias()
    notas = V.notas_do_vendedor(df, "MARIA TESTE")
    danfes = V.danfes_das_notas(notas, lambda ano: tmp_path / str(ano))
    xmls = V.xmls_das_notas(notas, lambda ano: tmp_path / str(ano))
    assert sorted(danfes) == [9101] and sorted(xmls) == [9101, 9102]
    dados, faltando = V.zip_danfes_e_xmls(sorted(notas["numero"]), danfes, xmls)
    z = zipfile.ZipFile(io.BytesIO(dados))
    assert sorted(z.namelist()) == ["DANFE/NF 000009101.pdf", "XML/XML 000009101.xml", "XML/XML 000009102.xml"]
    assert faltando == {"DANFE": [9102, 9103, 9104], "XML": [9103, 9104]}


def test_desempenho_sem_vendas_e_em_queda():
    """04/12 (usuário): vendedores com performance ruim ou sem vendas no período."""
    from dashboard.utils import vendedores as Vd
    ts = pd.Timestamp

    def linhas(regs):
        return pd.DataFrame(regs, columns=["vendedor", "data", "valor", "numero", "documento_destinatario"])

    historico = linhas([("ANA", ts("2026-10-05"), 1000.0, 1, "c1"), ("BIA", ts("2026-10-20"), 500.0, 2, "c2"),
                        ("CAIO", ts("2026-11-10"), 800.0, 3, "c3"), ("ANA", ts("2026-11-12"), 900.0, 4, "c1"),
                        (Vd.SEM_VENDEDOR, ts("2026-11-12"), 50.0, 5, "c9")])
    anterior = linhas([("ANA", ts("2026-10-05"), 1000.0, 1, "c1"), ("BIA", ts("2026-10-20"), 500.0, 2, "c2")])
    atual = linhas([("CAIO", ts("2026-11-10"), 800.0, 3, "c3"), ("ANA", ts("2026-11-12"), 900.0, 4, "c1")])
    sem, queda = Vd.desempenho(historico, atual, anterior, ts("2026-11-30"), queda_min=5)
    assert list(sem["Vendedor"]) == ["BIA"] and int(sem["Dias sem vender"].iloc[0]) == 41
    assert float(sem["Período anterior"].iloc[0]) == 500.0
    assert list(queda["Vendedor"]) == ["ANA"] and round(float(queda["Variação"].iloc[0]), 1) == -10.0
    assert Vd.desempenho(historico, atual, anterior, ts("2026-11-30"), queda_min=30)[1].empty


def test_condicao_com_letra_no_codigo():
    """16/12 (pedido real com "N08 - 45+60+..."): código com letra também é lido."""
    texto = ("Pedido N° 400001   Data: 20/11/2026\nCliente : 000123 - CLIENTE TESTE\nCNPJ : 11.222.333/0001-44\n"
             "Forma de Pagamento : N08 - 45+60+75+90\nValor Total + IPI 1.000,00")
    c = L.ler_cabecalho(texto)
    assert (c["condicao_codigo"], c["condicao_descricao"]) == ("N08", "45+60+75+90")
