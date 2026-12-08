"""Leva o arquivo do banco (títulos baixados/liquidados) para a planilha TÍTULOS LIQUIDADOS e move o arquivo para
PROCESSADOS. Regras em dashboard/utils/liquidados_banco.py.

Uso:
    venv\\Scripts\\python.exe -m scripts.liquidados_banco              (grava)
    venv\\Scripts\\python.exe -m scripts.liquidados_banco --simular    (DRY_RUN: mostra, não grava nem move)
    ... --pasta <CONTAS A RECEBER de teste>

Roda sozinho a cada 5 min junto com a importação (scripts/importar_incremental.py, origem "agendador").
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils import financeiro_db as FDB  # noqa: E402
from dashboard.utils import liquidados_banco as LB  # noqa: E402
from dashboard.utils.paths import BACKUP_DIR, LOG_DIR, pasta_contas_receber  # noqa: E402

PASTA_BACKUP = BACKUP_DIR / "planilhas_financeiro"
LOG = LOG_DIR / "liquidados_banco.log"


def _log(texto):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}\n")
    except OSError:
        pass


def executar(pasta=None, simular=False, esperar=True, conn=None):
    pasta = Path(pasta) if pasta else pasta_contas_receber()
    fechar = conn is None
    conn = conn or FDB.conectar()
    try:
        return LB.processar(pasta, conn, PASTA_BACKUP, simular=simular, log=_log if not simular else print,
                            esperar=esperar)
    finally:
        if fechar:
            conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Arquivo do banco -> TÍTULOS LIQUIDADOS")
    ap.add_argument("--simular", action="store_true", help="DRY_RUN: não grava a planilha nem move o arquivo")
    ap.add_argument("--pasta", help="pasta CONTAS A RECEBER (padrão: a do ano na rede)")
    a = ap.parse_args(argv)
    res = executar(a.pasta, simular=a.simular)
    print("SIMULAÇÃO (nada gravado nem movido)" if a.simular else "LIQUIDADOS DO BANCO")
    if not res:
        print("  nenhum arquivo do banco na pasta")
    for r in res:
        print(f"  {r['arquivo']}: {r['situacao']} - {r['mensagem']}")
    return 1 if any(r["situacao"] == "erro" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
