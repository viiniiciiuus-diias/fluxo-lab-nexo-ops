"""Devoluções, etapa 2 (11/12): nota de devolução emitida pelo cliente (XML/DANFE da pasta NOTAS DEVOLUÇÃO CLIENTE) ligada
à NF da Nexo Ops pela chave. Dados fictícios."""
import sqlite3

from dashboard.utils import devolucoes_cliente as D
from tests.conftest import chave
from tests.test_recusas import _importar

CLI = "11222333000144"
NOV = "2026-11-04T10:00:00-03:00"


def _chave_cli(numero):
    return f"352612{CLI}55001{numero:09d}1{numero:08d}"[:43] + "0"


def nfd_xml(numero, refs, qtd=2, valor=100.0):
    ref = "".join(f"<NFref><refNFe>{r}</refNFe></NFref>" for r in refs)
    return (
        '<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
        f'<NFe><infNFe Id="NFe{_chave_cli(numero)}" versao="4.00"><ide><natOp>DEVOLUCAO</natOp><serie>1</serie>'
        f"<nNF>{numero}</nNF><dhEmi>2026-12-03T16:30:10-03:00</dhEmi><tpNF>1</tpNF><finNFe>4</finNFe>{ref}</ide>"
        f"<emit><CNPJ>{CLI}</CNPJ><xNome>CLIENTE FICTICIO LTDA</xNome></emit><dest><CNPJ>11444777000161</CNPJ></dest>"
        f'<det nItem="1"><prod><cProd></cProd><xProd>PRODUTO A</xProd><CFOP>6202</CFOP><qCom>{qtd}</qCom>'
        f"<vProd>{valor:.2f}</vProd></prod></det><total><ICMSTot><vNF>{valor:.2f}</vNF></ICMSTot></total></infNFe></NFe>"
        "<protNFe><infProt><cStat>100</cStat></infProt></protNFe></nfeProc>")


def test_devolucao_total_parcial_e_troca(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path, (5001, 100.0, "6101", NOV, CLI), (5002, 100.0, "6101", NOV, CLI),
              (5003, 100.0, "6101", NOV, CLI))
    pasta = tmp_path / "NOTAS DEVOLUCAO CLIENTE"
    pasta.mkdir()
    (pasta / "NFD 701 - REF. NFE 5001.xml").write_text(nfd_xml(701, [chave(5001)]), encoding="utf-8")
    (pasta / "NFD 702 - REF. NFE 5002.xml").write_text(nfd_xml(702, [chave(5002)], qtd=1, valor=50.0), encoding="utf-8")
    (pasta / "NFD 703 - REF. NFE 5003.xml").write_text(nfd_xml(703, [chave(5003)]), encoding="utf-8")
    (pasta / "leia-me.txt").write_text("não é nota", encoding="utf-8")
    devs, erros = D.ler_pasta(pasta)
    assert erros == [] and sorted(d["numero"] for d in devs) == [701, 702, 703]
    with sqlite3.connect(banco) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS notas_troca (nf INTEGER, nf_original INTEGER, desfeito_em TEXT)")
        conn.execute("INSERT INTO notas_troca (nf, nf_original) VALUES (5999, 5003)")
        v = D.visao(conn, devs).set_index("NF do cliente")
    assert int(v.loc[701, "NF devolvida"]) == 5001 and v.loc[701, "Devolução"] == D.TOTAL
    assert v.loc[701, "Situação no sistema"] == D.SEM_TRATAMENTO and v.loc[701, "Soma no faturamento"] == "sim"
    assert v.loc[702, "Devolução"] == D.PARCIAL                       # metade da quantidade
    assert v.loc[703, "Situação no sistema"] == "troca registrada: NF nova 5999"


def test_danfe_em_pdf_e_xml_da_mesma_nota_contam_uma_vez(tmp_path):
    import fitz

    pasta = tmp_path / "devolucoes"
    pasta.mkdir()
    ch_cli, ch_cr = _chave_cli(801), chave(5010)
    espacado = lambda c: " ".join(c[i:i + 4] for i in range(0, 44, 4))  # noqa: E731
    doc = fitz.open()
    pag = doc.new_page()
    pag.insert_text((40, 60), f"CHAVE DE ACESSO {espacado(ch_cli)}", fontsize=8)
    pag.insert_text((40, 90), f"DATA DA EMISSAO 25/11/2026  VALOR TOTAL DA NOTA 1.234,50", fontsize=8)
    pag.insert_text((40, 120), f"CHAVE REFERENCIADA {espacado(ch_cr)}", fontsize=8)
    doc.save(pasta / "NFD 801 - REF. NFE 5010.pdf")
    doc.close()
    devs, _ = D.ler_pasta(pasta)
    assert len(devs) == 1 and devs[0]["fonte"] == "DANFE (PDF)" and devs[0]["numero"] == 801
    assert [D.nf_da_chave(c) for c in devs[0]["refs"]] == [5010] and devs[0]["valor"] == 1234.50
    (pasta / "NFD 801 - REF. NFE 5010.xml").write_text(nfd_xml(801, [ch_cr]), encoding="utf-8")
    devs, _ = D.ler_pasta(pasta)
    assert len(devs) == 1 and devs[0]["fonte"] == "XML"                 # o XML vale mais que o PDF
