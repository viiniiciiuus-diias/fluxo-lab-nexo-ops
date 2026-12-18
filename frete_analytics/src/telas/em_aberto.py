"""(24/11: virou uma aba da página Cotações, src/pages/1_Cotacoes.py.) Tela: anotar valor e prazo das respostas das transportadoras.

Desde 09/11 (pedido do usuário) não há escolha manual: a ESCOLHIDA é a
transportadora que sai na NF (XML ou carta de correção). Quem marca Sim/Não no
historico_cotacoes é o atualizador da planilha, quando a NF do pedido existe.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


from cotacao import config, ocorrencias, registro, resposta  # noqa: E402
from utils.acesso import REGISTRAR_COTACOES, esta_maquina, pode_gravar as _pode  # noqa: E402
from utils.formato import brl  # noqa: E402

st.caption(
    "Anote valor e prazo de quem respondeu, ou marque quem não respondeu / com quem você não cotou. "
    "Você não precisa escolher a vencedora: quando o pedido for faturado, a transportadora da NF "
    "vira a \"Escolhida\" no historico_cotacoes (página Atualizar planilha). Quem não respondeu fica só "
    "aqui no sistema."
)

pode_gravar = _pode(REGISTRAR_COTACOES)   # 24/11: também de outro PC, com a permissão
if not pode_gravar:
    st.info("Pela rede é só consulta: as respostas são anotadas no computador do faturamento.")

with registro.conectar() as conn:
    todas = registro.cotacoes(conn)
    atrasadas = registro.sem_resposta(conn)
    JUNTAS = registro.juntas(conn)          # 01/12: {pedido juntado: principal}
_atrasados = {int(r["pedido"]) for r in atrasadas}     # ⏰ no título da cotação

if st.session_state.get("cot_msg"):
    st.success(st.session_state.pop("cot_msg"))

canceladas = [c for c in todas if c.get("cancelada_em")]
# 01/12 (usuário): pedido juntado a outra cotação sai das listas (aparece dentro da principal)
todas = [c for c in todas if not c.get("cancelada_em") and int(c["pedido"]) not in JUNTAS]
aguardando = [c for c in todas if (c["aguardando"] or 0) > 0]
respondidas = [c for c in todas if (c["aguardando"] or 0) == 0]


@st.cache_data(ttl=300, show_spinner=False)
def nomes_clientes():
    """Pedido -> nome do cliente, do cabeçalho do PDF do pedido (banco do faturamento, só leitura)."""
    try:
        from cotacao import atualizador
        with atualizador.conectar_faturamento() as cf:
            return {int(n): (nome or "").strip() for n, nome in cf.execute(
                "SELECT numero, nome_cliente FROM pedidos_pdf p WHERE erro IS NULL AND versao = "
                "(SELECT MAX(versao) FROM pedidos_pdf q WHERE q.numero = p.numero)")}
    except Exception:
        return {}


NOMES = nomes_clientes()


def lembrete_descontos(transportadoras):
    """Desconto prometido por transportadora (ocorrências): lembrar ao cotar (10/11)."""
    with ocorrencias.conectar() as conn_oc:
        pendentes = [d for d in ocorrencias.descontos_pendentes(conn_oc) if d["transportadora"] in transportadoras]
    for d in pendentes:
        quanto = " · ".join(x for x in [brl(d["credito_valor"]) if d["credito_valor"] else "",
                                        d["credito_descricao"] or ""] if x)
        st.info(f"**{registro.NOME_NA_PLANILHA.get(d['transportadora'], d['transportadora'].title())}** prometeu "
                f"desconto: {quanto} (ocorrência nº {d['id']}, {d['tipo'].lower()}). Marque como usado na página "
                "Ocorrencias quando aplicar.", icon="🎟️")


def colar_resposta(pedido, transportadoras):
    """Cola a mensagem da transportadora: o sistema lê valor e prazo; você confere e salva."""
    chave = f"lido_{pedido}"
    # 23/11 (usuário): depois de salvar, o quadro volta vazio para colar a próxima resposta. 10/12: tirar o valor
    # da memória não bastava (o navegador devolvia o texto antigo); agora cada salvamento troca o nome dos campos
    # (n), e o campo novo nasce vazio.
    n = st.session_state.get(f"colar_n_{pedido}", 0)
    with st.form(f"form_ler_{pedido}_{n}", border=False):
        texto = st.text_area("Colar a resposta da transportadora (WhatsApp)", key=f"txt_{pedido}_{n}", height=90,
                             placeholder="ex.: Kronos: frete R$ 1.234,56, prazo 5 dias úteis")
        if st.form_submit_button("Ler resposta") and texto.strip():
            st.session_state[chave] = resposta.ler(texto, transportadoras)
    lido = st.session_state.get(chave)
    if not lido:
        return
    if lido["valor"] is None and lido["prazo"] is None:
        st.warning("Não achei valor nem prazo nessa mensagem: digite na tabela abaixo.")
        return
    formulario = st.form(f"form_lido_{pedido}_{n}")
    c1, c2, c3, c4 = formulario.columns([2, 1, 1, 1])
    sugerida = lido["transportadora"] if lido["transportadora"] in transportadoras else None
    quem = c1.selectbox("Transportadora", transportadoras, key=f"quem_{pedido}_{n}",
                        index=transportadoras.index(sugerida) if sugerida else 0,
                        help="Achada pelo nome na mensagem; confira.")
    valor = c2.number_input("Valor (R$)", min_value=0.0, step=0.01, format="%.2f", key=f"val_{pedido}_{n}",
                            value=float(lido["valor"] or 0.0))
    prazo = c3.number_input("Prazo (dias)", min_value=0, step=1, key=f"prz_{pedido}_{n}", value=int(lido["prazo"] or 0))
    if len(lido["valores"]) > 1:
        formulario.caption("Valores na mensagem: " + ", ".join(brl(v) for v in lido["valores"])
                           + ". Escolhi o total (ou o frete); troque se precisar.")
    if c4.form_submit_button("Salvar resposta", type="primary"):
        try:
            with registro.conectar() as conn:
                registro.anotar(conn, pedido, quem, registro.RESPONDEU, valor or None, prazo or None)
            st.session_state.pop(chave, None)
            st.session_state[f"colar_n_{pedido}"] = n + 1
            st.session_state["cot_msg"] = f"Pedido {pedido}: resposta da {quem} salva ({brl(valor)}, {prazo} dias)."
            st.rerun()
        except ValueError as erro:
            st.error(str(erro))


UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
       "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]


def editar_dados(pedido, transportadoras_na_cotacao):
    """23/11 (usuário): editar uma cotação já feita: dados do pedido e incluir transportadora.
    Tirar uma transportadora = situação "não cotei" na tabela (nada é apagado)."""
    with registro.conectar() as conn:
        c = registro.cotacao(conn, pedido)
        gravada = registro.ja_gravada(conn, pedido)
        hist = registro.edicoes(conn, pedido)
    with st.popover("✏️ Editar cotação"):
        if gravada:
            st.warning("Esta cotação já foi para a planilha (historico_cotacoes/aba Fretes). Editar aqui não muda "
                       "o que já está lá: corrija na planilha também, se precisar.")
        with st.form(f"form_editar_{pedido}", border=False):
            e1, e2 = st.columns(2)
            volumes = e1.number_input("Volumes", min_value=0, step=1, value=int(c["volumes"] or 0),
                                      help=f"O peso acompanha: volumes x {config.KG_POR_CAIXA} kg.")
            tipo = e2.text_input("Tipo de envio", value=c["tipo_envio"] or "")
            e3, e4 = st.columns([3, 1])
            cidade = e3.text_input("Cidade", value=c["cidade"] or "")
            uf = e4.selectbox("UF", [""] + UFS, index=([""] + UFS).index(c["uf"]) if c["uf"] in UFS else 0)
            outras = [t for t in config.TRANSPORTADORAS_ATIVAS if t not in transportadoras_na_cotacao]
            incluir = st.multiselect("Incluir transportadora (também pedi para)", outras)
            st.caption("Para tirar uma transportadora da cotação, use \"Excluir transportadora\" logo abaixo.")
            if st.form_submit_button("Salvar alterações", type="primary"):
                try:
                    with registro.conectar() as conn:
                        mudou = registro.editar_cotacao(conn, pedido, volumes=volumes, tipo_envio=tipo,
                                                        cidade=cidade, uf=uf)
                        novas = registro.registrar_cotacao(conn, pedido, incluir) if incluir else []
                    partes = [f"{k} {a or '—'} → {d or '—'}" for k, (a, d) in mudou.items()]
                    if novas:
                        partes.append("incluída(s): " + ", ".join(novas))
                    st.session_state["cot_msg"] = (f"Pedido {pedido}: " + "; ".join(partes) + "."
                                                   if partes else f"Pedido {pedido}: nada mudou.")
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
        # 24/11 (usuário): excluir uma transportadora da cotação, com motivo (nada é apagado)
        st.markdown("**Excluir transportadora**")
        with st.form(f"form_excluir_{pedido}", clear_on_submit=True, border=False):
            x1, x2 = st.columns([1, 2])
            sai = x1.selectbox("Transportadora", list(transportadoras_na_cotacao), index=None, placeholder="escolha")
            motivo = x2.text_input("Motivo", placeholder="ex.: não atende a cidade, pedi por engano")
            if st.form_submit_button("Excluir da cotação"):
                try:
                    if not sai:
                        raise ValueError("Escolha a transportadora.")
                    with registro.conectar() as conn:
                        registro.excluir_transportadora(conn, pedido, sai, motivo)
                    st.session_state["cot_msg"] = f"Pedido {pedido}: {sai} excluída da cotação ({motivo.strip()})."
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
        # 27/11 (usuário): cotação registrada com o número de pedido errado
        st.markdown("**Número do pedido errado?**")
        with st.form(f"form_pedido_{pedido}", border=False, enter_to_submit=False):
            n1, n2 = st.columns([1, 2])
            novo_ped = n1.text_input("Pedido certo", max_chars=10, placeholder="ex.: 402870")
            motivo_ped = n2.text_input("Motivo (opcional)", placeholder="ex.: digitei o número errado")
            if st.form_submit_button("Trocar o número do pedido"):
                try:
                    with registro.conectar() as conn:
                        ja_foi = registro.trocar_pedido(conn, pedido, novo_ped, motivo_ped, _quem_usa())
                    st.session_state["cot_msg"] = (
                        f"Cotação passou do pedido {pedido} para o {novo_ped.strip()} (respostas, custos e histórico)."
                        + (" Ela já tinha ido para a planilha: corrija o Pedido lá também." if ja_foi else ""))
                    st.session_state["cot_busca_proxima"] = novo_ped.strip()   # a busca abre pelo número novo
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
        with registro.conectar() as conn:
            fora = registro.excluidas(conn, pedido)
        if fora:
            st.caption("Excluídas: " + "; ".join(
                f"{x['transportadora']} em {x['excluida_em'][:16].replace('T', ' ')} ({x['motivo_exclusao']})"
                for x in fora) + ". Para voltar, inclua de novo em \"Incluir transportadora\".")
        if hist:
            st.caption("Alterações anteriores: " + "; ".join(
                f"{h['editado_em'][:16].replace('T', ' ')} {h['campo']} {h['antes'] or '—'} → {h['depois'] or '—'}"
                for h in hist[:5]))


def custos_adicionais(pedido, transportadoras):
    """24/11 (usuário): taxas que a transportadora passa depois (agendamento, TDE, reentrega...)."""
    with registro.conectar() as conn:
        lista = registro.custos(conn, pedido)
    total = sum(c["valor"] for c in lista)
    with st.popover(f"💲 Custos adicionais" + (f" ({brl(total)})" if lista else "")):
        if lista:
            st.dataframe(pd.DataFrame(lista)[["lancado_em", "transportadora", "descricao", "valor"]], hide_index=True,
                         width="stretch", column_config={
                             "lancado_em": st.column_config.TextColumn("Lançado em"),
                             "transportadora": "Transportadora", "descricao": "Descrição",
                             "valor": st.column_config.NumberColumn("Valor", format="R$ %.2f")})
            st.caption(f"Total de custos adicionais: **{brl(total)}**. Não muda a resposta da cotação nem a planilha "
                       "sozinho.")
        if not pode_gravar:
            return
        with st.form(f"form_custo_{pedido}", clear_on_submit=True, border=False):
            c1, c2 = st.columns([2, 1])
            descricao = c1.text_input("O que é", placeholder="ex.: taxa de agendamento, TDE, reentrega")
            valor = c2.number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f")
            quem = st.selectbox("Transportadora", [""] + list(transportadoras),
                                help="Quem cobrou (pode deixar vazio).")
            if st.form_submit_button("Lançar custo", type="primary"):
                try:
                    with registro.conectar() as conn:
                        registro.lancar_custo(conn, pedido, descricao, valor, quem, _quem_usa())
                    st.session_state["cot_msg"] = f"Pedido {pedido}: custo adicional de {brl(valor)} lançado."
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
        if lista:
            a1, a2 = st.columns([3, 1], vertical_alignment="bottom")
            anular = a1.selectbox("Lançou errado? Anular", [None] + [c["id"] for c in lista], key=f"anular_{pedido}",
                                  format_func=lambda i: "escolha" if i is None else next(
                                      f"{c['descricao']} · {brl(c['valor'])}" for c in lista if c["id"] == i))
            if anular and a2.button("Anular", key=f"btn_anular_{pedido}"):
                with registro.conectar() as conn:
                    registro.anular_custo(conn, anular, "anulado na página Cotações em aberto")
                st.session_state["cot_msg"] = f"Pedido {pedido}: custo anulado (fica no histórico)."
                st.rerun()


def _quem_usa():
    try:
        from utils.portal import usuario
        return (usuario() or {}).get("login", "") or "este computador"
    except Exception:
        return ""


@st.fragment       # 13/11 (velocidade): mexer numa cotação não refaz a página inteira
def juntar_pedidos(pedido, juntos):
    """01/12 (usuário: "juntar duas cotações: a do 406260 com o pedido 409984, entregues juntos, valor proporcional
    à nota"). O pedido juntado sai das listas e, na planilha, o frete desta cotação é dividido pelo valor das NFs."""
    if juntos:
        st.info(f"🔗 Entregue junto com o(s) pedido(s) {', '.join(map(str, juntos))}: na planilha de fretes, o frete "
                "desta cotação é dividido entre as NFs pelo valor de cada nota (quando todas tiverem NF).")
    if not pode_gravar:
        return
    with st.popover("🔗 Juntar outro pedido a esta cotação (entregue junto)"):
        st.caption("O outro pedido sai das listas de cotação (não espera mais resposta). Na planilha de fretes, o "
                   "frete escolhido aqui é dividido entre as NFs dos pedidos pelo valor de cada nota.")
        outro = st.text_input("Número do outro pedido", key=f"jun_{pedido}", max_chars=10, placeholder="ex.: 409984")
        motivo = st.text_input("Motivo (opcional)", key=f"jun_mot_{pedido}", placeholder="ex.: mesmo cliente, mesma entrega")
        if st.button("Juntar", key=f"jun_btn_{pedido}", type="primary", disabled=not outro.strip().isdigit()):
            try:
                with registro.conectar() as conn:
                    registro.juntar_cotacao(conn, pedido, int(outro.strip()), motivo, _quem_usa())
                st.session_state["cot_msg"] = f"Pedido {outro.strip()} juntado à cotação do pedido {pedido}."
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
        if juntos:
            st.divider()
            tirar = st.selectbox("Juntou errado? Separar o pedido", [None] + juntos, key=f"jun_des_{pedido}")
            if tirar and st.button("Separar", key=f"jun_des_btn_{pedido}"):
                with registro.conectar() as conn:
                    registro.desfazer_juntada(conn, tirar)
                st.session_state["cot_msg"] = f"Pedido {tirar} separado da cotação do pedido {pedido}."
                st.rerun()


def _lembrar_aberta(pedido):
    st.session_state[f"cot_aberta_{pedido}"] = bool(st.session_state.get(f"exp_cot_{pedido}"))


def editor(cot, aberto):
    pedido = cot["pedido"]
    cliente = NOMES.get(int(pedido)) or "cliente ?"
    titulo = ("⏰ " if int(pedido) in _atrasados else "") + (f"Pedido {pedido} · {cliente} · {cot['cidade'] or ''}/{cot['uf'] or ''} · {cot['volumes'] or '?'} vol · "
              f"{cot['responderam'] or 0} de {cot['pedidas']} responderam")
    juntos = sorted(p_ for p_, pr in JUNTAS.items() if pr == int(pedido))
    if juntos:
        titulo += " · 🔗 junto: " + ", ".join(map(str, juntos))
    # 10/12 (usuário: "clico em Ler resposta e o formulário fecha, tenho que subir e abrir de novo"): sem chave, o
    # expander só lembra que estava aberto no navegador, e qualquer coisa que aparece acima dele (a mensagem verde
    # de "salvo", um aviso) faz o Streamlit redesenhá-lo fechado. Com chave e on_change="rerun", quem guarda
    # aberto/fechado é o servidor (session_state). E o conteúdo de quem está fechado nem roda (página mais leve).
    # O título muda quando uma resposta é salva ("1 de 3" -> "2 de 3 responderam") e o Streamlit trata como caixa
    # nova (volta ao `expanded`): por isso aberto/fechado também fica em cot_aberta_<pedido>.
    lembrar = f"cot_aberta_{pedido}"
    caixa = st.expander(titulo, expanded=aberto or st.session_state.get(lembrar, False), key=f"exp_cot_{pedido}",
                        on_change=_lembrar_aberta, args=(pedido,))
    with caixa:
        if not caixa.open:
            return
        juntar_pedidos(pedido, juntos)
        with registro.conectar() as conn:
            props = registro.propostas(conn, pedido)
        lembrete_descontos([p["transportadora"] for p in props])
        custos_adicionais(pedido, [p["transportadora"] for p in props])
        if pode_gravar:
            editar_dados(pedido, [p["transportadora"] for p in props])
            # 17/11 (usuário): quem já respondeu sai da lista (corrigir: pela tabela abaixo)
            faltam = [p["transportadora"] for p in props if p["situacao"] == registro.AGUARDANDO]
            if faltam:
                colar_resposta(pedido, faltam)
            else:
                st.caption("Todas as transportadoras já têm resposta anotada. Para corrigir, use a tabela.")
        df = pd.DataFrame(props)[["transportadora", "situacao", "valor", "prazo"]]
        tabela = st.form(f"form_ed_{pedido}", border=False)   # digitar na tabela não roda nada até Salvar
        editado = tabela.data_editor(
            df, key=f"ed_{pedido}", hide_index=True, width="stretch", disabled=not pode_gravar,
            column_config={
                "transportadora": st.column_config.TextColumn("Transportadora", disabled=True),
                "situacao": st.column_config.SelectboxColumn("Situação", options=list(registro.SITUACOES),
                                                             required=True),
                "valor": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, format="%.2f"),
                "prazo": st.column_config.NumberColumn("Prazo (dias)", min_value=0, step=1, format="%d"),
            },
        )
        tabela.caption("Preencheu valor e prazo? A situação vira \"respondeu\" sozinha ao salvar.")
        salvar = tabela.form_submit_button("Salvar", type="primary", disabled=not pode_gravar)
        if pode_gravar:
            with st.popover("Cancelar esta cotação"):
                st.caption("Para cotação que não vai continuar: sai da lista e não vai para o "
                           "historico_cotacoes. Nada é apagado; dá para reabrir.")
                motivo = st.text_input("Motivo (opcional)", key=f"mot_{pedido}")
                if st.button("Confirmar cancelamento", key=f"canc_{pedido}"):
                    with registro.conectar() as conn:
                        registro.cancelar_cotacao(conn, pedido, motivo)
                    st.session_state["cot_msg"] = f"Pedido {pedido}: cotação cancelada."
                    st.rerun()
        if pode_gravar and salvar:
            try:
                with registro.conectar() as conn:
                    for r in editado.itertuples():
                        situacao = r.situacao
                        if pd.notna(r.valor) and pd.notna(r.prazo) and situacao == registro.AGUARDANDO:
                            situacao = registro.RESPONDEU      # menos um clique: valor + prazo = respondeu
                        registro.anotar(conn, pedido, r.transportadora, situacao,
                                        None if pd.isna(r.valor) else r.valor,
                                        None if pd.isna(r.prazo) else r.prazo)
                st.session_state["cot_msg"] = f"Pedido {pedido}: respostas salvas."
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))


