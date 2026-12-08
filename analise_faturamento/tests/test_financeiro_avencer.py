"""Boletos a vencer e relatório Financeiro (02/12, pedido do usuário). Dados sintéticos (nenhum dado real)."""

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from utils import financeiro as F, relatorio_financeiro as RF, relatorios as rel  # noqa: E402

HOJE = date(2026, 12, 3)


def _dups():
    return pd.DataFrame([
        {"numero": 100, "n_dup": "001", "vencimento": date(2026, 12, 3), "valor": 10.0},    # vence hoje
        {"numero": 100, "n_dup": "002", "vencimento": date(2027, 1, 3), "valor": 10.0},     # 31 dias
        {"numero": 200, "n_dup": "001", "vencimento": date(2026, 12, 5), "valor": 20.0},    # LINK: não é boleto
        {"numero": 300, "n_dup": "001", "vencimento": date(2026, 12, 4), "valor": 30.0},    # ATO: paga no ato
        {"numero": 300, "n_dup": "002", "vencimento": date(2027, 1, 4), "valor": 30.0},
        {"numero": 400, "n_dup": "001", "vencimento": date(2026, 12, 8), "valor": 40.0},    # baixa antecipada
        {"numero": 500, "n_dup": "001", "vencimento": date(2026, 12, 1), "valor": 50.0},    # já venceu: fora
        {"numero": 600, "n_dup": "001", "vencimento": date(2026, 12, 9), "valor": 60.0},    # Exemplar
    ]).assign(emissao=date(2026, 11, 1), destinatario="CLIENTE", documento_destinatario="1")


LIQ = pd.DataFrame([{"documento": "400", "nfs": [400], "vencimento": date(2026, 12, 8)},
                    {"documento": "600E", "nfs": [600], "vencimento": date(2026, 9, 1)}], columns=F.COLS_LIQUIDADOS)
COND = {100: ("020 - 30/60 DDL", True, False), 200: ("035 - LINK PGTO 3X", False, False),
        300: ("160 - ATO + BOLETO", True, True)}


def test_boletos_a_vencer_regras():
    av = F.boletos_a_vencer(_dups(), LIQ, COND, HOJE)
    assert av[["numero", "n_dup"]].values.tolist() == [[100, "001"], [600, "001"], [100, "002"], [300, "002"]]
    assert av["dias"].tolist() == [0, 6, 31, 32]
    assert av.set_index("numero")["exemplar"].to_dict()[600]
    pelo_nome = _dups().assign(destinatario=["CLIENTE EXEMPLAR FICTICIO"] + ["CLIENTE"] * 7)
    assert F.boletos_a_vencer(pelo_nome, LIQ, COND, HOJE).set_index(["numero", "n_dup"])["exemplar"][(100, "001")]
    r = F.resumo_a_vencer(av[~av["exemplar"]], HOJE)
    assert r["hoje"] == (10.0, 1) and r["semana"] == (10.0, 1) and r["total"] == (50.0, 3)
    ate = F.boletos_a_vencer(_dups(), LIQ, COND, HOJE, ate=date(2026, 12, 31))
    assert ate["numero"].tolist() == [100, 600]
    por = F.a_vencer_por(av, "numero", "NF")
    assert por.set_index("NF")["Valor"].to_dict() == {100: 20.0, 300: 30.0, 600: 60.0}


