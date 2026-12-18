from datetime import date, timedelta

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import relatorios as rel
from utils.auth import require_login
from utils.data_loader import carregar_dados, carregar_fretes
from utils.filters import manter_validos, restaurar_estado, salvar_estado
from utils.ui import inject_card_css, metric_card, page_header
from utils.portal import abas_liberadas, pode  # noqa: E402


st.set_page_config(
    page_title="Relatórios",
    page_icon="🧾",
    layout="wide",
)

require_login("relatorios")
inject_card_css()

# mantém as escolhas desta página ao navegar para outras e voltar
restaurar_estado()


def _persistir():
    salvar_estado([
        k for k in list(st.session_state.keys())
        if str(k).startswith("rel_") and k != "rel_arquivos"
    ])

page_header(
    "Relatórios",
    "Gere relatórios de vendas, faturamento e fretes em Excel ou PDF, filtrando por período.",
    "Análise Faturamento",
)


# =========================================================
# DADOS
# =========================================================

notas, itens, _, _ = carregar_dados()

if notas.empty or itens.empty:
    st.info("Nenhum dado disponível. Importe os XMLs na página inicial para gerar relatórios.")
    st.stop()

notas = notas.copy()
notas["data"] = pd.to_datetime(notas["data"], errors="coerce")

fretes = None
erro_fretes = None
try:
    fretes = rel.preparar_fretes(carregar_fretes(), notas)
except FileNotFoundError:
    erro_fretes = (
        "Planilha de fretes não encontrada. Coloque o arquivo **fretes_2026.xlsx** "
        "(aba **Fretes**) na raiz do projeto para habilitar os relatórios de frete."
    )
except Exception as exc:  # planilha com formato inesperado
    erro_fretes = f"Não foi possível ler a planilha de fretes: {exc}"

datas = notas["data"].dropna()
if datas.empty:
    st.warning("As notas importadas não possuem datas válidas.")
    st.stop()

dmin, dmax = datas.min().date(), datas.max().date()
if fretes is not None:
    ini_f, fim_f = fretes["_ini"].dropna(), fretes["_fim"].dropna()
    if not ini_f.empty:
        dmin = min(dmin, ini_f.min().date())
        dmax = max(dmax, fim_f.max().date())


# =========================================================
# FILTROS
# =========================================================

opcoes_tipo = ["Vendas / Faturamento"]
if fretes is not None:
    opcoes_tipo += ["Fretes", "Completo (Vendas + Fretes)"]
opcoes_tipo += ["Logística"]     # 26/11 (usuário): separação, liberação, entregas, motoristas, canhotos e fretes
opcoes_tipo += ["Vendedores"]    # 27/11 (usuário): faturamento por vendedor, clientes, carteira parada
opcoes_tipo += ["Produtos"]      # 09/12 (usuário): marca, tipo, ranking, quedas, parados, bonificação por produto
import importlib.util as _ilu    # 03/12: a opção só aparece quando o módulo do relatório Financeiro já está instalado
if pode("faturamento/Financeiro") and _ilu.find_spec("utils.relatorio_financeiro") is not None:
    # 02/12 (usuário): só quem vê o painel Financeiro (o perfil Faturamento não)
    opcoes_tipo += ["Financeiro"]    # boletos a vencer, vencidos, recebido, à vista/link a conferir

if pode("faturamento/Fitora"):
    opcoes_tipo += ["Fitora"]      # 03/12 (usuário): relatório à parte da filial (lojas, influencers, tudo faturado)

# 04/12 (usuário): o perfil escolhe quais relatórios vê (portal: "faturamento/Relatorios#<chave>"; sem nenhum marcado = todos).
# Compara com a lista completa ANTES de tirar os indisponíveis: quem só tem um relatório que não pode abrir não vê os outros.
CHAVES_TIPO = {"Vendas / Faturamento": "vendas", "Fretes": "fretes", "Completo (Vendas + Fretes)": "completo",
               "Logística": "logistica", "Vendedores": "vendedores", "Financeiro": "financeiro", "Fitora": "fitora",
               "Produtos": "produtos"}
_liberados = {c for c, _ in abas_liberadas("Relatorios", [(c, t) for t, c in CHAVES_TIPO.items()])}
opcoes_tipo = [t for t in opcoes_tipo if CHAVES_TIPO[t] in _liberados]
if not opcoes_tipo:
    st.info("Nenhum relatório liberado para o seu perfil. Peça ao administrador (portal, tela Perfis).")
    st.stop()

