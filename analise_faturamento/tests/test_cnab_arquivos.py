"""Arquivos CNAB reconhecidos pelo conteúdo e registrados no financeiro.db (14/12).

Caso real que motivou: a remessa de 14/12 foi salva como `012a014.txt` e o sistema só aceitava nomes só com dígitos,
então ela sumia sem aviso. Dados fictícios.
"""
import sqlite3

import pytest

from dashboard.utils import cnab, cnab_arquivos as CA, financeiro_db as FDB
from dashboard.utils import recusas as R
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import gravar, nfe_xml
from tests.test_cnab import _linha_detalhe


def _remessa(pasta, nome, gerado, titulos, conta="07255", nn_inicio=100, banco="341", trailer=True):
    header = list(("01REMESSA01COBRANCA".ljust(94) + gerado).ljust(400))
    for ini, txt in ((27, "1234"), (33, conta), (38, "1"), (77, banco)):
        header[ini - 1:ini - 1 + len(txt)] = list(txt)
    linhas = ["".join(header)]
    for i, t in enumerate(titulos):
        l = list(_linha_detalhe(*t, seq=i + 2))
        l[62:70] = list(f"{nn_inicio + i:08d}")
        l[83:86] = list("109")
        linhas.append("".join(l))
    if trailer:
        linhas.append("9".ljust(400))
    p = pasta / nome
    p.write_bytes("\r\n".join(linhas).encode("latin-1"))
    return p


def test_reconhece_pelo_conteudo_e_lista_o_que_nao_e_cnab(tmp_path):
    _remessa(tmp_path, "000171.txt", "121226", [(1001, "011226", 150)], nn_inicio=100)
    _remessa(tmp_path, "012a014.txt", "141226", [(1002, "021226", 200)], nn_inicio=101)   # nome fora do padrão
    (tmp_path / "anotacoes.txt").write_text("não é cnab")
    (tmp_path / "retorno.ret").write_bytes(("02RETORNO01COBRANCA".ljust(94) + "141226").ljust(400).encode())
    remessas, outros = cnab.varrer_pasta(tmp_path)
    assert [r["arquivo"] for r in remessas] == ["012a014.txt", "000171.txt"]      # pela data de geração, não pelo nome
    r = remessas[0]
    assert (r["banco"], r["agencia"], r["conta"], r["conta_curta"], r["carteiras"]) == ("341", "1234", "07255-1", "072",
                                                                                       ["109"])
    assert not r["nome_no_padrao"] and "Banco" in r["nome_identificado"]
    motivos = {o["arquivo"]: o["motivo"] for o in outros}
    assert "não é um header CNAB" in motivos["anotacoes.txt"]
    assert "retorno" in motivos["retorno.ret"]
    assert [x["arquivo"] for x in cnab.ler_pasta(tmp_path)] == ["012a014.txt", "000171.txt"]   # compatível


def test_duplicidade_e_lacuna_de_nosso_numero(tmp_path):
    a = _remessa(tmp_path, "000170.txt", "101226", [(1001, "011226", 150), (1001, "021226", 150)], nn_inicio=10)
    (tmp_path / "copia de 000170.txt").write_bytes(a.read_bytes())                         # mesmo conteúdo, outro nome
    _remessa(tmp_path, "000172.txt", "121226", [(1003, "011226", 150)], nn_inicio=20)        # pulou 12 a 19
    _remessa(tmp_path, "000173.txt", "131226", [(1004, "011226", 150)], nn_inicio=11)        # repete o nosso número 11
    remessas, _ = cnab.varrer_pasta(tmp_path)
    mesmo, repetidos = cnab.duplicidades(remessas)
    assert list(mesmo.values()) == [["000170.txt", "copia de 000170.txt"]]
    assert ("341", "1234", "07255-1", "00000011") in repetidos
    lac = cnab.lacunas([r for r in remessas if r["arquivo"] != "000173.txt"])
    assert [(l["de"], l["ate"], l["quantidade"]) for l in lac] == [(12, 19, 8)]


@pytest.fixture
def ambiente(banco, pasta_xml, tmp_path):
    """Notas: 2001 (3 parcelas), 2002 (cancelada), 2003 (recusada pelo cliente)."""
    gravar(pasta_xml, "a.xml", nfe_xml(2001, valor=3.0, parcelas=3, tpag="15"))
    gravar(pasta_xml, "b.xml", nfe_xml(2002, valor=1.0, parcelas=1, tpag="15", cstat="101"))
    gravar(pasta_xml, "c.xml", nfe_xml(2003, valor=1.0, parcelas=1, tpag="15"))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)
    with get_connection(banco) as conn:
        R.migrar(conn, por="teste")
        R.salvar(conn, 2003, somente_recusa=True, por="teste")
    pasta = tmp_path / "cnab"
    pasta.mkdir()
    cf = FDB.conectar(tmp_path / "financeiro.db")
    return banco, pasta, cf


