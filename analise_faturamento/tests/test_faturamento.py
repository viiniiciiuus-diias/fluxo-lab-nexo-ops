"""Faturamento = vNF das notas de venda, com o caminho do bruto até ele."""

import pandas as pd
import pytest

from dashboard.utils import relatorios as rel


def _dados():
    notas = pd.DataFrame([
        # venda pura: bruto 1000, desconto 550 -> vNF 450
        {"numero": "1", "data": "2026-10-01T10:00:00-03:00", "valor_total": 450.0, "destinatario": "A",
         "documento_destinatario": "1", "cidade_dest": "X", "uf_dest": "SP", "frete": 0.0},
        # venda + item bonificado + frete de 10 cobrado na NF -> vNF 230
        {"numero": "2", "data": "2026-10-02T10:00:00-03:00", "valor_total": 230.0, "destinatario": "B",
         "documento_destinatario": "2", "cidade_dest": "Y", "uf_dest": "RJ", "frete": 10.0},
        # cancelada e transferência: fora do faturamento
        {"numero": "3", "data": "2026-10-03T10:00:00-03:00", "valor_total": 999.0, "destinatario": "C",
         "documento_destinatario": "3", "cidade_dest": "Z", "uf_dest": "MG", "frete": 0.0},
        {"numero": "4", "data": "2026-10-04T10:00:00-03:00", "valor_total": 777.0, "destinatario": "FILIAL",
         "documento_destinatario": "4", "cidade_dest": "W", "uf_dest": "SP", "frete": 0.0},
    ])
    itens = pd.DataFrame([
        {"numero": "1", "produto": "P1", "qtd": 1, "valor_bruto": 1000.0, "desconto_item": 550.0,
         "valor_liquido": 450.0, "cfop": "5102", "tipo_operacao": "VENDA"},
        {"numero": "2", "produto": "P1", "qtd": 1, "valor_bruto": 400.0, "desconto_item": 200.0,
         "valor_liquido": 200.0, "cfop": "6102", "tipo_operacao": "VENDA"},
        {"numero": "2", "produto": "P2", "qtd": 1, "valor_bruto": 40.0, "desconto_item": 20.0,
         "valor_liquido": 20.0, "cfop": "6910", "tipo_operacao": "BONIFICACAO"},
        {"numero": "3", "produto": "P1", "qtd": 1, "valor_bruto": 999.0, "desconto_item": 0.0,
         "valor_liquido": 999.0, "cfop": "5102", "tipo_operacao": "CANCELADA"},
        {"numero": "4", "produto": "P1", "qtd": 1, "valor_bruto": 777.0, "desconto_item": 0.0,
         "valor_liquido": 777.0, "cfop": "5152", "tipo_operacao": "TRANSFERENCIA"},
    ])
    impostos = pd.DataFrame([
        {"numero": "1", "icms": 54.0, "ipi": 0.0, "pis": 7.0, "cofins": 34.0},
        {"numero": "2", "icms": 26.0, "ipi": 0.0, "pis": 3.0, "cofins": 16.0},
        {"numero": "3", "icms": 99.0, "ipi": 0.0, "pis": 9.0, "cofins": 9.0},
    ])
    return notas, itens, impostos


def test_composicao_do_bruto_ao_faturamento():
    notas, itens, impostos = _dados()
    venda = rel.notas_de_venda(notas, itens)
    assert sorted(venda["numero"]) == ["1", "2"]  # cancelada e transferência fora

    c = rel.composicao_faturamento(venda, itens, impostos)
    # definição de 09/11: faturamento = valor COBRADO = vNF - itens bonificados da nota
    assert c["bruto"] == pytest.approx(1400.0)          # só itens vendidos
    assert c["descontos"] == pytest.approx(750.0)
    assert c["liquido_produtos"] == pytest.approx(650.0)
    assert c["acrescimos"] == pytest.approx(10.0)       # frete cobrado na NF 2
    assert c["bonificados"] == pytest.approx(20.0)      # item bonificado da NF 2: não vai para o boleto
    assert c["valor_nfe"] == pytest.approx(680.0)       # 450 + 230 = soma dos vNF
    assert c["faturamento"] == pytest.approx(660.0)     # 680 - 20
    assert c["impostos"] == pytest.approx(140.0)
    assert c["receita_sem_impostos"] == pytest.approx(520.0)
    assert rel.valor_cobrado_por_nota(venda, itens) == {"1": 450.0, "2": 210.0}
    # o caminho fecha: bruto - descontos + acréscimos = faturamento
    valores = dict(c["linhas"])
    assert (valores["Valor bruto dos produtos vendidos (preço de tabela)"]
            + valores["(-) Descontos concedidos"]
            + valores["(+/-) Ajustes da NF: frete, IPI, ST, outras despesas, ICMS desonerado"]) == pytest.approx(c["faturamento"])


