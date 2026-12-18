"""Vendedores (27/11, pedido do usuário): faturamento por vendedor, evolução, clientes de cada um e comparação com o
período anterior. Cálculos em utils/vendedores.py (de onde vem o vendedor de cada NF está explicado lá)."""
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Vendedores", page_icon="🧑‍💼", layout="wide")  # 01/12: sem isto a página ficava "colada nas laterais"

from utils import curva_abc as ABC, relatorios as rel, vendedores as V  # noqa: E402
from utils.data_loader import carregar_dados  # noqa: E402
from utils.periodo import filtro_periodo  # noqa: E402
from utils.operation_pages import moeda  # noqa: E402
from utils.paths import DB_PATH, pasta_temp_bkp  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

inject_card_css()
page_header("Vendedores", "Faturamento por vendedor: ranking, evolução por mês, clientes de cada um e comparação com o "
            "período anterior.", "Análise Faturamento")

notas_todas, itens_todos, _, _ = carregar_dados()
# 04/12 (usuário): filtros na própria página (antes só no menu lateral): período, vendedor e UF
_n_todas, _i_todas = rel._normalizar_notas(notas_todas), rel._normalizar_itens(itens_todos)
_datas = _n_todas["data"].dropna()
ini, fim = filtro_periodo("vend", primeira=_datas.min().date() if not _datas.empty else None,
                          ultima=_datas.max().date() if not _datas.empty else None)
notas, itens = rel._filtrar_periodo(_n_todas, _i_todas, ini, fim)


def conectar():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


with conectar() as conn:
    df = V.notas_com_vendedor(conn, notas, itens)
    anterior = pd.DataFrame()
    if ini and fim:      # período anterior do mesmo tamanho, para a variação de cada vendedor
        dias = (pd.Timestamp(fim) - pd.Timestamp(ini)).days + 1
        fim_a = pd.Timestamp(ini) - timedelta(days=1)
        n_a, i_a = rel._filtrar_periodo(_n_todas, _i_todas, fim_a - timedelta(days=dias - 1), fim_a)
        anterior = V.notas_com_vendedor(conn, n_a, i_a)
    n_h, i_h = rel._filtrar_periodo(_n_todas, _i_todas, _datas.min(), fim) if not _datas.empty else (notas, itens)
    historico = V.notas_com_vendedor(conn, n_h, i_h)      # todo o histórico até o fim: quem já vendeu

todos_vendedores = sorted(v for v in historico["vendedor"].dropna().unique() if v != V.SEM_VENDEDOR)
f1, f2 = st.columns([2, 1])
filtro_vend = f1.multiselect("Vendedor", todos_vendedores + [V.SEM_VENDEDOR], key="vend_filtro_vendedor",
                             placeholder="todos os vendedores")
filtro_uf = f2.multiselect("UF", sorted(historico["uf_dest"].dropna().astype(str).unique()), key="vend_filtro_uf",
                           placeholder="todas")


def _filtrar(d):
    if d.empty:
        return d
    if filtro_vend:
        d = d[d["vendedor"].isin(filtro_vend)]
    if filtro_uf:
        d = d[d["uf_dest"].astype(str).isin(filtro_uf)]
    return d


df, anterior, historico = _filtrar(df), _filtrar(anterior), _filtrar(historico)

if df.empty:
    st.info("Nenhuma nota de venda no período e filtros escolhidos.")
    sem_venda, _ = V.desempenho(historico, df, anterior, fim)
    if not sem_venda.empty:
        st.subheader("Vendedores sem vendas no período")
        st.dataframe(sem_venda, hide_index=True, width="stretch", column_config={
            "Última venda": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "Período anterior": st.column_config.NumberColumn(format="R$ %.2f"),
            "Faturamento (histórico)": st.column_config.NumberColumn(format="R$ %.2f")})
    st.stop()

