"""Exportar para Excel a separação e os romaneios (25/11, pedido do usuário, sugestão da TI).

Dois usos:
- botão "Exportar para Excel" na página Separação de pedidos (relatório na hora);
- cópia diária automática (a importação, que roda a cada 5 min nesta máquina, grava uma vez por dia a partir de
  HORA_COPIA) em FATURAMENTO/SISTEMA (EXCEL), "caso perca o sistema". Cada arquivo tem TODO o histórico (não só o dia):
  o mais novo basta para continuar à mão. Um arquivo por dia, nunca sobrescrito.

Os romaneios ficam no banco do Frete Analytics (`frete_analytics/data/cotacoes.db`), lido em SÓ LEITURA, como o Resumo
do dia já faz. A consulta dos romaneios é cópia de propósito da do frete_analytics (`romaneio.planilha`): os projetos
não importam o código um do outro. Mudar nos dois.

Atenção (decisão do usuário em 25/11, avisado): o Excel diário fica SEM senha na pasta da rede, com nomes de clientes.
Não entra CPF nem nada que o sistema não guarde.
"""
import io
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import separacao as sep
from .paths import PROJECT_ROOT, pasta_pedidos
from .relatorios import Tabela, _escrever_tabela, _nome_aba

DB_FRETE = PROJECT_ROOT.parent / "frete_analytics" / "data" / "cotacoes.db"
HORA_COPIA = 16           # a partir desta hora, a 1ª importação do dia grava a cópia (o PC é desligado no fim do dia)
NOME_COPIA = "SEPARACAO E ROMANEIOS {dia:%Y-%m-%d}.xlsx"
ETAPA_TXT = sep.ETAPAS


def pasta_copia():
    if os.environ.get("FATURAMENTO_EXCEL_DIARIO"):
        return Path(os.environ["FATURAMENTO_EXCEL_DIARIO"])
    return pasta_pedidos().parent / "SISTEMA (EXCEL)"


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _sem_fuso(df):
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]) and getattr(df[c].dt, "tz", None) is not None:
            df[c] = df[c].dt.tz_localize(None)
    return df


# ---------------------------------------------------------------- separação
def separacao(conn, hoje=None):
    """(pedidos, anotações): um pedido por linha (situação atual) e o histórico de todas as anotações."""
    q = sep.quadro(conn, hoje or date.today())
    msgs = sep.mensagens(conn)
    ev = sep.eventos(conn)
    pedidos = pd.DataFrame({
        "Pedido": q["pedido"],
        "Cliente": q["cliente"],
        "Tipo/envio (fila)": q["tipo_envio"],
        "Na fila desde": q["liberado_em"],
        "Situação": q["situacao"],
        "Início da separação": q["inicio"],
        "Separado e conferido": q["fim"],
        "Liberado para faturamento": q["entregue"],
        "Minutos de separação": q["minutos_separacao"],
        "Anotado por": q["por"],
        "Separou (mensagem)": q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("separador")),
        "Caixas": q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("caixas") or None),
        "Volumes": q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("volumes")),
        "Observação": q["pedido"].map(lambda p: next((e[k]["obs"] for k in reversed(sep.ORDEM)
                                                       if k in (e := ev.get(int(p), {})) and e[k]["obs"]), None)),
        "NF": q["nf"],
        "Data da NF": pd.to_datetime(q["data_nf"], errors="coerce"),
        "Dias úteis em aberto": q["dias_uteis"],
        "Encerrado (motivo)": q["motivo_encerrado"].replace("", None),
    })
    anot = pd.DataFrame(columns=["Pedido", "Etapa", "Quando", "Por", "Observação", "Registrado em", "Desfeito em"])
    if _tem(conn, "separacao_eventos"):
        anot = pd.read_sql_query(
            """SELECT numero AS "Pedido", etapa AS "Etapa", quando AS "Quando", por AS "Por", obs AS "Observação",
                      registrado_em AS "Registrado em", desfeito_em AS "Desfeito em"
               FROM separacao_eventos ORDER BY id""", conn)
        anot["Etapa"] = anot["Etapa"].map(lambda e: ETAPA_TXT.get(e, e))
    caixas = pd.DataFrame(columns=["Pedido", "Caixas", "Volumes", "Separou", "Registrado em", "Por", "Desfeito em"])
    if _tem(conn, "separacao_mensagens"):
        caixas = pd.read_sql_query(
            """SELECT numero AS "Pedido", caixas AS "Caixas", volumes AS "Volumes", separador AS "Separou",
                      registrado_em AS "Registrado em", por AS "Por", desfeito_em AS "Desfeito em"
               FROM separacao_mensagens ORDER BY id""", conn)
    for df in (anot, caixas):
        for c in ("Quando", "Registrado em", "Desfeito em"):
            if c in df:
                df[c] = pd.to_datetime(df[c], errors="coerce")
    return _sem_fuso(pedidos), _sem_fuso(anot), _sem_fuso(caixas)


