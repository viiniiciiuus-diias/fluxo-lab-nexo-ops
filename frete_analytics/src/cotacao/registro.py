"""Registro das cotações de frete (Etapa 4, Fase 1).

Fluxo do usuário:
1. Na página Cotacao, depois de montar a mensagem, marca para quais
   transportadoras pediu cotação e clica "Registrar cotação".
2. Quando respondem, na página "Cotacoes em aberto" anota valor e prazo de cada
   uma, ou marca "não respondeu" / "não cotei", e escolhe a vencedora.
3. (Fase 3) O atualizador leva para historico_cotacoes só quem respondeu, e
   para a aba Fretes o valor da escolhida (editável na prévia).

Decisões do usuário (06/11): "não respondeu" e "não cotei" ficam só aqui no
banco; a planilha continua só com quem respondeu.

Banco próprio: data/cotacoes.db (fora do Git). Guarda número do pedido, ordem,
cidade/UF, volumes e valores: o nome do cliente não é gravado aqui (na Fase 3
ele vem do XML da NF).
"""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from . import config

DB_PATH = config.PROJECT_ROOT / "data" / "cotacoes.db"

AGUARDANDO = "aguardando"
RESPONDEU = "respondeu"
SEM_RESPOSTA = "não respondeu"
NAO_COTEI = "não cotei"
SITUACOES = (AGUARDANDO, RESPONDEU, SEM_RESPOSTA, NAO_COTEI)

