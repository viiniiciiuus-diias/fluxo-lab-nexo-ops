// Mapa do estoque (26/11). Desenha o armazém em 3D (three.js guardado no portal) e, para quem tem a
// permissão editar_estoque, permite mudar quantidade, mover, tirar, colocar e marcar recontagem.
// Os dados vêm de /estoque/dados (planilha + edições abertas); as edições vão por POST com o CSRF da sessão.
import * as THREE from "/static/vendor/three/three.module.min.js";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";

const raiz = document.getElementById("est");
const CSRF = raiz.dataset.csrf;
const PODE_EDITAR = !!raiz.dataset.editar;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const norm = (s) => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const fmtData = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "—");
const fmtN = (n) => (n === null || n === undefined ? "?" : Number(n).toLocaleString("pt-BR"));
const chave = (r, p, n) => `${r}-${p}-${n}`;
const curto = (p) => `R${p.rua} · P${p.predio} · N${p.nivel}`;
const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
const diasPara = (iso) => Math.floor((new Date(iso + "T00:00:00") - hoje) / 86400000);

let D = null;                 // dados do servidor
let posicoes = new Map();     // "r-p-n" -> {rua, predio, nivel, itens, recontagem, conferir, editada}
let lista = [];
let modo = "ocupacao", termo = "", limiteDias = 90, mostrarSemVal = false;
let realce = new Set();
let selecionada = null;
let NR = 6, NP = 32, NN = 5;

// ------------------------------------------------------------------ cores do tema
function cor(nome) {
  const v = getComputedStyle(raiz).getPropertyValue(nome).trim();
  return new THREE.Color(v || "#888");
}
const COR = {};
function lerCores() {
  Object.assign(COR, {
    fundo: cor("--asfalto"), piso: cor("--chapa"), estrutura: cor("--linha-forte"), vazio: cor("--linha-forte"),
    verde: cor("--verde"), ambar: cor("--ambar"), cheio: cor("--cheio"), ciano: cor("--ciano"), roxo: cor("--roxo"),
    texto: getComputedStyle(raiz).getPropertyValue("--fraco").trim() || "#999",
    marca: getComputedStyle(raiz).getPropertyValue("--primaria-clara").trim() || "#f55",
  });
  COR.apagado = COR.fundo.clone().lerp(COR.vazio, 0.45);
  COR.sel = new THREE.Color(0xffffff);
  // 26/11: marcador da posição escolhida no verde-azulado do portal (aparece no tema claro e no escuro)
  COR.marcador = new THREE.Color("#0b7f78");
  COR.hover = cor("--texto");
  COR.chapa = getComputedStyle(raiz).getPropertyValue("--chapa").trim() || "#151922";
  COR.textoForte = getComputedStyle(raiz).getPropertyValue("--texto").trim() || "#f2f3f5";
}

// ------------------------------------------------------------------ cena 3D
const cenaEl = $("cena");
let renderer, scene, camera, controls, blocos;
let alvos, selCaixa, selPino, selRotulo, hoverCaixa;   // 26/11: mira do mouse e marcadores
const CEL = 1.1, ALT = 1.0, GAP_RUA = 4.2;
const xRua = (r) => (r - 1) * GAP_RUA - ((NR - 1) * GAP_RUA) / 2;
const zPred = (p) => (p - 1) * CEL - ((NP - 1) * CEL) / 2;
const yNiv = (n) => (n - 1) * ALT;
let centro = new THREE.Vector3();