# ---------------------------------------------------------------- romaneios (cópia da consulta do frete_analytics)
def romaneios(conn_frete, conn_fat=None):
    """(romaneios, notas) do banco do Frete Analytics. `conn_fat` (opcional) completa o destinatário da NF."""
    vazio = (pd.DataFrame(), pd.DataFrame())
    if conn_frete is None or not _tem(conn_frete, "romaneios"):
        return vazio
    col = {r[1] for r in conn_frete.execute("PRAGMA table_info(romaneios)")}
    veic = ("(SELECT nome || CASE WHEN placa <> '' THEN ' (' || placa || ')' ELSE '' END FROM veiculos v "
            "WHERE v.id = r.veiculo_id)" if "veiculo_id" in col and _tem(conn_frete, "veiculos") else "NULL")
    mot = ("(SELECT nome FROM motoristas m WHERE m.id = r.motorista_id)"
           if "motorista_id" in col and _tem(conn_frete, "motoristas") else "NULL")
    saida = ("(SELECT saiu_em FROM romaneio_saidas s WHERE s.romaneio_id = r.id AND s.desfeita_em IS NULL "
             "ORDER BY s.id DESC LIMIT 1)" if _tem(conn_frete, "romaneio_saidas") else "NULL")
    retorno = ("(SELECT retornou_em FROM romaneio_retornos t WHERE t.romaneio_id = r.id AND t.desfeita_em IS NULL "
               "ORDER BY t.id DESC LIMIT 1)" if _tem(conn_frete, "romaneio_retornos") else "NULL")
    rom = pd.read_sql_query(f"""
        SELECT r.id AS "Romaneio", r.dia AS "Data", r.transportadora AS "Transportadora", r.codigo AS "Ordem de coleta",
               {veic} AS "Veículo", {mot} AS "Motorista",
               (SELECT COUNT(*) FROM romaneio_notas n WHERE n.romaneio_id = r.id) AS "NFs",
               r.total_volumes AS "Volumes", {saida} AS "Saída", {retorno} AS "Retorno",
               r.criado_em AS "Gerado em", r.criado_por AS "Gerado por",
               CASE WHEN r.cancelado_em IS NULL THEN 'ativo' ELSE 'cancelado' END AS "Situação",
               r.cancelado_em AS "Cancelado em", r.motivo_cancelamento AS "Motivo do cancelamento",
               r.arquivo AS "Arquivo"
        FROM romaneios r ORDER BY r.id""", conn_frete)
    rom["Arquivo"] = rom["Arquivo"].map(lambda a: Path(a).name if isinstance(a, str) else a)
    rastreio = ("(SELECT codigo FROM rastreios x WHERE x.nf = n.nf ORDER BY x.id DESC LIMIT 1)"
                if _tem(conn_frete, "rastreios") else "NULL")
    notas = pd.read_sql_query(f"""
        SELECT n.romaneio_id AS "Romaneio", r.dia AS "Data", r.transportadora AS "Transportadora", n.nf AS "NF",
               n.pedido AS "Pedido", n.volumes AS "Volumes", n.nao_entregue_em AS "Não entregue em",
               n.motivo_nao_entregue AS "Motivo (não entregue)", {rastreio} AS "Rastreio",
               CASE WHEN r.cancelado_em IS NULL THEN 'ativo' ELSE 'cancelado' END AS "Situação do romaneio"
        FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id ORDER BY n.romaneio_id, n.nf""", conn_frete)
    if conn_fat is not None and not notas.empty and _tem(conn_fat, "v_frete_nf"):
        dest = dict(conn_fat.execute(
            "SELECT CAST(numero AS INTEGER), MAX(destinatario) FROM v_frete_nf WHERE status = 'AUTORIZADA' "
            "GROUP BY CAST(numero AS INTEGER)").fetchall())
        notas.insert(4, "Destinatário", notas["NF"].map(lambda n: dest.get(int(n))))
    for df, cols in ((rom, ("Data", "Saída", "Retorno", "Gerado em", "Cancelado em")),
                     (notas, ("Data", "Não entregue em"))):
        for c in cols:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return _sem_fuso(rom), _sem_fuso(notas)


