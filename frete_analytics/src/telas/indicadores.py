"""(24/11: virou uma aba da página Cotações, src/pages/1_Cotacoes.py.) Tela: indicadores das cotações registradas no sistema (10/11)."""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


from cotacao import registro  # noqa: E402
from utils.formato import SEPARADORES, pct, tabela  # noqa: E402

st.caption(
    "Tudo aqui vem das cotações registradas no sistema (páginas Cotacao e Cotacoes em aberto) e do que a "
    "página Atualizar planilha gravou na planilha OFICIAL. Lançamentos feitos à mão na planilha e cotações "
    "anteriores ao registro (antes de 06/11) não entram."
)

with registro.conectar() as conn:
    meses = pd.DataFrame(registro.indicadores_por_mes(conn))
    por_transp = pd.DataFrame(registro.resposta_por_transportadora_mes(conn))

if meses.empty:
    st.info("Nenhuma cotação registrada ainda.")
    st.stop()

atual = meses.iloc[0]
c = st.columns(4)
c[0].metric(f"Cotações em {atual['mes'][5:]}/{atual['mes'][:4]}", int(atual["cotacoes"]))
c[1].metric("Taxa de resposta", pct(atual["taxa_resposta"]) if pd.notna(atual["taxa_resposta"]) else "—",
            help="Propostas respondidas sobre as pedidas (\"não cotei\" fica fora).")
c[2].metric("NFs gravadas na planilha", int(atual["nfs_gravadas"]))
c[3].metric("Frete vindo da cotação", pct(atual["pct_cotacao"]) if pd.notna(atual["pct_cotacao"]) else "—",
            help="Cotação ou rateio, sem digitar. O resto foi digitado na prévia ou ficou vazio.")

st.subheader("Por mês")
st.dataframe(tabela(meses.rename(columns={
    "mes": "Mês", "cotacoes": "Cotações", "pedidas": "Propostas pedidas", "taxa_resposta": "Taxa de resposta %",
    "nfs_gravadas": "NFs gravadas", "da_cotacao": "Frete da cotação", "do_rateio": "Do rateio",
    "digitado": "Digitado", "vazio": "Vazio", "pct_cotacao": "Sem digitar %"})),
    hide_index=True, width="stretch")

st.subheader("Resposta das transportadoras")
if por_transp.empty:
    st.caption("Sem propostas registradas.")
else:
    por_transp["transportadora"] = por_transp["transportadora"].map(
        lambda n: registro.NOME_NA_PLANILHA.get(n, n.title()))
    fig = px.bar(por_transp.sort_values("mes"), x="mes", y="taxa", color="transportadora", barmode="group",
                 labels={"mes": "Mês", "taxa": "Taxa de resposta (%)", "transportadora": "Transportadora"},
                 text="taxa")
    fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside")
    fig.update_layout(separators=SEPARADORES, yaxis_range=[0, 110])
    # 25/11: "2026-11" era lido como data e o eixo mostrava "00:00:00 Nov 1, 2026"; agora é categoria 11/2026
    fig.update_xaxes(type="category", tickvals=sorted(por_transp["mes"].unique()),
                     ticktext=[f"{m[5:]}/{m[:4]}" for m in sorted(por_transp["mes"].unique())])
    st.plotly_chart(fig, width="stretch")
    st.dataframe(tabela(por_transp.rename(columns={
        "mes": "Mês", "transportadora": "Transportadora", "pedidas": "Pedidas", "respondeu": "Respondeu",
        "taxa": "Taxa de resposta %", "valor_medio": "Valor médio (R$)", "prazo_medio": "Prazo médio (dias)"})),
        hide_index=True, width="stretch")
