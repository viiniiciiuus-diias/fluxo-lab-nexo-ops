"""Notas recusadas pelo cliente e notas substitutas (04/12, pedido do usuário; revisão técnica aprovada em 04/12).

Três documentos diferentes, cada um no seu campo de `devolucoes_sem_xml` (nunca no mesmo):
- `nf_venda`      = NF ORIGINAL RECUSADA: sai do faturamento (vira "VENDA DEVOLVIDA" na leitura, `db.marcar_vendas_devolvidas`)
                    e da aba Fretes (`v_frete_nf.venda = 0`). Pode não ter XML: o número fica justificado nos buracos.
- `nf_devolucao`  = NF DE ENTRADA PRÓPRIA da empresa (a devolução que a entrada gera). CFOP de devolução: nunca soma.
- `nf_substituta` = NF SUBSTITUTA (o reenvio, com pedido novo): venda comum, soma normalmente, uma vez só.

Situação (calculada, não gravada): substituta preenchida = "Recusada e substituída"; `somente_recusa` = "Somente recusa";
senão "Aguardando identificação". Registro incompleto é aceito e editado depois. **Nada é deduzido pela sequência
numérica**: a substituta é sempre informada pelo usuário.

Estrutura: colunas novas em `devolucoes_sem_xml` + índices únicos parciais + trigger + tabela `devolucoes_edicoes`
(histórico campo a campo). Criada SÓ pelo `scripts/migrar_recusas.py --gravar` (nunca ao abrir a página): sem ela
a página mostra a lista antiga, só consulta (`preparado`). Fora das migrações do db.py (banco v17, compartilhado
com o financeiro). Nada é apagado: desfazer grava `desfeita_em`.
"""
from __future__ import annotations

import json
import sqlite3

import pandas as pd

from .db import now_iso

CNPJ_MATRIZ = "11444777000161"
SERIE_MATRIZ = 1
TABELA = "devolucoes_sem_xml"
HISTORICO = "devolucoes_edicoes"

RECUSADA_SUBSTITUIDA = "Recusada e substituída"
SOMENTE_RECUSA = "Somente recusa"
AGUARDANDO = "Aguardando identificação"
SITUACOES = (RECUSADA_SUBSTITUIDA, SOMENTE_RECUSA, AGUARDANDO)

COLUNAS_NOVAS = {                      # ADD COLUMN: aceitam vazio / têm padrão; o código antigo não as vê
    "nf_substituta": "INTEGER",
    "somente_recusa": "INTEGER NOT NULL DEFAULT 0",
    "atualizada_em": "TEXT",
}
CAMPOS = ("nf_venda", "nf_substituta", "nf_devolucao", "somente_recusa", "motivo")
ROTULOS = {"nf_venda": "NF recusada", "nf_substituta": "NF substituta", "nf_devolucao": "NF de entrada (devolução)",
           "somente_recusa": "Somente recusa", "motivo": "Motivo"}

SQL_HISTORICO = f"""CREATE TABLE IF NOT EXISTS {HISTORICO} (
    id INTEGER PRIMARY KEY,
    devolucao_id INTEGER NOT NULL,
    acao TEXT NOT NULL,
    campo TEXT,
    antes TEXT,
    depois TEXT,
    alterado_em TEXT NOT NULL,
    alterado_por TEXT NOT NULL DEFAULT ''
)"""
SQL_INDICES = [
    f"CREATE UNIQUE INDEX IF NOT EXISTS idx_recusa_substituta ON {TABELA}(nf_substituta) "
    "WHERE desfeita_em IS NULL AND nf_substituta IS NOT NULL",
    f"CREATE UNIQUE INDEX IF NOT EXISTS idx_recusa_entrada ON {TABELA}(nf_devolucao) "
    "WHERE desfeita_em IS NULL AND nf_devolucao IS NOT NULL",
    f"CREATE INDEX IF NOT EXISTS idx_devolucoes_edicoes ON {HISTORICO}(devolucao_id)",
]
_CORPO_TRIGGER = """
    SELECT RAISE(ABORT, 'Somente recusa não pode ter NF substituta')
        WHERE NEW.somente_recusa = 1 AND NEW.nf_substituta IS NOT NULL;
    SELECT RAISE(ABORT, 'A NF substituta tem que ser diferente da recusada e da entrada')
        WHERE NEW.nf_substituta IS NOT NULL AND NEW.nf_substituta IN (NEW.nf_venda, IFNULL(NEW.nf_devolucao, -1));
    SELECT RAISE(ABORT, 'A NF de entrada tem que ser diferente da recusada')
        WHERE NEW.nf_devolucao IS NOT NULL AND NEW.nf_devolucao = NEW.nf_venda;
"""
SQL_TRIGGERS = [
    f"CREATE TRIGGER IF NOT EXISTS trg_recusa_insert BEFORE INSERT ON {TABELA} BEGIN {_CORPO_TRIGGER} END",
    f"CREATE TRIGGER IF NOT EXISTS trg_recusa_update BEFORE UPDATE ON {TABELA} BEGIN {_CORPO_TRIGGER} END",
]
OBJETOS = ("idx_recusa_substituta", "idx_recusa_entrada", "idx_devolucoes_edicoes", "trg_recusa_insert",
           "trg_recusa_update", HISTORICO)


