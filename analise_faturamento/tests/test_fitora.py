"""Leitor das DANFEs da Fitora (dois modelos) com textos e PDFs sintéticos (nenhum dado real)."""

import zipfile

import pytest

from scripts import ler_danfe_fitora as L

CHAVE = "3526 1111 4447 7700 0242 5500 1000 0341 7612 1161 1018"
CHAVE_BLING = "3526 0311 4447 7700 0242 5500 1000 0272 4512 5355 8127"


def texto_protheus(info="FITORA MARKETING - PESSOA EXEMPLO INFLUENCER", chave=CHAVE):
    linhas = [
        "DANFE", "N. 000034176", "SÉRIE 1", chave, "CHAVE DE ACESSO DA NF-E",
        "NATUREZA DA OPERAÇÃO", "REMESSA EM BONIFICACAO, DOACAO OU BRINDE",
        "PROTOCOLO DE AUTORIZAÇÃO DE USO", "135264804426171 09/11/2026 16:43:06-03:00",
        "NOME/RAZÃO SOCIAL", "CLIENTE EXEMPLO LTDA", "CNPJ/CPF", "11.222.333/0001-44",
        "MUNICIPIO", "SAO PAULO", "FONE/FAX", "UF", "SP", "DATA DE EMISSÃO", "09/11/2026     ",
        "VALOR TOTAL DOS PRODUTOS", "              2.094,00", "VALOR DO FRETE", "0,00", "DESCONTO", "0,00",
        "VALOR TOTAL DA NOTA", "              2.094,00",
        "INFORMAÇÕES COMPLEMENTARES", info, "RESERVADO AO FISCO",
        "DADOS DO PRODUTO / SERVIÇO", "COD. PROD", "DESCR PROD", "NCM/SH", "CST", "CFOP", "UN", "QUANT.",
        "ALIQUOTA",
        # item 1: código e descrição continuam depois das alíquotas
        "PA28LUMX", "HIDRO 100 90", "21069030", "020", "5910", "UN", "6,0000", "297,0000", "1.782,00", "0,00",
        "297,0000", "1.782,00", "1.188,06", "0,00", "213,85", "0,00", "0,00", "18.00%", "0.00%",
        ".0011", "0G AO LEITE ", "- MARCAX", "- - - - - - - - - - - -",
        # item 2
        "PA26ORLA", "TERMO 6 ULTRA ", "21069030", "020", "5910", "UN", "20,0000", "15,6000", "312,00", "0,00",
        "15,6000", "312,00", "0,00", "0,00", "0,00", "0,00", "0,00", "18.00%", "0.00%",
        ".0005", "CONCENTRADO", "- - - - - - - - - - - -",
    ]
    return "\n".join(linhas)


def texto_bling():
    return "\n".join([
        "Bling - DANFE", "Nº 027245", "Chave de acesso", CHAVE_BLING,
        "Natureza da operação", "Venda de mercadoria a Contribuinte- RN",
        "Protocolo de autorização de uso", "135261055751693 19/03/2026 10:28:01",
        "Nome / Razão Social", "FITORA - LOJA EXEMPLO", "CNPJ/CPF", "11.222.333/0001-44",
        "Município", "Curitiba", "UF", "PR", "Data emissão", "19/03/2026",
        "Valor total dos produtos", "1.032,68", "Valor do frete", "0,00", "Desconto", "0,00",
        "Valor total da nota", "1.032,68", "Itens da nota fiscal",
        "Código Descrição do produto/serviço", "NCM/SH CST CFOP UN Qtde Preço un Preço total BC ICMS Vlr.ICMS Vlr.IPI %ICMS",
        "%IPI",
        # NCM/CST/CFOP em três linhas e total + BC na mesma linha
        "1764522 CREATINA EXEMPLO 500G - POTE", "21069030", "020", "5.102 UN", "3", "59,90", "179,70 119,79",
        "21,56", "0,00 18,0000 0,00",
        # código colado em "100%"
        "1764897100% WHEY EXEMPLO 900G BAUNILHA", "21069030 000 6.102 UN", "4", "79,90", "319,60", "319,60",
        "38,35", "0,0012,0000 0,00",
        # código de 6 dígitos e NCM colado na descrição
        "924102 WHEY ISOLADO EXEMPLO REFIL21069030 200 6.102 UN", "2", "266,69", "533,38", "533,38", "21,34",
        "0,00 4,0000 0,00",
        "Cálculo do ISSQN", "Dados adicionais", "Reservado ao fisco",
    ])


