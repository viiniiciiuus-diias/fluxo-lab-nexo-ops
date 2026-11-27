"""Proteção de segredos com o DPAPI do Windows.

O DPAPI cifra os dados com uma chave ligada à conta do Windows deste usuário:
copiar o arquivo para outro computador (ou abrir com outra conta) não decifra.
Usado para o segredo da verificação em duas etapas e para a chave que assina
o registro de acesso.

Portfólio: fora do Windows (Linux/Mac, ex.: a demonstração publicada no Render) não existe DPAPI. Aí a
chave fica em arquivo só legível pelo dono (chmod 600), sem cifra, com o prefixo SEM_DPAPI. Na empresa o
portal roda no Windows e continua usando o DPAPI.
"""
import ctypes
import os
import secrets
import sys

from . import config

WINDOWS = sys.platform == "win32"
_SEM_DPAPI = b"SEM_DPAPI:"


if WINDOWS:
    import ctypes.wintypes as wt

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
_ENTROPIA = b"CR portal 2026"


def _blob(dados):
    buf = ctypes.create_string_buffer(dados, len(dados))
    return _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _chamar(funcao, dados):
    entrada, _b1 = _blob(dados)
    entropia, _b2 = _blob(_ENTROPIA)
    saida = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1: nunca abre janela
    if not funcao(ctypes.byref(entrada), None, ctypes.byref(entropia), None, None, 0x1,
                  ctypes.byref(saida)):
        raise OSError(ctypes.GetLastError(), "DPAPI falhou")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        _kernel32.LocalFree(saida.pbData)


def cifrar(dados: bytes) -> bytes:
    if not WINDOWS:
        return _SEM_DPAPI + dados
    entrada, _b1 = _blob(dados)
    entropia, _b2 = _blob(_ENTROPIA)
    saida = _Blob()
    if not _crypt32.CryptProtectData(ctypes.byref(entrada), "CR portal", ctypes.byref(entropia),
                                     None, None, 0x1, ctypes.byref(saida)):
        raise OSError(ctypes.GetLastError(), "DPAPI falhou")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        _kernel32.LocalFree(saida.pbData)


def decifrar(dados: bytes) -> bytes:
    if dados.startswith(_SEM_DPAPI):
        return dados[len(_SEM_DPAPI):]
    return _chamar(_crypt32.CryptUnprotectData, dados)


def chave(nome):
    """Chave aleatória de 32 bytes guardada cifrada em data/<nome>.chave."""
    arquivo = config.DADOS / f"{nome}.chave"
    if arquivo.exists():
        return decifrar(arquivo.read_bytes())
    nova = secrets.token_bytes(32)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_bytes(cifrar(nova))
    if not WINDOWS:
        os.chmod(arquivo, 0o600)
    return nova
