"""Agenda de entrega dos clientes que exigem agendamento (17/11): só dados inventados."""
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import agendamentos as ag  # noqa: E402

CH = "35261111444777000161550010002812871000000000"


def _fat(caminho):
    c = sqlite3.connect(caminho)
    c.execute("""CREATE TABLE v_frete_nf (numero INTEGER, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
        documento_destinatario TEXT, cidade_dest TEXT, uf_dest TEXT, cep TEXT, valor_total REAL, transportadora TEXT,
        transportadora_xml TEXT, mod_frete TEXT, volumes INTEGER, volumes_xml INTEGER, cce_sequencia INTEGER,
        chave_nfe TEXT)""")
    linhas = [
        (10, "2026-11-10", "AUTORIZADA", 1, "LOJA CENTRO", "11222333000144", "SAO PAULO", "SP", "", 1.0, "TEX",
         "TEX", "0", 5, 5, None, CH),
        (11, "2026-11-11", "AUTORIZADA", 1, "LOJA OSASCO", "11222333000225", "OSASCO", "SP", "", 1.0, None,
         "", "9", 3, 3, None, CH),
        (12, "2026-11-11", "CANCELADA", 1, "LOJA CENTRO", "11222333000144", "SAO PAULO", "SP", "", 1.0, None,
         "", "9", 1, 1, None, CH),
        (13, "2026-11-11", "AUTORIZADA", 1, "OUTRO CLIENTE", "99888777000166", "SAO PAULO", "SP", "", 1.0, None,
         "", "9", 1, 1, None, CH),
    ]
    c.executemany("INSERT INTO v_frete_nf VALUES (" + ",".join("?" * 17) + ")", linhas)
    c.executescript("""CREATE TABLE IF NOT EXISTS pedidos_pdf (numero INTEGER, versao INTEGER, data TEXT,
        cnpj_cliente TEXT, valor_total REAL, erro TEXT);
        CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, numero TEXT, chave_nfe TEXT);
        CREATE TABLE IF NOT EXISTS itens (nota_id INTEGER, produto TEXT, qtd REAL, tipo_operacao TEXT);""")
    c.commit()
    return c


def test_lista_e_historico(tmp_path):
    fat = _fat(tmp_path / "f.db")
    cot = ag.conectar(tmp_path / "c.db")
    clientes = {"11222333": "CLIENTE TESTE"}
    df = ag.lista(cot, fat, clientes=clientes)
    assert list(df["NF"]) == [11, 10]                         # todas as lojas; cancelada e outro cliente fora
    assert set(df["SITUACAO"]) == {ag.A_AGENDAR}
    assert "VALOR" not in " ".join(df.columns)                # sem valores em R$

    assert ag.salvar(cot, 10, ag.AGENDADO, date(2026, 11, 20), "930", "SENHA 77", "", "logistica.demo")
    assert not ag.salvar(cot, 10, ag.AGENDADO, "2026-11-20", "09:30", "SENHA 77", "", "logistica.demo")  # igual
    assert not ag.salvar(cot, 11, ag.A_AGENDAR)               # nada a gravar
    ag.salvar(cot, 10, ag.REAGENDAR, None, "", "SENHA 77", "cliente pediu outra data", "logistica.demo")
    linha = ag.lista(cot, fat, clientes=clientes).set_index("NF").loc[10]
    assert linha["SITUACAO"] == ag.REAGENDAR and linha["OBSERVACAO"] == "cliente pediu outra data"
    h = ag.historico(cot, 10)
    assert list(h["situacao"]) == [ag.REAGENDAR, ag.AGENDADO]     # nada apagado
    assert h.iloc[1]["hora"] == "09:30"


