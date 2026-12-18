"""Análise por produto (09/12, pedido do usuário: "uma aba em faturamento por produto, podendo selecionar por marca, tipo,
etc, todo tipo de análise"; escolheu página nova).

De onde vêm marca e tipo
------------------------
O código do produto no Protheus (<cProd> do XML, guardado em `itens.codigo` desde o banco v18) tem a forma
`PA29PROT.0004`: "PA" (produto acabado) + 2 dígitos do GRUPO (29) + sigla da MARCA (CHEF) + "." + número do produto.
- Grupo e marca saem do código. Os nomes (29 = Whey, PROT = Proteon) começam com a sugestão abaixo, deduzida das
  descrições em 09/12, e o usuário corrige na própria página (tabela `produtos_nomes`, vale a última correção).
- Itens sem código gravado (XML antigo que não está mais na pasta) recebem o código pela DESCRIÇÃO: o mesmo texto já
  apareceu com código em outra nota. Em 09/12 isso cobriu 100% dos itens de venda.
- Código fora do padrão PA (matéria-prima, embalagem) = grupo "Outros (não é produto acabado)".

Valor usado: `valor_liquido` dos itens de VENDA (valor do produto menos o desconto do item). Não inclui IPI, ST e frete da
nota, por isso a soma é um pouco menor que o faturamento das outras páginas (que é o valor cobrado da NF). Bonificação
tem análise separada e não entra no valor de venda.
"""
from __future__ import annotations

import re
from datetime import datetime

import pandas as pd

GRUPOS_SUGERIDOS = {
    "10": "Acessórios e vestuário", "11": "Aminoácidos", "12": "Multivitamínico em pack", "13": "Barras de proteína",
    "14": "Proteína blend", "15": "Carboidratos", "16": "Colágeno", "17": "Creatina", "18": "Emagrecedores e diuréticos",
    "19": "Hipercalórico", "20": "Pasta de amendoim", "21": "Pró-hormonais naturais", "22": "Pré-treino",
    "23": "Bebida proteica pronta", "24": "Proteína de ovo", "25": "Proteína vegetal", "26": "Termogênico",
    "27": "Vitaminas e minerais", "28": "Whey isolado", "29": "Whey", "30": "Doces proteicos", "32": "Snacks proteicos",
    "35": "Proteínas especiais (juice, beef)",
}
MARCAS_SUGERIDAS = {
    "VITA": "Vitalis", "ANDE": "Andes", "BRAV": "Bravo Nutri", "BIOF": "Biofit", "CELT": "Celltron", "PROT": "Proteon",
    "EXEM": "Exemplar", "FITL": "Fitlab", "FORZ": "Forza", "OURO": "Ouro Nutri", "ISOC": "Isoclean",
    "LANL": "Landerlab", "MYTHOS": "Mythos", "NOVA": "Nova Link", "NUTN": "Nutrion", "CENT": "Centurio",
    "PURL": "Puralab", "RXNU": "RX Nutri", "ASCEND": "Ascend", "SNAK": "Snack Lab", "THUN": "Thunder Labs",
    "UNIS": "Universo (Fera)", "XMAX": "XMAX",
    "LUM": "Nexo Ops Nutri", "ORL": "Orla Vida", "VRD": "Verdana",     # portfólio: marcas dos dados fictícios
}
OUTROS = "Outros (não é produto acabado)"
SEM_CODIGO = "(sem código)"

_RE_CODIGO = re.compile(r"^PA(\d{2})([A-Z0-9]+)\.")
_RE_TAMANHO = re.compile(r"(\d+(?:[.,]\d+)?)\s*(KG|GR|G|ML|L|LBS|LB|CAPS(?:ULAS)?|CAPSGEL|COMP(?:RIMIDOS)?|TABS|TABLETES"
                         r"|SACHES|SACHE|UN(?:IDADES?)?|BARS)\b")
_UNIDADE = {"GR": "G", "CAPSULAS": "CAPS", "CAPSGEL": "CAPS", "COMPRIMIDOS": "COMP", "TABLETES": "TABS", "LB": "LBS",
            "SACHE": "SACHES", "UNIDADE": "UN", "UNIDADES": "UN"}


def separar_codigo(codigo):
    """'PA29PROT.0004' -> ('29', 'CHEF'). Fora do padrão -> (None, None)."""
    m = _RE_CODIGO.match(str(codigo or "").strip().upper())
    return (m.group(1), m.group(2)) if m else (None, None)


def tamanho(descricao):
    """'PROTEON 907G NATURAL' -> '907 G'; '60 CAPSULAS' -> '60 CAPS'. Sem tamanho na descrição: ''."""
    m = _RE_TAMANHO.search(str(descricao or "").upper())
    if not m:
        return ""
    numero = m.group(1).replace(",", ".")
    numero = numero.rstrip("0").rstrip(".") if "." in numero else numero
    return f"{numero.replace('.', ',')} {_UNIDADE.get(m.group(2), m.group(2))}"


