"""Painel Fitora (filial 0002): faturamento, produtos, clientes e pedidos de influencer (10/11)."""

from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import fitora
from utils.acesso import esta_maquina
from utils.portal import abas_da_pagina, usuario
from utils.auth import require_login
from utils.operation_pages import moeda
from utils.ui import inject_card_css, metric_card, page_header

st.set_page_config(page_title="Fitora", page_icon="🏪", layout="wide")
require_login()
inject_card_css()
quem = (usuario() or {}).get("login", "") or "este computador"
page_header(
    "Fitora",
    "Filial 0002: faturamento, produtos, clientes e marketing/influencer, lidos das DANFEs em PDF da pasta "
    "NOTAS FITORA.",
    "Análise Faturamento",
)


@st.cache_data(ttl=300, show_spinner="Carregando as notas da Fitora...")
def dados(versao):
    return fitora.carregar()


versao = fitora.DB_FITORA.stat().st_mtime if fitora.DB_FITORA.exists() else 0
notas_todas, itens_todos = dados(versao)

with st.sidebar:
    st.header("Fitora")
    if esta_maquina() and st.button("Ler DANFEs novas agora", width="stretch",
                                    help="A importação automática (a cada 5 min) já faz isto."):
        from scripts.ler_danfe_fitora import varrer

        with st.spinner("Lendo a pasta NOTAS FITORA..."):
            try:
                r = varrer(log=lambda *_: None)
                st.session_state["fitora_msg"] = (f"{r['novas']} nota(s) nova(s), {r['repetidas']} repetida(s), "
                                                    f"{r['erros']} erro(s).")
            except Exception as erro:
                st.session_state["fitora_msg"] = f"Falhou: {type(erro).__name__}: {erro}"
        st.cache_data.clear()
        st.rerun()
    if st.session_state.get("fitora_msg"):
        st.caption(st.session_state.pop("fitora_msg"))

if notas_todas.empty:
    st.info("Ainda não há notas lidas. A leitura das DANFEs roda com a importação automática (ou pelo botão "
            "no menu lateral).")
    st.stop()

hoje = date.today()
from utils.periodo import filtro_periodo  # noqa: E402   (24/11: começa no mês atual; atalhos hoje e todos)

inicio, fim = filtro_periodo("fitora", primeira=notas_todas["data"].min().date(), ultima=notas_todas["data"].max().date())
notas, itens = fitora.filtrar(notas_todas, itens_todos, inicio, fim)
r = fitora.resumo(notas)

linha = st.columns(5)
with linha[0]:
    metric_card("Notas faturadas", r["notas"],
                f"{r['notas_venda']} venda · {r['notas_mkt']} marketing/influencer"
                + (f" · {r['notas_transf']} transferência" if r.get("notas_transf") else "")
                + (f" · {r['a_classificar']} a classificar" if r["a_classificar"] else ""))
with linha[1]:
    metric_card("Faturamento (valor cobrado)", moeda(r["faturamento"]), f"{r['notas_venda']} notas de venda")
with linha[2]:
    metric_card("Clientes (lojas)", r["clientes"],
                f"CNPJs de {r['empresas']} empresa(s) · ticket médio {moeda(r['ticket_medio'])}")
with linha[3]:
    metric_card("Bonificações", moeda(r["bonificacoes"]), "remessas + itens bonificados nas vendas")
with linha[4]:
    metric_card("Marketing/Influencer", r["notas_mkt"],
                f"nota(s) para {r['destinatarios_mkt']} destinatário(s) · {moeda(r['valor_mkt'])}")

st.caption(f"{r['notas']} nota(s) no período: {r['notas_venda']} de venda, {r['notas_mkt']} de marketing/influencer"
           + (f", {r['notas_transf']} de transferência (fora do faturamento)" if r.get("notas_transf") else "")
           + (f", **{r['a_classificar']} a classificar** (aba Classificar notas)" if r["a_classificar"] else "") + ".")

st.caption(
    "Faturamento = valor das notas de venda menos os itens bonificados dentro delas (mesma regra da matriz). "
    "Limite: a DANFE não diz se a nota foi cancelada depois de emitida."
    + (f" {r['itens_incompletos']} nota(s) com itens incompletos na leitura (o total da nota está certo)."
       if r["itens_incompletos"] else "")
)

