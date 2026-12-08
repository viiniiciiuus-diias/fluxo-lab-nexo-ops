"""Cobrança do dia (pedido do usuário, 07/12): a fila de quem cobrar hoje, por cliente, com o texto pronto e o retorno.
Lista do dia = VENCIDOS BANCO.xls (só lido); retorno = coluna "Retorno / Status" da planilha (como elas fazem hoje) ou
registrado aqui (financeiro.db, v5). Regras em utils/cobranca.py. Só o perfil Financeiro."""
import sqlite3
from contextlib import closing
from datetime import date

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Cobrança do dia", page_icon="📞", layout="wide")

from utils import cobranca as C, consulta, financeiro as F, financeiro_db as FDB, saude  # noqa: E402
from utils import vendedores as V  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import BACKUP_DIR, DATA_DIR, DB_PATH, PROJECT_ROOT  # noqa: E402
from utils.portal import abas_da_pagina, pode, usuario  # noqa: E402
from utils.relatorios import Tabela, _escrever_tabela  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

CNPJ_MATRIZ = consulta.CNPJ_MATRIZ
inject_card_css()
page_header("Cobrança do dia", "Quem cobrar hoje, um cliente por linha, na ordem de prioridade. A lista vem do arquivo "
            "VENCIDOS BANCO (salvo pelo financeiro na pasta); o retorno vem da planilha ou do que for registrado aqui.",
            "Financeiro")

moeda_col = st.column_config.NumberColumn(format="R$ %.2f")
data_col = st.column_config.DateColumn(format="DD/MM/YYYY")
pode_registrar = esta_maquina() or pode("conferir_pagamentos") or pode("registrar_pagamento")


def conectar():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def _mtime(caminho):
    try:
        return caminho.stat().st_mtime
    except (OSError, AttributeError):
        return None


@st.cache_data(show_spinner=False, max_entries=2)
def _vencidos_banco(caminho, _mod):
    return C.ler_vencidos_banco(caminho)


@st.cache_data(show_spinner=False, max_entries=4)
def _cobranca(caminho, nome, _mod):
    return F.ler_cobranca(caminho, nome)


@st.cache_data(show_spinner=False, max_entries=2)
def _banco_ativo(caminho, _mod):
    return F.ler_banco_ativo(caminho)


@st.cache_data(show_spinner=False, max_entries=2)
def _liquidados(caminho, _mod):
    return F.ler_liquidados(caminho)


hoje = date.today()
with st.spinner("Lendo o arquivo do banco e as planilhas da cobrança..."):
    cam_b, orig_b, mod_b, nome_b = C.localizar_vencidos_banco(hoje)
    banco = _vencidos_banco(str(cam_b), _mtime(cam_b)) if cam_b else pd.DataFrame(columns=F.COLS_COBRANCA)
    cam, _o, _m, nome = F.localizar_cobranca()
    data_aba, cob_dia = _cobranca(str(cam), nome, _mtime(cam)) if cam else (None, pd.DataFrame(columns=F.COLS_COBRANCA))
    c, _o2, m2, n2 = F.localizar_protestados()
    ativo = _banco_ativo(str(c), _mtime(c)) if c else pd.DataFrame(columns=F.COLS_COBRANCA)
    _rot, _ref, planilha = F.escolher_lista([(nome, data_aba, cob_dia), (n2, m2.date() if m2 else None, ativo)])
    c, _o3, _m3, _n3 = F.localizar_contas_receber("T*TULOS LIQUIDADOS*.xlsx")
    liquidados = _liquidados(str(c), _mtime(c)) if c else pd.DataFrame(columns=F.COLS_LIQUIDADOS)

with conectar() as conn:
    notas = F.notas_da_matriz(conn, CNPJ_MATRIZ)
    vinc, _ = consulta.vinculos(conn)
    docs = notas[["numero", "documento_destinatario"]]
    vend = V.atribuir(conn, docs, vinculos=vinc)[["numero", "vendedor"]] if not docs.empty else \
        pd.DataFrame(columns=["numero", "vendedor"])
    vend["vendedor"] = vend["vendedor"].replace(V.SEM_VENDEDOR, "")
    nfs_info = notas.merge(vend, on="numero", how="left")
    codigos = saude.ler_condicoes_sem_boleto(PROJECT_ROOT / "config" / "condicoes_sem_boleto.txt")
    duplicatas = F.duplicatas_do_banco(conn, CNPJ_MATRIZ)
    cond_nfs = F.condicoes_das_nfs(conn, codigos, vinc)

