"""Migração das recusas e substitutas (04/12; revisão técnica aprovada pelo usuário).

Nunca roda sozinha: a página Devoluções só LÊ. Este script é rodado à mão, primeiro na homologação e, na produção,
só numa promoção autorizada pelo usuário.

    venv\\Scripts\\python.exe -m scripts.migrar_recusas                 (simulação: mostra o que faria)
    venv\\Scripts\\python.exe -m scripts.migrar_recusas --gravar        (backup + migração + conferência)
    venv\\Scripts\\python.exe -m scripts.migrar_recusas --reverter --gravar   (rollback da estrutura, com backup)

O que faz com --gravar:
1. backup pela API do SQLite em data/backups/faturamento_antes_recusas_<data>.db e confere a cópia
   (PRAGMA integrity_check + mesma contagem de linhas de todas as tabelas);
2. `recusas.migrar`: 3 colunas novas em devolucoes_sem_xml (aceitam vazio), 2 índices únicos parciais, 2 triggers e a
   tabela devolucoes_edicoes, numa transação só (falhou = nada muda);
3. confere de novo: integrity_check, contagem de linhas das tabelas antigas, os registros antigos campo a campo e o
   faturamento de cada mês (tem que ser idêntico).
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils import recusas  # noqa: E402
from dashboard.utils.paths import DB_PATH  # noqa: E402

SQL_FATURAMENTO_MES = """
    SELECT substr(n.data, 1, 7) AS mes, ROUND(SUM(n.valor_total), 2), COUNT(*)
    FROM notas n
    WHERE n.status = 'AUTORIZADA'
      AND EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA')
      AND CAST(n.numero AS INTEGER) NOT IN (SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL)
    GROUP BY mes ORDER BY mes"""


def _contagens(conn):
    tabelas = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tabelas}


def _foto(conn):
    """O que não pode mudar: linhas de cada tabela, registros antigos e faturamento por mês."""
    def tuplas(sql):
        return [tuple(r) for r in conn.execute(sql).fetchall()]

    return {
        "contagens": _contagens(conn),
        "registros": tuplas("SELECT id, nf_venda, nf_devolucao, motivo, registrada_em, desfeita_em "
                            "FROM devolucoes_sem_xml ORDER BY id"),
        "meses": tuplas(SQL_FATURAMENTO_MES),
        "justificativas": tuplas("SELECT numero, motivo, ativo FROM numeracao_desconsiderada ORDER BY numero"),
    }


def _integridade(conn):
    return conn.execute("PRAGMA integrity_check").fetchone()[0]


def fazer_backup(conn, banco: Path, sufixo="antes_recusas"):
    destino = banco.parent / "backups" / f"faturamento_{sufixo}_{datetime.now():%Y%m%d_%H%M%S}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    conn.commit()
    copia = sqlite3.connect(destino)
    conn.backup(copia)
    ok = _integridade(copia)
    iguais = _contagens(copia) == _contagens(conn)
    copia.close()
    if ok != "ok" or not iguais:
        raise RuntimeError(f"Backup não conferiu (integrity_check={ok}, contagens iguais={iguais}): nada foi alterado.")
    return destino


def migrar(banco: Path, gravar: bool, por="script migrar_recusas", saida=print):
    conn = sqlite3.connect(banco, timeout=60)
    try:
        falta = recusas.faltando(conn)
        saida(f"Banco: {banco}")
        if not falta:
            saida("Nada a fazer: a estrutura das recusas já existe.")
            return {"feito": [], "backup": None}
        saida("Vai criar: " + ", ".join(falta))
        dup = recusas.duplicados(conn)
        if dup:
            raise RuntimeError("Valores repetidos impedem a migração: " + "; ".join(dup))
        n = conn.execute("SELECT COUNT(*), TOTAL(desfeita_em IS NULL) FROM devolucoes_sem_xml").fetchone()
        saida(f"Registros atuais em devolucoes_sem_xml: {n[0]} ({int(n[1])} ativos): ficam como estão, situação "
              "\"Aguardando identificação\".")
        if not gravar:
            saida("SIMULAÇÃO: nada foi gravado. Para gravar: --gravar")
            return {"feito": [], "backup": None}
        antes = _foto(conn)
        if _integridade(conn) != "ok":
            raise RuntimeError("O banco já está com problema de integridade: migração cancelada.")
        destino = fazer_backup(conn, banco)
        saida(f"Backup conferido: {destino}")
        feito = recusas.migrar(conn, por=por)
        depois = _foto(conn)
        problemas = []
        if _integridade(conn) != "ok":
            problemas.append("integrity_check falhou")
        novas = {recusas.HISTORICO}
        if {t: c for t, c in depois["contagens"].items() if t not in novas} != antes["contagens"]:
            problemas.append("contagem de linhas mudou")
        for chave in ("registros", "meses", "justificativas"):
            if depois[chave] != antes[chave]:
                problemas.append(f"{chave} mudaram")
        if recusas.faltando(conn):
            problemas.append("ainda falta: " + ", ".join(recusas.faltando(conn)))
        if problemas:
            raise RuntimeError("Conferência falhou depois da migração (" + "; ".join(problemas) + "). Restaure o backup "
                               f"{destino} (com o painel parado) e avise.")
        saida("Migração feita e conferida: integridade ok, mesmas linhas, registros antigos iguais, faturamento de "
              f"cada mês igual ({len(antes['meses'])} meses).")
        return {"feito": feito, "backup": destino}
    finally:
        conn.close()


def reverter(banco: Path, gravar: bool, saida=print):
    """Rollback da ESTRUTURA (o caminho preferido é não reverter: o código antigo ignora as colunas novas).
    Tira triggers e índices, remove as 3 colunas e RENOMEIA o histórico (não apaga). Com backup antes."""
    conn = sqlite3.connect(banco, timeout=60)
    try:
        cols = recusas._colunas(conn)
        presentes = [c for c in recusas.COLUNAS_NOVAS if c in cols]
        tem_hist = recusas._existe(conn, recusas.HISTORICO)
        saida(f"Banco: {banco}\nColunas a remover: {presentes or 'nenhuma'}; histórico a renomear: {tem_hist}")
        if "nf_substituta" in cols:
            n = conn.execute("SELECT COUNT(*) FROM devolucoes_sem_xml WHERE nf_substituta IS NOT NULL OR "
                             "somente_recusa = 1").fetchone()[0]
            if n:
                saida(f"ATENÇÃO: {n} registro(s) com substituta/somente recusa: esses campos ficam só no histórico "
                      "renomeado e no backup.")
        if not gravar:
            saida("SIMULAÇÃO: nada foi gravado. Para reverter: --reverter --gravar")
            return None
        destino = fazer_backup(conn, banco, "antes_reverter_recusas")
        saida(f"Backup conferido: {destino}")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for nome in ("trg_recusa_insert", "trg_recusa_update"):
                conn.execute(f"DROP TRIGGER IF EXISTS {nome}")
            for nome in ("idx_recusa_substituta", "idx_recusa_entrada", "idx_devolucoes_edicoes"):
                conn.execute(f"DROP INDEX IF EXISTS {nome}")
            for c in presentes:
                conn.execute(f"ALTER TABLE devolucoes_sem_xml DROP COLUMN {c}")
            if tem_hist:
                conn.execute(f"ALTER TABLE {recusas.HISTORICO} RENAME TO "
                             f"{recusas.HISTORICO}_retirada_{datetime.now():%Y%m%d_%H%M%S}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        saida(f"Estrutura revertida. integrity_check: {_integridade(conn)}")
        return destino
    finally:
        conn.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--gravar", action="store_true", help="grava de verdade (sem isso, só simula)")
    p.add_argument("--reverter", action="store_true", help="rollback da estrutura (com --gravar)")
    p.add_argument("--banco", type=Path, default=DB_PATH, help=f"padrão: {DB_PATH}")
    a = p.parse_args(argv)
    try:
        if a.reverter:
            reverter(a.banco, a.gravar)
        else:
            migrar(a.banco, a.gravar)
    except RuntimeError as erro:
        print(f"ERRO: {erro}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
