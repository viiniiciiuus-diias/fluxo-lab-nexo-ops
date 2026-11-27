"""Recarga dos módulos alterados: o Frete Analytics usa o código novo sem ser reaberto (10/11)."""
import importlib
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utils import recarga  # noqa: E402


def test_recarrega_modulo_que_mudou_no_disco(tmp_path, monkeypatch):
    pasta = tmp_path / "src" / "cotacao_teste"
    pasta.mkdir(parents=True)
    (pasta / "__init__.py").write_text("", encoding="utf-8")
    arq = pasta / "calculo.py"
    arq.write_text("def antiga():\n    return 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    monkeypatch.setattr(recarga, "_PASTAS", [pasta])
    monkeypatch.setattr(recarga, "_CARREGADO_EM", {})
    importlib.invalidate_caches()
    mod = importlib.import_module("cotacao_teste.calculo")
    try:
        assert "cotacao_teste.calculo" in recarga.recarregar_modulos_alterados()   # 1ª vez: tudo
        assert recarga.recarregar_modulos_alterados() == []                       # nada mudou
        arq.write_text("def antiga():\n    return 1\n\ndef nova():\n    return 2\n", encoding="utf-8")
        futuro = time.time() + 5
        os.utime(arq, (futuro, futuro))
        assert not hasattr(mod, "nova")
        assert "cotacao_teste.calculo" in recarga.recarregar_modulos_alterados()
        assert sys.modules["cotacao_teste.calculo"].nova() == 2
    finally:
        for nome in [n for n in sys.modules if n.startswith("cotacao_teste")]:
            del sys.modules[nome]


def test_pastas_do_projeto():
    nomes = {p.name for p in recarga._PASTAS}
    assert nomes == {"cotacao", "utils", "analysis", "charts"}


def test_mudanca_entre_a_importacao_e_a_proxima_chamada(tmp_path, monkeypatch):
    """10/11: a página chama a recarga ANTES de importar os módulos. Se o arquivo
    muda depois da importação e antes da chamada seguinte, a data atual do arquivo
    não pode virar a referência (a mudança ficava invisível)."""
    pasta = tmp_path / "src" / "pkg_tarde"
    pasta.mkdir(parents=True)
    (pasta / "__init__.py").write_text("", encoding="utf-8")
    arq = pasta / "ui.py"
    arq.write_text("def cabecalho():\n    return 'antigo'\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    monkeypatch.setattr(recarga, "_PASTAS", [pasta])
    monkeypatch.setattr(recarga, "_CARREGADO_EM", {})
    monkeypatch.setattr(recarga, "_ULTIMA_CHAMADA", [None])
    importlib.invalidate_caches()
    try:
        recarga.recarregar_modulos_alterados()            # 1ª execução da página: ainda não importou
        importlib.import_module("pkg_tarde.ui")           # ... e importa
        arq.write_text("def cabecalho():\n    return 'novo'\n", encoding="utf-8")   # código atualizado
        futuro = time.time() + 5
        os.utime(arq, (futuro, futuro))
        recarga.recarregar_modulos_alterados()            # 2ª execução
        assert sys.modules["pkg_tarde.ui"].cabecalho() == "novo"
    finally:
        for nome in [n for n in sys.modules if n.startswith("pkg_tarde")]:
            del sys.modules[nome]
