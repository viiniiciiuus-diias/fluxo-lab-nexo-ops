"""Banco do painel financeiro (`data/financeiro.db`), criado em 02/12 quando o painel passou a REGISTRAR algo.

Fase 1 (pedido do usuário, 02/12): na aba À vista e Link, marcar um pedido como pago (data, valor, Rede/Cielo) e o
sistema grava a linha na planilha do financeiro (Entradas a vista BANCO ou Pagamentos Via Link Cartão) na hora, com
prévia. O pagamento fica PRIMEIRO aqui; a linha na planilha é um passo seguinte que pode ficar pendente (planilha
aberta por alguém, aba do mês ainda não criada: usuário, 02/12 "avisa e espera").

Regras: nada é apagado (desfazer marca `desfeito_em`); um pagamento ativo por pedido; desfazer só antes de ir para a
planilha (depois, corrigir na planilha à mão). Migração por PRAGMA user_version, com backup antes de migrar banco
existente (mesmo padrão do faturamento.db).
"""

import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from .paths import BACKUP_DIR, DATA_DIR

VERSAO = 6
SITUACOES = ("pendente", "gravado", "erro")

ESQUEMA_1 = """
CREATE TABLE IF NOT EXISTS pagamentos_registrados (
    id INTEGER PRIMARY KEY,
    pedido INTEGER NOT NULL,
    tipo TEXT NOT NULL,                 -- 'À vista' ou 'Link'
    data_pagamento TEXT NOT NULL,       -- AAAA-MM-DD
    valor REAL NOT NULL,
    meio TEXT NOT NULL,                 -- BANCO, REDE, CIELO
    nfs TEXT NOT NULL DEFAULT '',
    cliente TEXT NOT NULL DEFAULT '',
    vendedor TEXT NOT NULL DEFAULT '',
    primeiro_vencimento TEXT,           -- link: 1º vencimento (do XML), se houver
    observacao TEXT NOT NULL DEFAULT '',
    situacao TEXT NOT NULL DEFAULT 'pendente',   -- pendente | gravado | erro (linha na planilha)
    mensagem TEXT NOT NULL DEFAULT '',  -- por que está pendente / erro
    planilha TEXT NOT NULL DEFAULT '',
    aba TEXT NOT NULL DEFAULT '',
    linha INTEGER,
    backup TEXT NOT NULL DEFAULT '',
    gravado_em TEXT,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT,
    desfeito_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_pagamentos_pedido ON pagamentos_registrados (pedido)
"""
# v2 (03/12, fase 2 item 4): histórico automático do Status das planilhas (só leitura delas). `status_titulos` = a última
# foto de cada título (ativo = ainda numa lista); `historico_status` = cada mudança vista entre duas fotos (nada é apagado)
ESQUEMA_2 = """
CREATE TABLE IF NOT EXISTS status_titulos (
    chave TEXT PRIMARY KEY,             -- documento|vencimento|n (n = ordem entre títulos iguais)
    origem TEXT NOT NULL,               -- Lista de cobrança | Protestos e jurídico
    cliente TEXT NOT NULL DEFAULT '',
    nf INTEGER,
    vencimento TEXT,
    valor REAL,
    status TEXT NOT NULL DEFAULT '',
    etapa TEXT NOT NULL DEFAULT '',
    primeiro_visto_em TEXT NOT NULL,
    visto_em TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS historico_status (
    id INTEGER PRIMARY KEY,
    chave TEXT NOT NULL,
    quando TEXT NOT NULL,
    tipo TEXT NOT NULL,                 -- inicio | entrou | mudou | saiu
    de_origem TEXT NOT NULL DEFAULT '',
    para_origem TEXT NOT NULL DEFAULT '',
    de_status TEXT NOT NULL DEFAULT '',
    para_status TEXT NOT NULL DEFAULT '',
    cliente TEXT NOT NULL DEFAULT '',
    nf INTEGER,
    vencimento TEXT,
    valor REAL
);
CREATE INDEX IF NOT EXISTS idx_historico_chave ON historico_status (chave);
CREATE INDEX IF NOT EXISTS idx_historico_quando ON historico_status (quando);
CREATE TABLE IF NOT EXISTS fotos_status (
    id INTEGER PRIMARY KEY,
    quando TEXT NOT NULL,
    assinatura TEXT NOT NULL,
    titulos INTEGER NOT NULL,
    mudancas INTEGER NOT NULL,
    observacao TEXT NOT NULL DEFAULT ''
)
"""
# v3 (04/12, usuário: "janela de vendedor dando pra editar"): vendedor corrigido à mão para um título (a planilha diz
# "VERIFICAR VENDEDOR" ou o vendedor está errado). Só no sistema: a planilha não muda. Nada é apagado (desfeito_em).
ESQUEMA_3 = """
CREATE TABLE IF NOT EXISTS vendedor_titulo (
    id INTEGER PRIMARY KEY,
    chave TEXT NOT NULL,                -- financeiro.chaves_dos_titulos: documento|vencimento|n
    vendedor TEXT NOT NULL,
    cliente TEXT NOT NULL DEFAULT '',
    nf INTEGER,
    vendedor_planilha TEXT NOT NULL DEFAULT '',
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT,
    desfeito_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_vendedor_titulo_chave ON vendedor_titulo (chave)
"""
# v4 (07/12, usuário: "assim que cai na rede atualizar o arquivo e após atualizar excluir o do banco"): cada arquivo do
# banco de títulos liquidados/baixados lido. O arquivo não é apagado: vai para a subpasta PROCESSADOS. sha256 = não
# processa o mesmo arquivo duas vezes (as linhas também são conferidas uma a uma contra a planilha).
ESQUEMA_4 = """
CREATE TABLE IF NOT EXISTS liquidados_banco (
    id INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL,
    arquivo TEXT NOT NULL,              -- nome original
    lido_em TEXT NOT NULL,
    situacao TEXT NOT NULL,             -- gravado, nada_novo, pendente, erro, simulacao
    linhas_arquivo INTEGER NOT NULL DEFAULT 0,
    linhas_novas INTEGER NOT NULL DEFAULT 0,
    ja_existiam INTEGER NOT NULL DEFAULT 0,
    valor_novo REAL NOT NULL DEFAULT 0,
    planilha TEXT NOT NULL DEFAULT '',
    linhas_planilha TEXT NOT NULL DEFAULT '',   -- "18611-18640"
    backup TEXT NOT NULL DEFAULT '',
    movido_para TEXT NOT NULL DEFAULT '',
    mensagem TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_liquidados_banco_sha ON liquidados_banco (sha256)
"""
# v5 (07/12, página Cobrança do dia; usuário: "meta é usar o portal, mas no início farão na planilha"): retorno do
# contato com o cliente registrado no portal. Por cliente (cli = financeiro.chave_cliente), com data prometida opcional.
# Nada é apagado (desfeito_em). A planilha não muda.
ESQUEMA_5 = """
CREATE TABLE IF NOT EXISTS retornos_cobranca (
    id INTEGER PRIMARY KEY,
    cli TEXT NOT NULL,
    cliente TEXT NOT NULL DEFAULT '',
    texto TEXT NOT NULL,
    data_promessa TEXT,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT,
    desfeito_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_retornos_cobranca_cli ON retornos_cobranca (cli)
"""
# v6 (14/12, usuário: acompanhar os arquivos CNAB na página Financeiro e a situação dos boletos de NF recusada).
# cnab_arquivos: um por CONTEÚDO (sha256), nunca por nome. Processar de novo = nova linha em cnab_processamentos
# (as tentativas antigas ficam), registros atualizados no lugar pela chave (arquivo_id, linha): nunca duplicam.
# boletos_tratativas: o que o financeiro fez com um boleto no banco (só registro, o sistema não mexe no banco).
ESQUEMA_6 = """
CREATE TABLE IF NOT EXISTS cnab_arquivos (
    id INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL UNIQUE,
    nome_original TEXT NOT NULL,
    outros_nomes TEXT NOT NULL DEFAULT '',
    nome_identificado TEXT NOT NULL DEFAULT '',
    layout TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL DEFAULT '',
    banco TEXT NOT NULL DEFAULT '',
    agencia TEXT NOT NULL DEFAULT '',
    conta TEXT NOT NULL DEFAULT '',
    carteiras TEXT NOT NULL DEFAULT '',
    gerado_em TEXT,
    recebido_em TEXT,
    tamanho INTEGER,
    registros INTEGER NOT NULL DEFAULT 0,
    conciliados INTEGER NOT NULL DEFAULT 0,
    pendentes INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    motivos TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'aguardando',
    mensagem TEXT NOT NULL DEFAULT '',
    primeiro_processamento TEXT,
    ultimo_processamento TEXT,
    tempo_ms INTEGER,
    processamentos INTEGER NOT NULL DEFAULT 0,
    visto_na_pasta_em TEXT
);
CREATE TABLE IF NOT EXISTS cnab_processamentos (
    id INTEGER PRIMARY KEY,
    arquivo_id INTEGER NOT NULL,
    iniciado_em TEXT NOT NULL,
    tempo_ms INTEGER,
    resultado TEXT NOT NULL,
    mensagem TEXT NOT NULL DEFAULT '',
    registros INTEGER NOT NULL DEFAULT 0,
    conciliados INTEGER NOT NULL DEFAULT 0,
    pendentes INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    motivos TEXT NOT NULL DEFAULT '{}',
    origem TEXT NOT NULL DEFAULT '',
    por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cnab_proc_arquivo ON cnab_processamentos (arquivo_id);
CREATE TABLE IF NOT EXISTS cnab_registros (
    id INTEGER PRIMARY KEY,
    arquivo_id INTEGER NOT NULL,
    linha INTEGER NOT NULL,
    nosso_numero TEXT NOT NULL DEFAULT '',
    documento TEXT NOT NULL DEFAULT '',
    nf INTEGER,
    vencimento TEXT,
    valor REAL,
    emissao TEXT,
    ocorrencia TEXT NOT NULL DEFAULT '',
    carteira TEXT NOT NULL DEFAULT '',
    situacao TEXT NOT NULL DEFAULT '',
    motivo TEXT NOT NULL DEFAULT '',
    atualizado_em TEXT,
    UNIQUE (arquivo_id, linha)
);
CREATE INDEX IF NOT EXISTS idx_cnab_registros_nf ON cnab_registros (nf);
CREATE INDEX IF NOT EXISTS idx_cnab_registros_nn ON cnab_registros (nosso_numero);
CREATE TABLE IF NOT EXISTS boletos_tratativas (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    nosso_numero TEXT NOT NULL DEFAULT '',
    vencimento TEXT,
    valor REAL,
    acao TEXT NOT NULL,
    observacao TEXT NOT NULL DEFAULT '',
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT,
    desfeito_por TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_boletos_tratativas_nf ON boletos_tratativas (nf)
"""
MIGRACOES = {1: ESQUEMA_1, 2: ESQUEMA_2, 3: ESQUEMA_3, 4: ESQUEMA_4, 5: ESQUEMA_5, 6: ESQUEMA_6}


