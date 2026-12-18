"""Banco do portal (SQLite): usuários, perfis, sessões e registro de acesso.

Versão do esquema em PRAGMA user_version; as migrações só acrescentam.
Nada é apagado: usuário desligado fica "inativo", sessão encerrada fica com
a data de fim, e o registro de acesso não tem UPDATE nem DELETE no código.
"""
import sqlite3
from datetime import datetime

from . import config

VERSAO = 4
# v4 (17/12, redesign aprovado pelo usuário): tabela preferencias_usuario (tema de cor de cada pessoa). Só cria a
# tabela; nenhuma tabela existente muda. Quem não tem linha usa o tema padrão (vermelho). Backup antes, como sempre.
# v3 (30/11, usuário): coluna sessoes.manter ("Manter conectado neste aparelho"): o celular do estoque não sai
# sozinho a cada 30 min parado. Só acrescenta coluna; backup antes como sempre.
# v2 (26/11): perfil "Gerenciador do estoque" e a permissão ver_estoque no perfil Logística (só acrescenta
# linhas; não muda tabelas). Backup do banco antes, em data\backups\portal_antes_v2_<data>.db.

ESQUEMA_1 = """
CREATE TABLE perfis (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    descricao TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);
CREATE TABLE perfil_permissoes (
    perfil_id INTEGER NOT NULL REFERENCES perfis(id),
    permissao TEXT NOT NULL,
    PRIMARY KEY (perfil_id, permissao)
);
CREATE TABLE usuarios (
    id INTEGER PRIMARY KEY,
    login TEXT NOT NULL UNIQUE COLLATE NOCASE,
    nome TEXT NOT NULL,
    perfil_id INTEGER NOT NULL REFERENCES perfis(id),
    senha_hash TEXT NOT NULL,
    trocar_senha INTEGER NOT NULL DEFAULT 1,
    ativo INTEGER NOT NULL DEFAULT 1,
    totp_segredo BLOB,
    totp_ultimo_passo INTEGER NOT NULL DEFAULT 0,
    falhas_seguidas INTEGER NOT NULL DEFAULT 0,
    bloqueado_ate TEXT,
    senha_trocada_em TEXT,
    ultimo_acesso TEXT,
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL
);
CREATE TABLE usuario_permissoes_extras (
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    permissao TEXT NOT NULL,
    liberado_por TEXT NOT NULL,
    liberado_em TEXT NOT NULL,
    PRIMARY KEY (usuario_id, permissao)
);
CREATE TABLE sessoes (
    id INTEGER PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    csrf TEXT NOT NULL,
    ip TEXT NOT NULL,
    navegador TEXT NOT NULL DEFAULT '',
    etapa TEXT NOT NULL DEFAULT 'ok',
    criada_em TEXT NOT NULL,
    ultimo_uso TEXT NOT NULL,
    ultima_pagina TEXT,
    encerrada_em TEXT,
    motivo_fim TEXT
);
CREATE INDEX ix_sessoes_usuario ON sessoes(usuario_id);
CREATE TABLE registro (
    id INTEGER PRIMARY KEY,
    quando TEXT NOT NULL,
    evento TEXT NOT NULL,
    usuario TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    detalhe TEXT NOT NULL DEFAULT '',
    assinatura TEXT NOT NULL
);
CREATE INDEX ix_registro_quando ON registro(quando);
CREATE INDEX ix_registro_usuario ON registro(usuario);
"""


ESQUEMA_PREFERENCIAS = """
CREATE TABLE IF NOT EXISTS preferencias_usuario (
    usuario_id INTEGER PRIMARY KEY REFERENCES usuarios(id),
    destaque TEXT NOT NULL,
    efeitos INTEGER NOT NULL DEFAULT 1,
    atualizado_em TEXT NOT NULL
)"""


def agora():
    return datetime.now().isoformat(timespec="seconds")


def conectar(caminho=None):
    caminho = caminho or config.BANCO
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    _migrar(conn, caminho)
    return conn


def _backup(conn, caminho, motivo):
    pasta = caminho.parent / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"portal_antes_{motivo}_{datetime.now():%Y%m%d_%H%M%S}.db"
    copia = sqlite3.connect(destino)
    with copia:
        conn.backup(copia)
    copia.close()
    return destino