# Como cada transportadora aparece escrita na aba historico_cotacoes
# (conferido em 06/11: Kronos, Gaivota, TEX, Mistral, Jatoba, Rotax, Transluz).
NOME_NA_PLANILHA = {"KRONOS": "Kronos", "GAIVOTA": "Gaivota", "TEX": "TEX", "MISTRAL": "Mistral",
                    "JATOBA": "Jatoba", "ROTAX": "Rotax", "TRANSLUZ": "Transluz"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS cotacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido INTEGER NOT NULL UNIQUE,
    ordem TEXT,
    tipo_envio TEXT,
    cidade TEXT,
    uf TEXT,
    volumes INTEGER,
    peso_kg REAL,
    valor_pedido REAL,
    criada_em TEXT NOT NULL,
    fechada_em TEXT,
    escolhida TEXT
);
CREATE TABLE IF NOT EXISTS propostas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido INTEGER NOT NULL REFERENCES cotacoes(pedido),
    transportadora TEXT NOT NULL,
    situacao TEXT NOT NULL DEFAULT 'aguardando',
    valor REAL,
    prazo INTEGER,
    escolhida INTEGER NOT NULL DEFAULT 0,
    atualizada_em TEXT NOT NULL,
    UNIQUE (pedido, transportadora)
);
-- O que o atualizador gravou na planilha e de onde veio o VALOR DO FRETE
-- (cotação, rateio, digitado ou vazio): base dos indicadores de cotação (10/11).
CREATE TABLE IF NOT EXISTS gravacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nf INTEGER NOT NULL,
    pedido INTEGER,
    data_nf TEXT,
    transportadora TEXT,
    valor_frete REAL,
    origem_frete TEXT NOT NULL,
    destino TEXT NOT NULL,
    gravado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vinculos_manuais (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    pedido INTEGER NOT NULL,
    registrado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS correcoes_ignoradas (
    nf INTEGER NOT NULL,
    transportadora TEXT NOT NULL,
    ignorada_em TEXT NOT NULL,
    PRIMARY KEY (nf, transportadora)
);
"""


def agora():
    return datetime.now().isoformat(timespec="seconds")


def conectar(db_path=None):
    caminho = Path(db_path or DB_PATH)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(ESQUEMA)
    colunas = {r[1] for r in conn.execute("PRAGMA table_info(cotacoes)")}
    if "cancelada_em" not in colunas:      # 12/11: cancelar cotação sem apagar (backup antes)
        if conn.execute("SELECT COUNT(*) FROM cotacoes").fetchone()[0]:
            destino = config.PROJECT_ROOT / "data" / "backups" / f"cotacoes_antes_cancelar_{datetime.now():%Y%m%d_%H%M%S}.db"
            destino.parent.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(destino)
            conn.backup(copia)
            copia.close()
        conn.execute("ALTER TABLE cotacoes ADD COLUMN cancelada_em TEXT")
        conn.execute("ALTER TABLE cotacoes ADD COLUMN motivo_cancelamento TEXT")
        conn.commit()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'cotacao_edicoes'").fetchone():
        # 23/11: editar cotação já feita, com histórico do que mudou (backup antes da tabela nova)
        if conn.execute("SELECT COUNT(*) FROM cotacoes").fetchone()[0]:
            destino = config.PROJECT_ROOT / "data" / "backups" / f"cotacoes_antes_edicoes_{datetime.now():%Y%m%d_%H%M%S}.db"
            destino.parent.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(destino)
            conn.backup(copia)
            copia.close()
        conn.execute("""CREATE TABLE cotacao_edicoes (
            id INTEGER PRIMARY KEY,
            pedido INTEGER NOT NULL,
            campo TEXT NOT NULL,
            antes TEXT,
            depois TEXT,
            editado_em TEXT NOT NULL)""")
        conn.commit()
    if "excluida_em" not in {r[1] for r in conn.execute("PRAGMA table_info(propostas)")}:
        # 24/11: excluir transportadora de uma cotação, com motivo (a linha fica, marcada)
        if conn.execute("SELECT COUNT(*) FROM propostas").fetchone()[0]:
            destino = config.PROJECT_ROOT / "data" / "backups" / f"cotacoes_antes_excluir_transp_{datetime.now():%Y%m%d_%H%M%S}.db"
            destino.parent.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(destino)
            conn.backup(copia)
            copia.close()
        conn.execute("ALTER TABLE propostas ADD COLUMN excluida_em TEXT")
        conn.execute("ALTER TABLE propostas ADD COLUMN motivo_exclusao TEXT")
        conn.commit()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'custos_adicionais'").fetchone():
        # 24/11: custos adicionais lançados depois da cotação (taxas que a transportadora passa depois)
        if conn.execute("SELECT COUNT(*) FROM cotacoes").fetchone()[0]:
            destino = config.PROJECT_ROOT / "data" / "backups" / f"cotacoes_antes_custos_{datetime.now():%Y%m%d_%H%M%S}.db"
            destino.parent.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(destino)
            conn.backup(copia)
            copia.close()
        conn.execute("""CREATE TABLE custos_adicionais (
            id INTEGER PRIMARY KEY,
            pedido INTEGER NOT NULL,
            transportadora TEXT NOT NULL DEFAULT '',
            descricao TEXT NOT NULL,
            valor REAL NOT NULL,
            lancado_em TEXT NOT NULL,
            lancado_por TEXT NOT NULL DEFAULT '',
            anulado_em TEXT,
            motivo_anulacao TEXT)""")
        conn.commit()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'cotacoes_juntas'").fetchone():
        # 01/12: juntar a cotação de um pedido à de outro (entregues juntos, frete dividido pelo valor das NFs)
        if conn.execute("SELECT COUNT(*) FROM cotacoes").fetchone()[0]:
            destino = config.PROJECT_ROOT / "data" / "backups" / f"cotacoes_antes_juntar_{datetime.now():%Y%m%d_%H%M%S}.db"
            destino.parent.mkdir(parents=True, exist_ok=True)
            copia = sqlite3.connect(destino)
            conn.backup(copia)
            copia.close()
        conn.execute("""CREATE TABLE cotacoes_juntas (
            id INTEGER PRIMARY KEY,
            pedido INTEGER NOT NULL,
            principal INTEGER NOT NULL,
            motivo TEXT,
            juntada_em TEXT NOT NULL,
            juntada_por TEXT NOT NULL DEFAULT '',
            desfeita_em TEXT)""")
        conn.commit()
    return conn


# ---------------------------------------------------------------- juntar cotações (01/12)
# Pedido do usuário: "juntar duas cotações: a cotação fechada do pedido 406260 com o pedido 409984, serão entregues
# juntos e o valor será proporcional à nota". O pedido juntado sai das listas de cotação (não espera resposta) e, na
# planilha, o frete escolhido na cotação PRINCIPAL é dividido entre as NFs dos pedidos do grupo pelo valor de cada NF
# (rateio.calcular_rateio: a soma fecha no frete). Nada é apagado: desfazer marca `desfeita_em`.
def juntas(conn):
    """{pedido juntado: pedido principal} das juntadas valendo."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'cotacoes_juntas'").fetchone():
        return {}
    return {int(r[0]): int(r[1]) for r in conn.execute(
        "SELECT pedido, principal FROM cotacoes_juntas WHERE desfeita_em IS NULL")}


def grupo_da_cotacao(conn, pedido):
    """(principal, [pedidos do grupo, principal primeiro]) do pedido; sozinho = (pedido, [pedido])."""
    j = juntas(conn)
    principal = j.get(int(pedido), int(pedido))
    return principal, [principal] + sorted(p for p, pr in j.items() if pr == principal)


def juntar_cotacao(conn, principal, pedido, motivo="", por=""):
    """Junta `pedido` à cotação de `principal` (entregues juntos). O pedido pode ter cotação própria ou não; se tiver,
    ela deixa de esperar resposta (as propostas dela ficam guardadas, sem efeito)."""
    principal, pedido = int(principal), int(pedido)
    if principal == pedido:
        raise ValueError("Escolha outro pedido: é o mesmo da cotação.")
    c = cotacao(conn, principal)
    if c is None:
        raise ValueError(f"Pedido {principal} sem cotação registrada.")
    if c["cancelada_em"]:
        raise ValueError(f"A cotação do pedido {principal} está cancelada.")
    j = juntas(conn)
    if principal in j:
        raise ValueError(f"O pedido {principal} já está junto à cotação do pedido {j[principal]}: junte o {pedido} "
                         f"lá.")
    if pedido in j:
        raise ValueError(f"O pedido {pedido} já está junto à cotação do pedido {j[pedido]}.")
    if any(pr == pedido for pr in j.values()):
        raise ValueError(f"O pedido {pedido} já tem outros pedidos juntos à cotação dele.")
    if ja_gravada(conn, pedido):
        raise ValueError(f"O pedido {pedido} já foi para a planilha de fretes com o frete dele.")
    conn.execute("INSERT INTO cotacoes_juntas (pedido, principal, motivo, juntada_em, juntada_por) VALUES (?,?,?,?,?)",
                 (pedido, principal, (motivo or "").strip() or None, agora(), por or ""))
    conn.commit()


