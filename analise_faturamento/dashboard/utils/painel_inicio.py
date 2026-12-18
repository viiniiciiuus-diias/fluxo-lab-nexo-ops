"""Resumo para a TELA INICIAL do portal (14/12, pedido do usuário: "centro de comando").

O portal (Flask) não importa código deste projeto (regra do ecossistema). Por isso este módulo monta um retrato
pronto, `data/painel_inicio.json`, e o portal só LÊ o arquivo:

- gravado pela importação automática (de 5 em 5 min, no fim do ciclo) e pelo `scripts/painel_inicio.py`;
- todas as contas são as que já existem nas páginas (nenhuma regra nova): faturamento = `resumo_dia.faturamento`
  (valor cobrado, a mesma do Resumo do dia), série diária = `previsao.serie_diaria`, listas de pedidos =
  `etapas_faturar.montar_etapas` (os cards do Faturar), pendências = `pendencias.contagens` (as bolinhas da Saúde
  dos dados), liberações = `liberacoes.avisos`, fretes = `resumo_dia.dados_frete` e `avisos_canhoto_e_agenda`;
- a tela inicial abre na hora (só lê um arquivo de poucos KB), em vez de refazer essas contas a cada visita.

O arquivo tem valores e nomes de clientes: fica em data/ (fora do Git), lido só pelo portal desta máquina, que
mostra a cada pessoa só o que o perfil dela pode abrir.
"""

import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .paths import DATA_DIR, DB_PATH

ARQUIVO = DATA_DIR / "painel_inicio.json"
VERSAO = 1
DIAS_SERIE = 84            # 12 semanas no mapa de calor
MAX_ATIVIDADE = 9


def _ro(caminho=None):
    return closing(sqlite3.connect(f"file:{caminho or DB_PATH}?mode=ro", uri=True, timeout=30))


def _seguro(nome, erros, f, *a, **k):
    """Uma parte que falha não derruba o retrato: fica None e o motivo vai em `erros` (a tela avisa)."""
    try:
        return f(*a, **k)
    except Exception as exc:  # noqa: BLE001
        erros[nome] = f"{type(exc).__name__}: {exc}"[:300]
        return None


# --------------------------------------------------------------------------- partes
def _numeros(notas, itens, hoje):
    from . import resumo_dia
    fat_dia, n_dia = resumo_dia.faturamento(notas, itens, hoje, hoje)
    fat_mes, n_mes = resumo_dia.faturamento(notas, itens, hoje.replace(day=1), hoje)
    ant_fim = hoje.replace(day=1) - timedelta(days=1)
    ant_ini = ant_fim.replace(day=1)
    fat_ant, _ = resumo_dia.faturamento(notas, itens, ant_ini, ant_ini.replace(day=min(hoje.day, ant_fim.day)))
    fat_ant_total, _ = resumo_dia.faturamento(notas, itens, ant_ini, ant_fim)
    return {"faturamento_dia": fat_dia, "notas_venda_dia": n_dia, "faturamento_mes": fat_mes, "notas_venda_mes": n_mes,
            "mes_anterior_mesmo_periodo": fat_ant, "mes_anterior_total": fat_ant_total,
            "mes_anterior": ant_ini.strftime("%Y-%m")}


def _serie(notas, itens, hoje):
    """Faturamento por dia (dias úteis e dias com venda) das últimas 12 semanas e dos meses atual e anterior."""
    from . import previsao as P
    s = P.serie_diaria(notas, itens)
    if s.empty:
        return {}
    ini = min(pd.Timestamp(hoje) - pd.Timedelta(days=DIAS_SERIE), pd.Timestamp(hoje.replace(day=1)) - pd.offsets.MonthBegin(1))
    s = s[(s.index >= ini) & (s.index <= pd.Timestamp(hoje))]
    return {d.strftime("%Y-%m-%d"): round(float(v), 2) for d, v in s.items()}


