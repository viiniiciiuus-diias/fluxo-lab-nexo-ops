"""Recusas do cliente e notas substitutas (04/12; revisão técnica aprovada pelo usuário).

NF recusada sai do faturamento, a substituta soma uma vez, a entrada própria nunca soma; validações no código e no
banco (índices únicos parciais + trigger); histórico campo a campo; migração explícita com backup conferido.
"""
import sqlite3

import pytest

from dashboard.utils import db as db_mod
from dashboard.utils import recusas as R
from dashboard.utils import relatorios as rel
from dashboard.utils import saude
from dashboard.utils import trocas as T
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from scripts import migrar_recusas as M
from tests.conftest import gravar, nfe_xml


def _importar(banco, pasta_xml, tmp_path, *notas):
    for numero, valor, cfop, data, cnpj in notas:
        gravar(pasta_xml, f"n{numero}.xml", nfe_xml(numero, valor=valor, cfop=cfop, data=data, cnpj_dest=cnpj))
    imp.executar(acionado_por="teste", fontes=[("f", pasta_xml)], db_path=banco, excel_path=tmp_path / "s.xlsx",
                 lock_path=tmp_path / "x.lock", exportar=False, log=False)


CLI = "11222333000144"
NOV, DEZ = "2026-11-04T10:00:00-03:00", "2026-12-02T10:00:00-03:00"
BASE = [(3001, 500.0, "6101", NOV, CLI),      # recusada
        (3002, 300.0, "6101", NOV, CLI),      # venda comum (no meio fica o buraco 3003: entrada sem XML)
        (3005, 500.0, "6101", DEZ, CLI),      # substituta
        (3006, 80.0, "6101", DEZ, "99888777000100"),   # venda de outro cliente
        (3008, 40.0, "1202", DEZ, CLI)]       # entrada própria COM XML (CFOP de devolução)


def _faturamento():
    notas, itens, _, _ = db_mod.carregar_dataframes()
    return rel.composicao_faturamento(rel.notas_de_venda(notas, itens), itens)["faturamento"]


@pytest.fixture
def pronto(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path, *BASE)
    with get_connection(banco) as conn:
        assert R.faltando(conn)                       # banco migrado pelo db.py ainda não tem a estrutura nova
        R.migrar(conn, por="teste")
        assert R.preparado(conn)
    return banco


def test_documentos_no_faturamento_sem_duplicidade(pronto):
    """Entrada própria (CFOP 1202) nunca soma; recusada sai; substituta soma uma vez."""
    antes = _faturamento()
    assert antes == pytest.approx(500 + 300 + 500 + 80)          # a 3008 (devolução) já não somava
    with get_connection(pronto) as conn:
        rid = R.salvar(conn, 3001, 3005, 3008, motivo="recusou", por="ana")
        v = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT numero, venda, devolvida FROM v_frete_nf")}
        lista = R.lista(conn)
    assert _faturamento() == pytest.approx(antes - 500)          # só a recusada saiu
    assert v[3001] == (0, 1) and v[3005] == (1, 0)               # aba Fretes: recusada fora, substituta dentro
    linha = lista.set_index("id").loc[rid]
    assert linha["Situação"] == R.RECUSADA_SUBSTITUIDA and linha["XML"] == "sim"
    assert int(linha["NF substituta"]) == 3005 and linha["Valor da substituta"] == 500


def test_situacao_nos_tres_estados_e_correcao_de_somente_recusa(pronto):
    with get_connection(pronto) as conn:
        rid = R.salvar(conn, 3001, por="ana")
        assert R.lista(conn).set_index("id").loc[rid, "Situação"] == R.AGUARDANDO
        R.salvar(conn, 3001, somente_recusa=True, por="ana", id_=rid)
        assert R.lista(conn).set_index("id").loc[rid, "Situação"] == R.SOMENTE_RECUSA
        # marcou "somente recusa" por engano: edita, sem excluir
        R.salvar(conn, 3001, 3005, somente_recusa=False, por="bia", id_=rid)
        assert R.lista(conn).set_index("id").loc[rid, "Situação"] == R.RECUSADA_SUBSTITUIDA
        h = R.historico(conn, rid)
        assert conn.execute("SELECT COUNT(*) FROM devolucoes_sem_xml").fetchone()[0] == 1
    ultimas = h[h["Ação"] == "editada"].iloc[:2]
    assert set(ultimas["Campo"]) == {"NF substituta", "Somente recusa"} and set(ultimas["Por"]) == {"bia"}
    assert set(h["Ação"]) == {"criada", "editada"}


