"""Login, sessões e bloqueios (regras, sem tela: as telas ficam em app.py).

Sessão: o navegador guarda só um código aleatório (cookie HttpOnly, Secure,
SameSite=Strict); o banco guarda o hash desse código. Mesmo quem copiar o
banco não consegue usar as sessões. Etapas da sessão: "2fa" (falta o código
do celular), "senha" (precisa trocar a senha provisória) e "ok".
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from . import config, senhas, totp, protecao
from .banco import agora, permissoes_do_usuario
from .registro import registrar


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _data(texto):
    return datetime.fromisoformat(texto) if texto else None


def buscar_usuario(conn, login):
    return conn.execute("SELECT * FROM usuarios WHERE login = ?", (login.strip(),)).fetchone()


def falhas_do_ip(conn, ip):
    desde = (datetime.now() - timedelta(minutes=config.BLOQUEIO_MIN)).isoformat(timespec="seconds")
    return conn.execute(
        "SELECT COUNT(*) FROM registro WHERE ip = ? AND quando >= ? AND evento IN ('login_falhou', '2fa_falhou')",
        (ip, desde)).fetchone()[0]


def _criar_sessao(conn, usuario, ip, navegador, etapa, manter=False):
    token = secrets.token_urlsafe(32)
    conn.execute(
        """INSERT INTO sessoes (token_hash, usuario_id, csrf, ip, navegador, etapa, criada_em, ultimo_uso, manter)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (_hash_token(token), usuario["id"], secrets.token_urlsafe(24), ip, navegador[:200], etapa,
         agora(), agora(), 1 if manter else 0))
    return token


def _etapa_depois_da_senha(usuario):
    if usuario["totp_segredo"]:
        return "2fa"
    return "senha" if usuario["trocar_senha"] else "ok"


def entrar(conn, login, senha, ip, navegador="", manter=False):
    """(situação, token). Situação: ok, 2fa, senha, invalido, bloqueado, ip_bloqueado.

    A mensagem para a pessoa é sempre genérica ("usuário ou senha inválidos"):
    não revela se o usuário existe nem se a senha estava quase certa."""
    if falhas_do_ip(conn, ip) >= config.TENTATIVAS_IP_MAX:
        registrar(conn, "login_ip_bloqueado", login, ip)
        return "ip_bloqueado", None
    usuario = buscar_usuario(conn, login)
    if usuario is None:
        senhas.conferir_falso(senha)
        registrar(conn, "login_falhou", login, ip, "usuário inexistente")
        return "invalido", None
    bloqueado = _data(usuario["bloqueado_ate"])
    if bloqueado and bloqueado > datetime.now():
        senhas.conferir_falso(senha)
        registrar(conn, "login_bloqueado", usuario["login"], ip)
        return "bloqueado", None
    if not senhas.conferir(senha, usuario["senha_hash"]):
        falhas = usuario["falhas_seguidas"] + 1
        ate = None
        if falhas >= config.TENTATIVAS_MAX:
            ate = (datetime.now() + timedelta(minutes=config.BLOQUEIO_MIN)).isoformat(timespec="seconds")
            falhas = 0
        conn.execute("UPDATE usuarios SET falhas_seguidas = ?, bloqueado_ate = COALESCE(?, bloqueado_ate) WHERE id = ?",
                     (falhas, ate, usuario["id"]))
        registrar(conn, "login_falhou", usuario["login"], ip, "bloqueado por 15 min" if ate else "")
        return ("bloqueado" if ate else "invalido"), None
    if not usuario["ativo"]:
        registrar(conn, "login_inativo", usuario["login"], ip)
        return "invalido", None
    if senhas.precisa_refazer(usuario["senha_hash"]):
        conn.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (senhas.gerar_hash(senha), usuario["id"]))
    conn.execute("UPDATE usuarios SET falhas_seguidas = 0, bloqueado_ate = NULL WHERE id = ?", (usuario["id"],))
    etapa = _etapa_depois_da_senha(usuario)
    token = _criar_sessao(conn, usuario, ip, navegador, etapa, manter)
    if etapa != "2fa":
        _login_completo(conn, usuario, ip)
    return etapa, token


def _login_completo(conn, usuario, ip):
    conn.execute("UPDATE usuarios SET ultimo_acesso = ? WHERE id = ?", (agora(), usuario["id"]))
    registrar(conn, "login", usuario["login"], ip)


