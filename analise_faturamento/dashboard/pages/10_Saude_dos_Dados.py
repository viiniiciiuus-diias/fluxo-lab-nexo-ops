"""Saúde dos dados: o que entrou hoje, o que falta e o que deu errado."""

import os
import re
import sqlite3
from contextlib import closing
from datetime import date

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import pendencias, saude
from utils.acesso import esta_maquina
from utils.atualizacao import _quando, bloco_atualizar
from utils.auth import require_login
from utils.data_loader import carregar_fretes
from utils.db import get_connection
from utils.operation_pages import moeda
from utils import cnab
from utils.paths import DB_PATH, PROJECT_ROOT, pasta_boletos, pasta_cnab, pasta_temp_bkp
from utils.ui import inject_card_css, metric_card, page_header


st.set_page_config(page_title="Saúde dos dados", page_icon="🩺", layout="wide")

require_login()
inject_card_css()

with st.sidebar:
    bloco_atualizar()

page_header(
    "Saúde dos dados",
    "O que entrou hoje, notas canceladas, erros da importação, buracos na numeração, vendas sem "
    "transportadora e boletos que faltam na pasta.",
    "Análise Faturamento",
)


def conectar():
    """Conexão só de leitura. A página só grava ao marcar/desmarcar número desconsiderado."""
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


# Listas das pastas, CNAB e a conta das pendências ficam em utils/pendencias.py:
# o aviso do menu lateral usa o mesmo cálculo (10/11).
nomes_temp_bkp = pendencias.nomes_temp_bkp
nomes_boletos = pendencias.nomes_boletos
remessas_cnab = pendencias.remessas_cnab

TABELA_NOTAS = {
    "numero": st.column_config.NumberColumn("NF", format="%d"),
    "data": st.column_config.DatetimeColumn("Emissão", format="DD/MM/YYYY HH:mm"),
    "destinatario": "Destinatário",
    "uf_dest": "UF",
    "valor_total": st.column_config.NumberColumn("Valor (vNF)", format="R$ %.2f"),
    "status": "Status",
    "transportadora": "Transportadora",
    "operacoes": "Operações",
}


def tabela(df, colunas, config=None):
    st.dataframe(df[colunas], hide_index=True, width="stretch",
                 column_config={k: v for k, v in (config or TABELA_NOTAS).items() if k in colunas})


# =========================================================
# PERÍODO
# =========================================================

hoje = date.today()
from utils.periodo import filtro_periodo  # noqa: E402   (24/11: mês atual, hoje ou todos)

inicio, fim = filtro_periodo("saude", primeira=date(2026, 1, 1))
if inicio > fim:
    st.warning("A data inicial é depois da final.")
    st.stop()
st.caption("O período vale para canceladas, vendas sem transportadora e boletos. "
           "Notas do dia, erros e buracos não dependem dele.")

# =========================================================
# DADOS
# =========================================================

d = pendencias.carregar(inicio, fim, hoje)
nomes, boletos_pasta, condicoes_sem_boleto = d["nomes"], d["boletos_pasta"], d["condicoes_sem_boleto"]
atualizacao = d["atualizacao"]
emitidas_hoje, importadas_hoje = d["emitidas_hoje"], d["importadas_hoje"]
canceladas = d["canceladas"]
erros_arquivos, execucoes_problema, ignorados = d["erros_arquivos"], d["execucoes_problema"], d["ignorados"]
buracos, desconsiderados, sem_transp = d["buracos"], d["desconsiderados"], d["sem_transp"]
planilha_ok, fora_fretes = d["planilha_ok"], d["fora_fretes"]
boletos, boletos_hoje = d["boletos"], d["boletos_hoje"]
remessas = d["remessas"]

# =========================================================
# CARDS
# =========================================================

ultima = atualizacao["ultima"]
if atualizacao["alerta"]:
    st.warning(atualizacao["alerta"])
if nomes is None:
    st.warning("Não consegui ler a pasta TEMP BKP (rede?). O diagnóstico dos buracos fica sem ela.")
if boletos_pasta is None:
    st.warning("Não consegui ler a pasta de boletos (rede?): os boletos pendentes não são confiáveis agora.")

pendentes = boletos[boletos["situacao"].isin(["sem boleto", "quantidade diferente"])]

linha1 = st.columns(4)
with linha1[0]:
    metric_card("Última atualização",
                _quando(ultima["fim"]).split(" (")[0] if ultima else "nunca",
                f"{ultima['situacao']} · {ultima['acionado_por']}" if ultima else "")