def caminho_padrao():
    return Path(os.environ.get("FATURAMENTO_FINANCEIRO_DB") or DATA_DIR / "financeiro.db")


def agora():
    return datetime.now().isoformat(timespec="seconds")


def conectar(caminho=None):
    """Conexão já migrada até VERSAO (cria o banco na 1ª vez)."""
    caminho = Path(caminho or caminho_padrao())
    caminho.parent.mkdir(parents=True, exist_ok=True)
    existia = caminho.exists() and caminho.stat().st_size > 0
    conn = sqlite3.connect(caminho, timeout=30)
    conn.row_factory = sqlite3.Row
    versao = conn.execute("PRAGMA user_version").fetchone()[0]
    if versao < VERSAO:
        if existia and versao >= 1:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            destino = BACKUP_DIR / f"financeiro_antes_v{VERSAO}_{datetime.now():%Y%m%d_%H%M%S}.db"
            with sqlite3.connect(destino) as copia:
                conn.backup(copia)
        for numero in sorted(MIGRACOES):
            if numero > versao:
                for comando in MIGRACOES[numero].split(";"):
                    linhas = [l.split("--")[0] for l in comando.splitlines()]
                    comando = "\n".join(linhas).strip()
                    if comando:
                        conn.execute(comando)
        conn.execute(f"PRAGMA user_version = {VERSAO}")
        conn.commit()
    return conn


