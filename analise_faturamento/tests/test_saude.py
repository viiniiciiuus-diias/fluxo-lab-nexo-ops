"""Painel "Saúde dos dados": indicadores calculados sobre um banco sintético."""

from datetime import date, datetime

from dashboard.utils import saude
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import evento_xml, gravar, inut_xml, nfe_xml


def _rodar(banco, pasta, tmp_path):
    return imp.executar(acionado_por="teste", fontes=[("fonte", pasta)], db_path=banco,
                        excel_path=tmp_path / "saida.xlsx", lock_path=tmp_path / "x.lock",
                        exportar=False, log=False)


def _montar(banco, pasta, tmp_path):
    # 1001..1010: 1004 cancelada, 1005-1006 inutilizadas, 1003 e 1008-1009 faltando
    for n in (1001, 1002, 1004, 1007, 1010):
        gravar(pasta, f"XML {n:09d}.xml", nfe_xml(n, data=f"2026-11-04T{n - 990:02d}:00:00-03:00"))
    gravar(pasta, "XML 000001007b.xml", nfe_xml(1011, transportadora="", data="2026-11-04T18:00:00-03:00"))
    gravar(pasta, "CANC 000001004.xml", evento_xml(1004))
    gravar(pasta, "INUT 000001005-000001006.xml", inut_xml(1005, 1006))
    gravar(pasta, "quebrado.xml", b"<nfeProc><NFe>")
    return _rodar(banco, pasta, tmp_path)


def test_buracos_ignoram_inutilizadas_e_canceladas(banco, pasta_xml, tmp_path):
    _montar(banco, pasta_xml, tmp_path)
    with get_connection(banco) as conn:
        df = saude.buracos_numeracao(conn, nomes_temp_bkp=["NF 000001003.pdf", "Thumbs.db"],
                                     agora=datetime(2026, 11, 5, 12, 0))
    faixas = {(r.inicio, r.fim): r for r in df.itertuples()}
    assert set(faixas) == {(1003, 1003), (1008, 1009)}
    assert faixas[(1003, 1003)].diagnostico.startswith("XML não salvo (o DANFE")
    assert faixas[(1008, 1009)].quantidade == 2
    assert (faixas[(1008, 1009)].nota_anterior, faixas[(1008, 1009)].nota_seguinte) == (1007, 1010)
    assert faixas[(1008, 1009)].diagnostico == "XML não salvo ou inutilização não registrada"


def test_buraco_recente_e_xml_na_pasta(banco, pasta_xml, tmp_path):
    _montar(banco, pasta_xml, tmp_path)
    with get_connection(banco) as conn:
        # nota 1007 emitida às 17h: às 17h30 o buraco 1008-1009 ainda é "recente"
        recente = saude.buracos_numeracao(conn, [], agora=datetime(2026, 11, 4, 17, 30))
        com_xml = saude.buracos_numeracao(conn, ["XML 000001008.xml"], agora=datetime(2026, 11, 5))
        sem_pasta = saude.buracos_numeracao(conn, None, agora=datetime(2026, 11, 5))
    assert recente.set_index("inicio").loc[1008, "diagnostico"].startswith("Recente")
    assert com_xml.set_index("inicio").loc[1008, "diagnostico"].startswith("XML está na TEMP BKP")
    assert "TEMP BKP não lida" in sem_pasta.set_index("inicio").loc[1008, "diagnostico"]


def test_canceladas_erros_e_sem_transportadora(banco, pasta_xml, tmp_path):
    r = _montar(banco, pasta_xml, tmp_path)
    assert r["situacao"] == "com erros"
    with get_connection(banco) as conn:
        canc = saude.canceladas(conn, date(2026, 11, 1), date(2026, 11, 30))
        fora = saude.canceladas(conn, date(2026, 10, 1), date(2026, 10, 31))
        arquivos, execucoes, _ = saude.erros_importacao(conn)
        sem_transp = saude.vendas_sem_transportadora(conn, date(2026, 11, 1), date(2026, 11, 30))
        emitidas, importadas = saude.notas_do_dia(conn, date(2026, 11, 4))
        situacao = saude.situacao_atualizacao(conn)
    assert list(canc["numero"]) == [1004]
    assert canc["protocolo_cancelamento"].iloc[0] == "99991004"
    assert fora.empty
    assert list(arquivos["nome"]) == ["quebrado.xml"]
    assert list(execucoes["situacao"]) == ["com erros"]
    assert list(sem_transp["numero"]) == [1011]
    assert len(emitidas) == 6 and importadas == 0  # importadas hoje (data real), não em 04/11
    assert situacao["alerta"].startswith("A última importação terminou como")


def test_situacao_sem_importacao_e_parada(banco, pasta_xml, tmp_path):
    with get_connection(banco) as conn:
        assert saude.situacao_atualizacao(conn)["alerta"] == "Nenhuma importação registrada."
    gravar(pasta_xml, "XML 000001001.xml", nfe_xml(1001))
    _rodar(banco, pasta_xml, tmp_path)
    with get_connection(banco) as conn:
        agora = saude.situacao_atualizacao(conn)
        depois = saude.situacao_atualizacao(conn, agora=datetime.now().replace(year=2027))
    assert agora["alerta"] is None and agora["execucoes_hoje"] == 1
    assert "Agendador" in depois["alerta"]


