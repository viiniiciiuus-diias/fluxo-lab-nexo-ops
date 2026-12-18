"""Gera TODOS os dados da demonstração (empresa fictícia Nexo Ops Distribuidora).

Nada aqui veio da empresa real: clientes, CNPJs, produtos, transportadoras, pessoas e valores são
inventados, com semente fixa (o resultado é sempre o mesmo para a mesma data).

Ideia principal: em vez de escrever direto nos bancos, o gerador cria os ARQUIVOS que chegam no dia a dia
(XML de NF-e, PDF de pedido, DANFE da filial, carta de correção, boletos, planilhas) numa "rede" de
mentira em demo_dados/rede, e roda a IMPORTAÇÃO DO PRÓPRIO SISTEMA. Assim o banco sai exatamente como no
uso real. O que no sistema real é digitado na tela (cotações, romaneios, agendamentos, separação,
usuários do portal) é gravado pelas mesmas funções que as telas usam.

Uso (na pasta do portfólio):
    python demo/gerar_dados.py            gera se ainda não existir
    python demo/gerar_dados.py --refazer  apaga só os dados da demo e gera de novo

Datas: os últimos 12 meses até hoje, para as telas sempre terem "o mês atual" e "hoje".
"""
from __future__ import annotations

import argparse
import io
import math
import os
import random
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DEMO = RAIZ / "demo_dados"
HOJE = date.today()
AGORA = datetime.now().replace(microsecond=0)
ANO = HOJE.year
REDE = DEMO / "rede" / str(ANO)
FAT = REDE / "FATURAMENTO"
REC = REDE / "CONTAS A RECEBER"
PASTAS = {
    "temp_bkp": FAT / "TEMP BKP", "pedidos": FAT / "PEDIDOS", "canc": FAT / "XML CANCELADAS E INUTILIZADAS",
    "cce": FAT / "CARTA DE CORREÇÃO", "consulta": FAT / "ITENS PARA CONSULTA", "fitora": FAT / "NOTAS FITORA",
    "canhotos": FAT / "CANHOTOS ASSINADOS", "romaneios": FAT / "ROMANEIO DE ENTREGA",
    "boletos": REC / "BOLETOS", "cnab": REC / "ARQUIVOS CNAB",
    "devolucoes": FAT / "NOTAS DEVOLUÇÃO CLIENTE",
}
ESTOQUE_PLANILHA = DEMO / "estoque" / "MAPA DO ESTOQUE (DEMO).xlsx"
DB_FATURAMENTO = RAIZ / "analise_faturamento" / "data" / "faturamento.db"
DB_FITORA = RAIZ / "analise_faturamento" / "data" / "fitora.db"
DB_COTACOES = RAIZ / "frete_analytics" / "data" / "cotacoes.db"
DB_PORTAL = RAIZ / "portal" / "data" / "portal.db"
DB_ESTOQUE = RAIZ / "portal" / "data" / "estoque.db"
SENHA_DEMO = os.environ.get("CR_DEMO_SENHA") or "NexoOps#Portfolio2026"

CNPJ_MATRIZ = "11444777000161"
CNPJ_FILIAL = "11444777000242"
NS = "http://www.portalfiscal.inf.br/nfe"

rnd = random.Random(2026)


# ------------------------------------------------------------------ utilidades
def dv_cnpj(base12):
    def d(s, pesos):
        r = sum(int(a) * b for a, b in zip(s, pesos)) % 11
        return "0" if r < 2 else str(11 - r)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    x = d(base12, p1)
    return base12 + x + d(base12 + x, [6] + p1)


def fmt_cnpj(c):
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def br(v, casas=2):
    s = f"{v:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def dias_uteis(de, ate):
    d = de
    while d <= ate:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def util_antes(d, n):
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def util_depois(d, n):
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def antigo(caminho, quando=None):
    """Data de modificação no passado (a importação espera o arquivo 'parar de mudar')."""
    t = (quando or (AGORA - timedelta(hours=2))).timestamp()
    os.utime(caminho, (t, t))


# ------------------------------------------------------------------ cadastro fictício
CIDADES = [  # (cidade, UF, CEP base, peso)
    ("SAO PAULO", "SP", "01310", 30), ("CAMPINAS", "SP", "13010", 6), ("GUARULHOS", "SP", "07010", 5),
    ("OSASCO", "SP", "06010", 3), ("SANTO ANDRE", "SP", "09010", 3), ("SAO BERNARDO DO CAMPO", "SP", "09710", 3),
    ("SOROCABA", "SP", "18010", 3), ("RIBEIRAO PRETO", "SP", "14010", 3), ("SAO JOSE DOS CAMPOS", "SP", "12210", 3),
    ("JUNDIAI", "SP", "13201", 2), ("SANTOS", "SP", "11010", 3), ("PIRACICABA", "SP", "13400", 2),
    ("BAURU", "SP", "17010", 2), ("MOGI DAS CRUZES", "SP", "08710", 2), ("BARUERI", "SP", "06401", 2),
    ("ATIBAIA", "SP", "12940", 1), ("RIO DE JANEIRO", "RJ", "20010", 8), ("NITEROI", "RJ", "24020", 2),
    ("BELO HORIZONTE", "MG", "30110", 6), ("UBERLANDIA", "MG", "38400", 2), ("JUIZ DE FORA", "MG", "36010", 2),
    ("CURITIBA", "PR", "80010", 5), ("LONDRINA", "PR", "86010", 2), ("MARINGA", "PR", "87010", 2),
    ("FLORIANOPOLIS", "SC", "88010", 3), ("JOINVILLE", "SC", "89201", 2), ("PORTO ALEGRE", "RS", "90010", 4),
    ("CAXIAS DO SUL", "RS", "95010", 2), ("GOIANIA", "GO", "74010", 3), ("BRASILIA", "DF", "70040", 4),
    ("CAMPO GRANDE", "MS", "79002", 2), ("CUIABA", "MT", "78005", 2), ("SALVADOR", "BA", "40010", 4),
    ("RECIFE", "PE", "50010", 3), ("FORTALEZA", "CE", "60010", 3), ("VITORIA", "ES", "29010", 2),
    ("MANAUS", "AM", "69005", 1), ("BELEM", "PA", "66010", 1), ("NATAL", "RN", "59010", 1),
    ("JOAO PESSOA", "PB", "58010", 1), ("MACEIO", "AL", "57020", 1), ("ARACAJU", "SE", "49010", 1),
    ("TERESINA", "PI", "64000", 1), ("SAO LUIS", "MA", "65010", 1), ("PALMAS", "TO", "77001", 1),
]
REGIAO = {**{u: "SUDESTE" for u in ("SP", "RJ", "MG", "ES")}, **{u: "SUL" for u in ("PR", "SC", "RS")},
          **{u: "CENTRO-OESTE" for u in ("GO", "DF", "MS", "MT")},
          **{u: "NORDESTE" for u in ("BA", "PE", "CE", "RN", "PB", "AL", "SE", "PI", "MA")},
          **{u: "NORTE" for u in ("AM", "PA", "TO", "RO", "AC", "AP", "RR")}}
BAIRROS = ["CENTRO", "JARDIM AMERICA", "VILA NOVA", "BELA VISTA", "SANTA CECILIA", "BOA VISTA", "JARDIM DAS FLORES",
           "VILA MARIANA", "PARQUE INDUSTRIAL", "SAO JOSE"]
PREFIXOS = ["EMPORIO", "MERCADO", "SUPLEMENTOS", "CASA", "DROGARIA", "NUTRI", "ARMAZEM", "LOJA", "CENTRO",
            "MUNDO", "ESPACO", "PONTO"]
MEIOS = ["BOA FORMA", "SAUDE", "NATURAL", "VITAL", "ENERGIA", "SOL NASCENTE", "VERDE VALE", "PRIME", "ATIVA",
         "FORCA TOTAL", "VIDA LEVE", "BEM ESTAR", "CORPO E MENTE", "FIT", "AURORA DO SUL", "BOM PRECO"]
SUFIXOS = ["LTDA", "ME", "COMERCIO LTDA", "DISTRIBUIDORA LTDA", "EIRELI", "COMERCIO DE ALIMENTOS LTDA"]

TRANSPORTADORAS = {  # curto: (razão social no XML, CNPJ, UFs atendidas)
    "KRONOS": ("KRONOS TRANSPORTES E LOGISTICA LTDA", "27111999000100", {"SP", "RJ", "MG", "PR", "SC", "RS", "ES"}),
    "GAIVOTA": ("GAIVOTA TRANSPORTES LTDA", dv_cnpj("315550010001"), {"SP", "RJ", "MG", "BA", "PE", "CE", "RN",
                                                                         "PB", "AL", "SE", "PI", "MA", "ES"}),
    "MISTRAL": ("MISTRAL TRANSPORTES LTDA", dv_cnpj("326660020001"), {"SP", "PR", "SC", "RS", "MS"}),
    "TEX": ("TTEX TRANSPORTES E LOGISTICA LTDA", dv_cnpj("337770030001"), {"SP", "RJ", "MG", "GO", "DF", "MT", "TO"}),
    "JATOBA": ("JATOBA TRANSPORTE LTDA", dv_cnpj("348880040001"), set(REGIAO)),
    "RODOMAX": ("RODOMAX TRANSPORTES E ENCOMENDAS LTDA", dv_cnpj("359990050001"), {"SP", "MG", "GO", "DF", "PR",
                                                                                   "MS", "MT"}),
    "ROTAX": ("ROTAX LOGISTICA LTDA", dv_cnpj("361110060001"), {"AM", "PA", "TO", "MA", "PI", "CE"}),
}
NOSSO_CARRO_XML = ("NEXO OPS DISTRIBUIDORA LTDA", CNPJ_MATRIZ)
CORREIOS_XML = ("EMPRESA BRASILEIRA DE CORREIOS E TELEGRAFOS", "34028316000103")  # CNPJ público dos Correios

