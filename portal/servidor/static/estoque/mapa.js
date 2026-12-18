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
let ruaFiltro = 0;            // 30/11 (usuário): 0 = todas; 1..6 = só essa rua no mapa e nas listas
const visivel = (p) => !ruaFiltro || p.rua === ruaFiltro;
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
  // 26/11: marcador da posição escolhida no azul-marinho e ciano do portal (aparece no tema claro e no escuro)
  COR.marcador = new THREE.Color("#0B7383");
  COR.hover = cor("--texto");
  COR.chapa = getComputedStyle(raiz).getPropertyValue("--chapa").trim() || "#12223A";
  COR.textoForte = getComputedStyle(raiz).getPropertyValue("--texto").trim() || "#F4F7FA";
}

// ------------------------------------------------------------------ cena 3D
const cenaEl = $("cena");
let renderer, scene, camera, controls, blocos;
let alvos, selCaixa, selPino, selRotulo, hoverCaixa;   // 26/11: mira do mouse e marcadores
let estrutura = null;          // 30/11: estantes e placas por rua, para esconder as outras ruas no filtro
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
  // 30/11 (usuário): com uma rua escolhida, as estantes das outras ruas atrapalham (linhas cinza na frente). Guarda as
  // posições originais de cada peça (uma faixa de índices por rua) para esconder/mostrar sem refazer a cena.
  estrutura = { partes: [[montante, (NP + 1) * 2], [travessa, NN * 2], [chao, 1]], rotulosRua: {}, rotulosPredio: [] };
  estrutura.originais = estrutura.partes.map(([malha]) => malha.instanceMatrix.array.slice());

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

  // Posição escolhida: contorno + pino azul-marinho e ciano com o endereço, desenhados POR CIMA de tudo (depthTest false),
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
    estrutura.rotulosRua[r] = s;
  }
  for (const p of [1, 8, 16, 24, 32]) {
    for (const x of [xRua(1) - 2.1, xRua(NR) + 2.1]) {
      const s = rotulo(`P${p}`, COR.texto); s.scale.set(1.5, 0.56, 1); s.position.set(x, -0.2, zPred(p)); scene.add(s);
      estrutura.rotulosPredio.push({ s, xOriginal: x, lado: x < 0 ? -1 : 1 });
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

// Marca a posição escolhida: contorno no bloco e pino azul-marinho e ciano saindo do alto da prateleira, com o endereço.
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
// vizinha (a de antes ficava baixa demais e entrava no corredor). O pino azul-marinho e ciano mostra onde está.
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

// 30/11 (usuário): a logística procura pelo CÓDIGO do produto (ID), não pela descrição
function casa(it) {
  return norm(it.id_produto).includes(norm(termo));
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
    if (!visivel(p) && !sel) {          // rua fora do filtro: some do mapa
      tmp.position.set(xRua(p.rua), -50, zPred(p.predio)); tmp.scale.set(0.001, 0.001, 0.001); tmp.updateMatrix();
      blocos.setMatrixAt(i, tmp.matrix); blocos.setColorAt(i, c);
      return;
    }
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
  selecionada = manterSelecao && anterior ? posicoes.get(anterior) : null;

  $("origem").textContent = `${D.planilha} · planilha de ${new Date(D.planilha_modificada_em).toLocaleString("pt-BR")}`
    + (D.ajustes_abertos ? ` · ${D.ajustes_abertos} edições no portal` : "");
  const ocupadas = lista.filter((p) => p.itens.length).length;
  $("kOcup").textContent = ocupadas;
  $("kVaz").textContent = lista.length - ocupadas;
  $("kMist").textContent = lista.filter((p) => p.itens.length > 1).length;
  $("kRec").textContent = D.recontagens.length;
  $("codigos").innerHTML = [...new Map(D.itens.filter((i) => i.id_produto).map((i) => [i.id_produto, i.produto])).entries()]
    .sort().map(([c, n]) => `<option value="${esc(c)}">${esc(n)}</option>`).join("");
  $("sugestoes").innerHTML = $("codigos").innerHTML;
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
  if (modo === "busca" && termo) for (const p of lista) if (visivel(p) && p.itens.some(casa)) realce.add(p);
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
const botaoEditar = (p) => (PODE_EDITAR && p.nivel !== 1 ? '<button type="button" class="est-botao est-peq est-editar" data-editar="1">Editar</button>' : "");
const linhaItem = (p, it, extra = "") => `<li data-k="${chave(p.rua, p.predio, p.nivel)}" data-item="${esc(it.chave)}"><div class="est-linha"><div><span class="est-end">${curto(p)}</span>
  ${extra}<br>${esc(it.produto)}<div class="est-det">${esc(it.id_produto)} · ${esc(it.sabor)} · ${esc(it.marca)} · qtde ${fmtN(it.qtde)}</div></div>${botaoEditar(p)}</div></li>`;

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
    for (const p of lista.filter(visivel)) for (const it of p.itens) {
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
    const rec = lista.filter((p) => visivel(p) && p.recontagem), conf = lista.filter((p) => visivel(p) && p.conferir);
    resTitulo.textContent = `${rec.length} para recontar · ${conf.length} para conferir · ${D.ajustes_abertos} edições abertas`;
    resCorpo.innerHTML =
      `<p class="est-sub2">Recontar</p><ul class="est-lista">${rec.map((p) => `<li data-k="${chave(p.rua, p.predio, p.nivel)}"><div class="est-linha"><div>
        <span class="est-end">${curto(p)}</span> <span class="est-det">${esc(p.recontagem.marcado_por)} · ${fmtData(p.recontagem.marcado_em.slice(0, 10))}</span>
        <br>${esc(p.recontagem.motivo || "(sem motivo)")}</div>${botaoEditar(p)}</div></li>`).join("") || '<li class="est-fraco">Nada marcado.</li>'}</ul>`
      + (conf.length ? `<p class="est-sub2">Conferir com a planilha</p><ul class="est-lista">${conf.map((p) => `<li data-k="${chave(p.rua, p.predio, p.nivel)}"><div class="est-linha"><div>
        <span class="est-end">${curto(p)}</span><br><span class="est-det">${esc(p.conferir)}</span></div>${botaoEditar(p)}</div></li>`).join("")}</ul>` : "")
      + `<p class="est-sub2">Últimas edições no portal</p><ul class="est-lista">${D.ajustes.slice(0, 60).map((a) => `<li data-k="${chave(a.rua, a.predio, a.nivel)}">
        <span class="est-end">R${a.rua} · P${a.predio} · N${a.nivel}</span> <span class="est-det">${esc(a.usuario)} · ${a.quando.slice(8, 10)}/${a.quando.slice(5, 7)} ${a.quando.slice(11, 16)}</span>
        <br>${esc(NOME_TIPO[a.tipo] || a.tipo)}: ${esc(a.produto)} ${esc(a.sabor)} <span class="est-det">(${fmtN(a.qtde_antes ?? 0)} → ${fmtN(a.qtde_depois ?? 0)})${a.caixas ? ` · ${fmtN(a.caixas)} cx × ${fmtN(a.unid_caixa)}` : ""}</span></li>`).join("")
        || '<li class="est-fraco">Nenhuma edição aberta.</li>'}</ul>`;
  }
  alturasDasBarras();
}
const NOME_TIPO = { quantidade: "Quantidade", tirar: "Tirou", sair: "Saiu", colocar: "Colocou", mover_saida: "Saiu (mover)", mover_entrada: "Entrou (mover)" };

// ------------------------------------------------------------------ detalhe da posição
const detalhe = $("detalhe");
const DETALHE_VAZIO = detalhe.innerHTML;     // texto de "nenhuma posição escolhida" (volta ao tirar a seleção)
// 30/11 (usuário): o nível 1 é a saída do picking; gira o tempo todo e não é editado (nem como destino)
const PICKING = 1;
const editavel = (p) => PODE_EDITAR && p.nivel !== PICKING;
const origensDe = (p, i) => (Number.isInteger(i) && i >= 0 ? [[p, i]] : p.itens.map((_, k) => [p, k]));

function mostrarDetalhe(p) {
  const pode = editavel(p);
  detalhe.innerHTML = `<h2 class="est-det-cab">Posição selecionada
      <button type="button" class="est-botao est-peq" data-limpar="1" title="Tirar a seleção (ou tecla Esc, ou clique fora dos blocos)">✕ Tirar seleção</button></h2>
    <div class="est-pos">Rua ${p.rua} · Prédio ${p.predio} · Nível ${p.nivel}</div>
    <p class="est-fraco">código CD ${p.rua}${p.predio}${p.nivel} · ${p.itens.length} produto(s)${p.editada ? " · editada no portal" : ""}</p>
    ${p.nivel === PICKING ? '<p class="est-picking">Nível 1 = picking (saída). Não é editado no mapa.</p>' : ""}
    ${p.itens.map((it, i) => `<div class="est-item" data-i="${i}"><div class="est-item-top"><div>${esc(it.produto)}
        <div class="est-det"><b>${esc(it.id_produto)}</b> · ${esc(it.sabor)} · ${esc(it.marca)}${it.lote ? " · lote " + esc(it.lote) : ""} · val. ${fmtData(it.validade)}</div></div>
        <div class="est-item-q"><span>Quantidade atual</span><b>${fmtN(it.qtde)}</b><small>unidades</small></div></div>
      ${pode ? `<div class="est-item-botoes">
        <button type="button" class="est-botao est-peq" data-acao="mover" data-i="${i}">Mover</button>
        <button type="button" class="est-botao est-peq" data-acao="sair" data-i="${i}">Sair</button>
        <button type="button" class="est-botao est-peq" data-acao="quantidade" data-i="${i}">Corrigir quantidade</button></div>` : ""}
      </div>`).join("") || '<p class="est-fraco">Posição vazia.</p>'}
    ${p.recontagem ? `<div class="est-recontar"><b>Recontar</b> — ${esc(p.recontagem.motivo || "sem motivo")}
        <div class="est-det">marcado por ${esc(p.recontagem.marcado_por)} em ${fmtData(p.recontagem.marcado_em.slice(0, 10))}</div>
        ${pode ? '<div class="est-pos-botoes"><button type="button" class="est-botao est-peq" data-acao="resolver">Recontado</button></div>' : ""}</div>` : ""}
    ${p.conferir ? `<div class="est-conferir"><b>Conferir</b> — ${esc(p.conferir)}</div>` : ""}
    ${pode ? `<div class="est-pos-botoes">
      <button type="button" class="est-botao est-peq" data-acao="subir">Subir produto para cá</button>
      ${p.recontagem ? "" : '<button type="button" class="est-botao est-peq" data-acao="recontar">Marcar para recontar</button>'}</div>` : ""}`;
}

// 27/11 (logística) e 30/11: abrir pelo código do produto (QR da etiqueta ou digitado) ou pela posição (QR da
// prateleira). Abre a janela com Mover, Subir e Sair; o formulário pergunta só o que falta.
function mudarModo(m) {
  document.querySelector(`.est-abas button[data-modo="${m}"]`)?.click();
}
function abrirPorCodigo(cod) {
  cod = String(cod || "").trim();
  const c = norm(cod);
  if (!c) return;
  const achados = [];
  for (const p of lista) p.itens.forEach((it, i) => { if (norm(it.id_produto).trim() === c) achados.push([p, i]); });
  mudarModo("busca");
  $("busca").value = cod; termo = cod; aplicar();
  if (achados.length === 1) selecionar(achados[0][0], true);
  if (!PODE_EDITAR) {
    if (!achados.length) avisar(`O código ${cod} não está em nenhuma posição do estoque.`);
    return;
  }
  abrirAcoes({ codigo: cod.toUpperCase(), origens: achados.filter(([p]) => p.nivel !== PICKING),
               noPicking: achados.filter(([p]) => p.nivel === PICKING).length });
}
function abrirPorPosicao(txt) {
  const [r, pr, n] = String(txt).split("-").map(Number);
  const p = posicoes.get(chave(r, pr, n));
  if (!p) { avisar(`Posição ${txt} não existe no mapa.`); return; }
  selecionar(p, true);
  if (p.nivel === PICKING) { avisar("Nível 1 é o picking (saída): não é editado no mapa."); return; }
  if (PODE_EDITAR) abrirAcoes({ pos: p, origens: origensDe(p) });
}
const irCodigo = () => abrirPorCodigo($("irCodigo").value);
$("irCodigoAbrir")?.addEventListener("click", irCodigo);
$("irCodigo")?.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); irCodigo(); } });

