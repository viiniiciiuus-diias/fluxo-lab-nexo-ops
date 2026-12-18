"""Previsão de faturamento (27/11): modelo com série sintética."""
import numpy as np
import pytest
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
    assert pm["p10"] < pm["p50"] < pm["p90"] and pm["dias_uteis"] >= 18     # 08/12: feriados saem (nov/26 tem 19)
    bt = P.backtest(s)
    assert set(bt["Dia útil"]) <= set(P.CORTES_BACKTEST) and len(bt) > 0
    resumo = P.resumo_backtest(bt)
    assert all(0 <= erro < 100 and 0 <= dentro <= 100 for erro, dentro, _ in resumo.values())
    assert len(P.humor_dos_meses(s)) >= 3
    assert P.serie_diaria(pd.DataFrame(columns=["numero", "data", "valor_total"]),
                          pd.DataFrame(columns=["numero", "tipo_operacao", "valor_liquido"])).empty


def test_feriado_nao_e_dia_util_e_nao_entra_no_sorteio(tmp_path, monkeypatch):
    """08/12: feriado sai dos dias úteis; o zero do feriado não entra no sorteio; feriado com venda fica na série."""
    arq = tmp_path / "feriados.txt"
    arq.write_text("# comentário\n2026-04-21  Tiradentes\n2026-05-01 Trabalho\nlixo\n", encoding="utf-8")
    monkeypatch.setattr(P, "CAMINHO_FERIADOS", arq)
    assert list(P.feriados()) == [pd.Timestamp("2026-04-21"), pd.Timestamp("2026-05-01")]
    abril = P.dias_uteis("2026-04-01", "2026-04-30")
    assert pd.Timestamp("2026-04-21") not in abril and len(abril) == 21
    s = pd.Series(100.0, index=pd.bdate_range("2026-03-02", "2026-05-29"))
    s[pd.Timestamp("2026-04-21")] = 0.0
    pools, todos = P._pools(s)
    assert (todos > 0).all()                                             # o zero do feriado ficou fora
    monkeypatch.setattr(P, "CAMINHO_FERIADOS", tmp_path / "nao_existe.txt")
    assert len(P.dias_uteis("2026-04-01", "2026-04-30")) == 22         # sem arquivo: segunda a sexta


def test_wape_pesa_pelo_tamanho():
    assert P.wape([110, 50], [100, 100]) == 30.0


def test_previsoes_gravadas_uma_vez_por_dia_e_placar(tmp_path):
    from dashboard.utils import previsoes_db as PDB
    banco = tmp_path / "previsoes.db"
    s = _serie(meses=8, inicio="2026-03-02")
    dia = pd.Timestamp("2026-09-10")                                   # quinta, dia útil
    assert not PDB.ja_gravou(dia, banco)
    assert PDB.gravar(s, dia, banco) == 2                              # mês e próximo mês
    assert PDB.gravar(s, dia, banco) == 0                              # mesmo dia: não grava de novo
    assert PDB.ja_gravou(dia, banco)
    assert PDB.gravar(s, pd.Timestamp("2026-09-12"), banco) == 0       # sábado: nada
    # a previsão é "da manhã": dados do próprio dia não mudam o resultado
    s2 = s.copy()
    s2[dia] = s2[dia] * 10
    assert PDB.previsoes_do_dia(s2, dia)[0]["p50"] == PDB.previsoes_do_dia(s, dia)[0]["p50"]
    g = PDB.ler(banco)
    assert set(g["alvo"]) == {"mes", "proximo_mes"} and set(g["mes_ref"]) == {"2026-09", "2026-10"}
    assert PDB.placar(g, s, hoje="2026-09-20").empty                   # setembro ainda aberto
    pl = PDB.placar(g, s, hoje="2026-11-05")                           # setembro e outubro fechados
    real_set = float(s[(s.index >= "2026-09-01") & (s.index <= "2026-09-30")].sum())
    assert len(pl) == 2 and pl.loc[pl["alvo"] == "mes", "real"].iloc[0] == pytest.approx(real_set)
    r = PDB.resumo_placar(pl)
    assert set(r["alvo"]) == {"mes", "proximo_mes"} and (r["wape"] >= 0).all()
    assert PDB.ler(tmp_path / "nao_existe.db").empty
