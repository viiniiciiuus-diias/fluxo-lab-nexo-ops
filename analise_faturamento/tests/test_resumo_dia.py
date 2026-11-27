"""Resumo do dia (10/11): faturamento do dia/mês, pendências, frete e texto para copiar."""

import sqlite3
from datetime import date

import pandas as pd

from dashboard.utils import db as db_mod
from dashboard.utils import resumo_dia
from scripts import importar_incremental as imp
from tests.conftest import gravar, nfe_xml


def test_resumo_do_dia(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", nfe_xml(3001, valor=500.0, cfop="5102", data="2026-11-10T10:00:00-03:00"))
    gravar(pasta_xml, "b.xml", nfe_xml(3002, valor=300.0, cfop="5102", data="2026-11-03T10:00:00-03:00"))
    gravar(pasta_xml, "c.xml", nfe_xml(3003, valor=200.0, cfop="5102", data="2026-10-05T10:00:00-03:00"))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False, fitora=False)
    frete = tmp_path / "cotacoes.db"
    c = sqlite3.connect(frete)
    c.executescript("""
        CREATE TABLE propostas (pedido INTEGER, transportadora TEXT, situacao TEXT);
        INSERT INTO propostas VALUES (1, 'KRONOS', 'aguardando'), (1, 'TEX', 'aguardando'), (2, 'TEX', 'respondeu');
        CREATE TABLE ocorrencias (id INTEGER, transportadora TEXT, situacao TEXT, credito_valor REAL,
            credito_descricao TEXT, credito_prometido_em TEXT, credito_usado_em TEXT);
        INSERT INTO ocorrencias VALUES (1, 'KRONOS', 'aberta', 50, 'na próxima', '2026-11-09', NULL),
                                       (2, 'TEX', 'resolvida', NULL, NULL, NULL, NULL);
    """)
    c.commit()
    c.close()
    notas, itens, _, _ = db_mod.carregar_dataframes()
    nutra = pd.DataFrame({"data": pd.to_datetime(["2026-11-10"]), "tipo": ["venda"], "valor_cobrado": [80.0],
                          "documento": ["1"], "destinatario": ["X"], "bonificado": [0.0], "influencer": [None],
                          "valor_total": [80.0], "itens_ok": [1]})
    r = resumo_dia.montar(date(2026, 11, 10), notas, itens, pendencias_cont={"Boletos pendentes": 2, "Buracos": 0},
                          nomes_pedidos=[], db_path=banco, db_frete=frete, notas_fitora=nutra,
                          canhotos_na_pasta={})
    assert (r["faturamento_dia"], r["notas_venda_dia"], r["faturamento_mes"], r["notas_venda_mes"]) == (500.0, 1, 800.0, 2)
    assert r["faturamento_mes_anterior"] == 200.0             # 01 a 10/10
    assert (r["emitidas"], r["canceladas"], r["fila_pendentes"]) == (1, 0, [])
    assert r["frete"]["cotacoes_aguardando"] == 1 and r["frete"]["ocorrencias_abertas"] == 1
    assert r["fitora"] == {"notas": 1, "faturamento": 80.0}
    t = resumo_dia.texto(r)
    assert "Faturamento do dia: R$ 500,00 (1 notas de venda)" in t
    assert "Pendências: Boletos pendentes 2" in t and "Buracos" not in t
    assert "Descontos prometidos: Kronos (R$ 50,00)" in t
    # logística (12/11): só quantidades e cidades de SP, sem R$ nem transportadoras
    cidades = r["cidades_sp"]
    assert list(cidades.columns) == ["cidade", "notas"] and int(cidades["notas"].sum()) <= 1
    sem = resumo_dia.texto(r, valores=False)
    assert "R$" not in sem and "Cotações" not in sem and "Notas de venda no dia: 1" in sem


def test_sem_banco_do_frete(tmp_path):
    assert resumo_dia.dados_frete(tmp_path / "nao_existe.db") == {
        "cotacoes_aguardando": None, "sem_resposta": None, "ocorrencias_abertas": None, "descontos": []}


def test_dia_padrao():
    assert resumo_dia.dia_padrao(pd.Timestamp("2026-11-10 15:00")) == date(2026, 11, 10)
    assert resumo_dia.dia_padrao(pd.Timestamp("2026-11-10 08:00")) == date(2026, 11, 9)    # terça cedo: segunda
    assert resumo_dia.dia_padrao(pd.Timestamp("2026-11-09 08:00")) == date(2026, 11, 6)    # segunda cedo: sexta


