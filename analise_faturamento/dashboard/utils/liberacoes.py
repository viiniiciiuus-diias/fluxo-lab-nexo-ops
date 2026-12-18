"""Liberação de pedidos pelo portal (11/12, desenho aprovado pelo usuário: "Aprovo, começar").

Antes: quem libera escreve "Pedido B2B liberado: 367824" no WhatsApp, o faturamento cola na Fila de pedidos e a
logística fica sabendo pelo grupo. Agora quem libera usa a página "Liberação de pedidos":
- o pedido entra na Fila (o robô é avisado na hora e baixa o PDF) e aparece sozinho na Separação e no Faturar;
- **urgente** (marcado ao liberar ou depois) fica em vermelho e abre uma caixa no meio da tela da logística, que só
  sai com o **ciente**;
- a logística dá **ciente** em cada pedido novo: até lá ele conta no aviso do menu lateral (bolinha) e na caixa do
  canto da tela. Ciente e não separado passa a "atrasado" depois de `LIMITE_URGENTE_H` horas (urgente) ou
  `LIMITE_NORMAL_DU` dia útil (normal): escolha minha, ajustável;
- a mensagem colada na Fila (WhatsApp, durante a transição) também vira liberação (origem "mensagem");
- cancelar a liberação exige motivo e tira o pedido da Fila (`fila_pedidos.ignorar`); nada é apagado.

Pedido "andou" (sai dos avisos) quando tem anotação da separação valendo, foi encerrado, tem NF lida do Protheus ou
saiu da Fila. Essa conta é leve de propósito (o aviso roda a cada 30 s em todas as páginas abertas); as listas da
página usam `separacao.quadro`, que também acha a NF pela regra CNPJ + valor.

Tabelas `pedidos_liberados` (uma linha valendo por pedido) e `liberacoes_eventos` (histórico: liberado, urgente,
normal, ciente, cancelado), criadas no 1º uso com backup do banco. Registro guardado também na aba "Liberações" da
cópia diária em Excel (`exportar_logistica`).
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import fila_pedidos as fila
from .db import now_iso

TIPOS = ["B2B", "B2B À VISTA", "MARKETING", "FUNCIONARIO", "INFLUENCER", "BAZAR ESTRELA", "PANORAMA", "ATACAMAX"]
ROTULO_TIPO = {"B2B": "B2B", "B2B À VISTA": "B2B à vista", "MARKETING": "Marketing", "FUNCIONARIO": "Funcionário",
               "INFLUENCER": "Influencer", "BAZAR ESTRELA": "Bazar Estrela",
               "PANORAMA": "Panorama", "ATACAMAX": "Atacamax"}        # 11/12 (usuário): Panorama e Atacamax
# 11/12 (usuário): "às vezes um pedido é complemento de outro". Coluna `complemento_de` = pedido principal. Também lida
# da mensagem colada: "(complemento do pedido 411380, ...)".
RE_COMPLEMENTO = re.compile(r"complemento\s+(?:do|ao|de)?\s*(?:pedido|pv|ped\.?)?\s*:?\s*(\d{4,9})", re.I)
LIMITE_URGENTE_H = 2       # urgente ciente e não separado há mais de 2 h = atrasado (escolha minha, 11/12)
LIMITE_NORMAL_DU = 1       # normal não separado depois de 1 dia útil = atrasado (escolha minha, 11/12)
PORTAL, MENSAGEM = "portal", "mensagem"

TABELA, TABELA_EV = "pedidos_liberados", "liberacoes_eventos"
SQL = [f"""CREATE TABLE IF NOT EXISTS {TABELA} (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    tipo TEXT NOT NULL DEFAULT '',
    observacao TEXT NOT NULL DEFAULT '',
    urgente INTEGER NOT NULL DEFAULT 0,
    origem TEXT NOT NULL DEFAULT 'portal',
    liberado_em TEXT NOT NULL,
    liberado_por TEXT NOT NULL DEFAULT '',
    ciente_em TEXT,
    ciente_por TEXT,
    desfeito_em TEXT,
    desfeito_por TEXT,
    motivo_desfeito TEXT,
    complemento_de INTEGER
)""",
       f"CREATE UNIQUE INDEX IF NOT EXISTS idx_liberado_valendo ON {TABELA}(numero) WHERE desfeito_em IS NULL",
       f"""CREATE TABLE IF NOT EXISTS {TABELA_EV} (
    id INTEGER PRIMARY KEY,
    liberacao_id INTEGER NOT NULL,
    numero INTEGER NOT NULL,
    acao TEXT NOT NULL,
    quando TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT '',
    detalhe TEXT NOT NULL DEFAULT ''
)"""]
COLS = ["id", "numero", "tipo", "observacao", "urgente", "origem", "liberado_em", "liberado_por", "ciente_em",
        "ciente_por", "desfeito_em", "desfeito_por", "motivo_desfeito", "complemento_de"]


def _tem(conn, nome=TABELA):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def _tem_coluna(conn, coluna, tabela=TABELA):
    return any(r[1] == coluna for r in conn.execute(f"PRAGMA table_info({tabela})"))


def _preparar(conn):
    if _tem(conn) and _tem(conn, TABELA_EV) and _tem_coluna(conn, "complemento_de"):
        return
    conn.commit()                    # sem o commit, o backup da mesma conexão espera para sempre (lição de 02/12)
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if caminho:
        destino = (Path(caminho).parent / "backups" /
                   f"faturamento_antes_liberacoes_{datetime.now():%Y%m%d_%H%M%S}.db")
        destino.parent.mkdir(parents=True, exist_ok=True)
        copia = sqlite3.connect(destino)
        conn.backup(copia)
        copia.close()
    for s_ in SQL:
        conn.execute(s_)
    if not _tem_coluna(conn, "complemento_de"):        # tabela de antes do complemento (11/12): só acrescenta a coluna
        conn.execute(f"ALTER TABLE {TABELA} ADD COLUMN complemento_de INTEGER")
    conn.commit()


def numeros_do_texto(texto):
    """'367824, 367825' ou um por linha -> [367824, 367825] (4 a 9 dígitos; repetidos saem)."""
    achados = [int(x) for x in re.findall(r"\d+", str(texto or ""))]
    ruins = [x for x in achados if not 1000 <= x <= 999_999_999]
    if ruins:
        raise ValueError(f"Número de pedido inválido: {', '.join(map(str, ruins))} (4 a 9 dígitos).")
    return list(dict.fromkeys(achados))


def _evento(conn, lib_id, numero, acao, por, detalhe="", quando=None):
    conn.execute(f"INSERT INTO {TABELA_EV} (liberacao_id, numero, acao, quando, por, detalhe) VALUES (?, ?, ?, ?, ?, ?)",
                 (lib_id, int(numero), acao, quando or now_iso(), por or "", str(detalhe or "")[:300]))


def _cols_sql(conn):
    """COLS, com NULL no lugar de `complemento_de` se a tabela ainda é a de antes (leitura não altera o banco)."""
    return ", ".join("NULL AS complemento_de" if c == "complemento_de" and not _tem_coluna(conn, c) else c for c in COLS)


def complemento_do_texto(texto):
    """"complemento do pedido 411380" (observação/mensagem) -> 411380; nada -> None."""
    m = RE_COMPLEMENTO.search(str(texto or ""))
    return int(m.group(1)) if m else None


def _principal(valor, numeros=()):
    """Número do pedido principal (texto ou int) validado; None/vazio -> None."""
    if valor is None or str(valor).strip() == "":
        return None
    txt = str(valor).strip()
    if not txt.isdigit() or not 4 <= len(txt) <= 9:
        raise ValueError(f"Pedido principal inválido: {txt} (só números, 4 a 9 dígitos).")
    principal = int(txt)
    if principal in {int(n) for n in numeros}:
        raise ValueError("O pedido não pode ser complemento dele mesmo.")
    return principal


def _valendo(conn, numero):
    if not _tem(conn):
        return None
    r = conn.execute(f"SELECT {_cols_sql(conn)} FROM {TABELA} WHERE numero = ? AND desfeito_em IS NULL",
                     (int(numero),)).fetchone()
    return dict(zip(COLS, r)) if r else None


def _inserir(conn, numero, tipo, obs, urgente, origem, por, quando, complemento_de=None):
    cur = conn.execute(f"INSERT INTO {TABELA} (numero, tipo, observacao, urgente, origem, liberado_em, liberado_por, "
                       "complemento_de) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (int(numero), tipo or "", obs or "", int(bool(urgente)), origem, quando, por or "",
                        int(complemento_de) if complemento_de else None))
    _evento(conn, cur.lastrowid, numero, "liberado", por, f"{tipo}{' · URGENTE' if urgente else ''}"
            + (f" · complemento do pedido {complemento_de}" if complemento_de else "")
            + (f" · {obs}" if obs else "") + ("" if origem == PORTAL else " (mensagem colada)"), quando)


def liberar(conn, numeros, tipo, observacao="", urgente=False, por="", agora=None, complemento_de=None):
    """Libera pelo portal. Devolve {novos, ja_liberados, urgentes, fila} (fila = resultado de `fila.adicionar`).

    Pedido já liberado não duplica; pedir urgente num já liberado marca o urgente. `complemento_de` = pedido principal
    (11/12): vai na liberação e na observação do Faturar ("Complemento do pedido N")."""
    if tipo not in TIPOS:
        raise ValueError(f"Escolha o tipo do pedido ({', '.join(ROTULO_TIPO[t] for t in TIPOS)}).")
    numeros = [int(n) for n in numeros]
    if not numeros:
        raise ValueError("Informe o número do pedido.")
    obs = " ".join(str(observacao or "").split())[:200]
    principal = _principal(complemento_de, numeros)
    _preparar(conn)
    quando = (agora or datetime.now()).replace(microsecond=0).isoformat(timespec="seconds")
    novos, ja, urg = [], [], []
    for n in dict.fromkeys(numeros):
        atual = _valendo(conn, n)
        if atual:
            ja.append(n)
            if urgente and not atual["urgente"]:
                conn.execute(f"UPDATE {TABELA} SET urgente = 1 WHERE id = ?", (atual["id"],))
                _evento(conn, atual["id"], n, "urgente", por, "", quando)
                urg.append(n)
            continue
        _inserir(conn, n, tipo, obs, urgente, PORTAL, por, quando, principal)
        novos.append(n)
    conn.commit()
    obs_fila = " · ".join(x for x in [f"Complemento do pedido {principal}" if principal else "", obs] if x)
    r_fila = fila.adicionar(conn, [{"numero": n, "tipo_envio": tipo, "influencer": tipo == "INFLUENCER",
                                    "observacao": obs_fila or None} for n in novos])
    return {"novos": novos, "ja_liberados": ja, "urgentes": urg, "fila": r_fila}


def registrar_da_mensagem(conn, pedidos, por=""):
    """Mensagem colada na Fila (WhatsApp, transição): os pedidos sem liberação valendo viram liberação, para a
    logística receber o mesmo aviso. Devolve os números registrados."""
    if not pedidos:
        return []
    _preparar(conn)
    quando = now_iso()
    feitos = []
    for p in pedidos:
        n = int(p["numero"])
        if _valendo(conn, n) or n in feitos:
            continue
        comp = complemento_do_texto(p.get("observacao"))
        _inserir(conn, n, p.get("tipo_envio") or "", p.get("observacao") or "", False, MENSAGEM, por, quando,
                 comp if comp and comp != n else None)
        feitos.append(n)
    conn.commit()
    return feitos


def marcar_urgente(conn, numero, urgente=True, por=""):
    atual = _valendo(conn, numero)
    if not atual:
        raise ValueError(f"Pedido {numero} não tem liberação valendo.")
    if bool(atual["urgente"]) == bool(urgente):
        return False
    conn.execute(f"UPDATE {TABELA} SET urgente = ? WHERE id = ?", (int(bool(urgente)), atual["id"]))
    _evento(conn, atual["id"], numero, "urgente" if urgente else "normal", por)
    conn.commit()
    return True


def vincular_complemento(conn, numero, principal, por=""):
    """Liga (ou, com principal vazio, desliga) um pedido já liberado como complemento de outro. Devolve True se mudou."""
    atual = _valendo(conn, numero)
    if not atual:
        raise ValueError(f"Pedido {numero} não tem liberação valendo.")
    principal = _principal(principal, [numero])
    _preparar(conn)
    antes = atual.get("complemento_de")
    if (int(antes) if antes and pd.notna(antes) else None) == principal:
        return False
    conn.execute(f"UPDATE {TABELA} SET complemento_de = ? WHERE id = ?", (principal, atual["id"]))
    _evento(conn, atual["id"], numero, "complemento" if principal else "sem_complemento", por,
            f"do pedido {principal}" if principal else (f"era do pedido {int(antes)}" if antes else ""))
    conn.commit()
    return True


def complementos(conn):
    """{pedido principal: [complementos]} das liberações valendo."""
    if not _tem(conn) or not _tem_coluna(conn, "complemento_de"):
        return {}
    saida = {}
    for n, p in conn.execute(f"SELECT numero, complemento_de FROM {TABELA} WHERE desfeito_em IS NULL AND "
                             "complemento_de IS NOT NULL ORDER BY numero"):
        saida.setdefault(int(p), []).append(int(n))
    return saida


def texto_complemento(r, filhos=None):
    """" · 🔗 complemento do pedido N" / " · 🔗 tem complemento: X" para as listas; "" se nada."""
    partes = []
    p = r.get("complemento_de") if hasattr(r, "get") else None
    if p is not None and pd.notna(p):
        partes.append(f"🔗 complemento do pedido {int(p)}")
    if filhos:
        partes.append(f"🔗 tem complemento: {', '.join(map(str, filhos))}")
    return "".join(f" · {x}" for x in partes)


def dar_ciente(conn, numeros, por=""):
    """Logística viu. Devolve os números que ganharam o ciente agora (quem já tinha não muda)."""
    if not _tem(conn):
        return []
    quando, feitos = now_iso(), []
    for n in numeros:
        atual = _valendo(conn, n)
        if atual and not atual["ciente_em"]:
            conn.execute(f"UPDATE {TABELA} SET ciente_em = ?, ciente_por = ? WHERE id = ?", (quando, por or "", atual["id"]))
            _evento(conn, atual["id"], n, "ciente", por, "", quando)
            feitos.append(int(n))
    conn.commit()
    return feitos


def cancelar(conn, numero, motivo, por=""):
    """Cancela a liberação (exige motivo) e tira o pedido da Fila. Liberar de novo depois cria outra linha."""
    motivo = " ".join(str(motivo or "").split())
    if len(motivo) < 3:
        raise ValueError("Escreva o motivo do cancelamento.")
    atual = _valendo(conn, numero)
    if not atual:
        raise ValueError(f"Pedido {numero} não tem liberação valendo.")
    quando = now_iso()
    conn.execute(f"UPDATE {TABELA} SET desfeito_em = ?, desfeito_por = ?, motivo_desfeito = ? WHERE id = ?",
                 (quando, por or "", motivo[:200], atual["id"]))
    _evento(conn, atual["id"], numero, "cancelado", por, motivo, quando)
    conn.commit()
    fila.ignorar(conn, [int(numero)])
    return True


# ---------------------------------------------------------------- leitura
def lista(conn, desde=None, todos=False):
    """Liberações (valendo; `todos` = também as canceladas) desde a data `desde` (texto ISO ou date)."""
    if not _tem(conn):
        return pd.DataFrame(columns=COLS)
    where, params = [], []
    if not todos:
        where.append("desfeito_em IS NULL")
    if desde is not None:
        where.append("liberado_em >= ?")
        params.append(str(desde)[:10])
    sql = f"SELECT {_cols_sql(conn)} FROM {TABELA}" + (" WHERE " + " AND ".join(where) if where else "") \
        + " ORDER BY liberado_em DESC, id DESC"
    df = pd.read_sql_query(sql, conn, params=params)
    df["urgente"] = df["urgente"].astype(bool)
    return df


def andaram(conn, numeros):
    """Pedidos que já saíram do "esperando a logística": separação anotada, encerrado, NF do Protheus ou fora da Fila."""
    numeros = [int(n) for n in numeros]
    if not numeros:
        return set()
    marcas = ",".join("?" * len(numeros))
    feitos = set()
    consultas = [("separacao_eventos", f"SELECT numero FROM separacao_eventos WHERE desfeito_em IS NULL AND numero IN ({marcas})"),
                 ("pedidos_encerrados", f"SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL AND numero IN ({marcas})"),
                 ("pedidos_nf_protheus", f"SELECT pedido FROM pedidos_nf_protheus WHERE nf IS NOT NULL AND pedido IN ({marcas})"),
                 ("fila_pedidos", f"SELECT numero FROM fila_pedidos WHERE ignorado = 1 AND numero IN ({marcas})")]
    for tabela, sql in consultas:
        if _tem(conn, tabela):
            feitos |= {int(r[0]) for r in conn.execute(sql, numeros)}
    return feitos


def atrasado(liberado_em, urgente, agora=None):
    agora = agora or datetime.now()
    t = pd.Timestamp(liberado_em).to_pydatetime()
    if urgente:
        return agora - t > timedelta(hours=LIMITE_URGENTE_H)
    return int(np.busday_count(t.date(), agora.date())) >= LIMITE_NORMAL_DU


def avisos(conn, agora=None):
    """O que a logística ainda não tratou: {novos, urgentes, atrasados} (listas de dicts), sem os que já andaram.

    novos = sem ciente; urgentes = urgentes (com ou sem ciente); atrasados = passaram do limite sem andar."""
    vazio = {"novos": [], "urgentes": [], "atrasados": []}
    if not _tem(conn):
        return vazio
    agora = agora or datetime.now()
    linhas = [dict(zip(COLS, r)) for r in conn.execute(
        f"SELECT {_cols_sql(conn)} FROM {TABELA} WHERE desfeito_em IS NULL AND liberado_em >= ? ORDER BY liberado_em",
        ((agora - timedelta(days=30)).isoformat(timespec="seconds"),))]
    feitos = andaram(conn, [r["numero"] for r in linhas])
    abertas = [r for r in linhas if r["numero"] not in feitos]
    for r in abertas:
        r["atrasado"] = atrasado(r["liberado_em"], r["urgente"], agora)
    return {"novos": [r for r in abertas if not r["ciente_em"]],
            "urgentes": [r for r in abertas if r["urgente"]],
            "atrasados": [r for r in abertas if r["atrasado"]]}


def historico(conn, numero=None, limite=200):
    if not _tem(conn, TABELA_EV):
        return pd.DataFrame(columns=["numero", "acao", "quando", "por", "detalhe"])
    sql = f"SELECT numero, acao, quando, por, detalhe FROM {TABELA_EV}"
    params = []
    if numero is not None:
        sql += " WHERE numero = ?"
        params.append(int(numero))
    return pd.read_sql_query(sql + f" ORDER BY id DESC LIMIT {int(limite)}", conn, params=params)


ACOES = {"liberado": "Liberado", "urgente": "Marcado URGENTE", "normal": "Urgente tirado", "ciente": "Logística ciente",
         "cancelado": "Liberação cancelada", "complemento": "Ligado como complemento",
         "sem_complemento": "Complemento desligado"}


def linha_do_tempo(conn, numero, linha_quadro=None):
    """Tudo o que aconteceu com o pedido, em ordem: [(quando, o quê, detalhe)].

    linha_quadro = a linha do pedido em `separacao.quadro` (situação e NF); sem ela, só o que está nas tabelas."""
    n = int(numero)
    ev = []
    h = historico(conn, n, 100)
    for r in h.itertuples():
        ev.append((r.quando, ACOES.get(r.acao, r.acao), f"{r.detalhe} · {r.por}".strip(" ·")))
    for filho in complementos(conn).get(n, []):
        ev.append((_valendo(conn, filho)["liberado_em"], f"Recebeu o complemento: pedido {filho}", ""))
    if _tem(conn, "fila_pedidos"):
        f = conn.execute("SELECT adicionado_em, origem, ignorado, ignorado_em FROM fila_pedidos WHERE numero = ?",
                         (n,)).fetchone()
        if f:
            ev.append((f[0], "Entrou na Fila de pedidos", ""))
            if f[2]:
                ev.append((f[3], "Tirado da Fila", ""))
    if _tem(conn, "pedidos_pdf"):
        for lido, versao in conn.execute("SELECT lido_em, versao FROM pedidos_pdf WHERE numero = ? AND erro IS NULL "
                                         "ORDER BY versao", (n,)):
            ev.append((lido, "PDF do pedido baixado" + (f" (versão {versao})" if versao and versao > 1 else ""), ""))
    if _tem(conn, "separacao_eventos"):
        nomes = {"inicio": "Separação começou", "fim": "Separado e conferido", "entregue": "Liberado para faturamento"}
        for etapa, quando, por in conn.execute("SELECT etapa, quando, por FROM separacao_eventos WHERE numero = ? AND "
                                               "desfeito_em IS NULL ORDER BY quando", (n,)):
            ev.append((quando, nomes.get(etapa, etapa), por or ""))
    if _tem(conn, "pedidos_encerrados"):
        for marcado, motivo, nf in conn.execute("SELECT marcado_em, motivo, nf FROM pedidos_encerrados WHERE numero = ? "
                                                "AND desfeito_em IS NULL", (n,)):
            ev.append((marcado, "Marcado como faturado" if nf else "Encerrado", f"NF {nf}" if nf else (motivo or "")))
    if linha_quadro is not None and pd.notna(linha_quadro.get("nf")):
        ev.append((linha_quadro.get("data_nf") or "", f"Faturado: NF {int(linha_quadro['nf'])}", ""))
    ev = [(str(q or "")[:19].replace("T", " "), o, d) for q, o, d in ev]
    ordem = ["Liberado", "Entrou na Fila", "PDF", "Marcado URGENTE", "Logística ciente", "Separação", "Separado",
             "Liberado para faturamento"]           # desempate de eventos no mesmo segundo

    def chave(x):
        return x[0], next((i for i, o in enumerate(ordem) if x[1].startswith(o) and not
                           (o == "Liberado" and x[1] != "Liberado")), len(ordem))
    return sorted(ev, key=chave)


def para_excel(conn):
    """Tabela da aba "Liberações" do Excel (todas, inclusive canceladas)."""
    df = lista(conn, todos=True)
    out = pd.DataFrame({
        "Pedido": df["numero"], "Tipo": df["tipo"].map(lambda t: ROTULO_TIPO.get(t, t)),
        "Urgente": df["urgente"].map({True: "SIM", False: ""}),
        "Complemento do pedido": df["complemento_de"].map(lambda x: int(x) if pd.notna(x) else None).astype("Int64"),
        "Observação": df["observacao"],
        "Origem": df["origem"].map({PORTAL: "portal", MENSAGEM: "mensagem colada"}).fillna(df["origem"]),
        "Liberado em": pd.to_datetime(df["liberado_em"], errors="coerce"), "Liberado por": df["liberado_por"],
        "Ciente em": pd.to_datetime(df["ciente_em"], errors="coerce"), "Ciente por": df["ciente_por"].fillna(""),
        "Cancelado em": pd.to_datetime(df["desfeito_em"], errors="coerce"), "Cancelado por": df["desfeito_por"].fillna(""),
        "Motivo do cancelamento": df["motivo_desfeito"].fillna(""),
    })
    return out
