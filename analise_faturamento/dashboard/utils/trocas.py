"""Notas de DEVOLUÇÃO/TROCA (04/12, pedido do usuário).

Exemplo: o cliente devolveu a NF 280120 (nota de devolução dele) e a empresa refez a nota sem os descontos (o estado do cliente
cobra ICMS até sobre o desconto): NF 281210, condição "126 - DEVOLUCAO". O cliente continua pagando os boletos da 280120.
Sem esta marca, os mesmos R$ 4.321,50 contavam duas vezes no faturamento (outubro e dezembro) e a gestora podia confundir.

Regras do usuário (04/12):
- a nota nova de troca/substituição **não soma no faturamento líquido** (a primeira nota já foi faturada): aparece como
  linha informativa "Devolução/Troca" nos cards e nos relatórios;
- o boleto pode continuar o da nota original (como neste caso) ou ser cancelado/refeito (troca por avaria, por exemplo):
  fica anotado em `boleto`;
- a mercadoria pode não sair de novo (só faturamento, como neste caso): `sai_mercadoria = 0` tira a nota do romaneio, da
  aba Fretes e do aviso de canhoto.

Tabela `notas_troca` no faturamento.db, criada na 1ª marcação com backup do banco (fora das migrações do db.py, como
`pedidos_observacoes`). Nada é apagado: desfazer marca `desfeito_em`.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from .db import now_iso

TABELA = "notas_troca"
SQL_TABELA = f"""CREATE TABLE IF NOT EXISTS {TABELA} (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    nf_original INTEGER,
    motivo TEXT NOT NULL DEFAULT '',
    boleto TEXT NOT NULL DEFAULT 'original',
    sai_mercadoria INTEGER NOT NULL DEFAULT 0,
    observacao TEXT NOT NULL DEFAULT '',
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
)"""

TROCA = "TROCA"                         # tipo_operacao dos itens da nota de troca (não é "VENDA": sai das contas)
MOTIVOS = ["Correção da nota (desconto/ICMS)", "Avaria", "Produto errado", "Outro"]
BOLETOS = {"original": "Continua o boleto da nota original",
           "cancelado": "Boleto da original cancelado (nota nova sem boleto)",
           "novo": "Boleto novo nesta nota"}


def _tem(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (TABELA,)).fetchone() is not None


def _preparar(conn):
    if _tem(conn):
        return
    conn.commit()                    # sem o commit, o backup da mesma conexão espera para sempre (lição de 02/12)
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        destino = Path(caminho).parent / "backups" / f"faturamento_antes_notas_troca_{datetime.now():%Y%m%d_%H%M%S}.db"
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    conn.execute(SQL_TABELA)
    conn.commit()


def ativas(conn):
    """{nf: {nf_original, motivo, boleto, sai_mercadoria, observacao, marcado_em, marcado_por}}."""
    if not _tem(conn):
        return {}
    cols = ["nf", "nf_original", "motivo", "boleto", "sai_mercadoria", "observacao", "marcado_em", "marcado_por"]
    return {int(r[0]): dict(zip(cols[1:], r[1:])) for r in conn.execute(
        f"SELECT {', '.join(cols)} FROM {TABELA} WHERE desfeito_em IS NULL ORDER BY id")}


def nfs_troca(conn):
    """Conjunto das NFs marcadas como devolução/troca (saem do faturamento)."""
    return set(ativas(conn))


def nfs_sem_saida(conn):
    """NFs de troca cuja mercadoria não sai de novo (fora do romaneio, da aba Fretes e do aviso de canhoto)."""
    return {nf for nf, a in ativas(conn).items() if not a["sai_mercadoria"]}


def nfs_sem_boleto_proprio(conn):
    """NFs de troca que não devem ter boleto próprio (continua o da original, ou foi cancelado)."""
    return {nf for nf, a in ativas(conn).items() if a["boleto"] != "novo"}


def _nota(conn, nf):
    return conn.execute(
        """SELECT CAST(numero AS INTEGER), status, substr(data, 1, 10), documento_destinatario, valor_total,
                  EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao IN ('VENDA', 'BONIFICACAO'))
           FROM notas n WHERE CAST(numero AS INTEGER) = ? ORDER BY id DESC LIMIT 1""", (int(nf),)).fetchone()


def conferir(conn, nf, nf_original=None):
    """Dados para a tela antes de gravar: {nf: (...), original: (...), avisos: [...]}. Erros viram ValueError em marcar."""
    n = _nota(conn, nf)
    o = _nota(conn, nf_original) if nf_original else None
    avisos = []
    if n and o:
        if str(n[3] or "")[:8] != str(o[3] or "")[:8]:
            avisos.append("O cliente da nota original é outro (raiz do CNPJ diferente). Confira os números.")
        if abs(float(n[4] or 0) - float(o[4] or 0)) > 0.01:
            avisos.append(f"Valores diferentes: troca R$ {float(n[4] or 0):,.2f} x original R$ {float(o[4] or 0):,.2f}."
                          .replace(",", "X").replace(".", ",").replace("X", "."))
    return {"nf": n, "original": o, "avisos": avisos}


def marcar(conn, nf, nf_original, motivo, boleto="original", sai_mercadoria=False, observacao="", por=""):
    """Marca a NF como devolução/troca (sai do faturamento). Devolve o id da marcação."""
    nf = int(nf)
    nf_original = int(nf_original) if nf_original not in (None, "") else None
    n = _nota(conn, nf)
    if not n:
        raise ValueError(f"NF {nf} não está no banco.")
    if n[1] != "AUTORIZADA":
        raise ValueError(f"NF {nf} não está autorizada ({n[1]}).")
    if not n[5]:
        raise ValueError(f"NF {nf} não tem itens de venda: não entra no faturamento, não precisa marcar.")
    if nf_original is not None:
        if nf_original == nf:
            raise ValueError("A nota original tem que ser outra.")
        if not _nota(conn, nf_original):
            raise ValueError(f"NF original {nf_original} não está no banco.")
    if not str(motivo or "").strip():
        raise ValueError("Informe o motivo.")
    if boleto not in BOLETOS:
        raise ValueError(f"Boleto inválido: {boleto}")
    from .recusas import nfs_substitutas     # 04/12: a substituta de uma recusa tem que somar (não pode ser troca)
    if nf in nfs_substitutas(conn):
        raise ValueError(f"NF {nf} é a substituta de uma nota recusada (Recusas do cliente): ela tem que somar no "
                         "faturamento. Confira o número ou corrija a recusa antes.")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'devolucoes_sem_xml'").fetchone() and conn.execute(
            "SELECT 1 FROM devolucoes_sem_xml WHERE nf_venda = ? AND desfeita_em IS NULL", (nf,)).fetchone():
        raise ValueError(f"NF {nf} está registrada como recusada pelo cliente: já está fora do faturamento.")
    _preparar(conn)
    if nf in ativas(conn):
        raise ValueError(f"NF {nf} já está marcada como devolução/troca.")
    cur = conn.execute(
        f"""INSERT INTO {TABELA} (nf, nf_original, motivo, boleto, sai_mercadoria, observacao, marcado_em, marcado_por)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (nf, nf_original, str(motivo).strip(), boleto, 1 if sai_mercadoria else 0, str(observacao or "").strip(),
         now_iso(), por or ""))
    conn.commit()
    return cur.lastrowid


