"""Qualidade de clientes, 1ª versão (15/12, usuário aprovou "Sim, começar" a proposta
https://claude.ai/artifact/HFkqJhGqTJvFFdhCDUG7ja).

Uma nota de 0 a 100 por cliente, em eixos separados, e uma RECOMENDAÇÃO explicável para "podemos liberar?".
A recomendação é só uma sugestão: nada aqui bloqueia cliente nem muda a liberação de pedidos.

De onde vem cada coisa (tudo só leitura):
- Pagamentos: TÍTULOS LIQUIDADOS (baixas L e LC desde jan/2024). "Baixado" (B) NÃO é pagamento (devolução, acordo,
  cancelamento) e fica fora da pontualidade. Filial (conta 998) e Exemplar (acordo próprio) ficam fora.
- Em aberto: lista de cobrança mais atualizada (vencidos), aba PROTESTADO (jurídico), parcelas do XML a vencer,
  pedidos liberados ainda sem NF (valor do PDF).
- Comercial: NFs de venda da matriz (faturamento.db, desde fev/2026).
- Operacional: recusas e trocas só INFORMATIVAS nesta versão. O sistema não registra se a causa foi do cliente ou
  nossa, e a regra é não penalizar o cliente por erro interno. O peso dele (10%) fica de fora da nota geral.

Separação pedida pelo usuário (cada número leva um destes rótulos, ROTULOS): dado observado, indicador calculado,
estimativa estatística, previsão do modelo e recomendação.

Atraso ≠ inadimplência: título pago com atraso pesa na pontualidade; título vencido EM ABERTO pesa no risco; título a
vencer nunca conta como atraso.

Cliente: raiz do CNPJ (8 dígitos; lojas da mesma empresa juntas). A planilha só tem o NOME antes de 2026: o nome é
ligado à raiz pelas NFs de 2026 (`unificar_nomes`); o que não casar fica "NOME:..." e aparece assim.
"""
import bisect
import json
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import financeiro as F

VERSAO = "qc-v1"

# faixas de atraso pedidas pelo usuário (uma distribuição só, soma 100%)
FAIXAS = ["em dia", "1 a 7", "8 a 15", "16 a 30", "mais de 30"]
# nota de cada faixa na pontualidade (escolha minha, documentada no GUIA): 1-7 dias quase não pesa porque a baixa
# pode cair 1-2 dias depois do pagamento (compensação)
NOTA_FAIXA = {"em dia": 100, "1 a 7": 85, "8 a 15": 55, "16 a 30": 25, "mais de 30": 0}
PESOS = {"financeiro": 45, "risco": 25, "comercial": 20, "operacional": 10}
EIXOS_NA_NOTA = ("financeiro", "risco", "comercial")      # operacional só informativo na v1 (ver docstring)
MIN_CONFIANCA_ALTA = 6          # títulos pagos para a confiança "alta" (teste de 15/12: AUC 0,89 com 6+)
SUAVIZACAO = 5                  # peso da média da empresa na distribuição do cliente (k títulos "emprestados")
MESES_PONTUALIDADE = 24         # pontualidade pelos últimos 24 meses (se houver)
DIAS_PIORA = 5                  # últimos 3 títulos com atraso médio 5+ dias maior que o normal = piora
DIAS_ANTES_DECISAO = 30         # treino: cada título só "vê" as baixas de 30 dias antes do vencimento
EXPOSICAO_ATENCAO = 3.0         # exposição maior que 3x o maior mês que o cliente já pagou
EXPOSICAO_ALTA = 6.0
LIMITE_PROB15 = 0.15            # chance de atrasar mais de 15 dias que leva a "condicionada"
LIMITE_PROB7 = 0.25             # chance de atrasar mais de 7 dias que leva a "com atenção"
PENA_VENCIDO = [(30, 70), (15, 45), (7, 25), (0, 10)]     # (dias acima de, pontos a menos) no risco

RECOMENDADA, ATENCAO, CONDICIONADA, MANUAL, NAO = (
    "Recomendada", "Com atenção", "Condicionada", "Análise manual", "Não recomendada")
CLASSES = [RECOMENDADA, ATENCAO, CONDICIONADA, MANUAL, NAO]
CONF_ALTA, CONF_BAIXA, CONF_SEM = "alta", "baixa", "sem histórico"

ROTULOS = {"observado": "Dado observado", "indicador": "Indicador calculado", "estimativa": "Estimativa estatística",
           "previsao": "Previsão do modelo", "recomendacao": "Recomendação do sistema"}

ETAPAS_ACORDO = {"Confissão de dívida", "Vai fazer acordo (aguardando protestar)"}
ETAPAS_PAGAS = {"Pago em cartório (aguardando baixa)"}


def moeda(v):
    return ("R$ " + f"{float(v or 0):,.2f}").replace(",", "X").replace(".", ",").replace("X", ".")


