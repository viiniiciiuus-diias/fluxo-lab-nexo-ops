"""Recarga dos módulos alterados (o erro de 06/11 com o dashboard aberto antes da atualização)."""

import importlib
import os
import sys
import time

from dashboard.utils import recarga


def test_recarrega_modulo_que_mudou_no_disco(tmp_path, monkeypatch):
    pasta = tmp_path / "dashboard" / "utils_teste"
    pasta.mkdir(parents=True)
    (pasta / "__init__.py").write_text("", encoding="utf-8")
    arq = pasta / "calculo.py"
    arq.write_text("def antiga():\n    return 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "dashboard"))
    monkeypatch.setattr(recarga, "_PASTAS", [tmp_path / "dashboard"])
    monkeypatch.setattr(recarga, "_CARREGADO_EM", {})
    importlib.invalidate_caches()
    mod = importlib.import_module("utils_teste.calculo")
    try:
        # 1ª chamada no processo: recarrega tudo uma vez (dashboard aberto antes da atualização)
        assert "utils_teste.calculo" in recarga.recarregar_modulos_alterados()
        assert recarga.recarregar_modulos_alterados() == []          # nada mudou

        # o código muda no disco (como numa atualização) -> volta a recarregar
        arq.write_text("def antiga():\n    return 1\n\ndef nova():\n    return 2\n", encoding="utf-8")
        futuro = time.time() + 5
        os.utime(arq, (futuro, futuro))
        assert not hasattr(mod, "nova")
        assert "utils_teste.calculo" in recarga.recarregar_modulos_alterados()
        assert sys.modules["utils_teste.calculo"].nova() == 2          # a função nova existe sem reiniciar
    finally:
        for nome in [n for n in sys.modules if n.startswith("utils_teste")]:
            del sys.modules[nome]


def test_mudanca_entre_a_importacao_e_a_proxima_chamada(tmp_path, monkeypatch):
    """10/11: a página chama a recarga ANTES de importar os módulos. Se o arquivo
    muda depois da importação e antes da chamada seguinte, a data atual do arquivo
    não pode virar a referência (a mudança ficava invisível)."""
    pasta = tmp_path / "dashboard" / "pkg_tarde"
    pasta.mkdir(parents=True)
    (pasta / "__init__.py").write_text("", encoding="utf-8")
    arq = pasta / "ui.py"
    arq.write_text("def cabecalho():\n    return 'antigo'\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "dashboard"))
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


def test_modulo_tirado_da_memoria_pelo_streamlit_nao_fica_velho(tmp_path, monkeypatch):
    """01/12: o Streamlit tira o módulo alterado de sys.modules, mas o pacote guardava o atributo com o módulo antigo,
    e `from pacote import modulo` devolvia o antigo (AttributeError na página Vendedores)."""
    pasta = tmp_path / "dashboard" / "pkg_evict"
    pasta.mkdir(parents=True)
    (pasta / "__init__.py").write_text("", encoding="utf-8")
    arq = pasta / "calc.py"
    arq.write_text("def velha():\n    return 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "dashboard"))
    monkeypatch.setattr(recarga, "_PASTAS", [tmp_path / "dashboard"])
    monkeypatch.setattr(recarga, "_CARREGADO_EM", {})
    monkeypatch.setattr(recarga, "_ULTIMA_CHAMADA", [None])
    importlib.invalidate_caches()
    try:
        importlib.import_module("pkg_evict.calc")
        recarga.recarregar_modulos_alterados()
        arq.write_text("def velha():\n    return 1\n\ndef nova():\n    return 2\n", encoding="utf-8")
        futuro = time.time() + 5
        os.utime(arq, (futuro, futuro))
        del sys.modules["pkg_evict.calc"]                      # o que o Streamlit faz quando o arquivo muda
        importlib.invalidate_caches()
        recarga.recarregar_modulos_alterados()                 # a página chama antes dos imports
        from pkg_evict import calc                             # noqa: E402  (como a página faz)
        assert calc.nova() == 2
        # pacote apontando para um módulo diferente do que está em sys.modules: passa a apontar para o atual
        import pkg_evict
        outro = type(calc)("pkg_evict.calc")
        pkg_evict.calc = outro
        recarga.recarregar_modulos_alterados()
        assert pkg_evict.calc is sys.modules["pkg_evict.calc"]
    finally:
        for nome in [n for n in sys.modules if n.startswith("pkg_evict")]:
            del sys.modules[nome]
