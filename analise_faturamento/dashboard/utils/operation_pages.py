import pandas as pd
import plotly.express as px
import streamlit as st

from . import relatorios as rel
from .ui import (
    aplicar_tema,
    estilizar_linha_suave,
    formatar_eixo_datas,
    granularidade_periodo,
    inject_card_css,
    mes_para_data,
    metric_card,
    page_header,
)


def moeda(valor):
    """R$ 1.234,56 (padrão brasileiro)."""
    return (
        f"R$ {float(valor or 0):,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def preparar_documentos(notas, itens, tipo_operacao):
    itens_operacao = itens[itens["tipo_operacao"] == tipo_operacao].copy()
    if itens_operacao.empty:
        return itens_operacao, pd.DataFrame()

    resumo_itens = (
        itens_operacao.groupby("numero")
        .agg(
            valor_liquido=("valor_liquido", "sum"),
            valor_bruto=("valor_bruto", "sum"),
            desconto_item=("desconto_item", "sum"),
            qtd_total=("qtd", "sum"),
            qtd_produtos=("produto", "nunique"),
            cfops=("cfop", lambda valores: ", ".join(sorted(set(str(v) for v in valores if str(v).strip())))),
        )
        .reset_index()
    )

    colunas_nota = [
        "numero",
        "data",
        "destinatario",
        "documento_destinatario",
        "cidade_dest",
        "uf_dest",
        "valor_total",
        "frete",
        "desconto",
    ]
    documentos = resumo_itens.merge(notas[colunas_nota], on="numero", how="left")
    documentos["data"] = pd.to_datetime(documentos["data"], errors="coerce")
    documentos = documentos.sort_values(["data", "numero"], ascending=[False, False])
    return itens_operacao, documentos


def media_do_periodo(documentos, granularidade):
    """Card de média (24/11, usuário): um mês só -> média por dia com faturamento; mais de um mês -> média
    por mês com faturamento. Mesma regra de granularidade do gráfico. Devolve (valor, texto de apoio)."""
    docs = documentos.dropna(subset=["data"])
    if docs.empty:
        return 0.0, "sem notas no período"
    total = docs["valor_liquido"].sum()
    datas = pd.to_datetime(docs["data"])
    if granularidade == "dia":
        n = datas.dt.normalize().nunique()
        return total / n, f"por dia · {n} dia(s) com faturamento"
    n = datas.dt.to_period("M").nunique()
    return total / n, f"por mês · {n} mês(es) com faturamento"


def render_operacao_page(titulo, tipo_operacao, rotulo_total, notas, itens, mostrar_total=False):
    inject_card_css()
    itens_operacao, documentos = preparar_documentos(notas, itens, tipo_operacao)

    page_header(titulo, f"Análise operacional de {titulo.lower()}.", "Análise Faturamento")

    if documentos.empty:
        st.info("Sem dados para os filtros selecionados.")
        return

    bruto = None
    if tipo_operacao == "VENDA":
        # Mesmo número da página principal e dos relatórios (definição de 09/11):
        # faturamento = valor COBRADO por nota = vNF - itens bonificados da nota.
        vendas_n = rel.notas_de_venda(notas, itens)
        comp = rel.composicao_faturamento(vendas_n, itens)
        cobrado = rel.valor_cobrado_por_nota(vendas_n, itens)
        documentos["valor_liquido"] = documentos["numero"].map(cobrado).fillna(documentos["valor_liquido"])
        bruto, descontos = comp["bruto"], comp["descontos"]
    else:
        descontos = documentos["desconto_item"].sum()
    total = documentos["valor_liquido"].sum()
    qtd_notas = documentos["numero"].nunique()
    qtd_clientes = documentos["destinatario"].nunique()
    ticket_medio = total / qtd_notas if qtd_notas else 0

    if mostrar_total:
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            metric_card(rotulo_total, moeda(total), f"{qtd_notas} notas")
        with col2:
            metric_card("notas", f"{qtd_notas:,}".replace(",", "."), f"{documentos['qtd_produtos'].sum():.0f} produtos")
        with col3:
            metric_card("clientes", f"{qtd_clientes:,}".replace(",", "."), f"{documentos['uf_dest'].nunique()} UFs")
        with col4:
            metric_card("ticket médio", moeda(ticket_medio), "por nota")

        bruto = bruto if bruto is not None else total + descontos
        # mesma regra do gráfico: um único mês -> média por dia; mais de um -> média por mês
        per = st.session_state.get("periodo_efetivo")
        d_ = documentos["data"].dropna()
        gran = granularidade_periodo(*per) if per else (granularidade_periodo(d_.min(), d_.max()) if not d_.empty
                                                          else "mes")
        media, apoio = media_do_periodo(documentos, gran)
        col7, col5, col6 = st.columns(3)
        with col7:
            metric_card("média diária" if gran == "dia" else "média mensal", moeda(media), apoio)
        with col5:
            metric_card("descontos", moeda(descontos), f"{(descontos / bruto * 100) if bruto else 0:.1f}% do valor bruto")
        with col6:
            metric_card("valor bruto", moeda(bruto), "preço de tabela, antes dos descontos")
    else:
        col1, col2, col3, col4, col5 = st.columns(5)
        with col1:
            metric_card(rotulo_total, moeda(total), f"{qtd_notas} notas")
        with col2:
            metric_card("notas", f"{qtd_notas:,}".replace(",", "."), f"{documentos['qtd_produtos'].sum():.0f} produtos")
        with col3:
            metric_card("clientes", f"{qtd_clientes:,}".replace(",", "."), f"{documentos['uf_dest'].nunique()} UFs")
        with col4:
            metric_card("ticket médio", moeda(ticket_medio), "por nota")
        with col5:
            metric_card("descontos", moeda(descontos), f"{(descontos / total * 100) if total else 0:.1f}%")

    # mesma regra do gráfico principal: um único mês -> por dia; mais de um -> por mês
    periodo_efetivo = st.session_state.get("periodo_efetivo")
    datas_doc = documentos["data"].dropna()
    if periodo_efetivo:
        granularidade = granularidade_periodo(*periodo_efetivo)
    elif not datas_doc.empty:
        granularidade = granularidade_periodo(datas_doc.min(), datas_doc.max())
    else:
        granularidade = "mes"

    docs_data = documentos.dropna(subset=["data"])
    if granularidade == "dia":
        docs_data = docs_data.assign(periodo=docs_data["data"].dt.normalize())
    else:
        docs_data = docs_data.assign(periodo=mes_para_data(docs_data["data"].dt.to_period("M")))

    por_data = (
        docs_data.groupby("periodo")["valor_liquido"]
        .sum()
        .reset_index()
        .sort_values("periodo")
    )
    top_clientes = (
        documentos.groupby("destinatario")["valor_liquido"]
        .sum()
        .sort_values(ascending=False)
        .head(10)
        .reset_index()
    )
    por_uf = (
        documentos.assign(uf_dest=documentos["uf_dest"].fillna("N/I").replace("", "N/I"))
        .groupby("uf_dest")["valor_liquido"]
        .sum()
        .sort_values(ascending=False)
        .head(10)
        .reset_index()
    )
    top_produtos = (
        itens_operacao.groupby("produto")["valor_liquido"]
        .sum()
        .sort_values(ascending=False)
        .head(10)
        .reset_index()
    )

    st.subheader("Evolução diária" if granularidade == "dia" else "Evolução mensal")
    fig_periodo = px.line(por_data, x="periodo", y="valor_liquido")
    fig_periodo.update_layout(height=360, xaxis_title="", yaxis_title="")
    fmt_hover = "%d/%m/%Y" if granularidade == "dia" else "%m/%Y"
    fig_periodo.update_traces(
        hovertemplate=(
            f"<b>{'Data' if granularidade == 'dia' else 'Mês'}</b>: %{{x|{fmt_hover}}}"
            "<br><b>Valor líquido</b>: R$ %{y:,.2f}<extra></extra>"
        )
    )
    aplicar_tema(fig_periodo, height=360)
    estilizar_linha_suave(fig_periodo)
    formatar_eixo_datas(fig_periodo, por_data["periodo"], granularidade)
    fig_periodo.update_yaxes(tickprefix="R$ ", separatethousands=True)
    st.plotly_chart(fig_periodo, width="stretch")

    col_a, col_b = st.columns(2)
    with col_a:
        st.subheader("Top clientes")
        fig_clientes = px.bar(
            top_clientes,
            x="valor_liquido",
            y="destinatario",
            orientation="h",
            text=top_clientes["valor_liquido"].map(moeda),
        )
        fig_clientes.update_yaxes(autorange="reversed", title="")
        aplicar_tema(fig_clientes, height=430)
        fig_clientes.update_layout(height=430, xaxis_title="Valor líquido", margin=dict(l=10, r=130, t=20, b=30))
        fig_clientes.update_traces(textposition="outside", cliponaxis=False)
        st.plotly_chart(fig_clientes, width="stretch")

    with col_b:
        st.subheader("Top UFs")
        fig_uf = px.bar(
            por_uf,
            x="valor_liquido",
            y="uf_dest",
            orientation="h",
            text=por_uf["valor_liquido"].map(moeda),
        )
        fig_uf.update_yaxes(autorange="reversed", title="")
        aplicar_tema(fig_uf, height=430)
        fig_uf.update_layout(height=430, xaxis_title="Valor líquido", margin=dict(l=10, r=130, t=20, b=30))
        fig_uf.update_traces(textposition="outside", cliponaxis=False)
        st.plotly_chart(fig_uf, width="stretch")

    st.subheader("Top produtos")
    fig_produtos = px.bar(
        top_produtos,
        x="valor_liquido",
        y="produto",
        orientation="h",
        text=top_produtos["valor_liquido"].map(moeda),
    )
    fig_produtos.update_yaxes(autorange="reversed", title="")
    aplicar_tema(fig_produtos, height=460)
    fig_produtos.update_layout(height=460, xaxis_title="Valor líquido", margin=dict(l=10, r=140, t=20, b=30))
    fig_produtos.update_traces(textposition="outside", cliponaxis=False)
    st.plotly_chart(fig_produtos, width="stretch")

    st.subheader("Notas")
    tabela = documentos[
        [
            "numero",
            "data",
            "destinatario",
            "documento_destinatario",
            "cidade_dest",
            "uf_dest",
            "valor_liquido",
            "qtd_total",
            "qtd_produtos",
            "cfops",
        ]
    ].rename(
        columns={
            "numero": "Nota",
            "data": "Data",
            "destinatario": "Cliente",
            "documento_destinatario": "Documento",
            "cidade_dest": "Cidade",
            "uf_dest": "UF",
            "valor_liquido": "Valor",
            "qtd_total": "Quantidade",
            "qtd_produtos": "Produtos",
            "cfops": "CFOPs",
        }
    )
    st.dataframe(
        tabela,
        width="stretch",
        hide_index=True,
        column_config={
            "Data": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
            "Quantidade": st.column_config.NumberColumn(format="%.2f"),
        },
    )
