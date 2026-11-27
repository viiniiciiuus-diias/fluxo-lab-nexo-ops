"""Rateio de frete entre notas (veio do projeto rateio_frete, juntado em 06/11).

Uso: uma cotação que vale para mais de um frete (várias NFs na mesma viagem).
O frete é dividido proporcionalmente ao valor de cada nota, com Decimal e
arredondamento de centavos; a diferença dos centavos vai para a última nota,
para a soma fechar exatamente no valor do frete.

Os rateios salvos ficam em data/cotacoes.db (tabelas `rateios` e
`rateio_notas`) e alimentam o atualizador da planilha: a NF com rateio recebe
o valor rateado em VALOR DO FRETE. Rateio desfeito não é apagado (cancelado = 1).
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

ESQUEMA = """
CREATE TABLE IF NOT EXISTS rateios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    criado_em TEXT NOT NULL,
    transportadora TEXT,
    valor_frete REAL NOT NULL,
    observacao TEXT,
    cancelado INTEGER NOT NULL DEFAULT 0,
    cancelado_em TEXT
);
CREATE TABLE IF NOT EXISTS rateio_notas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rateio_id INTEGER NOT NULL REFERENCES rateios(id),
    nf INTEGER NOT NULL,
    valor_nf REAL NOT NULL,
    percentual REAL NOT NULL,
    valor_rateado REAL NOT NULL
);
"""


def arredondar_dinheiro(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validar_dados(valor_frete: Decimal, valores_notas: list) -> None:
    if valor_frete <= Decimal("0.00"):
        raise ValueError("O valor do frete deve ser maior que zero.")
    if not valores_notas:
        raise ValueError("É necessário informar pelo menos uma nota.")
    if any(valor <= Decimal("0.00") for valor in valores_notas):
        raise ValueError("Todos os valores das notas devem ser maiores que zero.")


def calcular_rateio(valor_frete, valores_notas):
    """Frete dividido pelo peso do valor de cada nota; a soma fecha no frete."""
    valor_frete = Decimal(str(valor_frete))
    valores_notas = [Decimal(str(v)) for v in valores_notas]
    validar_dados(valor_frete, valores_notas)
    total = sum(valores_notas)
    rateios = [arredondar_dinheiro(valor_frete * (v / total)) for v in valores_notas]
    diferenca = valor_frete - sum(rateios)
    if diferenca != Decimal("0.00"):
        rateios[-1] += diferenca
    return rateios


def preparar(conn):
    conn.executescript(ESQUEMA)


def salvar(conn, valor_frete, notas, transportadora=None, observacao=None):
    """notas = [(nf, valor_nf), ...]. Devolve o id do rateio salvo."""
    preparar(conn)
    if len({int(nf) for nf, _ in notas}) != len(notas):
        raise ValueError("A mesma NF apareceu duas vezes no rateio.")
    valores = [v for _, v in notas]
    rateado = calcular_rateio(valor_frete, valores)
    total = sum(Decimal(str(v)) for v in valores)
    cur = conn.execute(
        "INSERT INTO rateios (criado_em, transportadora, valor_frete, observacao) VALUES (?, ?, ?, ?)",
        (datetime.now().isoformat(timespec="seconds"), (transportadora or "").strip().upper() or None,
         float(valor_frete), (observacao or "").strip() or None),
    )
    rid = cur.lastrowid
    for (nf, v), r in zip(notas, rateado):
        conn.execute(
            "INSERT INTO rateio_notas (rateio_id, nf, valor_nf, percentual, valor_rateado) VALUES (?, ?, ?, ?, ?)",
            (rid, int(nf), float(v), float(Decimal(str(v)) / total * 100), float(r)),
        )
    conn.commit()
    return rid


def cancelar(conn, rateio_id):
    preparar(conn)
    conn.execute("UPDATE rateios SET cancelado = 1, cancelado_em = ? WHERE id = ?",
                 (datetime.now().isoformat(timespec="seconds"), int(rateio_id)))
    conn.commit()


def listar(conn):
    preparar(conn)
    return [dict(r) for r in conn.execute("""
        SELECT r.id, r.criado_em, r.transportadora, r.valor_frete, r.observacao,
               group_concat(n.nf, ', ') AS nfs, COUNT(n.id) AS notas
        FROM rateios r JOIN rateio_notas n ON n.rateio_id = r.id
        WHERE r.cancelado = 0 GROUP BY r.id ORDER BY r.id DESC""")]


def valores_por_nf(conn):
    """{nf: (valor_rateado, rateio_id, transportadora)} do rateio ativo mais recente de cada NF."""
    preparar(conn)
    resultado = {}
    for r in conn.execute("""
            SELECT n.nf, n.valor_rateado, r.id, r.transportadora FROM rateio_notas n
            JOIN rateios r ON r.id = n.rateio_id WHERE r.cancelado = 0 ORDER BY r.id"""):
        resultado[int(r[0])] = (float(r[1]), int(r[2]), r[3])
    return resultado
