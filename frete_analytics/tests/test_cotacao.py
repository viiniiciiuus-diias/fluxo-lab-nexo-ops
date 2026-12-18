"""Testes do gerador de cotação (dados sintéticos). Rodar: venv\\Scripts\\python -m pytest tests"""
import sys
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from openpyxl.styles import PatternFill
from openpyxl.styles.colors import Color

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import historico, mensagem, mensagem_grupo, tabelas  # noqa: E402

MEDIDAS = {
    "CX 2": {"altura": 0.27, "largura": 0.31, "comprimento": 0.46},
    "CX 3": {"altura": 0.18, "largura": 0.31, "comprimento": 0.45},
    "CX 4R": {"altura": 0.17, "largura": 0.24, "comprimento": 0.42},
}
PEDIDO = {
    "numero_pedido": 1001, "nome_cliente": "CLIENTE EXEMPLO LTDA", "cnpj": "12345678000190",
    "cidade": "CURITIBA", "uf": "PR", "cep": "80000000",
    "valor_total": Decimal("3096.24"), "valor_produtos": Decimal("3096.24"),
}


@pytest.mark.parametrize("texto,esperado", [
    ("03", "CX 3"), ("n2", None), ("4r", "CX 4R"), ("4R", "CX 4R"), ("coq", "CX COQ"), ("10", "CX 10"),
])
def test_codigo_caixa(texto, esperado):
    if esperado is None:
        assert mensagem_grupo.codigo_caixa("2") == "CX 2"
    else:
        assert mensagem_grupo.codigo_caixa(texto) == esperado


def test_mensagem_transportadora():
    g = mensagem_grupo.interpretar("Pedido:1001/Ordem:004933\nTransportadora \n2 cx n2\n6 cx n4r\n8 vol.\n15:39-15:45\n03/11/2026\nJULIANA")
    assert g["pedido"] == 1001 and g["ordem"] == "004933" and g["tipo"] == "TRANSPORTADORA"
    assert [(c["quantidade"], c["codigo"]) for c in g["caixas"]] == [(2, "CX 2"), (6, "CX 4R")]
    assert g["total_volumes"] == 8 and g["avisos"] == []


def test_mensagem_nosso_carro_com_acento_e_grau():
    g = mensagem_grupo.interpretar("PEDIDO: 353693 / ORDEM: 004956\nNOSSO CARRO\n49 CXS - N°03\nPEDRO - 13:20 Á 13:55 - 04/11/26")
    assert g["tipo"] == "NOSSO_CARRO"
    assert g["caixas"][0]["quantidade"] == 49 and g["caixas"][0]["codigo"] == "CX 3"


def test_mensagem_mkt_e_funcionario():
    assert mensagem_grupo.interpretar("Pedido 353286/Ordem 004941\nMkt \n1 vol")["tipo"] == "MARKETING"
    f = mensagem_grupo.interpretar("PEDIDO: 355558 / ORDEM: 004952\nFUNCIONARIO\nPEDRO - 04/11/26")
    assert f["tipo"] == "FUNCIONARIO" and f["avisos"]


def test_total_divergente_gera_aviso():
    g = mensagem_grupo.interpretar("Pedido:1/Ordem:2\nTransportadora\n2 cx n2\n9 vol")
    assert any("9 volumes" in a for a in g["avisos"])


def test_montar_mensagem():
    g = mensagem_grupo.interpretar("Pedido:1001/Ordem:1\nTransportadora\n2 cx n2\n6 cx n4r\n8 vol.")
    texto, avisos = mensagem.montar(PEDIDO, g, MEDIDAS)
    assert "2 VOL - A - 0,27 - L - 0,31 - C - 0,46" in texto
    assert "6 VOL - A - 0,17 - L - 0,24 - C - 0,42" in texto
    assert "72 KG - R$ 3.096,24" in texto  # 8 caixas x 9 kg
    assert "CNPJ: 12.345.678/0001-90" in texto
    assert texto.endswith("FRETE PAGO PELO REMETENTE.")
    assert avisos == []


def test_caixa_sem_medida_e_volume_sem_tipo_avisam():
    g = mensagem_grupo.interpretar("Pedido:1/Ordem:1\nTransportadora\n1 cx n9\n3 vol")
    texto, avisos = mensagem.montar(PEDIDO, g, MEDIDAS)
    assert "1 VOL - A - ?" in texto and "2 VOL - A - ?" in texto
    assert len(avisos) == 2