def test_historico_registra_campo_limpo_e_desfazer(pronto):
    with get_connection(pronto) as conn:
        rid = R.salvar(conn, 3001, 3005, motivo="x", por="ana")
        R.salvar(conn, 3001, None, motivo="", por="bia", id_=rid)          # limpa substituta e motivo
        R.desfazer(conn, rid, por="caio")
        h = R.historico(conn, rid)
        guardado = conn.execute("SELECT desfeita_em IS NOT NULL, nf_substituta FROM devolucoes_sem_xml WHERE id = ?",
                                (rid,)).fetchone()
    limpos = h[(h["Ação"] == "editada")].set_index("Campo")
    assert limpos.loc["NF substituta", "Antes"] == "3005" and limpos.loc["NF substituta", "Depois"] == "(vazio)"
    assert limpos.loc["Motivo", "Antes"] == "x" and limpos.loc["Motivo", "Depois"] == "(vazio)"
    assert h.iloc[0]["Ação"] == "desfeita" and h.iloc[0]["Por"] == "caio"
    assert tuple(guardado) == (1, None)                                            # nada apagado
    assert _faturamento() == pytest.approx(1380)                            # voltou a somar


def test_recusa_sem_xml_justifica_buraco_e_xml_depois(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path, (3001, 500.0, "6101", NOV, CLI), (3010, 70.0, "6101", NOV, CLI))
    with get_connection(banco) as conn:
        R.migrar(conn)
        buracos_antes = set(saude.buracos_numeracao(conn)["inicio"])
        antes = _faturamento()
        conf = R.conferir(conn, 3004)
        assert not conf["erros"] and any("sem XML" in a for a in conf["avisos"])
        rid = R.salvar(conn, 3004, nf_devolucao=3007, por="ana")
        just = saude.numeros_desconsiderados(conn).set_index("numero")["motivo"]
        buracos = saude.buracos_numeracao(conn)
    assert just[3004] == R.motivo_recusada(3004) and just[3007] == R.motivo_entrada(3004)
    faltando = {n for _, r in buracos.iterrows() for n in range(int(r["inicio"]), int(r["fim"]) + 1)}
    assert 3004 not in faltando and 3007 not in faltando and 3002 in faltando and buracos_antes
    assert _faturamento() == pytest.approx(antes)                          # não estava contada: nada muda
    with get_connection(banco) as conn:
        assert R.lista(conn).set_index("id").loc[rid, "XML"] == "sem XML"
    # o XML chega depois: continua fora do faturamento (exclusão pelo número)
    _importar(banco, pasta_xml, tmp_path, (3004, 900.0, "6101", NOV, CLI))
    assert _faturamento() == pytest.approx(antes)
    with get_connection(banco) as conn:
        assert R.lista(conn).set_index("id").loc[rid, "XML"] == "sim"
        R.desfazer(conn, rid)                                              # desfazer: justificativas desativadas
        assert 3007 not in set(saude.numeros_desconsiderados(conn)["numero"])


def test_numero_ja_justificado_com_outro_motivo_inutilizado_ou_cancelado(pronto):
    with get_connection(pronto) as conn:
        saude.desconsiderar_numeros(conn, [3004], None)                    # confirmado como inexistente (05/11)
        conn.execute("INSERT INTO inutilizacoes (cnpj, serie, n_ini, n_fin, importado_em) VALUES (?, '1', 3020, 3022, 'x')",
                     (R.CNPJ_MATRIZ,))
        conn.execute("UPDATE notas SET status = 'CANCELADA' WHERE CAST(numero AS INTEGER) = 3006")
        conn.commit()
        for args in ((3004,), (3021,), (3006,), (3001, None, 3021), (3001, None, 3004)):
            with pytest.raises(ValueError):
                R.salvar(conn, *args)
        assert saude.numeros_desconsiderados(conn).set_index("numero").loc[3004, "motivo"] is None   # não sobrescreveu


def test_numeros_repetidos_recusados_no_codigo(pronto):
    with get_connection(pronto) as conn:
        for args in ((3001, 3001), (3001, 3005, 3005), (3001, None, 3001)):
            with pytest.raises(ValueError):
                R.salvar(conn, *args)                                      # no mesmo registro
        with pytest.raises(ValueError):
            R.salvar(conn, 3001, 3005, somente_recusa=True)                # somente recusa x substituta
        with pytest.raises(ValueError):
            R.salvar(conn, 3002, 3008)                                     # substituta que não é venda
        R.salvar(conn, 3001, 3005, 3003)
        for args in ((3001,), (3002, 3005), (3002, None, 3003), (3002, None, 3005), (3003,)):
            with pytest.raises(ValueError):
                R.salvar(conn, *args)                                      # contra os outros registros
        conf = R.conferir(conn, 3005)                                      # recusar a substituta: cadeia, com aviso
        assert not conf["erros"] and any("substituta de outra recusa" in a for a in conf["avisos"])
        conf = R.conferir(conn, 3002, 3006)
        assert any("outro cliente" in a for a in conf["avisos"]) and any("Valores diferentes" in a for a in conf["avisos"])