function montarCena() {
  lerCores();
  renderer = new THREE.WebGLRenderer({ antialias: true });
  const celular = matchMedia("(max-width: 820px)").matches;
  renderer.setPixelRatio(Math.min(devicePixelRatio, celular ? 1.5 : 2));
  cenaEl.prepend(renderer.domElement);
  scene = new THREE.Scene();
  scene.background = COR.fundo;
  scene.fog = new THREE.Fog(COR.fundo, 75, 160);
  camera = new THREE.PerspectiveCamera(45, 1, 0.1, 500);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI / 2 - 0.05;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x30343c, 1.15));
  const sol = new THREE.DirectionalLight(0xffffff, 1.3);
  sol.position.set(-30, 50, 20); scene.add(sol);
  centro = new THREE.Vector3(0, (NN * ALT) / 2, 0);

  const piso = new THREE.Mesh(new THREE.PlaneGeometry(NR * GAP_RUA + 10, NP * CEL + 12),
    new THREE.MeshStandardMaterial({ color: COR.piso }));
  piso.rotation.x = -Math.PI / 2; piso.position.y = -0.52; scene.add(piso);

  const matEst = new THREE.MeshStandardMaterial({ color: COR.estrutura });
  const montante = new THREE.InstancedMesh(new THREE.BoxGeometry(0.06, NN * ALT, 0.06), matEst, NR * (NP + 1) * 2);
  // 26/11: cada nível tem só duas vigas finas (frente e fundo), como uma porta-palete de verdade. Antes era uma
  // chapa inteira, que de cima tapava o nível de baixo e escondia a posição escolhida. Só o chão da rua é chapa.
  const travessa = new THREE.InstancedMesh(new THREE.BoxGeometry(0.06, 0.06, NP * CEL), matEst, NR * NN * 2);
  const chao = new THREE.InstancedMesh(new THREE.BoxGeometry(1.06, 0.04, NP * CEL), matEst, NR);
  const m = new THREE.Matrix4();
  let a = 0, b = 0;
  for (let r = 1; r <= NR; r++) {
    for (let k = 0; k <= NP; k++) for (const lado of [-0.53, 0.53]) {
      m.makeTranslation(xRua(r) + lado, (NN * ALT) / 2 - 0.5, zPred(1) - CEL / 2 + k * CEL);
      montante.setMatrixAt(a++, m);
    }
    for (let n = 1; n <= NN; n++) for (const lado of [-0.53, 0.53]) {
      m.makeTranslation(xRua(r) + lado, n * ALT - 0.5, 0); travessa.setMatrixAt(b++, m);
    }
    m.makeTranslation(xRua(r), -0.5, 0); chao.setMatrixAt(r - 1, m);
  }
  scene.add(montante, travessa, chao);

  blocos = new THREE.InstancedMesh(new THREE.BoxGeometry(0.92, 0.82, 0.96),
    new THREE.MeshStandardMaterial({ roughness: 0.55 }), NR * NP * NN);
  blocos.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  // 26/11: sem isto o three.js calcula o "tamanho" do grupo de blocos uma vez só (antes de posicioná-los) e, com a
  // câmera perto de uma posição longe do centro, achava que os blocos estavam fora da tela e sumia com todos.
  blocos.frustumCulled = false;
  scene.add(blocos);

  // Mira do mouse (invisível): um bloco inteiro por posição, mesmo quando o bloco visível está pequeno ou achatado
  // pelo filtro. Assim passar o mouse em qualquer lugar da prateleira acha a posição.
  alvos = new THREE.InstancedMesh(new THREE.BoxGeometry(1.0, 0.98, 1.08), new THREE.MeshBasicMaterial({ visible: false }),
    NR * NP * NN);
  lista.forEach((p, i) => {
    tmp.position.set(xRua(p.rua), yNiv(p.nivel), zPred(p.predio)); tmp.scale.set(1, 1, 1); tmp.updateMatrix();
    alvos.setMatrixAt(i, tmp.matrix);
  });
  alvos.computeBoundingSphere();   // o mouse acha a posição em qualquer canto do armazém
  alvos.computeBoundingBox();
  scene.add(alvos);

  // Posição escolhida: contorno + pino verde-azulado com o endereço, desenhados POR CIMA de tudo (depthTest false),
  // então aparecem mesmo atrás de outras prateleiras.
  const sobreTudo = (m) => { m.depthTest = false; m.transparent = true; return m; };
  const contorno = new THREE.EdgesGeometry(new THREE.BoxGeometry(1.02, 0.92, 1.06));
  selCaixa = new THREE.LineSegments(contorno, sobreTudo(new THREE.LineBasicMaterial({ color: COR.marcador })));
  hoverCaixa = new THREE.LineSegments(contorno, sobreTudo(new THREE.LineBasicMaterial({ color: COR.hover, opacity: 0.9 })));
  selPino = new THREE.Group();
  const matPino = sobreTudo(new THREE.MeshBasicMaterial({ color: COR.marcador }));
  const haste = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 1, 8), matPino);
  haste.name = "haste";
  const ponta = new THREE.Mesh(new THREE.ConeGeometry(0.32, 0.7, 20), matPino);
  ponta.rotation.x = Math.PI; ponta.name = "ponta";
  selPino.add(haste, ponta);
  for (const o of [selCaixa, hoverCaixa, haste, ponta]) o.renderOrder = 10;
  selCaixa.visible = hoverCaixa.visible = selPino.visible = false;
  scene.add(selCaixa, hoverCaixa, selPino);

  for (let r = 1; r <= NR; r++) {
    const s = rotulo(`RUA ${r}`, COR.marca); s.position.set(xRua(r), NN * ALT + 0.9, zPred(NP) + 1.8); scene.add(s);
  }
  for (const p of [1, 8, 16, 24, 32]) {
    for (const x of [xRua(1) - 2.1, xRua(NR) + 2.1]) {
      const s = rotulo(`P${p}`, COR.texto); s.scale.set(1.5, 0.56, 1); s.position.set(x, -0.2, zPred(p)); scene.add(s);
    }
  }

  addEventListener("resize", redimensionar);
  redimensionar();
  camera.position.set(-55, 60, 75); controls.target.copy(centro);
  visaoGeral();
  eventosDaCena();
  (function loop() {
    requestAnimationFrame(loop);
    if (anim) {
      anim.t = Math.min(1, anim.t + 0.045);
      const e = 1 - Math.pow(1 - anim.t, 3);
      camera.position.lerpVectors(anim.de, anim.para, e);
      controls.target.lerpVectors(anim.alvoDe, anim.alvoPara, e);
      if (anim.t >= 1) anim = null;
    }
    controls.update();
    renderer.render(scene, camera);
  })();
}

// Etiqueta com fundo sólido (26/11): o texto não some sobre prateleira clara nem escura.
function rotulo(txt, corTexto, largura = 256, sobreTudo = false) {
  const c = document.createElement("canvas"); c.width = largura; c.height = 96;
  const g = c.getContext("2d");
  g.fillStyle = COR.chapa; g.strokeStyle = corTexto; g.lineWidth = 5;
  g.beginPath(); g.roundRect(4, 4, largura - 8, 88, 16); g.fill(); g.stroke();
  g.fillStyle = corTexto; g.font = "bold 48px Segoe UI, Roboto, Helvetica Neue, sans-serif";
  g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(txt, largura / 2, 50);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthWrite: false, depthTest: !sobreTudo }));
  if (sobreTudo) s.renderOrder = 11;
  s.scale.set(2.6 * largura / 256, 0.98, 1); return s;
}

