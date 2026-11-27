
def obter_opcoes_filtros(df):
    """
    Retorna todas as opções disponíveis para os filtros do dashboard.
    """

    anos = sorted(
    [int(x) for x in df["ANO"].dropna().unique()]
    )
    
    meses = sorted(
        df["MÊS"]
        .dropna()
        .unique()
        )

    ufs = sorted(
        df["UF"]
        .dropna()
        .unique()
        )

    cidades = sorted(
        df["CIDADE"]
        .dropna()
        .unique()
    )

    transportadoras = sorted(
        df["TRANSPORTADORA"]
        .dropna()
        .unique()
        )

    return {
    "anos": anos,
    "meses": meses,
    "ufs": ufs,
    "cidades": cidades,
    "transportadoras": transportadoras
    }
