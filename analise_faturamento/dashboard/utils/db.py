import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from .paths import BACKUP_DIR, DB_PATH, ensure_project_dirs


DEFAULT_ADMIN_EMAIL = ""
DEFAULT_ADMIN_PASSWORD = ""


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def get_connection(db_path=None):
    ensure_project_dirs()
    # timeout: o dashboard e a importação agendada podem usar o banco ao mesmo
    # tempo; quem chega depois espera até 30 s em vez de dar "database is locked".
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        120000,
    )
    return f"{salt}${digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    candidate = hash_password(password, salt).split("$", 1)[1]
    return hmac.compare_digest(candidate, expected)


def init_db(db_path=None):
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'gestor',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                arquivo TEXT,
                numero TEXT NOT NULL,
                chave_nfe TEXT NOT NULL UNIQUE,
                data TEXT,
                emitente TEXT,
                cnpj_emitente TEXT,
                cidade_emit TEXT,
                uf_emit TEXT,
                destinatario TEXT,
                documento_destinatario TEXT,
                tipo_documento TEXT,
                cidade_dest TEXT,
                uf_dest TEXT,
                valor_total REAL NOT NULL DEFAULT 0,
                desconto REAL NOT NULL DEFAULT 0,
                frete REAL NOT NULL DEFAULT 0,
                outras_despesas REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'AUTORIZADA',
                imported_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS itens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nota_id INTEGER NOT NULL REFERENCES notas(id) ON DELETE CASCADE,
                numero TEXT NOT NULL,
                produto TEXT,
                qtd REAL NOT NULL DEFAULT 0,
                unidade TEXT,
                valor_bruto REAL NOT NULL DEFAULT 0,
                desconto_item REAL NOT NULL DEFAULT 0,
                valor_liquido REAL NOT NULL DEFAULT 0,
                ncm TEXT,
                cfop TEXT,
                tipo_operacao TEXT NOT NULL DEFAULT 'OUTROS'
            );

            CREATE TABLE IF NOT EXISTS impostos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nota_id INTEGER NOT NULL REFERENCES notas(id) ON DELETE CASCADE,
                numero TEXT NOT NULL,
                produto TEXT,
                icms REAL NOT NULL DEFAULT 0,
                ipi REAL NOT NULL DEFAULT 0,
                pis REAL NOT NULL DEFAULT 0,
                cofins REAL NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                documento TEXT NOT NULL UNIQUE,
                tipo_documento TEXT,
                razao_social TEXT,
                cidade TEXT,
                uf TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transportes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nota_id INTEGER NOT NULL REFERENCES notas(id) ON DELETE CASCADE,
                numero TEXT NOT NULL,
                transportadora TEXT
            );

            CREATE TABLE IF NOT EXISTS import_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT NOT NULL,
                documents_imported INTEGER NOT NULL DEFAULT 0,
                imported_by INTEGER REFERENCES users(id),
                created_at TEXT NOT NULL
            );
            """
        )
        admin = conn.execute(
            "SELECT id FROM users WHERE email = ?",
            (DEFAULT_ADMIN_EMAIL,),
        ).fetchone()
        if admin is None:
            conn.execute(
                """
                INSERT INTO users (name, email, password_hash, role, active, created_at)
                VALUES (?, ?, ?, 'admin', 1, ?)
                """,
                (
                    "Administrador",
                    DEFAULT_ADMIN_EMAIL,
                    hash_password(DEFAULT_ADMIN_PASSWORD),
                    now_iso(),
                ),
            )


# =========================================================
# MIGRAÇÕES (PRAGMA user_version)
# =========================================================
# Cada versão só ACRESCENTA colunas/tabelas: nada é apagado nem recriado.
# Antes de migrar um banco que já tem notas, uma cópia vai para data/backups.

SCHEMA_VERSAO = 18

MIGRACAO_1 = """
ALTER TABLE notas ADD COLUMN cstat TEXT;
ALTER TABLE notas ADD COLUMN protocolo TEXT;
ALTER TABLE notas ADD COLUMN tp_amb TEXT;
ALTER TABLE notas ADD COLUMN status_origem TEXT;