# 03/12 (usuário): relatório à parte da Fitora, do período escolhido acima (o mesmo da página Relatórios)
with st.expander("📊 Relatório da Fitora (Excel e PDF)"):
    st.caption("Lojas (ranking), empresas, UF, marketing/influencers, produtos, transferências e todas as notas, do período "
               "escolhido acima. Também na página Relatórios, tipo \"Fitora\".")
    _ass = (str(inicio), str(fim))
    if st.button("Preparar Excel e PDF", key="nut_rel_preparar"):
        from utils import relatorio_fitora as _rn, relatorios as _rel
        with st.spinner("Gerando os arquivos..."):
            _r = _rn.montar(notas_todas, itens_todos, inicio, fim)
            _p = _rel.periodo_texto(inicio, fim)
            st.session_state["nut_rel"] = {
                "assinatura": _ass, "xlsx": _rel.gerar_excel([_r], "Relatório Fitora", _p),
                "pdf": _rel.gerar_pdf([_r], "Relatório Fitora", _p),
                "nome_xlsx": _rel.nome_arquivo("Relatorio Fitora", inicio, fim, "xlsx"),
                "nome_pdf": _rel.nome_arquivo("Relatorio Fitora", inicio, fim, "pdf")}
    _pronto = st.session_state.get("nut_rel")
    if _pronto and _pronto["assinatura"] == _ass:
        b1, b2 = st.columns(2)
        b1.download_button("⬇️ Excel", _pronto["xlsx"], file_name=_pronto["nome_xlsx"], width="stretch", key="nut_rel_xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        b2.download_button("⬇️ PDF", _pronto["pdf"], file_name=_pronto["nome_pdf"], mime="application/pdf",
                           width="stretch", key="nut_rel_pdf")

# 03/12 (usuário): só as abas liberadas no perfil (sub-liberação; sem nenhuma marcada, todas)
abas = abas_da_pagina("Fitora", [
    ("faturamento", "Faturamento"), ("produtos", "Produtos"), ("clientes", "Clientes"),
    ("marketing", "Marketing/Influencer"),
    ("classificar", "Classificar notas" + (f" :red-badge[{r['a_classificar']}]" if r["a_classificar"] else "")),
    ("notas", "Notas")])

if "faturamento" in abas:
    with abas["faturamento"]:
        mensal = fitora.por_mes(notas)
        if mensal.empty:
            st.info("Nenhuma venda no período.")
        else:
            mensal = mensal.assign(mes=mensal["mes"].str[5:7] + "/" + mensal["mes"].str[:4])   # 2026-05 -> 05/2026
            fig = px.bar(mensal, x="mes", y="faturamento", text="faturamento",
                         labels={"mes": "Mês", "faturamento": "Faturamento (R$)"})
            fig.update_xaxes(type="category")
            fig.update_traces(texttemplate="R$ %{text:,.0f}")
            fig.update_layout(separators=",.", yaxis_tickformat=",.0f")
            st.plotly_chart(fig, width="stretch")
            st.dataframe(mensal, hide_index=True, width="stretch", column_config={
                "mes": "Mês", "faturamento": st.column_config.NumberColumn("Faturamento", format="R$ %.2f"),
                "notas": "Notas", "clientes": "Clientes"})
            por_uf = (notas[notas["tipo"] == "venda"].groupby("uf")["valor_cobrado"].sum()
                      .reset_index().sort_values("valor_cobrado", ascending=False))
            st.subheader("Por UF")
            st.dataframe(por_uf, hide_index=True, width="stretch", column_config={
                "uf": "UF", "valor_cobrado": st.column_config.NumberColumn("Faturamento", format="R$ %.2f")})

if "produtos" in abas:
    with abas["produtos"]:
        prods = fitora.produtos(itens)
        st.caption("Itens de venda (sem bonificação), pelo valor líquido. Código como na DANFE.")
        c1, c2 = st.columns(2)
        top = prods.head(15)
        if not top.empty:
            fig = px.bar(top.sort_values("valor"), x="valor", y="descricao", orientation="h",
                         labels={"valor": "Valor (R$)", "descricao": ""}, title="15 produtos que mais venderam (R$)")
            fig.update_layout(separators=",.")
            c1.plotly_chart(fig, width="stretch")
            topq = prods.sort_values("quantidade", ascending=False).head(15)
            fig = px.bar(topq.sort_values("quantidade"), x="quantidade", y="descricao", orientation="h",
                         labels={"quantidade": "Quantidade", "descricao": ""}, title="15 produtos que mais saíram (qtd)")
            fig.update_layout(separators=",.")
            c2.plotly_chart(fig, width="stretch")
        st.dataframe(prods, hide_index=True, width="stretch", column_config={
            "codigo": "Código", "descricao": "Descrição",
            "quantidade": st.column_config.NumberColumn("Quantidade", format="%.0f"),
            "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"), "notas": "Notas"})

