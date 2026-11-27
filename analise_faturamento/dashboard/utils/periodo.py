"""Filtro de período padrão das páginas (24/11, pedido do usuário): "em todos os filtros, iniciar com o mês
completo e poder selecionar todos e apenas o dia atual".

`filtro_periodo` desenha De / Até + atalhos "Mês atual", "Hoje" e "Todos". Começa no mês atual (dia 1 até
hoje). Cópia igual em frete_analytics/src/utils/periodo.py (um projeto não importa o outro): mudar nos dois.
"""
from datetime import date

import streamlit as st


def _definir(k_ini, k_fim, inicio, fim):
    # on_click roda antes dos widgets serem desenhados: pode trocar o valor das chaves
    st.session_state[k_ini] = inicio
    st.session_state[k_fim] = fim


def mes_atual(hoje=None):
    hoje = hoje or date.today()
    return hoje.replace(day=1), hoje


def filtro_periodo(chave, primeira=None, ultima=None, rotulos=("De", "Até"), onde=None, compacto=False):
    """(inicio, fim) escolhidos. primeira/ultima: datas do "Todos" (o que existe nos dados).
    compacto=True: datas numa linha e atalhos embaixo (menu lateral)."""
    onde = onde or st
    hoje = date.today()
    k_ini, k_fim = f"{chave}_inicio", f"{chave}_fim"
    ini_mes, fim_mes = mes_atual(hoje)
    st.session_state.setdefault(k_ini, ini_mes)
    st.session_state.setdefault(k_fim, fim_mes)
    todos = (primeira or date(hoje.year, 1, 1), max(ultima or hoje, hoje))
    if compacto:
        c = onde.columns(2) + onde.columns(3)
    else:
        c = onde.columns([1, 1, 0.7, 0.55, 0.55], vertical_alignment="bottom")
    inicio = c[0].date_input(rotulos[0], key=k_ini, format="DD/MM/YYYY")
    fim = c[1].date_input(rotulos[1], key=k_fim, format="DD/MM/YYYY")
    c[2].button("Mês atual", key=f"{chave}_b_mes", on_click=_definir, args=(k_ini, k_fim, ini_mes, fim_mes),
                width="stretch")
    c[3].button("Hoje", key=f"{chave}_b_hoje", on_click=_definir, args=(k_ini, k_fim, hoje, hoje), width="stretch")
    c[4].button("Todos", key=f"{chave}_b_todos", on_click=_definir, args=(k_ini, k_fim, *todos), width="stretch",
                help="Todo o período com dados")
    if inicio > fim:
        onde.warning("A data inicial é maior que a final.")
    return inicio, fim