res = V.resumo(df)
var = V.comparar(df, anterior)
res["Variação"] = res["Vendedor"].map(var)
sem_anterior = V.cobertura(anterior)[2] if not anterior.empty else 0.0
if sem_anterior >= 20:      # antes de nov/26 quase não há PDF de pedido: comparação enganaria
    res["Variação"] = None
pedido_pct, historico_pct, sem_pct = V.cobertura(df)
res, res_abc = V.abc_vendedores(res)           # 10/12: curva ABC dos vendedores
com_vendedor = res[res["Vendedor"] != V.SEM_VENDEDOR]

c = st.columns(4)
with c[0]:
    metric_card("Vendedores com venda", len(com_vendedor), f"{df['numero'].nunique()} notas de venda",
                ajuda="Vendedores que tiveram pelo menos uma nota de venda no período.")
with c[1]:
    topo = com_vendedor.iloc[0] if not com_vendedor.empty else None
    metric_card("Maior vendedor", topo["Vendedor"].split()[0].title() if topo is not None else "—",
                f"{moeda(topo['Faturamento'])} · " + f"{topo['% do total']:.1f}".replace(".", ",") + "% do total"
                if topo is not None else "",
                ajuda="Vendedor com o maior faturamento (valor cobrado) no período.")
with c[2]:
    metric_card("Ticket médio", moeda(df["valor"].sum() / max(df["numero"].nunique(), 1)), "por nota de venda",
                ajuda="Faturamento dividido pelo número de notas de venda do período.")
with c[3]:
    metric_card("Vendedor identificado", f"{pedido_pct + historico_pct:.1f}%".replace(".", ","),
                f"{pedido_pct:.1f}% pelo pedido · {historico_pct:.1f}% pelo histórico".replace(".", ","),
                ajuda="Parte do faturamento com vendedor conhecido. Pelo pedido = PDF do pedido ligado à NF. Pelo histórico "
                      "= NF sem pedido ligado, com o vendedor que mais atendeu aquele cliente.")
if sem_anterior >= 20:
    st.caption(f"A coluna Variação ficou vazia: no período anterior {sem_anterior:.0f}% do faturamento está sem vendedor "
               "(poucos pedidos lidos antes de novembro/26), e a comparação não seria confiável.")
if sem_pct >= 5:
    st.warning(f"{sem_pct:.1f}% do faturamento do período está sem vendedor (clientes sem nenhum pedido lido). "
               "Os números por vendedor ficam incompletos nesse período.".replace(".", ",", 1))

st.subheader("Ranking")
graf = com_vendedor.head(15).sort_values("Faturamento")
fig = px.bar(graf, x="Faturamento", y="Vendedor", orientation="h", text=graf["Faturamento"].map(moeda),
             labels={"Faturamento": "Faturamento (R$)", "Vendedor": ""})
fig.update_traces(textposition="outside", cliponaxis=False)
fig.update_layout(height=max(320, 30 * len(graf) + 80), separators=",.", margin=dict(r=110))
st.plotly_chart(fig, width="stretch")
if not com_vendedor.empty:
    st.caption("Curva ABC dos vendedores: " + ABC.frase(res_abc, "vendedores")
               + " A = os que somam até 80% do faturamento, B = até 95%, C = o resto.")
st.dataframe(res, hide_index=True, width="stretch", column_config={
    "ABC": st.column_config.TextColumn("ABC", width="small", help="Curva ABC dos vendedores (sem vendedor fica fora)."),
    "Faturamento": st.column_config.NumberColumn(format="R$ %.2f"),
    "% do total": st.column_config.ProgressColumn(format="%.1f%%", min_value=0,
                                                  max_value=float(max(res["% do total"].max(), 1))),
    "Ticket médio": st.column_config.NumberColumn(format="R$ %.2f"),
    "Última venda": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
    "Pelo pedido (%)": st.column_config.NumberColumn(format="%.0f%%",
                                                     help="Parte das notas com o vendedor tirado do próprio pedido."),
    "Variação": st.column_config.NumberColumn(format="%+.1f%%", help="Contra o período anterior do mesmo tamanho."),
})

