"""O usuário está no computador? (Windows)

Usado pelo robô de pedidos para decidir se mantém a sessão do Protheus viva.
A regra de inatividade do Protheus é uma proteção da empresa: o robô só
mantém a sessão enquanto há uma pessoa usando o computador. Se o Windows está
bloqueado ou ninguém mexe no teclado/mouse há algum tempo, a sessão expira
normalmente.

Os cliques do robô vão por dentro do Chrome (protocolo de depuração), não pelo
Windows: eles NÃO contam como atividade do usuário aqui.
"""

import ctypes
import sys


def segundos_sem_uso():
    """Segundos desde o último uso do teclado/mouse (GetLastInputInfo)."""
    if sys.platform != "win32":
        return 0.0

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return float("inf")
    agora = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((agora - info.dwTime) & 0xFFFFFFFF) / 1000.0


def windows_bloqueado():
    """True se a tela do Windows está bloqueada (área de trabalho de entrada inacessível)."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    DESKTOP_SWITCHDESKTOP = 0x0100
    desk = user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not desk:
        return True
    try:
        return not user32.SwitchDesktop(desk)
    finally:
        user32.CloseDesktop(desk)


def usuario_presente(limite_min=10):
    """Alguém usou o computador nos últimos `limite_min` minutos e ele não está bloqueado."""
    return (not windows_bloqueado()) and segundos_sem_uso() < limite_min * 60


def avisar(titulo, mensagem):
    """Janela de aviso do Windows (não trava o robô: abre em outra thread)."""
    if sys.platform != "win32":
        return
    import threading

    MB_ICONWARNING, MB_TOPMOST, MB_SETFOREGROUND = 0x30, 0x40000, 0x10000
    threading.Thread(
        target=ctypes.windll.user32.MessageBoxW,
        args=(None, mensagem, titulo, MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND),
        daemon=True,
    ).start()
