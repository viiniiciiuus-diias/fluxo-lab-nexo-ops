from utils import importacao


SAIDA = """IMPORTAÇÃO
  situacao: ok
  arquivos_vistos: 2400
  notas_novas: 2
  erros: 0
  aviso: XML 000281500.xml sem protocolo
"""


def test_ler_saida():
    r = importacao.ler_saida(SAIDA)
    assert r["situacao"] == "ok" and r["notas_novas"] == 2 and r["erros"] == 0
    assert r["avisos"] == ["XML 000281500.xml sem protocolo"]


def test_em_andamento():
    r = importacao.ler_saida("Outra importação está em andamento; tente em alguns minutos.")
    assert r["situacao"] == "em andamento"


def test_importar_agora_chama_o_programa_do_faturamento(monkeypatch, tmp_path):
    proj = tmp_path / "analise_faturamento"
    (proj / "venv" / "Scripts").mkdir(parents=True)
    (proj / "venv" / "Scripts" / "python.exe").write_bytes(b"")
    (proj / "data").mkdir()
    monkeypatch.setenv("FRETE_DB_FATURAMENTO", str(proj / "data" / "faturamento.db"))
    chamado = {}

    class R:
        returncode, stdout = 0, SAIDA

    def rodar(cmd, **kw):
        chamado.update(cmd=cmd, cwd=kw["cwd"])
        return R()

    r = importacao.importar_agora(rodar=rodar)
    assert r["notas_novas"] == 2
    assert chamado["cwd"] == str(proj)
    assert chamado["cmd"][1:4] == ["-m", "scripts.importar_incremental", "--origem"]
    assert "--sem-excel" in chamado["cmd"]


def test_sem_programa(monkeypatch, tmp_path):
    monkeypatch.setenv("FRETE_DB_FATURAMENTO", str(tmp_path / "x" / "data" / "f.db"))
    assert importacao.importar_agora()["situacao"] == "indisponível"