# 04/12 (usuário): "uma parte para vendedores com uma performance ruim ou sem vendas"
st.subheader("Atenção: desempenho fraco ou sem vendas")
queda = st.slider("Mostrar quem caiu pelo menos (%) contra o período anterior do mesmo tamanho", 10, 90,
                  V.QUEDA_PADRAO, step=5, key="vend_queda")
sem_venda, em_queda = V.desempenho(historico, df, anterior, fim, queda)
a1, a2 = st.columns(2)
with a1:
    st.markdown(f"**Sem vendas no período: {len(sem_venda)}**")
    if sem_venda.empty:
        st.caption("Todos os vendedores do histórico venderam no período.")
    else:
        st.dataframe(sem_venda, hide_index=True, width="stretch", column_config={
            "Última venda": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "Período anterior": st.column_config.NumberColumn(format="R$ %.2f"),
            "Faturamento (histórico)": st.column_config.NumberColumn(format="R$ %.2f")})
with a2:
    st.markdown(f"**Em queda (-{queda}% ou mais): {len(em_queda)}**")
    if sem_anterior >= 20:
        st.caption("Sem comparação: o período anterior tem pouco vendedor identificado (antes de nov/26).")
    elif em_queda.empty:
        st.caption("Nenhum vendedor com essa queda.")
    else:
        st.dataframe(em_queda, hide_index=True, width="stretch", column_config={
            "Faturamento": st.column_config.NumberColumn(format="R$ %.2f"),
            "Período anterior": st.column_config.NumberColumn(format="R$ %.2f"),
            "Variação": st.column_config.NumberColumn(format="%+.1f%%")})
st.caption("Sem vendas = vendedor que já teve nota de venda (todo o histórico) e nenhuma no período. Em queda = "
           "faturamento do período abaixo do anterior pelo limite escolhido. O vendedor vem do pedido ligado à NF.")

mensal = V.por_mes(df)
if len(mensal) > 1:
    st.subheader("Evolução por mês")
    principais = [v for v in com_vendedor["Vendedor"].head(6)]
    longo = mensal[principais].reset_index().melt(id_vars="mes", var_name="Vendedor", value_name="Faturamento")
    longo["Mês"] = pd.to_datetime(longo["mes"]).dt.strftime("%m/%Y")
    fig = px.line(longo, x="Mês", y="Faturamento", color="Vendedor", markers=True,
                  labels={"Faturamento": "Faturamento (R$)"})
    fig.update_layout(separators=",.", xaxis_type="category")
    st.plotly_chart(fig, width="stretch")
    st.caption("Os 6 maiores vendedores do período. A tabela completa está em Relatórios > Vendedores (Excel).")

st.subheader("Clientes de um vendedor")
escolhido = st.selectbox("Vendedor", list(res["Vendedor"]), key="vend_escolhido")
cli = V.analise_clientes(df, escolhido)
notas_v = V.notas_do_vendedor(df, escolhido)


# 01/12 (usuário): baixar as DANFEs pela lista. DANFE = "NF 000281234.pdf" na TEMP BKP do ano da nota (só leitura).
@st.cache_data(ttl=300, show_spinner=False)
def _nomes_temp_bkp(pasta_txt):
    return V._nomes_na_pasta(Path(pasta_txt))


_cache_pastas = {}
def _pasta_do_ano(ano):  # noqa: E302
    pasta = pasta_temp_bkp(ano)
    _cache_pastas.setdefault(pasta, _nomes_temp_bkp(str(pasta)))
    return pasta


