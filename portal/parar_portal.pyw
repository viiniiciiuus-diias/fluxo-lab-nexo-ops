"""Para o Portal Nexo Ops (os dois painéis, o login e o Caddy), sem janela.

Cria o sinal data\\parar.flag; o inicializador encerra tudo em até 3 s.
Para ligar de novo: iniciar_portal.pyw (ou reiniciar o Windows).
"""
from pathlib import Path

(Path(__file__).resolve().parent / "data" / "parar.flag").write_text("parar", encoding="utf-8")
