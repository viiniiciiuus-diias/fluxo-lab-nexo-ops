"""Importação incremental: só arquivos novos, sem sobrescrever, com registro."""

import os
import sqlite3
import time

import pytest

from dashboard.utils import db as db_mod
from dashboard.utils.db import get_connection
from scripts import importar_incremental as imp
from tests.conftest import CNPJ_FILIAL, chave, evento_xml, gravar, inut_xml, nfe_xml


def _rodar(banco, pasta, tmp_path, **kw):
    return imp.executar(acionado_por="teste", fontes=[("fonte", pasta)], db_path=banco,
                        excel_path=tmp_path / "saida.xlsx", lock_path=tmp_path / "x.lock",
                        exportar=kw.pop("exportar", False), log=False, **kw)


def test_primeira_execucao_e_segunda_sem_novidades(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "XML 000001001.xml", nfe_xml(1001))
    gravar(pasta_xml, "XML 000001002.xml", nfe_xml(1002))
    gravar(pasta_xml, "CANC 000001002.xml", evento_xml(1002))
    gravar(pasta_xml, "INUT 000001003-000001004.xml", inut_xml(1003, 1004))

    r1 = _rodar(banco, pasta_xml, tmp_path)
    assert r1["situacao"] == "ok"
    assert (r1["arquivos_novos"], r1["notas_novas"], r1["eventos_novos"], r1["inutilizacoes_novas"]) == (4, 2, 1, 1)

    r2 = _rodar(banco, pasta_xml, tmp_path)
    assert (r2["arquivos_vistos"], r2["arquivos_novos"], r2["notas_novas"]) == (4, 0, 0)

    with get_connection(banco) as conn:
        assert conn.execute("SELECT status FROM notas WHERE chave_nfe=?", (chave(1002),)).fetchone()[0] == "CANCELADA"
        execs = conn.execute("SELECT situacao, arquivos_novos, fim FROM execucoes_importacao ORDER BY id").fetchall()
        assert [(e[0], e[1]) for e in execs] == [("ok", 4), ("ok", 0)]
        assert all(e[2] for e in execs)