// Marca a posição escolhida: contorno no bloco e pino verde-azulado saindo do alto da prateleira, com o endereço.
function marcar(p) {
  if (!selCaixa) return;
  if (selRotulo) { scene.remove(selRotulo); selRotulo.material.map.dispose(); selRotulo.material.dispose(); selRotulo = null; }
  selCaixa.visible = selPino.visible = !!p;
  if (!p) return;
  const x = xRua(p.rua), y = yNiv(p.nivel), z = zPred(p.predio);
  selCaixa.position.set(x, y, z);
  const topo = NN * ALT + 1.6;               // acima da prateleira mais alta
  const alturaHaste = topo - (y + 0.5);
  const haste = selPino.getObjectByName("haste"), ponta = selPino.getObjectByName("ponta");
  haste.scale.set(1, alturaHaste, 1); haste.position.set(0, y + 0.5 + alturaHaste / 2, 0);
  ponta.position.set(0, y + 0.85, 0);
  selPino.position.set(x, 0, z);
  selRotulo = rotulo(curto(p), COR.textoForte, 384, true);
  selRotulo.material.map.needsUpdate = true;
  selRotulo.position.set(x, topo + 0.5, z);
  scene.add(selRotulo);
}

function redimensionar() {
  const w = cenaEl.clientWidth, h = cenaEl.clientHeight;
  renderer.setSize(w, h); camera.aspect = w / Math.max(h, 1); camera.updateProjectionMatrix();
}

let anim = null;
function focar(alvo, dist, dir = new THREE.Vector3(1, 0.8, 1.1)) {
  anim = { de: camera.position.clone(), para: alvo.clone().add(dir.clone().normalize().multiplyScalar(dist)),
    alvoDe: controls.target.clone(), alvoPara: alvo.clone(), t: 0 };
}
const visaoGeral = () => focar(centro, matchMedia("(max-width: 820px)").matches ? 78 : 62, new THREE.Vector3(-0.9, 0.75, 1));
// 26/11: câmera alta e um pouco afastada, de lado e de frente para o corredor: vê a posição por cima da rua
// vizinha (a de antes ficava baixa demais e entrava no corredor). O pino verde-azulado mostra onde está.
function focarPos(p) {
  const alvo = new THREE.Vector3(xRua(p.rua), yNiv(p.nivel), zPred(p.predio));
  const lado = p.rua === NR ? -1 : 1;
  const frente = p.predio > NP / 2 ? 1 : -1;     // olha do lado da ponta mais próxima da rua
  anim = { de: camera.position.clone(), para: alvo.clone().add(new THREE.Vector3(lado * 7, 8.5 - yNiv(p.nivel) * 0.3, frente * 11)),
    alvoDe: controls.target.clone(), alvoPara: alvo, t: 0 };
}

// ------------------------------------------------------------------ cor de cada posição
function statusValidade(p) {
  let s = null;
  for (const it of p.itens) {
    if (!it.validade) { s = s || "sem"; continue; }
    const d = diasPara(it.validade);
    if (d < 0) return "vencido";
    if (d <= limiteDias) s = "vence";
  }
  return s;
}

function casa(it) {
  return norm(`${it.produto} ${it.sabor} ${it.marca} ${it.id_produto} ${it.categoria} ${it.lote}`).includes(norm(termo));
}

// devolve [cor, forma]; forma: "cheio" | "chato" (vazia) | "pequeno" (fora do filtro)
function estilo(p) {
  const n = p.itens.length;
  const fora = [COR.apagado, n ? "pequeno" : "chato"];
  if (modo === "ocupacao") {
    if (!n) return [COR.vazio, "chato"];
    return [n === 1 ? COR.verde : n <= 3 ? COR.ambar : COR.cheio, "cheio"];
  }
  if (modo === "busca") {
    if (!termo) return n ? [COR.vazio, "cheio"] : [COR.apagado, "chato"];
    return realce.has(p) ? [COR.ciano, "cheio"] : fora;
  }
  if (modo === "validade") {
    const s = statusValidade(p);
    if (s === "vencido") return [COR.cheio, "cheio"];
    if (s === "vence") return [COR.ambar, "cheio"];
    if (s === "sem" && mostrarSemVal) return [COR.roxo, "cheio"];
    return fora;
  }
  // controle
  if (p.recontagem) return [COR.roxo, "cheio"];
  if (p.conferir) return [COR.ambar, "cheio"];
  if (p.editada) return [COR.ciano, n ? "cheio" : "chato"];
  return fora;
}

const tmp = new THREE.Object3D();
function pintar() {
  if (!blocos) return;
  lista.forEach((p, i) => {
    const [c, forma] = estilo(p);
    const sel = p === selecionada;
    // a escolhida fica sempre inteira (mesmo fora do filtro), com a cor do filtro; o contorno e o pino marcam
    const s = sel ? 1 : forma === "pequeno" ? 0.3 : 1;
    const sy = sel ? (p.itens.length ? 1 : 0.08) : forma === "chato" ? 0.08 : s;
    tmp.position.set(xRua(p.rua), yNiv(p.nivel) - (0.41 - 0.41 * sy), zPred(p.predio));
    tmp.scale.set(s, sy, s);
    tmp.updateMatrix();
    blocos.setMatrixAt(i, tmp.matrix);
    blocos.setColorAt(i, sel && c === COR.apagado ? COR.vazio : c);
  });
  blocos.instanceMatrix.needsUpdate = true;
  blocos.instanceColor.needsUpdate = true;
  marcar(selecionada);
}

