"""Leitura do PDF de pedido do Protheus (impresso pelo navegador).

Por que ler pela POSIÇÃO das palavras?
Na tabela de itens, descrições longas quebram linha e o texto transborda por
cima da coluna "UM": as letras de "REFIL" e de "UN" ficam sobrepostas no PDF.
Lendo a página em ordem de posição, sairia "RUENFIL". Por isso usamos a
posição horizontal do cabeçalho para separar as colunas e a ordem interna do
PDF (use_text_flow) para não misturar palavras sobrepostas.

Validação: quantidade x preço = total de cada item, e soma dos itens =
"Valor Produtos". Qualquer diferença vai para `problemas`.
"""
import re
from decimal import Decimal, ROUND_HALF_UP

import pdfplumber

from cotacao.rede_cache import em_segundo_plano

RE_CODIGO = re.compile(r"^PA\w+\.\d{4}$")


def _num(txt):
    """'2.025,36' -> Decimal('2025.36')"""
    return Decimal(txt.replace(".", "").replace(",", "."))


def _cabecalho(texto):
    def busca(padrao, flags=0):
        return re.search(padrao, texto, flags)

    m = busca(r"Pedido N\s*[°º]\s*(\d+).*?Data:\s*(\d{2}/\d{2}/\d{4})", re.S)
    if not m:
        raise ValueError("Não parece um pedido do Protheus (sem 'Pedido N°').")
    cli = busca(r"Cliente\s*:\s*(\d+)\s*-\s*(.+)")
    cid = busca(r"Cidade\s*:\s*(.+?)/([A-Z]{2})\s+CEP\s*:\s*([\d-]+)")
    transp = busca(r"Transportadora[ \t]*:[ \t]*\([ \t]*(\d*)[ \t]*\)[ \t]*([^\n]*)")
    vend = busca(r"Vendedor\s*:\s*\((\d+)\)\s*(.+)")
    pag = busca(r"Forma de Pagamento\s*:\s*([A-Z0-9]+)\s*-\s*(.+)")
    cnpj = busca(r"^CNPJ\s*:\s*([\d./-]+)\s*$", re.M)
    ie = busca(r"I\.E\.\s*:\s*([^\n]*)")
    vp = busca(r"Valor Produtos\s+([\d.,]+)")
    vt = busca(r"Valor Total \+ IPI\s+([\d.,]+)")
    return {
        "numero_pedido": int(m.group(1)),
        "data_pedido": m.group(2),
        "codigo_cliente": cli.group(1) if cli else "",
        "nome_cliente": cli.group(2).strip() if cli else "",
        "cnpj": re.sub(r"\D", "", cnpj.group(1)) if cnpj else "",
        "ie": ie.group(1).strip() if ie else "",
        "cidade": cid.group(1).strip() if cid else "",
        "uf": cid.group(2) if cid else "",
        "cep": re.sub(r"\D", "", cid.group(3)) if cid else "",
        "condicao_pagamento": f"{pag.group(1)} - {pag.group(2).strip()}" if pag else "",
        "transportadora": (transp.group(2).strip() or None) if transp else None,
        "vendedor": vend.group(2).strip() if vend else None,
        "valor_produtos": _num(vp.group(1)) if vp else None,
        "valor_total": _num(vt.group(1)) if vt else None,
    }


