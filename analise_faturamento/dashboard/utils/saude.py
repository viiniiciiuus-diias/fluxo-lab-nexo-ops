"""Indicadores do painel "Saúde dos dados".

Funções puras: recebem uma conexão SQLite e devolvem DataFrames/dicionários,
para poderem ser testadas sem Streamlit. Só grava no banco o que o usuário
marca na tela: números de NF desconsiderados (`desconsiderar_numeros`).
"""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

# Mesmo filtro da importação incremental: só a matriz entra no banco.
CNPJ_MATRIZ = "11444777000161"

# A tarefa agendada roda a cada 5 min (era 15 até 17/11); passou disso com folga, algo parou.
MINUTOS_SEM_ATUALIZAR_ALERTA = 20   # 17/11: era 45 (com a tarefa a cada 15 min)

# Buraco cuja nota anterior saiu há menos disso pode ser só um XML ainda não copiado.
MINUTOS_BURACO_RECENTE = 60

_RE_ARQUIVO = re.compile(r"^(XML|NF)\s+0*(\d+)", re.IGNORECASE)


def _tabela_existe(conn, nome):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)
    ).fetchone() is not None


def _data_hora(valor):
    """Converte texto ISO (com ou sem fuso) em datetime local sem fuso."""
    if not valor:
        return None
    try:
        momento = datetime.fromisoformat(str(valor))
    except ValueError:
        return None
    return momento.replace(tzinfo=None)


# =========================================================
# ATUALIZAÇÃO
# =========================================================