def desfazer(conn, nf):
    """A nota volta a contar no faturamento (a linha fica guardada com desfeito_em)."""
    if not _tem(conn):
        return 0
    n = conn.execute(f"UPDATE {TABELA} SET desfeito_em = ? WHERE nf = ? AND desfeito_em IS NULL",
                     (now_iso(), int(nf))).rowcount
    conn.commit()
    return n


def lista(conn):
    """DataFrame das marcações ativas com os dados das duas notas (para a página e o relatório)."""
    cols = ["NF", "Emissão", "Cliente", "Valor", "Substitui a NF", "Emissão da original", "Motivo", "Boleto",
            "Mercadoria sai?", "Observação", "Marcado em", "Por"]
    if not _tem(conn):
        return pd.DataFrame(columns=cols)
    df = pd.read_sql_query(
        f"""SELECT t.nf, substr(n.data, 1, 10) AS emissao, n.destinatario, n.valor_total, t.nf_original,
                   substr(o.data, 1, 10) AS emissao_original, t.motivo, t.boleto, t.sai_mercadoria, t.observacao,
                   t.marcado_em, t.marcado_por
            FROM {TABELA} t
            LEFT JOIN notas n ON CAST(n.numero AS INTEGER) = t.nf AND n.status = 'AUTORIZADA'
            LEFT JOIN notas o ON CAST(o.numero AS INTEGER) = t.nf_original AND o.status = 'AUTORIZADA'
            WHERE t.desfeito_em IS NULL ORDER BY t.nf DESC""", conn)
    df.columns = cols
    df["Boleto"] = df["Boleto"].map(BOLETOS).fillna(df["Boleto"])
    df["Mercadoria sai?"] = df["Mercadoria sai?"].map({1: "sim", 0: "não"})
    for c in ("Emissão", "Emissão da original"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df["Marcado em"] = pd.to_datetime(df["Marcado em"], errors="coerce")
    return df


def marcar_itens(itens, nfs):
    """Itens de venda e bonificação das notas de troca viram TROCA (saem de todas as contas de faturamento, que filtram
    tipo_operacao == "VENDA"), sem mexer no que está gravado."""
    if not nfs or itens.empty:
        return itens
    numeros = pd.to_numeric(itens["numero"], errors="coerce")
    alvo = numeros.isin(nfs) & itens["tipo_operacao"].isin(["VENDA", "BONIFICACAO"])
    itens = itens.copy()
    itens.loc[alvo, "tipo_operacao"] = TROCA
    return itens
