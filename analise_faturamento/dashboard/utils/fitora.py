"""Cálculos do painel Fitora (filial 0002), a partir de data/fitora.db.

O banco é preenchido por `scripts/ler_danfe_fitora.py` (DANFEs em PDF da pasta
NOTAS FITORA). Mesma definição de faturamento da matriz (09/11): valor
COBRADO = valor total das notas de venda menos os itens bonificados que vêm
dentro delas.

Classificação da nota pelos CFOPs dos itens:
- venda: algum item 5101/5102/5405/6101/6102/6108/6403/6405 (510x, 610x, 540x, 640x);
- bonificação: itens 5910/6910 e nenhum de venda;
- transferência: itens 5151/5152/6151/6152 e nenhum de venda (03/12; não é faturamento);
- outros: o resto.
Influencer: "INFLUENCER" nas informações complementares (ex.: "FITORA
MARKETING - <NOME> INFLUENCER"), visto em 47 notas no levantamento de 10/11.

Classificação à mão (24/11, usuário): nota cujo destinatário não é a RFL (raiz
41555666, o cliente das lojas) pode ser marcada como influencer, marketing ou
cliente. Fica na tabela `classificacao_notas` do fitora.db (vale a última;
desfazer marca `desfeito_em`). Influencer à mão usa o nome do destinatário.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from .db import now_iso
from .paths import DATA_DIR

DB_FITORA = Path(DATA_DIR) / "fitora.db"
PREFIXOS_VENDA = ("510", "610", "540", "640")
CFOPS_BONIFICACAO = ("5910", "6910")
RFL_RAIZ = "41555666"
# 24/11 (usuário, depois): "não precisamos distinguir marketing de influencer": uma classe só. O que já foi
# gravado como "influencer" ou "marketing" é lido como MKT.
MKT = "marketing/influencer"
# 03/12 (usuário, edição dele na produção): classe "transferencia" (ex.: NF 34600, CFOP 5151, transferência de produção
# para a Nexo Ops). Transferência não é venda: não entra no faturamento nem conta como cliente.
TRANSF = "transferencia"
CLASSES = {MKT: "Marketing/Influencer", "cliente": "Cliente", TRANSF: "Transferencia"}
# CFOP de transferência entre estabelecimentos da mesma empresa: nota só com eles já vem marcada como transferência
CFOPS_TRANSF = ("5151", "5152", "6151", "6152")
_ANTIGAS = {"influencer": MKT, "marketing": MKT}
A_CLASSIFICAR = "a classificar"

_TABELA_CLASSES = """CREATE TABLE IF NOT EXISTS classificacao_notas (
    id INTEGER PRIMARY KEY,
    chave TEXT NOT NULL,
    numero INTEGER,
    classe TEXT NOT NULL,
    marcado_em TEXT NOT NULL,
    marcado_por TEXT NOT NULL DEFAULT '',
    desfeito_em TEXT
)"""


def _classes_salvas(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'classificacao_notas'").fetchone():
        return {}
    return {r[0]: r[1] for r in conn.execute(
        "SELECT chave, classe FROM classificacao_notas WHERE desfeito_em IS NULL ORDER BY id")}


def classificar(chaves_classes, por="", db_path=None):
    """{chave: classe} (classe em CLASSES, ou "" para desfazer). Cria a tabela na 1ª vez, com backup."""
    caminho = Path(db_path or DB_FITORA)
    with closing(sqlite3.connect(caminho, timeout=30)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'classificacao_notas'").fetchone():
            backups = caminho.parent / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            nome = f"fitora_antes_classificacao_{datetime.now():%Y%m%d_%H%M%S}.db"
            with closing(sqlite3.connect(backups / nome)) as copia:
                conn.backup(copia)
            conn.execute(_TABELA_CLASSES)
        atuais = _classes_salvas(conn)
        mudou = 0
        for chave, classe in chaves_classes.items():
            classe = (classe or "").strip().lower()
            classe = _ANTIGAS.get(classe, classe)
            if classe and classe not in CLASSES:
                raise ValueError(f"Classificação inválida: {classe}")
            if _ANTIGAS.get(atuais.get(chave, ""), atuais.get(chave, "")) == classe:
                continue
            conn.execute("UPDATE classificacao_notas SET desfeito_em = ? WHERE chave = ? AND desfeito_em IS NULL",
                         (now_iso(), chave))
            if classe:
                numero = int(chave[25:34]) if len(chave) == 44 and chave[25:34].isdigit() else None
                conn.execute("INSERT INTO classificacao_notas (chave, numero, classe, marcado_em, marcado_por) "
                             "VALUES (?, ?, ?, ?, ?)", (chave, numero, classe, now_iso(), por or ""))
            mudou += 1
        conn.commit()
    return mudou


def carregar(db_path=None):
    """(notas, itens) do banco da Fitora; DataFrames vazios se ainda não foi lido."""
    caminho = Path(db_path or DB_FITORA)
    if not caminho.exists():
        return pd.DataFrame(), pd.DataFrame()
    with closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=30)) as conn:
        existe = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'notas'").fetchone()
        if not existe:
            return pd.DataFrame(), pd.DataFrame()
        notas = pd.read_sql_query("SELECT * FROM notas", conn)
        itens = pd.read_sql_query("SELECT * FROM itens", conn)
        classes = _classes_salvas(conn)
    return preparar(notas, itens, classes)


def preparar(notas, itens, classes=None):
    notas = notas.copy()
    itens = itens.copy()
    # classificação: à mão > "INFLUENCER" no texto > RFL > a classificar (24/11)
    rfl = notas["documento"].fillna("").astype(str).str[:8].eq(RFL_RAIZ)
    manual = notas["chave"].map(classes or {}).astype(object)
    notas["rfl"] = rfl
    notas["influencer"] = notas["influencer"].astype(object)
    notas["classe"] = manual.where(manual.notna(), None).astype(object)
    notas.loc[notas["classe"].isna() & notas["influencer"].notna(), "classe"] = MKT
    transf = notas["chave"].isin(itens.loc[itens["cfop"].fillna("").astype(str).isin(CFOPS_TRANSF), "chave"])
    so_transf = transf & ~notas["chave"].isin(itens.loc[~itens["cfop"].fillna("").astype(str).isin(CFOPS_TRANSF), "chave"])
    notas.loc[notas["classe"].isna() & so_transf, "classe"] = TRANSF
    notas.loc[notas["classe"].isna() & rfl, "classe"] = "cliente"
    notas["classe_manual"] = manual.notna()
    notas["classe"] = notas["classe"].fillna(A_CLASSIFICAR).replace(_ANTIGAS)
    # "influencer" passa a ser o nome de quem recebeu (marketing/influencer): o do texto da nota ou o destinatário
    sem_nome = notas["classe"].eq(MKT) & notas["influencer"].isna()
    notas.loc[sem_nome, "influencer"] = notas.loc[sem_nome, "destinatario"].fillna("").str.strip()
    notas.loc[notas["classe"].ne(MKT), "influencer"] = None
    notas["data"] = pd.to_datetime(notas["data"], errors="coerce")
    itens["cfop"] = itens["cfop"].fillna("").astype(str)
    itens["venda"] = itens["cfop"].str[:3].isin(PREFIXOS_VENDA)
    itens["bonificacao"] = itens["cfop"].isin(CFOPS_BONIFICACAO)
    por_nota = itens.groupby("chave").agg(tem_venda=("venda", "any"), tem_bonif=("bonificacao", "any"))
    bonif = itens[itens["bonificacao"]].groupby("chave")["valor_liquido"].sum()
    por_nota["bonificado"] = bonif.reindex(por_nota.index).fillna(0.0)
    notas = notas.merge(por_nota, left_on="chave", right_index=True, how="left")
    notas[["tem_venda", "tem_bonif"]] = notas[["tem_venda", "tem_bonif"]].fillna(False).astype(bool)
    notas["bonificado"] = notas["bonificado"].fillna(0.0)
    notas["tipo"] = "outros"
    notas.loc[notas["tem_bonif"] & ~notas["tem_venda"], "tipo"] = "bonificação"
    notas.loc[notas["tem_venda"], "tipo"] = "venda"
    notas.loc[notas["tipo"].eq("outros") & notas["chave"].isin(
        itens.loc[itens["cfop"].isin(CFOPS_TRANSF), "chave"]), "tipo"] = "transferência"
    # o que é cobrado: venda menos a bonificação que vem dentro dela
    notas["valor_cobrado"] = 0.0
    venda = notas["tipo"] == "venda"
    notas.loc[venda, "valor_cobrado"] = notas.loc[venda, "valor_total"] - notas.loc[venda, "bonificado"]
    notas["mes"] = notas["data"].dt.to_period("M").astype(str)
    itens = itens.merge(notas[["chave", "data", "mes", "tipo", "destinatario", "influencer"]], on="chave",
                        how="left")
    return notas, itens


def filtrar(notas, itens, inicio, fim):
    sel = notas[(notas["data"] >= pd.Timestamp(inicio)) & (notas["data"] <= pd.Timestamp(fim))]
    return sel, itens[itens["chave"].isin(sel["chave"])]


def resumo(notas):
    if "classe" not in notas:            # notas montadas sem preparar() (testes antigos): sem classificação
        notas = notas.assign(classe=A_CLASSIFICAR)
    venda = notas[notas["tipo"] == "venda"]
    faturamento = float(venda["valor_cobrado"].sum())
    return {
        "faturamento": faturamento,
        "notas_venda": int(len(venda)),
        # 17/11: cliente = CNPJ (cada loja é um cliente); empresa = raiz do CNPJ (8 dígitos)
        # 24/11: venda marcada como influencer ou marketing não conta como cliente
        "clientes": int(_cli(venda)["documento"].fillna(_cli(venda)["destinatario"]).nunique()),
        "empresas": int(_cli(venda)["documento"].fillna(_cli(venda)["destinatario"]).astype(str).str[:8].nunique()),
        "notas": int(len(notas)),

        "a_classificar": int(notas["classe"].eq(A_CLASSIFICAR).sum()),
        "ticket_medio": faturamento / len(venda) if len(venda) else 0.0,
        "bonificacoes": float(notas.loc[notas["tipo"] == "bonificação", "valor_total"].sum()
                              + venda["bonificado"].sum()),
        "notas_mkt": int(notas["classe"].eq(MKT).sum()),
        "destinatarios_mkt": int(notas.loc[notas["classe"].eq(MKT), "influencer"].dropna().nunique()),
        "valor_mkt": float(notas.loc[notas["classe"].eq(MKT), "valor_total"].sum()),
        "notas_transf": int(notas["classe"].eq(TRANSF).sum()),
        "valor_transf": float(notas.loc[notas["classe"].eq(TRANSF), "valor_total"].sum()),
        "itens_incompletos": int((notas["itens_ok"] == 0).sum()),
    }


def _cli(venda):
    return venda[~venda["classe"].isin([MKT, TRANSF])] if "classe" in venda else venda


def nao_rfl(notas):
    """Notas cujo destinatário não é a RFL: as que podem ser marcadas como influencer/marketing/cliente."""
    return notas[~notas["rfl"]].sort_values("data", ascending=False)


def por_mes(notas):
    venda = notas[notas["tipo"] == "venda"]
    return (venda.groupby("mes").agg(faturamento=("valor_cobrado", "sum"), notas=("chave", "count"),
                                     clientes=("destinatario", "nunique"))
            .reset_index().sort_values("mes"))


def produtos(itens, so_venda=True):
    base = itens[itens["venda"]] if so_venda else itens
    return (base.groupby("codigo").agg(descricao=("descricao", lambda s: s.loc[s.str.len().idxmax()]),
                                       quantidade=("quantidade", "sum"), valor=("valor_liquido", "sum"),
                                       notas=("chave", "nunique"))
            .reset_index().sort_values("valor", ascending=False))


def _nome_loja(nomes):
    """Nome da loja entre os vários nomes do mesmo CNPJ nas DANFEs (17/11): o mais
    usado que tenha " - " ("HIGIENOPOLIS - RFL ...", "FITORA - HIGIENOPOLIS");
    sem nenhum, o mais usado."""
    contagem = nomes.fillna("").str.strip().value_counts()
    com_loja = [n for n in contagem.index if " - " in n]
    return com_loja[0] if com_loja else (contagem.index[0] if len(contagem) else "")


def clientes(notas):
    """Uma linha por CNPJ (17/11, usuário: cada loja é um cliente). Antes era por nome,
    e a mesma loja aparecia com até 4 nomes (e "RFL ... LTDA" sozinho juntava várias)."""
    venda = _cli(notas[notas["tipo"] == "venda"]).copy()
    if venda.empty:
        return pd.DataFrame(columns=["loja", "empresa", "cnpj", "faturamento", "notas", "uf", "ultima", "nomes"])
    venda["cnpj"] = venda["documento"].fillna(venda["destinatario"]).astype(str)
    venda["raiz"] = venda["cnpj"].str[:8]
    tabela = (venda.groupby("cnpj").agg(loja=("destinatario", _nome_loja), faturamento=("valor_cobrado", "sum"),
                                        notas=("chave", "count"), uf=("uf", "first"), ultima=("data", "max"),
                                        nomes=("destinatario", "nunique"), raiz=("raiz", "first"))
              .reset_index())
    # empresa: o nome mais usado sem " - " entre todas as lojas da mesma raiz
    empresa = venda.groupby("raiz")["destinatario"].agg(
        lambda s: next((n for n in s.str.strip().value_counts().index if " - " not in n), s.iloc[0]))
    tabela["empresa"] = tabela["raiz"].map(empresa)
    return (tabela[["loja", "empresa", "cnpj", "faturamento", "notas", "uf", "ultima", "nomes"]]
            .sort_values("faturamento", ascending=False).reset_index(drop=True))


def ranking_lojas(cli):
    """27/11 (usuário): ranking por loja (CNPJ). Posição pelo faturamento, % do total, % acumulado e ticket médio."""
    if cli is None or cli.empty:
        return pd.DataFrame(columns=["posicao", "loja", "empresa", "faturamento", "pct", "pct_acum", "notas",
                                     "ticket", "ultima", "cnpj"])
    r = cli.sort_values(["faturamento", "notas"], ascending=False).reset_index(drop=True)
    total = float(r["faturamento"].sum()) or 1.0
    r["posicao"] = range(1, len(r) + 1)
    r["pct"] = r["faturamento"] / total * 100
    r["pct_acum"] = r["pct"].cumsum()
    r["ticket"] = r["faturamento"] / r["notas"].where(r["notas"] > 0)
    return r[["posicao", "loja", "empresa", "faturamento", "pct", "pct_acum", "notas", "ticket", "ultima", "cnpj"]]


def influencers(notas, itens):
    """Por influencer: notas, valor (vNF) e quantidade de produtos enviados."""
    inf = notas[notas["influencer"].notna()]
    qtd = itens[itens["chave"].isin(inf["chave"])].groupby("influencer")["quantidade"].sum()
    tabela = (inf.groupby("influencer").agg(notas=("chave", "count"), valor=("valor_total", "sum"),
                                            primeira=("data", "min"), ultima=("data", "max"))
              .reset_index())
    tabela["produtos"] = tabela["influencer"].map(qtd).fillna(0)
    return tabela.sort_values("valor", ascending=False)
