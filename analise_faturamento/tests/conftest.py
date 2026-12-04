"""Fixtures dos testes: banco temporário e XMLs sintéticos (nenhum dado real)."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("CR_SEM_LOGIN", "1")  # testes sem o portal de login

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils import db as db_mod  # noqa: E402

CNPJ_MATRIZ = "11444777000161"
CNPJ_FILIAL = "11444777000242"
NS = 'xmlns="http://www.portalfiscal.inf.br/nfe"'


def chave(numero, cnpj=CNPJ_MATRIZ):
    # 44 dígitos: cUF(2) AAMM(4) CNPJ(14) mod(2) serie(3) nNF(9) tpEmis(1) cNF(8) DV(1)
    return f"3526{11}{cnpj}55001{int(numero):09d}1{int(numero) % 10**8:08d}0"[:44].ljust(44, "0")


def nfe_xml(numero, valor=100.0, cstat="100", tp_amb="1", cnpj=CNPJ_MATRIZ, cfop="5102",
            data="2026-11-04T10:00:00-03:00", transportadora="KRONOS TRANSPORTES", com_protocolo=True,
            tpag="99", parcelas=0, cnpj_dest="11222333000144", mod_frete="0", volumes=None,
            transp_cnpj="27111999000100", cep="13000000"):
    ch = chave(numero, cnpj)
    dups = "".join(f"<dup><nDup>{i:03d}</nDup><dVenc>2026-12-{i:02d}</dVenc><vDup>1.00</vDup></dup>"
                   for i in range(1, parcelas + 1))
    cobr = f"<cobr><fat><nFat>{numero}</nFat></fat>{dups}</cobr>" if parcelas else ""
    pag = f"<pag><detPag><indPag>1</indPag><tPag>{tpag}</tPag><vPag>{valor:.2f}</vPag></detPag></pag>"
    prot = ""
    if com_protocolo:
        prot = (f"<protNFe versao=\"4.00\"><infProt><tpAmb>{tp_amb}</tpAmb><chNFe>{ch}</chNFe>"
                f"<nProt>1352600000{numero}</nProt><cStat>{cstat}</cStat><xMotivo>x</xMotivo></infProt></protNFe>")
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><nfeProc {NS} versao="4.00"><NFe {NS}>'
        f'<infNFe Id="NFe{ch}" versao="4.00"><ide><nNF>{numero}</nNF><dhEmi>{data}</dhEmi><tpAmb>{tp_amb}</tpAmb></ide>'
        f"<emit><CNPJ>{cnpj}</CNPJ><xNome>NEXO OPS</xNome><enderEmit><xMun>SAO PAULO</xMun><UF>SP</UF></enderEmit></emit>"
        f"<dest><CNPJ>{cnpj_dest}</CNPJ><xNome>CLIENTE TESTE LTDA</xNome><enderDest><xMun>CAMPINAS</xMun><UF>SP</UF><CEP>{cep}</CEP></enderDest></dest>"
        f"<det nItem=\"1\"><prod><xProd>PRODUTO A</xProd><CFOP>{cfop}</CFOP><uCom>UN</uCom><qCom>2</qCom>"
        f"<vProd>{valor:.2f}</vProd><NCM>21069030</NCM></prod><imposto><ICMS><vICMS>18.00</vICMS></ICMS></imposto></det>"
        f"<total><ICMSTot><vNF>{valor:.2f}</vNF><vDesc>0.00</vDesc><vFrete>0.00</vFrete><vOutro>0.00</vOutro></ICMSTot></total>"
        f"<transp><modFrete>{mod_frete}</modFrete>"
        f"<transporta>{f'<CNPJ>{transp_cnpj}</CNPJ>' if transportadora else ''}<xNome>{transportadora}</xNome></transporta>"
        + "".join(f"<vol><qVol>{v}</qVol><esp>CAIXA</esp><pesoL>{v * 8}</pesoL><pesoB>{v * 9}</pesoB></vol>" for v in (volumes or []))
        + f"</transp>{cobr}{pag}"
        f"</infNFe></NFe>{prot}</nfeProc>"
    ).encode()


def evento_xml(numero, tp_evento="110111", cstat="135", seq=1, cnpj=CNPJ_MATRIZ, correcao=""):
    ch = chave(numero, cnpj)
    desc = "Cancelamento" if tp_evento == "110111" else "Carta de Correcao"
    ret = ""
    if cstat:
        ret = (f"<retEvento versao=\"1.00\"><infEvento><tpAmb>1</tpAmb><cStat>{cstat}</cStat>"
               f"<chNFe>{ch}</chNFe><tpEvento>{tp_evento}</tpEvento><nSeqEvento>{seq}</nSeqEvento>"
               f"<nProt>9999{numero}</nProt></infEvento></retEvento>")
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><procEventoNFe {NS} versao="1.00"><evento versao="1.00">'
        f"<infEvento Id=\"ID{tp_evento}{ch}{seq:02d}\"><cOrgao>35</cOrgao><tpAmb>1</tpAmb><CNPJ>{cnpj}</CNPJ>"
        f"<chNFe>{ch}</chNFe><dhEvento>2026-11-04T12:00:00-03:00</dhEvento><tpEvento>{tp_evento}</tpEvento>"
        f"<nSeqEvento>{seq}</nSeqEvento><verEvento>1.00</verEvento><detEvento versao=\"1.00\">"
        f"<descEvento>{desc}</descEvento><nProt>1352600000{numero}</nProt><xJust>teste</xJust>"
        f"<xCorrecao>{correcao}</xCorrecao></detEvento></infEvento></evento>{ret}</procEventoNFe>"
    ).encode()


def inut_xml(n_ini, n_fin, cstat="102", tag="retInutNFe"):
    inf = (f"<infInut><tpAmb>1</tpAmb><cStat>{cstat}</cStat><xMotivo>x</xMotivo><cUF>35</cUF><ano>26</ano>"
           f"<CNPJ>{CNPJ_MATRIZ}</CNPJ><mod>55</mod><serie>1</serie><nNFIni>{n_ini}</nNFIni><nNFFin>{n_fin}</nNFFin>"
           f"<dhRecbto>2026-11-04T09:00:00-03:00</dhRecbto><nProt>777{n_ini}</nProt></infInut>")
    if tag == "inutNFe":
        inf = (f"<infInut><tpAmb>1</tpAmb><xServ>INUTILIZAR</xServ><ano>26</ano><CNPJ>{CNPJ_MATRIZ}</CNPJ>"
               f"<mod>55</mod><serie>1</serie><nNFIni>{n_ini}</nNFIni><nNFFin>{n_fin}</nNFFin><xJust>teste</xJust></infInut>")
    return f'<{tag} {NS} versao="4.00">{inf}</{tag}>'.encode()


@pytest.fixture
def banco(tmp_path, monkeypatch):
    """Banco SQLite temporário, já migrado. Também vira o banco 'padrão' do módulo."""
    caminho = tmp_path / "teste.db"
    monkeypatch.setattr(db_mod, "DB_PATH", caminho)
    db_mod.migrar_schema(caminho)
    return caminho


@pytest.fixture
def pasta_xml(tmp_path):
    pasta = tmp_path / "fonte"
    pasta.mkdir()
    return pasta


def gravar(pasta, nome, conteudo, idade_segundos=3600):
    """Grava um XML na pasta com data de modificação 'antiga' (não recente)."""
    caminho = Path(pasta) / nome
    caminho.write_bytes(conteudo)
    import time
    t = time.time() - idade_segundos
    os.utime(caminho, (t, t))
    return caminho


@pytest.fixture(autouse=True)
def _sem_modo_demonstracao(monkeypatch):
    """Portfólio: os testes rodam como na empresa (o modo demonstração muda robô e importação)."""
    monkeypatch.delenv("CR_DEMO", raising=False)
