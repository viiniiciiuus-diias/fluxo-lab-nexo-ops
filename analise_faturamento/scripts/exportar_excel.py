"""Gera output/faturamento_completo.xlsx a partir do banco.

- Cada aba vira uma Tabela do Excel (Inserir > Tabela), com filtro e listras.
- Datas saem como data do Excel e valores como número (não texto).
- O arquivo é montado num temporário e só no fim substitui o anterior: se o
  Excel estiver com o arquivo aberto, nada se perde; a função levanta
  ArquivoAberto e a importação tenta de novo na próxima execução.

Este arquivo é gerado pelo sistema: não é uma planilha original do usuário.
"""

import os
import sqlite3
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from dashboard.utils.paths import DB_PATH, EXCEL_PATH

FORMATO_DATA_HORA = "dd/mm/yyyy hh:mm"
FORMATO_DATA = "dd/mm/yyyy"
FORMATO_VALOR = "#,##0.00"
FORMATO_INTEIRO = "0"


class ArquivoAberto(Exception):
    """O arquivo de destino está aberto (normalmente no Excel)."""


def _data(serie):
    # dhEmi vem como "2026-11-03T15:37:00-03:00": usamos a hora local, sem fuso.
    return pd.to_datetime(serie.astype("string").str.slice(0, 19), format="%Y-%m-%dT%H:%M:%S", errors="coerce")


def _inteiro(serie):
    return pd.to_numeric(serie, errors="coerce").astype("Int64")


def _valor_celula(valor):
    if valor is None:
        return None
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(valor, pd.Timestamp):
        return valor.to_pydatetime()
    if hasattr(valor, "item"):  # tipos numpy -> Python
        return valor.item()
    return valor


def _formato_coluna(serie, nome, so_data):
    if pd.api.types.is_datetime64_any_dtype(serie):
        return FORMATO_DATA if nome in so_data else FORMATO_DATA_HORA
    if pd.api.types.is_integer_dtype(serie):
        return FORMATO_INTEIRO
    if pd.api.types.is_float_dtype(serie):
        return FORMATO_VALOR
    return None


