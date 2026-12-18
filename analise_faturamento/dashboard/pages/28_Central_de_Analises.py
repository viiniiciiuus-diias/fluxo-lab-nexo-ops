"""Central de Análises (17/12, pedido do usuário: "uma página única tipo Power BI"). Contas em utils/central.py, todas
reaproveitadas das páginas Vendas, Vendedores, Produtos e Fretes x faturamento. Clicar numa barra filtra a tela inteira
(clicar de novo, ou no "✕" do filtro, tira)."""
import sqlite3
from contextlib import closing

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Central de Análises", page_icon="📊", layout="wide")

from utils import central as C, relatorios as rel  # noqa: E402
from utils.data_loader import carregar_dados, carregar_fretes  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.periodo import filtro_periodo  # noqa: E402
from utils.portal import pode  # noqa: E402
from utils.ui import aplicar_tema, inject_card_css, metric_card, page_header  # noqa: E402
from utils.visual import CINZA_GRAFICO, VERMELHO  # noqa: E402

inject_card_css()
page_header("Central de Análises", "Os números do negócio numa tela. Clique numa barra para filtrar tudo; clique de novo "
            "para tirar o filtro.")

SEL = "cen_sel"          # {filtro: valor}
VOLTA = "cen_volta"      # muda a chave dos gráficos depois de um clique (o gráfico volta sem seleção)
st.session_state.setdefault(SEL, {f: None for f in C.FILTROS})
st.session_state.setdefault(VOLTA, 0)
sel = st.session_state[SEL]


def conectar():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def inteiro(v):
    return f"{float(v or 0):,.0f}".replace(",", ".")


def pct(v, casas=1):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def seta(v, subir_e_ruim=False):
    """'▲ 12,3% x período anterior' (sem base = texto neutro)."""
    if v is None:
        return "sem período anterior para comparar"
    simbolo = "▲" if v > 0 else ("▼" if v < 0 else "=")
    return f"{simbolo} {pct(abs(v))} x período anterior" + (" (subir é pior)" if subir_e_ruim else "")


# ------------------------------------------------------------------ dados
notas_todas, itens_todos, _, _ = carregar_dados()
_n, _i = rel._normalizar_notas(notas_todas), rel._normalizar_itens(itens_todos)
_datas = _n["data"].dropna()
if _datas.empty:
    st.info("Nenhuma nota importada ainda.")
    st.stop()
ini, fim = filtro_periodo("cen", primeira=_datas.min().date(), ultima=_datas.max().date())
if ini > fim:
    st.stop()
ant_ini, ant_fim = C.periodo_anterior(ini, fim)


@st.cache_data(ttl=300, show_spinner="Juntando os números...")
def _periodo(versao, a, b):
    with conectar() as conn:
        nfs = C.notas_do_periodo(conn, _n, _i, a, b)
        itens = C.itens_do_periodo(conn, _n, _i, a, b, dict(zip(nfs["numero"], nfs["vendedor"])))
    return nfs, itens


@st.cache_data(ttl=300, show_spinner=False)
def _fretes(versao):
    try:
        return rel.preparar_fretes(carregar_fretes(), notas_todas), None
    except Exception as erro:          # rede fora e sem cópia: a tela continua, só sem frete
        return None, f"{type(erro).__name__}: {erro}"


_versao = (len(_i), float(_i["valor_liquido"].sum()), len(_n))
nfs, itens = _periodo(_versao, ini, fim)
nfs_a, itens_a = _periodo(_versao, ant_ini, ant_fim)
fretes_prep, erro_frete = _fretes(_versao)
fretes = C.fretes_das_nfs(fretes_prep, nfs["nf"])
fretes_a = C.fretes_das_nfs(fretes_prep, nfs_a["nf"])

v_nfs, v_itens, v_fretes = C.aplicar_selecao(nfs, itens, fretes, sel)
a_nfs, a_itens, a_fretes = C.aplicar_selecao(nfs_a, itens_a, fretes_a, sel)
k, ka = C.indicadores(v_nfs, v_itens, v_fretes, sel), C.indicadores(a_nfs, a_itens, a_fretes, sel)

# ------------------------------------------------------------------ filtros ativos
ativos = [(f, sel[f]) for f in C.FILTROS if sel.get(f)]
if ativos:
    cols = st.columns([1] * len(ativos) + [1, max(1, 6 - len(ativos))], vertical_alignment="center")
    for (f, valor), c in zip(ativos, cols):
        if c.button(f"✕ {C.ROTULOS[f]}: {valor}", key=f"cen_tira_{f}", help="Tirar este filtro"):
            sel[f] = None
            st.rerun()
    if cols[len(ativos)].button("Limpar filtros", key="cen_limpa", type="tertiary"):
        st.session_state[SEL] = {f: None for f in C.FILTROS}
        st.rerun()
    if sel.get("transportadora"):
        st.caption("Transportadora filtra só o frete: faturamento, notas e gráficos de venda continuam com todas as NFs.")