def _itens(pagina, colunas_anteriores=None):
    """Itens de uma página. Devolve (itens, colunas) para a página seguinte usar as
    mesmas colunas quando o título dela vier embaralhado (11/11: na página 2 do
    pedido 353694 o título saiu "Qtd.UM", com o UM fora do lugar)."""
    palavras = pagina.extract_words()
    cab = next((w for w in palavras if w["text"] == "Item"), None)
    if cab is None:
        return [], colunas_anteriores
    linha_cab = {w["text"].rstrip("."): w for w in palavras if abs(w["top"] - cab["top"]) < 3}
    x_prod = linha_cab["Produto"]["x0"] - 2
    # Fim da tabela: o rodapé "Valor ..." (totais). Em pedido de mais de uma página
    # (11/11, pedido 353694) a página 1 não tem totais: termina em "Obs.:" ou
    # "Página: 1 / 2", na margem esquerda; sem nada disso, vai até o fim da folha.
    marcas = [w["top"] for w in palavras if w["top"] > cab["top"] and (
        w["text"] == "Valor" or (w["x0"] < x_prod and re.match(r"(Obs|P.gina)", w["text"])))]
    fim = min(marcas) if marcas else pagina.height - 10
    topo, base = cab["bottom"] + 1, fim - 2

    x_desc = linha_cab["Descrição"]["x0"] - 2
    if "UM" in linha_cab:
        x_um, x_qtd = linha_cab["UM"]["x0"] - 3, linha_cab["UM"]["x1"] + 3
    elif colunas_anteriores:
        x_um, x_qtd = colunas_anteriores
    else:
        raise ValueError("cabeçalho dos itens sem a coluna UM")

    palavras_corpo = pagina.crop((0, topo, pagina.width, base)).extract_words(
        y_tolerance=1, x_tolerance=1.5, use_text_flow=True
    )
    col_item = [w for w in palavras_corpo if w["x1"] <= x_prod and re.fullmatch(r"\d{2}", w["text"])]
    col_prod = [w for w in palavras_corpo if x_prod <= w["x0"] < x_desc]
    col_num = [w for w in palavras_corpo if w["x0"] >= x_qtd]

    def eh_um(w):
        return re.fullmatch(r"[A-Z]{2,3}", w["text"]) and abs(w["x0"] - (x_um + 3)) <= 6

    col_um = [w for w in palavras_corpo if eh_um(w)]
    col_desc = [w for w in palavras_corpo if x_desc <= w["x0"] < x_qtd and not eh_um(w)]

    inicios = sorted(col_item, key=lambda w: w["top"])
    itens = []
    for i, w_item in enumerate(inicios):
        y0 = w_item["top"] - 2
        y1 = inicios[i + 1]["top"] - 2 if i + 1 < len(inicios) else base

        def dentro(col):
            return sorted([w for w in col if y0 <= w["top"] < y1], key=lambda w: (round(w["top"]), w["x0"]))

        numeros = [w["text"] for w in dentro(col_num) if re.fullmatch(r"[\d.]*\d(,\d+)?", w["text"])]
        if len(numeros) < 5:
            raise ValueError(f"Item {w_item['text']}: colunas numéricas incompletas")
        qtd, preco, total, icms, ipi = numeros[:5]
        itens.append({
            "item": int(w_item["text"]),
            "codigo_produto": next((w["text"] for w in dentro(col_prod) if RE_CODIGO.match(w["text"])), None),
            "descricao": " ".join(w["text"] for w in dentro(col_desc)),
            "um": " ".join(w["text"] for w in dentro(col_um)),
            "quantidade": _num(qtd), "preco": _num(preco), "total": _num(total),
            "aliq_icms": _num(icms), "aliq_ipi": _num(ipi),
        })
    return itens, (x_um, x_qtd)


def _validar(ped):
    problemas = []
    for it in ped["itens"]:
        calc = (it["quantidade"] * it["preco"]).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if abs(calc - it["total"]) > Decimal("0.02"):
            problemas.append(f"Item {it['item']}: quantidade x preço = {calc}, mas o total é {it['total']}")
        if not it["codigo_produto"]:
            problemas.append(f"Item {it['item']}: código do produto não encontrado")
    soma = sum((it["total"] for it in ped["itens"]), Decimal("0"))
    if ped["valor_produtos"] is not None and abs(soma - ped["valor_produtos"]) > Decimal("0.05"):
        problemas.append(f"Soma dos itens ({soma}) diferente de Valor Produtos ({ped['valor_produtos']})")
    if len(ped["cnpj"]) not in (11, 14):
        problemas.append("CNPJ/CPF do cliente não identificado")
    return problemas


def ler_pedido(caminho_ou_arquivo):
    """Aceita caminho ou arquivo aberto (ex.: upload do Streamlit)."""
    with pdfplumber.open(caminho_ou_arquivo) as pdf:
        texto = "\n".join(p.extract_text() or "" for p in pdf.pages)
        itens, colunas = [], None
        for p in pdf.pages:
            da_pagina, colunas = _itens(p, colunas)
            itens.extend(da_pagina)
    pedido = _cabecalho(texto)
    pedido["itens"] = itens
    pedido["problemas"] = _validar(pedido)
    return pedido


def _nomes_da_pasta(pasta_txt):
    import os
    return [e.name for e in os.scandir(pasta_txt)]


# 15/12 (rede lenta: a página Agendamentos procurava o PDF de cada pedido com dois glob na pasta PEDIDOS da rede, e cada
# glob lista a pasta inteira, ~21 s): uma lista da pasta guardada e relida em segundo plano (cotacao/rede_cache.py).
_nomes_bg = em_segundo_plano(validade=60, espera=5)(_nomes_da_pasta)
RE_PDF_PEDIDO = re.compile(r"^pedido_(\d+)(?:_v(\d+))?\.pdf$", re.I)


def localizar_pdf(pasta, numero):
    """Versão mais recente do pedido: pedido_N.pdf, pedido_N_v2.pdf...

    Procura na lista guardada da pasta; pedido que ainda não está nela (PDF salvo agora há pouco) é conferido direto,
    um arquivo só (pedido_N.pdf). Com a lista da pasta ainda não lida (rede lenta) ou pasta inexistente: None."""
    from pathlib import Path

    pasta = Path(pasta)
    nomes = _nomes_bg(str(pasta))
    if nomes is None:          # a pasta ainda não respondeu (ou não existe): não vai à rede pedido por pedido
        return None
    candidatos = {}
    for nome in nomes:
        m = RE_PDF_PEDIDO.match(nome)
        if m and int(m.group(1)) == int(numero):
            candidatos[int(m.group(2) or 1)] = nome
    if not candidatos:
        unico = pasta / f"pedido_{numero}.pdf"
        try:
            return unico if unico.exists() else None
        except OSError:
            return None
    return pasta / candidatos[max(candidatos)]
