"""Vendas por condição de pagamento (03/12, pedido do usuário: "nos relatórios de vendas e no portal as vendas por condição de
pagamento").

A NF não traz a condição: ela vem do PDF do pedido ligado à NF (`separacao.condicoes_das_nfs`: à mão > lido do Protheus >
CNPJ + valor + data). O valor é o faturamento COBRADO de cada nota (vNF - bonificados), o mesmo dos cards.

Forma de pagamento (agrupamento das condições), pelas regras já confirmadas pelo usuário (05/11 e 12/11):
- "LINK PGTO" no texto -> Link de pagamento;
- "A VISTA" no texto -> À vista;
- "ATO" -> Entrada no ato + boleto (a 1ª parcela no ato, boleto a partir da 2ª);
- código da lista de condições sem boleto (`config/condicoes_sem_boleto.txt`) ou "COLIBRI" -> Sem boleto (outros);
- o resto -> Boleto a prazo;
- NF sem pedido ligado / condição não lida ficam separadas (não se adivinha).
"""
import re
import unicodedata

import pandas as pd

SEM_PEDIDO = "Sem pedido ligado"
NAO_LIDA = "Condição não lida"
FORMAS = ("Boleto a prazo", "Entrada no ato + boleto", "À vista", "Link de pagamento", "Sem boleto (outros)",
          NAO_LIDA, SEM_PEDIDO)


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").upper()


def sem_codigo(condicao):
    """Condição para mostrar, sem o código do Protheus na frente (03/12, usuário: "040 - 30 +40 +50 +60 DDL" ->
    "30 +40 +50 +60 DDL"). O código continua sendo usado por dentro (lista de condições sem boleto)."""
    if condicao is None:
        return None
    texto = str(condicao).strip()
    limpo = re.sub(r"^\d+\s*-\s*", "", texto).strip()
    return padronizar(limpo or texto)


_SO_PRAZOS = re.compile(r"^\d+(?:\s*[+,/;]\s*\d+)*\s*(?:DDL|DD|D|DIAS)?\.?$")


def padronizar(condicao):
    """Mesmo formato para as condições de prazo (04/12, usuário: "padronize o texto para 30 / 45 / 60 DDL"):
    "30 +45 +60 DDL", "30 + 45 + 60", "35,45,55 DD" e "30+35+40" viram "30 / 45 / 60 DDL" etc. O que não é só prazo
    (À VISTA, LINK PGTO 3X, COND BAZAR ESTRELA..., ATO + BOLETO...) fica como veio, só sem espaços repetidos.
    Condições diferentes que dão o mesmo texto passam a somar juntas nas tabelas."""
    if condicao is None:
        return None
    texto = re.sub(r"\s+", " ", str(condicao)).strip()
    if _SO_PRAZOS.match(_sem_acento(texto)):
        return " / ".join(re.findall(r"\d+", texto)) + " DDL"
    if _sem_acento(texto) == "A VISTA":
        return "À VISTA"
    return texto


def forma_de_pagamento(condicao, codigos_sem_boleto=()):
    """Agrupa a condição do pedido ("035 - LINK PGTO 3X") numa forma de pagamento (lista FORMAS)."""
    if condicao is None:
        return SEM_PEDIDO
    texto = _sem_acento(condicao).strip()
    if not texto:
        return NAO_LIDA
    if "LINK PGTO" in texto:
        return "Link de pagamento"
    if "A VISTA" in texto:
        return "À vista"
    if re.search(r"\bATO\b", texto):
        return "Entrada no ato + boleto"
    codigo = texto.split("-", 1)[0].strip()
    if "COLIBRI" in texto or (codigo.isdigit() and codigo.zfill(3) in set(codigos_sem_boleto or ())):
        return "Sem boleto (outros)"
    return "Boleto a prazo"


def tabelas(documentos, condicoes_nf, codigos_sem_boleto=()):
    """(por_forma, por_condicao) a partir das notas de venda (colunas numero, valor, documento_destinatario).
    `condicoes_nf`: {nf: condição} (NF fora do mapa = sem pedido ligado)."""
    cols_forma = ["Forma de pagamento", "Notas", "Clientes", "Faturamento", "% do total", "Ticket médio"]
    cols_cond = ["Condição de pagamento", "Forma de pagamento", "Notas", "Clientes", "Faturamento", "% do total",
                 "Ticket médio"]
    if documentos is None or documentos.empty:
        return pd.DataFrame(columns=cols_forma), pd.DataFrame(columns=cols_cond)
    d = documentos[["numero", "valor", "documento_destinatario"]].copy()
    # a forma sai da lista do Python: no pandas 3 uma coluna de texto troca o None por NaN (e NaN viraria "Boleto a prazo")
    conds = [condicoes_nf.get(int(n)) if condicoes_nf is not None else None for n in d["numero"]]
    d["Forma de pagamento"] = [forma_de_pagamento(c, codigos_sem_boleto) for c in conds]
    d["Condição de pagamento"] = [SEM_PEDIDO if c is None else (sem_codigo(c) if str(c).strip() else NAO_LIDA)
                                  for c in conds]
    total = float(d["valor"].sum()) or 1.0

    def _agrupar(chaves):
        g = d.groupby(chaves, dropna=False).agg(Notas=("numero", "nunique"),
                                                Clientes=("documento_destinatario", "nunique"),
                                                Faturamento=("valor", "sum")).reset_index()
        g["% do total"] = g["Faturamento"] / total * 100
        g["Ticket médio"] = g["Faturamento"] / g["Notas"].clip(lower=1)
        return g.sort_values("Faturamento", ascending=False).reset_index(drop=True)

    return _agrupar(["Forma de pagamento"])[cols_forma], _agrupar(["Condição de pagamento", "Forma de pagamento"])[cols_cond]
