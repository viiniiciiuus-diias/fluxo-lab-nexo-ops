"""Devoluções e trocas (04/12, pedido do usuário).

Etapa 1: marcar a nota de DEVOLUÇÃO/TROCA (a nota refeita depois de uma devolução do cliente). Ela não soma no faturamento
líquido (a primeira nota já foi faturada), fica fora do romaneio/aba Fretes quando a mercadoria não sai de novo e não
cobra boleto quando o cliente continua pagando o da nota original. Regras em `utils/trocas.py`.
Etapa 2 (11/12): seção "Notas de devolução do cliente" lê os XMLs/DANFEs da pasta NOTAS DEVOLUÇÃO CLIENTE e liga cada
uma à NF da Nexo Ops pela chave (utils/devolucoes_cliente.py; só leitura).
"""
import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import recusas, recusas_cadeia, trocas  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.auth import require_login  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.portal import pode, usuario  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Devoluções", page_icon="🔁", layout="wide")
require_login()
inject_card_css()
page_header("Devoluções e trocas",
            "Nota refeita depois de uma devolução do cliente: marcada aqui, não soma no faturamento.",
            "Análise Faturamento")

PERMISSAO = "registrar_devolucoes"
pode_gravar = esta_maquina() or pode(PERMISSAO)
quem = (usuario() or {}).get("login", "") or "este computador"

for k in ("dev_msg", "dev_erro"):
    if st.session_state.get(k):
        (st.success if k == "dev_msg" else st.error)(st.session_state.pop(k))


def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


with _ro() as conn:
    marcadas = trocas.lista(conn)
    rec = recusas.lista(conn)

c = st.columns(3)
with c[0]:
    metric_card("Notas de devolução/troca", len(marcadas), "marcadas: não somam no faturamento")
with c[1]:
    metric_card("Valor fora do faturamento", moeda(float(marcadas["Valor"].fillna(0).sum()) if not marcadas.empty else 0),
                "soma das notas de troca marcadas")
with c[2]:
    metric_card("Recusas do cliente", len(rec),
                f"{int((rec['Situação'] == recusas.AGUARDANDO).sum())} aguardando identificação" if not rec.empty
                else "venda recusada sai do faturamento")

st.caption("Quando o cliente devolve uma nota e a empresa emite outra no lugar (por exemplo, para tirar os descontos, ou numa troca "
           "por avaria), as duas notas aparecem como venda e o mesmo valor contaria duas vezes. Marque aqui a **nota nova**: ela "
           "sai do faturamento líquido em todas as páginas e relatórios e aparece como linha informativa "
           "\"Devolução/Troca\".")

# ---------------------------------------------------------------- visão geral (10/12)
# 10/12 (usuário): "uma página para devolução, com todas as informações: pedido, pedido novo caso tenha, nota, valor, se
# tinha boleto". Junta recusas e trocas numa tabela só (utils/devolucoes_visao.py; só leitura).
st.subheader("Visão geral das devoluções")
from utils import devolucoes_visao as DV, pendencias, saude  # noqa: E402

_nomes_bol = pendencias.nomes_boletos()
with _ro() as conn:
    visao = DV.visao(conn, saude.ler_condicoes_sem_boleto(pendencias.ARQUIVO_CONDICOES),
                     saude.boletos_por_nf(_nomes_bol) if _nomes_bol is not None else None)
if visao.empty:
    st.caption("Nenhuma devolução registrada ainda (recusas e trocas aparecem aqui depois de registradas abaixo).")
