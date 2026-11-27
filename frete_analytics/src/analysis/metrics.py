import pandas as pd


def percentual_frete_sobre_nf_por_mes(
    df: pd.DataFrame
) -> pd.DataFrame:
    """
    Calcula o percentual de frete sobre o valor das NFs
    agrupado por mês.
    """

    dados = (
        df.groupby(["ANO", "MÊS"])
        .agg(
            Valor_NF=("VALOR DA NF", "sum"),
            Valor_Frete=("VALOR DO FRETE", "sum"),
        )
        .reset_index()
    )

    dados["Frete / NF (%)"] = (
        dados["Valor_Frete"]
        .div(dados["Valor_NF"])
        .mul(100)
    )

    dados.loc[
        dados["Valor_NF"] == 0,
        "Frete / NF (%)"
    ] = 0

    ordem_meses = {
        "JAN": 1,
        "FEV": 2,
        "MAR": 3,
        "ABR": 4,
        "MAI": 5,
        "JUN": 6,
        "JUL": 7,
        "AGO": 8,
        "SET": 9,
        "OUT": 10,
        "NOV": 11,
        "DEZ": 12,
    }

    dados["Ordem_Mes"] = dados["MÊS"].map(ordem_meses)

    dados = dados.sort_values(
        ["ANO", "Ordem_Mes"]
    )

    dados = dados.drop(
        columns="Ordem_Mes"
    )

    return dados


def analisar_cotacoes_por_pedido(
    df: pd.DataFrame
) -> pd.DataFrame:
    """
    Compara as cotações de cada pedido.
    """

    if df.empty:
        return pd.DataFrame(
            columns=[
                "Pedido",
                "Menor Cotação",
                "Prazo Menor Cotação",
                "Valor Escolhido",
                "Prazo Escolhido",
                "Diferença",
                "Diferença Prazo",
                "Melhor Preço",
                "Justificativa",
            ]
        )

    resultados = []

    for pedido, grupo in df.groupby("Pedido"):

        menor_cotacao = grupo["Valor Frete"].min()

        cotacoes_menor_preco = grupo[
            grupo["Valor Frete"] == menor_cotacao
        ]

        prazo_menor_cotacao = (
            cotacoes_menor_preco["Prazo"].min()
        )

        escolhida = grupo[
            grupo["Escolhida"] == "Sim"
        ]

        if escolhida.empty:
            continue

        escolhida = escolhida.iloc[0]

        valor_escolhido = escolhida["Valor Frete"]
        prazo_escolhido = escolhida["Prazo"]

        diferenca = (
            valor_escolhido - menor_cotacao
        )

        diferenca_prazo = (
            prazo_escolhido - prazo_menor_cotacao
        )

        melhor_preco = diferenca == 0

        if diferenca == 0:
            justificativa = "Menor preço"

        elif diferenca > 0 and diferenca_prazo < 0:
            justificativa = "Prazo menor"

        elif diferenca > 0 and diferenca_prazo == 0:
            justificativa = "Preço maior - mesmo prazo"

        elif diferenca > 0 and diferenca_prazo > 0:
            justificativa = "Preço maior - prazo maior"

        else:
            justificativa = "Inconsistência nos dados"

        resultados.append({
            "Pedido": pedido,
            "Menor Cotação": menor_cotacao,
            "Prazo Menor Cotação": prazo_menor_cotacao,
            "Valor Escolhido": valor_escolhido,
            "Prazo Escolhido": prazo_escolhido,
            "Diferença": diferenca,
            "Diferença Prazo": diferenca_prazo,
            "Melhor Preço": melhor_preco,
            "Justificativa": justificativa,
        })

    return pd.DataFrame(
        resultados,
        columns=[
            "Pedido",
            "Menor Cotação",
            "Prazo Menor Cotação",
            "Valor Escolhido",
            "Prazo Escolhido",
            "Diferença",
            "Diferença Prazo",
            "Melhor Preço",
            "Justificativa",
        ]
    )


def calcular_diferenca_segunda_menor_por_pedido(
    df: pd.DataFrame
) -> pd.DataFrame:
    resultados = []

    for pedido, grupo in df.groupby("Pedido"):

        grupo = grupo.sort_values("Valor Frete")

        escolhida = grupo[
            grupo["Escolhida"] == "Sim"
        ]

        if escolhida.empty:
            continue

        escolhida = escolhida.iloc[0]

        valor_escolhido = escolhida["Valor Frete"]

        valores = (
            grupo["Valor Frete"]
            .dropna()
            .drop_duplicates()
            .sort_values()
            .tolist()
        )

        if len(valores) >= 2:
            segunda_menor = valores[1]
        else:
            segunda_menor = valor_escolhido

        diferenca_segunda_menor = abs(
            segunda_menor - valor_escolhido
        )

        resultados.append({
            "Pedido": pedido,
            "Valor Escolhido": valor_escolhido,
            "Segunda Menor Cotação": segunda_menor,
            "Diferença vs. 2ª Menor": diferenca_segunda_menor,
        })

    return pd.DataFrame(
        resultados,
        columns=[
            "Pedido",
            "Valor Escolhido",
            "Segunda Menor Cotação",
            "Diferença vs. 2ª Menor",
        ]
    )