-- Eventos da NF-e (cancelamento 110111, carta de correção 110110...).
CREATE TABLE IF NOT EXISTS eventos_nfe (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chave_nfe TEXT NOT NULL,
    tp_evento TEXT NOT NULL,
    descricao TEXT,
    n_seq_evento INTEGER NOT NULL DEFAULT 1,
    data_evento TEXT,
    cstat TEXT,
    protocolo TEXT,
    justificativa TEXT,
    correcao TEXT,
    arquivo TEXT,
    importado_em TEXT NOT NULL,
    UNIQUE (chave_nfe, tp_evento, n_seq_evento)
);

-- Faixas de numeração inutilizadas (retInutNFe/procInutNFe homologado).
CREATE TABLE IF NOT EXISTS inutilizacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cnpj TEXT NOT NULL,
    modelo TEXT,
    serie TEXT NOT NULL,
    ano TEXT,
    n_ini INTEGER NOT NULL,
    n_fin INTEGER NOT NULL,
    data TEXT,
    cstat TEXT,
    protocolo TEXT,
    justificativa TEXT,
    arquivo TEXT,
    importado_em TEXT NOT NULL,
    UNIQUE (cnpj, serie, ano, n_ini, n_fin)
);

-- Uma linha por execução da importação.
CREATE TABLE IF NOT EXISTS execucoes_importacao (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio TEXT NOT NULL,
    fim TEXT,
    origem TEXT,
    acionado_por TEXT,
    situacao TEXT NOT NULL DEFAULT 'em andamento',
    arquivos_vistos INTEGER NOT NULL DEFAULT 0,
    arquivos_novos INTEGER NOT NULL DEFAULT 0,
    notas_novas INTEGER NOT NULL DEFAULT 0,
    eventos_novos INTEGER NOT NULL DEFAULT 0,
    inutilizacoes_novas INTEGER NOT NULL DEFAULT 0,
    ignorados INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    excel TEXT,
    mensagem TEXT
);

-- Controle de "já processado": cada arquivo visto em cada fonte, com hash.
CREATE TABLE IF NOT EXISTS documentos_importados (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fonte TEXT NOT NULL,
    nome TEXT NOT NULL,
    tamanho INTEGER NOT NULL,
    modificado_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    tipo TEXT,
    chave TEXT,
    resultado TEXT NOT NULL,
    mensagem TEXT,
    execucao_id INTEGER REFERENCES execucoes_importacao(id),
    processado_em TEXT NOT NULL,
    UNIQUE (fonte, nome)
);
CREATE INDEX IF NOT EXISTS idx_documentos_sha ON documentos_importados(sha256);
CREATE INDEX IF NOT EXISTS idx_eventos_chave ON eventos_nfe(chave_nfe);
"""

MIGRACAO_2 = """
-- Pagamento da NF-e: tPag do grupo <pag> (15 = boleto) e parcelas de <cobr><dup>.
ALTER TABLE notas ADD COLUMN forma_pagamento TEXT;
ALTER TABLE notas ADD COLUMN qtd_parcelas INTEGER;
ALTER TABLE notas ADD COLUMN primeiro_vencimento TEXT;

ALTER TABLE execucoes_importacao ADD COLUMN pedidos_novos INTEGER NOT NULL DEFAULT 0;

