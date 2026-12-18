"""Agenda de entrega dos clientes que exigem agendamento (17/11, pedido do usuário).

Primeiro cliente: Bazar Estrela (todas as lojas, pela raiz do CNPJ). A
logística atualiza (permissão de portal "agendar_entregas", de qualquer PC).

- NFs: venda autorizada da matriz (view v_frete_nf do analise_faturamento, só
  leitura) cujo destinatário tem a raiz de CNPJ da lista CLIENTES.
- Cada alteração é uma linha nova na tabela `agendamentos` (data/cotacoes.db);
  vale a última de cada NF. Nada é apagado: o histórico fica.
- Sem valores em R$ (a logística não vê faturamento).
- Situações: sugestão inicial, ajustar se a logística pedir.
- OC do cliente (18/11): campo próprio. Vem sozinha do XML da NF (MEGAMAX no campo xPed, Bazar Estrela
  em "OC:..." nas informações complementares) ou do PDF do pedido; o que for digitado vale mais.
"""
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from cotacao import atualizador, config, registro

# raiz do CNPJ (8 dígitos) -> nome curto. Cliente novo que exige agendamento: acrescentar aqui.
CLIENTES = {"52345678": "BAZAR ESTRELA",
            "07333444": "MEGAMAX ATACADO"}      # 18/11 (usuário): a MEGAMAX também agenda

