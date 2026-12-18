"""Rastreabilidade da recusa (14/12): procurar por qualquer documento, cadeia, boletos e alertas. Dados fictícios."""
import pandas as pd
import pytest

from dashboard.utils import consulta, recusas as R, recusas_cadeia as RC
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import gravar, nfe_xml

CLI = "11222333000144"


@pytest.fixture
def cadeia_pronta(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", nfe_xml(4001, valor=3.0, parcelas=3, tpag="15", cnpj_dest=CLI,
                                       data="2026-11-10T10:00:00-03:00"))
    gravar(pasta_xml, "b.xml", nfe_xml(4003, valor=3.0, parcelas=3, tpag="15", cnpj_dest=CLI,
                                       data="2026-12-14T10:00:00-03:00"))
    gravar(pasta_xml, "c.xml", nfe_xml(4004, valor=3.0, cnpj_dest="99888777000100",
                                       data="2026-12-14T10:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        R.migrar(conn, por="teste")
    return banco


def test_sugestao_de_substituta_nunca_pela_sequencia(cadeia_pronta):
    with get_connection(cadeia_pronta) as conn:
        sug = RC.sugestoes_substituta(conn, 4001)
    assert list(sug["NF"]) == [4003]        # 4004 tem o mesmo valor, mas é de outro cliente


def test_procurar_e_cadeia_com_alerta_de_cobranca_em_dobro(cadeia_pronta):
    with get_connection(cadeia_pronta) as conn:
        rid = R.salvar(conn, 4001, 4003, 4002, motivo="cliente recusou", por="ana")
        mapa, origem = consulta.vinculos(conn)
        mapa.update({4001: 7001, 4003: 7002})              # pedidos (no real vêm do PDF/Protheus)
        assert RC.procurar(conn, 4002, mapa) == [rid] == RC.procurar(conn, 7002, mapa) == RC.procurar(conn, 4003, mapa)
        assert RC.procurar(conn, 4004, mapa) == []
        cnab_tit = pd.DataFrame([
            {"nf": 4001, "nosso_numero": "00000001", "vencimento": "2026-12-01", "valor": 1.0, "situacao": "", "motivo": "",
             "arquivo": "000162.txt", "gerado_em": "2026-11-11", "conta": "07255-1"},
            {"nf": 4001, "nosso_numero": "00000002", "vencimento": "2026-12-02", "valor": 1.0, "situacao": "", "motivo": "",
             "arquivo": "000162.txt", "gerado_em": "2026-11-11", "conta": "07255-1"}])
        liq = pd.DataFrame([{"cliente": "X", "vencimento": pd.Timestamp("2026-12-02").date(),
                             "baixa": pd.Timestamp("2026-12-03").date(), "valor": 1.0, "documento": "0000040010",
                             "nfs": [4001], "situacao": "Liquidado", "tipo_cobranca": "", "status": "", "conta": "072"}])
        r = RC.cadeia(conn, rid, mapa, origem, cnab_tit, liq, None, None, {}, hoje=pd.Timestamp("2026-12-14").date())
    docs = r["documentos"].set_index("Papel")
    assert docs.loc["Pedido original", "Número"] == 7001 and docs.loc["Pedido novo", "Número"] == 7002
    assert "sem XML" in docs.loc["NF de entrada", "Situação"]
    b = r["boletos"]
    orig = b[b["NF"] == 4001].set_index("Vencimento")
    assert orig.loc["2026-12-01", "Situação"].startswith("🔴")              # vencido, registrado, sem baixa
    assert orig.loc["2026-12-02", "Situação"].startswith("🟢")              # pago
    assert "não está em nenhum arquivo CNAB" in orig.loc["2026-12-03", "Situação"]
    niveis = [n for n, _ in r["alertas"]]
    textos = " ".join(t for _, t in r["alertas"])
    assert "risco" in niveis and "cobrança em dobro" in textos and "PAGO" in textos
    assert not r["linha_do_tempo"].empty


def test_aguardando_substituta_avisa(cadeia_pronta):
    with get_connection(cadeia_pronta) as conn:
        rid = R.salvar(conn, 4001, por="ana")
        mapa, origem = consulta.vinculos(conn)
        r = RC.cadeia(conn, rid, mapa, origem)
    assert r["situacao"] == R.AGUARDANDO
    assert any("Substituta ainda não informada" in t for _, t in r["alertas"])
    assert r["documentos"].set_index("Papel").loc["NF substituta", "Situação"].startswith("PENDENTE")