def test_mesmo_conteudo_com_outro_nome_e_duplicado(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", nfe_xml(1001))
    _rodar(banco, pasta_xml, tmp_path)
    gravar(pasta_xml, "copia de a.xml", nfe_xml(1001))
    r = _rodar(banco, pasta_xml, tmp_path)
    assert (r["arquivos_novos"], r["ignorados"], r["notas_novas"]) == (1, 1, 0)
    with get_connection(banco) as conn:
        assert conn.execute("SELECT resultado FROM documentos_importados WHERE nome='copia de a.xml'").fetchone()[0] == "duplicado"


def test_nota_ja_no_banco_nao_e_sobrescrita_mas_ganha_protocolo(banco, pasta_xml, tmp_path):
    # Simula o banco antigo: nota sem cStat/protocolo e com um valor conferido.
    with get_connection(banco) as conn:
        conn.execute(
            "INSERT INTO notas (numero, chave_nfe, valor_total, status, imported_at) VALUES ('1001', ?, 999, 'AUTORIZADA', 'x')",
            (chave(1001),))
    gravar(pasta_xml, "XML 000001001.xml", nfe_xml(1001, valor=100))
    r = _rodar(banco, pasta_xml, tmp_path)
    assert r["notas_novas"] == 0
    with get_connection(banco) as conn:
        nota = conn.execute("SELECT valor_total, cstat, protocolo FROM notas WHERE chave_nfe=?", (chave(1001),)).fetchone()
        assert tuple(nota) == (999, "100", "13526000001001")


def test_homologacao_e_filial_sao_ignoradas(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "teste.xml", nfe_xml(1001, tp_amb="2"))
    gravar(pasta_xml, "filial.xml", nfe_xml(27759, cnpj=CNPJ_FILIAL))
    r = _rodar(banco, pasta_xml, tmp_path)
    assert (r["notas_novas"], r["ignorados"], r["erros"]) == (0, 2, 0)
    with get_connection(banco) as conn:
        assert conn.execute("SELECT COUNT(*) FROM notas").fetchone()[0] == 0


def test_xml_quebrado_vira_erro_e_nao_para_a_execucao(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "quebrado.xml", b"<nfeProc><NFe>")
    gravar(pasta_xml, "bom.xml", nfe_xml(1001))
    r = _rodar(banco, pasta_xml, tmp_path)
    assert (r["situacao"], r["erros"], r["notas_novas"]) == ("com erros", 1, 1)
    with get_connection(banco) as conn:
        assert conn.execute("SELECT resultado FROM documentos_importados WHERE nome='quebrado.xml'").fetchone()[0] == "erro"


def test_arquivo_alterado_e_relido(banco, pasta_xml, tmp_path):
    gravar(pasta_xml, "a.xml", b"<incompleto")  # ex.: lido no meio da cópia
    assert _rodar(banco, pasta_xml, tmp_path)["erros"] == 1
    gravar(pasta_xml, "a.xml", nfe_xml(1001), idade_segundos=1800)  # cópia terminou
    r = _rodar(banco, pasta_xml, tmp_path)
    assert (r["arquivos_novos"], r["notas_novas"], r["erros"]) == (1, 1, 0)


def test_arquivo_recem_modificado_espera_a_proxima(banco, pasta_xml, tmp_path):
    (pasta_xml / "novo.xml").write_bytes(nfe_xml(1001))  # data de agora
    r = _rodar(banco, pasta_xml, tmp_path)
    assert (r["arquivos_novos"], r["notas_novas"]) == (0, 0)


def test_fonte_inacessivel_nao_derruba(banco, tmp_path):
    r = _rodar(banco, tmp_path / "nao_existe", tmp_path)
    assert r["situacao"] == "fonte inacessível"
    assert any("inacessível" in a for a in r["avisos"])


def test_trava_impede_duas_execucoes(banco, pasta_xml, tmp_path):
    imp.adquirir_trava(tmp_path / "x.lock")
    with pytest.raises(imp.ImportacaoEmAndamento):
        _rodar(banco, pasta_xml, tmp_path)
    imp.liberar_trava(tmp_path / "x.lock")
    assert _rodar(banco, pasta_xml, tmp_path)["situacao"] == "ok"


def test_migracao_de_banco_antigo_preserva_dados(tmp_path, monkeypatch):
    antigo = tmp_path / "antigo.db"
    monkeypatch.setattr(db_mod, "BACKUP_DIR", tmp_path / "backups")
    db_mod.init_db(antigo)  # esquema antigo (versão 0)
    with get_connection(antigo) as conn:
        conn.execute("INSERT INTO notas (numero, chave_nfe, status, imported_at) VALUES ('1', 'k1', 'CANCELADA', 'x')")
    backup = db_mod.migrar_schema(antigo)
    assert backup is not None and backup.exists()
    with get_connection(antigo) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db_mod.SCHEMA_VERSAO
        assert tuple(conn.execute("SELECT numero, status, cstat FROM notas").fetchone()) == ("1", "CANCELADA", None)
    assert db_mod.migrar_schema(antigo) is None  # segunda vez não faz nada


def test_simulacao_nao_altera_o_banco_real(banco, pasta_xml, tmp_path, monkeypatch):
    monkeypatch.setattr(imp, "DB_PATH", banco)
    gravar(pasta_xml, "a.xml", nfe_xml(1001))
    r = imp.simular(fontes=[("fonte", pasta_xml)])
    assert r["notas_novas"] == 1
    with get_connection(banco) as conn:
        assert conn.execute("SELECT COUNT(*) FROM notas").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM execucoes_importacao").fetchone()[0] == 0


def test_arquivo_com_data_no_futuro_e_importado(banco, pasta_xml, tmp_path, monkeypatch):
    """24/11: relógio deste PC atrasado ~23 min; XML com data à frente era pulado até o relógio alcançar."""
    monkeypatch.setattr(imp, "ESPERA_ESTAVEL", 0)
    futuro = gravar(pasta_xml, "XML 000001101.xml", nfe_xml(1101))
    agora = time.time()
    os.utime(futuro, (agora + 20 * 60, agora + 20 * 60))
    recente = gravar(pasta_xml, "XML 000001102.xml", nfe_xml(1102))
    os.utime(recente, (agora, agora))                        # acabou de chegar: espera a próxima execução
    r = _rodar(banco, pasta_xml, tmp_path)
    assert r["notas_novas"] == 1
    with get_connection(banco) as conn:
        texto = conn.execute("SELECT mensagem FROM execucoes_importacao ORDER BY id DESC").fetchone()[0]
    assert "à frente do relógio" in texto and "XML 000001102.xml: modificado agora há pouco" in texto
