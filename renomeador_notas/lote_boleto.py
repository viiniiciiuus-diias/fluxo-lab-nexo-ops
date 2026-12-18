"""Separação de um PDF com boletos de várias notas (lote impresso de uma vez).

Pedido do usuário (10/12/2026): imprimir os boletos do dia de uma vez só e,
mesmo assim, ter um PDF por nota na pasta BOLETOS (o mesmo nome que o boleto
salvo sozinho recebe: "<RAZÃO> NF <n> <parcelas>B.pdf").

Este módulo só LÊ e ANALISA (não grava nada). Quem grava é o renomear_notas.py.

Como cada página é reconhecida (conferido nos 1.354 boletos reais da pasta
BOLETOS em 10/12, só leitura): cada página é UMA parcela e traz
- "RECIBO DO PAGADOR" (é boleto);
- o número do documento: a NF (a mesma regra do boleto avulso) e, no layout
  atual do Banco, a parcela ("01 00028163302" = NF 281633, parcela 02);
- a linha digitável (única por parcela).
Páginas seguidas da mesma NF formam o boleto daquela nota. Nem sempre começa
na parcela 1 (há notas com entrada paga à parte), por isso isso não é cobrado.
Na dúvida (página sem NF, nota repetida mais adiante, parcela ou linha
digitável repetida, pagador diferente na mesma nota), o lote NÃO é separado.
"""
import re

REGEX_LINHA = re.compile(
    r"\d{5}\.\d{5}\s+\d{5}\.\d{6}\s+\d{5}\.\d{6}\s+\d\s+\d{14}"
)


def parcela_da_pagina(texto, nf):
    """Parcela no número do documento ("000" + NF de 6 dígitos + 2 dígitos)."""
    if not nf:
        return None
    m = re.search(rf"\b000{int(nf):06d}(\d{{2}})\b", texto)
    return int(m.group(1)) if m else None


def info_pagina(texto, extrair_nf, extrair_razao, eh_boleto):
    """O que dá para saber de uma página de boleto. As regras de NF, pagador
    e "é boleto" vêm do renomear_notas.py (as mesmas do boleto avulso)."""
    nf = extrair_nf(texto)
    linha = REGEX_LINHA.search(texto)
    return {
        "boleto": eh_boleto(texto),
        "nf": nf,
        "parcela": parcela_da_pagina(texto, nf),
        "razao": extrair_razao(texto),
        "linha": re.sub(r"\s+", " ", linha.group(0)) if linha else None,
    }


def _mesma_nf(a, b):
    return a is not None and b is not None and int(a) == int(b)


def analisar(textos, extrair_nf, extrair_razao, eh_boleto):
    """Agrupa as páginas por NF.

    Devolve {"grupos": [...], "problemas": [...]}. Cada grupo:
    {"nf", "razao", "paginas" (1, 2, ... no PDF original), "parcelas"}.
    Com qualquer problema, o lote não deve ser separado.
    """
    grupos, problemas, linhas_vistas = [], [], {}
    for numero, texto in enumerate(textos, start=1):
        info = info_pagina(texto, extrair_nf, extrair_razao, eh_boleto)
        if not info["boleto"]:
            problemas.append(f"página {numero}: não é boleto (sem RECIBO DO PAGADOR)")
            continue
        if info["nf"] is None:
            problemas.append(f"página {numero}: NF não encontrada no boleto")
            continue
        if info["linha"]:
            if info["linha"] in linhas_vistas:
                problemas.append(
                    f"página {numero}: mesma linha digitável da página "
                    f"{linhas_vistas[info['linha']]} (parcela impressa duas vezes?)"
                )
            linhas_vistas.setdefault(info["linha"], numero)
        atual = grupos[-1] if grupos else None
        if atual and _mesma_nf(atual["nf"], info["nf"]):
            if info["razao"] != atual["razao"]:
                problemas.append(
                    f"página {numero}: NF {info['nf']} com pagador diferente "
                    f"das outras páginas dela"
                )
            if info["parcela"] is not None and info["parcela"] in atual["parcelas"]:
                problemas.append(
                    f"página {numero}: NF {info['nf']} parcela {info['parcela']:02d} repetida"
                )
            atual["paginas"].append(numero)
            atual["parcelas"].append(info["parcela"])
            continue
        if any(_mesma_nf(g["nf"], info["nf"]) for g in grupos):
            problemas.append(
                f"página {numero}: NF {info['nf']} aparece de novo, separada "
                f"das outras páginas dela"
            )
        grupos.append({
            "nf": info["nf"],
            "razao": info["razao"],
            "paginas": [numero],
            "parcelas": [info["parcela"]],
        })

    return {"grupos": grupos, "problemas": problemas}


def parcelas_texto(parcelas):
    """[1, 2, 3] -> '01, 02, 03'; sem número legível -> '?'."""
    return ", ".join("?" if p is None else f"{p:02d}" for p in parcelas)