# 23/11 (usuário): abrir qualquer cotação pelo número (as respondidas abaixo mostram só as 30 mais novas)
# 24/11: a Consulta de pedido (faturamento) abre esta página já com o pedido (?pedido=396124)
if st.session_state.get("cot_busca_proxima"):          # 27/11: depois de trocar o número do pedido
    st.session_state["cot_busca"] = st.session_state.pop("cot_busca_proxima")
if "cot_busca" not in st.session_state and str(st.query_params.get("pedido", "")).isdigit():
    st.session_state["cot_busca"] = str(st.query_params["pedido"])
busca = st.text_input("Abrir cotação pelo número do pedido ou da NF", placeholder="ex.: 396124 ou 281491",
                      key="cot_busca",
                      help="26/11: também pela NF (o sistema acha o pedido dela), por exemplo para corrigir um valor "
                           "digitado errado.")
aberta = None


def corrigir_valor(cot):
    """26/11 (usuário, item 13): corrigir o valor do frete digitado errado, com motivo e histórico."""
    with registro.conectar() as conn:
        resp = [p_ for p_ in registro.propostas(conn, cot["pedido"]) if p_["situacao"] == registro.RESPONDEU]
        gravada = registro.ja_gravada(conn, cot["pedido"])
        hist = [e for e in registro.edicoes(conn, cot["pedido"]) if e["campo"].startswith(("valor ", "prazo "))]
    with st.expander(f"✏️ Corrigir o valor do frete (pedido {cot['pedido']})", expanded=True,
                     key=f"exp_corr_{cot['pedido']}", on_change="rerun"):
        if not resp:
            st.caption("Nenhuma transportadora respondeu com valor ainda: anote a resposta na cotação.")
            return
        with st.form(f"corr_{cot['pedido']}", enter_to_submit=False):
            nomes = [p_["transportadora"] for p_ in resp]
            atual = {p_["transportadora"]: p_ for p_ in resp}
            t = st.selectbox("Transportadora", nomes, format_func=lambda n: f"{n} (hoje {brl(atual[n]['valor'])}, "
                                                                           f"{atual[n]['prazo']} dia(s))")
            c1, c2 = st.columns(2)
            novo = c1.number_input("Valor certo (R$)", min_value=0.0, step=10.0, format="%.2f", value=None)
            prazo = c2.number_input("Prazo certo (dias, opcional)", min_value=0, step=1, value=None)
            motivo = st.text_input("Motivo", placeholder="ex.: digitei 1.850 no lugar de 185,00")
            if st.form_submit_button("Salvar a correção", type="primary", disabled=not pode_gravar):
                try:
                    with registro.conectar() as conn:
                        mudou = registro.corrigir_valor(conn, cot["pedido"], t, novo, prazo, motivo, _quem_usa())
                    if mudou:
                        st.session_state["cot_msg"] = (
                            f"Pedido {cot['pedido']}, {t}: " + "; ".join(
                                f"{c.split()[0]} {a} -> {d}" for c, (a, d) in mudou.items()) + ".")
                        st.rerun()
                    st.info("Nada mudou: o valor é o mesmo.")
                except ValueError as erro:
                    st.error(str(erro))
        if gravada:
            st.warning("Esta cotação já foi gravada na planilha FRETES MENSAIS. A correção vale no sistema (indicadores, "
                       "próximas prévias); na planilha, o VALOR DO FRETE da aba Fretes e o historico_cotacoes "
                       "precisam ser corrigidos à mão (o sistema só escreve em célula vazia).")
        if hist:
            st.caption("Correções anteriores: " + " · ".join(
                f"{e['editado_em'][:16].replace('T', ' ')}: {e['campo']} {e['antes']} -> {e['depois']}" for e in hist))