A_AGENDAR = "A agendar"
AGENDADO = "Agendado"
REAGENDAR = "Reagendar"
ENTREGUE = "Entregue"
SITUACOES = [A_AGENDAR, AGENDADO, REAGENDAR, ENTREGUE]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS agendamentos (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    situacao TEXT NOT NULL,
    data_agendada TEXT,
    hora TEXT NOT NULL DEFAULT '',
    protocolo TEXT NOT NULL DEFAULT '',
    observacao TEXT NOT NULL DEFAULT '',
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_agendamentos_nf ON agendamentos(nf);
"""
# 17/11 (usuário): a Bazar Estrela agenda ANTES da NF sair. O agendamento é feito no pedido
# (mesmos campos); quando a NF sai, ela herda o do pedido até ter um próprio.
ESQUEMA_PEDIDO = """
CREATE TABLE agendamentos_pedido (
    id INTEGER PRIMARY KEY,
    pedido INTEGER NOT NULL,
    situacao TEXT NOT NULL,
    data_agendada TEXT,
    hora TEXT NOT NULL DEFAULT '',
    protocolo TEXT NOT NULL DEFAULT '',
    observacao TEXT NOT NULL DEFAULT '',
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_agendamentos_pedido ON agendamentos_pedido(pedido);
"""
CAMPOS = ["situacao", "data_agendada", "hora", "protocolo", "observacao", "oc"]


def conectar(db_path=None):
    conn = registro.conectar(db_path)
    conn.executescript(ESQUEMA)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'agendamentos_pedido'").fetchone():
        if conn.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0]:
            _backup(conn, "cotacoes_antes_agendamentos_pedido")
        conn.executescript(ESQUEMA_PEDIDO)
    # 18/11: coluna da OC do cliente nas duas tabelas (só acrescenta; backup se já houver dados)
    faltam = [t for t in ("agendamentos", "agendamentos_pedido")
              if "oc" not in {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}]
    if faltam:
        if any(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in faltam):
            _backup(conn, "cotacoes_antes_agendamentos_oc")
        for t in faltam:
            conn.execute(f"ALTER TABLE {t} ADD COLUMN oc TEXT NOT NULL DEFAULT ''")
        conn.commit()
    return conn


def _backup(conn, nome):
    import sqlite3
    caminho = conn.execute("PRAGMA database_list").fetchone()[2]
    if not caminho:
        return
    destino = config.PASTA_BACKUPS / f"{nome}_{datetime.now():%Y%m%d_%H%M%S}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    copia = sqlite3.connect(destino)
    conn.backup(copia)
    copia.close()


_TABELAS = {"nf": "agendamentos", "pedido": "agendamentos_pedido"}


def atuais(conn, chave="nf"):
    """{nf (ou pedido): {situacao, data_agendada, hora, protocolo, observacao, registrado_em, registrado_por}}."""
    tabela = _TABELAS[chave]
    linhas = conn.execute(
        f"""SELECT {chave}, situacao, data_agendada, hora, protocolo, observacao, oc, registrado_em, registrado_por
            FROM {tabela} WHERE id IN (SELECT MAX(id) FROM {tabela} GROUP BY {chave})""").fetchall()
    return {int(r[0]): dict(zip(CAMPOS + ["registrado_em", "registrado_por"], r[1:])) for r in linhas}


def _texto(v):
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT else str(v).strip()


def _dia(v):
    if v is None or v is pd.NaT or (isinstance(v, float) and pd.isna(v)) or v == "":
        return None
    if isinstance(v, (datetime, pd.Timestamp)):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return date.fromisoformat(str(v)[:10]).isoformat()


def _hora(v):
    """'9' -> '09:00', '930' -> '09:30', '14:30' -> '14:30', '' -> ''. Hora inválida: ValueError."""
    t = _texto(v).replace("h", ":").replace("H", ":").replace(".", ":")
    if not t:
        return ""
    if ":" not in t:
        t = t.zfill(4) if len(t) > 2 else t + ":00"
        if ":" not in t:
            t = f"{t[:2]}:{t[2:]}"
    h, _, m = t.partition(":")
    h, m = int(h), int(m or 0)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Hora inválida: {v}")
    return f"{h:02d}:{m:02d}"


def salvar(conn, nf, situacao, data_agendada=None, hora="", protocolo="", observacao="", por="", oc=""):
    """Grava uma alteração da NF (linha nova). Devolve False se nada mudou."""
    return _salvar(conn, "nf", nf, situacao, data_agendada, hora, protocolo, observacao, por, oc)


def salvar_pedido(conn, pedido, situacao, data_agendada=None, hora="", protocolo="", observacao="", por="",
                  oc=""):
    """Agendamento feito antes da NF sair (17/11). Devolve False se nada mudou."""
    return _salvar(conn, "pedido", pedido, situacao, data_agendada, hora, protocolo, observacao, por, oc)


def _salvar(conn, chave, numero, situacao, data_agendada, hora, protocolo, observacao, por, oc=""):
    nf = numero
    if situacao not in SITUACOES:
        raise ValueError(f"Situação inválida: {situacao}")
    novo = {"situacao": situacao, "data_agendada": _dia(data_agendada), "hora": _hora(hora),
            "protocolo": _texto(protocolo), "observacao": _texto(observacao), "oc": _texto(oc).upper()}
    # 18/11 (usuário): pôs a data, está agendado. Só troca "A agendar"; "Reagendar" e "Entregue"
    # com data continuam como a pessoa marcou.
    if novo["situacao"] == A_AGENDAR and novo["data_agendada"]:
        novo["situacao"] = AGENDADO
    if situacao in (AGENDADO, ENTREGUE) and not novo["data_agendada"]:
        raise ValueError(f"{'NF' if chave == 'nf' else 'Pedido'} {nf}: informe a data ({situacao.lower()}).")
    atual = atuais(conn, chave).get(int(nf))
    if atual is None and novo == {"situacao": A_AGENDAR, "data_agendada": None, "hora": "", "protocolo": "",
                                  "observacao": "", "oc": ""}:
        return False
    if atual is not None and all((atual[c] or None) == (novo[c] or None) for c in CAMPOS):
        return False
    conn.execute(
        f"INSERT INTO {_TABELAS[chave]} ({chave}, situacao, data_agendada, hora, protocolo, observacao, oc, "
        "registrado_em, registrado_por) VALUES (?,?,?,?,?,?,?,?,?)",
        (int(nf), novo["situacao"], novo["data_agendada"], novo["hora"], novo["protocolo"], novo["observacao"],
         novo["oc"], registro.agora(), por or ""))
    conn.commit()
    return True


def historico(conn, numero, chave="nf"):
    return pd.read_sql_query(
        "SELECT registrado_em, registrado_por, situacao, data_agendada, hora, protocolo, oc, observacao "
        f"FROM {_TABELAS[chave]} WHERE {chave} = ? ORDER BY id DESC", conn, params=(int(numero),))


def _vinculo(conn_cot, conn_fat, nfs):
    """{nf: pedido}: exato (CNPJ + valor + data), provável pelos itens e digitado à mão (vale mais)."""
    if nfs.empty:
        return {}
    exatos = atualizador.vincular_pedidos(conn_fat, nfs)
    vinculo = dict(exatos)
    vinculo.update({nf: p for nf, (p, _) in atualizador.vincular_pedidos_provaveis(conn_fat, nfs, exatos).items()})
    vinculo.update(registro.vinculos_manuais(conn_cot))
    return vinculo


def _quando(a):
    return f"{a['registrado_em'][8:10]}/{a['registrado_em'][5:7]} {a['registrado_em'][11:16]} · {a['registrado_por']}"


def _saidas(conn):
    """{nf: dia/hora em que o romaneio dela saiu} (romaneio ativo, NF não devolvida)."""
    try:
        return {int(r[0]): r[1] for r in conn.execute(
            """SELECT n.nf, s.saiu_em FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
               JOIN romaneio_saidas s ON s.romaneio_id = r.id AND s.desfeita_em IS NULL
               WHERE r.cancelado_em IS NULL AND n.nao_entregue_em IS NULL""")}
    except Exception:          # banco sem as tabelas do romaneio (testes)
        return {}


def nfs_bonificacao(conn_fat):
    """NFs com item de BONIFICAÇÃO (banco do faturamento, só leitura). Banco sem as tabelas (testes): vazio."""
    try:
        return {int(r[0]) for r in conn_fat.execute(
            """SELECT DISTINCT CAST(n.numero AS INTEGER) FROM notas n JOIN itens i ON i.nota_id = n.id
               WHERE i.tipo_operacao = 'BONIFICACAO'""")}
    except Exception:
        return set()


def lista(conn_cot, conn_fat, desde=None, ate=None, clientes=None):
    """NFs dos clientes com agendamento, com a situação atual (sem valores em R$)."""
    clientes = clientes or CLIENTES
    colunas = ["NF", "PEDIDO", "EMISSAO", "CLIENTE", "LOJA", "CIDADE", "BAIRRO", "VOLUMES", "TRANSPORTADORA",
               "SAIU_EM", "SITUACAO", "DATA_AGENDADA", "HORA", "PROTOCOLO", "OC", "OBSERVACAO", "ATUALIZADO",
               "CNPJ"]
    frete = atualizador.ler_frete_nf(conn_fat)
    raiz = frete["documento_destinatario"].fillna("").astype(str).str[:8]
    # 09/12 (usuário): "não está aparecendo o texto de e-mail das Bazar Estrela bonificadas, e todas devem aparecer": NF de
    # BONIFICAÇÃO também vai para a loja e também agenda (antes só NF de venda; ex.: 281615-281617 de 08/12)
    nfs = frete[(frete["status"] == "AUTORIZADA") & ((frete["venda"] == 1) | frete["numero"].astype(int).isin(
        nfs_bonificacao(conn_fat))) & raiz.isin(clientes)].copy()
    if desde:
        nfs = nfs[nfs["data"].str[:10] >= desde.isoformat()]
    if ate:
        nfs = nfs[nfs["data"].str[:10] <= ate.isoformat()]
    if nfs.empty:
        return pd.DataFrame(columns=colunas)
    ag, saidas = atuais(conn_cot), _saidas(conn_cot)
    ag_ped, vinculo = atuais(conn_cot, "pedido"), _vinculo(conn_cot, conn_fat, nfs)
    linhas = []
    for r in nfs.sort_values("numero", ascending=False).itertuples():
        nf = int(r.numero)
        pedido = vinculo.get(nf)
        a = ag.get(nf, {})
        do_pedido = not a and pedido in ag_ped          # 17/11: sem agendamento próprio, herda o do pedido
        if do_pedido:
            a = ag_ped[pedido]
        # OC: a digitada na NF vale mais; depois a do XML da NF; por último a do pedido
        oc = (a.get("oc") if not do_pedido else "") or oc_da_nf(nf) or (a.get("oc") or "")
        linhas.append({
            "NF": nf, "PEDIDO": pedido, "EMISSAO": pd.Timestamp(r.data[:10]),
            "CLIENTE": clientes[str(r.documento_destinatario)[:8]],
            "LOJA": _texto(r.destinatario).upper(), "CIDADE": _texto(r.cidade_dest).upper(),
            "BAIRRO": bairro_da_nf(nf), "CNPJ": str(r.documento_destinatario),
            "VOLUMES": None if pd.isna(r.volumes) else int(r.volumes),
            "TRANSPORTADORA": _texto(r.transportadora).upper() or "NOSSO CARRO / SEM TRANSPORTADORA",
            "SAIU_EM": saidas.get(nf, ""),
            "SITUACAO": a.get("situacao", A_AGENDAR),
            "DATA_AGENDADA": pd.Timestamp(a["data_agendada"]) if a.get("data_agendada") else pd.NaT,
            "HORA": a.get("hora", ""), "PROTOCOLO": a.get("protocolo", ""), "OC": oc,
            "OBSERVACAO": a.get("observacao", ""),
            "ATUALIZADO": (("do pedido · " if do_pedido else "") + _quando(a)) if a else "",
        })
    df = pd.DataFrame(linhas, columns=colunas)
    df["VOLUMES"] = df["VOLUMES"].astype("Int64")
    df["PEDIDO"] = df["PEDIDO"].astype("Int64")
    return df

# ---------------------------------------------------------------- pedidos ainda sem nota (17/11)
TIPO_FILA = {"52345678": "BAZAR ESTRELA"}   # raiz do CNPJ -> tipo na Fila ("Pedido BE liberado")
# (a MEGAMAX não tem mensagem de liberação própria na Fila: entra pelo PDF do pedido)
DIAS_PEDIDO_ABERTO = 60


def pedidos_encerrados(conn_fat):
    """Pedidos encerrados no Faturar (faturamento.db, só leitura; `pedidos_encerrados` ativos): cancelados ("Cancelar
    este pedido", substituídos) ou marcados como faturado numa NF de valor diferente. Nos dois casos o pedido não
    espera mais nota (11/12, usuário: o 900579 cancelado continuava "pendente" nos Agendamentos). Reabrir no Faturar
    (desfeito_em) devolve o pedido para a lista."""
    if not conn_fat.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_encerrados'").fetchone():
        return set()
    return {int(n) for (n,) in conn_fat.execute(
        "SELECT numero FROM pedidos_encerrados WHERE desfeito_em IS NULL AND numero IS NOT NULL")}


def pedidos_sem_nf(conn_cot, conn_fat, clientes=None, hoje=None, dias=DIAS_PEDIDO_ABERTO):
    """Pedidos dos clientes com agendamento que ainda não viraram NF (pedido do usuário, 17/11).

    Pedido do cliente = PDF baixado com a raiz do CNPJ do cliente, ou liberado na Fila com o tipo
    do cliente ("Pedido BE liberado" = Bazar Estrela). Já tem NF = vínculo exato (CNPJ +
    valor + data), provável pelos itens ou digitado à mão. Só dos últimos `dias` dias.
    Sem valores em R$ (a logística não vê faturamento)."""
    clientes = clientes or CLIENTES
    hoje = hoje or date.today()
    desde = (pd.Timestamp(hoje) - pd.Timedelta(days=dias)).date().isoformat()
    colunas = ["PEDIDO", "CLIENTE", "CIDADE", "BAIRRO", "DATA_PEDIDO", "LIBERADO_EM", "PDF",
               "SITUACAO", "DATA_AGENDADA", "HORA", "PROTOCOLO", "OC", "OBSERVACAO", "ATUALIZADO"]
    raizes = list(clientes)
    marcas = ",".join("?" * len(raizes))
    ped = pd.read_sql_query(
        f"""SELECT numero, data, cnpj_cliente FROM pedidos_pdf p
            WHERE erro IS NULL AND substr(cnpj_cliente, 1, 8) IN ({marcas}) AND data >= ?
              AND versao = (SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)""",
        conn_fat, params=raizes + [desde])
    tipos = {TIPO_FILA[r]: r for r in raizes if r in TIPO_FILA}
    fila = pd.DataFrame(columns=["numero", "adicionado_em", "tipo_envio"])
    if tipos and conn_fat.execute("SELECT 1 FROM sqlite_master WHERE name = 'fila_pedidos'").fetchone():
        marcas_t = ",".join("?" * len(tipos))
        fila = pd.read_sql_query(
            f"""SELECT numero, adicionado_em, tipo_envio FROM fila_pedidos
                WHERE ignorado = 0 AND tipo_envio IN ({marcas_t}) AND substr(adicionado_em, 1, 10) >= ?""",
            conn_fat, params=list(tipos) + [desde])
    numeros = set(ped["numero"].astype(int)) | set(fila["numero"].astype(int))
    if not numeros:
        return pd.DataFrame(columns=colunas)

    frete = atualizador.ler_frete_nf(conn_fat)
    doc = frete["documento_destinatario"].fillna("").astype(str)
    nfs = frete[(frete["status"] == "AUTORIZADA") & doc.str[:8].isin(raizes)]
    ja = set(registro.vinculos_manuais(conn_cot).values()) | set(_vinculo(conn_cot, conn_fat, nfs).values())
    ja |= pedidos_encerrados(conn_fat)    # 11/12 (usuário): cancelado no Faturar (900579) não fica pendente aqui
    ag_ped = atuais(conn_cot, "pedido")
    cidade = (nfs.sort_values("data").groupby("documento_destinatario")["cidade_dest"].last().to_dict()
              if not nfs.empty else {})
    ultima_nf = (nfs.sort_values("data").groupby("documento_destinatario")["numero"].last().to_dict()
                 if not nfs.empty else {})        # bairro da loja = o da última NF dela (18/11)
    por_pedido = ped.set_index(ped["numero"].astype(int))
    liberado = dict(zip(fila["numero"].astype(int), fila["adicionado_em"]))
    tipo_fila = dict(zip(fila["numero"].astype(int), fila["tipo_envio"]))
    linhas = []
    for n in sorted(numeros - ja, reverse=True):
        p = por_pedido.loc[n] if n in por_pedido.index else None
        cnpj = str(p["cnpj_cliente"]) if p is not None else ""
        raiz = cnpj[:8] if cnpj else tipos.get(tipo_fila.get(n), "")
        linhas.append({
            "PEDIDO": n, "CLIENTE": clientes.get(raiz, tipo_fila.get(n, "")),
            "CIDADE": _texto(cidade.get(cnpj)).upper() if cnpj else "",
            "BAIRRO": bairro_da_nf(ultima_nf[cnpj]) if cnpj in ultima_nf else "",
            "DATA_PEDIDO": pd.Timestamp(p["data"]) if p is not None else pd.NaT,
            "LIBERADO_EM": pd.Timestamp(liberado[n][:10]) if n in liberado else pd.NaT,
            "PDF": p is not None,
            "SITUACAO": ag_ped.get(n, {}).get("situacao", A_AGENDAR),
            "DATA_AGENDADA": (pd.Timestamp(ag_ped[n]["data_agendada"])
                              if ag_ped.get(n, {}).get("data_agendada") else pd.NaT),
            "HORA": ag_ped.get(n, {}).get("hora", ""), "PROTOCOLO": ag_ped.get(n, {}).get("protocolo", ""),
            "OC": ag_ped.get(n, {}).get("oc") or (oc_do_pedido(n) if p is not None else ""),
            "OBSERVACAO": ag_ped.get(n, {}).get("observacao", ""),
            "ATUALIZADO": _quando(ag_ped[n]) if n in ag_ped else "",
        })
    return pd.DataFrame(linhas, columns=colunas)


# ---------------------------------------------------------------- OC do cliente (18/11)
# OC = ordem de compra do cliente. Vem escrita depois de "OC" no PDF do pedido e nas informações
# complementares do XML (Bazar Estrela: "OC:PCSM056629"; MEGAMAX: "OC:24029599/C", também no campo
# xPed do XML). No PDF a linha pode quebrar no meio ("OC: P" + "BIP049697"), por isso as quebras
# de linha logo depois de "OC" são juntadas antes de pegar o código.
RE_OC = re.compile(r"\bOC\b\s*[:.\-]?\s*", re.I)
RE_CODIGO_OC = re.compile(r"[A-Z]{2,5}\d{5,8}|\d{6,10}(?:/[A-Z])?")
_CACHE_OC = {}


def extrair_oc(texto):
    """'... OC: PBTA0835\\n21 BE 50 ANOS' -> 'PBTA083521'. Várias OCs: separadas por ', '.

    Junta com a linha seguinte só se o código ficou incompleto no fim da linha: letras com menos
    de 6 números ("PBTA0835" + "21") ou nada ainda ("P" + "BIP049697"). Código já completo não
    junta: "PBMO113180" + "50 ANOS BE" continua PBMO113180."""
    achadas = []
    for m in RE_OC.finditer(texto or ""):
        trecho = texto[m.end():m.end() + 30].upper()
        linha = re.split(r"[\r\n]", trecho, maxsplit=1)[0]
        codigo = RE_CODIGO_OC.match(linha)
        no_fim = codigo is None or codigo.end() == len(linha.rstrip())
        incompleto = codigo is None or (codigo.group(0)[0].isalpha()
                                        and len(re.sub(r"\D", "", codigo.group(0))) < 6)
        if no_fim and incompleto and linha != trecho:
            codigo = RE_CODIGO_OC.match(re.sub(r"[\r\n]+", "", trecho))
        if codigo and codigo.group(0) not in achadas:
            achadas.append(codigo.group(0))
    return ", ".join(achadas)


def oc_do_xml(texto):
    """OC no XML da NF: o campo xPed (pedido de compra do cliente) ou "OC:" nas informações
    complementares. Lido como texto (expressão regular), sem montar o XML."""
    xped = []
    for v in re.findall(r"<xPed>([^<]*)</xPed>", texto or ""):
        v = v.strip().upper()
        if v and v not in xped:
            xped.append(v)
    cpl = re.findall(r"<infCpl>([^<]*)</infCpl>", texto or "")
    do_cpl = extrair_oc(cpl[0]) if cpl else ""
    if do_cpl and xped and all(x in do_cpl for x in xped):
        return do_cpl                       # "24029599/C" no texto é mais completo que "24029599"
    return ", ".join(xped) or do_cpl


REVER_S = 120     # sem OC (ou PDF do pedido): procura de novo depois de 2 min


def _ler_com_cache(chave, caminho, ler, fixo=False):
    """Lê uma vez e guarda na memória. `fixo` (XML de NF emitida, que não muda): achou a OC,
    nunca mais vai à rede por ela. Senão, confere a data do arquivo no máximo a cada 2 min.
    Medido em 18/11: conferir a data de 128 XMLs da rede a cada clique custava 1,5 s."""
    import time

    agora = time.monotonic()
    guardado = _CACHE_OC.get(chave)
    if guardado and ((fixo and guardado[1]) or agora - guardado[2] < REVER_S):
        return guardado[1]
    if fixo and not guardado:
        # 15/12 (rede lenta): XML de NF emitida não muda; se a leitura já está em disco com valor, usa sem ir à rede
        # (antes conferia a data de cada XML na TEMP BKP na 1ª abertura depois de ligar o painel).
        lido = _disco().get(_chave_disco(chave))
        if lido and lido[1]:
            _CACHE_OC[chave] = (lido[0], lido[1], agora)
            return lido[1]
    try:
        mtime = caminho.stat().st_mtime_ns
    except OSError:
        _CACHE_OC[chave] = (None, "", agora)
        return ""
    if guardado and guardado[0] == mtime:
        _CACHE_OC[chave] = (mtime, guardado[1], agora)
        return guardado[1]
    # 03/12 (velocidade): o que já foi lido fica também em disco, pela data do arquivo. Antes, a 1ª abertura da página
    # depois de ligar o painel relia todos os PDFs de pedido (pdfplumber, ~0,5-1 s cada: 24 PDFs = 10 s).
    disco = _disco()
    k = _chave_disco(chave)
    if k in disco and disco[k][0] == mtime:
        _CACHE_OC[chave] = (mtime, disco[k][1], agora)
        return disco[k][1]
    try:
        valor = ler(caminho)
    except Exception:            # arquivo ruim: sem OC automática (pode digitar)
        valor = ""
    _CACHE_OC[chave] = (mtime, valor, agora)
    disco[k] = [mtime, valor]
    _gravar_disco(disco)
    return valor


ARQUIVO_LEITURAS = config.PASTA_CACHE / "leituras_oc_bairro.json"
_DISCO = []


def _chave_disco(chave):
    return "|".join(str(x) for x in chave)


def _disco():
    """{chave: [data do arquivo, valor lido]} guardado em data/cache (só leituras de PDF/XML; nada de cliente além da OC
    e do bairro, que já estão nos próprios arquivos). Arquivo ruim ou ausente = começa vazio."""
    if not _DISCO:
        try:
            import json
            _DISCO.append(json.loads(ARQUIVO_LEITURAS.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            _DISCO.append({})
    return _DISCO[0]


def _gravar_disco(dados):
    import json
    import os
    try:
        ARQUIVO_LEITURAS.parent.mkdir(parents=True, exist_ok=True)
        tmp = ARQUIVO_LEITURAS.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ARQUIVO_LEITURAS)
    except OSError:              # sem disco: continua só com a memória
        pass


def oc_da_nf(nf, pasta=None):
    """OC do XML da NF na TEMP BKP ("XML 000281234.xml"). Sem o arquivo: ''."""
    caminho = Path(pasta or config.pasta_temp_bkp()) / f"XML {int(nf):09d}.xml"
    return _ler_com_cache(("nf", int(nf), str(caminho)), caminho,
                          lambda c: oc_do_xml(c.read_text(encoding="utf-8", errors="ignore")), fixo=True)


def bairro_do_xml(texto):
    """Bairro do destinatário (<dest> ... <xBairro>). A Bazar Estrela identifica a loja pelo bairro
    (usuário, 18/11): todas são em São Paulo, então a cidade não diz qual loja é."""
    dest = re.search(r"<dest>.*?</dest>", texto or "", re.S)
    m = re.search(r"<xBairro>([^<]*)</xBairro>", dest.group(0)) if dest else None
    return m.group(1).strip().upper() if m else ""


def bairro_da_nf(nf, pasta=None):
    """Bairro do destinatário lido do XML da NF na TEMP BKP. Sem o arquivo: ''."""
    caminho = Path(pasta or config.pasta_temp_bkp()) / f"XML {int(nf):09d}.xml"
    return _ler_com_cache(("bairro", int(nf), str(caminho)), caminho,
                          lambda c: bairro_do_xml(c.read_text(encoding="utf-8", errors="ignore")), fixo=True)


# ---------------------------------------------------------------- NF dos pallets (18/11)
# A Colibri recebe a mercadoria em pallet e o pallet vai numa NF própria, de remessa de vasilhame
# (CFOP 5920/6920), emitida perto da venda (ex.: venda 280614 em 01/09, pallets 280620 em 02/09).
# Não há ligação no XML entre as duas: o sistema sugere a mais próxima e a pessoa confere.
CFOP_PALLET = ("5920", "6920")
DIAS_PALLET = 10


def nfs_pallet(conn_fat, cnpj, data_venda, dias=DIAS_PALLET):
    """NFs de pallets autorizadas para o mesmo CNPJ até `dias` dias antes ou depois da venda,
    da mais próxima para a mais distante: [(numero, 'AAAA-MM-DD'), ...]."""
    if not cnpj or data_venda is None or pd.isna(data_venda):
        return []
    dia = pd.Timestamp(data_venda).normalize()
    marcas = ",".join("?" * len(CFOP_PALLET))
    linhas = conn_fat.execute(
        f"""SELECT DISTINCT n.numero, substr(n.data, 1, 10) FROM notas n JOIN itens i ON i.nota_id = n.id
            WHERE n.documento_destinatario = ? AND n.status = 'AUTORIZADA' AND i.cfop IN ({marcas})
              AND substr(n.data, 1, 10) BETWEEN ? AND ?""",
        [str(cnpj), *CFOP_PALLET, (dia - pd.Timedelta(days=dias)).date().isoformat(),
         (dia + pd.Timedelta(days=dias)).date().isoformat()]).fetchall()
    return sorted(((int(n), d) for n, d in linhas), key=lambda x: (abs((pd.Timestamp(x[1]) - dia).days), x[0]))


def oc_do_pedido(pedido, pasta=None):
    """OC escrita no PDF do pedido (versão mais nova). Sem o PDF: ''."""
    import time

    from cotacao import leitor_pedido

    chave = ("pedido", int(pedido), str(pasta or ""))
    guardado = _CACHE_OC.get(chave)
    if guardado and time.monotonic() - guardado[2] < REVER_S:      # nem procura o PDF de novo
        return guardado[1]
    caminho = leitor_pedido.localizar_pdf(pasta or config.pasta_pedidos(), int(pedido))
    if caminho is None:
        return ""

    def ler(c):
        import pdfplumber

        with pdfplumber.open(c) as pdf:
            return extrair_oc("\n".join(pg.extract_text() or "" for pg in pdf.pages))
    return _ler_com_cache(chave, caminho, ler)


# ---------------------------------------------------------------- NF sem agendamento (25/11, item 10)
# Usuário: avisar NF de cliente que agenda emitida há 1 dia útil ou mais e ainda "A agendar" ou "Reagendar".
# A mesma regra (sem o vínculo provável pelos itens) está em analise_faturamento/dashboard/utils/avisos_frete.py:
# MUDAR NOS DOIS.
DIAS_SEM_AGENDAMENTO = 1
PENDENTES = (A_AGENDAR, REAGENDAR)
INICIO_AVISO_AGENDAMENTO = date(2026, 11, 18)   # 1º agendamento registrado; NFs de antes nunca foram anotadas


def sem_agendamento(df, hoje=None, dias=DIAS_SEM_AGENDAMENTO):
    """Linhas de `lista()` ainda sem data combinada há `dias` dias úteis ou mais desde a emissão (+ coluna DIAS)."""
    import numpy as np
    hoje = hoje or date.today()
    if df.empty:
        return df.assign(DIAS=pd.Series(dtype="int64"))
    pend = df[df["SITUACAO"].isin(PENDENTES) & (df["EMISSAO"] >= pd.Timestamp(INICIO_AVISO_AGENDAMENTO))].copy()
    emissao = pend["EMISSAO"].dt.date.to_numpy(dtype="datetime64[D]")
    pend["DIAS"] = np.maximum(np.busday_count(emissao, np.datetime64(hoje, "D")), 0)
    return pend[pend["DIAS"] >= dias].sort_values(["DIAS", "NF"], ascending=[False, True]).reset_index(drop=True)


# ---------------------------------------------------------------- e-mail de agendamento enviado (15/12)
# 15/12 (usuário): "preciso que fique um aviso de email não enviado para o bazar_estrela, pois estou deixando de enviar e
# não pode. Assim que uma nova nota do Bazar Estrela aparecer já deve vir a notificação de email e só sair quando eu marcar
# quando enviado". Toda NF da Bazar Estrela (venda e bonificação, as mesmas do rascunho) fica pendente até alguém marcar
# "e-mail enviado". O sistema não envia nada. Marcar e desfazer viram linhas (nada é apagado).
CLIENTES_EMAIL = {"52345678": "BAZAR ESTRELA"}
INICIO_AVISO_EMAIL = date(2026, 12, 1)   # escolha minha: as de dezembro aparecem e as já enviadas são marcadas de uma vez
ESQUEMA_EMAIL = """
CREATE TABLE agendamento_emails (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    enviado INTEGER NOT NULL,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_agendamento_emails_nf ON agendamento_emails(nf);
"""


def _tem_tabela_email(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'agendamento_emails'").fetchone() is not None


def emails_enviados(conn):
    """{nf: {registrado_em, registrado_por}} das NFs com o e-mail marcado como enviado (vale a última marcação)."""
    if not _tem_tabela_email(conn):
        return {}
    linhas = conn.execute(
        """SELECT nf, enviado, registrado_em, registrado_por FROM agendamento_emails
           WHERE id IN (SELECT MAX(id) FROM agendamento_emails GROUP BY nf)""").fetchall()
    return {int(nf): {"registrado_em": em, "registrado_por": por} for nf, env, em, por in linhas if env}


def marcar_email(conn, nfs, enviado=True, por=""):
    """Marca (ou desmarca) o e-mail das NFs. Só grava o que muda. Devolve quantas mudaram.
    A tabela nasce na 1ª marcação, com backup do banco antes."""
    if not _tem_tabela_email(conn):
        if not enviado:
            return 0
        _backup(conn, "cotacoes_antes_agendamento_emails")
        conn.executescript(ESQUEMA_EMAIL)
    ja = emails_enviados(conn)
    mudou = 0
    for nf in dict.fromkeys(int(n) for n in nfs):
        if (nf in ja) == bool(enviado):
            continue
        conn.execute("INSERT INTO agendamento_emails (nf, enviado, registrado_em, registrado_por) VALUES (?,?,?,?)",
                     (nf, 1 if enviado else 0, registro.agora(), por or ""))
        mudou += 1
    conn.commit()
    return mudou


def emails_pendentes(conn, df, clientes=None, inicio=INICIO_AVISO_EMAIL):
    """Linhas de `lista()` dos clientes de CLIENTES_EMAIL, emitidas desde `inicio`, sem o e-mail marcado como enviado."""
    clientes = clientes or CLIENTES_EMAIL
    if df.empty:
        return df
    enviados = emails_enviados(conn)
    pend = df[df["CNPJ"].astype(str).str[:8].isin(clientes) & (df["EMISSAO"] >= pd.Timestamp(inicio))
              & ~df["NF"].astype(int).isin(enviados)]
    return pend.sort_values("NF").reset_index(drop=True)