def desfazer_juntada(conn, pedido):
    conn.execute("UPDATE cotacoes_juntas SET desfeita_em = ? WHERE pedido = ? AND desfeita_em IS NULL",
                 (agora(), int(pedido)))
    conn.commit()


# ---------------------------------------------------------------- custos adicionais (24/11)
# Pedido do usuário: "poder adicionar posteriormente custos adicionais, pois teremos entregas em que algumas
# taxas serão passadas depois". Cada custo é uma linha (descrição + valor + transportadora); errou = anular
# (fica no histórico). Não muda o valor da resposta da cotação nem a planilha sozinho.
def lancar_custo(conn, pedido, descricao, valor, transportadora="", por=""):
    descricao = " ".join(str(descricao or "").split())
    if not descricao:
        raise ValueError("Diga o que é o custo (ex.: taxa de agendamento, TDE, reentrega).")
    try:
        valor = round(float(valor), 2)
    except (TypeError, ValueError):
        raise ValueError("Valor inválido.")
    if valor <= 0:
        raise ValueError("O valor tem que ser maior que zero.")
    if not cotacao(conn, pedido):
        raise ValueError(f"Não há cotação registrada para o pedido {pedido}.")
    cur = conn.execute(
        "INSERT INTO custos_adicionais (pedido, transportadora, descricao, valor, lancado_em, lancado_por) "
        "VALUES (?, ?, ?, ?, ?, ?)", (int(pedido), (transportadora or "").upper(), descricao[:120], valor, agora(),
                                      por or ""))
    conn.commit()
    return cur.lastrowid


def custos(conn, pedido, com_anulados=False):
    filtro = "" if com_anulados else " AND anulado_em IS NULL"
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM custos_adicionais WHERE pedido = ?{filtro} ORDER BY id", (int(pedido),))]


def anular_custo(conn, custo_id, motivo=""):
    conn.execute("UPDATE custos_adicionais SET anulado_em = ?, motivo_anulacao = ? WHERE id = ? AND anulado_em IS NULL",
                 (agora(), " ".join(str(motivo or "").split())[:200], int(custo_id)))
    conn.commit()


def total_custos(conn):
    """{pedido: soma dos custos adicionais ativos}."""
    return {int(p): float(v) for p, v in conn.execute(
        "SELECT pedido, SUM(valor) FROM custos_adicionais WHERE anulado_em IS NULL GROUP BY pedido")}


CAMPOS_EDITAVEIS = ("tipo_envio", "cidade", "uf", "volumes")


def editar_cotacao(conn, pedido, **novos):
    """Corrige os dados de uma cotação já registrada (23/11, pedido do usuário).

    Campos: tipo_envio, cidade, uf, volumes (o peso acompanha: volumes x KG_POR_CAIXA).
    Cada mudança fica em cotacao_edicoes (antes/depois). Devolve {campo: (antes, depois)}.
    Respostas das transportadoras não mudam aqui: são corrigidas na tabela da cotação.
    """
    atual = cotacao(conn, pedido)
    if atual is None:
        raise ValueError(f"Pedido {pedido} sem cotação registrada.")
    mudou = {}
    for campo, valor in novos.items():
        if campo not in CAMPOS_EDITAVEIS:
            raise ValueError(f"Campo que não se edita: {campo}")
        if campo == "volumes":
            valor = None if valor in (None, "", 0) else int(valor)
            if valor is not None and valor < 0:
                raise ValueError("Volumes não pode ser negativo.")
        else:
            valor = " ".join(str(valor or "").split()).upper() or None
            if campo == "uf" and valor and len(valor) != 2:
                raise ValueError("UF tem 2 letras (ex.: SP).")
        if valor != atual[campo]:
            mudou[campo] = (atual[campo], valor)
    if not mudou:
        return {}
    quando = agora()
    for campo, (antes, depois) in mudou.items():
        conn.execute(f"UPDATE cotacoes SET {campo} = ? WHERE pedido = ?", (depois, int(pedido)))
        conn.execute("INSERT INTO cotacao_edicoes (pedido, campo, antes, depois, editado_em) VALUES (?, ?, ?, ?, ?)",
                     (int(pedido), campo, None if antes is None else str(antes),
                      None if depois is None else str(depois), quando))
        if campo == "volumes":
            conn.execute("UPDATE cotacoes SET peso_kg = ? WHERE pedido = ?",
                         (None if depois is None else depois * config.KG_POR_CAIXA, int(pedido)))
    conn.commit()
    return mudou