def test_concilia_titulo_a_titulo(ambiente):
    banco, pasta, cf = ambiente
    _remessa(pasta, "rem 1.txt", "021126", [(2001, "011226", 100), (2001, "021226", 100), (2001, "031226", 150),
                                            (2002, "011226", 100), (2003, "011226", 100), (2999, "011226", 100)])
    with sqlite3.connect(banco) as conn:
        res = CA.processar(cf, conn, pasta)
    assert res["novos"] == 1 and res["processados"] == 1
    reg = CA.registros(cf, CA.arquivos(cf)["id"].iloc[0]).set_index("linha")
    assert list(reg["situacao"]) == ["conciliado", "conciliado", "erro", "erro", "erro", "erro"]
    assert "vencimento igual" in reg.loc[4, "motivo"]
    assert "CANCELADA" in reg.loc[5, "motivo"] and "recusada" in reg.loc[6, "motivo"]
    assert "não encontrada" in reg.loc[7, "motivo"]
    arq = CA.arquivos(cf).iloc[0]
    assert (arq["status"], arq["registros"], arq["conciliados"], arq["erros"]) == ("com erros", 6, 2, 4)


def test_reprocessar_nao_duplica_e_guarda_tentativas(ambiente):
    banco, pasta, cf = ambiente
    _remessa(pasta, "000180.txt", "021126", [(2003, "011226", 100)], nn_inicio=500)
    with sqlite3.connect(banco) as conn:
        CA.processar(cf, conn, pasta)
        assert CA.processar(cf, conn, pasta)["processados"] == 0          # nada novo: não reprocessa à toa
        # financeiro registra a tratativa do boleto da recusada e reprocessa
        FDB.registrar_tratativa(cf, 2003, "baixado", "00000500", "2026-12-01", 1.0, "pedido ao banco", "fin")
        CA.processar(cf, conn, pasta, reprocessar="todos", por="fin")
        CA.processar(cf, conn, pasta, reprocessar="todos", por="fin")
    assert cf.execute("SELECT COUNT(*) FROM cnab_registros").fetchone()[0] == 1
    assert cf.execute("SELECT COUNT(*) FROM cnab_arquivos").fetchone()[0] == 1
    hist = CA.processamentos(cf)
    assert len(hist) == 3 and list(hist["origem"])[:2] == ["manual", "manual"]
    reg = CA.registros(cf, CA.arquivos(cf)["id"].iloc[0]).iloc[0]
    assert reg["situacao"] == "conciliado" and "Baixado" in reg["motivo"]
    # o mesmo arquivo salvo com outro nome não vira outro registro
    (pasta / "012a014.txt").write_bytes((pasta / "000180.txt").read_bytes())
    with sqlite3.connect(banco) as conn:
        CA.processar(cf, conn, pasta)
    a = CA.arquivos(cf)
    assert len(a) == 1 and a.iloc[0]["outros_nomes"] == "012a014.txt"


def test_arquivo_sem_trailer_e_arquivo_que_saiu_da_pasta(ambiente):
    banco, pasta, cf = ambiente
    p = _remessa(pasta, "000181.txt", "021126", [(2001, "011226", 100)], nn_inicio=600, trailer=False)
    with sqlite3.connect(banco) as conn:
        CA.processar(cf, conn, pasta)
        assert CA.arquivos(cf).iloc[0]["status"] == "pendente"          # pode estar cortado
        p.unlink()
        res = CA.processar(cf, conn, pasta)
    assert CA.arquivos(cf, res["vistos"]).iloc[0]["status"] == CA.STATUS_FORA


def test_tratativa_exige_acao_conhecida_e_desfazer_guarda(tmp_path):
    cf = FDB.conectar(tmp_path / "f.db")
    with pytest.raises(ValueError):
        FDB.registrar_tratativa(cf, 1, "cancelar_sozinho")
    with pytest.raises(ValueError):
        FDB.registrar_tratativa(cf, 1, "outro")                          # "outro" exige observação
    i = FDB.registrar_tratativa(cf, 1, "baixa_solicitada", "00000001", observacao="x", por="ana")
    FDB.desfazer_tratativa(cf, i, por="bia")
    assert FDB.tratativas(cf, [1]).empty and len(FDB.tratativas(cf, [1], todas=True)) == 1
