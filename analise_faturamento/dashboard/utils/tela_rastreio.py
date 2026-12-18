"""Seção "🔎 Rastrear documento" da página Devoluções (14/12). Regras em utils/recusas_cadeia.py.

Digita qualquer número (NF recusada, NF de entrada, NF substituta, pedido original ou pedido novo) e vê a cadeia toda:
documentos com a origem de cada ligação, boletos de cada NF (XML x CNAB x baixa x cobrança), alertas, linha do tempo e
histórico. O financeiro registra a tratativa de cada boleto (só registro: nada vai para o banco).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import cnab, cnab_arquivos as CA, consulta, financeiro as F, financeiro_db as FDB, recusas_cadeia as RC

NIVEL = {"risco": st.error, "atencao": st.warning, "info": st.info, "ok": st.success}


@st.cache_data(show_spinner=False, ttl=600)
def _planilhas():
    """Baixas, cobrança e protestos das planilhas do financeiro (só leitura; cópia local se a rede cair)."""
    liq = pd.DataFrame(columns=F.COLS_LIQUIDADOS)
    ativo = prot = pd.DataFrame(columns=F.COLS_COBRANCA)
    avisos = []
    try:
        c, o, _, n = F.localizar_contas_receber("T*TULOS LIQUIDADOS*.xlsx")
        if c:
            liq = F.ler_liquidados(c)
        else:
            avisos.append("TÍTULOS LIQUIDADOS não encontrada")
        c, o, _, n = F.localizar_protestados()
        if c:
            ativo, prot = F.ler_banco_ativo(c), F.ler_protestados(c)
    except Exception as erro:          # planilha aberta/rede: a cadeia continua sem as baixas
        avisos.append(f"planilhas do financeiro não lidas ({erro})")
    return liq, ativo, prot, avisos


def mostrar(ro, quem, pode_tratativa):
    st.caption("Digite qualquer documento da cadeia (NF recusada, NF de entrada, NF substituta, pedido original ou pedido "
               "novo). As ligações vêm do registro da recusa, nunca da sequência dos números.")
    numero = st.number_input("Número", min_value=1, step=1, format="%d", value=None, key="rastreio_num",
                             placeholder="ex.: 281140 ou 419753")
    if not numero:
        return
    with ro() as conn:
        mapa, origem = consulta.vinculos(conn)
        ids = RC.procurar(conn, numero, mapa)
        if not ids:
            st.info(f"Nenhuma recusa registrada com o documento {int(numero)}.")
            sug = RC.sugestoes_substituta(conn, numero)
            if not sug.empty:
                st.caption("Se a NF foi recusada, registre acima. Possível substituta (mesmo cliente e valor, emitida "
                           "depois; só sugestão): " + ", ".join(f"NF {int(r.NF)}" for _, r in sug.iterrows()))
            return
        cf = FDB.conectar()
        try:
            liq, ativo, prot, avisos = _planilhas()
            for a in avisos:
                st.caption(f"⚠️ {a}: a situação dos boletos pode estar incompleta.")
            for id_ in ids:
                reg = conn.execute("SELECT nf_venda, nf_substituta FROM devolucoes_sem_xml WHERE id = ?", (id_,)).fetchone()
                nfs = [x for x in reg if x]
                r = RC.cadeia(conn, id_, mapa, origem, CA.titulos_da_nf(cf, nfs), liq, ativo, prot,
                              FDB.ultima_tratativa_por_boleto(cf, nfs))
                _cadeia(r, cf, quem, pode_tratativa, id_)
        finally:
            cf.close()


def _caixa(doc):
    n = doc["Número"]
    numero = "—" if n is None or pd.isna(n) else f"{int(n)}"
    data = pd.to_datetime(str(doc["Data"])[:10], errors="coerce") if doc["Data"] is not None else None
    valor = doc["Valor"]
    linhas = [f"**{doc['Papel']}**", f"### {numero}"]
    if data is not None and not pd.isna(data):
        linhas.append(f"{data:%d/%m/%Y}")
    if valor is not None and not pd.isna(valor):
        linhas.append(f"R$ {float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    linhas.append(f":gray[{doc['Situação']}]")
    if doc["De onde vem"]:
        linhas.append(f":gray[ligado por: {doc['De onde vem']}]")
    return "  \n".join(linhas)


def _cadeia(r, cf, quem, pode_tratativa, id_):
    reg = r["registro"]
    st.markdown(f"#### Recusa da NF {int(reg['nf_venda'])} · {r['situacao']}")
    cols = st.columns([4, 1, 4, 1, 4, 1, 4, 1, 4])
    for i, (_, doc) in enumerate(r["documentos"].iterrows()):
        with cols[i * 2].container(border=True):
            st.markdown(_caixa(doc))
        if i < 4:
            cols[i * 2 + 1].markdown("<div style='text-align:center;font-size:1.6rem;padding-top:2.2rem'>→</div>",
                                     unsafe_allow_html=True)
    for nivel, texto in r["alertas"]:
        NIVEL.get(nivel, st.info)(texto)

    st.markdown("**Boletos**")
    b = r["boletos"]
    if b.empty:
        st.caption("Nenhuma parcela no XML nem título no CNAB para estas notas.")
    else:
        vis = b.drop(columns=[c for c in b.columns if c.startswith("_")])
        st.dataframe(vis, hide_index=True, width="stretch", column_config={
            "NF": st.column_config.NumberColumn(format="%d"),
            "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
            "Vencimento": st.column_config.DateColumn(format="DD/MM/YYYY")})
        st.caption("Regras (sem automação): o boleto da NF recusada só é baixado no banco pelo financeiro. Se o cliente "
                   "vai pagar pela substituta, peça a baixa dos antigos; se continuar pagando os antigos, registre "
                   "\"Mantido\" e não emita os da substituta. Pago o antigo, a diferença é tratada com o cliente.")
        if pode_tratativa:
            _form_tratativa(b, cf, quem, id_)
    with st.expander("Linha do tempo e histórico"):
        st.dataframe(r["linha_do_tempo"], hide_index=True, width="stretch", column_config={
            "Quando": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
        tr = FDB.tratativas(cf, [int(x) for x in b["NF"].unique()] if not b.empty else [], todas=True)
        if not tr.empty:
            st.markdown("Tratativas dos boletos (inclui as desfeitas)")
            st.dataframe(tr.assign(acao=tr["acao"].map(cnab.ACOES_TRATATIVA).fillna(tr["acao"]))[
                ["nf", "nosso_numero", "vencimento", "valor", "acao", "observacao", "registrado_em", "registrado_por",
                 "desfeito_em", "desfeito_por"]], hide_index=True, width="stretch")


def _form_tratativa(b, cf, quem, id_):
    with st.expander("Registrar tratativa de boleto (financeiro)"):
        opcoes = list(b.index)
        rot = {i: f"NF {b.at[i, 'NF']} · venc. {pd.to_datetime(b.at[i, 'Vencimento']):%d/%m/%Y} · "
                  f"R$ {b.at[i, 'Valor']:.2f}" + (f" · nn {b.at[i, 'Nosso número']}" if b.at[i, "Nosso número"] else "")
               for i in opcoes}
        n = st.session_state.setdefault(f"trat_n_{id_}", 0)
        sel = st.multiselect("Boleto(s)", opcoes, format_func=rot.get, key=f"trat_sel_{id_}_{n}")
        acao = st.selectbox("O que foi feito", list(cnab.ACOES_TRATATIVA), format_func=cnab.ACOES_TRATATIVA.get,
                            key=f"trat_acao_{id_}_{n}")
        obs = st.text_input("Observação", key=f"trat_obs_{id_}_{n}",
                            placeholder="ex.: pedido de baixa enviado ao Banco em 14/12; combinado com o cliente ...")
        if st.button("💾 Registrar", disabled=not sel, key=f"trat_ok_{id_}_{n}"):
            try:
                for i in sel:
                    FDB.registrar_tratativa(cf, b.at[i, "NF"], acao, b.at[i, "Nosso número"], b.at[i, "Vencimento"],
                                            b.at[i, "Valor"], obs, quem)
                st.session_state[f"trat_n_{id_}"] = n + 1
                st.toast(f"{len(sel)} tratativa(s) registrada(s).")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
        ativas = FDB.tratativas(cf, [int(x) for x in b["NF"].unique()])
        if not ativas.empty:
            des = st.selectbox("Desfazer uma tratativa (fica no histórico)", [None] + list(ativas["id"]),
                               key=f"trat_des_{id_}_{n}",
                               format_func=lambda i: "—" if i is None else
                               (lambda r: f"NF {r.nf} venc. {r.vencimento}: {cnab.ACOES_TRATATIVA.get(r.acao, r.acao)}")(
                                   ativas[ativas["id"] == i].iloc[0]))
            if des is not None and st.button("Desfazer", key=f"trat_desok_{id_}_{n}"):
                FDB.desfazer_tratativa(cf, des, quem)
                st.session_state[f"trat_n_{id_}"] = n + 1
                st.rerun()
