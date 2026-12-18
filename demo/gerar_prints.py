"""Tira os prints do README (docs/prints) com a demonstração no ar (python iniciar_demo.py).

Precisa do Playwright (pip install playwright) e usa o Chrome já instalado (channel="chrome");
sem Chrome: python -m playwright install chromium e troque CANAL para None.
    python demo/gerar_prints.py
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[1]
DESTINO = RAIZ / "docs" / "prints"
PORTAL, FAT, FRETE = "http://localhost:8600", "http://localhost:8601", "http://localhost:8602"
SENHA = os.environ.get("CR_DEMO_SENHA") or "NexoOps#Portfolio2026"
CANAL = os.environ.get("CR_PRINTS_CANAL", "chrome") or None

TELAS_PORTAL = [("01_portal_login", "/entrar", None), ("02_portal_inicio", "/", "admin.demo"),
                ("03_portal_estoque_3d", "/estoque", "admin.demo"), ("04_portal_registro", "/admin/registro", "admin.demo")]
TELAS_PAINEIS = [("10_faturamento_visao_geral", FAT + "/"), ("11_faturamento_vendas", FAT + "/Vendas"),
                 ("12_faturamento_regioes", FAT + "/Regioes"), ("13_faturamento_saude_dos_dados", FAT + "/Saude_dos_Dados"),
                 ("14_faturamento_faturar", FAT + "/Faturar"), ("15_faturamento_filial", FAT + "/Fitora"),
                 ("16_faturamento_resumo_do_dia", FAT + "/Resumo_do_dia"),
                 ("17_faturamento_central", FAT + "/Central_de_Analises"),
                 ("20_fretes_analise", FRETE + "/"), ("21_fretes_cotacoes", FRETE + "/Cotacoes"),
                 ("22_fretes_atualizar_planilha", FRETE + "/Atualizar_planilha"),
                 ("23_fretes_saidas_do_dia", FRETE + "/Saidas_do_dia"), ("24_fretes_agendamentos", FRETE + "/Agendamentos"),
                 ("25_fretes_ocorrencias", FRETE + "/Ocorrencias")]


PERIODO_TODO = {"10_faturamento_visao_geral", "11_faturamento_vendas", "12_faturamento_regioes",
                "20_fretes_analise"}


def esperar_streamlit(pagina):
    pagina.wait_for_selector('[data-testid="stApp"]', timeout=60_000)
    try:                                   # o título aparece quando a página começou a desenhar
        pagina.wait_for_selector('h1, h2', timeout=30_000)
    except Exception:                      # páginas com título em HTML próprio: segue pela checagem abaixo
        pass
    pagina.wait_for_timeout(1500)
    for _ in range(120):                   # enquanto a página roda, o Streamlit mostra o botão "Stop"
        if not pagina.get_by_role("button", name="Stop").count():
            break
        pagina.wait_for_timeout(500)
    pagina.wait_for_timeout(3000)          # gráficos Plotly terminarem de desenhar


def main():
    DESTINO.mkdir(parents=True, exist_ok=True)
    so = set(sys.argv[1:])
    with sync_playwright() as p:
        nav = p.chromium.launch(channel=CANAL)
        ctx = nav.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, locale="pt-BR")
        pg = ctx.new_page()
        logado = False
        for nome, caminho, usuario in TELAS_PORTAL:
            if so and nome not in so:
                continue
            if usuario and not logado:
                pg.goto(PORTAL + "/entrar")
                campo = 'form:not(.demo-visitante) input[name="{}"]'   # o 1º formulário é o "Entrar como visitante"
                pg.fill(campo.format("login"), usuario)
                pg.fill(campo.format("senha"), SENHA)
                pg.click('form:not(.demo-visitante) button[type="submit"]')
                pg.wait_for_load_state("networkidle")
                logado = True
            pg.goto(PORTAL + caminho)
            pg.wait_for_load_state("networkidle")
            pg.wait_for_timeout(2500 if "estoque" in caminho else 500)
            pg.screenshot(path=str(DESTINO / f"{nome}.png"))
            print("ok", nome)
        for nome, url in TELAS_PAINEIS:
            if so and nome not in so:
                continue
            pg.goto(url)
            esperar_streamlit(pg)
            if nome in PERIODO_TODO:      # o mês atual pode ter poucos dias de dados: mostra os 12 meses fictícios
                botao = pg.get_by_role("button", name="Todos", exact=True)
                if botao.count():
                    botao.first.click()
                    esperar_streamlit(pg)
                    pg.mouse.move(1430, 890)        # tira o mouse de cima do botão (sem balão de dica)
                    pg.wait_for_timeout(800)
            pg.screenshot(path=str(DESTINO / f"{nome}.png"))
            print("ok", nome)
        nav.close()


if __name__ == "__main__":
    main()
