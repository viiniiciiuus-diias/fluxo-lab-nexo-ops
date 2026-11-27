"""Relatório de validação: TEMP BKP x banco atual (somente leitura).

Antes de trocar a fonte da importação, compara:
- notas que só existem na TEMP BKP, só no banco, ou nos dois (com divergências);
- arquivos ignorados (filial, homologação), duplicados e com erro;
- totais por mês e por status: banco hoje x banco depois da importação
  (a importação é SIMULADA numa cópia do banco; o banco real não muda).

Uso: venv\\Scripts\\python.exe -m scripts.validar_temp_bkp
Saída: output/validacao_temp_bkp_<data>.xlsx + resumo no terminal.
"""

import os
import shutil
import sqlite3
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.utils.paths import DATA_DIR, DB_PATH, OUTPUT_DIR, pasta_temp_bkp
from scripts import importar_incremental as imp
from scripts.exportar_excel import ArquivoAberto, salvar_tabelas
from scripts.processar_xml import parse_xml_bytes


def ler_pasta(pasta):
    linhas = []
    for nome, tamanho, mtime_ns, caminho in imp.listar_xmls(pasta):
        base = {"arquivo": nome, "modificado": datetime.fromtimestamp(mtime_ns / 1e9)}
        try:
            p = parse_xml_bytes(caminho.read_bytes(), nome)
        except Exception as exc:
            linhas.append({**base, "tipo": "erro", "erro": f"{type(exc).__name__}: {exc}"})
            continue
        if p["kind"] == "nfe":
            n = p["nota"]
            linhas.append({**base, "tipo": "nfe", "chave_nfe": n["chave_nfe"], "numero": int(n["numero"] or 0),
                           "data": n["data"], "cnpj_emitente": n["cnpj_emitente"], "tp_amb": n["tp_amb"],
                           "cstat": n["cstat"], "valor_total": n["valor_total"],
                           "destinatario": n["destinatario"], "motivo_ignorar": imp._filtrar_nfe(p) or ""})
        else:
            linhas.append({**base, "tipo": p["kind"], "chave_nfe": p.get("chave_nfe", "")})
    return pd.DataFrame(linhas)


def ler_banco(caminho):
    conn = sqlite3.connect(f"file:{Path(caminho).as_posix()}?mode=ro", uri=True)
    try:
        return pd.read_sql_query(
            "SELECT chave_nfe, CAST(numero AS INTEGER) AS numero, data, status, valor_total, "
            "cnpj_emitente, arquivo FROM notas", conn)
    finally:
        conn.close()


def _mes(serie):
    return serie.astype("string").str.slice(0, 7)


def totais_por_mes(notas):
    n = notas.assign(mes=_mes(notas["data"]))
    tabela = n.pivot_table(index="mes", columns="status", values="valor_total",
                           aggfunc=["count", "sum"], fill_value=0)
    tabela.columns = [f"{'qtd' if a == 'count' else 'valor'} {b.lower()}" for a, b in tabela.columns]
    return tabela


