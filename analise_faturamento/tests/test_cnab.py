"""Conferência CNAB (Banco 400) x boletos previstos x pasta BOLETOS."""

import pandas as pd

from dashboard.utils import cnab
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import gravar, nfe_xml


def _linha_detalhe(nf, venc_ddmmaa, centavos, emissao="031126", seq=2):
    l = [" "] * 400
    def por(ini, texto):
        for i, ch in enumerate(texto):
            l[ini - 1 + i] = ch
    por(1, "1")
    por(109, "01")
    por(111, f"{nf:09d}0")
    por(121, venc_ddmmaa)
    por(127, f"{centavos:013d}")
    por(151, emissao)
    por(395, f"{seq:06d}")
    return "".join(l)


def _remessa(tmp_path, nome, gerado, titulos):
    header = ("01REMESSA01COBRANCA".ljust(94) + gerado).ljust(400)
    linhas = [header] + [_linha_detalhe(*t, seq=i + 2) for i, t in enumerate(titulos)] + ["9".ljust(400)]
    p = tmp_path / nome
    p.write_bytes("\r\n".join(linhas).encode("latin-1"))
    return p


def test_le_remessa(tmp_path):
    p = _remessa(tmp_path, "000159.txt", "041126", [(1001, "011226", 150), (1001, "021226", 150)])
    r = cnab.ler_remessa(p)
    assert r["gerado_em"].isoformat() == "2026-11-04"
    assert [(t["nf"], t["vencimento"].isoformat(), t["valor"]) for t in r["titulos"]] == [
        (1001, "2026-12-01", 1.5), (1001, "2026-12-02", 1.5)]
    assert cnab.dia_de_emissao(r).isoformat() == "2026-11-03"
    (tmp_path / "x.txt").write_text("não é cnab")
    assert [x["arquivo"] for x in cnab.ler_pasta(tmp_path)] == ["000159.txt"]