def _previsao(hoje):
    """Última previsão gravada para o mês atual (data/previsoes.db, só leitura). None se não houver."""
    from . import previsoes_db
    caminho = previsoes_db.caminho()
    if not Path(caminho).exists():
        return None
    with _ro(caminho) as c:
        r = c.execute("""SELECT feita_em, p10, p50, p90 FROM previsoes WHERE alvo = 'mes' AND mes_ref = ?
                         ORDER BY feita_em DESC, id DESC LIMIT 1""", (hoje.strftime("%Y-%m"),)).fetchone()
    return dict(zip(("feita_em", "p10", "p50", "p90"), r)) if r else None


def _pedidos(hoje):
    from . import etapas_faturar as ef
    _, quadro, msgs, cond, ev = ef.ler_dados(hoje)
    _, separados, prontos, aguardando, faturados, esperando, depois = ef.montar_etapas(
        quadro, msgs, cond, ev, ef.ler_obs(), ef.ler_agendamentos(quadro), ef.ler_esperando_agendamento(),
        ef.ler_datas_agendamento(quadro), dia=hoje)
    return {"aguardando_separacao": len(aguardando), "separados": len(separados), "prontos": len(prontos),
            "aguardando_agendamento": len(esperando), "agendados_depois": len(depois), "faturados_hoje": len(faturados)}


def _liberacoes(agora):
    from . import liberacoes as lib
    with _ro() as c:
        a = lib.avisos(c, agora)

    def curto(r):
        return {"numero": int(r["numero"]), "tipo": r.get("tipo") or "", "urgente": bool(r.get("urgente")),
                "liberado_em": str(r.get("liberado_em") or "")}
    return {k: [curto(r) for r in v] for k, v in a.items()}


def _pendencias(hoje):
    """[{nome, chave, qtd}] das abas da Saúde dos dados com a chave da aba (o portal respeita a liberação por aba)."""
    from . import pendencias
    cont = pendencias.contagens(pendencias.carregar(hoje.replace(day=1), hoje, hoje))
    chaves = {nome: chave for chave, nome in pendencias.ABAS_SAUDE}
    return [{"nome": n, "chave": chaves.get(n, ""), "qtd": int(q)} for n, q in cont.items()]


def _atualizacao(agora):
    from . import saude
    with _ro() as c:
        s = saude.situacao_atualizacao(c, agora)
    return {"alerta": s.get("alerta"), "minutos_desde_ok": s.get("minutos_desde_ok"),
            "ultima_ok": (s.get("ultima_ok") or {}).get("fim")}


def _hoje_notas(hoje):
    from . import saude
    with _ro() as c:
        emitidas, _ = saude.notas_do_dia(c, hoje)
        canc = saude.canceladas(c, hoje, hoje)
    return {"emitidas": int(len(emitidas)), "canceladas": int(len(canc))}


def _operacao(hoje, agora):
    from . import canhotos, resumo_dia
    with _ro() as c:
        sepr = resumo_dia.separados_nao_liberados(c, hoje=hoje)
        canh, agend = resumo_dia.avisos_canhoto_e_agenda(c, hoje, canhotos.na_pasta())
    frete = resumo_dia.dados_frete(agora=agora)
    sem_resp = frete.get("sem_resposta") or {}
    return {"separados_nao_liberados": len(sepr["separados"]), "em_separacao": sepr["em_separacao"],
            "canhotos_atrasados": None if canh is None else len(canh),
            "sem_agendamento": None if agend is None else len(agend),
            "cotacoes_aguardando": frete.get("cotacoes_aguardando"),
            "sem_resposta": sum(sem_resp.values()), "sem_resposta_por": sem_resp,
            "ocorrencias_abertas": frete.get("ocorrencias_abertas")}


def _robo():
    from . import fila_pedidos as fila
    s = fila.status_robo(DATA_DIR / "robo_status.json")
    return {"estado": s.get("estado"), "mensagem": s.get("mensagem")}