with linha1[1]:
    metric_card("Notas emitidas hoje", len(emitidas_hoje),
                f"{moeda(emitidas_hoje.loc[emitidas_hoje['status'] == 'AUTORIZADA', 'valor_total'].sum())} · "
                f"{importadas_hoje} importada(s) hoje")
with linha1[3]:
    metric_card("Fora da aba Fretes", len(fora_fretes),
                "vendas com transportadora no período" if planilha_ok else "planilha FRETES MENSAIS indisponível")
with linha1[2]:
    metric_card("Erros da importação", len(erros_arquivos) + len(execucoes_problema),
                f"{len(erros_arquivos)} arquivo(s) · {len(execucoes_problema)} execução(ões) em 30 dias")

linha2 = st.columns(4)
with linha2[0]:
    metric_card("Canceladas no período", len(canceladas), moeda(canceladas["valor_total"].sum()))
with linha2[1]:
    metric_card("Buracos na numeração", int(buracos["quantidade"].sum()),
                f"{len(buracos)} faixa(s) · {len(desconsiderados)} desconsiderado(s)")
with linha2[2]:
    metric_card("Vendas sem transportadora", len(sem_transp),
                f"no período · {moeda(sem_transp['valor_total'].sum())}")
with linha2[3]:
    # número grande = total que falta imprimir (hoje + até ontem); o detalhe separa
    sem_hoje = int((boletos_hoje["situacao"] == "sem boleto").sum())
    sem_ontem = int((pendentes["situacao"] == "sem boleto").sum())
    qtd_dif = int((boletos_hoje["situacao"] == "quantidade diferente").sum())         + int((pendentes["situacao"] == "quantidade diferente").sum())
    metric_card("Boletos pendentes", sem_hoje + sem_ontem,
                f"hoje: {sem_hoje} · até ontem: {sem_ontem}"
                + (f" · {qtd_dif} com quantidade diferente" if qtd_dif else ""))

st.divider()

# =========================================================
# DETALHES
# =========================================================

def conferir_remessa(remessa, remessas):
    return pendencias.conferir_remessa(remessa, remessas, boletos_pasta, condicoes_sem_boleto)


cont = pendencias.contagens(d)


def com_bolinha(nome, quantidade):
    """Nome da aba com o número de pendências, como notificação de celular."""
    return f"{nome} :red-badge[{quantidade}]" if quantidade else nome


def _bloco_conferido(tipo, nfs_pendentes, exemplo):
    """Marcar como conferido (13/11): a NF sai das pendências; desfazer não apaga."""
    from utils.portal import usuario

    with conectar() as conn_ro:
        marcadas = saude.conferidos(conn_ro, tipo)
    if not esta_maquina():
        if marcadas:
            st.caption(f"Conferidas à mão: {', '.join(str(n) for n in sorted(marcadas))}.")
        return
    with st.expander(f"Está certo? Marcar como conferido (OK) · {len(marcadas)} já marcada(s)"):
        escolha = st.multiselect("NFs conferidas", sorted(set(nfs_pendentes)), key=f"conf_{tipo}")
        motivo = st.text_input("Motivo (opcional)", key=f"conf_mot_{tipo}", placeholder=exemplo)
        if st.button("Marcar como conferido", key=f"conf_btn_{tipo}", disabled=not escolha):
            with get_connection() as conn_rw:
                saude.marcar_conferido(conn_rw, tipo, escolha, motivo, (usuario() or {}).get("login", ""))
            pendencias.contar_agora.clear()
            st.rerun()
        if marcadas:
            st.caption("Já conferidas: " + " · ".join(f"{n}" + (f" ({m})" if m else "")
                                                      for n, m in sorted(marcadas.items())))
            desf = st.selectbox("Marcou errado? Voltar a NF para as pendências", [None] + sorted(marcadas),
                                key=f"conf_desf_{tipo}")
            if desf and st.button("Desfazer", key=f"conf_desf_btn_{tipo}"):
                with get_connection() as conn_rw:
                    saude.desfazer_conferido(conn_rw, tipo, desf)
                pendencias.contar_agora.clear()
                st.rerun()


# Só as abas com algo para FAZER ganham bolinha. Notas de hoje, canceladas e
# vendas sem transportadora (pode ser Nosso Carro) são informativas.
abas = st.tabs([
    "Notas de hoje", "Canceladas",
    com_bolinha("Erros da importação", cont["Erros da importação"]),
    com_bolinha("Buracos na numeração", cont["Buracos na numeração"]),
    "Vendas sem transportadora",
    com_bolinha("Boletos pendentes", cont["Boletos pendentes"]),
    com_bolinha("Atualizações", cont["Atualizações"]),
    com_bolinha("Fora da aba Fretes", cont["Fora da aba Fretes"]),
    com_bolinha("CNAB x boletos", cont["CNAB x boletos"]),
    com_bolinha("Pedido x NF", cont["Pedido x NF"]),
])