def test_banco_recusa_mesmo_sem_o_codigo(pronto):
    """Última barreira: índices únicos parciais e trigger no próprio banco."""
    with get_connection(pronto) as conn:
        R.salvar(conn, 3001, 3005, 3003)
        ins = "INSERT INTO devolucoes_sem_xml (nf_venda, nf_substituta, nf_devolucao, somente_recusa, registrada_em) " \
              "VALUES (?, ?, ?, ?, 'x')"
        for valores in ((3002, 3005, None, 0), (3002, None, 3003, 0), (3002, 3006, None, 1), (3002, 3002, None, 0),
                        (3002, None, 3002, 0), (3001, None, None, 0)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(ins, valores)
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE devolucoes_sem_xml SET somente_recusa = 1 WHERE nf_venda = 3001")
        conn.rollback()
        # desfeita não bloqueia: a mesma substituta pode ser usada de novo
        conn.execute("UPDATE devolucoes_sem_xml SET desfeita_em = 'x'")
        conn.execute(ins, (3002, 3005, None, 0))


def test_substituta_e_troca_bloqueadas_nos_dois_sentidos(pronto):
    with get_connection(pronto) as conn:
        R.salvar(conn, 3001, 3005)
        with pytest.raises(ValueError):
            T.marcar(conn, 3005, 3001, "Avaria")                          # substituta não pode virar troca
        with pytest.raises(ValueError):
            T.marcar(conn, 3001, None, "Avaria")                          # recusada já está fora
        T.marcar(conn, 3006, 3002, "Avaria")
        with pytest.raises(ValueError):
            R.salvar(conn, 3002, 3006)                                    # troca não pode ser substituta
        with pytest.raises(ValueError):
            R.salvar(conn, 3006)                                          # nota de troca não é recusada


def test_aviso_do_mes_que_perde_faturamento(pronto):
    with get_connection(pronto) as conn:
        conf = R.conferir(conn, 3001)
    assert any("11/2026" in a and "500,00" in a for a in conf["avisos"])


def test_codigo_antigo_e_pagina_sem_a_estrutura(banco, pasta_xml, tmp_path):
    """Antes da migração: lista e funções antigas funcionam; gravar pelo módulo novo é recusado."""
    _importar(banco, pasta_xml, tmp_path, *BASE)
    with get_connection(banco) as conn:
        saude.registrar_devolucao_sem_xml(conn, 3001, 3003, "antigo")
        assert list(R.lista(conn)["Situação"]) == [R.AGUARDANDO] and R.nfs_substitutas(conn) == set()
        assert R.historico(conn).empty
        with pytest.raises(ValueError):
            R.salvar(conn, 3002)
        R.migrar(conn)
        saude.registrar_devolucao_sem_xml(conn, 3002)                     # o código antigo continua gravando
        assert set(saude.devolucoes_sem_xml(conn)["nf_venda"]) == {3001, 3002}
        assert set(R.lista(conn)["Situação"]) == {R.AGUARDANDO}


def test_script_simula_grava_confere_e_reverte(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path, *BASE)
    with get_connection(banco) as conn:
        saude.registrar_devolucao_sem_xml(conn, 3001, 3003, "antigo")
        antes = M._foto(conn)
    saida = []
    assert M.migrar(banco, gravar=False, saida=saida.append)["backup"] is None
    with get_connection(banco) as conn:
        assert R.faltando(conn)                                            # simulação não grava
    r = M.migrar(banco, gravar=True, saida=saida.append)
    assert r["backup"].exists() and r["feito"]
    with get_connection(banco) as conn:
        assert R.preparado(conn)
        depois = M._foto(conn)
        h = R.historico(conn)
    assert depois["registros"] == antes["registros"] and depois["meses"] == antes["meses"]
    assert list(h["Ação"]) == ["migração"] and "antigo" in h.iloc[0]["Depois"]       # foto do estado antigo
    assert M.migrar(banco, gravar=True, saida=saida.append)["feito"] == []          # idempotente
    copia = sqlite3.connect(r["backup"])
    assert "nf_substituta" not in R._colunas(copia)
    copia.close()
    # rollback da estrutura (com backup), sem perder os registros
    with get_connection(banco) as conn:
        R.salvar(conn, 3001, 3005, 3003, motivo="antigo", id_=1)
    assert M.reverter(banco, gravar=True, saida=saida.append).exists()
    with get_connection(banco) as conn:
        assert R.faltando(conn) and M._foto(conn)["registros"] == antes["registros"]
        assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'devolucoes_edicoes_retirada_%'").fetchone()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_migracao_para_com_valores_repetidos(banco):
    with get_connection(banco) as conn:
        conn.execute("ALTER TABLE devolucoes_sem_xml ADD COLUMN nf_substituta INTEGER")
        for nf in (1, 2):
            conn.execute("INSERT INTO devolucoes_sem_xml (nf_venda, nf_devolucao, nf_substituta, registrada_em) "
                         "VALUES (?, 9, 8, 'x')", (nf,))
        conn.commit()
        with pytest.raises(RuntimeError):
            R.migrar(conn)
        assert "somente_recusa" not in R._colunas(conn)                     # nada mudou
