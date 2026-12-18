/* Portal Nexo Ops (17/12, redesign): dois comportamentos pequenos, sem biblioteca.
   1) Tela Aparência: prévia ao vivo. Troca o endereço da folha /tema.css para /tema.css?previa=<cor>; quem calcula as
      cores é o servidor (a mesma conta do tema salvo). Nada é gravado até clicar em Salvar.
   2) Tela inicial: esfera decorativa de pontos (canvas). No máximo 30 quadros por segundo, para quando a aba fica
      escondida ou sai da tela, não roda com "reduzir movimento" do Windows nem com os efeitos desligados. */
(function () {
  "use strict";

  /* ---------- 1. prévia do tema ---------- */
  var form = document.getElementById("form-tema");
  if (form) {
    var link = document.getElementById("tema-css");
    var aviso = document.getElementById("previa-aviso");
    var cor = document.getElementById("cor-pers");
    var inicial = new FormData(form);
    var escolha = function () {
      var r = form.querySelector('input[name="tema"]:checked');
      if (!r) return null;
      return r.value === "personalizado" ? cor.value : r.value;
    };
    var atualizar = function () {
      var v = escolha();
      if (v) link.href = "/tema.css?previa=" + encodeURIComponent(v);
      var mudou = v !== (inicial.get("tema") === "personalizado" ? inicial.get("cor") : inicial.get("tema"));
      aviso.hidden = !mudou;
    };
    form.addEventListener("change", atualizar);
    cor.addEventListener("input", function () {
      var pers = form.querySelector('input[value="personalizado"]');
      if (pers) pers.checked = true;
      atualizar();
    });
  }

  /* ---------- 2. esfera ---------- */
  var cv = document.getElementById("esfera");
  if (!cv || !cv.getContext) return;
  var raiz = document.documentElement;
  if (raiz.getAttribute("data-efeitos") !== "1") { cv.hidden = true; return; }
  var reduzido = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var ctx = cv.getContext("2d"), N = 240, pontos = [], ang = 0, ultimo = 0, visivel = true;
  for (var i = 0; i < N; i++) {
    var y = 1 - (i / (N - 1)) * 2, r = Math.sqrt(1 - y * y), th = i * 2.39996;
    pontos.push([Math.cos(th) * r, y, Math.sin(th) * r]);
  }
  var rgb = function (nome, reserva) {
    var v = getComputedStyle(raiz).getPropertyValue(nome).trim() || reserva;
    var m = /^#([0-9a-f]{6})$/i.exec(v);
    if (!m) return [22, 143, 160];
    var n = parseInt(m[1], 16);
    return [n >> 16 & 255, n >> 8 & 255, n & 255];
  };
  var c1 = rgb("--destaque", "#168FA0"), c2 = rgb("--destaque-2", "#0B7383");
  var desenhar = function () {
    var dpr = Math.min(window.devicePixelRatio || 1, 2), S = cv.clientWidth;
    if (!S) return;
    if (cv.width !== Math.round(S * dpr)) { cv.width = cv.height = Math.round(S * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, S, S);
    var R = S * 0.36, m = S / 2, ca = Math.cos(ang), sa = Math.sin(ang), ct = Math.cos(0.35), st = Math.sin(0.35);
    for (var k = 0; k < N; k++) {
      var p = pontos[k], xr = p[0] * ca - p[2] * sa, zr = p[0] * sa + p[2] * ca;
      var yr = p[1] * ct - zr * st, zz = p[1] * st + zr * ct, prof = (zz + 1) / 2, t = (yr + 1) / 2;
      ctx.fillStyle = "rgba(" + (c1[0] + (c2[0] - c1[0]) * t | 0) + "," + (c1[1] + (c2[1] - c1[1]) * t | 0) + "," +
        (c1[2] + (c2[2] - c1[2]) * t | 0) + "," + (0.12 + prof * 0.7).toFixed(3) + ")";
      ctx.beginPath(); ctx.arc(m + xr * R, m + yr * R, 0.6 + prof * 1.6, 0, 6.2832); ctx.fill();
    }
  };
  var quadro = function (ts) {
    if (!visivel) return;
    requestAnimationFrame(quadro);
    if (document.hidden || ts - ultimo < 33) return;
    ultimo = ts; ang += 0.006; desenhar();
  };
  if (reduzido) { desenhar(); return; }
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (e) {
      var antes = visivel; visivel = e[0].isIntersecting;
      if (visivel && !antes) requestAnimationFrame(quadro);
    }).observe(cv);
  }
  requestAnimationFrame(quadro);
})();