st.html('<div class="section-label">CONFIGURAÇÃO</div>')

PRESETS = [   # 24/11 (usuário): começa no mês atual; "Hoje" = só o dia
    "Mês atual", "Hoje", "Todo o período", "Mês anterior", "Últimos 30 dias",
    "Últimos 90 dias", "Ano atual", "Ano anterior", "Personalizado",
]

# valores guardados que deixaram de existir (ex.: planilha de fretes ausente)
if st.session_state.get("rel_tipo") not in opcoes_tipo:
    st.session_state.pop("rel_tipo", None)
if st.session_state.get("rel_preset") not in PRESETS:
    st.session_state.pop("rel_preset", None)

col_tipo, col_preset = st.columns([2, 1])
with col_tipo:
    tipo = st.radio("Tipo de relatório", opcoes_tipo, horizontal=True, key="rel_tipo")
with col_preset:
    preset = st.selectbox("Período", PRESETS, key="rel_preset")

if erro_fretes:
    st.warning(erro_fretes)

hoje = date.today()
if preset == "Mês atual":
    ini_padrao, fim_padrao = hoje.replace(day=1), hoje
elif preset == "Hoje":
    ini_padrao, fim_padrao = hoje, hoje
elif preset == "Mês anterior":
    fim_padrao = hoje.replace(day=1) - timedelta(days=1)
    ini_padrao = fim_padrao.replace(day=1)
elif preset == "Últimos 30 dias":
    ini_padrao, fim_padrao = hoje - timedelta(days=29), hoje
elif preset == "Últimos 90 dias":
    ini_padrao, fim_padrao = hoje - timedelta(days=89), hoje
elif preset == "Ano atual":
    ini_padrao, fim_padrao = date(hoje.year, 1, 1), hoje
elif preset == "Ano anterior":
    ini_padrao, fim_padrao = date(hoje.year - 1, 1, 1), date(hoje.year - 1, 12, 31)
else:  # Todo o período / Personalizado
    ini_padrao, fim_padrao = dmin, dmax

# a chave muda junto com o preset, o que redefine as datas ao trocar de período rápido
st.session_state.setdefault(f"rel_ini_{preset}", ini_padrao)
st.session_state.setdefault(f"rel_fim_{preset}", fim_padrao)

col_ini, col_fim = st.columns(2)
with col_ini:
    inicio = st.date_input("Data inicial", format="DD/MM/YYYY", key=f"rel_ini_{preset}")
with col_fim:
    fim = st.date_input("Data final", format="DD/MM/YYYY", key=f"rel_fim_{preset}")

_persistir()

if inicio > fim:
    st.error("A data inicial não pode ser maior que a data final.")
    st.stop()

quer_vendas = tipo in ("Vendas / Faturamento", "Completo (Vendas + Fretes)")
quer_fretes = tipo in ("Fretes", "Completo (Vendas + Fretes)")
quer_logistica = tipo == "Logística"
quer_vendedores = tipo == "Vendedores"
quer_financeiro = tipo == "Financeiro"
quer_fitora = tipo == "Fitora"
quer_produtos = tipo == "Produtos"

ufs_v, clientes_v, regioes_f, ufs_f, transp_f = [], [], [], [], []
with st.expander("Filtros adicionais (opcional)"):
    if quer_vendas or quer_produtos:
        st.caption("Vendas")
        opcoes_uf_v = sorted(notas["uf_dest"].dropna().astype(str).unique())
        opcoes_cli_v = sorted(notas["destinatario"].dropna().astype(str).unique())
        manter_validos("rel_ufs_v", opcoes_uf_v)
        manter_validos("rel_clientes_v", opcoes_cli_v)

        c1, c2 = st.columns(2)
        with c1:
            ufs_v = st.multiselect("UF do cliente", opcoes_uf_v, key="rel_ufs_v")
        with c2:
            clientes_v = st.multiselect("Cliente", opcoes_cli_v, key="rel_clientes_v")
    if quer_fretes and fretes is not None:
        st.caption("Fretes")
        opcoes_reg = sorted(fretes["REGIAO"].unique())
        opcoes_uf_f = sorted(fretes["ESTADO"].unique())
        opcoes_tr = sorted(fretes["TRANSPORTADORA"].unique())
        manter_validos("rel_reg_f", opcoes_reg)
        manter_validos("rel_uf_f", opcoes_uf_f)
        manter_validos("rel_tr_f", opcoes_tr)

        c1, c2, c3 = st.columns(3)
        with c1:
            regioes_f = st.multiselect("Região", opcoes_reg, key="rel_reg_f")
        with c2:
            ufs_f = st.multiselect("UF (frete)", opcoes_uf_f, key="rel_uf_f")
        with c3:
            transp_f = st.multiselect("Transportadora", opcoes_tr, key="rel_tr_f")

