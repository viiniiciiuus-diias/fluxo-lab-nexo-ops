"""Registro de acesso (auditoria): quem fez o quê, quando e de qual computador.

Cada linha é assinada (HMAC-SHA256) junto com a assinatura da linha anterior,
formando uma corrente: se alguém editar ou apagar uma linha direto no banco, a
verificação aponta onde a corrente quebrou. A chave da assinatura fica cifrada
pelo Windows (protecao.chave). Senhas e códigos nunca entram no registro.
"""
import hashlib
import hmac

from . import protecao
from .banco import agora

_CHAVE = None


def _chave():
    global _CHAVE
    if _CHAVE is None:
        _CHAVE = protecao.chave("registro")
    return _CHAVE


def _assinar(anterior, quando, evento, usuario, ip, detalhe):
    texto = "\x1f".join([anterior, quando, evento, usuario, ip, detalhe])
    return hmac.new(_chave(), texto.encode("utf-8"), hashlib.sha256).hexdigest()


def registrar(conn, evento, usuario="", ip="", detalhe=""):
    quando = agora()
    usuario, ip, detalhe = str(usuario or ""), str(ip or ""), str(detalhe or "")[:500]
    conn.execute("BEGIN IMMEDIATE")
    try:
        ultima = conn.execute("SELECT assinatura FROM registro ORDER BY id DESC LIMIT 1").fetchone()
        anterior = ultima[0] if ultima else ""
        conn.execute(
            "INSERT INTO registro (quando, evento, usuario, ip, detalhe, assinatura) VALUES (?,?,?,?,?,?)",
            (quando, evento, usuario, ip, detalhe,
             _assinar(anterior, quando, evento, usuario, ip, detalhe)))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def verificar(conn):
    """(linhas conferidas, id da primeira linha com problema ou None)."""
    anterior = ""
    total = 0
    for l in conn.execute("SELECT * FROM registro ORDER BY id"):
        esperado = _assinar(anterior, l["quando"], l["evento"], l["usuario"], l["ip"], l["detalhe"])
        if not hmac.compare_digest(esperado, l["assinatura"]):
            return total, l["id"]
        anterior = l["assinatura"]
        total += 1
    return total, None


EVENTOS = {
    "login": "Entrou",
    "login_falhou": "Senha errada",
    "login_bloqueado": "Usuário bloqueado (muitos erros)",
    "login_ip_bloqueado": "Computador bloqueado (muitos erros)",
    "login_inativo": "Tentou entrar com usuário desligado",
    "2fa_falhou": "Código de 2 etapas errado",
    "logout": "Saiu",
    "sessao_expirada": "Sessão expirou",
    "pagina": "Abriu página",
    "acesso_negado": "Tentou abrir página sem permissão",
    "senha_trocada": "Trocou a senha",
    "2fa_ligado": "Ligou a verificação em 2 etapas",
    "2fa_desligado": "Desligou a verificação em 2 etapas",
    "usuario_criado": "Criou usuário",
    "usuario_alterado": "Alterou usuário",
    "senha_redefinida": "Redefiniu a senha de outro usuário",
    "usuario_desbloqueado": "Desbloqueou usuário",
    "sessoes_encerradas": "Encerrou sessões",
    "perfil_alterado": "Alterou perfil",
    "perfil_criado": "Criou perfil",
    "admin_local": "Ação pelo console desta máquina",
    "estoque_ajuste": "Editou o estoque (mapa)",
    "estoque_recontagem": "Recontagem do estoque (marcou ou resolveu)",
    "estoque_encerrado": "Encerrou as edições do estoque (planilha atualizada)",
    "estoque_exportado": "Baixou o Excel do estoque",
}