def corrigir_valor(conn, pedido, transportadora, valor, prazo=None, motivo="", por=""):
    """26/11 (usuário, item 13): corrigir o valor (e, se quiser, o prazo) de uma resposta já anotada, por exemplo erro
    de digitação. Só resposta "respondeu". O antes/depois fica em cotacao_edicoes (campo "valor KRONOS", "prazo KRONOS"),
    com o motivo e quem corrigiu. Devolve {campo: (antes, depois)} ({} se nada mudou)."""
    nome = str(transportadora).strip().upper()
    linha = conn.execute("SELECT situacao, valor, prazo FROM propostas WHERE pedido = ? AND transportadora = ? "
                         "AND excluida_em IS NULL", (int(pedido), nome)).fetchone()
    if linha is None:
        raise ValueError(f"{nome} não está na cotação do pedido {pedido}.")
    if linha["situacao"] != RESPONDEU:
        raise ValueError(f"{nome} não respondeu: anote a resposta na cotação (valor e prazo).")
    try:
        valor = round(float(valor), 2)
    except (TypeError, ValueError):
        raise ValueError("Informe o valor do frete.") from None
    if valor <= 0:
        raise ValueError("O valor do frete tem que ser maior que zero.")
    if prazo not in (None, "", 0) and int(prazo) <= 0:
        raise ValueError("O prazo tem que ser maior que zero.")
    mudou = {}
    if linha["valor"] is None or round(float(linha["valor"]), 2) != valor:
        mudou[f"valor {nome}"] = (linha["valor"], valor)
    if prazo not in (None, "", 0) and int(prazo) != (linha["prazo"] or 0):
        mudou[f"prazo {nome}"] = (linha["prazo"], int(prazo))
    if not mudou:
        return {}
    quando = agora()
    nota = " · ".join(x for x in (str(motivo or "").strip(), f"por {por}" if por else "") if x)
    conn.execute("UPDATE propostas SET valor = ?, prazo = COALESCE(?, prazo), atualizada_em = ? "
                 "WHERE pedido = ? AND transportadora = ?",
                 (valor, int(prazo) if prazo not in (None, "", 0) else None, quando, int(pedido), nome))
    for campo, (antes, depois) in mudou.items():
        conn.execute("INSERT INTO cotacao_edicoes (pedido, campo, antes, depois, editado_em) VALUES (?, ?, ?, ?, ?)",
                     (int(pedido), campo, None if antes is None else str(antes),
                      str(depois) + (f" ({nota})" if nota else ""), quando))
    conn.commit()
    return mudou


# tabelas que são da cotação (mudam junto). Ocorrências, romaneios, agendamentos, vínculos e o registro do que foi
# gravado na planilha têm o próprio número de pedido e NÃO mudam.
TABELAS_DA_COTACAO = ("cotacoes", "propostas", "custos_adicionais", "cotacao_edicoes")


def trocar_pedido(conn, antigo, novo, motivo="", por=""):
    """27/11 (usuário): a cotação foi registrada com o número de pedido errado. Passa a cotação inteira (respostas,
    custos adicionais e o histórico de edições) para o número certo, numa operação só (ou tudo ou nada). A troca fica no
    histórico (campo "pedido", antes/depois, motivo e quem). Devolve True se a cotação antiga já tinha ido para a
    planilha (aí a planilha tem de ser corrigida à mão)."""
    try:
        antigo, novo = int(antigo), int(str(novo).strip())
    except (TypeError, ValueError):
        raise ValueError("Digite só o número do pedido certo.") from None
    if novo <= 0:
        raise ValueError("Número de pedido inválido.")
    if antigo == novo:
        raise ValueError("O número novo é igual ao atual.")
    if cotacao(conn, antigo) is None:
        raise ValueError(f"Pedido {antigo} sem cotação registrada.")
    if cotacao(conn, novo) is not None:
        raise ValueError(f"O pedido {novo} já tem cotação registrada: abra a dele (ou cancele uma das duas).")
    gravada = ja_gravada(conn, antigo)
    nota = " · ".join(x for x in (str(motivo or "").strip(), f"por {por}" if por else "") if x)
    existentes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    try:
        conn.execute("BEGIN IMMEDIATE")
        for tabela in TABELAS_DA_COTACAO:
            if tabela in existentes:
                conn.execute(f"UPDATE {tabela} SET pedido = ? WHERE pedido = ?", (novo, antigo))
        conn.execute("INSERT INTO cotacao_edicoes (pedido, campo, antes, depois, editado_em) VALUES (?, ?, ?, ?, ?)",
                     (novo, "pedido", str(antigo), str(novo) + (f" ({nota})" if nota else ""), agora()))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return gravada


