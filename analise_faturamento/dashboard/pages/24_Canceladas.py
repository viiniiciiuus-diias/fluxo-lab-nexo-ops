"""Notas canceladas e inutilizadas (10/12, pedido do usuário: "ainda não apareceu as notas canceladas de hoje, não
aparece um lugar específico para as canceladas"; escolheu página própria no menu Controle).

Só leitura. O período vale pela data do CANCELAMENTO (a nota emitida ontem e cancelada hoje aparece em "hoje").
Antes, as canceladas só apareciam numa aba da Saúde dos dados, sem pedido nem boleto, e o Resumo do dia só conta as
canceladas entre as emitidas no dia. Regras em utils/canceladas.py.
"""
import sqlite3
from contextlib import closing
from datetime import date

import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import canceladas as C, pendencias, saude  # noqa: E402
from utils.auth import require_login  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.periodo import filtro_periodo  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Canceladas", page_icon="🚫", layout="wide")
require_login()
inject_card_css()
page_header("Notas canceladas e inutilizadas",
            "Pela data do cancelamento: o pedido de cada nota, o que aconteceu com ele e se tinha boleto.",
            "Análise Faturamento")


def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


inicio, fim = filtro_periodo("canceladas", primeira=date(2026, 1, 1))
hoje = date.today()
_nomes = pendencias.nomes_boletos()
bol_pasta = saude.boletos_por_nf(_nomes) if _nomes is not None else None
codigos = saude.ler_condicoes_sem_boleto(pendencias.ARQUIVO_CONDICOES)
with _ro() as conn:
    canc = C.lista(conn, inicio, fim, codigos, bol_pasta)
    canc_hoje = C.lista(conn, hoje, hoje, codigos, bol_pasta)
    inut = C.inutilizadas(conn, inicio, fim)

k = st.columns(4)
with k[0]:
    metric_card("canceladas hoje", len(canc_hoje), moeda(float(canc_hoje["Valor"].fillna(0).sum())) if len(canc_hoje)
                else "nenhuma", ajuda="Notas com o cancelamento feito hoje (mesmo emitidas em outro dia).")
with k[1]:
    metric_card("canceladas no período", len(canc), moeda(float(canc["Valor"].fillna(0).sum())))
with k[2]:
    em_aberto = int(canc["Situação do pedido"].str.startswith("em aberto").sum()) if len(canc) else 0
    metric_card("pedidos em aberto", em_aberto, "NF cancelada e o pedido sem NF nova nem cancelamento",
                ajuda="O pedido voltou para a lista do Faturar: refaturar ou cancelar o pedido (ficha do pedido).")
with k[3]:
    prov = int((inut["Provável cancelamento"] != "").sum()) if len(inut) else 0
    metric_card("inutilizadas no período", len(inut), f"{prov} provável(is) cancelamento(s)" if prov else "números pulados")

if _nomes is None:
    st.caption("A pasta de boletos da rede não abriu agora: a coluna \"Boletos na pasta\" ficou sem conferir.")

st.subheader("Canceladas")
if canc.empty:
    st.info("Nenhuma nota cancelada no período (pela data do cancelamento). Os XMLs de cancelamento entram pela pasta "
            "XML CANCELADAS E INUTILIZADAS (importação de 5 em 5 minutos).")
else:
    busca = st.text_input("Procurar (cliente, NF ou pedido)", key="canc_busca", placeholder="ex.: 281180 ou nome do cliente")
    vista = canc
    if busca.strip():
        texto = canc.astype(str).apply(lambda s: s.str.upper()).agg(" ".join, axis=1)
        vista = canc[texto.str.contains(busca.strip().upper(), regex=False)]
    st.caption("**Situação do pedido**: o que aconteceu depois (faturado em outra NF = refaturado; pedido cancelado; em "
               "aberto = ainda na lista do Faturar). **Boleto** = pela condição de pagamento do pedido (mesma regra da "
               "Saúde dos dados); **Boletos na pasta** = PDFs achados na pasta de boletos da rede.")
    dataframe_brl(vista, hide_index=True, width="stretch", height=min(560, 38 * len(vista) + 40), column_config={
        "NF": st.column_config.NumberColumn(format="%d"), "Pedido": st.column_config.NumberColumn(format="%d"),
        "Emissão": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        "Cancelada em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
        "Cliente": st.column_config.TextColumn(width="medium"),
        "Situação do pedido": st.column_config.TextColumn(width="medium"),
        "Justificativa": st.column_config.TextColumn(width="medium")})

st.subheader("Inutilizadas")
st.caption("Números de NF inutilizados na SEFAZ no período. Às vezes um cancelamento sai como inutilização: quando o "
           "Protheus mostrou um pedido com esse número de NF, a linha diz \"Provável cancelamento\".")
if inut.empty:
    st.caption("Nenhuma inutilização no período.")
else:
    st.dataframe(inut, hide_index=True, width="stretch", column_config={
        "NF": st.column_config.NumberColumn(format="%d"),
        "Pedido (Protheus)": st.column_config.NumberColumn(format="%d"),
        "Inutilizada em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