-- Cabeçalho dos PDFs de pedido (pasta PEDIDOS da rede), um registro por arquivo.
CREATE TABLE IF NOT EXISTS pedidos_pdf (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    arquivo TEXT NOT NULL UNIQUE,
    tamanho INTEGER NOT NULL,
    modificado_ns INTEGER NOT NULL,
    numero INTEGER,
    versao INTEGER NOT NULL DEFAULT 1,
    data TEXT,
    codigo_cliente TEXT,
    nome_cliente TEXT,
    cnpj_cliente TEXT,
    valor_total REAL,
    condicao_codigo TEXT,
    condicao_descricao TEXT,
    erro TEXT,
    lido_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pedidos_pdf_numero ON pedidos_pdf(numero);
"""

MIGRACAO_3 = """
-- Números de NF que o usuário confirmou que não existem (não são XML perdido
-- nem inutilização): deixam de aparecer como buraco. Desfazer não apaga a linha:
-- só marca ativo = 0 e guarda quando.
CREATE TABLE IF NOT EXISTS numeracao_desconsiderada (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cnpj TEXT NOT NULL,
    serie INTEGER NOT NULL,
    numero INTEGER NOT NULL,
    motivo TEXT,
    marcado_em TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    desfeito_em TEXT,
    UNIQUE (cnpj, serie, numero)
);
"""

MIGRACAO_4 = """
-- Fila de pedidos a baixar do Protheus (colados das mensagens do grupo de
-- expedição). Guarda só os campos extraídos, nunca o texto da mensagem.
-- "Baixado" não é gravado aqui: é calculado pela presença do PDF em pedidos_pdf.
CREATE TABLE IF NOT EXISTS fila_pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero INTEGER NOT NULL UNIQUE,
    ordem TEXT,
    tipo_envio TEXT,
    adicionado_em TEXT NOT NULL,
    origem TEXT NOT NULL DEFAULT 'colado',
    ignorado INTEGER NOT NULL DEFAULT 0,
    ignorado_em TEXT,
    tentativas INTEGER NOT NULL DEFAULT 0,
    ultima_tentativa TEXT,
    ultimo_erro TEXT
);
"""

MIGRACAO_5 = """
-- Dados de frete da NF-e (Etapa 4, Fase 2): grupo <transp> e CEP do destinatário.
ALTER TABLE transportes ADD COLUMN cnpj TEXT;
ALTER TABLE transportes ADD COLUMN mod_frete TEXT;
ALTER TABLE transportes ADD COLUMN qtd_volumes INTEGER;
ALTER TABLE transportes ADD COLUMN especie TEXT;
ALTER TABLE transportes ADD COLUMN peso_bruto REAL;
ALTER TABLE transportes ADD COLUMN peso_liquido REAL;
ALTER TABLE notas ADD COLUMN cep_dest TEXT;
ALTER TABLE execucoes_importacao ADD COLUMN cce_novas INTEGER NOT NULL DEFAULT 0;