def faixa(dias):
    if dias is None or (isinstance(dias, float) and math.isnan(dias)):
        return None
    d = int(dias)
    if d <= 0:
        return "em dia"
    if d <= 7:
        return "1 a 7"
    if d <= 15:
        return "8 a 15"
    if d <= 30:
        return "16 a 30"
    return "mais de 30"


def raiz(doc):
    return F.raiz_documento(doc)


# ---------------------------------------------------------------- pagamentos
COLS_PAGOS = ["cli", "cliente", "nf", "vencimento", "baixa", "valor", "dias", "faixa", "cartorio"]


MIN_PREFIXO = 12      # nome da planilha (cortado em ~20 letras) só casa pelo começo com 12+ letras e CNPJ único


def mapa_nome_raiz(notas):
    """{nome normalizado da NF: {raízes}} das NFs da matriz (para ligar nomes da planilha anteriores a 2026)."""
    m = {}
    for d, n in zip(notas["documento_destinatario"], notas["destinatario"]):
        r = F.raiz_documento(d)
        if r and n:
            m.setdefault(F.cabecalho(n), set()).add(r)
    return m


def _por_prefixo(nome, chaves, nome_raiz):
    i = bisect.bisect_left(chaves, nome)
    rs = set()
    while i < len(chaves) and chaves[i].startswith(nome):
        rs |= nome_raiz[chaves[i]]
        i += 1
    return rs


def unificar_nomes(df, nome_raiz=None):
    """Linhas "NOME:X" passam para a raiz do CNPJ: (1) a que o mesmo nome tem em outras linhas; (2) a do destinatário
    das NFs cujo nome começa com X (só com MIN_PREFIXO+ letras e uma raiz só). Conferido em 15/12: o prefixo aponta a
    mesma raiz em 98,8% das linhas que já tinham o CNPJ pela NF."""
    if df.empty:
        return df
    df = df.copy()
    df["_nome"] = [F.cabecalho(c) for c in df["cliente"]]
    com_raiz = df[df["cli"].str.startswith("RAIZ:")]
    mapa = {}
    for n, grupo in com_raiz.groupby("_nome"):
        mapa[n] = grupo["cli"].value_counts().index[0]
    if nome_raiz:
        chaves = sorted(nome_raiz)
        for n in set(df.loc[df["cli"].str.startswith("NOME:"), "_nome"]) - set(mapa):
            if len(n) >= MIN_PREFIXO:
                rs = _por_prefixo(n, chaves, nome_raiz)
                if len(rs) == 1:
                    mapa[n] = "RAIZ:" + next(iter(rs))
    df["cli"] = [mapa.get(n, c) if c.startswith("NOME:") else c for c, n in zip(df["cli"], df["_nome"])]
    return df.drop(columns="_nome")


def pagos(liquidados, doc_por_nf, nome_raiz=None):
    """Baixas que são pagamento (L e LC), sem filial e sem Exemplar, com o cliente (`cli`) e os dias de atraso."""
    if liquidados.empty:
        return pd.DataFrame(columns=COLS_PAGOS)
    df = liquidados[liquidados["situacao"].isin(["Liquidado", "Liquidado em cartório"])].copy()
    df = df[[v is not None and b is not None and not pd.isna(v) and not pd.isna(b)
             for v, b in zip(df["vencimento"], df["baixa"])]]
    df = df[df["conta"] != F.CONTA_FILIAL]
    df = df[[not F.eh_exemplar(c, "", d) for c, d in zip(df["cliente"], df["documento"])]]
    df = df[df["cliente"].fillna("").str.strip() != ""]
    if df.empty:
        return pd.DataFrame(columns=COLS_PAGOS)
    df = F.com_cliente(df, doc_por_nf, col_nf="nfs")
    df = unificar_nomes(df, nome_raiz)
    df["nf"] = [v[0] if isinstance(v, (list, tuple)) and v else None for v in df["nfs"]]
    df["dias"] = [(b - v).days for b, v in zip(df["baixa"], df["vencimento"])]
    df["faixa"] = [faixa(d) for d in df["dias"]]
    df["cartorio"] = df["situacao"] == "Liquidado em cartório"
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce").fillna(0.0)
    return df[COLS_PAGOS].sort_values(["cli", "baixa"]).reset_index(drop=True)


# ---------------------------------------------------------------- variáveis do modelo (iguais no treino e no uso)
COLS_X = ["n", "p7", "p15", "media", "ult3", "mx", "tempo", "lv", "rel", "semhist"]


