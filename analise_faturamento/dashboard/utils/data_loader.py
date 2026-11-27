from pathlib import Path

import pandas as pd
import streamlit as st

from .db import carregar_dataframes, init_db
from .paths import EXCEL_PATH
from .paths import localizar_planilha_fretes

# A planilha nova usa "UF" e "QTDE VOLUME"; o restante do dashboard usa os
# nomes antigos. Renomeamos na leitura para não mexer em todos os cálculos.
_NOMES_ANTIGOS = {"UF": "ESTADO", "QTDE VOLUME": "VOLUME DO FRETE"}


@st.cache_data
def _ler_fretes(caminho, modificado):
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # avisos do openpyxl sobre segmentação de dados
        df = pd.read_excel(caminho, sheet_name="Fretes")
    df.columns = df.columns.astype(str).str.strip()
    renomear = {novo: antigo for novo, antigo in _NOMES_ANTIGOS.items()
                if novo in df.columns and antigo not in df.columns}
    return df.rename(columns=renomear)


def carregar_fretes():
    """Lê a aba Fretes da planilha FRETES MENSAIS (rede ou cópia automática)."""
    caminho, origem = localizar_planilha_fretes()
    if caminho is None:
        raise FileNotFoundError("Planilha FRETES MENSAIS não encontrada na pasta ITENS PARA CONSULTA nem na cópia automática.")
    if origem == "cópia local":
        st.warning("Pasta ITENS PARA CONSULTA inacessível: fretes da cópia automática, que pode estar desatualizada.")
    return _ler_fretes(str(caminho), caminho.stat().st_mtime)

EXPECTED = {
    "notas": [
        "arquivo", "numero", "chave_nfe", "data", "emitente", "cnpj_emitente",
        "cidade_emit", "uf_emit", "destinatario", "documento_destinatario",
        "tipo_documento", "cidade_dest", "uf_dest", "valor_total", "desconto",
        "frete", "outras_despesas",
    ],
    "itens": [
        "numero", "produto", "qtd", "unidade", "valor_bruto", "desconto_item",
        "valor_liquido", "ncm", "cfop", "tipo_operacao",
    ],
    "impostos": ["numero", "produto", "icms", "ipi", "pis", "cofins"],
    "clientes": ["documento", "tipo_documento", "razao_social", "cidade", "uf"],
}


def empty_frame(name):
    return pd.DataFrame(columns=EXPECTED[name])


def normalize(notas, itens, impostos, clientes):
    frames = {
        "notas": notas,
        "itens": itens,
        "impostos": impostos,
        "clientes": clientes,
    }
    for name, columns in EXPECTED.items():
        for column in columns:
            if column not in frames[name].columns:
                frames[name][column] = None
        frames[name] = frames[name][columns]
    return frames["notas"], frames["itens"], frames["impostos"], frames["clientes"]


def carregar_excel_legado():
    if not EXCEL_PATH.exists():
        return (
            empty_frame("notas"),
            empty_frame("itens"),
            empty_frame("impostos"),
            empty_frame("clientes"),
        )

    return (
        pd.read_excel(EXCEL_PATH, sheet_name="Notas"),
        pd.read_excel(EXCEL_PATH, sheet_name="Itens"),
        pd.read_excel(EXCEL_PATH, sheet_name="Impostos"),
        pd.read_excel(EXCEL_PATH, sheet_name="Clientes"),
    )


def _versao_do_banco():
    """Muda sempre que o banco muda (o arquivo e o -wal, se houver): chave do cache abaixo."""
    from .paths import DB_PATH

    partes = []
    for caminho in (Path(DB_PATH), Path(str(DB_PATH) + "-wal")):
        try:
            s = caminho.stat()
            partes.append((s.st_mtime_ns, s.st_size))
        except OSError:
            partes.append(None)
    return tuple(partes)


@st.cache_data(max_entries=2, show_spinner=False)
def _carregar_dados(versao):
    init_db()
    notas, itens, impostos, clientes = carregar_dataframes()
    if notas.empty and itens.empty and EXCEL_PATH.exists():
        notas, itens, impostos, clientes = carregar_excel_legado()
    return normalize(notas, itens, impostos, clientes)


def carregar_dados():
    """Notas, itens, impostos e clientes. 24/11 (velocidade): guardado em cache até o banco mudar (antes relia o
    banco inteiro a cada clique, ~0,4 s). A importação, devoluções etc. mudam o arquivo e o cache se renova."""
    return _carregar_dados(_versao_do_banco())
