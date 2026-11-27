"""Canhotos assinados (24/11, pedido do usuário: aba "Canhotos" no Controle do Faturar, mantendo o envio do Saídas
do dia, e "quando um já tiver, o outro já vê").

A fonte comum é a pasta da rede FATURAMENTO/CANHOTOS ASSINADOS: um arquivo por NF, `CANHOTO 000281234.jpg`
(`_v2`, `_v3` se mandar de novo; nunca sobrescreve). 27/11: vale também o arquivo colado direto na pasta com "NF 281234"
no nome (ex.: "CTE- NOSSO CARRO-CLIENTE - NF 281234.pdf"). O Saídas do dia (frete_analytics) grava ali e também lê a pasta;
esta página faz o mesmo (regra copiada de propósito de frete_analytics/src/cotacao/romaneio.py: mudar nos dois).
Quem enviou daqui fica na tabela `canhotos_recebidos` deste banco (v14).
"""
import os
import re
import time
from datetime import datetime
from pathlib import Path

from .db import now_iso

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[3] / "demo_dados" / "rede")

MODELO_PASTA = REDE_DEMO + "/{ano}/FATURAMENTO/CANHOTOS ASSINADOS"
TIPOS = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"%PDF": ".pdf"}
MAX_MB = 15
RE_CANHOTO = re.compile(r"^CANHOTO (\d{9})(?:_v(\d+))?\.(jpg|png|pdf)$", re.I)

# 27/11 (usuário): canhoto colado direto na pasta com o nome livre, ex. "CTE- NOSSO CARRO-CLIENTE EXEMPLO ... - NF 281476.pdf".
# Vale qualquer foto/PDF com "NF" seguido do número (5 a 9 dígitos, com ou sem zeros, espaço, ponto, traço ou º no meio).
RE_CANHOTO_LIVRE = re.compile(r"(?<![A-Z])NF\s*(?:N[º°O.]?)?\s*[-:.º°]?\s*(\d{5,9})(?!\d)", re.I)
EXTENSOES_CANHOTO = (".jpg", ".jpeg", ".png", ".pdf")


def nf_do_arquivo(nome):
    """NF do arquivo de canhoto pelo nome, ou None. Nome do sistema (CANHOTO 000281476[_v2]) ou livre (... NF 281476)."""
    m = RE_CANHOTO.match(nome)
    if m:
        return int(m.group(1))
    if not str(nome).lower().endswith(EXTENSOES_CANHOTO):
        return None
    m = RE_CANHOTO_LIVRE.search(Path(nome).stem)
    return int(m.group(1)) if m else None
_CACHE = {"quando": 0.0, "pasta": None, "arquivos": {}}


def pasta(ano=None):
    if os.environ.get("FRETE_PASTA_CANHOTOS"):     # homologação: mesma variável do frete_analytics
        return Path(os.environ["FRETE_PASTA_CANHOTOS"])
    return Path(MODELO_PASTA.format(ano=ano or datetime.now().year))


def na_pasta(caminho=None, segundos=60):
    """{nf: arquivo (versão mais nova)}; None se a pasta da rede não responder. Lista guardada por 60 s."""
    caminho = Path(caminho) if caminho else pasta()
    if _CACHE["pasta"] == str(caminho) and time.time() - _CACHE["quando"] < segundos:
        return _CACHE["arquivos"]
    achados = {}
    try:
        for e in os.scandir(caminho):
            nf = nf_do_arquivo(e.name)
            if nf is not None:
                # mais de um arquivo da mesma NF: vale o mais recente; mesma hora, a maior versão (_v2...)
                m = RE_CANHOTO.match(e.name)
                quando = (e.stat().st_mtime, int(m.group(2) or 1) if m else 0)
                if nf not in achados or quando > achados[nf][0]:
                    achados[nf] = (quando, str(caminho / e.name))
    except OSError:
        return None
    arquivos = {nf: arq for nf, (_, arq) in achados.items()}
    _CACHE.update(quando=time.time(), pasta=str(caminho), arquivos=arquivos)
    return arquivos


def tipo(dados):
    return next((ext for assinatura, ext in TIPOS.items() if dados[:len(assinatura)] == assinatura), None)


def salvar(conn, nf, dados, por="", caminho=None):
    """Grava `CANHOTO 000nnnnnn.ext` na pasta (nunca sobrescreve) e anota quem enviou. Devolve o arquivo."""
    ext = tipo(dados or b"")
    if ext is None:
        raise ValueError("O arquivo não é uma foto JPG/PNG nem um PDF.")
    if len(dados) > MAX_MB * 1024 * 1024:
        raise ValueError(f"Arquivo maior que {MAX_MB} MB.")
    caminho = Path(caminho) if caminho else pasta()
    if not caminho.is_dir():
        raise FileNotFoundError(f"Pasta inacessível: {caminho}")
    base = f"CANHOTO {int(nf):09d}"
    # a versão conta para qualquer tipo: PDF e depois foto da mesma NF = _v2 (senão seriam duas "versão 1")
    destino, versao, nome = caminho / f"{base}{ext}", 2, base
    while any((caminho / f"{nome}{e}").exists() for e in TIPOS.values()):
        nome = f"{base}_v{versao}"
        destino, versao = caminho / f"{nome}{ext}", versao + 1
    with open(destino, "xb") as f:          # "x": falha se o arquivo aparecer no meio do caminho
        f.write(dados)
    _CACHE["quando"] = 0.0
    conn.execute("INSERT INTO canhotos_recebidos (nf, arquivo, enviado_em, enviado_por) VALUES (?, ?, ?, ?)",
                 (int(nf), str(destino), now_iso(), por or ""))
    conn.commit()
    return destino