def embalagem(descricao):
    d = str(descricao or "").upper()
    if "REFIL" in d:
        return "Refil"
    if d.startswith("DISPLAY") or "DISPLAY " in d:
        return "Display"
    if "SACHE" in d or "MONODOSE" in d:
        return "Sachê/dose"
    return "Pote/unidade"


# ---------------------------------------------------------------- nomes (sugestão + correções do usuário)

def _tem_tabela(conn, nome):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (nome,)).fetchone() is not None


def nomes(conn):
    """{'grupo': {'29': 'Whey', ...}, 'marca': {'CHEF': 'Proteon', ...}}: sugestão com as correções gravadas por cima."""
    out = {"grupo": dict(GRUPOS_SUGERIDOS), "marca": dict(MARCAS_SUGERIDAS)}
    if _tem_tabela(conn, "produtos_nomes"):
        for tipo, chave, nome in conn.execute("SELECT tipo, chave, nome FROM produtos_nomes ORDER BY id"):
            if tipo in out:
                out[tipo][chave] = nome
    return out


def salvar_nomes(conn, tipo, mudancas, por=""):
    """Grava {chave: nome} que mudaram (uma linha nova cada; nada é apagado). Devolve quantas gravou."""
    if tipo not in ("grupo", "marca"):
        raise ValueError("tipo deve ser grupo ou marca")
    atuais = nomes(conn)[tipo]
    agora = datetime.now().isoformat(timespec="seconds")
    n = 0
    for chave, nome in mudancas.items():
        nome = str(nome or "").strip()
        if not nome or atuais.get(chave) == nome:
            continue
        conn.execute("INSERT INTO produtos_nomes (tipo, chave, nome, alterado_em, alterado_por) VALUES (?, ?, ?, ?, ?)",
                     (tipo, str(chave), nome, agora, por or ""))
        n += 1
    conn.commit()
    return n


# ---------------------------------------------------------------- itens com marca e tipo

def codigos_por_descricao(conn):
    """{descrição: código mais frequente} e {código: EAN} dos itens com código gravado (banco v18)."""
    if not any(r[1] == "codigo" for r in conn.execute("PRAGMA table_info(itens)")):
        return {}, {}
    df = pd.read_sql_query("SELECT produto, codigo, ean FROM itens WHERE COALESCE(codigo, '') <> ''", conn)
    if df.empty:
        return {}, {}
    por_desc = df.groupby(["produto", "codigo"]).size().reset_index(name="n").sort_values("n", ascending=False) \
        .drop_duplicates("produto").set_index("produto")["codigo"].to_dict()
    eans = df[df["ean"].fillna("").str.match(r"^\d{8,14}$")].drop_duplicates("codigo").set_index("codigo")["ean"].to_dict()
    return por_desc, eans


def classificar(itens, notas, conn, vendedor_por_nf=None):
    """Itens (já filtrados) com: codigo, grupo, tipo, sigla, marca, tamanho, embalagem, data, cliente, documento, uf,
    cidade e vendedor. `itens` e `notas` no formato de relatorios._normalizar_*."""
    por_desc, _ = codigos_por_descricao(conn)
    batizar = nomes(conn)
    i = itens.copy()
    i["produto"] = i["produto"].fillna("").astype(str)
    i["codigo"] = i["produto"].map(por_desc).fillna("")
    partes = i["codigo"].map(separar_codigo)
    i["grupo"] = [g or "" for g, _ in partes]
    i["sigla"] = [m or "" for _, m in partes]
    i["tipo"] = [batizar["grupo"].get(g, f"Grupo {g}") if g else (SEM_CODIGO if not c else OUTROS)
                 for g, c in zip(i["grupo"], i["codigo"])]
    i["marca"] = [batizar["marca"].get(m, m) if m else (SEM_CODIGO if not c else OUTROS)
                  for m, c in zip(i["sigla"], i["codigo"])]
    i["tamanho"] = i["produto"].map(tamanho)
    i["embalagem"] = i["produto"].map(embalagem)
    cab = notas.drop_duplicates("numero").set_index("numero")
    i["data"] = i["numero"].map(cab["data"])
    i["cliente"] = i["numero"].map(cab["destinatario"]).fillna("")
    i["documento"] = i["numero"].map(cab["documento_destinatario"]).fillna("").astype(str)
    i["uf"] = i["numero"].map(cab["uf_dest"]).fillna("").astype(str)
    i["cidade"] = i["numero"].map(cab["cidade_dest"]).fillna("").astype(str)
    i["vendedor"] = i["numero"].map(vendedor_por_nf or {}).fillna("(sem vendedor)")
    i["mes"] = pd.to_datetime(i["data"], errors="coerce").dt.to_period("M").dt.to_timestamp()
    return i


# ---------------------------------------------------------------- análises

def _preco_medio(valor, qtd):
    return (valor / qtd).where(qtd > 0)