def situacao_atualizacao(conn, agora=None):
    """Última execução, última execução ok e alerta se a importação parou."""
    agora = agora or datetime.now()
    vazio = {"ultima": None, "ultima_ok": None, "minutos_desde_ok": None,
             "execucoes_hoje": 0, "falhas_hoje": 0, "alerta": "Nenhuma importação registrada."}
    if not _tabela_existe(conn, "execucoes_importacao"):
        return vazio

    def _uma(sql, *args):
        cursor = conn.execute(sql, args)
        row = cursor.fetchone()
        return dict(zip([c[0] for c in cursor.description], row)) if row else None

    ultima = _uma("SELECT * FROM execucoes_importacao WHERE fim IS NOT NULL ORDER BY id DESC LIMIT 1")
    ultima_ok = _uma(
        "SELECT * FROM execucoes_importacao WHERE fim IS NOT NULL AND situacao = 'ok' ORDER BY id DESC LIMIT 1"
    )
    hoje = agora.date().isoformat()
    execucoes_hoje, falhas_hoje = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(situacao <> 'ok'), 0) FROM execucoes_importacao "
        "WHERE fim IS NOT NULL AND substr(inicio, 1, 10) = ?",
        (hoje,),
    ).fetchone()

    minutos = None
    alerta = None
    if ultima_ok:
        fim_ok = _data_hora(ultima_ok["fim"])
        if fim_ok:
            minutos = int((agora - fim_ok).total_seconds() // 60)
            if minutos > MINUTOS_SEM_ATUALIZAR_ALERTA:
                alerta = (f"A última importação sem problemas foi há {minutos} min. "
                          "Confira se a tarefa do Agendador está rodando.")
    elif ultima:
        alerta = "Nenhuma importação terminou sem problemas ainda."
    else:
        alerta = vazio["alerta"]
    if ultima and ultima["situacao"] != "ok":
        alerta = f"A última importação terminou como \"{ultima['situacao']}\"."

    return {"ultima": ultima, "ultima_ok": ultima_ok, "minutos_desde_ok": minutos,
            "execucoes_hoje": int(execucoes_hoje), "falhas_hoje": int(falhas_hoje), "alerta": alerta}


# =========================================================
# NOTAS DO DIA E CANCELADAS
# =========================================================

_SQL_NOTAS = """
SELECT n.id, n.numero, n.chave_nfe, n.data, n.destinatario, n.uf_dest, n.valor_total, n.status,
       COALESCE(t.transportadora, '') AS transportadora,
       (SELECT group_concat(DISTINCT i.tipo_operacao) FROM itens i WHERE i.nota_id = n.id) AS operacoes
FROM notas n
LEFT JOIN transportes t ON t.nota_id = n.id
WHERE substr(n.chave_nfe, 7, 14) = ?
"""


def _notas(conn, filtro="", params=()):
    df = pd.read_sql_query(_SQL_NOTAS + filtro + " ORDER BY CAST(n.numero AS INTEGER)",
                           conn, params=(CNPJ_MATRIZ, *params))
    df["numero"] = pd.to_numeric(df["numero"], errors="coerce").astype("Int64")
    df["data"] = pd.to_datetime(df["data"].str.slice(0, 19), errors="coerce")
    df["transportadora"] = df["transportadora"].fillna("").str.strip()
    df["operacoes"] = df["operacoes"].fillna("")
    return df


def notas_do_dia(conn, dia=None):
    """Notas emitidas no dia e quantas notas novas a importação trouxe nesse dia."""
    dia = (dia or date.today()).isoformat()
    emitidas = _notas(conn, " AND substr(n.data, 1, 10) = ?", (dia,))
    importadas = 0
    if _tabela_existe(conn, "documentos_importados"):
        importadas = conn.execute(
            "SELECT COUNT(*) FROM documentos_importados WHERE resultado = 'nota_nova' "
            "AND substr(processado_em, 1, 10) = ?",
            (dia,),
        ).fetchone()[0]
    return emitidas, int(importadas)


def canceladas(conn, inicio, fim):
    """Notas canceladas, com o evento de cancelamento quando existe.

    O período vale pela data do cancelamento (ou da emissão, se o evento não
    estiver no banco).
    """
    df = _notas(conn, " AND n.status = 'CANCELADA'")
    if _tabela_existe(conn, "eventos_nfe"):
        eventos = pd.read_sql_query(
            "SELECT chave_nfe, data_evento, protocolo AS protocolo_cancelamento, justificativa "
            "FROM eventos_nfe WHERE tp_evento = '110111'",
            conn,
        ).drop_duplicates("chave_nfe", keep="last")
        df = df.merge(eventos, on="chave_nfe", how="left")
    else:
        df["data_evento"] = None
        df["protocolo_cancelamento"] = None
        df["justificativa"] = None
    df["data_cancelamento"] = pd.to_datetime(df["data_evento"].str.slice(0, 19), errors="coerce")
    referencia = df["data_cancelamento"].fillna(df["data"]).dt.date
    df = df[(referencia >= inicio) & (referencia <= fim)]
    return df.drop(columns=["data_evento"]).sort_values("numero", ascending=False)


# =========================================================
# ERROS DA IMPORTAÇÃO
# =========================================================

def erros_importacao(conn, dias=30, agora=None):
    """Arquivos que deram erro (situação atual) e execuções que não terminaram ok."""
    agora = agora or datetime.now()
    desde = (agora - timedelta(days=dias)).isoformat(timespec="seconds")
    arquivos = pd.DataFrame(columns=["fonte", "nome", "mensagem", "processado_em"])
    execucoes = pd.DataFrame(columns=["id", "inicio", "acionado_por", "situacao", "erros", "mensagem"])
    ignorados = pd.DataFrame(columns=["fonte", "nome", "tipo", "mensagem"])
    if _tabela_existe(conn, "documentos_importados"):
        arquivos = pd.read_sql_query(
            "SELECT fonte, nome, mensagem, processado_em FROM documentos_importados "
            "WHERE resultado = 'erro' ORDER BY processado_em DESC",
            conn,
        )
        ignorados = pd.read_sql_query(
            "SELECT fonte, nome, tipo, mensagem FROM documentos_importados "
            "WHERE resultado = 'ignorado' AND tipo = 'nfe' ORDER BY nome",
            conn,
        )
    if _tabela_existe(conn, "execucoes_importacao"):
        execucoes = pd.read_sql_query(
            "SELECT id, inicio, acionado_por, situacao, erros, mensagem FROM execucoes_importacao "
            "WHERE (situacao <> 'ok' OR fim IS NULL) AND inicio >= ? ORDER BY id DESC",
            conn,
            params=(desde,),
        )
    return arquivos, execucoes, ignorados


# =========================================================
# BURACOS NA NUMERAÇÃO
# =========================================================

def numeros_em_arquivos(nomes):
    """Separa números de NF com XML e com DANFE a partir dos nomes da TEMP BKP.

    Nomes no padrão do renomeador: `XML 000281234.xml` e `NF 000281234.pdf`.
    """
    com_xml, com_danfe = set(), set()
    for nome in nomes:
        m = _RE_ARQUIVO.match(nome)
        if not m:
            continue
        numero = int(m.group(2))
        if m.group(1).upper() == "XML" and nome.lower().endswith(".xml"):
            com_xml.add(numero)
        elif m.group(1).upper() == "NF" and nome.lower().endswith(".pdf"):
            com_danfe.add(numero)
    return com_xml, com_danfe


def _faixas(numeros):
    """[1, 2, 3, 7] -> [(1, 3), (7, 7)]"""
    faixas = []
    for n in sorted(numeros):
        if faixas and n == faixas[-1][1] + 1:
            faixas[-1][1] = n
        else:
            faixas.append([n, n])
    return [tuple(f) for f in faixas]


def buracos_numeracao(conn, nomes_temp_bkp=None, agora=None):
    """Números da série 1 da matriz que não têm nota nem inutilização no banco.

    Olha só entre o menor e o maior número do banco. Cada faixa de números
    seguidos vira uma linha, com a nota anterior/seguinte e um diagnóstico:
    - XML existe na TEMP BKP mas não está no banco: ver erros da importação;
    - só o DANFE existe: o XML não foi salvo;
    - nada existe: XML não salvo **ou** inutilização não registrada (só a
      SEFAZ/Protheus responde);
    - nota anterior emitida há pouco: pode ser só um XML ainda não copiado.
    `nomes_temp_bkp=None` quando a pasta não pôde ser lida (diagnóstico sem ela).
    """
    agora = agora or datetime.now()
    colunas = ["inicio", "fim", "quantidade", "nota_anterior", "emissao_anterior",
               "nota_seguinte", "emissao_seguinte", "diagnostico"]
    notas = pd.read_sql_query(
        "SELECT CAST(numero AS INTEGER) AS numero, data FROM notas "
        "WHERE substr(chave_nfe, 7, 14) = ? AND CAST(substr(chave_nfe, 23, 3) AS INTEGER) = 1",
        conn,
        params=(CNPJ_MATRIZ,),
    )
    if notas.empty:
        return pd.DataFrame(columns=colunas)
    datas = dict(zip(notas["numero"], notas["data"]))
    existentes = set(datas)

    desconsiderados = set(numeros_desconsiderados(conn)["numero"])

    inutilizados = set()
    if _tabela_existe(conn, "inutilizacoes"):
        for n_ini, n_fin in conn.execute(
            "SELECT n_ini, n_fin FROM inutilizacoes WHERE cnpj = ? AND CAST(serie AS INTEGER) = 1",
            (CNPJ_MATRIZ,),
        ):
            inutilizados.update(range(int(n_ini), int(n_fin) + 1))

    menor, maior = min(existentes), max(existentes)
    faltando = [n for n in range(menor, maior + 1)
                if n not in existentes and n not in inutilizados and n not in desconsiderados]

    com_xml, com_danfe = numeros_em_arquivos(nomes_temp_bkp or [])
    linhas = []
    for inicio, fim in _faixas(faltando):
        # vizinhas = notas mais próximas (pulando inutilizações), para dar a data
        anterior = max(n for n in existentes if n < inicio)
        seguinte = min(n for n in existentes if n > fim)
        faixa = range(inicio, fim + 1)
        emissao_anterior = _data_hora(datas.get(anterior))
        if any(n in com_xml for n in faixa):
            diagnostico = "XML está na TEMP BKP mas não entrou no banco (ver erros/ignorados)"
        elif any(n in com_danfe for n in faixa):
            diagnostico = "XML não salvo (o DANFE está na TEMP BKP)"
        elif emissao_anterior and agora - emissao_anterior < timedelta(minutes=MINUTOS_BURACO_RECENTE):
            diagnostico = "Recente: o XML pode ainda não ter sido copiado"
        elif nomes_temp_bkp is None:
            diagnostico = "XML não salvo ou inutilização não registrada (TEMP BKP não lida)"
        else:
            diagnostico = "XML não salvo ou inutilização não registrada"
        linhas.append({
            "inicio": inicio, "fim": fim, "quantidade": fim - inicio + 1,
            "nota_anterior": anterior,
            "emissao_anterior": emissao_anterior,
            "nota_seguinte": seguinte,
            "emissao_seguinte": _data_hora(datas.get(seguinte)),
            "diagnostico": diagnostico,
        })
    df = pd.DataFrame(linhas, columns=colunas)
    for col in ("nota_anterior", "nota_seguinte"):
        df[col] = df[col].astype("Int64")
    for col in ("emissao_anterior", "emissao_seguinte"):
        df[col] = pd.to_datetime(df[col])
    return df.sort_values("inicio", ascending=False).reset_index(drop=True)


# =========================================================
# VENDAS SEM TRANSPORTADORA
# =========================================================

def vendas_sem_transportadora(conn, inicio, fim):
    """Notas autorizadas com item de venda e sem transportadora no XML.

    Não diferencia "Nosso Carro"/retirada de cotação pendente: o XML não diz.
    Carta de correção que acrescente a transportadora ainda não é lida.
    """
    df = _notas(conn, " AND n.status = 'AUTORIZADA' AND substr(n.data, 1, 10) BETWEEN ? AND ?",
                (inicio.isoformat(), fim.isoformat()))
    venda = df["operacoes"].str.split(",").apply(lambda ops: "VENDA" in ops)
    return df[venda & (df["transportadora"] == "")].sort_values("numero", ascending=False)


# =========================================================
# BOLETOS PENDENTES
# =========================================================

FORMA_BOLETO = "15"  # tPag 15 = boleto bancário

# Regra confirmada (CLAUDE.md): condições com estes textos não geram boleto.
TEXTOS_SEM_BOLETO = ("LINK PGTO", "COLIBRI", "A VISTA")

_RE_BOLETO = re.compile(r"\bNF\s+(\d+)((?:\s+\d{1,3}(?![\dB]))*)(?:\D*?(\d+)\s*B)?", re.IGNORECASE)


def ler_condicoes_sem_boleto(caminho):
    """Códigos de condição de pagamento que não geram boleto (um por linha, # = comentário)."""
    try:
        linhas = Path(caminho).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {l.split("#")[0].strip().zfill(3) for l in linhas if l.split("#")[0].strip()}


def boletos_por_nf(nomes):
    """{número da NF: quantidade de boletos} a partir dos nomes da pasta de boletos.

    Padrão do renomeador: `<RAZÃO> NF 281234 3B.pdf` (3 boletos). Também entende
    nomes antigos com duas notas (`NF 277872 873 5B.pdf` = 277872 e 277873) e sem
    quantidade (`NF 277891.pdf`, quantidade desconhecida = 0).
    """
    resultado = {}
    for nome in nomes:
        if not nome.lower().endswith(".pdf"):
            continue
        m = _RE_BOLETO.search(nome)
        if not m:
            continue
        principal = m.group(1)
        numeros = [int(principal)]
        for sufixo in (m.group(2) or "").split():
            numeros.append(int(principal[: len(principal) - len(sufixo)] + sufixo))
        quantidade = int(m.group(3)) if m.group(3) else 0
        for n in numeros:
            resultado[n] = max(resultado.get(n, 0), quantidade)
    return resultado


# condição com entrada no ato ("160 - ATO + BOLETO ATE 10 PARCELAS"); palavra
# inteira, para não pegar "CONTATO" e parecidos
RE_ATO = re.compile(r"\bATO\b")


# ---------------------------------------------------------------- conferido à mão (13/11)
CONFERIDO = "conferido"
TIPOS_CONFERENCIA = ("boleto", "cnab", "pedido", "pagamento")   # pedido: NF x pedido baixado (13/11)
# pagamento (02/12): NF à vista/LINK PGTO sem pagamento lançado nas planilhas, conferida (painel Financeiro)


def conferidos(conn, tipo):
    """{nf: motivo} das notas marcadas como conferidas (e não desfeitas)."""
    if not _tabela_existe(conn, "conferencias_manuais"):
        return {}
    return {int(r[0]): r[1] for r in conn.execute(
        "SELECT nf, motivo FROM conferencias_manuais WHERE tipo = ? AND desfeita_em IS NULL", (tipo,))}


def marcar_conferido(conn, tipo, nfs, motivo="", por=""):
    """O usuário conferiu e está certo: a NF sai das pendências daquele tipo."""
    if tipo not in TIPOS_CONFERENCIA:
        raise ValueError(f"Tipo inválido: {tipo}")
    ja = conferidos(conn, tipo)
    novas = [int(n) for n in nfs if int(n) not in ja]
    conn.executemany(
        "INSERT INTO conferencias_manuais (tipo, nf, motivo, marcada_em, marcada_por) VALUES (?,?,?,?,?)",
        [(tipo, n, (motivo or "").strip(), datetime.now().isoformat(timespec="seconds"), por or "") for n in novas])
    conn.commit()
    return len(novas)


def desfazer_conferido(conn, tipo, nf):
    conn.execute("UPDATE conferencias_manuais SET desfeita_em = ? WHERE tipo = ? AND nf = ? AND desfeita_em IS NULL",
                 (datetime.now().isoformat(timespec="seconds"), tipo, int(nf)))
    conn.commit()


def _sem_acento(texto):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)).upper()