_persistir()


# =========================================================
# MONTAGEM DOS RELATÓRIOS
# =========================================================

relatorios = []

if quer_vendas:
    # 03/12 (usuário): condição de pagamento de cada NF (pedido ligado -> PDF), só leitura
    import sqlite3 as _sq
    from contextlib import closing as _cl

    from utils import separacao as _sep
    from utils.paths import DB_PATH as _DBV
    from utils.pendencias import ARQUIVO_CONDICOES as _ARQ
    from utils.saude import ler_condicoes_sem_boleto as _ler_cond
    _codigos = _ler_cond(_ARQ)
    try:
        with _cl(_sq.connect(f"file:{_DBV}?mode=ro", uri=True, timeout=30)) as _c:
            _cond_nf = _sep.condicoes_das_nfs(_c, _codigos)
    except Exception:          # sem a condição: o relatório sai sem a coluna e sem as tabelas por condição
        _cond_nf = None
    _rel_vendas = rel.montar_vendas(notas, itens, inicio, fim, ufs_v or None, clientes_v or None, _cond_nf, _codigos)
    # 09/12 (usuário): marca e tipo dos produtos no relatório de Vendas (utils/relatorio_produtos.py)
    from utils import relatorio_produtos as _rprod
    with _cl(_sq.connect(f"file:{_DBV}?mode=ro", uri=True, timeout=30)) as _c:
        _rprod.acrescentar_ao_de_vendas(_rel_vendas, _c, notas, itens, inicio, fim, ufs_v or None, clientes_v or None)
    relatorios.append(_rel_vendas)

if quer_produtos:       # 09/12 (usuário): relatório próprio de produtos
    import sqlite3
    from contextlib import closing

    from utils import relatorio_produtos as _rprod
    from utils.paths import DB_PATH as _DBP
    with closing(sqlite3.connect(f"file:{_DBP}?mode=ro", uri=True, timeout=30)) as conn_ro:
        relatorios.append(_rprod.montar(conn_ro, notas, itens, inicio, fim, ufs_v or None, clientes_v or None))

if quer_fretes and fretes is not None:
    faturamento = rel.faturamento_do_periodo(notas, itens, inicio, fim, ufs_f or None)
    relatorios.append(
        rel.montar_fretes(
            fretes, inicio, fim, faturamento=faturamento,
            regioes=regioes_f or None, ufs=ufs_f or None, transportadoras=transp_f or None,
        )
    )

if quer_logistica:
    # bancos em SÓ LEITURA: o do faturamento e o do Frete Analytics (romaneios, motoristas, canhotos)
    import sqlite3
    from contextlib import closing

    from utils import avisos_frete, canhotos as canh, relatorio_logistica
    from utils.paths import DB_PATH
    with closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)) as conn_ro:
        con_frete = avisos_frete.conectar_frete_ro()
        if con_frete is None:
            relatorios.append(relatorio_logistica.montar(conn_ro, inicio, fim, None, fretes, canh.na_pasta()))
        else:
            with con_frete as cf:
                relatorios.append(relatorio_logistica.montar(conn_ro, inicio, fim, cf, fretes, canh.na_pasta()))

if quer_vendedores:
    import sqlite3
    from contextlib import closing

    from utils import vendedores as _vend
    from utils.paths import DB_PATH as _DB
    with closing(sqlite3.connect(f"file:{_DB}?mode=ro", uri=True, timeout=30)) as conn_ro:
        relatorios.append(_vend.montar_relatorio(conn_ro, notas, itens, inicio, fim))

if quer_financeiro:     # 03/12: relatório da sessão do painel Financeiro (utils/relatorio_financeiro.py)
    import sqlite3
    from contextlib import closing

    from utils import relatorio_financeiro as _fin
    from utils.paths import DB_PATH as _DBF
    with closing(sqlite3.connect(f"file:{_DBF}?mode=ro", uri=True, timeout=30)) as conn_ro:
        relatorios.append(_fin.montar(conn_ro, inicio, fim))

