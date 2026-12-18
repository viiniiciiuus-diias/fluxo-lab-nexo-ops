"""Organização do menu do topo por módulo (17/12, usuário: menu de volta ao topo, igual no portal e nos painéis).

FONTE ÚNICA: o portal usa aqui e manda o resultado aos painéis em /interno/sessao ("modulos"). Os painéis só desenham;
a ORGANIZACAO que eles ainda têm em utils/portal.py vale só se o portal não mandar (portal antigo, antes de reiniciar).
Só apresentação: o que cada pessoa vê continua vindo das permissões. Página nova: pôr aqui (e em config.PAGINAS).
"""

# (grupo, ícone, páginas na ordem de uso). Ícone = nome de um desenho em templates/base.html (macro icone).
ORGANIZACAO = [
    ("Hoje", "hoje", ["faturamento/Resumo_do_dia", "faturamento/Saude_dos_Dados"]),
    ("Pedidos", "pedidos", ["faturamento/Liberacao_de_Pedidos", "faturamento/Separacao_de_Pedidos",
                            "fretes/Agendamentos", "faturamento/Faturar", "faturamento/Consultar_Pedido"]),
    ("Expedição e fretes", "fretes", [
        "fretes/Cotacoes", "fretes/Romaneio", "fretes/Saidas_do_dia", "fretes/Atualizar_planilha",
        "fretes/Ocorrencias", "fretes/Rateio_de_frete", "fretes/inicio", "faturamento/Fretes"]),
    ("Notas e exceções", "notas", [
        "faturamento/Canceladas", "faturamento/Devolucoes", "faturamento/Bonificacoes",
        "faturamento/Transferencias", "faturamento/Exportacao", "faturamento/CFOPs"]),
    ("Vendas e análises", "analises", [
        "faturamento/Central_de_Analises", "faturamento/inicio", "faturamento/Vendas", "faturamento/Vendedores",
        "faturamento/Produtos",
        "faturamento/Previsao", "faturamento/Regioes", "faturamento/Relatorios"]),
    ("Financeiro", "financeiro", ["faturamento/Financeiro", "faturamento/Cobranca", "faturamento/Qualidade_Clientes"]),
    ("Filial e estoque", "estoque", ["faturamento/Fitora", "portal/estoque"]),
]
TITULOS_MENU = {"faturamento/inicio": "Visão geral do faturamento", "fretes/inicio": "Análise de fretes",
                "faturamento/Fretes": "Fretes x faturamento", "faturamento/Saude_dos_Dados": "Pendências (Saúde dos dados)"}


def organizar(menu):
    """Reagrupa o menu de config.menu_do_usuario: [{"grupo", "icone", "itens"}], sem perder nenhum item."""
    itens = {f'{i["app"]}/{i["pagina"]}': i for g in menu for i in g.get("itens", [])}
    usados, saida = set(), []
    for grupo, icone, chaves in ORGANIZACAO:
        lista = [dict(itens[c], titulo=TITULOS_MENU.get(c, itens[c]["titulo"])) for c in chaves if c in itens]
        usados.update(c for c in chaves if c in itens)
        if lista:
            saida.append({"grupo": grupo, "icone": icone, "itens": lista})
    for g in menu:                      # página nova que não está na organização: no fim, como veio
        resto = [i for i in g.get("itens", []) if f'{i["app"]}/{i["pagina"]}' not in usados]
        if resto:
            saida.append({"grupo": g.get("grupo", ""), "icone": "pasta", "itens": resto})
    return saida