def test_relatorio_financeiro_registra_secoes_e_monta():
    assert RF.PREFIXO in rel.TABELAS_DISPONIVEIS and "Boletos a vencer" in rel.TABELAS_DETALHE
    cob = pd.DataFrame([{"cliente": "CLIENTE X", "vencimento": date(2026, 11, 1), "valor": 70.0, "seu_numero": "0000007000",
                         "nf": 700, "observacao": "VENCIDO", "representante": "V1", "situacao": "", "conta": "72"}],
                       columns=F.COLS_COBRANCA)
    liq = pd.DataFrame([{"cliente": "C", "vencimento": date(2026, 12, 1), "baixa": date(2026, 12, 2), "valor": 5.0,
                         "documento": "800", "nfs": [800], "situacao": "Liquidado", "tipo_cobranca": "", "status": "",
                         "conta": "72"}], columns=F.COLS_LIQUIDADOS)
    dados = {"fonte": "lista de teste", "cobranca": cob, "liquidados": liq,
             "pagamentos": F.juntar_pagamentos(), "notas": pd.DataFrame(columns=["numero", "data", "valor_total"]),
             "vinc": {}, "nfs_info": pd.DataFrame({"numero": [100, 300], "vendedor": ["V1", "V2"]}),
             "duplicatas": _dups(), "cond_nfs": COND, "pedidos": pd.DataFrame(columns=["numero"]), "conferidas": {}}
    r = RF.montar(None, date(2026, 12, 1), date(2026, 12, 31), hoje=HOJE, dados=dados)
    k = {rot: valor for rot, valor, *_ in r.kpis}
    # dezembro: 100/001 (10) + 400 (40, sem baixa nesta planilha) + 600 (60, sem o "E" aqui); janeiro fica fora
    assert k["A vencer no período"] == 110.0
    assert k["Títulos vencidos (hoje)"] == 70.0 and k["Recebido no período"] == 5.0
    nomes = [t.nome for t in r.tabelas]
    assert {"A vencer por dia", "Vencidos por faixa", "Recebido por mês", "Boletos a vencer"} <= set(nomes)
    resumido = rel.filtrar_relatorio(r, rel.selecao_padrao_resumido(RF.PREFIXO), rel.RESUMIDO_TOP_N)
    assert rel.gerar_excel([resumido], RF.TITULO, "dez/26")[:2] == b"PK"
    assert rel.gerar_pdf([resumido], RF.TITULO, "dez/26")[:4] == b"%PDF"
    # "Mês atual" da página Relatórios termina hoje: a vencer vai até o fim do mês mesmo assim
    ate_hoje = RF.montar(None, date(2026, 12, 1), HOJE, hoje=HOJE, dados=dados)
    assert dict((rot, v) for rot, v, *_ in ate_hoje.kpis)["A vencer no período"] == 110.0
    assert "a 31/12" in ate_hoje.kpis[0][3]
    passado = RF.montar(None, date(2026, 11, 1), date(2026, 11, 30), hoje=HOJE, dados=dados)
    assert dict((rot, v) for rot, v, *_ in passado.kpis)["A vencer no período"] == 0.0


def test_janela_de_vencidos_ontem():
    assert F.janela_ontem(date(2026, 12, 3)) == (date(2026, 12, 2), date(2026, 12, 2))     # quinta
    assert F.janela_ontem(date(2026, 12, 7)) == (date(2026, 12, 4), date(2026, 12, 6))     # segunda: sex a dom


def test_vencidos_no_dia_com_situacao():
    dups = pd.DataFrame([
        {"numero": 10, "n_dup": "001", "vencimento": date(2026, 12, 2), "valor": 100.0},   # pago
        {"numero": 11, "n_dup": "001", "vencimento": date(2026, 12, 2), "valor": 200.0},   # na cobrança
        {"numero": 12, "n_dup": "002", "vencimento": date(2026, 12, 2), "valor": 300.0},   # sem baixa
        {"numero": 13, "n_dup": "001", "vencimento": date(2026, 12, 2), "valor": 50.0},    # LINK: fora
        {"numero": 14, "n_dup": "001", "vencimento": date(2026, 12, 1), "valor": 70.0},    # fora da janela
    ]).assign(emissao=date(2026, 11, 1), destinatario="CLIENTE", documento_destinatario="1")
    liq = pd.DataFrame([{"documento": "10", "nfs": [10], "vencimento": date(2026, 12, 2)}], columns=F.COLS_LIQUIDADOS)
    cob = pd.DataFrame([
        {"cliente": "CLIENTE", "vencimento": date(2026, 11, 20), "valor": 200.0, "seu_numero": "0000000110", "nf": 11,
         "observacao": "", "representante": "", "situacao": "", "conta": "72"},
        {"cliente": "FILIAL X", "vencimento": date(2026, 12, 2), "valor": 9.0, "seu_numero": "0000099990", "nf": 9999,
         "observacao": "", "representante": "", "situacao": "", "conta": "998"},
    ], columns=F.COLS_COBRANCA)
    cond = {13: ("035 - LINK PGTO", False, False)}
    vo = F.vencidos_no_dia(dups, liq, cond, cob, date(2026, 12, 2), date(2026, 12, 2), HOJE)
    sit = dict(zip(vo["numero"], vo["situacao"]))
    assert sit == {10: F.SIT_VO_PAGO, 11: F.SIT_VO_COBRANCA, 12: F.SIT_VO_SEM_BAIXA, 9999: F.SIT_VO_COBRANCA}
    assert vo.set_index("numero")["filial"][9999] and vo["dias"].tolist() == [1, 1, 1, 1]