with abas[0]:
    if emitidas_hoje.empty:
        st.info("Nenhuma nota emitida hoje no banco ainda.")
    else:
        tabela(emitidas_hoje.sort_values("numero", ascending=False),
               ["numero", "data", "destinatario", "uf_dest", "valor_total", "status", "transportadora", "operacoes"])

with abas[1]:
    if canceladas.empty:
        st.info("Nenhuma nota cancelada no período.")
    else:
        sem_evento = int(canceladas["data_cancelamento"].isna().sum())
        if sem_evento:
            st.caption(f"{sem_evento} cancelada(s) sem o XML do evento de cancelamento no banco "
                       "(a data usada é a da emissão).")
        tabela(canceladas,
               ["numero", "data", "data_cancelamento", "destinatario", "valor_total",
                "protocolo_cancelamento", "justificativa"],
               {**TABELA_NOTAS,
                "data_cancelamento": st.column_config.DatetimeColumn("Cancelada em", format="DD/MM/YYYY HH:mm"),
                "protocolo_cancelamento": "Protocolo", "justificativa": "Justificativa"})

with abas[2]:
    if erros_arquivos.empty and execucoes_problema.empty:
        st.success("Nenhum erro de importação.")
    if not erros_arquivos.empty:
        st.subheader("Arquivos com erro")
        st.caption("Um arquivo com erro é lido de novo quando mudar (tamanho ou data).")
        st.dataframe(erros_arquivos, hide_index=True, width="stretch")
    if not execucoes_problema.empty:
        st.subheader("Execuções que não terminaram ok (30 dias)")
        st.dataframe(execucoes_problema, hide_index=True, width="stretch")
    with st.expander(f"Ignorados de propósito: {len(ignorados)} XML(s) da filial ou de homologação"):
        st.caption("Notas da filial 0002 e de homologação (teste) não entram no banco.")
        st.dataframe(ignorados, hide_index=True, width="stretch")

