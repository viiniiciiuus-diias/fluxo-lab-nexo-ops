"""Previsões gravadas, para medir o erro REAL do modelo (08/12, plano aprovado pelo usuário: "Feriados + registro").

Por que gravar: o teste no passado (backtest) refaz a previsão hoje, com os dados de hoje. Isso é bom para comparar
modelos, mas não prova o que o modelo disse na hora. Gravando a previsão de cada dia útil, com a versão do modelo, dá
para comparar com o que o mês realmente fechou e montar um placar honesto (cada nova versão é medida do zero).

Regras:
- Banco próprio `data/previsoes.db` (o faturamento.db não muda). Criado na 1ª gravação; nada é apagado.
- Uma previsão por dia útil, por alvo ("mes" = fechamento do mês corrente, "proximo_mes") e por versão do modelo
  (UNIQUE): gravar duas vezes no mesmo dia não faz nada.
- A previsão é a "da manhã": usa só os dias ANTERIORES (mesmo protocolo do backtest). Assim tanto faz a hora em que a
  importação roda: o resultado do dia é o mesmo.
- O real NÃO é gravado: é calculado na hora pela série de faturamento (se uma nota do mês for cancelada depois, o placar
  acompanha).
- Quem grava: a importação automática (`--origem agendador`), uma vez por dia útil. A tela só lê.
"""
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import previsao as P
from .paths import DATA_DIR

ESQUEMA = """
CREATE TABLE IF NOT EXISTS previsoes (
    id INTEGER PRIMARY KEY,
    feita_em TEXT NOT NULL,          -- dia da previsão (AAAA-MM-DD), dados só até o dia anterior
    alvo TEXT NOT NULL,              -- mes | proximo_mes
    mes_ref TEXT NOT NULL,           -- mês previsto (AAAA-MM)
    versao TEXT NOT NULL,
    faturado_ate REAL,               -- já faturado no mês até o dia anterior (alvo mes)
    dias_passados INTEGER,
    dias_restantes INTEGER,
    p10 REAL NOT NULL, p50 REAL NOT NULL, p90 REAL NOT NULL,
    gravada_em TEXT NOT NULL,
    UNIQUE (feita_em, alvo, mes_ref, versao)
)
"""


def caminho():
    return Path(os.environ.get("FATURAMENTO_PREVISOES_DB") or DATA_DIR / "previsoes.db")


def _conectar(path=None, criar=True):
    path = Path(path or caminho())
    if not criar and not path.exists():
        return None
    conn = sqlite3.connect(path, timeout=30)
    conn.execute(ESQUEMA)
    return conn


def ja_gravou(hoje=None, path=None, versao=P.VERSAO_MODELO):
    """True se a previsão do dia já está gravada (conferência barata antes de ler o banco de notas)."""
    hoje = pd.Timestamp(hoje or date.today()).strftime("%Y-%m-%d")
    path = Path(path or caminho())
    if not path.exists():
        return False
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)) as conn:
        try:
            return conn.execute("SELECT 1 FROM previsoes WHERE feita_em = ? AND versao = ? LIMIT 1",
                                (hoje, versao)).fetchone() is not None
        except sqlite3.OperationalError:
            return False


def previsoes_do_dia(serie, hoje=None):
    """As duas previsões da manhã de `hoje`, só com os dias anteriores. [] se hoje não é dia útil."""
    hoje = pd.Timestamp(hoje or date.today()).normalize()
    if hoje not in P.dias_uteis(hoje, hoje):
        return []
    antes = serie[serie.index < hoje]
    m = P.prever_mes(antes, hoje=hoje)
    prox = P.prever_proximo_mes(antes, hoje=hoje)
    return [
        {"alvo": "mes", "mes_ref": m["inicio"].strftime("%Y-%m"), "faturado_ate": m["faturado"],
         "dias_passados": m["dias_passados"], "dias_restantes": m["dias_restantes"],
         "p10": m["p10"], "p50": m["p50"], "p90": m["p90"]},
        {"alvo": "proximo_mes", "mes_ref": prox["inicio"].strftime("%Y-%m"), "faturado_ate": None,
         "dias_passados": 0, "dias_restantes": prox["dias_uteis"],
         "p10": prox["p10"], "p50": prox["p50"], "p90": prox["p90"]},
    ]