def test_texto_de_cobranca_troca_os_campos():
    tit = pd.DataFrame([{"nf": 281234, "parcela": "002", "vencimento": date(2026, 11, 3), "dias": 30, "valor": 1000.0},
                        {"nf": 281235, "parcela": "", "vencimento": date(2026, 12, 2), "dias": 1, "valor": 234.5}])
    modelo = "{cliente} {cnpj}\n{titulos}\n{qtd} {total} {total_com_encargos} {vencimento_mais_antigo} {hoje} {outro}"
    t = F.texto_cobranca(modelo, " CLIENTE FICTICIO ", tit, HOJE, "12345678000199")
    assert t.startswith("CLIENTE FICTICIO 12.345.678/0001-99\n- NF 281234 parcela 002 - vencimento 03/11/2026 "
                        "(30 dia(s) em atraso) - R$ 1.000,00\n- NF 281235 - vencimento 02/12/2026")
    # 1000 + 2% + 1% (30 dias) = 1030; 234,50 + 4,69 + 0,08 = 239,27
    assert "2 R$ 1.234,50 R$ 1.269,27 03/11/2026 03/12/2026 {outro}" in t
    assert "{cliente}" in F.MODELO_COBRANCA and "{titulos}" in F.MODELO_COBRANCA


def test_modelo_de_cobranca_salvo_com_backup(tmp_path):
    cam = tmp_path / "modelo_cobranca.txt"
    assert F.ler_modelo_cobranca(cam) == F.MODELO_COBRANCA
    F.salvar_modelo_cobranca(cam, "Olá {cliente}", tmp_path / "bk")
    F.salvar_modelo_cobranca(cam, "Oi {cliente}", tmp_path / "bk")
    assert F.ler_modelo_cobranca(cam) == "Oi {cliente}" and len(list((tmp_path / "bk").iterdir())) == 1


def test_relatorio_financeiro_vencidos_ontem_e_abas_logo_apos_o_resumo():
    import io

    from openpyxl import load_workbook
    dups = _dups().assign(vencimento=[date(2026, 12, 2)] + list(_dups()["vencimento"][1:]))   # 100/001 venceu ontem
    cob = pd.DataFrame([{"cliente": "CLIENTE X", "vencimento": date(2026, 11, 1), "valor": 70.0, "seu_numero": "0000007000",
                         "nf": 700, "observacao": "VENCIDO", "representante": "V1", "situacao": "", "conta": "72"}],
                       columns=F.COLS_COBRANCA)
    dados = {"fonte": "lista de teste", "cobranca": cob, "liquidados": LIQ, "pagamentos": F.juntar_pagamentos(),
             "notas": pd.DataFrame(columns=["numero", "data", "valor_total"]), "vinc": {},
             "nfs_info": pd.DataFrame({"numero": [100, 300], "vendedor": ["V1", "V2"]}), "duplicatas": dups,
             "cond_nfs": COND, "pedidos": pd.DataFrame(columns=["numero"]), "conferidas": {}}
    r = RF.montar(None, date(2026, 12, 1), date(2026, 12, 31), hoje=HOJE, dados=dados)
    vo = next(t for t in r.tabelas if t.nome == "Vencidos ontem")
    assert vo.df["NF"].tolist() == [100] and vo.df["Situação"].tolist() == [F.SIT_VO_SEM_BAIXA]
    assert dict((rot, v) for rot, v, *_ in r.kpis)["Vencidos ontem sem baixa"] == 10.0
    abas = load_workbook(io.BytesIO(rel.gerar_excel([r], RF.TITULO, "dez/26"))).sheetnames
    assert abas[1:4] == ["Financeiro - Boletos a vencer", "Financeiro - Títulos vencidos", "Financeiro - Vencidos ontem"]