# ------------------------------------------------------------------ cartões
c = st.columns(5)
with c[0]:
    metric_card("valor dos itens do tipo" if k["por_tipo"] else "faturamento", moeda(k["faturamento"]),
                seta(C.variacao(k["faturamento"], ka["faturamento"])), estado="destaque",
                ajuda="Valor cobrado das notas de venda (total da NF menos os itens bonificados), o mesmo da página "
                      "Vendas. Com um tipo de produto escolhido, vira o valor dos itens desse tipo. Compara com o "
                      "período anterior do mesmo tamanho.")
with c[1]:
    metric_card("notas de venda", inteiro(k["notas"]), seta(C.variacao(k["notas"], ka["notas"])),
                ajuda="NFs de venda autorizadas (sem canceladas, devoluções e trocas).")
with c[2]:
    metric_card("ticket médio", moeda(k["ticket"]), seta(C.variacao(k["ticket"], ka["ticket"])),
                ajuda="Faturamento ÷ notas de venda.")
with c[3]:
    metric_card("clientes atendidos", inteiro(k["clientes"]), seta(C.variacao(k["clientes"], ka["clientes"])),
                ajuda="CNPJ/CPF diferentes com nota de venda no período.")
with c[4]:
    if erro_frete:
        metric_card("frete / NF com frete", "—", "planilha de fretes indisponível agora", estado="apagado")
    else:
        d = (k["pct_frete"] - ka["pct_frete"]) if k["pct_frete"] is not None and ka["pct_frete"] is not None else None
        apoio = (f"{moeda(k['frete'])} em {k['nfs_com_frete']} de {k['notas']} NFs · "
                 f"{pct(k['pct_frete_total'], 2)} sobre todo o faturamento")
        if d is not None:
            apoio += f" · {'▲' if d > 0 else '▼'} {pct(abs(d), 2).replace('%', '')} p.p."
        metric_card("frete / NF com frete", pct(k["pct_frete"], 2), apoio,
                    estado="atencao" if d is not None and d > 0 else None,
                    ajuda="Frete da aba Fretes (FRETES MENSAIS) dividido pelo valor das NFs de venda que têm frete "
                          "lançado. Junto, a conta da página Fretes x faturamento: o mesmo frete sobre o faturamento "
                          "inteiro (inclui nosso carro, FOB e Correios, que não têm linha na planilha). NF faturada há "
                          "pouco só tem frete depois que a linha entra na planilha.")
if not k["por_tipo"] and k["notas"]:
    sem_vend = float(v_nfs.loc[v_nfs["origem_vendedor"].astype(str).ne("pedido"), "valor"].sum())
    if sel.get("vendedor") and sem_vend:
        st.caption(f"{moeda(sem_vend)} deste vendedor vêm do histórico do cliente (NF sem pedido ligado), não do "
                   "pedido: antes de outubro/26 parte do vendedor é estimada.")

# ------------------------------------------------------------------ gráficos
volta = st.session_state[VOLTA]


