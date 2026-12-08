"""02/12 (usuário): card "Erros da importação" conta só as falhas que ainda não se resolveram."""
from datetime import datetime, timedelta

import pandas as pd

from dashboard.utils import pendencias


def test_falha_seguida_de_importacao_ok_nao_conta():
    agora = datetime.now()
    iso = lambda m: (agora - timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731
    falhas = pd.DataFrame({
        "id": [1, 2, 3, 4],
        "inicio": [iso(600), iso(300), iso(30), iso(5)],
        "situacao": ["falhou", "fonte inacessível", "falhou", "em andamento"],
    })
    d = {"execucoes_problema": falhas, "ultima_ok": iso(100)}   # importação ok há 100 min
    pend = pendencias.falhas_sem_solucao(d)
    assert list(pend["id"]) == [3]          # 1 e 2 resolvidas; 4 está rodando agora (< 15 min)
    assert pendencias.falhas_sem_solucao({"execucoes_problema": falhas.iloc[0:0], "ultima_ok": None}).empty