with abas[3]:
    st.caption(
        "Números da série 1 da matriz sem nota e sem inutilização no banco, entre a primeira e a "
        "última NF do banco. Só a SEFAZ/Protheus confirma se um número foi inutilizado: "
        "quando não há XML nem DANFE, confira no Protheus e, se foi inutilizado, salve o XML "
        "da inutilização."
    )
    if buracos.empty:
        st.success("Nenhum buraco na numeração.")
    else:
        resumo = buracos["diagnostico"].value_counts().rename_axis("Diagnóstico").reset_index(name="Faixas")
        st.dataframe(resumo, hide_index=True)
        buracos_tabela = buracos.assign(
            faixa=buracos.apply(lambda r: f"{r['inicio']}" if r["inicio"] == r["fim"]
                                else f"{r['inicio']} a {r['fim']}", axis=1)
        )
        tabela(buracos_tabela,
               ["faixa", "quantidade", "nota_anterior", "emissao_anterior", "nota_seguinte",
                "emissao_seguinte", "diagnostico"],
               {"faixa": "Número(s)", "quantidade": "Qtd",
                "nota_anterior": st.column_config.NumberColumn("NF anterior", format="%d"),
                "emissao_anterior": st.column_config.DatetimeColumn("Emissão anterior", format="DD/MM/YYYY HH:mm"),
                "nota_seguinte": st.column_config.NumberColumn("NF seguinte", format="%d"),
                "emissao_seguinte": st.column_config.DatetimeColumn("Emissão seguinte", format="DD/MM/YYYY HH:mm"),
                "diagnostico": "Diagnóstico"})

        st.subheader("Número que não existe")
        st.caption("Se você conferiu no Protheus que um número realmente não existe (não é XML "
                   "perdido nem inutilização), marque aqui: ele deixa de aparecer como buraco. "
                   "Dá para desfazer abaixo.")
        numeros_buraco = [n for r in buracos.itertuples() for n in range(r.inicio, r.fim + 1)]
        if not esta_maquina():
            st.info("Pela rede é só consulta: marque números no computador do faturamento.")
        else:
          with st.form("desconsiderar", clear_on_submit=True):
            escolhidos = st.multiselect("Números", sorted(numeros_buraco, reverse=True),
                                        placeholder="Escolha um ou mais números")
            motivo = st.text_input("Motivo (opcional)", placeholder="ex.: conferido no Protheus em 05/11")
            if st.form_submit_button("Desconsiderar") and escolhidos:
                with closing(get_connection()) as conn_rw:
                    saude.desconsiderar_numeros(conn_rw, escolhidos, motivo)
                st.session_state["saude_msg"] = f"{len(escolhidos)} número(s) desconsiderado(s)."
                st.rerun()

    if st.session_state.get("saude_msg"):
        st.success(st.session_state.pop("saude_msg"))
    with st.expander(f"Números desconsiderados: {len(desconsiderados)}"):
        if desconsiderados.empty:
            st.caption("Nenhum.")
        else:
            st.dataframe(desconsiderados, hide_index=True, width="stretch",
                         column_config={"numero": st.column_config.NumberColumn("NF", format="%d"),
                                        "motivo": "Motivo", "marcado_em": "Marcado em"})
            if esta_maquina():
              with st.form("voltar_a_considerar"):
                voltar = st.multiselect("Voltar a considerar", sorted(desconsiderados["numero"], reverse=True))
                if st.form_submit_button("Voltar a considerar") and voltar:
                    with closing(get_connection()) as conn_rw:
                        saude.voltar_a_considerar(conn_rw, voltar)
                    st.session_state["saude_msg"] = f"{len(voltar)} número(s) voltaram a ser considerados."
                    st.rerun()

    st.subheader("Nota própria de devolução (sem XML)")
    st.caption(
        "Quando o cliente recusa a mercadoria, a entrada gera uma nota própria de devolução que não dá para "
        "baixar (nem XML nem DANFE). Ligue aqui a nota de devolução à NF de venda recusada: a venda sai do "
        "faturamento (a nota inteira) e da aba Fretes / atualizador da planilha, e o número da devolução "
        "deixa de ser buraco. O reenvio, com pedido e NF novos, entra normalmente. Dá para desfazer."
    )
    with conectar() as conn:
        devolvidas = saude.devolucoes_sem_xml(conn)
    if esta_maquina():
        # 25/11 (usuário: "como posso marcar com mais facilidade"): a NF da devolução vem da lista dos números que estão
        # como buraco (o caso comum), os campos começam vazios e a NF de venda mostra cliente, data e valor para conferir
        # antes de registrar. Depois de gravar, os campos nascem de novo, vazios (número "dev_n" na chave).
        dn = st.session_state.setdefault("dev_n", 0)
        buraco_lista = sorted(set(globals().get("numeros_buraco", [])), reverse=True)   # sem buraco: lista vazia
        d1, d2 = st.columns(2)
        nf_dev = d1.selectbox("NF da devolução (nota própria de entrada)", buraco_lista, index=None,
                              accept_new_options=True, key=f"dev_nf_dev_{dn}",
                              placeholder="escolha entre os buracos, ou digite o número",
                              help="Os números que estão aparecendo como buraco na numeração. Opcional.")
        nf_venda = d2.number_input("NF de venda recusada", min_value=1, step=1, value=None, format="%d",
                                   key=f"dev_nf_venda_{dn}", placeholder="digite o número da NF de venda")
        motivo_dev = st.text_input("Motivo (opcional)", placeholder="ex.: cliente recusou no recebimento",
                                   key=f"dev_motivo_{dn}")
        try:
            nf_dev = int(str(nf_dev).strip()) if nf_dev not in (None, "") else None
        except ValueError:
            st.warning(f"\"{nf_dev}\" não é um número de NF.")
            nf_dev = None
        pronta = False
        if nf_venda:
            with conectar() as conn:
                info = saude.nota_para_devolucao(conn, nf_venda)
            if info is None:
                st.warning(f"NF {int(nf_venda)} não está no banco (confira o número ou espere a importação).")
            elif info["ja_devolvida"]:
                st.warning(f"NF {info['numero']} já está marcada como devolvida (veja a lista abaixo).")
            elif info["status"] != "AUTORIZADA" or not info["venda"]:
                st.warning(f"NF {info['numero']} não é uma venda autorizada ({info['status']}).")
            else:
                pronta = True
                st.info(f"**NF {info['numero']}** · {info['destinatario'] or 'cliente ?'} · emitida em "
                        f"{pd.Timestamp(info['data']):%d/%m/%Y} · {moeda(info['valor_total'])}"
                        + (f"  \nNota de devolução: **{nf_dev}**" if nf_dev else "")
                        + "  \nAo registrar, a venda sai do faturamento e da aba Fretes.")
        if st.button("Registrar devolução", type="primary", disabled=not pronta, key=f"dev_registrar_{dn}"):
            try:
                with closing(get_connection()) as conn_rw:
                    saude.registrar_devolucao_sem_xml(conn_rw, nf_venda, nf_dev, motivo_dev)
                st.session_state["saude_msg"] = (f"NF {int(nf_venda)} marcada como devolvida"
                                                 + (f" pela {nf_dev}" if nf_dev else "")
                                                 + ": saiu do faturamento e da aba Fretes.")
                st.session_state["dev_n"] = dn + 1
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
    if devolvidas.empty:
        st.caption("Nenhuma devolução sem XML registrada.")
    else:
        tabela(devolvidas.assign(data=pd.to_datetime(devolvidas["data"])),
               ["nf_venda", "data", "destinatario", "valor_total", "nf_devolucao", "motivo", "registrada_em"],
               {**TABELA_NOTAS, "data": st.column_config.DateColumn("Emissão", format="DD/MM/YYYY"),
                "nf_venda": st.column_config.NumberColumn("NF de venda", format="%d"),
                "nf_devolucao": st.column_config.NumberColumn("NF de devolução", format="%d"),
                "motivo": "Motivo", "registrada_em": "Registrada em"})
        if esta_maquina():
            with st.form("desfazer_devolucao"):
                desfazer = st.selectbox("Desfazer (a venda volta a contar)", list(devolvidas["nf_venda"]), index=None,
                                        format_func=lambda n: f"NF {n}", placeholder="escolha a NF de venda")
                if st.form_submit_button("Desfazer") and desfazer:
                    with closing(get_connection()) as conn_rw:
                        saude.desfazer_devolucao_sem_xml(conn_rw, desfazer)
                    st.session_state["saude_msg"] = f"NF {desfazer} voltou a contar como venda."
                    st.rerun()

