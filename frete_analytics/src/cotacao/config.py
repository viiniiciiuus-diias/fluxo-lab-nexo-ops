"""Caminhos e constantes do gerador de cotação.

Qualquer caminho pode ser trocado por variável de ambiente, sem mexer no código:
    FRETE_PASTA_PEDIDOS, FRETE_TABELA_TRANSPORTADORAS, FRETE_PLANILHA_FRETES
"""
import os
import shutil
from datetime import datetime
from pathlib import Path

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[3] / "demo_dados" / "rede")

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# {ano} é trocado pelo ano atual
_MODELO_PASTA_PEDIDOS = REDE_DEMO + "/{ano}/FATURAMENTO/PEDIDOS"


def pasta_pedidos():
    return Path(os.environ.get(
        "FRETE_PASTA_PEDIDOS",
        _MODELO_PASTA_PEDIDOS.format(ano=datetime.now().year),
    ))


# XMLs da matriz já renomeados ("XML 000281234.xml"), só leitura. Usado para ler a OC do
# cliente (agendamentos, 18/11).
_MODELO_PASTA_TEMP_BKP = REDE_DEMO + "/{ano}/FATURAMENTO/TEMP BKP"


def pasta_temp_bkp():
    return Path(os.environ.get("FRETE_PASTA_TEMP_BKP", _MODELO_PASTA_TEMP_BKP.format(ano=datetime.now().year)))


# ---------------------------------------------------------------- planilhas da rede
# As planilhas oficiais ficam na pasta ITENS PARA CONSULTA da rede, que é onde
# o usuário atualiza e onde outras áreas consultam. O sistema LÊ de lá.
# A cada leitura bem-sucedida, guarda uma cópia automática em data/cache/,
# usada só se a rede estiver fora (a tela avisa). Nunca edite a cópia.
_MODELO_PASTA_CONSULTA = REDE_DEMO + "/{ano}/FATURAMENTO/ITENS PARA CONSULTA"
PASTA_CACHE = PROJECT_ROOT / "data" / "cache"


def pasta_consulta():
    return Path(_MODELO_PASTA_CONSULTA.format(ano=datetime.now().year))


def _mais_recente(pasta, padrao):
    try:
        arquivos = [p for p in Path(pasta).glob(padrao) if not p.name.startswith("~$")]
        return max(arquivos, key=lambda p: p.stat().st_mtime) if arquivos else None
    except OSError:
        return None


def _atualizar_cache(origem):
    destino = PASTA_CACHE / origem.name
    try:
        if not destino.exists() or destino.stat().st_mtime < origem.stat().st_mtime:
            PASTA_CACHE.mkdir(parents=True, exist_ok=True)
            temporario = destino.with_suffix(".tmp")
            shutil.copy2(origem, temporario)
            os.replace(temporario, destino)  # troca só quando a cópia terminou
    except OSError:
        pass  # sem cópia nova; segue lendo da rede


def localizar(padrao, variavel):
    """
    Retorna (caminho, origem). origem: 'variável de ambiente', 'rede',
    'cópia local' ou 'indisponível' (caminho None).
    """
    if os.environ.get(variavel):
        return Path(os.environ[variavel]), "variável de ambiente"
    na_rede = _mais_recente(pasta_consulta(), padrao)
    if na_rede:
        _atualizar_cache(na_rede)
        return na_rede, "rede"
    copia = _mais_recente(PASTA_CACHE, padrao)
    if copia:
        return copia, "cópia local"
    return None, "indisponível"


def _procurar_na_rede(padrao):
    """Planilha mais nova da pasta da rede, já copiada para data/cache se mudou. None se a rede não respondeu."""
    na_rede = _mais_recente(pasta_consulta(), padrao)
    if na_rede:
        _atualizar_cache(na_rede)
    return na_rede


def _procurar_bg():
    from cotacao.rede_cache import em_segundo_plano
    if not _PROCURA:
        _PROCURA.append(em_segundo_plano(validade=60, espera=5)(_procurar_na_rede))
    return _PROCURA[0]


_PROCURA = []


