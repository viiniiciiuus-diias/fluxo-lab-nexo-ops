import pandas as pd
import plotly.express as px
import streamlit as st

from . import relatorios as rel
from .visual import destacar_maior  # 08/12 (Traço Nexo Ops)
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


def _e_coluna_de_reais(config):
    tc = config.get("type_config") if isinstance(config, dict) else None
    return bool(tc) and tc.get("type") == "number" and str(tc.get("format") or "").startswith("R$")


def dataframe_brl(data, *args, column_config=None, **kwargs):
    """st.dataframe com as colunas de reais no padrão brasileiro (R$ 1.234,56). 07/12: o formato do Streamlit
    ("R$ %.2f") só sabe o americano (R$ 1234.56). Mesma técnica do frete_analytics (utils/formato.tabela): um Styler do
    pandas mostra o texto formatado e a tabela continua ordenando pelo número. A coluna sai do column_config porque o
    formato de lá passaria por cima do Styler."""
    if isinstance(data, pd.DataFrame) and column_config:
        reais = [c for c, cfg in column_config.items() if c in data.columns and _e_coluna_de_reais(cfg)]
        if reais and data.columns.is_unique:
            if not data.index.is_unique:        # o Styler exige índice sem repetição
                data = data.reset_index(drop=True)
            column_config = {c: cfg for c, cfg in column_config.items() if c not in reais}
            data = data.style.format({c: (lambda v: "" if v is None or pd.isna(v) else moeda(v)) for c in reais})
    return st.dataframe(data, *args, column_config=column_config, **kwargs)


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


def projecao_anual(documentos, inicio_base=None, hoje=None):
    """08/12 (usuário): "a média anual quando selecionar todos os meses". Decisão dele: PROJEÇÃO do ano = média mensal x 12,
    só com MESES COMPLETOS: fica fora o mês em que o banco começa (fev/26 começa em 20/02) e o mês atual (em andamento).
    O total do período continua com tudo. Devolve (valor ou None, texto de apoio)."""
    docs = documentos.dropna(subset=["data"])
    if docs.empty:
        return None, "sem notas no período"
    hoje = pd.Timestamp(hoje or pd.Timestamp.today()).normalize()
    meses = pd.to_datetime(docs["data"]).dt.to_period("M")
    fora = {hoje.to_period("M")}
    if inicio_base is not None and not pd.isna(inicio_base):
        ini = pd.Timestamp(inicio_base)
        ini = ini.tz_localize(None) if ini.tzinfo else ini      # a data das notas vem com fuso
        if ini.day > 1:
            fora.add(ini.to_period("M"))
    completos = meses[~meses.isin(fora)]
    if completos.empty:
        return None, "nenhum mês completo no período"
    por_mes = docs.loc[completos.index, "valor_liquido"].groupby(completos).sum()
    n = len(por_mes)
    media = por_mes.mean()
    nomes = "jan fev mar abr mai jun jul ago set out nov dez".split()
    de, ate = por_mes.index.min(), por_mes.index.max()
    faixa = f"{nomes[de.month - 1]}/{de.year % 100:02d}" + ("" if de == ate else f" a {nomes[ate.month - 1]}/{ate.year % 100:02d}")
    return media * 12, f"média de {n} mês(es) completo(s) ({faixa}) x 12"


@st.cache_data(ttl=120, show_spinner=False)
def _condicoes_das_nfs():
    """{nf: condição} e os códigos sem boleto (faturamento.db só leitura). None se o banco não responder.
    16/12: guardado 2 min (a página Vendas usa duas vezes: filtro e tabela por condição)."""
    import sqlite3
    from contextlib import closing

    from . import separacao
    from .paths import DB_PATH
    from .pendencias import ARQUIVO_CONDICOES
    from .saude import ler_condicoes_sem_boleto
    codigos = ler_condicoes_sem_boleto(ARQUIVO_CONDICOES)
    try:
        with closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)) as conn:
            return separacao.condicoes_das_nfs(conn, codigos), codigos
    except Exception:
        return None, codigos


def _curva_abc_clientes(documentos):
    """10/12 (usuário): curva ABC dos clientes pelo valor cobrado do período (um cliente = um CNPJ/CPF)."""
    from . import curva_abc as ABC
    st.subheader("Curva ABC de clientes")
    cli = (documentos.assign(doc=documentos["documento_destinatario"].fillna("").astype(str))
           .groupby("doc").agg(cliente=("destinatario", "first"), uf=("uf_dest", "first"),
                               cidade=("cidade_dest", "first"), valor=("valor_liquido", "sum"),
                               notas=("numero", "nunique")).reset_index())
    res = ABC.resumo(ABC.classificar(cli, "valor"), "valor")
    st.caption(ABC.frase(res, "clientes"))
    caixa = st.expander("Ver o gráfico e a lista (com a classe de cada cliente)", key="exp_vendas_abc",
                        on_change="rerun")
    with caixa:
        if caixa.open:          # só monta quando aberta (a página Vendas já é pesada)
            ABC.mostrar(cli, "cliente", "valor", "clientes", "vendas_abc", colunas=["cidade", "uf", "notas"],
                        column_config={"cliente": "Cliente", "cidade": "Cidade", "uf": "UF", "notas": "Notas"})


