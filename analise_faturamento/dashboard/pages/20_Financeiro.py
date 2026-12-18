"""Financeiro, fase 1 (02/12, plano aprovado pelo usuário): títulos em atraso, pedidos à vista e LINK PGTO e uma lista
de conferência. LÊ as planilhas do financeiro (cópia em data/cache/financeiro); regras em utils/financeiro.py.
Única gravação nelas (usuário, 02/12): "Marcar como pago" na aba À vista e Link grava UMA linha na Entradas a vista
BANCO ou na Pagamentos Via Link Cartão, com prévia (utils/planilha_financeiro.py; registro em data/financeiro.db).
Plano: https://claude.ai/artifact/Kqk3j9pz2rFTVPE34qdXUe"""
import sqlite3
from contextlib import closing
import calendar
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Financeiro", page_icon="💰", layout="wide")

from utils import consulta, financeiro as F, financeiro_db as FDB, planilha_financeiro as PF, saude  # noqa: E402
from utils import vendedores as V  # noqa: E402
from utils import vendas_condicao as VC  # noqa: E402
from utils import liquidados_banco as LB  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.relatorios import Tabela, _escrever_tabela  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import BACKUP_DIR, DATA_DIR, DB_PATH, PROJECT_ROOT  # noqa: E402
from utils.periodo import filtro_periodo  # noqa: E402
from utils.portal import abas_da_pagina, pode, usuario  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

CNPJ_MATRIZ = consulta.CNPJ_MATRIZ
inject_card_css()
page_header("Financeiro", "Títulos em atraso (COBRANÇA DIÁRIA), pedidos à vista e LINK PGTO e o que conferir. "
            "As planilhas do financeiro são só lidas; a única gravação é o \"Marcar como pago\" (uma linha, com "
            "prévia).", "Financeiro")


def conectar():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def data_br(d):
    return d.strftime("%d/%m/%Y") if d else "—"


def quando(origem, mod):
    txt = f"modificada em {mod:%d/%m %H:%M}" if mod else ""
    return f"{txt} (cópia local: a rede não respondeu)" if origem == "cópia local" else txt


# ---------------------------------------------------------------- leitura (cache pela data do arquivo)
@st.cache_data(show_spinner=False, max_entries=4)
def _cobranca(caminho, nome, _mod):
    return F.ler_cobranca(caminho, nome)


@st.cache_data(show_spinner=False, max_entries=2)
def _banco_ativo(caminho, _mod):
    return F.ler_banco_ativo(caminho), F.ler_protestados(caminho)


@st.cache_data(show_spinner=False, max_entries=2)
def _liquidados(caminho, _mod):
    return F.ler_liquidados(caminho)


@st.cache_data(show_spinner=False, max_entries=6)
def _pagamentos(caminho, leitor, _mod):
    return {"avista": F.ler_entradas_a_vista, "cartao": F.ler_link_cartao, "cielo": F.ler_link_cielo}[leitor](caminho)


def _mtime(caminho):
    try:
        return caminho.stat().st_mtime
    except (OSError, AttributeError):
        return None


fontes = {}
with st.spinner("Lendo as planilhas do financeiro..."):
    cam, origem, mod, nome = F.localizar_cobranca()
    fontes["COBRANÇA DIÁRIA"] = (nome, origem, mod)
    data_aba, cob_dia = _cobranca(str(cam), nome, _mtime(cam)) if cam else (None, pd.DataFrame(columns=F.COLS_COBRANCA))
    c, o, m, n = F.localizar_protestados()
    fontes["VENCIDOS E PROTESTADOS"] = (n, o, m)
    ativo, protestados = _banco_ativo(str(c), _mtime(c)) if c else (pd.DataFrame(columns=F.COLS_COBRANCA),) * 2
    # usuário (02/12): vale a lista mais atualizada das duas
    fonte_atr, data_ref, cobranca = F.escolher_lista([
        (f"{nome}, aba do dia {data_aba:%d/%m/%Y}" if data_aba else nome, data_aba, cob_dia),
        (f"{n}, aba COBRANCA DIARIA BANCO ATIVO" if n else None, m.date() if m else None, ativo)])
    pagamentos = []
    for rotulo, padrao, leitor in [("Entradas à vista", "Entradas a vista*.xlsx", "avista"),
                                   ("Link (Cartão)", "Pagamentos Via Link Cart*.xlsx", "cartao"),
                                   ("Link (Cielo)", "Pagamentos Via Link Cielo*.xlsx", "cielo")]:
        c, o, m, n = F.localizar_contas_receber(padrao)
        fontes[rotulo] = (n, o, m)
        if c:
            pagamentos.append(_pagamentos(str(c), leitor, _mtime(c)))
    pagamentos = F.juntar_pagamentos(*pagamentos)
    c, o, m, n = F.localizar_contas_receber("T*TULOS LIQUIDADOS*.xlsx")
    fontes["TÍTULOS LIQUIDADOS"] = (n, o, m)
    liquidados = _liquidados(str(c), _mtime(c)) if c else pd.DataFrame(columns=F.COLS_LIQUIDADOS)

faltando = [k for k, (n, _, _) in fontes.items() if not n]
if faltando:
    st.warning("Planilha(s) não encontrada(s) na rede nem na cópia local: " + ", ".join(faltando) + ".")
if any(o == "cópia local" for _, o, _ in fontes.values()):
    st.warning("A rede não respondeu: os números abaixo vêm da última cópia local das planilhas (veja as datas no fim "
               "da página).")

hoje = date.today()
with conectar() as conn:
    notas = F.notas_da_matriz(conn, CNPJ_MATRIZ)
    vinc, _ = consulta.vinculos(conn)
    docs = notas[["numero", "documento_destinatario"]]
    vend = V.atribuir(conn, docs, vinculos=vinc)[["numero", "vendedor"]] if not docs.empty else \
        pd.DataFrame(columns=["numero", "vendedor"])
    vend["vendedor"] = vend["vendedor"].replace(V.SEM_VENDEDOR, "")
    nfs_info = notas.merge(vend, on="numero", how="left")
    codigos = saude.ler_condicoes_sem_boleto(PROJECT_ROOT / "config" / "condicoes_sem_boleto.txt")
    pedidos = F.pedidos_avista_link(conn, codigos)
    conferidas = saude.conferidos(conn, "pagamento")
    duplicatas = F.duplicatas_do_banco(conn, CNPJ_MATRIZ)
    cond_nfs = F.condicoes_das_nfs(conn, codigos, vinc)     # 02/12: boletos a vencer (condição do pedido de cada NF)
    _vp = V.vendedores_dos_pedidos(conn)
    vend_pedido = dict(zip(_vp["pedido"].astype(int), _vp["vendedor"]))

# pagamentos marcados no portal que ainda não estão na planilha também contam como pagos (02/12)
conn_fin = FDB.conectar()
registros = FDB.ativos(conn_fin)
pagamentos = F.juntar_pagamentos(pagamentos, FDB.como_pagamentos(registros))

atr_todos = F.atrasos(cobranca, hoje, nfs_info)
jur_todos = F.juridico(protestados, hoje, nfs_info)
# 04/12 (usuário): vendedor corrigido à mão no portal vale sobre o da planilha (financeiro.db; a planilha não muda)
corr_vend = FDB.vendedores_corrigidos(conn_fin)
atr_todos = F.aplicar_vendedores(atr_todos, corr_vend)
jur_todos = F.aplicar_vendedores(jur_todos, corr_vend)
pode_conferir = esta_maquina() or pode("conferir_pagamentos")
pode_pagar = esta_maquina() or pode("registrar_pagamento")
PASTA_BACKUP_PLANILHAS = BACKUP_DIR / "planilhas_financeiro"

# ---------------------------------------------------------------- à vista e link (calculado antes, para a bolinha)
por_pedido = F.nfs_por_pedido(vinc)
av = F.avista_e_link(pedidos, pagamentos, por_pedido, notas, hoje, conferidas)
a_conferir = av[av["situacao"] == F.SIT_SEM_PAGAMENTO] if not av.empty else av

# ---------------------------------------------------------------- filtro de período da página (usuário, 03/12)
_datas = [v for v in cobranca["vencimento"] if v is not None and not pd.isna(v)] +     [v for v in duplicatas["vencimento"] if v is not None and not pd.isna(v)]
PRIMEIRA = min(_datas + [date(hoje.year, 1, 1)])
ULTIMA = max(_datas + [hoje])
_fim_mes = date(hoje.year, hoje.month, calendar.monthrange(hoje.year, hoje.month)[1])
# começa em "Todos" (com o período do mês até hoje, os boletos a vencer e os atrasos antigos sumiriam)
st.session_state.setdefault("fin_per_inicio", PRIMEIRA)
st.session_state.setdefault("fin_per_fim", ULTIMA)


def _periodo(ini, fim):
    st.session_state["fin_per_inicio"], st.session_state["fin_per_fim"] = ini, fim


def cond_rotulo(nf):
    """Condição de pagamento da NF para o filtro (16/12)."""
    try:
        c = cond_nfs.get(int(nf))
    except (TypeError, ValueError):
        c = None
    if c is None:
        return VC.SEM_PEDIDO
    return VC.sem_codigo(c[0]) or VC.NAO_LIDA


COND_OPCOES = sorted({cond_rotulo(nf) for nf in cond_nfs} - {VC.SEM_PEDIDO, VC.NAO_LIDA}) + [VC.NAO_LIDA, VC.SEM_PEDIDO]

