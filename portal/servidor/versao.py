"""Versão do sistema para o aviso "Portal atualizado" (26/11, pedido do usuário).

A versão é uma impressão digital do CÓDIGO dos três projetos (data de modificação e tamanho dos .py, .toml, .html e
.css): muda quando uma promoção da homologação (ou uma correção) troca um arquivo, e NÃO muda com dados (bancos,
planilhas, logs). As páginas abertas dos painéis perguntam `/versao` a cada 60 s e, se mudou desde que abriram,
borram a tela e pedem para recarregar. Nada sensível sai daqui: só um código curto.
"""
import hashlib
import os
import time
from pathlib import Path

PROJETOS = Path(__file__).resolve().parents[2]          # pasta "projetos" (ou "_homologacao", na homologação)
PASTAS = [PROJETOS / "analise_faturamento" / "dashboard", PROJETOS / "analise_faturamento" / ".streamlit",
          PROJETOS / "frete_analytics" / "src", PROJETOS / "frete_analytics" / ".streamlit",
          PROJETOS / "portal" / "servidor"]
EXTENSOES = {".py", ".toml", ".html", ".css"}
CACHE_S = 20
_cache = {"quando": 0.0, "versao": ""}


def _arquivos(pasta):
    try:
        with os.scandir(pasta) as itens:
            for e in itens:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in ("__pycache__", ".git", "venv", "data"):
                        yield from _arquivos(e.path)
                elif os.path.splitext(e.name)[1].lower() in EXTENSOES:
                    yield e
    except OSError:
        return


def calcular(pastas=None):
    """Impressão digital (12 caracteres) do código das pastas."""
    h = hashlib.sha1()
    for pasta in pastas or PASTAS:
        for e in sorted(_arquivos(pasta), key=lambda x: x.path):
            st = e.stat()
            h.update(f"{e.path}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", "replace"))
    return h.hexdigest()[:12]


def atual():
    """Versão de agora, guardada por CACHE_S segundos (vários navegadores perguntam ao mesmo tempo)."""
    if time.time() - _cache["quando"] > CACHE_S:
        _cache.update(quando=time.time(), versao=calcular())
    return _cache["versao"]