if busca.strip():
    aberta = next((c for c in todas if str(c["pedido"]) == busca.strip()), None)
    if aberta is None and busca.strip().isdigit() and int(busca.strip()) in JUNTAS:   # 01/12: pedido juntado
        _pr = JUNTAS[int(busca.strip())]
        aberta = next((c for c in todas if int(c["pedido"]) == _pr), None)
        st.caption(f"O pedido {busca.strip()} está junto à cotação do pedido {_pr}.")
    if aberta is None and busca.strip().isdigit():          # 26/11: talvez seja o número da NF
        try:
            from cotacao import atualizador as _atu_nf
            with _atu_nf.conectar_faturamento() as _cf, registro.conectar() as _cc:
                _ped, _origem = _atu_nf.pedido_da_nf(_cf, _cc, int(busca.strip()))
        except Exception:      # banco do faturamento fora: só a busca pelo pedido
            _ped, _origem = None, None
        if _ped is not None:
            aberta = next((c for c in todas if int(c["pedido"]) == JUNTAS.get(int(_ped), int(_ped))), None)
            st.caption(f"NF {busca.strip()} = pedido {_ped} ({_origem})."
                       + ("" if aberta else " Esse pedido não tem cotação registrada."))
    if aberta:
        editor(aberta, aberto=True)
        corrigir_valor(aberta)
    elif any(str(c["pedido"]) == busca.strip() for c in canceladas):
        st.info(f"A cotação do pedido {busca.strip()} está cancelada: reabra em \"Canceladas\" para editar.")
    else:
        st.warning(f"Nenhuma cotação registrada para o pedido {busca.strip()}.")