def _migrar(conn, caminho):
    versao = conn.execute("PRAGMA user_version").fetchone()[0]
    if versao >= VERSAO:
        return
    if versao >= 1:
        _backup(conn, caminho, f"v{VERSAO}")
    conn.execute("BEGIN IMMEDIATE")
    try:
        versao = conn.execute("PRAGMA user_version").fetchone()[0]
        if versao < 1:
            for comando in ESQUEMA_1.split(";"):
                if comando.strip():
                    conn.execute(comando)
            for nome, (descricao, permissoes) in config.PERFIS_INICIAIS.items():
                cur = conn.execute("INSERT INTO perfis (nome, descricao, criado_em) VALUES (?, ?, ?)",
                                   (nome, descricao, agora()))
                conn.executemany("INSERT INTO perfil_permissoes VALUES (?, ?)",
                                 [(cur.lastrowid, p) for p in permissoes])
        elif versao < 2:
            # Banco que já existia: cria o perfil novo e libera o mapa para a Logística (26/11, usuário).
            nome = "Gerenciador do estoque"
            descricao, permissoes = config.PERFIS_INICIAIS[nome]
            conn.execute("INSERT OR IGNORE INTO perfis (nome, descricao, criado_em) VALUES (?, ?, ?)",
                         (nome, descricao, agora()))
            pid = conn.execute("SELECT id FROM perfis WHERE nome = ?", (nome,)).fetchone()[0]
            conn.executemany("INSERT OR IGNORE INTO perfil_permissoes VALUES (?, ?)", [(pid, p) for p in permissoes])
            logistica = conn.execute("SELECT id FROM perfis WHERE nome = 'Logística'").fetchone()
            if logistica:
                conn.execute("INSERT OR IGNORE INTO perfil_permissoes VALUES (?, ?)",
                             (logistica[0], config.VER_ESTOQUE))
        colunas = {l[1] for l in conn.execute("PRAGMA table_info(sessoes)")}
        if versao < 3 and "manter" not in colunas:
            conn.execute("ALTER TABLE sessoes ADD COLUMN manter INTEGER NOT NULL DEFAULT 0")
        conn.execute(ESQUEMA_PREFERENCIAS)
        conn.execute(f"PRAGMA user_version = {VERSAO}")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def permissoes_do_usuario(conn, usuario_id):
    linhas = conn.execute(
        """SELECT pp.permissao FROM usuarios u JOIN perfil_permissoes pp ON pp.perfil_id = u.perfil_id
           WHERE u.id = ?
           UNION SELECT permissao FROM usuario_permissoes_extras WHERE usuario_id = ?""",
        (usuario_id, usuario_id)).fetchall()
    return sorted({l[0] for l in linhas})


def preferencias(conn, usuario_id):
    """Tema da pessoa: {"destaque": id do tema ou "#RRGGBB", "efeitos": bool}. Sem escolha = padrão."""
    from . import temas
    linha = conn.execute("SELECT destaque, efeitos FROM preferencias_usuario WHERE usuario_id = ?",
                         (usuario_id,)).fetchone()
    if linha is None:
        return {"destaque": temas.PADRAO, "efeitos": True, "escolhido": False}
    return {"destaque": temas.normalizar(linha["destaque"]) or temas.PADRAO, "efeitos": bool(linha["efeitos"]),
            "escolhido": True}


def gravar_preferencias(conn, usuario_id, destaque, efeitos):
    """Grava (ou troca) o tema da pessoa. Recusa valor fora do formato (ValueError)."""
    from . import temas
    valor = temas.normalizar(destaque)
    if valor is None:
        raise ValueError("cor inválida")
    conn.execute("""INSERT INTO preferencias_usuario (usuario_id, destaque, efeitos, atualizado_em) VALUES (?, ?, ?, ?)
                    ON CONFLICT(usuario_id) DO UPDATE SET destaque = excluded.destaque, efeitos = excluded.efeitos,
                    atualizado_em = excluded.atualizado_em""", (usuario_id, valor, 1 if efeitos else 0, agora()))
    return valor