with abas[4]:
    st.caption(
        "Notas autorizadas com item de venda e sem transportadora no XML. Pode ser Nosso Carro, "
        "retirada ou transportadora que ainda vai entrar por carta de correção: o XML não diferencia "
        "(cartas de correção ainda não são lidas)."
    )
    if sem_transp.empty:
        st.success("Nenhuma venda sem transportadora no período.")
    else:
        tabela(sem_transp, ["numero", "data", "destinatario", "uf_dest", "valor_total", "operacoes"])

with abas[5]:
    st.caption(
        "NF-e autorizadas com forma de pagamento boleto e parcelas no XML, emitidas até ontem (o boleto "
        "sai no mesmo dia do faturamento), sem o PDF na pasta CONTAS A RECEBER\\BOLETOS. Saem da lista "
        "as notas cujo pedido (pasta PEDIDOS: mesmo CNPJ, mesmo valor) tem condição que não gera boleto: "
        f"códigos de config\\condicoes_sem_boleto.txt ({len(condicoes_sem_boleto)}) ou LINK PGTO, "
        "COLIBRI, À VISTA. Condição com \"ATO\" (ex.: ATO + BOLETO): a 1ª parcela é paga no ato, então "
        "espera-se um boleto a menos que as parcelas do XML. Nota sem pedido encontrado continua na lista."
    )
    config_boletos = {
        **TABELA_NOTAS,
        "qtd_parcelas": st.column_config.NumberColumn("Parcelas no XML", format="%d"),
        "boletos_esperados": st.column_config.NumberColumn(
            "Boletos esperados", format="%d", help="Parcelas do XML; com \"ATO\" na condição, uma a menos "
            "(a 1ª parcela é paga no ato)."),
        "boletos_na_pasta": st.column_config.NumberColumn("Boletos na pasta", format="%d"),
        "pedido": "Pedido", "condicao": "Condição", "situacao": "Situação",
    }
    colunas_boletos = ["numero", "data", "destinatario", "valor_total", "qtd_parcelas",
                       "boletos_esperados", "boletos_na_pasta", "pedido", "condicao", "situacao"]

    # --- conferência do dia: notas de HOJE que ainda não têm boleto na pasta ---
    st.subheader("Hoje: notas autorizadas ainda sem boleto")
    if st.button("Reler a pasta de boletos agora", help="A lista da pasta é guardada por 5 min; isto lê de novo."):
        nomes_boletos.clear()
        st.rerun()
    faltam_hoje = boletos_hoje[boletos_hoje["situacao"].isin(["sem boleto", "quantidade diferente"])]
    ok_hoje = int((boletos_hoje["situacao"] == "ok").sum())
    if boletos_hoje.empty:
        st.caption("Nenhuma nota de hoje com boleto previsto (até a última importação).")
    elif faltam_hoje.empty:
        st.success(f"Todas as {ok_hoje} nota(s) de hoje com boleto previsto já têm o boleto na pasta.")
    else:
        st.warning(f"{len(faltam_hoje)} nota(s) de hoje sem boleto na pasta ({ok_hoje} já impressa(s)).")
        tabela(faltam_hoje.assign(boletos_na_pasta=faltam_hoje['boletos_na_pasta'].fillna(0)), colunas_boletos, config_boletos)
    st.caption("As notas entram aqui depois da importação (a cada 5 min ou pelo botão Atualizar).")

    st.subheader("Até ontem")
    if pendentes.empty:
        st.success("Nenhum boleto pendente no período.")
    else:
        tabela(pendentes.assign(boletos_na_pasta=pendentes['boletos_na_pasta'].fillna(0)), colunas_boletos, config_boletos)
    _bloco_conferido("boleto", pd.concat([faltam_hoje, pendentes])["numero"].dropna().astype(int).tolist(),
                     "Boleto gerado direto no banco, quantidade certa...")
    dispensadas = boletos[boletos["situacao"] == "condição sem boleto"]
    with st.expander(f"Dispensadas pela condição de pagamento: {len(dispensadas)}"):
        tabela(dispensadas.assign(boletos_na_pasta=dispensadas['boletos_na_pasta'].fillna(0)), colunas_boletos, config_boletos)
    st.caption(f"{int((boletos['situacao'] == 'ok').sum())} nota(s) do período com boleto na pasta.")