# 24/11 (usuário): cotações já finalizadas cujo pedido ainda não foi faturado, para não esquecer nada
@st.cache_data(ttl=120, show_spinner="Procurando as NFs dos pedidos cotados...")
def _pedidos_com_nf(desde):
    from cotacao import atualizador
    with atualizador.conectar_faturamento() as conn_fat, registro.conectar() as conn_cot:
        return atualizador.pedidos_com_nf(conn_fat, conn_cot, desde)


def _lembrar_semnf(pedido):
    st.session_state[f"semnf_aberta_{pedido}"] = bool(st.session_state.get(f"exp_semnf_{pedido}"))


def _escolha(pedido, resp, escolhida):
    """15/12 (usuário): marcar a transportadora escolhida antes da NF; o Faturar mostra. A planilha de fretes continua
    usando a transportadora da NF (XML/CC-e)."""
    if not pode_gravar:
        if escolhida:
            st.caption(f"Escolhida: **{escolhida}**.")
        return
    nomes = [p["transportadora"] for p in resp]
    c1, c2, c3 = st.columns([2, 1.3, 1.3], vertical_alignment="bottom")
    quem = c1.selectbox("Transportadora escolhida", nomes, key=f"esc_{pedido}",
                        index=nomes.index(escolhida) if escolhida in nomes else 0,
                        format_func=lambda n: next(f"{n} · {brl(p['valor'])} · {p['prazo']} dias"
                                                   for p in resp if p["transportadora"] == n))
    if c2.button("✅ Escolher", key=f"esc_ok_{pedido}", type="primary", disabled=quem == escolhida,
                 help="Marca esta transportadora como a escolhida para o pedido", width="stretch"):
        with registro.conectar() as conn:
            registro.escolher(conn, pedido, quem)
        st.session_state["cot_msg"] = f"Pedido {pedido}: {quem} marcada como escolhida."
        st.rerun()
    if escolhida and c3.button("↩️ Desmarcar", key=f"esc_des_{pedido}", width="stretch"):
        with registro.conectar() as conn:
            registro.desfazer_escolha(conn, pedido)
        st.session_state["cot_msg"] = f"Pedido {pedido}: escolha desmarcada ({escolhida})."
        st.rerun()
    st.caption("Aparece no Faturar, na coluna Cotação. Na planilha de fretes vale a transportadora que sair na NF.")