def salvar_tabelas(caminho, abas, colunas_so_data=()):
    """abas: {nome_da_aba: DataFrame}. Grava todas como Tabelas do Excel."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    so_data = set(colunas_so_data)

    wb = Workbook()
    wb.remove(wb.active)
    for nome, df in abas.items():
        ws = wb.create_sheet(nome)
        colunas = [str(c) for c in df.columns]
        ws.append(colunas)
        for linha in df.itertuples(index=False, name=None):
            ws.append([_valor_celula(v) for v in linha])

        ultima_linha = max(2, len(df) + 1)  # Tabela precisa de ao menos 1 linha
        ultima_coluna = get_column_letter(max(1, len(colunas)))
        tabela = Table(displayName=f"t{nome}", ref=f"A1:{ultima_coluna}{ultima_linha}")
        tabela.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(tabela)
        ws.freeze_panes = "A2"

        for i, coluna in enumerate(df.columns, start=1):
            letra = get_column_letter(i)
            formato = _formato_coluna(df[coluna], coluna, so_data)
            if formato:
                for (celula,) in ws.iter_rows(min_row=2, max_row=len(df) + 1, min_col=i, max_col=i):
                    celula.number_format = formato
            amostra = df[coluna].head(200).astype("string").fillna("").str.len()
            largura = max([len(str(coluna))] + amostra.tolist()) + 2
            if formato in (FORMATO_DATA, FORMATO_DATA_HORA):
                largura = max(largura, 17)
            ws.column_dimensions[letra].width = min(max(largura, 8), 60)

    temporario = caminho.with_name(f".tmp_{caminho.name}")
    wb.save(temporario)
    try:
        os.replace(temporario, caminho)
    except PermissionError as exc:
        temporario.unlink(missing_ok=True)
        raise ArquivoAberto(f"{caminho.name} está aberto; será gerado na próxima atualização.") from exc
    return caminho


def _tabela_existe(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone() is not None


def montar_abas(conn):
    colunas_notas = {r[1] for r in conn.execute("PRAGMA table_info(notas)")}
    extras = [c for c in ("cstat", "protocolo", "status_origem") if c in colunas_notas]
    sel_extras = "".join(f", n.{c}" for c in extras)

    notas = pd.read_sql_query(
        f"""
        SELECT n.arquivo, n.numero, n.chave_nfe, n.data, n.emitente, n.cnpj_emitente,
               n.cidade_emit, n.uf_emit, n.destinatario, n.documento_destinatario,
               n.tipo_documento, n.cidade_dest, n.uf_dest, n.valor_total, n.desconto,
               n.frete, n.outras_despesas, n.status{sel_extras}, t.transportadora, n.imported_at
        FROM notas n
        LEFT JOIN transportes t ON t.nota_id = n.id
        ORDER BY n.data, n.numero
        """,
        conn,
    )
    notas["numero"] = _inteiro(notas["numero"])
    notas["data"] = _data(notas["data"])
    notas["imported_at"] = _data(notas["imported_at"])
    notas = notas.rename(columns={"imported_at": "importado_em"})

    itens = pd.read_sql_query(
        """
        SELECT i.numero, n.chave_nfe, n.data, i.produto, i.qtd, i.unidade, i.valor_bruto,
               i.desconto_item, i.valor_liquido, i.ncm, i.cfop, i.tipo_operacao
        FROM itens i JOIN notas n ON n.id = i.nota_id
        ORDER BY n.data, i.numero, i.id
        """,
        conn,
    )
    itens["numero"] = _inteiro(itens["numero"])
    itens["data"] = _data(itens["data"])

    impostos = pd.read_sql_query(
        """
        SELECT i.numero, n.chave_nfe, i.produto, i.icms, i.ipi, i.pis, i.cofins
        FROM impostos i JOIN notas n ON n.id = i.nota_id
        ORDER BY n.data, i.numero, i.id
        """,
        conn,
    )
    impostos["numero"] = _inteiro(impostos["numero"])

    clientes = pd.read_sql_query(
        "SELECT documento, tipo_documento, razao_social, cidade, uf FROM clientes ORDER BY razao_social",
        conn,
    )

    transporte = pd.read_sql_query(
        """
        SELECT t.numero, n.chave_nfe, t.transportadora
        FROM transportes t JOIN notas n ON n.id = t.nota_id
        ORDER BY n.data, t.numero
        """,
        conn,
    )
    transporte["numero"] = _inteiro(transporte["numero"])

    abas = {
        "Notas": notas,
        "Itens": itens,
        "Impostos": impostos,
        "Clientes": clientes,
        "Transporte": transporte,
    }

    if _tabela_existe(conn, "eventos_nfe"):
        eventos = pd.read_sql_query(
            """
            SELECT chave_nfe, CAST(substr(chave_nfe, 26, 9) AS INTEGER) AS numero, tp_evento,
                   descricao, n_seq_evento, data_evento, cstat, protocolo, justificativa,
                   correcao, arquivo
            FROM eventos_nfe ORDER BY data_evento
            """,
            conn,
        )
        eventos["data_evento"] = _data(eventos["data_evento"])
        abas["Eventos"] = eventos

    if _tabela_existe(conn, "inutilizacoes"):
        inut = pd.read_sql_query(
            """
            SELECT cnpj, serie, ano, n_ini, n_fin, data, cstat, protocolo, justificativa, arquivo
            FROM inutilizacoes ORDER BY n_ini
            """,
            conn,
        )
        inut["data"] = _data(inut["data"])
        abas["Inutilizacoes"] = inut

    return abas


def exportar_faturamento(db_path=None, caminho=None):
    conn = sqlite3.connect(f"file:{Path(db_path or DB_PATH).as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        abas = montar_abas(conn)
    finally:
        conn.close()
    return salvar_tabelas(caminho or EXCEL_PATH, abas)
