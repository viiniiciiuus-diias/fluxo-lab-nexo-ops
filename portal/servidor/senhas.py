"""Senhas: guardadas só como hash scrypt (nunca a senha) e política de senha.

scrypt é um dos algoritmos recomendados pela OWASP para senha: lento e gasta
memória de propósito, para que adivinhar milhões de senhas seja inviável mesmo
com o banco copiado. Parâmetros da OWASP: N=2^17, r=8, p=1 (~0,3 s por login).
Política no estilo NIST 800-63B: tamanho mínimo, lista de senhas óbvias e sem
regras de "maiúscula + símbolo" (que levam a senhas previsíveis).
"""
import base64
import hashlib
import hmac
import secrets

from . import config

N_LOG2 = 17
R = 8
P = 1
_MAXMEM = 256 * 1024 * 1024

OBVIAS = {
    "123456789012", "1234567890123", "123456789abc", "qwertyuiopas", "senha1234567",
    "senhasenha12", "password1234", "administrador", "admin1234567", "faturamento1",
    "faturamento123", "faturamento2026", "nexoops1", "nexoops123", "nexoops2026",
    "mudar123mudar", "trocarasenha", "abcdefghijkl", "aaaaaaaaaaaa", "000000000000",
    "111111111111", "iloveyou1234", "brasil123456", "flamengo1234", "corinthians1",
    "palmeiras123", "saopaulo1234", "qwerty123456", "asdfghjklçç1", "1q2w3e4r5t6y",
}


def _b64(dados):
    return base64.b64encode(dados).decode("ascii")


def gerar_hash(senha, n_log2=None):
    n_log2 = n_log2 or N_LOG2
    sal = secrets.token_bytes(16)
    chave = hashlib.scrypt(senha.encode("utf-8"), salt=sal, n=2 ** n_log2, r=R, p=P,
                           maxmem=_MAXMEM, dklen=32)
    return f"scrypt${n_log2}${R}${P}${_b64(sal)}${_b64(chave)}"


def conferir(senha, guardado):
    """True se a senha confere. Comparação em tempo constante."""
    try:
        alg, n_log2, r, p, sal, chave = guardado.split("$")
        if alg != "scrypt":
            return False
        calc = hashlib.scrypt(senha.encode("utf-8"), salt=base64.b64decode(sal),
                              n=2 ** int(n_log2), r=int(r), p=int(p), maxmem=_MAXMEM, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(chave))
    except (ValueError, TypeError):
        return False


def precisa_refazer(guardado, n_log2=None):
    """Hash antigo com custo menor que o atual: refazer no próximo login certo."""
    try:
        return int(guardado.split("$")[1]) < (n_log2 or N_LOG2)
    except (IndexError, ValueError):
        return True


# Hash de uma senha qualquer, para gastar o mesmo tempo quando o usuário não
# existe (assim o tempo de resposta não revela quais usuários existem).
_HASH_FALSO = None


def conferir_falso(senha):
    global _HASH_FALSO
    if _HASH_FALSO is None:
        _HASH_FALSO = gerar_hash(secrets.token_urlsafe(16))
    conferir(senha, _HASH_FALSO)
    return False


def problemas(senha, login="", nome=""):
    """Lista do que impede a senha (vazia = senha aceita)."""
    erros = []
    if len(senha) < config.SENHA_MIN:
        erros.append(f"Use pelo menos {config.SENHA_MIN} caracteres (uma frase curta é ótima).")
    if len(senha) > 200:
        erros.append("Use no máximo 200 caracteres.")
    baixa = senha.lower()
    if baixa in OBVIAS or len(set(baixa)) <= 3:
        erros.append("Essa senha é fácil de adivinhar.")
    for parte in [login, *nome.split()]:
        if parte and len(parte) >= 3 and parte.lower() in baixa:
            erros.append("A senha não pode conter seu usuário ou seu nome.")
            break
    return erros


def senha_temporaria():
    """Senha provisória forte para o Administrador entregar (troca no 1º acesso)."""
    return "-".join(secrets.token_urlsafe(4) for _ in range(4))