def boletos_pendentes(conn, nomes_boletos, condicoes_sem_boleto, inicio, fim, hoje=None, incluir_hoje=False):
    """NF-e que deveriam ter boleto e não têm o PDF na pasta de boletos.

    "Deveria ter": nota autorizada da matriz com forma de pagamento boleto (tPag
    15) e parcelas no XML, emitida ANTES de hoje (o boleto é gerado no mesmo dia
    do faturamento). Fica de fora quando o pedido ligado à nota (mesmo CNPJ,
    mesmo valor total, data do pedido até a da NF) tem condição que não gera
    boleto. Sem pedido encontrado, a nota continua na lista.

    Devolve todas as notas que deveriam ter boleto, com a coluna `situacao`:
    "sem boleto", "quantidade diferente", "ok" ou "condição sem boleto".
    """
    hoje = hoje or date.today()
    colunas = ["numero", "data", "destinatario", "documento_destinatario", "valor_total",
               "qtd_parcelas", "boletos_na_pasta", "pedido", "condicao", "situacao", "boletos_esperados"]
    if not _tabela_existe(conn, "pedidos_pdf"):
        return pd.DataFrame(columns=colunas)
    # padrão: até ontem (o boleto sai no mesmo dia); `incluir_hoje` serve para a
    # conferência do dia ("quais notas de hoje ainda não têm boleto impresso")
    fim_efetivo = min(fim, hoje if incluir_hoje else hoje - timedelta(days=1))
    notas = pd.read_sql_query(
        """
        SELECT numero, data, destinatario, documento_destinatario, valor_total, qtd_parcelas
        FROM notas
        WHERE substr(chave_nfe, 7, 14) = ? AND status = 'AUTORIZADA'
          AND (',' || forma_pagamento || ',') LIKE ? AND qtd_parcelas > 0
          AND substr(data, 1, 10) BETWEEN ? AND ?
        """,
        conn,
        params=(CNPJ_MATRIZ, f"%,{FORMA_BOLETO},%", inicio.isoformat(), fim_efetivo.isoformat()),
    )
    if notas.empty:
        return pd.DataFrame(columns=colunas)
    notas["numero"] = pd.to_numeric(notas["numero"], errors="coerce").astype("Int64")
    notas["dia"] = notas["data"].str.slice(0, 10)
    notas["data"] = pd.to_datetime(notas["data"].str.slice(0, 19), errors="coerce")

    # Pedidos: última versão de cada número, só os lidos sem erro.
    pedidos = pd.read_sql_query(
        """
        SELECT p.numero, p.data, p.cnpj_cliente, p.valor_total, p.condicao_codigo, p.condicao_descricao
        FROM pedidos_pdf p
        WHERE p.erro IS NULL AND p.versao = (SELECT MAX(versao) FROM pedidos_pdf q
                                             WHERE q.numero = p.numero AND q.erro IS NULL)
        """,
        conn,
    )
    pedidos["centavos"] = (pedidos["valor_total"].fillna(-1) * 100).round().astype("int64")
    notas["centavos"] = (notas["valor_total"] * 100).round().astype("int64")
    ligacao = notas.reset_index().merge(
        pedidos, left_on=["documento_destinatario", "centavos"],
        right_on=["cnpj_cliente", "centavos"], how="inner", suffixes=("", "_pedido"),
    )
    ligacao = ligacao[ligacao["data_pedido"] <= ligacao["dia"]] if "data_pedido" in ligacao else ligacao

    notas["pedido"] = ""
    notas["condicao"] = "pedido não encontrado"
    notas["sem_boleto"] = False
    if not ligacao.empty:
        # 24/11 (velocidade): de uma vez para a tabela toda; antes era um pd.Series por nota (~2,5 s por clique na
        # Saúde dos dados, que chama esta função 5 vezes). Mesma regra e mesmo resultado.
        cod = ligacao["condicao_codigo"].map(lambda c: str(c) if c is not None and pd.notna(c) else "None")
        desc = ligacao["condicao_descricao"].map(lambda d: str(d) if d is not None and pd.notna(d) else "None")
        ligacao = ligacao.assign(
            _cond=cod + " - " + desc,
            _sem=ligacao["condicao_codigo"].fillna("").astype(str).str.zfill(3).isin(condicoes_sem_boleto)
            | ligacao["condicao_descricao"].map(lambda d: any(t in _sem_acento(d) for t in TEXTOS_SEM_BOLETO)))
        g = ligacao.groupby("index")
        notas.loc[g.size().index, "pedido"] = g["numero_pedido"].agg(
            lambda s: ", ".join(str(n) for n in sorted(s.unique())))
        notas.loc[g.size().index, "condicao"] = g["_cond"].agg(lambda s: " / ".join(sorted(set(s))))
        notas.loc[g.size().index, "sem_boleto"] = g["_sem"].all()

    na_pasta = boletos_por_nf(nomes_boletos or [])
    notas["boletos_na_pasta"] = notas["numero"].map(lambda n: na_pasta.get(int(n))).astype("Int64")
    # "ATO + BOLETO" (regra do usuário, 12/11): a 1ª parcela é paga no ato e o
    # boleto sai só a partir da 2ª, então espera-se uma a menos que no XML.
    no_ato = notas["condicao"].map(lambda c: bool(RE_ATO.search(_sem_acento(c))))
    notas["boletos_esperados"] = (notas["qtd_parcelas"] - no_ato.astype(int)).clip(lower=0).astype("Int64")

    marcadas = conferidos(conn, "boleto")
    from . import trocas            # 04/12: nota de devolução/troca que usa o boleto da original (ou sem boleto)
    sem_boleto_troca = trocas.nfs_sem_boleto_proprio(conn)

    def _situacao(r):
        if r["sem_boleto"] or r["boletos_esperados"] == 0 or int(r["numero"]) in sem_boleto_troca:
            return "condição sem boleto"
        if int(r["numero"]) in marcadas:      # conferida à mão (13/11): ex. boleto gerado direto no banco
            return CONFERIDO
        if pd.isna(r["boletos_na_pasta"]):
            return "sem boleto"
        if r["boletos_na_pasta"] and r["boletos_na_pasta"] != r["boletos_esperados"]:
            return "quantidade diferente"
        return "ok"

    notas["situacao"] = notas.apply(_situacao, axis=1)
    return notas[colunas].sort_values("numero", ascending=False).reset_index(drop=True)


