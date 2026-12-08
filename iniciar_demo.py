"""Sobe a demonstração inteira com um comando: gera os dados fictícios (se faltarem) e inicia
o Portal (Flask) e os dois painéis (Streamlit). Funciona no Windows, Linux e Mac.

    python iniciar_demo.py            (Ctrl+C para parar)
    python iniciar_demo.py --refazer  (gera os dados de novo antes)

Endereços:
    Portal Nexo Ops      http://localhost:8600   (login: veja o README)
    Faturamento        http://localhost:8601
    Frete Analytics    http://localhost:8602
"""
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
ENV = dict(os.environ, PYTHONUTF8="1", CR_DEMO="1", CR_SEM_LOGIN="1",
           DEMO_REDE=str(RAIZ / "demo_dados" / "rede"),
           CR_PLANILHA_ESTOQUE=str(RAIZ / "demo_dados" / "estoque" / "MAPA DO ESTOQUE (DEMO).xlsx"),
           CR_URL_PORTAL="http://localhost:8600/", CR_URL_FATURAMENTO="http://localhost:8601/", CR_URL_FRETES="http://localhost:8602/",
           PYTHONWARNINGS="ignore", CR_PORTAL_PORTA="8600", CR_PORTA_FATURAMENTO="8601", CR_PORTA_FRETES="8602")


def painel(pasta, script, porta):
    return subprocess.Popen([sys.executable, "-m", "streamlit", "run", script, "--server.port", str(porta),
                             "--server.address", "127.0.0.1", "--server.headless", "true",
                             "--browser.gatherUsageStats", "false",
                             "--client.showSidebarNavigation", "false"], cwd=RAIZ / pasta, env=ENV)


def main():
    gerar = [sys.executable, str(RAIZ / "demo" / "gerar_dados.py")] + (["--refazer"] if "--refazer" in sys.argv else [])
    subprocess.run(gerar, check=True, env=ENV)
    processos = [
        subprocess.Popen([sys.executable, "-m", "servidor.app"], cwd=RAIZ / "portal", env=ENV),
        painel("analise_faturamento", "dashboard/app.py", 8601),
        painel("frete_analytics", "src/app.py", 8602),
    ]
    print("\nDemonstração no ar:\n  Portal          http://localhost:8600\n  Faturamento     http://localhost:8601"
          "\n  Frete Analytics http://localhost:8602\nCtrl+C para parar.\n")
    time.sleep(4)
    if "--sem-navegador" not in sys.argv:
        webbrowser.open("http://localhost:8600")
    try:
        while all(p.poll() is None for p in processos):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in processos:
            p.terminate()


if __name__ == "__main__":
    main()