def main():
    pasta = pasta_temp_bkp()
    print(f"Lendo {pasta} (somente leitura)...")
    bkp = ler_pasta(pasta)
    banco = ler_banco(DB_PATH)
    print(f"  {len(bkp)} XMLs na TEMP BKP; {len(banco)} notas no banco")

    nfe = bkp[bkp["tipo"] == "nfe"].copy()
    validas = nfe[nfe["motivo_ignorar"] == ""]
    ignoradas = nfe[nfe["motivo_ignorar"] != ""]
    erros = bkp[bkp["tipo"] == "erro"]
    outros = bkp[~bkp["tipo"].isin(["nfe", "erro"])]

    dup = validas[validas.duplicated("chave_nfe", keep=False)].sort_values(["chave_nfe", "arquivo"])
    unicas = validas.drop_duplicates("chave_nfe")

    banco_matriz = banco[banco["cnpj_emitente"].isin(imp.CNPJS_IMPORTAR)]
    chaves_bkp, chaves_banco = set(unicas["chave_nfe"]), set(banco_matriz["chave_nfe"])

    so_bkp = unicas[~unicas["chave_nfe"].isin(chaves_banco)].sort_values("numero")
    so_banco = banco_matriz[~banco_matriz["chave_nfe"].isin(chaves_bkp)].sort_values("numero")
    ambos = unicas.merge(banco_matriz, on="chave_nfe", suffixes=("_bkp", "_banco"))
    ambos["dif_valor"] = (ambos["valor_total_bkp"] - ambos["valor_total_banco"]).round(2)
    divergentes = ambos[(ambos["dif_valor"] != 0) | (ambos["data_bkp"] != ambos["data_banco"])
                        | (ambos["numero_bkp"] != ambos["numero_banco"])]
    canceladas_no_banco = ambos[ambos["status"] == "CANCELADA"]

    # Por mês: onde estão as notas de cada lado
    meses = pd.DataFrame({
        "TEMP BKP (matriz, produção)": unicas.groupby(_mes(unicas["data"])).size(),
        "banco (matriz)": banco_matriz.groupby(_mes(banco_matriz["data"])).size(),
        "só TEMP BKP": so_bkp.groupby(_mes(so_bkp["data"])).size(),
        "só banco": so_banco.groupby(_mes(so_banco["data"])).size(),
    }).fillna(0).astype(int)
    meses.index.name = "mes"

    print("Simulando a importação numa cópia do banco...")
    sim = imp.simular(acionado_por="validação", manter_copia=True)
    copia = Path(sim["copia_simulacao"])
    depois = ler_banco(copia)
    shutil.rmtree(copia.parent, ignore_errors=True)

    antes_mes = totais_por_mes(banco).add_suffix(" (hoje)")
    depois_mes = totais_por_mes(depois).add_suffix(" (depois)")
    comparativo = antes_mes.join(depois_mes, how="outer").fillna(0)
    comparativo = comparativo[sorted(comparativo.columns)]
    comparativo.index.name = "mes"

    status = pd.DataFrame({
        "hoje": banco.groupby("status")["valor_total"].agg(["count", "sum"]).stack(),
        "depois": depois.groupby("status")["valor_total"].agg(["count", "sum"]).stack(),
    }).fillna(0)
    status.index = [f"{a} - {'qtd' if b == 'count' else 'valor vNF'}" for a, b in status.index]
    status.index.name = "status"

    resumo = pd.DataFrame([
        ("XMLs na TEMP BKP", len(bkp)),
        ("NF-e da matriz (produção) — chaves únicas", len(unicas)),
        ("Arquivos com a mesma chave (duplicados)", len(dup)),
        ("NF-e ignoradas (filial / homologação)", len(ignoradas)),
        ("Outros XMLs (eventos, inutilizações)", len(outros)),
        ("XMLs com erro de leitura", len(erros)),
        ("Notas da matriz no banco", len(banco_matriz)),
        ("Nos dois lados", len(ambos)),
        ("  ...com valor/data/número divergente", len(divergentes)),
        ("  ...canceladas no banco (continuam canceladas)", len(canceladas_no_banco)),
        ("Só na TEMP BKP (serão importadas)", len(so_bkp)),
        ("Só no banco (não estão na TEMP BKP)", len(so_banco)),
        ("Simulação: notas novas", sim.get("notas_novas")),
        ("Simulação: erros", sim.get("erros")),
        ("Simulação: situação", sim.get("situacao")),
    ], columns=["item", "valor"])
    resumo["valor"] = resumo["valor"].astype(str)

    print("\n=== RESUMO ===")
    for item, valor in resumo.itertuples(index=False):
        print(f"{item:55s} {valor}")
    print("\n=== NOTAS POR MÊS ===")
    print(meses.to_string())
    print("\n=== STATUS: HOJE x DEPOIS DA IMPORTAÇÃO ===")
    print(status.round(2).to_string())

    abas = {
        "Resumo": resumo,
        "PorMes": meses.reset_index(),
        "TotaisMesStatus": comparativo.reset_index(),
        "Status": status.reset_index(),
        "SoTempBkp": so_bkp[["numero", "data", "chave_nfe", "valor_total", "destinatario", "arquivo", "modificado"]],
        "SoBanco": so_banco[["numero", "data", "chave_nfe", "status", "valor_total", "arquivo"]],
        "Divergentes": divergentes,
        "Duplicados": dup[["chave_nfe", "numero", "arquivo", "modificado", "valor_total"]],
        "Ignorados": ignoradas[["numero", "data", "cnpj_emitente", "tp_amb", "motivo_ignorar", "arquivo"]],
        "Erros": erros.reindex(columns=["arquivo", "erro", "modificado"]),
    }
    for nome in ("SoTempBkp", "SoBanco", "Divergentes"):
        df = abas[nome]
        for col in [c for c in df.columns if c.startswith("data")]:
            df[col] = pd.to_datetime(df[col].astype("string").str.slice(0, 19), errors="coerce")
    destino = OUTPUT_DIR / f"validacao_temp_bkp_{datetime.now():%Y%m%d_%H%M}.xlsx"
    try:
        salvar_tabelas(destino, abas)
        print(f"\nRelatório: {destino}")
    except ArquivoAberto as exc:
        print(f"\nRelatório não gravado: {exc}")


if __name__ == "__main__":
    main()
