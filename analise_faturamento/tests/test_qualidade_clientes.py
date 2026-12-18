"""Qualidade de clientes (15/12): regras, ausência de dado do futuro, validação e fotos. Dados fictícios."""
import random
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from dashboard.utils import qualidade_clientes as Q, qualidade_db as QD

HOJE = date(2026, 12, 15)
DOC_A = "11222333000144"        # cliente fictício A (bom pagador)
DOC_B = "55666777000188"        # cliente fictício B


def liq(linhas):
    """linhas: (cliente, nf, vencimento, dias_atraso, valor, situacao, conta)."""
    reg = []
    for cli, nf, venc, dias, valor, sit, conta in linhas:
        reg.append({"cliente": cli, "vencimento": venc, "baixa": venc + timedelta(days=dias), "valor": valor,
                    "documento": str(nf), "nfs": [nf] if nf else [], "situacao": sit, "tipo_cobranca": "",
                    "status": "PAGO", "conta": conta})
    return pd.DataFrame(reg)


def vazio_abertos():
    return {"vencidos": pd.DataFrame(columns=["cli", "valor", "dias", "nf", "vencimento"]),
            "juridico": pd.DataFrame(columns=["cli", "valor", "etapa", "nf", "vencimento"]),
            "a_vencer": pd.DataFrame(columns=["cli", "valor", "d30", "numero", "vencimento"]),
            "pedidos": pd.DataFrame(columns=["cli", "valor", "pedido", "situacao"])}


def bom_pagador(n=10, doc_nf=1000):
    base = HOJE - timedelta(days=400)
    return [("CLIENTE EXEMPLO A LTDA", doc_nf + i, base + timedelta(days=30 * i), 0, 1000.0, "Liquidado", "072")
            for i in range(n)]


def test_faixas_de_atraso():
    assert [Q.faixa(d) for d in (-3, 0, 1, 7, 8, 15, 16, 30, 31)] == [
        "em dia", "em dia", "1 a 7", "1 a 7", "8 a 15", "8 a 15", "16 a 30", "16 a 30", "mais de 30"]


def test_pagos_sem_baixado_filial_e_exemplar():
    linhas = bom_pagador(3) + [
        ("CLIENTE EXEMPLO A LTDA", 2001, HOJE - timedelta(days=60), 0, 500.0, "Baixado", "072"),       # B não é pagamento
        ("CLIENTE EXEMPLO A LTDA", 2002, HOJE - timedelta(days=60), 0, 500.0, "Liquidado", "998"),     # filial
        ("EXEMPLAR COMERCIO", 2003, HOJE - timedelta(days=60), 0, 500.0, "Liquidado", "072"),            # Exemplar
        ("CLIENTE EXEMPLO A LTDA", 2004, HOJE - timedelta(days=60), 20, 500.0, "Liquidado em cartório", "072")]
    doc = {1000 + i: DOC_A for i in range(3)} | {2004: DOC_A}
    pg = Q.pagos(liq(linhas), doc)
    assert sorted(pg["nf"]) == [1000, 1001, 1002, 2004]
    assert set(pg["cli"]) == {"RAIZ:11222333"}
    assert pg.loc[pg["nf"] == 2004, "cartorio"].item()


def test_nome_cortado_da_planilha_casa_pelo_comeco_do_nome():
    notas = pd.DataFrame({"documento_destinatario": [DOC_B], "destinatario": ["DISTRIBUIDORA FICTICIA DE ALIMENTOS SA"]})
    mapa = Q.mapa_nome_raiz(notas)
    linhas = [("DISTRIBUIDORA FICTIC", None, HOJE - timedelta(days=300), 2, 800.0, "Liquidado", "072"),
              ("DIST", None, HOJE - timedelta(days=300), 2, 800.0, "Liquidado", "072")]       # curto demais: não casa
    pg = Q.pagos(liq(linhas), {}, mapa)
    assert sorted(pg["cli"]) == ["NOME:DIST", "RAIZ:55666777"]


def test_variaveis_do_treino_nao_usam_o_futuro():
    """Cada título só vê baixas até 30 dias antes do próprio vencimento."""
    linhas = [("CLIENTE EXEMPLO A LTDA", 3000 + i, date(2025, 1, 10) + timedelta(days=10 * i), 20 if i == 2 else 0,
               100.0, "Liquidado", "072") for i in range(4)]
    pg = Q.pagos(liq(linhas), {3000 + i: DOC_A for i in range(4)})
    a, x = Q.base_de_treino(pg)
    n_visto = np.expm1(a[:, 0]).round().astype(int)
    for (venc, nv) in zip(x["vencimento"], n_visto):
        corte = venc - timedelta(days=Q.DIAS_ANTES_DECISAO)
        esperado = int(sum(b <= corte for b in pg["baixa"]))
        assert nv == esperado


