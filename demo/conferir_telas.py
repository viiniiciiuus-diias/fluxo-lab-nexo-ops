"""Teste de fumaça: abre TODAS as páginas dos dois painéis com os dados da demonstração (sem navegador)
e mostra quais deram erro. Usa o AppTest do próprio Streamlit.

    python demo/conferir_telas.py
"""
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
os.environ.update(CR_DEMO="1", CR_SEM_LOGIN="1", PYTHONWARNINGS="ignore",
                  DEMO_REDE=str(RAIZ / "demo_dados" / "rede"))

from streamlit.testing.v1 import AppTest  # noqa: E402

PAINEIS = {"analise_faturamento": ("dashboard/app.py", "dashboard/pages"),
           "frete_analytics": ("src/app.py", "src/pages")}


def main():
    if len(sys.argv) == 1:        # um processo por painel: os dois têm um pacote "utils" próprio
        import subprocess
        codigos = [subprocess.run([sys.executable, __file__, p]).returncode for p in PAINEIS]
        sys.exit(max(codigos))
    falhas = 0
    for projeto, (app, paginas) in [(sys.argv[1], PAINEIS[sys.argv[1]])]:
        pasta = RAIZ / projeto
        os.chdir(pasta)
        scripts = [pasta / app] + sorted((pasta / paginas).glob("*.py"))
        for script in scripts:
            caminho_extra = str(script.parent if script.parent.name != "pages" else script.parents[1])
            if caminho_extra not in sys.path:
                sys.path.insert(0, caminho_extra)
            at = AppTest.from_file(str(script), default_timeout=120)
            try:
                at.run()
                erros = [e.value for e in at.exception]
            except Exception as exc:     # erro fora da página (ex.: tempo esgotado)
                erros = [f"{type(exc).__name__}: {exc}"]
            nome = f"{projeto}/{script.relative_to(pasta)}"
            if erros:
                falhas += 1
                print(f"ERRO  {nome}: {str(erros[0])[:300]}")
            else:
                print(f"ok    {nome}")
    print(f"\n{falhas} página(s) com erro")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