def _variaveis(dias, vencs, valores, corte, valor):
    """Variáveis de um título com as baixas do cliente até `corte` (arrays já ordenados pela baixa)."""
    n = len(dias)
    if n == 0:
        return [0, 0, 0, 0, 0, 0, 0, math.log1p(max(valor, 0)), 0, 1]
    tempo = (corte - min(vencs)).days if n else 0
    med = float(np.median(valores)) if n else 0.0
    return [n, float((dias > 7).mean()), float((dias > 15).mean()), float(dias.mean()), float(dias[-3:].mean()),
            float(dias.max()), max(tempo, 0), math.log1p(max(valor, 0)),
            math.log1p(max(valor, 0)) - math.log1p(max(med, 0)), 0]


def _matriz(linhas):
    m = np.array(linhas, dtype=float).reshape(-1, len(COLS_X))
    m[:, 0] = np.log1p(m[:, 0])
    m[:, 6] = np.log1p(np.clip(m[:, 6], 0, None))
    for j in (3, 4, 5):
        m[:, j] = np.clip(m[:, j], -10, 60)
    return np.nan_to_num(m)


def base_de_treino(pg):
    """Uma linha por título pago: variáveis com as baixas que existiam `DIAS_ANTES_DECISAO` antes do vencimento (como se
    a decisão fosse tomada na liberação do pedido; nada do futuro entra) + alvos y7/y15 + n e % de atraso do cliente."""
    linhas, extra = [], []
    for cli, g in pg.groupby("cli"):
        g = g.sort_values("baixa")
        bx = np.array([np.datetime64(b) for b in g["baixa"]])
        dd = g["dias"].to_numpy(dtype=float)
        vv = g["valor"].to_numpy(dtype=float)
        vc = list(g["vencimento"])
        for venc, valor, dias in zip(g["vencimento"], g["valor"], g["dias"]):
            corte = venc - timedelta(days=DIAS_ANTES_DECISAO)
            k = int(np.searchsorted(bx, np.datetime64(corte), side="right"))
            linhas.append(_variaveis(dd[:k], vc[:k], vv[:k], corte, valor))
            extra.append((cli, venc, dias))
    x = pd.DataFrame(extra, columns=["cli", "vencimento", "dias"])
    return _matriz(linhas) if linhas else np.zeros((0, len(COLS_X))), x


# ---------------------------------------------------------------- métricas (numpy, sem biblioteca nova)
def auc(y, p):
    y = np.asarray(y)
    n1 = int(y.sum())
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return None
    r = pd.Series(np.asarray(p)).rank().to_numpy()
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def pr_auc(y, p):
    y = np.asarray(y)
    if y.sum() == 0:
        return None
    o = np.argsort(-np.asarray(p), kind="stable")
    y = y[o]
    prec = np.cumsum(y) / np.arange(1, len(y) + 1)
    return float((prec * y).sum() / y.sum())


def metricas(y, p, limite):
    y = np.asarray(y)
    p = np.asarray(p)
    prev = p >= limite
    tp = int((prev & (y == 1)).sum())
    prec = tp / prev.sum() if prev.sum() else 0.0
    rec = tp / y.sum() if y.sum() else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"auc": auc(y, p), "pr_auc": pr_auc(y, p), "brier": float(np.mean((p - y) ** 2)) if len(y) else None,
            "precisao": prec, "recall": rec, "f1": f1, "limite": float(limite), "n": int(len(y)), "positivos": int(y.sum())}


def _logistica(a, y, lam=1.0, voltas=50):
    """Regressão logística com penalidade L2 (método de Newton). Devolve (w, mu, sd)."""
    mu = a.mean(0)
    sd = a.std(0) + 1e-9
    z = np.c_[np.ones(len(a)), (a - mu) / sd]
    w = np.zeros(z.shape[1])
    pen = lam * np.eye(len(w))
    pen[0, 0] = 0
    for _ in range(voltas):
        p = 1 / (1 + np.exp(-z @ w))
        g = z.T @ (p - y) + pen @ w
        h = (z * (p * (1 - p))[:, None]).T @ z + pen
        passo = np.linalg.solve(h, g)
        w -= passo
        if np.abs(passo).max() < 1e-8:
            break
    return w, mu, sd


def _aplicar(coef, a):
    w, mu, sd = (np.asarray(coef[k]) for k in ("w", "mu", "sd"))
    z = np.c_[np.ones(len(a)), (a - mu) / sd]
    return 1 / (1 + np.exp(-z @ w))


def _taxa_do_cliente(a, base, col):
    """Regra simples (baseline): % de atrasos do cliente, suavizada pela média da empresa."""
    n = np.expm1(a[:, 0])
    return (a[:, col] * n + SUAVIZACAO * base) / (n + SUAVIZACAO)