def test_protheus_cabecalho_itens_e_influencer():
    lido = L.ler_texto(texto_protheus())
    n = lido["nota"]
    assert (n["modelo"], n["numero"], n["serie"], n["data"], n["uf"], n["municipio"]) == \
        ("protheus", 34176, "1", "2026-11-09", "SP", "SAO PAULO")
    assert (n["valor_total"], n["documento"], n["influencer"], n["itens_ok"]) == (2094.0, "11222333000144",
                                                                                 "PESSOA EXEMPLO", 1)
    assert [(i["codigo"], i["descricao"], i["cfop"], i["quantidade"], i["valor_total"]) for i in lido["itens"]] == [
        ("PA28LUMX.0011", "HIDRO 100 900G AO LEITE - MARCAX", "5910", 6.0, 1782.0),
        ("PA26ORLA.0005", "TERMO 6 ULTRA CONCENTRADO", "5910", 20.0, 312.0)]


def test_bling_tres_jeitos_de_quebrar_a_linha():
    lido = L.ler_texto(texto_bling())
    n = lido["nota"]
    assert (n["modelo"], n["numero"], n["data"], n["uf"], n["influencer"], n["itens_ok"]) == \
        ("bling", 27245, "2026-03-19", "PR", None, 1)
    assert [(i["codigo"], i["descricao"], i["cfop"], i["quantidade"], i["valor_total"]) for i in lido["itens"]] == [
        ("1764522", "CREATINA EXEMPLO 500G - POTE", "5102", 3.0, 179.70),
        ("1764897", "100% WHEY EXEMPLO 900G BAUNILHA", "6102", 4.0, 319.60),
        ("924102", "WHEY ISOLADO EXEMPLO REFIL", "6102", 2.0, 533.38)]


def test_soma_diferente_marca_itens_incompletos():
    texto = texto_protheus().replace("              2.094,00", "              9.999,00", 1)
    assert L.ler_texto(texto)["nota"]["itens_ok"] == 0
    with pytest.raises(ValueError):
        L.ler_texto("um PDF qualquer")


def test_nome_do_influencer():
    assert L.nome_influencer("FITORA MARKETING - ANDRE PERSONAL - INFLUENCER") == "ANDRE PERSONAL"
    assert L.nome_influencer("FITORA MARKETING - PEDIDO RENATA INFLUENCER - MAIO") == "RENATA"
    assert L.nome_influencer("PEDIDO INFLUENCER - SERA ENTREGUE VIA TRANSPORTADORA") == "INFLUENCER (SEM NOME)"
    assert L.nome_influencer("LOJISTA MAZZEI") is None


def _pdf(texto):
    import fitz

    doc = fitz.open()
    pagina = doc.new_page(width=600, height=4000)
    for n, linha in enumerate(texto.split("\n")):
        pagina.insert_text((20, 20 + n * 12), linha, fontsize=8)
    return doc.tobytes()


def test_varredura_pasta_e_zip_sem_repetir(tmp_path):
    pasta = tmp_path / "NOTAS FITORA"
    (pasta / "NOTAS").mkdir(parents=True)
    pdf = _pdf(texto_protheus())
    (pasta / "NF 34176.pdf").write_bytes(pdf)
    with zipfile.ZipFile(pasta / "NOTAS" / "NF 01 A 10.zip", "w") as z:
        z.writestr("NF 34176.pdf", pdf)                                  # a mesma nota dentro do zip
        z.writestr("NF 99.pdf", _pdf(texto_protheus(chave=CHAVE.replace("0242", "0161"))))   # da matriz
    (pasta / "CCE 34176.pdf").write_bytes(b"%PDF")                       # carta de correção: fora
    db = tmp_path / "fitora.db"

    simulado = L.varrer(pasta, db, simular=True, log=lambda *_: None)
    assert simulado["novas"] == 1 and not L.conectar(db).execute("SELECT COUNT(*) FROM notas").fetchone()[0]

    r1 = L.varrer(pasta, db, log=lambda *_: None)
    r2 = L.varrer(pasta, db, log=lambda *_: None)
    assert (r1["vistos"], r1["novas"], r1["repetidas"], r1["outro_emitente"], r1["erros"]) == (3, 1, 1, 1, 0)
    assert (r2["ja_lidos"], r2["novas"]) == (3, 0)                       # não relê
    conn = L.conectar(db)
    assert conn.execute("SELECT COUNT(*) FROM notas").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM itens").fetchone()[0] == 2


