"""Gera demo/menu_demo.json: o menu lateral dos painéis na demonstração, igual ao do sistema real.

No sistema real, cada painel pede ao portal (com o login) as páginas liberadas, já agrupadas (Faturamento, Controle,
Fitora, Fretes, Financeiro, Estoque). A demonstração roda sem login, e na versão publicada o portal fica em outro
servidor: por isso o mesmo catálogo vai num arquivo, gerado da configuração do portal (portal/servidor/config.py).
Rodar de novo sempre que uma página entrar ou mudar de grupo no portal:

    python demo/gerar_menu.py
"""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "portal"))

from servidor import config  # noqa: E402


def main():
    menu = []
    for grupo in config.menu_do_usuario(config.TODAS_PERMISSOES):
        itens = [{"app": i["app"], "pagina": i["pagina"], "titulo": i["titulo"],
                  **({"url": i["url"]} if i["app"] not in config.URLS_DEMO else {})}
                 for i in grupo["itens"]]
        menu.append({"grupo": grupo["grupo"], "itens": itens})
    destino = RAIZ / "demo" / "menu_demo.json"
    destino.write_text(json.dumps(menu, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{sum(len(g['itens']) for g in menu)} páginas em {len(menu)} grupos -> {destino}")


if __name__ == "__main__":
    main()