def sessao(conn, token, ip="", tocar=True):
    """Sessão aberta deste token (com dados do usuário) ou None.

    Expira por tempo parado (30 min; 12 h com "Manter conectado") e por tempo total (12 h)."""
    if not token or len(token) > 100:
        return None
    s = conn.execute(
        """SELECT s.*, u.login, u.nome, u.ativo, u.perfil_id, u.trocar_senha, u.totp_segredo,
                  p.nome AS perfil
           FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id JOIN perfis p ON p.id = u.perfil_id
           WHERE s.token_hash = ? AND s.encerrada_em IS NULL""", (_hash_token(token),)).fetchone()
    if s is None:
        return None
    agora_ = datetime.now()
    motivo = None
    if not s["ativo"]:
        motivo = "usuário desligado"
    elif agora_ - _data(s["ultimo_uso"]) > timedelta(minutes=config.SESSAO_OCIOSA_MANTER_MIN if s["manter"]
                                                     else config.SESSAO_OCIOSA_MIN):
        motivo = "tempo parado"
    elif agora_ - _data(s["criada_em"]) > timedelta(hours=config.SESSAO_MAXIMA_HORAS):
        motivo = "tempo máximo"
    if motivo:
        conn.execute("UPDATE sessoes SET encerrada_em = ?, motivo_fim = ? WHERE id = ?", (agora(), motivo, s["id"]))
        registrar(conn, "sessao_expirada", s["login"], ip, motivo)
        return None
    if tocar:
        conn.execute("UPDATE sessoes SET ultimo_uso = ? WHERE id = ?", (agora(), s["id"]))
    dados = dict(s)
    dados.pop("totp_segredo", None)
    dados["tem_2fa"] = bool(s["totp_segredo"])
    dados["permissoes"] = permissoes_do_usuario(conn, s["usuario_id"]) if s["etapa"] == "ok" else []
    return dados


def sair(conn, token, ip=""):
    s = sessao(conn, token, ip, tocar=False)
    if s:
        conn.execute("UPDATE sessoes SET encerrada_em = ?, motivo_fim = 'saiu' WHERE id = ?", (agora(), s["id"]))
        registrar(conn, "logout", s["login"], ip)


def encerrar_sessoes(conn, usuario_id, motivo, exceto_id=None):
    cur = conn.execute(
        "UPDATE sessoes SET encerrada_em = ?, motivo_fim = ? WHERE usuario_id = ? AND encerrada_em IS NULL AND id IS NOT ?",
        (agora(), motivo, usuario_id, exceto_id))
    return cur.rowcount


def concluir_2fa(conn, s, codigo, ip):
    u = conn.execute("SELECT * FROM usuarios WHERE id = ?", (s["usuario_id"],)).fetchone()
    segredo = protecao.decifrar(u["totp_segredo"]).decode("ascii")
    passo = totp.conferir(segredo, codigo, u["totp_ultimo_passo"])
    if passo is None:
        registrar(conn, "2fa_falhou", u["login"], ip)
        falhas = conn.execute(
            "SELECT COUNT(*) FROM registro WHERE usuario = ? AND evento = '2fa_falhou' AND quando >= ?",
            (u["login"], s["criada_em"])).fetchone()[0]
        if falhas >= config.TENTATIVAS_MAX:   # sessão de 2 etapas não aceita chute infinito
            conn.execute("UPDATE sessoes SET encerrada_em = ?, motivo_fim = '2fa errado' WHERE id = ?",
                         (agora(), s["id"]))
        return False
    etapa = "senha" if u["trocar_senha"] else "ok"
    conn.execute("UPDATE usuarios SET totp_ultimo_passo = ? WHERE id = ?", (passo, u["id"]))
    conn.execute("UPDATE sessoes SET etapa = ? WHERE id = ?", (etapa, s["id"]))
    _login_completo(conn, u, ip)
    return True


def definir_senha(conn, usuario_id, nova, trocar_no_proximo=False):
    conn.execute(
        "UPDATE usuarios SET senha_hash = ?, trocar_senha = ?, senha_trocada_em = ?, falhas_seguidas = 0, bloqueado_ate = NULL WHERE id = ?",
        (senhas.gerar_hash(nova), int(trocar_no_proximo), agora(), usuario_id))


def trocar_senha(conn, s, atual, nova, ip):
    """Lista de erros (vazia = trocada). Encerra as outras sessões do usuário."""
    u = conn.execute("SELECT * FROM usuarios WHERE id = ?", (s["usuario_id"],)).fetchone()
    if not senhas.conferir(atual, u["senha_hash"]):
        registrar(conn, "login_falhou", u["login"], ip, "senha atual errada ao trocar")
        return ["A senha atual não confere."]
    erros = senhas.problemas(nova, u["login"], u["nome"])
    if not erros and senhas.conferir(nova, u["senha_hash"]):
        erros = ["A nova senha tem que ser diferente da atual."]
    if erros:
        return erros
    definir_senha(conn, u["id"], nova)
    encerrar_sessoes(conn, u["id"], "senha trocada", exceto_id=s["id"])
    conn.execute("UPDATE sessoes SET etapa = 'ok' WHERE id = ? AND etapa = 'senha'", (s["id"],))
    registrar(conn, "senha_trocada", u["login"], ip)
    return []


def criar_usuario(conn, login, nome, perfil_id, senha, por, trocar_senha=True):
    login = login.strip().lower()
    if not login or not all(c.isalnum() or c in "._-" for c in login) or len(login) > 40:
        raise ValueError("Usuário: só letras, números, ponto, hífen e sublinhado (até 40).")
    if buscar_usuario(conn, login):
        raise ValueError("Esse usuário já existe.")
    erros = senhas.problemas(senha, login, nome)
    if erros:
        raise ValueError(" ".join(erros))
    cur = conn.execute(
        """INSERT INTO usuarios (login, nome, perfil_id, senha_hash, trocar_senha, criado_em, criado_por, senha_trocada_em)
           VALUES (?,?,?,?,?,?,?,?)""",
        (login, nome.strip(), perfil_id, senhas.gerar_hash(senha), int(trocar_senha), agora(), por, agora()))
    return cur.lastrowid
