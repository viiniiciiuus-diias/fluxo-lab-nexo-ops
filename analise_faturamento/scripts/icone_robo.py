"""Ícone próprio para a janela do Chrome do robô (18/11, pedido do usuário).

O Chrome do robô é um Chrome normal com outro perfil, então na barra de tarefas ele aparece
com o mesmo ícone do Chrome do dia a dia. Aqui o robô troca o ícone das janelas DELE (só as
do processo do Chrome aberto com o perfil `data/robo_chrome`) por um ícone de robô.

Como funciona: o Windows mostra para cada janela o ícone que ela informa (mensagem
WM_SETICON). O robô manda essa mensagem para as janelas do Chrome dele; o Chrome do usuário
não é tocado. O Chrome às vezes devolve o próprio ícone (nova janela, por exemplo), por isso
o robô reaplica a cada volta do laço. Nada é instalado e nenhum arquivo do Chrome muda.

    venv\\Scripts\\python.exe -m scripts.icone_robo          (gera o .ico e aplica agora)
"""

import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ICONE = PROJECT_ROOT / "config" / "robo_chrome.ico"

WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
CLASSE_CHROME = "Chrome_WidgetWin_1"


def gerar_icone(destino=ICONE):
    """Desenha um robô simples (fundo laranja) e grava um .ico com vários tamanhos."""
    from PIL import Image, ImageDraw

    t = 256
    img = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, t - 8, t - 8), radius=56, fill=(234, 88, 12))         # fundo laranja
    d.line((128, 30, 128, 62), fill="white", width=12)                                # antena
    d.ellipse((112, 18, 144, 50), fill="white")
    d.rounded_rectangle((44, 62, 212, 206), radius=36, fill="white")                  # cabeça
    d.ellipse((78, 100, 118, 140), fill=(234, 88, 12))                                # olhos
    d.ellipse((138, 100, 178, 140), fill=(234, 88, 12))
    d.rounded_rectangle((88, 160, 168, 178), radius=9, fill=(234, 88, 12))            # boca
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return destino


def pids_chrome_do_robo(perfil):
    """PIDs dos chrome.exe abertos com o perfil do robô (linha de comando com o --user-data-dir)."""
    marca = str(Path(perfil)).replace("'", "''")
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
           f"Where-Object {{ $_.CommandLine -like '*{marca}*' }} | ForEach-Object {{ $_.ProcessId }}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                           timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return set()
    return {int(x) for x in r.stdout.split() if x.strip().isdigit()}


def janelas_dos_processos(pids):
    """Janelas principais visíveis do Chrome que pertencem a esses processos."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    achadas = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cada(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(hwnd):
            nome = ctypes.create_unicode_buffer(64)
            u32.GetClassNameW(hwnd, nome, 64)
            if nome.value == CLASSE_CHROME and u32.GetWindowTextLengthW(hwnd) > 0:
                achadas.append(hwnd)
        return True

    u32.EnumWindows(PROC(cada), 0)
    return achadas


# Propriedades da janela que a barra de tarefas usa (o Chrome grava as dele: o ícone do
# chrome.exe). Trocando o "ícone de relançamento" e o ID do aplicativo, a barra de tarefas
# separa o Chrome do robô do Chrome normal e mostra o ícone de robô.
APP_ID = "NexoOps.RoboPedidos"
_FMTID_APPUSERMODEL = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
PID_RELAUNCH_COMMAND, PID_RELAUNCH_ICON, PID_RELAUNCH_NOME, PID_APP_ID = 2, 3, 4, 5
VT_LPWSTR = 31


class _GUID(ctypes.Structure):
    _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.USHORT), ("r2", wintypes.USHORT),
                ("r3", wintypes.USHORT), ("valor", ctypes.c_void_p), ("extra", ctypes.c_void_p)]


def _guid(texto):
    g = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(texto), ctypes.byref(g))
    return g


def _propriedades_da_janela(hwnd, valores):
    """Grava textos no IPropertyStore da janela (SHGetPropertyStoreForWindow)."""
    shell = ctypes.oledll.shell32
    loja = ctypes.c_void_p()
    iid = _guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")          # IID_IPropertyStore
    shell.SHGetPropertyStoreForWindow(wintypes.HWND(hwnd), ctypes.byref(iid), ctypes.byref(loja))
    vtab = ctypes.cast(ctypes.cast(loja, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    SetValue = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(_PROPERTYKEY),
                                  ctypes.POINTER(_PROPVARIANT))(vtab[6])
    Commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(vtab[7])
    Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtab[2])
    try:
        guardados = []
        for pid, texto in valores:
            buf = ctypes.create_unicode_buffer(texto)
            guardados.append(buf)
            chave = _PROPERTYKEY(_guid(_FMTID_APPUSERMODEL), pid)
            var = _PROPVARIANT(vt=VT_LPWSTR, valor=ctypes.cast(buf, ctypes.c_void_p))
            SetValue(loja, ctypes.byref(chave), ctypes.byref(var))
        Commit(loja)
    finally:
        Release(loja)


_carregados = {}


def _icone(tamanho):
    if tamanho not in _carregados:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.LoadImageW.restype = wintypes.HANDLE
        u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
        _carregados[tamanho] = u32.LoadImageW(None, str(ICONE), IMAGE_ICON, tamanho, tamanho, LR_LOADFROMFILE)
    return _carregados[tamanho]


def aplicar(perfil, pids=None):
    """Troca o ícone das janelas do Chrome do robô. Devolve quantas janelas foram trocadas.
    Nunca levanta erro: um ícone que não trocou não pode parar o robô."""
    try:
        if not ICONE.exists():
            gerar_icone()
        pids = pids if pids is not None else pids_chrome_do_robo(perfil)
        if not pids:
            return 0
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.SendMessageW.restype = wintypes.LPARAM
        u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        pequeno, grande = _icone(16), _icone(32)
        if not pequeno or not grande:
            return 0
        janelas = janelas_dos_processos(pids)
        for h in janelas:
            u32.SendMessageW(h, WM_SETICON, ICON_SMALL, pequeno)
            u32.SendMessageW(h, WM_SETICON, ICON_BIG, grande)
            # o ícone primeiro e o ID por último: a troca do ID faz a barra reler o ícone
            _propriedades_da_janela(h, [(PID_RELAUNCH_ICON, f"{ICONE},0"),
                                        (PID_RELAUNCH_NOME, "Robô de pedidos"),
                                        (PID_APP_ID, APP_ID)])
        return len(janelas)
    except Exception:  # noqa: BLE001
        return 0


if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT_ROOT))
    from dashboard.utils.paths import DATA_DIR

    print("ícone:", gerar_icone())
    print("janelas trocadas:", aplicar(DATA_DIR / "robo_chrome"))
