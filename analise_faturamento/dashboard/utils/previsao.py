"""Previsão de faturamento (27/11, pedido do usuário: "algum modelo de previsão de faturamento, coisas que um cientista
de dados faria e não um analista").

O que um analista faria: "já faturei X em N dias, então no mês dá X / N × dias do mês". Isso ignora que o faturamento
diário oscila muito (um pedido grande dobra o dia) e que cada dia da semana tem um padrão. Aqui:

1. **Simulação de Monte Carlo com bootstrap por dia da semana.** Para os dias úteis que faltam no mês, o modelo sorteia
   valores reais de dias úteis recentes (janela de 120 dias úteis), sempre do MESMO dia da semana (segunda sorteia entre
   segundas...). Repete 5.000 vezes e olha a distribuição do total do mês: P10 (pessimista: 90% das simulações deram mais
   que isso), P50 (o provável, a mediana) e P90 (otimista). Bootstrap = reamostrar o próprio histórico, sem supor que o
   faturamento segue uma curva "normal" (não segue: tem cauda de pedidos grandes).
2. **Backtest (validação no passado).** Para cada mês já fechado, o modelo é rodado como se fosse o dia 5, 10 e 15 útil
   daquele mês, usando só os dados de ANTES desse dia, e o resultado é comparado com o que realmente fechou. Daí saem o erro
   médio (MAPE) e quantas vezes o real ficou dentro da faixa P10–P90. Um modelo sem validação é só um palpite bonito.
   **Melhoria testada no backtest (27/11):** o sorteio dia a dia sozinho achava a faixa estreita demais (o real caía dentro
   em 50% a 83% das vezes, o certo seria ~80%), porque o "humor" de cada mês muda (set/out fracos). Agora cada simulação
   sorteia também um multiplicador do mês, tirado de quanto cada mês passado ficou acima/abaixo da média dos 4 anteriores.
   Erro médio caiu de 24/19/14% para 20/16/12,5% (5º/10º/15º dia útil) e o real ficou na faixa em 83% das vezes nos três.
   Testado e descartado: puxar o resto do mês pelo ritmo do próprio mês (piorou: um começo de mês forte ou fraco não se
   mantém). Com só 6 meses para validar, os números são indicativos.
3. **Carteira (informação antecipada).** Pedidos liberados e ainda sem NF são faturamento que já está a caminho; aparecem
   ao lado da previsão.
Limites (ditos na tela): só ~9 meses de histórico (sem efeito de ano/sazonalidade anual), sem feriados no calendário
(dia útil = segunda a sexta), e o futuro é parecido com os últimos 120 dias úteis.
"""
from datetime import date

import numpy as np
import pandas as pd

from . import relatorios as rel

JANELA_DIAS_UTEIS = 120
SIMULACOES = 5000
SEMENTE = 42
CORTES_BACKTEST = (5, 10, 15)


def serie_diaria(notas, itens):
    """Faturamento (valor cobrado) por dia útil, do 1º dia com venda até o último; dia útil sem nota = 0."""
    n = rel._normalizar_notas(notas)
    i = rel._normalizar_itens(itens)
    vendas = rel.notas_de_venda(n, i)
    if vendas.empty:
        return pd.Series(dtype=float)
    cobrado = rel.valor_cobrado_por_nota(vendas, i)
    v = vendas.assign(valor=vendas["numero"].map(cobrado).astype(float), dia=vendas["data"].dt.normalize())
    por_dia = v.groupby("dia")["valor"].sum()
    dias = pd.bdate_range(por_dia.index.min(), por_dia.index.max())
    serie = por_dia.reindex(dias.union(por_dia.index), fill_value=0.0)
    return serie.astype(float)


def dias_uteis(inicio, fim):
    return pd.bdate_range(pd.Timestamp(inicio), pd.Timestamp(fim))


