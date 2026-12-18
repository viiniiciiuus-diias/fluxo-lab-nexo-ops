"""Previsão de faturamento (27/11, pedido do usuário). Modelo e validação em utils/previsao.py.
08/12: feriados fora dos dias úteis, previsões gravadas (utils/previsoes_db.py) e aba "Qualidade do modelo"."""
import sqlite3
from contextlib import closing

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Previsão de faturamento", page_icon="📈", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils import previsao as P  # noqa: E402
from utils import previsoes_db as PDB  # noqa: E402
from utils.data_loader import carregar_dados  # noqa: E402
from utils.operation_pages import moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.portal import abas_da_pagina  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402
from utils.visual import PALETA, VERMELHO  # noqa: E402

inject_card_css()
page_header("Previsão de faturamento", "Quanto o mês deve fechar, com faixa de confiança, quanto o modelo erra no passado e "
            "o que já está a caminho (pedidos liberados).", "Análise Faturamento")

notas, itens, _, _ = carregar_dados()      # todo o histórico (a previsão não usa o filtro de período)
serie = P.serie_diaria(notas, itens)
if len(serie) < 60:
    st.info("Histórico curto demais para prever (menos de 60 dias úteis).")
    st.stop()

prev = P.prever_mes(serie)
prox = P.prever_proximo_mes(serie)
bt = P.backtest(serie)
precisao = P.resumo_backtest(bt)
with closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)) as conn:
    cart = P.carteira(conn)

mes_txt = prev["inicio"].strftime("%m/%Y")
dia_ref = min(precisao, key=lambda c: abs(c - prev["dias_passados"])) if precisao else None
COLS_BT = {"Previsto (P50)": st.column_config.NumberColumn(format="R$ %.0f"),
           "P10": st.column_config.NumberColumn(format="R$ %.0f"), "P90": st.column_config.NumberColumn(format="R$ %.0f"),
           "Real": st.column_config.NumberColumn(format="R$ %.0f"),
           "Erro %": st.column_config.NumberColumn(format="%+.1f%%"),
           "Dentro da faixa": st.column_config.CheckboxColumn()}

abas = abas_da_pagina("Previsao", [("previsao", "Previsão"), ("qualidade", "Qualidade do modelo")])


