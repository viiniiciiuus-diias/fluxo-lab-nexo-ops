"""Canhotos assinados (24/11, pedido do usuário: aba "Canhotos" no Controle do Faturar, mantendo o envio do Saídas
do dia, e "quando um já tiver, o outro já vê").

A fonte comum é a pasta da rede FATURAMENTO/CANHOTOS ASSINADOS: um arquivo por NF, `NF 281234 - NOSSO CARRO.jpg`
(até 01/12: `CANHOTO 000281234.jpg`)
(`_v2`, `_v3` se mandar de novo; nunca sobrescreve). 27/11: vale também o arquivo colado direto na pasta com "NF 281234"
no nome (ex.: "CTE- NOSSO CARRO-CLIENTE - NF 281234.pdf"). O Saídas do dia (frete_analytics) grava ali e também lê a pasta;
esta página faz o mesmo (regra copiada de propósito de frete_analytics/src/cotacao/romaneio.py: mudar nos dois).
Quem enviou daqui fica na tabela `canhotos_recebidos` deste banco (v14).
"""
import os
import re
import time
from .rede_cache import em_segundo_plano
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


RE_VERSAO = re.compile(r"_v(\d+)\.[A-Za-z]+$")


def versao_do_arquivo(nome):
    """_v2 -> 2; sem _vN -> 1 (vale para o nome antigo CANHOTO 000... e o novo NF 281455 - NOSSO CARRO, 02/12)."""
    m = RE_VERSAO.search(str(nome))
    return int(m.group(1)) if m else 1


def pasta(ano=None):
    if os.environ.get("FRETE_PASTA_CANHOTOS"):     # homologação: mesma variável do frete_analytics
        return Path(os.environ["FRETE_PASTA_CANHOTOS"])
    return Path(MODELO_PASTA.format(ano=ano or datetime.now().year))


def _listar(caminho_txt):
    """{nf: arquivo (versão mais nova)} da pasta; None se a pasta da rede não responder."""
    caminho = Path(caminho_txt)
    achados = {}
    try:
        for e in os.scandir(caminho):
            nf = nf_do_arquivo(e.name)
            if nf is not None:
                # mais de um arquivo da mesma NF: vale o mais recente; mesma hora, a maior versão (_v2...)
                quando = (e.stat().st_mtime, versao_do_arquivo(e.name))
                if nf not in achados or quando > achados[nf][0]:
                    achados[nf] = (quando, str(caminho / e.name))
    except OSError:
        return None
    return {nf: arq for nf, (_, arq) in achados.items()}


# 15/12 (rede lenta travava o portal: o aviso do menu lateral lê esta pasta em toda página): leitura em segundo plano,
# a página usa a última lista guardada (utils/rede_cache.py).
_listar_bg = em_segundo_plano(validade=60, espera=3)(_listar)


def na_pasta(caminho=None, segundos=60):
    """{nf: arquivo (versão mais nova)}; None se a pasta da rede não responder (ou, na 1ª leitura, não responder em
    3 s). Lista guardada e relida em segundo plano a cada 60 s; `segundos=0` lê direto (testes)."""
    caminho = Path(caminho) if caminho else pasta()
    if segundos <= 0:
        return _listar(str(caminho))
    return _listar_bg(str(caminho))


def tipo(dados):
    return next((ext for assinatura, ext in TIPOS.items() if dados[:len(assinatura)] == assinatura), None)


# 02/12 (usuário): o canhoto sai como "NF 281455 - NOSSO CARRO" ou, se o pedido for de funcionário, "NF 281455 - FUNCIONARIO";
# outros envios com o nome do transporte ("NF 281500 - KRONOS", "- CORREIOS", "- RETIRADA"). Os antigos (CANHOTO 000281455)
# ficam como estão e continuam reconhecidos. Mesma regra em frete_analytics/src/cotacao/romaneio.py (MUDAR NOS DOIS).
NOSSO_CARRO, FUNCIONARIO = "NOSSO CARRO", "FUNCIONARIO"
_PROIBIDOS = re.compile(r'[\\/:*?"<>|]+')


def nome_canhoto(nf, sufixo):
    """'NF 281455 - NOSSO CARRO' (sem o sufixo: 'NF 281455')."""
    s = _PROIBIDOS.sub(" ", str(sufixo or "")).strip().upper()
    return f"NF {int(nf)}" + (f" - {' '.join(s.split())}" if s else "")