def test_numeros_em_arquivos():
    xml, danfe = saude.numeros_em_arquivos(
        ["XML 000281234.xml", "NF 000281235.pdf", "XML 000279627].xml", "CCE 000281234.pdf", "NOTAS.pdf"]
    )
    assert xml == {281234, 279627}
    assert danfe == {281235}


def test_numero_desconsiderado_sai_dos_buracos_e_pode_voltar(banco, pasta_xml, tmp_path):
    _montar(banco, pasta_xml, tmp_path)  # buracos: 1003 e 1008-1009
    with get_connection(banco) as conn:
        saude.desconsiderar_numeros(conn, [1003, 1008], "conferido no Protheus")
        df = saude.buracos_numeracao(conn, [], agora=datetime(2026, 11, 5))
        marcados = saude.numeros_desconsiderados(conn)
    assert [(r.inicio, r.fim) for r in df.itertuples()] == [(1009, 1009)]
    assert sorted(marcados["numero"]) == [1003, 1008]
    assert set(marcados["motivo"]) == {"conferido no Protheus"}

    with get_connection(banco) as conn:
        saude.voltar_a_considerar(conn, [1008])
        df = saude.buracos_numeracao(conn, [], agora=datetime(2026, 11, 5))
        linhas = conn.execute("SELECT numero, ativo, desfeito_em FROM numeracao_desconsiderada ORDER BY numero").fetchall()
        saude.desconsiderar_numeros(conn, [1008], "")  # marcar de novo reativa a mesma linha
        ativos = conn.execute("SELECT COUNT(*) FROM numeracao_desconsiderada WHERE ativo = 1").fetchone()[0]
    assert [(r.inicio, r.fim) for r in df.itertuples()] == [(1008, 1009)]
    assert [(l[0], l[1], l[2] is not None) for l in linhas] == [(1003, 1, False), (1008, 0, True)]
    assert ativos == 2


def test_fontes_padrao_incluem_canceladas_e_ano_anterior_em_janeiro():
    from datetime import datetime as dt
    nomes = [n for n, _ in imp.fontes_padrao(dt(2027, 1, 10))]
    assert nomes == ["TEMP BKP", "CANCELADAS/INUTILIZADAS", "TEMP BKP 2026",
                     "CANCELADAS/INUTILIZADAS 2026", "data"]
    caminhos = dict(imp.fontes_padrao(dt(2026, 11, 5)))
    assert str(caminhos["CANCELADAS/INUTILIZADAS"]).endswith(r"2026\FATURAMENTO\XML CANCELADAS E INUTILIZADAS")


def test_pasta_de_canceladas_le_subpastas(banco, tmp_path):
    pasta = tmp_path / "canc"
    (pasta / "lote 05-11").mkdir(parents=True)
    gravar(pasta, "solto.xml", evento_xml(2001))
    gravar(pasta / "lote 05-11", "inut.xml", inut_xml(2005, 2006))
    pasta_nota = tmp_path / "temp"
    pasta_nota.mkdir()
    gravar(pasta_nota, "XML 000002001.xml", nfe_xml(2001))
    r = imp.executar(acionado_por="teste", db_path=banco, excel_path=tmp_path / "s.xlsx",
                     lock_path=tmp_path / "x.lock", exportar=False, log=False,
                     fontes=[("TEMP BKP", pasta_nota), ("CANCELADAS/INUTILIZADAS", pasta)])
    assert (r["situacao"], r["notas_novas"], r["eventos_novos"], r["inutilizacoes_novas"]) == ("ok", 1, 1, 1)
    with get_connection(banco) as conn:
        nomes = {x[0] for x in conn.execute("SELECT nome FROM documentos_importados WHERE fonte LIKE 'CANC%'")}
        status = conn.execute("SELECT status FROM notas").fetchone()[0]
    assert nomes == {"solto.xml", "lote 05-11\\inut.xml"}
    assert status == "CANCELADA"


def test_pasta_do_ano_novo_e_criada_so_se_faturamento_existe(tmp_path, monkeypatch):
    from dashboard.utils import paths
    raiz = tmp_path / "2027" / "FATURAMENTO"
    monkeypatch.setattr(paths, "pasta_canceladas_inutilizadas", lambda ano=None: raiz / "XML CANCELADAS E INUTILIZADAS")
    assert imp.garantir_pasta_canceladas() is None  # FATURAMENTO de 2027 ainda não existe: não inventa
    assert not raiz.exists()
    raiz.mkdir(parents=True)
    assert imp.garantir_pasta_canceladas().startswith("Pasta criada")
    assert (raiz / "XML CANCELADAS E INUTILIZADAS").is_dir()
    assert imp.garantir_pasta_canceladas() is None  # já existe: nada a fazer