def _base_sintetica(n_cli=120, titulos=14, semente=1):
    """Clientes com propensão própria ao atraso: o modelo tem que achar o padrão e ser validado no tempo."""
    rnd = random.Random(semente)
    linhas, doc = [], {}
    nf = 10000
    for c in range(n_cli):
        p = rnd.choice([0.02, 0.05, 0.3, 0.6])
        raiz = f"{10000000 + c:08d}"
        inicio = date(2024, 1, 5) + timedelta(days=rnd.randint(0, 60))
        for t in range(titulos * 2):
            venc = inicio + timedelta(days=37 * t)
            if venc > HOJE - timedelta(days=50):
                break
            atraso = rnd.randint(9, 40) if rnd.random() < p else rnd.randint(-2, 3)
            linhas.append((f"CLIENTE FICTICIO {c:03d}", nf, venc, atraso, 500.0 + 10 * t, "Liquidado", "072"))
            doc[nf] = raiz + "000100"
            nf += 1
    return Q.pagos(liq(linhas), doc)


def test_treino_valida_no_tempo_e_compara_com_a_regra_simples():
    pg = _base_sintetica()
    m = Q.treinar(pg, HOJE)
    assert "erro" not in m
    assert date.fromisoformat(m["treino"][1]) < date.fromisoformat(m["teste"][0])      # treino antes do teste
    for alvo in ("atraso_7", "atraso_15"):
        a = m["alvos"][alvo]
        assert a["modelo"]["auc"] > 0.7
        assert {"auc", "pr_auc", "brier", "precisao", "recall", "f1"} <= set(a["modelo"])
        assert a["usar"] == (a["modelo"]["auc"] >= a["regra"]["auc"])
        assert len(a["calibracao"]) >= 3 and a["por_trimestre"]


def test_sem_historico_suficiente_nao_treina():
    m = Q.treinar(Q.pagos(liq(bom_pagador(5)), {1000 + i: DOC_A for i in range(5)}), HOJE)
    assert m["erro"] and m["alvos"] == {}
    assert Q.modelo_valido(m, "atraso_7") is None


def _calc(linhas, doc, ab=None, comercial=None):
    pg = Q.pagos(liq(linhas), doc)
    com = comercial if comercial is not None else pd.DataFrame(columns=["numero", "data", "valor", "cli"])
    return Q.calcular(pg, ab or vazio_abertos(), com, {}, None, {}, HOJE).set_index("cli")


def test_bom_pagador_recomendado_e_a_vencer_nao_e_atraso():
    doc = {1000 + i: DOC_A for i in range(10)}
    ab = vazio_abertos()
    ab["a_vencer"] = pd.DataFrame({"cli": ["RAIZ:11222333"], "valor": [900.0], "d30": [True], "numero": [5000],
                                   "vencimento": [HOJE + timedelta(days=20)]})
    r = _calc(bom_pagador(), doc, ab).loc["RAIZ:11222333"]
    assert r["classe"] == Q.RECOMENDADA
    assert r["vencido"] == 0 and r["a_vencer"] == 900.0 and r["dias_vencido"] == 0
    assert r["financeiro"] == 100 and r["confianca"] == Q.CONF_ALTA


@pytest.mark.parametrize("dias,classe", [(3, Q.ATENCAO), (12, Q.CONDICIONADA), (45, Q.NAO)])
def test_vencido_em_aberto_pela_idade(dias, classe):
    doc = {1000 + i: DOC_A for i in range(10)}
    ab = vazio_abertos()
    ab["vencidos"] = pd.DataFrame({"cli": ["RAIZ:11222333"], "valor": [700.0], "dias": [dias], "nf": [6000],
                                   "vencimento": [HOJE - timedelta(days=dias)]})
    assert _calc(bom_pagador(), doc, ab).loc["RAIZ:11222333", "classe"] == classe


def test_juridico_e_acordo():
    doc = {1000 + i: DOC_A for i in range(10)}
    ab = vazio_abertos()
    ab["juridico"] = pd.DataFrame({"cli": ["RAIZ:11222333"], "valor": [5000.0], "etapa": ["Protestado"], "nf": [7000],
                                   "vencimento": [HOJE - timedelta(days=90)]})
    assert _calc(bom_pagador(), doc, ab).loc["RAIZ:11222333", "classe"] == Q.NAO
    ab["juridico"]["etapa"] = ["Confissão de dívida"]
    assert _calc(bom_pagador(), doc, ab).loc["RAIZ:11222333", "classe"] == Q.MANUAL