def ativos(conn):
    """Pagamentos registrados e não desfeitos (mais novos primeiro)."""
    return pd.read_sql_query("SELECT * FROM pagamentos_registrados WHERE desfeito_em IS NULL ORDER BY id DESC", conn)


def ativo_do_pedido(conn, pedido):
    r = conn.execute("SELECT * FROM pagamentos_registrados WHERE pedido = ? AND desfeito_em IS NULL "
                     "ORDER BY id DESC LIMIT 1", (int(pedido),)).fetchone()
    return dict(r) if r else None


def registrar(conn, pedido, tipo, data_pagamento, valor, meio, nfs="", cliente="", vendedor="",
              primeiro_vencimento=None, observacao="", por=""):
    """Grava o pagamento (situação 'pendente' até a linha ir para a planilha). Devolve o id.
    Recusa (ValueError) pedido com pagamento ativo, valor <= 0, data futura ou meio inválido."""
    if ativo_do_pedido(conn, pedido):
        raise ValueError(f"O pedido {pedido} já tem pagamento registrado pelo portal.")
    if float(valor or 0) <= 0:
        raise ValueError("Informe o valor pago.")
    data = pd.Timestamp(data_pagamento).date()
    if data > datetime.now().date():
        raise ValueError("A data do pagamento não pode ser no futuro.")
    if meio not in ("BANCO", "REDE", "CIELO"):
        raise ValueError(f"Meio de pagamento inválido: {meio}")
    cur = conn.execute(
        """INSERT INTO pagamentos_registrados (pedido, tipo, data_pagamento, valor, meio, nfs, cliente, vendedor,
               primeiro_vencimento, observacao, registrado_em, registrado_por)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (int(pedido), tipo, data.isoformat(), round(float(valor), 2), meio, nfs or "", cliente or "", vendedor or "",
         primeiro_vencimento, (observacao or "").strip(), agora(), por or ""))
    conn.commit()
    return cur.lastrowid


def marcar_gravado(conn, id_, planilha, aba, linha, backup=""):
    conn.execute("""UPDATE pagamentos_registrados SET situacao = 'gravado', mensagem = '', planilha = ?, aba = ?,
                        linha = ?, backup = ?, gravado_em = ? WHERE id = ?""",
                 (str(planilha), aba or "", linha, str(backup or ""), agora(), int(id_)))
    conn.commit()


def marcar_pendente(conn, id_, mensagem, erro=False):
    conn.execute("UPDATE pagamentos_registrados SET situacao = ?, mensagem = ? WHERE id = ? AND situacao <> 'gravado'",
                 ("erro" if erro else "pendente", mensagem or "", int(id_)))
    conn.commit()


def desfazer(conn, id_, por=""):
    """Desfaz o registro (só se a linha ainda não foi para a planilha). Devolve True se desfez."""
    r = conn.execute("SELECT situacao FROM pagamentos_registrados WHERE id = ? AND desfeito_em IS NULL",
                     (int(id_),)).fetchone()
    if r is None:
        return False
    if r["situacao"] == "gravado":
        raise ValueError("Esta linha já está na planilha: corrija a planilha à mão (o sistema não apaga linhas dela).")
    conn.execute("UPDATE pagamentos_registrados SET desfeito_em = ?, desfeito_por = ? WHERE id = ?",
                 (agora(), por or "", int(id_)))
    conn.commit()
    return True


def como_pagamentos(df):
    """Registros que AINDA NÃO estão na planilha, no formato de financeiro.COLS_PAGAMENTOS (os já gravados vêm da
    própria planilha: contar os dois dobraria o valor pago)."""
    from .financeiro import COLS_PAGAMENTOS, juntar_pagamentos

    if df is None or df.empty:
        return pd.DataFrame(columns=COLS_PAGAMENTOS)
    d = df[df["situacao"] != "gravado"]
    linhas = [{"origem": "Portal (falta ir para a planilha)", "data": pd.Timestamp(r.data_pagamento).date(),
               "pedido": int(r.pedido), "nf": int(r.nfs.split(",")[0]) if r.nfs else None, "valor": float(r.valor),
               "cliente": r.cliente, "meio": r.meio.capitalize(), "parcelas": None, "aba": ""}
              for r in d.itertuples(index=False)]
    return juntar_pagamentos(pd.DataFrame(linhas, columns=COLS_PAGAMENTOS))



# ---------------------------------------------------------------- histórico do Status (fase 2, item 4; usuário, 03/12)
LIMITE_SAIDA = 0.5      # mais da metade dos títulos de uma lista sumindo de uma vez = leitura suspeita: não registra as saídas


def _assinatura(titulos):
    import hashlib
    txt = "\n".join(sorted(f"{r.chave}|{r.origem}|{r.status}" for r in titulos.itertuples(index=False)))
    return hashlib.sha1(txt.encode("utf-8")).hexdigest()


def registrar_foto(conn, titulos, quando=None):
    """Compara os títulos lidos agora com a última foto e grava o que mudou em `historico_status`.

    `titulos`: DataFrame de `financeiro.titulos_para_historico` (chave, origem, cliente, nf, vencimento, valor, status,
    etapa). Tipos: inicio (1ª foto do sistema), entrou (título novo numa lista), mudou (Status ou lista diferente) e saiu
    (não está mais em nenhuma lista: baixa, acordo ou correção). Lista vazia ou mais de LIMITE_SAIDA dos títulos ativos
    sumindo de uma vez (planilha não lida, troca da lista do dia) = as saídas NÃO são registradas (observação na foto).
    Mesma assinatura da última foto = nada a fazer. Devolve {'mudancas', 'novos', 'saidas', 'pulou'}."""
    quando = quando or agora()
    res = {"mudancas": 0, "novos": 0, "saidas": 0, "pulou": False}
    if titulos is None or titulos.empty:
        res["pulou"] = True
        return res
    assin = _assinatura(titulos)
    ult = conn.execute("SELECT assinatura FROM fotos_status ORDER BY id DESC LIMIT 1").fetchone()
    if ult and ult[0] == assin:
        res["pulou"] = True
        return res
    atuais = {r["chave"]: dict(r) for r in conn.execute("SELECT * FROM status_titulos WHERE ativo = 1")}
    primeira = conn.execute("SELECT COUNT(*) FROM status_titulos").fetchone()[0] == 0
    obs = ""
    eventos = []
    with conn:
        for r in titulos.itertuples(index=False):
            venc = r.vencimento.isoformat() if r.vencimento is not None and not pd.isna(r.vencimento) else None
            nf = int(r.nf) if r.nf is not None and not pd.isna(r.nf) else None
            base = {"chave": r.chave, "cliente": r.cliente or "", "nf": nf, "vencimento": venc, "valor": float(r.valor or 0)}
            antes = atuais.pop(r.chave, None)
            if antes is None:
                eventos.append({**base, "tipo": "inicio" if primeira else "entrou", "para_origem": r.origem,
                                "para_status": r.status or ""})
                res["novos"] += 1
                conn.execute("""INSERT INTO status_titulos (chave, origem, cliente, nf, vencimento, valor, status, etapa,
                                primeiro_visto_em, visto_em, ativo) VALUES (?,?,?,?,?,?,?,?,?,?,1)
                                ON CONFLICT(chave) DO UPDATE SET origem=excluded.origem, cliente=excluded.cliente,
                                nf=excluded.nf, valor=excluded.valor, status=excluded.status, etapa=excluded.etapa,
                                visto_em=excluded.visto_em, ativo=1""",
                             (r.chave, r.origem, base["cliente"], nf, venc, base["valor"], r.status or "", r.etapa or "",
                              quando, quando))
                continue
            if (antes["status"] or "") != (r.status or "") or antes["origem"] != r.origem:
                eventos.append({**base, "tipo": "mudou", "de_origem": antes["origem"], "para_origem": r.origem,
                                "de_status": antes["status"] or "", "para_status": r.status or ""})
                res["mudancas"] += 1
            conn.execute("UPDATE status_titulos SET origem=?, cliente=?, valor=?, status=?, etapa=?, visto_em=? "
                         "WHERE chave=?", (r.origem, base["cliente"], base["valor"], r.status or "", r.etapa or "",
                                           quando, r.chave))
        # o que sobrou em `atuais` não apareceu nesta leitura
        ativos_antes = conn.execute("SELECT COUNT(*) FROM status_titulos WHERE ativo = 1").fetchone()[0]
        if atuais and len(atuais) > LIMITE_SAIDA * max(ativos_antes, 1):
            obs = f"{len(atuais)} título(s) sumiram de uma vez: saídas não registradas (leitura suspeita)"
        else:
            for chave, a in atuais.items():
                eventos.append({"chave": chave, "cliente": a["cliente"], "nf": a["nf"], "vencimento": a["vencimento"],
                                "valor": a["valor"], "tipo": "saiu", "de_origem": a["origem"],
                                "de_status": a["status"] or ""})
                conn.execute("UPDATE status_titulos SET ativo = 0, visto_em = ? WHERE chave = ?", (quando, chave))
                res["saidas"] += 1
        for e in eventos:
            conn.execute("""INSERT INTO historico_status (chave, quando, tipo, de_origem, para_origem, de_status, para_status,
                            cliente, nf, vencimento, valor) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (e["chave"], quando, e["tipo"], e.get("de_origem", ""), e.get("para_origem", ""),
                          e.get("de_status", ""), e.get("para_status", ""), e["cliente"], e["nf"], e["vencimento"],
                          e["valor"]))
        conn.execute("INSERT INTO fotos_status (quando, assinatura, titulos, mudancas, observacao) VALUES (?,?,?,?,?)",
                     (quando, assin, len(titulos), res["mudancas"] + res["saidas"] + (0 if primeira else res["novos"]),
                      obs))
    res["observacao"] = obs
    return res


