"""Resumo do dia (pedido do usuário, 10/11): o que aconteceu e o que falta fazer.

Junta numa tela só (e num texto para copiar) o que hoje está espalhado:
faturamento do dia e do mês (valor cobrado, a mesma conta da página
principal), notas emitidas e canceladas, pendências da Saúde dos dados, fila
de pedidos e robô, Fitora e, do Frete Analytics, cotações aguardando
resposta, ocorrências abertas e descontos prometidos.

O banco do Frete Analytics (`frete_analytics\\data\\cotacoes.db`) é lido em SÓ
LEITURA, como atalho até existir a camada `base_dados/acesso`, do mesmo jeito
que o Frete Analytics lê o banco deste projeto.
"""

import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import avisos_frete
from . import canhotos as canh
from . import fila_pedidos as fila
from . import fitora, relatorios as rel, saude
from . import separacao as sep
from .paths import DATA_DIR, DB_PATH, PROJECT_ROOT, pasta_pedidos

DB_FRETE = PROJECT_ROOT.parent / "frete_analytics" / "data" / "cotacoes.db"
HORAS_SEM_RESPOSTA = 2      # o mesmo limite do aviso ⏰ das Cotações (frete_analytics registro.HORAS_SEM_RESPOSTA)


def _conectar_ro(caminho):
    return closing(sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=30))


def faturamento(notas, itens, inicio, fim):
    """Valor cobrado das notas de venda emitidas entre as datas (inclusive)."""
    vendas = rel.notas_de_venda(notas, itens)
    datas = pd.to_datetime(vendas["data"].astype(str).str[:10], errors="coerce")
    sel = vendas[(datas >= pd.Timestamp(inicio)) & (datas <= pd.Timestamp(fim))]
    if sel.empty:
        return 0.0, 0
    return float(rel.composicao_faturamento(sel, itens)["faturamento"]), int(len(sel))


def dados_frete(caminho=None, agora=None):
    """Cotações aguardando, sem resposta há 2 h ou mais, ocorrências abertas e descontos pendentes (só leitura)."""
    caminho = Path(caminho or DB_FRETE)
    vazio = {"cotacoes_aguardando": None, "sem_resposta": None, "ocorrencias_abertas": None, "descontos": []}
    if not caminho.exists():
        return vazio
    with _conectar_ro(caminho) as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        out = dict(vazio)
        if "propostas" in tabelas:
            colunas_cot = {r[1] for r in conn.execute("PRAGMA table_info(cotacoes)")}
            sem_canceladas = (" AND pedido NOT IN (SELECT pedido FROM cotacoes WHERE cancelada_em IS NOT NULL)"
                              if "cancelada_em" in colunas_cot else "")   # cancelar existe desde 12/11
            colunas_prop = {r[1] for r in conn.execute("PRAGMA table_info(propostas)")}
            sem_excluidas = " AND excluida_em IS NULL" if "excluida_em" in colunas_prop else ""   # desde 24/11
            out["cotacoes_aguardando"] = conn.execute(
                "SELECT COUNT(DISTINCT pedido) FROM propostas WHERE situacao = 'aguardando'"
                + sem_canceladas + sem_excluidas).fetchone()[0]
            out["sem_resposta"] = _sem_resposta(conn, colunas_cot, colunas_prop, agora)
        if "ocorrencias" in tabelas:
            out["ocorrencias_abertas"] = conn.execute(
                "SELECT COUNT(*) FROM ocorrencias WHERE situacao IN ('aberta', 'em andamento')").fetchone()[0]
            colunas = {r[1] for r in conn.execute("PRAGMA table_info(ocorrencias)")}
            if "credito_prometido_em" in colunas:
                out["descontos"] = [dict(zip(("transportadora", "valor", "descricao"), r)) for r in conn.execute(
                    """SELECT transportadora, credito_valor, credito_descricao FROM ocorrencias
                       WHERE credito_prometido_em IS NOT NULL AND credito_usado_em IS NULL
                         AND situacao <> 'anulada'""")]
    return out


def _sem_resposta(conn, colunas_cot, colunas_prop, agora=None):
    """25/11 (item 8): transportadoras "aguardando" há 2 h ou mais em cotações abertas, por transportadora.
    Mesma regra de `registro.sem_resposta` do frete_analytics (copiada de propósito: os projetos não importam o
    código um do outro). None se o banco ainda não tem as colunas (versão antiga)."""
    if not {"escolhida", "pedido"} <= colunas_cot or "atualizada_em" not in colunas_prop:
        return None
    limite = ((agora or datetime.now()) - timedelta(hours=HORAS_SEM_RESPOSTA)).isoformat(timespec="seconds")
    cancelada = "AND c.cancelada_em IS NULL" if "cancelada_em" in colunas_cot else ""
    excluida = "AND p.excluida_em IS NULL" if "excluida_em" in colunas_prop else ""
    linhas = conn.execute(f"""
        SELECT p.transportadora, COUNT(DISTINCT c.pedido) FROM propostas p JOIN cotacoes c ON c.pedido = p.pedido
        WHERE p.situacao = 'aguardando' AND c.escolhida IS NULL AND p.atualizada_em <= ? {cancelada} {excluida}
        GROUP BY p.transportadora ORDER BY 2 DESC, 1""", (limite,)).fetchall()
    return {t: int(n) for t, n in linhas}


