"""Gera os PNGs (1080 x 1350) e o PDF de carrossel de uma semana do diário a partir de conteudo/<semana>/slides.html.

    python conteudo/gerar_pecas.py semana-01

Cada <section class="slide"> vira um PNG (slide-01.png, slide-02.png...) e todos juntos viram carrossel.pdf, que o
LinkedIn aceita como post de documento. Precisa do Playwright (pip install playwright) e usa o Chrome instalado.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent


def main(semana):
    pasta = RAIZ / semana
    pagina = (pasta / "slides.html").resolve().as_uri()
    pngs = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="chrome")
        pg = nav.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        pg.goto(pagina)
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(800)                      # fontes do Google
        for i, slide in enumerate(pg.locator("section.slide").all(), 1):
            destino = pasta / f"slide-{i:02d}.png"
            slide.screenshot(path=str(destino))
            pngs.append(destino)
        nav.close()
    from PIL import Image
    imagens = [Image.open(x).convert("RGB") for x in pngs]
    imagens[0].save(pasta / "carrossel.pdf", save_all=True, append_images=imagens[1:], resolution=150)
    print(f"{len(pngs)} slides + carrossel.pdf em {pasta}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "semana-01")