# Código = PA + grupo (2 dígitos) + sigla da marca + número, como no sistema real: 29 = Whey, 17 = Creatina... (17/12: os
# grupos seguem os da página Produtos, utils/produtos.GRUPOS_SUGERIDOS; as marcas fictícias estão em MARCAS_SUGERIDAS).
PRODUTOS = [  # (código, descrição, NCM, preço unitário, unidade)
    ("PA29LUM.0001", "WHEY PROTEIN CONCENTRADO 900G BAUNILHA", "21061000", 89.90, "UN"),
    ("PA29LUM.0002", "WHEY PROTEIN CONCENTRADO 900G CHOCOLATE", "21061000", 89.90, "UN"),
    ("PA28LUM.0001", "WHEY PROTEIN ISOLADO REFIL 1,8KG", "21061000", 219.00, "UN"),
    ("PA17LUM.0001", "CREATINA MONOHIDRATADA 300G", "29309099", 64.50, "UN"),
    ("PA17LUM.0002", "CREATINA MONOHIDRATADA 1KG", "29309099", 179.00, "UN"),
    ("PA13LUM.0001", "BARRA PROTEICA 45G CX 12 UN COOKIES", "19042000", 58.80, "CX"),
    ("PA13LUM.0002", "BARRA PROTEICA 45G CX 12 UN AMENDOIM", "19042000", 58.80, "CX"),
    ("PA16LUM.0001", "COLAGENO HIDROLISADO 250G FRUTAS", "35040090", 42.00, "UN"),
    ("PA22LUM.0001", "PRE TREINO 300G FRUTAS VERMELHAS", "21069030", 74.90, "UN"),
    ("PA11LUM.0001", "BCAA 2:1:1 120 CAPSULAS", "21069030", 39.90, "UN"),
    ("PA11LUM.0002", "GLUTAMINA 300G", "29224290", 59.90, "UN"),
    ("PA20LUM.0001", "PASTA DE AMENDOIM INTEGRAL 1KG", "20081100", 29.90, "UN"),
    ("PA20LUM.0002", "PASTA DE AMENDOIM COM WHEY 500G", "20081100", 24.90, "UN"),
    ("PA15LUM.0001", "ISOTONICO EM PO 900G LIMAO", "21069010", 34.90, "UN"),
    ("PA27ORL.0001", "MULTIVITAMINICO 60 CAPSULAS", "21069030", 27.90, "UN"),
    ("PA27ORL.0002", "OMEGA 3 120 CAPSULAS", "15042000", 44.90, "UN"),
    ("PA27ORL.0003", "VITAMINA D3 2000UI 60 CAPSULAS", "21069030", 22.90, "UN"),
    ("PA27ORL.0004", "MAGNESIO DIMALATO 60 CAPSULAS", "21069030", 31.90, "UN"),
    ("PA26ORL.0001", "TERMOGENICO 60 CAPSULAS", "21069030", 49.90, "UN"),
    ("PA26ORL.0002", "CAFEINA 210MG 120 CAPSULAS", "21069030", 26.90, "UN"),
    ("PA24VRD.0001", "ALBUMINA 500G", "35021900", 32.90, "UN"),
    ("PA19VRD.0001", "HIPERCALORICO 3KG MORANGO", "21069030", 99.90, "UN"),
    ("PA23VRD.0001", "BEBIDA PROTEICA 250ML CX 12 UN", "22029900", 83.40, "CX"),
    ("PA32VRD.0001", "GRANOLA PROTEICA 500G", "19041000", 21.90, "UN"),
    ("PA32VRD.0002", "SNACK PROTEICO 40G CX 10 UN", "19059090", 45.00, "CX"),
    ("PA30VRD.0001", "PANQUECA PROTEICA 500G", "19019090", 36.90, "UN"),
]
MARCAS = {"LUM": "NEXO OPS NUTRI", "ORL": "ORLA VIDA", "VRD": "VERDANA"}
CONDICOES = [  # (código, descrição, gera boleto, parcelas, tPag)
    ("020", "30/60/90 DDL", True, 3, "15"), ("014", "28 DDL", True, 1, "15"), ("021", "28/56 DDL", True, 2, "15"),
    ("035", "LINK PGTO 3X", False, 3, "03"), ("002", "A VISTA", False, 0, "01"), ("088", "PIX ANTECIPADO", False, 0, "17"),
]
VENDEDORES = ["(000011) MARINA COSTA", "(000016) RAFAEL LIMA", "(000021) BEATRIZ NUNES", "(000025) OTAVIO PRADO",
              "(000030) LUCIA FARIAS"]
SEPARADORES = ["Juliana Teste", "Caio Augusto", "Renata Exemplo", "Bruno Silva"]
MOTORISTAS = ["ANDRE", "DIEGO", "FABIO"]
CAIXAS = ["CX 1", "CX 2", "CX 3", "CX 4", "CX 4R", "CX 10"]


def criar_clientes():
    clientes, nomes, bases = [], set(), set()
    pesos_cid = [c[3] for c in CIDADES]
    while len(clientes) < 140:
        cid, uf, cep, _ = rnd.choices(CIDADES, pesos_cid)[0]
        nome = f"{rnd.choice(PREFIXOS)} {rnd.choice(MEIOS)} {rnd.choice(SUFIXOS)}"
        if nome in nomes:
            continue
        base = f"{rnd.randint(10_000_000, 99_999_999):08d}"
        if base in bases or base.startswith(("11444777", "52345678", "07333444", "45999888", "41555666")):
            continue
        nomes.add(nome)
        bases.add(base)
        clientes.append({"cnpj": dv_cnpj(base + "0001"), "nome": nome, "cidade": cid, "uf": uf,
                         "cep": f"{cep}{rnd.randint(0, 999):03d}", "bairro": rnd.choice(BAIRROS),
                         "peso": rnd.paretovariate(1.3), "condicao": rnd.choices(CONDICOES, [5, 4, 3, 2, 1, 1])[0],
                         "vendedor": rnd.choice(VENDEDORES), "agenda": False})
    # clientes que agendam a entrega (página Agendamentos) e o que recebe em pallet
    for i, (bairro, cid, cep) in enumerate([("MOOCA", "SAO PAULO", "03101"), ("PINHEIROS", "SAO PAULO", "05422"),
                                            ("SANTANA", "SAO PAULO", "02012"), ("TATUAPE", "SAO PAULO", "03310"),
                                            ("LAPA", "SAO PAULO", "05068"), ("CENTRO", "OSASCO", "06010")], 1):
        clientes.append({"cnpj": dv_cnpj(f"52345678{i:04d}"), "nome": f"BAZAR ESTRELA LTDA - {bairro}",
                         "cidade": cid, "uf": "SP", "cep": f"{cep}{rnd.randint(0, 999):03d}", "bairro": bairro,
                         "peso": 4.0, "condicao": CONDICOES[0], "vendedor": VENDEDORES[0], "agenda": True})
    for i, (cid, cep) in enumerate([("GUARULHOS", "07190"), ("CAMPINAS", "13050"), ("SAO PAULO", "02170")], 1):
        clientes.append({"cnpj": dv_cnpj(f"07333444{i:04d}"), "nome": "MEGAMAX ATACADO S/A", "cidade": cid, "uf": "SP",
                         "cep": f"{cep}{rnd.randint(0, 999):03d}", "bairro": "DISTRITO INDUSTRIAL", "peso": 5.0,
                         "condicao": CONDICOES[2], "vendedor": VENDEDORES[1], "agenda": True})
    clientes.append({"cnpj": "45999888000156", "nome": "COLIBRI SUPERMERCADO LTDA", "cidade": "SAO PAULO", "uf": "SP",
                     "cep": "04101300", "bairro": "VILA MARIANA", "peso": 3.0,
                     "condicao": ("045", "COLIBRI 30 DDL", False, 1, "15"), "vendedor": VENDEDORES[2], "agenda": False})
    return clientes


# ------------------------------------------------------------------ XML de NF-e
def chave_nfe(numero, data_emissao, cnpj=CNPJ_MATRIZ):
    base = f"35{data_emissao:%y%m}{cnpj}55001{numero:09d}1{(numero * 7919) % 10**8:08d}"
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    soma = sum(int(c) * pesos[i % 8] for i, c in enumerate(reversed(base)))
    r = soma % 11
    return base + str(0 if r < 2 else 11 - r)


def xml_nfe(n):
    """XML de NF-e processada (nfeProc) no layout 4.00, só com os campos que o sistema lê."""
    dest = n["dest"]
    doc = (f"<CNPJ>{dest['cnpj']}</CNPJ>" if dest.get("cnpj") else f"<idEstrangeiro>{dest['id_estrangeiro']}</idEstrangeiro>")
    itens = []
    for i, it in enumerate(n["itens"], 1):
        icms = round(it["total"] * (0.18 if n["uf"] == "SP" else 0.12), 2)
        itens.append(
            f'<det nItem="{i}"><prod><cProd>{it["codigo"]}</cProd><xProd>{it["descricao"]}</xProd><NCM>{it["ncm"]}</NCM>'
            f'<CFOP>{it["cfop"]}</CFOP><uCom>{it["um"]}</uCom><qCom>{it["qtd"]:.4f}</qCom><vUnCom>{it["preco"]:.4f}</vUnCom>'
            f'<vProd>{it["total"]:.2f}</vProd></prod><imposto><ICMS><ICMS00><vICMS>{icms:.2f}</vICMS></ICMS00></ICMS>'
            f'<PIS><PISAliq><vPIS>{it["total"] * 0.0165:.2f}</vPIS></PISAliq></PIS>'
            f'<COFINS><COFINSAliq><vCOFINS>{it["total"] * 0.076:.2f}</vCOFINS></COFINSAliq></COFINS></imposto></det>')
    transp = f"<transp><modFrete>{n['mod_frete']}</modFrete>"
    if n.get("transp_nome"):
        transp += f"<transporta><CNPJ>{n['transp_cnpj']}</CNPJ><xNome>{n['transp_nome']}</xNome></transporta>"
    if n.get("volumes"):
        transp += (f"<vol><qVol>{n['volumes']}</qVol><esp>CAIXA</esp><pesoL>{n['volumes'] * 8:.3f}</pesoL>"
                   f"<pesoB>{n['volumes'] * 9:.3f}</pesoB></vol>")
    transp += "</transp>"
    cobr = ""
    if n["parcelas"]:
        valor_p = round(n["vnf_cobrado"] / n["parcelas"], 2)
        dups = "".join(f"<dup><nDup>{k:03d}</nDup><dVenc>{(n['data'] + timedelta(days=28 * k)):%Y-%m-%d}</dVenc>"
                       f"<vDup>{valor_p:.2f}</vDup></dup>" for k in range(1, n["parcelas"] + 1))
        cobr = f"<cobr><fat><nFat>{n['numero']}</nFat><vOrig>{n['vnf_cobrado']:.2f}</vOrig></fat>{dups}</cobr>"
    pag = f"<pag><detPag><tPag>{n['tpag']}</tPag><vPag>{n['vnf']:.2f}</vPag></detPag></pag>"
    inf = f"<infAdic><infCpl>{n['infcpl']}</infCpl></infAdic>" if n.get("infcpl") else ""
    emi = datetime.combine(n["data"], n["hora"]).strftime("%Y-%m-%dT%H:%M:%S-03:00")
    ch = n["chave"]
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="{NS}" versao="4.00"><NFe xmlns="{NS}">'
        f'<infNFe Id="NFe{ch}" versao="4.00"><ide><cUF>35</cUF><natOp>{n["natop"]}</natOp><mod>55</mod><serie>1</serie>'
        f'<nNF>{n["numero"]}</nNF><dhEmi>{emi}</dhEmi><tpNF>{n.get("tp_nf", 1)}</tpNF><tpAmb>1</tpAmb></ide>'
        f'<emit><CNPJ>{CNPJ_MATRIZ}</CNPJ><xNome>NEXO OPS DISTRIBUIDORA LTDA</xNome><enderEmit><xLgr>RUA DAS AMOSTRAS</xLgr>'
        f'<nro>100</nro><xBairro>DISTRITO INDUSTRIAL</xBairro><xMun>GUARULHOS</xMun><UF>SP</UF><CEP>07000000</CEP>'
        f'</enderEmit></emit>'
        f'<dest>{doc}<xNome>{dest["nome"]}</xNome><enderDest><xLgr>RUA EXEMPLO</xLgr><nro>{rnd.randint(1, 999)}</nro>'
        f'<xBairro>{dest.get("bairro", "CENTRO")}</xBairro><xMun>{dest["cidade"]}</xMun><UF>{dest["uf"]}</UF>'
        f'<CEP>{dest.get("cep", "")}</CEP>{"<xPais>" + dest["pais"] + "</xPais>" if dest.get("pais") else ""}'
        f'</enderDest></dest>'
        + "".join(itens)
        + f'<total><ICMSTot><vProd>{n["vprod"]:.2f}</vProd><vFrete>0.00</vFrete><vDesc>0.00</vDesc><vOutro>0.00</vOutro>'
          f'<vNF>{n["vnf"]:.2f}</vNF></ICMSTot></total>'
        + transp + cobr + pag + inf
        + f"</infNFe></NFe><protNFe versao=\"4.00\"><infProt><tpAmb>1</tpAmb><chNFe>{ch}</chNFe>"
          f"<dhRecbto>{emi}</dhRecbto><nProt>1352{n['numero']:011d}</nProt><cStat>100</cStat>"
          f"<xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></nfeProc>"
    ).encode("utf-8")