with st.container(border=True):
    st.markdown("**Período** (vencimento dos títulos; nos recebidos, a data da baixa; no à vista e link, a data do "
                "pedido ou da NF)")
    ini, fim = filtro_periodo("fin_per", PRIMEIRA, ULTIMA)
    atalhos = st.columns(5)
    _ontem_de, _ontem_ate = F.janela_ontem(hoje)
    for i, (col, (rot, a, b)) in enumerate(zip(atalhos, [
            ("Ontem", _ontem_de, _ontem_ate), ("Próximos 7 dias", hoje, hoje + timedelta(days=7)),
            ("Próximos 30 dias", hoje, hoje + timedelta(days=30)), ("Mês inteiro", hoje.replace(day=1), _fim_mes),
            ("Ano", date(hoje.year, 1, 1), date(hoje.year, 12, 31))])):
        col.button(rot, key=f"fin_per_atalho{i}", on_click=_periodo, args=(a, b), width="stretch")
    filtrado = (ini, fim) != (PRIMEIRA, ULTIMA)
    c1, c2 = st.columns([1, 3])
    mostrar_filial = c1.toggle("Mostrar a filial (conta 998)", value=False, key="fin_filial",
                               help="Pedido do usuário (02/12): a filial entra, mas fica oculta até alguém abrir. "
                                    "Vale para todas as abas.")
    if not mostrar_filial and atr_todos["filial"].any():
        c2.caption(f"{int(atr_todos['filial'].sum())} título(s) da filial ocultos na lista de cobrança.")
    if filtrado:
        st.caption(f"Mostrando de **{data_br(ini)}** a **{data_br(fim)}**. Os avisos de conferência (à vista/link "
                   "sem pagamento) aparecem sempre, de qualquer data.")
    # 16/12 (usuário: "filtro por condição de pagamento tanto em algum lugar do financeiro como em vendas"). A condição
    # vem do PDF do pedido ligado à NF (o XML não traz), no mesmo texto dos relatórios (sem o código, prazos padronizados).
    cond_sel = st.multiselect("Condição de pagamento", COND_OPCOES, key="fin_cond", placeholder="Todas",
                              help="Vale para Atrasos, Protestos e jurídico, A vencer e À vista e Link. A condição vem do "
                                   "pedido ligado à NF; NF sem pedido ligado fica em \"" + VC.SEM_PEDIDO + "\".")


moeda_col = st.column_config.NumberColumn(format="R$ %.2f")
cfg = {"Valor": moeda_col, "Multa": moeda_col, "Juros": moeda_col, "Total com encargos": moeda_col,
       "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
       "Emissão da NF": st.column_config.DateColumn(format="DD/MM/YYYY"),
       "NF": st.column_config.NumberColumn(format="%d")}


def na_condicao_(nfs):
    """Máscara: NF com a condição escolhida (tudo, sem escolha)."""
    return [True] * len(nfs) if not cond_sel else [cond_rotulo(n) in cond_sel for n in nfs]


def no_periodo_(datas):
    """Máscara: data dentro do período escolhido."""
    return [d is not None and not pd.isna(d) and ini <= d <= fim for d in datas]


# promessas de pagamento escritas no Status (fase 2, item 3): aviso no topo das vencidas (sem a filial)
def _sem_filial(df):
    return df[~df["filial"]] if not df.empty else df


prom_todas = F.promessas([("Lista de cobrança", atr_todos), ("Protestos e jurídico", jur_todos)], hoje)

# histórico automático do Status (fase 2, item 4): cada abertura compara o Status lido com a última foto e guarda o que
# mudou no financeiro.db. Só com as DUAS listas lidas (sem uma delas, todos os títulos dela pareceriam "saídos").
ORIGEM_COB, ORIGEM_JUR = "Lista de cobrança", "Protestos e jurídico"
if fonte_atr and not cobranca.empty and not protestados.empty:
    try:
        FDB.registrar_foto(conn_fin, F.titulos_para_historico([(ORIGEM_COB, atr_todos), (ORIGEM_JUR, jur_todos)]))
    except Exception as e:      # o histórico nunca impede a página de abrir
        st.caption(f"Histórico do Status não registrado nesta abertura: {type(e).__name__}.")
INICIO_HIST = FDB.primeira_foto(conn_fin)


def janela_vendedor(df, chave_ui):
    """Corrigir o vendedor de um título (usuário, 04/12: "janela de vendedor dando pra editar se for necessário").
    Grava só no financeiro.db; a planilha não muda. Os com "VERIFICAR VENDEDOR" aparecem primeiro."""
    if df.empty:
        return
    pend = int(df["vendedor_verificar"].sum()) if "vendedor_verificar" in df else 0
    with st.expander("✏️ Corrigir o vendedor de um título" + (f" ({pend} com \"verificar vendedor\")" if pend else "")):
        if not (pode_conferir or pode_pagar):
            st.caption("Corrigir o vendedor: só com a permissão do perfil Financeiro ou neste computador.")
            return
        ordem = df.assign(_o=(~df.get("vendedor_verificar", pd.Series(False, index=df.index)).astype(bool)).astype(int))
        ordem = ordem.sort_values(["_o", "cliente", "vencimento"])
        rot = {c: f"{cl} · NF {int(n) if pd.notna(n) else '—'} · venc. {data_br(v)} · {moeda(vl)} · vendedor: {vd or '—'}"
                  + (" (corrigido)" if corr else "")
               for c, cl, n, v, vl, vd, corr in zip(ordem["chave"], ordem["cliente"], ordem["nf"], ordem["vencimento"],
                                                     ordem["valor"], ordem["vendedor"], ordem["vendedor_corrigido"])}
        esc = st.selectbox("Título", list(rot), format_func=rot.get, index=None, placeholder="Escolha o título",
                           key=f"{chave_ui}_vend_tit")
        nomes = sorted({str(v).strip().upper() for v in list(nfs_info.get("vendedor", [])) + list(atr_todos["vendedor"])
                        + list(jur_todos["vendedor"]) if isinstance(v, str) and v.strip()
                        and not v.upper().startswith(("VERIFICAR", "(VERIFICAR"))})
        novo = st.selectbox("Vendedor certo", nomes, index=None, accept_new_options=True,
                            placeholder="Escolha ou digite o nome", key=f"{chave_ui}_vend_nome")
        b1, b2 = st.columns(2)
        if esc is not None:
            linha = df[df["chave"] == esc].iloc[0]
            if b1.button("💾 Gravar o vendedor", key=f"{chave_ui}_vend_ok", disabled=not novo):
                FDB.corrigir_vendedor(conn_fin, esc, novo, linha["cliente"], linha["nf"],
                                      str(linha.get("representante") or ""), (usuario() or {}).get("login", ""))
                st.toast(f"Vendedor gravado: {novo}.")
                st.rerun()
            if bool(linha["vendedor_corrigido"]) and b2.button("↩️ Voltar ao vendedor da planilha", key=f"{chave_ui}_vend_desf"):
                FDB.desfazer_vendedor(conn_fin, esc, (usuario() or {}).get("login", ""))
                st.rerun()
        st.caption("Fica gravado só no sistema (a planilha não muda) e vale para este título nas listas, na ficha do "
                   "cliente e no relatório.")


def mostrar_mudancas(origem, chave):
    """Seção "O que mudou" de uma lista (eventos do histórico em que ela aparece)."""
    st.subheader("O que mudou no Status")
    if not INICIO_HIST:
        st.caption("O histórico começa na primeira leitura das duas listas.")
        return
    c1, c2 = st.columns([1, 3])
    dias_h = c1.selectbox("Mudanças dos últimos", [1, 7, 15, 30, 90], index=1, key=f"{chave}_hist_dias",
                          format_func=lambda d: "1 dia" if d == 1 else f"{d} dias")
    c2.caption(f"Histórico desde {INICIO_HIST[:10][8:10]}/{INICIO_HIST[5:7]}/{INICIO_HIST[:4]} (quando a fase 2 entrou; "
               "as mudanças de antes não são conhecidas). Lido das planilhas a cada abertura da página: \"saiu\" = o "
               "título não está mais em nenhuma lista (baixa, acordo ou correção na planilha).")
    ev = FDB.historico(conn_fin, desde=(hoje - timedelta(days=dias_h)).isoformat(), tipos=("entrou", "mudou", "saiu"))
    if not ev.empty:
        ev = ev[(ev["de_origem"] == origem) | (ev["para_origem"] == origem)]
    if ev.empty:
        st.caption("Nenhuma mudança no período.")
        return
    ev = ev.assign(Quando=pd.to_datetime(ev["quando"]), Vencimento=pd.to_datetime(ev["vencimento"]),
                   O_que=ev["tipo"].map({"entrou": "entrou na lista", "mudou": "mudou", "saiu": "saiu da lista"}))
    ev["Lista"] = [(f"{a} → {b}" if a and b and a != b else (b or a)) for a, b in zip(ev["de_origem"], ev["para_origem"])]
    dataframe_brl(ev[["Quando", "O_que", "cliente", "nf", "Vencimento", "valor", "de_status", "para_status", "Lista"]]
                 .rename(columns={"O_que": "O que", "cliente": "Cliente", "nf": "NF", "valor": "Valor",
                                  "de_status": "Status antes", "para_status": "Status agora"}),
                 hide_index=True, width="stretch", column_config={
                     "Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                     "Quando": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
                     "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY")})
_prom_venc = F.promessas([("Lista de cobrança", _sem_filial(atr_todos)), ("Protestos e jurídico", _sem_filial(jur_todos))],
                         hoje)
