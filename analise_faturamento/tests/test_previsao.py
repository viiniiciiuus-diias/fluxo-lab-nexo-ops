"""Previsão de faturamento (27/11): modelo com série sintética."""
import numpy as np
import pandas as pd

from dashboard.utils import previsao as P


def _serie(meses=8, inicio="2026-03-02"):
    rng = np.random.default_rng(1)
    dias = pd.bdate_range(inicio, periods=meses * 21)
    base = np.where(dias.dayofweek == 2, 120_000, 70_000)              # quarta é dia forte
    return pd.Series(base * rng.lognormal(0, 0.4, len(dias)), index=dias)


def test_previsao_do_mes_tem_faixa_e_respeita_o_ja_faturado():
    s = _serie()
    hoje = s.index[-8]                                                   # meio de um mês
    r = P.prever_mes(s[s.index <= hoje], hoje=hoje)
    assert r["p10"] <= r["p50"] <= r["p90"]
    assert r["p10"] >= r["faturado"]                                     # o que já entrou é piso
    assert r["dias_restantes"] == len(P.dias_uteis(hoje, r["fim"]))
    assert P.prever_mes(s[s.index <= hoje], hoje=hoje)["p50"] == r["p50"]   # semente fixa: reproduzível
    f = P.faixa_acumulada(r)
    assert len(f) == r["dias_restantes"] and (f["p10"] <= f["p90"]).all()


def test_proximo_mes_e_backtest():
    s = _serie()
    pm = P.prever_proximo_mes(s, hoje=s.index[-1])
    assert pm["p10"] < pm["p50"] < pm["p90"] and pm["dias_uteis"] >= 20
    bt = P.backtest(s)
    assert set(bt["Dia útil"]) <= set(P.CORTES_BACKTEST) and len(bt) > 0
    resumo = P.resumo_backtest(bt)
    assert all(0 <= erro < 100 and 0 <= dentro <= 100 for erro, dentro, _ in resumo.values())
    assert len(P.humor_dos_meses(s)) >= 3
    assert P.serie_diaria(pd.DataFrame(columns=["numero", "data", "valor_total"]),
                          pd.DataFrame(columns=["numero", "tipo_operacao", "valor_liquido"])).empty