def historico(conn, desde=None, chaves=None, tipos=None):
    """Eventos do histórico (mais novos primeiro). `desde`: 'AAAA-MM-DD'; `tipos`: ex. ('mudou', 'saiu')."""
    sql, args = "SELECT * FROM historico_status WHERE 1=1", []
    if desde:
        sql += " AND quando >= ?"
        args.append(str(desde))
    if chaves:
        sql += f" AND chave IN ({','.join('?' * len(chaves))})"
        args += list(chaves)
    if tipos:
        sql += f" AND tipo IN ({','.join('?' * len(tipos))})"
        args += list(tipos)
    return pd.read_sql_query(sql + " ORDER BY quando DESC, id DESC", conn, params=args)


def primeira_foto(conn):
    r = conn.execute("SELECT MIN(quando) FROM fotos_status").fetchone()
    return r[0] if r else None


# ---------------------------------------------------------------- vendedor corrigido à mão (04/12)
def vendedores_corrigidos(conn):
    """{chave: vendedor} das correções ativas (a mais nova vale)."""
    return {r["chave"]: r["vendedor"] for r in conn.execute(
        "SELECT chave, vendedor FROM vendedor_titulo WHERE desfeito_em IS NULL ORDER BY id")}


def correcoes_de_vendedor(conn):
    return pd.read_sql_query("SELECT * FROM vendedor_titulo WHERE desfeito_em IS NULL ORDER BY id DESC", conn)