def _pools(historico, janela=JANELA_DIAS_UTEIS):
    """Valores dos últimos `janela` dias úteis, separados por dia da semana (0 = segunda)."""
    h = historico[historico.index.dayofweek < 5].tail(janela)
    pools = {d: h[h.index.dayofweek == d].to_numpy() for d in range(5)}
    todos = h.to_numpy()
    return {d: (p if len(p) >= 4 else todos) for d, p in pools.items()}, todos


def humor_dos_meses(historico):
    """Quanto cada mês passado ficou acima/abaixo da média dos 4 anteriores (média por dia útil), normalizado para média 1.
    Vazio se houver menos de 3 meses para comparar."""
    if historico.empty:
        return np.array([])
    uteis = historico[historico.index.dayofweek < 5]
    total = uteis.resample("MS").sum()
    dias = uteis.resample("MS").count()
    por_dia = (total / dias.replace(0, np.nan)).dropna()
    razao = (por_dia / por_dia.rolling(4, min_periods=2).mean().shift(1)).dropna()
    razao = razao[np.isfinite(razao) & (razao > 0)]
    return (razao / razao.mean()).to_numpy() if len(razao) >= 3 else np.array([])


def simular(historico, dias_futuros, n=SIMULACOES, semente=SEMENTE, janela=JANELA_DIAS_UTEIS):
    """Matriz (n simulações x dias futuros): valores sorteados do histórico pelo dia da semana, cada simulação
    multiplicada pelo "humor" sorteado de um mês passado (incerteza de o mês todo ser mais forte ou mais fraco)."""
    rng = np.random.default_rng(semente)
    pools, todos = _pools(historico, janela)
    if len(todos) == 0 or len(dias_futuros) == 0:
        return np.zeros((n, len(dias_futuros)))
    colunas = [rng.choice(pools.get(d.dayofweek, todos), size=n, replace=True) for d in dias_futuros]
    sim = np.column_stack(colunas)
    humor = humor_dos_meses(historico)
    if len(humor):
        sim = sim * rng.choice(humor, size=n)[:, None]
    return sim


def prever_mes(serie, hoje=None, **k):
    """Fechamento do mês de `hoje`. Os dias úteis antes de hoje estão completos; hoje conta como "em andamento" (o que já
    saiu hoje é piso do dia). Devolve dict com faturado, p10/p50/p90, dias e a matriz acumulada para o gráfico."""
    hoje = pd.Timestamp(hoje or date.today()).normalize()
    inicio, fim = hoje.replace(day=1), (hoje + pd.offsets.MonthEnd(0)).normalize()
    no_mes = serie[(serie.index >= inicio) & (serie.index <= hoje)]
    faturado = float(no_mes.sum())
    hoje_valor = float(serie.get(hoje, 0.0))
    historico = serie[serie.index < hoje]
    futuros = dias_uteis(hoje, fim) if hoje.dayofweek < 5 else dias_uteis(hoje + pd.Timedelta(days=1), fim)
    sim = simular(historico, futuros, **k)
    if len(futuros) and futuros[0] == hoje:       # hoje: o simulado não pode ser menos do que já saiu
        sim[:, 0] = np.maximum(sim[:, 0] - hoje_valor, 0.0)
    totais = faturado + sim.sum(axis=1) if sim.size else np.full(SIMULACOES, faturado)
    p10, p50, p90 = np.percentile(totais, [10, 50, 90])
    return {"inicio": inicio, "fim": fim, "faturado": faturado, "p10": float(p10), "p50": float(p50), "p90": float(p90),
            "dias_uteis_mes": len(dias_uteis(inicio, fim)), "dias_passados": int((dias_uteis(inicio, fim) < hoje).sum()),
            "dias_restantes": len(futuros), "futuros": futuros, "simulacao": sim,
            "ritmo_simples": faturado / max(int((dias_uteis(inicio, fim) < hoje).sum()), 1) * len(dias_uteis(inicio, fim))}


