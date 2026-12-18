"""Fotos diárias da qualidade de clientes (15/12, 1ª versão aprovada pelo usuário).

Por que gravar fotos: a nota de hoje muda amanhã (pagamentos, vencidos, pedidos). Gravando a foto de cada dia, com a versão
do modelo, dá para ver a evolução de um cliente e, depois, medir o acerto REAL das previsões (o que o sistema disse x o que
aconteceu), como no `previsoes.db`.

Regras:
- Banco próprio `data/qualidade_clientes.db` (`FATURAMENTO_QUALIDADE_DB` para teste). O faturamento.db não muda.
- Criado na 1ª gravação; nada é apagado nem sobrescrito. Reprocessar = uma execução nova (a tela usa a mais nova do dia).
- Quem grava: a importação automática (`--origem agendador`), uma vez por dia útil, e o botão "Recalcular agora" da página.
"""
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from .paths import DATA_DIR

ESQUEMA = """
CREATE TABLE IF NOT EXISTS execucoes (
    id INTEGER PRIMARY KEY,
    dia TEXT NOT NULL,               -- data de referência (AAAA-MM-DD)
    feita_em TEXT NOT NULL,
    versao TEXT NOT NULL,
    origem TEXT,                     -- agendador | pagina | script
    clientes INTEGER,
    modelo_em_uso TEXT,              -- alvos do modelo validados e em uso (JSON)
    fontes TEXT                      -- planilhas lidas e de onde (JSON)
);
CREATE TABLE IF NOT EXISTS fotos (
    id INTEGER PRIMARY KEY,
    execucao_id INTEGER NOT NULL REFERENCES execucoes(id),
    cli TEXT NOT NULL,
    nome TEXT, raiz TEXT,
    nota REAL, financeiro REAL, risco REAL, comercial REAL, operacional REAL,
    confianca TEXT, classe TEXT, n_pagos INTEGER, pct_ate7 REAL, atraso_medio REAL, atraso_max INTEGER,
    vencido REAL, dias_vencido INTEGER, juridico REAL, a_vencer REAL, a_vencer_30 REAL, pedidos REAL, exposicao REAL,
    ratio_exposicao REAL, faturamento_12m REAL, meses_compra_12m INTEGER, tempo_casa_meses REAL, ultima_compra TEXT,
    recusas_12m INTEGER, trocas_12m INTEGER, prob7 REAL, prob15 REAL, piora INTEGER,
    detalhes TEXT,
    UNIQUE (execucao_id, cli)
);
CREATE INDEX IF NOT EXISTS idx_fotos_cli ON fotos (cli);
"""
COLS = ["cli", "nome", "raiz", "nota", "financeiro", "risco", "comercial", "operacional", "confianca", "classe",
        "n_pagos", "pct_ate7", "atraso_medio", "atraso_max", "vencido", "dias_vencido", "juridico", "a_vencer",
        "a_vencer_30", "pedidos", "exposicao", "ratio_exposicao", "faturamento_12m", "meses_compra_12m",
        "tempo_casa_meses", "ultima_compra", "recusas_12m", "trocas_12m", "prob7", "prob15", "piora"]


def caminho():
    return Path(os.environ.get("FATURAMENTO_QUALIDADE_DB") or (DATA_DIR / "qualidade_clientes.db"))


def conectar(somente_leitura=False):
    c = caminho()
    if somente_leitura:
        if not c.exists():
            return None
        return sqlite3.connect(f"file:{c}?mode=ro", uri=True, timeout=30)
    conn = sqlite3.connect(c, timeout=30)
    conn.executescript(ESQUEMA)
    return conn


def _valor(v):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, "item"):
        return v.item()
    return v


def gravar(conn, dia, df, versao, origem, modelo_em_uso=None, fontes=None):
    """Grava uma execução (uma foto por cliente). Devolve o id da execução."""
    cur = conn.execute(
        "INSERT INTO execucoes (dia, feita_em, versao, origem, clientes, modelo_em_uso, fontes) VALUES (?,?,?,?,?,?,?)",
        (f"{dia}", datetime.now().isoformat(timespec="seconds"), versao, origem, int(len(df)),
         json.dumps(modelo_em_uso or [], ensure_ascii=False), json.dumps(fontes or {}, ensure_ascii=False, default=str)))
    ex = cur.lastrowid
    linhas = []
    for r in df.to_dict("records"):
        linhas.append([ex] + [_valor(r.get(c)) for c in COLS] +
                      [json.dumps(r.get("detalhes") or {}, ensure_ascii=False, default=str)])
    conn.executemany(f"INSERT INTO fotos (execucao_id, {', '.join(COLS)}, detalhes) VALUES "
                     f"({', '.join('?' * (len(COLS) + 2))})", linhas)
    conn.commit()
    return ex


