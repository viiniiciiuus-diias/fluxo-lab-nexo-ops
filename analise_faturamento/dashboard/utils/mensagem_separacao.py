"""Leitura da mensagem do grupo quando o pedido é separado (24/11, pedido do usuário: "os pedidos não serão mais
entregues fisicamente; toda mensagem colarei no portal"). Exemplos reais:

    Pedido 400193/Ordem 005137 mkt          Pedido:394627/Ordem:005121        Pedido mkt:
    Nosso carro                             Nosso carro                       394164
    1 cx 02                                 1 cx n4r                          18/11/2026
    1 vol                                   1 cx n2                           JULIANA
    Maria Teste 23/11/2026                2 cx n3
                                            4 vol.
                                            12:30-12:40
                                            19/11/2026
                                            JULIANA

Uma mensagem por pedido; várias coladas juntas são separadas pela palavra "Pedido" no começo da linha.
Devolve pedido, ordem, tipo (MARKETING/FUNCIONARIO/INFLUENCER), envio (NOSSO CARRO/TRANSPORTADORA), caixas,
volumes, horário de início e fim da separação, dia e quem separou. O que não vier fica vazio (nada é inventado).
"""
import re
import unicodedata
from datetime import date, time

RE_INICIO_BLOCO = re.compile(r"^\s*PEDIDO\b", re.I | re.M)
RE_PEDIDO = re.compile(r"PEDIDO\b\D{0,25}?(\d{5,9})", re.I | re.S)
RE_ORDEM = re.compile(r"ORDEM\s*:?\s*(\d+)", re.I)
# "1 cx 02", "1 cx n4r", "2 cx n3", "49 CXS - N°03", "6 cx n4r"
RE_CAIXA = re.compile(r"^\s*(\d+)\s*CXS?\b\s*-?\s*(?:N\s*[°º.]?\s*)?0*(\d{1,2}\s*R?)\b", re.I)
RE_VOLUMES = re.compile(r"(\d+)\s*VOL", re.I)
RE_TOTAL_VOLS = re.compile(r"TOTAL\s+DE\s+VOLS?\s*:?\s*(\d+)", re.I)
RE_HORARIO = re.compile(r"(\d{1,2})[:h](\d{2})\s*(?:-|–|a|ate|às|as)\s*(\d{1,2})[:h](\d{2})", re.I)
RE_DATA = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")
TIPOS = [("MKT", "MARKETING"), ("MARKETING", "MARKETING"), ("FUNCIONARIO", "FUNCIONARIO"),
         ("INFLUENC", "INFLUENCER")]
ENVIOS = [("NOSSO CARRO", "NOSSO CARRO"), ("CARRO PROPRIO", "NOSSO CARRO"), ("TRANSPORTADORA", "TRANSPORTADORA")]
PALAVRAS_NAO_NOME = {"MKT", "MARKETING", "FUNCIONARIO", "INFLUENCER", "NOSSO CARRO", "TRANSPORTADORA", "VOL", "VOLS",
                     "B2B", "ORDEM", "PEDIDO"}


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", txt or "") if unicodedata.category(c) != "Mn")


def _blocos(texto):
    posicoes = [m.start() for m in RE_INICIO_BLOCO.finditer(texto)]
    if not posicoes:
        return [texto] if texto.strip() else []
    return [texto[a:b] for a, b in zip(posicoes, posicoes[1:] + [len(texto)])]


def ler_bloco(bloco):
    """Uma mensagem -> dict (ou None se não achar o número do pedido)."""
    texto = _sem_acento(bloco)
    m = RE_PEDIDO.search(texto)
    if not m:
        return None
    sup = texto.upper()
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    r = {"pedido": int(m.group(1)), "ordem": None, "tipo": None, "envio": None, "caixas": [], "volumes": None,
         "inicio": None, "fim": None, "dia": None, "separador": None, "avisos": []}
    if (o := RE_ORDEM.search(texto)):
        r["ordem"] = o.group(1)
    r["tipo"] = next((t for chave, t in TIPOS if re.search(rf"\b{chave}", sup)), None)
    r["envio"] = next((e for chave, e in ENVIOS if chave in sup), None)
    nome = None
    for linha in linhas:
        lu = linha.upper()
        if (c := RE_CAIXA.match(linha)):
            r["caixas"].append((int(c.group(1)), "CX " + c.group(2).replace(" ", "").upper()))
            continue
        if (h := RE_HORARIO.search(linha)):
            try:
                r["inicio"] = time(int(h.group(1)), int(h.group(2)))
                r["fim"] = time(int(h.group(3)), int(h.group(4)))
            except ValueError:
                r["avisos"].append(f"horário inválido: {h.group(0)}")
        if (d := RE_DATA.search(linha)):
            dia, mes, ano = int(d.group(1)), int(d.group(2)), int(d.group(3))
            try:
                r["dia"] = date(ano + 2000 if ano < 100 else ano, mes, dia)
            except ValueError:
                r["avisos"].append(f"data inválida: {d.group(0)}")
        if (v := RE_TOTAL_VOLS.search(linha) or RE_VOLUMES.search(linha)) and not RE_CAIXA.match(linha):
            r["volumes"] = int(v.group(1))
            continue
        if lu.startswith("PEDIDO") or RE_PEDIDO.search(linha) or RE_HORARIO.search(linha):
            continue
        resto = RE_DATA.sub("", linha).strip(" -:.,/")
        if resto and re.fullmatch(r"[A-Za-z ]{3,}", resto) and resto.upper().strip() not in PALAVRAS_NAO_NOME \
                and not any(ch in resto.upper() for ch, _ in ENVIOS):
            nome = " ".join(resto.split()).title()
    r["separador"] = nome
    if r["volumes"] is None and r["caixas"]:
        r["volumes"] = sum(q for q, _ in r["caixas"])
        r["avisos"].append("volumes = soma das caixas (a mensagem não trouxe 'vol')")
    if r["dia"] is None:
        r["avisos"].append("sem data: vale o dia de hoje")
    return r


def ler_mensagens(texto):
    """Uma ou várias mensagens coladas -> lista de dicts (pedido repetido: vale a última)."""
    por_pedido = {}
    for bloco in _blocos(texto or ""):
        r = ler_bloco(bloco)
        if r:
            por_pedido[r["pedido"]] = r
    return list(por_pedido.values())


def caixas_texto(caixas):
    return ", ".join(f"{q} {c}" for q, c in caixas)