def test_pago_aguardando_baixa_fica_fora_do_vencido():
    assert F.pago_aguardando_baixa("PAGA COM ATRASO") and F.pago_aguardando_baixa("PAGA EM CARTÓRIO E EM ATRASO")
    assert F.pago_aguardando_baixa("pago")
    assert not F.pago_aguardando_baixa("IRÁ PAGAR VIA PIX") and not F.pago_aguardando_baixa("CLIENTE DIZ PAGAR ATÉ 03/12")
    assert not F.pago_aguardando_baixa("AGUARDANDO RETORNO") and not F.pago_aguardando_baixa(None)
    cob = pd.DataFrame([
        {"cliente": "A", "vencimento": date(2026, 11, 1), "valor": 100.0, "seu_numero": "0000000100", "nf": 10,
         "observacao": "VENCIDO", "representante": "", "situacao": "PAGA COM ATRASO", "conta": "72"},
        {"cliente": "B", "vencimento": date(2026, 11, 1), "valor": 50.0, "seu_numero": "0000000110", "nf": 11,
         "observacao": "VENCIDO", "representante": "", "situacao": "AGUARDANDO RETORNO", "conta": "72"},
    ], columns=F.COLS_COBRANCA)
    atr = F.atrasos(cob, HOJE)
    assert atr["pago_aguardando"].tolist() == [True, False]
    dados = {"fonte": "lista de teste", "cobranca": cob, "liquidados": LIQ, "pagamentos": F.juntar_pagamentos(),
             "notas": pd.DataFrame(columns=["numero", "data", "valor_total"]), "vinc": {},
             "nfs_info": pd.DataFrame({"numero": [100], "vendedor": ["V1"]}), "duplicatas": _dups(),
             "cond_nfs": COND, "pedidos": pd.DataFrame(columns=["numero"]), "conferidas": {}}
    r = RF.montar(None, date(2026, 12, 1), date(2026, 12, 31), hoje=HOJE, dados=dados)
    assert dict((rot, v) for rot, v, *_ in r.kpis)["Títulos vencidos (hoje)"] == 50.0
    assert any("pagos, aguardando a baixa" in d for d in r.destaques)
    # vencidos ontem: NF marcada como paga na lista vira "pago, aguardando baixa"
    dups = pd.DataFrame([{"numero": 10, "n_dup": "002", "vencimento": date(2026, 12, 2), "valor": 100.0}]).assign(
        emissao=date(2026, 11, 1), destinatario="A", documento_destinatario="1")
    vo = F.vencidos_no_dia(dups, LIQ, {}, cob, date(2026, 12, 2), date(2026, 12, 2), HOJE)
    assert vo["situacao"].tolist() == [F.SIT_VO_PAGO_AGUARDANDO]


def test_etapas_do_juridico_e_resumo():
    e = F.etapa_juridico
    assert e("MONTANDO O PROCESSO ADVOGADO") == "Montando o processo (advogado)"
    assert e("DOCUMENTOS FINALIZADOS A/C ADVOGADO") == "Documentos finalizados (advogado)"
    assert e("IRÁ FAZER ACORDO AGUARDANDO PROTESTAR") == "Vai fazer acordo (aguardando protestar)"
    assert e("AGUARDANDO PROTESTAR PARA ENVIAR AO ADVOGADO") == "Aguardando protestar para enviar ao advogado"
    assert e("PROTESTADO") == "Protestado" and e("AGUARDANDO RETORNO") == "Aguardando retorno"
    assert e("CONFISSÃO DE DÍVIDA") == "Confissão de dívida"
    assert e("PAGA EM CARTÓRIO E EM ATRASO") == "Pago em cartório (aguardando baixa)"
    assert e("TÍTULOS ANTIGOS") == "Outros" and e("IRÁ PAGAR VIA PIX") == "Outros" and e("") == "Outros"
    linhas = [("A", 100.0, "PROTESTADO", "V1", 10), ("B", 200.0, "MONTANDO O PROCESSO ADVOGADO", "VERIFICAR VENDEDOR", 100),
              ("C", 300.0, "DOCUMENTOS FINALIZADOS A/C ADVOGADO", "VERIFICAR VENDEDOR", 999),
              ("D", 40.0, "PAGA EM CARTÓRIO E EM ATRASO", "V2", 12)]
    pr = pd.DataFrame([{"cliente": c, "vencimento": date(2026, 6, 1), "valor": v, "seu_numero": str(nf), "nf": nf,
                        "observacao": "PROTESTADO", "representante": rep, "situacao": s, "conta": "72"}
                       for c, v, s, rep, nf in linhas], columns=F.COLS_COBRANCA)
    jur = F.juridico(pr, HOJE, pd.DataFrame({"numero": [100], "vendedor": ["VEND SISTEMA"], "data": [date(2026, 5, 1)]}))
    assert jur["vendedor"].tolist() == ["V1", "VEND SISTEMA", "(verificar vendedor)", "V2"]
    r = F.resumo_juridico(jur)
    assert r["total"] == (600.0, 3) and r["advogado"] == (500.0, 2) and r["protestado"] == (100.0, 1)
    assert r["pago_cartorio"] == (40.0, 1)
    assert F.por_etapa(jur)["Etapa"].tolist() == ["Protestado", "Montando o processo (advogado)",
                                                  "Documentos finalizados (advogado)", "Pago em cartório (aguardando baixa)"]
    assert F.juridico(pd.DataFrame(columns=F.COLS_COBRANCA)).empty