def xml_cancelamento(n, quando):
    ch = n["chave"]
    dh = quando.strftime("%Y-%m-%dT%H:%M:%S-03:00")
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><procEventoNFe xmlns="{NS}" versao="1.00"><evento versao="1.00">'
        f'<infEvento Id="ID110111{ch}01"><cOrgao>35</cOrgao><tpAmb>1</tpAmb><CNPJ>{CNPJ_MATRIZ}</CNPJ><chNFe>{ch}</chNFe>'
        f'<dhEvento>{dh}</dhEvento><tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento><verEvento>1.00</verEvento>'
        f'<detEvento versao="1.00"><descEvento>Cancelamento</descEvento><nProt>1352{n["numero"]:011d}</nProt>'
        f'<xJust>PEDIDO DIGITADO COM ERRO NO ENDERECO DE ENTREGA</xJust></detEvento></infEvento></evento>'
        f'<retEvento versao="1.00"><infEvento><tpAmb>1</tpAmb><cStat>135</cStat><chNFe>{ch}</chNFe>'
        f'<tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento><dhRegEvento>{dh}</dhRegEvento>'
        f'<nProt>9352{n["numero"]:011d}</nProt></infEvento></retEvento></procEventoNFe>').encode("utf-8")


def xml_inutilizacao(ini, fim, quando):
    return (f'<?xml version="1.0" encoding="UTF-8"?><retInutNFe xmlns="{NS}" versao="4.00"><infInut><tpAmb>1</tpAmb>'
            f'<cStat>102</cStat><xMotivo>Inutilizacao de numero homologado</xMotivo><cUF>35</cUF>'
            f'<ano>{quando:%y}</ano><CNPJ>{CNPJ_MATRIZ}</CNPJ><mod>55</mod><serie>1</serie><nNFIni>{ini}</nNFIni>'
            f'<nNFFin>{fim}</nNFFin><dhRecbto>{quando:%Y-%m-%dT%H:%M:%S}-03:00</dhRecbto><nProt>7352{ini:011d}</nProt>'
            f'</infInut></retInutNFe>').encode("utf-8")


# ------------------------------------------------------------------ notas do ano
def itens_venda(cliente, bonificar):
    k = rnd.choices([1, 2, 3, 4, 5, 6, 8], [10, 18, 20, 18, 14, 10, 6])[0]
    escala = 1 + cliente["peso"] / 2
    itens = []
    for cod, desc, ncm, preco, um in rnd.sample(PRODUTOS, k):
        qtd = max(1, int(rnd.lognormvariate(2.0, 0.8) * escala))
        preco_venda = round(preco * rnd.uniform(0.92, 1.0), 4)
        itens.append({"codigo": cod, "descricao": desc, "ncm": ncm, "um": um, "qtd": qtd, "preco": preco_venda,
                      "total": round(qtd * preco_venda, 2), "cfop": None})
    if bonificar:
        cod, desc, ncm, preco, um = rnd.choice(PRODUTOS)
        qtd = rnd.randint(2, 12)
        itens.append({"codigo": cod, "descricao": desc, "ncm": ncm, "um": um, "qtd": qtd, "preco": preco,
                      "total": round(qtd * preco, 2), "cfop": "BONIF"})
    return itens


def transporte_para(cliente):
    """Escolha da transportadora como no dia a dia: Grande SP vai no nosso carro; o resto, terceira."""
    grande_sp = cliente["uf"] == "SP" and cliente["cidade"] in {"SAO PAULO", "GUARULHOS", "OSASCO", "SANTO ANDRE",
                                                               "SAO BERNARDO DO CAMPO", "BARUERI", "MOGI DAS CRUZES"}
    if cliente["agenda"]:
        return "terceira", rnd.choice(["KRONOS", "TEX"])
    if grande_sp and rnd.random() < 0.75:
        return "proprio", None
    if rnd.random() < 0.04:
        return "correios", None
    opcoes = [t for t, (_n, _c, ufs) in TRANSPORTADORAS.items() if cliente["uf"] in ufs]
    pesos = {"KRONOS": 5, "GAIVOTA": 4, "MISTRAL": 3, "TEX": 3, "JATOBA": 1, "RODOMAX": 2, "ROTAX": 2}
    return "terceira", rnd.choices(opcoes, [pesos[o] for o in opcoes])[0]


