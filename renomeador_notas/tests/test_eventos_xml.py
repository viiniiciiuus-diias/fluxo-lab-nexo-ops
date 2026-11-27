"""XML de cancelamento, CC-e e inutilização (Etapa 3). Dados sintéticos.

Rodar com:  venv\\Scripts\\python -m pytest tests
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import renomear_notas as rn  # noqa: E402

MATRIZ = "11444777000161"
FILIAL = "11444777000242"


def chave(nf, cnpj=MATRIZ):
    return f"352611{cnpj}55001{nf:09d}1234567890"


def xml_evento(nf, tp="110111", seq=1, cnpj=MATRIZ):
    ch = chave(nf, cnpj)
    assert len(ch) == 44
    return (
        '<?xml version="1.0" encoding="UTF-8"?><procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe">'
        f'<evento><infEvento Id="ID{tp}{ch}0{seq}"><CNPJ>{cnpj}</CNPJ><chNFe>{ch}</chNFe>'
        f'<tpEvento>{tp}</tpEvento><nSeqEvento>{seq}</nSeqEvento></infEvento></evento>'
        '<retEvento><infEvento><cStat>135</cStat></infEvento></retEvento></procEventoNFe>'
    ), ch


def xml_inut(ini, fim, cstat="102", cnpj=MATRIZ):
    return (
        '<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe"><infInut>'
        f'<cStat>{cstat}</cStat><CNPJ>{cnpj}</CNPJ><serie>1</serie>'
        f'<nNFIni>{ini}</nNFIni><nNFFin>{fim}</nNFFin></infInut></retInutNFe>'
    )


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    temp, eventos = tmp_path / "TEMP", tmp_path / "EVENTOS"
    temp.mkdir()
    eventos.mkdir()
    monkeypatch.setattr(rn, "LOG", str(tmp_path / "log.txt"))
    monkeypatch.setattr(rn, "DRY_RUN", False)
    monkeypatch.setattr(rn, "arquivo_estavel", lambda caminho: True)
    monkeypatch.setitem(rn.DESTINOS, "EVENTOS", str(eventos))
    return temp, eventos


def test_classifica_pelo_conteudo():
    texto, ch = xml_evento(281234)
    assert rn.classificar_xml(texto) == {"tipo": "evento", "chave": ch, "tp_evento": "110111", "seq": 1}
    assert rn.nome_xml_evento(rn.classificar_xml(texto)) == "CANC 000281234.xml"
    assert rn.nome_xml_evento(rn.classificar_xml(xml_evento(281234, "110110", 2)[0])) == "CCE 000281234 SEQ 2.xml"
    assert rn.nome_xml_evento(rn.classificar_xml(xml_evento(5, "110140")[0])) == "EVENTO 110140 000000005 SEQ 1.xml"
    assert rn.nome_xml_evento(rn.classificar_xml(xml_inut(278240, 278240))) == "INUT 000278240.xml"
    assert rn.nome_xml_evento(rn.classificar_xml(xml_inut(281240, 281245))) == "INUT 000281240-000281245.xml"
    assert rn.nome_xml_evento(rn.classificar_xml(xml_inut(1, 1, cstat="999"))) is None
    nfe = '<nfeProc><NFe><infNFe Id="NFe35..."><ide><nNF>1</nNF></ide></infNFe></NFe></nfeProc>'
    assert rn.classificar_xml(nfe) == {"tipo": "outro"}


def test_cancelamento_da_matriz_renomeia_e_copia(pastas):
    temp, eventos = pastas
    texto, ch = xml_evento(281234)
    original = temp / f"110111{ch}01-canc.xml"        # nome como vem do portal
    original.write_text(texto, encoding="utf-8")
    rn.processar_xml(str(original))
    assert sorted(p.name for p in temp.iterdir()) == ["CANC 000281234.xml"]
    assert (eventos / "CANC 000281234.xml").read_text(encoding="utf-8") == texto
    # antes da Etapa 3 o número sairia errado (primeiros 44 dígitos do nome)
    assert f"110111{ch}"[25:34] != "000281234"


def test_inutilizacao_e_filial(pastas):
    temp, eventos = pastas
    (temp / "26261144477700016155001000281240000281245-inu.xml").write_text(xml_inut(281240, 281245),
                                                                         encoding="utf-8")
    texto_filial, ch_filial = xml_evento(900, cnpj=FILIAL)
    (temp / f"110111{ch_filial}01-canc.xml").write_text(texto_filial, encoding="utf-8")
    for arquivo in list(temp.iterdir()):
        rn.processar_xml(str(arquivo))
    assert sorted(p.name for p in temp.iterdir()) == ["CANC 000000900.xml", "INUT 000281240-000281245.xml"]
    assert [p.name for p in eventos.iterdir()] == ["INUT 000281240-000281245.xml"]   # filial não vai


def test_nunca_sobrescreve_e_dry_run(pastas, monkeypatch):
    temp, eventos = pastas
    texto, ch = xml_evento(281234)
    (temp / "CANC 000281234.xml").write_text("existente", encoding="utf-8")
    segundo = temp / f"110111{ch}01-canc.xml"
    segundo.write_text(texto, encoding="utf-8")
    rn.processar_xml(str(segundo))
    assert segundo.exists() and (temp / "CANC 000281234.xml").read_text(encoding="utf-8") == "existente"

    monkeypatch.setattr(rn, "DRY_RUN", True)
    texto2, ch2 = xml_evento(281235)
    terceiro = temp / f"110111{ch2}01-canc.xml"
    terceiro.write_text(texto2, encoding="utf-8")
    rn.processar_xml(str(terceiro))
    assert terceiro.exists() and not (temp / "CANC 000281235.xml").exists()
    assert list(eventos.iterdir()) == []


def test_nfe_continua_igual(pastas, monkeypatch):
    temp, _ = pastas
    monkeypatch.setattr(rn, "PASTA", str(temp))
    copias = []
    monkeypatch.setattr(rn, "transferir", lambda *a, **k: copias.append(a[2]))
    ch = chave(281300)
    nfe = temp / f"{ch}-procNFe.xml"
    nfe.write_text(f'<nfeProc><NFe><infNFe Id="NFe{ch}"></infNFe></NFe></nfeProc>', encoding="utf-8")
    rn.processar_xml(str(nfe))
    assert [p.name for p in temp.iterdir()] == ["XML 000281300.xml"] and copias == ["XML 000281300.xml"]


def test_pastas_seguem_o_ano_atual():
    """Antes de 10/11 o ano 2026 estava fixo: em janeiro as cópias iriam para as pastas de 2026."""
    assert Path(rn.pasta_destino("BOLETOS", 2027)).parts[-3:] == ("2027", "CONTAS A RECEBER", "BOLETOS")
    assert Path(rn.pasta_destino("EVENTOS", 2028)).parts[-3:] == ("2028", "FATURAMENTO", "XML CANCELADAS E INUTILIZADAS")
    assert rn.DESTINOS["CNAB"] == rn.pasta_destino("CNAB")
