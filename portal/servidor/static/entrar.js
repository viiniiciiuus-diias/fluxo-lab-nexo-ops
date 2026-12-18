// 14/12: botão de mostrar/esconder a senha do login. Só troca o tipo do próprio campo (password <-> text):
// não lê, não guarda, não envia e não registra a senha em lugar nenhum. Volta a esconder ao enviar, ao sair da
// página e depois de 30 s visível. Sem este arquivo, o login funciona igual (o botão fica escondido).
(function () {
  "use strict";
  var campo = document.getElementById("campo-senha");
  var botao = document.getElementById("mostrar-senha");
  var caps = document.getElementById("caps");
  if (!campo || !botao) return;
  var timer = null;

  function esconder() {
    campo.type = "password";
    botao.setAttribute("aria-pressed", "false");
    botao.setAttribute("aria-label", "Mostrar a senha");
    botao.title = "Mostrar a senha";
    if (timer) { clearTimeout(timer); timer = null; }
  }
  function mostrar() {
    campo.type = "text";
    botao.setAttribute("aria-pressed", "true");
    botao.setAttribute("aria-label", "Esconder a senha");
    botao.title = "Esconder a senha";
    if (timer) clearTimeout(timer);
    timer = setTimeout(esconder, 30000);
  }

  botao.hidden = false;
  // o clique não pode tirar o cursor do campo nem mandar o formulário (type="button")
  botao.addEventListener("mousedown", function (e) { e.preventDefault(); });
  botao.addEventListener("click", function () {
    var pos = campo.selectionStart, fim = campo.selectionEnd;
    if (campo.type === "password") { mostrar(); } else { esconder(); }
    campo.focus();
    try { campo.setSelectionRange(pos, fim); } catch (e) { /* alguns navegadores não deixam */ }
  });
  if (campo.form) campo.form.addEventListener("submit", esconder);
  window.addEventListener("pagehide", esconder);

  function avisarCaps(e) {
    if (caps && e.getModifierState) caps.hidden = !e.getModifierState("CapsLock");
  }
  campo.addEventListener("keydown", avisarCaps);
  campo.addEventListener("keyup", avisarCaps);
  campo.addEventListener("blur", function () { if (caps) caps.hidden = true; });
})();
