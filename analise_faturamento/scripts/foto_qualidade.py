"""Foto diária da qualidade de clientes, fora da importação (16/12, usuário: "Sim, separar").

A importação automática (de 5 em 5 min) só confere `qualidade_db.precisa_foto()` e sobe este script em segundo plano,
sem janela, e segue o seu trabalho. Aqui: lê as planilhas do financeiro e o banco (só leitura), calcula e grava a foto do
dia em `data/qualidade_clientes.db` (uma vez por dia útil, a partir das 10h, um cálculo por vez pela trava). O resultado
vai para `logs/importacao.log` com a chave "qualidade_clientes", como antes.

Uso manual: `python -m scripts.foto_qualidade` (mesmas regras; não grava de novo se a foto do dia já existe).
"""
import json
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from dashboard.utils import qualidade_db as QD  # noqa: E402

from dashboard.utils.paths import LOG_DIR  # noqa: E402

LOG = LOG_DIR / "importacao.log"


def _log(valor):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"em": datetime.now().isoformat(timespec="seconds"), "qualidade_clientes": valor},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def main():
    try:
        clientes = QD.registrar_do_dia(origem="agendador")
    except Exception as exc:  # noqa: BLE001
        _log(f"{type(exc).__name__}: {exc}")
        return 1
    if clientes:
        _log(clientes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
