"""Tela: ocorrências com transportadoras e o histórico de cada uma (09/11)."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from utils.recarga import recarregar_modulos_alterados  # noqa: E402
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o Frete Analytics
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from cotacao import atualizador, config, ocorrencias, registro  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.formato import brl, tabela  # noqa: E402

st.set_page_config(page_title="Ocorrências", page_icon="⚠️", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Ocorrências", "Atrasos, avarias e extravios com as transportadoras")
st.caption(
    "Atraso, extravio, avaria... Registre o problema e vá anotando cada contato, resposta e a solução: "
    "fica tudo no histórico da ocorrência. Nada é apagado (registro feito por engano vira \"anulada\")."
)

pode_gravar = esta_maquina()
if not pode_gravar:
    st.info("Pela rede é só consulta: as ocorrências são registradas no computador do faturamento.")

if st.session_state.get("oc_msg"):
    st.success(st.session_state.pop("oc_msg"))

OUTRA = "Outra (digitar)"
nomes = list(config.TRANSPORTADORAS_ATIVAS) + [n for n in registro.NOME_NA_PLANILHA
                                               if n not in config.TRANSPORTADORAS_ATIVAS]


def nome_bonito(nome):
    return registro.NOME_NA_PLANILHA.get(nome, nome.title())


def dados_da_nf(nf):
    """Cliente, UF e transportadora da NF, lidos do banco do faturamento (só leitura)."""
    try:
        with atualizador.conectar_faturamento() as cf:
            linha = cf.execute(
                "SELECT numero, data, destinatario, cidade_dest, uf_dest, transportadora, valor_total "
                "FROM v_frete_nf WHERE numero = ? ORDER BY data DESC LIMIT 1", (int(nf),)).fetchone()
    except Exception:
        return None
    if linha is None:
        return None
    return dict(zip(["numero", "data", "cliente", "cidade", "uf", "transportadora", "valor"], linha))


# ------------------------------------------------------------------ registrar
with st.expander("Registrar ocorrência", expanded=False, key="exp_oc_registrar", on_change="rerun"):   # 17/11: abre fechado
    c1, c2 = st.columns([1, 1])
    nf = c1.number_input("NF (opcional)", min_value=0, step=1, value=0, format="%d",
                         help="Com a NF, a tela mostra cliente e transportadora do XML/CC-e.")
    pedido = c2.number_input("Pedido (opcional)", min_value=0, step=1, value=0, format="%d")
    sugerida = None
    if nf:
        info = dados_da_nf(nf)
        if info is None:
            st.warning(f"NF {nf} não encontrada no banco do faturamento (pode registrar mesmo assim).")
        else:
            st.caption(f"NF {info['numero']} de {str(info['data'])[:10]}: {info['cliente'] or ''} · "
                       f"{info['cidade'] or ''}/{info['uf'] or ''} · {brl(info['valor'])} · "
                       f"transportadora na NF: {info['transportadora'] or 'nenhuma'}")
            xml = (info["transportadora"] or "").upper()
            sugerida = next((n for n in nomes if n in xml), None)
            if sugerida in config.RASTREIO:
                st.link_button(f"Rastrear na {nome_bonito(sugerida)} (NF {info['numero']})",
                               config.RASTREIO[sugerida])

    with st.form("nova_ocorrencia", clear_on_submit=True, border=False):
        f1, f2, f3 = st.columns([1, 1, 1])
        escolha = f1.selectbox("Transportadora", nomes + [OUTRA], format_func=nome_bonito,
                               index=nomes.index(sugerida) if sugerida else 0)
        outra = f1.text_input("Nome da transportadora (se \"Outra\")")
        tipo = f2.selectbox("O que aconteceu", ocorrencias.TIPOS)
        quando = f3.date_input("Data da ocorrência", value=date.today(), format="DD/MM/YYYY")
        descricao = st.text_area("Descrição", placeholder="ex.: previsão era 05/11, cliente cobrou em 07/11; "
                                 "2 de 6 volumes não chegaram...")
        prejuizo = st.number_input("Prejuízo estimado (R$, opcional)", min_value=0.0, step=0.01, format="%.2f")
        enviar = st.form_submit_button("Registrar", type="primary", disabled=not pode_gravar)
    if enviar:
        try:
            with ocorrencias.conectar() as conn:
                oid = ocorrencias.registrar(conn, outra if escolha == OUTRA else escolha, tipo, quando,
                                           nf=nf or None, pedido=pedido or None, descricao=descricao,
                                           prejuizo=prejuizo or None)
            st.session_state["oc_msg"] = f"Ocorrência nº {oid} registrada."
            st.rerun()
        except ValueError as erro:
            st.error(str(erro))

with ocorrencias.conectar() as conn:
    todas = ocorrencias.listar(conn)


def linha_do_tempo(oid):
    with ocorrencias.conectar() as conn:
        hist = pd.DataFrame(ocorrencias.eventos(conn, oid))
    hist["data"] = pd.to_datetime(hist["data"]).dt.strftime("%d/%m/%Y")
    hist["situacao"] = hist["situacao"].fillna("")
    st.dataframe(hist[["data", "texto", "situacao"]].rename(
        columns={"data": "Data", "texto": "Evento", "situacao": "Situação"}), hide_index=True, width="stretch")


def titulo(o):
    partes = [f"nº {o['id']}", nome_bonito(o["transportadora"]), o["tipo"],
              pd.Timestamp(o["data_ocorrencia"]).strftime("%d/%m/%Y")]
    if o["nf"]:
        partes.append(f"NF {o['nf']}")
    if o["pedido"]:
        partes.append(f"pedido {o['pedido']}")
    return " · ".join(partes) + f"  [{o['situacao']}]"


# ------------------------------------------------------------------ em aberto
abertas = [o for o in todas if o["situacao"] not in ocorrencias.ENCERRADAS]
st.subheader(f"Em aberto ({len(abertas)})")
if not abertas:
    st.success("Nenhuma ocorrência em aberto.")
for o in abertas:
    with st.expander(titulo(o), expanded=False):
        if o["descricao"]:
            st.write(o["descricao"])
        if o["prejuizo"]:
            st.caption(f"Prejuízo estimado: {brl(o['prejuizo'])}"
                       + (f" · ressarcido: {brl(o['ressarcido'])}" if o["ressarcido"] else ""))
        linha_do_tempo(o["id"])
        if o["transportadora"] in config.RASTREIO:
            st.link_button(f"Rastrear na {nome_bonito(o['transportadora'])}"
                           + (f" (NF {o['nf']})" if o["nf"] else ""), config.RASTREIO[o["transportadora"]])
        if pode_gravar:
            with st.form(f"evento_{o['id']}", clear_on_submit=True, border=False):
                e1, e2, e3 = st.columns([1, 1, 1])
                data_ev = e1.date_input("Data", value=date.today(), format="DD/MM/YYYY", key=f"d_{o['id']}")
                nova = e2.selectbox("Situação", ocorrencias.SITUACOES,
                                    index=ocorrencias.SITUACOES.index(o["situacao"]), key=f"s_{o['id']}")
                ress = e3.number_input("Ressarcido (R$, opcional)", min_value=0.0, step=0.01, format="%.2f",
                                       key=f"r_{o['id']}")
                texto = st.text_input("O que aconteceu", key=f"t_{o['id']}",
                                      placeholder="ex.: transportadora confirmou extravio e vai indenizar")
                if st.form_submit_button("Anotar no histórico"):
                    try:
                        with ocorrencias.conectar() as conn:
                            ocorrencias.adicionar_evento(conn, o["id"], texto,
                                                         nova if nova != o["situacao"] else None,
                                                         data_ev, ress or None)
                        st.session_state["oc_msg"] = f"Ocorrência nº {o['id']}: histórico atualizado."
                        st.rerun()
                    except ValueError as erro:
                        st.error(str(erro))

# ------------------------------------------------------------------ descontos prometidos
st.subheader("Descontos prometidos")
st.caption("Quando a transportadora promete desconto nas próximas cotações por causa de um problema, anote "
           "aqui. Ele aparece como lembrete nas páginas Cotacao e Cotacoes em aberto até você marcar como usado.")
with ocorrencias.conectar() as conn:
    pendentes = ocorrencias.descontos_pendentes(conn)
if pendentes:
    st.dataframe(tabela(pd.DataFrame(pendentes).assign(
        transportadora=lambda d: d["transportadora"].map(nome_bonito),
        data_ocorrencia=lambda d: pd.to_datetime(d["data_ocorrencia"]).dt.strftime("%d/%m/%Y"),
        nf=lambda d: d["nf"].astype("Int64"))[
        ["id", "transportadora", "tipo", "data_ocorrencia", "nf", "credito_valor", "credito_descricao"]].rename(
        columns={"id": "Nº", "transportadora": "Transportadora", "tipo": "Ocorrência", "data_ocorrencia": "Data",
                 "nf": "NF", "credito_valor": "Desconto (R$)", "credito_descricao": "Combinado"}))
        .format({"Nº": "{}", "NF": "{}"}, na_rep=""), hide_index=True, width="stretch")
else:
    st.caption("Nenhum desconto pendente.")
validas = [o for o in todas if o["situacao"] != ocorrencias.ANULADA]
if pode_gravar and validas:
    d1, d2 = st.columns(2)
    with d1.form("prometer_desconto", clear_on_submit=True):
        st.markdown("**Anotar desconto prometido**")
        oid = st.selectbox("Ocorrência", [o["id"] for o in validas],
                           format_func=lambda i: titulo(next(o for o in validas if o["id"] == i)))
        valor_desc = st.number_input("Valor (R$, se for um valor)", min_value=0.0, step=0.01, format="%.2f")
        combinado = st.text_input("O que foi combinado", placeholder="ex.: 10% na próxima cotação para RS")
        if st.form_submit_button("Anotar"):
            try:
                with ocorrencias.conectar() as conn:
                    ocorrencias.prometer_desconto(conn, oid, valor_desc or None, combinado)
                st.session_state["oc_msg"] = f"Desconto anotado na ocorrência nº {oid}."
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
    if pendentes:
        with d2.form("usar_desconto", clear_on_submit=True):
            st.markdown("**Marcar desconto como usado**")
            uid = st.selectbox("Desconto", [p["id"] for p in pendentes],
                               format_func=lambda i: f"nº {i} · " + nome_bonito(
                                   next(p for p in pendentes if p["id"] == i)["transportadora"]))
            pedido_uso = st.number_input("Usado no pedido (opcional)", min_value=0, step=1, format="%d")
            if st.form_submit_button("Marcar como usado"):
                with ocorrencias.conectar() as conn:
                    ocorrencias.usar_desconto(conn, uid, pedido_uso or None)
                st.session_state["oc_msg"] = f"Desconto da ocorrência nº {uid} marcado como usado."
                st.rerun()

# ------------------------------------------------------------------ resumo
st.subheader("Por transportadora")
with ocorrencias.conectar() as conn:
    resumo = pd.DataFrame(ocorrencias.resumo_por_transportadora(conn))
if resumo.empty:
    st.caption("Nenhuma ocorrência registrada ainda.")
else:
    resumo["transportadora"] = resumo["transportadora"].map(nome_bonito)
    resumo["ultima"] = pd.to_datetime(resumo["ultima"]).dt.strftime("%d/%m/%Y")
    st.dataframe(tabela(resumo.rename(columns={
        "transportadora": "Transportadora", "ocorrencias": "Ocorrências", "em_aberto": "Em aberto",
        "atrasos": "Atrasos", "extravios": "Extravios", "avarias": "Avarias", "outras": "Outras",
        "prejuizo": "Prejuízo (R$)", "ressarcido": "Ressarcido (R$)", "ultima": "Última"})),
        hide_index=True, width="stretch")
    st.caption("Anuladas ficam fora. Prejuízo e ressarcido são os valores anotados nas ocorrências.")

# ------------------------------------------------------------------ histórico completo
st.subheader(f"Histórico completo ({len(todas)})")
encerradas = [o for o in todas if o["situacao"] in ocorrencias.ENCERRADAS]
if not todas:
    st.caption("Nada registrado ainda.")
else:
    filtro = st.multiselect("Transportadora", sorted({o["transportadora"] for o in todas}), format_func=nome_bonito)
    lista = [o for o in todas if not filtro or o["transportadora"] in filtro]
    df = pd.DataFrame(lista)
    df["data_ocorrencia"] = pd.to_datetime(df["data_ocorrencia"]).dt.strftime("%d/%m/%Y")
    df["transportadora"] = df["transportadora"].map(nome_bonito)
    st.dataframe(tabela(df[["id", "data_ocorrencia", "transportadora", "tipo", "nf", "pedido", "situacao",
                            "eventos", "ultimo_evento"]].rename(columns={
        "id": "Nº", "data_ocorrencia": "Data", "transportadora": "Transportadora", "tipo": "Tipo", "nf": "NF",
        "pedido": "Pedido", "situacao": "Situação", "eventos": "Eventos", "ultimo_evento": "Último evento"})
        .astype({"NF": "Int64", "Pedido": "Int64"})).format({"Nº": "{}", "NF": "{}", "Pedido": "{}"}, na_rep=""),
        hide_index=True, width="stretch")
    if encerradas:
        escolhida = st.selectbox("Ver o histórico de uma encerrada", [None] + [o["id"] for o in encerradas],
                                 format_func=lambda i: "" if i is None else titulo(next(o for o in encerradas
                                                                                        if o["id"] == i)))
        if escolhida:
            linha_do_tempo(escolhida)
            if pode_gravar and st.button("Reabrir esta ocorrência"):
                with ocorrencias.conectar() as conn:
                    ocorrencias.adicionar_evento(conn, escolhida, "Reaberta.", ocorrencias.ABERTA)
                st.session_state["oc_msg"] = f"Ocorrência nº {escolhida} reaberta."
                st.rerun()