def edicoes(conn, pedido):
    return [dict(r) for r in conn.execute(
        "SELECT campo, antes, depois, editado_em FROM cotacao_edicoes WHERE pedido = ? ORDER BY id DESC", (int(pedido),))]


def ja_gravada(conn, pedido):
    """A cotação já foi para a planilha (historico_cotacoes / aba Fretes) pelo atualizador?"""
    return conn.execute("SELECT 1 FROM gravacoes WHERE pedido = ? LIMIT 1", (int(pedido),)).fetchone() is not None


def cancelar_cotacao(conn, pedido, motivo=""):
    """Cotação que não vai continuar (12/11): sai de "Aguardando", nada é apagado."""
    if cotacao(conn, pedido) is None:
        raise ValueError(f"Pedido {pedido} sem cotação registrada.")
    conn.execute("UPDATE cotacoes SET cancelada_em = ?, motivo_cancelamento = ? WHERE pedido = ? AND cancelada_em IS NULL",
                 (agora(), (motivo or "").strip() or None, int(pedido)))
    conn.commit()


def reabrir_cotacao(conn, pedido):
    conn.execute("UPDATE cotacoes SET cancelada_em = NULL, motivo_cancelamento = NULL WHERE pedido = ?", (int(pedido),))
    conn.commit()


def ignorar_correcao(conn, nf, transportadora):
    """Não propor mais trocar a transportadora desta NF para esta (a planilha está certa)."""
    conn.execute("INSERT OR IGNORE INTO correcoes_ignoradas (nf, transportadora, ignorada_em) VALUES (?, ?, ?)",
                 (int(nf), str(transportadora).strip().upper(), agora()))
    conn.commit()


def vincular_pedido(conn, nf, pedido):
    """Pedido digitado na prévia para uma NF (12/11). Nada é apagado: vale o último."""
    conn.execute("INSERT INTO vinculos_manuais (nf, pedido, registrado_em) VALUES (?, ?, ?)",
                 (int(nf), int(pedido), agora()))
    conn.commit()


def vinculos_manuais(conn):
    """{nf: pedido} digitados à mão (o mais recente de cada NF)."""
    return {int(r[0]): int(r[1]) for r in conn.execute(
        "SELECT nf, pedido FROM vinculos_manuais WHERE id IN (SELECT MAX(id) FROM vinculos_manuais GROUP BY nf)")}


def correcoes_ignoradas(conn):
    return [(int(r[0]), r[1]) for r in conn.execute("SELECT nf, transportadora FROM correcoes_ignoradas")]


def registrar_cotacao(conn, pedido, transportadoras, ordem=None, tipo_envio=None, cidade=None, uf=None,
                      volumes=None, peso_kg=None, valor_pedido=None):
    """Registra que a cotação foi pedida a estas transportadoras.

    Pedido já registrado: só acrescenta transportadoras novas (não apaga nem
    muda as respostas já anotadas). Devolve a lista das acrescentadas.
    """
    pedido = int(pedido)
    if not transportadoras:
        raise ValueError("Escolha ao menos uma transportadora.")
    conn.execute(
        """INSERT INTO cotacoes (pedido, ordem, tipo_envio, cidade, uf, volumes, peso_kg, valor_pedido, criada_em)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(pedido) DO NOTHING""",
        (pedido, ordem, tipo_envio, cidade, uf, volumes, peso_kg, valor_pedido, agora()),
    )
    novas = []
    for nome in transportadoras:
        cur = conn.execute(
            "INSERT INTO propostas (pedido, transportadora, atualizada_em) VALUES (?, ?, ?) "
            "ON CONFLICT(pedido, transportadora) DO NOTHING",
            (pedido, str(nome).strip().upper(), agora()),
        )
        if not cur.rowcount:   # 24/11: estava excluída da cotação? volta (aguardando de novo)
            cur = conn.execute(
                "UPDATE propostas SET excluida_em = NULL, motivo_exclusao = NULL, situacao = 'aguardando', "
                "valor = NULL, prazo = NULL, escolhida = 0, atualizada_em = ? "
                "WHERE pedido = ? AND transportadora = ? AND excluida_em IS NOT NULL",
                (agora(), pedido, str(nome).strip().upper()))
        if cur.rowcount:
            novas.append(str(nome).strip().upper())
    if novas:   # cotação reaberta para novas transportadoras
        conn.execute("UPDATE cotacoes SET fechada_em = NULL WHERE pedido = ? AND escolhida IS NULL", (pedido,))
    conn.commit()
    return novas