if "clientes" in abas:
    with abas["clientes"]:
        cli = fitora.clientes(notas)
        st.caption("Uma linha por loja (CNPJ). A mesma loja vem com nomes diferentes nas DANFEs "
                   "(ex.: \"HIGIENOPOLIS - RFL...\" e \"FITORA - HIGIENOPOLIS\"): aparece o nome mais usado.")
        # 27/11 (usuário): ranking por loja, além da soma por empresa
        rank = fitora.ranking_lojas(cli)
        st.subheader("Ranking por loja")
        if rank.empty:
            st.info("Nenhuma venda no período.")
        else:
            top = rank.head(15).copy()
            # no gráfico, só o nome da loja ("MORUMBI - RFL COMERCIO..." -> "MORUMBI"); a tabela abaixo tem o nome inteiro
            top["rotulo"] = top["posicao"].astype(str) + "º " + top["loja"].str.split(" - ").str[0].str.slice(0, 40)
            fig = px.bar(top.sort_values("faturamento"), x="faturamento", y="rotulo", orientation="h",
                         labels={"faturamento": "Faturamento (R$)", "rotulo": ""},
                         title=f"{len(top)} lojas que mais compraram (de {len(rank)})",
                         hover_data={"empresa": True, "notas": True, "rotulo": False})
            fig.update_layout(separators=",.", height=max(320, 28 * len(top) + 80))
            st.plotly_chart(fig, width="stretch")
            if len(rank) >= 5:
                n80 = int((rank["pct_acum"] < 80).sum()) + 1
                st.caption(f"{n80} de {len(rank)} lojas fazem 80% do faturamento da Fitora no período.")
            st.dataframe(rank, hide_index=True, width="stretch", column_config={
                "posicao": st.column_config.NumberColumn("Posição", format="%dº"), "loja": "Loja", "empresa": "Empresa",
                "faturamento": st.column_config.NumberColumn("Faturamento", format="R$ %.2f"),
                "pct": st.column_config.ProgressColumn("% do total", format="%.1f%%", min_value=0,
                                                       max_value=float(max(rank["pct"].max(), 1))),
                "pct_acum": st.column_config.NumberColumn("% acumulado", format="%.1f%%"),
                "notas": "Notas", "ticket": st.column_config.NumberColumn("Ticket médio", format="R$ %.2f"),
                "ultima": st.column_config.DateColumn("Última compra", format="DD/MM/YYYY"), "cnpj": "CNPJ"})

        st.subheader("Por empresa")
        por_empresa = cli.groupby("empresa").agg(lojas=("cnpj", "count"), faturamento=("faturamento", "sum"))         .reset_index().sort_values("faturamento", ascending=False)
        st.dataframe(por_empresa, hide_index=True, width="stretch", column_config={
            "empresa": "Empresa", "lojas": "Lojas (CNPJ)",
            "faturamento": st.column_config.NumberColumn("Faturamento", format="R$ %.2f")})
        st.subheader("Todas as lojas (com os nomes nas DANFEs)")
        st.dataframe(cli, hide_index=True, width="stretch", column_config={
            "loja": "Loja", "empresa": "Empresa", "cnpj": "CNPJ",
            "faturamento": st.column_config.NumberColumn("Faturamento", format="R$ %.2f"),
            "notas": "Notas", "uf": "UF", "ultima": st.column_config.DateColumn("Última compra", format="DD/MM/YYYY"),
            "nomes": st.column_config.NumberColumn("Nomes nas DANFEs", help="Quantos nomes diferentes essa loja teve")})

if "marketing" in abas:
    with abas["marketing"]:
        st.caption("Notas de marketing/influencer: as com \"INFLUENCER\" nas informações complementares e as marcadas "
                   "na aba Classificar notas. O valor é o da nota (são remessas, não vendas).")
        inf = fitora.influencers(notas, itens)
        if inf.empty:
            st.info("Nenhuma nota de marketing/influencer no período.")
        else:
            st.dataframe(inf, hide_index=True, width="stretch", column_config={
                "influencer": "Destinatário", "notas": "Notas", "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
                "produtos": st.column_config.NumberColumn("Produtos (qtd)", format="%.0f"),
                "primeira": st.column_config.DateColumn("Primeira", format="DD/MM/YYYY"),
                "ultima": st.column_config.DateColumn("Última", format="DD/MM/YYYY")})
            escolhido = st.selectbox("Ver produtos enviados para", list(inf["influencer"]))
            enviados = itens[itens["influencer"] == escolhido]
            st.dataframe(enviados[["data", "codigo", "descricao", "quantidade", "valor_liquido"]].sort_values("data"),
                         hide_index=True, width="stretch", column_config={
                             "data": st.column_config.DateColumn("Data", format="DD/MM/YYYY"), "codigo": "Código",
                             "descricao": "Descrição", "quantidade": st.column_config.NumberColumn("Qtd", format="%.0f"),
                             "valor_liquido": st.column_config.NumberColumn("Valor", format="R$ %.2f")})