def _tabela_sintetica(caminho):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = tabelas.ABA_ESTADOS
    ws.append(["REGIÃO", "ESTADOS", "SIGLA", "KRONOS", "GAIVOTA", "PAMPA"])
    ws.append(["SUL", "Paraná", "PR", None, None, None])
    ws.append(["SUL", "Santa Catarina", "SC", None, None, None])
    ws.append([])
    ws.append(["LEGENDA"])
    ws.append([None, "Atende"])
    ws.append([None, "Bloqueada"])
    atende = PatternFill("solid", fgColor=Color(theme=9, tint=-0.5))
    bloqueada = PatternFill("solid", fgColor="FFFF0000")
    ws["A6"].fill, ws["A7"].fill = atende, bloqueada
    ws["D2"].fill = atende            # KRONOS atende PR
    ws["E2"].fill = bloqueada         # GAIVOTA bloqueada PR
    ws["F2"].fill = atende            # PAMPA atende PR, coluna oculta
    ws["D3"].fill = PatternFill("solid", fgColor="FF00FF00")  # cor fora da legenda
    ws.column_dimensions["F"].hidden = True
    cx = wb.create_sheet(tabelas.ABA_CAIXAS)
    cx.append(["TIPO CAIXA", "ALTURA", "LARGURA", "COMPRIMENTO"])
    cx.append(["CX 2", 0.27, 0.31, 0.46])
    cx.append(["CX  4R", 0.17, 0.24, 0.42])
    wb.save(caminho)


def test_tabela_de_transportadoras(tmp_path):
    caminho = tmp_path / "tabela.xlsx"
    _tabela_sintetica(caminho)
    medidas, cob = tabelas.caixas_e_cobertura(caminho)
    assert medidas["CX 4R"] == {"altura": 0.17, "largura": 0.24, "comprimento": 0.42}
    pr = {x["transportadora"]: (x["situacao"], x["oculta"]) for x in cob["atendimento"]["PR"]}
    assert pr == {"KRONOS": ("Atende", False), "GAIVOTA": ("Bloqueada", False), "PAMPA": ("Atende", True)}
    assert cob["atendimento"]["SC"][0]["situacao"].startswith("cor sem legenda")


def test_historico_por_uf(tmp_path):
    caminho = tmp_path / "fretes.xlsx"
    wb = openpyxl.Workbook()
    f = wb.active
    f.title = "Fretes"
    f.append(["Pedido", "UF", "QTDE VOLUME"])
    f.append([1, "PR", 10])
    f.append([2, "PR", 4])
    f.append([3, "SP", 5])
    h = wb.create_sheet("historico_cotacoes")
    h.append(["Pedido", "Cliente", "Transportadora", "Valor Frete", "Prazo", "Escolhida"])
    h.append([1, "x", "Kronos", 200, 5, "Sim"])
    h.append([1, "x", "Gaivota", 250, 3, "Não"])
    h.append([2, "x", "Kronos", 80, 7, "Sim"])
    h.append([3, "x", "TEX", 90, 2, "Sim"])
    wb.save(caminho)
    r = historico.resumo_por_uf(caminho, "PR").set_index("Transportadora")
    assert r.loc["KRONOS", "Cotações"] == 2 and r.loc["KRONOS", "Escolhida"] == 2
    assert r.loc["KRONOS", "R$ por volume"] == 20  # mediana de 200/10 e 80/4
    assert "TEX" not in r.index


def test_sugestoes_so_ativas_e_ordem():
    from cotacao import sugestoes
    import pandas as pd
    cobertura = [
        {"transportadora": "KRONOS", "situacao": "Atende", "oculta": False},
        {"transportadora": "GAIVOTA", "situacao": "Bloqueada", "oculta": False},
        {"transportadora": "PAMPA", "situacao": "Atende", "oculta": True},
    ]
    resumo = pd.DataFrame([{"Transportadora": "KRONOS", "Cotações": 3, "Escolhida": 2,
                            "Prazo médio (dias)": 5.0, "R$ por volume": 20.0}])
    ativas = {"KRONOS": "WhatsApp", "GAIVOTA": "WhatsApp", "JATOBA": "site (portal)"}
    ativas["MISTRAL"] = "WhatsApp"
    t = sugestoes.montar(cobertura, resumo, ativas, colunas_tabela=["KRONOS", "GAIVOTA", "MISTRAL", "PAMPA"])
    assert list(t["Transportadora"]) == ["KRONOS", "JATOBA", "MISTRAL", "GAIVOTA"]  # bloqueada por último
    assert "PAMPA" not in set(t["Transportadora"])
    assert t.loc[1, "Situação na tabela"] == "fora da tabela"
    assert t.loc[2, "Situação na tabela"] == "não atende este estado"
    assert t.loc[0, "Escolhida"] == 2


def _config_temporaria(monkeypatch, tmp_path):
    from cotacao import config
    rede, cache = tmp_path / "rede", tmp_path / "cache"
    rede.mkdir()
    monkeypatch.setattr(config, "_MODELO_PASTA_CONSULTA", str(rede))
    monkeypatch.setattr(config, "PASTA_CACHE", cache)
    monkeypatch.delenv("FRETE_PLANILHA_FRETES", raising=False)
    monkeypatch.delenv("FRETE_TABELA_TRANSPORTADORAS", raising=False)
    return config, rede, cache


