"""Devolução sem XML (recusa do cliente): a venda sai do faturamento e da aba Fretes."""

import pytest

from dashboard.utils import db as db_mod
from dashboard.utils import relatorios as rel
from dashboard.utils import saude
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import gravar, nfe_xml


def _importar(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", nfe_xml(2001, valor=500.0, cfop="6101"))
    gravar(pasta_xml, "b.xml", nfe_xml(2002, valor=300.0, cfop="6101"))
    gravar(pasta_xml, "c.xml", nfe_xml(2004, valor=50.0, cfop="5152"))   # transferência
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)


def test_venda_devolvida_sai_do_faturamento_e_da_aba_fretes(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path)
    notas, itens, _, _ = db_mod.carregar_dataframes()
    antes = rel.composicao_faturamento(rel.notas_de_venda(notas, itens), itens)["faturamento"]

    with get_connection(banco) as conn:
        saude.registrar_devolucao_sem_xml(conn, 2001, 2003, "cliente recusou")
        lista = saude.devolucoes_sem_xml(conn)
        desconsiderado = saude.numeros_desconsiderados(conn)
        v = {r["numero"]: dict(r) for r in conn.execute("SELECT numero, venda, devolvida FROM v_frete_nf")}
        with pytest.raises(ValueError):
            saude.registrar_devolucao_sem_xml(conn, 2001)            # já devolvida
        with pytest.raises(ValueError):
            saude.registrar_devolucao_sem_xml(conn, 2004)            # não é venda
        with pytest.raises(ValueError):
            saude.registrar_devolucao_sem_xml(conn, 9999)            # não existe

    notas, itens, _, _ = db_mod.carregar_dataframes()
    depois = rel.composicao_faturamento(rel.notas_de_venda(notas, itens), itens)["faturamento"]
    assert antes - depois == pytest.approx(500.0)
    assert set(itens.loc[itens["tipo_operacao"] == db_mod.VENDA_DEVOLVIDA, "numero"].astype(int)) == {2001}
    assert (v[2001]["venda"], v[2001]["devolvida"], v[2002]["venda"], v[2002]["devolvida"]) == (0, 1, 1, 0)
    assert list(lista["nf_venda"]) == [2001] and list(lista["nf_devolucao"]) == [2003]
    # o número da nota de devolução (sem XML) deixa de ser buraco, com o motivo explicado
    assert desconsiderado.set_index("numero").loc[2003, "motivo"] == "Nota própria de devolução da NF 2001"

    with get_connection(banco) as conn:
        saude.desfazer_devolucao_sem_xml(conn, 2001)
        guardado = conn.execute("SELECT COUNT(*) FROM devolucoes_sem_xml").fetchone()[0]
        saude.registrar_devolucao_sem_xml(conn, 2001)                # pode marcar de novo
    notas, itens, _, _ = db_mod.carregar_dataframes()
    assert guardado == 1                                             # desfazer não apaga
    assert rel.composicao_faturamento(rel.notas_de_venda(notas, itens), itens)["faturamento"] == pytest.approx(depois)


def test_nota_para_devolucao_mostra_os_dados_para_conferir(banco, pasta_xml, tmp_path):
    """25/11 (usuário): o quadro mostra cliente, data e valor da NF de venda antes de registrar."""
    _importar(banco, pasta_xml, tmp_path)
    with get_connection(banco) as conn:
        nf = conn.execute("SELECT CAST(numero AS INTEGER) FROM notas WHERE status = 'AUTORIZADA' LIMIT 1").fetchone()[0]
        info = saude.nota_para_devolucao(conn, nf)
        assert info["numero"] == nf and info["status"] == "AUTORIZADA" and info["venda"] and not info["ja_devolvida"]
        assert info["valor_total"] > 0 and len(info["data"]) == 10
        saude.registrar_devolucao_sem_xml(conn, nf, None, "teste")
        assert saude.nota_para_devolucao(conn, nf)["ja_devolvida"]
        assert saude.nota_para_devolucao(conn, 999999) is None