# =========================================================
# NÚMEROS DESCONSIDERADOS (marcados pelo usuário)
# =========================================================

SERIE_MATRIZ = 1


def numeros_desconsiderados(conn):
    """Números marcados como inexistentes (ativos), com motivo e data."""
    colunas = ["numero", "motivo", "marcado_em"]
    if not _tabela_existe(conn, "numeracao_desconsiderada"):
        return pd.DataFrame(columns=colunas)
    return pd.read_sql_query(
        "SELECT numero, motivo, marcado_em FROM numeracao_desconsiderada "
        "WHERE cnpj = ? AND serie = ? AND ativo = 1 ORDER BY numero DESC",
        conn,
        params=(CNPJ_MATRIZ, SERIE_MATRIZ),
    )


def desconsiderar_numeros(conn, numeros, motivo):
    """Marca números como inexistentes (não aparecem mais como buraco)."""
    from .db import now_iso

    agora = now_iso()
    for numero in numeros:
        conn.execute(
            """
            INSERT INTO numeracao_desconsiderada (cnpj, serie, numero, motivo, marcado_em, ativo)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(cnpj, serie, numero) DO UPDATE SET
                motivo = excluded.motivo, marcado_em = excluded.marcado_em,
                ativo = 1, desfeito_em = NULL
            """,
            (CNPJ_MATRIZ, SERIE_MATRIZ, int(numero), (motivo or "").strip() or None, agora),
        )
    conn.commit()
    return len(numeros)


