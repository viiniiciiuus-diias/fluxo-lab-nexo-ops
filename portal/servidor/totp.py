"""Verificação em duas etapas por aplicativo (TOTP, RFC 6238).

O mesmo padrão do Google Authenticator / Microsoft Authenticator: o celular e
o portal têm o mesmo segredo e calculam um código de 6 dígitos que muda a cada
30 s. Sem rede, sem SMS, sem custo. Um código só vale uma vez.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

PASSO = 30
DIGITOS = 6


def novo_segredo():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def codigo(segredo, passo):
    chave = base64.b32decode(segredo)
    mac = hmac.new(chave, struct.pack(">Q", passo), hashlib.sha1).digest()
    inicio = mac[-1] & 0x0F
    numero = struct.unpack(">I", mac[inicio:inicio + 4])[0] & 0x7FFFFFFF
    return str(numero % 10 ** DIGITOS).zfill(DIGITOS)


def passo_atual(agora=None):
    return int((agora if agora is not None else time.time()) // PASSO)


def conferir(segredo, digitado, ultimo_passo_usado=0, agora=None):
    """Passo do código aceito (para guardar e não aceitar de novo) ou None.

    Aceita 1 passo antes/depois (relógio do celular um pouco fora)."""
    digitado = "".join(c for c in str(digitado) if c.isdigit())
    if len(digitado) != DIGITOS:
        return None
    atual = passo_atual(agora)
    for passo in (atual - 1, atual, atual + 1):
        if passo > ultimo_passo_usado and hmac.compare_digest(codigo(segredo, passo), digitado):
            return passo
    return None


def link_app(segredo, login, emissor="Portal Nexo Ops"):
    return (f"otpauth://totp/{quote(emissor)}:{quote(login)}?secret={segredo}"
            f"&issuer={quote(emissor)}&digits={DIGITOS}&period={PASSO}")
