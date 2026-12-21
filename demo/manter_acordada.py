"""Mantém a demonstração online acordada (rodado pelo GitHub Actions: .github/workflows/manter-demo-acordada.yml).

Por quê: nos planos gratuitos, o Render desliga o portal depois de ~15 min sem visitas e o Streamlit Community
Cloud põe os painéis para dormir depois de algumas horas sem visitas. Quem abria o link via uma tela em inglês
("Zzzz... Yes, get this app back up!") e esperava ~2 min. Este script faz o papel de um visitante:
- portal: um GET simples basta (o Render conta qualquer requisição);
- painéis: abre num navegador de verdade (Playwright), clica em "acordar" se estiver dormindo e espera a
  página do painel aparecer.

    python demo/manter_acordada.py portal      só o portal (leve: a cada 10 min)
    python demo/manter_acordada.py paineis     só os painéis (navegador: a cada 4 h)
"""
import os
import sys
import time
import urllib.request

PORTAL = "https://portal-nexo-ops.onrender.com/entrar"
PAINEIS = {"faturamento": ("https://nexo-ops-faturamento.streamlit.app/", "Visão geral"),
           "fretes": ("https://nexo-ops-fretes.streamlit.app/", "Frete Analytics")}


def portal(tentativas=4, espera=30):
    inicio = time.time()
    for i in range(1, tentativas + 1):
        try:
            with urllib.request.urlopen(PORTAL, timeout=180) as r:
                if r.status == 200 and b"Portal" in r.read():
                    print(f"portal: ok na tentativa {i} em {time.time() - inicio:.0f}s")
                    return True
            print(f"portal: tentativa {i} ainda sem a página (acordando?)")
        except Exception as e:
            print(f"portal: tentativa {i} falhou ({e})")
        if i < tentativas:
            time.sleep(espera)
    print(f"portal: ERRO depois de {tentativas} tentativas")
    return False


def _texto(pagina):
    partes = []
    for quadro in pagina.frames:
        try:
            partes.append(quadro.evaluate("document.body ? document.body.innerText : ''") or "")
        except Exception:
            pass
    return " ".join(partes)


def paineis():
    from playwright.sync_api import sync_playwright

    tudo_ok = True
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CANAL") or None)   # local: "chrome"
        for nome, (url, sinal) in PAINEIS.items():
            pagina = navegador.new_context(viewport={"width": 1280, "height": 800}).new_page()
            inicio = time.time()
            pagina.goto(url, timeout=120_000)
            acordou = False
            while time.time() - inicio < 420:
                pagina.wait_for_timeout(5000)
                if not acordou:
                    for quadro in pagina.frames:
                        botao = quadro.get_by_role("button", name="Yes, get this app back up!")
                        if botao.count():
                            botao.first.click()
                            acordou = True
                            print(f"{nome}: estava dormindo, cliquei em acordar")
                            break
                if sinal in _texto(pagina):
                    print(f"{nome}: ok em {time.time() - inicio:.0f}s")
                    break
            else:
                tudo_ok = False
                print(f"{nome}: ERRO, não abriu em 7 min")
            pagina.context.close()
        navegador.close()
    return tudo_ok


if __name__ == "__main__":
    alvo = sys.argv[1] if len(sys.argv) > 1 else "tudo"
    ok = True
    if alvo in ("portal", "tudo"):
        ok = portal() and ok
    if alvo in ("paineis", "tudo"):
        ok = paineis() and ok
    sys.exit(0 if ok else 1)
