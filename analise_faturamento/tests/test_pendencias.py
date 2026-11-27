"""Contagem das pendências (bolinhas das abas e aviso do menu lateral, 10/11)."""

import pandas as pd

from dashboard.utils import pendencias


def _dados(**mudar):
    vazio = pd.DataFrame(columns=["situacao"])
    d = {
        "boletos": vazio, "boletos_hoje": vazio,
        "execucoes_problema": pd.DataFrame(columns=["inicio"]), "ultima_ok": "2026-11-10T09:00:00",
        "erros_arquivos": pd.DataFrame(), "buracos": pd.DataFrame(columns=["quantidade"]),
        "atualizacao": {"alerta": None}, "fora_fretes": pd.DataFrame(), "problemas_cnab": 0,
    }
    d.update(mudar)
    return d


def test_sem_pendencias():
    assert sum(pendencias.contagens(_dados()).values()) == 0


def test_conta_o_que_e_para_fazer():
    cont = pendencias.contagens(_dados(
        boletos=pd.DataFrame({"situacao": ["sem boleto", "ok", "quantidade diferente", "condição sem boleto"]}),
        boletos_hoje=pd.DataFrame({"situacao": ["sem boleto", "sem boleto"]}),
        # falha das 08:00 já resolvida pela importação ok das 09:00; a das 09:30 ainda não
        execucoes_problema=pd.DataFrame({"inicio": ["2026-11-10T08:00:00", "2026-11-10T09:30:00"]}),
        erros_arquivos=pd.DataFrame({"nome": ["x.xml"]}),
        buracos=pd.DataFrame({"quantidade": [1, 3]}),
        atualizacao={"alerta": "Importação parada há 2 h"},
        fora_fretes=pd.DataFrame({"numero": [1, 2]}),
        problemas_cnab=1,
        # 13/11: conferido e "baixando de novo" não contam
        pedidos_nf=pd.DataFrame({"situacao": ["pedido diferente da NF", "pedido não baixado", "conferido",
                                              "baixando de novo"]}),
    ))
    assert cont == {"Erros da importação": 2, "Buracos na numeração": 4, "Boletos pendentes": 4,
                    "Atualizações": 1, "Fora da aba Fretes": 2, "CNAB x boletos": 1, "Pedido x NF": 2}