def nota_para_devolucao(conn, nf):
    """Dados da NF da matriz para conferir antes de marcar a devolução (25/11): número, destinatário, data, valor,
    status, se tem item de venda e se já está marcada como devolvida. None se a NF não está no banco."""
    r = conn.execute(
        """SELECT CAST(n.numero AS INTEGER), n.destinatario, substr(n.data, 1, 10), n.valor_total, n.status,
                  EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA'),
                  EXISTS (SELECT 1 FROM devolucoes_sem_xml d WHERE d.nf_venda = CAST(n.numero AS INTEGER)
                          AND d.desfeita_em IS NULL)
           FROM notas n WHERE CAST(n.numero AS INTEGER) = ? AND substr(n.chave_nfe, 7, 14) = ?""",
        (int(nf), CNPJ_MATRIZ)).fetchone()
    if r is None:
        return None
    return dict(zip(("numero", "destinatario", "data", "valor_total", "status", "venda", "ja_devolvida"), r))


def registrar_devolucao_sem_xml(conn, nf_venda, nf_devolucao=None, motivo=None):
    """Liga a nota própria de devolução (sem XML) à NF de venda devolvida.

    A venda precisa estar no banco, autorizada e com item de venda. O número
    da NF de devolução, se aparecer como buraco, é desconsiderado junto.
    """
    from .db import now_iso

    nf_venda = int(nf_venda)
    nota = conn.execute(
        """SELECT n.status,
                  EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA') AS venda
           FROM notas n WHERE CAST(n.numero AS INTEGER) = ? AND substr(n.chave_nfe, 7, 14) = ?""",
        (nf_venda, CNPJ_MATRIZ)).fetchone()
    if nota is None:
        raise ValueError(f"NF {nf_venda} não está no banco.")
    if nota[0] != "AUTORIZADA" or not nota[1]:
        raise ValueError(f"NF {nf_venda} não é uma venda autorizada ({nota[0]}).")
    if conn.execute("SELECT 1 FROM devolucoes_sem_xml WHERE nf_venda = ? AND desfeita_em IS NULL",
                    (nf_venda,)).fetchone():
        raise ValueError(f"NF {nf_venda} já está marcada como devolvida.")
    nf_dev = int(nf_devolucao) if nf_devolucao else None
    if nf_dev is not None and nf_dev == nf_venda:
        raise ValueError("A NF de devolução tem que ser outra.")
    motivo = (motivo or "").strip() or None
    conn.execute(
        "INSERT INTO devolucoes_sem_xml (nf_venda, nf_devolucao, motivo, registrada_em) VALUES (?, ?, ?, ?)",
        (nf_venda, nf_dev, motivo, now_iso()))
    conn.commit()
    if nf_dev is not None and not conn.execute(
            "SELECT 1 FROM notas WHERE CAST(numero AS INTEGER) = ? AND substr(chave_nfe, 7, 14) = ?",
            (nf_dev, CNPJ_MATRIZ)).fetchone():
        ja = conn.execute(
            "SELECT 1 FROM numeracao_desconsiderada WHERE cnpj = ? AND serie = ? AND numero = ? AND ativo = 1",
            (CNPJ_MATRIZ, SERIE_MATRIZ, nf_dev)).fetchone()
        if not ja:
            desconsiderar_numeros(conn, [nf_dev], f"Nota própria de devolução da NF {nf_venda}")