if respondidas:
    from cotacao import atualizador as _atu
    try:
        desde = min(c["criada_em"][:10] for c in respondidas)
        sem_nf = _atu.cotacoes_sem_nf(respondidas, _pedidos_com_nf(desde))
    except Exception as erro:   # banco do faturamento fora do ar: não derruba a página
        sem_nf = None
        st.warning(f"Não consegui conferir as NFs dos pedidos cotados ({type(erro).__name__}).")
    if sem_nf is not None:
        st.subheader(f"Cotadas e ainda sem NF ({len(sem_nf)})")
        if sem_nf.empty:
            st.success("Todas as cotações finalizadas já têm NF.")
        else:
            # 24/11 (usuário): uma linha que abre, igual às cotações abaixo, só com transportadora, valor e prazo
            vols = {int(c["pedido"]): c.get("volumes") for c in respondidas}
            escolhidas = {int(c["pedido"]): c.get("escolhida") for c in respondidas}     # 15/12
            with registro.conectar() as _c:
                _extras = registro.total_custos(_c)
                _todas = {int(r.pedido): registro.propostas(_c, int(r.pedido)) for r in sem_nf.itertuples()}
            for r in sem_nf.itertuples():
                ped = int(r.pedido)
                escolhida = escolhidas.get(ped)
                titulo = (("✅ " if escolhida else "") + f"Pedido {ped} · {NOMES.get(ped) or 'cliente ?'} · "
                          f"{r.cidade or ''}/{r.uf or ''} · "
                          f"{vols.get(ped) or '?'} vol · cotada em {r.cotada_em:%d/%m} ({r.dias} dia(s)) · "
                          + (f"escolhida: {escolhida}" if escolhida else f"{r.responderam} de {r.pedidas} responderam"))
                _jj = sorted(p_ for p_, pr in JUNTAS.items() if pr == ped)      # 01/12: pedidos juntos
                if _jj:
                    titulo += " · 🔗 junto: " + ", ".join(map(str, _jj))
                # 15/12: com chave (como as cotações de baixo), escolher não fecha a caixa
                _lembrar = f"semnf_aberta_{ped}"
                _caixa = st.expander(titulo, expanded=st.session_state.get(_lembrar, False), key=f"exp_semnf_{ped}",
                                     on_change=_lembrar_semnf, args=(ped,))
                with _caixa:
                    if not _caixa.open:
                        continue
                    resp = sorted([p for p in _todas[ped] if p["situacao"] == registro.RESPONDEU],
                                  key=lambda p: p["valor"])
                    if resp:
                        st.dataframe(pd.DataFrame([{"Escolhida": "✅" if p["transportadora"] == escolhida else "",
                                                    "Transportadora": p["transportadora"], "Valor": p["valor"],
                                                    "Prazo (dias)": p["prazo"]} for p in resp]),
                                     hide_index=True, width="content", column_config={
                                         "Valor": st.column_config.NumberColumn(format="R$ %.2f"),
                                         "Prazo (dias)": st.column_config.NumberColumn(format="%d")})
                        if _extras.get(ped):
                            st.caption(f"+ {brl(_extras[ped])} de custos adicionais lançados nesta cotação.")
                        _escolha(ped, resp, escolhida)
                    else:
                        st.caption("Nenhuma transportadora respondeu com valor e prazo.")
            st.caption("Ninguém mais está aguardando resposta, mas o pedido ainda não tem NF (pela regra CNPJ + valor, "
                       "pelos itens, digitado na prévia ou marcado como faturado na Separação de pedidos). Fature, "
                       "cancele a cotação ou abra pelo número acima para conferir.")