def test_conferir(banco, pasta_xml, tmp_path):
    d = "2026-11-03T10:00:00-03:00"
    # nfe_xml: cada parcela de 1,00 com vencimento 2026-12-0N
    gravar(pasta_xml, "1.xml", nfe_xml(1001, valor=2.5, tpag="15", parcelas=2, data=d))   # ok (bonificado: vNF > parcelas)
    gravar(pasta_xml, "2.xml", nfe_xml(1002, valor=3.0, tpag="15", parcelas=3, data=d))   # faltou no CNAB
    gravar(pasta_xml, "3.xml", nfe_xml(1003, valor=2.0, tpag="15", parcelas=2, data=d))   # só 1 título no CNAB
    imp.executar(acionado_por="teste", fontes=[("fonte", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    hoje = _remessa(tmp_path, "000159.txt", "041126",
                    [(1001, "011226", 100), (1001, "021226", 100), (1003, "011226", 100), (1004, "011226", 500)])
    ontem = _remessa(tmp_path, "000158.txt", "031126", [(1004, "011226", 500)])
    todas = [cnab.ler_remessa(hoje), cnab.ler_remessa(ontem)]
    esperadas = pd.DataFrame({"numero": [1001, 1002, 1003], "valor_total": [2.5, 3.0, 2.0],
                              "qtd_parcelas": [2, 3, 2], "situacao": ["ok", "sem boleto", "ok"]})
    import scripts.importar_incremental as mod
    original = mod.fontes_padrao
    mod.fontes_padrao = lambda hoje=None: [("fonte", pasta_xml)]
    try:
        with get_connection(banco) as conn:
            dups = cnab.duplicatas_xml(conn, {1001, 1002, 1003})
    finally:
        mod.fontes_padrao = original
    assert dups[1001] == [("2026-12-01", 1.0), ("2026-12-02", 1.0)]
    conf = cnab.conferir(todas[0], todas, esperadas, {1001: 2, 1003: 2}, dups).set_index("nf")
    assert conf.loc[1001, "situacao"] == "ok"                       # soma = duplicatas, não o vNF de 2,50
    assert "não está no CNAB" in conf.loc[1002, "detalhe"]
    assert "1 título(s) no CNAB x 2 boleto(s) esperado(s)" in conf.loc[1003, "detalhe"]
    assert "2 boleto(s) na pasta x 1 no CNAB" in conf.loc[1003, "detalhe"]
    assert "sem boleto previsto" in conf.loc[1004, "detalhe"]
    assert "000158.txt" in conf.loc[1004, "detalhe"]                # boleto em dobro?
    assert "sem PDF do boleto" in conf.loc[1004, "detalhe"]


def test_conferir_com_nf_conferida_a_mao():
    import pandas as pd
    from datetime import date as _d
    rem = {"arquivo": "a", "titulos": []}
    esp = pd.DataFrame([{"numero": 281250, "valor_total": 10.0, "qtd_parcelas": 1, "boletos_esperados": 1,
                         "situacao": "ok", "condicao": "x"}])
    sem = cnab.conferir(rem, [rem], esp, {281250: 1})
    com = cnab.conferir(rem, [rem], esp, {281250: 1}, conferidas={281250: "gerado no banco"})
    assert sem.loc[0, "situacao"] == "conferir" and com.loc[0, "situacao"] == "conferido"
    assert "gerado no banco" in com.loc[0, "detalhe"]


def test_nota_com_boleto_fora_de_qualquer_remessa():
    """17/11 (usuário): a remessa do dia não foi gerada e nada avisava."""
    from datetime import date as _date
    import pandas as _pd
    from dashboard.utils import cnab as _cnab
    remessas = [{"arquivo": "000164.txt", "gerado_em": _date(2026, 11, 16),
                 "titulos": [{"nf": 100, "emissao": _date(2026, 11, 13)}]},
                {"arquivo": "000150.txt", "gerado_em": _date(2026, 10, 2),
                 "titulos": [{"nf": 90, "emissao": _date(2026, 10, 1)}]}]
    esperadas = _pd.DataFrame({
        "numero": [100, 101, 102, 103, 104], "data": ["2026-11-13"] + ["2026-11-16"] * 4,
        "destinatario": ["A", "B", "C", "D", "E"], "boletos_esperados": [2, 3, 3, 1, 0],
        "situacao": ["ok", "ok", "condição sem boleto", "ok", "ok"]})
    falta = _cnab.faltando_no_cnab(esperadas, remessas, conferidas={103})
    # 100 está na remessa; 102 não gera boleto; 103 conferida à mão (boleto pelo banco); 104 sem boleto
    assert list(falta["numero"]) == [101]
    assert _cnab.faltando_no_cnab(esperadas, None).empty                      # rede fora: não acusa
    assert _cnab.inicio_das_remessas(remessas, _date(2026, 11, 17), desde=None) == _date(2026, 10, 18)   # 30 dias
    assert _cnab.inicio_das_remessas(remessas, _date(2026, 11, 17)) == _date(2026, 11, 5)    # nunca antes de 05/11
    assert _cnab.inicio_das_remessas(remessas[:1], _date(2026, 11, 17)) == _date(2026, 11, 13)


def test_mensagem_da_remessa():
    """25/11 (usuário): texto para copiar no modelo "CLIENTE | NF | 3B"."""
    from datetime import date

    import pandas as pd

    from dashboard.utils import cnab as c
    falt = pd.DataFrame({"numero": [281463, 281462], "data": ["2026-11-24", "2026-11-24"],
                         "destinatario": ["CLIENTE B LTDA ", "CLIENTE A LTDA"], "boletos_esperados": [1, 3]})
    assert c.mensagem_remessa(falt, date(2026, 11, 25)) == (
        "Boletos impressos em 24/11\n\nCLIENTE A LTDA | 281462 | 3B\nCLIENTE B LTDA | 281463 | 1B")
    # 26/11 (usuário): um bloco por dia de emissão, em ordem de data
    dois = pd.concat([falt, pd.DataFrame({"numero": [281240], "data": ["2026-11-25T10:00:00-03:00"],
                                          "destinatario": ["CLIENTE C"], "boletos_esperados": [2]})])
    assert c.mensagem_remessa(dois) == (
        "Boletos impressos em 24/11\n\nCLIENTE A LTDA | 281462 | 3B\nCLIENTE B LTDA | 281463 | 1B\n\n"
        "Boletos impressos em 25/11\n\nCLIENTE C | 281240 | 2B")
    assert c.mensagem_remessa(falt.iloc[0:0]) == ""


def test_remessa_com_boletos_de_dois_dias(tmp_path):
    """27/11 (usuário): a remessa 000169 levou os boletos de 24/11 e 25/11; os dois dias entram na conferência."""
    p = _remessa(tmp_path, "000169.txt", "261126", [(1001, "241226", 100, "241126"), (1002, "251226", 200, "251126"),
                                                   (1003, "251226", 300, "251126")])
    r = cnab.ler_remessa(p)
    assert [d.isoformat() for d in cnab.dias_de_emissao(r)] == ["2026-11-24", "2026-11-25"]
    assert cnab.dia_de_emissao(r).isoformat() == "2026-11-25"                 # o mais comum (uso antigo continua)
    assert cnab.texto_dias(cnab.dias_de_emissao(r)) == "24/11 e 25/11/2026"
    assert cnab.texto_dias(cnab.dias_de_emissao(r)[:1]) == "24/11/2026" and cnab.texto_dias([]) == "—"


def test_valor_pendente_soma_as_duplicatas():
    """08/12 (usuário): valor pendente do CNAB x boletos num card."""
    import sqlite3 as _sq
    import pandas as _pd
    from dashboard.utils import cnab as _cnab
    c = _sq.connect(":memory:")
    c.execute("CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT NOT NULL)")   # TEXT como no banco real
    c.execute("CREATE TABLE duplicatas (id INTEGER PRIMARY KEY, nota_id INTEGER, posicao INTEGER, n_dup TEXT, "
              "vencimento TEXT, valor REAL)")
    c.executemany("INSERT INTO notas VALUES (?, ?)", [(1, "101"), (2, "105")])
    c.executemany("INSERT INTO duplicatas (nota_id, posicao, valor) VALUES (?, ?, ?)", [(1, 1, 300.0), (1, 2, 200.5)])
    falta = _pd.DataFrame({"numero": [101, 105], "boletos_esperados": [2, 1], "valor_total": [520.0, 99.9]})
    tabela, total = _cnab.valor_pendente(c, falta)
    assert list(tabela["a_cobrar"]) == [500.5, 99.9]          # 101 pelas duplicatas (bonificação fora); 105 sem duplicata
    assert total == 600.4
    vazio, zero = _cnab.valor_pendente(c, falta.iloc[0:0])
    assert vazio.empty and zero == 0.0