-- Cartas de correção em PDF (pasta CARTA DE CORREÇÃO). O texto original fica
-- sempre. Os campos "interpretados" saem do texto livre e são conferidos pelo
-- usuário na prévia antes de irem para a planilha. Vale a de maior sequência.
CREATE TABLE IF NOT EXISTS cartas_correcao (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    arquivo TEXT NOT NULL UNIQUE,
    tamanho INTEGER NOT NULL,
    modificado_ns INTEGER NOT NULL,
    chave_nfe TEXT,
    numero_nf INTEGER,
    sequencia INTEGER,
    data_evento TEXT,
    cstat TEXT,
    texto TEXT,
    transportadora TEXT,
    transportadora_cnpj TEXT,
    volumes INTEGER,
    peso_bruto REAL,
    mod_frete TEXT,
    cep TEXT,
    erro TEXT,
    lido_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cce_chave ON cartas_correcao(chave_nfe);

-- Frete de cada NF já com a carta de correção de MAIOR sequência aplicada.
-- As colunas *_xml guardam o original. As cce_* mostram de onde veio a correção.
CREATE VIEW IF NOT EXISTS v_frete_nf AS
SELECT
    n.id AS nota_id, CAST(n.numero AS INTEGER) AS numero, n.chave_nfe, substr(n.data, 1, 10) AS data,
    n.status, n.destinatario, n.documento_destinatario, n.cidade_dest, n.uf_dest,
    COALESCE(c.cep, n.cep_dest) AS cep, n.valor_total,
    EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA') AS venda,
    t.transportadora AS transportadora_xml,
    COALESCE(c.transportadora, NULLIF(TRIM(t.transportadora), '')) AS transportadora,
    COALESCE(c.transportadora_cnpj, t.cnpj) AS transportadora_cnpj,
    t.mod_frete AS mod_frete_xml, COALESCE(c.mod_frete, t.mod_frete) AS mod_frete,
    t.qtd_volumes AS volumes_xml, COALESCE(c.volumes, t.qtd_volumes) AS volumes,
    COALESCE(c.peso_bruto, t.peso_bruto) AS peso_bruto,
    c.sequencia AS cce_sequencia, c.arquivo AS cce_arquivo, c.texto AS cce_texto
FROM notas n
LEFT JOIN transportes t ON t.nota_id = n.id
LEFT JOIN cartas_correcao c ON c.id = (
    SELECT c2.id FROM cartas_correcao c2
    WHERE c2.chave_nfe = n.chave_nfe AND c2.erro IS NULL
    ORDER BY c2.sequencia DESC, c2.id DESC LIMIT 1
);
"""

MIGRACAO_6 = """
-- Devolução que não tem XML (09/11): a nota própria de entrada emitida quando
-- o cliente recusa a mercadoria não dá para baixar (nem XML nem DANFE). O
-- usuário liga aqui a NF de devolução à NF de venda devolvida. Enquanto a
-- ligação estiver ativa a venda sai do faturamento (recusa = nota inteira) e
-- da aba Fretes. Desfazer não apaga: grava desfeita_em.
CREATE TABLE IF NOT EXISTS devolucoes_sem_xml (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nf_venda INTEGER NOT NULL,
    nf_devolucao INTEGER,
    motivo TEXT,
    registrada_em TEXT NOT NULL,
    desfeita_em TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_devolucao_ativa ON devolucoes_sem_xml(nf_venda) WHERE desfeita_em IS NULL;

-- v_frete_nf: "venda" passa a ser venda que vale (não devolvida) e ganha a
-- coluna "devolvida". Uma view não guarda dados: é só refeita.
DROP VIEW IF EXISTS v_frete_nf;
CREATE VIEW v_frete_nf AS
SELECT
    n.id AS nota_id, CAST(n.numero AS INTEGER) AS numero, n.chave_nfe, substr(n.data, 1, 10) AS data,
    n.status, n.destinatario, n.documento_destinatario, n.cidade_dest, n.uf_dest,
    COALESCE(c.cep, n.cep_dest) AS cep, n.valor_total,
    EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA')
        AND NOT EXISTS (SELECT 1 FROM devolucoes_sem_xml d
                        WHERE d.nf_venda = CAST(n.numero AS INTEGER) AND d.desfeita_em IS NULL) AS venda,
    EXISTS (SELECT 1 FROM devolucoes_sem_xml d
            WHERE d.nf_venda = CAST(n.numero AS INTEGER) AND d.desfeita_em IS NULL) AS devolvida,
    t.transportadora AS transportadora_xml,
    COALESCE(c.transportadora, NULLIF(TRIM(t.transportadora), '')) AS transportadora,
    COALESCE(c.transportadora_cnpj, t.cnpj) AS transportadora_cnpj,
    t.mod_frete AS mod_frete_xml, COALESCE(c.mod_frete, t.mod_frete) AS mod_frete,
    t.qtd_volumes AS volumes_xml, COALESCE(c.volumes, t.qtd_volumes) AS volumes,
    COALESCE(c.peso_bruto, t.peso_bruto) AS peso_bruto,
    c.sequencia AS cce_sequencia, c.arquivo AS cce_arquivo, c.texto AS cce_texto
FROM notas n
LEFT JOIN transportes t ON t.nota_id = n.id
LEFT JOIN cartas_correcao c ON c.id = (
    SELECT c2.id FROM cartas_correcao c2
    WHERE c2.chave_nfe = n.chave_nfe AND c2.erro IS NULL
    ORDER BY c2.sequencia DESC, c2.id DESC LIMIT 1
);
"""

MIGRACAO_7 = """
-- Fila de pedidos (11/11): "Baixar de novo". Com rebaixar_em preenchido o pedido
-- volta a pendente mesmo com PDF na pasta. O robô limpa a marca quando baixa.
ALTER TABLE fila_pedidos ADD COLUMN rebaixar_em TEXT;
"""

MIGRACAO_8 = """
-- Conferido à mão (13/11): boleto ou CNAB que o usuário conferiu e está certo
-- (ex.: boleto gerado direto no banco, fora do CNAB). Tipo boleto ou cnab.
-- Desfazer só marca desfeita_em, nada é apagado.
CREATE TABLE IF NOT EXISTS conferencias_manuais (
    id INTEGER PRIMARY KEY,
    tipo TEXT NOT NULL,
    nf INTEGER NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    marcada_em TEXT NOT NULL,
    marcada_por TEXT NOT NULL DEFAULT '',
    desfeita_em TEXT
);
"""

MIGRACAO_9 = """
-- Velocidade (13/11): sem índice por nota, a view v_frete_nf varria a tabela
-- itens inteira para cada nota (7,7 s, e com o índice 0,03 s). Índice só acelera
-- a leitura: não muda nenhum dado.
CREATE INDEX IF NOT EXISTS idx_itens_nota ON itens(nota_id, tipo_operacao);
CREATE INDEX IF NOT EXISTS idx_transportes_nota ON transportes(nota_id);
CREATE INDEX IF NOT EXISTS idx_impostos_nota ON impostos(nota_id)
"""

MIGRACAO_10 = """
-- Pedidos de influencer (17/11, pedido do usuario): nada no XML nem no PDF do
-- pedido diz que e influencer, entao e marcado na Fila de pedidos (a mao ou pela
-- palavra INFLUENCER na mensagem colada). Desfazer so marca desfeito_em.
CREATE TABLE IF NOT EXISTS pedidos_influencer (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    influencer TEXT NOT NULL DEFAULT '',
    origem TEXT NOT NULL DEFAULT 'manual',
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
)
"""

MIGRACAO_11 = """
-- Separacao e conferencia dos pedidos pela logistica (23/11, pedido do usuario).
-- Uma linha por anotacao (etapa inicio, fim ou entregue). Vale a ultima de cada
-- etapa, corrigir marca desfeito_em. quando = hora informada pela pessoa.
CREATE TABLE IF NOT EXISTS separacao_eventos (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    etapa TEXT NOT NULL,
    quando TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT '',
    obs TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
);
CREATE INDEX IF NOT EXISTS idx_separacao_numero ON separacao_eventos(numero);
-- Pedido que nao vai ter NF pela regra (cancelado, faturado com outro valor):
-- encerrado a mao com motivo, sai do aviso de pedido parado. Reabrir marca desfeito_em.
CREATE TABLE IF NOT EXISTS pedidos_encerrados (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    motivo TEXT NOT NULL,
    nf INTEGER,
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
)
"""

MIGRACAO_12 = """
-- Clientes fora do aviso de pedido sem NF (23/11, pedido do usuario): os que
-- agendam a entrega antes de faturar ficam pendentes por muito tempo. Pela raiz
-- do CNPJ (8 digitos, todas as lojas). Voltar ao aviso marca desfeito_em.
CREATE TABLE IF NOT EXISTS clientes_sem_aviso (
    id INTEGER PRIMARY KEY,
    raiz TEXT NOT NULL,
    nome TEXT NOT NULL DEFAULT '',
    motivo TEXT NOT NULL DEFAULT '',
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
);
-- Ja entram os dois clientes de agendamento confirmados pelo usuario
INSERT INTO clientes_sem_aviso (raiz, nome, motivo, marcado_em, marcado_por)
SELECT '52345678', 'BAZAR ESTRELA', 'agendamento', datetime('now', 'localtime'), 'sistema'
WHERE NOT EXISTS (SELECT 1 FROM clientes_sem_aviso WHERE raiz = '52345678');
INSERT INTO clientes_sem_aviso (raiz, nome, motivo, marcado_em, marcado_por)
SELECT '07333444', 'MEGAMAX ATACADO', 'agendamento', datetime('now', 'localtime'), 'sistema'
WHERE NOT EXISTS (SELECT 1 FROM clientes_sem_aviso WHERE raiz = '07333444')
"""

MIGRACAO_13 = """
-- Mensagem do grupo de separacao colada no portal (24/11, pedido do usuario: os
-- pedidos nao vao mais fisicamente ao faturamento). Uma linha por mensagem. Colar
-- de novo o mesmo pedido marca a anterior como desfeita. Sem o texto da mensagem.
CREATE TABLE IF NOT EXISTS separacao_mensagens (
    id INTEGER PRIMARY KEY,
    numero INTEGER NOT NULL,
    ordem TEXT,
    tipo TEXT,
    envio TEXT,
    caixas TEXT NOT NULL DEFAULT '',
    volumes INTEGER,
    separador TEXT,
    dia TEXT,
    inicio TEXT,
    fim TEXT,
    registrado_em TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
);
CREATE INDEX IF NOT EXISTS idx_separacao_mensagens_numero ON separacao_mensagens(numero)
"""

MIGRACAO_14 = """
-- Canhoto assinado enviado pela pagina Faturar (24/11, pedido do usuario). O arquivo fica na
-- pasta da rede CANHOTOS ASSINADOS, a mesma do Saidas do dia do frete_analytics. Aqui fica quem enviou.
CREATE TABLE IF NOT EXISTS canhotos_recebidos (
    id INTEGER PRIMARY KEY,
    nf INTEGER NOT NULL,
    arquivo TEXT NOT NULL,
    enviado_em TEXT NOT NULL,
    enviado_por TEXT NOT NULL DEFAULT ''
)
"""

MIGRACAO_15 = """
-- NF do pedido lida da lista de Pedidos de Venda do Protheus pelo robo (24/11, item 3 da lista de
-- recomendacoes). Uma linha por mudanca (nf vazia = ainda sem NF). conferido_em = ultima leitura igual.
CREATE TABLE IF NOT EXISTS pedidos_nf_protheus (
    id INTEGER PRIMARY KEY,
    pedido INTEGER NOT NULL,
    nf INTEGER,
    serie TEXT NOT NULL DEFAULT '',
    lido_em TEXT NOT NULL,
    conferido_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pedidos_nf_protheus ON pedidos_nf_protheus (pedido, id)
"""

MIGRACAO_16 = """
-- 27/11 (usuario): vendedor do pedido (lido do PDF, "Vendedor: (codigo) NOME") para a analise por vendedor.
-- Vazio ('') = PDF lido e sem vendedor. NULL = ainda nao lido com esta versao (o leitor rele uma vez).
ALTER TABLE pedidos_pdf ADD COLUMN vendedor_codigo TEXT;
ALTER TABLE pedidos_pdf ADD COLUMN vendedor TEXT
"""

MIGRACAO_17 = """
-- 02/12 (painel financeiro, fase 1): parcelas da cobranca do XML (<cobr><dup>), uma linha por parcela.
-- Gravadas pela importacao (regravadas junto com a nota) e, nas notas antigas, por scripts.completar_pagamento.
-- posicao = ordem no XML. O titulo do banco (boleto) e a duplicata: NF + vencimento.
CREATE TABLE IF NOT EXISTS duplicatas (
    id INTEGER PRIMARY KEY,
    nota_id INTEGER NOT NULL REFERENCES notas(id),
    posicao INTEGER NOT NULL,
    n_dup TEXT,
    vencimento TEXT,
    valor REAL
);
CREATE INDEX IF NOT EXISTS idx_duplicatas_nota ON duplicatas (nota_id)
"""


MIGRACAO_18 = """
-- 09/12 (usuario: pagina Produtos, analise por marca e tipo): codigo do produto no Protheus (<cProd>, ex. PA29PROT.0004 =
-- grupo 29 + marca CHEF) e codigo de barras (<cEAN>) de cada item. Notas antigas: scripts.completar_pagamento rele o XML.
ALTER TABLE itens ADD COLUMN codigo TEXT;
ALTER TABLE itens ADD COLUMN ean TEXT;
CREATE INDEX IF NOT EXISTS idx_itens_codigo ON itens (codigo);
-- Nomes dos grupos (29 = Whey) e das marcas (PROT = Proteon), corrigidos pelo usuario na pagina Produtos.
-- Nada e apagado: cada correcao e uma linha nova e vale a ultima de cada (tipo, chave).
CREATE TABLE IF NOT EXISTS produtos_nomes (
    id INTEGER PRIMARY KEY,
    tipo TEXT NOT NULL,
    chave TEXT NOT NULL,
    nome TEXT NOT NULL,
    alterado_em TEXT NOT NULL,
    alterado_por TEXT NOT NULL DEFAULT ''
)
"""

MIGRACOES = {1: MIGRACAO_1, 2: MIGRACAO_2, 3: MIGRACAO_3, 4: MIGRACAO_4, 5: MIGRACAO_5,
             6: MIGRACAO_6, 7: MIGRACAO_7, 8: MIGRACAO_8, 9: MIGRACAO_9, 10: MIGRACAO_10,
             11: MIGRACAO_11, 12: MIGRACAO_12, 13: MIGRACAO_13, 14: MIGRACAO_14,
             15: MIGRACAO_15, 16: MIGRACAO_16, 17: MIGRACAO_17,
             18: MIGRACAO_18}


def backup_banco(motivo, db_path=None):
    """Cópia consistente do banco (API de backup do SQLite) em data/backups."""
    origem = Path(db_path or DB_PATH)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    destino = BACKUP_DIR / f"{origem.stem}_{motivo}_{datetime.now():%Y%m%d_%H%M%S}.db"
    src = sqlite3.connect(origem, timeout=30)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return destino


def migrar_schema(db_path=None, fazer_backup=True):
    """Leva o banco até SCHEMA_VERSAO. Retorna o caminho do backup, se houve."""
    init_db(db_path)
    backup = None
    with get_connection(db_path) as conn:
        versao = conn.execute("PRAGMA user_version").fetchone()[0]
        if versao >= SCHEMA_VERSAO:
            return None
        if fazer_backup and conn.execute("SELECT COUNT(*) FROM notas").fetchone()[0]:
            backup = backup_banco(f"antes_migracao_v{SCHEMA_VERSAO}", db_path)
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN")
        for numero in sorted(MIGRACOES):
            if versao >= numero:
                continue
            for comando in MIGRACOES[numero].split(";"):
                linhas = [l for l in comando.splitlines() if not l.strip().startswith("--")]
                comando = "\n".join(linhas).strip()
                if not comando:
                    continue
                if comando.startswith("ALTER TABLE") and " ADD COLUMN " in comando:
                    tabela, coluna = comando.split()[2], comando.split()[5]
                    colunas = {r["name"] for r in conn.execute(f"PRAGMA table_info({tabela})")}
                    if coluna in colunas:
                        continue
                conn.execute(comando)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSAO}")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return backup


def get_user_by_email(email):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE lower(email) = lower(?) AND active = 1",
            (email,),
        ).fetchone()
        return dict(row) if row else None


def create_user(name, email, password, role):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role, active, created_at)
            VALUES (?, ?, ?, ?, 1, ?)
            """,
            (name, email.lower().strip(), hash_password(password), role, now_iso()),
        )


def list_users():
    with get_connection() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT id, name, email, role, active, created_at FROM users ORDER BY name"
            ).fetchall()
        ]