def desfazer_devolucao_sem_xml(conn, nf_venda):
    """A venda volta a contar (a linha fica no banco com desfeita_em)."""
    from .db import now_iso

    conn.execute("UPDATE devolucoes_sem_xml SET desfeita_em = ? WHERE nf_venda = ? AND desfeita_em IS NULL",
                 (now_iso(), int(nf_venda)))
    conn.commit()


def devolucoes_sem_xml(conn):
    """Devoluções registradas à mão (ativas), com os dados da venda."""
    colunas = ["nf_venda", "data", "destinatario", "valor_total", "nf_devolucao", "motivo", "registrada_em"]
    if not _tabela_existe(conn, "devolucoes_sem_xml"):
        return pd.DataFrame(columns=colunas)
    return pd.read_sql_query(
        """SELECT d.nf_venda, substr(n.data, 1, 10) AS data, n.destinatario, n.valor_total,
                  d.nf_devolucao, d.motivo, d.registrada_em
           FROM devolucoes_sem_xml d
           LEFT JOIN notas n ON CAST(n.numero AS INTEGER) = d.nf_venda AND substr(n.chave_nfe, 7, 14) = ?
           WHERE d.desfeita_em IS NULL ORDER BY d.nf_venda DESC""",
        conn, params=(CNPJ_MATRIZ,))[colunas]


def voltar_a_considerar(conn, numeros):
    """Desfaz a marcação (a linha fica no banco com ativo = 0)."""
    from .db import now_iso

    agora = now_iso()
    for numero in numeros:
        conn.execute(
            "UPDATE numeracao_desconsiderada SET ativo = 0, desfeito_em = ? "
            "WHERE cnpj = ? AND serie = ? AND numero = ? AND ativo = 1",
            (agora, CNPJ_MATRIZ, SERIE_MATRIZ, int(numero)),
        )
    conn.commit()
    return len(numeros)


# =========================================================
# VENDAS COM TRANSPORTADORA FORA DA ABA FRETES (pedido do usuário, 06/11)
# =========================================================