_prom_venc = _prom_venc[_prom_venc["situacao_promessa"] == F.SIT_PR_VENCIDA]
if not _prom_venc.empty:
    st.error(f"⏰ {len(_prom_venc)} promessa(s) de pagamento vencida(s) sem o título sair da lista "
             f"({moeda(_prom_venc['valor'].sum())}): " + "; ".join(
                 f"{r.cliente} ({r.data_promessa:%d/%m})" for r in _prom_venc.head(5).itertuples())
             + (" ..." if len(_prom_venc) > 5 else "") + ". Detalhes na aba Atrasos, em Promessas de pagamento.")

# nomes fixos + chave (como no Faturar): depois de "Marcar como pago" a página volta na mesma aba (com a contagem no
# nome, o nome mudava e o Streamlit abria a 1ª aba). A contagem fica no card e no aviso da aba.
# 03/12 (sessão principal, pedido do usuário): abas liberadas por pessoa no portal ("faturamento/Financeiro#<chave>");
# nenhuma marcada = todas. Nenhuma aba depende de variável criada em outra.
abas = abas_da_pagina("Financeiro", [("atrasos", "Atrasos"), ("juridico", "Protestos e jurídico"),
                                     ("a_vencer", "A vencer"), ("cliente", "Ficha do cliente"),
                                     ("avista", "À vista e Link"),
                                     ("conferencia", "Conferência"), ("recebido", "Recebido"),
                                     ("cnab", "Arquivos CNAB")], key="fin_abas")

