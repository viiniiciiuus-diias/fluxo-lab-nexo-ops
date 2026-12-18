"""Robô de faturamento, Etapa 1: pedidos de FUNCIONÁRIO e INFLUENCER (série 01). Desenho aprovado pelo usuário em 09/12.

Regras do usuário (09/12):
- FUNCIONÁRIO: no portal aparece RETIRADA -> espécie CX, volume 1, transportadora vazia, série 01;
- INFLUENCER: no portal aparece CORREIOS -> espécie CX, volume 1, transportadora 000019 (com os zeros), série 01;
- qualquer outra combinação o robô não fatura e diz o motivo. Mais de 1 volume: fica para a pessoa (decisão minha:
  o usuário só falou de 1 volume).

Fases: 1a = esta lista (quem o robô faturaria e por quê); 1b = ENSAIO (o robô pesquisa o pedido, confere que não tem
NF, abre o Prep. Doc. Saída e CANCELA na 1ª tela, ou reconhece o erro "ordem(ns) de separação não concluída(s)").
Nenhuma fase daqui gera nota. Gerar a nota (1c) só com nova aprovação do usuário.

Tabela `robo_faturamento` no faturamento.db (uma linha por tarefa pedida pela página; o robô pega as que estão sem
resultado). Criada no 1º pedido, com backup do banco antes. Nada é apagado: desistir grava `resultado = 'desistiu'`.
"""
from __future__ import annotations

import math
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

from .db import now_iso

SERIE = "01"
ESPECIE = "CX"
VOLUME = 1
TRANSP_CORREIOS = "000019"
TIPOS = ("FUNCIONARIO", "INFLUENCER")
ENVIO_ESPERADO = {"FUNCIONARIO": "RETIRADA", "INFLUENCER": "CORREIOS"}
TRANSPORTADORA = {"FUNCIONARIO": "", "INFLUENCER": TRANSP_CORREIOS}

# resultados de uma tarefa
ENSAIO_OK = "ensaio_ok"                    # assistente do Prep. Doc. Saída abriu e foi cancelado
AGUARDANDO_ESTORNO = "aguardando_estorno"  # erro da ordem de separação: print para o grupo da logística
JA_FATURADO = "ja_faturado"                # a lista do Protheus já mostra NF no pedido
SIMULADO = "simulado"                      # robô em --simular: só pesquisou
ERRO = "erro"                              # tela inesperada: o robô parou (print guardado)
PAUSADO = "pausado"                        # não rodou porque uma tarefa anterior deu erro
DESISTIU = "desistiu"                      # tirado da fila pela página
TEXTO_RESULTADO = {
    ENSAIO_OK: "✅ ensaio ok (abriu e cancelou)", AGUARDANDO_ESTORNO: "⛔ ordem de separação: aguardando estorno",
    JA_FATURADO: "🧾 já tem NF no Protheus", SIMULADO: "simulação (só pesquisou)", ERRO: "❌ tela inesperada (robô parou)",
    PAUSADO: "⏸ não rodou (erro antes)", DESISTIU: "tirado da fila", None: "⏳ na fila do robô",
}

TABELA = "robo_faturamento"
SQL_TABELA = f"""CREATE TABLE IF NOT EXISTS {TABELA} (
    id INTEGER PRIMARY KEY,
    pedido INTEGER NOT NULL,
    tarefa TEXT NOT NULL DEFAULT 'ensaio',
    pedido_em TEXT NOT NULL,
    pedido_por TEXT NOT NULL DEFAULT '',
    iniciado_em TEXT,
    terminado_em TEXT,
    resultado TEXT,
    detalhe TEXT NOT NULL DEFAULT '',
    nf INTEGER,
    arquivo_print TEXT NOT NULL DEFAULT ''
)"""
TAREFAS = ("ensaio",)                      # 1c ("faturar") entra só com nova aprovação


def _sem_acento(s):
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().strip().upper()


def _vazio(v):
    return v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() in ("", "<NA>", "nan", "None")


def regras_do_pedido(tipo, envio, volumes, liberado=True, nf=None):
    """O que o robô preencheria no Protheus, ou por que o pedido fica de fora (função pura, testada).

    Devolve {apto, motivo, serie, especie, volume, transportadora}."""
    t, e = _sem_acento(tipo), _sem_acento(envio)
    fora = {"apto": False, "serie": "", "especie": "", "volume": None, "transportadora": ""}
    if t not in TIPOS:
        return {**fora, "motivo": f"tipo {tipo or 'não informado'}: o robô só fatura funcionário e influencer"}
    if not _vazio(nf):
        return {**fora, "motivo": f"já tem NF ({nf})"}
    if not liberado:
        return {**fora, "motivo": "ainda não liberado para faturamento pela logística"}
    if e != ENVIO_ESPERADO[t]:
        return {**fora, "motivo": f"transporte {envio or 'não lançado'} (para {t.lower()} o esperado é {ENVIO_ESPERADO[t]})"}
    if _vazio(volumes):
        return {**fora, "motivo": "volumes não lançados na separação"}
    if int(float(volumes)) != VOLUME:
        return {**fora, "motivo": f"{int(float(volumes))} volumes: o robô só fatura pedido de 1 volume (fature à mão)"}
    return {"apto": True, "motivo": "", "serie": SERIE, "especie": ESPECIE, "volume": VOLUME,
            "transportadora": TRANSPORTADORA[t]}