if quer_fitora:       # 03/12: banco próprio da filial (data/fitora.db, só leitura); filtros de UF/cliente não valem
    from utils import fitora as _nut, relatorio_fitora as _rnut
    _n_nut, _i_nut = _nut.carregar()
    relatorios.append(_rnut.montar(_n_nut, _i_nut, inicio, fim))

if all(r.vazio for r in relatorios):
    st.warning("Nenhum dado encontrado para o período e filtros selecionados.")
    st.stop()


# =========================================================
# CONTEÚDO DO RELATÓRIO (resumido / completo / personalizado)
# =========================================================

st.html('<div class="section-label">CONTEÚDO</div>')

NIVEIS = {
    "Resumido": "Indicadores, destaques e os principais rankings (top 5 no PDF; o Excel leva todas as linhas). Cabe em 1 ou 2 páginas.",
    "Completo": "Todas as tabelas, gráficos e o detalhamento linha a linha no Excel.",
    "Personalizado": "Você escolhe exatamente quais informações entram.",
}
if st.session_state.get("rel_nivel") not in NIVEIS:
    st.session_state.pop("rel_nivel", None)

nivel = st.radio("Nível de detalhe", list(NIVEIS), horizontal=True, key="rel_nivel")
st.caption(NIVEIS[nivel])

selecoes = {}
top_n = None
if nivel == "Resumido":
    selecoes = {r.prefixo: rel.selecao_padrao_resumido(r.prefixo) for r in relatorios}
    top_n = rel.RESUMIDO_TOP_N
elif nivel == "Completo":
    selecoes = {r.prefixo: rel.selecao_completa(r.prefixo) for r in relatorios}
else:
    for r in relatorios:
        if r.vazio:
            continue
        opcoes = rel.selecao_completa(r.prefixo)
        chave_sel = f"rel_sel_{r.prefixo}"
        st.session_state.setdefault(chave_sel, rel.selecao_padrao_resumido(r.prefixo))
        manter_validos(chave_sel, opcoes)
        selecoes[r.prefixo] = st.multiselect(
            f"O que incluir - {r.titulo}",
            opcoes,
            format_func=lambda x, pref=r.prefixo: rel.rotulo_opcao(pref, x),
            key=chave_sel,
        )

    OPCOES_LINHAS = ["Padrão", "5", "10", "20"]
    if st.session_state.get("rel_linhas") not in OPCOES_LINHAS:
        st.session_state.pop("rel_linhas", None)
    linhas_rank = st.selectbox(
        "Linhas nos rankings (clientes, UFs, produtos...)",
        OPCOES_LINHAS,
        help="Vale para o PDF. O Excel sempre leva todas as linhas (curva ABC com A, B e C).",
        key="rel_linhas",
    )
    top_n = None if linhas_rank == "Padrão" else int(linhas_rank)

_persistir()

relatorios = [
    rel.filtrar_relatorio(r, selecoes.get(r.prefixo, []), top_n) for r in relatorios
]

if not rel.tem_conteudo(relatorios):
    st.warning("Selecione ao menos uma informação para incluir no relatório.")
    st.stop()


def _resumo_filtros():
    partes = []
    if ufs_v:
        partes.append("UF vendas: " + ", ".join(ufs_v))
    if clientes_v:
        texto = ", ".join(clientes_v[:3]) + (f" (+{len(clientes_v) - 3})" if len(clientes_v) > 3 else "")
        partes.append("Clientes: " + texto)
    if regioes_f:
        partes.append("Região: " + ", ".join(regioes_f))
    if ufs_f:
        partes.append("UF frete: " + ", ".join(ufs_f))
    if transp_f:
        partes.append("Transportadora: " + ", ".join(transp_f))
    return " | ".join(partes) or None


# =========================================================
# GERAR ARQUIVOS
# =========================================================

TITULOS = {
    "Vendas / Faturamento": ("Relatório de Vendas e Faturamento", "Relatorio Vendas"),
    "Fretes": ("Relatório de Fretes", "Relatorio Fretes"),
    "Completo (Vendas + Fretes)": ("Relatório Completo - Vendas e Fretes", "Relatorio Completo"),
    "Logística": ("Relatório de Logística", "Relatorio Logistica"),
    "Vendedores": ("Relatório de Vendedores", "Relatorio Vendedores"),
    "Financeiro": ("Relatório Financeiro", "Relatorio Financeiro"),
    "Fitora": ("Relatório Fitora", "Relatorio Fitora"),
    "Produtos": ("Relatório de Produtos", "Relatorio Produtos"),
}
titulo, prefixo_arquivo = TITULOS[tipo]
periodo_txt = rel.periodo_texto(inicio, fim)
filtros_txt = _resumo_filtros()