def test_relatorio_de_vendas_usa_vnf():
    notas, itens, _ = _dados()
    r = rel.montar_vendas(notas, itens, "2026-10-01", "2026-10-31")
    kpis = {nome: valor for nome, valor, *_ in r.kpis}
    assert kpis["Faturamento (valor cobrado)"] == pytest.approx(660.0)
    assert kpis["Valor bruto"] == pytest.approx(1400.0)
    assert kpis["Descontos"] == pytest.approx(750.0)
    tabelas = {t.titulo if hasattr(t, "titulo") else t.nome: t for t in r.tabelas}
    comp = next(t for t in r.tabelas if t.nome == "Composição")
    assert comp is not None
    assert rel.faturamento_do_periodo(notas, itens, "2026-10-01", "2026-10-31") == pytest.approx(660.0)


def test_so_esta_maquina_altera_dados(monkeypatch):
    from types import SimpleNamespace

    from dashboard.utils import acesso
    monkeypatch.setattr(acesso, "st", SimpleNamespace(context=SimpleNamespace(ip_address="10.0.1.15")))
    assert acesso.esta_maquina() is False          # outro PC da rede: só consulta
    monkeypatch.setattr(acesso, "st", SimpleNamespace(context=SimpleNamespace(ip_address=None)))
    assert acesso.esta_maquina() is True           # localhost


def test_com_portal_altera_so_daqui_e_com_permissao(monkeypatch):
    """Login do portal (11/11): IP do Caddy (X-Forwarded-For) + permissão alterar_dados."""
    from dashboard.utils import acesso, portal
    monkeypatch.setenv("CR_SEM_LOGIN", "0")
    monkeypatch.setattr(acesso, "_IPS", {"127.0.0.1", "::1", "10.0.0.201"})
    perms = {"alterar_dados"}
    monkeypatch.setattr(portal, "pode", lambda p: p in perms)
    monkeypatch.setattr(portal, "ip_do_cliente", lambda: "10.0.0.201")
    assert acesso.esta_maquina() is True            # este PC, perfil que altera
    monkeypatch.setattr(portal, "ip_do_cliente", lambda: "10.0.0.50")
    assert acesso.esta_maquina() is False           # outro PC: só consulta, mesmo admin
    monkeypatch.setattr(portal, "ip_do_cliente", lambda: "")
    perms.clear()
    assert acesso.esta_maquina() is False           # este PC, perfil de consulta


def test_portal_id_da_pagina():
    from dashboard.utils import portal
    assert portal.id_da_pagina("x/dashboard/app.py") == "inicio"
    assert portal.id_da_pagina("x/pages/10_Saude_dos_Dados.py") == "Saude_dos_Dados"


def test_relatorio_de_vendas_com_condicao_e_aba_notas_depois_do_resumo():
    """03/12 (usuário): coluna "Condição de pagamento" na aba das notas, que vem logo depois do Resumo no Excel."""
    import io

    import openpyxl
    notas, itens, _ = _dados()
    nfs = sorted(set(notas["numero"]))
    cond = {int(nfs[0]): "035 - LINK PGTO 3X"}
    r = rel.montar_vendas(notas, itens, "2026-10-01", "2026-10-31", condicoes_nf=cond)
    d = [t for t in r.tabelas if t.nome == "Notas"][0].df
    assert list(d.columns[:4]) == ["Nota", "Data", "Cliente", "Condição de pagamento"]
    por_nf = dict(zip(d["Nota"].astype(int), d["Condição de pagamento"]))
    assert por_nf[int(nfs[0])] == "LINK PGTO 3X"          # sem o código (03/12, usuário)
    assert set(v for n, v in por_nf.items() if n != int(nfs[0])) <= {"pedido não encontrado"}
    wb = openpyxl.load_workbook(io.BytesIO(rel.gerar_excel([r], "t", "out")))
    assert wb.sheetnames[:2] == ["Resumo", "Vendas - Notas"]
    sem = rel.montar_vendas(notas, itens, "2026-10-01", "2026-10-31")     # sem o mapa: sem a coluna
    assert "Condição de pagamento" not in [t for t in sem.tabelas if t.nome == "Notas"][0].df.columns
