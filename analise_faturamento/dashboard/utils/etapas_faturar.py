"""Listas do Faturar (aguardando separação, separados, prontos, faturados hoje, aguardando agendamento, agendados para
depois). 14/12 (tela inicial): saiu da página `17_Faturar.py` sem mudar nada, para a tela inicial do portal contar os
pedidos com a MESMA regra dos cards do Faturar (uma conta só, duas telas)."""

import sqlite3
from contextlib import closing
from datetime import date

import pandas as pd

from . import aguardando_agendamento as ag_esp, avisos_frete, fila_pedidos as fila_p, separacao as sep
from . import tela_controle as tc
from .paths import DB_PATH
from .pendencias import ARQUIVO_CONDICOES
from .saude import ler_condicoes_sem_boleto


def conectar_leitura():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


# 25/11 (usuário: "eles podem liberar e não aparecer pra mim"): as listas de pedidos se atualizam sozinhas a cada
# ATUALIZAR_S segundos (st.fragment: só esse pedaço da página roda de novo; a mensagem que está sendo colada e a
# ficha não são interrompidas) e o botão "Atualizar agora" refaz a página inteira. Leitura ~0,25 s.
# (14/12: ATUALIZAR_S foi definido antes do cabeçalho, que usa o valor na ajuda do botão "Ler NFs novas")


def ler_dados(hoje=None):
    with conectar_leitura() as conn:
        return (sep._tem_tabela(conn, "separacao_mensagens"), sep.quadro(conn, hoje or date.today(), tc.provaveis(conn, hoje or date.today())),
                sep.mensagens(conn), sep.condicoes_dos_pedidos(conn, ler_condicoes_sem_boleto(ARQUIVO_CONDICOES)),
                sep.eventos(conn))


def ler_obs():
    """02/12: observações das mensagens de liberação ({pedido: [texto]}), só leitura."""
    with conectar_leitura() as conn:
        return fila_p.observacoes(conn)


def ler_agendamentos(quadro):
    """03/12: {pedido: texto} do agendamento dos pedidos da Bazar Estrela (cotacoes.db só leitura; sem o banco, vazio)."""
    linhas = [(p, c, n) for p, c, n in zip(quadro["pedido"], quadro.get("cnpj", [None] * len(quadro)),
                                           quadro.get("nf", [None] * len(quadro)))]
    try:
        cf = avisos_frete.conectar_frete_ro()
        if cf is None:
            return avisos_frete.agendamento_dos_pedidos(None, linhas)
        with cf as conn_frete:
            return avisos_frete.agendamento_dos_pedidos(conn_frete, linhas)
    except sqlite3.Error:
        return {}


def ler_datas_agendamento(quadro):
    """07/12: {pedido: "AAAA-MM-DD"} da data combinada na página Agendamentos (cotacoes.db só leitura)."""
    linhas = [(p, c, n) for p, c, n in zip(quadro["pedido"], quadro.get("cnpj", [None] * len(quadro)),
                                           quadro.get("nf", [None] * len(quadro)))]
    try:
        cf = avisos_frete.conectar_frete_ro()
        if cf is None:
            return {}
        with cf as conn_frete:
            return avisos_frete.datas_dos_pedidos(conn_frete, linhas)
    except sqlite3.Error:
        return {}


def ler_esperando_agendamento():
    """03/12: {pedido: {...}} dos pedidos marcados "aguardando agendamento" (só leitura)."""
    with conectar_leitura() as conn:
        return ag_esp.ativos(conn)