def _atividade(agora):
    """Últimos acontecimentos: NFs emitidas, liberações, pedidos liberados pela logística e a última leitura dos XMLs."""
    from . import liberacoes as lib
    desde = (agora - timedelta(days=3)).isoformat(timespec="seconds")
    ev = []
    with _ro() as c:
        for numero, data, dest, valor, status in c.execute(
                """SELECT numero, data, destinatario, valor_total, status FROM notas
                   WHERE substr(data, 1, 19) >= ? AND cnpj_emitente = '11444777000161'
                   ORDER BY data DESC LIMIT ?""", (desde, MAX_ATIVIDADE)):
            ev.append({"quando": str(data)[:19], "tipo": "nf", "titulo": f"NF {int(numero)} emitida"
                       + (" (cancelada)" if status == "CANCELADA" else ""),
                       "detalhe": (dest or "").strip()[:48], "valor": float(valor or 0)})
        tabelas = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "liberacoes_eventos" in tabelas:
            for numero, acao, quando, detalhe in c.execute(
                    """SELECT numero, acao, quando, detalhe FROM liberacoes_eventos WHERE quando >= ?
                       ORDER BY quando DESC LIMIT ?""", (desde, MAX_ATIVIDADE)):
                ev.append({"quando": str(quando)[:19], "tipo": "liberacao",
                           "titulo": f"Pedido {numero}: {lib.ACOES.get(acao, acao).lower()}", "detalhe": detalhe or ""})
        if "separacao_eventos" in tabelas:
            for pedido, quando in c.execute(
                    """SELECT numero, registrado_em FROM separacao_eventos WHERE etapa = 'entregue' AND desfeito_em IS NULL
                       AND registrado_em >= ? ORDER BY registrado_em DESC LIMIT ?""", (desde, MAX_ATIVIDADE)):
                ev.append({"quando": str(quando)[:19], "tipo": "separacao",
                           "titulo": f"Pedido {pedido} liberado para faturar", "detalhe": "separado e conferido pela logística"})
        r = c.execute("""SELECT fim, notas_novas FROM execucoes_importacao WHERE situacao = 'ok' AND notas_novas > 0
                         ORDER BY id DESC LIMIT 1""").fetchone()
        if r and r[0]:
            ev.append({"quando": str(r[0])[:19], "tipo": "importacao", "titulo": f"{r[1]} NF(s) nova(s) lida(s) da TEMP BKP",
                       "detalhe": "importação automática"})
    ev.sort(key=lambda e: e["quando"], reverse=True)
    return ev[:MAX_ATIVIDADE]


# --------------------------------------------------------------------------- montar e gravar
def montar(agora=None):
    from . import db
    agora = agora or datetime.now()
    hoje = agora.date()
    erros = {}
    notas, itens, _, _ = db.carregar_dataframes()
    return {
        "versao": VERSAO, "gerado_em": agora.isoformat(timespec="seconds"), "dia": hoje.isoformat(),
        "numeros": _seguro("numeros", erros, _numeros, notas, itens, hoje),
        "serie": _seguro("serie", erros, _serie, notas, itens, hoje) or {},
        "previsao": _seguro("previsao", erros, _previsao, hoje),
        "notas_hoje": _seguro("notas_hoje", erros, _hoje_notas, hoje),
        "pedidos": _seguro("pedidos", erros, _pedidos, hoje),
        "liberacoes": _seguro("liberacoes", erros, _liberacoes, agora),
        "pendencias": _seguro("pendencias", erros, _pendencias, hoje),
        "atualizacao": _seguro("atualizacao", erros, _atualizacao, agora),
        "operacao": _seguro("operacao", erros, _operacao, hoje, agora),
        "robo": _seguro("robo", erros, _robo),
        "atividade": _seguro("atividade", erros, _atividade, agora) or [],
        "erros": erros,
    }


def gravar(dados=None, arquivo=None):
    """Grava de uma vez (arquivo temporário + troca), para o portal nunca ler um arquivo pela metade."""
    arquivo = Path(arquivo or ARQUIVO)
    dados = dados if dados is not None else montar()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=arquivo.parent, prefix=".painel_", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, default=str)
    os.replace(tmp, arquivo)
    return arquivo