def anotar(conn, pedido, transportadora, situacao, valor=None, prazo=None):
    """Anota a resposta (ou a falta dela) de uma transportadora."""
    if situacao not in SITUACOES:
        raise ValueError(f"Situação inválida: {situacao}")
    if situacao == RESPONDEU:
        if valor is None or float(valor) <= 0:
            raise ValueError(f"{transportadora}: informe o valor do frete.")
        if prazo is None or int(prazo) <= 0:
            raise ValueError(f"{transportadora}: informe o prazo em dias.")
    else:
        valor = prazo = None
    cur = conn.execute(
        "UPDATE propostas SET situacao = ?, valor = ?, prazo = ?, atualizada_em = ?, "
        "escolhida = CASE WHEN ? = 'respondeu' THEN escolhida ELSE 0 END "
        "WHERE pedido = ? AND transportadora = ? AND excluida_em IS NULL",
        (situacao, None if valor is None else float(valor), None if prazo is None else int(prazo), agora(),
         situacao, int(pedido), str(transportadora).strip().upper()),
    )
    if not cur.rowcount:
        raise ValueError(f"{transportadora} não está na cotação do pedido {pedido}.")
    if situacao != RESPONDEU:   # se era a escolhida, a cotação volta a ficar em aberto
        conn.execute("UPDATE cotacoes SET escolhida = NULL, fechada_em = NULL WHERE pedido = ? AND escolhida = ?",
                     (int(pedido), str(transportadora).strip().upper()))
    conn.commit()


def escolher(conn, pedido, transportadora):
    """Marca a vencedora (só uma por pedido; precisa ter respondido) e fecha a cotação.

    15/12 (usuário): volta a ser usada, como "transportadora escolhida" ANTES da NF (Cotações > Cotadas e ainda sem
    NF; o Faturar mostra). Na planilha de fretes quem manda continua sendo a transportadora da NF (09/11): o
    historico_cotacoes e o VALOR DO FRETE não leem esta marca. Cada troca fica em cotacao_edicoes (campo "escolhida").
    """
    pedido, nome = int(pedido), str(transportadora).strip().upper()
    linha = conn.execute("SELECT situacao FROM propostas WHERE pedido = ? AND transportadora = ?"
                         + (" AND excluida_em IS NULL" if "excluida_em" in _colunas(conn, "propostas") else ""),
                         (pedido, nome)).fetchone()
    if linha is None:
        raise ValueError(f"{nome} não está na cotação do pedido {pedido}.")
    if linha["situacao"] != RESPONDEU:
        raise ValueError(f"{nome} não respondeu: só dá para escolher quem mandou valor e prazo.")
    antes = (cotacao(conn, pedido) or {"escolhida": None})["escolhida"]
    if antes == nome:
        return
    quando = agora()
    conn.execute("UPDATE propostas SET escolhida = (transportadora = ?), atualizada_em = ? WHERE pedido = ?",
                 (nome, quando, pedido))
    conn.execute("UPDATE cotacoes SET escolhida = ?, fechada_em = ? WHERE pedido = ?", (nome, quando, pedido))
    _anotar_edicao(conn, pedido, "escolhida", antes, nome, quando)
    conn.commit()


def desfazer_escolha(conn, pedido):
    antes = (cotacao(conn, pedido) or {"escolhida": None})["escolhida"]
    quando = agora()
    conn.execute("UPDATE propostas SET escolhida = 0, atualizada_em = ? WHERE pedido = ?", (quando, int(pedido)))
    conn.execute("UPDATE cotacoes SET escolhida = NULL, fechada_em = NULL WHERE pedido = ?", (int(pedido),))
    if antes is not None:
        _anotar_edicao(conn, pedido, "escolhida", antes, None, quando)
    conn.commit()


