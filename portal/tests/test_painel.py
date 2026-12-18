"""Tela inicial "centro de comando" (14/12): o resumo respeita as permissões e não inventa número."""
import json
from datetime import date, datetime, timedelta

from servidor import config, painel


def _dados(dia=date(2026, 12, 14)):
    serie = {(dia - timedelta(days=i)).isoformat(): 1000.0 * (i % 5) for i in range(1, 60)}
    return {
        "versao": 1, "gerado_em": datetime(2026, 12, 14, 10, 0).isoformat(), "dia": dia.isoformat(),
        "numeros": {"faturamento_dia": 500.0, "notas_venda_dia": 1, "faturamento_mes": 20000.0,
                    "notas_venda_mes": 9, "mes_anterior_mesmo_periodo": 10000.0, "mes_anterior_total": 50000.0},
        "serie": serie,
        "previsao": {"p10": 30000.0, "p50": 40000.0, "p90": 60000.0, "feita_em": "2026-12-08"},
        "notas_hoje": {"emitidas": 2, "canceladas": 0},
        "pedidos": {"aguardando_separacao": 3, "separados": 1, "prontos": 2, "aguardando_agendamento": 0,
                    "agendados_depois": 0, "faturados_hoje": 1},
        "liberacoes": {"novos": [], "urgentes": [], "atrasados": []},
        "pendencias": [{"nome": "CNAB x boletos", "chave": "cnab", "qtd": 4}],
        "atualizacao": {"alerta": False, "minutos_desde_ok": 3, "ultima_ok": "2026-12-14T09:57:00"},
        "operacao": {}, "robo": None, "atividade": [], "erros": {},
    }


def test_valores_em_reais_so_com_a_permissao_do_faturamento():
    agora = datetime(2026, 12, 14, 10, 5)
    com = painel.vista(["faturamento/inicio", "faturamento/Faturar"], dados=_dados(), agora=agora)
    assert com["mes"]["valor"] == "R$ 20.000,00" and com["mes"]["variacao"] == 100
    assert com["grafico"] and com["calor"]
    sem = painel.vista(["faturamento/Separacao_de_Pedidos"], dados=_dados(), agora=agora)
    assert "mes" not in sem and "grafico" not in sem
    assert "R$" not in json.dumps(sem, ensure_ascii=False)
    assert sem["fluxo"]["url"] == "/faturamento/Separacao_de_Pedidos"


def test_avisos_so_das_paginas_liberadas_e_retrato_velho():
    agora = datetime(2026, 12, 14, 10, 40)
    sem_saude = painel.vista(["faturamento/inicio"], dados=_dados(), agora=agora)
    assert not any("CNAB" in a["titulo"] for a in sem_saude["avisos"])
    com_saude = painel.vista([config.permissao_pagina("faturamento", "Saude_dos_Dados")], dados=_dados(), agora=agora)
    assert any("CNAB" in a["titulo"] for a in com_saude["avisos"])
    assert com_saude["velho"] is True          # 40 min: a tela avisa que os números estão parados


def test_sem_retrato_a_tela_fica_so_com_o_catalogo(tmp_path):
    assert painel.vista(["faturamento/inicio"], dados={}) is None
    assert painel.ler(tmp_path / "nao_existe.json") is None
