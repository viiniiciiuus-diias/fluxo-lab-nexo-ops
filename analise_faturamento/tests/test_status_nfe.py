"""Status das notas: cStat, cancelamento e o bug da cancelada que 'volta'."""

from dashboard.utils.db import get_connection
from scripts.processar_xml import parse_xml_bytes, processar_arquivos, processar_documento
from tests.conftest import chave, evento_xml, gravar, inut_xml, nfe_xml


def _nota(banco, numero):
    with get_connection(banco) as conn:
        return conn.execute("SELECT * FROM notas WHERE chave_nfe = ?", (chave(numero),)).fetchone()


def _tipos_itens(banco, numero):
    with get_connection(banco) as conn:
        return {r[0] for r in conn.execute(
            "SELECT i.tipo_operacao FROM itens i JOIN notas n ON n.id = i.nota_id WHERE n.chave_nfe = ?",
            (chave(numero),))}


def test_reimportar_nota_cancelada_nao_volta_para_autorizada(banco, pasta_xml):
    # Lote 1: nota + cancelamento -> CANCELADA
    nf = gravar(pasta_xml, "nf.xml", nfe_xml(1001))
    canc = gravar(pasta_xml, "canc.xml", evento_xml(1001))
    processar_arquivos([nf, canc], exportar=False)
    assert _nota(banco, 1001)["status"] == "CANCELADA"

    # Lote 2: só o XML da nota (era aqui que o bug devolvia AUTORIZADA)
    processar_arquivos([nf], exportar=False)
    assert _nota(banco, 1001)["status"] == "CANCELADA"
    assert _tipos_itens(banco, 1001) == {"CANCELADA"}


def test_cancelamento_antes_da_nota_vale_quando_a_nota_chega(banco, pasta_xml):
    processar_arquivos([gravar(pasta_xml, "canc.xml", evento_xml(1002))], exportar=False)
    assert _nota(banco, 1002) is None
    processar_arquivos([gravar(pasta_xml, "nf.xml", nfe_xml(1002))], exportar=False)
    nota = _nota(banco, 1002)
    assert nota["status"] == "CANCELADA"
    assert nota["status_origem"] == "cancelamento já registrado"


def test_cstat_e_protocolo_sao_gravados(banco, pasta_xml):
    processar_arquivos([gravar(pasta_xml, "nf.xml", nfe_xml(1003))], exportar=False)
    nota = _nota(banco, 1003)
    assert nota["status"] == "AUTORIZADA"
    assert nota["cstat"] == "100"
    assert nota["protocolo"] == "13526000001003"
    assert nota["tp_amb"] == "1"
    assert _tipos_itens(banco, 1003) == {"VENDA"}


def test_nota_denegada(banco, pasta_xml):
    processar_arquivos([gravar(pasta_xml, "nf.xml", nfe_xml(1004, cstat="302"))], exportar=False)
    assert _nota(banco, 1004)["status"] == "DENEGADA"
    assert _tipos_itens(banco, 1004) == {"DENEGADA"}


def test_cancelamento_nao_homologado_nao_cancela(banco, pasta_xml):
    nf = gravar(pasta_xml, "nf.xml", nfe_xml(1005))
    canc = gravar(pasta_xml, "canc.xml", evento_xml(1005, cstat="573"))  # rejeição
    resultados, _ = processar_arquivos([nf, canc], exportar=False)
    assert _nota(banco, 1005)["status"] == "AUTORIZADA"
    assert any(r["status"] == "erro" for r in resultados)


def test_carta_de_correcao_nao_vira_nota(banco):
    # Antes, um XML de evento que não fosse cancelamento era lido como NF-e vazia.
    parsed = parse_xml_bytes(evento_xml(1006, tp_evento="110110", correcao="Transportadora: TEX"), "cce.xml")
    assert parsed["kind"] == "evento"
    with get_connection(banco) as conn:
        r = processar_documento(conn, parsed)
        assert r["resultado"] == "evento_novo"
        assert conn.execute("SELECT COUNT(*) FROM notas").fetchone()[0] == 0
        ev = conn.execute("SELECT * FROM eventos_nfe").fetchone()
        assert ev["tp_evento"] == "110110" and ev["correcao"] == "Transportadora: TEX"


def test_inutilizacao_registrada_e_pedido_ignorado(banco):
    with get_connection(banco) as conn:
        r1 = processar_documento(conn, parse_xml_bytes(inut_xml(2000, 2003), "inu.xml"))
        r2 = processar_documento(conn, parse_xml_bytes(inut_xml(2000, 2003), "inu_copia.xml"))
        r3 = processar_documento(conn, parse_xml_bytes(inut_xml(2000, 2003, tag="inutNFe"), "ped-inu.xml"))
        assert (r1["resultado"], r2["resultado"], r3["resultado"]) == (
            "inutilizacao_nova", "inutilizacao_existente", "ignorado")
        linha = conn.execute("SELECT n_ini, n_fin, cstat FROM inutilizacoes").fetchone()
        assert tuple(linha) == (2000, 2003, "102")


def test_upload_sobrescreve_dados_mas_nao_o_cancelamento(banco, pasta_xml):
    processar_arquivos([gravar(pasta_xml, "nf.xml", nfe_xml(1007, valor=100)),
                        gravar(pasta_xml, "canc.xml", evento_xml(1007))], exportar=False)
    processar_arquivos([gravar(pasta_xml, "nf2.xml", nfe_xml(1007, valor=150))], exportar=False)
    nota = _nota(banco, 1007)
    assert nota["valor_total"] == 150
    assert nota["status"] == "CANCELADA"


def test_xml_com_entidades_e_recusado():
    """Segurança: XML com DTD/entidade (ataque "billion laughs"/XXE) não é lido."""
    import pytest
    malicioso = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
                 b'<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><x>&b;</x></nfeProc>')
    with pytest.raises(Exception) as exc:
        parse_xml_bytes(malicioso)
    assert "Entities" in type(exc.value).__name__ or "DTD" in type(exc.value).__name__
