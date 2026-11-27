from datetime import date

import pandas as pd
import streamlit as st


FILTER_KEYS = {
    "uf": "global_filter_uf",
    "mes": "global_filter_mes",
    "cliente": "global_filter_cliente",
    "produto": "global_filter_produto",
}


# ---------------------------------------------------------
# PERSISTÊNCIA ENTRE PÁGINAS
# O Streamlit apaga o estado de um widget quando a página seguinte não o desenha.
# Guardamos uma cópia em outra chave e a devolvemos ao voltar.
# ---------------------------------------------------------
_SALVO = "_estado_persistente"


def restaurar_estado():
    """Chame no início da página, antes de criar os widgets."""
    for chave, valor in st.session_state.get(_SALVO, {}).items():
        if chave not in st.session_state:
            st.session_state[chave] = valor


def salvar_estado(chaves):
    """Chame depois de criar os widgets, com as chaves a preservar."""
    salvo = st.session_state.setdefault(_SALVO, {})
    for chave in chaves:
        if chave in st.session_state:
            salvo[chave] = st.session_state[chave]


def esquecer_estado(chaves):
    salvo = st.session_state.get(_SALVO, {})
    for chave in chaves:
        salvo.pop(chave, None)
        st.session_state.pop(chave, None)


def manter_validos(chave, opcoes):
    """Remove de um multiselect valores que não existem mais nas opções."""
    atual = st.session_state.get(chave, [])
    st.session_state[chave] = [v for v in atual if v in opcoes]


def _options(series):
    return sorted(str(value) for value in series.dropna().unique() if str(value).strip())


def _keep_valid_selection(key, options):
    manter_validos(key, options)


def _multiselect(label, key, options, format_func=str):
    _keep_valid_selection(key, options)
    return st.sidebar.multiselect(label, options=options, key=key, format_func=format_func)


def _rotulo_mes(valor):
    """'2026-05' (valor interno) -> '05/2026' (exibição)."""
    ano, _, mes = str(valor).partition("-")
    return f"{mes}/{ano}" if mes else str(valor)


KEY_DATA_INICIO = "global_data_inicio"
KEY_DATA_FIM = "global_data_fim"

CHAVES_GLOBAIS = [*FILTER_KEYS.values(), KEY_DATA_INICIO, KEY_DATA_FIM]


def periodo_mes_atual():
    """(1º dia, último dia) do mês corrente."""
    hoje = pd.Timestamp(date.today())
    return hoje.replace(day=1).date(), (hoje + pd.offsets.MonthEnd(0)).date()


def _definir_periodo(inicio, fim):
    # usado em on_click: roda antes dos widgets serem criados, então pode alterar a chave
    st.session_state[KEY_DATA_INICIO] = inicio
    st.session_state[KEY_DATA_FIM] = fim


def limpar_filtros():
    esquecer_estado(CHAVES_GLOBAIS + [KEY_FRETE_REGIAO, KEY_FRETE_TRANSP])