// ------------------------------------------------------------------ dados
async function carregar(manterSelecao = true) {
  const r = await fetch("/estoque/dados", { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (r.status === 401 || r.redirected) { location.href = "/entrar?volta=/estoque"; return; }
  const dados = await r.json().catch(() => null);
  if (!r.ok || !dados || dados.erro) throw new Error((dados && dados.erro) || `erro ${r.status}`);
  D = dados;
  ({ ruas: NR, predios: NP, niveis: NN } = D.dimensoes);
  const anterior = selecionada && chave(selecionada.rua, selecionada.predio, selecionada.nivel);
  posicoes = new Map();
  for (let r = 1; r <= NR; r++) for (let p = 1; p <= NP; p++) for (let n = 1; n <= NN; n++)
    posicoes.set(chave(r, p, n), { rua: r, predio: p, nivel: n, itens: [], recontagem: null, conferir: null, editada: false });
  for (const it of D.itens) posicoes.get(chave(it.rua, it.predio, it.nivel))?.itens.push(it);
  for (const rc of D.recontagens) { const p = posicoes.get(chave(rc.rua, rc.predio, rc.nivel)); if (p) p.recontagem = rc; }
  for (const [k, msg] of Object.entries(D.conferir)) { const p = posicoes.get(k); if (p) p.conferir = msg; }
  for (const k of D.editadas) { const p = posicoes.get(k); if (p) p.editada = true; }
  lista = [...posicoes.values()];
  preencherEndereco();
  selecionada = manterSelecao && anterior ? posicoes.get(anterior) : null;

  $("origem").textContent = `${D.planilha} · planilha de ${new Date(D.planilha_modificada_em).toLocaleString("pt-BR")}`
    + (D.ajustes_abertos ? ` · ${D.ajustes_abertos} edições no portal` : "");
  const ocupadas = lista.filter((p) => p.itens.length).length;
  $("kOcup").textContent = ocupadas;
  $("kVaz").textContent = lista.length - ocupadas;
  $("kMist").textContent = lista.filter((p) => p.itens.length > 1).length;
  $("kRec").textContent = D.recontagens.length;
  $("sugestoes").innerHTML = [...new Set(D.itens.map((i) => i.produto))].sort()
    .map((n) => `<option value="${esc(n)}">`).join("");
  $("avisos").innerHTML = (D.avisos.length
    ? D.avisos.map((a) => `<div class="est-aviso"><b>linha ${a.linha}</b> — ${esc(a.msg)}</div>`).join("")
    : '<p class="est-fraco">Nenhum problema encontrado.</p>')
    + `<div class="est-aviso">${D.linhas_em_branco} linhas em branco ignoradas.</div>`;
  aplicar();
  if (selecionada) mostrarDetalhe(selecionada);
  $("tirarSel").hidden = !selecionada;
}

function aplicar() {
  realce = new Set();
  if (modo === "busca" && termo) for (const p of lista) if (p.itens.some(casa)) realce.add(p);
  pintar(); painel();
}

// ------------------------------------------------------------------ painel de resultado
const resTitulo = $("resTitulo"), resCorpo = $("resCorpo");

function barras(valorDe, fmt = (v) => v) {
  const vals = [];
  for (let r = 1; r <= NR; r++) vals.push(valorDe(lista.filter((p) => p.rua === r)));
  const max = Math.max(1, ...vals);
  const html = `<div class="est-barras">${vals.map((v, i) => `<button type="button" class="est-barra" data-rua="${i + 1}"
    title="Ir para a rua ${i + 1}"><span class="v">${fmt(v)}</span><span class="c" data-h="${(v / max) * 75}"></span>
    <span class="n">Rua ${i + 1}</span></button>`).join("")}</div>`;
  return html;
}
function alturasDasBarras() {   // CSP: sem style embutido; a altura entra pelo JavaScript
  resCorpo.querySelectorAll(".est-barra .c").forEach((el) => { el.style.height = el.dataset.h + "%"; });
}

// 27/11 (usuário): cada item das listas tem o botão Editar (antes só dava para editar clicando no bloco do mapa)
const botaoEditar = () => (PODE_EDITAR ? '<button type="button" class="est-botao est-peq est-editar" data-editar="1">Editar</button>' : "");
const linhaItem = (p, it, extra = "") => `<li data-k="${chave(p.rua, p.predio, p.nivel)}" data-item="${esc(it.chave)}"><div class="est-linha"><div><span class="est-end">${curto(p)}</span>
  ${extra}<br>${esc(it.produto)}<div class="est-det">${esc(it.sabor)} · ${esc(it.marca)} · qtde ${fmtN(it.qtde)}</div></div>${botaoEditar()}</div></li>`;

function painel() {
  if (modo === "ocupacao") {
    resTitulo.textContent = "Posições ocupadas por rua (%)";
    resCorpo.innerHTML = barras((ps) => Math.round(100 * ps.filter((p) => p.itens.length).length / ps.length), (v) => v + "%");
  } else if (modo === "busca") {
    if (!termo) {
      resTitulo.textContent = "Resultado";
      resCorpo.innerHTML = '<p class="est-fraco">Digite para procurar. As posições encontradas acendem no mapa.</p>';
      return;
    }
    const achados = [];
    for (const p of realce) for (const it of p.itens) if (casa(it)) achados.push([p, it]);
    const total = achados.reduce((s, [, it]) => s + (it.qtde || 0), 0);
    resTitulo.textContent = `${realce.size} posições · ${fmtN(total)} unidades`;
    resCorpo.innerHTML = achados.length
      ? `<ul class="est-lista">${achados.map(([p, it]) => linhaItem(p, it, it.validade ? `<span class="est-det">· val. ${fmtData(it.validade)}</span>` : "")).join("")}</ul>`
      : '<p class="est-fraco">Nada encontrado.</p>';
  } else if (modo === "validade") {
    const linhas = []; let vencidos = 0, vencendo = 0, sem = 0;
    for (const p of lista) for (const it of p.itens) {
      if (!it.validade) { sem++; continue; }
      const d = diasPara(it.validade);
      if (d < 0) { vencidos++; linhas.push([d, p, it]); } else if (d <= limiteDias) { vencendo++; linhas.push([d, p, it]); }
    }
    linhas.sort((a, b) => a[0] - b[0]);
    resTitulo.textContent = `${vencidos} vencidos · ${vencendo} vencem em até ${limiteDias} dias · ${sem} sem validade`;
    resCorpo.innerHTML = `<p class="est-det">Posições com alerta, por rua</p>`
      + barras((ps) => ps.filter((p) => ["vencido", "vence"].includes(statusValidade(p))).length)
      + `<ul class="est-lista">${linhas.map(([d, p, it]) => linhaItem(p, it,
        `<span class="est-det">· ${d < 0 ? "venceu há " + -d + " dias" : "vence em " + d + " dias"} (${fmtData(it.validade)})</span>`)).join("")
      || '<li class="est-fraco">Nenhum item no período.</li>'}</ul>`;
  } else {
    const rec = lista.filter((p) => p.recontagem), conf = lista.filter((p) => p.conferir);
    resTitulo.textContent = `${rec.length} para recontar · ${conf.length} para conferir · ${D.ajustes_abertos} edições abertas`;
    resCorpo.innerHTML =
      `<p class="est-sub2">Recontar</p><ul class="est-lista">${rec.map((p) => `<li data-k="${chave(p.rua, p.predio, p.nivel)}"><div class="est-linha"><div>
        <span class="est-end">${curto(p)}</span> <span class="est-det">${esc(p.recontagem.marcado_por)} · ${fmtData(p.recontagem.marcado_em.slice(0, 10))}</span>
        <br>${esc(p.recontagem.motivo || "(sem motivo)")}</div>${botaoEditar()}</div></li>`).join("") || '<li class="est-fraco">Nada marcado.</li>'}</ul>`
      + (conf.length ? `<p class="est-sub2">Conferir com a planilha</p><ul class="est-lista">${conf.map((p) => `<li data-k="${chave(p.rua, p.predio, p.nivel)}"><div class="est-linha"><div>
        <span class="est-end">${curto(p)}</span><br><span class="est-det">${esc(p.conferir)}</span></div>${botaoEditar()}</div></li>`).join("")}</ul>` : "")
      + `<p class="est-sub2">Últimas edições no portal</p><ul class="est-lista">${D.ajustes.slice(0, 60).map((a) => `<li data-k="${chave(a.rua, a.predio, a.nivel)}">
        <span class="est-end">R${a.rua} · P${a.predio} · N${a.nivel}</span> <span class="est-det">${esc(a.usuario)} · ${a.quando.slice(8, 10)}/${a.quando.slice(5, 7)} ${a.quando.slice(11, 16)}</span>
        <br>${esc(NOME_TIPO[a.tipo] || a.tipo)}: ${esc(a.produto)} ${esc(a.sabor)} <span class="est-det">(${fmtN(a.qtde_antes ?? 0)} → ${fmtN(a.qtde_depois ?? 0)})</span></li>`).join("")
        || '<li class="est-fraco">Nenhuma edição aberta.</li>'}</ul>`;
  }
  alturasDasBarras();
}
const NOME_TIPO = { quantidade: "Quantidade", tirar: "Tirou", colocar: "Colocou", mover_saida: "Saiu (mover)", mover_entrada: "Entrou (mover)" };

// ------------------------------------------------------------------ detalhe da posição
const detalhe = $("detalhe");
const DETALHE_VAZIO = detalhe.innerHTML;     // texto de "nenhuma posição escolhida" (volta ao tirar a seleção)
function mostrarDetalhe(p) {
  const pode = PODE_EDITAR;
  detalhe.innerHTML = `<h2 class="est-det-cab">Posição selecionada
      <button type="button" class="est-botao est-peq" data-limpar="1" title="Tirar a seleção (ou tecla Esc, ou clique fora dos blocos)">✕ Tirar seleção</button></h2>
    <div class="est-pos">Rua ${p.rua} · Prédio ${p.predio} · Nível ${p.nivel}</div>
    <p class="est-fraco">código CD ${p.rua}${p.predio}${p.nivel} · ${p.itens.length} produto(s)${p.editada ? " · editada no portal" : ""}</p>
    ${p.itens.map((it, i) => `<div class="est-item"><div class="est-item-top"><div>${esc(it.produto)}
        <div class="est-det">${esc(it.sabor)} · ${esc(it.marca)}${it.lote ? " · lote " + esc(it.lote) : ""} · val. ${fmtData(it.validade)}</div></div>
        <div class="est-item-q">${fmtN(it.qtde)}</div></div>
      ${pode ? `<div class="est-item-botoes">
        <button type="button" class="est-botao est-peq" data-acao="quantidade" data-i="${i}">Alterar quantidade</button>
        <button type="button" class="est-botao est-peq" data-acao="mover" data-i="${i}">Mover</button>
        <button type="button" class="est-botao est-peq" data-acao="tirar" data-i="${i}">Tirar daqui</button></div>` : ""}
      </div>`).join("") || '<p class="est-fraco">Posição vazia.</p>'}
    ${p.recontagem ? `<div class="est-recontar"><b>Recontar</b> — ${esc(p.recontagem.motivo || "sem motivo")}
        <div class="est-det">marcado por ${esc(p.recontagem.marcado_por)} em ${fmtData(p.recontagem.marcado_em.slice(0, 10))}</div>
        ${pode ? '<div class="est-pos-botoes"><button type="button" class="est-botao est-peq" data-acao="resolver">Recontado</button></div>' : ""}</div>` : ""}
    ${p.conferir ? `<div class="est-conferir"><b>Conferir</b> — ${esc(p.conferir)}</div>` : ""}
    ${pode ? `<div class="est-pos-botoes">
      <button type="button" class="est-botao est-peq" data-acao="colocar">Colocar produto</button>
      ${p.recontagem ? "" : '<button type="button" class="est-botao est-peq" data-acao="recontar">Marcar para recontar</button>'}</div>` : ""}`;
}

// 27/11: escolher a posição pelo endereço, em qualquer aba
function preencherEndereco() {
  const enche = (id, n) => {
    const el = $(id); if (!el || el.options.length === n) return;
    el.innerHTML = Array.from({ length: n }, (_, k) => `<option value="${k + 1}">${k + 1}</option>`).join("");
  };
  enche("irRua", NR); enche("irPredio", NP); enche("irNivel", NN);
}
$("irAbrir")?.addEventListener("click", () => {
  const p = posicoes.get(chave(+$("irRua").value, +$("irPredio").value, +$("irNivel").value));
  if (!p) return;
  selecionar(p, true);
  detalhe.scrollIntoView({ behavior: "smooth", block: "start" });
});

// 27/11 (usuário): deixar o mapa sem posição selecionada
function limparSelecao() {
  if (!selecionada) return;
  selecionada = null;
  pintar();
  detalhe.innerHTML = DETALHE_VAZIO;
  $("tirarSel").hidden = true;
}
// botão em cima do mapa: no celular não há Esc e o painel fica embaixo do mapa
$("tirarSel").addEventListener("click", limparSelecao);
detalhe.addEventListener("click", (ev) => { if (ev.target.closest("button[data-limpar]")) limparSelecao(); });
document.addEventListener("keydown", (ev) => {
  const campo = ev.target instanceof Element && ev.target.closest("input, select, textarea");
  if (ev.key === "Escape" && !dlg.open && !campo) limparSelecao();
});

function selecionar(p, mover = false) {
  selecionada = p; pintar();
  $("tirarSel").hidden = !p;
  if (!p) return;
  mostrarDetalhe(p);
  if (mover) focarPos(p);
  if (matchMedia("(max-width: 820px)").matches && !mover) detalhe.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------------------------ edição
const dlg = $("editor"), dlgCampos = $("editorCampos"), dlgErro = $("editorErro");
let enviarEdicao = null;
const opcoes = (n, sel) => Array.from({ length: n }, (_, i) => `<option${i + 1 === sel ? " selected" : ""}>${i + 1}</option>`).join("");

function abrirEditor(titulo, sub, campos, enviar, rotuloOk = "Salvar") {
  $("editorTitulo").textContent = titulo;
  $("editorSub").textContent = sub;
  dlgCampos.innerHTML = campos;
  dlgErro.hidden = true;
  $("editorOk").textContent = rotuloOk;
  $("editorOk").disabled = false;
  $("editorOk").hidden = false;
  enviarEdicao = enviar;
  if (!dlg.open) dlg.showModal();
  dlgCampos.querySelector("input, select")?.focus();
}
$("editorCancelar").onclick = () => dlg.close();

$("editorForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!enviarEdicao) return;
  $("editorOk").disabled = true;
  try {
    const msg = await enviarEdicao(new FormData($("editorForm")));
    dlg.close();
    avisar(msg);
    await carregar(true);
  } catch (e) {
    dlgErro.textContent = e.message; dlgErro.hidden = false;
    $("editorOk").disabled = false;
  }
});

async function postar(url, campos) {
  const corpo = new URLSearchParams({ csrf: CSRF, ...campos });
  const r = await fetch(url, { method: "POST", credentials: "same-origin", body: corpo,
    headers: { Accept: "application/json" } });
  const j = await r.json().catch(() => null);
  if (r.status === 403 && !j) throw new Error("Sem permissão ou a sessão expirou. Recarregue a página.");
  if (!r.ok || !j || !j.ok) throw new Error((j && j.erro) || `Não foi possível salvar (erro ${r.status}).`);
  return j.msg;
}

const pos = (p) => ({ rua: p.rua, predio: p.predio, nivel: p.nivel });
const obsCampo = '<label for="f_obs">Observação (opcional)</label><input id="f_obs" name="obs" maxlength="300">';

detalhe.addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-acao]");
  if (!b || !selecionada) return;
  acao(b.dataset.acao, selecionada, +b.dataset.i);
});