def test_nf_de_bonificacao_tambem_agenda(tmp_path):
    """09/12 (usuário): as NFs de bonificação da Bazar Estrela não apareciam (só NF de venda); todas devem aparecer."""
    fat = _fat(tmp_path / "f.db")
    fat.execute("INSERT INTO v_frete_nf (numero, data, status, venda, destinatario, documento_destinatario, cidade_dest, "
                "uf_dest, chave_nfe) VALUES (14, '2026-11-12', 'AUTORIZADA', 0, 'LOJA CENTRO', '11222333000144', "
                "'SAO PAULO', 'SP', ?)", (CH,))
    fat.execute("INSERT INTO v_frete_nf (numero, data, status, venda, destinatario, documento_destinatario, cidade_dest, "
                "uf_dest, chave_nfe) VALUES (15, '2026-11-12', 'AUTORIZADA', 0, 'LOJA CENTRO', '11222333000144', "
                "'SAO PAULO', 'SP', ?)", (CH,))                        # remessa que não é bonificação: fica fora
    fat.executemany("INSERT INTO notas (id, numero) VALUES (?, ?)", [(1, "14"), (2, "15")])
    fat.executemany("INSERT INTO itens (nota_id, tipo_operacao) VALUES (?, ?)", [(1, "BONIFICACAO"), (2, "OUTROS")])
    fat.commit()
    cot = ag.conectar(tmp_path / "c.db")
    df = ag.lista(cot, fat, clientes={"11222333": "CLIENTE TESTE"})
    assert list(df["NF"]) == [14, 11, 10]


def test_validacoes():
    assert ag._hora("9") == "09:00" and ag._hora("14h30") == "14:30" and ag._hora("") == ""
    with pytest.raises(ValueError):
        ag._hora("25:00")


def test_agendado_exige_data(tmp_path):
    cot = ag.conectar(tmp_path / "c.db")
    with pytest.raises(ValueError, match="data"):
        ag.salvar(cot, 10, ag.AGENDADO, None)
    with pytest.raises(ValueError):
        ag.salvar(cot, 10, "Qualquer")


def test_pedidos_sem_nf(tmp_path):
    """17/11: pedido do cliente (PDF ou "Pedido BE" na Fila) que ainda não virou NF."""
    from cotacao import registro
    fat = _fat(tmp_path / "f.db")
    fat.executescript("""
        CREATE TABLE fila_pedidos (numero INTEGER, adicionado_em TEXT, tipo_envio TEXT, ignorado INTEGER);
        INSERT INTO pedidos_pdf VALUES (500, 1, '2026-11-09', '11222333000144', 1.0, NULL);
        INSERT INTO pedidos_pdf VALUES (501, 1, '2026-11-12', '11222333000225', 99.0, NULL);
        INSERT INTO pedidos_pdf VALUES (502, 1, '2026-11-12', '99888777000166', 5.0, NULL);
        INSERT INTO fila_pedidos VALUES (503, '2026-11-17T10:00:00', 'CLIENTE TESTE', 0);
        INSERT INTO fila_pedidos VALUES (504, '2026-11-17T10:00:00', 'CLIENTE TESTE', 1);
    """)
    cot = ag.conectar(tmp_path / "c.db")
    clientes = {"11222333": "CLIENTE TESTE"}
    ag.TIPO_FILA["11222333"] = "CLIENTE TESTE"
    try:
        df = ag.pedidos_sem_nf(cot, fat, clientes, hoje=date(2026, 11, 18))
        # 500 virou a NF 10 (mesmo CNPJ e valor); 502 é de outro cliente; 504 foi tirado da fila
        assert list(df["PEDIDO"]) == [503, 501]
        linha = df.set_index("PEDIDO")
        assert linha.loc[501, "CIDADE"] == "OSASCO" and bool(linha.loc[501, "PDF"])
        assert not bool(linha.loc[503, "PDF"]) and linha.loc[503, "CLIENTE"] == "CLIENTE TESTE"
        registro.vincular_pedido(cot, 11, 501)                    # digitado à mão: sai da lista
        assert list(ag.pedidos_sem_nf(cot, fat, clientes, hoje=date(2026, 11, 18))["PEDIDO"]) == [503]
        # 11/12: pedido cancelado no Faturar (pedidos_encerrados) sai; reaberto (desfeito) volta
        fat.executescript("""
            CREATE TABLE pedidos_encerrados (id INTEGER PRIMARY KEY, numero INTEGER, motivo TEXT, nf INTEGER,
                                             marcado_em TEXT, marcado_por TEXT, desfeito_em TEXT);
            INSERT INTO pedidos_encerrados (numero, motivo) VALUES (503, 'Substituído pelo pedido 600');
        """)
        assert ag.pedidos_sem_nf(cot, fat, clientes, hoje=date(2026, 11, 18)).empty
        fat.execute("UPDATE pedidos_encerrados SET desfeito_em = '2026-11-18T10:00:00'")
        assert list(ag.pedidos_sem_nf(cot, fat, clientes, hoje=date(2026, 11, 18))["PEDIDO"]) == [503]
    finally:
        ag.TIPO_FILA.pop("11222333", None)