# 25/11 (item 4 da lista de recomendações): quem não respondeu em 2 h fica destacado, com a mensagem de cobrança
if atrasadas:
    _por_transp = {}
    for _r in atrasadas:
        _por_transp.setdefault(_r["transportadora"], []).append(_r)
    st.warning(f"⏰ {len(atrasadas)} pedido(s) de cotação sem resposta há {registro.HORAS_SEM_RESPOSTA} h ou mais, "
               f"em {len(_por_transp)} transportadora(s): " + ", ".join(
                   f"{t} ({len(v)})" for t, v in _por_transp.items()) + ".")
    with st.expander("Cobrar quem não respondeu (mensagem pronta para copiar)", expanded=False):
        st.caption("Uma mensagem por transportadora, com todos os pedidos dela. Copie pelo ícone no canto do quadro e "
                   "mande no WhatsApp. Respondeu? Anote a resposta na cotação abaixo e ela sai daqui.")
        for _t, _lista in _por_transp.items():
            _mais = max(r["horas"] for r in _lista)
            st.markdown(f"**{_t}** · {len(_lista)} pedido(s) · esperando há até {str(_mais).replace('.', ',')} h")
            st.code(registro.mensagem_cobranca(_t, _lista), language=None)
st.subheader(f"Aguardando resposta ({len(aguardando)})")
if not aguardando:
    st.success("Nenhuma cotação aguardando resposta.")
