"""Interpretação da mensagem do grupo de expedição (WhatsApp).

Exemplos reais de formato:

    PEDIDO: 353693 / ORDEM: 004956
    NOSSO CARRO
    49 CXS - N°03
    CAIO AUGUSTO - 13:20 Á 13:55 - 04/11/26

    Pedido:342981/Ordem:004933
    Transportadora
    2 cx n2
    6 cx n4r
    8 vol.

A mensagem é digitada à mão, então o resultado sempre passa pela conferência
do usuário: o que não for reconhecido aparece em `avisos`.
"""
import re
import unicodedata

TIPOS = {
    "NOSSO CARRO": "NOSSO_CARRO",
    "TRANSPORTADORA": "TRANSPORTADORA",
    "MKT": "MARKETING",
    "MARKETING": "MARKETING",
    "FUNCIONARIO": "FUNCIONARIO",
}

RE_PEDIDO = re.compile(r"PEDIDO\s*:?\s*(\d{4,9})", re.I)
RE_ORDEM = re.compile(r"ORDEM\s*:?\s*(\d+)", re.I)
# "49 CXS - N°03", "2 cx n2", "6 cx n4r", "3 caixas nº 1", "1 cx coq"
RE_CAIXA = re.compile(
    r"(?P<qtd>\d+)\s*(?:CXS?|CAIXAS?)\b\s*-?\s*(?:N\s*[°º.]?\s*)?(?P<tipo>[0-9]+\s*R?|COQ|CR|EVO\s*5)?",
    re.I,
)
# "8 vol.", "TOTAL DE VOLS:22CXS", "TOTAL: 22 VOLUMES" (a linha de total não é uma caixa)
RE_TOTAL_VOL = re.compile(r"TOTAL\b[^\d\n]{0,20}?(\d+)|(\d+)\s*VOL", re.I)


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def codigo_caixa(tipo_texto):
    """'03' -> 'CX 3', '4r' -> 'CX 4R', 'coq' -> 'CX COQ'."""
    if not tipo_texto:
        return None
    t = re.sub(r"\s+", " ", tipo_texto.strip().upper())
    m = re.fullmatch(r"0*(\d+)\s*(R?)", t)
    if m:
        return f"CX {int(m.group(1))}{m.group(2)}"
    return f"CX {t}"


def interpretar(mensagem):
    texto = _sem_acento(mensagem or "")
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    avisos = []

    pedido = RE_PEDIDO.search(texto)
    ordem = RE_ORDEM.search(texto)

    tipo = None
    for linha in linhas:
        chave = linha.upper().strip(" .:-")
        if chave in TIPOS:
            tipo = TIPOS[chave]
            break
    if tipo is None:
        avisos.append("Tipo de envio não identificado (Nosso Carro, Transportadora, MKT ou Funcionário).")

    caixas = []
    for linha in linhas:
        if re.match(r"\s*TOTAL\b", linha, re.I):     # "TOTAL DE VOLS:22CXS": é o total, não mais uma caixa
            continue
        for m in RE_CAIXA.finditer(linha):
            caixas.append({
                "quantidade": int(m.group("qtd")),
                "codigo": codigo_caixa(m.group("tipo")),
                "texto": m.group(0).strip(),
            })
    for c in caixas:
        if c["codigo"] is None:
            avisos.append(f"Tipo de caixa não informado em '{c['texto']}'.")

    total_informado = None
    m = RE_TOTAL_VOL.search(texto)
    if m:
        total_informado = int(m.group(1) or m.group(2))
    total_caixas = sum(c["quantidade"] for c in caixas)
    if total_informado is not None and caixas and total_informado != total_caixas:
        avisos.append(
            f"A mensagem informa {total_informado} volumes, mas a soma das caixas é {total_caixas}."
        )
    if not caixas and total_informado is None:
        avisos.append("Nenhuma caixa ou volume encontrado na mensagem.")

    return {
        "pedido": int(pedido.group(1)) if pedido else None,
        "ordem": ordem.group(1) if ordem else None,
        "tipo": tipo,
        "caixas": caixas,
        # se a mensagem diverge, vale o maior (o aviso acima pede conferência)
        "total_volumes": max(total_caixas, total_informado or 0),
        "avisos": avisos,
    }
