"""Grava data/painel_inicio.json (retrato para a tela inicial do portal). A importação automática chama no fim de cada
ciclo; rodar à mão: venv\\Scripts\\python.exe -m scripts.painel_inicio"""

import time

from dashboard.utils.painel_inicio import gravar, montar


def main():
    t = time.time()
    dados = montar()
    caminho = gravar(dados)
    print(f"{caminho} em {time.time() - t:.1f} s; partes com erro: {list(dados['erros']) or 'nenhuma'}")


if __name__ == "__main__":
    main()