danfes = V.danfes_das_notas(notas_v, _pasta_do_ano, _cache_pastas)
nfs_por_cliente = notas_v.groupby("documento_destinatario")["numero"].apply(lambda s: sorted({int(x) for x in s}))
cli["DANFEs"] = [f"{sum(n in danfes for n in nfs_por_cliente.get(d, []))} de {len(nfs_por_cliente.get(d, []))}"
                 for d in cli["documento"]]
st.caption(f"{len(cli)} cliente(s) · {moeda(cli['Faturamento'].sum())} no período. Marque a caixinha à esquerda dos "
           "clientes para baixar as DANFEs deles.")
if not cli.empty:
    st.caption("Curva ABC da carteira (coluna ABC): "
               + ABC.frase(ABC.resumo(ABC.classificar(cli, "Faturamento"), "Faturamento"), "clientes"))
sel_cli = st.dataframe(
    cli.drop(columns="documento"), hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
    key=f"vend_cli_{escolhido}", column_config={
        "ABC": st.column_config.TextColumn("ABC", width="small", help="Curva ABC da carteira deste vendedor."),
        "Faturamento": st.column_config.NumberColumn(format="R$ %.2f"),
        "% do vendedor": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
        "Ticket médio": st.column_config.NumberColumn(format="R$ %.2f"),
        "Primeira compra": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
        "Última compra": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
        "DANFEs": st.column_config.TextColumn(help="DANFEs do período achadas na TEMP BKP (de quantas notas). Marque o "
                                                   "cliente na caixinha da esquerda e use o botão abaixo para baixar.")})
linhas = sel_cli.selection.rows if sel_cli and sel_cli.selection else []
# 04/12 (IndexError visto no Saídas do dia): a seleção fica guardada; se a lista de clientes mudou (outro vendedor ou
# período), a linha guardada pode não existir mais. Ignora as que sobram.
linhas = [i for i in linhas if 0 <= i < len(cli)]
xmls = V.xmls_das_notas(notas_v, _pasta_do_ano, _cache_pastas)


def _faltas(faltando):
    partes = [f"sem {t} na TEMP BKP: NF " + ", ".join(str(n) for n in nfs) for t, nfs in faltando.items() if nfs]
    return "; ".join(partes)


b1, b2, b3 = st.columns(3)
if linhas:
    docs = list(cli.iloc[linhas]["documento"])
    nfs_sel = [n for d in docs for n in nfs_por_cliente.get(d, [])]
    nome_zip = (f"DANFEs e XMLs {cli.iloc[linhas[0]]['Cliente'][:40]}" if len(linhas) == 1 else
                f"DANFEs e XMLs {escolhido} {len(linhas)} clientes").replace("/", "-").replace("\\", "-")
    dados_zip, faltando = V.zip_danfes_e_xmls(nfs_sel, danfes, xmls)
    if len(faltando["DANFE"]) + len(faltando["XML"]) < 2 * len(nfs_sel):
        b1.download_button(f"⬇️ DANFEs e XMLs ({len(nfs_sel)} notas)", dados_zip, file_name=f"{nome_zip}.zip",
                           mime="application/zip", width="stretch", key="vend_zip")
    else:
        b1.warning("Nenhuma DANFE nem XML desses clientes na TEMP BKP.")
    if _faltas(faltando):
        b1.caption(_faltas(faltando).capitalize() + ".")
else:
    b1.button("⬇️ DANFEs e XMLs (marque um cliente)", disabled=True, width="stretch", key="vend_zip_off")

