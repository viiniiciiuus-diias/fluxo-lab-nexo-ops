"""Preenche os campos novos das notas que já estavam no banco, relendo o XML.

- v2: forma de pagamento, parcelas e primeiro vencimento;
- v5: CEP do destinatário e frete (CIF/FOB, volumes, espécie, pesos, CNPJ da
  transportadora);
- v17: parcelas da cobrança (tabela duplicatas: nº, vencimento, valor);
- v18: código do produto e EAN de cada item (página Produtos).
Notas novas já chegam com esses campos; as antigas ficam vazias até este
script reler o XML de cada uma. Só campos vazios são
preenchidos (nada é sobrescrito). O arquivo de cada nota vem de
`documentos_importados` (a importação incremental já registrou onde está).

    venv\\Scripts\\python.exe -m scripts.completar_pagamento --simular
    venv\\Scripts\\python.exe -m scripts.completar_pagamento
"""

import argparse
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils.db import backup_banco, get_connection, migrar_schema
from dashboard.utils.paths import DB_PATH
from scripts.importar_incremental import fontes_padrao
from scripts.processar_xml import completar_campos, parse_xml_bytes


def completar(db_path=None, fontes=None):
    """Retorna {'pendentes', 'preenchidas', 'sem_arquivo', 'erros'}."""
    fontes = dict(fontes if fontes is not None else fontes_padrao())
    conn = get_connection(db_path)
    resultado = {"pendentes": 0, "preenchidas": 0, "sem_arquivo": 0, "erros": []}
    try:
        # v17 (02/12): nota com parcelas e sem as duplicatas gravadas também é relida
        tem_dup = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'duplicatas'").fetchone()
        sem_dup = ("OR (n.qtd_parcelas > 0 AND NOT EXISTS (SELECT 1 FROM duplicatas x WHERE x.nota_id = n.id))"
                   if tem_dup else "")
        # v18 (09/12): itens sem o código do produto
        tem_cod = any(r[1] == "codigo" for r in conn.execute("PRAGMA table_info(itens)"))
        sem_cod = ("OR EXISTS (SELECT 1 FROM itens x WHERE x.nota_id = n.id AND x.codigo IS NULL)" if tem_cod else "")
        pendentes = conn.execute(
            f"""
            SELECT n.chave_nfe,
                   (SELECT group_concat(d.fonte || '|' || d.nome, '\n') FROM documentos_importados d
                     WHERE d.chave = n.chave_nfe AND d.tipo = 'nfe') AS arquivos
            FROM notas n
            WHERE n.qtd_parcelas IS NULL OR n.cep_dest IS NULL
               OR EXISTS (SELECT 1 FROM transportes t WHERE t.nota_id = n.id AND t.mod_frete IS NULL)
               {sem_dup} {sem_cod}
            """
        ).fetchall()
        resultado["pendentes"] = len(pendentes)
        conn.execute("BEGIN")
        for linha in pendentes:
            candidatos = [a.split("|", 1) for a in (linha["arquivos"] or "").splitlines()]
            caminhos = [Path(fontes[f]) / nome for f, nome in candidatos if f in fontes]
            caminho = next((c for c in caminhos if c.exists()), None)
            if caminho is None:
                resultado["sem_arquivo"] += 1
                continue
            try:
                parsed = parse_xml_bytes(caminho.read_bytes(), caminho.name)
                if parsed["kind"] != "nfe" or parsed["nota"]["chave_nfe"] != linha["chave_nfe"]:
                    raise ValueError("o arquivo não é a NF-e esperada")
                resultado["preenchidas"] += 1 if completar_campos(conn, parsed) else 0
            except Exception as exc:
                resultado["erros"].append(f"{caminho.name}: {type(exc).__name__}: {exc}")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return resultado


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--simular", action="store_true", help="roda numa cópia do banco")
    args = parser.parse_args(argv)

    if args.simular:
        pasta = Path(tempfile.mkdtemp(prefix="simulacao_pagamento_"))
        alvo = pasta / "copia.db"
        src = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, timeout=30)
        dst = sqlite3.connect(alvo)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        migrar_schema(alvo, fazer_backup=False)
    else:
        alvo = DB_PATH
        print(f"backup: {backup_banco('antes_completar_pagamento')}")
        migrar_schema(alvo)

    try:
        r = completar(alvo)
        print("SIMULAÇÃO (banco real não alterado)" if args.simular else "GRAVADO")
        for chave in ("pendentes", "preenchidas", "sem_arquivo"):
            print(f"  {chave}: {r[chave]}")
        print(f"  erros: {len(r['erros'])}")
        for erro in r["erros"][:20]:
            print(f"    {erro}")
        if args.simular:
            with get_connection(alvo) as conn:
                for linha in conn.execute(
                    "SELECT COALESCE(forma_pagamento, '(vazio)') f, qtd_parcelas > 0 p, COUNT(*) n "
                    "FROM notas GROUP BY 1, 2 ORDER BY 3 DESC"
                ):
                    print(f"  tPag {linha['f']}, com parcelas={linha['p']}: {linha['n']}")
                for linha in conn.execute(
                    "SELECT COALESCE(mod_frete, '(vazio)') m, COUNT(*) n, SUM(qtd_volumes IS NOT NULL) v, "
                    "SUM(cnpj IS NOT NULL) c FROM transportes GROUP BY 1 ORDER BY 2 DESC"
                ):
                    print(f"  modFrete {linha['m']}: {linha['n']} notas, {linha['v']} com volumes, "
                          f"{linha['c']} com CNPJ da transportadora")
                print("  notas com CEP:", conn.execute("SELECT COUNT(*) FROM notas WHERE cep_dest IS NOT NULL").fetchone()[0])
    finally:
        if args.simular:
            shutil.rmtree(pasta, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