# Transporte próprio não vai para a aba Fretes (regra observada: sem
# transportadora / carro próprio ficam fora).
_PROPRIO = ("CARRO PROPRIO", "CARRO PRÓPRIO", "NOSSO CARRO", "NEXO OPS")


def numeros_nf_planilha(fretes):
    """Números de NF já lançados na aba Fretes (coluna NF)."""
    if fretes is None or fretes.empty or "NF" not in fretes:
        return set()
    return {int(x) for x in pd.to_numeric(fretes["NF"], errors="coerce").dropna()}


def vendas_fora_da_aba_fretes(conn, nfs_planilha, inicio, fim):
    """Notas de venda autorizadas da matriz com transportadora TERCEIRA (no XML
    ou trocada pela carta de correção) que não aparecem na aba Fretes.

    Usa a view v_frete_nf (banco v5): transportadora/volumes/CIF-FOB já com a
    CC-e de maior sequência aplicada.
    """
    colunas = ["numero", "data", "destinatario", "uf_dest", "valor_total", "transportadora", "origem",
               "frete", "volumes"]
    existe = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'v_frete_nf'").fetchone()
    if not existe:
        return pd.DataFrame(columns=colunas)
    df = pd.read_sql_query(
        """
        SELECT numero, data, destinatario, uf_dest, valor_total, transportadora, transportadora_xml,
               cce_sequencia, mod_frete, volumes
        FROM v_frete_nf
        WHERE status = 'AUTORIZADA' AND venda = 1 AND substr(chave_nfe, 7, 14) = ?
          AND data BETWEEN ? AND ? AND transportadora IS NOT NULL AND TRIM(transportadora) <> ''
        ORDER BY numero DESC
        """,
        conn,
        params=(CNPJ_MATRIZ, inicio.isoformat(), fim.isoformat()),
    )
    proprio = df["transportadora"].str.upper().str.contains("|".join(_PROPRIO), regex=True)
    from . import trocas            # 04/12: nota de devolução/troca sem nova saída de mercadoria não vai para a aba Fretes
    sem_saida = trocas.nfs_sem_saida(conn)
    sem_saida_mask = pd.to_numeric(df["numero"], errors="coerce").isin(sem_saida)
    df = df[~proprio & ~df["numero"].isin(nfs_planilha) & ~sem_saida_mask].copy()
    df["origem"] = df.apply(
        lambda r: "carta de correção" if pd.notna(r["cce_sequencia"])
        and (r["transportadora_xml"] or "").strip().upper() != (r["transportadora"] or "").strip().upper() else "XML",
        axis=1,
    ) if not df.empty else pd.Series(dtype=str)
    df["frete"] = df["mod_frete"].map({"0": "CIF", "1": "FOB"}).fillna(df["mod_frete"])
    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    return df[colunas].reset_index(drop=True)


# =========================================================
# PEDIDO x NF (13/11, pedido do usuário)
# =========================================================
# "Validador de pedidos": NF de venda que não bate com o pedido baixado avisa para
# conferir e baixar o pedido de novo (o PDF pode estar desatualizado: pedido
# alterado no Protheus depois do download). Mesma regra do vínculo do
# frete_analytics (cópia de propósito: um projeto não importa o outro):
# CNPJ + valor do pedido = vNF + pedido com data até a da NF.
# - "pedido diferente da NF": o cliente tem pedido baixado nos DIAS_PEDIDO dias
#   antes da NF (mesmo CNPJ ou mesma raiz), mas nenhum com o valor da NF
#   (pedido alterado, faturamento parcial, corte de item...);
# - "pedido não baixado": nenhum pedido do cliente no período.
# Só NFs a partir de VALIDAR_DESDE: antes disso a pasta PEDIDOS não tinha todos
# os pedidos (a fila e o robô começaram em 06/11) e tudo apareceria.
VALIDAR_DESDE = "2026-11-05"
DIAS_PEDIDO = 45
PEDIDO_DIFERENTE = "pedido diferente da NF"
PEDIDO_NAO_BAIXADO = "pedido não baixado"
PEDIDO_BAIXANDO = "baixando de novo"
PEDIDO_CONFERIDO = "conferido"


def vinculo_exato(cand):
    """{nf: pedido} a partir dos pares (numero, numero_ped) que batem CNPJ + valor + data.

    Em rodadas (23/11): o pedido já ligado a uma NF sai das outras. Cliente que
    repete o mesmo pedido (CLIENTE X: 375269 em 11/11 -> NF 281323 e 396626 em
    19/11 -> NF 281458, mesmo valor) deixava a NF nova com 2 candidatos, e ela
    aparecia como "pedido diferente" com diferença 0,00. Empate verdadeiro (2
    pedidos livres para a mesma NF) continua sem vínculo.
    """
    vinculo = {}
    restantes = cand[["numero", "numero_ped"]].drop_duplicates()
    while not restantes.empty:
        por_nf = restantes.groupby("numero")["numero_ped"].nunique()
        unicas = por_nf[por_nf == 1].index
        if unicas.empty:
            break
        novos = restantes[restantes["numero"].isin(unicas)]
        vinculo.update({int(nf): int(ped) for nf, ped in zip(novos["numero"], novos["numero_ped"])})
        usados = set(novos["numero_ped"])
        restantes = restantes[~restantes["numero"].isin(unicas) & ~restantes["numero_ped"].isin(usados)]
    return vinculo