if "classificar" in abas:
    with abas["classificar"]:
        st.caption("Notas cujo destinatário não é a RFL (lojas). Marque se é marketing/influencer (influencer, evento, "
                   "patrocínio, brinde), transferência (para a Nexo Ops ou outra filial; CFOP 5151/5152/6151/6152 já vem "
                   "marcada) ou cliente (venda para outra empresa). A marcação vale para os cards e as abas; o faturamento não muda. "
                   "Nota com \"INFLUENCER\" no texto já vem marcada.")
        fora = fitora.nao_rfl(notas)
        if fora.empty:
            st.info("Nenhuma nota fora da RFL no período.")
        else:
            rotulos = {"": "", **fitora.CLASSES}
            volta = {v: k for k, v in rotulos.items()}
            edit = fora[["chave", "numero", "data", "tipo", "destinatario", "valor_total", "classe", "classe_manual"]].copy()
            edit["classificacao"] = edit["classe"].map(lambda c: rotulos.get(c, ""))
            so_pendentes = st.toggle("Só as notas a classificar", value=bool(r["a_classificar"]), key="fitora_pendentes")
            if so_pendentes:
                edit = edit[edit["classe"] == fitora.A_CLASSIFICAR]
            pode = esta_maquina()
            with st.form("fitora_classificar"):
                novo = st.data_editor(
                    edit[["numero", "data", "tipo", "destinatario", "valor_total", "classificacao"]],
                    hide_index=True, width="stretch", disabled=not pode, key="fitora_editor",
                    column_config={
                        "numero": st.column_config.NumberColumn("NF", format="%d", disabled=True),
                        "data": st.column_config.DateColumn("Emissão", format="DD/MM/YYYY", disabled=True),
                        "tipo": st.column_config.TextColumn("Tipo", disabled=True),
                        "destinatario": st.column_config.TextColumn("Destinatário", disabled=True),
                        "valor_total": st.column_config.NumberColumn("Valor da NF", format="R$ %.2f", disabled=True),
                        "classificacao": st.column_config.SelectboxColumn(
                            "Classificação", options=list(rotulos.values()), required=False,
                            help="Vazio = a classificar"),
                    })
                if st.form_submit_button("Salvar classificação", type="primary", disabled=not pode):
                    mudancas = {}
                    for chave, antes, manual, depois in zip(edit["chave"], edit["classificacao"], edit["classe_manual"],
                                                            novo["classificacao"]):
                        depois = depois or ""
                        if depois != antes:
                            mudancas[chave] = volta.get(depois, "")
                    n = fitora.classificar(mudancas, por=quem) if mudancas else 0
                    st.cache_data.clear()
                    st.session_state["fitora_msg"] = f"{n} nota(s) classificada(s)." if n else "Nada mudou."
                    st.rerun()
            if not pode:
                st.caption("Só consulta: classificar é feito neste computador.")

if "notas" in abas:
    with abas["notas"]:
        tabela = notas.sort_values("data", ascending=False)[
            ["numero", "data", "tipo", "natureza", "destinatario", "uf", "valor_total", "valor_cobrado",
             "classe", "itens_ok"]]
        st.dataframe(tabela, hide_index=True, width="stretch", column_config={
            "numero": st.column_config.NumberColumn("NF", format="%d"),
            "data": st.column_config.DateColumn("Emissão", format="DD/MM/YYYY"), "tipo": "Tipo", "natureza": "Natureza",
            "destinatario": "Destinatário", "uf": "UF",
            "valor_total": st.column_config.NumberColumn("Valor da NF", format="R$ %.2f"),
            "valor_cobrado": st.column_config.NumberColumn("Valor cobrado", format="R$ %.2f"),
            "classe": "Classificação", "itens_ok": st.column_config.CheckboxColumn("Itens conferidos")})