def test_planilha_lida_da_rede_e_copiada_para_cache(monkeypatch, tmp_path):
    config, rede, cache = _config_temporaria(monkeypatch, tmp_path)
    (rede / "FRETES MENSAIS - 2026.xlsx").write_bytes(b"v1")
    (rede / "~$FRETES MENSAIS - 2026.xlsx").write_bytes(b"lock do Excel")
    caminho, origem = config.planilha_fretes()
    assert origem == "rede" and caminho.name == "FRETES MENSAIS - 2026.xlsx"
    assert (cache / "FRETES MENSAIS - 2026.xlsx").read_bytes() == b"v1"


def test_sem_rede_usa_copia_automatica(monkeypatch, tmp_path):
    config, rede, cache = _config_temporaria(monkeypatch, tmp_path)
    (rede / "FRETES ESTADOS X TRANSP.xlsx").write_bytes(b"tabela")
    config.tabela_transportadoras()            # cria a cópia
    (rede / "FRETES ESTADOS X TRANSP.xlsx").unlink()  # "rede caiu"
    caminho, origem = config.tabela_transportadoras()
    assert origem == "cópia local" and caminho.parent == cache


def test_leitura_usa_a_copia_em_dia_e_gravacao_usa_a_rede(monkeypatch, tmp_path):
    """15/12 (rede lenta): quem só LÊ recebe a cópia de data/cache quando ela é igual à da rede; o Atualizar planilha
    (grava) continua com o caminho da rede."""
    config, rede, cache = _config_temporaria(monkeypatch, tmp_path)
    (rede / "FRETES MENSAIS - 2026.xlsx").write_bytes(b"v1")
    caminho, origem = config.planilha_fretes(para_ler=True)
    assert origem == "rede" and caminho.parent == cache and caminho.read_bytes() == b"v1"
    caminho, origem = config.planilha_fretes()
    assert origem == "rede" and caminho.parent == rede


def test_sem_rede_e_sem_copia(monkeypatch, tmp_path):
    config, _, _ = _config_temporaria(monkeypatch, tmp_path)
    assert config.planilha_fretes() == (None, "indisponível")


def test_mensagem_com_linha_de_total():
    """Formato de 06/11: a linha "TOTAL DE VOLS:22CXS" e o total, nao mais uma caixa."""
    msg = ("PEDIDO: 344956 / ORDEM: 004968\n TRANSPORTADORA\n  02 CXS - N°COQ\n  05 CXS - N°4R\n"
           "  14 CXS - N°02\n  01 CX - N°01\nTOTAL DE VOLS:22CXS\nPEDRO - 06/11/26 - 08:30 Á 10:29")
    g = mensagem_grupo.interpretar(msg)
    assert [(c["quantidade"], c["codigo"]) for c in g["caixas"]] == [(2, "CX COQ"), (5, "CX 4R"), (14, "CX 2"), (1, "CX 1")]
    assert g["total_volumes"] == 22 and g["avisos"] == []
    errado = mensagem_grupo.interpretar(msg.replace("VOLS:22", "VOLS:23"))
    assert errado["total_volumes"] == 23 and "23 volumes" in errado["avisos"][0]


def test_transportadoras_e_rastreio_de_25_11():
    """25/11 (usuário): Bravex saiu de tudo; Rodomax, Rotax e Jatoba com link de rastreio."""
    from cotacao import config
    assert "BRAVEX" not in config.TRANSPORTADORAS_ATIVAS
    assert {"RODOMAX", "ROTAX", "JATOBA"} <= set(config.RASTREIO) <= set(config.TRANSPORTADORAS_ATIVAS)


def test_previsao_do_frete_pelo_historico():
    """26/11 (usuário, item 11): previsão = R$ por volume típico em pedidos parecidos do MESMO estado x volumes."""
    import pandas as pd
    from cotacao import sugestoes
    base = pd.DataFrame([
        # Kronos em SP: 10 volumes ~ R$ 20/vol; um pedido de 100 volumes barato por volume não entra (não é parecido)
        ("KRONOS", "SP", 200.0, 10), ("KRONOS", "SP", 220.0, 10), ("KRONOS", "SP", 180.0, 10), ("KRONOS", "SP", 500.0, 100),
        ("TEX", "SP", 100.0, 10), ("TEX", "SP", 120.0, 12),                    # só 2 parecidas: usa todas de SP? 2 < 3
        ("GAIVOTA", "PA", 900.0, 10), ("GAIVOTA", "PA", 950.0, 10), ("GAIVOTA", "PA", 1000.0, 10),
    ], columns=["Transportadora", "UF", "Valor", "Volumes"])
    p = sugestoes.previsao(base, "SP", 10)
    assert p["KRONOS"][0] == 200.0 and "de 5 a 20 volumes" in p["KRONOS"][3]
    assert "TEX" not in p                                  # menos de 3 cotações em SP
    assert "GAIVOTA" not in p                             # outro estado não vale
    assert sugestoes.previsao(base, "SP", None) == {}
    tabela = sugestoes.com_previsao(pd.DataFrame({"Transportadora": ["KRONOS", "TEX"]}), base, "SP", 10)
    assert tabela["Previsão (R$)"].iloc[0] == 200.0 and pd.isna(tabela["Previsão (R$)"].iloc[1])
    assert tabela["Base da previsão"].iloc[1] == "sem histórico suficiente"


