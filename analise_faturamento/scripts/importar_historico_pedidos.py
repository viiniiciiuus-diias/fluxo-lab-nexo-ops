"""Carrega pedidos antigos (mensagens de liberação exportadas do grupo) na lista do histórico (16/12).

Sem --gravar só mostra o que faria (DRY_RUN). Com --gravar: backup do banco, depois grava em `pedidos_historico`
só o que ainda não tem PDF na pasta PEDIDOS, não está na fila do dia e não foi carregado antes. O texto do
arquivo não é gravado nem vai para o log: só número e tipo de cada pedido.

    venv\\Scripts\\python.exe -m scripts.importar_historico_pedidos --arquivo "C:\\...\\pedidos_filtrados.txt"
    venv\\Scripts\\python.exe -m scripts.importar_historico_pedidos --arquivo "..." --gravar
"""

import argparse
import collections
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils import fila_pedidos as fila  # noqa: E402
from dashboard.utils import pedidos_historico as ph  # noqa: E402
from dashboard.utils.db import DB_PATH, backup_banco, get_connection  # noqa: E402
from dashboard.utils.paths import pasta_pedidos  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arquivo", required=True, help="texto exportado do grupo")
    ap.add_argument("--gravar", action="store_true", help="grava (sem isso só simula)")
    ap.add_argument("--origem", default=f"exportação do grupo {date.today():%d/%m/%Y}")
    args = ap.parse_args(argv)

    pedidos = fila.extrair_pedidos(Path(args.arquivo).read_text(encoding="utf-8"))
    nomes = fila.listar_pasta(pasta_pedidos())
    if nomes is None:
        print("A pasta PEDIDOS não respondeu: nada feito.")
        return 1
    print(f"Pedidos no arquivo: {len(pedidos)} ({dict(collections.Counter(p['tipo_envio'] for p in pedidos))})")
    if args.gravar:
        print(f"Backup: {backup_banco('antes_pedidos_historico')}")
        with closing(get_connection()) as conn:
            r = ph.carregar(conn, pedidos, nomes, args.origem)
            res = ph.resumo(conn, nomes)
    else:                       # simulação numa cópia em memória: o banco real não é tocado
        with closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(":memory:")) as conn:
            src.backup(conn)
            r = ph.carregar(conn, pedidos, nomes, args.origem)
            res = ph.resumo(conn, nomes)
        print("SIMULAÇÃO (nada gravado; use --gravar)")
    print(f"Novos no histórico: {len(r['novos'])} | já com PDF: {len(r['com_pdf'])} | já na fila do dia: "
          f"{len(r['na_fila'])} | já no histórico: {len(r['ja_no_historico'])} | influencer: {len(r['influencer'])}")
    print(f"Histórico: {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
