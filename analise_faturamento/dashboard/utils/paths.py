import os
import shutil
from datetime import datetime
from pathlib import Path

# Portfólio: as pastas da rede da empresa viraram pastas locais em demo_dados/rede (DEMO_REDE troca o lugar).
REDE_DEMO = os.environ.get("DEMO_REDE") or str(Path(__file__).resolve().parents[3] / "demo_dados" / "rede")


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = PROJECT_ROOT / "output"
# FATURAMENTO_DB / FATURAMENTO_EXCEL permitem rodar tudo numa CÓPIA do banco
# (testes e validação) sem tocar no banco de produção.
DB_PATH = Path(os.environ.get("FATURAMENTO_DB") or DATA_DIR / "faturamento.db")
EXCEL_PATH = Path(os.environ.get("FATURAMENTO_EXCEL") or OUTPUT_DIR / "faturamento_completo.xlsx")
BACKUP_DIR = DATA_DIR / "backups"
LOG_DIR = PROJECT_ROOT / "logs"

# Fontes da importação incremental (todas SOMENTE LEITURA: nada é movido,
# renomeado ou apagado). TEMP BKP recebe os XMLs da matriz copiados pelo
# renomeador_notas dos dois computadores. data\ continua como fonte para
# arquivos baixados à mão (cancelamentos e inutilizações, até a Etapa 3).
MODELO_PASTA_TEMP_BKP = REDE_DEMO + "/{ano}/FATURAMENTO/TEMP BKP"


def pasta_temp_bkp(ano=None):
    if os.environ.get("FATURAMENTO_TEMP_BKP"):
        return Path(os.environ["FATURAMENTO_TEMP_BKP"])
    return Path(MODELO_PASTA_TEMP_BKP.format(ano=ano or datetime.now().year))


# PDFs de pedido (renomeados pelo renomeador_notas para pedido_<n>.pdf) e
# boletos (<RAZÃO> NF <n> <parcelas>B.pdf). Só leitura.
MODELO_PASTA_PEDIDOS = REDE_DEMO + "/{ano}/FATURAMENTO/PEDIDOS"
MODELO_PASTA_BOLETOS = REDE_DEMO + "/{ano}/CONTAS A RECEBER/BOLETOS"


# XMLs de cancelamento e inutilização baixados em lote pelo usuário toda manhã
# (pasta criada em 05/11/2026). Só leitura.
MODELO_PASTA_CANCELADAS_INUTILIZADAS = (
    REDE_DEMO + "/{ano}/FATURAMENTO/XML CANCELADAS E INUTILIZADAS"
)


def pasta_canceladas_inutilizadas(ano=None):
    if os.environ.get("FATURAMENTO_CANC_INUT"):
        return Path(os.environ["FATURAMENTO_CANC_INUT"])
    return Path(MODELO_PASTA_CANCELADAS_INUTILIZADAS.format(ano=ano or datetime.now().year))


MODELO_PASTA_CCE = REDE_DEMO + "/{ano}/FATURAMENTO/CARTA DE CORREÇÃO"


def pasta_cce(ano=None):
    """PDFs das cartas de correção (CCE 000281234.pdf). Só leitura."""
    if os.environ.get("FATURAMENTO_CCE"):
        return Path(os.environ["FATURAMENTO_CCE"])
    return Path(MODELO_PASTA_CCE.format(ano=ano or datetime.now().year))


MODELO_PASTA_CNAB = REDE_DEMO + "/{ano}/CONTAS A RECEBER/ARQUIVOS CNAB"


def pasta_cnab(ano=None):
    """Arquivos de remessa CNAB (Banco, 000159.txt...). Só leitura."""
    if os.environ.get("FATURAMENTO_CNAB"):
        return Path(os.environ["FATURAMENTO_CNAB"])
    return Path(MODELO_PASTA_CNAB.format(ano=ano or datetime.now().year))


# Painel financeiro (02/12): planilhas do financeiro, SÓ LEITURA (o painel nunca grava nelas). CONTAS A RECEBER tem
# TÍTULOS LIQUIDADOS, Entradas a vista BANCO e Pagamentos Via Link; COBRANÇA DIÁRIA tem um arquivo por mês.
MODELO_PASTA_CONTAS_RECEBER = REDE_DEMO + "/{ano}/CONTAS A RECEBER"
MODELO_PASTA_COBRANCA = REDE_DEMO + "/{ano}/COBRANÇA/COBRANÇA DIÁRIA"


def pasta_contas_receber(ano=None):
    if os.environ.get("FATURAMENTO_CONTAS_RECEBER"):
        return Path(os.environ["FATURAMENTO_CONTAS_RECEBER"])
    return Path(MODELO_PASTA_CONTAS_RECEBER.format(ano=ano or datetime.now().year))


def pasta_cobranca(ano=None):
    if os.environ.get("FATURAMENTO_COBRANCA"):
        return Path(os.environ["FATURAMENTO_COBRANCA"])
    return Path(MODELO_PASTA_COBRANCA.format(ano=ano or datetime.now().year))


def pasta_pedidos(ano=None):
    if os.environ.get("FATURAMENTO_PEDIDOS"):
        return Path(os.environ["FATURAMENTO_PEDIDOS"])
    return Path(MODELO_PASTA_PEDIDOS.format(ano=ano or datetime.now().year))


def pasta_boletos(ano=None):
    if os.environ.get("FATURAMENTO_BOLETOS"):
        return Path(os.environ["FATURAMENTO_BOLETOS"])
    return Path(MODELO_PASTA_BOLETOS.format(ano=ano or datetime.now().year))

# Planilha FRETES MENSAIS: a oficial fica na pasta ITENS PARA CONSULTA da rede
# (é onde o faturamento atualiza e outras áreas consultam). O dashboard LÊ de
# lá e guarda uma cópia automática em data/cache/, usada só se a rede cair.
# Nunca edite a cópia. Pode ser trocada pela variável FRETE_PLANILHA_FRETES.
MODELO_PASTA_CONSULTA = REDE_DEMO + "/{ano}/FATURAMENTO/ITENS PARA CONSULTA"
PASTA_CACHE = DATA_DIR / "cache"
PADRAO_PLANILHA_FRETES = "FRETES MENSAIS*.xlsx"


def ensure_project_dirs():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def _mais_recente(pasta, padrao):
    try:
        arquivos = [p for p in Path(pasta).glob(padrao) if not p.name.startswith("~$")]
        return max(arquivos, key=lambda p: p.stat().st_mtime) if arquivos else None
    except OSError:
        return None


def localizar_planilha_fretes():
    """Retorna (caminho, origem): 'variável de ambiente', 'rede', 'cópia local' ou (None, 'indisponível')."""
    if os.environ.get("FRETE_PLANILHA_FRETES"):
        return Path(os.environ["FRETE_PLANILHA_FRETES"]), "variável de ambiente"
    pasta = MODELO_PASTA_CONSULTA.format(ano=datetime.now().year)
    na_rede = _mais_recente(pasta, PADRAO_PLANILHA_FRETES)
    if na_rede:
        destino = PASTA_CACHE / na_rede.name
        try:
            if not destino.exists() or destino.stat().st_mtime < na_rede.stat().st_mtime:
                PASTA_CACHE.mkdir(parents=True, exist_ok=True)
                temporario = destino.with_suffix(".tmp")
                shutil.copy2(na_rede, temporario)
                os.replace(temporario, destino)
        except OSError:
            pass
        return na_rede, "rede"
    copia = _mais_recente(PASTA_CACHE, PADRAO_PLANILHA_FRETES)
    if copia:
        return copia, "cópia local"
    return None, "indisponível"