# ================================================================ ATRASOS
if "atrasos" in abas:
    with abas["atrasos"]:
        if fonte_atr:
            venc_max = max(cobranca["vencimento"])
            st.caption(f"Fonte: **{fonte_atr}** (a lista mais atualizada entre a COBRANÇA DIÁRIA do mês e a aba BANCO ATIVO "
                       f"da planilha de vencidos e protestados; vencimento mais novo nela: {data_br(venc_max)}). Dias de "
                       f"atraso contados até hoje ({data_br(hoje)}). Protestados e jurídico: aba própria.")
        else:
            st.warning("Nenhuma lista de títulos vencidos encontrada (COBRANÇA DIÁRIA nem aba BANCO ATIVO).")
        atr = atr_todos if mostrar_filial else atr_todos[~atr_todos["filial"]]
        if filtrado and not atr.empty:
            atr = atr[no_periodo_(atr["vencimento"])]
        if cond_sel and not atr.empty:
            atr = atr[na_condicao_(atr["nf"])]
        # fase 2, item 1 (usuário, 03/12): Status "PAGA COM ATRASO"/"PAGA EM CARTÓRIO" = já pago, só espera a baixa
        pagos_ag = atr[atr["pago_aguardando"]]
        atr = atr[~atr["pago_aguardando"]]
        comum, exemplar = atr[~atr["exemplar"]], atr[atr["exemplar"]]
        r = F.resumo_atrasos(comum)
        k = st.columns(4)
        with k[0]:
            metric_card("Total vencido", moeda(r["valor"]), f"{r['titulos']} títulos de {r['clientes']} clientes",
                        ajuda="Soma dos títulos da aba do dia da COBRANÇA DIÁRIA, sem a Exemplar (linha separada abaixo) "
                              "e sem a filial (a não ser que esteja ligada).")
        with k[1]:
            ate30 = comum[comum["faixa"].isin(F.ORDEM_FAIXAS[:2])]
            metric_card("Até 30 dias de atraso", moeda(ate30["valor"].sum()), f"{len(ate30)} títulos"
                        + (f" · em cartório na lista: {moeda(r['cartorio_valor'])}" if r["cartorio_titulos"] else ""),
                        ajuda="Atraso recente (1 a 30 dias), o mais fácil de recuperar. Protestados e jurídico (aba "
                              "PROTESTADO da planilha) têm aba própria.")
        with k[2]:
            metric_card("Mais de 90 dias", moeda(r["mais_90"]), f"maior atraso: {r['maior_atraso']} dias")
        with k[3]:
            metric_card("Multa + juros (informativo)", moeda(r["encargos"]), "2% + 1% ao mês, pro rata dia",
                        ajuda="Mesma conta da aba CALCULO ENCARGOS. Só para referência: o sistema não cobra nada.")

        if comum.empty:
            st.info("Nenhum título vencido na aba do dia.")
        else:
            g1, g2 = st.columns(2)
            with g1:
                st.subheader("Por faixa de atraso")
                fx = F.por_faixa(comum)
                fig = px.bar(fx, x="Faixa de atraso", y="Valor", text=[moeda(v) for v in fx["Valor"]])
                fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None, xaxis_title=None)
                st.plotly_chart(fig, width="stretch")
            with g2:
                st.subheader("Por conta")
                dataframe_brl(F.agrupar(comum.assign(_c=comum["conta"].map(lambda c: f"{c} - {F.nome_conta(c)}")), "_c",
                                       "Conta"), hide_index=True, width="stretch",
                             column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
                st.subheader("Por situação")
                dataframe_brl(F.agrupar(comum, "situacao", "Situação"), hide_index=True, width="stretch",
                             column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
            t1, t2 = st.columns(2)
            with t1:
                st.subheader("Por vendedor")
                dataframe_brl(F.agrupar(comum, "vendedor", "Vendedor"), hide_index=True, width="stretch",
                             column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
            with t2:
                st.subheader("Por cliente")
                dataframe_brl(F.agrupar(comum, "cliente", "Cliente"), hide_index=True, width="stretch", height=320,
                             column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})

        colunas = {"cliente": "Cliente", "nf": "NF", "seu_numero": "Seu Número", "vencimento": "Vencimento",
                   "dias": "Dias de atraso", "faixa": "Faixa", "valor": "Valor", "multa": "Multa", "juros": "Juros",
                   "total": "Total com encargos", "observacao": "Observação", "situacao": "Situação",
                   "vendedor": "Vendedor", "nome_conta": "Conta", "emissao": "Emissão da NF"}
        st.subheader("Títulos vencidos")
        filtro = st.text_input("Procurar (cliente, NF, vendedor ou situação)", key="fin_busca")
        tabela = comum.sort_values("dias", ascending=False)
        if filtro.strip():
            f = filtro.strip().upper()
            tabela = tabela[tabela[["cliente", "seu_numero", "vendedor", "situacao"]].astype(str)
                            .apply(lambda s: s.str.upper().str.contains(f, regex=False)).any(axis=1)]
        dataframe_brl(tabela[list(colunas)].rename(columns=colunas), hide_index=True, width="stretch", column_config=cfg)

        st.subheader(f"Pagos, aguardando a baixa ({len(pagos_ag)})")
        if pagos_ag.empty:
            st.caption("Nenhum título da lista com Status de pago (ex.: \"PAGA COM ATRASO\").")
        else:
            st.caption("O Status na planilha diz que o título já foi pago (ex.: \"PAGA COM ATRASO\", \"PAGA EM CARTÓRIO\"). Fica "
                       "fora do total vencido até a baixa aparecer na TÍTULOS LIQUIDADOS e o título sair da lista. "
                       f"{moeda(pagos_ag['valor'].sum())}.")
            dataframe_brl(pagos_ag.sort_values("vencimento")[list(colunas)].rename(columns=colunas), hide_index=True,
                         width="stretch", column_config=cfg)

        janela_vendedor(atr, "fin_atr")
        mostrar_mudancas(ORIGEM_COB, "fin_atr")

        st.subheader("Promessas de pagamento")
        prom = prom_todas if mostrar_filial else F.promessas(
            [("Lista de cobrança", _sem_filial(atr_todos)), ("Protestos e jurídico", _sem_filial(jur_todos))], hoje)
        if prom.empty:
            st.caption("Nenhum Status com promessa (data ou \"pagar\") nas listas de cobrança e de protestos.")
        else:
            st.caption("Lidas do Status das planilhas (ex.: \"CLIENTE DIZ PAGAR ATÉ 03/12\"). **Vencida** = passou da data, "
                       "mais 1 dia útil de folga, e o título continua na lista (usuário, 04/12; ex.: prometido para quinta, "
                       "sexta é a folga, aviso na segunda). Sem data = promessa sem dia escrito.")
            col_p = {"situacao_promessa": "Promessa", "data_promessa": "Prometido para", "dias_uteis": "Dias úteis depois",
                     "cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento", "valor": "Valor", "status": "Status na planilha",
                     "origem": "Lista", "vendedor": "Vendedor"}
            dataframe_brl(prom[list(col_p)].rename(columns=col_p), hide_index=True, width="stretch", column_config={
                "Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                "Prometido para": st.column_config.DateColumn(format="DD/MM/YYYY")})

        st.subheader("Exemplar (acordo, linha separada: cliente, situação ou número terminado em \"E\")")
        if exemplar.empty:
            st.caption("Nenhum título da Exemplar na aba do dia.")
        else:
            re_ = F.resumo_atrasos(exemplar)
            st.markdown(f"**{moeda(re_['valor'])}** em {re_['titulos']} título(s); maior atraso {re_['maior_atraso']} dias.")
            dataframe_brl(exemplar.sort_values("vencimento")[list(colunas)].rename(columns=colunas), hide_index=True,
                         width="stretch", column_config=cfg)

        def _excel(atr=atr, colunas=colunas):      # 03/12: valores congelados (o Excel só é montado no clique)
            import io

            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Atrasos"
            fmt = {"Valor": "moeda", "Multa": "moeda", "Juros": "moeda", "Total com encargos": "moeda",
                   "Vencimento": "data", "Emissão da NF": "data"}
            _escrever_tabela(ws, Tabela("Atrasos", atr.sort_values("dias", ascending=False)[list(colunas)]
                                        .rename(columns=colunas).reset_index(drop=True), fmt=fmt))
            buf = io.BytesIO()
            wb.save(buf)
            return buf.getvalue()

        st.download_button("⬇️ Excel dos títulos vencidos", data=_excel, file_name=f"Relatorio Atrasos {hoje:%d-%m-%Y}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ================================================================ A VENCER (usuário, 02/12)
if "a_vencer" in abas:
    with abas["a_vencer"]:
        st.caption("Boletos que vencem de hoje em diante: parcelas do XML das NFs de boleto, sem as de condição que não gera "
                   "boleto (link, à vista...), sem a parcela paga no ATO e sem as que já têm baixa antecipada na TÍTULOS "
                   "LIQUIDADOS. NFs antigas sem pedido ligado (condição desconhecida) entram. Só a matriz (a filial não tem XML).")
        a_vencer = F.boletos_a_vencer(duplicatas, liquidados, cond_nfs, hoje)
        if cond_sel and not a_vencer.empty:
            a_vencer = a_vencer[na_condicao_(a_vencer["numero"])]
        if a_vencer.empty:
            st.info("Nenhum boleto a vencer.")
        else:
            info_v = nfs_info.drop_duplicates("numero").set_index("numero")
            a_vencer["vendedor"] = a_vencer["numero"].map(info_v["vendedor"]).fillna("")
            rv = F.resumo_a_vencer(a_vencer[~a_vencer["exemplar"]], hoje)
            k = st.columns(4)
            for col, (chave, rotulo) in zip(k, [("hoje", "Vence hoje"), ("semana", "Próximos 7 dias"),
                                                ("mes", "Próximos 30 dias"), ("total", "Total a vencer")]):
                with col:
                    metric_card(rotulo, moeda(rv[chave][0]), f"{rv[chave][1]} boleto(s)")
            # 03/12: o filtro de período da página substitui o "mostrar os que vencem em" (os cards acima são sempre de hoje)
            vis = a_vencer[no_periodo_(a_vencer["vencimento"])]
            if fim < hoje:
                st.info("O período escolhido termina antes de hoje: não há boletos a vencer nele (veja Atrasos ou Vencidos "
                        "ontem).")
            else:
                st.caption(f"Gráfico e listas: vencimentos de {data_br(max(ini, hoje))} a {data_br(fim)} "
                           f"({len(vis)} boleto(s)). Os cards acima são sempre contados a partir de hoje.")
            comum_v, evo_v = vis[~vis["exemplar"]], vis[vis["exemplar"]]
            por_dia = F.a_vencer_por(comum_v, "vencimento", "Vencimento").sort_values("Vencimento")
            fig = px.bar(por_dia, x="Vencimento", y="Valor", hover_data=["Títulos", "NFs"])
            fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None, xaxis_title=None)
            st.plotly_chart(fig, width="stretch")
            c1, c2 = st.columns(2)
            with c1:
                st.subheader("Por cliente")
                dataframe_brl(F.a_vencer_por(comum_v, "destinatario", "Cliente").sort_values("Valor", ascending=False),
                             hide_index=True, width="stretch", height=300, column_config={"Valor": moeda_col})
            with c2:
                st.subheader("Por vendedor")
                dataframe_brl(F.a_vencer_por(comum_v, "vendedor", "Vendedor").sort_values("Valor", ascending=False),
                             hide_index=True, width="stretch", height=300, column_config={"Valor": moeda_col})
            nomes_v = {"vencimento": "Vencimento", "dias": "Dias para vencer", "numero": "NF", "n_dup": "Parcela",
                       "valor": "Valor", "destinatario": "Cliente", "vendedor": "Vendedor", "condicao": "Condição",
                       "emissao": "Emissão"}
            cfg_v = {"Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                     "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                     "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY")}
            st.subheader(f"Boletos ({len(comum_v)})")
            dataframe_brl(comum_v[list(nomes_v)].rename(columns=nomes_v), hide_index=True, width="stretch",
                         column_config=cfg_v)
            if not evo_v.empty:
                st.caption(f"Exemplar (linha separada): {len(evo_v)} boleto(s), {moeda(evo_v['valor'].sum())}.")
                dataframe_brl(evo_v[list(nomes_v)].rename(columns=nomes_v), hide_index=True, width="stretch",
                             column_config=cfg_v)

            def _excel_v(vis=vis, nomes_v=nomes_v):   # 03/12: congelados (vis é reusado mais abaixo)
                import io

                from openpyxl import Workbook
                wb = Workbook()
                ws = wb.active
                ws.title = "A vencer"
                _escrever_tabela(ws, Tabela("Boletos a vencer", vis[list(nomes_v)].rename(columns=nomes_v)
                                            .reset_index(drop=True),
                                            fmt={"Valor": "moeda", "Vencimento": "data", "Emissão": "data"}))
                buf = io.BytesIO()
                wb.save(buf)
                return buf.getvalue()

            st.download_button("⬇️ Excel dos boletos a vencer", data=_excel_v, file_name=f"Relatorio Boletos a vencer {hoje:%d-%m-%Y}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ================================================================ PROTESTOS E JURÍDICO (fase 2, item 2; usuário, 03/12)
if "juridico" in abas:
    with abas["juridico"]:
        st.caption("Aba PROTESTADO da planilha de vencidos e protestados (só leitura). A etapa vem da coluna Status, na ordem "
                   "confirmada pelo usuário: aguardando retorno → vai fazer acordo → aguardando protestar → protestado → "
                   "montando o processo (advogado) → documentos finalizados (advogado). Pago em cartório fica à parte e a "
                   "confissão de dívida é acordo, em linha separada como a Exemplar (usuário, 04/12). Multa e juros são "
                   "informativos (2% + 1% ao mês).")
        jur = jur_todos if mostrar_filial else jur_todos[~jur_todos["filial"]] if not jur_todos.empty else jur_todos
        if filtrado and not jur.empty:
            jur = jur[no_periodo_(jur["vencimento"])]
        if cond_sel and not jur.empty:
            jur = jur[na_condicao_(jur["nf"])]
        if jur.empty:
            st.info("Nenhum título na aba PROTESTADO" + (" no período." if filtrado else "."))
        else:
            rj = F.resumo_juridico(jur)
            k = st.columns(5)
            for col, (chave, rot, aj) in zip(k, [
                    ("total", "Em protesto ou jurídico", "Todos os títulos da aba, menos os pagos em cartório e a "
                                                         "confissão de dívida (acordo, linha separada)."),
                    ("advogado", "Com o advogado", "Montando o processo + documentos finalizados."),
                    ("protestado", "Protestados", "Status PROTESTADO (ainda não foram para o advogado)."),
                    ("acordo", "Antes do protesto", "Aguardando retorno, vai fazer acordo e aguardando protestar."),
                    ("pago_cartorio", "Pago em cartório", "Já pago, aguardando a baixa: fora do total.")]):
                with col:
                    metric_card(rot, moeda(rj[chave][0]), f"{rj[chave][1]} título(s)", ajuda=aj)
            ab = jur[~jur["etapa"].isin(["Pago em cartório (aguardando baixa)", "Confissão de dívida"])]
            confissao = jur[jur["etapa"] == "Confissão de dívida"]
            g1, g2 = st.columns([3, 2])
            with g1:
                st.subheader("Por etapa")
                pe = F.por_etapa(jur)
                fig = px.bar(pe, x="Valor", y="Etapa", orientation="h", text=[moeda(v) for v in pe["Valor"]],
                             hover_data=["Títulos", "Clientes"])
                fig.update_layout(height=360, margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None, xaxis_title=None,
                                  yaxis=dict(autorange="reversed"))
                st.plotly_chart(fig, width="stretch")
                dataframe_brl(pe, hide_index=True, width="stretch",
                             column_config={"Valor": moeda_col, "Total com encargos": moeda_col})
            with g2:
                st.subheader("No cartório")
                dataframe_brl(F.agrupar(ab, "observacao", "Situação no cartório"), hide_index=True, width="stretch",
                             column_config={"Valor": moeda_col})
                st.subheader("Por tempo de atraso")
                dataframe_brl(F.por_faixa(ab), hide_index=True, width="stretch", column_config={"Valor": moeda_col})
            t1, t2 = st.columns(2)
            with t1:
                st.subheader("Por vendedor")
                dataframe_brl(F.agrupar(ab, "vendedor", "Vendedor"), hide_index=True, width="stretch", height=320,
                             column_config={"Valor": moeda_col})
            with t2:
                st.subheader("Por cliente")
                dataframe_brl(F.agrupar(ab, "cliente", "Cliente"), hide_index=True, width="stretch", height=320,
                             column_config={"Valor": moeda_col})
            if jur["vendedor_verificar"].any():
                st.caption(f"{int(jur['vendedor_verificar'].sum())} título(s) com \"VERIFICAR VENDEDOR\" na planilha: o vendedor "
                           "mostrado é o do sistema pela NF; sem ele, \"(verificar vendedor)\". Dá para corrigir abaixo.")
            janela_vendedor(jur, "fin_jur")

            st.subheader(f"Confissão de dívida (acordo, linha separada como a Exemplar): {len(confissao)} título(s)")
            if confissao.empty:
                st.caption("Nenhum título com Status de confissão de dívida.")
            else:
                st.markdown(f"**{moeda(confissao['valor'].sum())}** de {confissao['cliente'].nunique()} cliente(s); fora "
                            "do total em protesto ou jurídico.")
                dataframe_brl(confissao.sort_values("vencimento")[
                    ["cliente", "nf", "vencimento", "dias", "valor", "situacao", "observacao", "vendedor"]].rename(columns={
                        "cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento", "dias": "Dias de atraso",
                        "valor": "Valor", "situacao": "Status na planilha", "observacao": "Cartório",
                        "vendedor": "Vendedor"}), hide_index=True, width="stretch", column_config=cfg)

            mostrar_mudancas(ORIGEM_JUR, "fin_jur")

            st.subheader("Títulos")
            c1, c2 = st.columns([2, 1])
            busca_j = c1.text_input("Procurar (cliente, NF, vendedor ou status)", key="fin_jur_busca")
            etapas_j = c2.multiselect("Etapa", [e for e, _ in F.ETAPAS_JURIDICO if e in set(jur["etapa"])],
                                      key="fin_jur_etapa", placeholder="Todas")
            lista_j = jur if not etapas_j else jur[jur["etapa"].isin(etapas_j)]
            if busca_j.strip():
                b = busca_j.strip().upper()
                lista_j = lista_j[lista_j[["cliente", "seu_numero", "vendedor", "situacao"]].fillna("").astype(str)
                                  .apply(lambda s: s.str.upper().str.contains(b, regex=False)).any(axis=1)]
            col_j = {"etapa": "Etapa", "cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento", "dias": "Dias de atraso",
                     "valor": "Valor", "multa": "Multa", "juros": "Juros", "total": "Total com encargos",
                     "observacao": "Cartório", "situacao": "Status na planilha", "vendedor": "Vendedor",
                     "nome_conta": "Conta"}
            lista_j = lista_j.sort_values(["ordem_etapa", "vencimento"])
            dataframe_brl(lista_j[list(col_j)].rename(columns=col_j), hide_index=True, width="stretch", column_config=cfg)

            def _excel_j(jur=jur, lista_j=lista_j, col_j=col_j):   # 03/12: congelados
                import io

                from openpyxl import Workbook
                wb = Workbook()
                ws = wb.active
                ws.title = "Por etapa"
                _escrever_tabela(ws, Tabela("Por etapa", F.por_etapa(jur), fmt={"Valor": "moeda",
                                                                                 "Total com encargos": "moeda"}))
                ws2 = wb.create_sheet("Títulos")
                _escrever_tabela(ws2, Tabela("Títulos", lista_j[list(col_j)].rename(columns=col_j).reset_index(drop=True),
                                             fmt={"Valor": "moeda", "Multa": "moeda", "Juros": "moeda",
                                                  "Total com encargos": "moeda", "Vencimento": "data"}))
                buf = io.BytesIO()
                wb.save(buf)
                return buf.getvalue()

            st.download_button("⬇️ Excel de protestos e jurídico", data=_excel_j,
                               file_name=f"Relatorio Protestos e juridico {hoje:%d-%m-%Y}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# 07/12 (usuário: "mais enxuta, muitas páginas e informações acaba atrapalhando"): "Vencidos ontem" e "Texto de
# cobrança" foram para a página Cobrança do dia (22_Cobranca.py).

# ================================================================ FICHA DO CLIENTE (fase 2, item 5; usuário, 03/12)
if "cliente" in abas:
    with abas["cliente"]:
        st.caption("Tudo de um cliente num lugar só: vencidos (lista de cobrança), protesto e jurídico, boletos a vencer, "
                   "promessas, pagamentos e o histórico do Status. O mesmo cliente é reconhecido pela raiz do CNPJ (lojas "
                   "da mesma empresa ficam juntas); sem CNPJ conhecido, pelo nome na planilha.")
        doc_por_nf = notas.drop_duplicates("numero").set_index("numero")["documento_destinatario"].to_dict()
        nomes_cli = {}
        for d, nome in zip(notas["documento_destinatario"], notas["destinatario"]):
            r = F.raiz_documento(d)
            if r:
                nomes_cli.setdefault(f"RAIZ:{r}", nome)
        base_v = atr_todos if mostrar_filial else atr_todos[~atr_todos["filial"]] if not atr_todos.empty else atr_todos
        base_j = jur_todos if mostrar_filial else jur_todos[~jur_todos["filial"]] if not jur_todos.empty else jur_todos
        cv = F.com_cliente(base_v, doc_por_nf)
        cj = F.com_cliente(base_j, doc_por_nf)
        cav = F.com_cliente(F.boletos_a_vencer(duplicatas, liquidados, cond_nfs, hoje), doc_por_nf, "numero",
                            "destinatario")
        for df_ in (cv, cj):
            for c_, nome in zip(df_["cli"], df_["cliente"]):
                nomes_cli.setdefault(c_, F.texto_limpo(nome))
        resumo_cli = F.clientes_em_aberto(
            cv[~cv["pago_aguardando"]] if not cv.empty else cv,
            cj[cj["etapa"] != "Pago em cartório (aguardando baixa)"] if not cj.empty else cj, cav, nomes_cli)
        if resumo_cli.empty:
            st.info("Nenhum cliente com título vencido, em protesto ou a vencer.")
        else:
            rot_c = {c_: f"{n_} · vencido {moeda(v1)} · protesto/jurídico {moeda(v2)} · a vencer {moeda(v3)}"
                     for c_, n_, v1, v2, v3 in zip(resumo_cli["cli"], resumo_cli["Cliente"], resumo_cli["Vencido"],
                                                   resumo_cli["Protesto/jurídico"], resumo_cli["A vencer"])}
            escolhido_c = st.selectbox("Cliente", list(rot_c), format_func=rot_c.get, index=None,
                                       placeholder="Escolha ou digite o cliente (mais vencido primeiro)",
                                       key="fin_cli_escolha")
            with st.expander(f"Todos os clientes com algo em aberto ({len(resumo_cli)})"):
                dataframe_brl(resumo_cli.drop(columns=["cli"]), hide_index=True, width="stretch",
                             column_config={c: moeda_col for c in ["Vencido", "Protesto/jurídico", "A vencer", "Total"]})
            if escolhido_c is not None:
                v_ = cv[cv["cli"] == escolhido_c]
                j_ = cj[cj["cli"] == escolhido_c]
                av_ = cav[cav["cli"] == escolhido_c]
                liq_ = F.com_cliente(liquidados, doc_por_nf, "nfs", "cliente") if not liquidados.empty else liquidados
                um_ano = hoje - timedelta(days=365)
                liq_ = liq_[[c_ == escolhido_c and b is not None and not pd.isna(b) and b >= um_ano
                             for c_, b in zip(liq_["cli"], liq_["baixa"])]] if not liq_.empty else liq_
                pr_ = F.com_cliente(prom_todas, doc_por_nf)
                pr_ = pr_[pr_["cli"] == escolhido_c] if not pr_.empty else pr_
                nome_c = nomes_cli.get(escolhido_c, escolhido_c)
                st.markdown(f"### {nome_c}")
                docs_c = sorted({F._cnpj_br(doc_por_nf.get(int(n))) for n in list(v_["nf"]) + list(j_["nf"]) +
                                 list(av_["numero"]) if pd.notna(n) and doc_por_nf.get(int(n))})
                if docs_c:
                    st.caption("CNPJ: " + ", ".join(docs_c[:6]) + (" ..." if len(docs_c) > 6 else ""))
                v_ab = v_[~v_["pago_aguardando"]] if not v_.empty else v_
                j_ab = j_[j_["etapa"] != "Pago em cartório (aguardando baixa)"] if not j_.empty else j_
                k = st.columns(4)
                for col, (rot, val, sub) in zip(k, [
                        ("Vencido (cobrança)", v_ab["valor"].sum() if not v_ab.empty else 0, f"{len(v_ab)} título(s)"),
                        ("Protesto / jurídico", j_ab["valor"].sum() if not j_ab.empty else 0, f"{len(j_ab)} título(s)"),
                        ("A vencer", av_["valor"].sum() if not av_.empty else 0, f"{len(av_)} boleto(s)"),
                        ("Pago em 12 meses", liq_["valor"].fillna(0).sum() if not liq_.empty else 0,
                         f"{len(liq_)} baixa(s) na TÍTULOS LIQUIDADOS")]):
                    with col:
                        metric_card(rot, moeda(val), sub)
                if (not v_.empty and v_["exemplar"].any()) or (not j_.empty and j_["exemplar"].any()):
                    st.warning("Cliente com acordo (Exemplar): confira o acordo antes de cobrar.")
                if not pr_.empty:
                    st.markdown("**Promessas de pagamento**")
                    dataframe_brl(pr_[["situacao_promessa", "data_promessa", "nf", "valor", "status", "origem"]].rename(
                        columns={"situacao_promessa": "Promessa", "data_promessa": "Prometido para", "nf": "NF",
                                 "valor": "Valor", "status": "Status na planilha", "origem": "Lista"}), hide_index=True,
                        width="stretch", column_config={"Valor": moeda_col,
                                                        "Prometido para": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                                        "NF": st.column_config.NumberColumn(format="%d")})
                tit_c = pd.concat([x.assign(Lista=l_) for x, l_ in [(v_, ORIGEM_COB), (j_, ORIGEM_JUR)] if not x.empty],
                                  ignore_index=True) if not (v_.empty and j_.empty) else pd.DataFrame()
                st.markdown(f"**Títulos vencidos e em protesto ({len(tit_c)})**")
                if tit_c.empty:
                    st.caption("Nenhum.")
                else:
                    if "etapa" not in tit_c:
                        tit_c["etapa"] = ""
                    tit_c["etapa"] = [e if isinstance(e, str) and e else ("Pago, aguardando baixa" if p else "Cobrança")
                                      for e, p in zip(tit_c["etapa"], tit_c["pago_aguardando"])]
                    dataframe_brl(tit_c.sort_values("vencimento")[
                        ["Lista", "etapa", "nf", "vencimento", "dias", "valor", "total", "situacao", "observacao",
                         "vendedor"]].rename(columns={"etapa": "Etapa", "nf": "NF", "vencimento": "Vencimento",
                                                      "dias": "Dias de atraso", "valor": "Valor",
                                                      "total": "Total com encargos", "situacao": "Status na planilha",
                                                      "observacao": "Observação", "vendedor": "Vendedor"}),
                        hide_index=True, width="stretch", column_config=cfg)
                st.markdown(f"**Boletos a vencer ({len(av_)})**")
                if av_.empty:
                    st.caption("Nenhum.")
                else:
                    dataframe_brl(av_[["vencimento", "dias", "numero", "n_dup", "valor", "condicao"]].rename(columns={
                        "vencimento": "Vencimento", "dias": "Dias para vencer", "numero": "NF", "n_dup": "Parcela",
                        "valor": "Valor", "condicao": "Condição"}), hide_index=True, width="stretch",
                        column_config={"Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                                       "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY")})
                with st.expander(f"Pagamentos dos últimos 12 meses ({len(liq_)})"):
                    if liq_.empty:
                        st.caption("Nenhuma baixa na TÍTULOS LIQUIDADOS nos últimos 12 meses.")
                    else:
                        dataframe_brl(liq_.sort_values("baixa", ascending=False)[
                            ["baixa", "vencimento", "documento", "valor", "situacao"]].rename(columns={
                                "baixa": "Baixa", "vencimento": "Vencimento", "documento": "Documento", "valor": "Valor",
                                "situacao": "Situação"}), hide_index=True, width="stretch",
                            column_config={"Valor": moeda_col, "Baixa": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                           "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY")})
                hist_c = FDB.historico(conn_fin)
                hist_c = F.com_cliente(hist_c, doc_por_nf) if not hist_c.empty else hist_c
                hist_c = hist_c[(hist_c["cli"] == escolhido_c) & (hist_c["tipo"] != "inicio")] if not hist_c.empty else hist_c
                with st.expander(f"Histórico do Status ({len(hist_c)} mudança(s))"):
                    if hist_c.empty:
                        st.caption("Nenhuma mudança registrada desde o início do histórico"
                                   + (f" ({INICIO_HIST[8:10]}/{INICIO_HIST[5:7]})." if INICIO_HIST else "."))
                    else:
                        dataframe_brl(hist_c.assign(Quando=pd.to_datetime(hist_c["quando"]),
                                                   Vencimento=pd.to_datetime(hist_c["vencimento"]))[
                            ["Quando", "tipo", "nf", "Vencimento", "valor", "de_status", "para_status", "de_origem",
                             "para_origem"]].rename(columns={"tipo": "O que", "nf": "NF", "valor": "Valor",
                                                             "de_status": "Status antes", "para_status": "Status agora",
                                                             "de_origem": "Lista antes", "para_origem": "Lista agora"}),
                            hide_index=True, width="stretch", column_config={
                                "Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                                "Quando": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
                                "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY")})
                # texto de cobrança só com os vencidos da lista de cobrança (o que está com o advogado não se cobra assim)
                with st.expander("📋 Texto de cobrança deste cliente"):
                    if v_ab.empty:
                        st.caption("Nenhum título vencido na lista de cobrança (os de protesto/jurídico ficam fora do "
                                   "texto).")
                    else:
                        tit_t = pd.DataFrame({"nf": v_ab["nf"], "parcela": "", "vencimento": v_ab["vencimento"],
                                              "dias": v_ab["dias"], "valor": v_ab["valor"]})
                        cnpj_c = next((doc_por_nf.get(int(n)) for n in v_ab["nf"]
                                       if pd.notna(n) and doc_por_nf.get(int(n))), "")
                        modelo_c = st.session_state.get("fin_txt_modelo") or F.ler_modelo_cobranca(
                            DATA_DIR / "modelo_cobranca.txt")
                        st.code(F.texto_cobranca(modelo_c, nome_c, tit_t, hoje, cnpj_c), language=None, wrap_lines=True)
                        st.caption("Modelo da página Cobrança do dia (aba Modelo do texto, editável lá).")

# ================================================================ À VISTA E LINK
if "avista" in abas:
    with abas["avista"]:
        st.caption(f"Regra (usuário, 02/12): pedido À VISTA ou LINK PGTO só é liberado depois de pago. NF emitida há "
                   f"{F.TOLERANCIA_DIAS_UTEIS} dia útil ou mais sem pagamento lançado nas planilhas = **conferir** (a planilha "
                   "às vezes é atualizada no dia seguinte). A condição vem do PDF do pedido; pagamento casado pelo número "
                   "do pedido ou da NF.")
        if av.empty:
            st.info("Nenhum pedido à vista ou LINK PGTO entre os PDFs de pedido lidos.")
        else:
            no_periodo = av[[(d is not None and ini <= d <= fim) or (e is not None and not pd.isna(e) and ini <= e <= fim)
                             for d, e in zip(av["data_pedido"], av["emissao"])]]
            if cond_sel:       # 16/12: aqui a condição é a do próprio pedido
                no_periodo = no_periodo[[(VC.sem_codigo(c) or VC.NAO_LIDA) in cond_sel for c in no_periodo["condicao"]]]
            conf = a_conferir          # a conferir aparece sempre, de qualquer período (não pode ficar escondida)
            k = st.columns(4)
            with k[0]:
                metric_card("Pedidos à vista / link", str(len(no_periodo)),
                            f"{(no_periodo['tipo'] == F.AVISTA).sum()} à vista · {(no_periodo['tipo'] == F.LINK).sum()} link")
            with k[1]:
                metric_card("Pagos", str(no_periodo["situacao"].isin([F.SIT_PAGO, F.SIT_PAGO_SEM_NF]).sum()),
                            moeda(no_periodo["pago"].sum()))
            with k[2]:
                metric_card("Conferir", str(len(conf)), moeda(conf["valor_pedido"].sum()),
                            ajuda="NF emitida sem pagamento lançado depois da tolerância, de QUALQUER período (não some com o "
                                  "filtro). Pode ser só a planilha atrasada.")
            with k[3]:
                metric_card("Aguardando pagamento", str((no_periodo["situacao"] == F.SIT_AGUARDANDO).sum()),
                            "pedido sem NF e sem pagamento")
            cfg_av = {"Valor do pedido": moeda_col, "Pago": moeda_col, "Diferença": moeda_col,
                      "Data do pedido": st.column_config.DateColumn(format="DD/MM/YYYY"),
                      "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
                      "Pago em": st.column_config.DateColumn(format="DD/MM/YYYY")}
            nomes = {"situacao": "Situação", "pedido": "Pedido", "tipo": "Tipo", "cliente": "Cliente",
                     "condicao": "Condição", "valor_pedido": "Valor do pedido", "nfs": "NF", "emissao": "Emissão",
                     "dias_uteis": "Dias úteis desde a NF", "pago": "Pago", "diferenca": "Diferença",
                     "data_pagamento": "Pago em", "onde": "Lançado em", "data_pedido": "Data do pedido",
                     "conferido": "Conferido"}
            if not conf.empty:
                st.error(f"{len(conf)} NF(s) à vista/link sem pagamento lançado: conferir com o financeiro.")
                dataframe_brl(conf[list(nomes)].rename(columns=nomes), hide_index=True, width="stretch",
                             column_config=cfg_av)
                if pode_conferir:
                    with st.form("fin_conferir", clear_on_submit=True):
                        escolha = st.multiselect("NF(s) conferidas (o pagamento existe ou o caso está resolvido)",
                                                 sorted({int(n) for s in conf["nfs"] for n in str(s).split(", ") if n}))
                        motivo = st.text_input("Observação (ex.: pago por PIX em 03/12, planilha atualizada depois)")
                        if st.form_submit_button("✅ OK, conferido") and escolha:
                            with closing(get_connection()) as rw:
                                n = saude.marcar_conferido(rw, "pagamento", escolha, motivo,
                                                           (usuario() or {}).get("login", ""))
                            st.success(f"{n} NF(s) marcadas como conferidas.")
                            st.rerun()
                else:
                    st.caption("Dar OK: só no computador do faturamento ou com a permissão do perfil Financeiro.")
            else:
                st.success("Nenhuma NF à vista/link sem pagamento lançado no período.")
            # ------------------------------------------------ marcar como pago (usuário, 02/12) -> linha na planilha
            st.subheader("Marcar como pago")
            st.caption("Escolha o pedido, informe o dia do pagamento e confira a prévia. O pagamento fica salvo no sistema e "
                       "a linha vai na hora para a planilha do financeiro (à vista: Entradas a vista BANCO; link: Pagamentos "
                       "Via Link Cartão), na aba do mês do pagamento. Se a planilha estiver aberta por alguém ou a aba do mês "
                       "ainda não existir, a linha fica pendente aqui embaixo e nada é escrito.")
            msg = st.session_state.pop("fin_pagar_msg", None)
            if msg:
                (st.success if msg[0] else st.warning)(msg[1])
            ja_registrados = set(registros["pedido"].astype(int)) if not registros.empty else set()
            candidatos = av[~av["situacao"].isin([F.SIT_PAGO, F.SIT_PAGO_SEM_NF]) & ~av["pedido"].isin(ja_registrados)]
            if not pode_pagar:
                st.caption("Marcar como pago: só no computador do faturamento ou com a permissão \"registrar pagamento\".")
            elif candidatos.empty:
                st.caption("Nenhum pedido à vista/link sem pagamento lançado.")
            else:
                rotulo = {int(r.pedido): f"{r.pedido} · {r.tipo} · {r.cliente[:40]} · {moeda(r.valor_pedido)} · {r.situacao}"
                          for r in candidatos.itertuples()}
                n_form = st.session_state.setdefault("fin_pagar_n", 0)
                escolhido = st.selectbox("Pedido", list(rotulo), format_func=rotulo.get, index=None,
                                         placeholder="Escolha o pedido pago", key=f"fin_pagar_pedido_{n_form}")
                if escolhido is not None:
                    linha = candidatos[candidatos["pedido"] == escolhido].iloc[0]
                    c1, c2, c3 = st.columns([1, 1, 1])
                    dia = c1.date_input("Data do pagamento", value=hoje, max_value=hoje, format="DD/MM/YYYY",
                                        key=f"fin_pagar_dia_{n_form}")
                    valor = c2.number_input("Valor pago (R$)", min_value=0.0, step=0.01, format="%.2f",
                                            value=float(linha["valor_pedido"] or 0), key=f"fin_pagar_valor_{n_form}")
                    meio = "BANCO"
                    if linha["tipo"] == F.LINK:
                        meio = c3.radio("Maquininha", ["REDE", "CIELO"], horizontal=True, key=f"fin_pagar_meio_{n_form}")
                    obs = st.text_input("Observação (opcional; no link vai para a coluna OBS)", key=f"fin_pagar_obs_{n_form}")
                    nfs = [int(n) for n in str(linha["nfs"]).split(", ") if n]
                    pv = None
                    if nfs and linha["tipo"] == F.LINK:
                        pv_txt = notas.set_index("numero")["primeiro_vencimento"].get(nfs[0])
                        pv = F.para_data_iso(pv_txt) if pv_txt else None
                    dados = {"data": dia, "pedido": int(escolhido), "nf": nfs[0] if nfs else None, "valor": valor,
                             "cliente": linha["cliente"], "vendedor": vend_pedido.get(int(escolhido), ""),
                             "meio": meio if linha["tipo"] == F.LINK else None, "primeiro_vencimento": pv,
                             "observacao": obs or None}
                    destino = PF.caminho_na_rede(linha["tipo"], dia)
                    st.markdown(f"**Prévia:** planilha **{destino.name if destino else 'NÃO ENCONTRADA'}**, aba "
                                f"**{PF.nome_aba(dia)}**, uma linha nova no fim:")
                    dataframe_brl(pd.DataFrame([dict(PF.previa(linha["tipo"], dados))]), hide_index=True,
                                 column_config={"VALOR": moeda_col, "DATA": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                                "PAGO DATA": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                                "1 VENCIMENTO": st.column_config.DateColumn(format="DD/MM/YYYY")})
                    if valor and linha["valor_pedido"] and abs(valor - float(linha["valor_pedido"])) > 0.005:
                        st.warning(f"Valor diferente do pedido ({moeda(linha['valor_pedido'])}).")
                    if st.button("✅ Marcar como pago e gravar na planilha", type="primary", key=f"fin_pagar_ok_{n_form}"):
                        try:
                            id_ = FDB.registrar(conn_fin, escolhido, linha["tipo"], dia, valor, meio, ",".join(map(str, nfs)),
                                                linha["cliente"], dados["vendedor"], pv.isoformat() if pv else None, obs,
                                                (usuario() or {}).get("login", ""))
                        except ValueError as e:
                            st.session_state["fin_pagar_msg"] = (False, f"Não registrado: {e}")
                        else:
                            ok, texto = PF.gravar_registro(conn_fin, id_, PASTA_BACKUP_PLANILHAS)
                            st.session_state["fin_pagar_msg"] = (ok, f"Pedido {escolhido} marcado como pago em "
                                                                     f"{dia:%d/%m/%Y}. " + texto)
                            st.session_state["fin_pagar_n"] = n_form + 1      # limpa o formulário
                        st.rerun()

            if not registros.empty:
                pend = registros[registros["situacao"] != "gravado"]
                titulo = (f"Pagamentos marcados no portal ({len(registros)})"
                          + (f" · :orange-badge[:material/warning: {len(pend)} sem ir para a planilha]" if len(pend) else ""))
                with st.expander(titulo, expanded=bool(len(pend))):
                    vis = registros.assign(Planilha=registros["situacao"].map(
                        {"gravado": "na planilha", "pendente": "pendente", "erro": "erro"}))
                    dataframe_brl(vis[["pedido", "tipo", "data_pagamento", "valor", "meio", "nfs", "cliente", "Planilha", "aba",
                                      "linha", "mensagem", "registrado_em", "registrado_por"]].rename(columns={
                                          "pedido": "Pedido", "tipo": "Tipo", "data_pagamento": "Pago em", "valor": "Valor",
                                          "meio": "Meio", "nfs": "NF", "cliente": "Cliente", "aba": "Aba", "linha": "Linha",
                                          "mensagem": "Por que está pendente", "registrado_em": "Marcado em",
                                          "registrado_por": "Por"}),
                                 hide_index=True, width="stretch", column_config={"Valor": moeda_col})
                    if len(pend) and pode_pagar:
                        p_rot = {int(r.id): f"{r.pedido} · {r.tipo} · {moeda(r.valor)} · {r.situacao}"
                                 for r in pend.itertuples()}
                        esc = st.selectbox("Pendente", list(p_rot), format_func=p_rot.get, key="fin_pend_esc")
                        b1, b2 = st.columns(2)
                        if b1.button("🔁 Tentar gravar na planilha de novo", key="fin_pend_gravar"):
                            ok, texto = PF.gravar_registro(conn_fin, esc, PASTA_BACKUP_PLANILHAS)
                            st.session_state["fin_pagar_msg"] = (ok, texto)
                            st.rerun()
                        if b2.button("↩️ Desfazer (o pedido volta a não pago)", key="fin_pend_desfazer"):
                            FDB.desfazer(conn_fin, esc, (usuario() or {}).get("login", ""))
                            st.session_state["fin_pagar_msg"] = (True, "Registro desfeito.")
                            st.rerun()
                    st.caption("Linha que já foi para a planilha não é desfeita pelo sistema: corrija na planilha.")

            st.subheader("Todos os pedidos à vista e link do período")
            filtro_sit = st.multiselect("Situação", sorted(no_periodo["situacao"].unique()), key="fin_av_sit")
            mostra = no_periodo[no_periodo["situacao"].isin(filtro_sit)] if filtro_sit else no_periodo
            dataframe_brl(mostra.sort_values("data_pedido", ascending=False)[list(nomes)].rename(columns=nomes),
                         hide_index=True, width="stretch", column_config=cfg_av)
            if conferidas and pode_conferir:
                with st.expander(f"Conferidas ({len(conferidas)}): desfazer", key="exp_fin_conferidas", on_change="rerun"):
                    desf = st.selectbox("NF", sorted(conferidas), index=None, placeholder="Escolha a NF",
                                        key="fin_desfazer")
                    if desf and st.button("Desfazer o OK", key="fin_desfazer_btn"):
                        with closing(get_connection()) as rw:
                            saude.desfazer_conferido(rw, "pagamento", desf)
                        st.rerun()
            soltos = F.pagamentos_sem_pedido_conhecido(pagamentos, set(av["pedido"]),
                                                       {int(n) for s in av["nfs"] for n in str(s).split(", ") if n},
                                                       ini, fim)
            with st.expander(f"Pagamentos lançados no período que não casam com pedido à vista/link do sistema "
                             f"({len(soltos)})"):
                st.caption("Pedido de outra condição, número digitado diferente ou pedido que o sistema ainda não baixou.")
                dataframe_brl(soltos[["origem", "data", "pedido", "nf", "valor", "cliente", "meio", "aba"]].rename(columns={
                    "origem": "Planilha", "data": "Data", "pedido": "Pedido", "nf": "NF", "valor": "Valor",
                    "cliente": "Cliente", "meio": "Meio", "aba": "Aba"}), hide_index=True, width="stretch",
                    column_config={"Valor": moeda_col, "Data": st.column_config.DateColumn(format="DD/MM/YYYY")})

# ================================================================ CONFERÊNCIA
if "conferencia" in abas:
    with abas["conferencia"]:
        st.markdown("**Parcelas de boleto vencidas sem baixa na TÍTULOS LIQUIDADOS e fora das listas de cobrança "
                    "(COBRANÇA DIÁRIA, BANCO ATIVO e PROTESTADO).**")
        st.caption(f"Parcelas do XML das NFs de boleto (tPag 15) vencidas há mais de {F.FOLGA_COMPENSACAO} dias. A baixa "
                   f"casa com a parcela da mesma NF com vencimento até {F.FOLGA_VENCIMENTO} dias de diferença. NF com "
                   "número terminado em \"E\" na planilha (ex.: 279102E) é da Exemplar (acordo próprio) e fica de fora. "
                   "É uma lista PARA CONFERIR com o financeiro: pode ser pagamento não lançado, baixa com outro número "
                   "ou título realmente em aberto.")
        if duplicatas.empty:
            st.info("As parcelas do XML ainda não foram lidas (banco v17: rode `scripts.completar_pagamento`).")
        else:
            nfs_fora = cob_dia["nf"].dropna().tolist() + ativo["nf"].dropna().tolist() + protestados["nf"].dropna().tolist()
            sobra, reneg = F.parcelas_sem_baixa(duplicatas, liquidados, nfs_fora, hoje)
            if sobra.empty:
                st.success("Nenhuma parcela vencida sem baixa.")
            else:
                info = duplicatas.drop_duplicates("numero").set_index("numero")
                sobra = sobra.assign(cliente=sobra["numero"].map(info["destinatario"]),
                                     emissao=sobra["numero"].map(info["emissao"]),
                                     vendedor=sobra["numero"].map(nfs_info.drop_duplicates("numero")
                                                                  .set_index("numero")["vendedor"]))
                if filtrado:
                    sobra = sobra[no_periodo_(sobra["vencimento"])]
                sobra["mes"] = [v.strftime("%Y-%m") for v in sobra["vencimento"]]
                k = st.columns(3)
                with k[0]:
                    metric_card("Parcelas para conferir", str(len(sobra)), f"{sobra['numero'].nunique()} NFs")
                with k[1]:
                    metric_card("Valor", moeda(sobra["valor"].sum()))
                with k[2]:
                    metric_card("NFs da Exemplar fora da lista", str(len(reneg)),
                                ajuda="Número terminado em \"E\" na planilha = nota da Exemplar (usuário, 02/12).")
                por_mes = sobra.groupby("mes").agg(Valor=("valor", "sum"), Parcelas=("valor", "size"),
                                                   NFs=("numero", "nunique")).reset_index().rename(
                    columns={"mes": "Vencimento (mês)"})
                dataframe_brl(por_mes, hide_index=True, column_config={"Valor": moeda_col})
                dataframe_brl(sobra.sort_values(["vencimento", "numero"])[
                    ["numero", "n_dup", "vencimento", "dias", "valor", "cliente", "vendedor", "emissao"]].rename(columns={
                        "numero": "NF", "n_dup": "Parcela", "vencimento": "Vencimento", "dias": "Dias", "valor": "Valor",
                        "cliente": "Cliente", "vendedor": "Vendedor", "emissao": "Emissão"}), hide_index=True,
                    width="stretch", column_config={"Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                                                    "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                                    "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY")})

# ================================================================ RECEBIDO
if "recebido" in abas:
    with abas["recebido"]:
        st.caption("Baixas da planilha TÍTULOS LIQUIDADOS por mês da baixa e conta (Liquidado, Baixado e Liquidado em "
                   "cartório), dentro do período escolhido no topo. Filial fora, a não ser que ligada na aba Atrasos.")
        liq_p = liquidados[no_periodo_(liquidados["baixa"])] if not liquidados.empty else liquidados
        # 07/12 (usuário): nome de quem pagou (no topo da aba, acima do recebido por mês)
        st.subheader("Quem pagou")
        qp = F.quem_pagou(liq_p, prom_todas)
        if not mostrar_filial and not qp.empty:
            qp = qp[qp["conta"] != F.nome_conta(F.CONTA_FILIAL)]
        if qp.empty:
            st.info("Sem baixas no período.")
        else:
            c1, c2 = st.columns([3, 2])
            busca = c1.text_input("Cliente", key="fin_rec_cliente", placeholder="Digite parte do nome ou da NF")
            so_prom = c2.checkbox("Só quem tinha promessa de pagamento", key="fin_rec_prom")
            ver_qp = qp
            if busca.strip():
                alvo = F.cabecalho(busca)
                ver_qp = ver_qp[[alvo in F.cabecalho(c) or alvo in F.cabecalho(n)
                                 for c, n in zip(ver_qp["cliente"], ver_qp["nf"])]]
            if so_prom:
                ver_qp = ver_qp[ver_qp["promessa"].notna()]
            n_prom = int(qp["promessa"].notna().sum())
            st.caption(f"{len(ver_qp)} baixa(s), {moeda(ver_qp['valor'].sum())}. {n_prom} com promessa de pagamento "
                       "no Status das listas de cobrança (a promessa some de lá quando o financeiro atualiza).")
            dataframe_brl(
                ver_qp.rename(columns={"cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento", "baixa": "Pago em",
                                       "valor": "Valor", "situacao": "Situação", "status": "Status", "conta": "Conta",
                                       "promessa": "Promessa para", "dias_atraso": "Dias de atraso"}),
                hide_index=True, column_config={
                    "Valor": moeda_col, "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                    "Pago em": st.column_config.DateColumn(format="DD/MM/YYYY"),
                    "Promessa para": st.column_config.DateColumn(format="DD/MM/YYYY")})

        st.subheader("Recebido por mês")
        rec = F.recebido_por_mes(liq_p)
        if not mostrar_filial:
            rec = rec[rec["Conta"] != F.nome_conta(F.CONTA_FILIAL)]
        if rec.empty:
            st.info("Sem baixas no período.")
        else:
            fig = px.bar(rec.sort_values("Mês"), x="Mês", y="Valor", color="Conta", barmode="stack")
            fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None, xaxis_title=None)
            st.plotly_chart(fig, width="stretch")
            dataframe_brl(rec, hide_index=True, column_config={"Valor": moeda_col})

        # 07/12 (usuário): o arquivo do banco (TitulosBaixadosLiquidados) entra sozinho na TÍTULOS LIQUIDADOS.
        # Desligado no mesmo dia (usuário: "deixa essa automação inativa para quando elas se alinharem").
        if not LB.AUTOMATICO_LIGADO:
            st.caption("Lançamento automático do arquivo do banco na TÍTULOS LIQUIDADOS: desligado (07/12). O financeiro "
                       "lança e exclui o arquivo do banco como antes; o sistema só lê a planilha.")
        else:
            st.subheader("Arquivo do banco → TÍTULOS LIQUIDADOS")
            st.caption(f"Salve o arquivo de títulos baixados/liquidados do banco (.xls) na pasta CONTAS A RECEBER ou em "
                       f"CONTAS A RECEBER\\{LB.PASTA_ENTRADA}. A cada 5 minutos o sistema lança na planilha só as linhas "
                       f"que ainda não estão lá (L e LC com STATUS PAGO; B com o STATUS em branco para preencher) e move o "
                       f"arquivo para {LB.PASTA_ENTRADA}\\{LB.PASTA_PROCESSADOS} (não apaga). Com a planilha aberta, espera "
                       "ela ser fechada.")
            try:
                pasta_cr = F.pasta_contas_receber()
                esperando = LB.arquivos_do_banco(pasta_cr)
            except OSError:
                pasta_cr, esperando = None, []
            if esperando:
                st.info(f"{len(esperando)} arquivo(s) do banco esperando na pasta: "
                        + ", ".join(p.name for p in esperando))
            leituras = FDB.leituras_liquidados(conn_fin, 30)
            if leituras.empty:
                st.caption("Nenhum arquivo do banco lido ainda.")
            else:
                rot = {"gravado": "✅ lançado", "nada_novo": "✅ nada novo", "repetido": "↩️ repetido",
                       "pendente": "⏳ pendente", "erro": "⚠️ não lançado"}
                ver = leituras.assign(
                    Quando=pd.to_datetime(leituras["lido_em"]).dt.strftime("%d/%m/%Y %H:%M"),
                    Situação=leituras["situacao"].map(rot).fillna(leituras["situacao"]))
                ver = ver.rename(columns={"arquivo": "Arquivo", "linhas_novas": "Lançadas", "valor_novo": "Valor lançado",
                                          "linhas_planilha": "Linhas na planilha", "mensagem": "Detalhe"})
                dataframe_brl(ver[["Quando", "Arquivo", "Situação", "Lançadas", "Valor lançado", "Linhas na planilha",
                                  "Detalhe"]], hide_index=True, column_config={"Valor lançado": moeda_col})
                sem_status = leituras[(leituras["situacao"] == "gravado")]
                if not sem_status.empty:
                    st.caption("Baixas (B) entram com o STATUS em branco: o banco não diz o motivo (protesto, devolução, "
                               "acordo, PIX...). Preencha na planilha.")
            if esperando and esta_maquina() and pode_pagar:
                if st.button("Lançar agora", key="fin_liq_banco"):
                    from scripts.liquidados_banco import executar as liquidados_do_banco

                    with st.spinner("Lendo o arquivo do banco e conferindo a planilha..."):
                        res = liquidados_do_banco(pasta_cr, conn=conn_fin)
                    for r in res:
                        (st.success if r["situacao"] in ("gravado", "nada_novo", "repetido") else st.warning)(
                            f"{r['arquivo']}: {r['mensagem']}")

# ================================================================ ARQUIVOS CNAB (14/12)
if "cnab" in abas:
    with abas["cnab"]:
        from utils import tela_cnab
        tela_cnab.mostrar(conn_fin, pode_conferir, (usuario() or {}).get("login", ""))

st.divider()
st.caption("Planilhas lidas: " + " · ".join(
    f"{k}: {n or 'não encontrada'}{(' — ' + quando(o, m)) if n else ''}" for k, (n, o, m) in fontes.items()))