def barras(df, coluna, valor, filtro, titulo, formato=moeda, altura=300):
    """Ranking horizontal clicável. Sem filtro: a maior barra na cor de destaque; com filtro: só a escolhida."""
    st.markdown(f"**{titulo}**")
    if df.empty:
        st.caption("Nada no período.")
        return
    df = df.iloc[::-1]
    escolhido = sel.get(filtro)
    maior = df[valor].max()
    cores = [VERMELHO if (r == escolhido if escolhido else v == maior) else CINZA_GRAFICO
             for r, v in zip(df[coluna], df[valor])]
    fig = go.Figure(go.Bar(x=df[valor], y=df[coluna].astype(str), orientation="h", marker_color=cores,
                           opacity=None, text=[formato(v) for v in df[valor]], textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}<br>%{text}<extra></extra>"))
    if escolhido:
        fig.update_traces(marker_opacity=[1 if r == escolhido else 0.35 for r in df[coluna]])
    aplicar_tema(fig, height=altura)
    fig.update_layout(margin=dict(l=0, r=8, t=4, b=0), xaxis_visible=False, yaxis_title=None, showlegend=False,
                      xaxis_range=[0, float(df[valor].max()) * 1.5])
    ev = st.plotly_chart(fig, on_select="rerun", selection_mode="points", key=f"cen_{filtro}_{volta}",
                         config={"displayModeBar": False})
    pontos = (ev or {}).get("selection", {}).get("points", []) if isinstance(ev, dict) else ev.selection.points
    if pontos:
        valor_clicado = str(pontos[0].get("y"))
        sel[filtro] = None if sel.get(filtro) == valor_clicado else valor_clicado
        st.session_state[VOLTA] += 1
        st.rerun()


esq, dir_ = st.columns([1.55, 1])
with esq:
    serie, gran = C.evolucao(v_nfs, ini, fim)
    serie_a, _ = C.evolucao(a_nfs, ant_ini, ant_fim)
    nome = {"dia": "por dia", "semana": "por semana", "mes": "por mês"}[gran]
    st.markdown(f"**Faturamento {nome}**")
    fig = go.Figure()
    if len(serie_a) == len(serie):
        fig.add_trace(go.Scatter(x=serie["periodo"], y=serie_a["valor"], name="período anterior", mode="lines",
                                 line=dict(color=CINZA_GRAFICO, dash="dot", width=1.6),
                                 customdata=serie_a["periodo"].dt.strftime("%d/%m/%Y"),
                                 hovertemplate="anterior (%{customdata})<br>R$ %{y:,.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=serie["periodo"], y=serie["valor"], name="período escolhido", mode="lines+markers",
                             line=dict(color=VERMELHO, width=2.4), marker=dict(size=5),
                             hovertemplate="%{x|%d/%m/%Y}<br>R$ %{y:,.2f}<extra></extra>"))
    aplicar_tema(fig, height=300)
    fig.update_layout(margin=dict(l=0, r=8, t=4, b=0), legend=dict(orientation="h", y=1.08, x=0),
                      yaxis_title=None, xaxis_title=None, hovermode="x unified")
    st.plotly_chart(fig, key="cen_evolucao", config={"displayModeBar": False})
    if sel.get("tipo"):
        st.caption("A linha usa o valor das notas que têm itens do tipo escolhido.")
with dir_:
    barras(C.ranking(v_nfs, "vendedor", "valor", 8), "vendedor", "valor", "vendedor", "Por vendedor")

g1, g2, g3 = st.columns(3)
with g1:
    barras(C.ranking(v_nfs, "uf_dest", "valor", 10), "uf_dest", "valor", "uf", "Por UF")
with g2:
    barras(C.ranking(v_itens, "tipo", "valor_liquido", 10), "tipo", "valor_liquido", "tipo",
           "Tipos de produto (valor dos itens)")
with g3:
    if erro_frete:
        st.markdown("**Frete por transportadora**")
        st.caption("Planilha de fretes indisponível agora.")
    else:
        barras(C.ranking(v_fretes, "transportadora", "valor", 8), "transportadora", "valor", "transportadora",
               "Frete por transportadora")

# ------------------------------------------------------------------ atenção e notas
st.divider()
a1, a2 = st.columns([1, 1.6])
with a1:
    st.markdown("**Clientes que mais caíram** (x período anterior)")
    agora = v_nfs.groupby("destinatario")["valor"].sum()
    antes = a_nfs.groupby("destinatario")["valor"].sum()
    queda = (agora.reindex(antes.index, fill_value=0.0) - antes).sort_values().head(6)
    queda = queda[queda < 0]
    if queda.empty:
        st.caption("Nenhum cliente comprou menos que no período anterior.")
    else:
        tab = pd.DataFrame({"Cliente": queda.index, "Antes": antes[queda.index].values,
                            "Agora": agora.reindex(queda.index, fill_value=0.0).values, "Diferença": queda.values})
        dataframe_brl(tab, hide_index=True, width="stretch",
                      column_config={c: st.column_config.NumberColumn(format="R$ %.2f")
                                     for c in ("Antes", "Agora", "Diferença")})
    links = [("faturamento/Vendas", "Vendas"), ("faturamento/Vendedores", "Vendedores"),
             ("faturamento/Produtos", "Produtos"), ("faturamento/Fretes", "Fretes x faturamento")]
    st.caption("Para ir mais fundo: " + " · ".join(f"[{t}](/{p})" for p, t in links if pode(p)))
with a2:
    st.markdown(f"**Notas do filtro** ({inteiro(len(v_nfs))})")
    tab = v_nfs.sort_values("data", ascending=False)[["numero", "data", "destinatario", "uf_dest", "vendedor", "valor"]]
    tab = tab.rename(columns={"numero": "NF", "data": "Data", "destinatario": "Cliente", "uf_dest": "UF",
                              "vendedor": "Vendedor", "valor": "Valor"})
    dataframe_brl(tab, hide_index=True, width="stretch", height=260,
                  column_config={"Data": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
                                 "Valor": st.column_config.NumberColumn(format="R$ %.2f")})
st.caption(f"Período anterior comparado: {ant_ini:%d/%m/%Y} a {ant_fim:%d/%m/%Y}. Fitora (outra fonte) fica na página "
           "dela; sem meta cadastrada nem ano anterior (o banco começa em 20/02/2026).")