def montar_etapas(quadro, msgs, condicoes, ev, obs=None, agend=None, esperando=None, datas=None, dia=None):
    """(q, separados, prontos, aguardando, faturados_hoje, esperando_agendamento, agendados_depois) com tipo, envio, caixas,
    condição e quem separou. 03/12: pedido marcado "aguardando agendamento" e ainda sem data sai das outras listas e vai
    para a penúltima. 07/12: pedido com entrega a mais de `ag_esp.DIAS_ANTES` dias úteis sai das listas até a véspera
    (última lista); `datas` = {pedido: data} da página Agendamentos, `dia` = hoje (testes)."""
    dia = dia or date.today()
    info = pd.DataFrame([{"pedido": p, "tipo_msg": m["tipo"], "envio": m["envio"], "caixas": m["caixas"],
                          "volumes": m["volumes"], "separador": m["separador"]} for p, m in msgs.items()],
                        columns=["pedido", "tipo_msg", "envio", "caixas", "volumes", "separador"])
    q = quadro.merge(info, on="pedido", how="left")
    q["tipo"] = q["tipo_msg"].fillna(q["tipo_envio"]).fillna("—")
    q["envio"] = q["envio"].fillna(q["tipo_envio"].where(q["tipo_envio"].isin(["NOSSO CARRO", "TRANSPORTADORA"])))
    q["data_nf"] = pd.to_datetime(q["data_nf"], errors="coerce")
    # 24/11: condição de pagamento e se gera boleto (regra da Saúde dos dados)
    q["condicao"] = q["pedido"].map(lambda p: condicoes.get(int(p), ("", None))[0] or "não lida")
    q["boleto"] = q["pedido"].map(lambda p: {True: "gera boleto", False: "sem boleto", None: "?"}[
        condicoes.get(int(p), ("", None))[1]])
    # separação anotada na página Separação de pedidos (sem mensagem colada): mostra quem anotou
    # 26/11 (usuário): coluna CNPJ (do PDF do pedido) no lugar de Tipo, formatado 00.000.000/0000-00
    q["cnpj_fmt"] = q["cnpj"].fillna("").astype(str).map(
        lambda c: f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 and c.isdigit() else c)
    q["envio"] = q["envio"].fillna("A DEFINIR")
    q["caixas"] = q["caixas"].fillna("")                                # sem caixas: vazio, não "None"
    q["volumes"] = pd.to_numeric(q["volumes"], errors="coerce").astype("Int64")
    q["separador"] = q["separador"].fillna(q["pedido"].map(
        lambda p: (ev.get(int(p), {}).get(sep.FIM) or {}).get("por") or None))
    # 02/12 (usuário): observação da mensagem de liberação ("Obs faturamento: Cliente Suframa", "faturar só dia 07/12")
    q["obs"] = q["pedido"].map(lambda p: " · ".join((obs or {}).get(int(p), [])))
    # 03/12 (usuário): só Bazar Estrela: data do agendamento (ou "A agendar"); outros clientes ficam em branco
    q["agendamento"] = q["pedido"].map(lambda p: (agend or {}).get(int(p), ""))
    # 03/12 (usuário): "aguardando agendamento" -> com a data (gravada aqui ou na página Agendamentos) volta para a lista
    esp = esperando or {}

    def _txt(p, t):
        a = esp.get(int(p))
        if a is None or (not a.get("data_agendada") and str(t).startswith("📅")):
            return t
        return ag_esp.texto(a)
    q["agendamento"] = [_txt(p, t) for p, t in zip(q["pedido"], q["agendamento"])]
    q["marcado_ag"] = pd.to_datetime(q["pedido"].map(lambda p: (esp.get(int(p)) or {}).get("marcado_em")), errors="coerce")
    q["espera_ag"] = (q["pedido"].map(lambda p: int(p) in esp).astype(bool)
                      & ~q["agendamento"].astype(str).str.startswith("📅") & q["situacao"].ne(sep.FATURADO)
                      & q["situacao"].ne(sep.ENCERRADO))   # 17/12 (usuário): cancelado sai (reabrir devolve)
    # 07/12 (usuário): agendados só aparecem DIAS_ANTES dias úteis antes da entrega (a data gravada aqui vale mais que a
    # da página Agendamentos, como no texto da coluna)
    q["data_ag"] = [ag_esp._dia((esp.get(int(p)) or {}).get("data_agendada")) or ag_esp._dia((datas or {}).get(int(p)))
                    for p in q["pedido"]]
    q["aparece_em"] = q["data_ag"].map(ag_esp.aparece_em)
    q["depois"] = (q["data_ag"].map(lambda d: ag_esp.cedo_demais(d, dia)).astype(bool) & ~q["espera_ag"]
                   & q["situacao"].ne(sep.FATURADO) & q["situacao"].ne(sep.ENCERRADO))
    livre = q[~q["espera_ag"] & ~q["depois"]]
    return (q, livre[livre["situacao"].isin([sep.SEPARADO, sep.EM_SEPARACAO])], livre[livre["situacao"] == sep.NO_FATURAMENTO],
            livre[livre["situacao"] == sep.AGUARDANDO], q[(q["situacao"] == sep.FATURADO) & (q["data_nf"].dt.date == dia)],
            q[q["espera_ag"]], q[q["depois"]])