def test_calculos_do_painel():
    import pandas as pd

    from dashboard.utils import fitora as nf

    notas = pd.DataFrame([
        {"chave": "A", "numero": 1, "data": "2026-11-03", "destinatario": "LOJA X", "documento": "1", "uf": "SP",
         "valor_total": 1000.0, "influencer": None, "itens_ok": 1},
        {"chave": "B", "numero": 2, "data": "2026-11-04", "destinatario": "LOJA Y", "documento": "2", "uf": "PR",
         "valor_total": 500.0, "influencer": None, "itens_ok": 1},
        {"chave": "C", "numero": 3, "data": "2026-11-05", "destinatario": "FULANA", "documento": "3", "uf": "SP",
         "valor_total": 300.0, "influencer": "FULANA", "itens_ok": 0},
    ])
    itens = pd.DataFrame([
        {"chave": "A", "codigo": "P1", "descricao": "WHEY", "cfop": "5102", "quantidade": 2, "valor_liquido": 900.0},
        {"chave": "A", "codigo": "P2", "descricao": "BRINDE", "cfop": "5910", "quantidade": 1, "valor_liquido": 100.0},
        {"chave": "B", "codigo": "P1", "descricao": "WHEY 900G", "cfop": "6102", "quantidade": 1, "valor_liquido": 500.0},
        {"chave": "C", "codigo": "P1", "descricao": "WHEY", "cfop": "5910", "quantidade": 3, "valor_liquido": 300.0},
    ])
    n, i = nf.preparar(notas, itens)
    assert dict(zip(n["chave"], n["tipo"])) == {"A": "venda", "B": "venda", "C": "bonificação"}
    r = nf.resumo(n)
    # faturamento = 1000 - 100 (bonificado dentro da venda) + 500
    assert (r["faturamento"], r["notas_venda"], r["clientes"], r["bonificacoes"]) == (1400.0, 2, 2, 400.0)
    assert (r["notas_mkt"], r["valor_mkt"], r["itens_incompletos"]) == (1, 300.0, 1)
    p = nf.produtos(i).set_index("codigo")
    assert (p.loc["P1", "valor"], p.loc["P1", "quantidade"], p.loc["P1", "descricao"]) == (1400.0, 3, "WHEY 900G")
    assert "P2" not in p.index                                  # bonificação fica fora dos produtos vendidos
    inf = nf.influencers(n, i)
    assert list(zip(inf["influencer"], inf["notas"], inf["produtos"])) == [("FULANA", 1, 3)]
    assert list(nf.por_mes(n)["faturamento"]) == [1400.0]