def test_exemplar_so_cota_com_a_mistral():
    """03/12 (usuário): no cliente EXEMPLAR a cotação mostra só a Mistral; os outros clientes não mudam."""
    from cotacao import sugestoes as sg
    assert sg.transportadora_fixa("EXEMPLAR COMERCIO LTDA") == "MISTRAL"
    assert sg.transportadora_fixa("Exemplar Nutrition") == "MISTRAL"
    assert sg.transportadora_fixa("CLIENTE TESTE LTDA") is None and sg.transportadora_fixa(None) is None
    cobertura = [{"transportadora": "KRONOS", "situacao": "Atende"}, {"transportadora": "MISTRAL", "situacao": "Atende"}]
    tabela = sg.montar(cobertura, None, colunas_tabela=["KRONOS", "MISTRAL"])
    assert len(tabela) > 1
    assert list(sg.so_a_transportadora(tabela, "MISTRAL")["Transportadora"]) == ["MISTRAL"]


def test_leitura_da_oc_fica_em_disco(tmp_path, monkeypatch):
    """03/12 (velocidade): o PDF já lido não é relido, nem depois de reabrir o painel (memória vazia)."""
    from cotacao import agendamentos as ag

    monkeypatch.setattr(ag, "ARQUIVO_LEITURAS", tmp_path / "leituras.json")
    monkeypatch.setattr(ag, "_DISCO", [])
    monkeypatch.setattr(ag, "_CACHE_OC", {})
    pdf = tmp_path / "pedido_1.pdf"
    pdf.write_text("x")
    lidos = []

    def ler(c):
        lidos.append(c)
        return "OC123456"
    assert ag._ler_com_cache(("pedido", 1, ""), pdf, ler) == "OC123456"
    monkeypatch.setattr(ag, "_DISCO", [])          # painel reaberto: memória vazia, disco cheio
    monkeypatch.setattr(ag, "_CACHE_OC", {})
    assert ag._ler_com_cache(("pedido", 1, ""), pdf, ler) == "OC123456"
    assert len(lidos) == 1


def test_troca_sem_saida_fica_fora_do_romaneio():
    """04/12: NF marcada como devolução/troca no faturamento, sem nova saída de mercadoria, não vai para romaneio/aba Fretes."""
    import sqlite3

    from cotacao import atualizador
    c = sqlite3.connect(":memory:")
    assert atualizador.nfs_troca_sem_saida(c) == set()          # banco sem a tabela
    c.execute("CREATE TABLE notas_troca (nf INTEGER, sai_mercadoria INTEGER, desfeito_em TEXT)")
    c.executemany("INSERT INTO notas_troca VALUES (?, ?, ?)",
                  [(281210, 0, None), (281574, 1, None), (281575, 0, "2026-12-04")])
    assert atualizador.nfs_troca_sem_saida(c) == {281210}


def test_nf_passada_para_o_nosso_carro_fica_fora_da_aba_fretes():
    """15/12: NF com transportadora no XML que o romaneio passou para o NOSSO CARRO não é proposta (NF 281170)."""
    import sqlite3
    from cotacao import atualizador
    conn = sqlite3.connect(":memory:")
    assert atualizador.nfs_passadas_para_carro_proprio(conn) == set()      # banco sem a tabela
    conn.execute("CREATE TABLE nfs_transporte_trocado (id INTEGER PRIMARY KEY, nf INTEGER, transportadora TEXT,"
                 " marcada_em TEXT, marcada_por TEXT, desfeita_em TEXT)")
    conn.executemany("INSERT INTO nfs_transporte_trocado (nf, transportadora, desfeita_em) VALUES (?,?,?)",
                     [(1, "NOSSO CARRO", None), (2, "KRONOS", None), (3, "NOSSO CARRO", "2026-12-01"),
                      (4, "CORREIOS", None)])
    assert atualizador.nfs_passadas_para_carro_proprio(conn) == {1}
