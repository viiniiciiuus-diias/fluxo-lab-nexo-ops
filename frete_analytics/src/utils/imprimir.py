"""Botão "Imprimir" de um PDF (25/11, romaneio do nosso carro): abre a janela de impressão do navegador de quem clica.

O PDF vai dentro da página (base64) e só é montado no clique: um iframe escondido com o PDF e `print()` nele. Se o
navegador recusar (alguns bloqueiam imprimir PDF dentro de iframe), o PDF abre numa aba nova, onde Ctrl+P imprime.
Nada é enviado para fora: tudo acontece no navegador de quem está usando.
"""
import base64
import html
import re

import streamlit as st

_MODELO = """
<div class="cr-imprimir">
  <button id="{id}" type="button">🖨️ {rotulo}</button>
  <span id="{id}_msg"></span>
</div>
<style>
.cr-imprimir button {{ background:#0b7f78; color:#fff; border:0; border-radius:8px; padding:0.45rem 0.9rem;
  font: inherit; cursor:pointer; }}
.cr-imprimir button:hover {{ filter: brightness(1.1); }}
.cr-imprimir span {{ margin-left:0.6rem; opacity:0.75; font-size:0.85rem; }}
</style>
<script>
(function () {{
  const botao = document.getElementById("{id}");
  if (!botao || botao.dataset.pronto) return;
  botao.dataset.pronto = "1";
  botao.addEventListener("click", function () {{
    const bin = atob("{dados}");
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const url = URL.createObjectURL(new Blob([bytes], {{type: "application/pdf"}}));
    const msg = document.getElementById("{id}_msg");
    let quadro = document.getElementById("{id}_quadro");
    if (quadro) quadro.remove();
    quadro = document.createElement("iframe");
    quadro.id = "{id}_quadro";
    quadro.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
    quadro.src = url;
    quadro.onload = function () {{
      setTimeout(function () {{
        try {{ quadro.contentWindow.focus(); quadro.contentWindow.print(); }}
        catch (e) {{ window.open(url, "_blank"); if (msg) msg.textContent = "Abri o PDF numa aba nova: use Ctrl+P."; }}
      }}, 300);
    }};
    document.body.appendChild(quadro);
  }});
}})();
</script>
"""


def botao_imprimir(pdf_bytes, chave, rotulo="Imprimir"):
    ident = "cr_imp_" + re.sub(r"[^A-Za-z0-9_]", "_", str(chave))
    st.html(_MODELO.format(id=ident, rotulo=html.escape(rotulo), dados=base64.b64encode(pdf_bytes).decode("ascii")),
            unsafe_allow_javascript=True)


_VISOR = """
<div id="{id}" style="width:100%;height:{altura}px"></div>
<script>
(function () {{
  const caixa = document.getElementById("{id}");
  if (!caixa || caixa.dataset.pronto) return;
  caixa.dataset.pronto = "1";
  const bin = atob("{dados}");
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], {{type: "application/pdf"}}));
  const quadro = document.createElement("iframe");
  quadro.src = url + "#view=FitH";
  quadro.title = "Documento";
  quadro.style.cssText = "width:100%;height:100%;border:1px solid rgba(128,128,128,.35);border-radius:8px;";
  caixa.appendChild(quadro);
}})();
</script>
"""


def pdf_na_tela(pdf_bytes, chave, altura=640):
    """26/11 (usuário): o documento aberto na própria página (romaneio na ficha do Saídas do dia), como a página do
    pedido no Faturar. O PDF vai dentro da página e o navegador de quem vê mostra (zoom, imprimir, baixar). Nada sai
    do computador."""
    ident = "cr_pdf_" + re.sub(r"[^A-Za-z0-9_]", "_", str(chave))
    st.html(_VISOR.format(id=ident, altura=int(altura), dados=base64.b64encode(pdf_bytes).decode("ascii")),
            unsafe_allow_javascript=True)
