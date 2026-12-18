"""Campos de "clicar e copiar" (01/12, pedido do usuário: CNPJ sem pontuação e I.E. na ficha do pedido, para colar no
Protheus/site da transportadora sem selecionar com o mouse).

Cada campo é um botão em HTML com `data-cr-copiar="<texto>"`. Um único ouvinte de clique no documento (instalado uma vez
por página) copia o texto para a área de transferência e mostra "copiado" por 1,5 s. A área de transferência do navegador
só funciona em página segura (HTTPS do portal ou localhost da homologação); sem ela, o texto fica selecionado para Ctrl+C.
"""
import html

import streamlit as st

_JS = """
<script>
(function () {
  if (window.__crCopiar) return;
  window.__crCopiar = true;
  document.addEventListener("click", function (ev) {
    var alvo = ev.target.closest ? ev.target.closest("[data-cr-copiar]") : null;
    if (!alvo) return;
    var texto = alvo.getAttribute("data-cr-copiar");
    var marca = alvo.querySelector(".cr-copiar-ok");
    function aviso(txt) {
      if (!marca) return;
      marca.textContent = txt;
      setTimeout(function () { marca.textContent = "clique para copiar"; }, 2000);
    }
    function antigo() {            // plano B (navegador que recusa a área de transferência): dentro do clique
      var t = document.createElement("textarea");
      t.value = texto; t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      t.remove();
      if (ok) { aviso("copiado ✓"); return; }
      var r = document.createRange(); r.selectNodeContents(alvo.querySelector(".cr-copiar-valor"));
      var s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
      aviso("selecionado: aperte Ctrl+C");
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texto).then(function () { aviso("copiado ✓"); }, antigo);
    } else {
      antigo();
    }
  }, true);
})();
</script>
"""

_CSS = """
<style>
.cr-cliente { margin: 2px 0 10px; display: flex; flex-direction: row; flex-wrap: wrap; gap: 10px; }
.cr-copiar { all: unset; cursor: pointer; display: flex; flex-direction: column; padding: 6px 10px;
  border: 1px solid var(--cr-borda, rgba(140,148,163,.35)); border-radius: 4px; }
.cr-copiar:hover { border-color: var(--cr-vermelho, #168FA0); }
.cr-copiar-rotulo { font-size: 11px; opacity: .7; }
.cr-copiar-valor { font-size: 17px; font-weight: 600; letter-spacing: .02em; font-variant-numeric: tabular-nums; }
.cr-copiar-ok { font-size: 11px; opacity: .6; }
.cr-campo { display: flex; flex-direction: column; padding: 6px 10px; border-radius: 4px;
  border: 1px solid var(--cr-borda, rgba(140,148,163,.35)); }
/* 08/12 (Traço Nexo Ops): alerta com a cor de ERRO (visual.py), não com o vermelho Nexo Ops da marca */
.cr-campo.alerta { border-color: var(--cr-erro, #f04438); background: var(--cr-erro-fundo, rgba(240,68,56,.12)); }
.cr-campo.alerta .cr-copiar-valor { color: var(--cr-erro-texto, #ff8e8e); }
.cr-copiar.ok { border-color: #1f9d55; background: rgba(31,157,85,.10); }
.cr-cliente > .cr-campo.obs { flex: 1 1 360px; min-width: 300px; border-color: #e0a100; background: rgba(224,161,0,.12); }
.cr-campo.obs .cr-obs-texto { font-size: 15px; font-weight: 600; color: #f2b705; line-height: 1.35; }
.cr-copiar.ok .cr-copiar-valor { color: #3ecf74; }
.cr-cliente > .cr-copiar, .cr-cliente > .cr-campo { flex: 0 1 260px; min-width: 180px; box-sizing: border-box; }
</style>
"""


def _copiavel(rotulo, valor, classe=""):
    v = html.escape(str(valor), quote=True)
    return (f'<button type="button" class="cr-copiar {classe}" data-cr-copiar="{v}" title="Clique para copiar">'
            f'<span class="cr-copiar-rotulo">{html.escape(rotulo)}</span><span class="cr-copiar-valor">{v}</span>'
            f'<span class="cr-copiar-ok">clique para copiar</span></button>')


def _fixo(rotulo, valor, alerta=False):
    return (f'<div class="cr-campo{" alerta" if alerta else ""}"><span class="cr-copiar-rotulo">{html.escape(rotulo)}</span>'
            f'<span class="cr-copiar-valor">{html.escape(str(valor))}</span></div>')


def bloco_cliente(cnpj, ie, ie_situacao, cep=None, cep_ok=None, obs=None):
    """CNPJ (só números, copia no clique) e I.E.: número (copia), ISENTO, CAMPO NÃO PREENCHIDO (em vermelho) ou
    "não lida" (PDF sem a linha da I.E. / PDF fora da pasta). 02/12: CEP ao lado: 00000-000 em verde (copia); outro formato
    ou vazio em vermelho; sem a linha no PDF, "não lido"."""
    partes = []
    if cnpj:
        partes.append(_copiavel("CNPJ", cnpj))
    if ie_situacao == "numero":
        partes.append(_copiavel("I.E.", ie))
    elif ie_situacao == "isento":
        partes.append(_fixo("I.E.", "ISENTO"))
    elif ie_situacao == "vazio":
        partes.append(_fixo("I.E.", "CAMPO NÃO PREENCHIDO", alerta=True))
    else:
        partes.append(_fixo("I.E.", "não lida (confira no PDF)"))
    if cep_ok:
        partes.append(_copiavel("CEP", cep, "ok"))
    elif cep_ok is False:
        partes.append(_fixo("CEP", f"{cep} (incompleto)" if cep else "CAMPO NÃO PREENCHIDO", alerta=True))
    else:
        partes.append(_fixo("CEP", "não lido (confira no PDF)"))
    if obs:          # 02/12 (usuário): observação da mensagem de liberação, ao lado (não faturar por engano)
        partes.append(f'<div class="cr-campo obs"><span class="cr-copiar-rotulo">⚠️ OBSERVAÇÃO DA LIBERAÇÃO</span>'
                      f'<span class="cr-obs-texto">{"<br>".join(html.escape(str(o)) for o in obs)}</span></div>')
    st.html(_CSS + '<div class="cr-cliente">' + "".join(partes) + "</div>")
    st.html(_JS, unsafe_allow_javascript=True)


def bloco_valores(pares):
    """16/12 (Consulta de pedido): botões de copiar para identificadores [(rótulo, valor)]; valor vazio não aparece."""
    partes = [_copiavel(r, str(v)) for r, v in pares if v not in (None, "")]
    if partes:
        st.html(_CSS + '<div class="cr-cliente">' + "".join(partes) + "</div>")
        st.html(_JS, unsafe_allow_javascript=True)