def log_import(filename, status, message, documents_imported=0, imported_by=None, conn=None):
    sql = """
        INSERT INTO import_logs (filename, status, message, documents_imported, imported_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """
    valores = (filename, status, message, documents_imported, imported_by, now_iso())
    if conn is not None:  # mesma transação de quem chamou
        conn.execute(sql, valores)
        return
    with get_connection() as propria:
        propria.execute(sql, valores)


def load_table(table_name):
    init_db()
    with get_connection() as conn:
        return pd.read_sql_query(f"SELECT * FROM {table_name}", conn)


VENDA_DEVOLVIDA = "VENDA DEVOLVIDA"


def nfs_devolvidas(db_path=None):
    """NFs de venda com devolução sem XML ativa (registradas na Saúde dos dados)."""
    with get_connection(db_path) as conn:
        existe = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='devolucoes_sem_xml'").fetchone()
        if not existe:
            return set()
        return {int(r[0]) for r in conn.execute(
            "SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL")}


def marcar_vendas_devolvidas(itens, devolvidas):
    """Itens de venda e bonificação de uma NF devolvida viram VENDA DEVOLVIDA.

    Todas as contas de faturamento filtram tipo_operacao == "VENDA" (e as
    bonificações dentro delas), então a nota sai de todas de uma vez, sem
    mexer no que está gravado no banco.
    """
    if not devolvidas or itens.empty:
        return itens
    numeros = pd.to_numeric(itens["numero"], errors="coerce")
    alvo = numeros.isin(devolvidas) & itens["tipo_operacao"].isin(["VENDA", "BONIFICACAO"])
    itens = itens.copy()
    itens.loc[alvo, "tipo_operacao"] = VENDA_DEVOLVIDA
    return itens


def carregar_dataframes():
    init_db()
    notas = load_table("notas").drop(columns=["id", "imported_at", "status"], errors="ignore")
    itens = load_table("itens").drop(columns=["id", "nota_id"], errors="ignore")
    itens = marcar_vendas_devolvidas(itens, nfs_devolvidas())
    # 04/12 (usuário): nota de DEVOLUÇÃO/TROCA (refeita depois de uma devolução) não soma no faturamento líquido
    from . import trocas
    with get_connection() as conn:
        itens = trocas.marcar_itens(itens, trocas.nfs_troca(conn))
    impostos = load_table("impostos").drop(columns=["id", "nota_id"], errors="ignore")
    clientes = load_table("clientes").drop(columns=["id", "updated_at"], errors="ignore")
    return notas, itens, impostos, clientes