def separados_nao_liberados(conn, hoje=None):
    """25/11 (item 8): pedidos separados e conferidos que a logística ainda não liberou para faturamento
    (e os que estão em separação), pelo mesmo quadro da página Separação de pedidos."""
    q = sep.quadro(conn, hoje=hoje)
    separados = q[q["situacao"] == sep.SEPARADO].sort_values("fim")
    return {"separados": [int(p) for p in separados["pedido"]],
            "em_separacao": int((q["situacao"] == sep.EM_SEPARACAO).sum())}


def avisos_canhoto_e_agenda(conn, hoje, na_pasta, db_frete=None):
    """25/11 (item 10): canhotos do nosso carro atrasados e NFs sem agendamento (situação de agora).
    Substitui a conta do item 8 (todas as NFs de venda sem canhoto): transportadoras ficam fora (usuário).
    (canhotos, agendamentos); None = não deu para ler (pasta da rede ou banco do frete)."""
    con = avisos_frete.conectar_frete_ro(Path(db_frete) if db_frete else None)
    if con is None:
        return None, None
    with con as cf:
        return (avisos_frete.canhotos_atrasados(cf, hoje, na_pasta),
                avisos_frete.sem_agendamento(cf, conn, hoje))


def montar(dia, notas, itens, pendencias_cont=None, nomes_pedidos=None, db_path=None, db_frete=None,
           notas_fitora=None, canhotos_na_pasta=False, agora=None, hoje=None):
    """Tudo do resumo de `dia` (date). As fontes externas entram prontas (para testar).

    canhotos_na_pasta: {nf: arquivo} da pasta CANHOTOS ASSINADOS; False = ler a pasta da rede agora.
    hoje: dia até onde contar o atraso dos canhotos e agendamentos (padrão: hoje, não o dia do resumo)."""
    db_path = db_path or DB_PATH
    fat_dia, notas_dia = faturamento(notas, itens, dia, dia)
    fat_mes, notas_mes = faturamento(notas, itens, dia.replace(day=1), dia)
    # mesmo pedaço do mês anterior (1º até o mesmo dia), para comparar
    ant_fim = dia.replace(day=1) - timedelta(days=1)
    ant_ini = ant_fim.replace(day=1)
    fat_ant, _ = faturamento(notas, itens, ant_ini, ant_ini.replace(day=min(dia.day, ant_fim.day)))
    with _conectar_ro(db_path) as conn:
        emitidas, _ = saude.notas_do_dia(conn, dia)
        canceladas = saude.canceladas(conn, dia, dia)
        fila_pend = fila.pendentes(conn, nomes_pedidos) if nomes_pedidos is not None else None
        separacao = separados_nao_liberados(conn, hoje=dia)
        if canhotos_na_pasta is False:
            canhotos_na_pasta = canh.na_pasta()
        # o atraso é contado até hoje (situação de agora), não até o dia do resumo
        canhotos, agendamentos = avisos_canhoto_e_agenda(conn, hoje or date.today(), canhotos_na_pasta, db_frete)
    nutra = None
    if notas_fitora is not None and not notas_fitora.empty:
        do_dia = notas_fitora[notas_fitora["data"].dt.date == dia]
        nutra = {"notas": int(len(do_dia)), "faturamento": float(fitora.resumo(do_dia)["faturamento"])}
    return {
        "dia": dia,
        "faturamento_dia": fat_dia, "notas_venda_dia": notas_dia,
        "faturamento_mes": fat_mes, "notas_venda_mes": notas_mes, "faturamento_mes_anterior": fat_ant,
        "emitidas": int(len(emitidas)),
        "canceladas": int(len(canceladas)),
        "pendencias": pendencias_cont or {},
        "fila_pendentes": fila_pend,
        "fitora": nutra,
        "frete": dados_frete(db_frete, agora),
        "separacao": separacao,
        "canhotos": canhotos,
        "agendamentos": agendamentos,
        "cidades_sp": cidades_do_dia(notas, dia, itens),
    }