// 27/11: janela "o que fazer" (botão Editar das listas). Item escolhido: as ações do item; posição (aba Controle):
// os itens dela, cada um com as ações, mais colocar produto e recontagem.
function abrirEscolha(p, i) {
  const it = Number.isInteger(i) && i >= 0 ? p.itens[i] : null;
  const botoesItem = (k) => `<button type="button" class="est-botao" data-acao="quantidade" data-i="${k}">Alterar a quantidade</button>
      <button type="button" class="est-botao" data-acao="mover" data-i="${k}">Mover para outra posição</button>
      <button type="button" class="est-botao" data-acao="tirar" data-i="${k}">Tirar desta posição</button>`;
  let corpo;
  if (it) {
    corpo = botoesItem(i);
  } else {
    corpo = p.itens.map((x, k) => `<p class="est-item-nome"><b>${esc(x.produto)}</b> · ${esc(x.sabor)} (${fmtN(x.qtde)})</p>${botoesItem(k)}`).join("")
      || '<p class="est-fraco">Posição vazia.</p>';
  }
  corpo += `<button type="button" class="est-botao" data-acao="colocar">Colocar outro produto nesta posição</button>`
    + (p.recontagem ? '<button type="button" class="est-botao" data-acao="resolver">Recontagem feita</button>'
                    : '<button type="button" class="est-botao" data-acao="recontar">Marcar a posição para recontar</button>');
  abrirEditor("O que você quer fazer?", it ? `${curto(p)} — ${it.produto} · ${it.sabor} (tem ${fmtN(it.qtde)})` : curto(p),
    `<div class="est-escolha">${corpo}</div>`, null);
  $("editorOk").hidden = true;
}
dlgCampos.addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-acao]");
  if (!b || !selecionada) return;
  ev.preventDefault();
  acao(b.dataset.acao, selecionada, +b.dataset.i);
});

