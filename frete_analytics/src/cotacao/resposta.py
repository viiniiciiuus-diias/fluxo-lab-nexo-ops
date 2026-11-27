"""Lê a resposta de uma transportadora colada do WhatsApp: valor do frete e prazo (10/11).

Ainda não há exemplos reais das respostas: as regras são gerais e a tela
SEMPRE mostra o que foi lido para o usuário conferir (e corrigir) antes de
salvar. Quando aparecerem formatos que não são lidos, acrescentar aqui, com
teste.

- Valor: número com "R$" ou com 2 casas decimais (1.234,56 / 350,00). Pesos
  (kg), CEP, CNPJ e telefones ficam fora. Se houver vários valores, vale o da
  linha com "total"; depois o da linha com "frete"/"valor"; depois o maior.
- Prazo: "5 dias", "5 dias úteis", "prazo: 5", "D+5", "3 a 5 dias" (vale o
  maior, para não prometer menos do que a transportadora disse).
- Transportadora: o nome de uma das transportadoras conhecidas no texto.
"""
import re
import unicodedata

# 17/11: milhar sem ponto ("R$ 1267,00") era lido como 126: a 1ª alternativa só
# vale com ponto de milhar e o número nunca é cortado no meio (sem dígito depois)
RE_DINHEIRO = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?![\d.,]*\d)", re.I)
RE_DECIMAL = re.compile(r"(?<![\d.,/])(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})(?![\d,]|\s*(?:kg|quilo|m3|m³|cm|%))",
                        re.I)
RE_PRAZO = [
    re.compile(r"\bD\s*\+\s*(\d{1,2})\b", re.I),
    # 17/11: "prazo 7 a 9" (sem "dias") vale o maior; "Prazo de entrega: até 7" = 7
    re.compile(r"prazo\D{0,30}?(\d{1,2})\s*(?:a|até|ate|-|/)\s*(\d{1,2})\b", re.I),
    re.compile(r"(\d{1,2})\s*(?:a|até|-|/)\s*(\d{1,2})\s*dias?", re.I),
    re.compile(r"(\d{1,2})\s*dias?", re.I),
    re.compile(r"prazo\D{0,30}(\d{1,2})\b", re.I),
]


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def _numero(txt):
    """'1.234,56' -> 1234.56; '350' -> 350.0; '350.5' -> 350.5."""
    if "," in txt:
        return float(txt.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", txt):         # 1.234 (milhar sem centavos)
        return float(txt.replace(".", ""))
    return float(txt)


def valores(texto):
    """[(valor, linha)] encontrados, na ordem do texto."""
    achados = []
    for linha in (texto or "").splitlines():
        usados = set()
        for m in RE_DINHEIRO.finditer(linha):
            achados.append((_numero(m.group(1)), linha))
            usados.add(m.span(1))
        for m in RE_DECIMAL.finditer(linha):
            if not any(a <= m.start(1) < b for a, b in usados):
                achados.append((_numero(m.group(1)), linha))
    return [(v, l) for v, l in achados if v > 0]


def escolher_valor(achados):
    if not achados:
        return None
    for chaves in (("TOTAL",), ("FRETE", "VALOR", "COTACAO", "COTAÇÃO")):
        com = [v for v, l in achados if any(c in _sem_acento(l).upper() for c in chaves)]
        if com:
            return max(com)
    return max(v for v, _ in achados)


def prazo(texto):
    texto = texto or ""
    for regra in RE_PRAZO:
        m = regra.search(texto)
        if m:
            numeros = [int(g) for g in m.groups() if g]
            if numeros and 0 < max(numeros) <= 60:
                return max(numeros)
    return None


def transportadora(texto, conhecidas):
    alto = _sem_acento(texto or "").upper()
    for nome in conhecidas:
        if re.search(rf"\b{re.escape(nome.upper())}\b", alto):
            return nome
    return None


def ler(texto, conhecidas=()):
    """{'valor', 'prazo', 'transportadora', 'valores'} lidos da resposta colada."""
    achados = valores(texto)
    return {
        "valor": escolher_valor(achados),
        "prazo": prazo(texto),
        "transportadora": transportadora(texto, conhecidas),
        "valores": [v for v, _ in achados],
    }
