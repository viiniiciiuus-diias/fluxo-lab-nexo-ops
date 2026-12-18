"""Tela: agenda de entrega dos clientes que exigem agendamento (17/11).

Primeiro cliente: Bazar Estrela. A logística atualiza de qualquer PC com
a permissão de portal "agendar_entregas"; neste computador, quem pode alterar
dados também. Cada alteração vira uma linha de histórico (nada é apagado).
"""
import sys
from datetime import date, timedelta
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

from cotacao import agendamentos, atualizador, email_agendamento  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.portal import login_ligado, pode, usuario  # noqa: E402

st.set_page_config(page_title="Agendamentos", page_icon="📅", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Agendamentos de entrega")
st.caption("Clientes que exigem agendamento: " + ", ".join(sorted(set(agendamentos.CLIENTES.values())))
           + " (todas as lojas). Ao salvar uma data, a situação \"A agendar\" vira \"Agendado\" sozinha. "
             "Atualize a situação, a data e a hora combinadas, o protocolo/senha "
             "do agendamento e a OC do cliente (já vem do XML da nota ou do PDF do pedido; o que for "
             "digitado vale mais). Cada alteração fica no histórico.")

pode_editar = pode("agendar_entregas") or esta_maquina()
quem = (usuario() or {}).get("login", "") if login_ligado() else "esta máquina"
if not pode_editar:
    st.info("Seu perfil só consulta. Para atualizar, peça a permissão \"Agendar entregas\" ao administrador.")

if st.session_state.get("ag_msg"):
    st.success(st.session_state.pop("ag_msg"))

EDITAVEIS = ["SITUACAO", "DATA_AGENDADA", "HORA", "PROTOCOLO", "OC", "OBSERVACAO"]
CONFIG_AGENDA = {
    "SITUACAO": st.column_config.SelectboxColumn("Situação", options=agendamentos.SITUACOES, required=True),
    "DATA_AGENDADA": st.column_config.DateColumn("Data agendada", format="DD/MM/YYYY"),
    "HORA": st.column_config.TextColumn("Hora", max_chars=5, help="Ex.: 09:30"),
    "PROTOCOLO": st.column_config.TextColumn("Protocolo / senha", max_chars=40),
    "OC": st.column_config.TextColumn("OC do cliente", max_chars=60,
                                      help="Ordem de compra do cliente. Vem do XML da NF ou do PDF do pedido."),
    "OBSERVACAO": st.column_config.TextColumn("Observação", max_chars=200, width="medium"),
    "ATUALIZADO": st.column_config.TextColumn("Última alteração", disabled=True),
}


def _igual(a, b):
    vazio_a = a is None or a is pd.NaT or (isinstance(a, float) and pd.isna(a)) or a == ""
    vazio_b = b is None or b is pd.NaT or (isinstance(b, float) and pd.isna(b)) or b == ""
    if vazio_a or vazio_b:
        return vazio_a and vazio_b
    if isinstance(a, (date, pd.Timestamp)) or isinstance(b, (date, pd.Timestamp)):
        try:                     # a tabela devolve date; o original é Timestamp: compara só o dia
            return pd.Timestamp(a).date() == pd.Timestamp(b).date()
        except (TypeError, ValueError):
            return False
    return str(a).strip() == str(b).strip()


def gravar(original, editado, chave, funcao, rotulo):
    """Grava só as linhas que a pessoa mudou (as outras não ganham histórico)."""
    gravadas, erros = 0, []
    antes = original.set_index(chave)
    with agendamentos.conectar() as cc:
        for r in editado.itertuples(index=False):
            numero = getattr(r, chave)
            velho = antes.loc[numero]
            if all(_igual(velho[c], getattr(r, c)) for c in EDITAVEIS):
                continue
            try:
                if funcao(cc, numero, r.SITUACAO, r.DATA_AGENDADA, r.HORA, r.PROTOCOLO, r.OBSERVACAO, quem,
                          oc=r.OC):
                    gravadas += 1
            except ValueError as erro:
                erros.append(str(erro))
    for e in erros:
        st.error(e)
    if not erros:
        st.session_state["ag_msg"] = f"{gravadas} {rotulo} atualizado(s)." if gravadas else "Nada mudou."
        st.session_state["ag_tabela_n"] = st.session_state.get("ag_tabela_n", 0) + 1   # tabelas novas, sem edição velha
        st.rerun()


def chave_editor(nome, numeros):
    """07/12 (defeito real): o st.data_editor guarda as edições pela POSIÇÃO da linha. Depois de salvar, a lista é
    reordenada (data agendada) e a edição antiga caía no pedido que passou a ocupar aquela posição: a OC e a data da loja
    Lapa (900994) foram gravadas nos pedidos 900991 e 900968. A chave muda a cada gravação e sempre que a ordem das
    linhas muda: edição de uma tabela antiga é descartada, nunca aplicada a outra linha."""
    import hashlib
    ordem = hashlib.sha1(",".join(str(int(n)) for n in numeros).encode()).hexdigest()[:10]
    return f"{nome}_{st.session_state.get('ag_tabela_n', 0)}_{ordem}"


# 26/11 (usuário): achar o pedido (ou a NF) digitando o número, sem procurar nas tabelas
busca = st.text_input("Procurar pelo número do pedido ou da NF", key="ag_busca", max_chars=12,
                      placeholder="Ex.: 402870 ou 281491",
                      help="Mostra só esse pedido/NF nas duas tabelas (as notas de qualquer data e também as entregues). "
                           "Apague o número para ver tudo de novo.").strip()
NUM_BUSCA = int(busca) if busca.isdigit() else None
if busca and NUM_BUSCA is None:
    st.warning("Digite só o número do pedido ou da NF.")

# 25/11 (item 10): NF emitida há 1+ dia útil ainda sem data combinada
from utils import avisos as avisos_lateral  # noqa: E402
from utils.avisos import nfs_sem_agendamento  # noqa: E402
with agendamentos.conectar() as cc:
    sem_data = nfs_sem_agendamento(cc)
if not sem_data.empty:
    st.warning(f"**NF sem agendamento** ({agendamentos.DIAS_SEM_AGENDAMENTO}+ dia útil desde a emissão, ainda "
               "\"A agendar\" ou \"Reagendar\"): "
               + ", ".join(f"NF {r.NF} ({r.CLIENTE.split()[0]} {r.BAIRRO or r.CIDADE}, {r.DIAS} dia(s))" for r in sem_data.itertuples())
               + ". Combine a entrega e salve a data na tabela \"Notas emitidas\".")

# 15/12 (usuário): "estou deixando de enviar e não pode". Toda NF nova da Bazar Estrela fica aqui (e no menu lateral dos
# dois painéis) até alguém marcar o e-mail como enviado. O sistema não envia nada.
pode_email = esta_maquina() or pode("email_agendamento")
with atualizador.conectar_faturamento() as cf, agendamentos.conectar() as cc:
    _af = agendamentos.lista(cc, cf, desde=agendamentos.INICIO_AVISO_EMAIL, clientes=agendamentos.CLIENTES_EMAIL)
    sem_email = agendamentos.emails_pendentes(cc, _af)
if not sem_email.empty:
    st.error(f"✉️ **E-mail não enviado: {len(sem_email)} NF(s) da Bazar Estrela.** "
             + ", ".join(f"NF {r.NF} ({r.BAIRRO or r.CIDADE})" for r in sem_email.itertuples())
             + ". Monte o e-mail em \"✉️ Rascunho do e-mail\" (no fim da página) e marque como enviado. "
               "O aviso só sai quando alguém marcar.")
    if pode_email:
        with st.expander("✅ Marcar e-mail como enviado", key="exp_ag_email_marcar", on_change="rerun"):
            rot_email = {r.NF: f"NF {r.NF} · {r.BAIRRO or r.CIDADE} · emitida {r.EMISSAO:%d/%m}"
                         for r in sem_email.itertuples()}
            marcar = st.multiselect("NFs com o e-mail já enviado", list(sem_email["NF"]),
                                    format_func=lambda n: rot_email[n], key="ag_email_marcar_sel")
            if st.button("✅ Marcar como enviado", key="ag_email_marcar_btn", type="primary", disabled=not marcar):
                with agendamentos.conectar() as cc:
                    n_env = agendamentos.marcar_email(cc, marcar, True, quem)
                st.session_state.pop("ag_email_marcar_sel", None)
                st.session_state["ag_msg"] = f"E-mail marcado como enviado em {n_env} NF(s)."
                avisos_lateral.contar.clear()     # aviso do menu lateral recalcula já
                st.rerun()

# 17/11 (usuário): a Bazar Estrela agenda ANTES da NF. O agendamento é feito no pedido e a NF,
# quando sair, herda o do pedido (até ter um próprio).
with atualizador.conectar_faturamento() as cf, agendamentos.conectar() as cc:
    abertos = agendamentos.pedidos_sem_nf(cc, cf)
if NUM_BUSCA is not None:
    abertos = abertos[abertos["PEDIDO"] == NUM_BUSCA]
st.subheader(f"Pedidos ainda sem nota ({len(abertos)})")
st.caption("Pedidos baixados (PDF do cliente na pasta PEDIDOS) ou liberados na Fila (\"Pedido BE liberado\") nos últimos "
           f"{agendamentos.DIAS_PEDIDO_ABERTO} dias que ainda não têm NF. Agende aqui: a data agendada diz "
           "quando faturar. Quando a NF sair, ela já vem com este agendamento e o pedido sai desta lista.")
if abertos.empty:
    st.caption(f"O pedido {NUM_BUSCA} não está entre os pedidos sem nota (veja as notas emitidas abaixo)."
               if NUM_BUSCA is not None else "Nenhum pedido aguardando nota.")
else:
    abertos = abertos.sort_values(["DATA_AGENDADA", "PEDIDO"], na_position="last").reset_index(drop=True)
    hoje_ts = pd.Timestamp(date.today())
    faturar = abertos[(abertos["DATA_AGENDADA"].notna()) & (abertos["DATA_AGENDADA"] <= hoje_ts + pd.Timedelta(days=1))
                      & (abertos["SITUACAO"] != agendamentos.ENTREGUE)]
    if not faturar.empty:
        st.warning("Entrega agendada para hoje ou amanhã e ainda sem nota: pedido "
                   + ", ".join(f"{int(r.PEDIDO)} ({r.DATA_AGENDADA:%d/%m})" for r in faturar.itertuples()) + ".")
    with st.form("agenda_pedidos"):
        ed_ped = st.data_editor(
            abertos, hide_index=True, width="stretch", key=chave_editor("ag_ped_editor", abertos["PEDIDO"]),
            disabled=not pode_editar,
            # 26/11 (usuário): a data agendada logo depois da data do pedido e, em seguida, a situação
            column_order=["PEDIDO", "DATA_PEDIDO", "DATA_AGENDADA", "SITUACAO", "CLIENTE", "CIDADE", "BAIRRO",
                          "LIBERADO_EM", "PDF", "HORA", "PROTOCOLO", "OC", "OBSERVACAO", "ATUALIZADO"],
            column_config={
                "PEDIDO": st.column_config.NumberColumn("Pedido", format="%d", disabled=True),
                "CLIENTE": st.column_config.TextColumn("Cliente", disabled=True),
                "CIDADE": st.column_config.TextColumn("Cidade (loja)", disabled=True),
                "BAIRRO": st.column_config.TextColumn("Bairro (loja)", disabled=True,
                                                      help="Da última NF desta loja (XML)."),
                "DATA_PEDIDO": st.column_config.DateColumn("Data do pedido", format="DD/MM/YYYY", disabled=True),
                "LIBERADO_EM": st.column_config.DateColumn("Liberado na Fila", format="DD/MM/YYYY", disabled=True),
                "PDF": st.column_config.CheckboxColumn("PDF baixado", disabled=True),
                **CONFIG_AGENDA,
            },
        )
        salvar_ped = st.form_submit_button("Salvar agendamento dos pedidos", type="primary",
                                           disabled=not pode_editar)
    if salvar_ped and pode_editar:
        gravar(abertos, ed_ped, "PEDIDO", agendamentos.salvar_pedido, "pedido(s)")

st.subheader("Notas emitidas")
if NUM_BUSCA is not None:
    st.caption(f"Procurando o número {NUM_BUSCA}: as datas e o \"Mostrar\" abaixo não valem enquanto houver número "
               "na busca (aparecem as notas de qualquer data, inclusive as entregues).")
# 24/11 (usuário): mesmo filtro das outras páginas (começa no mês; Hoje e Todos)
from utils.periodo import filtro_periodo  # noqa: E402
desde, ate = filtro_periodo("agendamentos", primeira=date(2026, 1, 1), rotulos=("NFs emitidas de", "até"))
mostrar = st.radio("Mostrar", ["em aberto", "todas"], horizontal=True, help="Em aberto = ainda não entregues.")
with atualizador.conectar_faturamento() as cf, agendamentos.conectar() as cc:
    df = agendamentos.lista(cc, cf, desde=None if NUM_BUSCA is not None else desde,
                            ate=None if NUM_BUSCA is not None else ate)
if NUM_BUSCA is not None:
    df = df[(df["NF"] == NUM_BUSCA) | (df["PEDIDO"] == NUM_BUSCA)]

if df.empty:
    st.success(f"Nenhuma NF com o número {NUM_BUSCA} (NF ou pedido) desses clientes." if NUM_BUSCA is not None
               else "Nenhuma NF desses clientes no período.")
    st.stop()

hoje = pd.Timestamp(date.today())
cont = df["SITUACAO"].value_counts()
k1, k2, k3, k4 = st.columns(4)
k1.metric("A agendar", int(cont.get(agendamentos.A_AGENDAR, 0)))
k2.metric("Reagendar", int(cont.get(agendamentos.REAGENDAR, 0)))
k3.metric("Agendadas para hoje", int(((df["SITUACAO"] == agendamentos.AGENDADO) & (df["DATA_AGENDADA"] == hoje)).sum()))
k4.metric("Entregues", int(cont.get(agendamentos.ENTREGUE, 0)))
atrasadas = df[(df["SITUACAO"] == agendamentos.AGENDADO) & (df["DATA_AGENDADA"] < hoje)]
if not atrasadas.empty:
    st.warning(f"Agendamento com data passada e sem \"Entregue\": NF {', '.join(str(n) for n in atrasadas['NF'])}. "
               "Confira se foi entregue ou se precisa reagendar.")
st.caption("\"do pedido\" na última alteração = o agendamento foi feito no pedido, antes da nota sair. "
           "Mudar aqui grava na NF, e passa a valer o da NF.")

vista = df if mostrar == "todas" or NUM_BUSCA is not None else df[df["SITUACAO"] != agendamentos.ENTREGUE]
vista = vista.reset_index(drop=True)
with st.form("agenda"):
    editado = st.data_editor(
        vista, hide_index=True, width="stretch", key=chave_editor("ag_editor", vista["NF"]),
        disabled=not pode_editar,
        # 26/11 (usuário): data agendada logo depois das datas e, em seguida, a situação
        column_order=["NF", "PEDIDO", "EMISSAO", "DATA_AGENDADA", "SITUACAO", "CLIENTE", "LOJA", "CIDADE", "BAIRRO",
                      "VOLUMES", "TRANSPORTADORA", "SAIU_EM", "HORA", "PROTOCOLO", "OC", "OBSERVACAO", "ATUALIZADO"],
        column_config={
            "NF": st.column_config.NumberColumn("NF", format="%d", disabled=True),
            "PEDIDO": st.column_config.NumberColumn("Pedido", format="%d", disabled=True),
            "EMISSAO": st.column_config.DateColumn("Emissão", format="DD/MM/YYYY", disabled=True),
            "CLIENTE": st.column_config.TextColumn("Cliente", disabled=True),
            "LOJA": st.column_config.TextColumn("Loja", disabled=True, width="medium"),
            "CIDADE": st.column_config.TextColumn("Cidade", disabled=True),
            "BAIRRO": st.column_config.TextColumn("Bairro", disabled=True, help="Do XML da NF (a Bazar Estrela usa o bairro)."),
            "VOLUMES": st.column_config.NumberColumn("Caixas", format="%d", disabled=True),
            "TRANSPORTADORA": st.column_config.TextColumn("Transportadora", disabled=True),
            "SAIU_EM": st.column_config.TextColumn("Saiu (romaneio)", disabled=True),
            **CONFIG_AGENDA,
        },
    )
    salvar = st.form_submit_button("Salvar alterações das notas", type="primary", disabled=not pode_editar)

if salvar and pode_editar:
    gravar(vista, editado, "NF", agendamentos.salvar, "NF(s)")

# 18/11 (usuário): rascunho do e-mail de agendamento, um por NF, com DANFE e XML. O usuário escreve
# no UOL pelo navegador: a tela dá Para, Assunto e Corpo para copiar e junta os anexos numa pasta.
# Nada é enviado pelo sistema.
# 18/11 (tarde, usuário): o perfil Faturamento usa de outro PC. Permissão de portal "email_agendamento":
# o texto aparece e a DANFE e o XML viram botões de download (vão para o PC de quem clica). O botão
# "Juntar numa pasta" continua só neste computador, porque a pasta abre aqui.
if esta_maquina() or pode("email_agendamento"):
    modelos = email_agendamento.carregar_modelos()
    with st.expander("✉️ Rascunho do e-mail de agendamento / envio da NF"):
        # 18/11 (usuário): da agenda, só NFs Agendadas ou Entregues ("A agendar" ainda não tem data).
        com_modelo = df[df["CNPJ"].str[:8].isin(list(modelos))
                        & df["SITUACAO"].isin([agendamentos.AGENDADO, agendamentos.ENTREGUE])]
        # 18/11 (usuário): clientes sem agenda (Colibri: e-mail de envio da NF com a NF dos pallets).
        # As NFs deles vêm do mesmo período, sem depender da situação, e não entram na tabela acima.
        sem_agenda = {raiz: m.get("nome", raiz) for raiz, m in modelos.items() if m.get("agendamento") is False}
        if sem_agenda:
            with atualizador.conectar_faturamento() as cf, agendamentos.conectar() as cc:
                outros = agendamentos.lista(cc, cf, desde=desde, ate=ate, clientes=sem_agenda)
            if not outros.empty:
                outros["SITUACAO"] = "envio da NF"
                com_modelo = pd.concat([com_modelo, outros], ignore_index=True).sort_values("NF", ascending=False)
        if not modelos:
            st.warning("Modelos de e-mail não encontrados (data/modelos/emails_agendamento.json).")
        elif com_modelo.empty:
            st.caption("Nenhuma NF Agendada ou Entregue (ou de cliente com e-mail de envio) no período.")
        else:
            def _local(r):
                return r.BAIRRO or r.CIDADE if r.CNPJ[:8] == "52345678" else r.CIDADE   # Bazar Estrela: bairro
            rotulo = {r.NF: f"NF {r.NF} · {r.CLIENTE} · {_local(r)} · {r.SITUACAO}" for r in com_modelo.itertuples()}
            nf_email = st.selectbox("NF", list(com_modelo["NF"]), format_func=lambda n: rotulo[n],
                                    key="ag_email_nf")
            r = com_modelo[com_modelo["NF"] == nf_email].iloc[0]
            modelo = modelos[r["CNPJ"][:8]]
            oc = r["OC"]
            if modelo.get("agendamento") is False:     # sem tabela para salvar: digita aqui (não é gravado)
                oc = st.text_input("Pedido do cliente (OC)", value=oc or "", key=f"ag_email_oc_{nf_email}",
                                   help="Vem do XML da NF. Corrija aqui se precisar (só para este rascunho).")
            nf_pallet = None
            if modelo.get("pallet"):
                with atualizador.conectar_faturamento() as cf:
                    candidatas = agendamentos.nfs_pallet(cf, r["CNPJ"], r["EMISSAO"])
                if candidatas:
                    datas = dict(candidatas)
                    nf_pallet = st.selectbox(
                        "NF dos pallets", [n for n, _ in candidatas] + [None], key=f"ag_email_pallet_{nf_email}",
                        format_func=lambda n: "sem NF de pallets" if n is None
                        else f"NF {n} · {pd.Timestamp(datas[n]):%d/%m/%Y}",
                        help="Remessa de pallets (CFOP 5920) do mesmo CNPJ, até "
                             f"{agendamentos.DIAS_PALLET} dias antes ou depois da venda. Vem a mais próxima: confira.")
                else:
                    st.info(f"Nenhuma NF de pallets (CFOP 5920) para este CNPJ até {agendamentos.DIAS_PALLET} dias "
                            "da venda.")
            rasc = email_agendamento.montar(
                modelo, nf_email, oc, r["CIDADE"], r["VOLUMES"],
                email_agendamento.especie_da_nf(nf_email), r["DATA_AGENDADA"], r["HORA"],
                bairro=r["BAIRRO"], nf_pallet=nf_pallet)
            if rasc["faltando"]:
                st.warning("Falta " + ", ".join(rasc["faltando"])
                           + (": preencha no campo acima" if modelo.get("agendamento") is False
                              else ": preencha na tabela acima e salve") + " (no texto aparece entre colchetes).")
            st.caption("Para")
            st.code(rasc["para"], language=None, wrap_lines=True)
            if rasc["cc"]:
                st.caption("Cc")
                st.code(rasc["cc"], language=None, wrap_lines=True)
            st.caption("Assunto")
            st.code(rasc["assunto"], language=None, wrap_lines=True)
            st.caption("Corpo")
            st.code(rasc["corpo"], language=None, wrap_lines=True)
            nfs_anexo = [nf_email] + ([nf_pallet] if nf_pallet else [])
            existe_algum = False
            for numero in nfs_anexo:
                anexos = email_agendamento.arquivos_da_nf(numero)
                existe_algum = existe_algum or any(anexos.values())
                st.caption(f"Anexos da NF {numero}: " + " · ".join(
                    f"{tipo} {'✅ ' + arq.name if arq else '❌ não está na TEMP BKP'}" for tipo, arq in anexos.items()))
                b1, b2 = st.columns(2)
                for (tipo, arq), coluna in zip(anexos.items(), (b1, b2)):
                    if arq:
                        try:
                            conteudo = arq.read_bytes()
                        except OSError:
                            conteudo = None
                        if conteudo is not None:
                            coluna.download_button(f"⬇️ Baixar {tipo} ({arq.name})", conteudo, file_name=arq.name,
                                                   key=f"ag_email_baixar_{tipo}_{numero}", width="stretch",
                                                   mime="application/pdf" if arq.suffix.lower() == ".pdf"
                                                   else "application/xml")
            if esta_maquina() and st.button("📎 Juntar DANFE e XML numa pasta e abrir", key="ag_email_anexos",
                                            disabled=not existe_algum):
                import os

                pasta, copiados, faltam = email_agendamento.preparar_anexos(nf_email, outras_nfs=nfs_anexo[1:])
                os.startfile(pasta)                       # abre o Explorer nesta máquina
                st.success(f"{len(copiados)} arquivo(s) em {pasta} (cópia; a TEMP BKP não foi mexida)."
                           + (f" Faltou: {', '.join(faltam)}." if faltam else ""))
            st.caption("No UOL: Novo e-mail → cole Para, Assunto e Corpo (ícone de copiar no canto de cada "
                       "quadro) → anexe a DANFE e o XML baixados (ou arraste da pasta que abriu). "
                       "O sistema não envia nada.")
            # 15/12 (usuário): depois de enviar, marcar aqui tira a NF do aviso "E-mail não enviado"
            if r["CNPJ"][:8] in agendamentos.CLIENTES_EMAIL:
                with agendamentos.conectar() as cc:
                    enviado = agendamentos.emails_enviados(cc).get(int(nf_email))
                if enviado:
                    em = enviado["registrado_em"]
                    st.success(f"✅ E-mail da NF {nf_email} marcado como enviado em {em[8:10]}/{em[5:7]} {em[11:16]}"
                               + (f" por {enviado['registrado_por']}" if enviado["registrado_por"] else "") + ".")
                    if st.button("↩️ Não foi enviado (desfazer)", key=f"ag_email_desfazer_{nf_email}"):
                        with agendamentos.conectar() as cc:
                            agendamentos.marcar_email(cc, [nf_email], False, quem)
                        st.session_state["ag_msg"] = f"NF {nf_email} voltou para \"e-mail não enviado\"."
                        avisos_lateral.contar.clear()
                        st.rerun()
                elif st.button(f"✅ Enviei o e-mail da NF {nf_email}", key=f"ag_email_enviado_{nf_email}",
                               type="primary"):
                    with agendamentos.conectar() as cc:
                        agendamentos.marcar_email(cc, [nf_email], True, quem)
                    st.session_state["ag_msg"] = f"E-mail da NF {nf_email} marcado como enviado."
                    avisos_lateral.contar.clear()
                    st.rerun()

with st.expander("Histórico de um pedido ou de uma NF", key="exp_ag_historico", on_change="rerun"):
    h1, h2 = st.columns(2)
    tipo_h = h1.radio("De", ["NF", "Pedido"], horizontal=True, key="ag_hist_tipo")
    opcoes = list(df["NF"]) if tipo_h == "NF" else sorted(
        set(abertos["PEDIDO"]) | set(df["PEDIDO"].dropna().astype(int)), reverse=True)
    numero_h = h2.selectbox(tipo_h, opcoes, key="ag_hist")
    with agendamentos.conectar() as cc:
        h = agendamentos.historico(cc, numero_h, "nf" if tipo_h == "NF" else "pedido") if numero_h else pd.DataFrame()
    if h.empty:
        st.caption("Sem alterações ainda (A agendar).")
    else:
        st.dataframe(h.rename(columns={"registrado_em": "Quando", "registrado_por": "Quem", "situacao": "Situação",
                                       "data_agendada": "Data", "hora": "Hora", "protocolo": "Protocolo",
                                       "oc": "OC", "observacao": "Observação"}), hide_index=True, width="stretch")