def test_separados_canhotos_e_sem_resposta(banco, pasta_xml, tmp_path):
    """25/11 (itens 8 e 10): separados não liberados, canhotos do nosso carro atrasados, NF sem agendamento e
    transportadora sem resposta há 2 h."""
    from datetime import datetime
    from dashboard.utils import separacao as sep
    gravar(pasta_xml, "a.xml", nfe_xml(4001, data="2026-11-03T10:00:00-03:00"))
    gravar(pasta_xml, "b.xml", nfe_xml(4002, data="2026-11-04T10:00:00-03:00"))
    gravar(pasta_xml, "c.xml", nfe_xml(4003, data="2026-11-10T10:00:00-03:00"))   # do próprio dia: não conta
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False, fitora=False)
    with sqlite3.connect(banco) as conn:
        for n in (501, 502, 503):
            conn.execute("INSERT INTO fila_pedidos (numero, adicionado_em, ignorado) VALUES (?, ?, 0)",
                         (n, "2026-11-10T08:00:00"))
        agora = datetime(2026, 11, 10, 12, 0)
        sep.registrar_separacao(conn, [501], datetime(2026, 11, 10, 8, 0), datetime(2026, 11, 10, 9, 0), agora=agora)
        sep.registrar_separacao(conn, [502], datetime(2026, 11, 10, 8, 0), datetime(2026, 11, 10, 9, 0),
                                entregue=True, agora=agora)
        sep.anotar(conn, [503], sep.INICIO, "2026-11-10T10:00:00")
    frete = tmp_path / "cotacoes.db"
    with sqlite3.connect(frete) as c:
        c.executescript("""
            CREATE TABLE cotacoes (pedido INTEGER, escolhida TEXT, cancelada_em TEXT);
            CREATE TABLE propostas (pedido INTEGER, transportadora TEXT, situacao TEXT, atualizada_em TEXT,
                                    excluida_em TEXT);
            INSERT INTO cotacoes VALUES (1, NULL, NULL), (2, NULL, NULL), (3, NULL, '2026-11-10T09:00:00');
            INSERT INTO propostas VALUES (1, 'KRONOS', 'aguardando', '2026-11-10T08:00:00', NULL),
                                         (2, 'KRONOS', 'aguardando', '2026-11-10T09:30:00', NULL),
                                         (1, 'TEX', 'aguardando', '2026-11-10T11:00:00', NULL),
                                         (3, 'TEX', 'aguardando', '2026-11-10T08:00:00', NULL);
            CREATE TABLE romaneios (id INTEGER PRIMARY KEY, transportadora TEXT, dia TEXT, cancelado_em TEXT);
            CREATE TABLE romaneio_notas (romaneio_id INTEGER, nf INTEGER, nao_entregue_em TEXT);
            INSERT INTO romaneios VALUES (1, 'NOSSO CARRO', '2026-11-24', NULL), (2, 'KRONOS', '2026-11-24', NULL);
            INSERT INTO romaneio_notas VALUES (1, 4001, NULL), (1, 4002, NULL), (2, 4003, NULL);
        """)
    notas, itens, _, _ = db_mod.carregar_dataframes()
    r = resumo_dia.montar(date(2026, 11, 10), notas, itens, db_path=banco, db_frete=frete,
                          canhotos_na_pasta={4001: "CANHOTO 000004001.jpg"}, agora=datetime(2026, 11, 10, 12, 0),
                          hoje=date(2026, 12, 1))
    assert r["separacao"] == {"separados": [501], "em_separacao": 1}
    # 4001 tem canhoto; 4003 é de transportadora (fora); 4002: romaneio de 24/11, 5 dias úteis em 01/12
    assert r["canhotos"] == [{"nf": 4002, "romaneio": 1, "desde": date(2026, 11, 24), "dias": 5}]
    assert r["agendamentos"] == []                             # nenhuma NF de cliente que agenda
    assert r["frete"]["sem_resposta"] == {"KRONOS": 2}         # TEX: há 1 h; a do pedido 3 foi cancelada
    t = resumo_dia.texto(r)
    assert "Separados e ainda não liberados para faturamento: 1 (501) · em separação: 1" in t
    assert "Canhotos do nosso carro atrasados (5+ dias úteis): 1 (4002)" in t
    assert "Sem resposta há 2 h ou mais: Kronos (2)" in t
    sem = resumo_dia.texto(r, valores=False)                  # logística vê separação e canhotos, não transportadoras
    assert "Separados e ainda não liberados" in sem and "Canhotos do nosso carro" in sem and "Kronos" not in sem
    # pasta da rede sem resposta: não diz que faltam todos
    r2 = resumo_dia.montar(date(2026, 11, 10), notas, itens, db_path=banco, db_frete=frete, canhotos_na_pasta=None)
    assert r2["canhotos"] is None and "Canhotos" not in resumo_dia.texto(r2)
    # 4 dias úteis ainda não avisa
    r3 = resumo_dia.montar(date(2026, 11, 10), notas, itens, db_path=banco, db_frete=frete,
                           canhotos_na_pasta={}, hoje=date(2026, 11, 28))
    assert r3["canhotos"] == []