def aplicar_filtros(notas, itens):
    restaurar_estado()

    notas = notas.copy()
    itens = itens.copy()

    notas["data"] = pd.to_datetime(
        notas["data"],
        errors="coerce"
    ).dt.tz_localize(None)
    notas["mes"] = notas["data"].dt.strftime("%Y-%m")

    st.sidebar.header("Filtros globais")
    if st.sidebar.button("Limpar filtros", width="stretch"):
        limpar_filtros()
        st.rerun()

    uf = _multiselect("UF", FILTER_KEYS["uf"], _options(notas["uf_dest"]))
    mes = _multiselect(
        "Mês",
        FILTER_KEYS["mes"],
        _options(notas["mes"]),
        format_func=_rotulo_mes,
    )
    if mes:
        st.sidebar.caption("Com meses selecionados, o intervalo de datas é ignorado.")

    # padrão: mês atual (os botões abaixo e "Limpar filtros" voltam a ele)
    inicio_padrao, fim_padrao = periodo_mes_atual()

    datas_validas = notas["data"].dropna()
    primeira = datas_validas.min().date() if not datas_validas.empty else inicio_padrao
    ultima = datas_validas.max().date() if not datas_validas.empty else fim_padrao

    st.session_state.setdefault(KEY_DATA_INICIO, inicio_padrao)
    st.session_state.setdefault(KEY_DATA_FIM, fim_padrao)

    data_inicio_sel = st.sidebar.date_input(
        "Data Inicial",
        format="DD/MM/YYYY",
        key=KEY_DATA_INICIO,
        disabled=bool(mes),
    )

    data_fim_sel = st.sidebar.date_input(
        "Data Final",
        format="DD/MM/YYYY",
        key=KEY_DATA_FIM,
        disabled=bool(mes),
    )

    col_a, col_h, col_b = st.sidebar.columns(3)
    col_a.button(
        "Mês atual",
        width="stretch",
        on_click=_definir_periodo,
        args=(inicio_padrao, fim_padrao),
        disabled=bool(mes),
    )
    col_h.button(          # 24/11 (usuário): só o dia de hoje
        "Hoje",
        width="stretch",
        on_click=_definir_periodo,
        args=(date.today(), date.today()),
        disabled=bool(mes),
    )
    col_b.button(
        "Todos",
        width="stretch",
        on_click=_definir_periodo,
        args=(primeira, ultima),
        disabled=bool(mes),
    )

    if not mes and data_inicio_sel > data_fim_sel:
        st.sidebar.error("A data inicial é maior que a data final.")

    cliente = _multiselect("Cliente", FILTER_KEYS["cliente"], _options(notas["destinatario"]))
    produto = _multiselect("Produto", FILTER_KEYS["produto"], _options(itens["produto"]))

    salvar_estado(CHAVES_GLOBAIS)

    notas_filtradas = notas.copy()
    itens_filtrados = itens.copy()

    if uf:
        notas_filtradas = notas_filtradas[notas_filtradas["uf_dest"].astype(str).isin(uf)]

    if mes:
        notas_filtradas = notas_filtradas[notas_filtradas["mes"].astype(str).isin(mes)]
        periodos = [pd.Period(m, freq="M") for m in mes]
        periodo_ini = min(periodos).start_time.date()
        periodo_fim = max(periodos).end_time.date()
    else:
        notas_filtradas = notas_filtradas[
            (notas_filtradas["data"] >= pd.Timestamp(data_inicio_sel))
            &
            (notas_filtradas["data"] < pd.Timestamp(data_fim_sel) + pd.Timedelta(days=1))
        ]
        periodo_ini, periodo_fim = data_inicio_sel, data_fim_sel

    # período efetivo, para quem precisa filtrar outras fontes (ex.: fretes)
    st.session_state["periodo_efetivo"] = (periodo_ini, periodo_fim)

    if cliente:
        notas_filtradas = notas_filtradas[notas_filtradas["destinatario"].astype(str).isin(cliente)]

    itens_filtrados = itens_filtrados[itens_filtrados["numero"].isin(notas_filtradas["numero"])]

    if produto:
        itens_filtrados = itens_filtrados[itens_filtrados["produto"].astype(str).isin(produto)]
        notas_filtradas = notas_filtradas[notas_filtradas["numero"].isin(itens_filtrados["numero"])]

    return notas_filtradas, itens_filtrados, mes


# ---------------------------------------------------------
# FILTROS DA PÁGINA DE FRETES (mesma barra lateral das outras páginas)
# ---------------------------------------------------------
KEY_FRETE_REGIAO = "fretes_filter_regiao"
KEY_FRETE_TRANSP = "fretes_filter_transportadora"


def filtros_fretes(fretes):
    """Região e transportadora na barra lateral, com persistência entre páginas."""
    restaurar_estado()

    st.sidebar.divider()
    st.sidebar.subheader("Filtros de frete")

    regioes = _multiselect("Região", KEY_FRETE_REGIAO, sorted(fretes["REGIAO"].unique()))
    transportadoras = _multiselect(
        "Transportadora", KEY_FRETE_TRANSP, sorted(fretes["TRANSPORTADORA"].unique())
    )

    salvar_estado([KEY_FRETE_REGIAO, KEY_FRETE_TRANSP])
    return regioes, transportadoras
