"""Monta a lista de transportadoras sugeridas para um estado.

Só entram as transportadoras em uso (TRANSPORTADORAS_ATIVAS em config.py).
Para cada uma: situação na tabela de cores, canal de cotação e histórico.
A lista é apoio à decisão: não garante disponibilidade.
"""
import pandas as pd

from . import config
from .historico import normalizar

ORDEM_SITUACAO = {
    "Atende": 0, "Atende com parceiros": 1, "Base própria e parceiros": 1, "Terceirizado viável": 2,
    "fora da tabela": 4, "não atende este estado": 5,
}

# 03/12 (usuário): "apenas no cliente EXEMPLAR, as cotações apareçam apenas a transportadora Mistral".
# Parte do nome do cliente (sem acento, maiúsculas) -> única transportadora da cotação.
TRANSPORTADORA_DO_CLIENTE = {"EXEMPLAR": "MISTRAL"}


def transportadora_fixa(nome_cliente):
    """Transportadora única do cliente (ex.: EXEMPLAR -> MISTRAL) ou None."""
    nome = normalizar(nome_cliente or "")
    for parte, transp in TRANSPORTADORA_DO_CLIENTE.items():
        if parte in nome:
            return transp
    return None


def so_a_transportadora(tabela, transportadora):
    """Deixa na tabela de sugestões só a transportadora fixa do cliente."""
    if tabela is None or tabela.empty or not transportadora:
        return tabela
    return tabela[tabela["Transportadora"].map(normalizar) == normalizar(transportadora)].reset_index(drop=True)


def montar(cobertura_uf, resumo_historico, ativas=None, colunas_tabela=None):
    """
    cobertura_uf: lista de {transportadora, situacao, oculta} da tabela de cores
    resumo_historico: DataFrame de historico.resumo_por_uf
    ativas: {NOME: canal}; padrão = config.TRANSPORTADORAS_ATIVAS
    colunas_tabela: transportadoras que existem como coluna na tabela de cores
    """
    ativas = ativas or config.TRANSPORTADORAS_ATIVAS
    situacao = {normalizar(x["transportadora"]): x["situacao"] for x in cobertura_uf}
    na_tabela = {normalizar(n) for n in (colunas_tabela or [])}
    hist = (
        resumo_historico.set_index("Transportadora")
        if resumo_historico is not None and not resumo_historico.empty
        else pd.DataFrame()
    )

    linhas = []
    for nome, canal in ativas.items():
        nome = normalizar(nome)
        if nome in situacao:
            sit = situacao[nome]
        elif nome in na_tabela:
            sit = "não atende este estado"
        else:
            sit = "fora da tabela"
        linha = {"Transportadora": nome, "Situação na tabela": sit, "Cotação por": canal}
        if nome in hist.index:
            linha.update(hist.loc[nome].to_dict())
        linhas.append(linha)

    tabela = pd.DataFrame(linhas)
    if tabela.empty:
        return tabela
    tabela["_ordem"] = tabela["Situação na tabela"].map(ORDEM_SITUACAO).fillna(3)  # cor sem legenda = 3
    # bloqueada sempre por último
    tabela.loc[tabela["Situação na tabela"].str.startswith("Bloqueada"), "_ordem"] = 9
    ordenar = ["_ordem"] + (["Escolhida"] if "Escolhida" in tabela else [])
    tabela = tabela.sort_values(ordenar, ascending=[True] + [False] * (len(ordenar) - 1))
    return tabela.drop(columns="_ordem").reset_index(drop=True)


# 26/11 (usuário, item 11): "quando fizer uma cotação, deve aparecer uma média, previsão, com qual seria o possível valor".
# Pelo histórico das respostas (historico_cotacoes + volumes da aba Fretes): R$ por volume TÍPICO (mediana) da
# transportadora, de preferência em pedidos parecidos (mesma UF e volumes entre a metade e o dobro), vezes os volumes
# deste pedido; a faixa usa os 25% mais baratos e os 25% mais caros. Frete tem valor mínimo, então pedido pequeno
# comparado com pedidos grandes sairia barato demais: por isso o "parecido" vem primeiro. Só o MESMO estado: o preço
# para outro destino não diz nada (testado com o PA: a TEX sairia a 1/4 do valor real).
MIN_COTACOES = 3


def previsao(base, uf, volumes):
    """{TRANSPORTADORA: (previsão, mínimo, máximo, de onde veio)} ou {} sem dados/volumes."""
    if base is None or base.empty or not volumes:
        return {}
    volumes = float(volumes)
    r = {}
    for nome, g in base.groupby("Transportadora"):
        parecidos = g[(g["Volumes"] >= volumes / 2) & (g["Volumes"] <= volumes * 2)]
        escolha = None
        for rotulo, sub in ((f"{{n}} cotação(ões) em {uf} de {{a}} a {{b}} volumes",
                             parecidos[parecidos["UF"] == uf.upper()]),
                            (f"{{n}} cotação(ões) em {uf}, volumes variados", g[g["UF"] == uf.upper()])):
            if len(sub) >= MIN_COTACOES:
                escolha = (rotulo, sub)
                break
        if escolha is None:
            continue
        rotulo, sub = escolha
        por_vol = sub["Valor"] / sub["Volumes"]
        r[normalizar(nome)] = (round(float(por_vol.median()) * volumes, 2),
                               round(float(por_vol.quantile(0.25)) * volumes, 2),
                               round(float(por_vol.quantile(0.75)) * volumes, 2),
                               rotulo.format(n=len(sub), a=int(volumes / 2) or 1, b=int(volumes * 2)))
    return r


def com_previsao(tabela, base, uf, volumes):
    """Acrescenta à tabela as colunas Previsão (R$), Faixa e Base da previsão."""
    if tabela is None or tabela.empty:
        return tabela
    prev = previsao(base, uf, volumes)
    tabela = tabela.copy()
    tabela["Previsão (R$)"] = [prev.get(n, (None,))[0] for n in tabela["Transportadora"]]
    tabela["Faixa provável"] = [
        (f"R$ {prev[n][1]:,.2f} a R$ {prev[n][2]:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
         if n in prev else "") for n in tabela["Transportadora"]]
    tabela["Base da previsão"] = [prev[n][3] if n in prev else "sem histórico suficiente" for n in tabela["Transportadora"]]
    return tabela