def test_agendamento_no_pedido_passa_para_a_nf(tmp_path):
    """17/11: a Bazar Estrela agenda antes da NF; a NF herda o agendamento do pedido até ter um próprio."""
    fat = _fat(tmp_path / "f.db")
    fat.executescript("""
        INSERT INTO pedidos_pdf VALUES (600, 1, '2026-11-09', '11222333000144', 1.0, NULL);
        INSERT INTO pedidos_pdf VALUES (601, 1, '2026-11-12', '11222333000144', 777.0, NULL);
    """)
    cot = ag.conectar(tmp_path / "c.db")
    clientes = {"11222333": "CLIENTE TESTE"}
    assert ag.salvar_pedido(cot, 600, ag.AGENDADO, date(2026, 11, 20), "8", "SENHA 9", "", "logistica.demo")
    assert ag.salvar_pedido(cot, 601, ag.AGENDADO, date(2026, 11, 25), "14h", "", "faturar dia 24", "logistica.demo")
    with pytest.raises(ValueError, match="Pedido 601"):
        ag.salvar_pedido(cot, 601, ag.AGENDADO, None)
    # pedido 601 ainda sem NF: aparece com o agendamento dele
    abertos = ag.pedidos_sem_nf(cot, fat, clientes, hoje=date(2026, 11, 18)).set_index("PEDIDO")
    assert list(abertos.index) == [601]
    assert (abertos.loc[601, "SITUACAO"], abertos.loc[601, "HORA"]) == (ag.AGENDADO, "14:00")
    # pedido 600 virou a NF 10 (mesmo CNPJ e valor): a NF herda
    nf10 = ag.lista(cot, fat, clientes=clientes).set_index("NF").loc[10]
    assert nf10["PEDIDO"] == 600 and nf10["SITUACAO"] == ag.AGENDADO and nf10["PROTOCOLO"] == "SENHA 9"
    assert str(nf10["ATUALIZADO"]).startswith("do pedido")
    # mudou na NF: passa a valer o da NF
    ag.salvar(cot, 10, ag.ENTREGUE, date(2026, 11, 20), "08:00", "SENHA 9", "", "logistica.demo")
    nf10 = ag.lista(cot, fat, clientes=clientes).set_index("NF").loc[10]
    assert nf10["SITUACAO"] == ag.ENTREGUE and not str(nf10["ATUALIZADO"]).startswith("do pedido")
    assert len(ag.historico(cot, 600, "pedido")) == 1


def test_extrair_oc_do_pdf_e_do_xml():
    # quebra de linha no meio do código, como sai do PDF do pedido
    assert ag.extrair_oc("CEP: 03325000 OC: PBTA0835\n21 BE 50 ANOS") == "PBTA083521"
    assert ag.extrair_oc("8053 OC: P\nBIP049697 BE 50 ANOS") == "PBIP049697"
    assert ag.extrair_oc("OC: PCSO027008 OC:PCSO027086") == "PCSO027008, PCSO027086"
    assert ag.extrair_oc("CEP 07750020 OC:24029599/C ENTREGA DIA 13/11") == "24029599/C"
    assert ag.extrair_oc("SEM ORDEM DE COMPRA AQUI") == ""
    assert ag.extrair_oc("03166000 OC: PBMO113180\n50 ANOS BE") == "PBMO113180"   # completo: não junta
    xml = "<det><prod><xPed>24029599</xPed></prod></det><infCpl>CEP 07750020 OC:24029599/C</infCpl>"
    assert ag.oc_do_xml(xml) == "24029599/C"
    assert ag.oc_do_xml("<infCpl>LOJA 12 oc:PCTA083102</infCpl>") == "PCTA083102"
    assert ag.oc_do_xml("<xPed>777888</xPed><infCpl>nada</infCpl>") == "777888"