def prever_proximo_mes(serie, hoje=None, **k):
    """Faturamento do mês seguinte inteiro, pelo mesmo sorteio (P10/P50/P90)."""
    hoje = pd.Timestamp(hoje or date.today()).normalize()
    inicio = (hoje + pd.offsets.MonthBegin(1)).normalize()
    fim = (inicio + pd.offsets.MonthEnd(0)).normalize()
    dias = dias_uteis(inicio, fim)
    totais = simular(serie[serie.index < hoje], dias, **k).sum(axis=1)
    p10, p50, p90 = np.percentile(totais, [10, 50, 90])
    return {"inicio": inicio, "fim": fim, "p10": float(p10), "p50": float(p50), "p90": float(p90), "dias_uteis": len(dias)}


def backtest(serie, cortes=CORTES_BACKTEST, n=2000):
    """Para cada mês fechado com histórico antes dele, previsão feita no dia útil `c` do mês x o que fechou."""
    linhas = []
    if serie.empty:
        return pd.DataFrame(columns=["Mês", "Dia útil", "Previsto (P50)", "P10", "P90", "Real", "Erro %", "Dentro da faixa"])
    primeiro = serie.index.min()
    ultimo_fechado = (serie.index.max().replace(day=1) - pd.Timedelta(days=1)).normalize()
    meses = pd.date_range(primeiro + pd.offsets.MonthBegin(1), ultimo_fechado, freq="MS")
    for mes in meses:
        fim = (mes + pd.offsets.MonthEnd(0)).normalize()
        real = float(serie[(serie.index >= mes) & (serie.index <= fim)].sum())
        uteis = dias_uteis(mes, fim)
        for c in cortes:
            if c >= len(uteis) or (serie.index < mes).sum() < 40:      # precisa de histórico antes
                continue
            corte = uteis[c]                                             # previsão feita na manhã deste dia
            r = prever_mes(serie[serie.index < corte], hoje=corte, n=n)
            linhas.append({"Mês": mes.strftime("%m/%Y"), "Dia útil": c, "Previsto (P50)": r["p50"], "P10": r["p10"],
                           "P90": r["p90"], "Real": real, "Erro %": (r["p50"] - real) / real * 100 if real else None,
                           "Dentro da faixa": r["p10"] <= real <= r["p90"]})
    return pd.DataFrame(linhas)


def resumo_backtest(bt):
    """{dia útil: (erro médio absoluto %, % dentro da faixa, nº de meses)}."""
    if bt.empty:
        return {}
    return {int(c): (float(g["Erro %"].abs().mean()), float(g["Dentro da faixa"].mean() * 100), len(g))
            for c, g in bt.groupby("Dia útil")}


def carteira(conn, hoje=None):
    """Valor dos pedidos em aberto (sem NF) por situação: o que já está a caminho do faturamento."""
    from . import separacao as sep
    q = sep.quadro(conn, hoje or date.today())
    if q.empty:
        return pd.DataFrame(columns=["Situação", "Pedidos", "Valor"])
    a = sep.em_aberto(q)
    g = a.groupby("situacao").agg(Pedidos=("pedido", "nunique"), Valor=("valor_pedido", "sum")).reset_index()
    return g.rename(columns={"situacao": "Situação"}).sort_values("Valor", ascending=False).reset_index(drop=True)


def faixa_acumulada(prev):
    """DataFrame dia a dia (dias que faltam): P10/P50/P90 do acumulado do mês, para o gráfico em leque."""
    sim = prev["simulacao"]
    if sim.size == 0:
        return pd.DataFrame(columns=["dia", "p10", "p50", "p90"])
    acum = prev["faturado"] + np.cumsum(sim, axis=1)
    q = np.percentile(acum, [10, 50, 90], axis=0)
    return pd.DataFrame({"dia": prev["futuros"], "p10": q[0], "p50": q[1], "p90": q[2]})
