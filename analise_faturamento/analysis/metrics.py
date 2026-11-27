import pandas as pd

print("METRICS CARREGADO")

def faturamento_por_mes(df_notas):
    df_notas['data'] = pd.to_datetime(df_notas['data'])
    return df_notas.groupby(df_notas['data'].dt.to_period('M'))['valor_total'].sum()


def faturamento_por_uf(df_notas):
    return df_notas.groupby('uf_dest')['valor_total'].sum()


def top_clientes(df_notas):
    return df_notas.groupby('destinatario')['valor_total'].sum().sort_values(ascending=False).head(10)


def analise_cfop(df_itens):
    return df_itens.groupby('cfop')['valor_liquido'].sum().sort_values(ascending=False)

def valor_total_frete(df):
    return df["VALOR DO FRETE"].sum()


def volume_total(df):

    volume = pd.to_numeric(
        df["VOLUME DO FRETE"],
        errors="coerce"
    )

    return volume.fillna(0).sum()


def quantidade_nfs(df):
    return df["NF"].nunique()


def frete_medio_nf(df):
    nfs = df["NF"].nunique()

    if nfs == 0:
        return 0

    return df["VALOR DO FRETE"].sum() / nfs


def custo_por_caixa(df):

    volume = pd.to_numeric(
        df["VOLUME DO FRETE"],
        errors="coerce"
    ).fillna(0).sum()

    if volume == 0:
        return 0

    return df["VALOR DO FRETE"].sum() / volume

def frete_por_transportadora(df):
    return (
        df.groupby("TRANSPORTADORA")["VALOR DO FRETE"]
        .sum()
        .sort_values(ascending=False)
    )


def frete_por_regiao(df):
    return (
        df.groupby("REGIAO")["VALOR DO FRETE"]
        .sum()
        .sort_values(ascending=False)
    )


def frete_por_estado(df):
    return (
        df.groupby("ESTADO")["VALOR DO FRETE"]
        .sum()
        .sort_values(ascending=False)
    )


def frete_por_cliente(df):
    return (
        df.groupby("CLIENTE")["VALOR DO FRETE"]
        .sum()
        .sort_values(ascending=False)
    )