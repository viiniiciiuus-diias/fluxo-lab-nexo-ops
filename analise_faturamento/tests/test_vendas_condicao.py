"""03/12 (usuário): vendas por condição de pagamento e por forma de pagamento. Dados sintéticos."""
import pandas as pd

from dashboard.utils import vendas_condicao as vc


def test_forma_de_pagamento_pelas_regras_combinadas():
    f = lambda c: vc.forma_de_pagamento(c, {"035", "126"})  # noqa: E731
    assert f("035 - LINK PGTO 3X") == "Link de pagamento"
    assert f("001 - A VISTA") == "À vista" and f("001 - À VISTA") == "À vista"
    assert f("160 - ATO + BOLETO ATE 10 PARCELAS") == "Entrada no ato + boleto"
    assert f("126 - OUTRA SEM BOLETO") == "Sem boleto (outros)" and f("090 - COLIBRI 30 DIAS") == "Sem boleto (outros)"
    assert f("021 - 30 +60 +90 DDL") == "Boleto a prazo"
    assert f(None) == vc.SEM_PEDIDO and f("") == vc.NAO_LIDA


def test_tabelas_por_forma_e_condicao_somam_o_faturamento():
    docs = pd.DataFrame({"numero": ["000000001", "000000002", "000000003", "000000004"],
                         "valor": [100.0, 50.0, 30.0, 20.0],
                         "documento_destinatario": ["A", "A", "B", "C"]})
    cond = {1: "021 - 30 +60 +90 DDL", 2: "021 - 30 +60 +90 DDL", 3: "001 - A VISTA"}    # a 4 sem pedido
    forma, por_cond = vc.tabelas(docs, cond)
    assert list(forma["Forma de pagamento"]) == ["Boleto a prazo", "À vista", vc.SEM_PEDIDO]
    b = forma.iloc[0]
    assert (b["Notas"], b["Clientes"], b["Faturamento"], b["Ticket médio"]) == (2, 1, 150.0, 75.0)
    assert round(forma["% do total"].sum()) == 100 and forma["Faturamento"].sum() == 200.0
    assert set(por_cond["Condição de pagamento"]) == {"30 / 60 / 90 DDL", "À VISTA", vc.SEM_PEDIDO}
    vazio_f, vazio_c = vc.tabelas(docs.iloc[0:0], cond)
    assert vazio_f.empty and vazio_c.empty


def test_pdf_com_rosca_e_sem_grafico_de_um_mes_so():
    """03/12 (usuário: gráficos simples, informação amontoada): rosca da forma de pagamento, gráfico de colunas com
    uma categoria só fica de fora e tabelas pequenas lado a lado; o PDF continua saindo."""
    from dashboard.utils import relatorios as R
    forma = pd.DataFrame({"Forma de pagamento": ["Boleto a prazo", "À vista", "Link de pagamento"],
                          "Notas": [3, 2, 1], "Faturamento": [700.0, 200.0, 100.0]})
    um_mes = pd.DataFrame({"Mês": ["11/2026"], "Faturamento": [1000.0]})
    dois = pd.DataFrame({"Mês": ["10/2026", "11/2026"], "Faturamento": [800.0, 1000.0]})
    t_rosca = R.Tabela("Por forma de pagamento", forma, {"Faturamento": "moeda", "Notas": "int"},
                       grafico=("rosca", "Forma de pagamento", "Faturamento"), pdf_linhas=None)
    assert R._desenho_grafico(forma, t_rosca, 330) is not None
    assert not R._grafico_util(R.Tabela("Evolução", um_mes, grafico=("coluna", "Mês", "Faturamento")))
    assert R._grafico_util(R.Tabela("Evolução", dois, grafico=("coluna", "Mês", "Faturamento")))
    rel = R.Relatorio(prefixo="Vendas", titulo="Vendas", kpis=[("Faturamento", 1000.0, "moeda", "")],
                      destaques=["um"], analises=["dois"],
                      tabelas=[R.Tabela("A", um_mes, {"Faturamento": "moeda"}, pdf_linhas=None),
                               R.Tabela("B", dois, {"Faturamento": "moeda"}, pdf_linhas=None), t_rosca])
    assert R.gerar_pdf([rel], "teste", "nov/26")[:4] == b"%PDF"
    assert R.gerar_excel([rel], "teste", "nov/26")[:2] == b"PK"      # rosca vira barra no Excel