conn_fin = FDB.conectar()
doc_por_nf = notas.drop_duplicates("numero").set_index("numero")["documento_destinatario"].to_dict()

# a lista do dia: o arquivo do banco; sem ele, a lista da planilha (como antes)
if cam_b and not banco.empty:
    base = C.juntar_retornos(banco, planilha)
    fonte = f"arquivo do banco **{nome_b}** ({mod_b:%d/%m/%Y %H:%M})" + (
        " — a rede não respondeu, cópia local" if orig_b == "cópia local" else "")
    if mod_b and mod_b.date() < hoje:
        st.warning(f"O arquivo do banco é de {mod_b:%d/%m/%Y}: baixe o VENCIDOS BANCO de hoje e salve na pasta "
                   "COBRANÇA DIÁRIA para a lista ficar em dia.")
else:
    base = planilha.assign(dda=False, na_planilha=True) if not planilha.empty else planilha
    fonte = "planilha (aba BANCO ATIVO / COBRANÇA DIÁRIA)"
    st.warning("Não achei o arquivo VENCIDOS BANCO na pasta COBRANÇA DIÁRIA nem em CONTAS A RECEBER: a lista abaixo é a "
               "da planilha. Baixe o arquivo do banco e salve na pasta COBRANÇA DIÁRIA.")

titulos = F.atrasos(base, hoje, nfs_info)
# o banco corta o nome do pagador (~30 letras): com a NF conhecida, vale o nome completo do XML
nome_por_nf = notas.drop_duplicates("numero").set_index("numero")["destinatario"].to_dict()
if not titulos.empty:
    titulos["cliente"] = [str(nome_por_nf.get(int(n)) or c).upper() if n is not None and not pd.isna(n) else c
                          for n, c in zip(titulos["nf"], titulos["cliente"])]
titulos = F.aplicar_vendedores(titulos, FDB.vendedores_corrigidos(conn_fin))
titulos = F.com_cliente(titulos, doc_por_nf)
if "dda" not in titulos:
    titulos["dda"] = False

with st.container(border=True):
    c1, c2, c3 = st.columns([2, 1, 1])
    c1.markdown(f"Lista de {fonte}.")
    incluir_cartorio = c2.toggle("Incluir títulos em cartório", value=False, key="cob_cartorio",
                                 help="Em cartório (TIT CARTORIO) a cobrança segue pelo cartório/jurídico.")
    incluir_exemplar = c3.toggle("Incluir Exemplar (acordo)", value=False, key="cob_exemplar")
ver_t = titulos
if not incluir_cartorio:
    ver_t = ver_t[~ver_t["em_cartorio"]]
if not incluir_exemplar:
    ver_t = ver_t[~ver_t["exemplar"]]
ver_t = ver_t[~ver_t["filial"]]

retornos = FDB.ultimos_retornos(conn_fin)
fila = C.fila_do_dia(ver_t, retornos, hoje)
res = C.resumo_fila(fila)

abas = abas_da_pagina("Cobranca", [("fila", "Fila do dia"), ("ontem", "Vencidos ontem"),
                                   ("vendedor", "Resumo por vendedor"), ("modelo", "Modelo do texto")], key="cob_abas")
CAM_MODELO = DATA_DIR / "modelo_cobranca.txt"
st.session_state.setdefault("cob_modelo", F.ler_modelo_cobranca(CAM_MODELO))