with abas[6]:
    # 24/11: backup semanal dos dados (portal/backup_semanal.py, pasta FATURAMENTO/SISTEMA (BACKUP))
    bk = d.get("backup")
    if bk is None:
        st.caption("Backup dos dados: a pasta FATURAMENTO/SISTEMA (BACKUP) não respondeu agora.")
    elif bk[1] is None:
        st.error("Backup dos dados: nenhum backup na pasta FATURAMENTO/SISTEMA (BACKUP). Rode "
                 "portal/fazer_backup_agora.bat (e configure a senha antes, em configurar_backup.bat).")
    elif pendencias.backup_atrasado(d):
        st.error(f"Backup dos dados: o último é de {bk[1]:%d/%m/%Y %H:%M} ({bk[0]}), há mais de "
                 f"{pendencias.DIAS_BACKUP_ALERTA} dias. Confira a tarefa do Windows ou rode portal/fazer_backup_agora.bat.")
    else:
        st.success(f"Backup dos dados: último em {bk[1]:%d/%m/%Y %H:%M} ({bk[0]}).")
    with conectar() as conn:
        execucoes = pd.read_sql_query(
            "SELECT id, inicio, fim, acionado_por, situacao, arquivos_vistos, arquivos_novos, notas_novas, "
            "eventos_novos, inutilizacoes_novas, pedidos_novos, ignorados, erros, excel "
            "FROM execucoes_importacao "
            "ORDER BY id DESC LIMIT 50",
            conn,
        ) if ultima else pd.DataFrame()
    if execucoes.empty:
        st.info("Nenhuma execução registrada.")
    else:
        st.caption("Últimas 50 execuções da importação (Agendador, botão Atualizar ou manual).")
        st.dataframe(execucoes, hide_index=True, width="stretch")

with abas[7]:
    st.caption(
        "Notas de venda autorizadas com transportadora terceira (no XML ou trocada pela carta de correção "
        "de maior sequência) cujo número de NF ainda não está na aba Fretes da planilha FRETES MENSAIS. "
        "Carro próprio fica fora. Lançou na planilha? Ela some daqui na próxima leitura da planilha."
    )
    if not planilha_ok:
        st.warning("Não consegui ler a planilha FRETES MENSAIS (rede?): este indicador está suspenso.")
    elif fora_fretes.empty:
        st.success("Todas as vendas com transportadora do período estão na aba Fretes.")
    else:
        tabela(fora_fretes, ["numero", "data", "destinatario", "uf_dest", "valor_total", "transportadora",
                             "origem", "frete", "volumes"],
               {**TABELA_NOTAS, "transportadora": "Transportadora", "origem": "Transportadora veio de",
                "frete": "CIF/FOB", "volumes": st.column_config.NumberColumn("Volumes", format="%d")})