// 27/11 (logística): botão "Ler QR" com a câmera dentro da própria página. Usa o leitor do navegador
// (BarcodeDetector: Chrome/Android). Lê a etiqueta de produto (?codigo=) ou de prateleira (?pos=) e abre na hora.
const camDlg = $("camera"), camVideo = $("cameraVideo"), camMsg = $("cameraMsg");
let camStream = null, camLaco = null;
function pararCamera() {
  clearTimeout(camLaco); camLaco = null;
  camStream?.getTracks().forEach((t) => t.stop()); camStream = null;
  camVideo.srcObject = null;
  if (camDlg.open) camDlg.close();
}
function lerConteudoQR(txt) {
  let codigo = null, posTxt = null;
  try {
    const u = new URL(txt);
    codigo = u.searchParams.get("codigo"); posTxt = u.searchParams.get("pos");
  } catch {
    if (/^\d+-\d+-\d+$/.test(txt.trim())) posTxt = txt.trim(); else codigo = txt.trim();
  }
  if (posTxt) abrirPorPosicao(posTxt); else if (codigo) abrirPorCodigo(codigo);
  else avisar("Esse QR não é de uma etiqueta do estoque.");
}
async function abrirCamera() {
  if (!("BarcodeDetector" in window)) {
    avisar("Este navegador não lê QR dentro da página. Use a câmera do celular (o QR abre o portal) ou o Chrome no Android.");
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    avisar("A câmera não está liberada nesta conexão. Instale o certificado do portal no celular ou use a câmera do celular.");
    return;
  }
  let detector;
  try { detector = new BarcodeDetector({ formats: ["qr_code"] }); } catch { avisar("O leitor de QR do navegador não está disponível."); return; }
  camMsg.textContent = "Abrindo a câmera…";
  camDlg.showModal();
  try {
    camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
  } catch (e) {
    camMsg.textContent = e.name === "NotAllowedError"
      ? "A câmera foi bloqueada. Toque no cadeado da barra de endereço e permita a câmera para este site."
      : "Não foi possível abrir a câmera: " + e.message;
    return;
  }
  camVideo.srcObject = camStream;
  await camVideo.play().catch(() => {});
  camMsg.textContent = "Procurando o QR…";
  const procurar = async () => {
    if (!camStream) return;
    try {
      const achados = await detector.detect(camVideo);
      if (achados.length) {
        const txt = achados[0].rawValue;
        pararCamera();
        if (navigator.vibrate) navigator.vibrate(80);
        lerConteudoQR(txt);
        return;
      }
    } catch { /* quadro ainda sem imagem */ }
    camLaco = setTimeout(procurar, 200);
  };
  procurar();
}
document.querySelectorAll("[data-lerqr]").forEach((b) => b.addEventListener("click", abrirCamera));
$("cameraFechar").addEventListener("click", pararCamera);
camDlg.addEventListener("close", pararCamera);
camDlg.addEventListener("cancel", pararCamera);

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

