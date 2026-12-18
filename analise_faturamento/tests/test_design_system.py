"""14/12 (revisão visual): menu pelo fluxo de trabalho, estado dos cards e acabamento dos gráficos (só aparência)."""
import plotly.graph_objects as go

from dashboard.utils import portal, ui, visual


def _item(app, pagina, titulo):
    return {"app": app, "pagina": pagina, "titulo": titulo, "url": f"/{app}/{pagina}"}


def test_menu_reagrupado_sem_perder_paginas():
    menu = [{"grupo": "Controle", "itens": [_item("faturamento", "Faturar", "Faturar"),
                                            _item("faturamento", "Canceladas", "Canceladas")]},
            {"grupo": "Fretes", "itens": [_item("fretes", "Cotacoes", "Cotações"), _item("fretes", "Nova", "Nova")]},
            {"grupo": "Faturamento", "itens": [_item("faturamento", "inicio", "Faturamento"),
                                               _item("faturamento", "Liberacao_de_Pedidos", "Liberação")]}]
    novo = portal.organizar_menu(menu)
    assert [g["grupo"] for g in novo] == ["Pedidos", "Expedição e fretes", "Notas e exceções", "Vendas e análises", "Fretes"]
    assert [i["pagina"] for i in novo[0]["itens"]] == ["Liberacao_de_Pedidos", "Faturar"]   # ordem do fluxo
    assert novo[3]["itens"][0]["titulo"] == "Visão geral do faturamento"
    assert novo[-1]["itens"][0]["pagina"] == "Nova"        # página fora da organização não some
    assert sum(len(g["itens"]) for g in novo) == 6
    assert all(g["icone"].startswith(":material/") for g in novo)


def test_estado_do_card_pelo_titulo():
    assert ui.estado_do_card("Pendências", "20") == "atencao"
    assert ui.estado_do_card("Valor pendente", "R$ 0,00") == "apagado"
    assert ui.estado_do_card("Faturamento do dia", "R$ 10,00") == "destaque"
    assert ui.estado_do_card("clientes", "3") == ""


def test_acabamento_so_muda_aparencia():
    f = go.Figure(go.Scatter(x=[1, 2, 3], y=[3, 5, 4], mode="lines"))
    visual._com_tema(f)
    assert list(f.data[0].y) == [3, 5, 4] and f.data[0].line.shape == "spline" and f.data[0].fill == "tozeroy"
    neg = go.Figure(go.Scatter(x=[1, 2], y=[-1, 2]))
    visual._com_tema(neg)
    assert neg.data[0].fill is None            # com negativo não preenche até o zero
    barras = go.Figure(go.Bar(x=["a"], y=[1]))
    visual._com_tema(barras)
    assert list(barras.data[0].y) == [1]       # barra: dados iguais (a profundidade é CSS)