def montar_lote(quadro, msgs, nfs_lidas=None):
    """Lista dos pedidos de funcionário/influencer ainda sem NF e não encerrados, com as regras.

    quadro = `separacao.quadro`, msgs = `separacao.mensagens`, nfs_lidas = {pedido: nf} lidas do Protheus pelo
    robô (mesmo antes de o XML ser importado: trava contra faturar duas vezes). Devolve um DataFrame."""
    import pandas as pd

    from . import separacao as sep

    colunas = ["pedido", "cliente", "tipo", "envio", "volumes", "situacao", "liberado", "apto", "motivo", "serie",
               "especie", "volume", "transportadora"]
    linhas = []
    nfs_lidas = nfs_lidas or {}
    for r in quadro.itertuples(index=False):
        p = int(r.pedido)
        m = msgs.get(p, {})
        tipo = m.get("tipo") or r.tipo_envio
        if _sem_acento(tipo) not in TIPOS or r.situacao in (sep.FATURADO, sep.ENCERRADO):
            continue
        liberado = r.situacao == sep.NO_FATURAMENTO
        nf_erp = nfs_lidas.get(p)
        regra = regras_do_pedido(tipo, m.get("envio"), m.get("volumes"), liberado, nf_erp)
        linhas.append({"pedido": p, "cliente": r.cliente, "tipo": _sem_acento(tipo), "envio": m.get("envio") or "",
                       "volumes": m.get("volumes"), "situacao": r.situacao, "liberado": liberado, **regra})
    df = pd.DataFrame(linhas, columns=colunas)
    df["volumes"] = pd.to_numeric(df["volumes"], errors="coerce").astype("Int64")
    return df.sort_values(["apto", "tipo", "pedido"], ascending=[False, True, True]).reset_index(drop=True)


def lote(conn):
    """`montar_lote` lendo do banco (página e robô)."""
    from . import nf_protheus, separacao as sep

    return montar_lote(sep.quadro(conn), sep.mensagens(conn), nf_protheus.nf_dos_pedidos(conn))


# ---------------------------------------------------------------- registro das tarefas
def _tem(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (TABELA,)).fetchone() is not None


def _preparar(conn):
    if _tem(conn):
        return
    conn.commit()                    # sem o commit, o backup da mesma conexão espera para sempre (lição de 02/12)
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        destino = (Path(caminho).parent / "backups" /
                   f"faturamento_antes_robo_faturamento_{datetime.now():%Y%m%d_%H%M%S}.db")
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    conn.execute(SQL_TABELA)
    conn.commit()


COLS = ["id", "pedido", "tarefa", "pedido_em", "pedido_por", "iniciado_em", "terminado_em", "resultado", "detalhe",
        "nf", "arquivo_print"]


def _linhas(conn, where="", params=(), fim=""):
    if not _tem(conn):
        return []
    return [dict(zip(COLS, r)) for r in conn.execute(f"SELECT {', '.join(COLS)} FROM {TABELA} {where} {fim}", params)]


def pedir(conn, pedidos, tarefa="ensaio", por=""):
    """Põe os pedidos na fila do robô. Quem já está na fila (sem resultado) não repete. Devolve os que entraram."""
    if tarefa not in TAREFAS:
        raise ValueError(f"Tarefa '{tarefa}' não liberada (Etapa 1 só faz ensaio).")
    _preparar(conn)
    na_fila = {t["pedido"] for t in pendentes(conn)}
    novos = []
    for p in dict.fromkeys(int(x) for x in pedidos):
        if p in na_fila:
            continue
        conn.execute(f"INSERT INTO {TABELA} (pedido, tarefa, pedido_em, pedido_por) VALUES (?, ?, ?, ?)",
                     (p, tarefa, now_iso(), por or ""))
        novos.append(p)
    conn.commit()
    return novos


def pendentes(conn):
    """Tarefas ainda sem resultado, na ordem em que foram pedidas."""
    return _linhas(conn, "WHERE resultado IS NULL", fim="ORDER BY id")


def iniciar(conn, id_):
    conn.execute(f"UPDATE {TABELA} SET iniciado_em = ? WHERE id = ?", (now_iso(), int(id_)))
    conn.commit()


def concluir(conn, id_, resultado, detalhe="", nf=None, arquivo_print=""):
    if resultado not in TEXTO_RESULTADO or resultado is None:
        raise ValueError(f"Resultado inválido: {resultado}")
    conn.execute(f"UPDATE {TABELA} SET terminado_em = ?, resultado = ?, detalhe = ?, nf = ?, arquivo_print = ? "
                 "WHERE id = ? AND resultado IS NULL",
                 (now_iso(), resultado, str(detalhe or "")[:500], nf, str(arquivo_print or ""), int(id_)))
    conn.commit()


def desistir(conn, pedidos):
    """Tira da fila do robô (só o que ainda não rodou)."""
    if not _tem(conn):
        return 0
    n = 0
    for p in pedidos:
        n += conn.execute(f"UPDATE {TABELA} SET resultado = ?, terminado_em = ?, detalhe = 'tirado pela página' "
                          "WHERE pedido = ? AND resultado IS NULL AND iniciado_em IS NULL",
                          (DESISTIU, now_iso(), int(p))).rowcount
    conn.commit()
    return n


def pausar_restantes(conn, motivo):
    """Depois de um erro o robô não continua: as tarefas que sobraram ficam 'pausado' (pedir de novo pela página)."""
    if not _tem(conn):
        return 0
    n = conn.execute(f"UPDATE {TABELA} SET resultado = ?, terminado_em = ?, detalhe = ? "
                     "WHERE resultado IS NULL AND iniciado_em IS NULL", (PAUSADO, now_iso(), str(motivo)[:500])).rowcount
    conn.commit()
    return n


def historico(conn, limite=50):
    return _linhas(conn, fim=f"ORDER BY id DESC LIMIT {int(limite)}")


def ultimo_por_pedido(conn):
    """{pedido: última tarefa}."""
    return {t["pedido"]: t for t in _linhas(conn, f"WHERE id IN (SELECT MAX(id) FROM {TABELA} GROUP BY pedido)")}