def gerar_notas(clientes):
    filial = {"cnpj": CNPJ_FILIAL, "nome": "NEXO OPS DISTRIBUIDORA LTDA - FILIAL FITORA", "cidade": "SAO PAULO",
              "uf": "SP", "cep": "04538000", "bairro": "ITAIM BIBI"}
    exterior = [{"id_estrangeiro": "PY80012345", "nome": "SUPLEMENTOS DEL ESTE S.A.", "cidade": "EXTERIOR", "uf": "EX",
                 "pais": "PARAGUAI"},
                {"id_estrangeiro": "UY21698745", "nome": "NUTRICION ORIENTAL SRL", "cidade": "EXTERIOR", "uf": "EX",
                 "pais": "URUGUAI"}]
    pesos = [c["peso"] for c in clientes]
    numero = 270_101
    pedido = 382_000
    notas, buracos, inutilizadas = [], [], []
    inicio = HOJE - timedelta(days=365)
    for d in dias_uteis(inicio, HOJE):
        idade = (HOJE - d).days
        sazonal = {1: 0.75, 2: 0.85, 3: 1.0, 4: 0.95, 5: 1.0, 6: 0.95, 7: 1.0, 8: 1.05, 9: 1.05, 10: 1.1, 11: 1.25,
                   12: 1.15}[d.month]
        crescimento = 0.8 + 0.4 * (1 - idade / 365)
        qtd = max(2, int(rnd.gauss(8.5, 2.2) * sazonal * crescimento))
        if d == HOJE:
            qtd = max(3, qtd // 2)          # o dia ainda não terminou
        horarios = sorted(time(rnd.randint(8, 17), rnd.randint(0, 59), rnd.randint(0, 59)) for _ in range(qtd))
        for h in horarios:
            if d == HOJE and h > AGORA.time():
                continue
            if rnd.random() < 0.004:        # número pulado: inutilizado ou sem documento nenhum (Saúde dos dados)
                (inutilizadas if rnd.random() < 0.7 else buracos).append((numero, d))
                numero += 1
            tipo = rnd.choices(["venda", "bonificacao", "transferencia", "exportacao", "devolucao"],
                               [92, 3, 3, 1, 1])[0]
            cliente = rnd.choices(clientes, pesos)[0]
            n = {"numero": numero, "data": d, "hora": h, "tipo": tipo, "pedido": None, "volumes": None,
                 "infcpl": "", "parcelas": 0, "tpag": "90", "mod_frete": "0", "transp_nome": "", "transp_cnpj": "",
                 "transporte": "proprio", "curta": None, "cancelada": False}
            if tipo == "venda":
                n["dest"] = cliente
                n["itens"] = itens_venda(cliente, rnd.random() < 0.09)
                cf = "5102" if cliente["uf"] == "SP" else "6102"
                cfb = "5910" if cliente["uf"] == "SP" else "6910"
                for it in n["itens"]:
                    it["cfop"] = cfb if it["cfop"] == "BONIF" else cf
                n["natop"] = "VENDA DE MERCADORIA"
                pedido += rnd.randint(1, 4)
                n["pedido"] = pedido
                n["cliente"] = cliente
                cod, desc, boleto, parcelas, tpag = cliente["condicao"]
                n["condicao"] = f"{cod} - {desc}"
                n["parcelas"], n["tpag"] = (parcelas if (boleto or "LINK" in desc) else 0), tpag
                n["boleto"] = boleto
                if cliente["agenda"]:
                    n["infcpl"] = f"OC: P{rnd.choice(['BTA', 'BMO', 'BIP', 'GRU'])}{rnd.randint(100000, 999999)} PEDIDO {pedido}"
                if rnd.random() < 0.08:
                    n["mod_frete"] = "1"           # FOB: o cliente paga o frete
            elif tipo == "bonificacao":
                n["dest"] = cliente
                n["itens"] = itens_venda(cliente, False)[:3]
                for it in n["itens"]:
                    it["cfop"] = "5910" if cliente["uf"] == "SP" else "6910"
                n["natop"] = "REMESSA EM BONIFICACAO"
            elif tipo == "transferencia":
                n["dest"] = filial
                n["itens"] = itens_venda({"peso": 6}, False)
                for it in n["itens"]:
                    it["cfop"] = "5152"
                n["natop"] = "TRANSFERENCIA DE MERCADORIA"
            elif tipo == "exportacao":
                n["dest"] = rnd.choice(exterior)
                n["itens"] = itens_venda({"peso": 8}, False)
                for it in n["itens"]:
                    it["cfop"] = "7101"
                n["natop"] = "VENDA PARA O EXTERIOR"
                n["mod_frete"] = "1"
            else:
                n["dest"] = cliente
                n["itens"] = itens_venda(cliente, False)[:2]
                for it in n["itens"]:
                    it["cfop"] = "1202" if cliente["uf"] == "SP" else "2202"
                n["natop"] = "DEVOLUCAO DE VENDA"
                n["tp_nf"] = 0
            n["uf"] = n["dest"]["uf"]
            n["vprod"] = round(sum(i["total"] for i in n["itens"]), 2)
            n["vnf"] = n["vprod"]
            bonif = sum(i["total"] for i in n["itens"] if i["cfop"] in ("5910", "6910") and tipo == "venda")
            n["vnf_cobrado"] = round(n["vnf"] - bonif, 2)
            qtd_total = sum(i["qtd"] for i in n["itens"])
            n["volumes"] = max(1, math.ceil(qtd_total / rnd.choice([8, 10, 12])))
            if tipo in ("venda", "bonificacao"):
                modo, curta = transporte_para(n["dest"])
                n["transporte"], n["curta"] = modo, curta
                if modo == "terceira":
                    n["transp_nome"], n["transp_cnpj"], _ = TRANSPORTADORAS[curta]
                elif modo == "correios":
                    n["transp_nome"], n["transp_cnpj"] = CORREIOS_XML
                elif rnd.random() < 0.85:      # às vezes o XML sai sem transportadora (nosso carro)
                    n["transp_nome"], n["transp_cnpj"] = NOSSO_CARRO_XML
            elif tipo == "transferencia":
                n["transp_nome"], n["transp_cnpj"] = NOSSO_CARRO_XML
            n["chave"] = chave_nfe(numero, d)
            notas.append(n)
            numero += 1
    # cancelamentos (com refaturamento em parte deles)
    vendas = [n for n in notas if n["tipo"] == "venda" and (HOJE - n["data"]).days > 1]
    for n in rnd.sample(vendas, max(8, len(vendas) // 45)):
        n["cancelada"] = True
    return notas, buracos, inutilizadas


# ------------------------------------------------------------------ PDFs
def pdf_pedido(caminho, n):
    """PDF do pedido no layout que o leitor do sistema entende (posições das colunas da tabela de itens)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(caminho), pagesize=A4)
    altura = A4[1]

    def txt(x, top, s, tam=8):
        c.setFont("Helvetica", tam)
        c.drawString(x, altura - top - tam, s)

    cli = n["cliente"]
    data_ped = n["data_pedido"]
    linhas = [
        "NEXO OPS DISTRIBUIDORA LTDA",
        f"CNPJ: {fmt_cnpj(CNPJ_MATRIZ)} - IE: 336.000.111.222",
        f"Pedido N° {n['pedido']} Data: {data_ped:%d/%m/%Y}",
        f"Cliente : {cli['cnpj'][:8]} - {cli['nome']}",
        f"Cidade : {cli['cidade']}/{cli['uf']} CEP : {cli['cep'][:5]}-{cli['cep'][5:]}",
        f"CNPJ : {fmt_cnpj(cli['cnpj'])}",
        f"I.E. : {rnd.randint(100, 999)}.{rnd.randint(100, 999)}.{rnd.randint(100, 999)}.{rnd.randint(100, 999)}",
        f"Vendedor : {cli['vendedor']}",
        f"Forma de Pagamento : {n['condicao']}",
        "Transportadora : ( {} ) {}".format(n.get("cod_transp", ""), n.get("transp_pedido", "")),
    ]
    for i, l in enumerate(linhas):
        txt(31, 40 + i * 13, l, 10 if i == 0 else 8)
    top = 200
    for x, s in ((31.1, "Item"), (51.6, "Produto"), (124.1, "Descrição"), (295.0, "UM"), (313.5, "Qtd."),
                 (386.5, "Preço"), (453.1, "Total"), (507.4, "%"), (541.6, "%")):
        txt(x, top, s)
    y = top + 14
    for k, it in enumerate([i for i in n["itens"]], 1):
        txt(31.1, y, f"{k:02d}")
        txt(51.6, y, it["codigo"])
        txt(124.1, y, it["descricao"][:30], 7)
        txt(295.0, y, it["um"])
        txt(331.3, y, br(it["qtd"], 0))
        txt(386.5, y, br(it["preco"], 4))
        txt(453.1, y, br(it["total"]))
        txt(507.4, y, "18,0" if n["uf"] == "SP" else "12,0")
        txt(541.6, y, "0,0")
        y += 14
    y += 10
    txt(156.2, y, f"Valor Frete 0,00 Valor Produtos {br(n['vprod'])}")
    txt(156.2, y + 13, f"Valor Total ICM 0,00 Valor Total + IPI {br(n['vnf'])}")
    txt(20, y + 40, "Obs.: pedido de demonstração (dados fictícios)")
    c.save()


def pdf_texto(caminho, linhas, quando=None):
    import fitz

    doc = fitz.open()
    pag = doc.new_page(width=600, height=max(842, 40 + 12 * len(linhas)))
    for i, l in enumerate(linhas):
        pag.insert_text((24, 30 + i * 12), l, fontsize=8)
    Path(caminho).write_bytes(doc.tobytes())
    antigo(caminho, quando)


def jpg_canhoto(caminho, nf, cliente, quando):
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (900, 360), (246, 244, 236))
    d = ImageDraw.Draw(img)
    d.rectangle((20, 20, 880, 340), outline=(60, 60, 60), width=3)
    d.text((40, 40), f"RECEBEMOS DE NEXO OPS DISTRIBUIDORA LTDA OS PRODUTOS CONSTANTES DA NF-e {nf}", fill=(30, 30, 30))
    d.text((40, 80), f"DESTINATARIO: {cliente}", fill=(30, 30, 30))
    d.text((40, 120), f"DATA DE RECEBIMENTO: {quando:%d/%m/%Y}", fill=(30, 30, 30))
    d.line((40, 250, 520, 250), fill=(30, 30, 30), width=2)
    d.text((40, 260), "IDENTIFICACAO E ASSINATURA DO RECEBEDOR", fill=(30, 30, 30))
    pts = [(80 + i * 12, 220 + int(18 * math.sin(i / 2.2 + nf))) for i in range(30)]
    d.line(pts, fill=(20, 40, 120), width=3)               # "assinatura" (rabisco gerado)
    d.text((620, 80), "DEMONSTRACAO", fill=(180, 60, 60))
    img.save(caminho, "JPEG", quality=70)
    antigo(caminho, datetime.combine(quando, time(17, 0)))


# ------------------------------------------------------------------ arquivos da "rede"
def gravar_arquivos(notas, buracos, inutilizadas):
    for p in PASTAS.values():
        p.mkdir(parents=True, exist_ok=True)
    for n in notas:
        caminho = PASTAS["temp_bkp"] / f"XML {n['numero']:09d}.xml"
        caminho.write_bytes(xml_nfe(n))
        antigo(caminho, datetime.combine(n["data"], n["hora"]) + timedelta(minutes=3))
        if n["cancelada"]:
            quando = datetime.combine(n["data"], n["hora"]) + timedelta(hours=rnd.randint(1, 20))
            arq = PASTAS["canc"] / f"{n['chave']}-procEventoNFe.xml"
            arq.write_bytes(xml_cancelamento(n, quando))
            antigo(arq, quando)
    for numero, d in inutilizadas:
        arq = PASTAS["canc"] / f"INUT {numero:09d}.xml"
        arq.write_bytes(xml_inutilizacao(numero, numero, datetime.combine(d, time(18, 0))))
        antigo(arq, datetime.combine(d, time(18, 0)))
    # Pedidos em PDF dos últimos 40 dias (os mais antigos o sistema real também já tinha lido e guardado)
    for n in notas:
        if n["tipo"] != "venda" or (HOJE - n["data"]).days > 40:
            continue
        n["data_pedido"] = util_antes(n["data"], rnd.choice([0, 1, 1, 2, 3]))
        if n["transporte"] == "terceira" and rnd.random() < 0.5:
            n["transp_pedido"] = f"{n['transp_nome']}"
            n["cod_transp"] = f"{list(TRANSPORTADORAS).index(n['curta']) + 26:06d}"
        arq = PASTAS["pedidos"] / f"pedido_{n['pedido']}.pdf"
        pdf_pedido(arq, n)
        antigo(arq, datetime.combine(n["data_pedido"], time(9, 0)))
    # Boletos dos últimos 30 dias (alguns faltando: o painel Saúde dos dados mostra)
    for n in notas:
        if n["tipo"] == "venda" and n.get("boleto") and not n["cancelada"] and (HOJE - n["data"]).days <= 30:
            if rnd.random() < 0.93 or (HOJE - n["data"]).days > 20:
                nome = n["cliente"]["nome"].split(" - ")[0][:30].replace("/", "").strip()
                arq = PASTAS["boletos"] / f"{nome} NF {n['numero']} {n['parcelas']}B.pdf"
                pdf_texto(arq, [f"BOLETO DE DEMONSTRACAO - NF {n['numero']}", f"Sacado: {n['cliente']['nome']}",
                                f"Parcelas: {n['parcelas']}", "Documento sem valor (dados ficticios)"],
                          datetime.combine(n["data"], time(18, 0)))
    # Cartas de correção (troca de transportadora / volumes) em algumas notas recentes
    recentes = [n for n in notas if n["tipo"] == "venda" and n["transporte"] == "terceira" and not n["cancelada"]
                and 5 < (HOJE - n["data"]).days < 120]
    for n in rnd.sample(recentes, min(14, len(recentes))):
        novo = rnd.choice([t for t in TRANSPORTADORAS if t != n["curta"] and n["uf"] in TRANSPORTADORAS[t][2]]
                          or [n["curta"]])
        razao, cnpj, _ = TRANSPORTADORAS[novo]
        if rnd.random() < 0.6:
            correcao = f"TRANSPORTADORA CORRETA: {razao} {fmt_cnpj(cnpj)} RUA DA DEMONSTRACAO, 10 - CEP 07000-000"
        else:
            correcao = f"QUANTIDADE DE VOLUME CORRETO: {n['volumes'] + rnd.randint(1, 4)} CAIXAS"
        quando = datetime.combine(n["data"], n["hora"]) + timedelta(hours=3)
        linhas = ["Carta de Correção Eletrônica", "Nota Fiscal Eletrônica", "Chave de Acesso", n["chave"],
                  "Orgão Ambiente Data/Hora do Evento", f"35 Produção {quando:%d/%m/%Y %H:%M:%S}-03:00",
                  "Evento Descrição do evento Sequência do evento Versão do evento", "110110 Carta de Correcao 1 1.00",
                  "Status Protocolo Data/Hora do registro",
                  f"135 - Evento registrado e vinculado a NF-e 1352{n['numero']:011d} {quando:%d/%m/%Y %H:%M:%S}-03:00",
                  "Condição de Uso", "A Carta de Correcao e disciplinada ...", "Correção", correcao]
        pdf_texto(PASTAS["cce"] / f"CCE {n['numero']:09d}.pdf", linhas, quando)


def gravar_fitora(clientes_filial):
    """DANFEs em PDF da filial Fitora (lidas pelo painel Fitora), no layout do ERP."""
    lojas = ["MOEMA", "PERDIZES", "IPIRANGA", "BUTANTA", "SANTO AMARO", "VILA OLIMPIA", "ACLIMACAO", "ALPHAVILLE"]
    influencers = ["ANA EXEMPLO", "PEDRO FICTICIO", "LIA DEMONSTRACAO", "RUI MODELO", "TAIS AMOSTRA"]
    numero = 34_001
    for d in dias_uteis(HOJE - timedelta(days=365), HOJE):
        for _ in range(rnd.choice([0, 0, 1, 1, 1, 2])):
            numero += 1
            hora = time(rnd.randint(9, 17), rnd.randint(0, 59))
            if rnd.random() < 0.8:
                loja = rnd.choice(lojas)
                idx = lojas.index(loja) + 1
                nome, doc = f"RFL COMERCIO DE SUPLEMENTOS LTDA - {loja}", fmt_cnpj(dv_cnpj(f"41555666{idx:04d}"))
                natureza, cfop, info = "VENDA DE MERCADORIA", "5102", f"FITORA - LOJA {loja}"
            else:
                pessoa = rnd.choice(influencers)
                nome, doc = pessoa, f"{rnd.randint(100, 999)}.{rnd.randint(100, 999)}.{rnd.randint(100, 999)}-00"
                natureza, cfop = "REMESSA EM BONIFICACAO, DOACAO OU BRINDE", "5910"
                info = f"FITORA MARKETING - {pessoa} INFLUENCER"
            itens = rnd.sample(PRODUTOS, rnd.randint(1, 4))
            linhas_itens, total = [], 0.0
            for cod, desc, ncm, preco, um in itens:
                q = rnd.randint(2, 30)
                v = round(q * preco, 2)
                total += v
                linhas_itens += [cod[:8], desc[:20], ncm, "020", cfop, um, br(q, 4), br(preco, 4), br(v), "0,00",
                                 br(preco, 4), br(v), br(v * 0.66), "0,00", br(v * 0.12), "0,00", "0,00", "18.00%",
                                 "0.00%", cod[8:], desc[20:] or " ", "- - - - - - - - - - - -"]
            ch = chave_nfe(numero, d, CNPJ_FILIAL)
            linhas = ["DANFE", f"N. {numero:09d}", "SÉRIE 1", " ".join(ch[i:i + 4] for i in range(0, 44, 4)),
                      "CHAVE DE ACESSO DA NF-E", "NATUREZA DA OPERAÇÃO", natureza, "PROTOCOLO DE AUTORIZAÇÃO DE USO",
                      f"1352{numero:011d} {d:%d/%m/%Y} {hora:%H:%M}:00-03:00", "NOME/RAZÃO SOCIAL", nome, "CNPJ/CPF",
                      doc, "MUNICIPIO", "SAO PAULO", "FONE/FAX", "UF", "SP", "DATA DE EMISSÃO", f"{d:%d/%m/%Y}     ",
                      "VALOR TOTAL DOS PRODUTOS", f"              {br(total)}", "VALOR DO FRETE", "0,00", "DESCONTO",
                      "0,00", "VALOR TOTAL DA NOTA", f"              {br(total)}", "INFORMAÇÕES COMPLEMENTARES", info,
                      "RESERVADO AO FISCO", "DADOS DO PRODUTO / SERVIÇO", "COD. PROD", "DESCR PROD", "NCM/SH", "CST",
                      "CFOP", "UN", "QUANT.", "ALIQUOTA"] + linhas_itens
            pdf_texto(PASTAS["fitora"] / f"NF {numero}.pdf", linhas, datetime.combine(d, time(18, 30)))


# ------------------------------------------------------------------ planilhas
def planilha_transportadoras():
    """FRETES ESTADOS X TRANSP.xlsx: quem atende cada estado (pela cor da célula) e as medidas das caixas."""
    import openpyxl
    from openpyxl.styles import PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ESTADOS X TRANSPORTADORAS"
    nomes = list(TRANSPORTADORAS) + ["PAMPA"]          # PAMPA: desativada (coluna oculta)
    ws.append(["REGIÃO", "ESTADOS", "SIGLA", *nomes])
    verde, amarelo = PatternFill("solid", fgColor="FF92D050"), PatternFill("solid", fgColor="FFFFE699")
    for uf in sorted(REGIAO, key=lambda u: (REGIAO[u], u)):
        ws.append([REGIAO[uf], uf, uf] + [""] * len(nomes))
        r = ws.max_row
        for i, t in enumerate(nomes, 4):
            ufs = TRANSPORTADORAS[t][2] if t in TRANSPORTADORAS else {"SP", "PR", "SC", "RS"}
            if uf in ufs:
                ws.cell(r, i).fill = amarelo if (t == "JATOBA" and REGIAO[uf] == "NORTE") else verde
    ws.append([])
    ws.append(["LEGENDA"])
    ws.append(["", "Atende"])
    ws.cell(ws.max_row, 1).fill = verde
    ws.append(["", "Atende com restrição (consultar prazo)"])
    ws.cell(ws.max_row, 1).fill = amarelo
    ws.column_dimensions[openpyxl.utils.get_column_letter(3 + len(nomes))].hidden = True
    cx = wb.create_sheet("MEDIDA CAIXAS")
    cx.append(["CAIXA", "ALTURA", "LARGURA", "COMPRIMENTO"])
    for nome, med in [("CX 1", (0.20, 0.30, 0.40)), ("CX 2", (0.25, 0.35, 0.45)), ("CX 3", (0.30, 0.40, 0.50)),
                      ("CX 4", (0.35, 0.45, 0.55)), ("CX 4R", (0.30, 0.45, 0.60)), ("CX 10", (0.50, 0.60, 0.70))]:
        cx.append([nome, *med])
    caminho = PASTAS["consulta"] / "FRETES ESTADOS X TRANSP.xlsx"
    wb.save(caminho)


MESES = ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"]


def frete_de(n, transportadora):
    base = {"KRONOS": 0.050, "GAIVOTA": 0.058, "MISTRAL": 0.047, "TEX": 0.055, "JATOBA": 0.070, "RODOMAX": 0.052,
            "ROTAX": 0.080}[transportadora]
    longe = 1.0 if n["uf"] == "SP" else (1.25 if REGIAO[n["uf"]] in ("SUL", "SUDESTE") else 1.6)
    return round(max(95.0, n["vnf"] * base * longe * rnd.uniform(0.85, 1.2) + 9 * n["volumes"]), 2)


def planilha_fretes(notas):
    """FRETES MENSAIS - <ano>.xlsx (abas Fretes e historico_cotacoes), como a planilha que o faturamento mantém.

    As NFs dos últimos dias ficam de FORA de propósito: são as linhas que a página "Atualizar planilha" propõe."""
    import openpyxl
    from openpyxl.worksheet.table import Table, TableStyleInfo

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Fretes"
    colunas = ["Pedido", "DATA", "MÊS", "ANO", "CLIENTE", "CIDADE", "UF", "CEP", "REGIAO", "NF", "VALOR DA NF",
               "QTDE VOLUME", "VALOR DO FRETE", "TRANSPORTADORA", "TIPO FRETE"]
    ws.append(colunas)
    hist = wb.create_sheet("historico_cotacoes")
    hist.append(["Pedido", "Cliente", "Transportadora", "Valor Frete", "Prazo", "Escolhida"])
    limite = util_antes(HOJE, 4)
    for n in notas:
        if n["tipo"] != "venda" or n["transporte"] != "terceira" or n["cancelada"] or n["data"] > limite:
            continue
        cotadas = [n["curta"]] + rnd.sample([t for t in TRANSPORTADORAS if t != n["curta"]
                                             and n["uf"] in TRANSPORTADORAS[t][2]], k=0)
        outras = [t for t in TRANSPORTADORAS if t != n["curta"] and n["uf"] in TRANSPORTADORAS[t][2]]
        cotadas += rnd.sample(outras, k=min(len(outras), rnd.randint(1, 3)))
        valores = {t: frete_de(n, t) for t in cotadas}
        escolhida = n["curta"]
        valores[escolhida] = min(valores.values()) if rnd.random() < 0.8 else valores[escolhida]
        frete = valores[escolhida] if n["mod_frete"] == "0" else None
        ws.append([n["pedido"], datetime.combine(n["data"], time()), MESES[n["data"].month - 1], n["data"].year,
                   n["cliente"]["nome"], n["cliente"]["cidade"], n["uf"], n["cliente"]["cep"], REGIAO[n["uf"]],
                   n["numero"], n["vnf_cobrado"], n["volumes"], frete, escolhida,
                   "CIF" if n["mod_frete"] == "0" else "FOB"])
        ws.cell(ws.max_row, 2).number_format = "dd/mm/yyyy"
        if n["mod_frete"] == "0":
            for t in cotadas:
                prazo = rnd.randint(2, 6) + (0 if n["uf"] == "SP" else rnd.randint(2, 8))
                hist.append([n["pedido"], n["cliente"]["nome"], t, valores[t], prazo, "Sim" if t == escolhida else "Não"])
    for aba, nome in ((ws, "Base"), (hist, "historico_cotacoes")):
        ref = f"A1:{openpyxl.utils.get_column_letter(aba.max_column)}{aba.max_row}"
        tabela = Table(displayName=nome, ref=ref)
        tabela.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        aba.add_table(tabela)
    wb.save(PASTAS["consulta"] / f"FRETES MENSAIS - {ANO}.xlsx")


def planilha_estoque():
    """Planilha do estoque (aba Base com rua/prédio/nível e aba PRODUTOS 2.0) para o mapa 3D do portal."""
    import openpyxl

    ESTOQUE_PLANILHA.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Base"
    ws.append(["BASE DO ESTOQUE (DEMONSTRAÇÃO)"])
    ws.append(["Rua", "Prédio", "Nível", "Qtde", "Categoria", "Código Barras", "Produto", "Sabor/Cor", "Validade", "LOTE",
               "Marca", "CD", "ID", "Fornecedor", "Status"])
    categorias = {"UN": "POTE", "CX": "CAIXA"}
    for rua in range(1, 7):
        for predio in range(1, 33):
            for nivel in range(1, 6):
                if rnd.random() < 0.22:
                    ws.append([rua, predio, nivel, None, None, None, None, None, None, None, None,
                               int(f"{rua}{predio:02d}{nivel}"), None, None, None])
                    continue
                for _ in range(rnd.choices([1, 2, 3, 4], [60, 25, 10, 5])[0]):
                    cod, desc, ncm, preco, um = rnd.choice(PRODUTOS)
                    sabor = desc.split()[-1] if desc.split()[-1] in ("BAUNILHA", "CHOCOLATE", "LIMAO", "MORANGO",
                                                                    "COOKIES", "AMENDOIM", "FRUTAS") else "NATURAL"
                    venc = HOJE + timedelta(days=rnd.randint(-40, 700))
                    ws.append([rua, predio, nivel, rnd.randint(6, 240), categorias[um], f"789{rnd.randint(10**9, 10**10 - 1)}",
                               desc, sabor, datetime(venc.year, venc.month, 1), f"L{rnd.randint(1000, 9999)}",
                               MARCAS[cod[4:7]], int(f"{rua}{predio:02d}{nivel}"), cod, "FORNECEDOR DEMO",
                               "OK" if rnd.random() < 0.95 else "AVARIA"])
    cat = wb.create_sheet("PRODUTOS 2.0")
    cat.append(["PRODUTOS"])
    cat.append(["ID NOVO", "ID ANTIGO", "CODIGO DE BARRAS", "DESCRIÇÃO", "SABOR/COR", "FABRICANTE", "CATEGORIA"])
    for i, (cod, desc, ncm, preco, um) in enumerate(PRODUTOS, 1):
        cat.append([cod, str(i), "", desc, "", MARCAS[cod[4:7]], categorias[um]])
    wb.save(ESTOQUE_PLANILHA)


# ------------------------------------------------------------------ bancos (pelas funções do sistema)
NOMES_MES = ["JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO",
             "NOVEMBRO", "DEZEMBRO"]
STATUS_COBRANCA = ["", "", "ENVIADO E-MAIL", "AGUARDANDO RETORNO", "CLIENTE DIZ PAGAR ATÉ {d}", "IRÁ PAGAR VIA PIX {d}",
                   "PAGA COM ATRASO"]
STATUS_PROTESTO = ["AGUARDANDO RETORNO", "IRÁ FAZER ACORDO AGUARDANDO PROTESTAR", "AGUARDANDO PROTESTAR PARA ENVIAR AO "
                   "ADVOGADO", "PROTESTADO", "MONTANDO O PROCESSO", "DOCUMENTOS FINALIZADOS", "CONFISSÃO DE DÍVIDA",
                   "PAGA EM CARTÓRIO"]


def _planilha(caminho, abas):
    """abas: {nome: (cabeçalho, linhas)}. Grava com openpyxl (as planilhas reais são do Excel; aqui só os dados)."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for nome, (cab, linhas) in abas.items():
        ws = wb.create_sheet(nome)
        ws.append(cab)
        for linha in linhas:
            ws.append(list(linha))
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)
    antigo(caminho, AGORA - timedelta(hours=1))


def planilhas_financeiro(notas):
    """Planilhas do financeiro (páginas Financeiro e Cobrança do dia), no formato das reais e com dados fictícios:
    cobrança diária do mês, vencidos e protestados, títulos liquidados, entradas à vista e pagamentos por link.
    Usa um sorteio próprio para não mudar os outros dados da demo."""
    r = random.Random(77)
    representante = lambda n: n["cliente"]["vendedor"].split(") ", 1)[-1]   # noqa: E731
    vendas = [n for n in notas if n["tipo"] == "venda" and not n["cancelada"]]
    liquidados, vencidos, protestados = [], [], []
    ontem = util_antes(HOJE, 1)
    for n in vendas:
        if not n.get("boleto") or not n["parcelas"]:
            continue
        valor_p = round(n["vnf_cobrado"] / n["parcelas"], 2)
        for k in range(1, n["parcelas"] + 1):
            venc = n["data"] + timedelta(days=28 * k)
            if venc >= HOJE:
                continue                                     # a vencer: vem das parcelas do XML
            atraso = (HOJE - venc).days
            sorte = r.random()
            sn = f"{n['numero']}{k}"
            base = [n["dest"]["nome"], venc, valor_p, sn]
            if sorte < (0.9 if atraso > 20 else 0.8):        # pago: baixa no vencimento ou poucos dias depois
                baixa = min(venc + timedelta(days=r.choice([0, 0, 0, 1, 2, 3, 7, 15])), ontem)
                sit = "LC" if r.random() < 0.01 else ("B" if r.random() < 0.02 else "L")
                liquidados.append([n["dest"]["nome"], venc, baixa, valor_p, sn, sit, "SIMPLES", "", "CONTA 072"])
            elif atraso > 75 and r.random() < 0.6:           # antigo: cartório, protesto, advogado
                protestados.append(base + ["PROTESTADO", representante(n), r.choice(STATUS_PROTESTO), "CONTA 072"])
            else:
                st = r.choice(STATUS_COBRANCA).format(d=util_depois(HOJE, r.randint(-2, 4)).strftime("%d/%m"))
                obs = "TIT CARTORIO" if atraso > 45 and r.random() < 0.3 else "VENCIDO"
                vencidos.append(base + [obs, representante(n), st, "CONTA 072"])
    cab_cob = ["Pagador", "Vencimento", "Valor(R$)", "Seu Número", "Observação", "Representante", "Retorno / Status",
               "Conta"]
    vencidos.sort(key=lambda x: x[1])
    pasta_cob = REDE / "COBRANÇA" / "COBRANÇA DIÁRIA"
    # uma aba por dia útil do mês até hoje (a lista cresce com os vencidos de cada dia)
    dias = [d for d in dias_uteis(HOJE.replace(day=1), HOJE)] or [HOJE]
    abas = {f"{d.day:02d}": (cab_cob, [v for v in vencidos if v[1] < d]) for d in dias}
    _planilha(pasta_cob / f"COBRANÇA DIÁRIA {NOMES_MES[HOJE.month - 1]} {ANO}.xlsx", abas)
    _planilha(pasta_cob / f"TÍTULOS VENCIDOS E PROTESTADOS {ANO}.xlsx",
              {"COBRANCA DIARIA BANCO ATIVO": (cab_cob, vencidos), "PROTESTADO": (cab_cob, protestados)})
    # arquivo do banco (HTML com extensão .xls, como o banco entrega): a lista do dia da página Cobrança do dia
    celulas = "".join(
        f"<tr><td>{v[0]}</td><td>{v[1]:%d/%m/%Y}</td><td>{br(v[2])}</td><td>{r.choice(['109', '157'])}</td>"
        f"<td>{r.randint(10_000_000, 99_999_999)}</td><td>{v[3]}</td><td>{v[4]}</td><td>{r.choice(['SIM', 'NAO'])}</td></tr>"
        for v in vencidos)
    arq_banco = pasta_cob / "VENCIDOS BANCO.xls"
    arq_banco.write_text("<!DOCTYPE html><html><body><table><tr><th>Pagador</th><th>Vencimento</th><th>Valor(R$)</th>"
                         "<th>Carteira</th><th>Nosso Número</th><th>Seu Número</th><th>Observação</th><th>DDA</th></tr>"
                         + celulas + "</table></body></html>", encoding="utf-8")
    antigo(arq_banco, AGORA - timedelta(hours=2))
    _planilha(REC / f"TÍTULOS LIQUIDADOS {ANO}.xlsx",
              {"LIQUIDADOS": (["Cliente", "Venc", "Baixa", "Valor", "NFE", "Situação", "Tipo de cobrança", "Status",
                               "Conta"], sorted(liquidados, key=lambda x: x[2]))})
    # à vista e link: pagos no dia da nota; as duas últimas de cada ficam sem lançamento (aviso de conferência)
    meses = {}
    avista = sorted((n for n in vendas if n["condicao"].startswith(("002", "088"))), key=lambda n: n["data"])
    for n in avista[:-2]:
        pago = n["data"] - timedelta(days=r.choice([0, 0, 1]))
        meses.setdefault(NOMES_MES[pago.month - 1], []).append(
            [pago, n["dest"]["nome"], n["pedido"], n["vnf"], n["numero"], representante(n)])
    _planilha(REC / f"Entradas a vista BANCO {ANO}.xlsx",
              {m: (["Data", "Cliente", "Pedido", "Valor", "NFE", "Vendedor"], linhas) for m, linhas in meses.items()})
    meses = {}
    link = sorted((n for n in vendas if "LINK" in n["condicao"]), key=lambda n: n["data"])
    for n in link[:-2]:
        meses.setdefault(NOMES_MES[n["data"].month - 1], []).append(
            [n["data"], n["dest"]["nome"], n["pedido"], n["numero"], n["vnf"], r.choice(["REDE", "REDE", "CIELO"])])
    _planilha(REC / "Pagamentos Via Link Cartão.xlsx",
              {m: (["PAGO DATA", "CLIENTE", "PEDIDO", "NOTA FISCAL", "VALOR", "REDE/CIELO"], linhas)
               for m, linhas in meses.items()})
    cielo = [[linha[1], linha[0], linha[2], linha[4], f"{r.choice([1, 2, 3])}X"]
             for linhas in meses.values() for linha in linhas if linha[5] == "CIELO"]
    _planilha(REC / "Pagamentos Via Link Cielo.xlsx",
              {"PAGAMENTOS": (["Cliente", "Data de pag", "Pedido", "Valor", "Parcelas"], cielo)})
    print(f"Planilhas do financeiro: {len(vencidos)} vencidos, {len(protestados)} protestados, "
          f"{len(liquidados)} liquidados, {len(avista)} à vista, {len(link)} por link")


def importar_faturamento():
    """Roda a importação do próprio analise_faturamento (a mesma do botão Atualizar)."""
    env = dict(os.environ, PYTHONUTF8="1", DEMO_REDE=str(DEMO / "rede"), CR_SEM_LOGIN="1")
    r = subprocess.run([sys.executable, "-m", "scripts.importar_incremental", "--origem", "demonstracao"],
                       cwd=RAIZ / "analise_faturamento", env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    print((r.stdout or "").strip()[-1500:])
    if r.returncode:
        print(r.stderr[-3000:])
        raise SystemExit("A importação dos XMLs falhou.")


def _caminhos_python():
    for p in (RAIZ / "analise_faturamento", RAIZ / "frete_analytics" / "src", RAIZ / "portal"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def dados_faturamento(notas):
    """O que no dia a dia é colado/digitado no Faturar e na Separação: fila de pedidos e caixas da separação."""
    from dashboard.utils import fila_pedidos, liberacoes, separacao
    from dashboard.utils.db import get_connection

    abertos = []
    with get_connection(DB_FATURAMENTO) as conn:
        recentes = [n for n in notas if n["tipo"] == "venda" and (HOJE - n["data"]).days <= 12 and n.get("data_pedido")]
        for n in recentes:
            envio = "NOSSO CARRO" if n["transporte"] == "proprio" else (
                "CORREIOS" if n["transporte"] == "correios" else "TRANSPORTADORA")
            fila_pedidos.adicionar(conn, [{"numero": n["pedido"], "ordem": f"{n['pedido'] % 10000:06d}",
                                           "tipo_envio": None}])
            inicio = datetime.combine(n["data"], time(8, 0)) + timedelta(minutes=rnd.randint(0, 200))
            fim = inicio + timedelta(minutes=rnd.randint(8, 45))
            if fim > AGORA:
                continue
            caixas = [(max(1, n["volumes"] - 1), rnd.choice(CAIXAS[:4]))] + ([(1, "CX 2")] if n["volumes"] > 1 else [])
            separacao.registrar_caixas(conn, n["pedido"], caixas, n["volumes"], "logistica.demo", agora=fim,
                                       separador=rnd.choice(SEPARADORES), envio=envio)
            separacao.registrar_separacao(conn, [n["pedido"]], inicio, fim, entregue=True, por="logistica.demo",
                                          agora=fim + timedelta(minutes=rnd.randint(1, 20)))
        # pedidos liberados que ainda não viraram NF (aparecem como "aguardando" e alguns parados há dias)
        cli = [c for c in CLIENTES if not c["agenda"]]
        numero = max(n["pedido"] for n in notas if n["pedido"]) + 10
        for k in range(14):
            numero += rnd.randint(1, 3)
            c = rnd.choice(cli)
            itens = itens_venda(c, False)
            for it in itens:
                it["cfop"] = "5102"
            vprod = round(sum(i["total"] for i in itens), 2)
            dia = util_antes(HOJE, rnd.choice([0, 0, 0, 1, 1, 2, 6]))
            p = {"pedido": numero, "cliente": c, "itens": itens, "vprod": vprod, "vnf": vprod, "uf": c["uf"],
                 "condicao": f"{c['condicao'][0]} - {c['condicao'][1]}", "data_pedido": dia}
            arq = PASTAS["pedidos"] / f"pedido_{numero}.pdf"
            pdf_pedido(arq, p)
            antigo(arq, datetime.combine(dia, time(9, 30)))
            fila_pedidos.adicionar(conn, [{"numero": numero, "ordem": f"{numero % 10000:06d}", "tipo_envio": None}])
            conn.execute("UPDATE fila_pedidos SET adicionado_em = ? WHERE numero = ?",
                         (datetime.combine(dia, time(9, 15)).isoformat(timespec="seconds"), numero))
            if k < 9 and dia < HOJE:
                ini = datetime.combine(dia, time(10, 0)) + timedelta(minutes=rnd.randint(0, 300))
                separacao.registrar_caixas(conn, numero, [(rnd.randint(1, 6), "CX 3")], None, "logistica.demo",
                                           agora=ini, separador=rnd.choice(SEPARADORES),
                                           envio=rnd.choice(["NOSSO CARRO", "TRANSPORTADORA"]))
                separacao.registrar_separacao(conn, [numero], ini, ini + timedelta(minutes=25), entregue=True,
                                              por="logistica.demo", agora=ini + timedelta(minutes=30))
            # 17/12: liberação pelo portal (página Liberação de pedidos); os já separados com o ciente da logística
            liberacoes.liberar(conn, [numero], "B2B", "entregar até sexta" if k == 12 else "", urgente=(k == 13),
                               por="faturamento.demo", agora=datetime.combine(dia, time(9, 10)))
            if k < 9 and dia < HOJE:
                liberacoes.dar_ciente(conn, [numero], por="logistica.demo")
            abertos.append(p)
        conn.commit()
    # a importação lê os PDFs dos pedidos novos
    importar_faturamento()
    painel_inicio()
    return abertos


def painel_inicio():
    """17/12: retrato da tela inicial do portal ("centro de comando"), o mesmo que a importação automática grava."""
    env = dict(os.environ, PYTHONUTF8="1", DEMO_REDE=str(DEMO / "rede"), CR_SEM_LOGIN="1")
    r = subprocess.run([sys.executable, "-m", "scripts.painel_inicio"], cwd=RAIZ / "analise_faturamento", env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        print("Retrato da tela inicial não gravado:", (r.stderr or "")[-800:])


PAINEL_EXEMPLO = RAIZ / "demo" / "painel_inicio_exemplo.json"
PAINEL_INICIO = RAIZ / "analise_faturamento" / "data" / "painel_inicio.json"


def painel_inicio_exemplo():
    """17/12: portal publicado sozinho (Render, --so-portal) não tem o banco do faturamento para montar a tela inicial.
    Usa o retrato fictício guardado em demo/, com todas as datas andadas até hoje (a forma do mês continua a mesma)."""
    import json
    import re

    if PAINEL_INICIO.exists() or not PAINEL_EXEMPLO.exists():
        return
    d = json.loads(PAINEL_EXEMPLO.read_text(encoding="utf-8"))
    passo = HOJE - date.fromisoformat(d["dia"])
    data_re = re.compile(r"\d{4}-\d{2}-\d{2}")

    def andar(v):
        if isinstance(v, dict):
            return {andar(k): andar(x) for k, x in v.items()}
        if isinstance(v, list):
            return [andar(x) for x in v]
        if isinstance(v, str):
            return data_re.sub(lambda m: (date.fromisoformat(m.group()) + passo).isoformat(), v)
        return v

    d = andar(d)
    anterior = HOJE.replace(day=1) - timedelta(days=1)
    d["numeros"]["mes_anterior"] = f"{anterior:%Y-%m}"
    d["gerado_em"] = AGORA.isoformat(timespec="seconds")
    if isinstance(d.get("atualizacao"), dict):
        d["atualizacao"].update(ultima_ok=d["gerado_em"], minutos_desde_ok=0, alerta=None)
    PAINEL_INICIO.parent.mkdir(parents=True, exist_ok=True)
    PAINEL_INICIO.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def notas_devolucao_cliente(notas):
    """17/12: NF-e de devolução emitidas pelos CLIENTES (página Devoluções > Notas de devolução do cliente): uma total
    e uma parcial, cada uma apontando (refNFe) para uma venda fictícia. Nenhuma tem tratamento registrado."""
    r = random.Random(91)
    vendas = [n for n in notas if n["tipo"] == "venda" and not n["cancelada"] and n["dest"].get("cnpj")
              and 20 <= (HOJE - n["data"]).days <= 60 and len(n["itens"]) >= 2]
    PASTAS["devolucoes"].mkdir(parents=True, exist_ok=True)
    for k, n in enumerate(r.sample(vendas, 2)):
        itens = n["itens"] if k == 0 else n["itens"][:1]          # 1ª total, 2ª parcial
        numero, dia = 4100 + r.randint(1, 800), util_depois(n["data"], r.randint(8, 15))
        cnpj = n["dest"]["cnpj"]
        ch = chave_nfe(numero, dia, cnpj)
        cfop = "5202" if n["uf"] == "SP" else "6202"
        det = "".join(
            f'<det nItem="{i}"><prod><cProd>{it["codigo"]}</cProd><xProd>{it["descricao"]}</xProd><CFOP>{cfop}</CFOP>'
            f'<qCom>{it["qtd"]:.4f}</qCom><vProd>{it["total"]:.2f}</vProd></prod></det>' for i, it in enumerate(itens, 1))
        total = round(sum(it["total"] for it in itens), 2)
        emi = f"{dia:%Y-%m-%d}T10:30:00-03:00"
        xml = (f'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="{NS}" versao="4.00"><NFe xmlns="{NS}">'
               f'<infNFe Id="NFe{ch}" versao="4.00"><ide><natOp>DEVOLUCAO DE MERCADORIA</natOp><serie>1</serie>'
               f'<nNF>{numero}</nNF><dhEmi>{emi}</dhEmi><tpNF>1</tpNF><finNFe>4</finNFe>'
               f'<NFref><refNFe>{n["chave"]}</refNFe></NFref></ide>'
               f'<emit><CNPJ>{cnpj}</CNPJ><xNome>{n["dest"]["nome"]}</xNome></emit>'
               f'<dest><CNPJ>{CNPJ_MATRIZ}</CNPJ><xNome>NEXO OPS DISTRIBUIDORA LTDA</xNome></dest>{det}'
               f'<total><ICMSTot><vProd>{total:.2f}</vProd><vNF>{total:.2f}</vNF></ICMSTot></total></infNFe></NFe>'
               f'<protNFe versao="4.00"><infProt><chNFe>{ch}</chNFe><cStat>100</cStat></infProt></protNFe></nfeProc>')
        arq = PASTAS["devolucoes"] / f"NFD {numero} - REF. NFE {n['numero']}.xml"
        arq.write_text(xml, encoding="utf-8")
        antigo(arq, datetime.combine(dia, time(11, 0)))


def dados_fretes(notas, abertos):
    """Cotações, romaneios, saídas, canhotos, agendamentos e ocorrências (banco do Frete Analytics)."""
    from cotacao import agendamentos, ocorrencias, registro, romaneio

    DB_COTACOES.parent.mkdir(parents=True, exist_ok=True)
    conn = registro.conectar(DB_COTACOES)
    conn_r = romaneio.conectar(DB_COTACOES)
    conn_a = agendamentos.conectar(DB_COTACOES)
    conn_o = ocorrencias.conectar(DB_COTACOES)

    def quando(d, h=10, m=0):
        return datetime.combine(d, time(h, m)).isoformat(timespec="seconds")

    # ---- cotações dos últimos 35 dias (a escolhida sai da NF; quem não respondeu fica registrado)
    for n in notas:
        if n["tipo"] != "venda" or n["transporte"] != "terceira" or (HOJE - n["data"]).days > 35 or n["mod_frete"] != "0":
            continue
        outras = [t for t in TRANSPORTADORAS if t != n["curta"] and n["uf"] in TRANSPORTADORAS[t][2]]
        cotadas = [n["curta"]] + rnd.sample(outras, k=min(len(outras), rnd.randint(1, 3)))
        registro.registrar_cotacao(conn, n["pedido"], cotadas, ordem=f"{n['pedido'] % 10000:06d}",
                                   tipo_envio="TRANSPORTADORA", cidade=n["cliente"]["cidade"], uf=n["uf"],
                                   volumes=n["volumes"], peso_kg=n["volumes"] * 9, valor_pedido=n["vnf"])
        for t in cotadas:
            if t != n["curta"] and rnd.random() < 0.18:
                registro.anotar(conn, n["pedido"], t, registro.SEM_RESPOSTA)
            else:
                registro.anotar(conn, n["pedido"], t, registro.RESPONDEU, frete_de(n, t),
                                rnd.randint(2, 6) + (0 if n["uf"] == "SP" else rnd.randint(2, 8)))
        criada = datetime.combine(n.get("data_pedido", n["data"]), time(9, 0)) + timedelta(minutes=rnd.randint(0, 300))
        conn.execute("UPDATE cotacoes SET criada_em = ? WHERE pedido = ?", (criada.isoformat(timespec="seconds"),
                                                                            n["pedido"]))
        conn.execute("UPDATE propostas SET atualizada_em = ? WHERE pedido = ?",
                     ((criada + timedelta(minutes=rnd.randint(20, 180))).isoformat(timespec="seconds"), n["pedido"]))
    # cotações em aberto (pedidos sem NF): algumas sem resposta há mais de 2 h (aparecem com o relógio)
    for p in abertos[:8]:
        if p["uf"] == "SP" and rnd.random() < 0.5:
            continue
        opcoes = [t for t in TRANSPORTADORAS if p["uf"] in TRANSPORTADORAS[t][2]]
        cotadas = rnd.sample(opcoes, k=min(len(opcoes), 3))
        registro.registrar_cotacao(conn, p["pedido"], cotadas, tipo_envio="TRANSPORTADORA", cidade=p["cliente"]["cidade"],
                                   uf=p["uf"], volumes=rnd.randint(2, 12), valor_pedido=p["vnf"])
        for t in cotadas[:rnd.randint(0, 2)]:
            registro.anotar(conn, p["pedido"], t, registro.RESPONDEU, round(p["vnf"] * 0.06 + 40, 2), rnd.randint(3, 9))
        criada = AGORA - timedelta(hours=rnd.choice([1, 3, 5, 26]))
        conn.execute("UPDATE cotacoes SET criada_em = ? WHERE pedido = ?", (criada.isoformat(timespec="seconds"),
                                                                            p["pedido"]))
        conn.execute("UPDATE propostas SET atualizada_em = ? WHERE pedido = ? AND situacao = 'aguardando'",
                     (criada.isoformat(timespec="seconds"), p["pedido"]))
    conn.commit()

    # ---- romaneios dos últimos 15 dias úteis: um por transportadora por dia, nosso carro com motorista e veículo
    import pandas as pd
    veiculos = {r["nome"]: r["id"] for r in conn_r.execute("SELECT id, nome FROM veiculos")}
    if veiculos:
        conn_r.execute("UPDATE veiculos SET placa = 'DEM' || printf('%04d', id * 1371 % 10000)")
    motoristas = {r["nome"]: r["id"] for r in conn_r.execute("SELECT id, nome FROM motoristas")}
    dias = [d for d in dias_uteis(util_antes(HOJE, 15), util_antes(HOJE, 1))]
    PASTAS["romaneios"].mkdir(parents=True, exist_ok=True)
    seq = 0
    for d in dias:
        do_dia = [n for n in notas if n["data"] == d and n["tipo"] == "venda" and not n["cancelada"]
                  and n["mod_frete"] == "0"]
        grupos = {}
        for n in do_dia:
            chave = {"proprio": "NOSSO CARRO", "correios": "CORREIOS"}.get(n["transporte"], n["curta"])
            grupos.setdefault(chave, []).append(n)
        for transp, ns in grupos.items():
            seq += 1
            arquivo = PASTAS["romaneios"] / f"ROMANEIO {transp} {d:%d-%m-%Y}.docx"
            _docx_romaneio(arquivo, transp, d, ns)
            tabela = pd.DataFrame({"NF": [n["numero"] for n in ns], "PEDIDO": [n["pedido"] for n in ns],
                                   "VOLUMES": [n["volumes"] for n in ns]})
            vid = mid = None
            if transp == "NOSSO CARRO":
                vid = veiculos.get(rnd.choice(["DOBLO", "CAMINHÃO MENOR", "VAN"]))
                mid = motoristas.get(rnd.choice(MOTORISTAS))
            rid = romaneio.registrar(conn_r, transp, "" if transp in ("NOSSO CARRO", "CORREIOS") else f"{transp[:3]} {seq}",
                                     d, arquivo, "rede", tabela, por="logistica.demo", veiculo_id=vid, motorista_id=mid)
            conn_r.execute("UPDATE romaneios SET criado_em = ? WHERE id = ?", (quando(d, 15, rnd.randint(0, 50)), rid))
            saiu = datetime.combine(d, time(16, rnd.randint(0, 59)))
            romaneio.registrar_saida(conn_r, rid, saiu, "logistica.demo", "")
            if transp == "NOSSO CARRO":
                romaneio.registrar_retorno(conn_r, rid, saiu + timedelta(hours=rnd.randint(3, 6)), "logistica.demo")
            if transp == "CORREIOS":
                for n in ns:
                    romaneio.registrar_rastreio(conn_r, n["numero"], f"DM{rnd.randint(10**8, 10**9 - 1)}BR",
                                                "logistica.demo")
            # canhotos: a maioria já voltou; alguns do nosso carro atrasados (aviso de canhoto atrasado)
            if transp == "NOSSO CARRO" or transp in TRANSPORTADORAS:
                for n in ns:
                    entregue = util_depois(d, rnd.randint(1, 4))
                    if entregue >= HOJE or rnd.random() < 0.12:
                        continue
                    arq = PASTAS["canhotos"] / f"NF {n['numero']}.jpg"
                    jpg_canhoto(arq, n["numero"], n["cliente"]["nome"], entregue)
    conn_r.commit()

    # ---- agendamentos (clientes que agendam a entrega)
    for n in notas:
        if n["tipo"] != "venda" or not n["cliente"]["agenda"] or n["cancelada"] or (HOJE - n["data"]).days > 30:
            continue
        idade = (HOJE - n["data"]).days
        if idade > 8:
            agendamentos.salvar(conn_a, n["numero"], agendamentos.ENTREGUE, util_depois(n["data"], 3), "08:00",
                                f"SENHA {rnd.randint(100, 999)}", "", "logistica.demo")
        elif idade > 2:
            agendamentos.salvar(conn_a, n["numero"], agendamentos.AGENDADO, util_depois(HOJE, rnd.randint(1, 4)),
                                rnd.choice(["08:00", "09:30", "13:00"]), f"SENHA {rnd.randint(100, 999)}", "",
                                "logistica.demo")
        elif rnd.random() < 0.5:
            agendamentos.salvar(conn_a, n["numero"], agendamentos.A_AGENDAR, None, "", "", "aguardando a janela",
                                "logistica.demo")
    conn_a.execute("UPDATE agendamentos SET registrado_em = ?", (quando(util_antes(HOJE, 1), 11),))
    conn_a.commit()

    # ---- ocorrências com transportadoras
    tipos = list(ocorrencias.TIPOS)
    candidatas = [n for n in notas if n["transporte"] == "terceira" and not n["cancelada"] and 5 < (HOJE - n["data"]).days < 90]
    for n in rnd.sample(candidatas, min(9, len(candidatas))):
        tipo = rnd.choice([t for t in tipos if t != "Outro"])
        oid = ocorrencias.registrar(conn_o, n["curta"], tipo, util_depois(n["data"], 3), nf=n["numero"],
                                    pedido=n["pedido"], descricao=f"{tipo} na entrega para {n['dest']['cidade']}/{n['uf']}",
                                    prejuizo=round(rnd.uniform(80, 900), 2) if rnd.random() < 0.6 else None)
        if rnd.random() < 0.7:
            ocorrencias.adicionar_evento(conn_o, oid, "Transportadora respondeu e abriu chamado interno",
                                         nova_situacao=ocorrencias.EM_ANDAMENTO, data_evento=util_depois(n["data"], 4))
        if rnd.random() < 0.5:
            ocorrencias.adicionar_evento(conn_o, oid, "Desconto concedido na próxima fatura",
                                         nova_situacao=ocorrencias.RESOLVIDA, data_evento=util_depois(n["data"], 8),
                                         ressarcido=round(rnd.uniform(50, 400), 2))
    conn_o.commit()
    for c in (conn, conn_r, conn_a, conn_o):
        c.close()


def _docx_romaneio(caminho, transportadora, dia, notas):
    from docx import Document

    doc = Document()
    doc.add_heading(f"ROMANEIO DE ENTREGA - {transportadora}", level=1)
    doc.add_paragraph(f"NEXO OPS DISTRIBUIDORA LTDA · {dia:%d/%m/%Y} · DEMONSTRAÇÃO (dados fictícios)")
    doc.add_paragraph(f"{sum(n['volumes'] for n in notas)} VOLUMES")
    for n in notas:
        doc.add_paragraph(f"DESTINATÁRIO: {n['cliente']['nome']} ({n['volumes']} CXS) PEDIDO: {n['pedido']} "
                          f"NF: {n['numero']:09d}")
    doc.add_paragraph("\nResponsável pela coleta: ______________________   Data: ___/___/____")
    doc.save(caminho)


def dados_portal():
    """Usuários de demonstração (um por perfil) e o banco do mapa do estoque."""
    from servidor import banco, contas, estoque, registro

    DB_PORTAL.parent.mkdir(parents=True, exist_ok=True)
    conn = banco.conectar(DB_PORTAL)
    perfis = {r["nome"]: r["id"] for r in conn.execute("SELECT id, nome FROM perfis")}
    for login, nome, perfil in [("admin.demo", "Administradora Demo", "Administrador"),
                                ("faturamento.demo", "Faturista Demo", "Faturamento"),
                                ("logistica.demo", "Logística Demo", "Logística"),
                                ("estoque.demo", "Estoque Demo", "Gerenciador do estoque"),
                                ("financeiro.demo", "Financeiro Demo", "Financeiro"),
                                ("consulta.demo", "Consulta Demo", "Consulta")]:
        if not contas.buscar_usuario(conn, login):
            contas.criar_usuario(conn, login, nome, perfis[perfil], SENHA_DEMO, "gerador da demonstração",
                                 trocar_senha=False)
    registro.registrar(conn, "admin_local", "admin.demo", "gerador", "usuários de demonstração criados")
    conn.close()
    ce = estoque.conectar(DB_ESTOQUE)
    ce.close()


# ------------------------------------------------------------------ principal
CLIENTES: list = []


def limpar():
    """Apaga SÓ o que este gerador cria (dados fictícios)."""
    alvos = [DEMO, DB_FATURAMENTO.parent, DB_COTACOES.parent, DB_PORTAL.parent,
             RAIZ / "analise_faturamento" / "output", RAIZ / "analise_faturamento" / "logs",
             RAIZ / "frete_analytics" / "logs", RAIZ / "portal" / "logs"]
    for p in alvos:
        if p.exists():
            shutil.rmtree(p)


def main(argv=None):
    global CLIENTES
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refazer", action="store_true", help="apaga os dados da demonstração e gera de novo")
    ap.add_argument("--so-portal", action="store_true",
                    help="só o que o portal usa (usuários e planilha do estoque): para publicar o portal sozinho")
    args = ap.parse_args(argv)
    if args.so_portal:
        os.environ["CR_PLANILHA_ESTOQUE"] = str(ESTOQUE_PLANILHA)
        if not DB_PORTAL.exists() or args.refazer:
            planilha_estoque()
            _caminhos_python()
            dados_portal()
        painel_inicio_exemplo()
        print("Portal de demonstração pronto.", flush=True)
        return
    if DB_FATURAMENTO.exists() and DB_COTACOES.exists() and DB_PORTAL.exists() and not args.refazer:
        print("Dados de demonstração já existem (use --refazer para gerar de novo).")
        return
    limpar()
    os.environ["DEMO_REDE"] = str(DEMO / "rede")
    os.environ["CR_PLANILHA_ESTOQUE"] = str(ESTOQUE_PLANILHA)
    os.environ.setdefault("CR_SEM_LOGIN", "1")
    t0 = datetime.now()
    CLIENTES = criar_clientes()
    notas, buracos, inutilizadas = gerar_notas(CLIENTES)
    print(f"{len(notas)} notas fictícias ({sum(n['cancelada'] for n in notas)} canceladas), "
          f"{len(CLIENTES)} clientes, {len(inutilizadas)} inutilizações, {len(buracos)} buracos")
    gravar_arquivos(notas, buracos, inutilizadas)
    gravar_fitora(CLIENTES)
    planilha_transportadoras()
    planilha_fretes(notas)
    planilha_estoque()
    planilhas_financeiro(notas)
    notas_devolucao_cliente(notas)
    print("Arquivos da rede de demonstração gravados; importando pelo próprio sistema...")
    importar_faturamento()
    _caminhos_python()
    abertos = dados_faturamento(notas)
    dados_fretes(notas, abertos)
    dados_portal()
    versao = RAIZ / "demo" / "versao_dados.txt"      # marca: os painéis publicados refazem os dados se ela mudar
    if versao.exists():
        (DEMO / "versao.txt").write_text(versao.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Pronto em {(datetime.now() - t0).seconds} s. Senha de todos os usuários demo: {SENHA_DEMO}")


if __name__ == "__main__":
    main()