def corrigir_vendedor(conn, chave, vendedor, cliente="", nf=None, vendedor_planilha="", por=""):
    """Grava o vendedor de um título (a correção anterior do mesmo título fica desfeita, não apagada)."""
    vendedor = " ".join(str(vendedor or "").split()).upper()
    if not chave or not vendedor:
        raise ValueError("título e vendedor são obrigatórios")
    with conn:
        conn.execute("UPDATE vendedor_titulo SET desfeito_em = ?, desfeito_por = ? WHERE chave = ? AND desfeito_em IS NULL",
                     (agora(), por or "", chave))
        cur = conn.execute("""INSERT INTO vendedor_titulo (chave, vendedor, cliente, nf, vendedor_planilha, registrado_em,
                              registrado_por) VALUES (?,?,?,?,?,?,?)""",
                           (chave, vendedor, cliente or "", int(nf) if nf is not None and not pd.isna(nf) else None,
                            vendedor_planilha or "", agora(), por or ""))
    return cur.lastrowid


def desfazer_vendedor(conn, chave, por=""):
    """Volta ao vendedor da planilha."""
    with conn:
        n = conn.execute("UPDATE vendedor_titulo SET desfeito_em = ?, desfeito_por = ? WHERE chave = ? AND desfeito_em IS NULL",
                         (agora(), por or "", chave)).rowcount
    return n


