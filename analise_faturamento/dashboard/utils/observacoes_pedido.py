"""Observações do pedido (16/12, pedido do usuário): uma só fonte para o Faturar e a Consulta de pedido.

Reaproveita a tabela `pedidos_observacoes` (02/12), que já guarda a observação da mensagem de liberação: a observação é
do PEDIDO (número), não da tela nem da etapa, então continua valendo quando o status muda. Colunas novas (ALTER TABLE
ADD COLUMN, com backup do banco antes, na 1ª gravação): categoria, autor, atencao, resolvida_em/por, editada_em.
Histórico à parte (`pedidos_observacoes_historico`): cada criação, edição (texto antes e depois), resolução e
reabertura, com quem e quando. Nada é apagado; a linha antiga da liberação continua igual.

Regras:
- observação não bloqueia o faturamento: só avisa (a decisão é de quem fatura);
- a mesma observação aberta no mesmo pedido não duplica;
- "resolvida" sai do destaque, mas fica no histórico e na consulta.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from . import fila_pedidos as fila_p

TABELA = "pedidos_observacoes"
HISTORICO = "pedidos_observacoes_historico"
CATEGORIAS = {"operacional": "Operacional", "comercial": "Comercial", "financeira": "Financeira", "fiscal": "Fiscal"}
COLUNAS_NOVAS = [
    ("categoria", "TEXT NOT NULL DEFAULT 'operacional'"),
    ("autor", "TEXT NOT NULL DEFAULT ''"),
    ("atencao", "INTEGER NOT NULL DEFAULT 1"),      # 1 = precisa de atenção antes de faturar
    ("resolvida_em", "TEXT"),
    ("resolvida_por", "TEXT NOT NULL DEFAULT ''"),
    ("editada_em", "TEXT"),
]
TABELA_HISTORICO = f"""CREATE TABLE IF NOT EXISTS {HISTORICO} (
    id INTEGER PRIMARY KEY,
    observacao_id INTEGER NOT NULL REFERENCES {TABELA}(id),
    numero INTEGER NOT NULL,
    acao TEXT NOT NULL,
    texto_antes TEXT,
    texto_depois TEXT,
    quando TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT ''
)"""
LIMITE = 500       # caracteres por observação
ROTULO_ACAO = {"criada": "Criada", "editada": "Editada", "resolvida": "Marcada como resolvida",
               "reaberta": "Reaberta", "desfeita": "Desfeita"}


def _agora(agora=None):
    return (agora or datetime.now()).replace(microsecond=0).isoformat(timespec="seconds")


def _tem(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _colunas(conn):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({TABELA})")} if _tem(conn, TABELA) else set()


def estrutura_completa(conn):
    return _tem(conn, HISTORICO) and {c for c, _ in COLUNAS_NOVAS} <= _colunas(conn)


def _backup(conn, nome):
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if not caminho:
        return None
    destino = Path(caminho).parent / "backups" / f"{nome}_{datetime.now():%Y%m%d_%H%M%S}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    copia = sqlite3.connect(destino)
    try:
        conn.backup(copia)
    finally:
        copia.close()
    return destino


def preparar(conn):
    """Cria/amplia a estrutura na 1ª gravação (backup do banco antes; só acrescenta colunas e uma tabela)."""
    fila_p._preparar_obs(conn)
    if estrutura_completa(conn):
        return
    conn.commit()           # sem transação aberta, o backup não espera
    _backup(conn, "faturamento_antes_observacoes_v2")
    tem = _colunas(conn)
    for nome, tipo in COLUNAS_NOVAS:
        if nome not in tem:
            conn.execute(f"ALTER TABLE {TABELA} ADD COLUMN {nome} {tipo}")
    conn.execute(TABELA_HISTORICO)
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{HISTORICO}_numero ON {HISTORICO}(numero)")
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABELA}_numero ON {TABELA}(numero)")
    conn.commit()


def _limpar(texto):
    return " ".join(str(texto or "").split())[:LIMITE]


def _hist(conn, id_, numero, acao, antes, depois, quando, por):
    conn.execute(f"INSERT INTO {HISTORICO} (observacao_id, numero, acao, texto_antes, texto_depois, quando, por) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (id_, int(numero), acao, antes, depois, quando, por or ""))


def adicionar(conn, numero, texto, categoria="operacional", atencao=True, por="", agora=None):
    """Grava a observação do pedido. Devolve (id, nova?): a mesma observação aberta não duplica."""
    texto = _limpar(texto)
    if not texto:
        raise ValueError("Escreva a observação.")
    if categoria not in CATEGORIAS:
        raise ValueError("Categoria inválida.")
    numero = int(numero)
    if numero <= 0:
        raise ValueError("Número do pedido inválido.")
    preparar(conn)
    ja = conn.execute(f"SELECT id FROM {TABELA} WHERE numero = ? AND texto = ? AND desfeita_em IS NULL "
                      "AND resolvida_em IS NULL", (numero, texto)).fetchone()
    if ja:
        return ja[0], False
    quando = _agora(agora)
    cur = conn.execute(f"INSERT INTO {TABELA} (numero, texto, origem, registrada_em, categoria, autor, atencao) "
                       "VALUES (?, ?, 'portal', ?, ?, ?, ?)", (numero, texto, quando, categoria, por or "", int(bool(atencao))))
    _hist(conn, cur.lastrowid, numero, "criada", None, texto, quando, por)
    conn.commit()
    return cur.lastrowid, True


def _linha(conn, id_):
    r = conn.execute(f"SELECT id, numero, texto, resolvida_em, desfeita_em FROM {TABELA} WHERE id = ?", (int(id_),)).fetchone()
    if not r:
        raise ValueError("Observação não encontrada.")
    return r


def editar(conn, id_, texto, por="", atencao=None, categoria=None, agora=None):
    """Troca o texto (o antigo fica no histórico). Não mexe em observação desfeita."""
    preparar(conn)
    _, numero, antes, _, desfeita = _linha(conn, id_)
    if desfeita:
        raise ValueError("Observação desfeita não pode ser editada.")
    texto = _limpar(texto)
    if not texto:
        raise ValueError("A observação não pode ficar vazia.")
    if categoria is not None and categoria not in CATEGORIAS:
        raise ValueError("Categoria inválida.")
    quando = _agora(agora)
    mudou = False
    if texto != antes:
        conn.execute(f"UPDATE {TABELA} SET texto = ?, editada_em = ? WHERE id = ?", (texto, quando, int(id_)))
        _hist(conn, int(id_), numero, "editada", antes, texto, quando, por)
        mudou = True
    extra = []
    if atencao is not None:
        conn.execute(f"UPDATE {TABELA} SET atencao = ? WHERE id = ? AND atencao <> ?", (int(bool(atencao)), int(id_), int(bool(atencao))))
        if conn.execute("SELECT changes()").fetchone()[0]:
            extra.append("exige atenção" if atencao else "só informativa")
    if categoria is not None:
        conn.execute(f"UPDATE {TABELA} SET categoria = ? WHERE id = ? AND categoria <> ?", (categoria, int(id_), categoria))
        if conn.execute("SELECT changes()").fetchone()[0]:
            extra.append(f"categoria {CATEGORIAS[categoria].lower()}")
    if extra:
        _hist(conn, int(id_), numero, "editada", None, "; ".join(extra), quando, por)
        mudou = True
    conn.commit()
    return mudou


def resolver(conn, id_, por="", agora=None):
    preparar(conn)
    _, numero, texto, resolvida, desfeita = _linha(conn, id_)
    if resolvida or desfeita:
        return False
    quando = _agora(agora)
    conn.execute(f"UPDATE {TABELA} SET resolvida_em = ?, resolvida_por = ? WHERE id = ?", (quando, por or "", int(id_)))
    _hist(conn, int(id_), numero, "resolvida", None, None, quando, por)
    conn.commit()
    return True


def reabrir(conn, id_, por="", agora=None):
    preparar(conn)
    _, numero, texto, resolvida, desfeita = _linha(conn, id_)
    if not resolvida or desfeita:
        return False
    quando = _agora(agora)
    conn.execute(f"UPDATE {TABELA} SET resolvida_em = NULL, resolvida_por = '' WHERE id = ?", (int(id_),))
    _hist(conn, int(id_), numero, "reaberta", None, None, quando, por)
    conn.commit()
    return True


# ---------------------------------------------------------------- leitura (aceita o banco ainda sem as colunas novas)

def listar(conn, numero, com_desfeitas=False):
    """Todas as observações do pedido, a mais antiga primeiro: [{id, texto, origem, registrada_em, categoria, autor,
    atencao, resolvida_em, resolvida_por, editada_em, desfeita_em, aberta}]."""
    if not _tem(conn, TABELA):
        return []
    tem = _colunas(conn)
    sel = ["id", "numero", "texto", "origem", "registrada_em", "desfeita_em"]
    extra = [c for c, _ in COLUNAS_NOVAS]
    sel += [c if c in tem else f"NULL AS {c}" for c in extra]
    filtro = "" if com_desfeitas else " AND desfeita_em IS NULL"
    linhas = conn.execute(f"SELECT {', '.join(sel)} FROM {TABELA} WHERE numero = ?{filtro} ORDER BY id",
                          (int(numero),)).fetchall()
    nomes = ["id", "numero", "texto", "origem", "registrada_em", "desfeita_em"] + extra
    saida = []
    for r in linhas:
        d = dict(zip(nomes, r))
        d["categoria"] = d["categoria"] or "operacional"
        d["autor"] = d["autor"] or ""
        d["atencao"] = True if d["atencao"] is None else bool(d["atencao"])
        d["aberta"] = d["resolvida_em"] is None and d["desfeita_em"] is None
        saida.append(d)
    return saida


def abertas(conn, numeros=None):
    """{pedido: [observação aberta, ...]} (não resolvidas nem desfeitas)."""
    if not _tem(conn, TABELA):
        return {}
    tem = _colunas(conn)
    filtro, args = "", ()
    if numeros is not None:
        numeros = sorted({int(n) for n in numeros})
        if not numeros:
            return {}
        filtro, args = f" AND numero IN ({','.join('?' * len(numeros))})", tuple(numeros)
    res = " AND resolvida_em IS NULL" if "resolvida_em" in tem else ""
    sel = ", ".join(c if c in tem else f"NULL AS {c}" for c in ("categoria", "autor", "atencao"))
    r = {}
    for id_, n, txt, origem, quando, cat, autor, atencao in conn.execute(
            f"SELECT id, numero, texto, origem, registrada_em, {sel} FROM {TABELA} WHERE desfeita_em IS NULL{res}"
            f"{filtro} ORDER BY id", args):
        r.setdefault(int(n), []).append({"id": id_, "texto": txt, "origem": origem, "registrada_em": quando,
                                          "categoria": cat or "operacional", "autor": autor or "",
                                          "atencao": True if atencao is None else bool(atencao)})
    return r


def historico(conn, numero):
    """[{quando, acao, por, texto_antes, texto_depois, observacao_id}] do pedido, do mais novo para o mais antigo.
    A criação das observações antigas (antes do histórico existir) entra pela data de registro."""
    saida = []
    ids_com_criacao = set()
    if _tem(conn, HISTORICO):
        for r in conn.execute(f"SELECT observacao_id, acao, texto_antes, texto_depois, quando, por FROM {HISTORICO} "
                              "WHERE numero = ? ORDER BY id", (int(numero),)):
            saida.append({"observacao_id": r[0], "acao": r[1], "texto_antes": r[2], "texto_depois": r[3],
                          "quando": r[4], "por": r[5]})
            if r[1] == "criada":
                ids_com_criacao.add(r[0])
    for o in listar(conn, numero, com_desfeitas=True):
        if o["id"] not in ids_com_criacao:
            saida.append({"observacao_id": o["id"], "acao": "criada", "texto_antes": None, "texto_depois": o["texto"],
                          "quando": o["registrada_em"], "por": o["autor"] or o["origem"]})
            if o["desfeita_em"]:
                saida.append({"observacao_id": o["id"], "acao": "desfeita", "texto_antes": o["texto"],
                              "texto_depois": None, "quando": o["desfeita_em"], "por": ""})
    return sorted(saida, key=lambda h: (h["quando"] or "", h["observacao_id"]), reverse=True)


def quem_registrou(o):
    """Texto curto de autoria: autor do portal ou a origem antiga ("mensagem de liberação")."""
    return o.get("autor") or o.get("origem") or "—"