def _anotar_edicao(conn, pedido, campo, antes, depois, quando):
    """15/12: histórico da escolha (a tabela nasce no `conectar`; banco antigo sem ela = sem histórico)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'cotacao_edicoes'").fetchone():
        conn.execute("INSERT INTO cotacao_edicoes (pedido, campo, antes, depois, editado_em) VALUES (?, ?, ?, ?, ?)",
                     (int(pedido), campo, antes, depois, quando))


def cotacao(conn, pedido):
    return conn.execute("SELECT * FROM cotacoes WHERE pedido = ?", (int(pedido),)).fetchone()


def propostas(conn, pedido, com_excluidas=False):
    filtro = "" if com_excluidas else " AND excluida_em IS NULL"
    return [dict(r) for r in conn.execute(
        "SELECT transportadora, situacao, valor, prazo, escolhida, atualizada_em, excluida_em, motivo_exclusao "
        f"FROM propostas WHERE pedido = ?{filtro} ORDER BY transportadora", (int(pedido),))]


def excluir_transportadora(conn, pedido, transportadora, motivo):
    """24/11 (usuário): tira a transportadora da cotação, com motivo. Nada é apagado: a linha fica marcada
    (`excluida_em`) e sai das telas, das contas de resposta e do historico_cotacoes. Incluir de novo a devolve."""
    motivo = " ".join(str(motivo or "").split())
    if not motivo:
        raise ValueError("Diga o motivo da exclusão.")
    nome = str(transportadora).strip().upper()
    cur = conn.execute("UPDATE propostas SET excluida_em = ?, motivo_exclusao = ?, escolhida = 0 "
                       "WHERE pedido = ? AND transportadora = ? AND excluida_em IS NULL",
                       (agora(), motivo[:200], int(pedido), nome))
    if not cur.rowcount:
        raise ValueError(f"{nome} não está na cotação do pedido {pedido}.")
    conn.execute("UPDATE cotacoes SET escolhida = NULL, fechada_em = NULL WHERE pedido = ? AND escolhida = ?",
                 (int(pedido), nome))
    conn.commit()


def excluidas(conn, pedido):
    return [p for p in propostas(conn, pedido, com_excluidas=True) if p["excluida_em"]]


def cotacoes(conn, abertas=None):
    """Lista de cotações com contagem de respostas. abertas=True/False filtra."""
    filtro = ""
    if abertas is True:
        filtro = "WHERE c.escolhida IS NULL"
    elif abertas is False:
        filtro = "WHERE c.escolhida IS NOT NULL"
    return [dict(r) for r in conn.execute(f"""
        SELECT c.pedido, c.ordem, c.cidade, c.uf, c.volumes, c.valor_pedido, c.criada_em, c.escolhida, c.fechada_em,
               c.cancelada_em, c.motivo_cancelamento,
               COUNT(p.id) AS pedidas,
               SUM(p.situacao = 'respondeu') AS responderam,
               SUM(p.situacao = 'aguardando') AS aguardando
        FROM cotacoes c LEFT JOIN propostas p ON p.pedido = c.pedido AND p.excluida_em IS NULL
        {filtro}
        GROUP BY c.pedido ORDER BY c.criada_em DESC""")]


# ---------------------------------------------------------------- cobrança de quem não respondeu (25/11)
def _colunas(conn, tabela):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tabela})")}


HORAS_SEM_RESPOSTA = 2   # item 4 da lista de recomendações (24/11): "não respondeu em 2 horas fica destacada"


def sem_resposta(conn, horas=HORAS_SEM_RESPOSTA, agora_=None):
    """Transportadoras ainda "aguardando" há `horas` ou mais, em cotações abertas (não canceladas, sem escolhida).
    Desde = quando a transportadora entrou na cotação (`propostas.atualizada_em`: só muda quando a resposta é
    anotada). Mais antigas primeiro."""
    agora_ = agora_ or datetime.now()
    limite = (agora_ - timedelta(hours=horas)).isoformat(timespec="seconds")
    cancelada = "AND c.cancelada_em IS NULL" if "cancelada_em" in _colunas(conn, "cotacoes") else ""
    excluida = "AND p.excluida_em IS NULL" if "excluida_em" in _colunas(conn, "propostas") else ""
    juntada = ("AND c.pedido NOT IN (SELECT pedido FROM cotacoes_juntas WHERE desfeita_em IS NULL)"   # 01/12
               if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'cotacoes_juntas'").fetchone() else "")
    linhas = [dict(r) for r in conn.execute(f"""
        SELECT p.transportadora, c.pedido, c.cidade, c.uf, c.volumes, c.peso_kg, p.atualizada_em AS desde
        FROM propostas p JOIN cotacoes c ON c.pedido = p.pedido
        WHERE p.situacao = ? AND c.escolhida IS NULL AND p.atualizada_em <= ? {cancelada} {excluida} {juntada}
        ORDER BY p.atualizada_em, c.pedido""", (AGUARDANDO, limite))]
    for r in linhas:
        r["horas"] = round((agora_ - datetime.fromisoformat(r["desde"])).total_seconds() / 3600, 1)
    return linhas


def mensagem_cobranca(transportadora, pendentes):
    """Texto para cobrar a resposta pelo WhatsApp: uma mensagem por transportadora com todos os pedidos dela.
    `pendentes`: linhas de `sem_resposta` dessa transportadora. Só dados da cotação (sem nome de cliente)."""
    itens = []
    for r in pendentes:
        destino = "/".join(x for x in (r.get("cidade") or "", r.get("uf") or "") if x)
        vol = f"{int(r['volumes'])} vol" if r.get("volumes") else ""
        itens.append("- Pedido " + " · ".join(x for x in (str(r["pedido"]), destino, vol) if x))
    plural = len(itens) > 1
    nome = str(transportadora).strip()
    nome = nome if len(nome) <= 3 else nome.title()      # TEX fica TEX; KRONOS vira Kronos
    return (f"Olá, {nome}! Ainda estou aguardando a cotação "
            + ("destes pedidos" if plural else "deste pedido") + ":\n" + "\n".join(itens)
            + "\nConsegue me passar o valor e o prazo? Obrigado!")


def linhas_historico(conn, pedido, escolhida_curta=None):
    """Linhas para a aba historico_cotacoes (Fase 3): só quem respondeu.

    `escolhida_curta`: transportadora da NF no nome curto da planilha (KRONOS,
    TEX...). Desde 09/11 é ela que define "Escolhida" (não há mais escolha manual).

    [{'Pedido', 'Transportadora', 'Valor Frete', 'Prazo', 'Escolhida' ('Sim'/'Não')}]
    """
    return [
        {"Pedido": int(pedido),
         "Transportadora": NOME_NA_PLANILHA.get(p["transportadora"], p["transportadora"].title()),
         "Valor Frete": p["valor"],
         "Prazo": p["prazo"],
         "Escolhida": "Sim" if (NOME_NA_PLANILHA.get(p["transportadora"], p["transportadora"]).upper() == escolhida_curta
                                if escolhida_curta is not None else p["escolhida"]) else "Não"}
        for p in propostas(conn, pedido) if p["situacao"] == RESPONDEU
    ]


def registrar_gravacoes(conn, linhas, destino):
    """linhas: dicionários com NF, Pedido, DATA, TRANSPORTADORA, VALOR DO FRETE, origem_frete."""
    agora_ = agora()
    for l in linhas:
        valor = l.get("VALOR DO FRETE")
        conn.execute(
            """INSERT INTO gravacoes (nf, pedido, data_nf, transportadora, valor_frete, origem_frete, destino, gravado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (int(l["NF"]), int(l["Pedido"]) if l.get("Pedido") not in (None, "") else None,
             str(l.get("DATA") or "")[:10] or None, l.get("TRANSPORTADORA"),
             None if valor in (None, "") else float(valor), l["origem_frete"], destino, agora_),
        )
    conn.commit()


