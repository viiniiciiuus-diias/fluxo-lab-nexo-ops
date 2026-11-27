"""Desempenho das transportadoras por UF, a partir da planilha FRETES MENSAIS.

historico_cotacoes (Pedido, Transportadora, Valor Frete, Prazo, Escolhida)
+ Fretes (Pedido -> UF, QTDE VOLUME)
= por transportadora na UF: cotações, vezes escolhida, prazo médio, R$ por volume.

É só apoio à decisão: quem escolhe é o usuário.
"""
import warnings

import pandas as pd

# nomes da tabela de estados x nomes usados na planilha de fretes
APELIDOS = {"KRONOS": "KRONOS"}


def normalizar(nome):
    n = " ".join(str(nome or "").upper().split())
    return APELIDOS.get(n, n)


def resumo_por_uf(caminho_planilha, uf):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # avisos do openpyxl sobre segmentação
        fretes = pd.read_excel(caminho_planilha, sheet_name="Fretes")
        hist = pd.read_excel(caminho_planilha, sheet_name="historico_cotacoes")
    fretes.columns = [str(c).strip() for c in fretes.columns]
    hist.columns = [str(c).strip() for c in hist.columns]

    base = hist.merge(
        fretes[["Pedido", "UF", "QTDE VOLUME"]].dropna(subset=["Pedido"]),
        on="Pedido", how="inner",
    )
    base = base[base["UF"].astype(str).str.upper() == uf.upper()]
    if base.empty:
        return pd.DataFrame(columns=["Transportadora", "Cotações", "Escolhida", "Prazo médio (dias)", "R$ por volume"])

    base = base.assign(
        Transportadora=base["Transportadora"].map(normalizar),
        escolhida=base["Escolhida"].astype(str).str.strip().str.upper().eq("SIM"),
        por_volume=pd.to_numeric(base["Valor Frete"], errors="coerce")
        / pd.to_numeric(base["QTDE VOLUME"], errors="coerce").replace(0, pd.NA),
    )
    resumo = (
        base.groupby("Transportadora")
        .agg(
            **{
                "Cotações": ("Pedido", "count"),
                "Escolhida": ("escolhida", "sum"),
                "Prazo médio (dias)": ("Prazo", "mean"),
                "R$ por volume": ("por_volume", "median"),
            }
        )
        .reset_index()
        .sort_values(["Escolhida", "Cotações"], ascending=False)
    )
    return resumo


def base_cotacoes(caminho_planilha):
    """26/11 (previsão do frete): uma linha por proposta respondida do historico_cotacoes com a UF e os volumes do
    pedido (aba Fretes). Colunas: Transportadora, UF, Valor, Volumes, Prazo."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fretes = pd.read_excel(caminho_planilha, sheet_name="Fretes")
        hist = pd.read_excel(caminho_planilha, sheet_name="historico_cotacoes")
    fretes.columns = [str(c).strip() for c in fretes.columns]
    hist.columns = [str(c).strip() for c in hist.columns]
    f = fretes[["Pedido", "UF", "QTDE VOLUME"]].dropna(subset=["Pedido"]).drop_duplicates("Pedido")
    base = hist.merge(f, on="Pedido", how="inner")
    out = pd.DataFrame({
        "Transportadora": base["Transportadora"].map(normalizar),
        "UF": base["UF"].astype(str).str.upper().str.strip(),
        "Valor": pd.to_numeric(base["Valor Frete"], errors="coerce"),
        "Volumes": pd.to_numeric(base["QTDE VOLUME"], errors="coerce"),
        "Prazo": pd.to_numeric(base.get("Prazo"), errors="coerce"),
    })
    return out[(out["Valor"] > 0) & (out["Volumes"] > 0)].reset_index(drop=True)