def test_promessas_de_pagamento():
    hoje = date(2026, 12, 7)                                            # segunda
    assert F.data_da_promessa("CLIENTE DIZ PAGAR ATÉ 03/12", hoje) == date(2026, 12, 3)
    assert F.data_da_promessa("PAGA DIA 5/1", hoje) == date(2027, 1, 5)          # janeiro que vem
    assert F.data_da_promessa("vai pagar 28/11/26", hoje) == date(2026, 11, 28)
    assert F.data_da_promessa("IRÁ PAGAR VIA PIX", hoje) is None and F.data_da_promessa("31/02", hoje) is None
    assert F.eh_promessa("IRÁ PAGAR VIA PIX") and F.eh_promessa("CLIENTE DIZ PAGAR ATÉ 03/12")
    assert not F.eh_promessa("PAGA COM ATRASO") and not F.eh_promessa("AGUARDANDO RETORNO")
    assert not F.eh_promessa("IRÁ FAZER ACORDO AGUARDANDO PROTESTAR") and not F.eh_promessa("")
    sts = ["CLIENTE DIZ PAGAR ATÉ 03/12", "PAGAR ATÉ 04/12", "PAGAR ATÉ 07/12", "PAGAR ATÉ 10/12", "IRÁ PAGAR VIA PIX",
           "PAGA COM ATRASO", "AGUARDANDO RETORNO"]
    lista = pd.DataFrame({"cliente": [f"C{i}" for i in range(len(sts))], "nf": range(len(sts)), "valor": 10.0,
                          "vencimento": date(2026, 11, 1), "situacao": sts, "vendedor": ""})
    p = F.promessas([("Lista de cobrança", lista)], hoje)
    sit = dict(zip(p["cliente"], p["situacao_promessa"]))
    # usuário (04/12): passou da data + 1 dia de folga. 03/12 (qui): sexta foi a folga, segunda = vencida;
    # 04/12 (sex): segunda ainda é a folga; 07/12 = hoje; 10/12 = no prazo
    assert sit == {"C0": F.SIT_PR_VENCIDA, "C1": F.SIT_PR_HOJE, "C2": F.SIT_PR_HOJE, "C3": F.SIT_PR_NO_PRAZO,
                   "C4": F.SIT_PR_SEM_DATA}
    assert p["cliente"].tolist()[0] == "C0" and F.promessas([("x", lista.iloc[:0])], hoje).empty


