"""Etapa 4, Fase 2: frete da NF-e (XML) e cartas de correção (PDF)."""

import os

from dashboard.utils import db as db_mod
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from scripts import ler_cce
from scripts.processar_xml import parse_xml_bytes
from tests.conftest import chave, gravar, nfe_xml


def test_migracoes_sem_ponto_e_virgula_em_comentario():
    """A migração separa os comandos por ';': um ';' num comentário quebra tudo (aconteceu em 06/11)."""
    for numero, sql in db_mod.MIGRACOES.items():
        ruins = [l for l in sql.splitlines() if l.strip().startswith("--") and ";" in l]
        assert ruins == [], f"migração {numero}: {ruins}"


def test_xml_traz_frete_e_cep():
    p = parse_xml_bytes(nfe_xml(1001, mod_frete="1", volumes=[3, 2], cep="27945401"))
    t = p["transporte"]
    assert (t["mod_frete"], t["qtd_volumes"], t["especie"], t["peso_bruto"], t["peso_liquido"]) == ("1", 5, "CAIXA", 45, 40)
    assert t["cnpj"] == "27111999000100"
    assert p["nota"]["cep_dest"] == "27945401"
    sem = parse_xml_bytes(nfe_xml(1002, transportadora="", volumes=None))["transporte"]
    assert (sem["cnpj"], sem["qtd_volumes"], sem["peso_bruto"]) == ("", None, None)


# textos no formato das cartas reais (nomes de transportadoras; endereços fictícios)
CASOS = [
    ("TRANSPORTADOR: CARRO PROPRIOQUANTIDADE: 21 CAIXAS",
     {"transportadora": "CARRO PROPRIO", "volumes": 21}),
    ("TRANSPORTADOR: R M TRANSPORTESCNPJ: 29.444.111/0001-79QUANTIDADE: 228ESPECIE: CXSPESO BRUTO: 2.052 KG",
     {"transportadora": "R M TRANSPORTES", "transportadora_cnpj": "29444111000179", "volumes": 228, "peso_bruto": 2052.0}),
    ("TRANSPORTADORA CORRETA: KRONOS TRANSPORTES E LOGISTICA LTDA 27.111.999/0001-00R RUA FICTICIA, 1 - CEP 06000-000",
     {"transportadora": "KRONOS TRANSPORTES E LOGISTICA LTDA", "transportadora_cnpj": "27111999000100", "cep": None}),
    ("QUANTIDADE : 5 PALLETS - PESO LIQUIDO: 2.100,00 KGS - PESO BRUTO: 2.648,800 KGS",
     {"volumes": 5, "peso_bruto": 2648.8}),
    ("QUANTIDADE DE VOLUME CORRETO: 13 CAIXAS PESO LIQUIDO CORRETO: 117 KG", {"volumes": 13, "peso_bruto": None}),
    ("QUANTIDADE DE VOLUMES CORRETA: 0 (ZERO)", {"volumes": 0}),
    ("Onde se lê: Frete por conta do destinatario (FOB) Leia-se: Frete por conta do remetente (CIF)", {"mod_frete": "0"}),
    ("FRETE CORRETO: FRETE POR CONTA DO REMTENTE", {"mod_frete": "0"}),
    ("ENDERECO CORRETO: RUA FICTICIA, 10 - CENTRO - CEP: 12345-678", {"cep": "12345678", "transportadora": None}),
    ("FATURA 001 - 30/04/2026 - R$ 4.628,01", {"transportadora": None, "volumes": None, "peso_bruto": None}),
    ("TRANSPORTADORA CORRETA: J.C. LIMA &amp; CIA LTDACNPJ: 00.000.000/0001-00", {"transportadora": "J.C. LIMA & CIA LTDA"}),
]


def test_interpretacao_das_cartas():
    for texto, esperado in CASOS:
        r = ler_cce.interpretar(texto)
        for campo, valor in esperado.items():
            assert r[campo] == valor, (texto, campo, r[campo])


TEXTO_PDF = """Carta de Correção Eletrônica
Nota Fiscal Eletrônica
Chave de Acesso
{chave}
Orgão Ambiente Data/Hora do Evento
35 Produção 04/11/2026 15:26:06-03:00
Evento Descrição do evento Sequência do evento Versão do evento
110110 Carta de Correcao {seq} 1.00
Status Protocolo Data/Hora do registro
135 - Evento registrado e vinculado a NF-e 135260000000000 04/11/2026 15:26:11-03:00
Condição de Uso
A Carta de Correcao e disciplinada ...
Correção
{texto}"""


def _pdf(numero, seq, texto):
    ch = chave(numero)
    return TEXTO_PDF.format(chave=" ".join(ch[i:i + 4] for i in range(0, 44, 4)), seq=seq, texto=texto)


def test_le_cabecalho_da_carta():
    d = ler_cce.ler_texto_cce(_pdf(1001, 2, "QUANTIDADE DE VOLUMES CORRETO: 7 CAIXAS"))
    assert (d["chave_nfe"], d["numero_nf"], d["sequencia"], d["cstat"]) == (chave(1001), 1001, 2, "135")
    assert d["data_evento"] == "2026-11-04T15:26:06" and d["volumes"] == 7