def quantidade_pedidos_cotados(
    df: pd.DataFrame
) -> int:
    """
    Retorna a quantidade de pedidos analisados nas cotações.
    """

    return df["Pedido"].nunique()


def quantidade_melhores_precos(
    df: pd.DataFrame
) -> int:
    """
    Retorna quantos pedidos tiveram a menor cotação escolhida.
    """

    return int(df["Melhor Preço"].sum())


def taxa_melhor_preco(
    df: pd.DataFrame
) -> float:
    """
    Calcula o percentual de pedidos em que
    a menor cotação foi escolhida.
    """

    total_pedidos = quantidade_pedidos_cotados(df)

    if total_pedidos == 0:
        return 0.0

    return (
        quantidade_melhores_precos(df)
        / total_pedidos
        * 100
    )


def valor_total_acima_menor_cotacao(
    df: pd.DataFrame
) -> float:
    """
    Retorna o valor total pago acima
    da menor cotação disponível.
    """

    return df["Diferença"].sum()


def resumo_decisoes_cotacao(
    df: pd.DataFrame
) -> pd.DataFrame:
    """
    Conta quantos pedidos existem em cada tipo de decisão.
    """

    resumo = (
        df["Justificativa"]
        .value_counts()
        .reset_index()
    )

    resumo.columns = [
        "Justificativa",
        "Quantidade",
    ]

    return resumo


def valor_pago_a_mais_por_prazo(
    df: pd.DataFrame
) -> float:
    """
    Soma a diferença de valor dos pedidos
    em que foi pago mais por um prazo menor.
    """

    dados = df[
        df["Justificativa"] == "Prazo menor"
    ]

    return dados["Diferença"].sum()


def valor_pago_a_mais_sem_beneficio(
    df: pd.DataFrame
) -> float:
    """
    Soma a diferença de valor dos pedidos
    em que foi pago mais sem obter um prazo menor.
    """

    dados = df[
        df["Justificativa"].isin([
            "Preço maior - mesmo prazo",
            "Preço maior - prazo maior",
        ])
    ]

    return dados["Diferença"].sum()


def quantidade_cotacoes_por_motivo(
    analise_cotacoes: pd.DataFrame
) -> pd.DataFrame:
    """
    Classifica as cotações escolhidas pelo motivo da decisão.

    Motivos:
    - Escolhido por Valor
    - Escolhido por Prazo
    - Sem Benefício
    """

    dados = analise_cotacoes.copy()

    def classificar_motivo(linha):
        if linha["Diferença"] == 0:
            return "Escolhido por Valor"

        if (
            linha["Diferença"] > 0
            and linha["Diferença Prazo"] < 0
        ):
            return "Escolhido por Prazo"

        return "Sem Benefício"

    dados["Motivo"] = dados.apply(
        classificar_motivo,
        axis=1
    )

    resumo = (
        dados["Motivo"]
        .value_counts()
        .reindex(
            [
                "Escolhido por Valor",
                "Escolhido por Prazo",
                "Sem Benefício",
            ],
            fill_value=0
        )
        .reset_index()
    )

    resumo.columns = [
        "Motivo",
        "Quantidade",
    ]

    return resumo


def valor_pago_a_mais_por_motivo(
    analise_cotacoes: pd.DataFrame
) -> pd.DataFrame:
    """
    Retorna o valor pago a mais agrupado
    pelo motivo da decisão.
    """

    dados = analise_cotacoes.copy()

    def classificar_motivo(linha):
        if linha["Diferença"] == 0:
            return "Escolhido por Valor"

        if (
            linha["Diferença"] > 0
            and linha["Diferença Prazo"] < 0
        ):
            return "Escolhido por Prazo"

        return "Sem Benefício"

    dados["Motivo"] = dados.apply(
        classificar_motivo,
        axis=1
    )

    resumo = (
        dados.groupby("Motivo")["Diferença"]
        .sum()
        .reindex(
            [
                "Escolhido por Valor",
                "Escolhido por Prazo",
                "Sem Benefício",
            ],
            fill_value=0
        )
        .reset_index()
    )

    resumo.columns = [
        "Motivo",
        "Valor",
    ]

    return resumo