# ---------------------------------------------------------------- arquivo do banco -> TÍTULOS LIQUIDADOS (v4)
def registrar_liquidados(conn, **campos):
    campos.setdefault("lido_em", agora())
    nomes = ", ".join(campos)
    conn.execute(f"INSERT INTO liquidados_banco ({nomes}) VALUES ({', '.join('?' * len(campos))})", list(campos.values()))
    conn.commit()


def liquidados_ja_gravado(conn, sha256):
    """Este arquivo (mesmo conteúdo) já foi levado à planilha?"""
    return conn.execute("SELECT 1 FROM liquidados_banco WHERE sha256 = ? AND situacao IN ('gravado', 'nada_novo')",
                        (sha256,)).fetchone() is not None


def leituras_liquidados(conn, limite=50):
    return pd.read_sql_query("SELECT * FROM liquidados_banco ORDER BY id DESC LIMIT ?", conn, params=(int(limite),))


# ---------------------------------------------------------------- retornos da cobrança (v5)
def registrar_retorno(conn, cli, cliente, texto, data_promessa=None, por=""):
    conn.execute("INSERT INTO retornos_cobranca (cli, cliente, texto, data_promessa, registrado_em, registrado_por) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (cli, cliente or "", texto.strip(), data_promessa.isoformat() if data_promessa else None, agora(),
                  por or ""))
    conn.commit()