def localizar_para_ler(padrao, variavel):
    """15/12 (rede lenta travava as páginas): para LER, usa a cópia de data/cache quando ela é igual à da rede (mesmo nome
    e mesma data, `copy2` guarda a data). A procura na rede e a cópia nova rodam em segundo plano (cotacao/rede_cache.py);
    a página nunca espera a rede mais que alguns segundos. Origem "rede" = em dia com a rede; "cópia local" = a rede não
    respondeu (pode estar desatualizada). Para GRAVAR na planilha oficial use `localizar` (caminho da rede)."""
    if os.environ.get(variavel):
        return Path(os.environ[variavel]), "variável de ambiente"
    na_rede = _procurar_bg()(padrao)
    copia = _mais_recente(PASTA_CACHE, padrao)
    if na_rede and copia:
        try:
            if copia.name == na_rede.name and copia.stat().st_mtime >= na_rede.stat().st_mtime:
                return copia, "rede"
        except OSError:                # a rede caiu depois da procura: fica a cópia
            return copia, "cópia local"
        return na_rede, "rede"         # cópia ainda não terminou: lê da rede, como antes
    if na_rede:
        return na_rede, "rede"
    if copia:
        return copia, "cópia local"
    return None, "indisponível"


def tabela_transportadoras():
    """Estados x transportadoras e medidas das caixas (aceita espaço ou _ no nome). Só leitura."""
    return localizar_para_ler("FRETES*ESTADOS*TRANSP*.xlsx", "FRETE_TABELA_TRANSPORTADORAS")


def planilha_fretes(para_ler=False):
    """FRETES MENSAIS - <ano>.xlsx. `para_ler=True`: cópia local em dia (ver `localizar_para_ler`); sem: o caminho da rede
    (o Atualizar planilha GRAVA nele)."""
    if para_ler:
        return localizar_para_ler("FRETES MENSAIS*.xlsx", "FRETE_PLANILHA_FRETES")
    return localizar("FRETES MENSAIS*.xlsx", "FRETE_PLANILHA_FRETES")


def db_faturamento():
    """Banco do analise_faturamento (lido SÓ LEITURA pelo atualizador da planilha,
    pela view v_frete_nf, até existir a camada base_dados/acesso)."""
    if os.environ.get("FRETE_DB_FATURAMENTO"):
        return Path(os.environ["FRETE_DB_FATURAMENTO"])
    return PROJECT_ROOT.parent / "analise_faturamento" / "data" / "faturamento.db"


PASTA_BACKUPS = PROJECT_ROOT / "data" / "backups"


# Transportadoras em uso e por onde é feita a cotação.
# Para incluir ou retirar uma transportadora das sugestões, edite esta lista.
TRANSPORTADORAS_ATIVAS = {
    "KRONOS": "WhatsApp",
    "GAIVOTA": "WhatsApp",
    "MISTRAL": "WhatsApp",
    "TEX": "WhatsApp",
    "JATOBA": "site (portal)",
    # 23/11 (usuário): passou a cotar também com Rodomax (WhatsApp). A Bravex entrou junto e saiu em 25/11
    # (usuário: "pode excluir de tudo, não usarei"; nenhuma cotação tinha sido registrada com ela).
    "RODOMAX": "WhatsApp",
    # 23/11 (usuário): faltava a Rotax (já está na tabela de cores); cotação por WhatsApp.
    "ROTAX": "WhatsApp",
}

# Rastreio de cada transportadora (links passados pelo usuário em 10/11). A tela
# só mostra o link: nada é consultado automaticamente nesses sites.
RASTREIO = {
    "KRONOS": "https://rastreio.exemplo.com/orion",
    "MISTRAL": "https://rastreio.exemplo.com/ventania",
    "GAIVOTA": "https://rastreio.exemplo.com/serrana",
    "TEX": "https://rastreio.exemplo.com/trx",
    # 25/11 (usuário): Rodomax (portal do cliente), Rotax (SSW, rastreio do destinatário) e Jatoba
    "RODOMAX": "https://rastreio.exemplo.com/rodomax",
    "ROTAX": "https://rastreio.exemplo.com/araguaia",
    "JATOBA": "https://rastreio.exemplo.com/jatoba",
}

# Remetente (cabeçalho da mensagem de cotação)
REMETENTE_NOME = "NEXO OPS"
REMETENTE_CNPJ = "11.444.777/0001-61"
REMETENTE_CEP = "07661625"

# Regra do negócio: peso estimado = quantidade de caixas x 9 kg
KG_POR_CAIXA = 9