# 01/12 (usuário): análise por cliente deste vendedor em Excel e PDF, direto nesta tela (mesmo motor dos Relatórios)
ini_r = pd.Timestamp(ini) if ini else notas_v["data"].min()
fim_r = pd.Timestamp(fim) if fim else notas_v["data"].max()
assinatura = (escolhido, str(ini_r.date()), str(fim_r.date()), len(notas_v), round(float(notas_v["valor"].sum()), 2))
pronto = st.session_state.get("vend_arquivos")
if pronto is None or pronto["assinatura"] != assinatura:
    if b2.button("📊 Preparar Excel e PDF", width="stretch", key="vend_preparar",
                 help="Análise por cliente deste vendedor no período: indicadores, destaques, sugestões, clientes, estados "
                      "e notas."):
        with st.spinner("Gerando os arquivos..."):
            rel_v = V.relatorio_do_vendedor(df, escolhido, ini_r, fim_r)
            periodo_txt = rel.periodo_texto(ini_r, fim_r)
            titulo = f"Análise do vendedor {escolhido}"
            prefixo = f"Relatorio Vendedor {escolhido}"      # nome_arquivo tira acento e caractere proibido
            st.session_state["vend_arquivos"] = {
                "assinatura": assinatura,
                "xlsx": rel.gerar_excel([rel_v], titulo, periodo_txt),
                "pdf": rel.gerar_pdf([rel_v], titulo, periodo_txt),
                "nome_xlsx": rel.nome_arquivo(prefixo, ini_r, fim_r, "xlsx"),
                "nome_pdf": rel.nome_arquivo(prefixo, ini_r, fim_r, "pdf")}
        st.rerun()
else:
    b2.download_button("⬇️ Excel", pronto["xlsx"], file_name=pronto["nome_xlsx"], width="stretch", key="vend_xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    b3.download_button("⬇️ PDF", pronto["pdf"], file_name=pronto["nome_pdf"], mime="application/pdf", width="stretch",
                       key="vend_pdf")

# 01/12 (usuário): "baixar todas as DANFEs e XMLs de uma vez": um ZIP com tudo o que o vendedor emitiu no período
# (pastas DANFE/ e XML/). Montado só no clique (pode ter centenas de arquivos da rede).
todas = sorted({int(n) for n in notas_v["numero"]})
assinatura_zip = (escolhido, str(ini_r.date()), str(fim_r.date()), tuple(todas))
zip_pronto = st.session_state.get("vend_zip_tudo")
z1, z2 = st.columns([2, 1])
LIMITE_ZIP = 600            # ~120 KB por nota (DANFE + XML): 600 notas ~ 70 MB na memória e no download
if len(todas) > LIMITE_ZIP:
    z1.info(f"São {len(todas)} notas neste período: o ZIP fica grande demais (limite de {LIMITE_ZIP}). Diminua o período "
            "(filtro no topo da página) ou marque os clientes na lista acima.")
elif zip_pronto is None or zip_pronto["assinatura"] != assinatura_zip:
    if z1.button(f"📦 Gerar ZIP com todas as DANFEs e XMLs do vendedor ({len(todas)} notas)", width="stretch",
                 key="vend_zip_gerar", help="Todas as notas de venda deste vendedor no período, de todos os clientes. "
                                            "DANFEs e XMLs copiados da TEMP BKP (nada é mexido lá)."):
        with st.spinner(f"Juntando {len(todas)} DANFEs e XMLs..."):
            dados, faltando = V.zip_danfes_e_xmls(todas, danfes, xmls)
            st.session_state["vend_zip_tudo"] = {
                "assinatura": assinatura_zip, "dados": dados, "faltando": faltando, "n": len(todas),
                "nome": rel.nome_arquivo(f"DANFEs e XMLs {escolhido}", ini_r, fim_r, "zip")}
        st.rerun()
else:
    z1.download_button(f"⬇️ Baixar ZIP: DANFEs e XMLs de {zip_pronto['n']} notas "
                       f"({len(zip_pronto['dados']) / 1_048_576:.1f} MB)".replace(".", ","), zip_pronto["dados"],
                       file_name=zip_pronto["nome"], mime="application/zip", width="stretch", type="primary",
                       key="vend_zip_tudo_baixar")
    if _faltas(zip_pronto["faltando"]):
        z1.caption(_faltas(zip_pronto["faltando"]).capitalize() + ".")