def treinar(pg, hoje=None):
    """Treina e VALIDA no tempo. Teste = vencimentos dos últimos 12 meses (até 45 dias atrás); treino = antes disso.
    Para cada alvo (atraso > 7 e > 15 dias) compara com a regra simples e só marca `usar` se o modelo ganhar no AUC.
    Devolve um dict pronto para gravar em JSON (pesos + todas as métricas)."""
    hoje = hoje or date.today()
    a, x = base_de_treino(pg)
    if len(x) == 0:
        return {"versao": VERSAO, "treinado_em": hoje.isoformat(), "erro": "sem títulos pagos", "alvos": {}}
    corte_teste = hoje - timedelta(days=365)
    fim_teste = hoje - timedelta(days=45)
    inicio = min(x["vencimento"]) + timedelta(days=90)       # 1º trimestre só serve de histórico
    venc = x["vencimento"]
    tr = np.array([inicio <= v < corte_teste for v in venc])
    te = np.array([corte_teste <= v <= fim_teste for v in venc])
    dias = x["dias"].to_numpy()
    n_hist = np.expm1(a[:, 0]).round()
    saida = {"versao": VERSAO, "treinado_em": hoje.isoformat(),
             "treino": [inicio.isoformat(), (corte_teste - timedelta(days=1)).isoformat(), int(tr.sum())],
             "teste": [corte_teste.isoformat(), fim_teste.isoformat(), int(te.sum())],
             "variaveis": COLS_X, "alvos": {}}
    if tr.sum() < 200 or te.sum() < 100:
        saida["erro"] = "histórico insuficiente para treinar e validar"
        return saida
    for nome, limite_dias, col in (("atraso_7", 7, 1), ("atraso_15", 15, 2)):
        y = (dias > limite_dias).astype(float)
        w, mu, sd = _logistica(a[tr], y[tr])
        coef = {"w": w.tolist(), "mu": mu.tolist(), "sd": sd.tolist()}
        p_mod = _aplicar(coef, a[te])
        base = float(y[tr].mean())
        p_base = _taxa_do_cliente(a[te], base, col)
        lim = min(0.5, base * 2)
        yt = y[te]
        m_mod = metricas(yt, p_mod, lim)
        m_base = metricas(yt, p_base, lim)
        m_geral = metricas(yt, np.full(len(yt), base), lim)
        grupos = pd.qcut(p_mod, 5, labels=False, duplicates="drop")
        calib = [{"previsto": float(p_mod[grupos == g].mean()), "real": float(yt[grupos == g].mean()),
                  "n": int((grupos == g).sum())} for g in sorted(set(grupos))]
        nh = n_hist[te]
        por_hist = []
        for rot, msk in (("sem histórico", nh == 0), ("1 a 5", (nh >= 1) & (nh < MIN_CONFIANCA_ALTA)),
                         (f"{MIN_CONFIANCA_ALTA} ou mais", nh >= MIN_CONFIANCA_ALTA)):
            por_hist.append({"grupo": rot, "n": int(msk.sum()), "auc_modelo": auc(yt[msk], p_mod[msk]),
                             "auc_regra": auc(yt[msk], p_base[msk])})
        tri = [f"{v.year}-T{(v.month - 1) // 3 + 1}" for v in venc[te]]
        por_tri = {}
        for t in sorted(set(tri)):
            msk = np.array([q == t for q in tri])
            por_tri[t] = auc(yt[msk], p_mod[msk])
        usar = (m_mod["auc"] or 0) >= (m_base["auc"] or 0)
        saida["alvos"][nome] = {"coef": coef, "base_treino": base, "modelo": m_mod, "regra": m_base, "geral": m_geral,
                                "calibracao": calib, "por_historico": por_hist, "por_trimestre": por_tri,
                                "usar": bool(usar)}
    # erro em dias (informativo: prever a faixa é mais útil que o número exato)
    med = float(np.median(dias[tr]))
    media_cli = np.where(a[te][:, 9] == 1, med, a[te][:, 3])
    saida["erro_dias"] = {"mediana_geral": float(np.abs(dias[te] - med).mean()),
                          "media_do_cliente": float(np.abs(dias[te] - media_cli).mean())}
    saida["global_faixas"] = distribuicao_geral(pg)
    return saida


def distribuicao_geral(pg):
    if pg.empty:
        return {f: 0.0 for f in FAIXAS}
    c = pg["faixa"].value_counts(normalize=True)
    return {f: float(c.get(f, 0.0)) for f in FAIXAS}


def modelo_valido(modelo, alvo):
    a = (modelo or {}).get("alvos", {}).get(alvo)
    return a if a and a.get("usar") else None


# ---------------------------------------------------------------- em aberto
def _por_raiz(df, col_doc):
    df = df.copy()
    df["cli"] = ["RAIZ:" + r if (r := raiz(d)) else None for d in df[col_doc]]
    return df[df["cli"].notna()]