def aba_previsao():
    c = st.columns(4)
    with c[0]:
        metric_card(f"Faturado em {mes_txt}", moeda(prev["faturado"]),
                    f"{prev['dias_passados']} de {prev['dias_uteis_mes']} dias úteis · faltam {prev['dias_restantes']}",
                    ajuda="Valor cobrado das notas de venda do mês até agora (mesmo número da página principal). "
                          "Dias úteis = segunda a sexta sem os feriados.")
    with c[1]:
        metric_card("Previsão de fechamento", moeda(prev["p50"]),
                    f"provável entre {moeda(prev['p10'])} e {moeda(prev['p90'])}",
                    ajuda="Mediana de 5.000 simulações do resto do mês (P50). A faixa é P10–P90: 8 em cada 10 simulações "
                          "fecharam dentro dela.")
    with c[2]:
        valor_cart = float(cart["Valor"].sum()) if not cart.empty else 0.0
        metric_card("Pedidos a caminho", moeda(valor_cart), f"{int(cart['Pedidos'].sum()) if not cart.empty else 0} "
                    "pedidos liberados ainda sem NF",
                    ajuda="Valor dos pedidos da fila que ainda não viraram nota (aguardando separação, separados e "
                          "liberados para faturamento). É faturamento que já está a caminho.")
    with c[3]:
        if dia_ref is not None:
            erro, dentro, n_meses = precisao[dia_ref]
            metric_card("Erro médio do modelo", f"{erro:.0f}%".replace(".", ","),
                        f"no {dia_ref}º dia útil, em {n_meses} meses · real na faixa {dentro:.0f}% das vezes",
                        ajuda="Backtest: o modelo foi rodado nos meses passados como se fosse aquele dia útil, sem ver o "
                              "futuro, e comparado com o que realmente fechou. Erro = WAPE (soma dos erros ÷ soma do "
                              "real). Detalhe na aba Qualidade do modelo.")
        else:
            metric_card("Erro médio do modelo", "—", "histórico curto para validar")

    # ------------------------------------------------------------ gráfico do mês (leque)
    st.subheader(f"{mes_txt}: acumulado e previsão")
    no_mes = serie[(serie.index >= prev["inicio"]) & (serie.index <= pd.Timestamp.today().normalize())]
    acum = no_mes.cumsum()
    faixa = P.faixa_acumulada(prev)
    fig = go.Figure()
    if not faixa.empty:
        x_f = [acum.index[-1]] + list(faixa["dia"]) if not acum.empty else list(faixa["dia"])
        base = [prev["faturado"]] if not acum.empty else []
        fig.add_trace(go.Scatter(x=x_f, y=base + list(faixa["p90"]), mode="lines", line=dict(width=0),
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x_f, y=base + list(faixa["p10"]), mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor="rgba(140,148,163,0.25)", name="Faixa provável (P10–P90)",
                                 hovertemplate="%{y:,.2f}<extra>P10</extra>"))
        fig.add_trace(go.Scatter(x=x_f, y=base + list(faixa["p50"]), mode="lines",
                                 line=dict(dash="dash", color=PALETA[1]),
                                 name="Previsão (P50)", hovertemplate="%{y:,.2f}<extra>P50</extra>"))
    fig.add_trace(go.Scatter(x=acum.index, y=acum.values, mode="lines+markers", line=dict(color=VERMELHO, width=3),
                             name="Faturado (acumulado)", hovertemplate="%{y:,.2f}<extra>faturado</extra>"))
    fig.update_layout(height=380, separators=",.", yaxis_title="R$", legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig, width="stretch")
    st.caption(f"Conta simples de analista (\"ritmo\": faturado ÷ dias úteis passados × dias úteis do mês): "
               f"{moeda(prev['ritmo_simples'])}. A previsão usa o padrão de cada dia da semana e a variação dos meses, e "
               "mostra a incerteza em vez de um número só.")

    # ------------------------------------------------------------ meses e próximo mês
    st.subheader("Meses e próximo mês")
    mensal = serie.resample("MS").sum()
    mensal = mensal[mensal.index < prev["inicio"]]
    fig2 = go.Figure()
    fig2.add_trace(go.Bar(x=mensal.index.strftime("%m/%Y"), y=mensal.values, name="Fechado", marker_color=PALETA[0],
                          hovertemplate="%{y:,.2f}<extra></extra>"))
    for rotulo, p, cor in ((mes_txt, prev, PALETA[1]), (prox["inicio"].strftime("%m/%Y"), prox, PALETA[2])):
        fig2.add_trace(go.Bar(x=[rotulo], y=[p["p50"]], name=f"{rotulo} (previsão)", marker_color=cor,
                              error_y=dict(type="data", symmetric=False, array=[p["p90"] - p["p50"]],
                                           arrayminus=[p["p50"] - p["p10"]]),
                              hovertemplate=f"P50 %{{y:,.2f}}<br>P10 {p['p10']:,.0f} · P90 {p['p90']:,.0f}<extra></extra>"))
    fig2.update_layout(height=360, separators=",.", yaxis_title="R$", xaxis_type="category",
                       legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig2, width="stretch")
    st.caption(f"{prox['inicio']:%m/%Y}: provável {moeda(prox['p50'])}, entre {moeda(prox['p10'])} e "
               f"{moeda(prox['p90'])} ({prox['dias_uteis']} dias úteis, já sem os feriados). A faixa é larga porque falta "
               "o mês inteiro.")

    if not cart.empty:
        with st.expander("Pedidos a caminho, por situação"):
            st.dataframe(cart, hide_index=True, width="stretch",
                         column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})

    with st.expander("Como o modelo funciona (e seus limites)"):
        st.markdown(
            "- **Simulação (Monte Carlo):** os dias úteis que faltam são sorteados 5.000 vezes a partir de dias reais dos "
            "últimos 120 dias úteis, sempre do mesmo dia da semana. Cada simulação também sorteia o \"humor\" do mês "
            "(quanto os meses passados ficaram acima ou abaixo da média). O resultado é uma distribuição de fechamentos "
            "possíveis.\n"
            "- **P50** é o meio (metade das simulações fecha acima, metade abaixo). **P10–P90** é a faixa onde ficaram 8 "
            "em cada 10 simulações.\n"
            "- **Por que não só a média:** o faturamento diário tem pedidos grandes que dobram um dia; a média sozinha "
            "esconde o risco. A faixa mostra quanto pode variar.\n"
            "- **Feriados:** não contam como dia útil (lista em `config/feriados.txt`; feriado municipal ou dia sem "
            "expediente pode ser acrescentado lá).\n"
            "- **Validado no passado** e, desde 08/12/2026, **com as previsões gravadas** (aba Qualidade do modelo).\n"
            "- **Limites:** cerca de 9 meses de histórico (sem efeito de ano, como dezembro/janeiro) e o modelo supõe que "
            "o futuro se parece com os últimos meses. Um pedido fora do comum muda tudo.")