def test_oc_digitada_lida_da_nf_e_coluna_nova(tmp_path):
    xmls = tmp_path / "TEMP BKP"
    xmls.mkdir()
    (xmls / "XML 000000010.xml").write_text("<infCpl>OC:PCSM056629</infCpl>", encoding="utf-8")
    assert ag.oc_da_nf(10, pasta=xmls) == "PCSM056629"
    assert ag.oc_da_nf(11, pasta=xmls) == ""                    # sem XML: em branco
    cot = ag.conectar(tmp_path / "c.db")
    assert "oc" in {r[1] for r in cot.execute("PRAGMA table_info(agendamentos_pedido)")}
    assert ag.salvar(cot, 10, ag.A_AGENDAR, oc="pcsm056629 ")
    assert ag.atuais(cot)[10]["oc"] == "PCSM056629"            # guardada em maiúsculas, sem espaço
    assert not ag.salvar(cot, 10, ag.A_AGENDAR, oc="PCSM056629")  # igual: nada a gravar
    assert ag.historico(cot, 10)["oc"].tolist() == ["PCSM056629"]


def test_coluna_oc_acrescentada_em_banco_antigo_com_backup(tmp_path, monkeypatch):
    caminho = tmp_path / "antigo.db"
    c = sqlite3.connect(caminho)
    c.executescript(ag.ESQUEMA)
    c.execute("INSERT INTO agendamentos (nf, situacao, registrado_em) VALUES (1, 'A agendar', 'x')")
    c.executescript(ag.ESQUEMA_PEDIDO)
    c.commit()
    c.close()
    monkeypatch.setattr(ag.config, "PASTA_BACKUPS", tmp_path / "backups")
    cot = ag.conectar(caminho)
    assert ag.atuais(cot)[1]["oc"] == ""                          # linha antiga continua, OC vazia
    assert list((tmp_path / "backups").glob("cotacoes_antes_agendamentos_oc_*.db"))


def test_data_informada_vira_agendado(tmp_path):
    cot = ag.conectar(tmp_path / "c.db")
    assert ag.salvar(cot, 20, ag.A_AGENDAR, date(2026, 11, 25))
    assert ag.atuais(cot)[20]["situacao"] == ag.AGENDADO              # pôs a data: agendado
    assert ag.salvar_pedido(cot, 700, ag.A_AGENDAR, "2026-11-26", "9")
    assert ag.atuais(cot, "pedido")[700]["situacao"] == ag.AGENDADO
    assert ag.salvar(cot, 21, ag.REAGENDAR, date(2026, 11, 27))
    assert ag.atuais(cot)[21]["situacao"] == ag.REAGENDAR             # reagendar continua reagendar
    assert ag.salvar(cot, 22, ag.A_AGENDAR, None, "", "", "ligar amanhã")
    assert ag.atuais(cot)[22]["situacao"] == ag.A_AGENDAR             # sem data: continua a agendar

def test_bairro_do_xml_e_nf_dos_pallets():
    import sqlite3

    from cotacao import agendamentos as ag
    xml = ("<emit><enderEmit><xBairro>DISTRITO</xBairro></enderEmit></emit>"
           "<dest><enderDest><xBairro> Mooca </xBairro></enderDest></dest>")
    assert ag.bairro_do_xml(xml) == "MOOCA" and ag.bairro_do_xml("<dest></dest>") == ""
    c = sqlite3.connect(":memory:")
    c.executescript("""CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT, data TEXT, status TEXT,
                                           documento_destinatario TEXT);
                       CREATE TABLE itens (nota_id INTEGER, cfop TEXT);""")
    cnpj = "11111111000100"
    for i, (num, dia, st, doc, cfop) in enumerate([
            (100, "2026-09-01T10:00:00-03:00", "AUTORIZADA", cnpj, "5101"),    # a venda
            (101, "2026-09-02T09:00:00-03:00", "AUTORIZADA", cnpj, "5920"),    # pallets, 1 dia depois
            (90, "2026-08-27T09:00:00-03:00", "AUTORIZADA", cnpj, "5920"),     # 5 dias antes
            (102, "2026-09-02T09:00:00-03:00", "CANCELADA", cnpj, "5920"),     # cancelada: fora
            (103, "2026-09-02T09:00:00-03:00", "AUTORIZADA", "22222222000100", "5920"),  # outro cliente
            (80, "2026-08-01T09:00:00-03:00", "AUTORIZADA", cnpj, "5920")], start=1):   # longe demais
        c.execute("INSERT INTO notas VALUES (?, ?, ?, ?, ?)", (i, str(num), dia, st, doc))
        c.execute("INSERT INTO itens VALUES (?, ?)", (i, cfop))
    assert [n for n, _ in ag.nfs_pallet(c, cnpj, "2026-09-01")] == [101, 90]
    assert ag.nfs_pallet(c, "", "2026-09-01") == []


