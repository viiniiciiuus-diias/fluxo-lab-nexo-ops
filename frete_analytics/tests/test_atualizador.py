"""Atualizador da FRETES MENSAIS (Etapa 4, Fase 3): prévia e travas de gravação."""
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import atualizador as at  # noqa: E402
from cotacao import gravar_planilha as gp  # noqa: E402
from cotacao import registro  # noqa: E402

CH = "35261111444777000161550010002812871000000000"   # chave sintética da matriz


def _banco_faturamento(caminho):
    c = sqlite3.connect(caminho)
    c.executescript("""
        CREATE TABLE v_frete_nf (numero INTEGER, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
            documento_destinatario TEXT, cidade_dest TEXT, uf_dest TEXT, cep TEXT, valor_total REAL,
            transportadora TEXT, transportadora_xml TEXT, mod_frete TEXT, volumes INTEGER, volumes_xml INTEGER,
            cce_sequencia INTEGER, chave_nfe TEXT);
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, data TEXT, cnpj_cliente TEXT, valor_total REAL,
            erro TEXT);
    """)
    linhas = [
        # nova, com transportadora, pedido 5001 cotado e escolhido
        (1001, "2026-11-06", "AUTORIZADA", 1, "CLIENTE A", "111", "QUARAI", "RS", "97560000", 8572.23,
         "TTEX TRANSPORTES E LOGISTICA LTDA", "TTEX TRANSPORTES E LOGISTICA LTDA", "0", 14, 14, None, CH),
        # já lançada na planilha
        (1000, "2026-11-05", "AUTORIZADA", 1, "CLIENTE Z", "999", "X", "SP", "1", 10.0,
         "TTEX TRANSPORTES E LOGISTICA LTDA", "TTEX TRANSPORTES E LOGISTICA LTDA", "0", 1, 1, None, CH),
        # carro próprio, sem transportadora e cancelada: ficam fora
        (1002, "2026-11-06", "AUTORIZADA", 1, "B", "222", "X", "SP", "1", 50.0, "CARRO PROPRIO", "", "0", 1, 1, None, CH),
        (1003, "2026-11-06", "AUTORIZADA", 1, "C", "333", "X", "SP", "1", 60.0, None, "", "9", 1, 1, None, CH),
        (1004, "2026-11-06", "CANCELADA", 1, "D", "444", "X", "SP", "1", 70.0, "KRONOS", "KRONOS", "0", 1, 1, None, CH),
        # FOB, sem pedido identificado, transportadora trocada por CC-e
        (1005, "2026-11-06", "AUTORIZADA", 1, "E", "555", "NATAL", "RN", "59078580", 900.0,
         "KRONOS TRANSPORTES E LOGISTICA LTDA", "", "1", 3, 2, 1, CH),
    ]
    c.executemany("INSERT INTO v_frete_nf VALUES (" + ",".join("?" * 17) + ")", linhas)
    c.execute("INSERT INTO pedidos_pdf VALUES (5001, 1, '2026-11-05', '111', 8572.23, NULL)")
    c.commit()
    return c