# ---------------------------------------------------------------- estrutura

def _colunas(conn, tabela=TABELA):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tabela})")}


def _existe(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def faltando(conn):
    """O que a migração ainda precisa criar (lista vazia = pronto)."""
    if not _existe(conn, TABELA):
        return [f"tabela {TABELA}"]
    cols = _colunas(conn)
    return [f"coluna {c}" for c in COLUNAS_NOVAS if c not in cols] + [o for o in OBJETOS if not _existe(conn, o)]


def preparado(conn):
    return not faltando(conn)


def duplicados(conn):
    """Valores repetidos entre registros ativos que impediriam os índices únicos (a migração para antes)."""
    if not _existe(conn, TABELA):
        return []
    cols = _colunas(conn)
    achados = []
    for campo in ("nf_substituta", "nf_devolucao"):
        if campo not in cols:
            continue
        for valor, n in conn.execute(
                f"SELECT {campo}, COUNT(*) FROM {TABELA} WHERE desfeita_em IS NULL AND {campo} IS NOT NULL "
                f"GROUP BY {campo} HAVING COUNT(*) > 1"):
            achados.append(f"{ROTULOS[campo]} {valor} em {n} registros ativos")
    return achados


def migrar(conn, por="migração"):
    """Cria o que falta (idempotente) numa transação só. Não faz backup: quem chama (o script) faz e confere.
    Cada registro antigo ganha no histórico uma linha "migração" com o estado em que estava (ponto de partida)."""
    if not _existe(conn, TABELA):
        raise RuntimeError(f"Tabela {TABELA} não existe: banco antigo demais (rode a importação antes).")
    erros = duplicados(conn)
    if erros:
        raise RuntimeError("Valores repetidos impedem a migração: " + "; ".join(erros))
    criados = faltando(conn)
    if not criados:
        return []
    conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cols = _colunas(conn)
        for nome, tipo in COLUNAS_NOVAS.items():
            if nome not in cols:
                conn.execute(f"ALTER TABLE {TABELA} ADD COLUMN {nome} {tipo}")
        conn.execute(SQL_HISTORICO)
        for sql in SQL_INDICES + SQL_TRIGGERS:
            conn.execute(sql)
        agora = now_iso()
        ja = {r[0] for r in conn.execute(f"SELECT devolucao_id FROM {HISTORICO} WHERE acao = 'migração'")}
        for r in conn.execute(f"SELECT id, nf_venda, nf_devolucao, motivo, registrada_em, desfeita_em FROM {TABELA}"
                              " ORDER BY id").fetchall():
            if r[0] in ja:
                continue
            estado = dict(zip(("nf_venda", "nf_devolucao", "motivo", "registrada_em", "desfeita_em"), r[1:]))
            conn.execute(f"INSERT INTO {HISTORICO} (devolucao_id, acao, depois, alterado_em, alterado_por) "
                         "VALUES (?, 'migração', ?, ?, ?)", (r[0], json.dumps(estado, ensure_ascii=False), agora, por))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return criados


# ---------------------------------------------------------------- leitura

def situacao(nf_substituta, somente_recusa):
    if nf_substituta not in (None, "") and not pd.isna(nf_substituta):
        return RECUSADA_SUBSTITUIDA
    if somente_recusa not in (None, "") and not pd.isna(somente_recusa) and int(somente_recusa):
        return SOMENTE_RECUSA
    return AGUARDANDO


def _nota(conn, nf):
    """(numero, status, data, cnpj, valor, destinatario, tem_venda, tem_devolucao) da NF da matriz, ou None."""
    if nf in (None, ""):
        return None
    r = conn.execute(
        """SELECT CAST(n.numero AS INTEGER), n.status, substr(n.data, 1, 10), n.documento_destinatario, n.valor_total,
                  n.destinatario,
                  EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA'),
                  EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'DEVOLUCAO')
           FROM notas n WHERE CAST(n.numero AS INTEGER) = ? AND substr(n.chave_nfe, 7, 14) = ?
           ORDER BY n.id DESC LIMIT 1""", (int(nf), CNPJ_MATRIZ)).fetchone()
    return r


def _inutilizado(conn, nf):
    if not _existe(conn, "inutilizacoes"):
        return False
    return conn.execute("SELECT 1 FROM inutilizacoes WHERE cnpj = ? AND CAST(serie AS INTEGER) = 1 "
                        "AND ? BETWEEN CAST(n_ini AS INTEGER) AND CAST(n_fin AS INTEGER)",
                        (CNPJ_MATRIZ, int(nf))).fetchone() is not None


def _justificativa(conn, nf):
    """Motivo ativo do número em numeracao_desconsiderada ('' se sem motivo), ou None se não está justificado."""
    if not _existe(conn, "numeracao_desconsiderada"):
        return None
    r = conn.execute("SELECT IFNULL(motivo, '') FROM numeracao_desconsiderada WHERE cnpj = ? AND serie = ? "
                     "AND numero = ? AND ativo = 1", (CNPJ_MATRIZ, SERIE_MATRIZ, int(nf))).fetchone()
    return None if r is None else r[0]


def motivo_recusada(nf_venda):
    return f"NF recusada pelo cliente (recusa da NF {int(nf_venda)})"


def motivo_entrada(nf_venda):
    return f"Nota própria de devolução da NF {int(nf_venda)}"      # mesmo texto que a Saúde dos dados já usava


def _troca_ativa(conn, nf):
    if not _existe(conn, "notas_troca"):
        return False
    return conn.execute("SELECT 1 FROM notas_troca WHERE desfeito_em IS NULL AND (nf = ? OR nf_original = ?)",
                        (int(nf), int(nf))).fetchone() is not None


def _outros(conn, id_atual):
    """Registros ativos (menos o que está sendo editado): [(id, nf_venda, nf_substituta, nf_devolucao)]."""
    cols = _colunas(conn)
    sub = "nf_substituta" if "nf_substituta" in cols else "NULL"
    return conn.execute(f"SELECT id, nf_venda, {sub}, nf_devolucao FROM {TABELA} WHERE desfeita_em IS NULL "
                        "AND id IS NOT ?", (id_atual,)).fetchall()


def _num(v):
    if v in (None, "") or (isinstance(v, float) and pd.isna(v)):
        return None
    return int(v)


def _brl(v):
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def conferir(conn, nf_venda, nf_substituta=None, nf_devolucao=None, somente_recusa=False, id_atual=None):
    """Valida antes de gravar. {erros: [...], avisos: [...], notas: {campo: tupla de _nota ou None}}.
    Erros impedem gravar; avisos só informam (cliente/valor/data diferentes, cadeia, efeito no mês)."""
    nf_venda, nf_substituta, nf_devolucao = _num(nf_venda), _num(nf_substituta), _num(nf_devolucao)
    erros, avisos = [], []
    notas = {"nf_venda": _nota(conn, nf_venda), "nf_substituta": _nota(conn, nf_substituta),
             "nf_devolucao": _nota(conn, nf_devolucao)}
    if nf_venda is None:
        return {"erros": ["Informe a NF recusada."], "avisos": [], "notas": notas}
    numeros = [n for n in (nf_venda, nf_substituta, nf_devolucao) if n is not None]
    if len(numeros) != len(set(numeros)):
        erros.append("Os números da NF recusada, da substituta e da entrada têm que ser diferentes.")
    if somente_recusa and nf_substituta is not None:
        erros.append("\"Somente recusa\" não pode ter NF substituta: desmarque uma das duas.")

    anterior = None
    if id_atual is not None:
        anterior = conn.execute(f"SELECT nf_venda, nf_devolucao FROM {TABELA} WHERE id = ?", (id_atual,)).fetchone()
    outros = _outros(conn, id_atual)
    usados = {"nf_venda": {o[1]: o[0] for o in outros}, "nf_substituta": {o[2]: o[0] for o in outros if o[2]},
              "nf_devolucao": {o[3]: o[0] for o in outros if o[3]}}

    # --- NF recusada
    v = notas["nf_venda"]
    if nf_venda in usados["nf_venda"]:
        erros.append(f"NF {nf_venda} já tem uma recusa registrada.")
    if nf_venda in usados["nf_devolucao"]:
        erros.append(f"NF {nf_venda} já está registrada como nota de entrada (devolução) de outra recusa.")
    if nf_venda in usados["nf_substituta"]:
        avisos.append(f"NF {nf_venda} é a substituta de outra recusa: a recusa de uma substituta é permitida, confira.")
    if _troca_ativa(conn, nf_venda):
        erros.append(f"NF {nf_venda} está marcada como devolução/troca: desfaça a troca antes.")
    if v is not None:
        if v[1] != "AUTORIZADA":
            erros.append(f"NF {nf_venda} está {v[1]} no banco: nota cancelada não é recusa.")
        elif not v[6]:
            erros.append(f"NF {nf_venda} não tem itens de venda: não entra no faturamento.")
        elif anterior is None or anterior[0] != nf_venda:
            mes = pd.Timestamp(v[2]).strftime("%m/%Y") if v[2] else "?"
            avisos.append(f"Sai {_brl(v[4])} do faturamento de {mes} (mês da NF {nf_venda}): relatórios desse mês já "
                          "enviados ficam diferentes.")
    else:
        if _inutilizado(conn, nf_venda):
            erros.append(f"NF {nf_venda} está inutilizada: não pode ser recusada.")
        just = _justificativa(conn, nf_venda)
        if just is not None and just != motivo_recusada(nf_venda):
            erros.append(f"O número {nf_venda} já está justificado nos buracos como \"{just or 'inexistente'}\": "
                         "confira o número (não sobrescrevo outro motivo).")
        if not erros:
            avisos.append(f"NF {nf_venda} não está no banco (recusa sem XML): o número deixa de ser buraco com o motivo "
                          "\"NF recusada pelo cliente\". Não muda o faturamento. Se o XML chegar depois, ela continua fora.")

    # --- NF substituta
    s = notas["nf_substituta"]
    if nf_substituta is not None:
        if nf_substituta in usados["nf_substituta"]:
            erros.append(f"NF {nf_substituta} já é a substituta de outra recusa.")
        if nf_substituta in usados["nf_devolucao"]:
            erros.append(f"NF {nf_substituta} já está registrada como nota de entrada (devolução).")
        if nf_substituta in usados["nf_venda"]:
            avisos.append(f"NF {nf_substituta} também está recusada (outra recusa): ela não soma no faturamento.")
        if _troca_ativa(conn, nf_substituta):
            erros.append(f"NF {nf_substituta} está marcada como devolução/troca: a substituta tem que somar no "
                         "faturamento. Desfaça a troca ou confira o número.")
        if s is None:
            avisos.append(f"NF substituta {nf_substituta} ainda não está no banco (importação?): grava assim mesmo.")
        elif s[1] != "AUTORIZADA" or not s[6]:
            erros.append(f"NF substituta {nf_substituta} não é uma venda autorizada ({s[1]}).")
        elif v is not None:
            if str(s[3] or "")[:8] != str(v[3] or "")[:8]:
                avisos.append("A substituta é de outro cliente (raiz do CNPJ diferente): confira.")
            if abs(float(s[4] or 0) - float(v[4] or 0)) > 0.01:
                avisos.append(f"Valores diferentes: recusada {_brl(v[4])} x substituta {_brl(s[4])}.")
            if s[2] and v[2] and s[2] < v[2]:
                avisos.append("A substituta foi emitida antes da recusada: confira.")

    # --- NF de entrada própria (devolução)
    d = notas["nf_devolucao"]
    if nf_devolucao is not None:
        if nf_devolucao in usados["nf_devolucao"]:
            erros.append(f"NF {nf_devolucao} já é a nota de entrada de outra recusa.")
        if nf_devolucao in usados["nf_venda"] or nf_devolucao in usados["nf_substituta"]:
            erros.append(f"NF {nf_devolucao} já está registrada como recusada ou substituta.")
        if d is not None and d[6]:
            erros.append(f"NF {nf_devolucao} é uma nota de venda: não pode ser a entrada (devolução).")
        if d is None:
            if _inutilizado(conn, nf_devolucao):
                erros.append(f"NF {nf_devolucao} está inutilizada: não pode ser a nota de entrada.")
            just = _justificativa(conn, nf_devolucao)
            mesmo = anterior is not None and anterior[1] == nf_devolucao
            if just not in (None, motivo_entrada(nf_venda)) and not mesmo and not just.lower().startswith(
                    ("nota própria de devolução", "nota propria de devolução", "nota propria de devolucao")):
                erros.append(f"O número {nf_devolucao} já está justificado nos buracos como "
                             f"\"{just or 'inexistente'}\": confira o número.")
    return {"erros": erros, "avisos": avisos, "notas": notas}


# ---------------------------------------------------------------- gravação

def _justificar(conn, numero, motivo, agora):
    conn.execute(
        """INSERT INTO numeracao_desconsiderada (cnpj, serie, numero, motivo, marcado_em, ativo)
           VALUES (?, ?, ?, ?, ?, 1)
           ON CONFLICT(cnpj, serie, numero) DO UPDATE SET motivo = excluded.motivo, marcado_em = excluded.marcado_em,
               ativo = 1, desfeito_em = NULL
           WHERE numeracao_desconsiderada.ativo = 0""",
        (CNPJ_MATRIZ, SERIE_MATRIZ, int(numero), motivo, agora))


def _retirar(conn, numero, motivo, agora):
    """Desativa (sem apagar) a justificativa do número só se foi criada por este registro (mesmo motivo)."""
    conn.execute("UPDATE numeracao_desconsiderada SET ativo = 0, desfeito_em = ? WHERE cnpj = ? AND serie = ? "
                 "AND numero = ? AND ativo = 1 AND motivo = ?", (agora, CNPJ_MATRIZ, SERIE_MATRIZ, int(numero), motivo))


def _ajustar_justificativas(conn, antes, depois, agora):
    """antes/depois: dicts com nf_venda e nf_devolucao (antes vazio na criação, depois vazio no desfazer)."""
    av, dv = antes.get("nf_venda"), depois.get("nf_venda")
    ae, de = antes.get("nf_devolucao"), depois.get("nf_devolucao")
    if av is not None and (av, ae) != (dv, de):
        _retirar(conn, av, motivo_recusada(av), agora)
        if ae is not None:
            _retirar(conn, ae, motivo_entrada(av), agora)
    if dv is not None:
        if _nota(conn, dv) is None and _justificativa(conn, dv) is None:
            _justificar(conn, dv, motivo_recusada(dv), agora)
        if de is not None and _nota(conn, de) is None and _justificativa(conn, de) is None:
            _justificar(conn, de, motivo_entrada(dv), agora)


def _texto(v):
    return None if v is None else str(v)


def _historico(conn, devolucao_id, acao, campo, antes, depois, agora, por):
    conn.execute(f"INSERT INTO {HISTORICO} (devolucao_id, acao, campo, antes, depois, alterado_em, alterado_por) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (devolucao_id, acao, campo, _texto(antes), _texto(depois), agora, por or ""))


def _exigir(conn):
    if not preparado(conn):
        raise ValueError("A estrutura das recusas ainda não foi preparada neste banco (scripts/migrar_recusas.py).")


def salvar(conn, nf_venda, nf_substituta=None, nf_devolucao=None, somente_recusa=False, motivo=None, por="",
           id_=None):
    """Cria (id_=None) ou edita um registro ativo. Validação em `conferir` (erros viram ValueError), histórico campo a
    campo e justificativas dos números, tudo numa transação. Devolve o id."""
    _exigir(conn)
    conf = conferir(conn, nf_venda, nf_substituta, nf_devolucao, somente_recusa, id_)
    if conf["erros"]:
        raise ValueError(" ".join(conf["erros"]))
    novo = {"nf_venda": _num(nf_venda), "nf_substituta": _num(nf_substituta), "nf_devolucao": _num(nf_devolucao),
            "somente_recusa": 1 if somente_recusa else 0, "motivo": (str(motivo or "").strip() or None)}
    agora = now_iso()
    conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if id_ is None:
            cur = conn.execute(
                f"INSERT INTO {TABELA} (nf_venda, nf_substituta, nf_devolucao, somente_recusa, motivo, registrada_em) "
                "VALUES (?, ?, ?, ?, ?, ?)", (novo["nf_venda"], novo["nf_substituta"], novo["nf_devolucao"],
                                              novo["somente_recusa"], novo["motivo"], agora))
            id_ = cur.lastrowid
            for campo in CAMPOS:
                if novo[campo] not in (None, 0) or campo == "nf_venda":
                    _historico(conn, id_, "criada", campo, None, novo[campo], agora, por)
            _ajustar_justificativas(conn, {}, novo, agora)
        else:
            r = conn.execute(f"SELECT {', '.join(CAMPOS)} FROM {TABELA} WHERE id = ? AND desfeita_em IS NULL",
                             (int(id_),)).fetchone()
            if r is None:
                raise ValueError("Registro não encontrado (ou já desfeito).")
            antes = dict(zip(CAMPOS, r))
            antes["somente_recusa"] = int(antes["somente_recusa"] or 0)
            mudou = [c for c in CAMPOS if antes[c] != novo[c]]
            if not mudou:
                conn.rollback()
                return id_
            conn.execute(f"UPDATE {TABELA} SET nf_venda = ?, nf_substituta = ?, nf_devolucao = ?, somente_recusa = ?, "
                         "motivo = ?, atualizada_em = ? WHERE id = ?",
                         (novo["nf_venda"], novo["nf_substituta"], novo["nf_devolucao"], novo["somente_recusa"],
                          novo["motivo"], agora, int(id_)))
            for campo in mudou:
                _historico(conn, id_, "editada", campo, antes[campo], novo[campo], agora, por)
            _ajustar_justificativas(conn, antes, novo, agora)
        conn.commit()
    except sqlite3.IntegrityError as erro:       # índices únicos / trigger: a última barreira, no próprio banco
        conn.rollback()
        raise ValueError(f"O banco recusou a gravação: {erro}") from erro
    except Exception:
        conn.rollback()
        raise
    return id_


def desfazer(conn, id_, por=""):
    """A NF recusada volta a contar no faturamento. A linha fica com desfeita_em; as justificativas criadas pelo registro
    são desativadas (o número volta a ser buraco se não tiver XML)."""
    _exigir(conn)
    r = conn.execute(f"SELECT nf_venda, nf_devolucao FROM {TABELA} WHERE id = ? AND desfeita_em IS NULL",
                     (int(id_),)).fetchone()
    if r is None:
        raise ValueError("Registro não encontrado (ou já desfeito).")
    agora = now_iso()
    conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"UPDATE {TABELA} SET desfeita_em = ?, atualizada_em = ? WHERE id = ?", (agora, agora, int(id_)))
        _historico(conn, id_, "desfeita", None, None, None, agora, por)
        _ajustar_justificativas(conn, {"nf_venda": r[0], "nf_devolucao": r[1]}, {}, agora)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def nfs_substitutas(conn):
    """NFs informadas como substitutas em recusas ativas (não podem ser marcadas como troca)."""
    if not _existe(conn, TABELA) or "nf_substituta" not in _colunas(conn):
        return set()
    return {int(r[0]) for r in conn.execute(
        f"SELECT nf_substituta FROM {TABELA} WHERE desfeita_em IS NULL AND nf_substituta IS NOT NULL")}


COLUNAS_LISTA = ["id", "NF recusada", "Emissão", "Cliente", "Valor", "XML", "Situação", "NF substituta",
                 "Emissão da substituta", "Valor da substituta", "NF de entrada", "Motivo", "Registrada em",
                 "Atualizada em"]


def lista(conn):
    """DataFrame dos registros ativos com as três notas (funciona também sem a estrutura nova: tudo "aguardando")."""
    if not _existe(conn, TABELA):
        return pd.DataFrame(columns=COLUNAS_LISTA)
    cols = _colunas(conn)
    sub = "d.nf_substituta" if "nf_substituta" in cols else "NULL"
    so = "d.somente_recusa" if "somente_recusa" in cols else "0"
    atu = "d.atualizada_em" if "atualizada_em" in cols else "NULL"
    df = pd.read_sql_query(
        f"""SELECT d.id, d.nf_venda, substr(n.data, 1, 10) AS emissao, n.destinatario, n.valor_total,
                   n.id IS NOT NULL AS tem_xml, {so} AS somente, {sub} AS sub,
                   substr(s.data, 1, 10) AS emissao_sub, s.valor_total AS valor_sub, d.nf_devolucao, d.motivo,
                   d.registrada_em, {atu} AS atualizada
            FROM {TABELA} d
            LEFT JOIN notas n ON CAST(n.numero AS INTEGER) = d.nf_venda AND substr(n.chave_nfe, 7, 14) = :cnpj
                              AND n.status = 'AUTORIZADA'
            LEFT JOIN notas s ON CAST(s.numero AS INTEGER) = {sub} AND substr(s.chave_nfe, 7, 14) = :cnpj
                              AND s.status = 'AUTORIZADA'
            WHERE d.desfeita_em IS NULL ORDER BY d.nf_venda DESC""", conn, params={"cnpj": CNPJ_MATRIZ})
    situ = [situacao(a, b) for a, b in zip(df["sub"], df["somente"])]
    out = pd.DataFrame({
        "id": df["id"], "NF recusada": df["nf_venda"], "Emissão": pd.to_datetime(df["emissao"], errors="coerce"),
        "Cliente": df["destinatario"], "Valor": df["valor_total"],
        "XML": df["tem_xml"].map({1: "sim", 0: "sem XML"}), "Situação": situ,
        "NF substituta": pd.array(df["sub"], dtype="Int64"),
        "Emissão da substituta": pd.to_datetime(df["emissao_sub"], errors="coerce"),
        "Valor da substituta": df["valor_sub"], "NF de entrada": pd.array(df["nf_devolucao"], dtype="Int64"),
        "Motivo": df["motivo"].fillna(""), "Registrada em": pd.to_datetime(df["registrada_em"], errors="coerce"),
        "Atualizada em": pd.to_datetime(df["atualizada"], errors="coerce")})
    return out[COLUNAS_LISTA]


def registro(conn, id_):
    """Dict com os campos do registro ativo (para preencher a edição), ou None."""
    cols = _colunas(conn)
    pedidos = [c for c in CAMPOS if c in cols]
    r = conn.execute(f"SELECT {', '.join(pedidos)} FROM {TABELA} WHERE id = ? AND desfeita_em IS NULL",
                     (int(id_),)).fetchone()
    return None if r is None else dict(zip(pedidos, r))


def historico(conn, id_=None):
    """Histórico (mais novo primeiro): Registro, NF recusada, Ação, Campo, Antes, Depois, Quando, Por."""
    colunas = ["Registro", "NF recusada", "Ação", "Campo", "Antes", "Depois", "Quando", "Por"]
    if not _existe(conn, HISTORICO):
        return pd.DataFrame(columns=colunas)
    filtro, params = ("WHERE h.devolucao_id = ?", (int(id_),)) if id_ is not None else ("", ())
    df = pd.read_sql_query(
        f"""SELECT h.devolucao_id, d.nf_venda, h.acao, h.campo, h.antes, h.depois, h.alterado_em, h.alterado_por
            FROM {HISTORICO} h LEFT JOIN {TABELA} d ON d.id = h.devolucao_id {filtro}
            ORDER BY h.id DESC""", conn, params=params)
    df.columns = colunas
    df["Campo"] = df["Campo"].map(lambda c: ROTULOS.get(c, c) if isinstance(c, str) and c else "")
    for c in ("Antes", "Depois"):
        df[c] = df[c].fillna("(vazio)").replace({"0": "não", "1": "sim"}).where(
            df["Campo"] == ROTULOS["somente_recusa"], df[c].fillna("(vazio)"))
    df["Quando"] = pd.to_datetime(df["Quando"], errors="coerce")
    return df