def transporte_curto(nome):
    """Nome do transporte para o arquivo: vazio/carro próprio = NOSSO CARRO; Correios; transportadora conhecida pelo nome
    curto (TEX, GAIVOTA...); outra, a primeira palavra do nome."""
    from . import consulta
    n = " ".join(str(nome or "").upper().split())
    if not n or any(x in n for x in consulta._PROPRIO):
        return NOSSO_CARRO
    if "CORREIO" in n:
        return "CORREIOS"
    curto = consulta.rastreio(n)
    return curto[0].upper() if curto else n.split()[0]


def sufixo_canhoto(conn, nf, conn_frete=None):
    """FUNCIONARIO (pedido liberado como funcionário) > transporte do romaneio da NF > transporte lançado na separação
    (RETIRADA, CORREIOS, NOSSO CARRO) > transportadora da NF. `conn` = faturamento.db; `conn_frete` = cotacoes.db (opcional)."""
    from . import consulta
    nf = int(nf)
    try:
        pedido = consulta.vinculos(conn)[0].get(nf)
    except Exception:
        pedido = None
    if pedido is not None:
        r = conn.execute("SELECT tipo_envio FROM fila_pedidos WHERE numero = ? ORDER BY id DESC LIMIT 1",
                         (int(pedido),)).fetchone()
        if r and str(r[0] or "").upper() == FUNCIONARIO:
            return FUNCIONARIO
    if conn_frete is not None:
        try:
            r = conn_frete.execute(
                """SELECT r.transportadora FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
                   WHERE n.nf = ? AND r.cancelado_em IS NULL ORDER BY r.id DESC LIMIT 1""", (nf,)).fetchone()
            if r and r[0]:
                return transporte_curto(r[0])
        except Exception:
            pass
    if pedido is not None:
        r = conn.execute("SELECT envio FROM separacao_mensagens WHERE numero = ? AND desfeito_em IS NULL "
                         "ORDER BY id DESC LIMIT 1", (int(pedido),)).fetchone()
        if r and str(r[0] or "").upper() in ("RETIRADA", "CORREIOS", NOSSO_CARRO):
            return str(r[0]).upper()
    r = conn.execute("SELECT transportadora FROM v_frete_nf WHERE numero = ?", (nf,)).fetchone()
    return transporte_curto(r[0] if r else None)


def salvar(conn, nf, dados, por="", caminho=None, sufixo=None):
    """Grava `NF 281455 - <sufixo>.ext` na pasta (02/12; antes `CANHOTO 000nnnnnn`), nunca sobrescreve, e anota quem
    enviou. Sem `sufixo`, calcula (`sufixo_canhoto`). Devolve o arquivo."""
    ext = tipo(dados or b"")
    if ext is None:
        raise ValueError("O arquivo não é uma foto JPG/PNG nem um PDF.")
    if len(dados) > MAX_MB * 1024 * 1024:
        raise ValueError(f"Arquivo maior que {MAX_MB} MB.")
    caminho = Path(caminho) if caminho else pasta()
    if not caminho.is_dir():
        raise FileNotFoundError(f"Pasta inacessível: {caminho}")
    if sufixo is None:
        try:
            from contextlib import closing
            import sqlite3
            from . import consulta
            frete = (closing(sqlite3.connect(f"file:{consulta.DB_FRETE}?mode=ro", uri=True, timeout=10))
                     if consulta.DB_FRETE.exists() else None)
            if frete is not None:
                with frete as cf:
                    sufixo = sufixo_canhoto(conn, nf, cf)
            else:
                sufixo = sufixo_canhoto(conn, nf)
        except Exception:      # sem o transporte: só "NF 281455"
            sufixo = ""
    base = nome_canhoto(nf, sufixo)
    # a versão conta para qualquer tipo: PDF e depois foto da mesma NF = _v2 (senão seriam duas "versão 1")
    destino, versao, nome = caminho / f"{base}{ext}", 2, base
    while any((caminho / f"{nome}{e}").exists() for e in TIPOS.values()):
        nome = f"{base}_v{versao}"
        destino, versao = caminho / f"{nome}{ext}", versao + 1
    with open(destino, "xb") as f:          # "x": falha se o arquivo aparecer no meio do caminho
        f.write(dados)
    _listar_bg.clear()
    conn.execute("INSERT INTO canhotos_recebidos (nf, arquivo, enviado_em, enviado_por) VALUES (?, ?, ?, ?)",
                 (int(nf), str(destino), now_iso(), por or ""))
    conn.commit()
    return destino