def ultima_execucao(conn, dia=None):
    if conn is None:
        return None
    sql = "SELECT id, dia, feita_em, versao, origem, clientes, modelo_em_uso, fontes FROM execucoes"
    par = ()
    if dia:
        sql += " WHERE dia = ?"
        par = (f"{dia}",)
    r = conn.execute(sql + " ORDER BY dia DESC, id DESC LIMIT 1", par).fetchone()
    if not r:
        return None
    return {"id": r[0], "dia": r[1], "feita_em": r[2], "versao": r[3], "origem": r[4], "clientes": r[5],
            "modelo_em_uso": json.loads(r[6] or "[]"), "fontes": json.loads(r[7] or "{}")}


def fotos(conn, execucao_id):
    df = pd.read_sql_query(f"SELECT {', '.join(COLS)}, detalhes FROM fotos WHERE execucao_id = ?", conn,
                           params=(execucao_id,))
    df["detalhes"] = [json.loads(d or "{}") for d in df["detalhes"]]
    df["piora"] = df["piora"].fillna(0).astype(bool)
    return df


def historico(conn, cli):
    """Nota e classe do cliente na última execução de cada dia (para o gráfico da ficha)."""
    return pd.read_sql_query(
        """SELECT e.dia, f.nota, f.financeiro, f.risco, f.comercial, f.classe, f.prob7, f.prob15
           FROM fotos f JOIN execucoes e ON e.id = f.execucao_id
           WHERE f.cli = ? AND e.id IN (SELECT MAX(id) FROM execucoes GROUP BY dia)
           ORDER BY e.dia""", conn, params=(cli,))


def ja_gravou(conn, dia):
    return conn.execute("SELECT 1 FROM execucoes WHERE dia = ? LIMIT 1", (f"{dia}",)).fetchone() is not None


HORA_FOTO = 10      # a foto automática espera as planilhas do financeiro da manhã
TRAVA_MIN = 40      # trava mais velha que isso = cálculo que morreu no meio (PC desligado): pode calcular de novo


# 16/12 (usuário: "Sim, separar"): a foto saiu de dentro da importação. Ela leva ~1 min (vários no dia do treino) e a
# importação de 5 em 5 min ficava esperando. Agora a importação só confere `precisa_foto` (rápido) e sobe
# `scripts/foto_qualidade.py` em segundo plano. A trava impede dois cálculos ao mesmo tempo (em 15/12 o 1º treino rodou
# duas vezes juntas: 6 min).
def caminho_trava():
    return caminho().with_suffix(".trava")


def trava_ativa(agora_ts=None):
    t = caminho_trava()
    try:
        idade = (agora_ts if agora_ts is not None else datetime.now().timestamp()) - t.stat().st_mtime
    except OSError:
        return False
    return idade < TRAVA_MIN * 60


def pegar_trava():
    """True se pegou (arquivo criado agora); False se outro cálculo está rodando. Trava velha é trocada."""
    t = caminho_trava()
    t.parent.mkdir(parents=True, exist_ok=True)
    if t.exists() and not trava_ativa():
        try:
            t.unlink()
        except OSError:
            return False
    try:
        fd = os.open(t, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}")
    return True


def soltar_trava():
    try:
        caminho_trava().unlink()
    except OSError:
        pass


def precisa_foto(agora=None):
    """Conferência rápida (sem ler planilhas): dia útil, depois de HORA_FOTO, sem foto do dia e sem cálculo rodando."""
    agora = agora or datetime.now()
    if agora.weekday() >= 5 or agora.hour < HORA_FOTO or trava_ativa():
        return False
    if not caminho().exists():
        return True
    with closing(conectar(somente_leitura=True)) as conn:
        return not ja_gravou(conn, agora.date())


def registrar_do_dia(hoje=None, origem="agendador", agora=None):
    """Foto automática: uma vez por dia útil, a partir de HORA_FOTO, um cálculo por vez. Devolve o nº de clientes ou 0."""
    agora = agora or datetime.now()
    hoje = hoje or agora.date()
    if hoje.weekday() >= 5 or agora.hour < HORA_FOTO:
        return 0
    with closing(conectar()) as conn:
        if ja_gravou(conn, hoje):
            return 0
    if not pegar_trava():
        return 0
    try:
        from . import qualidade_fontes as QF
        df, info = QF.calcular_hoje(hoje)
        with closing(conectar()) as conn:
            if ja_gravou(conn, hoje):
                return 0
            gravar(conn, hoje, df, info["versao"], origem, info["modelo_em_uso"], info["fontes"])
        return len(df)
    finally:
        soltar_trava()