def aba_qualidade():
    st.subheader("Placar real: o que o modelo disse na hora x o que fechou")
    st.caption("Desde 08/12/2026 a previsão de cada dia útil é gravada (a da manhã, só com os dias anteriores), com a "
               "versão do modelo. Quando o mês fecha, ela é comparada com o real: é a prova de que o modelo acerta, não "
               "só no teste do passado. O real é recalculado na hora (nota cancelada depois entra na conta).")
    gravadas = PDB.ler()
    pl = PDB.placar(gravadas, serie)
    res = PDB.resumo_placar(pl)
    if gravadas.empty:
        st.info("Nenhuma previsão gravada ainda. A importação automática grava a do dia (uma vez por dia útil).")
    else:
        mes_res = res[(res["alvo"] == "mes") & (res["versao"] == P.VERSAO_MODELO)]
        q = st.columns(3)
        with q[0]:
            metric_card("Previsões gravadas", f"{len(gravadas)}",
                        f"desde {gravadas['feita_em'].min():%d/%m/%Y} · versão {P.VERSAO_MODELO}")
        with q[1]:
            if mes_res.empty:
                metric_card("Erro real (WAPE)", "—", "aguardando o 1º mês fechado com previsão gravada")
            else:
                r0 = mes_res.iloc[0]
                metric_card("Erro real (WAPE)", f"{r0['wape']:.1f}%".replace(".", ","),
                            f"{int(r0['previsoes'])} previsões em {int(r0['meses'])} mês(es) fechado(s)")
        with q[2]:
            if mes_res.empty:
                metric_card("Real dentro da faixa", "—", "aguardando o 1º mês fechado")
            else:
                metric_card("Real dentro da faixa", f"{mes_res.iloc[0]['dentro_pct']:.0f}%",
                            "o esperado para P10–P90 é perto de 80%")
        atual = gravadas[(gravadas["alvo"] == "mes") & (gravadas["mes_ref"] == prev["inicio"].strftime("%Y-%m"))]
        if not atual.empty:
            st.markdown(f"**{mes_txt}: como a previsão mudou a cada dia**")
            fig3 = go.Figure()
            fig3.add_trace(go.Scatter(x=atual["feita_em"], y=atual["p90"], mode="lines", line=dict(width=0),
                                      showlegend=False, hoverinfo="skip"))
            fig3.add_trace(go.Scatter(x=atual["feita_em"], y=atual["p10"], mode="lines", line=dict(width=0),
                                      fill="tonexty", fillcolor="rgba(140,148,163,0.25)", name="Faixa P10–P90",
                                      hovertemplate="%{y:,.2f}<extra>P10</extra>"))
            fig3.add_trace(go.Scatter(x=atual["feita_em"], y=atual["p50"], mode="lines+markers",
                                      line=dict(color=VERMELHO, width=2), name="Previsão do dia (P50)",
                                      hovertemplate="%{y:,.2f}<extra>P50</extra>"))
            fig3.update_layout(height=300, separators=",.", yaxis_title="R$", legend=dict(orientation="h", y=-0.25))
            st.plotly_chart(fig3, width="stretch")
        if not pl.empty:
            st.markdown("**Previsões de meses já fechados**")
            st.dataframe(
                pl.assign(feita_em=pl["feita_em"].dt.strftime("%d/%m/%Y"))[
                    ["feita_em", "alvo", "mes_ref", "versao", "p10", "p50", "p90", "real", "erro_pct", "dentro"]],
                hide_index=True, width="stretch", column_config={
                    "feita_em": "Feita em", "alvo": "Alvo", "mes_ref": "Mês", "versao": "Versão",
                    "p10": st.column_config.NumberColumn("P10", format="R$ %.0f"),
                    "p50": st.column_config.NumberColumn("P50", format="R$ %.0f"),
                    "p90": st.column_config.NumberColumn("P90", format="R$ %.0f"),
                    "real": st.column_config.NumberColumn("Real", format="R$ %.0f"),
                    "erro_pct": st.column_config.NumberColumn("Erro %", format="%+.1f%%"),
                    "dentro": st.column_config.CheckboxColumn("Dentro da faixa")})

    st.subheader("Teste no passado (backtest)")
    st.caption("Para cada mês fechado, o modelo foi rodado como se fosse o 5º, 10º e 15º dia útil, usando só o que se "
               "sabia até ali. Erro % = (previsto − real) ÷ real. O resumo usa o WAPE (soma dos erros ÷ soma do real), "
               "que pesa cada mês pelo tamanho dele.")
    if bt.empty:
        st.info("Histórico curto para validar.")
        return
    st.markdown("  \n".join(f"**{c}º dia útil:** erro {e:.1f}% · real na faixa {d:.0f}% · {n} meses".replace(".", ",")
                            for c, (e, d, n) in sorted(precisao.items())))
    st.dataframe(bt, hide_index=True, width="stretch", column_config=COLS_BT)


if "previsao" in abas:
    with abas["previsao"]:
        aba_previsao()
if "qualidade" in abas:
    with abas["qualidade"]:
        aba_qualidade()