def pedidos_x_nf(conn, inicio, fim, rebaixando=None):
    """NFs de venda da matriz (autorizadas, não devolvidas) sem pedido baixado que bata.

    rebaixando: pedidos marcados para o robô baixar de novo (a NF fica "baixando de
    novo" até o PDF novo chegar). Devolve numero, data, destinatario, valor_total,
    situacao, candidatos (lista de pedidos do cliente), pedidos (texto) e diferenca
    (vNF - valor do pedido mais próximo).
    """
    colunas = ["numero", "data", "destinatario", "valor_total", "situacao", "pedidos", "diferenca", "candidatos"]
    if not _tabela_existe(conn, "pedidos_pdf") or not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'v_frete_nf'").fetchone():
        return pd.DataFrame(columns=colunas)
    nfs = pd.read_sql_query(
        """SELECT numero, data, destinatario, documento_destinatario, valor_total FROM v_frete_nf
           WHERE status = 'AUTORIZADA' AND venda = 1 AND substr(chave_nfe, 7, 14) = ?""",
        conn, params=(CNPJ_MATRIZ,))
    pedidos = pd.read_sql_query(
        """SELECT numero, data, cnpj_cliente, valor_total FROM pedidos_pdf p
           WHERE erro IS NULL AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
        conn)
    if nfs.empty:
        return pd.DataFrame(columns=colunas)
    nfs["numero"] = nfs["numero"].astype(int)
    nfs["documento_destinatario"] = nfs["documento_destinatario"].fillna("").astype(str)
    nfs["centavos"] = (nfs["valor_total"].fillna(0) * 100).round().astype("int64")
    pedidos["cnpj_cliente"] = pedidos["cnpj_cliente"].fillna("").astype(str)
    pedidos["centavos"] = (pedidos["valor_total"].fillna(-1) * 100).round().astype("int64")
    # vínculo exato (todas as NFs: um pedido já usado por outra NF não é candidato)
    cand = nfs.merge(pedidos, left_on=["documento_destinatario", "centavos"],
                     right_on=["cnpj_cliente", "centavos"], suffixes=("", "_ped"))
    cand = cand[cand["data_ped"] <= cand["data"]]
    # 24/11: NF lida do Protheus (robô) liga o pedido sem depender do valor; a regra fica para os outros
    from . import nf_protheus
    do_erp = {nf: p for p, (nf, _) in nf_protheus.validas(conn, CNPJ_MATRIZ).items()}
    cand = cand[~cand["numero"].isin(do_erp) & ~cand["numero_ped"].astype(int).isin(set(do_erp.values()))]
    vinculo = {**vinculo_exato(cand), **do_erp}
    exatas = set(vinculo)
    usados = set(vinculo.values())

    inicio_ok = max(inicio.isoformat(), VALIDAR_DESDE)
    janela = nfs[(nfs["data"] >= inicio_ok) & (nfs["data"] <= fim.isoformat()) & ~nfs["numero"].isin(exatas)]
    conferidas = conferidos(conn, "pedido")
    rebaixando = {int(p) for p in (rebaixando or [])}
    pedidos["raiz"] = pedidos["cnpj_cliente"].str[:8]
    linhas = []
    for r in janela.itertuples():
        doc = r.documento_destinatario
        de = (date.fromisoformat(r.data[:10]) - timedelta(days=DIAS_PEDIDO)).isoformat()
        no_prazo = pedidos[(pedidos["data"] <= r.data[:10]) & (pedidos["data"] >= de)
                           & ~pedidos["numero"].astype(int).isin(usados)]
        do_cliente = no_prazo[no_prazo["cnpj_cliente"] == doc] if doc else no_prazo.iloc[0:0]
        if do_cliente.empty and len(doc) == 14:          # pedido com o CNPJ de outra filial do cliente
            do_cliente = no_prazo[no_prazo["raiz"] == doc[:8]]
        candidatos = sorted(int(p) for p in do_cliente["numero"].unique())
        if r.numero in conferidas:
            situacao = PEDIDO_CONFERIDO
        elif candidatos and set(candidatos) & rebaixando:
            situacao = PEDIDO_BAIXANDO
        elif candidatos:
            situacao = PEDIDO_DIFERENTE
        else:
            situacao = PEDIDO_NAO_BAIXADO
        diferenca = None
        valores = do_cliente["valor_total"].dropna()
        if not valores.empty and pd.notna(r.valor_total):
            diferenca = round(float(r.valor_total - valores.iloc[(valores - r.valor_total).abs().argmin()]), 2)
        texto = ", ".join(
            f"{int(p.numero)} ({'R$ ' + format(p.valor_total, ',.2f').replace(',', 'X').replace('.', ',').replace('X', '.') if pd.notna(p.valor_total) else 'valor não lido'})"
            for p in do_cliente.sort_values("numero").itertuples())
        linhas.append((r.numero, r.data, r.destinatario, r.valor_total, situacao, texto, diferenca, candidatos))
    df = pd.DataFrame(linhas, columns=colunas)
    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    return df.sort_values("numero", ascending=False).reset_index(drop=True)