def test_historico_do_status(tmp_path):
    from utils import financeiro_db as FDB

    def lista(sts):
        return pd.DataFrame([{"cliente": f"C{nf}", "nf": nf, "seu_numero": f"{nf:09d}0", "vencimento": date(2026, 11, 1),
                              "valor": 10.0 * nf, "situacao": s} for nf, s in sts])
    conn = FDB.conectar(tmp_path / "fin.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == FDB.VERSAO
    cob = lista([(1, "AGUARDANDO RETORNO"), (2, ""), (3, "CLIENTE DIZ PAGAR ATÉ 03/12")])
    jur = lista([(4, "PROTESTADO"), (5, "MONTANDO O PROCESSO ADVOGADO")])
    t1 = F.titulos_para_historico([("Lista de cobrança", cob), ("Protestos e jurídico", jur)])
    r = FDB.registrar_foto(conn, t1, "2026-12-03T10:00:00")
    assert r["novos"] == 5 and set(FDB.historico(conn)["tipo"]) == {"inicio"}
    assert FDB.registrar_foto(conn, t1, "2026-12-03T10:05:00")["pulou"]          # nada mudou
    # 1 mudou o Status, 3 foi para o protesto, 5 saiu, 6 entrou
    cob2 = lista([(1, "PAGA COM ATRASO"), (2, "")])
    jur2 = lista([(3, "AGUARDANDO PROTESTAR"), (4, "PROTESTADO"), (6, "PROTESTADO")])
    r = FDB.registrar_foto(conn, F.titulos_para_historico([("Lista de cobrança", cob2), ("Protestos e jurídico", jur2)]),
                           "2026-12-04T09:00:00")
    assert (r["mudancas"], r["novos"], r["saidas"]) == (2, 1, 1)
    ev = FDB.historico(conn, desde="2026-12-04")
    por_nf = {int(n): (t, a, b) for n, t, a, b in zip(ev["nf"], ev["tipo"], ev["de_status"], ev["para_status"])}
    assert por_nf[1] == ("mudou", "AGUARDANDO RETORNO", "PAGA COM ATRASO")
    assert por_nf[3][0] == "mudou" and por_nf[5][0] == "saiu" and por_nf[6][0] == "entrou"
    assert ev.set_index("nf").loc[3, "de_origem"] == "Lista de cobrança"
    # leitura suspeita (quase tudo sumiu): não registra saídas
    r = FDB.registrar_foto(conn, F.titulos_para_historico([("Lista de cobrança", lista([(2, "")]))]), "2026-12-05T09:00:00")
    assert r["saidas"] == 0 and "suspeita" in r["observacao"]
    assert FDB.registrar_foto(conn, F.titulos_para_historico([]))["pulou"]
    # mesmo documento e vencimento repetidos ganham chaves diferentes
    dup = pd.DataFrame([{"cliente": "X", "nf": 9, "seu_numero": "", "vencimento": date(2026, 11, 1), "valor": v,
                         "situacao": ""} for v in (5.0, 7.0)])
    assert F.titulos_para_historico([("L", dup)])["chave"].tolist() == ["9|2026-11-01|0", "9|2026-11-01|1"]


def test_ficha_do_cliente_junta_as_fontes():
    doc = {100: "12345678000199", 200: "12345678000270", 300: "98765432000155"}
    assert F.raiz_documento("12.345.678/0001-99") == "12345678" and F.raiz_documento("123.456.789-01") == "12345678901"
    assert F.chave_cliente(100, "QUALQUER", doc) == F.chave_cliente(200, "OUTRA LOJA", doc) == "RAIZ:12345678"
    assert F.chave_cliente(None, "\xa011.222.333 FULANO FICTICIO", doc) == "RAIZ:11222333"
    assert F.chave_cliente(999, "Cliente  Sem Doc", doc) == "NOME:CLIENTE SEM DOC"
    v = F.com_cliente(pd.DataFrame({"nf": [100, 300], "cliente": ["A", "B"], "valor": [10.0, 5.0]}), doc)
    j = F.com_cliente(pd.DataFrame({"nf": [200], "cliente": ["A2"], "valor": [7.0]}), doc)
    av = F.com_cliente(pd.DataFrame({"numero": [300], "destinatario": ["B"], "valor": [3.0]}), doc, "numero",
                       "destinatario")
    liq = F.com_cliente(pd.DataFrame({"nfs": [[200], []], "cliente": ["A", "X"], "valor": [1.0, 2.0]}), doc, "nfs")
    assert liq["cli"].tolist() == ["RAIZ:12345678", "NOME:X"]
    r = F.clientes_em_aberto(v, j, av, {"RAIZ:12345678": "EMPRESA A"})
    assert r[["Cliente", "Vencido", "Protesto/jurídico", "A vencer", "Total"]].values.tolist() == [
        ["EMPRESA A", 10.0, 7.0, 0.0, 17.0], ["98765432", 5.0, 0.0, 3.0, 8.0]]
    assert F.clientes_em_aberto(v.iloc[:0], None, None, {}).empty


def test_relatorio_com_protestos_e_promessas():
    cob = pd.DataFrame([{"cliente": "CLIENTE X", "vencimento": date(2026, 11, 1), "valor": 70.0, "seu_numero": "0000007000",
                         "nf": 700, "observacao": "VENCIDO", "representante": "V1", "situacao": "PAGAR ATÉ 01/12",
                         "conta": "72"}], columns=F.COLS_COBRANCA)
    pr = pd.DataFrame([{"cliente": c, "vencimento": date(2026, 6, 1), "valor": v, "seu_numero": "", "nf": nf,
                        "observacao": "PROTESTADO", "representante": "V2", "situacao": s, "conta": "72"}
                       for c, v, nf, s in [("P1", 100.0, 801, "PROTESTADO"), ("P2", 200.0, 802, "MONTANDO O PROCESSO ADVOGADO"),
                                           ("P3", 30.0, 803, "PAGA EM CARTÓRIO E EM ATRASO")]], columns=F.COLS_COBRANCA)
    dados = {"fonte": "lista de teste", "cobranca": cob, "protestados": pr, "liquidados": LIQ,
             "pagamentos": F.juntar_pagamentos(), "notas": pd.DataFrame(columns=["numero", "data", "valor_total"]),
             "vinc": {}, "nfs_info": pd.DataFrame({"numero": [100], "vendedor": ["V1"]}), "duplicatas": _dups(),
             "cond_nfs": COND, "pedidos": pd.DataFrame(columns=["numero"]), "conferidas": {}}
    r = RF.montar(None, date(2026, 12, 1), date(2026, 12, 31), hoje=HOJE, dados=dados)
    k = dict((rot, v) for rot, v, *_ in r.kpis)
    assert k["Protesto e jurídico"] == 300.0 and k["Promessas vencidas"] == 1
    tabs = {t.nome: t for t in r.tabelas}
    assert tabs["Protestos por etapa"].df["Etapa"].tolist() == ["Protestado", "Montando o processo (advogado)",
                                                                "Pago em cartório (aguardando baixa)"]
    assert tabs["Promessas de pagamento"].df["Promessa"].tolist() == [F.SIT_PR_VENCIDA]
    assert tabs["Protestos e jurídico"].detalhe and len(tabs["Protestos e jurídico"].df) == 3
    assert rel.gerar_pdf([r], RF.TITULO, "dez/26")[:4] == b"%PDF"


def test_confissao_de_divida_fora_do_total_e_vendedor_corrigido(tmp_path):
    from utils import financeiro_db as FDB

    pr = pd.DataFrame([{"cliente": c, "vencimento": date(2026, 6, 1), "valor": v, "seu_numero": "", "nf": nf,
                        "observacao": "PROTESTADO", "representante": rep, "situacao": s, "conta": "72"}
                       for c, v, nf, s, rep in [("P1", 100.0, 801, "PROTESTADO", "V1"),
                                                ("P2", 50.0, 802, "CONFISSÃO DE DÍVIDA", "V2"),
                                                ("P3", 70.0, 803, "MONTANDO O PROCESSO ADVOGADO", "VERIFICAR VENDEDOR")]],
                      columns=F.COLS_COBRANCA)
    jur = F.juridico(pr, HOJE)
    r = F.resumo_juridico(jur)
    assert r["total"] == (170.0, 2) and r["confissao"] == (50.0, 1)
    # vendedor corrigido à mão vale sobre o da planilha; desfazer volta
    conn = FDB.conectar(tmp_path / "fin.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == FDB.VERSAO
    j1 = F.aplicar_vendedores(jur, FDB.vendedores_corrigidos(conn))
    assert j1["chave"].tolist() == ["801|2026-06-01|0", "802|2026-06-01|0", "803|2026-06-01|0"]
    assert j1.set_index("nf").loc[803, "vendedor"] == "(verificar vendedor)" and not j1["vendedor_corrigido"].any()
    FDB.corrigir_vendedor(conn, "803|2026-06-01|0", "  vendedor   novo ", "P3", 803, "VERIFICAR VENDEDOR", "teste")
    FDB.corrigir_vendedor(conn, "803|2026-06-01|0", "vendedor certo", "P3", 803, "", "teste")
    assert FDB.vendedores_corrigidos(conn) == {"803|2026-06-01|0": "VENDEDOR CERTO"}
    assert len(FDB.correcoes_de_vendedor(conn)) == 1
    j2 = F.aplicar_vendedores(jur, FDB.vendedores_corrigidos(conn)).set_index("nf")
    assert j2.loc[803, "vendedor"] == "VENDEDOR CERTO" and j2.loc[803, "vendedor_corrigido"]
    assert j2.loc[801, "vendedor"] == "V1"
    assert FDB.desfazer_vendedor(conn, "803|2026-06-01|0", "teste") == 1 and FDB.vendedores_corrigidos(conn) == {}
    assert conn.execute("SELECT COUNT(*) FROM vendedor_titulo").fetchone()[0] == 2           # nada apagado
    with pytest.raises(ValueError):
        FDB.corrigir_vendedor(conn, "803|2026-06-01|0", "  ")
    assert F.aplicar_vendedores(pr.iloc[:0], {}).empty