def test_previa(tmp_path):
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(cot, 5001, ["TEX", "KRONOS"], volumes=12)
    registro.anotar(cot, 5001, "TEX", registro.RESPONDEU, valor=130, prazo=8)
    registro.anotar(cot, 5001, "KRONOS", registro.RESPONDEU, valor=150, prazo=6)
    # sem escolha manual: a NF 1001 saiu pela TTEX (XML), então TEX é a escolhida
    fretes = pd.DataFrame({"NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "TRANSPORTADORA": ["TEX"]})
    hist = pd.DataFrame({"Pedido": [4000]})

    lf, lh, div = at.montar_previa(fretes, hist, fat, cot, desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    assert list(lf["NF"]) == [1001, 1005]                       # 1000 já lançada; 1002-1004 fora
    a = lf.set_index("NF").loc[1001]
    assert (a["Pedido"], a["TRANSPORTADORA"], a["VALOR DO FRETE"], a["TIPO FRETE"], a["CEP"]) == (5001, "TEX", 130, "CIF", 97560000)
    assert "volumes na NF (14) ≠ mensagem do grupo (12)" in a["avisos"]
    b = lf.set_index("NF").loc[1005]
    assert (b["TRANSPORTADORA"], b["TIPO FRETE"]) == ("KRONOS", "FOB") and pd.isna(b["VALOR DO FRETE"])
    assert "pedido não identificado" in b["avisos"] and "carta de correção" in b["avisos"]
    # historico: só quem respondeu, Sim/Não pela transportadora da NF, nomes como na planilha
    assert sorted(zip(lh["Transportadora"], lh["Escolhida"])) == [("Kronos", "Não"), ("TEX", "Sim")]
    assert set(lh["NF"]) == {1001}

    # NF que saiu por uma transportadora que nem respondeu: frete fica para digitar, com aviso
    registro.anotar(cot, 5001, "TEX", registro.SEM_RESPOSTA)
    lf3, lh3, _ = at.montar_previa(fretes, hist, fat, cot, desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    linha = lf3.set_index("NF").loc[1001]
    assert pd.isna(linha["VALOR DO FRETE"]) and "não está entre as respostas" in linha["avisos"]
    assert list(zip(lh3["Transportadora"], lh3["Escolhida"])) == [("Kronos", "Não")]

    # pedido já no historico da planilha não volta
    _, lh2, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [5001]}), fat, cot,
                                 desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    assert lh2.empty


def test_nome_curto():
    mapa = {"J.C. LIMA & CIA LTDA": "GAIVOTA"}
    assert at.nome_curto("J.C. Lima & Cia Ltda", mapa) == "GAIVOTA"
    assert at.nome_curto("KRONOS TRANSPORTES E LOGISTICA LTDA", {}) == "KRONOS"
    assert at.nome_curto("EMPRESA NOVA LTDA", {}) == "EMPRESA NOVA LTDA"


def test_nao_grava_planilha_aberta(tmp_path):
    pytest.importorskip("xlwings", reason="gravar pelo Excel: opcional na demonstração")
    planilha = tmp_path / "FRETES MENSAIS - 2026.xlsx"
    planilha.write_bytes(b"PK")
    gp.arquivo_trava(planilha).write_bytes(b"x")                 # alguém está com ela aberta
    with pytest.raises(gp.PlanilhaAberta):
        gp.gravar(planilha, {"fretes": [{"NF": 1}]})
    assert planilha.read_bytes() == b"PK"                        # nada mudou, nem backup


def test_data_vira_serie_do_excel():
    assert gp._valor_excel("DATA", "2026-11-06T00:00:00.000Z") == 46332
    assert gp._valor_excel("NF", 123) == 123 and gp._valor_excel("CEP", None) is None


def test_correcao_por_carta_de_correcao(tmp_path):
    """NF já lançada com a transportadora antiga e CC-e trocando: entra como correção (10/11)."""
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    fretes = pd.DataFrame({"NF": [1000, 1005], "DATA": [pd.Timestamp("2026-11-05")] * 2,
                           "CLIENTE": ["Z", "E"], "TRANSPORTADORA": ["TEX", "Tex "],
                           "VALOR DO FRETE": [10.0, 55.5]})
    corr = at.correcoes_por_cce(fretes, fat, cot)
    assert list(corr["NF"]) == [1005]                       # 1000 não tem CC-e
    c = corr.iloc[0]
    assert (c["de"], c["para"], c["cce_sequencia"], c["frete_atual"]) == ("TEX", "KRONOS", 1, 55.5)
    assert "preencha Novo frete" in c["aviso"]
    # planilha já certa: nada a corrigir
    certo = fretes.assign(TRANSPORTADORA=["TEX", "KRONOS"])
    assert at.correcoes_por_cce(certo, fat, cot).empty
    # "não propor mais": some da prévia
    registro.ignorar_correcao(cot, 1005, "kronos")
    assert at.correcoes_por_cce(fretes, fat, cot).empty


def test_correcao_so_grava_se_a_celula_nao_mudou():
    assert gp._mesmo_valor("Gaivota ", "GAIVOTA") and not gp._mesmo_valor("KRONOS", "GAIVOTA")
    assert gp._mesmo_valor(101.24, 101.24) and not gp._mesmo_valor(None, 101.24)
    assert gp._mesmo_valor(None, None) and gp._mesmo_valor("", None) and not gp._mesmo_valor(5, None)


def test_pedido_digitado_na_previa(tmp_path):
    """NF sem pedido identificado: o pedido digitado vale e traz o frete da cotação (12/11)."""
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(cot, 7007, ["KRONOS"])
    registro.anotar(cot, 7007, "KRONOS", registro.RESPONDEU, valor=210, prazo=5)
    fretes = pd.DataFrame({"NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "TRANSPORTADORA": ["TEX"]})
    hist = pd.DataFrame({"Pedido": [4000]})
    periodo = dict(desde=date(2026, 11, 1), ate=date(2026, 11, 30))

    lf, _, _ = at.montar_previa(fretes, hist, fat, cot, **periodo)
    assert pd.isna(lf.set_index("NF").loc[1005, "Pedido"])
    registro.vincular_pedido(cot, 1005, 7006)          # digitou errado...
    registro.vincular_pedido(cot, 1005, 7007)          # ...e corrigiu: vale o último
    lf, lh, _ = at.montar_previa(fretes, hist, fat, cot, **periodo)
    b = lf.set_index("NF").loc[1005]
    assert (b["Pedido"], b["VALOR DO FRETE"]) == (7007, 210)
    assert "digitado à mão" in b["avisos"] and "não identificado" not in b["avisos"]
    assert list(zip(lh["NF"], lh["Transportadora"], lh["Escolhida"])) == [(1005, "Kronos", "Sim")]
    assert cot.execute("SELECT COUNT(*) FROM vinculos_manuais").fetchone()[0] == 2   # nada apagado


def test_cotacao_cancelada_sai_da_lista_e_do_historico(tmp_path):
    """Cancelar (12/11): não apaga; sai de aguardando e não vai para historico_cotacoes."""
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(cot, 5001, ["TEX"])
    registro.anotar(cot, 5001, "TEX", registro.RESPONDEU, valor=130, prazo=8)
    registro.cancelar_cotacao(cot, 5001, "cliente desistiu")
    c = registro.cotacoes(cot)[0]
    assert c["cancelada_em"] and c["motivo_cancelamento"] == "cliente desistiu"
    fretes = pd.DataFrame({"NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "TRANSPORTADORA": ["TEX"]})
    _, lh, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [4000]}), fat, cot,
                                desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    assert lh.empty
    registro.reabrir_cotacao(cot, 5001)
    assert registro.cotacoes(cot)[0]["cancelada_em"] is None
    assert len(registro.propostas(cot, 5001)) == 1                  # respostas intactas
    with pytest.raises(ValueError):
        registro.cancelar_cotacao(cot, 9999)


def test_custos_adicionais_somam_no_frete(tmp_path):
    """24/11 (usuário: "sim, somar"): custos adicionais da cotação entram no VALOR DO FRETE da prévia."""
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(cot, 5001, ["TEX"])
    registro.anotar(cot, 5001, "TEX", registro.RESPONDEU, valor=130, prazo=8)
    registro.lancar_custo(cot, 5001, "taxa de agendamento", 45.5)
    registro.lancar_custo(cot, 5001, "TDE", 20)
    fretes = pd.DataFrame({"NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "TRANSPORTADORA": ["TEX"]})
    periodo = dict(desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    lf, lh, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [4000]}), fat, cot, **periodo)
    a = lf.set_index("NF").loc[1001]
    assert a["VALOR DO FRETE"] == 195.5 and "R$ 65,50 de custos adicionais" in a["avisos"]
    assert list(lh["Valor Frete"]) == [130]                     # historico_cotacoes: a resposta da cotação
    # sem resposta da transportadora da NF: não soma, só avisa
    registro.anotar(cot, 5001, "TEX", registro.SEM_RESPOSTA)
    lf, _, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [4000]}), fat, cot, **periodo)
    b = lf.set_index("NF").loc[1001]
    assert pd.isna(b["VALOR DO FRETE"]) and "some ao frete que digitar" in b["avisos"]


def test_vinculo_lido_do_protheus_vale_mais():
    """24/11: a NF que o Protheus mostra na lista de Pedidos de Venda (robô do analise_faturamento)."""
    c = sqlite3.connect(":memory:")
    assert at.vinculos_protheus(c) == {}                     # banco antigo, sem a tabela
    c.execute("CREATE TABLE pedidos_nf_protheus (id INTEGER PRIMARY KEY, pedido INTEGER, nf INTEGER, serie TEXT, "
              "lido_em TEXT, conferido_em TEXT)")
    c.executemany("INSERT INTO pedidos_nf_protheus (pedido, nf) VALUES (?, ?)",
                  [(102, None), (102, 281001), (103, 281002), (104, 281009), (104, None)])
    assert at.vinculos_protheus(c) == {281001: 102, 281002: 103}     # 104: a última leitura não tem NF
    assert at.vinculos_protheus(c, {281001}) == {281001: 102}
    # a regra tinha ligado 281001 ao 101 e 281005 ao 102: o Protheus manda
    assert at._com_protheus({281001: 101, 281005: 102, 281007: 107}, {281001: 102}) == {281001: 102, 281007: 107}


def test_nf_cancelada_ja_na_planilha(tmp_path):
    """25/11 (usuário): NF cancelada e refaturada (1010 -> 1011 cancelada -> 1012) ficava na aba Fretes."""
    fat = _banco_faturamento(tmp_path / "fat.db")
    k = "KRONOS TRANSPORTES E LOGISTICA LTDA"
    fat.executemany("INSERT INTO v_frete_nf VALUES (" + ",".join("?" * 17) + ")", [
        (1010, "2026-11-24", "CANCELADA", 1, "M", "777", "X", "GO", "1", 500.0, k, k, "0", 5, 5, None, CH),
        (1011, "2026-11-25", "CANCELADA", 1, "M", "777", "X", "GO", "1", 500.0, k, k, "0", 5, 5, None, CH),
        (1012, "2026-11-25", "AUTORIZADA", 1, "M", "777", "X", "GO", "1", 500.0, k, k, "0", 5, 5, None, CH),
        (1013, "2026-11-25", "AUTORIZADA", 1, "M", "777", "X", "GO", "1", 501.0, k, k, "0", 5, 5, None, CH),
        (1020, "2026-11-25", "CANCELADA", 1, "N", "888", "X", "GO", "1", 300.0, k, k, "0", 5, 5, None, CH),
        (1030, "2026-11-25", "CANCELADA", 1, "O", "999", "X", "GO", "1", 300.0, k, k, "0", 5, 5, None, CH),
        (1031, "2026-11-25", "AUTORIZADA", 1, "O", "999", "X", "GO", "1", 300.0, k, k, "0", 5, 5, None, CH),
    ])
    fat.commit()
    fretes = pd.DataFrame({"NF": [1000, 1010, 1011, 1012, 1020, 1030], "Pedido": [1, 7, 7, 7, None, 8],
                           "DATA": ["2026-11-05"] + ["2026-11-25"] * 5, "CLIENTE": ["Z", "M", "M", "M", "N", "O"],
                           "TRANSPORTADORA": ["TEX"] + ["KRONOS"] * 5,
                           "VALOR DO FRETE": [10.0, 80.0, 80.0, None, 50.0, 40.0]})
    c = at.canceladas_na_planilha(fretes, fat, novas_nfs=[1031]).set_index("NF")
    assert list(c.index) == [1010, 1011, 1020, 1030]                  # autorizadas ficam
    assert list(c["nf_nova"]) == [1012, 1012, pd.NA, 1031]           # mesmo cliente e valor; 1013 tem outro valor
    assert list(c["situacao_nova"]) == ["já na planilha", "já na planilha", "sem NF nova", "na prévia acima"]
    assert list(c["incluir"]) == [True, True, False, True]           # sem NF nova: desmarcada
    assert c.loc[1010, "linha"] == 3                                  # linha no Excel (cabeçalho = 1)
    assert "está sem VALOR DO FRETE" in c.loc[1010, "aviso"]          # a nova (1012) ficou sem frete
    assert at.canceladas_na_planilha(fretes[fretes["NF"] == 1000], fat).empty


def test_cotacoes_juntas_dividem_o_frete_pelo_valor_das_nfs(tmp_path):
    """01/12 (usuário): pedido 409984 junto com a cotação do 406260 (entregues juntos, frete proporcional à nota)."""
    from cotacao import rateio
    fat = _banco_faturamento(tmp_path / "fat.db")
    cot = registro.conectar(tmp_path / "cot.db")
    registro.registrar_cotacao(cot, 5001, ["TEX", "KRONOS"])
    registro.anotar(cot, 5001, "TEX", registro.RESPONDEU, valor=130, prazo=8)
    registro.anotar(cot, 5001, "KRONOS", registro.RESPONDEU, valor=150, prazo=6)
    registro.registrar_cotacao(cot, 5002, ["TEX"])                     # o outro pedido, ainda esperando resposta
    with pytest.raises(ValueError, match="mesmo"):
        registro.juntar_cotacao(cot, 5001, 5001)
    with pytest.raises(ValueError, match="sem cotação"):
        registro.juntar_cotacao(cot, 7777, 5002)
    registro.juntar_cotacao(cot, 5001, 5002, "mesma entrega", "maria")
    with pytest.raises(ValueError, match="já está junto"):
        registro.juntar_cotacao(cot, 5001, 5002)
    with pytest.raises(ValueError, match="junte o"):
        registro.juntar_cotacao(cot, 5002, 8888)
    assert registro.juntas(cot) == {5002: 5001}
    assert registro.grupo_da_cotacao(cot, 5002) == (5001, [5001, 5002])
    assert registro.sem_resposta(cot, horas=0) == []                   # o juntado não espera mais resposta

    fretes = pd.DataFrame({"NF": [1000], "DATA": [pd.Timestamp("2026-11-05")], "TRANSPORTADORA": ["TEX"]})
    periodo = dict(desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    lf, _, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [4000]}), fat, cot, **periodo)
    a = lf.set_index("NF").loc[1001]                                   # a NF do outro pedido ainda não existe
    assert pd.isna(a["VALOR DO FRETE"]) and "falta a NF do(s) pedido(s) 5002" in a["avisos"]

    # sai a NF do pedido 5002 (mesmo transporte): o frete da TEX (130) é dividido pelo valor das duas NFs
    fat.execute("INSERT INTO v_frete_nf VALUES (" + ",".join("?" * 17) + ")",
                (1006, "2026-11-06", "AUTORIZADA", 1, "CLIENTE A", "666", "QUARAI", "RS", "97560000", 2857.41,
                 "TTEX TRANSPORTES E LOGISTICA LTDA", "TTEX TRANSPORTES E LOGISTICA LTDA", "0", 4, 4, None, CH))
    fat.execute("INSERT INTO pedidos_pdf VALUES (5002, 1, '2026-11-05', '666', 2857.41, NULL)")
    fat.commit()
    lf, lh, _ = at.montar_previa(fretes, pd.DataFrame({"Pedido": [4000]}), fat, cot, **periodo)
    linhas = lf.set_index("NF")
    esperado = rateio.calcular_rateio(130, [8572.23, 2857.41])
    assert linhas.loc[1001, "VALOR DO FRETE"] == float(esperado[0]) and linhas.loc[1006, "VALOR DO FRETE"] == float(esperado[1])
    assert round(linhas.loc[1001, "VALOR DO FRETE"] + linhas.loc[1006, "VALOR DO FRETE"], 2) == 130
    assert "dividido pelo valor das NFs 1001, 1006" in linhas.loc[1006, "avisos"]
    assert set(lh["NF"]) == {1001}                                     # historico só da cotação principal

    registro.desfazer_juntada(cot, 5002)
    assert registro.juntas(cot) == {}