def conectar_frete(caminho=None):
    caminho = Path(caminho or DB_FRETE)
    if not caminho.exists():
        return None
    return closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=30))


# ---------------------------------------------------------------- Excel
FORMATOS = {"Na fila desde": "datahora", "Início da separação": "datahora", "Separado e conferido": "datahora",
            "Liberado para faturamento": "datahora", "Data da NF": "data", "Quando": "datahora",
            "Registrado em": "datahora", "Desfeito em": "datahora", "Data": "data", "Saída": "datahora",
            "Retorno": "datahora", "Gerado em": "datahora", "Cancelado em": "datahora", "Não entregue em": "datahora",
            "Liberado em": "datahora", "Ciente em": "datahora"}


def planilha(abas, titulo, formatos=None):
    """Bytes de um .xlsx: uma aba "Sobre" e uma aba por tabela ({nome: DataFrame}), cabeçalho fixo e filtro."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Sobre"
    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Gerado em {datetime.now():%d/%m/%Y %H:%M} (hora deste computador) pelo sistema Nexo Ops."
    ws["A3"] = "Cópia de consulta: o que vale é o sistema. Nada aqui volta para o sistema."
    linha = 5
    usados = {"sobre"}
    fmts = {**FORMATOS, **(formatos or {})}   # 14/12: formatos extras (cópia de pedidos e notas)
    for nome, df in abas.items():
        ws.cell(row=linha, column=1, value=f"{nome}: {len(df)} linha(s)")
        linha += 1
        aba = wb.create_sheet(_nome_aba(nome, usados))
        if df.empty:
            aba["A1"] = "Sem dados."
            continue
        _escrever_tabela(aba, Tabela(nome, df.reset_index(drop=True), fmt={c: fmts[c] for c in df.columns
                                                                          if c in fmts}))
    ws.column_dimensions["A"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def planilha_separacao(conn, hoje=None):
    pedidos, anot, caixas = separacao(conn, hoje)
    return planilha({"Pedidos": pedidos, "Anotações (histórico)": anot, "Caixas (histórico)": caixas},
                    "Separação de pedidos")


def planilha_completa(conn, conn_frete=None, hoje=None):
    pedidos, anot, caixas = separacao(conn, hoje)
    rom, notas = romaneios(conn_frete, conn)
    from . import liberacoes            # 11/12: aba Liberações (liberação de pedidos pelo portal, com as canceladas)
    return planilha({"Liberações": liberacoes.para_excel(conn), "Separação - pedidos": pedidos,
                     "Separação - anotações": anot, "Separação - caixas": caixas,
                     "Romaneios": rom, "Romaneios - notas": notas}, "Liberações, separação de pedidos e romaneios")


def copia_diaria(conn, agora=None, pasta=None, db_frete=None):
    """Grava a cópia do dia (uma por dia, a partir de HORA_COPIA, nunca sobrescreve). Devolve o caminho gravado,
    ou None quando não é hora / já existe. Erro de rede sobe como exceção (a importação transforma em aviso)."""
    agora = agora or datetime.now()
    if agora.hour < HORA_COPIA:
        return None
    pasta = Path(pasta or pasta_copia())
    destino = pasta / NOME_COPIA.format(dia=agora.date())
    if destino.exists():
        return None
    pasta.mkdir(parents=True, exist_ok=True)
    cf = conectar_frete(db_frete)
    if cf is None:
        dados = planilha_completa(conn, None, agora.date())
    else:
        with cf as conn_frete:
            dados = planilha_completa(conn, conn_frete, agora.date())
    try:
        with open(destino, "xb") as f:      # "x": nunca sobrescreve
            f.write(dados)
    except FileExistsError:
        return None
    return destino


def ultima_copia(pasta=None):
    """(arquivo, data) da cópia mais nova, ou (None, None)."""
    try:
        arquivos = sorted(Path(pasta or pasta_copia()).glob("SEPARACAO E ROMANEIOS *.xlsx"))
    except OSError:
        return None, None
    if not arquivos:
        return None, None
    a = arquivos[-1]
    return a, datetime.fromtimestamp(a.stat().st_mtime)