function acao(nome, p, i) {
  const it = p.itens[i];
  const nomeItem = it ? `${it.produto} · ${it.sabor}` : "";
  switch (nome) {
    case "quantidade":
      abrirEditor("Alterar quantidade", `${curto(p)} — ${nomeItem}`,
        `<label for="f_q">Quantidade contada (hoje: ${fmtN(it.qtde)})</label>
         <input id="f_q" name="qtde" type="number" inputmode="numeric" min="0" step="1" required value="${it.qtde ?? ""}">${obsCampo}`,
        (f) => postar("/estoque/editar", { tipo: "quantidade", ...pos(p), chave: it.chave, qtde: f.get("qtde"), obs: f.get("obs") }));
      break;
    case "tirar":
      abrirEditor("Tirar da posição", `${curto(p)} — ${nomeItem} (${fmtN(it.qtde)})`,
        `<p>O item sai desta posição. A planilha não é alterada; fica registrado quem tirou.</p>${obsCampo}`,
        (f) => postar("/estoque/editar", { tipo: "tirar", ...pos(p), chave: it.chave, obs: f.get("obs") }), "Tirar");
      break;
    case "mover":
      abrirEditor("Mover para outra posição", `${curto(p)} — ${nomeItem}`,
        `<div class="est-trio"><div><label for="f_r">Rua</label><select id="f_r" name="d_rua">${opcoes(NR, p.rua)}</select></div>
         <div><label for="f_p">Prédio</label><select id="f_p" name="d_predio">${opcoes(NP, p.predio)}</select></div>
         <div><label for="f_n">Nível</label><select id="f_n" name="d_nivel">${opcoes(NN, p.nivel)}</select></div></div>
         <label for="f_q">Quantidade a mover (tem ${fmtN(it.qtde)})</label>
         <input id="f_q" name="qtde" type="number" inputmode="numeric" min="1" step="1" required value="${it.qtde ?? ""}">${obsCampo}`,
        (f) => postar("/estoque/editar", { tipo: "mover", ...pos(p), chave: it.chave, qtde: f.get("qtde"),
          d_rua: f.get("d_rua"), d_predio: f.get("d_predio"), d_nivel: f.get("d_nivel"), obs: f.get("obs") }), "Mover");
      break;
    case "colocar":
      abrirEditor("Colocar produto", `${curto(p)}`,
        `<label for="f_prod">Produto (digite para procurar no catálogo)</label>
         <input id="f_prod" name="produto" list="catalogo" required autocomplete="off" placeholder="nome, sabor ou ID">
         <datalist id="catalogo">${D.catalogo.map((c) => `<option value="${esc(c.id)} — ${esc(c.nome)}">${esc(c.marca)}</option>`).join("")}</datalist>
         <label for="f_q">Quantidade</label><input id="f_q" name="qtde" type="number" inputmode="numeric" min="1" step="1" required>
         <div class="est-trio"><div><label for="f_l">Lote</label><input id="f_l" name="lote" maxlength="40"></div>
         <div class="est-span2"><label for="f_v">Validade (mês)</label><input id="f_v" name="validade" type="month"></div></div>${obsCampo}`,
        (f) => {
          const id = String(f.get("produto") || "").split(" — ")[0].trim();
          const mes = f.get("validade");
          return postar("/estoque/editar", { tipo: "colocar", ...pos(p), id_produto: id, qtde: f.get("qtde"),
            lote: f.get("lote") || "", validade: mes ? `${mes}-01` : "", obs: f.get("obs") });
        }, "Colocar");
      break;
    case "recontar":
      abrirEditor("Marcar para recontar", `${curto(p)}`,
        `<label for="f_m">Motivo</label><input id="f_m" name="motivo" maxlength="200" placeholder="ex.: quantidade não bate com o sistema">`,
        (f) => postar("/estoque/recontagem", { acao: "marcar", ...pos(p), motivo: f.get("motivo") }), "Marcar");
      break;
    case "resolver":
      abrirEditor("Recontagem feita", `${curto(p)}`,
        `<p>Se a quantidade mudou, ajuste com o botão Quantidade de cada item.</p>
         <label for="f_res">Resultado</label><input id="f_res" name="resultado" maxlength="200" placeholder="ex.: conferido, estava certo">`,
        (f) => postar("/estoque/recontagem", { acao: "resolver", id: p.recontagem.id, resultado: f.get("resultado") }), "Concluir");
      break;
  }
}

