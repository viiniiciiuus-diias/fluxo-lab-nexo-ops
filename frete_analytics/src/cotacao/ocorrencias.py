"""Ocorrências com transportadoras: atraso, extravio, avaria... (pedido de 09/11).

Cada ocorrência tem um **histórico de eventos** (linha do tempo): o registro
inicial, cada contato/cobrança/resposta e a solução. Nada é apagado: um
registro feito por engano vira "anulada", com o motivo no histórico.

Desconto prometido (10/11): quando dá problema, a transportadora costuma dar
desconto nas próximas cotações. Fica anotado na ocorrência (valor e/ou texto)
até ser marcado como usado, e aparece como lembrete ao cotar com ela.

Fica no banco próprio deste projeto (data/cotacoes.db, fora do Git), em
tabelas separadas das cotações. NF e pedido são opcionais; o nome do cliente
não é gravado aqui (aparece na tela, lido do banco do faturamento pela NF).
"""
from datetime import date, datetime

from . import registro

# Lista inicial para escolher na tela; "Outro" cobre o que não estiver aqui.
TIPOS = (
    "Atraso na entrega",
    "Extravio",
    "Avaria",
    "Falta de volume",
    "Coleta não realizada",
    "Entrega no endereço errado",
    "Devolução / recusa",
    "Cobrança indevida",
    "Outro",
)

ABERTA = "aberta"
EM_ANDAMENTO = "em andamento"
RESOLVIDA = "resolvida"
ANULADA = "anulada"
SITUACOES = (ABERTA, EM_ANDAMENTO, RESOLVIDA, ANULADA)
ENCERRADAS = (RESOLVIDA, ANULADA)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ocorrencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transportadora TEXT NOT NULL,
    tipo TEXT NOT NULL,
    data_ocorrencia TEXT NOT NULL,
    nf INTEGER,
    pedido INTEGER,
    descricao TEXT,
    situacao TEXT NOT NULL DEFAULT 'aberta',
    prejuizo REAL,
    ressarcido REAL,
    criada_em TEXT NOT NULL,
    atualizada_em TEXT NOT NULL,
    encerrada_em TEXT
);
CREATE TABLE IF NOT EXISTS ocorrencia_eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ocorrencia_id INTEGER NOT NULL REFERENCES ocorrencias(id),
    data TEXT NOT NULL,
    texto TEXT NOT NULL,
    situacao TEXT,
    registrado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ocorrencias_transp ON ocorrencias (transportadora);