def desfazer_retorno(conn, id_, por=""):
    conn.execute("UPDATE retornos_cobranca SET desfeito_em = ?, desfeito_por = ? WHERE id = ? AND desfeito_em IS NULL",
                 (agora(), por or "", int(id_)))
    conn.commit()


def ultimos_retornos(conn):
    """O retorno mais recente (não desfeito) de cada cliente: cli, texto, data_promessa, registrado_em, registrado_por."""
    return pd.read_sql_query(
        "SELECT r.cli, r.texto, r.data_promessa, r.registrado_em, r.registrado_por FROM retornos_cobranca r "
        "WHERE r.desfeito_em IS NULL AND r.id = (SELECT MAX(id) FROM retornos_cobranca x WHERE x.cli = r.cli "
        "AND x.desfeito_em IS NULL)", conn)


def retornos_do_cliente(conn, cli):
    return pd.read_sql_query("SELECT * FROM retornos_cobranca WHERE cli = ? ORDER BY id DESC", conn, params=(cli,))


# ---------------------------------------------------------------- tratativas de boleto (v6, 14/12)

def registrar_tratativa(conn, nf, acao, nosso_numero="", vencimento=None, valor=None, observacao="", por=""):
    """Registra o que o financeiro fez com um boleto (ver cnab.ACOES_TRATATIVA). Só registro: nada vai ao banco."""
    from .cnab import ACOES_TRATATIVA
    if acao not in ACOES_TRATATIVA:
        raise ValueError(f"Ação desconhecida: {acao}")
    if acao == "outro" and not str(observacao or "").strip():
        raise ValueError("Escreva na observação o que foi feito.")
    cur = conn.execute(
        "INSERT INTO boletos_tratativas (nf, nosso_numero, vencimento, valor, acao, observacao, registrado_em, "
        "registrado_por) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (int(nf), str(nosso_numero or ""), vencimento, None if valor is None else float(valor), acao,
         str(observacao or "").strip(), agora(), por or ""))
    conn.commit()
    return cur.lastrowid


def desfazer_tratativa(conn, id_, por=""):
    n = conn.execute("UPDATE boletos_tratativas SET desfeito_em = ?, desfeito_por = ? WHERE id = ? AND desfeito_em IS NULL",
                     (agora(), por or "", int(id_))).rowcount
    conn.commit()
    if not n:
        raise ValueError("Tratativa não encontrada (ou já desfeita).")


def tratativas(conn, nfs=None, todas=False):
    """DataFrame das tratativas (mais nova primeiro). `todas` inclui as desfeitas (histórico)."""
    sql = "SELECT * FROM boletos_tratativas"
    cond, params = [], []
    if not todas:
        cond.append("desfeito_em IS NULL")
    if nfs is not None:
        nfs = [int(n) for n in nfs]
        if not nfs:
            return pd.read_sql_query(sql + " WHERE 0", conn)
        cond.append(f"nf IN ({','.join('?' * len(nfs))})")
        params += nfs
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    return pd.read_sql_query(sql + " ORDER BY id DESC", conn, params=params)


def ultima_tratativa_por_boleto(conn, nfs=None):
    """{nosso_numero: (acao, texto)} da tratativa ativa mais nova de cada boleto (texto = rótulo + observação)."""
    from .cnab import ACOES_TRATATIVA
    saida = {}
    for r in tratativas(conn, nfs).itertuples():
        chave = r.nosso_numero or f"{r.nf}|{r.vencimento}"
        if chave not in saida:
            txt = ACOES_TRATATIVA.get(r.acao, r.acao) + (f" ({r.observacao})" if r.observacao else "")
            saida[chave] = (r.acao, txt)
    return saida