$("encerrar")?.addEventListener("click", () => {
  abrirEditor("Encerrar as edições", `${D.ajustes_abertos} edições abertas`,
    `<p>Use só depois de atualizar a planilha com o Excel baixado aqui. As edições ficam no histórico,
      mas deixam de ser aplicadas por cima da planilha.</p>`,
    () => postar("/estoque/encerrar", {}), "Encerrar");
});

let toastTimer = null;
function avisar(msg) {
  const t = $("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4000);
}

// ------------------------------------------------------------------ eventos
document.querySelectorAll(".est-abas button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".est-abas button").forEach((x) => x.classList.toggle("ativa", x === b));
  modo = b.dataset.modo;
  document.querySelectorAll("[data-ctl]").forEach((el) => { el.hidden = el.dataset.ctl !== modo; });
  aplicar();
}));
$("busca").addEventListener("input", (e) => { termo = e.target.value.trim(); aplicar(); });
$("dias").addEventListener("change", (e) => { limiteDias = +e.target.value; aplicar(); });
$("semVal").addEventListener("change", (e) => { mostrarSemVal = e.target.checked; aplicar(); });
$("vGeral").addEventListener("click", visaoGeral);
$("vTopo").addEventListener("click", () => focar(centro, 60, new THREE.Vector3(0, 1, 0.02)));
$("recarregar").addEventListener("click", () => carregar(true).then(() => avisar("Mapa atualizado.")).catch((e) => avisar(e.message)));
resCorpo.addEventListener("click", (e) => {
  const li = e.target.closest("li[data-k]");
  if (li && e.target.closest("button[data-editar]")) {
    const p = posicoes.get(li.dataset.k);
    if (!p) return;
    selecionar(p, true);
    return abrirEscolha(p, li.dataset.item ? p.itens.findIndex((x) => String(x.chave) === li.dataset.item) : undefined);
  }
  if (li) return selecionar(posicoes.get(li.dataset.k), true);
  const bar = e.target.closest(".est-barra");
  if (bar) { const r = +bar.dataset.rua; focar(new THREE.Vector3(xRua(r), NN * ALT / 2, 0), 30, new THREE.Vector3(1.4, 0.7, 0.35)); }
});