CREATE INDEX IF NOT EXISTS ix_ocorrencia_eventos ON ocorrencia_eventos (ocorrencia_id);
"""


COLUNAS_CREDITO = {
    "credito_valor": "REAL",
    "credito_descricao": "TEXT",
    "credito_prometido_em": "TEXT",
    "credito_usado_em": "TEXT",
    "credito_usado_pedido": "INTEGER",
}


def conectar(db_path=None):
    conn = registro.conectar(db_path)
    conn.executescript(ESQUEMA)
    existentes = {r[1] for r in conn.execute("PRAGMA table_info(ocorrencias)")}
    for coluna, tipo in COLUNAS_CREDITO.items():      # só acrescenta (banco já existente)
        if coluna not in existentes:
            conn.execute(f"ALTER TABLE ocorrencias ADD COLUMN {coluna} {tipo}")
    conn.commit()
    return conn


def prometer_desconto(conn, ocorrencia_id, valor=None, descricao=None):
    """Anota o desconto/crédito prometido pela transportadora (fica pendente até ser usado)."""
    descricao = (descricao or "").strip() or None
    valor = _valor(valor)
    if not valor and not descricao:
        raise ValueError("Informe o valor ou descreva o desconto prometido.")
    texto = "Desconto prometido: " + " · ".join(
        x for x in [f"R$ {valor:.2f}".replace(".", ",") if valor else "", descricao or ""] if x)
    conn.execute(
        """UPDATE ocorrencias SET credito_valor = ?, credito_descricao = ?, credito_prometido_em = ?,
               credito_usado_em = NULL, credito_usado_pedido = NULL WHERE id = ?""",
        (valor, descricao, registro.agora(), int(ocorrencia_id)))
    adicionar_evento(conn, ocorrencia_id, texto)


def usar_desconto(conn, ocorrencia_id, pedido=None):
    """Marca o desconto como usado (opcionalmente em qual pedido)."""
    linha = conn.execute("SELECT credito_prometido_em, credito_usado_em FROM ocorrencias WHERE id = ?",
                         (int(ocorrencia_id),)).fetchone()
    if linha is None or not linha[0]:
        raise ValueError("Esta ocorrência não tem desconto prometido.")
    if linha[1]:
        raise ValueError("Este desconto já foi usado.")
    conn.execute("UPDATE ocorrencias SET credito_usado_em = ?, credito_usado_pedido = ? WHERE id = ?",
                 (registro.agora(), int(pedido) if pedido else None, int(ocorrencia_id)))
    adicionar_evento(conn, ocorrencia_id, "Desconto usado" + (f" no pedido {int(pedido)}" if pedido else ""))


def descontos_pendentes(conn, transportadora=None):
    """Descontos prometidos e ainda não usados (ocorrências anuladas ficam fora)."""
    sql = """SELECT id, transportadora, tipo, data_ocorrencia, nf, credito_valor, credito_descricao,
                    credito_prometido_em
             FROM ocorrencias
             WHERE credito_prometido_em IS NOT NULL AND credito_usado_em IS NULL AND situacao <> 'anulada'"""
    params = []
    if transportadora:
        sql += " AND transportadora = ?"
        params.append(transportadora.strip().upper())
    return [dict(r) for r in conn.execute(sql + " ORDER BY credito_prometido_em", params)]


def _data(valor):
    if valor is None or valor == "":
        return date.today().isoformat()
    if isinstance(valor, (date, datetime)):
        return valor.strftime("%Y-%m-%d")
    return date.fromisoformat(str(valor)[:10]).isoformat()


def _valor(v):
    if v is None or v == "":
        return None
    v = float(v)
    if v < 0:
        raise ValueError("Valor não pode ser negativo.")
    return v


def registrar(conn, transportadora, tipo, data_ocorrencia=None, nf=None, pedido=None, descricao=None,
              prejuizo=None):
    """Abre uma ocorrência. Devolve o id. O 1º evento do histórico é o registro."""
    transportadora = (transportadora or "").strip().upper()
    if not transportadora:
        raise ValueError("Informe a transportadora.")
    if tipo not in TIPOS:
        raise ValueError(f"Tipo inválido: {tipo}")
    descricao = (descricao or "").strip() or None
    if tipo == "Outro" and not descricao:
        raise ValueError("Tipo \"Outro\": descreva o que aconteceu.")
    quando = _data(data_ocorrencia)
    agora = registro.agora()
    cur = conn.execute(
        """INSERT INTO ocorrencias (transportadora, tipo, data_ocorrencia, nf, pedido, descricao, situacao,
                                    prejuizo, criada_em, atualizada_em)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (transportadora, tipo, quando, int(nf) if nf else None, int(pedido) if pedido else None,
         descricao, ABERTA, _valor(prejuizo), agora, agora),
    )
    oid = cur.lastrowid
    conn.execute(
        "INSERT INTO ocorrencia_eventos (ocorrencia_id, data, texto, situacao, registrado_em) VALUES (?, ?, ?, ?, ?)",
        (oid, quando, f"Registrada: {tipo}" + (f". {descricao}" if descricao else ""), ABERTA, agora),
    )
    conn.commit()
    return oid


