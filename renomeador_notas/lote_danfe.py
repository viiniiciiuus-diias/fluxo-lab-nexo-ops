"""Separação de um PDF com várias DANFEs (lote salvo de uma vez no Protheus).

Pedido do usuário (10/12/2026): salvar DANFE por DANFE perde muito tempo. O
Protheus imprime o lote num ÚNICO PDF; aqui ele é dividido em um PDF por nota.

Este módulo só LÊ e ANALISA (não grava nada): diz quais páginas são de qual
NF e se algo está estranho. Quem grava é o renomear_notas.py.

Como cada página é reconhecida (conferido nas DANFEs reais de C:\\TEMP):
- número da NF: o mesmo "N. 000281234" que a DANFE avulsa já usa;
- "FOLHA 01/03": a posição da página dentro da nota;
- chave de acesso (44 dígitos em blocos de 4): as posições 26 a 34 são a NF,
  e servem de conferência do número lido.
Uma nota de 3 páginas vira um PDF de 3 páginas. Na dúvida (página sem número,
folhas fora de ordem, nota repetida mais adiante), o lote NÃO é separado: o
sistema não adivinha, registra o motivo no log e deixa o arquivo como está.
"""
import hashlib
import re

import fitz

REGEX_NF = re.compile(r"N\.\s*(\d+)")
REGEX_FOLHA = re.compile(r"FOLHA\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)
REGEX_CHAVE = re.compile(r"(?<!\d)((?:\d{4}\s+){10}\d{4})(?!\d)")
REGEX_CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")


def ler_paginas(caminho):
    """Texto de cada página do PDF, na ordem."""
    with fitz.open(caminho) as pdf:
        return [pagina.get_text() for pagina in pdf]


def hash_arquivo(caminho):
    """SHA-256 do arquivo: identifica o mesmo lote salvo de novo."""
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def info_pagina(texto):
    """O que dá para saber de uma página de DANFE."""
    m_nf = REGEX_NF.search(texto)
    m_folha = REGEX_FOLHA.search(texto)
    m_chave = REGEX_CHAVE.search(texto)
    m_cnpj = REGEX_CNPJ.search(texto)
    chave = re.sub(r"\D", "", m_chave.group(1)) if m_chave else None
    return {
        "nf": m_nf.group(1) if m_nf else None,
        "folha": int(m_folha.group(1)) if m_folha else None,
        "total": int(m_folha.group(2)) if m_folha else None,
        "nf_chave": chave[25:34] if chave else None,
        "emitente": m_cnpj.group(0) if m_cnpj else None,
    }


def _mesma_nf(a, b):
    return a is not None and b is not None and int(a) == int(b)


def analisar(textos):
    """Agrupa as páginas por NF.

    Devolve {"grupos": [...], "problemas": [...]}. Cada grupo:
    {"nf", "paginas" (1, 2, ... no PDF original), "emitente", "texto"}.
    Com qualquer problema, o lote não deve ser separado.
    """
    grupos, problemas = [], []
    for numero, texto in enumerate(textos, start=1):
        info = info_pagina(texto)
        if info["nf"] is None:
            problemas.append(f"página {numero}: número da NF não encontrado")
            continue
        if info["nf_chave"] and not _mesma_nf(info["nf"], info["nf_chave"]):
            problemas.append(
                f"página {numero}: NF {info['nf']} diferente da chave de acesso "
                f"({info['nf_chave']})"
            )
        atual = grupos[-1] if grupos else None
        if atual and _mesma_nf(atual["nf"], info["nf"]):
            atual["paginas"].append(numero)
            atual["folhas"].append((info["folha"], info["total"]))
            atual["texto"] += texto
            continue
        if any(_mesma_nf(g["nf"], info["nf"]) for g in grupos):
            problemas.append(
                f"página {numero}: NF {info['nf']} aparece de novo, separada "
                f"das outras páginas dela"
            )
        grupos.append({
            "nf": info["nf"],
            "paginas": [numero],
            "folhas": [(info["folha"], info["total"])],
            "emitente": info["emitente"],
            "texto": texto,
        })

    for g in grupos:
        folhas = g.pop("folhas")
        if all(f is None for f, _ in folhas):
            continue  # layout sem "FOLHA": confia só no número
        totais = {t for _, t in folhas}
        esperado = [(i, len(folhas)) for i in range(1, len(folhas) + 1)]
        if folhas != esperado:
            problemas.append(
                f"NF {g['nf']} (páginas {faixa(g['paginas'])}): folhas "
                f"{', '.join(f'{f}/{t}' for f, t in folhas)} não fecham "
                f"(esperado {len(folhas)} folha(s) em ordem; total na DANFE: "
                f"{', '.join(str(t) for t in sorted(totais, key=str))})"
            )

    return {"grupos": grupos, "problemas": problemas}


def faixa(paginas):
    """[1, 2, 3] -> '1-3'; [4] -> '4'."""
    if len(paginas) == 1:
        return str(paginas[0])
    return f"{paginas[0]}-{paginas[-1]}"


def gravar_parte(caminho_lote, paginas, destino):
    """Grava as páginas (numeradas a partir de 1, seguidas) num PDF novo."""
    with fitz.open(caminho_lote) as origem, fitz.open() as novo:
        novo.insert_pdf(origem, from_page=paginas[0] - 1, to_page=paginas[-1] - 1)
        novo.save(destino, garbage=3, deflate=True)