with abas[8]:
    st.caption(
        "Confere a remessa CNAB (gerada no dia seguinte ao faturamento) com os boletos previstos nas notas "
        "daquele dia e com os PDFs da pasta BOLETOS: NF que faltou no CNAB, quantidade de parcelas, "
        "soma e vencimentos iguais às duplicatas do XML, boleto impresso na pasta e NF repetida em outra "
        "remessa. A comparação é com as DUPLICATAS do XML (o que é cobrado), não com o valor da NF: "
        "itens bonificados entram no valor da NF mas não no boleto."
    )
    if remessas is None:
        st.warning("Não consegui ler a pasta ARQUIVOS CNAB (rede?).")
    elif not remessas:
        st.info("Nenhum arquivo CNAB na pasta.")
    else:
        # 17/11 (usuário): avisar a remessa que ainda não foi gerada
        faltando = d.get("faltando_cnab")
        if faltando is not None and not faltando.empty:
            dias_f = sorted({pd.Timestamp(x).date() for x in faltando["data"]})
            st.error(f"{len(faltando)} nota(s) com boleto ainda não estão em nenhuma remessa CNAB "
                     f"(faturadas em {', '.join(f'{x:%d/%m}' for x in dias_f)}). Gere a remessa; quando o "
                     "arquivo chegar na pasta ARQUIVOS CNAB, elas saem daqui (botão Reler a pasta CNAB).")
            st.dataframe(faltando, hide_index=True, width="stretch", column_config={
                "numero": st.column_config.NumberColumn("NF", format="%d"),
                "data": st.column_config.DatetimeColumn("Faturada em", format="DD/MM/YYYY HH:mm"),
                "destinatario": "Cliente", "boletos_esperados": st.column_config.NumberColumn("Boletos", format="%d")})
            st.caption("Boleto gerado direto no banco (fora do CNAB)? Marque OK no fim desta aba.")
            # 25/11 (usuário): mensagem pronta (ícone de copiar no canto do quadro). 26/11: quem gera a remessa é outra
            # pessoa; a mensagem lista, por dia, os boletos impressos para ela conferir se já entraram no CNAB
            st.markdown("**Mensagem para quem gera a remessa** (copiar): boletos impressos que ainda não estão em "
                        "nenhum arquivo CNAB, por dia")
            st.code(cnab.mensagem_remessa(faltando), language=None)
        elif faltando is not None:
            st.success("Todas as notas com boleto até ontem estão em alguma remessa CNAB.")
        rotulos = {f"{r['arquivo']} · gerado {r['gerado_em']:%d/%m/%Y} · {len(r['titulos'])} título(s)": r
                   for r in remessas[:30]}
        c1, c2 = st.columns([3, 1])
        escolhido = c1.selectbox("Remessa", list(rotulos), key="cnab_remessa")
        if c2.button("Reler a pasta CNAB", key="cnab_reler"):
            remessas_cnab.clear()
            nomes_boletos.clear()
            st.rerun()
        remessa = rotulos[escolhido]
        dias_rem, conf = conferir_remessa(remessa, remessas)
        problemas = conf[conf["situacao"] == "conferir"]
        st.markdown(f"Notas faturadas em **{cnab.texto_dias(dias_rem)}** · {conf['nf'].nunique()} NF(s) · "
                    f"{len(remessa['titulos'])} título(s) no CNAB · "
                    f"R$ {sum(t['valor'] or 0 for t in remessa['titulos']):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        if problemas.empty:
            st.success("CNAB confere com os boletos previstos e com a pasta BOLETOS.")
        else:
            st.warning(f"{len(problemas)} NF(s) para conferir.")
        st.dataframe(conf, hide_index=True, width="stretch", column_config={
            "nf": st.column_config.NumberColumn("NF", format="%d"), "situacao": "Situação",
            "parcelas_xml": st.column_config.NumberColumn("Parcelas no XML", format="%d"),
            "titulos_cnab": st.column_config.NumberColumn("Títulos no CNAB", format="%d"),
            "valor_nf": st.column_config.NumberColumn("Valor da NF", format="R$ %.2f"),
            "a_cobrar_xml": st.column_config.NumberColumn("A cobrar (duplicatas)", format="R$ %.2f"),
            "soma_cnab": st.column_config.NumberColumn("Soma no CNAB", format="R$ %.2f"),
            "boletos_na_pasta": st.column_config.NumberColumn("Boletos na pasta", format="%d"),
            "detalhe": st.column_config.TextColumn("O que conferir", width="large"),
        })
        _bloco_conferido("cnab", [int(n) for n in problemas["nf"]]
                         + ([int(n) for n in faltando["numero"]] if faltando is not None else []),
                         "Boleto gerado direto no banco (fora do CNAB), parcelas certas...")


with abas[9]:
    # Validador de pedidos (13/11, pedido do usuário): NF que não bate com o pedido baixado
    from utils import fila_pedidos
    from utils.paths import DATA_DIR

    st.caption(
        "NF de venda que não bate com nenhum pedido baixado (mesmo cliente + valor do pedido = valor da NF). "
        "Pode ser pedido alterado no Protheus depois do download (baixe de novo: se o novo bater, a NF sai "
        "daqui sozinha), faturamento parcial ou item cortado (aí está certo: marque OK). "
        f"Confere NFs a partir de {saude.VALIDAR_DESDE[8:10]}/{saude.VALIDAR_DESDE[5:7]} (antes disso a pasta "
        "PEDIDOS não tinha todos os pedidos)."
    )
    pnf = d["pedidos_nf"]
    abertas = pnf[pnf["situacao"].isin([saude.PEDIDO_DIFERENTE, saude.PEDIDO_NAO_BAIXADO])]
    baixando = pnf[pnf["situacao"] == saude.PEDIDO_BAIXANDO]
    if pnf.empty or (abertas.empty and baixando.empty):
        st.success("Todas as NFs de venda do período batem com um pedido baixado (ou foram conferidas).")
    if not abertas.empty or not baixando.empty:
        st.dataframe(pd.concat([abertas, baixando]).drop(columns="candidatos"), hide_index=True, width="stretch",
                     column_config={
                         "numero": st.column_config.NumberColumn("NF", format="%d"),
                         "data": st.column_config.DatetimeColumn("Data", format="DD/MM/YYYY"),
                         "destinatario": "Cliente", "situacao": "Situação",
                         "valor_total": st.column_config.NumberColumn("Valor da NF", format="R$ %.2f"),
                         "pedidos": st.column_config.TextColumn("Pedidos baixados do cliente (45 dias)",
                                                                width="large"),
                         "diferenca": st.column_config.NumberColumn(
                             "NF − pedido mais próximo", format="R$ %.2f",
                             help="Diferença para o pedido de valor mais próximo"),
                     })
    if not baixando.empty:
        st.info(f"{len(baixando)} NF(s) aguardando o robô baixar o pedido de novo. Quando o PDF novo for "
                "importado (até 5 min depois), a NF sai daqui se o valor bater.")
    if esta_maquina() and not abertas.empty:
        sinal = DATA_DIR / "robo_baixar_agora.flag"
        diferentes = abertas[abertas["situacao"] == saude.PEDIDO_DIFERENTE]
        if not diferentes.empty:
            candidatos = sorted({p for lista in diferentes["candidatos"] for p in lista})
            with st.form("pnf_rebaixar"):
                st.markdown("**Baixar de novo** (o robô salva a versão nova como _v2; a antiga fica)")
                escolha = st.multiselect("Pedidos", candidatos, default=candidatos)
                if st.form_submit_button("Baixar de novo os pedidos marcados", type="primary") and escolha:
                    with get_connection() as conn_rw:
                        fila_pedidos.baixar_de_novo(conn_rw, escolha)
                    fila_pedidos.pedir_baixar_agora(sinal)
                    pendencias.contar_agora.clear()
                    st.rerun()
        nao_baixados = abertas[abertas["situacao"] == saude.PEDIDO_NAO_BAIXADO]
        if not nao_baixados.empty:
            with st.form("pnf_novo", clear_on_submit=True):
                st.markdown("**Pedido não baixado**: digite o número do pedido no Protheus e o robô baixa")
                numeros = st.text_input("Número(s) do pedido", placeholder="ex.: 372357, 372360")
                if st.form_submit_button("Mandar para a fila do robô") and numeros.strip():
                    lista = [int(x) for x in re.findall(r"\d{5,7}", numeros)]
                    if not lista:
                        st.warning("Não achei número de pedido (5 a 7 dígitos).")
                    else:
                        with get_connection() as conn_rw:
                            fila_pedidos.baixar_de_novo(conn_rw, lista)
                        fila_pedidos.pedir_baixar_agora(sinal)
                        pendencias.contar_agora.clear()
                        st.rerun()
    elif not abertas.empty:
        st.info("Baixar de novo e marcar OK só no computador do faturamento.")
    _bloco_conferido("pedido", [int(n) for n in abertas["numero"]],
                     "Faturamento parcial, item cortado, pedido conferido no Protheus...")