def adicionar_evento(conn, ocorrencia_id, texto, nova_situacao=None, data_evento=None, ressarcido=None):
    """Acrescenta um evento ao histórico (contato, resposta, solução...).

    `nova_situacao` muda a situação da ocorrência; resolvida/anulada grava a
    data de encerramento, e voltar para aberta/em andamento a reabre.
    `ressarcido` (R$) atualiza o valor recebido de volta da transportadora.
    """
    texto = (texto or "").strip()
    if not texto:
        raise ValueError("Escreva o que aconteceu.")
    atual = conn.execute("SELECT situacao FROM ocorrencias WHERE id = ?", (int(ocorrencia_id),)).fetchone()
    if atual is None:
        raise ValueError(f"Ocorrência {ocorrencia_id} não existe.")
    if nova_situacao is not None and nova_situacao not in SITUACOES:
        raise ValueError(f"Situação inválida: {nova_situacao}")
    if nova_situacao == ANULADA and len(texto) < 5:
        raise ValueError("Para anular, diga o motivo.")
    agora = registro.agora()
    situacao = nova_situacao or atual["situacao"]
    conn.execute(
        "INSERT INTO ocorrencia_eventos (ocorrencia_id, data, texto, situacao, registrado_em) VALUES (?, ?, ?, ?, ?)",
        (int(ocorrencia_id), _data(data_evento), texto, nova_situacao, agora),
    )
    conn.execute(
        """UPDATE ocorrencias SET situacao = ?, atualizada_em = ?,
               encerrada_em = CASE WHEN ? IN ('resolvida', 'anulada') THEN COALESCE(encerrada_em, ?) ELSE NULL END,
               ressarcido = COALESCE(?, ressarcido)
           WHERE id = ?""",
        (situacao, agora, situacao, agora, _valor(ressarcido), int(ocorrencia_id)),
    )
    conn.commit()


def listar(conn, transportadora=None, situacoes=None):
    """Ocorrências (mais recentes primeiro) com o nº de eventos e o último."""
    sql = """SELECT o.*,
                    (SELECT COUNT(*) FROM ocorrencia_eventos e WHERE e.ocorrencia_id = o.id) AS eventos,
                    (SELECT e.texto FROM ocorrencia_eventos e WHERE e.ocorrencia_id = o.id
                      ORDER BY e.data DESC, e.id DESC LIMIT 1) AS ultimo_evento
             FROM ocorrencias o WHERE 1 = 1"""
    params = []
    if transportadora:
        sql += " AND o.transportadora = ?"
        params.append(transportadora.strip().upper())
    if situacoes:
        sql += f" AND o.situacao IN ({','.join('?' * len(situacoes))})"
        params.extend(situacoes)
    sql += " ORDER BY o.data_ocorrencia DESC, o.id DESC"
    return [dict(r) for r in conn.execute(sql, params)]


def eventos(conn, ocorrencia_id):
    """Histórico de uma ocorrência, na ordem em que aconteceu."""
    return [dict(r) for r in conn.execute(
        "SELECT data, texto, situacao, registrado_em FROM ocorrencia_eventos WHERE ocorrencia_id = ? "
        "ORDER BY data, id", (int(ocorrencia_id),))]


def resumo_por_transportadora(conn):
    """Totais por transportadora (anuladas ficam fora)."""
    return [dict(r) for r in conn.execute(
        """SELECT transportadora,
                  COUNT(*) AS ocorrencias,
                  SUM(situacao IN ('aberta', 'em andamento')) AS em_aberto,
                  SUM(tipo = 'Atraso na entrega') AS atrasos,
                  SUM(tipo = 'Extravio') AS extravios,
                  SUM(tipo = 'Avaria') AS avarias,
                  SUM(tipo NOT IN ('Atraso na entrega', 'Extravio', 'Avaria')) AS outras,
                  COALESCE(SUM(prejuizo), 0) AS prejuizo,
                  COALESCE(SUM(ressarcido), 0) AS ressarcido,
                  MAX(data_ocorrencia) AS ultima
           FROM ocorrencias WHERE situacao <> 'anulada'
           GROUP BY transportadora ORDER BY ocorrencias DESC, transportadora""")]
