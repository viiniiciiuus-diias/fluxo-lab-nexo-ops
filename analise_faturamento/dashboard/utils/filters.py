import html
from datetime import date

import pandas as pd
import streamlit as st


# 14/12 (usuário: revisão dos filtros globais). Os filtros saíram do menu lateral e viraram uma barra no topo de
# cada página, e cada página guarda os SEUS filtros (antes, escolher um cliente em Vendas filtrava também CFOPs e
# Regiões sem a pessoa ver). As contas são as mesmas: só mudaram o lugar e as chaves. As chaves levam o nome da
# página; FILTER_KEYS/KEY_DATA_* continuam como o "molde" (sem prefixo) para quem precisar do nome.
FILTER_KEYS = {
    "uf": "global_filter_uf",
    "mes": "global_filter_mes",
    "cliente": "global_filter_cliente",
    "produto": "global_filter_produto",
}


def _chaves(pagina):
    """Chaves dos widgets desta página."""
    k = {nome: f"{pagina}__{chave}" for nome, chave in FILTER_KEYS.items()}
    k["inicio"], k["fim"] = f"{pagina}__global_data_inicio", f"{pagina}__global_data_fim"
    return k


def _pagina_que_chamou(profundidade=2):
    import sys
    from pathlib import Path
    arquivo = sys._getframe(profundidade).f_globals.get("__file__") or "pagina"
    return Path(arquivo).stem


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


def _multiselect(label, key, options, format_func=str, onde=None):
    _keep_valid_selection(key, options)
    return (onde or st).multiselect(label, options=options, key=key, format_func=format_func, placeholder="Todos")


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


def _definir_periodo(k_ini, k_fim, inicio, fim):
    # usado em on_click: roda antes dos widgets serem criados, então pode alterar a chave
    st.session_state[k_ini] = inicio
    st.session_state[k_fim] = fim


def limpar_filtros(pagina=None):
    k = _chaves(pagina or _pagina_que_chamou())
    esquecer_estado(list(k.values()) + [f"{pagina}__{KEY_FRETE_REGIAO}", f"{pagina}__{KEY_FRETE_TRANSP}"])


def _data(d):
    return pd.Timestamp(d).strftime("%d/%m/%Y")


def resumo_filtros(k, padrao):
    """Texto curto com o que está filtrando (vai no título da barra; aparece mesmo com ela fechada)."""
    ss = st.session_state
    partes = []
    meses = ss.get(k["mes"]) or []
    if meses:
        partes.append("Mês " + ", ".join(_rotulo_mes(m) for m in meses))
    else:
        ini, fim = ss.get(k["inicio"], padrao[0]), ss.get(k["fim"], padrao[1])
        partes.append(_data(ini) if ini == fim else f"{_data(ini)} a {_data(fim)}")
    for nome, rot in (("uf", "UF"), ("cliente", "Cliente"), ("produto", "Produto"), ("forma", "Forma"),
                      ("condicao", "Condição")):
        v = (ss.get(k[nome]) or []) if nome in k else []
        if v:
            partes.append(f"{rot}: {v[0]}" + (f" +{len(v) - 1}" if len(v) > 1 else ""))
    return partes


def rotulos_condicao(numeros, condicoes, codigos=()):
    """16/12: (forma, condição) de cada NF para o filtro: {nf: condição do pedido} -> textos dos relatórios."""
    from . import vendas_condicao as VC
    formas, conds = [], []
    for n in numeros:
        try:
            c = condicoes.get(int(n))
        except (TypeError, ValueError):
            c = None
        formas.append(VC.forma_de_pagamento(c, codigos))
        conds.append(VC.SEM_PEDIDO if c is None else (VC.sem_codigo(c) or VC.NAO_LIDA))
    return formas, conds