def test_nf_sem_agendamento_um_dia_util(tmp_path):
    """25/11 (item 10): "A agendar"/"Reagendar" há 1+ dia útil desde a emissão; só NFs desde o início do controle."""
    import pandas as pd
    fat = _fat(tmp_path / "f.db")
    cot = ag.conectar(tmp_path / "c.db")
    df = ag.lista(cot, fat, clientes={"11222333": "CLIENTE TESTE"})
    assert ag.sem_agendamento(df, date(2026, 11, 12)).empty               # NFs de 10 e 11/11: antes do controle
    df["EMISSAO"] = df["NF"].map({10: pd.Timestamp("2026-11-20"), 11: pd.Timestamp("2026-11-23")})   # sexta, segunda
    assert list(ag.sem_agendamento(df, date(2026, 11, 23))["NF"]) == [10]     # sexta -> segunda = 1 dia útil
    s = ag.sem_agendamento(df, date(2026, 11, 24))
    assert list(s["NF"]) == [10, 11] and list(s["DIAS"]) == [2, 1]
    df.loc[df["NF"] == 10, "SITUACAO"] = ag.AGENDADO
    df.loc[df["NF"] == 11, "SITUACAO"] = ag.REAGENDAR
    assert list(ag.sem_agendamento(df, date(2026, 11, 24))["NF"]) == [11]
    assert ag.sem_agendamento(df.iloc[0:0], date(2026, 11, 24)).empty


def test_email_nao_enviado_ate_marcar(tmp_path, monkeypatch):
    """15/12 (usuário): NF nova da Bazar Estrela fica com "e-mail não enviado" até alguém marcar; desfazer volta o aviso."""
    monkeypatch.setattr(ag.config, "PASTA_BACKUPS", tmp_path / "backups")
    fat = _fat(tmp_path / "f.db")
    cot = ag.conectar(tmp_path / "c.db")
    clientes = {"11222333": "CLIENTE TESTE"}
    df = ag.lista(cot, fat, clientes=clientes)
    assert ag.emails_enviados(cot) == {}                                   # sem a tabela ainda: nada enviado
    pend = ag.emails_pendentes(cot, df, clientes=clientes, inicio=date(2026, 11, 11))
    assert list(pend["NF"]) == [11]                                        # a 10 é de antes do início
    assert list(ag.emails_pendentes(cot, df, clientes=clientes, inicio=date(2026, 11, 1))["NF"]) == [10, 11]
    assert ag.marcar_email(cot, [11], False, "x") == 0                    # desfazer sem tabela: nada, sem backup
    assert not (tmp_path / "backups").exists()
    assert ag.marcar_email(cot, [11, 11], True, "teste") == 1             # repetido conta uma vez
    assert list((tmp_path / "backups").glob("cotacoes_antes_agendamento_emails_*.db"))
    assert ag.marcar_email(cot, [11], True, "teste") == 0                 # já marcado: não grava de novo
    assert ag.emails_enviados(cot)[11]["registrado_por"] == "teste"
    assert ag.emails_pendentes(cot, df, clientes=clientes, inicio=date(2026, 11, 11)).empty
    assert ag.marcar_email(cot, [11], False, "teste") == 1                # desfazer: volta a pendente
    assert list(ag.emails_pendentes(cot, df, clientes=clientes, inicio=date(2026, 11, 11))["NF"]) == [11]
    linhas = [tuple(r) for r in cot.execute("SELECT nf, enviado FROM agendamento_emails ORDER BY id")]
    assert linhas == [(11, 1), (11, 0)]                                    # nada é apagado: histórico das marcações
    # cliente fora da lista do aviso (MEGAMAX etc.) não entra
    assert ag.emails_pendentes(cot, df, clientes={"99999999": "OUTRO"}, inicio=date(2026, 11, 1)).empty