def indicadores_por_mes(conn):
    """Por mês: cotações registradas, taxa de resposta e de onde veio o frete
    gravado na planilha oficial (cotação / rateio / digitado / vazio)."""
    cot = {r["mes"]: dict(r) for r in conn.execute("""
        SELECT substr(c.criada_em, 1, 7) AS mes, COUNT(DISTINCT c.pedido) AS cotacoes,
               COUNT(p.id) AS pedidas, SUM(p.situacao = 'respondeu') AS respondeu,
               SUM(p.situacao = 'não respondeu') AS nao_respondeu
        FROM cotacoes c LEFT JOIN propostas p ON p.pedido = c.pedido AND p.excluida_em IS NULL GROUP BY mes""")}
    grav = {r["mes"]: dict(r) for r in conn.execute("""
        SELECT substr(data_nf, 1, 7) AS mes, COUNT(DISTINCT nf) AS nfs,
               SUM(origem_frete = 'cotação') AS da_cotacao, SUM(origem_frete = 'rateio') AS do_rateio,
               SUM(origem_frete = 'digitado') AS digitado, SUM(origem_frete = 'vazio') AS vazio
        FROM gravacoes WHERE id IN (SELECT MAX(id) FROM gravacoes WHERE destino = 'oficial' GROUP BY nf)
        GROUP BY mes""")}
    linhas = []
    for mes in sorted(set(cot) | set(grav), reverse=True):
        c, g = cot.get(mes, {}), grav.get(mes, {})
        pedidas = c.get("pedidas") or 0
        nfs = g.get("nfs") or 0
        linhas.append({
            "mes": mes, "cotacoes": c.get("cotacoes") or 0, "pedidas": pedidas,
            "taxa_resposta": round(100 * (c.get("respondeu") or 0) / pedidas, 1) if pedidas else None,
            "nfs_gravadas": nfs, "da_cotacao": g.get("da_cotacao") or 0, "do_rateio": g.get("do_rateio") or 0,
            "digitado": g.get("digitado") or 0, "vazio": g.get("vazio") or 0,
            "pct_cotacao": round(100 * ((g.get("da_cotacao") or 0) + (g.get("do_rateio") or 0)) / nfs, 1)
            if nfs else None,
        })
    return linhas


def resposta_por_transportadora_mes(conn):
    """Taxa de resposta de cada transportadora em cada mês."""
    return [dict(r) for r in conn.execute("""
        SELECT substr(c.criada_em, 1, 7) AS mes, p.transportadora, COUNT(*) AS pedidas,
               SUM(p.situacao = 'respondeu') AS respondeu,
               ROUND(100.0 * SUM(p.situacao = 'respondeu') / COUNT(*), 1) AS taxa,
               ROUND(AVG(CASE WHEN p.situacao = 'respondeu' THEN p.valor END), 2) AS valor_medio,
               ROUND(AVG(CASE WHEN p.situacao = 'respondeu' THEN p.prazo END), 1) AS prazo_medio
        FROM propostas p JOIN cotacoes c ON c.pedido = p.pedido
        WHERE p.situacao <> 'não cotei' AND p.excluida_em IS NULL
        GROUP BY mes, p.transportadora ORDER BY mes DESC, pedidas DESC""")]


def taxa_de_resposta(conn):
    """Por transportadora: pedidas, respondeu, não respondeu, escolhida (para análise)."""
    return [dict(r) for r in conn.execute("""
        SELECT transportadora, COUNT(*) AS pedidas,
               SUM(situacao = 'respondeu') AS respondeu,
               SUM(situacao = 'não respondeu') AS nao_respondeu,
               SUM(situacao = 'não cotei') AS nao_cotei,
               SUM(escolhida) AS escolhida
        FROM propostas WHERE excluida_em IS NULL GROUP BY transportadora ORDER BY pedidas DESC""")]
