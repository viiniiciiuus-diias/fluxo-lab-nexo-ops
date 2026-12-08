"""Pedidos esperando o agendamento para serem faturados (03/12, pedido do usuário).

"Os pedidos da Bazar Estrela já estariam disponíveis para faturar, mas ainda estamos aguardando o agendamento: deve ter alguma
coisa para mover para aguardando agendamento e, quando tiver a data, voltar para faturamento."

- `mover`: o pedido sai das listas do Faturar (Separados / Prontos / Aguardando separação) e vai para a aba "Aguardando
  agendamento".
- `agendar`: grava a data (e a hora) combinada; com data, o pedido volta para a lista em que estava.
- A data também vale se for lançada na página Agendamentos do Frete Analytics (o Faturar lê em só leitura).
- `tirar`: volta sem data (marcado por engano). Nada é apagado: cada mudança fica numa linha nova ou com `desfeito_em`.

Tabela `aguardando_agendamento` no faturamento.db, criada na 1ª marcação com backup do banco antes (fora das migrações do
db.py, como `pedidos_observacoes`: a sessão do Financeiro mexe nelas).
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

from .db import now_iso

TABELA = "aguardando_agendamento"
SQL_TABELA = f"""CREATE TABLE IF NOT EXISTS {TABELA} (
    id INTEGER PRIMARY KEY,
    pedido INTEGER NOT NULL,
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    data_agendada TEXT,
    hora TEXT NOT NULL DEFAULT '',
    agendado_em TEXT,
    agendado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
)"""


def _tem(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (TABELA,)).fetchone() is not None


def _preparar(conn):
    if _tem(conn):
        return
    conn.commit()                    # sem o commit, o backup da mesma conexão espera para sempre (lição de 02/12)
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        destino = (Path(caminho).parent / "backups" /
                   f"faturamento_antes_aguardando_agendamento_{datetime.now():%Y%m%d_%H%M%S}.db")
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    conn.execute(SQL_TABELA)
    conn.commit()


def ativos(conn):
    """{pedido: {marcado_em, marcado_por, data_agendada, hora}} dos pedidos marcados (não desfeitos)."""
    if not _tem(conn):
        return {}
    return {int(r[0]): {"marcado_em": r[1], "marcado_por": r[2], "data_agendada": r[3], "hora": r[4] or ""}
            for r in conn.execute(f"""SELECT pedido, marcado_em, marcado_por, data_agendada, hora FROM {TABELA}
                                      WHERE desfeito_em IS NULL ORDER BY id""")}


def mover(conn, pedidos, por=""):
    """Põe os pedidos em "aguardando agendamento". Devolve os que entraram (o que já estava, sem data, não repete)."""
    _preparar(conn)
    atuais = ativos(conn)
    novos = []
    for p in dict.fromkeys(int(x) for x in pedidos):
        a = atuais.get(p)
        if a and not a["data_agendada"]:
            continue
        conn.execute(f"UPDATE {TABELA} SET desfeito_em = ? WHERE pedido = ? AND desfeito_em IS NULL", (now_iso(), p))
        conn.execute(f"INSERT INTO {TABELA} (pedido, marcado_em, marcado_por) VALUES (?, ?, ?)", (p, now_iso(), por or ""))
        novos.append(p)
    conn.commit()
    return novos


def hora_formatada(h):
    """'9' -> '09:00', '930' -> '09:30', '' -> ''. Hora inválida: ValueError."""
    t = str(h or "").strip().lower().replace("h", ":").replace(".", ":")
    if not t:
        return ""
    if ":" not in t:
        t = f"{t[:-2]}:{t[-2:]}" if len(t) > 2 else f"{t}:00"
    hh, _, mm = t.partition(":")
    hh, mm = int(hh), int(mm or 0)
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Hora inválida: {h}")
    return f"{hh:02d}:{mm:02d}"


def agendar(conn, pedido, data_agendada, hora="", por=""):
    """Grava a data do agendamento: o pedido volta para a lista de faturamento."""
    if not data_agendada:
        raise ValueError("Informe a data do agendamento.")
    dia = data_agendada if isinstance(data_agendada, date) else date.fromisoformat(str(data_agendada)[:10])
    _preparar(conn)
    p = int(pedido)
    if p not in ativos(conn):
        conn.execute(f"INSERT INTO {TABELA} (pedido, marcado_em, marcado_por) VALUES (?, ?, ?)", (p, now_iso(), por or ""))
    conn.execute(f"""UPDATE {TABELA} SET data_agendada = ?, hora = ?, agendado_em = ?, agendado_por = ?
                     WHERE pedido = ? AND desfeito_em IS NULL""", (dia.isoformat(), hora_formatada(hora), now_iso(), por or "", p))
    conn.commit()


def tirar(conn, pedido):
    """Desfaz a marcação (volta para a lista sem data)."""
    if not _tem(conn):
        return 0
    n = conn.execute(f"UPDATE {TABELA} SET desfeito_em = ? WHERE pedido = ? AND desfeito_em IS NULL",
                     (now_iso(), int(pedido))).rowcount
    conn.commit()
    return n


# 07/12 (usuário): "os pedidos já agendados sempre faturamos 1 dia antes; quando tiver agendamento, aparecer só 1 ou 2
# dias antes, para não encher a lista e esconder um faturamento que deva ser feito". Escolhi 2 dias úteis (a margem maior
# das duas que ele deu: entrega de segunda aparece na quinta e é faturada na sexta).
DIAS_ANTES = 2


def _dia(valor):
    if valor is None or valor == "" or (isinstance(valor, float) and valor != valor):
        return None
    return valor if isinstance(valor, date) and not isinstance(valor, datetime) else date.fromisoformat(str(valor)[:10])


def aparece_em(data_agendada, dias=DIAS_ANTES):
    """Dia útil em que o pedido agendado volta para as listas de faturar (`dias` dias úteis antes da entrega)."""
    import numpy as np
    d = _dia(data_agendada)
    return None if d is None else np.busday_offset(d, -dias, roll="backward").astype(date)


def cedo_demais(data_agendada, hoje, dias=DIAS_ANTES):
    """True = entrega a mais de `dias` dias úteis de hoje: o pedido fica fora das listas de faturar por enquanto.
    Sem data, data de hoje ou já passada: False (aparece normalmente)."""
    a = aparece_em(data_agendada, dias)
    return a is not None and hoje < a


def texto(info):
    """Texto da coluna Agendamento para um pedido marcado: "📅 05/12 09:00" ou "⏳ Aguardando agendamento"."""
    if info and info.get("data_agendada"):
        d = date.fromisoformat(info["data_agendada"][:10])
        return f"📅 {d:%d/%m}" + (f" {info['hora']}" if info.get("hora") else "")
    return "⏳ Aguardando agendamento"