# ================================================================ FILA DO DIA
if "fila" in abas:
    with abas["fila"]:
        a_cobrar = fila[fila["prioridade"].isin([C.P_PROMESSA_VENCIDA, C.P_PROMESSA_HOJE, C.P_NOVO, C.P_SEM_RETORNO])]
        k = st.columns(4)
        with k[0]:
            metric_card("Para cobrar hoje", f"{len(a_cobrar)} cliente(s)", moeda(a_cobrar["valor"].sum()),
                        ajuda="Promessa vencida ou vencendo hoje, venceu agora e ainda sem contato, ou sem retorno.")
        n, v = res[C.P_PROMESSA_VENCIDA]
        n2_, v2 = res[C.P_PROMESSA_HOJE]
        with k[1]:
            metric_card("Promessas vencidas / hoje", f"{n} / {n2_}", moeda(v + v2),
                        ajuda=f"Data prometida passou (com {F.TOLERANCIA_PROMESSA - 1} dia útil de folga) ou é hoje.")
        n, v = res[C.P_PAGO]
        with k[2]:
            metric_card("Pagos, aguardando baixa", f"{n} cliente(s)", moeda(v),
                        ajuda="O retorno diz que já pagou (PAGA COM ATRASO...): não cobrar, conferir a baixa.")
        n, v = res["total"]
        with k[3]:
            metric_card("Total vencido na lista", moeda(v), f"{n} cliente(s), {int(len(ver_t))} título(s)")

        c1, c2, c3 = st.columns([2, 2, 2])
        prios = c1.multiselect("Prioridade", C.PRIORIDADES, key="cob_prio", placeholder="Todas",
                               format_func=lambda p: f"{C.ICONES[p]} {p}")
        vendedores_ = sorted({v for v in fila["vendedor"] if v})
        vends = c2.multiselect("Vendedor", vendedores_, key="cob_vend", placeholder="Todos")
        busca = c3.text_input("Cliente", key="cob_busca", placeholder="Parte do nome")
        mostra = fila
        if prios:
            mostra = mostra[mostra["prioridade"].isin(prios)]
        if vends:
            mostra = mostra[mostra["vendedor"].isin(vends)]
        if busca.strip():
            mostra = mostra[[F.cabecalho(busca) in F.cabecalho(c) for c in mostra["cliente"]]]

        if mostra.empty:
            st.info("Nenhum cliente com esses filtros.")
        else:
            tab = mostra.assign(
                Prioridade=[f"{C.ICONES[p]} {p}" for p in mostra["prioridade"]],
                Retorno=[(f"{rp} (portal, {em[8:10]}/{em[5:7]})" if rp else rpl)
                         for rp, em, rpl in zip(mostra["retorno_portal"], mostra["retorno_portal_em"],
                                                mostra["retorno_planilha"])],
                Marcas=[" ".join(x for x, on in (("cartório", c_), ("Exemplar", e_), ("DDA", d_)) if on)
                        for c_, e_, d_ in zip(mostra["em_cartorio"], mostra["exemplar"], mostra["dda"])])
            st.caption("Clique numa linha para abrir o cliente: títulos, texto pronto para copiar e registrar o retorno.")
            ev = dataframe_brl(
                tab[["Prioridade", "cliente", "vendedor", "titulos", "valor", "total", "maior_atraso", "promessa",
                     "Retorno", "Marcas"]].rename(columns={
                         "cliente": "Cliente", "vendedor": "Vendedor", "titulos": "Títulos", "valor": "Valor",
                         "total": "Com encargos", "maior_atraso": "Maior atraso (dias)", "promessa": "Promessa para"}),
                hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key="cob_tab",
                column_config={"Valor": moeda_col, "Com encargos": moeda_col, "Promessa para": data_col})
            sel = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
            if sel and sel[0] < len(mostra):
                st.session_state["cob_cli"] = mostra.iloc[sel[0]]["cli"]

        # ---------------------------------------------------------------- o cliente escolhido
        rot = {r.cli: f"{C.ICONES[r.prioridade]} {r.cliente} · {r.titulos} título(s) · {moeda(r.valor)}"
               for r in fila.itertuples()}
        if st.session_state.get("cob_cli") not in rot:
            st.session_state.pop("cob_cli", None)
        cli = st.selectbox("Cliente", list(rot), format_func=rot.get, index=None, key="cob_cli",
                           placeholder="Escolha na tabela ou aqui")
        if cli is not None:
            linha = fila[fila["cli"] == cli].iloc[0]
            tit = ver_t[ver_t["cli"] == cli].sort_values("vencimento")
            with st.container(border=True):
                st.subheader(linha["cliente"])
                st.caption(f"Vendedor: {linha['vendedor'] or '—'} · {C.ICONES[linha['prioridade']]} {linha['prioridade']}"
                           + (f" · promessa para {linha['promessa']:%d/%m/%Y}" if linha["promessa"] else ""))
                if linha["exemplar"]:
                    st.warning("Cliente com acordo (Exemplar): confira se a cobrança segue o acordo antes de mandar.")
                dataframe_brl(
                    tit[["nf", "vencimento", "dias", "valor", "multa", "juros", "total", "observacao", "situacao"]]
                    .rename(columns={"nf": "NF", "vencimento": "Vencimento", "dias": "Dias", "valor": "Valor",
                                     "multa": "Multa", "juros": "Juros", "total": "Com encargos",
                                     "observacao": "Banco", "situacao": "Retorno na planilha"}),
                    hide_index=True, width="stretch",
                    column_config={"Valor": moeda_col, "Multa": moeda_col, "Juros": moeda_col,
                                   "Com encargos": moeda_col, "Vencimento": data_col,
                                   "NF": st.column_config.NumberColumn(format="%d")})
                col_t, col_r = st.columns([3, 2])
                with col_t:
                    st.markdown("**Texto de cobrança** (copiar no ícone do canto; o sistema não envia nada)")
                    a_cobrar_t = tit[~tit["pago_aguardando"]]
                    cnpj = next((doc_por_nf.get(int(n)) for n in a_cobrar_t["nf"] if pd.notna(n)
                                 and doc_por_nf.get(int(n))), "")
                    if a_cobrar_t.empty:
                        st.info("Todos os títulos já constam como pagos (aguardando baixa).")
                    else:
                        st.code(F.texto_cobranca(st.session_state["cob_modelo"], linha["cliente"],
                                                 a_cobrar_t.assign(parcela=""), hoje, cnpj),
                                language=None, wrap_lines=True)
                with col_r:
                    st.markdown("**Registrar o retorno**")
                    if not pode_registrar:
                        st.caption("Só o perfil Financeiro ou este computador.")
                    else:
                        with st.form(f"cob_ret_{cli}", clear_on_submit=True):
                            texto = st.text_input("O que o cliente disse",
                                                  placeholder="Ex.: vai pagar via PIX, pediu 2ª via, não atendeu")
                            prom = st.date_input("Prometeu pagar em (opcional)", value=None, min_value=hoje,
                                                 format="DD/MM/YYYY")
                            if st.form_submit_button("💾 Registrar"):
                                if not texto.strip():
                                    st.error("Escreva o retorno.")
                                else:
                                    FDB.registrar_retorno(conn_fin, cli, linha["cliente"], texto, prom,
                                                          (usuario() or {}).get("login", ""))
                                    st.toast("Retorno registrado.")
                                    st.rerun()
                    hist = FDB.retornos_do_cliente(conn_fin, cli)
                    if not hist.empty:
                        st.markdown("**Retornos registrados aqui**")
                        for r in hist.head(8).itertuples():
                            riscado = r.desfeito_em is not None and not pd.isna(r.desfeito_em)
                            txt = (f"{r.registrado_em[8:10]}/{r.registrado_em[5:7]} {r.registrado_em[11:16]} · {r.texto}"
                                   + (f" · promessa {r.data_promessa[8:10]}/{r.data_promessa[5:7]}" if r.data_promessa
                                      else ""))
                            c_a, c_b = st.columns([5, 1])
                            c_a.caption(f"~~{txt}~~ (desfeito)" if riscado else txt)
                            if not riscado and pode_registrar and c_b.button("↩️", key=f"cob_desf_{r.id}",
                                                                             help="Desfazer (fica no histórico)"):
                                FDB.desfazer_retorno(conn_fin, r.id, (usuario() or {}).get("login", ""))
                                st.rerun()
                    st.caption("Enquanto o retorno for anotado na planilha, ele aparece na coluna \"Retorno na "
                               "planilha\". O registrado aqui fica só no sistema (a planilha não muda).")

        sem_planilha = int((~titulos["na_planilha"]).sum()) if "na_planilha" in titulos else 0
        if cam_b and sem_planilha:
            st.caption(f"{sem_planilha} título(s) do arquivo do banco ainda não estão na planilha (sem retorno anotado lá).")