else:
    v1, v2 = st.columns([1, 2])
    tipos = v1.pills("Tipo", ["Recusa", "Troca"], selection_mode="multi", key="dv_tipo")
    busca = v2.text_input("Procurar (cliente, pedido ou NF)", key="dv_busca", placeholder="ex.: 900978 ou nome do cliente")
    vv = visao[visao["Tipo"].isin(tipos)] if tipos else visao
    if busca.strip():
        alvo = busca.strip().upper()
        texto = vv.astype(str).apply(lambda s: s.str.upper()).agg(" ".join, axis=1)
        vv = vv[texto.str.contains(alvo, regex=False)]
    st.caption(f"{len(vv)} devolução(ões) · {moeda(float(vv['Valor'].fillna(0).sum()))} nas notas originais. "
               "Boleto = pela condição de pagamento do pedido (mesma regra da Saúde dos dados); \"Parcelas no XML\" = "
               "duplicatas da nota; \"Boletos na pasta\" = PDFs achados na pasta de boletos da rede.")
    from utils.operation_pages import dataframe_brl  # noqa: E402
    sel_dv = dataframe_brl(vv.drop(columns=["Origem do pedido"]), hide_index=True, width="stretch", on_select="rerun",
                          selection_mode="single-row", key="dv_tabela", column_config={
        "Pedido": st.column_config.NumberColumn(format="%d"), "Pedido novo": st.column_config.NumberColumn(format="%d"),
        "NF original": st.column_config.NumberColumn(format="%d"), "NF nova": st.column_config.NumberColumn(format="%d"),
        "NF de entrada": st.column_config.NumberColumn(format="%d", help="Nota própria de devolução emitida pela Nexo Ops (recusa)."),
        "Valor": st.column_config.NumberColumn(format="R$ %.2f"), "Valor da nova": st.column_config.NumberColumn(format="R$ %.2f"),
        "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Emissão da nova": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Cliente": st.column_config.TextColumn(width="medium"), "Motivo": st.column_config.TextColumn(width="medium")})
    linhas_dv = [i for i in (sel_dv.selection.rows if sel_dv and sel_dv.selection else []) if 0 <= i < len(vv)]
    if linhas_dv:
        d = vv.iloc[linhas_dv[0]]

        def _v(x, fmt=None):
            if x is None or (not isinstance(x, str) and pd.isna(x)) or x == "":
                return "—"
            if fmt == "moeda":
                return moeda(float(x))
            if fmt == "data":
                return pd.Timestamp(x).strftime("%d/%m/%Y")
            return str(x) if isinstance(x, str) else str(int(x))

        with st.container(border=True):
            st.markdown(f"**{d['Tipo']} · {d['Cliente']}** — {d['Situação']}")
            f1, f2 = st.columns(2)
            orig = [f"Pedido: **{_v(d['Pedido'])}**" + (f" ({d['Origem do pedido']})" if d["Origem do pedido"] else ""),
                    f"NF: **{_v(d['NF original'])}** de {_v(d['Emissão'], 'data')}",
                    f"Valor: **{_v(d['Valor'], 'moeda')}**",
                    f"Condição: {_v(d['Condição de pagamento'])}",
                    f"Boleto: **{d['Boleto']}** · parcelas no XML: {d['Parcelas no XML']} · na pasta: {d['Boletos na pasta']}"]
            if d["Tipo"] == "Recusa":
                orig.append(f"NF de entrada (devolução da Nexo Ops): **{_v(d['NF de entrada'])}**")
            with f1:
                st.markdown("**Original (devolvida)**")
                st.markdown("\n".join("- " + x for x in orig))
            with f2:
                st.markdown("**Nova (reenvio/troca)**")
                if pd.isna(d["NF nova"]) and pd.isna(d["Pedido novo"]):
                    st.markdown("- Sem nota nova" + (" (somente recusa)" if d["Situação"] == recusas.SOMENTE_RECUSA
                                                     else " registrada ainda"))
                else:
                    nova = [f"Pedido novo: **{_v(d['Pedido novo'])}**",
                            f"NF nova: **{_v(d['NF nova'])}** de {_v(d['Emissão da nova'], 'data')}",
                            f"Valor: **{_v(d['Valor da nova'], 'moeda')}**",
                            f"Boleto: {_v(d['Boleto da nova'])}"]
                    st.markdown("\n".join("- " + x for x in nova))
            if d["Motivo"]:
                st.caption(f"Motivo: {d['Motivo']}")
    else:
        st.caption("Clique numa linha para ver a ficha da devolução.")

# ---------------------------------------------------------------- notas do cliente (etapa 2, 11/12)
# XML/DANFE da devolução emitida pelo cliente, salvos na pasta NOTAS DEVOLUÇÃO CLIENTE: ligados à NF da Nexo Ops pela chave que a
# própria nota traz (utils/devolucoes_cliente.py; só leitura).
st.subheader("Notas de devolução do cliente (pasta da rede)")
from utils import devolucoes_cliente as DC  # noqa: E402


@st.cache_data(show_spinner=False, ttl=600)
def _ler_devolucoes_cliente(_assinatura):
    return DC.ler_pasta()


_assin = DC.assinatura()
if _assin is None:
    st.caption(f"A pasta {DC.pasta()} não abriu agora (rede fora do ar?).")
else:
    _devs, _erros_dc = _ler_devolucoes_cliente(_assin)
    with _ro() as conn:
        nfd = DC.visao(conn, _devs)
    if nfd.empty:
        st.caption("Nenhuma nota de devolução do cliente na pasta NOTAS DEVOLUÇÃO CLIENTE.")
    else:
        sem = nfd[nfd["Situação no sistema"] == DC.SEM_TRATAMENTO]
        k = st.columns(3)
        with k[0]:
            metric_card("notas do cliente na pasta", len(nfd), f"{int((nfd['Devolução'] == DC.TOTAL).sum())} total, "
                        f"{int((nfd['Devolução'] == DC.PARCIAL).sum())} parcial")
        with k[1]:
            metric_card("sem tratamento no sistema", len(sem), "a NF devolvida continua somando no faturamento",
                        ajuda="Nenhuma troca nem recusa registrada para a NF devolvida.")
        with k[2]:
            metric_card("valor das NFs sem tratamento", moeda(float(sem["Valor da NF"].fillna(0).sum())),
                        "valor das notas da Nexo Ops devolvidas")
        st.caption("Cada nota que o cliente emite para devolver mercadoria (XML ou DANFE salvos na pasta NOTAS DEVOLUÇÃO "
                   "CLIENTE) ligada à NF da Nexo Ops pela chave que a própria nota traz. **Devolução** total ou parcial: pelos "
                   "itens (código e quantidade) quando há XML; só com a DANFE, pelo valor. **Situação no sistema**: troca ou "
                   "recusa já registrada nesta página; \"sem tratamento\" = nada registrado e a NF devolvida continua no "
                   "faturamento. Esta lista só lê: nada muda no faturamento por causa dela.")
        dataframe_brl(nfd, hide_index=True, width="stretch", column_config={
            "NF do cliente": st.column_config.NumberColumn(format="%d"), "NF devolvida": st.column_config.NumberColumn(format="%d"),
            "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Emissão da NF": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Valor da devolução": st.column_config.NumberColumn(format="R$ %.2f"),
            "Valor da NF": st.column_config.NumberColumn(format="R$ %.2f"),
            "Cliente": st.column_config.TextColumn(width="medium"),
            "Situação no sistema": st.column_config.TextColumn(width="medium")})
    for nome, motivo in _erros_dc:
        st.warning(f"{nome}: {motivo}")

st.divider()
# ---------------------------------------------------------------- marcar
st.subheader("Marcar nota de devolução/troca")
if not pode_gravar:
    st.info("Só consulta: marcar precisa da permissão \"Registrar devoluções\" no portal (ou o computador do faturamento).")
else:
    n_form = st.session_state.setdefault("dev_form_n", 0)
    a1, a2 = st.columns(2)
    nf = a1.number_input("NF de troca (a nota nova, que não deve somar)", min_value=0, step=1, value=None,
                         placeholder="ex.: 281210", key=f"dev_nf_{n_form}")
    nf_orig = a2.number_input("Substitui a NF (a original, devolvida pelo cliente)", min_value=0, step=1, value=None,
                              placeholder="ex.: 280120", key=f"dev_orig_{n_form}")
    if nf:
        with _ro() as conn:
            info = trocas.conferir(conn, nf, nf_orig)
        linhas = []
        for rotulo, n in (("Nota de troca", info["nf"]), ("Nota original", info["original"])):
            if n:
                linhas.append({"": rotulo, "NF": int(n[0]), "Situação": n[1], "Emissão": n[2], "CNPJ": n[3],
                               "Valor": float(n[4] or 0)})
        if linhas:
            st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch",
                         column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
        if not info["nf"]:
            st.warning(f"A NF {int(nf)} não está no banco (ainda não importada?).")
        if nf_orig and not info["original"]:
            st.warning(f"A NF original {int(nf_orig)} não está no banco.")
        for aviso in info["avisos"]:
            st.warning(aviso)
    b1, b2, b3 = st.columns([1.3, 1.6, 1])
    motivo = b1.selectbox("Motivo", trocas.MOTIVOS, key=f"dev_motivo_{n_form}")
    boleto = b2.radio("Boleto", list(trocas.BOLETOS), format_func=trocas.BOLETOS.get, key=f"dev_boleto_{n_form}")
    sai = b3.toggle("A mercadoria sai de novo?", value=False, key=f"dev_sai_{n_form}",
                    help="Desligado = só faturamento: a nota fica fora do romaneio, da aba Fretes e do aviso de canhoto.")
    obs = st.text_input("Observação (opcional)", key=f"dev_obs_{n_form}",
                        placeholder="ex.: refeita sem os descontos, o estado do cliente cobra ICMS sobre o desconto")
    if motivo == "Outro" and not obs.strip():
        st.caption("Com o motivo \"Outro\", escreva o motivo na observação.")
    if st.button("🔁 Marcar como devolução/troca", type="primary", disabled=not nf):
        try:
            if motivo == "Outro" and not obs.strip():
                raise ValueError("Com o motivo \"Outro\", escreva o motivo na observação.")
            with closing(get_connection()) as conn_rw:
                trocas.marcar(conn_rw, nf, nf_orig, motivo, boleto, sai, obs, quem)
            st.session_state["dev_msg"] = (f"NF {int(nf)} marcada como devolução/troca"
                                           + (f" (substitui a {int(nf_orig)})" if nf_orig else "")
                                           + ": não soma mais no faturamento.")
            st.session_state["dev_form_n"] = n_form + 1
            st.cache_data.clear()
        except ValueError as erro:
            st.session_state["dev_erro"] = str(erro)
        st.rerun()

# ---------------------------------------------------------------- lista
st.subheader("Notas de devolução/troca marcadas")
if marcadas.empty:
    st.caption("Nenhuma nota marcada.")
else:
    st.dataframe(marcadas, hide_index=True, width="stretch", column_config={
        "NF": st.column_config.NumberColumn(format="%d"),
        "Substitui a NF": st.column_config.NumberColumn(format="%d"),
        "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
        "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Emissão da original": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Marcado em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
    if pode_gravar:
        d1, d2 = st.columns([3, 1], vertical_alignment="bottom")
        desf = d1.selectbox("Marcou errado? A nota volta a somar no faturamento", list(marcadas["NF"]), index=None,
                            placeholder="escolha a NF", format_func=lambda n: f"NF {int(n)}", key="dev_desfazer")
        if d2.button("Desfazer", disabled=desf is None):
            with closing(get_connection()) as conn_rw:
                trocas.desfazer(conn_rw, desf)
            st.session_state["dev_msg"] = f"NF {int(desf)} voltou a somar no faturamento."
            st.cache_data.clear()
            st.rerun()

# ---------------------------------------------------------------- recusas e substitutas (04/12)
st.divider()
st.subheader("Recusas do cliente e notas substitutas")
st.caption("Três documentos diferentes, cada um no seu campo: a **NF recusada** (sai do faturamento e da aba Fretes), a "
           "**NF de entrada** que a empresa emite na volta (nunca soma) e a **NF substituta**, o reenvio com pedido novo (venda "
           "comum: soma normalmente). A substituta é sempre informada por você: o sistema não deduz pela sequência. "
           "Pode registrar incompleto e completar depois.")
with _ro() as conn:
    estrutura_ok = recusas.preparado(conn)
if not estrutura_ok:
    st.info("A estrutura nova das recusas ainda não foi preparada neste banco: lista só para consulta "
            "(o administrador roda `scripts/migrar_recusas.py`).")

if not rec.empty:
    contagem = rec["Situação"].value_counts()
    st.caption(" · ".join(f"**{s}**: {int(contagem.get(s, 0))}" for s in recusas.SITUACOES))
    filtro = st.pills("Situação", list(recusas.SITUACOES), selection_mode="multi", key="rec_filtro")
    vista = rec[rec["Situação"].isin(filtro)] if filtro else rec
    st.dataframe(vista.drop(columns=["id"]), hide_index=True, width="stretch", column_config={
        "NF recusada": st.column_config.NumberColumn(format="%d"),
        "NF substituta": st.column_config.NumberColumn(format="%d"),
        "NF de entrada": st.column_config.NumberColumn(format="%d"),
        "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
        "Valor da substituta": st.column_config.NumberColumn(format="R$ %.2f"),
        "Emissão": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Emissão da substituta": st.column_config.DateColumn(format="DD/MM/YYYY"),
        "Registrada em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        "Atualizada em": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
else:
    st.caption("Nenhuma recusa registrada.")

if pode_gravar and estrutura_ok:
    n_rec = st.session_state.setdefault("rec_form_n", 0)
    opcoes = [None] + list(rec["id"])
    rotulo = {int(r["id"]): f"NF {int(r['NF recusada'])} · {r['Situação']}" for _, r in rec.iterrows()}
    sel = st.selectbox("Registrar ou editar", opcoes, key=f"rec_sel_{n_rec}",
                       format_func=lambda i: "➕ Nova recusa" if i is None else f"✏️ Editar {rotulo[int(i)]}")
    atual = {}
    if sel is not None:
        with _ro() as conn:
            atual = recusas.registro(conn, sel) or {}
    k = f"{sel}_{n_rec}"
    e1, e2, e3 = st.columns(3)
    nf_rec = e1.number_input("NF recusada (original)", min_value=1, step=1, format="%d", key=f"rec_venda_{k}",
                             value=atual.get("nf_venda"), placeholder="ex.: 281235")
    somente = e2.toggle("Somente recusa (não teve substituta)", value=bool(atual.get("somente_recusa")),
                        key=f"rec_somente_{k}")
    nf_sub = e2.number_input("NF substituta (opcional)", min_value=1, step=1, format="%d", key=f"rec_sub_{k}",
                             value=atual.get("nf_substituta"), placeholder="o reenvio, com pedido novo",
                             disabled=somente)
    nf_ent = e3.number_input("NF de entrada da empresa (opcional)", min_value=1, step=1, format="%d", key=f"rec_ent_{k}",
                             value=atual.get("nf_devolucao"), placeholder="a nota própria de devolução")
    motivo_rec = st.text_input("Motivo / observação (opcional)", value=atual.get("motivo") or "", key=f"rec_mot_{k}")
    if nf_rec and not nf_sub and not somente:
        with _ro() as conn:
            sug = recusas_cadeia.sugestoes_substituta(conn, nf_rec)
        if not sug.empty:
            st.info("Possível substituta (mesmo cliente e mesmo valor, emitida depois). É só sugestão: confira e digite "
                    "a NF no campo acima se for ela. " + ", ".join(f"NF {int(r.NF)} de {r['Emissão']}"
                                                                    for _, r in sug.iterrows()))
    if somente:
        nf_sub = None
    erros = ["Informe a NF recusada."]
    if nf_rec:
        with _ro() as conn:
            conf = recusas.conferir(conn, nf_rec, nf_sub, nf_ent, somente, sel)
        erros = conf["erros"]
        linhas = []
        for campo, titulo in (("nf_venda", "Recusada"), ("nf_substituta", "Substituta"), ("nf_devolucao", "Entrada")):
            n = conf["notas"][campo]
            if n:
                linhas.append({"": titulo, "NF": int(n[0]), "Situação": n[1], "Emissão": n[2], "Cliente": n[5],
                               "Valor": float(n[4] or 0)})
        if linhas:
            st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch",
                         column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
        st.caption(f"Situação ao salvar: **{recusas.situacao(nf_sub, somente)}**")
        for erro in erros:
            st.error(erro)
        for aviso in conf["avisos"]:
            st.warning(aviso)
    g1, g2 = st.columns([1, 1])
    if g1.button("💾 Salvar recusa" if sel is None else "💾 Salvar alterações", type="primary",
                 disabled=bool(erros), key=f"rec_salvar_{k}"):
        try:
            with closing(get_connection()) as conn_rw:
                recusas.salvar(conn_rw, nf_rec, nf_sub, nf_ent, somente, motivo_rec, quem, sel)
            st.session_state["dev_msg"] = (f"Recusa da NF {int(nf_rec)} " + ("registrada" if sel is None else "atualizada")
                                           + f": {recusas.situacao(nf_sub, somente)}.")
            st.session_state["rec_form_n"] = n_rec + 1
            st.cache_data.clear()
        except ValueError as erro:
            st.session_state["dev_erro"] = str(erro)
        st.rerun()
    if sel is not None and g2.button("Desfazer esta recusa (a NF volta a somar)", key=f"rec_desfazer_{k}"):
        try:
            with closing(get_connection()) as conn_rw:
                recusas.desfazer(conn_rw, sel, quem)
            st.session_state["dev_msg"] = "Recusa desfeita: a NF voltou a somar no faturamento (a linha fica guardada)."
            st.session_state["rec_form_n"] = n_rec + 1
            st.cache_data.clear()
        except ValueError as erro:
            st.session_state["dev_erro"] = str(erro)
        st.rerun()

# ---------------------------------------------------------------- rastrear (14/12)
st.subheader("🔎 Rastrear documento")
from utils import tela_rastreio  # noqa: E402
tela_rastreio.mostrar(_ro, quem, pode_tratativa=esta_maquina() or pode("conferir_pagamentos") or pode("registrar_pagamento"))

with st.expander("Histórico das recusas (quem mudou o quê)"):
    with _ro() as conn:
        hist = recusas.historico(conn)
    if hist.empty:
        st.caption("Sem histórico ainda.")
    else:
        st.dataframe(hist, hide_index=True, width="stretch", column_config={
            "NF recusada": st.column_config.NumberColumn(format="%d"),
            "Quando": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})

