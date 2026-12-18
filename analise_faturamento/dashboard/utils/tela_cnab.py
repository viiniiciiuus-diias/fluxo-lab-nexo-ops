"""Aba "Arquivos CNAB" da página Financeiro (14/12, pedido do usuário). Regras em utils/cnab.py e utils/cnab_arquivos.py.

Topo: indicadores (conciliados, com erros, pendentes, não lidos, títulos não conciliados, tempo médio). Avisos: boletos
gerados que não estão em nenhum arquivo da pasta (lacuna de nosso número) e boletos de NF recusada/cancelada.
Lista dos arquivos com filtros; detalhe de um arquivo (títulos, motivos e histórico de processamentos); botão
Reprocessar (seguro: atualiza a situação dos títulos pela chave arquivo+linha, nunca duplica, e guarda a tentativa).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

from . import cnab, cnab_arquivos as CA
from .paths import DB_PATH, pasta_cnab

ROT_STATUS = {CA.STATUS_OK: "✅ conciliado", CA.STATUS_PENDENTE: "🟡 pendente", CA.STATUS_ERRO: "🔴 com erros",
              CA.STATUS_NAO_LIDO: "⚫ não lido", CA.STATUS_FORA: "📦 fora da pasta", "aguardando": "⏳ aguardando"}
ROT_SIT = {cnab.CONCILIADO: "✅ conciliado", cnab.PENDENTE: "🟡 pendente", cnab.ERRO: "🔴 erro"}


def _ms(v):
    if v is None or pd.isna(v):
        return "—"
    return "< 1 ms" if v < 1 else (f"{v:.0f} ms" if v < 1000 else f"{v / 1000:.1f} s")


def _conn_fat():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def mostrar(conn_fin, pode_reprocessar, quem=""):
    pasta = pasta_cnab()
    with _conn_fat() as cfat:
        res = CA.processar(conn_fin, cfat, pasta, origem="automático", por=quem)
    if not res["pasta_ok"]:
        st.warning(f"A pasta dos arquivos CNAB não respondeu ({pasta}). Mostrando o que já estava registrado.")
    df = CA.arquivos(conn_fin, res.get("vistos") if res["pasta_ok"] else None)
    st.caption("Cada arquivo da pasta CONTAS A RECEBER\\ARQUIVOS CNAB é reconhecido pelo **conteúdo** (cabeçalho do "
               "CNAB: banco, conta, tipo e data), não pelo nome. Cada boleto é conferido com as parcelas do XML da nota. "
               "Abrir esta aba já registra os arquivos novos; nada é enviado ao banco.")
    ind = CA.indicadores(df, conn_fin)
    c = st.columns(6)
    c[0].metric("Conciliados", ind["ok"], help="Arquivos com todos os boletos batendo com as parcelas do XML.")
    c[1].metric("Com erros", ind["erro"], help="Arquivos com pelo menos um boleto com problema (veja o motivo).")
    c[2].metric("Pendentes", ind["pendente"], help="Sem erro, mas com boleto a confirmar (filial, XML sem parcelas, "
                                                   "tratativa em andamento).")
    c[3].metric("Não lidos", ind["nao_lido"] + ind["aguardando"],
                help="Arquivos na pasta que não são remessa CNAB 400 (retorno, outro layout ou outro arquivo).")
    c[4].metric("Boletos não conciliados", ind["nao_conciliados"])
    c[5].metric("Tempo médio por arquivo", _ms(ind["tempo_medio_ms"]),
                help=f"Leitura + conferência. {ind['reprocessamentos']} reprocessamento(s) manual(is) no histórico.")

    # ---- avisos
    if res.get("lacunas"):
        for l in res["lacunas"]:
            st.warning(f"**{l['quantidade']} boleto(s) gerado(s) que não estão em nenhum arquivo da pasta** (conta "
                       f"{l['conta']}): nosso número {l['de']} a {l['ate']}, entre {l['depois_de']} e {l['antes_de']}. "
                       "Provável remessa gerada e não salva na pasta (ou boleto feito direto no banco). Confira com "
                       "quem gera a remessa.")
    if df.empty:
        st.info("Nenhum arquivo registrado ainda.")
        return

    # ---- filtros
    f1, f2, f3, f4 = st.columns([2, 2, 2, 3])
    status_ops = [s for s in ROT_STATUS if s in set(df["status"])]
    sel = f1.multiselect("Status", status_ops, format_func=ROT_STATUS.get, key="cnab_f_status",
                         placeholder="Todos")
    contas = sorted({c for c in df["conta"] if c})
    sel_c = f2.multiselect("Conta", contas, format_func=lambda c: cnab.CONTAS.get(c[:3], c), key="cnab_f_conta",
                           placeholder="Todas")
    datas = df["gerado_em"].dropna()
    periodo = None
    if not datas.empty:
        periodo = f3.date_input("Gerado entre", (datas.min().date(), datas.max().date()), format="DD/MM/YYYY",
                                key="cnab_f_periodo")
    busca = f4.text_input("Procurar nome do arquivo ou NF", key="cnab_f_busca", placeholder="ex.: 012a014 ou 281140")
    ver = df
    if sel:
        ver = ver[ver["status"].isin(sel)]
    if sel_c:
        ver = ver[ver["conta"].isin(sel_c)]
    if periodo and isinstance(periodo, (list, tuple)) and len(periodo) == 2:
        g = ver["gerado_em"].dt.date
        ver = ver[g.isna() | ((g >= periodo[0]) & (g <= periodo[1]))]
    if busca.strip():
        alvo = busca.strip().lower()
        ids_nf = set()
        if alvo.isdigit():
            ids_nf = {r[0] for r in conn_fin.execute("SELECT DISTINCT arquivo_id FROM cnab_registros WHERE nf = ?",
                                                     (int(alvo),))}
        ver = ver[ver["nome_original"].str.lower().str.contains(alvo, regex=False)
                  | ver["outros_nomes"].str.lower().str.contains(alvo, regex=False) | ver["id"].isin(ids_nf)]

    tabela = pd.DataFrame({
        "Status": ver["status"].map(ROT_STATUS).fillna(ver["status"]),
        "Nome original": ver["nome_original"] + ver["outros_nomes"].map(lambda o: f" (também: {o.replace('|', ', ')})"
                                                                         if o else ""),
        "Identificado como": ver["nome_identificado"],
        "Banco / carteira": ver["banco"].map(lambda b: cnab.BANCOS.get(b, b)) + ver["carteiras"].map(
            lambda c: f" · cart. {c}" if c else ""),
        "Tipo": ver["tipo"], "Gerado em": ver["gerado_em"], "Recebido em": ver["recebido_em"],
        "Processado em": ver["ultimo_processamento"], "Tempo": ver["tempo_ms"].map(_ms),
        "Boletos": ver["registros"], "Conciliados": ver["conciliados"], "Pendentes": ver["pendentes"],
        "Com erro": ver["erros"], "Motivos": ver["motivos_txt"].where(ver["motivos_txt"] != "", ver["mensagem"]),
    })
    st.caption(f"{len(ver)} de {len(df)} arquivo(s). Recebido em = quando o arquivo foi salvo na pasta.")
    evento = st.dataframe(tabela, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key=f"cnab_tab_{len(ver)}_{hash(tuple(ver['id']))}", column_config={
                              "Gerado em": st.column_config.DateColumn(format="DD/MM/YYYY"),
                              "Recebido em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
                              "Processado em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
                              "Motivos": st.column_config.TextColumn(width="large")})
    linhas_sel = evento.selection.rows if evento and evento.selection else []

    # ---- detalhe
    st.markdown("#### Detalhe do arquivo")
    opcoes = list(ver["id"])
    rotulo = dict(zip(ver["id"], ver["nome_original"] + " · " + ver["status"].map(ROT_STATUS).fillna("")))
    padrao = opcoes.index(int(ver.iloc[linhas_sel[0]]["id"])) if linhas_sel and linhas_sel[0] < len(ver) else 0
    if not opcoes:
        return
    escolhido = st.selectbox("Arquivo (ou clique numa linha da tabela)", opcoes, index=padrao,
                             format_func=lambda i: rotulo.get(i, str(i)), key=f"cnab_det_{padrao}")
    a = df[df["id"] == escolhido].iloc[0]
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("Boletos no arquivo", int(a["registros"]))
    d2.metric("Conciliados", int(a["conciliados"]))
    d3.metric("Pendentes", int(a["pendentes"]))
    d4.metric("Com erro", int(a["erros"]))
    st.caption(f"Impressão digital do conteúdo (SHA-256): `{a['sha256'][:16]}…` · agência {a['agencia'] or '—'} · conta "
               f"{a['conta'] or '—'} · {int(a['processamentos'])} processamento(s)")
    if a["mensagem"]:
        st.warning(a["mensagem"])
    regs = CA.registros(conn_fin, escolhido)
    if not regs.empty:
        so_prob = st.toggle("Só os boletos com problema", value=bool(a["erros"] or a["pendentes"]),
                            key=f"cnab_so_prob_{escolhido}")
        rv = regs[regs["situacao"] != cnab.CONCILIADO] if so_prob else regs
        st.dataframe(pd.DataFrame({
            "Situação": rv["situacao"].map(ROT_SIT).fillna(rv["situacao"]), "Linha": rv["linha"], "NF": rv["nf"],
            "Nosso número": rv["nosso_numero"], "Vencimento": rv["vencimento"], "Valor": rv["valor"],
            "Emissão": rv["emissao"], "Carteira": rv["carteira"], "Motivo": rv["motivo"]}),
            hide_index=True, width="stretch", column_config={
                "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
                "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
                "Motivo": st.column_config.TextColumn(width="large")})
    with st.expander("Histórico de processamentos deste arquivo"):
        hist = CA.processamentos(conn_fin, escolhido)
        st.dataframe(hist.rename(columns={"iniciado_em": "Quando", "resultado": "Resultado", "origem": "Origem",
                                          "por": "Por", "registros": "Boletos", "conciliados": "Conciliados",
                                          "pendentes": "Pendentes", "erros": "Com erro", "mensagem": "Mensagem"})[
            ["Quando", "Resultado", "Origem", "Por", "Boletos", "Conciliados", "Pendentes", "Com erro", "Mensagem"]],
            hide_index=True, width="stretch",
            column_config={"Quando": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm:ss")})
    if pode_reprocessar:
        b1, b2 = st.columns(2)
        if b1.button("🔄 Reprocessar este arquivo", key=f"cnab_rep_{escolhido}"):
            with _conn_fat() as cfat:
                CA.processar(conn_fin, cfat, pasta, por=quem, reprocessar={int(escolhido)})
            st.toast("Arquivo reprocessado: a tentativa anterior ficou no histórico.")
            st.rerun()
        if b2.button("🔄 Reprocessar todos", key="cnab_rep_todos"):
            with _conn_fat() as cfat:
                CA.processar(conn_fin, cfat, pasta, por=quem, reprocessar="todos")
            st.toast("Todos os arquivos reprocessados.")
            st.rerun()
    else:
        st.caption("Reprocessar: só no computador do faturamento ou com a permissão de conferir pagamentos.")