# ================================================================ VENCIDOS ONTEM (veio da página Financeiro, 07/12)
if "ontem" in abas:
    with abas["ontem"]:
        _de0, _ate0 = F.janela_ontem(hoje)
        st.caption("Boletos que venceram no último dia útil (na segunda-feira: sexta, sábado e domingo). **Pago** = baixa "
                   "lançada na TÍTULOS LIQUIDADOS; **na lista de cobrança** = está na lista do dia (arquivo do banco); "
                   "**sem baixa lançada** = conferir.")
        c1, c2, _ = st.columns([1, 1, 2])
        vo_de = c1.date_input("Venceram de", value=_de0, max_value=hoje, format="DD/MM/YYYY", key="cob_vo_de")
        vo_ate = c2.date_input("até", value=_ate0, max_value=hoje, format="DD/MM/YYYY", key="cob_vo_ate")
        lista_do_dia = base if not base.empty else planilha
        vo = F.vencidos_no_dia(duplicatas, liquidados, cond_nfs, lista_do_dia, vo_de, vo_ate, hoje)
        if not vo.empty:
            vo = vo[~vo["filial"]]
        if vo.empty:
            st.info(f"Nenhum boleto venceu de {vo_de:%d/%m/%Y} a {vo_ate:%d/%m/%Y}.")
        else:
            info_o = nfs_info.drop_duplicates("numero").set_index("numero")
            vo["vendedor"] = [info_o["vendedor"].get(n, "") if n is not None and not pd.isna(n) else "" for n in vo["numero"]]
            k = st.columns(4)
            for col, (rot_, df_) in zip(k, [
                    ("Venceram", vo), ("Pagos", vo[vo["situacao"].isin([F.SIT_VO_PAGO, F.SIT_VO_PAGO_AGUARDANDO])]),
                    ("Na lista de cobrança", vo[vo["situacao"] == F.SIT_VO_COBRANCA]),
                    ("Sem baixa lançada", vo[vo["situacao"] == F.SIT_VO_SEM_BAIXA])]):
                with col:
                    metric_card(rot_, moeda(df_["valor"].sum()), f"{len(df_)} boleto(s)")
            nomes_o = {"situacao": "Situação", "vencimento": "Vencimento", "dias": "Dias", "numero": "NF",
                       "n_dup": "Parcela", "valor": "Valor", "destinatario": "Cliente", "vendedor": "Vendedor",
                       "condicao": "Condição"}
            ordem = {F.SIT_VO_SEM_BAIXA: 0, F.SIT_VO_COBRANCA: 1, F.SIT_VO_PAGO_AGUARDANDO: 2, F.SIT_VO_PAGO: 3}
            mostra_o = vo.assign(_o=vo["situacao"].map(ordem)).sort_values(["_o", "vencimento", "destinatario"])
            tabela_o = mostra_o[list(nomes_o)].rename(columns=nomes_o)
            dataframe_brl(tabela_o, hide_index=True, width="stretch",
                          column_config={"Valor": moeda_col, "NF": st.column_config.NumberColumn(format="%d"),
                                         "Vencimento": data_col})

            def _excel_o(tabela_o=tabela_o):
                import io

                from openpyxl import Workbook
                wb = Workbook()
                ws = wb.active
                ws.title = "Vencidos ontem"
                _escrever_tabela(ws, Tabela("Vencidos ontem", tabela_o.reset_index(drop=True),
                                            fmt={"Valor": "moeda", "Vencimento": "data"}))
                buf = io.BytesIO()
                wb.save(buf)
                return buf.getvalue()

            st.download_button("⬇️ Excel dos vencidos", data=_excel_o,
                               file_name=f"Relatorio Vencidos {vo_de:%d-%m-%Y} a {vo_ate:%d-%m-%Y}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ================================================================ RESUMO POR VENDEDOR
if "vendedor" in abas:
    with abas["vendedor"]:
        st.caption("Como a aba RESUMO COBRANCA DIARIA: o vencido da lista do dia por vendedor (sem cartório e sem Exemplar, "
                   "a não ser que ligados no topo).")
        rv = C.resumo_por_vendedor(ver_t)
        if rv.empty:
            st.info("Lista vazia.")
        else:
            dataframe_brl(rv, hide_index=True, width="stretch",
                          column_config={"Valor": moeda_col, "Total com encargos": moeda_col})

# ================================================================ MODELO DO TEXTO
if "modelo" in abas:
    with abas["modelo"]:
        st.caption("O texto de cobrança da fila usa este modelo. Os campos entre chaves são trocados pelos dados do cliente.")
        st.text_area("Modelo", key="cob_modelo", height=340)
        st.markdown("Campos: " + " · ".join(f"`{c}` {d}" for c, d in F.CAMPOS_COBRANCA.items()))
        b1, b2 = st.columns(2)
        if pode_registrar:
            if b1.button("💾 Salvar como modelo padrão", key="cob_modelo_salvar"):
                F.salvar_modelo_cobranca(CAM_MODELO, st.session_state["cob_modelo"], BACKUP_DIR / "modelos_cobranca")
                st.toast("Modelo salvo: vale para todos a partir de agora.")
            b2.button("↩️ Voltar ao texto padrão do sistema", key="cob_modelo_padrao",
                      on_click=lambda: st.session_state.update(cob_modelo=F.MODELO_COBRANCA))
        else:
            st.caption("Salvar o modelo: só o perfil Financeiro (a mudança vale só nesta tela).")
