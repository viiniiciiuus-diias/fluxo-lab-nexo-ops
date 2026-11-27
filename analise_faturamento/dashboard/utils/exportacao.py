"""Exportação (12/11): notas com CFOP 7xxx e os dados do XML de cada uma.

País do cliente, UF e local de embarque não ficam no banco: são lidos do XML
da nota (poucas notas; só leitura), achado pelo registro da importação, como
em cnab.duplicatas_xml.
"""
from pathlib import Path

import pandas as pd

NS = {"n": "http://www.portalfiscal.inf.br/nfe"}


def notas_exportacao(notas, itens):
    """Notas com algum item de CFOP 7xxx (saída para o exterior)."""
    if notas.empty or itens.empty:
        return notas.iloc[0:0]
    numeros = set(itens.loc[itens["cfop"].astype(str).str.startswith("7"), "numero"])
    return notas[notas["numero"].isin(numeros)].copy()


def itens_exportacao(itens, numeros):
    return itens[itens["numero"].isin(numeros) & itens["cfop"].astype(str).str.startswith("7")].copy()


def dados_xml(conn, numeros):
    """{nf: {pais, uf_embarque, local_embarque}} lendo o XML de cada NF (só leitura)."""
    from defusedxml.ElementTree import fromstring

    from scripts.importar_incremental import fontes_padrao

    pastas = dict(fontes_padrao())
    resultado = {}
    for nf in numeros:
        linhas = conn.execute(
            """SELECT d.fonte, d.nome FROM documentos_importados d JOIN notas n ON n.chave_nfe = d.chave
               WHERE d.tipo = 'nfe' AND CAST(n.numero AS INTEGER) = ?""", (int(nf),)).fetchall()
        for fonte, nome in linhas:
            try:
                raiz = fromstring((Path(pastas.get(fonte, "")) / nome).read_bytes())
            except Exception:
                continue
            resultado[int(nf)] = {
                "pais": (raiz.findtext(".//n:dest/n:enderDest/n:xPais", "", NS) or "").strip().upper(),
                "uf_embarque": (raiz.findtext(".//n:exporta/n:UFSaidaPais", "", NS) or "").strip(),
                "local_embarque": (raiz.findtext(".//n:exporta/n:xLocExporta", "", NS) or "").strip().upper(),
            }
            break
    return resultado


def por_mes(exp):
    if exp.empty:
        return pd.DataFrame(columns=["mes", "valor_total", "notas"])
    d = exp.assign(mes=pd.to_datetime(exp["data"].astype(str).str[:10], errors="coerce").dt.to_period("M").astype(str))
    return d.groupby("mes").agg(valor_total=("valor_total", "sum"), notas=("numero", "nunique")).reset_index()