def gravar(serie, hoje=None, path=None, versao=P.VERSAO_MODELO, agora=None):
    """Grava as previsões do dia. Devolve quantas linhas entraram (0 = já estavam ou não é dia útil)."""
    hoje = pd.Timestamp(hoje or date.today()).normalize()
    linhas = previsoes_do_dia(serie, hoje)
    if not linhas:
        return 0
    agora = (agora or datetime.now()).isoformat(timespec="seconds")
    with closing(_conectar(path)) as conn, conn:
        antes = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO previsoes (feita_em, alvo, mes_ref, versao, faturado_ate, dias_passados, "
            "dias_restantes, p10, p50, p90, gravada_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(hoje.strftime("%Y-%m-%d"), r["alvo"], r["mes_ref"], versao, r["faturado_ate"], r["dias_passados"],
              r["dias_restantes"], r["p10"], r["p50"], r["p90"], agora) for r in linhas])
        return conn.total_changes - antes


def ler(path=None):
    """Todas as previsões gravadas (DataFrame vazio se o banco ainda não existe)."""
    path = Path(path or caminho())
    cols = ["feita_em", "alvo", "mes_ref", "versao", "faturado_ate", "dias_passados", "dias_restantes",
            "p10", "p50", "p90", "gravada_em"]
    if not path.exists():
        return pd.DataFrame(columns=cols)
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)) as conn:
        try:
            df = pd.read_sql(f"SELECT {', '.join(cols)} FROM previsoes ORDER BY feita_em, alvo", conn)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            return pd.DataFrame(columns=cols)
    df["feita_em"] = pd.to_datetime(df["feita_em"])
    return df


def placar(gravadas, serie, hoje=None):
    """Previsões gravadas de meses JÁ FECHADOS x real do mês (calculado da série). Uma linha por previsão."""
    hoje = pd.Timestamp(hoje or date.today()).normalize()
    if gravadas.empty:
        return gravadas.assign(real=pd.Series(dtype=float), erro_pct=pd.Series(dtype=float),
                               dentro=pd.Series(dtype=bool))
    mensal = serie.resample("MS").sum()
    fim_mes = pd.to_datetime(gravadas["mes_ref"] + "-01") + pd.offsets.MonthEnd(0)
    g = gravadas[fim_mes < hoje].copy()
    g["real"] = [float(mensal.get(pd.Timestamp(m + "-01"), float("nan"))) for m in g["mes_ref"]]
    g["erro_pct"] = (g["p50"] - g["real"]) / g["real"] * 100
    g["dentro"] = (g["p10"] <= g["real"]) & (g["real"] <= g["p90"])
    return g


def resumo_placar(pl):
    """Por versão e alvo: previsões, meses, WAPE, % dentro da faixa."""
    if pl.empty:
        return pd.DataFrame(columns=["versao", "alvo", "previsoes", "meses", "wape", "dentro_pct"])
    linhas = []
    for (v, a), g in pl.groupby(["versao", "alvo"]):
        linhas.append({"versao": v, "alvo": a, "previsoes": len(g), "meses": g["mes_ref"].nunique(),
                       "wape": P.wape(g["p50"], g["real"]), "dentro_pct": float(g["dentro"].mean() * 100)})
    return pd.DataFrame(linhas)


def registrar_do_dia(hoje=None, path=None):
    """Chamado pela importação automática: grava a previsão do dia se ainda não gravou. Devolve linhas gravadas."""
    if ja_gravou(hoje, path):
        return 0
    hoje_ts = pd.Timestamp(hoje or date.today()).normalize()
    if hoje_ts not in P.dias_uteis(hoje_ts, hoje_ts):
        return 0
    from . import db
    notas, itens, _, _ = db.carregar_dataframes()
    return gravar(P.serie_diaria(notas, itens), hoje_ts, path)