for cot in aguardando:
    if cot is not aberta:
        editor(cot, aberto=False)   # 17/11 (usuário): tudo abre fechado; clique para ver

st.subheader(f"Respondidas ({len(respondidas)})")
st.caption("A escolhida sai da NF quando o pedido for faturado. Dá para corrigir uma resposta aqui.")
for cot in respondidas[:30]:
    if cot is not aberta:
        editor(cot, aberto=False)

if canceladas:
    with st.expander(f"Canceladas ({len(canceladas)})", key="exp_cot_canceladas", on_change="rerun"):
        for c in canceladas[:50]:
            col1, col2 = st.columns([4, 1])
            col1.write(f"Pedido {c['pedido']} · {NOMES.get(int(c['pedido'])) or 'cliente ?'} · "
                       f"{c['cidade'] or ''}/{c['uf'] or ''} · cancelada em {c['cancelada_em'][:10]}"
                       + (f" · {c['motivo_cancelamento']}" if c["motivo_cancelamento"] else ""))
            if pode_gravar and col2.button("Reabrir", key=f"reab_{c['pedido']}"):
                with registro.conectar() as conn:
                    registro.reabrir_cotacao(conn, c["pedido"])
                st.rerun()

with st.expander("Taxa de resposta por transportadora"):
    with registro.conectar() as conn:
        taxa = pd.DataFrame(registro.taxa_de_resposta(conn))
    if taxa.empty:
        st.caption("Sem cotações registradas.")
    else:
        st.dataframe(taxa.drop(columns=["escolhida"], errors="ignore").rename(columns={
            "transportadora": "Transportadora", "pedidas": "Pedidas", "respondeu": "Respondeu",
            "nao_respondeu": "Não respondeu", "nao_cotei": "Não cotei"}), hide_index=True, width="stretch")