assinatura = (
    tipo, str(inicio), str(fim),
    tuple(ufs_v), tuple(clientes_v), tuple(regioes_f), tuple(ufs_f), tuple(transp_f),
    nivel, top_n, tuple((k, tuple(v)) for k, v in sorted(selecoes.items())),
)

if nivel == "Resumido":
    prefixo_arquivo += " resumido"
elif nivel == "Personalizado":
    prefixo_arquivo += " personalizado"

st.html('<div class="section-label">EXPORTAR</div>')

if st.button("Gerar relatórios (Excel e PDF)", type="primary", width="stretch"):
    with st.spinner("Gerando arquivos..."):
        st.session_state["rel_arquivos"] = {
            "assinatura": assinatura,
            "xlsx": rel.gerar_excel(relatorios, titulo, periodo_txt, filtros_txt),
            "pdf": rel.gerar_pdf(relatorios, titulo, periodo_txt, filtros_txt),
            "nome_xlsx": rel.nome_arquivo(prefixo_arquivo, inicio, fim, "xlsx"),
            "nome_pdf": rel.nome_arquivo(prefixo_arquivo, inicio, fim, "pdf"),
        }

arquivos = st.session_state.get("rel_arquivos")
if arquivos and arquivos["assinatura"] == assinatura:
    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "Baixar Excel (.xlsx)",
            data=arquivos["xlsx"],
            file_name=arquivos["nome_xlsx"],
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )
    with d2:
        st.download_button(
            "Baixar PDF",
            data=arquivos["pdf"],
            file_name=arquivos["nome_pdf"],
            mime="application/pdf",
            width="stretch",
        )
    st.caption(
        "O Excel traz o resumo, todas as tabelas, gráficos e o detalhamento nota a nota. "
        "O PDF traz os destaques, gráficos e rankings principais."
    )
elif arquivos:
    st.info("Período ou filtros alterados. Clique em **Gerar relatórios** para atualizar os arquivos.")


# =========================================================
# PRÉVIA NA TELA
# =========================================================

def _config_colunas(tabela):
    config = {}
    for coluna, formato in tabela.fmt.items():
        if coluna not in tabela.df.columns:
            continue
        if formato == "moeda":
            config[coluna] = st.column_config.NumberColumn(format="R$ %.2f")
        elif formato == "pct":
            config[coluna] = st.column_config.NumberColumn(format="%.1f%%")
        elif formato == "int":
            config[coluna] = st.column_config.NumberColumn(format="%d")
        elif formato == "num":
            config[coluna] = st.column_config.NumberColumn(format="%.2f")
        elif formato == "data":
            config[coluna] = st.column_config.DatetimeColumn(format="DD/MM/YYYY")
    return config


st.html('<div class="section-label">PRÉVIA</div>')

for r in relatorios:
    st.subheader(r.titulo)

    if r.vazio:
        st.info("Sem dados para o período/filtros selecionados.")
        continue

    por_linha = 4
    kpis_tela = r.kpis if r.mostrar_kpis else []
    for k in range(0, len(kpis_tela), por_linha):
        colunas = st.columns(por_linha)
        for coluna, (rotulo, valor, formato, detalhe) in zip(colunas, kpis_tela[k:k + por_linha]):
            with coluna:
                metric_card(rotulo.lower(), rel.formatar_valor(valor, formato), detalhe)

    if r.mostrar_destaques:
        st.markdown("**Destaques**")
        for texto in r.destaques:
            st.markdown(f"- {texto}")
    for aviso in r.avisos:
        st.caption(f"Atenção: {aviso}")
    if r.mostrar_destaques and r.analises:       # 26/11: sugestões e possíveis erros (como um analista olharia)
        with st.container(border=True):
            st.markdown("**🔎 Análise e sugestões**")
            for texto in r.analises:
                st.markdown(f"- {texto}")

    for tabela in r.tabelas:
        if tabela.df.empty:
            continue
        with st.expander(f"{tabela.nome} ({len(tabela.df)} linhas)", expanded=False):
            st.dataframe(
                tabela.df,
                width="stretch",
                hide_index=True,
                height=320,
                column_config=_config_colunas(tabela),
            )