def test_view_aplica_a_carta_de_maior_sequencia(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "1.xml", nfe_xml(1001, volumes=[4], transportadora=""))       # sem transportadora no XML
    gravar(pasta_xml, "2.xml", nfe_xml(1002, volumes=[2], mod_frete="1"))
    pasta_cce = tmp_path / "cce"
    pasta_cce.mkdir()
    textos = {
        "CCE 000001001.pdf": _pdf(1001, 1, "TRANSPORTADORA CORRETA: TEX TRANSPORTES CNPJ: 11.111.111/0001-11"),
        "CCE 000001001_v2.pdf": _pdf(1001, 2, "TRANSPORTADORA CORRETA: KRONOS TRANSPORTES QUANTIDADE: 6 CAIXAS"),
        "CCE 000009999.pdf": "não é carta",
    }
    for nome in textos:
        (pasta_cce / nome).write_bytes(b"%PDF")
    original = ler_cce._texto_pdf
    ler_cce._texto_pdf = lambda caminho: textos[os.path.basename(caminho)]
    try:
        r = imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                         lock_path=tmp_path / "x.lock", exportar=False, log=False, pasta_cce=pasta_cce)
        r2 = imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                          lock_path=tmp_path / "x.lock", exportar=False, log=False, pasta_cce=pasta_cce)
    finally:
        ler_cce._texto_pdf = original
    assert (r["cce_novas"], r["erros"]) == (2, 1) and r2["cce_novas"] == 0     # não relê
    with get_connection(banco) as conn:
        v = {row["numero"]: dict(row) for row in conn.execute("SELECT * FROM v_frete_nf")}
    assert v[1001]["transportadora_xml"] == "" and v[1001]["transportadora"] == "KRONOS TRANSPORTES"
    assert (v[1001]["volumes_xml"], v[1001]["volumes"], v[1001]["cce_sequencia"]) == (4, 6, 2)
    # vale SÓ a carta de maior sequência: o CNPJ da TEX (seq 1) não vaza para a correção da seq 2
    assert v[1001]["transportadora_cnpj"] is None
    assert (v[1002]["mod_frete"], v[1002]["volumes"], v[1002]["cce_sequencia"]) == ("1", 2, None)
    assert v[1002]["venda"] == 1 and v[1002]["cep"] == "13000000"


def test_completar_frete_em_nota_antiga(banco, pasta_xml, tmp_path):
    """Nota gravada antes da v5 (campos vazios) ganha os campos ao reler o XML; nada é sobrescrito."""
    from scripts.processar_xml import completar_campos
    gravar(pasta_xml, "1.xml", nfe_xml(1001, volumes=[3]))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        conn.execute("UPDATE transportes SET mod_frete = NULL, qtd_volumes = NULL, cnpj = NULL")
        conn.execute("UPDATE notas SET cep_dest = NULL")
        n = completar_campos(conn, parse_xml_bytes(nfe_xml(1001, volumes=[3])))
        conn.commit()
        t = conn.execute("SELECT mod_frete, qtd_volumes, cnpj FROM transportes").fetchone()
        cep = conn.execute("SELECT cep_dest FROM notas").fetchone()[0]
    assert n >= 2 and tuple(t) == ("0", 3, "27111999000100") and cep == "13000000"


def test_vendas_fora_da_aba_fretes(banco, pasta_xml, tmp_path):
    import pandas as pd
    from datetime import date

    from dashboard.utils import saude
    d = "2026-11-04T10:00:00-03:00"
    gravar(pasta_xml, "1.xml", nfe_xml(1001, data=d, transportadora="KRONOS TRANSPORTES"))      # já na planilha
    gravar(pasta_xml, "2.xml", nfe_xml(1002, data=d, transportadora="TEX TRANSPORTES"))        # FORA
    gravar(pasta_xml, "3.xml", nfe_xml(1003, data=d, transportadora=""))                       # sem transportadora
    gravar(pasta_xml, "4.xml", nfe_xml(1004, data=d, transportadora="CARRO PROPRIO"))          # transporte próprio
    gravar(pasta_xml, "5.xml", nfe_xml(1005, data=d, transportadora="KRONOS", cfop="5152"))     # transferência
    gravar(pasta_xml, "6.xml", nfe_xml(1006, data=d, transportadora=""))                       # CC-e põe transportadora
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        conn.execute("INSERT INTO cartas_correcao (arquivo, tamanho, modificado_ns, chave_nfe, numero_nf, sequencia, "
                     "transportadora, lido_em) VALUES ('CCE 6.pdf', 1, 1, ?, 1006, 1, 'MISTRAL TRANSPORTES', 'x')",
                     (chave(1006),))
        conn.commit()
        planilha = pd.DataFrame({"NF": [1001, None, "x"]})
        df = saude.vendas_fora_da_aba_fretes(conn, saude.numeros_nf_planilha(planilha), date(2026, 11, 1), date(2026, 11, 30))
    assert list(df["numero"]) == [1006, 1002]
    assert dict(zip(df["numero"], df["origem"])) == {1006: "carta de correção", 1002: "XML"}
    assert set(df["frete"]) == {"CIF"}