def _brl(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def cidades_do_dia(notas, dia, itens=None, uf="SP"):
    """Notas de venda do dia para cidades de `uf`: cidade, quantidade de notas.

    Nota de venda = a mesma regra do faturamento (rel.notas_de_venda)."""
    if notas is None or notas.empty:
        return pd.DataFrame(columns=["cidade", "notas"])
    n = rel.notas_de_venda(notas, itens).copy() if itens is not None else notas.copy()
    n["dia"] = pd.to_datetime(n["data"], errors="coerce").dt.date
    n = n[(n["dia"] == dia) & (n["uf_dest"].fillna("").str.upper() == uf)]
    if "status" in n:
        n = n[n["status"].fillna("AUTORIZADA") == "AUTORIZADA"]
    if n.empty:
        return pd.DataFrame(columns=["cidade", "notas"])
    contagem = n.groupby(n["cidade_dest"].fillna("?").str.upper())["numero"].nunique()
    return contagem.rename("notas").reset_index().rename(columns={"cidade_dest": "cidade"}).sort_values(
        ["notas", "cidade"], ascending=[False, True]).reset_index(drop=True)


def texto(r, valores=True):
    """Resumo em texto simples, para copiar (WhatsApp, e-mail).

    valores=False (12/11, logística): só quantidades, sem R$ nem assuntos de
    faturamento/transportadoras."""
    if not valores:
        linhas = [f"*Resumo do dia — {r['dia']:%d/%m/%Y}*",
                  f"Notas de venda no dia: {r['notas_venda_dia']} · no mês: {r['notas_venda_mes']}",
                  f"Notas emitidas no dia: {r['emitidas']} · canceladas: {r['canceladas']}"]
        if r.get("cidades_sp") is not None and not r["cidades_sp"].empty:
            linhas.append("Cidades de SP: " + ", ".join(
                f"{c.title()} ({n})" for c, n in zip(r["cidades_sp"]["cidade"], r["cidades_sp"]["notas"])))
        linhas += _linhas_operacao(r)
        return "\n".join(linhas)
    linhas = [f"*Resumo do faturamento — {r['dia']:%d/%m/%Y}*",
              f"Faturamento do dia: {_brl(r['faturamento_dia'])} ({r['notas_venda_dia']} notas de venda)",
              f"No mês: {_brl(r['faturamento_mes'])} ({r['notas_venda_mes']} notas)"
              + (f" · mesmo período do mês anterior: {_brl(r['faturamento_mes_anterior'])}"
                 if r["faturamento_mes_anterior"] else ""),
              f"Notas emitidas no dia: {r['emitidas']} · canceladas: {r['canceladas']}"]
    if r["fitora"]:
        linhas.append(f"Fitora no dia: {r['fitora']['notas']} notas · {_brl(r['fitora']['faturamento'])}")
    pend = {k: v for k, v in r["pendencias"].items() if v}
    linhas.append("Pendências: " + (", ".join(f"{k} {v}" for k, v in pend.items()) if pend else "nenhuma"))
    if r["fila_pendentes"] is not None:
        linhas.append(f"Pedidos na fila para baixar: {len(r['fila_pendentes'])}")
    linhas += _linhas_operacao(r)
    f = r["frete"]
    if f["cotacoes_aguardando"] is not None:
        linhas.append(f"Cotações aguardando resposta: {f['cotacoes_aguardando']}")
    if f.get("sem_resposta"):
        linhas.append(f"Sem resposta há {HORAS_SEM_RESPOSTA} h ou mais: " + ", ".join(
            f"{_nome(t)} ({n})" for t, n in f["sem_resposta"].items()))
    if f["ocorrencias_abertas"] is not None:
        linhas.append(f"Ocorrências com transportadoras em aberto: {f['ocorrencias_abertas']}")
    if f["descontos"]:
        linhas.append("Descontos prometidos: " + ", ".join(
            d["transportadora"].title() + (f" ({_brl(d['valor'])})" if d["valor"] else "") for d in f["descontos"]))
    return "\n".join(linhas)


def _nome(transportadora):
    nome = str(transportadora).strip()
    return nome if len(nome) <= 3 else nome.title()      # TEX fica TEX; KRONOS vira Kronos


def _linhas_operacao(r):
    """Separados não liberados e canhotos faltando (sem R$: entram também no texto da logística)."""
    linhas = []
    s = r.get("separacao")
    if s and (s["separados"] or s["em_separacao"]):
        linhas.append(f"Separados e ainda não liberados para faturamento: {len(s['separados'])}"
                      + (f" ({', '.join(map(str, s['separados']))})" if s["separados"] else "")
                      + (f" · em separação: {s['em_separacao']}" if s["em_separacao"] else ""))
    c = r.get("canhotos")
    if c:
        linhas.append(f"Canhotos do nosso carro atrasados ({avisos_frete.DIAS_CANHOTO}+ dias úteis): {len(c)} ("
                      + ", ".join(str(x["nf"]) for x in c) + ")")
    a = r.get("agendamentos")
    if a:
        linhas.append(f"NFs sem agendamento ({avisos_frete.DIAS_SEM_AGENDAMENTO}+ dia útil): {len(a)} ("
                      + ", ".join(str(x["nf"]) for x in a) + ")")
    return linhas


def dia_padrao(agora=None):
    """Antes das 10h o resumo abre no dia anterior (útil, pulando fim de semana)."""
    agora = agora or pd.Timestamp.now()
    dia = agora.date()
    if agora.hour < 10:
        dia -= timedelta(days=1)
        while dia.weekday() >= 5:
            dia -= timedelta(days=1)
    return dia


def nomes_da_pasta_pedidos():
    return fila.listar_pasta(pasta_pedidos())


def status_robo():
    return fila.status_robo(DATA_DIR / "robo_status.json")