def test_condicao_sem_o_codigo_do_protheus():
    """03/12 (usuário): a condição aparece sem o código na frente; a classificação continua usando o código."""
    # 04/12 (usuário): prazos no mesmo formato "30 / 45 / 60 DDL"
    assert vc.sem_codigo("040 - 30 +40 +50 +60 DDL") == "30 / 40 / 50 / 60 DDL"
    assert vc.sem_codigo("001 - A VISTA") == "À VISTA"
    assert vc.sem_codigo("143 - 35,45,55,65,75,85 DD") == "35 / 45 / 55 / 65 / 75 / 85 DDL"
    assert vc.sem_codigo("A VISTA") == "À VISTA" and vc.sem_codigo(None) is None


def test_condicoes_de_prazo_padronizadas():
    for bruto in ("030 - 30 +45 +60 DDL", "058 - 30 + 45 + 60 DDL", "30+45+60", "30 + 45 + 60", "30,45,60 DD"):
        assert vc.sem_codigo(bruto) == "30 / 45 / 60 DDL"
    assert vc.sem_codigo("177 - 60 DDL") == "60 DDL"
    for igual in ("LINK PGTO 3X", "COND BAZAR ESTRELA ATE R$ 14.700", "ATO + BOLETO ATE 10 PARCELAS", "DEVOLUCAO"):
        assert vc.sem_codigo("123 - " + igual) == igual
    assert vc.forma_de_pagamento("035 - LINK PGTO 3X", ("035",)) == "Link de pagamento"
    assert vc.forma_de_pagamento("186 - CONDICAO X", ("186",)) == "Sem boleto (outros)"
    docs = pd.DataFrame({"numero": [1, 2], "valor": [100.0, 50.0], "documento_destinatario": ["a", "b"]})
    _, por_cond = vc.tabelas(docs, {1: "021 - 30 +60 +90 DDL", 2: "001 - A VISTA"})
    assert set(por_cond["Condição de pagamento"]) == {"30 / 60 / 90 DDL", "À VISTA"}


def test_titulo_e_eixo_dos_graficos():
    """03/12 (usuário): título "Top 10 clientes" (não "Faturamento por Cliente") e eixo sem casas decimais, espaçado."""
    from dashboard.utils import relatorios as R
    cli = pd.DataFrame({"Cliente": [f"C{k}" for k in range(15)], "Faturamento": [1000.0 * (15 - k) for k in range(15)]})
    uf = pd.DataFrame({"UF": [f"U{k}" for k in range(12)], "Frete": [10.0] * 12})
    assert R.titulo_grafico(R.Tabela("Top clientes", cli, grafico=("barra", "Cliente", "Faturamento")), 10) == "Top 10 clientes"
    assert R.titulo_grafico(R.Tabela("Por UF", uf, grafico=("barra", "UF", "Frete")), 10) == "Top 10 por UF (frete)"
    assert R.titulo_grafico(R.Tabela("Evolução mensal", cli, grafico=("coluna", "Cliente", "Faturamento")), 15) == \
        "Evolução mensal"
    assert R._passo_redondo(692490.06) == 200000.0 and R._passo_redondo(1435559.72) == 500000.0
    assert R._passo_redondo(0) is None and R._passo_redondo(float("nan")) is None
    assert "," in R.FORMATO_EIXO_MOEDA and ".00" not in R.FORMATO_EIXO_MOEDA


def test_nome_do_arquivo_do_relatorio():
    """03/12 (usuário): "Relatorio Vendas 01-11-2026 a 30-11-2026"; sem acento nem caractere proibido no Windows."""
    from dashboard.utils import relatorios as R
    assert R.nome_arquivo("Relatorio Vendas", "2026-11-01", "2026-11-30", "xlsx") == \
        "Relatorio Vendas 01-11-2026 a 30-11-2026.xlsx"
    assert R.nome_arquivo("Relatorio Vendas resumido", "2026-11-01", "2026-11-01", "pdf") == \
        "Relatorio Vendas resumido 01-11-2026 a 01-11-2026.pdf"
    assert R.nome_arquivo("Relatorio Vendedor JOÃO A/B: C", "2026-12-01", "2026-12-03", "pdf") == \
        "Relatorio Vendedor JOAO A B C 01-12-2026 a 03-12-2026.pdf"


def test_rotulos_do_filtro_por_condicao():
    """16/12 (usuário): filtro de forma/condição na barra da página Vendas (mesmos textos dos relatórios)."""
    from dashboard.utils.filters import rotulos_condicao
    cond = {1: "040 - 30 +40 +50 +60 DDL", 2: "035 - LINK PGTO 3X", 3: ""}
    formas, conds = rotulos_condicao(["1", 2, 3, 4, None], cond, {"035"})
    assert formas == ["Boleto a prazo", "Link de pagamento", "Condição não lida", "Sem pedido ligado", "Sem pedido ligado"]
    assert conds == ["30 / 40 / 50 / 60 DDL", "LINK PGTO 3X", "Condição não lida", "Sem pedido ligado",
                     "Sem pedido ligado"]