// Card do mouse (26/11): endereço, cada produto com quantidade, lote e validade, e os avisos da posição.
// No modo Buscar, o que bate com a busca vem destacado; no modo Validade, mostra os dias que faltam.
function cardDaPosicao(p) {
  const total = p.itens.reduce((s, it) => s + (it.qtde || 0), 0);
  const linhas = p.itens.slice(0, 6).map((it) => {
    const destaque = modo === "busca" && termo && casa(it) ? " achou" : "";
    let val = it.validade ? `val. ${fmtData(it.validade)}` : "sem validade";
    if (modo === "validade" && it.validade) {
      const d = diasPara(it.validade);
      val = d < 0 ? `<em class="venc">venceu há ${-d} dias</em>` : `vence em ${d} dias`;
    }
    return `<div class="est-card-item${destaque}"><span class="nome">${esc(it.produto)}</span>
      <span class="q">${fmtN(it.qtde)}</span>
      <span class="det">${[esc(it.sabor), it.lote ? "lote " + esc(it.lote) : "", val].filter(Boolean).join(" · ")}</span></div>`;
  }).join("");
  const mais = p.itens.length > 6 ? `<div class="est-card-mais">+ ${p.itens.length - 6} produto(s): clique para ver tudo</div>` : "";
  const avisos = [p.recontagem ? '<span class="tag roxo">recontar</span>' : "",
                  p.conferir ? '<span class="tag ambar">conferir</span>' : "",
                  p.editada ? '<span class="tag ciano">editada no portal</span>' : ""].join("");
  return `<div class="est-card-cab"><b>${curto(p)}</b><span>CD ${p.rua}${p.predio}${p.nivel}</span></div>
    ${p.itens.length ? linhas + mais : '<div class="est-card-vazia">Posição vazia</div>'}
    ${avisos ? `<div class="est-card-tags">${avisos}</div>` : ""}
    <div class="est-card-rodape">${p.itens.length > 1 ? `${p.itens.length} produtos · ${fmtN(total)} unidades · ` : ""}clique para abrir</div>`;
}

function eventosDaCena() {
  const ray = new THREE.Raycaster(), mouse = new THREE.Vector2(), dica = $("dica");
  const sob = (ev) => {
    const rc = renderer.domElement.getBoundingClientRect();
    mouse.set(((ev.clientX - rc.left) / rc.width) * 2 - 1, -((ev.clientY - rc.top) / rc.height) * 2 + 1);
    ray.setFromCamera(mouse, camera);
    const hit = ray.intersectObject(alvos)[0];     // mira invisível: acha a posição mesmo com o bloco pequeno
    return hit ? lista[hit.instanceId] : null;
  };
  let ultimo = null;
  const esconder = () => {
    dica.hidden = true; hoverCaixa.visible = false; renderer.domElement.style.cursor = ""; ultimo = null;
  };
  renderer.domElement.addEventListener("pointerleave", esconder);
  renderer.domElement.addEventListener("pointermove", (ev) => {
    if (ev.pointerType !== "mouse" || ev.buttons) { if (ev.buttons) esconder(); return; }   // arrastando: sem card
    const p = sob(ev);
    if (!p) return esconder();
    renderer.domElement.style.cursor = "pointer";
    hoverCaixa.position.set(xRua(p.rua), yNiv(p.nivel), zPred(p.predio));
    hoverCaixa.visible = p !== selecionada;
    if (p !== ultimo) { dica.innerHTML = cardDaPosicao(p); ultimo = p; }
    dica.hidden = false;
    // card ao lado do mouse, sem sair da área do mapa
    const rc = cenaEl.getBoundingClientRect();
    let x = ev.clientX - rc.left + 16, y = ev.clientY - rc.top + 16;
    if (x + dica.offsetWidth > rc.width - 8) x = ev.clientX - rc.left - dica.offsetWidth - 16;
    if (y + dica.offsetHeight > rc.height - 8) y = Math.max(8, rc.height - dica.offsetHeight - 8);
    dica.style.left = Math.max(8, x) + "px"; dica.style.top = y + "px";
  });
  let inicio = null;
  renderer.domElement.addEventListener("pointerdown", (ev) => { inicio = [ev.clientX, ev.clientY]; });
  renderer.domElement.addEventListener("pointerup", (ev) => {
    if (!inicio || Math.hypot(ev.clientX - inicio[0], ev.clientY - inicio[1]) > 6) return;  // foi arraste
    const p = sob(ev);
    // 27/11: clique fora dos blocos, ou de novo no bloco já escolhido, tira a seleção
    if (!p || p === selecionada) { limparSelecao(); if (p) { hoverCaixa.position.set(xRua(p.rua), yNiv(p.nivel), zPred(p.predio)); hoverCaixa.visible = true; } return; }
    selecionar(p); hoverCaixa.visible = false;
  });
}

// ------------------------------------------------------------------ início
(async () => {
  try {
    await carregar(false);
    montarCena();
    pintar();
    $("carregando").remove();
  } catch (e) {
    $("carregando").textContent = "Não foi possível abrir o mapa: " + e.message;
  }
})();
