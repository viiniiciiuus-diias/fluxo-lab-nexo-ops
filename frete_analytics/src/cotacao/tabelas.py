"""Leitura da planilha FRETES_ESTADOS_X_TRANSP.xlsx.

Aba "MEDIDA CAIXAS": tipo de caixa e medidas (altura, largura, comprimento, em metros).

Aba "ESTADOS X TRANSPORTADORAS": o atendimento é indicado pela COR da célula,
com uma legenda abaixo da tabela. Em vez de fixar cores no código, lemos a
legenda e comparamos a cor de cada célula com ela. Assim, se a legenda mudar
de cor, o sistema acompanha. Cor que não está na legenda aparece como
"cor sem legenda", para o usuário decidir.

Colunas ocultas (ex.: transportadora desativada) são marcadas como ocultas.
"""
from pathlib import Path

import openpyxl

ABA_ESTADOS = "ESTADOS X TRANSPORTADORAS"
ABA_CAIXAS = "MEDIDA CAIXAS"


def _cor(celula):
    fill = celula.fill
    if not fill or not fill.fill_type:
        return None
    c = fill.fgColor
    if c.type == "rgb":
        rgb = str(c.rgb)[-6:].upper()
        return None if rgb in ("000000", "FFFFFF") and str(c.rgb).startswith("00") else f"rgb:{rgb}"
    if c.type == "theme":
        return f"tema:{c.theme}:{round(c.tint or 0, 2)}"
    return None


def ler_caixas(caminho):
    wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
    ws = wb[ABA_CAIXAS]
    caixas = {}
    for linha in ws.iter_rows(min_row=2, values_only=True):
        if not linha or not linha[0]:
            continue
        nome = " ".join(str(linha[0]).upper().split())
        altura, largura, comprimento = (float(v) for v in linha[1:4])
        caixas[nome] = {"altura": altura, "largura": largura, "comprimento": comprimento}
    wb.close()
    return caixas


def ler_cobertura(caminho):
    """
    Retorna {"legenda": {cor: descrição}, "atendimento": {UF: [ {transportadora, situacao, oculta} ]}}
    Só entram células com cor (célula sem cor ou branca = não atende).
    """
    wb = openpyxl.load_workbook(caminho)  # precisa das cores: sem read_only
    ws = wb[ABA_ESTADOS]

    # cabeçalho: REGIÃO | ESTADOS | SIGLA | transportadoras...
    cab = [c.value for c in ws[1]]
    col_sigla = next(i for i, v in enumerate(cab, 1) if v and str(v).strip().upper() == "SIGLA")
    transportadoras = {
        i: str(v).strip()
        for i, v in enumerate(cab, 1)
        if i > col_sigla and v and str(v).strip()
    }

    legenda = {}
    linha_legenda = None
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").strip().upper() == "LEGENDA":
            linha_legenda = r
            break
    if linha_legenda:
        for r in range(linha_legenda + 1, ws.max_row + 1):
            descricao = ws.cell(r, 2).value
            cor = _cor(ws.cell(r, 1))
            if descricao and cor:
                legenda[cor] = str(descricao).strip()

    ocultas = {
        i for i in transportadoras
        if ws.column_dimensions[openpyxl.utils.get_column_letter(i)].hidden
    }

    atendimento = {}
    ultima = (linha_legenda or ws.max_row + 1) - 1
    for r in range(2, ultima + 1):
        uf = ws.cell(r, col_sigla).value
        if not uf or len(str(uf).strip()) != 2:
            continue
        uf = str(uf).strip().upper()
        lista = []
        for i, nome in transportadoras.items():
            cor = _cor(ws.cell(r, i))
            if cor is None or cor == "tema:0:0":  # sem cor ou branco do tema
                continue
            lista.append({
                "transportadora": nome,
                "situacao": legenda.get(cor, "cor sem legenda"),
                "oculta": i in ocultas,
            })
        atendimento[uf] = lista
    wb.close()
    return {
        "legenda": legenda,
        "atendimento": atendimento,
        "transportadoras": sorted(transportadoras.values()),
    }


def caixas_e_cobertura(caminho):
    caminho = Path(caminho)
    return ler_caixas(caminho), ler_cobertura(caminho)