def abertos(atrasos_df, juridico_df, a_vencer, pedidos, doc_por_nf, hoje=None, nome_raiz=None):
    """Junta o que está em aberto com o cliente (`cli`). atrasos_df/juridico_df: F.atrasos/F.juridico (sem o que já
    foi pago e aguarda baixa, filial e Exemplar). a_vencer: F.boletos_a_vencer. pedidos: separacao.quadro em aberto."""
    hoje = hoje or date.today()
    vazio = pd.DataFrame(columns=["cli", "valor"])
    v = vazio
    if atrasos_df is not None and not atrasos_df.empty:
        v = atrasos_df[~atrasos_df["pago_aguardando"].astype(bool) & ~atrasos_df["filial"].astype(bool)
                       & ~atrasos_df["exemplar"].astype(bool)]
        v = unificar_nomes(F.com_cliente(v, doc_por_nf), nome_raiz)
    j = vazio
    if juridico_df is not None and not juridico_df.empty:
        j = juridico_df[~juridico_df["filial"].astype(bool) & ~juridico_df["exemplar"].astype(bool)]
        j = j[~j["etapa"].isin(ETAPAS_PAGAS)]
        j = unificar_nomes(F.com_cliente(j, doc_por_nf), nome_raiz)
    av = vazio
    if a_vencer is not None and not a_vencer.empty:
        av = _por_raiz(a_vencer[~a_vencer["exemplar"].astype(bool)], "documento_destinatario")
        av["d30"] = [d <= 30 for d in av["dias"]]
    pe = vazio
    if pedidos is not None and not pedidos.empty:
        pe = _por_raiz(pedidos, "cnpj")
        pe["valor"] = pd.to_numeric(pe["valor_pedido"], errors="coerce").fillna(0.0)
    return {"vencidos": v, "juridico": j, "a_vencer": av, "pedidos": pe}


# ---------------------------------------------------------------- cálculo das notas
def _pontualidade(g):
    if g.empty:
        return None
    w = g["valor"].clip(lower=0.01)
    return float((g["faixa"].map(NOTA_FAIXA) * w).sum() / w.sum())


def _distribuicao(g, geral):
    cont = g["faixa"].value_counts()
    n = len(g)
    return {f: float((cont.get(f, 0) + SUAVIZACAO * geral.get(f, 0)) / (n + SUAVIZACAO)) for f in FAIXAS}


def _percentil(serie):
    if serie.empty:
        return serie
    return serie.rank(pct=True, method="average") * 100


def _nome_para_mostrar(cli, nomes):
    return nomes.get(cli) or cli.split(":", 1)[1]


