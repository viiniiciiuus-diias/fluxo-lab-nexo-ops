"""Curva ABC (10/12): classes pelo % acumulado, resumo por classe e as tabelas nos relatórios."""
import pandas as pd

from dashboard.utils import curva_abc as ABC


def test_classes_pelo_acumulado_e_item_que_atravessa_o_limite():
    d = pd.DataFrame({"nome": list("FEDCBA"), "valor": [1, 2, 7, 10, 30, 50]})   # total 100, fora de ordem
    c = ABC.classificar(d, "valor")
    assert list(c["nome"]) == list("ABCDEF")                       # do maior para o menor
    assert list(c["pct_acum"].round(1)) == [50.0, 80.0, 90.0, 97.0, 99.0, 100.0]
    # A até 80%: A (0 -> 50) e B (50 -> 80); C começa em 80 -> classe B; E começa em 97 -> C
    assert list(c["classe"]) == ["A", "A", "B", "B", "C", "C"]
    um_so = ABC.classificar(pd.DataFrame({"nome": ["X", "Y"], "valor": [95, 5]}), "valor")
    assert list(um_so["classe"]) == ["A", "C"]                     # o 1º é sempre A, mesmo passando de 80%


def test_valor_zero_ou_negativo_fica_em_c_e_resumo_sempre_tem_abc():
    d = pd.DataFrame({"nome": ["X", "Y", "Z"], "valor": [100.0, 0.0, -20.0]})
    c = ABC.classificar(d, "valor")
    assert list(c["classe"]) == ["A", "C", "C"]
    r = ABC.resumo(c, "valor")
    assert list(r["classe"]) == ["A", "B", "C"] and list(r["itens"]) == [1, 0, 2]
    assert round(r["pct_valor"].sum()) == 100
    vazio = ABC.classificar(pd.DataFrame(columns=["nome", "valor"]), "valor")
    assert vazio.empty and list(ABC.resumo(vazio, "valor")["itens"]) == [0, 0, 0]
    assert "classe A" in ABC.destaque(r, "clientes")


def test_limites_trocados():
    d = pd.DataFrame({"nome": list("ABCD"), "valor": [40, 30, 20, 10]})
    assert list(ABC.classificar(d, "valor", 50, 80)["classe"]) == ["A", "A", "B", "C"]
    assert list(ABC.classificar(d, "valor")["classe"]) == ["A", "A", "A", "B"]


def test_curva_abc_nos_relatorios(banco, pasta_xml, tmp_path):
    """Relatório de Vendas: coluna ABC no Top clientes e a tabela "Curva ABC de clientes"; Produtos: "Curva ABC de
    produtos" e ABC no ranking."""
    from datetime import date

    from dashboard.utils import relatorio_produtos as RP
    from dashboard.utils import relatorios as rel
    from dashboard.utils.db import carregar_dataframes, get_connection
    from scripts import importar_incremental as imp
    from tests.conftest import gravar, nfe_xml

    gravar(pasta_xml, "1.xml", nfe_xml(1001))
    gravar(pasta_xml, "2.xml", nfe_xml(1002))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    notas, itens, _, _ = carregar_dataframes()
    datas = pd.to_datetime(notas["data"], errors="coerce").dropna()
    ini, fim = datas.min().date(), max(datas.max().date(), date.today())
    v = rel.montar_vendas(notas, itens, ini, fim)
    tabs = {t.nome: t.df for t in v.tabelas}
    assert "ABC" in tabs["Top clientes"].columns and tabs["Top clientes"].iloc[0]["ABC"] == "A"
    assert list(tabs["Curva ABC de clientes"]["Classe"]) == ["A", "B", "C"]
    assert "Curva ABC de clientes" in rel.selecao_completa("Vendas")
    with get_connection(banco) as conn:
        r = RP.montar(conn, notas, itens, ini, fim)
    tp = {t.nome: t.df for t in r.tabelas}
    assert "ABC" in tp["Ranking de produtos"].columns and "% acumulado" in tp["Ranking de produtos"].columns
    assert int(tp["Curva ABC de produtos"]["Produtos"].sum()) == len(tp["Ranking de produtos"])
    sel = rel.filtrar_relatorio(v, rel.selecao_completa("Vendas"))
    assert rel.gerar_pdf([sel], "Vendas", "x")[:4] == b"%PDF"
    assert rel.gerar_excel([rel.filtrar_relatorio(r, rel.selecao_completa("Produtos"))], "Produtos", "x")[:2] == b"PK"


def test_resumido_corta_o_ranking_so_no_pdf():
    """14/12 (usuário): no Resumido o Excel saía só com os 5 maiores (todos A). O corte vale só para o PDF."""
    import io

    import openpyxl

    from dashboard.utils import relatorios as rel

    d = pd.DataFrame({"Produto": [f"P{i}" for i in range(12)], "Valor": [50, 30, 5, 4, 3, 2, 2, 1, 1, 1, 0.5, 0.5]})
    d.insert(0, "ABC", ABC.classificar(d, "Valor")["classe"].values)
    r = rel.Relatorio(prefixo="Produtos", titulo="Produtos",
                      tabelas=[rel.Tabela("Ranking de produtos", d, {"Valor": "moeda"}, pdf_linhas=20)])
    res = rel.filtrar_relatorio(r, ["Ranking de produtos"], top_n=5)
    t = res.tabelas[0]
    assert len(t.df) == 12 and t.pdf_linhas == 5                  # Excel inteiro, PDF com 5
    wb = openpyxl.load_workbook(io.BytesIO(rel.gerar_excel([res], "Produtos", "x")))
    valores = {c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row}
    assert {"A", "B", "C"} <= valores and "P11" in valores
    assert rel.gerar_pdf([res], "Produtos", "x")[:4] == b"%PDF"
