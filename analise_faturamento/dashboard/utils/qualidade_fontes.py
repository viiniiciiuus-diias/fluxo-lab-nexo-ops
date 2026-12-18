"""Qualidade de clientes: lê as fontes reais (planilhas do financeiro e faturamento.db, SÓ LEITURA), treina/valida o
modelo quando preciso e devolve o cálculo do dia. Sem Streamlit: roda na importação automática e no botão da página.

O modelo é treinado no máximo uma vez por semana (`DIAS_RETREINO`) e guardado em `data/qualidade_modelo.json` (pesos +
todas as métricas da validação). A página só LÊ o JSON e as fotos: abrir a página nunca treina nada.
"""
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import consulta, financeiro as F, qualidade_clientes as Q, saude, separacao as S
from .paths import DATA_DIR, DB_PATH, PROJECT_ROOT

DIAS_RETREINO = 7


def caminho_modelo():
    return Path(os.environ.get("FATURAMENTO_QUALIDADE_MODELO") or (DATA_DIR / "qualidade_modelo.json"))


def ler_modelo():
    c = caminho_modelo()
    if not c.exists():
        return None
    try:
        return json.loads(c.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def gravar_modelo(modelo):
    """Grava o JSON novo sem perder o anterior (o anterior vira .anterior.json)."""
    c = caminho_modelo()
    if c.exists():
        c.replace(c.with_suffix(".anterior.json"))
    tmp = c.with_suffix(".tmp")
    tmp.write_text(json.dumps(modelo, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(c)


def precisa_treinar(modelo, hoje):
    if not modelo or modelo.get("versao") != Q.VERSAO:
        return True
    try:
        return (hoje - date.fromisoformat(modelo["treinado_em"])).days >= DIAS_RETREINO
    except (KeyError, ValueError):
        return True


def _conectar_ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def vendas(conn):
    """NFs de venda autorizadas da matriz (com item VENDA), sem recusas ativas: numero, data, valor (vNF), documento."""
    df = pd.read_sql_query(
        """SELECT CAST(n.numero AS INTEGER) AS numero, substr(n.data, 1, 10) AS data, n.valor_total AS valor,
                  COALESCE(n.documento_destinatario, '') AS documento, n.destinatario
           FROM notas n
           WHERE n.status = 'AUTORIZADA' AND substr(n.chave_nfe, 7, 14) = ?
             AND EXISTS (SELECT 1 FROM itens i WHERE i.nota_id = n.id AND i.tipo_operacao = 'VENDA')""",
        conn, params=(consulta.CNPJ_MATRIZ,))
    recusadas = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'devolucoes_sem_xml'").fetchone():
        recusadas = {int(r[0]) for r in conn.execute(
            "SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL")}
    df = df[~df["numero"].isin(recusadas)].copy()
    df["data"] = [F.para_data_iso(d) for d in df["data"]]
    df["cli"] = ["RAIZ:" + r if (r := F.raiz_documento(d)) else None for d in df["documento"]]
    return df[df["cli"].notna()]


def operacional(conn, doc_por_nf, hoje):
    """{cli: {"recusas": n, "trocas": n}} nos últimos 12 meses (informativo: a causa não é registrada)."""
    desde = (hoje - timedelta(days=365)).isoformat()
    out = {}

    def soma(nf, chave):
        r = F.raiz_documento(doc_por_nf.get(int(nf)))
        if r:
            out.setdefault("RAIZ:" + r, {"recusas": 0, "trocas": 0})[chave] += 1
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'devolucoes_sem_xml'").fetchone():
        for (nf,) in conn.execute("SELECT nf_venda FROM devolucoes_sem_xml WHERE desfeita_em IS NULL "
                                  "AND registrada_em >= ?", (desde,)):
            soma(nf, "recusas")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'notas_troca'").fetchone():
        for (nf,) in conn.execute("SELECT nf_original FROM notas_troca WHERE desfeito_em IS NULL "
                                  "AND marcado_em >= ?", (desde,)):
            if nf is not None:
                soma(nf, "trocas")
    return out


def ler_planilhas():
    """(liquidados, cobranca, protestados, fontes) como na página Financeiro (lista de atrasos mais atualizada)."""
    fontes = {}
    cam, origem, mod, nome = F.localizar_cobranca()
    fontes["COBRANÇA DIÁRIA"] = [nome, origem, f"{mod}" if mod else None]
    data_aba, cob_dia = F.ler_cobranca(str(cam), nome) if cam else (None, pd.DataFrame(columns=F.COLS_COBRANCA))
    c, o, m, n = F.localizar_protestados()
    fontes["VENCIDOS E PROTESTADOS"] = [n, o, f"{m}" if m else None]
    if c:
        ativo, protestados = F.ler_banco_ativo(str(c)), F.ler_protestados(str(c))
    else:
        ativo = protestados = pd.DataFrame(columns=F.COLS_COBRANCA)
    _, _, cobranca = F.escolher_lista([(nome, data_aba, cob_dia), (n, m.date() if m else None, ativo)])
    c, o, m, n = F.localizar_contas_receber("T*TULOS LIQUIDADOS*.xlsx")
    fontes["TÍTULOS LIQUIDADOS"] = [n, o, f"{m}" if m else None]
    liquidados = F.ler_liquidados(str(c)) if c else pd.DataFrame(columns=F.COLS_LIQUIDADOS)
    return liquidados, cobranca, protestados, fontes


def calcular_hoje(hoje=None, treinar=None):
    """(DataFrame do dia, info). treinar: None = só se o modelo tiver mais de DIAS_RETREINO dias; True = sempre."""
    hoje = hoje or date.today()
    liquidados, cobranca, protestados, fontes = ler_planilhas()
    with _conectar_ro() as conn:
        notas = F.notas_da_matriz(conn, consulta.CNPJ_MATRIZ)
        doc_por_nf = notas.drop_duplicates("numero").set_index("numero")["documento_destinatario"].to_dict()
        nomes = {}
        for d, nome in zip(notas["documento_destinatario"], notas["destinatario"]):
            r = F.raiz_documento(d)
            if r:
                nomes["RAIZ:" + r] = nome          # o mais recente fica (notas em ordem de leitura)
        vinc, _ = consulta.vinculos(conn)
        codigos = saude.ler_condicoes_sem_boleto(PROJECT_ROOT / "config" / "condicoes_sem_boleto.txt")
        cond_nfs = F.condicoes_das_nfs(conn, codigos, vinc)
        duplicatas = F.duplicatas_do_banco(conn, consulta.CNPJ_MATRIZ)
        quadro = S.quadro(conn)
        com = vendas(conn)
        op = operacional(conn, doc_por_nf, hoje)
    nome_raiz = Q.mapa_nome_raiz(notas)
    pg = Q.pagos(liquidados, doc_por_nf, nome_raiz)
    for cli, nome in zip(pg["cli"], pg["cliente"]):
        nomes.setdefault(cli, F.texto_limpo(nome))
    modelo = ler_modelo()
    if treinar or (treinar is None and precisa_treinar(modelo, hoje)):
        modelo = Q.treinar(pg, hoje)
        gravar_modelo(modelo)
    atr = F.atrasos(cobranca, hoje, notas)
    jur = F.juridico(protestados, hoje, notas)
    av = F.boletos_a_vencer(duplicatas, liquidados, cond_nfs, hoje)
    abertos_ped = quadro[~quadro["situacao"].isin([S.FATURADO, S.ENCERRADO])] if not quadro.empty else quadro
    ab = Q.abertos(atr, jur, av, abertos_ped, doc_por_nf, hoje, nome_raiz)
    for k in ("vencidos", "juridico"):
        for cli, nome in zip(ab[k].get("cli", []), ab[k].get("cliente", [])):
            nomes.setdefault(cli, F.texto_limpo(nome))
    df = Q.calcular(pg, ab, com, op, modelo, nomes, hoje)
    em_uso = [a for a in ("atraso_7", "atraso_15") if Q.modelo_valido(modelo, a)]
    info = {"versao": Q.VERSAO, "modelo_em_uso": em_uso, "fontes": fontes, "modelo": modelo,
            "pagos": int(len(pg)), "calculado_em": datetime.now().isoformat(timespec="seconds")}
    return df, info