def resumo_por(df, coluna):
    """Uma linha por valor de `coluna`: valor, % do total, unidades, preço médio, produtos, clientes, notas."""
    if df.empty:
        return pd.DataFrame(columns=[coluna, "valor", "pct", "unidades", "preco_medio", "produtos", "clientes", "notas"])
    t = df.groupby(coluna).agg(valor=("valor_liquido", "sum"), unidades=("qtd", "sum"),
                               produtos=("produto", "nunique"), clientes=("documento", "nunique"),
                               notas=("numero", "nunique")).reset_index()
    total = t["valor"].sum()
    t["pct"] = t["valor"] / total * 100 if total else 0.0
    t["preco_medio"] = _preco_medio(t["valor"], t["unidades"])
    return t.sort_values("valor", ascending=False)[[coluna, "valor", "pct", "unidades", "preco_medio", "produtos",
                                                     "clientes", "notas"]]


def ranking_produtos(df):
    """Uma linha por produto (descrição): marca, tipo, tamanho, valor, %, unidades, preço médio, desconto %, clientes,
    notas, última venda."""
    cols = ["produto", "codigo", "marca", "tipo", "tamanho", "embalagem", "valor", "pct", "unidades", "preco_medio",
            "desconto_pct", "clientes", "notas", "ultima_venda"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    t = df.groupby("produto").agg(codigo=("codigo", "first"), marca=("marca", "first"), tipo=("tipo", "first"),
                                  tamanho=("tamanho", "first"), embalagem=("embalagem", "first"),
                                  valor=("valor_liquido", "sum"), bruto=("valor_bruto", "sum"),
                                  desconto=("desconto_item", "sum"), unidades=("qtd", "sum"),
                                  clientes=("documento", "nunique"), notas=("numero", "nunique"),
                                  ultima_venda=("data", "max")).reset_index()
    total = t["valor"].sum()
    t["pct"] = t["valor"] / total * 100 if total else 0.0
    t["preco_medio"] = _preco_medio(t["valor"], t["unidades"])
    t["desconto_pct"] = (t["desconto"] / t["bruto"] * 100).where(t["bruto"] > 0, 0.0)
    return t.sort_values("valor", ascending=False)[cols]


def evolucao(df, coluna, top=8):
    """Valor por mês e por `coluna` (as `top` maiores; o resto vira "Outros")."""
    if df.empty:
        return pd.DataFrame(columns=["mes", coluna, "valor"])
    maiores = df.groupby(coluna)["valor_liquido"].sum().nlargest(top).index
    d = df.assign(**{coluna: df[coluna].where(df[coluna].isin(maiores), "Outros")})
    return d.groupby(["mes", coluna])["valor_liquido"].sum().reset_index(name="valor")


def comparar_periodos(atual, anterior, coluna="produto"):
    """Valor no período e no período anterior do mesmo tamanho, com a variação (%)."""
    a = atual.groupby(coluna)["valor_liquido"].sum().rename("valor")
    b = anterior.groupby(coluna)["valor_liquido"].sum().rename("anterior") if not anterior.empty \
        else pd.Series(dtype=float, name="anterior")
    t = pd.concat([a, b], axis=1).fillna(0.0).reset_index().rename(columns={"index": coluna})
    t["variacao"] = ((t["valor"] - t["anterior"]) / t["anterior"] * 100).where(t["anterior"] > 0)
    t["diferenca"] = t["valor"] - t["anterior"]
    return t


def parados(historico, fim, dias=60):
    """Produtos que já venderam e não vendem há mais de `dias` dias até `fim` (com a última venda e o que vendiam)."""
    if historico.empty:
        return pd.DataFrame(columns=["produto", "marca", "tipo", "ultima_venda", "dias_sem_venda", "valor_historico",
                                     "clientes"])
    t = historico.groupby("produto").agg(marca=("marca", "first"), tipo=("tipo", "first"), ultima_venda=("data", "max"),
                                         valor_historico=("valor_liquido", "sum"),
                                         clientes=("documento", "nunique")).reset_index()
    t["ultima_venda"] = pd.to_datetime(t["ultima_venda"], errors="coerce")
    t["dias_sem_venda"] = (pd.Timestamp(fim) - t["ultima_venda"].dt.normalize()).dt.days
    return t[t["dias_sem_venda"] > dias].sort_values("valor_historico", ascending=False)


def ficha(df, produto):
    """Detalhe de um produto: por cliente, por UF, por vendedor e preço médio por mês."""
    d = df[df["produto"] == produto]
    clientes = d.groupby(["cliente", "documento"]).agg(valor=("valor_liquido", "sum"), unidades=("qtd", "sum"),
                                                       notas=("numero", "nunique"),
                                                       ultima=("data", "max")).reset_index() \
        .sort_values("valor", ascending=False)
    ufs = d.groupby("uf").agg(valor=("valor_liquido", "sum"), unidades=("qtd", "sum")).reset_index() \
        .sort_values("valor", ascending=False)
    vendedores = d.groupby("vendedor").agg(valor=("valor_liquido", "sum"), unidades=("qtd", "sum"),
                                           clientes=("documento", "nunique")).reset_index() \
        .sort_values("valor", ascending=False)
    mensal = d.groupby("mes").agg(valor=("valor_liquido", "sum"), unidades=("qtd", "sum")).reset_index()
    mensal["preco_medio"] = _preco_medio(mensal["valor"], mensal["unidades"])
    return clientes, ufs, vendedores, mensal