def aplicar_filtros(notas, itens, pagina=None, condicoes=None, codigos=()):
    """Barra de filtros no topo da página (período, UF, mês, cliente, produto). Devolve (notas, itens, meses).
    `condicoes` ({nf: condição do pedido}, 16/12): mostra também forma e condição de pagamento (só quem passar)."""
    pagina = pagina or _pagina_que_chamou()
    k = _chaves(pagina)
    if condicoes is not None:
        k["forma"], k["condicao"] = f"{pagina}__filtro_forma", f"{pagina}__filtro_condicao"
    restaurar_estado()

    notas = notas.copy()
    itens = itens.copy()

    notas["data"] = pd.to_datetime(
        notas["data"],
        errors="coerce"
    ).dt.tz_localize(None)
    notas["mes"] = notas["data"].dt.strftime("%Y-%m")

    # padrão: mês atual (os botões abaixo e "Limpar filtros" voltam a ele)
    inicio_padrao, fim_padrao = periodo_mes_atual()

    datas_validas = notas["data"].dropna()
    primeira = datas_validas.min().date() if not datas_validas.empty else inicio_padrao
    ultima = datas_validas.max().date() if not datas_validas.empty else fim_padrao

    st.session_state.setdefault(k["inicio"], inicio_padrao)
    st.session_state.setdefault(k["fim"], fim_padrao)

    partes = resumo_filtros(k, (inicio_padrao, fim_padrao))
    ss = st.session_state
    filtro_ativo = (any(ss.get(k[n]) for n in ("uf", "mes", "cliente", "produto", "forma", "condicao") if n in k)
                    or (ss[k["inicio"]], ss[k["fim"]]) != (inicio_padrao, fim_padrao))
    # título fixo (se o título muda, o Streamlit fecha a caixa a cada escolha); o resumo vai logo abaixo, sempre à vista
    barra = st.expander("Filtros desta página", icon=":material/filter_alt:", expanded=False,
                        key=f"{pagina}__barra_filtros", on_change="rerun")
    with barra:
        c = st.columns([1.1, 1.1, 0.7, 0.5, 0.5, 0.9], vertical_alignment="bottom")
        mes = st.session_state.get(k["mes"]) or []
        data_inicio_sel = c[0].date_input("De", format="DD/MM/YYYY", key=k["inicio"], disabled=bool(mes))
        data_fim_sel = c[1].date_input("Até", format="DD/MM/YYYY", key=k["fim"], disabled=bool(mes))
        c[2].button("Mês atual", width="stretch", on_click=_definir_periodo,
                    args=(k["inicio"], k["fim"], inicio_padrao, fim_padrao), disabled=bool(mes), key=f"{pagina}__b_mes")
        c[3].button("Hoje", width="stretch", on_click=_definir_periodo,     # 24/11 (usuário): só o dia de hoje
                    args=(k["inicio"], k["fim"], date.today(), date.today()), disabled=bool(mes), key=f"{pagina}__b_hoje")
        c[4].button("Todos", width="stretch", on_click=_definir_periodo,
                    args=(k["inicio"], k["fim"], primeira, ultima), disabled=bool(mes), key=f"{pagina}__b_todos")
        limpar = c[5].button("Limpar filtros", width="stretch", key=f"{pagina}__b_limpar",
                             icon=":material/filter_alt_off:", disabled=not filtro_ativo)
        c2 = st.columns(4)
        uf = _multiselect("UF", k["uf"], _options(notas["uf_dest"]), onde=c2[0])
        mes = _multiselect("Mês (no lugar do período)", k["mes"], _options(notas["mes"]), format_func=_rotulo_mes,
                           onde=c2[1])
        cliente = _multiselect("Cliente", k["cliente"], _options(notas["destinatario"]), onde=c2[2])
        produto = _multiselect("Produto", k["produto"], _options(itens["produto"]), onde=c2[3])
        forma = condicao = []
        if condicoes is not None:
            # 16/12 (usuário): filtro por condição de pagamento (a do PDF do pedido ligado à NF)
            notas["_forma"], notas["_condicao"] = rotulos_condicao(notas["numero"], condicoes, codigos)
            c3 = st.columns(2)
            forma = _multiselect("Forma de pagamento", k["forma"], _options(notas["_forma"]), onde=c3[0])
            condicao = _multiselect("Condição de pagamento", k["condicao"], _options(notas["_condicao"]), onde=c3[1])
        if mes:
            st.caption("Com meses escolhidos, o período De/Até não vale.")
        if not mes and data_inicio_sel > data_fim_sel:
            st.error("A data inicial é maior que a data final.")
        st.caption("Estes filtros valem só para esta página (cada página guarda os seus).")
    st.html('<p class="cr-filtros-ativos"><span>Mostrando:</span> '
            + " · ".join(f"<b>{html.escape(p)}</b>" for p in partes)
            + ("" if filtro_ativo else ' <i>(padrão: mês atual)</i>') + "</p>")
    if limpar:
        limpar_filtros(pagina)
        st.rerun()

    salvar_estado(list(k.values()))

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
    st.session_state["filtros_efetivos"] = {"uf": list(uf), "cliente": list(cliente)}

    if cliente:
        notas_filtradas = notas_filtradas[notas_filtradas["destinatario"].astype(str).isin(cliente)]
    if forma:
        notas_filtradas = notas_filtradas[notas_filtradas["_forma"].isin(forma)]
    if condicao:
        notas_filtradas = notas_filtradas[notas_filtradas["_condicao"].isin(condicao)]
    notas_filtradas = notas_filtradas.drop(columns=["_forma", "_condicao"], errors="ignore")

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


def filtros_fretes(fretes, pagina=None):
    """Região e transportadora, logo abaixo da barra de filtros da página, com persistência ao voltar."""
    pagina = pagina or _pagina_que_chamou()
    k_reg, k_tr = f"{pagina}__{KEY_FRETE_REGIAO}", f"{pagina}__{KEY_FRETE_TRANSP}"
    restaurar_estado()
    c = st.columns(2)
    regioes = _multiselect("Região do frete", k_reg, sorted(fretes["REGIAO"].unique()), onde=c[0])
    transportadoras = _multiselect("Transportadora", k_tr, sorted(fretes["TRANSPORTADORA"].unique()), onde=c[1])
    salvar_estado([k_reg, k_tr])
    return regioes, transportadoras