def calcular(pg, ab, comercial, operacional, modelo=None, nomes=None, hoje=None):
    """Uma linha por cliente com as notas, a confiança, as previsões e a recomendação; `detalhes` (dict) leva tudo o
    que a ficha mostra. pg: `pagos`. ab: `abertos`. comercial: NFs de venda (numero, data, valor, cli). operacional:
    {cli: {"recusas": n, "trocas": n}}. nomes: {cli: nome}."""
    hoje = hoje or date.today()
    nomes = nomes or {}
    pg = pg[[b <= hoje for b in pg["baixa"]]] if not pg.empty else pg
    geral = distribuicao_geral(pg)
    desde_pont = hoje - timedelta(days=30 * MESES_PONTUALIDADE)
    um_ano = hoje - timedelta(days=365)
    # só clientes ATIVOS: compra ou pagamento nos últimos 12 meses, ou algo em aberto (os outros não pedem decisão)
    clientes = set(pg.loc[[b >= um_ano for b in pg["baixa"]], "cli"]) if not pg.empty else set()
    clientes |= set(ab["vencidos"].get("cli", [])) | set(ab["juridico"].get("cli", [])) | \
        set(ab["a_vencer"].get("cli", [])) | set(ab["pedidos"].get("cli", []))
    com12 = comercial[[d is not None and d >= um_ano for d in comercial["data"]]] if not comercial.empty else comercial
    clientes |= set(com12.get("cli", []))
    clientes.discard(None)

    # comercial: percentis entre os clientes com compra nos últimos 12 meses
    fat = com12.groupby("cli")["valor"].sum() if not com12.empty else pd.Series(dtype=float)
    meses = com12.assign(m=[f"{d:%Y-%m}" for d in com12["data"]]).groupby("cli")["m"].nunique() \
        if not com12.empty else pd.Series(dtype=float)
    pct_fat = _percentil(fat)
    pct_meses = _percentil(meses)
    primeira_nf = comercial.groupby("cli")["data"].min() if not comercial.empty else pd.Series(dtype=object)
    ultima_nf = comercial.groupby("cli")["data"].max() if not comercial.empty else pd.Series(dtype=object)

    m7 = modelo_valido(modelo, "atraso_7")
    m15 = modelo_valido(modelo, "atraso_15")
    grupos_pg = dict(tuple(pg.groupby("cli"))) if not pg.empty else {}
    grupos = {k: dict(tuple(df.groupby("cli"))) if not df.empty and "cli" in df else {} for k, df in ab.items()}
    vazio = pd.DataFrame(columns=["valor"])

    linhas = []
    for cli in sorted(clientes):
        g = grupos_pg.get(cli, pd.DataFrame(columns=COLS_PAGOS)).sort_values("baixa")
        venc = grupos["vencidos"].get(cli, vazio)
        jur = grupos["juridico"].get(cli, vazio)
        av = grupos["a_vencer"].get(cli, vazio)
        ped = grupos["pedidos"].get(cli, vazio)
        n = len(g)
        conf = CONF_ALTA if n >= MIN_CONFIANCA_ALTA else (CONF_BAIXA if n else CONF_SEM)
        mais, menos = [], []          # (texto, rótulo) dos fatores que melhoram / pioram

        # ---- financeiro (pontualidade)
        recentes = g[[b >= desde_pont for b in g["baixa"]]] if n else g
        base_pont = recentes if len(recentes) else g
        pont = _pontualidade(base_pont)
        ult3 = g.tail(3)
        nota_rec = _pontualidade(ult3) if n else None
        cart24 = int(recentes["cartorio"].sum()) if n else 0
        fin = None
        dias_medio = float(g["dias"].mean()) if n else None
        piora = False
        if n:
            fin = 0.7 * pont + 0.3 * (nota_rec if nota_rec is not None else pont) - min(30, 10 * cart24)
            fin = max(0.0, min(100.0, fin))
            em_dia = float((base_pont["faixa"] == "em dia").mean())
            ate7 = float((base_pont["dias"] <= 7).mean())
            txt = f"{ate7:.0%} dos {len(base_pont)} títulos pagos até 7 dias do vencimento ({em_dia:.0%} em dia)"
            (mais if ate7 >= 0.85 else menos).append((txt, "indicador"))
            if n >= 6:
                antes = g.iloc[:-3]["dias"].mean()
                if ult3["dias"].mean() - antes >= DIAS_PIORA:
                    piora = True
                    menos.append((f"piora recente: últimos 3 pagos com {ult3['dias'].mean():.0f} dias em média "
                                  f"(antes {antes:.0f})", "indicador"))
                elif antes - ult3["dias"].mean() >= DIAS_PIORA:
                    mais.append((f"melhora recente: últimos 3 pagos com {ult3['dias'].mean():.0f} dias em média "
                                 f"(antes {antes:.0f})", "indicador"))
            if cart24:
                menos.append((f"{cart24} título(s) pago(s) em cartório nos últimos {MESES_PONTUALIDADE} meses",
                               "observado"))
            if n and g["dias"].max() > 30 and ult3["dias"].max() <= 7 and not len(venc):
                mais.append(("regularizou: já atrasou mais de 30 dias, mas os 3 últimos foram pagos em dia",
                             "indicador"))
        else:
            menos.append(("sem nenhum título pago na planilha: não há como medir a pontualidade", "observado"))

        # ---- risco e exposição
        risco = 100.0
        valor_venc = float(venc["valor"].sum()) if len(venc) else 0.0
        dias_venc = int(max(venc["dias"])) if len(venc) else 0
        if len(venc):
            pena = next(p for lim, p in PENA_VENCIDO if dias_venc > lim)
            risco -= pena
            menos.append((f"{len(venc)} título(s) vencido(s) em aberto, {moeda(valor_venc)}, o mais antigo há "
                          f"{dias_venc} dias", "observado"))
        valor_jur = float(jur["valor"].sum()) if len(jur) else 0.0
        etapas = sorted(set(jur["etapa"])) if len(jur) else []
        jur_ativo = [e for e in etapas if e not in ETAPAS_ACORDO and F.GRUPO_ETAPA.get(e) in ("processo", "advogado")]
        acordo = [e for e in etapas if e in ETAPAS_ACORDO or F.GRUPO_ETAPA.get(e) == "à parte"]
        if jur_ativo:
            risco = min(risco, 10.0)
            menos.append((f"protesto/jurídico em andamento ({', '.join(jur_ativo)}): {moeda(valor_jur)}", "observado"))
        elif acordo:
            risco = min(risco, 40.0)
            menos.append((f"acordo ou outra situação no jurídico ({', '.join(acordo)}): {moeda(valor_jur)}", "observado"))
        valor_av = float(av["valor"].sum()) if len(av) else 0.0
        valor_av30 = float(av.loc[av["d30"], "valor"].sum()) if len(av) else 0.0
        valor_ped = float(ped["valor"].sum()) if len(ped) else 0.0
        expo_futura = valor_av + valor_ped
        ref = 0.0
        if n:
            ok12 = g[np.array([b >= um_ano for b in g["baixa"]], dtype=bool) & (g["dias"] <= 7).to_numpy()]
            if len(ok12):
                ref = float(ok12.groupby([f"{b:%Y-%m}" for b in ok12["baixa"]])["valor"].sum().max())
        ratio = (expo_futura / ref) if ref else (math.inf if expo_futura else 0.0)
        if expo_futura and ratio > EXPOSICAO_ALTA:
            risco -= 30
        elif expo_futura and ratio > EXPOSICAO_ATENCAO:
            risco -= 15
        if expo_futura and ref and ratio > EXPOSICAO_ATENCAO:
            menos.append((f"a vencer + pedidos ({moeda(expo_futura)}) são {ratio:.1f}x o maior mês que ele pagou em "
                          f"dia no último ano ({moeda(ref)})", "indicador"))
        elif expo_futura and not ref:
            menos.append((f"{moeda(expo_futura)} a vencer/em pedidos sem pagamento em dia no último ano para comparar",
                          "indicador"))
        elif expo_futura:
            mais.append((f"a vencer + pedidos ({moeda(expo_futura)}) dentro do que ele já pagou em dia num mês "
                         f"({moeda(ref)})", "indicador"))
        if not len(venc) and not jur_ativo and not acordo and n:
            mais.append(("nada vencido em aberto nem no jurídico", "observado"))
        risco = max(0.0, min(100.0, risco))

        # ---- comercial
        f12 = float(fat.get(cli, 0.0))
        m12 = int(meses.get(cli, 0))
        inicio_rel = min([d for d in (primeira_nf.get(cli), g["vencimento"].min() if n else None) if d is not None],
                         default=None)
        tempo_meses = ((hoje - inicio_rel).days / 30.4) if inicio_rel else 0.0
        comercial_nota = 0.5 * float(pct_fat.get(cli, 0.0)) + 0.3 * float(pct_meses.get(cli, 0.0)) + \
            20 * min(tempo_meses / 24, 1.0)
        if m12 >= 6:
            mais.append((f"comprou em {m12} dos últimos 12 meses", "indicador"))
        if tempo_meses >= 24:
            mais.append((f"cliente há {tempo_meses / 12:.1f} anos", "indicador"))

        # ---- operacional (só informativo)
        op = operacional.get(cli, {})

        # ---- estimativas e previsões
        dist = _distribuicao(g, geral)
        prob7 = prob15 = None
        if n:
            dd = g["dias"].to_numpy(dtype=float)
            var = _matriz([_variaveis(dd, list(g["vencimento"]), g["valor"].to_numpy(dtype=float), hoje,
                                      float(np.median(g["valor"])))])
            if m7:
                prob7 = float(_aplicar(m7["coef"], var)[0])
            if m15:
                prob15 = float(_aplicar(m15["coef"], var)[0])

        # ---- nota geral (média ponderada dos eixos que existem)
        eixos = {"financeiro": fin, "risco": risco, "comercial": comercial_nota}
        soma = sum(PESOS[e] for e in EIXOS_NA_NOTA if eixos[e] is not None)
        nota = sum(PESOS[e] * eixos[e] for e in EIXOS_NA_NOTA if eixos[e] is not None) / soma if soma else None

        # ---- recomendação (regras escritas)
        motivos, condicoes = [], []
        if jur_ativo:
            classe = NAO
            motivos.append("protesto ou processo no jurídico em andamento")
            condicoes.append("quitar ou fazer acordo do que está no jurídico")
        elif dias_venc > 30:
            classe = NAO
            motivos.append(f"título vencido há {dias_venc} dias em aberto")
            condicoes.append(f"quitar o vencido ({moeda(valor_venc)}) antes de liberar")
        elif acordo:
            classe = MANUAL
            motivos.append("cliente com acordo/confissão de dívida ou outra situação no jurídico")
            condicoes.append("conferir com o financeiro se o acordo está em dia")
        elif conf == CONF_SEM and (valor_ped or valor_av):
            classe = MANUAL
            motivos.append("sem histórico de pagamento e com pedido/boletos em aberto")
            condicoes.append("pagamento à vista ou entrada no ato no primeiro pedido")
        elif dias_venc > 7 or (prob15 is not None and prob15 >= LIMITE_PROB15):
            classe = CONDICIONADA
            if dias_venc > 7:
                motivos.append(f"título vencido há {dias_venc} dias em aberto")
                condicoes.append(f"quitar o vencido ({moeda(valor_venc)})")
            if prob15 is not None and prob15 >= LIMITE_PROB15:
                motivos.append(f"chance de {prob15:.0%} de atrasar mais de 15 dias (modelo)")
                condicoes.append("entrada no ato ou prazo menor")
        else:
            atencao = []
            if dias_venc > 0:
                atencao.append(f"título vencido há {dias_venc} dias (até 7: pode ser compensação)")
            if piora:
                atencao.append("piora recente na pontualidade")
            if expo_futura and (not ref or ratio > EXPOSICAO_ATENCAO):
                atencao.append("valor a vencer + pedidos acima do que costuma pagar")
                condicoes.append("pedido menor ou parte à vista")
            if conf == CONF_SEM:
                atencao.append("sem boleto pago na planilha (cliente novo ou que compra à vista/link)")
                condicoes.append("para vender a prazo: entrada no ato ou limite pequeno no 1º boleto")
            elif conf != CONF_ALTA:
                atencao.append(f"pouco histórico ({n} título(s) pago(s); confiança baixa)")
            if cart24:
                atencao.append("já pagou em cartório")
            if prob7 is not None and prob7 >= LIMITE_PROB7:
                atencao.append(f"chance de {prob7:.0%} de atrasar mais de 7 dias (modelo)")
            if atencao:
                classe = ATENCAO
                motivos += atencao
            else:
                classe = RECOMENDADA
                motivos.append("paga em dia, nada vencido e pedido dentro do normal")

        expo_total = valor_venc + valor_jur + valor_av + valor_ped
        detalhes = {
            "mais": mais, "menos": menos, "motivos": motivos, "condicoes": condicoes, "distribuicao": dist,
            "ultimos_pagos": [[f"{r.vencimento}", f"{r.baixa}", int(r.dias), float(r.valor),
                               None if r.nf is None or pd.isna(r.nf) else int(r.nf), bool(r.cartorio)]
                              for r in g.tail(24).itertuples()],
            "faixas_contagem": {f: int((g["faixa"] == f).sum()) for f in FAIXAS} if n else {},
            "vencidos": [[_txt(r.get("nf")), f"{r.get('vencimento')}", float(r.get("valor") or 0), int(r.get("dias") or 0)]
                         for r in venc.to_dict("records")],
            "juridico": [[_txt(r.get("nf")), f"{r.get('vencimento')}", float(r.get("valor") or 0), r.get("etapa")]
                         for r in jur.to_dict("records")],
            "a_vencer": [[_txt(r.get("numero")), f"{r.get('vencimento')}", float(r.get("valor") or 0)]
                         for r in av.to_dict("records")][:30],
            "pedidos": [[_txt(r.get("pedido")), r.get("situacao"), float(r.get("valor") or 0)]
                        for r in ped.to_dict("records")],
            "operacional": op, "referencia_mes": ref,
            "valor_risco_15": (prob15 * expo_futura) if prob15 is not None else None,
        }
        linhas.append({
            "cli": cli, "nome": _nome_para_mostrar(cli, nomes), "raiz": cli[5:] if cli.startswith("RAIZ:") else "",
            "nota": _r(nota), "financeiro": _r(fin), "risco": _r(risco), "comercial": _r(comercial_nota),
            "operacional": None, "confianca": conf, "classe": classe, "n_pagos": n,
            "pct_ate7": float((base_pont["dias"] <= 7).mean()) if n else None,
            "atraso_medio": _r(dias_medio), "atraso_max": int(g["dias"].max()) if n else None,
            "vencido": valor_venc, "dias_vencido": dias_venc, "juridico": valor_jur, "a_vencer": valor_av,
            "a_vencer_30": valor_av30, "pedidos": valor_ped, "exposicao": expo_total,
            "ratio_exposicao": None if ratio in (math.inf, 0.0) else _r(ratio, 2),
            "faturamento_12m": f12, "meses_compra_12m": m12, "tempo_casa_meses": _r(tempo_meses),
            "ultima_compra": f"{ultima_nf.get(cli)}" if ultima_nf.get(cli) is not None else None,
            "recusas_12m": int(op.get("recusas", 0)), "trocas_12m": int(op.get("trocas", 0)),
            "prob7": prob7, "prob15": prob15, "piora": piora, "detalhes": detalhes})
    df = pd.DataFrame(linhas)
    if not df.empty:
        df["ordem_classe"] = df["classe"].map({c: i for i, c in enumerate(CLASSES)})
    return df


def _r(v, casas=1):
    return None if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else round(float(v), casas)


def _txt(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    try:
        return str(int(v))
    except (TypeError, ValueError):
        return str(v)


def resumo(df):
    """Contagens e valores por classe para a visão geral."""
    if df.empty:
        return {"clientes": 0, "por_classe": {c: 0 for c in CLASSES}, "exposicao": {c: 0.0 for c in CLASSES}}
    return {"clientes": int(len(df)),
            "por_classe": {c: int((df["classe"] == c).sum()) for c in CLASSES},
            "exposicao": {c: float(df.loc[df["classe"] == c, "exposicao"].sum()) for c in CLASSES},
            "sem_historico": int((df["confianca"] == CONF_SEM).sum()),
            "piora": int(df["piora"].sum()),
            "nomes_sem_cnpj": int(df["cli"].str.startswith("NOME:").sum())}


def para_json(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)
