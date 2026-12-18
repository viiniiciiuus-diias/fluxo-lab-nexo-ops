"""
Responsavel pelo carregamento e preparacao dos dados do projeto
Frete Analytics.

Funcoes:
- carregar_fretes(): Le a planilha Excel.
- preparar_dados(): Realiza a limpeza e padronizacao dos dados.
"""

import warnings
from pathlib import Path

import pandas as pd
import streamlit as st

from cotacao.config import planilha_fretes


@st.cache_data(max_entries=6, show_spinner=False)
def _ler_excel(caminho, aba, modificado):
    """24/11 (velocidade): a planilha só é relida quando o arquivo muda (data na chave). Antes, ~1 s a cada clique."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # avisos do openpyxl sobre segmentação de dados
        df = pd.read_excel(caminho, sheet_name=aba)
    # a planilha real tem espaços no fim de alguns títulos ("DATA ", "CLIENTE ")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _ler_aba(aba):
    """
    Lê uma aba da planilha FRETES MENSAIS da pasta ITENS PARA CONSULTA
    (ou da cópia automática, se a rede estiver fora).
    """
    caminho, origem = planilha_fretes(para_ler=True)   # 15/12: cópia local em dia (rede lenta)
    if caminho is None:
        raise FileNotFoundError(
            "Planilha FRETES MENSAIS não encontrada na pasta ITENS PARA CONSULTA da rede "
            "nem na cópia automática (data/cache)."
        )
    df = _ler_excel(str(caminho), aba, Path(caminho).stat().st_mtime).copy()
    df.attrs["origem"] = origem
    df.attrs["caminho"] = str(caminho)
    return df


def _pedido_texto(serie):
    """342180, 342180.0 e ' 342180' viram '342180'; vazio vira ''."""
    return (
        serie.astype(object).fillna("").astype(str).str.strip()   # 25/11: object antes do fillna (aviso do pandas 3)
        .str.replace(r"\.0+$", "", regex=True)
        .replace({"nan": "", "None": "", "NaN": ""})
    )


def carregar_fretes() -> pd.DataFrame:
    """Lê a aba principal de fretes."""
    df = _ler_aba("Fretes")
    return df.rename(columns={"Pedido": "PEDIDO"})


def carregar_historico_cotacoes() -> pd.DataFrame:
    """Lê o histórico de cotações."""
    return _ler_aba("historico_cotacoes")


def preparar_dados(df: pd.DataFrame) -> pd.DataFrame:
    """
    Realiza a limpeza e padronizacao dos dados.

    Parameters
    ----------
    df : pd.DataFrame
        DataFrame carregado da planilha.

    Returns
    -------
    pd.DataFrame
        DataFrame tratado.
    """

    # Trabalha sobre uma copia para preservar o DataFrame original
    df = df.copy()

    df["PEDIDO"] = _pedido_texto(df["PEDIDO"])

    # ===== Datas =====
    df["DATA"] = pd.to_datetime(df["DATA"], dayfirst=True, errors="coerce")

    # ===== Valores monetarios =====
    colunas_monetarias = ["VALOR DA NF", "VALOR DO FRETE"]

    for coluna in colunas_monetarias:
    # Se ja for numerico, apenas converte
        if pd.api.types.is_numeric_dtype(df[coluna]):
            df[coluna] = pd.to_numeric(df[coluna], errors="coerce")
        else:
            # Se vier como texto do Excel, faz a limpeza
            df[coluna] = (
                df[coluna]
                .astype(str)
                .str.replace("R$", "", regex=False)
                .str.replace(".", "", regex=False)
                .str.replace(",", ".", regex=False)
                .str.strip()
            )

            df[coluna] = pd.to_numeric(df[coluna], errors="coerce")

    # ===== Colunas numericas =====
    df["QTDE VOLUME"] = pd.to_numeric(
        df["QTDE VOLUME"],
        errors="coerce"
    )

    # ===== Padronizacao de textos =====
    colunas_texto = [
        "CLIENTE",
        "CIDADE",
        "UF",
        "REGIAO",
        "TRANSPORTADORA",
        "MÊS",
    ]

    for coluna in colunas_texto:
        df[coluna] = (
            df[coluna]
            .astype(str)
            .str.strip()
        )

    return df

def preparar_historico_cotacoes(df: pd.DataFrame) -> pd.DataFrame:
    """
    Realiza a limpeza e padronização do histórico de cotações.
    """

    df = df.copy()

    # Padroniza o número do pedido
    df["Pedido"] = _pedido_texto(df["Pedido"])

    # Padroniza campos de texto
    colunas_texto = [
        "Cliente",
        "Cond. Pagamento",
        "Transportadora",
        "Escolhida",
    ]

    for coluna in colunas_texto:
        if coluna in df.columns:  # "Cond. Pagamento" não existe na planilha atual
            df[coluna] = df[coluna].astype(str).str.strip()

    # Converte o valor do frete para número
    df["Valor Frete"] = pd.to_numeric(
        df["Valor Frete"],
        errors="coerce"
    )

    # Converte o prazo para número
    df["Prazo"] = pd.to_numeric(
        df["Prazo"],
        errors="coerce"
    )

    return df