"""Página Produtos (09/12): código do produto no XML (banco v18), marca e tipo pelo código, nomes corrigidos."""
import pandas as pd

from dashboard.utils import produtos as P
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from scripts.processar_xml import completar_campos, parse_xml_bytes
from tests.conftest import gravar, nfe_xml


def _com_codigo(numero, codigo="PA29PROT.0004", ean="7898771677070"):
    return nfe_xml(numero).replace(b"<prod><xProd>", f"<prod><cProd>{codigo}</cProd><cEAN>{ean}</cEAN><xProd>".encode())


def test_codigo_do_xml_gravado_e_completado_em_nota_antiga(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "1.xml", _com_codigo(1001))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        assert conn.execute("SELECT codigo, ean FROM itens").fetchone()[:] == ("PA29PROT.0004", "7898771677070")
        conn.execute("UPDATE itens SET codigo = NULL, ean = NULL")          # nota gravada antes da v18
        assert completar_campos(conn, parse_xml_bytes(_com_codigo(1001))) == 1
        assert conn.execute("SELECT codigo FROM itens").fetchone()[0] == "PA29PROT.0004"
        # já preenchido: não mexe
        assert completar_campos(conn, parse_xml_bytes(_com_codigo(1001, codigo="PA17UNIS.0006"))) == 0
        assert conn.execute("SELECT codigo FROM itens").fetchone()[0] == "PA29PROT.0004"


def test_marca_tipo_tamanho_e_embalagem():
    assert P.separar_codigo("PA29PROT.0004") == ("29", "PROT")
    assert P.separar_codigo("MPAROM.0001") == (None, None)
    assert P.tamanho("PROTEON 907G NATURAL") == "907 G"
    assert P.tamanho("XTREME GAINER 3KG BIOFIT") == "3 KG"
    assert P.tamanho("ISO PROTEIN BLEND COMPLEX 1.8 KG") == "1,8 KG"
    assert P.tamanho("LIPO 6 HARDCORE 60 CAPSULAS NUTRION") == "60 CAPS"
    assert P.tamanho("STRAP XMAX") == ""
    assert P.embalagem("MUSCLE PROTEIN 900G REFIL BAUNILHA") == "Refil"
    assert P.embalagem("DISPLAY PROTEON BAR 12 UN") == "Display"
    assert P.embalagem("CREATINE 300G") == "Pote/unidade"


def test_classificar_usa_o_codigo_pela_descricao_e_os_nomes_corrigidos(banco):
    with get_connection(banco) as conn:
        conn.execute("INSERT INTO notas (arquivo, numero, chave_nfe, data, valor_total, imported_at) "
                     "VALUES ('a', '1', 'k', '2026-12-01', 1, '2026-12-01')")
        conn.execute("INSERT INTO itens (nota_id, numero, produto, codigo) VALUES (1, '1', 'PROTEON 907G', 'PA29PROT.0004')")
        conn.commit()
        notas = pd.DataFrame({"numero": ["1", "2"], "data": pd.to_datetime(["2026-12-01", "2026-12-02"]),
                              "destinatario": ["A", "B"], "documento_destinatario": ["1", "2"],
                              "uf_dest": ["SP", "RJ"], "cidade_dest": ["X", "Y"]})
        # o item da nota 2 não tem código gravado (XML antigo): ganha pela descrição
        itens = pd.DataFrame({"numero": ["1", "2", "2"], "produto": ["PROTEON 907G", "PROTEON 907G", "SEM CADASTRO"],
                              "qtd": [2, 3, 1], "valor_bruto": [200, 300, 10], "desconto_item": [0, 30, 0],
                              "valor_liquido": [200, 270, 10], "tipo_operacao": ["VENDA"] * 3})
        df = P.classificar(itens, notas, conn, {"1": "ANA"})
        assert list(df["marca"]) == ["Proteon", "Proteon", P.SEM_CODIGO]
        assert list(df["tipo"]) == ["Whey", "Whey", P.SEM_CODIGO]
        assert list(df["vendedor"]) == ["ANA", "(sem vendedor)", "(sem vendedor)"]

        assert P.salvar_nomes(conn, "grupo", {"29": "Whey concentrado", "17": "Creatina"}) == 1   # 17 não mudou
        assert P.salvar_nomes(conn, "grupo", {"29": "Whey concentrado"}) == 0
        df = P.classificar(itens, notas, conn)
        assert df["tipo"].iloc[0] == "Whey concentrado"

    r = P.ranking_produtos(df)
    assert r.iloc[0]["produto"] == "PROTEON 907G" and r.iloc[0]["valor"] == 470 and r.iloc[0]["unidades"] == 5
    assert round(r.iloc[0]["desconto_pct"], 1) == 6.0 and r.iloc[0]["clientes"] == 2
    m = P.resumo_por(df, "marca")
    assert m.iloc[0]["marca"] == "Proteon" and round(m.iloc[0]["pct"], 1) == 97.9
    par = P.parados(df, pd.Timestamp("2026-12-31"), dias=20)
    assert set(par["produto"]) == {"PROTEON 907G", "SEM CADASTRO"}


def test_relatorio_de_produtos_e_tabelas_no_de_vendas(banco, pasta_xml, tmp_path):
    """09/12: relatório próprio de Produtos (Excel e PDF) e Por marca / Por tipo no relatório de Vendas."""
    from datetime import date

    from dashboard.utils import relatorio_produtos as RP
    from dashboard.utils import relatorios as rel
    from dashboard.utils.db import carregar_dataframes

    gravar(pasta_xml, "1.xml", _com_codigo(1001))
    gravar(pasta_xml, "2.xml", _com_codigo(1002, codigo="PA17UNIS.0006").replace(b"PRODUTO A", b"CREATINE 300G"))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    notas, itens, _, _ = carregar_dataframes()
    datas = pd.to_datetime(notas["data"], errors="coerce").dropna()
    ini, fim = datas.min().date(), max(datas.max().date(), date.today())
    with get_connection(banco) as conn:
        r = RP.montar(conn, notas, itens, ini, fim)
        v = rel.montar_vendas(notas, itens, ini, fim)
        RP.acrescentar_ao_de_vendas(v, conn, notas, itens, ini, fim)
    assert not r.vazio
    tabs = {t.nome: t.df for t in r.tabelas}
    assert set(RP.TABELAS) == set(tabs)
    assert set(tabs["Por marca"]["Marca"]) == {"Proteon", "Universo (Fera)"}
    assert set(tabs["Por tipo"]["Tipo"]) == {"Whey", "Creatina"}
    nomes_v = [t.nome for t in v.tabelas]
    assert nomes_v.index("Por marca") == nomes_v.index("Top produtos") + 1
    assert {"Marca", "Tipo"} <= set(next(t.df for t in v.tabelas if t.nome == "Top produtos").columns)
    assert "Por marca" in rel.selecao_completa("Vendas") and "Ranking de produtos" in rel.selecao_completa("Produtos")
    sel = rel.filtrar_relatorio(r, rel.selecao_completa("Produtos"))
    assert rel.gerar_excel([sel], "Relatório de Produtos", "x")[:2] == b"PK"
    assert rel.gerar_pdf([sel], "Relatório de Produtos", "x")[:4] == b"%PDF"