def test_classificar_notas_fora_da_rfl(tmp_path):
    """24/11: nota que não é da RFL pode ser marcada como influencer, marketing ou cliente."""
    import sqlite3

    import pandas as pd

    from dashboard.utils import fitora as nf

    rfl = nf.RFL_RAIZ + "000114"
    notas = pd.DataFrame([
        {"chave": "A" * 44, "numero": 1, "data": "2026-11-23", "destinatario": "PAMPLONA - RFL", "documento": rfl,
         "uf": "SP", "valor_total": 1000.0, "influencer": None, "itens_ok": 1},
        {"chave": "B" * 44, "numero": 2, "data": "2026-11-23", "destinatario": "EVENTOS EXEMPLO LTDA",
         "documento": "11111111000191", "uf": "SP", "valor_total": 843.0, "influencer": None, "itens_ok": 1},
        {"chave": "C" * 44, "numero": 3, "data": "2026-11-23", "destinatario": "PESSOA EXEMPLO",
         "documento": "12345678901", "uf": "SP", "valor_total": 300.0, "influencer": None, "itens_ok": 1},
        {"chave": "D" * 44, "numero": 4, "data": "2026-11-23", "destinatario": "LOJA EXEMPLO",
         "documento": "22222222000191", "uf": "SP", "valor_total": 400.0, "influencer": None, "itens_ok": 1},
    ])
    itens = pd.DataFrame([
        {"chave": "A" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5102", "quantidade": 1, "valor_liquido": 1000.0},
        {"chave": "B" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5910", "quantidade": 1, "valor_liquido": 843.0},
        {"chave": "C" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5910", "quantidade": 1, "valor_liquido": 300.0},
        {"chave": "D" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5102", "quantidade": 1, "valor_liquido": 400.0},
    ])
    n, _ = nf.preparar(notas, itens)
    assert list(n["classe"]) == ["cliente", nf.A_CLASSIFICAR, nf.A_CLASSIFICAR, nf.A_CLASSIFICAR]
    assert set(nf.nao_rfl(n)["numero"]) == {2, 3, 4}
    assert nf.resumo(n)["a_classificar"] == 3

    banco = tmp_path / "fitora.db"
    with sqlite3.connect(banco) as c:
        c.execute("CREATE TABLE notas (chave TEXT)")
    with pytest.raises(ValueError):
        nf.classificar({"B" * 44: "outra"}, db_path=banco)
    # "influencer" e "marketing" (nomes antigos) viram a classe única marketing/influencer (24/11)
    assert nf.classificar({"B" * 44: "marketing", "C" * 44: nf.MKT, "D" * 44: "cliente"}, "teste", banco) == 3
    assert list((tmp_path / "backups").glob("fitora_antes_classificacao_*.db"))          # backup na 1ª vez
    assert nf.classificar({"B" * 44: nf.MKT}, "teste", banco) == 0                          # igual: nada muda
    with sqlite3.connect(banco) as c:
        classes = nf._classes_salvas(c)
    n, _ = nf.preparar(notas, itens, classes)
    r = nf.resumo(n)
    assert (r["notas_mkt"], r["valor_mkt"], r["destinatarios_mkt"], r["a_classificar"]) == (2, 1143.0, 2, 0)
    assert r["clientes"] == 2 and r["notas"] == 4                                         # RFL + VIDA LEVE
    assert n.set_index("numero").loc[3, "influencer"] == "PESSOA EXEMPLO"
    nf.classificar({"C" * 44: ""}, "teste", banco)                                       # desfazer
    with sqlite3.connect(banco) as c:
        assert "C" * 44 not in nf._classes_salvas(c)


def test_ranking_por_loja():
    """27/11 (usuário): posição pelo faturamento, % do total e acumulado, ticket médio."""
    import pandas as pd
    from dashboard.utils import fitora
    cli = pd.DataFrame({"loja": ["LOJA A", "LOJA B", "LOJA C"], "empresa": ["E1", "E1", "E2"],
                        "cnpj": ["1", "2", "3"], "faturamento": [100.0, 300.0, 100.0], "notas": [1, 3, 2],
                        "uf": ["SP"] * 3, "ultima": [None] * 3, "nomes": [1] * 3})
    r = fitora.ranking_lojas(cli)
    assert list(r["loja"]) == ["LOJA B", "LOJA C", "LOJA A"] and list(r["posicao"]) == [1, 2, 3]  # empate: mais notas
    assert list(r["pct"].round(1)) == [60.0, 20.0, 20.0] and r["pct_acum"].iloc[-1] == 100
    assert list(r["ticket"]) == [100.0, 50.0, 100.0]
    assert fitora.ranking_lojas(cli.iloc[0:0]).empty


def test_transferencia_fora_do_faturamento_e_dos_clientes(tmp_path):
    """03/12 (usuário pôs a classe "transferencia"): CFOP 5151/5152/6151/6152 já vem marcada; não é venda nem cliente."""
    import pandas as pd

    from dashboard.utils import fitora as nf

    notas = pd.DataFrame([
        {"chave": "T" * 44, "numero": 9, "data": "2026-12-01", "destinatario": "MATRIZ EXEMPLO LTDA",
         "documento": "99999999000191", "uf": "SP", "valor_total": 2203.12, "influencer": None, "itens_ok": 1},
        {"chave": "V" * 44, "numero": 10, "data": "2026-12-01", "destinatario": "LOJA EXEMPLO",
         "documento": "22222222000191", "uf": "SP", "valor_total": 400.0, "influencer": None, "itens_ok": 1},
    ])
    itens = pd.DataFrame([
        {"chave": "T" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5151", "quantidade": 1, "valor_liquido": 2203.12},
        {"chave": "V" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5102", "quantidade": 1, "valor_liquido": 400.0},
    ])
    n, _ = nf.preparar(notas, itens)
    assert dict(zip(n["numero"], n["tipo"])) == {9: "transferência", 10: "venda"}
    assert dict(zip(n["numero"], n["classe"])) == {9: nf.TRANSF, 10: nf.A_CLASSIFICAR}
    r = nf.resumo(n)
    assert (r["faturamento"], r["notas_transf"], r["valor_transf"]) == (400.0, 1, 2203.12)
    # venda marcada à mão como transferência não conta como cliente
    n2, _ = nf.preparar(notas, itens, {"V" * 44: nf.TRANSF})
    assert nf.resumo(n2)["clientes"] == 0
    assert nf.CLASSES[nf.TRANSF] == "Transferencia"
    banco = tmp_path / "fitora.db"
    import sqlite3
    with sqlite3.connect(banco) as c:
        c.execute("CREATE TABLE notas (chave TEXT)")
    assert nf.classificar({"T" * 44: "transferencia"}, "teste", banco) == 1


def test_relatorio_da_fitora():
    """03/12 (usuário): relatório à parte da Fitora (lojas, influencers, tudo faturado), Excel e PDF."""
    import pandas as pd

    from dashboard.utils import fitora as nf
    from dashboard.utils import relatorio_fitora as rn
    from dashboard.utils import relatorios as R

    rfl = nf.RFL_RAIZ
    notas = pd.DataFrame([
        {"chave": "A" * 44, "numero": 1, "data": "2026-11-03", "destinatario": "LOJA UM - RFL", "documento": rfl + "000101",
         "uf": "SP", "valor_total": 1000.0, "influencer": None, "itens_ok": 1, "natureza": "VENDA"},
        {"chave": "B" * 44, "numero": 2, "data": "2026-11-04", "destinatario": "LOJA DOIS - RFL", "documento": rfl + "000202",
         "uf": "SP", "valor_total": 500.0, "influencer": None, "itens_ok": 1, "natureza": "VENDA"},
        {"chave": "C" * 44, "numero": 3, "data": "2026-11-05", "destinatario": "PESSOA EXEMPLO", "documento": "12345678901",
         "uf": "RJ", "valor_total": 300.0, "influencer": "PESSOA EXEMPLO", "itens_ok": 1, "natureza": "REMESSA"},
        {"chave": "D" * 44, "numero": 4, "data": "2026-11-06", "destinatario": "MATRIZ EXEMPLO", "documento": "99999999000191",
         "uf": "SP", "valor_total": 200.0, "influencer": None, "itens_ok": 1, "natureza": "TRANSFERENCIA"},
    ])
    itens = pd.DataFrame([
        {"chave": "A" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5102", "quantidade": 2, "valor_liquido": 1000.0},
        {"chave": "B" * 44, "codigo": "P2", "descricao": "CREATINA", "cfop": "5102", "quantidade": 1, "valor_liquido": 500.0},
        {"chave": "C" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5910", "quantidade": 3, "valor_liquido": 300.0},
        {"chave": "D" * 44, "codigo": "P1", "descricao": "WHEY", "cfop": "5151", "quantidade": 1, "valor_liquido": 200.0},
    ])
    n, i = nf.preparar(notas, itens)
    r = rn.montar(n, i, pd.Timestamp("2026-11-01").date(), pd.Timestamp("2026-11-30").date())
    kpis = {k[0]: k[1] for k in r.kpis}
    assert kpis["Faturamento (valor cobrado)"] == 1500.0 and kpis["Lojas atendidas"] == 2
    assert kpis["Marketing/Influencer"] == 300.0 and kpis["Transferências"] == 200.0
    t = {x.nome: x.df for x in r.tabelas}
    assert list(t["Top lojas"]["Loja"]) == ["LOJA UM - RFL", "LOJA DOIS - RFL"]
    assert list(t["Marketing e influencers"]["Destinatário"]) == ["PESSOA EXEMPLO"]
    assert set(t["Por tipo de nota"]["Tipo de nota"]) == {"Venda", "Marketing/Influencer", "Transferência"}
    assert len(t["Notas"]) == 4 and list(t["Transferências"]["NF"]) == [4]
    assert R.gerar_pdf([r], "Relatório Fitora", "nov/26")[:4] == b"%PDF"
    assert R.gerar_excel([r], "Relatório Fitora", "nov/26")[:2] == b"PK"
    assert rn.montar(n, i, pd.Timestamp("2025-01-01").date(), pd.Timestamp("2025-01-31").date()).vazio