def test_cliente_novo_com_pedido_vai_para_analise_manual_e_volume_nao_basta():
    ab = vazio_abertos()
    ab["pedidos"] = pd.DataFrame({"cli": ["RAIZ:55666777"], "valor": [80000.0], "pedido": [900001],
                                  "situacao": ["aguardando faturamento"]})
    com = pd.DataFrame({"numero": [1, 2], "data": [HOJE - timedelta(days=10), HOJE - timedelta(days=40)],
                        "valor": [500000.0, 400000.0], "cli": ["RAIZ:55666777"] * 2})
    r = _calc(bom_pagador(), {1000 + i: DOC_A for i in range(10)}, ab, com).loc["RAIZ:55666777"]
    assert r["classe"] == Q.MANUAL                    # comprou muito, mas não tem boleto pago: não é "recomendada"
    assert r["confianca"] == Q.CONF_SEM and r["prob7"] is None
    assert r["comercial"] > 50


def test_cliente_inativo_fica_fora():
    velho = [("CLIENTE ANTIGO LTDA", 8000, HOJE - timedelta(days=800), 0, 100.0, "Liquidado", "072")]
    df = _calc(bom_pagador() + velho, {1000 + i: DOC_A for i in range(10)} | {8000: DOC_B})
    assert "RAIZ:55666777" not in df.index and "RAIZ:11222333" in df.index


def test_piora_recente_vira_atencao():
    linhas = bom_pagador(8) + [("CLIENTE EXEMPLO A LTDA", 1100 + i, HOJE - timedelta(days=60 - 10 * i), 14, 1000.0,
                                "Liquidado", "072") for i in range(3)]
    doc = {1000 + i: DOC_A for i in range(8)} | {1100 + i: DOC_A for i in range(3)}
    r = _calc(linhas, doc).loc["RAIZ:11222333"]
    assert r["piora"] and r["classe"] == Q.ATENCAO


def test_fotos_sem_sobrescrever(tmp_path, monkeypatch):
    monkeypatch.setenv("FATURAMENTO_QUALIDADE_DB", str(tmp_path / "q.db"))
    df = _calc(bom_pagador(), {1000 + i: DOC_A for i in range(10)}).reset_index()
    conn = QD.conectar()
    e1 = QD.gravar(conn, HOJE, df, Q.VERSAO, "teste")
    e2 = QD.gravar(conn, HOJE, df, Q.VERSAO, "teste")       # reprocessar = execução nova
    assert e2 > e1 and QD.ultima_execucao(conn)["id"] == e2
    assert conn.execute("SELECT count(*) FROM fotos").fetchone()[0] == 2 * len(df)
    f = QD.fotos(conn, e2)
    assert f.loc[0, "classe"] == Q.RECOMENDADA and isinstance(f.loc[0, "detalhes"], dict)
    assert len(QD.historico(conn, "RAIZ:11222333")) == 1      # uma linha por dia (a última execução)
    conn.close()


def test_foto_automatica_so_em_dia_util_depois_das_10h(tmp_path, monkeypatch):
    monkeypatch.setenv("FATURAMENTO_QUALIDADE_DB", str(tmp_path / "q.db"))
    assert QD.registrar_do_dia(agora=datetime(2026, 12, 19, 11, 0)) == 0      # sábado
    assert QD.registrar_do_dia(agora=datetime(2026, 12, 15, 9, 0)) == 0       # antes das 10h


def test_foto_fora_da_importacao_um_calculo_por_vez(tmp_path, monkeypatch):
    """16/12: a importação só confere precisa_foto e sobe o cálculo em segundo plano; a trava impede dois juntos."""
    monkeypatch.setenv("FATURAMENTO_QUALIDADE_DB", str(tmp_path / "q.db"))
    seg = datetime(2026, 12, 14, 11, 0)                                       # segunda, 11h
    assert not QD.precisa_foto(datetime(2026, 12, 19, 11, 0))                 # sábado
    assert not QD.precisa_foto(datetime(2026, 12, 14, 9, 0))                  # antes das 10h
    assert QD.precisa_foto(seg)                                               # banco nem existe ainda
    assert QD.pegar_trava()
    assert not QD.pegar_trava() and not QD.precisa_foto(seg)                  # já tem um cálculo rodando
    chamou = []
    from dashboard.utils import qualidade_fontes as QF
    monkeypatch.setattr(QF, "calcular_hoje", lambda hoje: chamou.append(hoje))
    assert QD.registrar_do_dia(agora=seg) == 0 and not chamou                 # não calcula com a trava presa
    QD.soltar_trava()
    import os
    QD.pegar_trava()
    velho = datetime(2026, 12, 14, 9, 0).timestamp()                          # trava esquecida (PC desligou)
    os.utime(QD.caminho_trava(), (velho, velho))
    assert QD.pegar_trava()                                                   # trava velha é trocada
    QD.soltar_trava()