// 17/12: cada formulário aberto ganha um código de envio. O servidor não lança duas vezes o mesmo código (clique
// duplo, ou nova tentativa depois de a internet cair quando o primeiro envio já tinha chegado).
const novoEnvio = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID()
  : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`);
let envioAtual = "", enviando = false;
let destaqueDepois = null;      // item a destacar no mapa depois de salvar: { k: posição, id: produto, lote }

function abrirEditor(titulo, sub, campos, enviar, rotuloOk = "Salvar") {
  envioAtual = novoEnvio();
  validarAtual = null;
  destaqueDepois = null;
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
  if (!enviarEdicao || enviando) return;               // 2º clique enquanto o 1º ainda está indo: ignora
  if (validarAtual && !validarAtual()) return;
  enviando = true;
  $("editorOk").disabled = true;
  const rotulo = $("editorOk").textContent;
  $("editorOk").textContent = "Salvando…";
  try {
    const msg = await enviarEdicao(new FormData($("editorForm")));
    dlg.close();
    const alvo = destaqueDepois;
    await carregar(true);
    avisar(destacarAlterado(alvo) ?? msg);
  } catch (e) {
    // nada mudou no mapa: o saldo de antes continua; o formulário fica aberto com o que foi digitado
    dlgErro.textContent = "⚠ Não foi possível confirmar: " + e.message; dlgErro.hidden = false;
    $("editorOk").textContent = rotulo;
    $("editorOk").disabled = false;
  } finally {
    enviando = false;
    if (!dlg.open) $("editorOk").textContent = rotulo;
  }
});

// 17/12: depois de salvar, abre a posição alterada e pisca o item com a quantidade nova
function destacarAlterado(alvo) {
  if (!alvo) return null;
  const p = posicoes.get(alvo.k);
  if (!p) return null;
  selecionar(p, true);
  const i = p.itens.findIndex((it) => norm(it.id_produto).trim() === norm(alvo.id).trim() && mesmoLote(it.lote, alvo.lote));
  const el = detalhe.querySelector(`.est-item[data-i="${i}"]`);
  if (el) {
    el.classList.add("est-alterado");
    el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    setTimeout(() => el.classList.remove("est-alterado"), 4000);
  }
  return i >= 0 ? `✔ Salvo. ${curto(p)}: quantidade atual ${qtdeDe(p.itens[i].qtde)}.` : `✔ Salvo. ${curto(p)}: o produto saiu da posição.`;
}

async function postar(url, campos) {
  const corpo = new URLSearchParams({ csrf: CSRF, envio: envioAtual, ...campos });
  let r;
  try {
    r = await fetch(url, { method: "POST", credentials: "same-origin", body: corpo, headers: { Accept: "application/json" } });
  } catch {
    // sem resposta: pode ter chegado ou não. Tentar de novo é seguro (o mesmo envio não lança duas vezes)
    throw new Error("sem conexão com o portal. Confira o Wi-Fi e toque em Confirmar de novo; se já tinha chegado, não lança outra vez.");
  }
  const j = await r.json().catch(() => null);
  if (r.status === 403 && !j) throw new Error("Sem permissão ou a sessão expirou. Recarregue a página.");
  if (!r.ok || !j || !j.ok) throw new Error((j && j.erro) || `o servidor respondeu com erro ${r.status}.`);
  return j.msg;
}

const pos = (p) => ({ rua: p.rua, predio: p.predio, nivel: p.nivel });
const obsCampo = '<label for="f_obs">Observação (opcional)</label><input id="f_obs" name="obs" maxlength="300">';
// destino: rua, prédio e nível de 2 a 5 (o nível 1 é picking)
const opcoesNivel = (sel) => Array.from({ length: NN - 1 }, (_, i) => i + 2)
  .map((n) => `<option${n === sel ? " selected" : ""}>${n}</option>`).join("");
const camposDestino = (p) => `<div class="est-trio">
   <div><label for="f_r">Rua</label><select id="f_r" name="d_rua">${opcoes(NR, p?.rua || 1)}</select></div>
   <div><label for="f_p">Prédio</label><select id="f_p" name="d_predio">${opcoes(NP, p?.predio || 1)}</select></div>
   <div><label for="f_n">Nível</label><select id="f_n" name="d_nivel">${opcoesNivel(p?.nivel || 2)}</select></div></div>`;

detalhe.addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-acao]");
  if (!b || !selecionada) return;
  const i = b.dataset.i === undefined ? undefined : +b.dataset.i;
  const ctx = { pos: selecionada, origens: origensDe(selecionada, i) };
  if (b.dataset.acao === "subir" || b.dataset.acao === "recontar" || b.dataset.acao === "resolver") ctx.origens = [];
  acao(b.dataset.acao, ctx);
});

// 30/11 (usuário): depois do QR (ou do botão Editar das listas), três ações grandes: Mover, Subir e Sair.
// ctx = { codigo?, pos?, origens: [[posição, índice do item], ...] } (de onde o produto pode sair)
let ctxAtual = null;
function abrirAcoes(ctx) {
  ctxAtual = ctx;
  const tem = ctx.origens.length > 0;
  const it0 = tem ? ctx.origens[0][0].itens[ctx.origens[0][1]] : null;
  let sub;
  if (ctx.codigo) {
    sub = tem ? `${ctx.codigo} — ${it0.produto} · em ${ctx.origens.length} posição(ões) do nível 2 ao 5`
              : `${ctx.codigo} — não está em nenhuma posição do nível 2 ao 5${ctx.noPicking ? " (só no picking)" : ""}`;
  } else {
    sub = `${curto(ctx.pos)}${ctx.origens.length === 1 ? ` — ${it0.produto} · ${it0.sabor} (tem ${fmtN(it0.qtde)})` : ` — ${ctx.pos.itens.length} produto(s)`}`;
  }
  const extra = [];
  if (tem) extra.push('<button type="button" class="est-botao est-peq" data-acao="quantidade">Corrigir quantidade</button>');
  if (ctx.pos && !ctx.codigo) extra.push(ctx.pos.recontagem
    ? '<button type="button" class="est-botao est-peq" data-acao="resolver">Recontagem feita</button>'
    : '<button type="button" class="est-botao est-peq" data-acao="recontar">Marcar para recontar</button>');
  abrirEditor("O que você quer fazer?", sub,
    `<div class="est-tres">
       <button type="button" class="est-botao est-grande" data-acao="mover"${tem ? "" : " disabled"}><b>Mover</b><span>para outra posição</span></button>
       <button type="button" class="est-botao est-grande" data-acao="subir"><b>Subir</b><span>guardar na prateleira</span></button>
       <button type="button" class="est-botao est-grande" data-acao="sair"${tem ? "" : " disabled"}><b>Sair</b><span>tirar da prateleira</span></button>
     </div>${extra.length ? `<div class="est-outras">${extra.join("")}</div>` : ""}`, null);
  $("editorOk").hidden = true;
}
dlgCampos.addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-acao]");
  if (!b || !ctxAtual) return;
  ev.preventDefault();
  acao(b.dataset.acao, ctxAtual);
});

// "De qual posição": uma só vira texto; várias viram lista (com quantidade, lote e validade)
function campoOrigem(ctx) {
  // com o código do QR o produto já é conhecido: a lista mostra só onde está e quanto tem
  const rot = ([p, i]) => { const it = p.itens[i]; return `${curto(p)}${ctx.codigo ? "" : ` · ${it.id_produto} · ${it.produto} · ${it.sabor}`} · tem ${fmtN(it.qtde)}`
    + `${it.lote ? " · lote " + it.lote : ""}${it.validade ? " · val. " + fmtData(it.validade) : ""}`; };
  if (ctx.origens.length === 1) return `<p class="est-origem">De: <b>${esc(rot(ctx.origens[0]))}</b></p><input type="hidden" name="origem" value="0">`;
  return `<label for="f_o">De qual posição</label><select id="f_o" name="origem" required>
    ${ctx.origens.map((o, k) => `<option value="${k}">${esc(rot(o))}</option>`).join("")}</select>`;
}
const origemDe = (ctx, f) => ctx.origens[+(f.get("origem") || 0)] || ctx.origens[0];

// ------------------------------------------------------------------ 17/12: saldo à vista e prévia
// Quem lança no dia a dia não deve fazer conta de cabeça: a tela mostra a quantidade atual em destaque e, enquanto a
// pessoa digita, o que vai ficar depois de salvar. O saldo é sempre em UNIDADES.
const inteiroPositivo = (v) => (/^\d{1,7}$/.test(String(v ?? "").trim()) && +v > 0 ? +v : null);
const inteiroOuZero = (v) => (/^\d{1,7}$/.test(String(v ?? "").trim()) ? +v : null);
const qtdeDe = (n) => `${fmtN(n)} ${n === 1 ? "unidade" : "unidades"}`;
const caixaSaldo = (rotulo = "Quantidade atual") =>
  `<div class="est-saldo" aria-live="polite"><span>${rotulo}</span><b id="f_atual">–</b><small>unidades</small></div>`;
const erroCampo = (id) => `<span class="est-campo-erro" id="${id}" role="alert"></span>`;
function mostrarErro(id, txt) { const el = $(id); if (el) { el.textContent = txt ? "⚠ " + txt : ""; el.hidden = !txt; } }
const campoValor = (nome) => dlgCampos.querySelector(`[name="${nome}"]`)?.value ?? "";
// item igual (mesmo produto e lote) numa posição: é nele que a entrada soma
const mesmoLote = (a, b) => norm(a || "").trim() === norm(b || "").trim();
function itemNaPosicao(p, idProduto, lote) {
  if (!p) return null;
  return p.itens.find((it) => norm(it.id_produto).trim() === norm(idProduto).trim() && mesmoLote(it.lote, lote)) || null;
}
const destinoDoFormulario = () => posicoes.get(chave(+campoValor("d_rua"), +campoValor("d_predio"), +campoValor("d_nivel")));

// cada formulário: valida enquanto a pessoa digita e só libera "Confirmar" quando está tudo certo
let validarAtual = null;
dlgCampos.addEventListener("input", () => validarAtual?.());
dlgCampos.addEventListener("change", () => validarAtual?.());
function ligarValidacao(fn) {
  validarAtual = () => { const ok = fn(); $("editorOk").disabled = !ok || enviando; return ok; };
  validarAtual();
}

function acao(nome, ctx) {
  ctxAtual = ctx;
  validarAtual = null;
  const titulo = ctx.codigo ? `${ctx.codigo}` : curto(ctx.pos);
  switch (nome) {
    case "mover":
      abrirEditor("Mover", titulo, `${campoOrigem(ctx)}${caixaSaldo()}
         <p class="est-sub2">Para</p>${camposDestino(null)}
         <label for="f_q">Quantas unidades mover</label>
         <input id="f_q" name="qtde" type="number" inputmode="numeric" min="1" step="1" required>${erroCampo("e_q")}
         <p class="est-previa" id="f_previa"></p>${obsCampo}`,
        (f) => {
          const [p, i] = origemDe(ctx, f); const it = p.itens[i];
          destaqueDepois = { k: chave(+f.get("d_rua"), +f.get("d_predio"), +f.get("d_nivel")), id: it.id_produto, lote: it.lote };
          return postar("/estoque/editar", { tipo: "mover", ...pos(p), chave: it.chave, qtde: f.get("qtde"),
            d_rua: f.get("d_rua"), d_predio: f.get("d_predio"), d_nivel: f.get("d_nivel"), obs: f.get("obs") });
        }, "Confirmar movimentação");
      {
        let origemAnterior = null;
        ligarValidacao(() => {
          const [p, i] = origemDe(ctx, new FormData($("editorForm"))); const it = p.itens[i];
          $("f_atual").textContent = fmtN(it.qtde);
          const campo = $("f_q");
          if (origemAnterior !== it) { campo.value = it.qtde ?? ""; origemAnterior = it; }   // começa com tudo
          const q = inteiroPositivo(campo.value);
          const dest = destinoDoFormulario();
          let erro = "";
          if (q === null) erro = "Digite quantas unidades vão mudar de lugar (número inteiro maior que zero).";
          else if (it.qtde != null && q > it.qtde) erro = `Só há ${qtdeDe(it.qtde)} nesta posição.`;
          else if (dest === p) erro = "O destino é a mesma posição de origem.";
          mostrarErro("e_q", erro);
          if (erro) { $("f_previa").innerHTML = ""; return false; }
          const noDestino = itemNaPosicao(dest, it.id_produto, it.lote)?.qtde || 0;
          $("f_previa").innerHTML = `Fica em ${curto(p)}: <b>${qtdeDe((it.qtde || 0) - q)}</b><br>
            Em ${dest ? curto(dest) : "destino"}: ${fmtN(noDestino)} → <b>${qtdeDe(noDestino + q)}</b>`;
          return true;
        });
      }
      break;
    case "sair":
      abrirEditor("Sair", titulo, `${campoOrigem(ctx)}${caixaSaldo()}
         <label for="f_q">Quantas unidades saem</label>
         <input id="f_q" name="qtde" type="number" inputmode="numeric" min="1" step="1" required>${erroCampo("e_q")}
         <p class="est-previa" id="f_previa"></p>${obsCampo}`,
        (f) => {
          const [p, i] = origemDe(ctx, f); const it = p.itens[i];
          destaqueDepois = { k: chave(p.rua, p.predio, p.nivel), id: it.id_produto, lote: it.lote };
          return postar("/estoque/editar", { tipo: "sair", ...pos(p), chave: it.chave, qtde: f.get("qtde"), obs: f.get("obs") });
        }, "Confirmar saída");
      ligarValidacao(() => {
        const [p, i] = origemDe(ctx, new FormData($("editorForm"))); const it = p.itens[i];
        $("f_atual").textContent = fmtN(it.qtde);
        const q = inteiroPositivo($("f_q").value);
        let erro = "";
        if (q === null) erro = $("f_q").value ? "Use um número inteiro maior que zero." : "";
        else if (it.qtde != null && q > it.qtde) erro = `Só há ${qtdeDe(it.qtde)} nesta posição.`;
        mostrarErro("e_q", erro);
        if (q === null || erro) { $("f_previa").innerHTML = ""; return false; }
        const fica = (it.qtde || 0) - q;
        $("f_previa").innerHTML = `Saldo atual: <b>${qtdeDe(it.qtde)}</b><span class="seta">→ Saldo após a saída: <b>${qtdeDe(fica)}</b></span>`
          + (fica === 0 ? "<br>O produto deixa esta posição." : "");
        return true;
      });
      break;
    case "subir": {
      // produto: o do QR (código) ou escolhido no catálogo; posição: a do QR da prateleira ou escolhida aqui
      const codigos = new Map();
      for (const c of D.catalogo) codigos.set(c.id.toUpperCase(), c.nome);
      for (const it of D.itens) if (it.id_produto && !codigos.has(it.id_produto.toUpperCase())) codigos.set(it.id_produto.toUpperCase(), `${it.produto} · ${it.sabor}`);
      const campoProduto = ctx.codigo
        ? `<p class="est-origem">Produto: <b>${esc(ctx.codigo)}</b> ${esc(codigos.get(ctx.codigo) || "")}</p>`
        : `<label for="f_prod">Código do produto</label>
           <input id="f_prod" name="produto" list="catalogo" required autocomplete="off" placeholder="ex.: PA29LUM.0001">
           <datalist id="catalogo">${[...codigos].map(([c, n]) => `<option value="${esc(c)}">${esc(n)}</option>`).join("")}</datalist>
           ${erroCampo("e_prod")}`;
      const fixo = ctx.pos && !ctx.codigo && ctx.pos.nivel !== PICKING;
      const campoPos = fixo ? `<p class="est-origem">Para: <b>${curto(ctx.pos)}</b></p>` : `<p class="est-sub2">Para</p>${camposDestino(null)}`;
      abrirEditor("Subir (entrada)", titulo, `${campoProduto}${campoPos}
         <div class="est-trio"><div><label for="f_l">Lote</label><input id="f_l" name="lote" maxlength="40"></div>
         <div class="est-span2"><label for="f_v">Validade (mês)</label><input id="f_v" name="validade" type="month"></div></div>
         <div class="est-modo" role="radiogroup" aria-label="Como contar a entrada">
           <label><input type="radio" name="modo" value="caixas" checked> Por caixas</label>
           <label><input type="radio" name="modo" value="unidades"> Em unidades (avulso)</label></div>
         <div id="f_por_caixas">
           <div class="est-dupla">
             <div><label for="f_cx">Quantidade Caixas</label>
               <input id="f_cx" name="caixas" type="number" inputmode="numeric" min="1" step="1" placeholder="ex.: 12">${erroCampo("e_cx")}</div>
             <div><label for="f_un">Unidade da Caixa</label>
               <input id="f_un" name="unid_caixa" type="number" inputmode="numeric" min="1" step="1" placeholder="ex.: 24">${erroCampo("e_un")}</div>
           </div>
           <button type="button" class="est-botao est-peq est-sugestao" id="f_sugestao" hidden></button>
         </div>
         <div id="f_por_unidades" hidden>
           <label for="f_q">Quantas unidades sobem</label>
           <input id="f_q" name="qtde_avulsa" type="number" inputmode="numeric" min="1" step="1">${erroCampo("e_q")}
         </div>
         <div class="est-total" id="f_total" aria-live="polite"></div>
         <p class="est-previa" id="f_previa"></p>${obsCampo}`,
        (f) => {
          const id = ctx.codigo || String(f.get("produto") || "").trim();
          const destino = fixo ? pos(ctx.pos) : { rua: f.get("d_rua"), predio: f.get("d_predio"), nivel: f.get("d_nivel") };
          const mes = f.get("validade");
          destaqueDepois = { k: chave(+destino.rua, +destino.predio, +destino.nivel), id, lote: f.get("lote") || "" };
          const porCaixas = f.get("modo") === "caixas";
          const quant = porCaixas
            ? { caixas: f.get("caixas"), unid_caixa: f.get("unid_caixa"), qtde: String(+f.get("caixas") * +f.get("unid_caixa")) }
            : { qtde: f.get("qtde_avulsa") };
          return postar("/estoque/editar", { tipo: "colocar", ...destino, id_produto: id, ...quant,
            lote: f.get("lote") || "", validade: mes ? `${mes}-01` : "", obs: f.get("obs") });
        }, "Confirmar entrada");
      $("f_sugestao").addEventListener("click", (ev) => {
        $("f_un").value = ev.currentTarget.dataset.valor; validarAtual?.(); $("f_un").focus();
      });
      ligarValidacao(() => {
        const porCaixas = dlgCampos.querySelector('[name="modo"]:checked')?.value !== "unidades";
        $("f_por_caixas").hidden = !porCaixas;
        $("f_por_unidades").hidden = porCaixas;
        const id = (ctx.codigo || campoValor("produto")).trim().toUpperCase();
        let ok = true;
        if (!ctx.codigo) {
          const conhecido = id && codigos.has(id);
          mostrarErro("e_prod", campoValor("produto") && !conhecido ? "Código não encontrado: escolha na lista." : "");
          ok = !!conhecido;
        }
        // sugestão (não é cadastro): o mesmo produto já entrou com N unidades por caixa
        const sugerida = D.ultima_caixa?.[id];
        const sug = $("f_sugestao");
        sug.hidden = !porCaixas || !sugerida || String(sugerida) === $("f_un").value.trim();
        if (sugerida) { sug.dataset.valor = sugerida; sug.textContent = `Usar ${sugerida} por caixa (última entrada deste produto)`; }
        let total = null, detalhe = "";
        if (porCaixas) {
          const cx = inteiroPositivo($("f_cx").value), un = inteiroPositivo($("f_un").value);
          mostrarErro("e_cx", $("f_cx").value && cx === null ? "Número inteiro maior que zero." : "");
          mostrarErro("e_un", $("f_un").value && un === null ? "Número inteiro maior que zero." : "");
          if (cx !== null && un !== null) {
            total = cx * un;
            detalhe = `${fmtN(cx)} ${cx === 1 ? "caixa" : "caixas"} × ${fmtN(un)} ${un === 1 ? "unidade" : "unidades"} por caixa`;
          }
        } else {
          const q = inteiroPositivo($("f_q").value);
          mostrarErro("e_q", $("f_q").value && q === null ? "Número inteiro maior que zero." : "");
          if (q !== null) { total = q; detalhe = "entrada avulsa, em unidades"; }
        }
        if (total !== null && total > 1000000) { mostrarErro(porCaixas ? "e_un" : "e_q", "Total acima de 1.000.000: confira os números."); total = null; }
        $("f_total").innerHTML = total === null
          ? `<span class="est-total-vazio">${porCaixas ? "Preencha as caixas e as unidades por caixa para ver o total." : "Preencha as unidades para ver o total."}</span>`
          : `<span>Total que vai subir</span><b>${qtdeDe(total)}</b><small>${detalhe}</small>`;
        const destino = fixo ? ctx.pos : destinoDoFormulario();
        if (total === null || !ok || !destino) { $("f_previa").innerHTML = ""; return false; }
        const atual = itemNaPosicao(destino, id, campoValor("lote"))?.qtde || 0;
        $("f_previa").innerHTML = `Em ${curto(destino)} · Saldo atual: <b>${qtdeDe(atual)}</b>
          <span class="seta">→ Saldo após a entrada: <b>${qtdeDe(atual + total)}</b></span>`
          + (atual ? "" : `<br><small>Este produto${campoValor("lote") ? " com este lote" : ""} ainda não está nesta posição.</small>`);
        return true;
      });
      break;
    }
    case "quantidade":
      abrirEditor("Corrigir quantidade", titulo, `${campoOrigem(ctx)}${caixaSaldo()}
         <label for="f_q">Quantidade contada agora (unidades)</label>
         <input id="f_q" name="qtde" type="number" inputmode="numeric" min="0" step="1" required>${erroCampo("e_q")}
         <p class="est-previa" id="f_previa"></p>${obsCampo}`,
        (f) => {
          const [p, i] = origemDe(ctx, f); const it = p.itens[i];
          destaqueDepois = { k: chave(p.rua, p.predio, p.nivel), id: it.id_produto, lote: it.lote };
          return postar("/estoque/editar", { tipo: "quantidade", ...pos(p), chave: it.chave, qtde: f.get("qtde"), obs: f.get("obs") });
        }, "Confirmar contagem");
      ligarValidacao(() => {
        const [p, i] = origemDe(ctx, new FormData($("editorForm"))); const it = p.itens[i];
        $("f_atual").textContent = fmtN(it.qtde);
        const q = inteiroOuZero($("f_q").value);
        let erro = $("f_q").value && q === null ? "Número inteiro (zero ou mais)." : "";
        if (q !== null && q === it.qtde) erro = "É a mesma quantidade de agora.";
        mostrarErro("e_q", erro);
        if (q === null || erro) { $("f_previa").innerHTML = ""; return false; }
        $("f_previa").innerHTML = `Saldo atual: <b>${qtdeDe(it.qtde)}</b><span class="seta">→ Saldo corrigido: <b>${qtdeDe(q)}</b></span>`;
        return true;
      });
      break;
    case "recontar":
      abrirEditor("Marcar para recontar", curto(ctx.pos),
        `<label for="f_m">Motivo</label><input id="f_m" name="motivo" maxlength="200" placeholder="ex.: quantidade não bate com o sistema">`,
        (f) => postar("/estoque/recontagem", { acao: "marcar", ...pos(ctx.pos), motivo: f.get("motivo") }), "Marcar");
      break;
    case "resolver":
      abrirEditor("Recontagem feita", curto(ctx.pos),
        `<p>Se a quantidade mudou, use "Corrigir quantidade" em cada item.</p>
         <label for="f_res">Resultado</label><input id="f_res" name="resultado" maxlength="200" placeholder="ex.: conferido, estava certo">`,
        (f) => postar("/estoque/recontagem", { acao: "resolver", id: ctx.pos.recontagem.id, resultado: f.get("resultado") }), "Concluir");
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
// 30/11: só a estrutura da rua escolhida fica (r = 0: todas). As placas de prédio vão para os lados dessa rua.
const ZERO = new THREE.Matrix4().makeScale(0, 0, 0);
function mostrarEstrutura(r) {
  if (!estrutura) return;
  estrutura.partes.forEach(([malha, porRua], k) => {
    const orig = estrutura.originais[k], arr = malha.instanceMatrix.array;
    for (let rua = 1; rua <= NR; rua++) for (let j = 0; j < porRua; j++) {
      const i = (rua - 1) * porRua + j;
      if (r && rua !== r) malha.setMatrixAt(i, ZERO);
      else arr.set(orig.subarray(i * 16, i * 16 + 16), i * 16);
    }
    malha.instanceMatrix.needsUpdate = true;
  });
  for (const [rua, s] of Object.entries(estrutura.rotulosRua)) s.visible = !r || +rua === r;
  for (const { s, xOriginal, lado } of estrutura.rotulosPredio) s.position.x = r ? xRua(r) + lado * 2.1 : xOriginal;
}
function filtrarRua(r) {
  ruaFiltro = r;
  $("filtroRua").value = String(r);
  mostrarEstrutura(r);
  aplicar();
  if (r) focar(new THREE.Vector3(xRua(r), NN * ALT / 2, 0), 30, new THREE.Vector3(1.4, 0.7, 0.35)); else visaoGeral();
}
$("filtroRua").addEventListener("change", (e) => filtrarRua(+e.target.value));
$("vTopo").addEventListener("click", () => focar(centro, 60, new THREE.Vector3(0, 1, 0.02)));
$("recarregar").addEventListener("click", () => carregar(true).then(() => avisar("Mapa atualizado.")).catch((e) => avisar(e.message)));
resCorpo.addEventListener("click", (e) => {
  const li = e.target.closest("li[data-k]");
  if (li && e.target.closest("button[data-editar]")) {
    const p = posicoes.get(li.dataset.k);
    if (!p) return;
    selecionar(p, true);
    const i = li.dataset.item ? p.itens.findIndex((x) => String(x.chave) === li.dataset.item) : undefined;
    return abrirAcoes({ pos: p, origens: origensDe(p, i) });
  }
  if (li) return selecionar(posicoes.get(li.dataset.k), true);
  const bar = e.target.closest(".est-barra");
  if (bar) filtrarRua(+bar.dataset.rua);      // 30/11: clicar na barra da rua filtra a rua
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
      <span class="q">${fmtN(it.qtde)}<small> un.</small></span>
      <span class="det">${[esc(it.id_produto), esc(it.sabor), it.lote ? "lote " + esc(it.lote) : "", val].filter(Boolean).join(" · ")}</span></div>`;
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
    // mira invisível: acha a posição mesmo com o bloco pequeno; ruas fora do filtro não contam
    const hit = ray.intersectObject(alvos).find((h) => visivel(lista[h.instanceId]));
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
    // 27/11: QR da etiqueta (/estoque?codigo=PA... ou ?pos=rua-predio-nivel). Tira da barra de endereço para o
    // "recarregar" do navegador não abrir de novo a mesma janela.
    const q = new URLSearchParams(location.search);
    if (q.get("codigo") || q.get("pos")) {
      history.replaceState(null, "", "/estoque");
      if (q.get("codigo")) abrirPorCodigo(q.get("codigo")); else abrirPorPosicao(q.get("pos"));
    }
  } catch (e) {
    $("carregando").textContent = "Não foi possível abrir o mapa: " + e.message;
  }
})();