def _por_condicao(documentos):
    """03/12 (usuário): vendas por forma e por condição de pagamento (condição do PDF do pedido ligado à NF)."""
    from . import vendas_condicao
    cond_nf, codigos = _condicoes_das_nfs()
    if cond_nf is None:
        st.caption("Vendas por condição de pagamento: banco indisponível agora.")
        return
    base = documentos.rename(columns={"valor_liquido": "valor"})
    por_forma, por_cond = vendas_condicao.tabelas(base, cond_nf, codigos)
    st.subheader("Por condição de pagamento")
    col_a, col_b = st.columns(2)
    with col_a:
        fig = px.bar(por_forma.sort_values("Faturamento"), x="Faturamento", y="Forma de pagamento", orientation="h",
                     text=por_forma.sort_values("Faturamento")["Faturamento"].map(moeda))
        fig.update_yaxes(title="")
        aplicar_tema(fig, height=320)
        fig.update_layout(height=320, xaxis_title="Faturamento (valor cobrado)", margin=dict(l=10, r=130, t=20, b=30))
        fig.update_traces(textposition="outside", cliponaxis=False,
                          hovertemplate="<b>%{y}</b><br>R$ %{x:,.2f}<extra></extra>")
        destacar_maior(fig)
        st.plotly_chart(fig, width="stretch")
    with col_b:
        st.dataframe(por_cond, hide_index=True, width="stretch", height=320, column_config={
            "Faturamento": st.column_config.NumberColumn(format="R$ %.2f"),
            "Ticket médio": st.column_config.NumberColumn(format="R$ %.2f"),
            "% do total": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100)})
    sem = por_forma.loc[por_forma["Forma de pagamento"] == vendas_condicao.SEM_PEDIDO, "Notas"].sum()
    st.caption("A condição vem do PDF do pedido ligado a cada NF (o XML não traz). Forma de pagamento pelas regras já "
               "combinadas: LINK PGTO, À VISTA, entrada no ATO, códigos sem boleto."
               + (f" {int(sem)} nota(s) sem pedido ligado." if sem else ""))


def cabecalho_operacao(titulo):
    """14/12: a página desenha o cabeçalho ANTES da barra de filtros (que fica no topo, logo abaixo dele)."""
    page_header(titulo, f"Análise operacional de {titulo.lower()}.", "Análise Faturamento")


def render_operacao_page(titulo, tipo_operacao, rotulo_total, notas, itens, mostrar_total=False, inicio_base=None,
                         cabecalho=True):
    inject_card_css()
    itens_operacao, documentos = preparar_documentos(notas, itens, tipo_operacao)

    if cabecalho:
        cabecalho_operacao(titulo)

    if documentos.empty:
        st.info("Sem dados para os filtros selecionados.")
        return

    bruto = None
    if tipo_operacao == "VENDA":
        # Mesmo número da página principal e dos relatórios (definição de 09/11):
        # faturamento = valor COBRADO por nota = vNF - itens bonificados da nota.
        vendas_n = rel.notas_de_venda(notas, itens)
        comp = rel.composicao_faturamento(vendas_n, itens, notas=notas)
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
        # 08/12 (usuário): com mais de um mês, também a projeção do ano (média dos meses completos x 12)
        if gran == "mes":
            col7, col8, col5, col6 = st.columns(4)
            proj, apoio_proj = projecao_anual(documentos, inicio_base)
            with col8:
                metric_card("projeção anual", moeda(proj) if proj is not None else "—", apoio_proj,
                            ajuda="Quanto daria um ano inteiro no ritmo do período: média por mês x 12. Só entram meses "
                                  "completos: o mês em que o banco começa (fev/26, desde 20/02) e o mês atual ficam fora "
                                  "da média. O card Faturamento continua com o total de tudo.")
        else:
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
        destacar_maior(fig_clientes)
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
        destacar_maior(fig_uf)
        st.plotly_chart(fig_uf, width="stretch")

    if tipo_operacao == "VENDA":
        _por_condicao(documentos)
        _curva_abc_clientes(documentos)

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
    destacar_maior(fig_produtos)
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