def comparar_transportadoras(
    df: pd.DataFrame
) -> pd.DataFrame:
    dados = df.copy()

    total_pedidos = dados["Pedido"].nunique()

    if total_pedidos == 0:
        return pd.DataFrame(
            columns=[
                "Transportadora",
                "Cotações",
                "Escolhidas",
                "Valor_Médio",
                "Prazo_Médio",
                "Taxa de Escolha",
                "Taxa de Escolha entre Cotações",
            ]
        )

    resumo = (
        dados.groupby("Transportadora")
        .agg(
            Cotações=("Pedido", "count"),
            Escolhidas=(
                "Escolhida",
                lambda x: (x == "Sim").sum()
            ),
            Valor_Médio=("Valor Frete", "mean"),
            Prazo_Médio=("Prazo", "mean"),
        )
        .reset_index()
    )

    resumo["Taxa de Escolha"] = (
        resumo["Escolhidas"]
        / total_pedidos
        * 100
    )

    resumo["Taxa de Escolha entre Cotações"] = (
        resumo["Escolhidas"]
        / resumo["Cotações"]
        * 100
    )

    resumo = resumo.sort_values(
        "Taxa de Escolha entre Cotações",
        ascending=False
    )

    return resumo


def diferenca_para_menor_cotacao(
    df: pd.DataFrame
) -> pd.DataFrame:
    """
    Calcula quanto cada transportadora ficou
    acima da menor cotação disponível em cada pedido.
    """

    dados = df.copy()

    if dados.empty:
        return pd.DataFrame(
            columns=[
                "Transportadora",
                "Diferença_Média",
                "Diferença_Total",
            ]
        )

    menores = (
        dados.groupby("Pedido")["Valor Frete"]
        .min()
        .reset_index()
    )

    menores = menores.rename(
        columns={
            "Valor Frete": "Menor Cotação"
        }
    )

    dados = dados.merge(
        menores,
        on="Pedido",
        how="left"
    )

    dados["Diferença"] = (
        dados["Valor Frete"]
        - dados["Menor Cotação"]
    )

    resumo = (
        dados.groupby("Transportadora")
        .agg(
            Diferença_Média=(
                "Diferença",
                "mean"
            ),
            Diferença_Total=(
                "Diferença",
                "sum"
            )
        )
        .reset_index()
    )

    return resumo


def analisar_decisoes_por_transportadora(
    df: pd.DataFrame
) -> pd.DataFrame:
    """
    Analisa as decisões de transporte por transportadora.

    Classifica cada pedido escolhido em:
    - Menor preço
    - Prazo
    - Sem benefício

    E consolida os resultados por transportadora.
    """

    colunas_saida = [
        "Transportadora",
        "Escolhidas",
        "Menor preço",
        "Prazo",
        "Sem benefício",
        "Taxa de Escolha",
        "Pago_a_Mais",
    ]

    if df.empty:
        return pd.DataFrame(
            columns=colunas_saida
        )

    resultados = []

    for pedido, grupo in df.groupby("Pedido"):

        menor_cotacao = grupo["Valor Frete"].min()

        cotacoes_menor_preco = grupo[
            grupo["Valor Frete"] == menor_cotacao
        ]

        prazo_menor_cotacao = (
            cotacoes_menor_preco["Prazo"].min()
        )

        escolhida = grupo[
            grupo["Escolhida"] == "Sim"
        ]

        if escolhida.empty:
            continue

        escolhida = escolhida.iloc[0]

        transportadora = escolhida["Transportadora"]

        valor_escolhido = escolhida["Valor Frete"]
        prazo_escolhido = escolhida["Prazo"]

        diferenca = (
            valor_escolhido - menor_cotacao
        )

        diferenca_prazo = (
            prazo_escolhido - prazo_menor_cotacao
        )

        if diferenca == 0:
            motivo = "Menor preço"

        elif (
            diferenca > 0
            and diferenca_prazo < 0
        ):
            motivo = "Prazo"

        else:
            motivo = "Sem benefício"

        resultados.append({
            "Transportadora": transportadora,
            "Motivo": motivo,
            "Diferença": diferenca,
        })

    dados = pd.DataFrame(resultados)

    if dados.empty:
        return pd.DataFrame(
            columns=colunas_saida
        )

    resumo = (
        dados.groupby("Transportadora")
        .agg(
            Escolhidas=("Motivo", "count"),
            Pago_a_Mais=("Diferença", "sum"),
        )
        .reset_index()
    )

    motivos = pd.crosstab(
        dados["Transportadora"],
        dados["Motivo"]
    ).reset_index()

    resumo = resumo.merge(
        motivos,
        on="Transportadora",
        how="left"
    )

    for coluna in [
        "Menor preço",
        "Prazo",
        "Sem benefício",
    ]:
        if coluna not in resumo.columns:
            resumo[coluna] = 0

    resumo["Taxa de Escolha"] = (
        resumo["Escolhidas"]
        / len(dados)
        * 100
    )

    resumo = resumo[
        colunas_saida
    ]

    resumo = resumo.sort_values(
        "Taxa de Escolha",
        ascending=False
    )

    return resumo