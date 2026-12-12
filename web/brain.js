// The Brain: every Notion page as a neuron inside a 3D brain.
// Top-level pages become lobes, links between pages become synapses,
// and small pulses travel along them. Data comes from /api/brain.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const $ = (id) => document.getElementById(id);
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const SCALE = 120; // world units per brain half-length

// One colour per lobe, in order of size. "Loose notes" stays grey-blue.
const LOBE_COLORS = ["#ff6fae", "#8f9bff", "#4ff0c4", "#ffc95c", "#c38bff", "#4cc9ff", "#ff8f6b", "#b6f36a"];
const LOOSE_COLOR = "#7f8db3";

// Where each lobe settles, in brain coordinates (x: left-right, y: up, z: front).
const REGIONS = [
  { name: "Frontal lobe", at: [0, 0.2, 0.62] },
  { name: "Parietal lobe", at: [0, 0.42, -0.2] },
  { name: "Temporal lobe", at: [-0.6, -0.18, 0.14] },
  { name: "Occipital lobe", at: [0, 0.1, -0.78] },
  { name: "Cerebellum", at: [0, -0.5, -0.62] },
  { name: "Temporal lobe", at: [0.6, -0.18, 0.14] },
  { name: "Prefrontal cortex", at: [0, -0.14, 0.84] },
  { name: "Limbic core", at: [0, -0.06, 0.02] },
];

const KIND_WORDS = { child: "inside", mention: "mention", relation: "relation" };

// ------------------------------------------------------------------ brain shape

// Two hemispheres and a cerebellum, as ellipsoids. The gap between the
// hemispheres is the longitudinal fissure.
const HEMI = { rx: 0.44, ry: 0.62, rz: 1.0, cx: 0.43 };
const CEREB = { c: [0, -0.5, -0.62], r: [0.6, 0.24, 0.32] };

function hemiValue(x, y, z, side) {
  const yy = y < 0 ? y * 1.35 : y; // flatter underneath
  const dx = (x - side * HEMI.cx) / HEMI.rx;
  return dx * dx + (yy / HEMI.ry) ** 2 + (z / HEMI.rz) ** 2;
}
function cerebValue(x, y, z) {
  const [cx, cy, cz] = CEREB.c;
  const [rx, ry, rz] = CEREB.r;
  return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + ((z - cz) / rz) ** 2;
}
// Neurons may sit anywhere in the skull, the middle line included.
function insideBrain(x, y, z, margin = 1) {
  const yy = y < 0 ? y * 1.35 : y;
  const skull = (x / (HEMI.cx + HEMI.rx)) ** 2 + (yy / HEMI.ry) ** 2 + (z / HEMI.rz) ** 2;
  return skull < margin || cerebValue(x, y, z) < margin;
}

// Folds on the surface, so the shell reads as a cortex rather than an egg.
function folds(x, y, z) {
  return (
    Math.sin(x * 11 + Math.sin(z * 7) * 1.6) * Math.sin(z * 9 + Math.cos(y * 8) * 1.4) * 0.5 +
    Math.sin(y * 13 + z * 5) * 0.25
  );
}

// ------------------------------------------------------------------ small helpers

function seeded(seed) {
  let s = seed >>> 0 || 1;
  return () => {
    s ^= s << 13; s ^= s >>> 17; s ^= s << 5;
    return ((s >>> 0) % 100000) / 100000;
  };
}
function gauss(rand) {
  return (rand() + rand() + rand() + rand() - 2) / 2;
}
function fold(text) {
  return (text || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}
function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  const units = [[31536000, "year"], [2592000, "month"], [86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [size, name] of units) {
    if (s >= size) {
      const n = Math.floor(s / size);
      return `${n} ${name}${n > 1 ? "s" : ""} ago`;
    }
  }
  return "";
}
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  for (const child of children) if (child != null) node.append(child);
  return node;
}

// ------------------------------------------------------------------ sample brain

// Shown until Notion is connected, so the view is never empty.
function sampleGraph() {
  const rand = seeded(7);
  const lobes = [
    ["Projects", "🚀", ["R.U.B.A.I", "Portfolio site", "Summer trip", "Home studio", "Running plan", "Side app"], ["Roadmap", "Ideas", "Meeting notes", "Budget", "Tasks", "Research", "Retro", "Design", "Launch checklist", "Questions"]],
    ["Areas", "🧭", ["Health", "Finances", "Career", "Home", "Friends", "Learning"], ["Weekly review", "Goals", "Habits", "Journal", "Contacts", "Templates", "Checklist", "Log"]],
    ["Resources", "📚", ["Python", "Design systems", "Machine learning", "Cooking", "Books", "Music theory", "Photography"], ["Cheat sheet", "Notes", "Links", "Snippets", "Summary", "Quotes", "Course", "Examples", "Glossary"]],
    ["Archive", "🗄️", ["2025 projects", "Old school notes", "Past trips", "Retired ideas"], ["Report", "Draft", "Notes", "Photos", "Plan", "Recap"]],
    ["Inbox", "📥", ["Quick notes", "Clippings"], ["Idea", "Link", "Thought", "To read", "Voice memo"]],
  ];
  const nodes = [];
  const links = [];
  const now = Date.now();
  let id = 0;
  const add = (title, parent, lobe, depth, icon = null) => {
    const node = {
      id: `s${id++}`, title, icon, url: "https://www.notion.so", kind: "page", parent, lobe, depth, degree: 0,
      edited: new Date(now - rand() * 9e9).toISOString(),
      excerpt: depth === 0 ? "A top-level page. In your own brain, each one becomes a lobe." : "Sample note. Connect Notion to see your own pages here.",
    };
    nodes.push(node);
    if (parent) links.push({ source: parent, target: node.id, kind: "child" });
    return node;
  };
  for (const [name, icon, topics, leaves] of lobes) {
    const root = add(name, null, null, 0, icon);
    root.lobe = root.id;
    for (const topic of topics) {
      const t = add(topic, root.id, root.id, 1);
      const count = 4 + Math.floor(rand() * leaves.length);
      for (let i = 0; i < count; i++) {
        const leaf = add(`${topic}: ${leaves[Math.floor(rand() * leaves.length)]}`, t.id, root.id, 2);
        if (rand() < 0.3) add(`${leaf.title} (${["v2", "draft", "notes", "follow-up"][i % 4]})`, leaf.id, root.id, 3);
      }
    }
  }
  for (let i = 0; i < nodes.length * 0.45; i++) {
    const a = nodes[Math.floor(rand() * nodes.length)];
    const b = nodes[Math.floor(rand() * nodes.length)];
    if (a !== b) links.push({ source: a.id, target: b.id, kind: rand() < 0.8 ? "mention" : "relation" });
  }
  const roots = nodes.filter((n) => n.depth === 0);
  return {
    sample: true,
    nodes,
    links,
    lobes: roots.map((r) => ({ id: r.id, title: r.title, icon: r.icon, count: nodes.filter((n) => n.lobe === r.id).length })),
  };
}

// ------------------------------------------------------------------ renderer

const canvas = $("scene");
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
} catch {
  $("fallback").hidden = false;
  throw new Error("WebGL is not available");
}
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setClearColor(0x000000, 0);

const scene = new THREE.Scene();
scene.fog = new THREE.FogExp2(0x050b1a, 0.0016);
const camera = new THREE.PerspectiveCamera(50, 1, 1, 4000);
const HOME = new THREE.Vector3(235, 80, 250);
camera.position.copy(HOME).multiplyScalar(2.6);

const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.07;
controls.minDistance = 25;
controls.maxDistance = 900;
controls.autoRotate = !REDUCED;
controls.autoRotateSpeed = 0.45;
controls.rotateSpeed = 0.7;

const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.95, 0.55, 0.08);
composer.addPass(bloom);
composer.addPass(new OutputPass());

const brainGroup = new THREE.Group();
scene.add(brainGroup);

const view = {
  glow: localStorage.getItem("rubai.brain.glow") !== "off",
  labels: localStorage.getItem("rubai.brain.labels") !== "off",
  spin: !REDUCED && localStorage.getItem("rubai.brain.spin") !== "off",
};

// Glowing dots: a bright core and a soft halo, sized with distance.
const dotMaterial = (opacity = 1, scale = 320) =>
  new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    uniforms: {
      uTime: { value: 0 },
      uPixel: { value: renderer.getPixelRatio() },
      uOpacity: { value: opacity },
      uScan: { value: -2 },
      uScale: { value: scale },
    },
    vertexShader: /* glsl */ `
      attribute vec3 color;
      attribute float size;
      attribute float glow;
      attribute float phase;
      uniform float uTime;
      uniform float uPixel;
      uniform float uScan;
      uniform float uScale;
      varying vec3 vColor;
      varying float vGlow;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        float twinkle = 1.0 + 0.18 * sin(uTime * 1.7 + phase * 6.2831);
        // A wave that sweeps from front to back once, when the brain appears.
        float scan = exp(-pow((position.z / ${SCALE.toFixed(1)}) - uScan, 2.0) * 40.0);
        vGlow = glow * (1.0 + scan * 2.5);
        vColor = color;
        gl_PointSize = size * twinkle * uPixel * (uScale / -mv.z) * (1.0 + scan * 0.6);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform float uOpacity;
      varying vec3 vColor;
      varying float vGlow;
      void main() {
        float d = length(gl_PointCoord - 0.5);
        if (d > 0.5) discard;
        float core = smoothstep(0.16, 0.0, d);
        float halo = pow(smoothstep(0.5, 0.0, d), 2.4) * 0.55;
        float a = (core + halo) * vGlow * uOpacity;
        gl_FragColor = vec4(mix(vColor, vec3(1.0), core * 0.55) * a, a);
      }`,
  });

// ------------------------------------------------------------------ the scene

const S = {
  graph: null,
  nodes: [],
  byId: new Map(),
  links: [],
  adjacency: [],
  lobes: [],
  lobeIndex: new Map(),
  pos: null,
  vel: null,
  alpha: 0,
  objects: [],
  selected: -1,
  hovered: -1,
  focusLobe: null,
  matches: null,
  pulses: [],
  centroids: [],
  fly: null,
};

let shell, nodePoints, linkLines, focusLines, pulsePoints;

function color(hex) {
  return new THREE.Color(hex);
}

function buildShell() {
  // A cloud of dust on the surface of the brain: the "glass" around the notes.
  const rand = seeded(3);
  const count = REDUCED ? 6000 : 12000;
  const pos = [];
  const col = [];
  const size = [];
  const glow = [];
  const phase = [];
  const ice = color("#9fe1ff");
  while (pos.length / 3 < count) {
    const u = rand() * 2 - 1;
    const t = rand() * Math.PI * 2;
    const r = Math.sqrt(1 - u * u);
    const dir = [r * Math.cos(t), u, r * Math.sin(t)];
    let p;
    if (rand() < 0.16) {
      const [cx, cy, cz] = CEREB.c;
      const [rx, ry, rz] = CEREB.r;
      p = [cx + dir[0] * rx, cy + dir[1] * ry, cz + dir[2] * rz];
      if (hemiValue(...p, -1) < 1 || hemiValue(...p, 1) < 1) continue;
    } else {
      // Most dust gathers along the fold lines, which draws the sulci.
      const f = folds(...dir);
      if (rand() < 0.7 && Math.abs(f) > 0.09) continue;
      const side = rand() < 0.5 ? -1 : 1;
      const k = 1 + f * 0.05;
      p = [side * HEMI.cx + dir[0] * HEMI.rx * k, dir[1] * HEMI.ry * k, dir[2] * HEMI.rz * k];
      if (p[1] < 0) p[1] /= 1.35;
      if (hemiValue(...p, -side) < 0.98) continue; // hidden inside the other half
    }
    pos.push(p[0] * SCALE, p[1] * SCALE, p[2] * SCALE);
    // Tint the dust with the lobe it is closest to.
    let best = 0;
    let bestD = Infinity;
    S.lobes.forEach((lobe, i) => {
      const a = REGIONS[i % REGIONS.length].at;
      const d = (a[0] - p[0]) ** 2 + (a[1] - p[1]) ** 2 + (a[2] - p[2]) ** 2;
      if (d < bestD) { bestD = d; best = i; }
    });
    const c = S.lobes.length ? ice.clone().lerp(color(S.lobes[best].color), 0.55) : ice;
    col.push(c.r, c.g, c.b);
    size.push(2 + rand() * 2.2);
    glow.push(0.22 + rand() * 0.3);
    phase.push(rand());
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  g.setAttribute("size", new THREE.Float32BufferAttribute(size, 1));
  g.setAttribute("glow", new THREE.Float32BufferAttribute(glow, 1));
  g.setAttribute("phase", new THREE.Float32BufferAttribute(phase, 1));
  return new THREE.Points(g, dotMaterial(1));
}

function clearScene() {
  for (const obj of S.objects) {
    brainGroup.remove(obj);
    obj.geometry.dispose();
    obj.material.dispose();
  }
  S.objects = [];
}

function load(graph) {
  clearScene();
  S.graph = graph;
  S.nodes = graph.nodes.map((n) => ({ ...n }));
  S.byId = new Map(S.nodes.map((n, i) => [n.id, i]));
  S.lobes = graph.lobes.map((lobe, i) => ({
    ...lobe,
    color: lobe.id === "other" ? LOOSE_COLOR : LOBE_COLORS[i % LOBE_COLORS.length],
    region: REGIONS[i % REGIONS.length],
  }));
  S.lobeIndex = new Map(S.lobes.map((l, i) => [l.id, i]));
  S.links = graph.links
    .map((l) => ({ a: S.byId.get(l.source), b: S.byId.get(l.target), kind: l.kind }))
    .filter((l) => l.a !== undefined && l.b !== undefined);
  S.adjacency = S.nodes.map(() => []);
  S.links.forEach((l, i) => {
    S.adjacency[l.a].push(i);
    S.adjacency[l.b].push(i);
  });
  S.selected = -1;
  S.hovered = -1;
  S.focusLobe = null;
  S.matches = null;

  // Start every neuron near the middle of its lobe: the simulation grows the brain.
  const rand = seeded(11);
  const n = S.nodes.length;
  S.pos = new Float32Array(n * 3);
  S.vel = new Float32Array(n * 3);
  S.nodes.forEach((node, i) => {
    const lobe = S.lobes[S.lobeIndex.get(node.lobe) ?? S.lobes.length - 1];
    node.lobeIdx = S.lobeIndex.get(node.lobe) ?? 0;
    node.color = color(lobe ? lobe.color : LOOSE_COLOR);
    const at = lobe ? lobe.region.at : [0, 0, 0];
    const spread = REDUCED ? 0.16 : 0.03;
    S.pos[i * 3] = at[0] * (REDUCED ? 1 : 0.2) + gauss(rand) * spread;
    S.pos[i * 3 + 1] = at[1] * (REDUCED ? 1 : 0.2) + gauss(rand) * spread;
    S.pos[i * 3 + 2] = at[2] * (REDUCED ? 1 : 0.2) + gauss(rand) * spread;
  });
  S.alpha = 1;

  shell = buildShell();
  shell.material.uniforms.uOpacity.value = 0;

  // Neurons
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
  const col = new Float32Array(n * 3);
  const size = new Float32Array(n);
  const glow = new Float32Array(n);
  const phase = new Float32Array(n);
  S.nodes.forEach((node, i) => {
    col.set([node.color.r, node.color.g, node.color.b], i * 3);
    node.size = (node.depth === 0 ? 11 : 4) + Math.min(9, Math.sqrt(node.degree) * 1.7) + (node.kind === "database" ? 2 : 0);
    size[i] = node.size;
    glow[i] = 1;
    phase[i] = rand();
  });
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setAttribute("size", new THREE.BufferAttribute(size, 1));
  g.setAttribute("glow", new THREE.BufferAttribute(glow, 1));
  g.setAttribute("phase", new THREE.BufferAttribute(phase, 1));
  nodePoints = new THREE.Points(g, dotMaterial(1, 560));
  nodePoints.frustumCulled = false;

  // Synapses: every link, tinted by both ends.
  const lg = new THREE.BufferGeometry();
  lg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(S.links.length * 6), 3));
  lg.setAttribute("color", new THREE.BufferAttribute(new Float32Array(S.links.length * 6), 3));
  linkLines = new THREE.LineSegments(
    lg,
    new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.22, blending: THREE.AdditiveBlending, depthWrite: false }),
  );
  linkLines.frustumCulled = false;

  // The links of the selected note, drawn bright on top.
  const fg = new THREE.BufferGeometry();
  fg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(6 * 400), 3));
  fg.setAttribute("color", new THREE.BufferAttribute(new Float32Array(6 * 400), 3));
  fg.setDrawRange(0, 0);
  focusLines = new THREE.LineSegments(
    fg,
    new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false }),
  );
  focusLines.frustumCulled = false;

  // Pulses travelling along the synapses.
  const pulseCount = S.links.length ? Math.min(REDUCED ? 20 : 90, Math.ceil(S.links.length / 3)) : 0;
  S.pulses = Array.from({ length: pulseCount }, () => newPulse(rand));
  const pg = new THREE.BufferGeometry();
  pg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(pulseCount * 3), 3));
  pg.setAttribute("color", new THREE.BufferAttribute(new Float32Array(pulseCount * 3), 3));
  pg.setAttribute("size", new THREE.BufferAttribute(new Float32Array(pulseCount).fill(5.5), 1));
  pg.setAttribute("glow", new THREE.BufferAttribute(new Float32Array(pulseCount).fill(1.4), 1));
  pg.setAttribute("phase", new THREE.BufferAttribute(new Float32Array(pulseCount).map(() => rand()), 1));
  pulsePoints = new THREE.Points(pg, dotMaterial(0, 560));
  pulsePoints.frustumCulled = false;

  S.objects = [shell, linkLines, focusLines, nodePoints, pulsePoints];
  for (const obj of S.objects) brainGroup.add(obj);

  if (REDUCED) for (let i = 0; i < 400 && S.alpha > 0.01; i++) tick();
  S.born = performance.now();
  if (!S.arrived) {
    // First appearance: the camera glides in from far away.
    S.arrived = true;
    flyHome(REDUCED ? 1 : 3200);
  }
  writePositions();
  paint();
  renderLobes();
  buildLabels();
  $("n-notes").textContent = S.nodes.length.toLocaleString("en");
  $("n-links").textContent = S.links.length.toLocaleString("en");
}

function newPulse(rand = Math.random, from = -1) {
  let link;
  if (from >= 0 && S.adjacency[from]?.length) {
    link = S.adjacency[from][Math.floor(rand() * S.adjacency[from].length)];
  } else {
    link = Math.floor(rand() * S.links.length);
  }
  const l = S.links[link];
  const forward = from >= 0 ? l.a === from : rand() < 0.5;
  return { link, forward, t: from >= 0 ? 0 : rand(), speed: 0.35 + rand() * 0.5, hops: 0 };
}

// ------------------------------------------------------------------ layout

// A small force simulation: links pull, neighbours push, each neuron is drawn
// to its lobe, and the skull keeps everyone inside.
function tick() {
  const n = S.nodes.length;
  const { pos, vel } = S;
  const a = S.alpha;

  // Lobe pull and containment
  for (let i = 0; i < n; i++) {
    const node = S.nodes[i];
    const at = (S.lobes[node.lobeIdx] || { region: REGIONS[7] }).region.at;
    const k = node.depth === 0 ? 0.08 : node.depth === 1 ? 0.03 : 0.012;
    const o = i * 3;
    vel[o] += (at[0] - pos[o]) * k * a;
    vel[o + 1] += (at[1] - pos[o + 1]) * k * a;
    vel[o + 2] += (at[2] - pos[o + 2]) * k * a;
  }

  // Links
  for (const l of S.links) {
    const i = l.a * 3;
    const j = l.b * 3;
    const dx = pos[j] - pos[i];
    const dy = pos[j + 1] - pos[i + 1];
    const dz = pos[j + 2] - pos[i + 2];
    const d = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1e-6;
    const sameLobe = S.nodes[l.a].lobeIdx === S.nodes[l.b].lobeIdx;
    const rest = l.kind === "child" ? 0.1 : 0.18;
    const k = (l.kind === "child" ? 0.09 : 0.03) * (sameLobe ? 1 : 0.08);
    const f = ((d - rest) / d) * k * a;
    vel[i] += dx * f; vel[i + 1] += dy * f; vel[i + 2] += dz * f;
    vel[j] -= dx * f; vel[j + 1] -= dy * f; vel[j + 2] -= dz * f;
  }

  // Repulsion between close neighbours, found with a spatial grid.
  const cell = 0.11;
  const grid = new Map();
  for (let i = 0; i < n; i++) {
    const key = `${Math.floor(pos[i * 3] / cell)},${Math.floor(pos[i * 3 + 1] / cell)},${Math.floor(pos[i * 3 + 2] / cell)}`;
    let bucket = grid.get(key);
    if (!bucket) grid.set(key, (bucket = []));
    bucket.push(i);
  }
  for (let i = 0; i < n; i++) {
    const o = i * 3;
    const gx = Math.floor(pos[o] / cell);
    const gy = Math.floor(pos[o + 1] / cell);
    const gz = Math.floor(pos[o + 2] / cell);
    for (let x = -1; x <= 1; x++)
      for (let y = -1; y <= 1; y++)
        for (let z = -1; z <= 1; z++) {
          const bucket = grid.get(`${gx + x},${gy + y},${gz + z}`);
          if (!bucket) continue;
          for (const j of bucket) {
            if (j <= i) continue;
            const p = j * 3;
            const dx = pos[p] - pos[o];
            const dy = pos[p + 1] - pos[o + 1];
            const dz = pos[p + 2] - pos[o + 2];
            const d2 = dx * dx + dy * dy + dz * dz;
            if (d2 > cell * cell) continue;
            const d = Math.sqrt(d2) || 1e-4;
            const f = ((cell - d) / d) * 0.08 * Math.max(a, 0.15);
            vel[o] -= dx * f; vel[o + 1] -= dy * f; vel[o + 2] -= dz * f;
            vel[p] += dx * f; vel[p + 1] += dy * f; vel[p + 2] += dz * f;
          }
        }
  }

  for (let i = 0; i < n; i++) {
    const o = i * 3;
    vel[o] *= 0.62; vel[o + 1] *= 0.62; vel[o + 2] *= 0.62;
    pos[o] += vel[o]; pos[o + 1] += vel[o + 1]; pos[o + 2] += vel[o + 2];
    // Pull back what crosses the skull.
    if (!insideBrain(pos[o], pos[o + 1], pos[o + 2], 0.8)) {
      pos[o] *= 0.97; pos[o + 1] = pos[o + 1] * 0.97 - 0.002; pos[o + 2] *= 0.97;
    }
  }
  S.alpha *= 0.988;
}

function writePositions() {
  const out = nodePoints.geometry.attributes.position.array;
  for (let i = 0; i < S.pos.length; i++) out[i] = S.pos[i] * SCALE;
  nodePoints.geometry.attributes.position.needsUpdate = true;
  const lp = linkLines.geometry.attributes.position.array;
  S.links.forEach((l, k) => {
    lp.set(out.subarray(l.a * 3, l.a * 3 + 3), k * 6);
    lp.set(out.subarray(l.b * 3, l.b * 3 + 3), k * 6 + 3);
  });
  linkLines.geometry.attributes.position.needsUpdate = true;
  if (S.selected >= 0) writeFocusLines();
  // Where each lobe's label sits: the middle of its neurons.
  S.centroids = S.lobes.map(() => [0, 0, 0, 0]);
  S.nodes.forEach((node, i) => {
    const c = S.centroids[node.lobeIdx];
    if (!c) return;
    c[0] += out[i * 3]; c[1] += out[i * 3 + 1]; c[2] += out[i * 3 + 2]; c[3]++;
  });
}

function nodeWorld(i, target = new THREE.Vector3()) {
  return target.set(S.pos[i * 3] * SCALE, S.pos[i * 3 + 1] * SCALE, S.pos[i * 3 + 2] * SCALE).applyMatrix4(brainGroup.matrixWorld);
}

// ------------------------------------------------------------------ highlight

function visibleSet() {
  if (S.selected >= 0) {
    const set = new Set([S.selected]);
    for (const k of S.adjacency[S.selected]) set.add(S.links[k].a).add(S.links[k].b);
    return set;
  }
  if (S.matches) return S.matches;
  if (S.focusLobe !== null) {
    const set = new Set();
    S.nodes.forEach((n, i) => n.lobeIdx === S.focusLobe && set.add(i));
    return set;
  }
  return null;
}

// Colours and brightness after a selection, a search or a lobe focus.
function paint() {
  const lit = visibleSet();
  const glow = nodePoints.geometry.attributes.glow.array;
  const size = nodePoints.geometry.attributes.size.array;
  S.nodes.forEach((node, i) => {
    const on = !lit || lit.has(i);
    glow[i] = on ? 1 : 0.05;
    size[i] = node.size * (i === S.selected ? 1.9 : i === S.hovered ? 1.5 : 1);
  });
  nodePoints.geometry.attributes.glow.needsUpdate = true;
  nodePoints.geometry.attributes.size.needsUpdate = true;

  const lc = linkLines.geometry.attributes.color.array;
  S.links.forEach((l, k) => {
    const on = !lit || (lit.has(l.a) && lit.has(l.b));
    const dim = on ? (l.kind === "child" ? 0.9 : 0.55) : 0.05;
    const ca = S.nodes[l.a].color;
    const cb = S.nodes[l.b].color;
    lc.set([ca.r * dim, ca.g * dim, ca.b * dim, cb.r * dim, cb.g * dim, cb.b * dim], k * 6);
  });
  linkLines.geometry.attributes.color.needsUpdate = true;
  writeFocusLines();
}

function writeFocusLines() {
  const g = focusLines.geometry;
  if (S.selected < 0) {
    g.setDrawRange(0, 0);
    return;
  }
  const out = nodePoints.geometry.attributes.position.array;
  const p = g.attributes.position.array;
  const c = g.attributes.color.array;
  const ids = S.adjacency[S.selected].slice(0, 400);
  ids.forEach((k, m) => {
    const l = S.links[k];
    p.set(out.subarray(l.a * 3, l.a * 3 + 3), m * 6);
    p.set(out.subarray(l.b * 3, l.b * 3 + 3), m * 6 + 3);
    const ca = S.nodes[l.a].color;
    const cb = S.nodes[l.b].color;
    c.set([ca.r, ca.g, ca.b, cb.r, cb.g, cb.b], m * 6);
  });
  g.setDrawRange(0, ids.length * 2);
  g.attributes.position.needsUpdate = true;
  g.attributes.color.needsUpdate = true;
}

// ------------------------------------------------------------------ labels

const labelLayer = $("labels");
let lobeLabels = [];
let nodeLabels = new Map();
let hubs = [];

function buildLabels() {
  labelLayer.replaceChildren();
  lobeLabels = S.lobes.map((lobe) => {
    const div = el("div", { className: "label lobe" }, `${lobe.icon ? `${lobe.icon} ` : ""}${lobe.title}`, el("small", {}, lobe.region.name));
    div.style.setProperty("--c", lobe.color);
    labelLayer.append(div);
    return div;
  });
  nodeLabels = new Map();
  hubs = S.nodes
    .map((n, i) => [n.degree, i])
    .filter(([, i]) => S.nodes[i].depth > 0)
    .sort((x, y) => y[0] - x[0])
    .slice(0, 8)
    .map(([, i]) => i);
}

function labelFor(i) {
  let div = nodeLabels.get(i);
  if (!div) {
    const node = S.nodes[i];
    div = el("div", { className: "label" }, `${node.icon ? `${node.icon} ` : ""}${node.title}`);
    labelLayer.append(div);
    nodeLabels.set(i, div);
  }
  return div;
}

const projected = new THREE.Vector3();
let taken = [];
// Put a label on screen, unless it would cover one already placed.
function place(div, world, dx = 10, dy = -8, always = false) {
  projected.copy(world).project(camera);
  if (projected.z > 1 || Math.abs(projected.x) > 1.1 || Math.abs(projected.y) > 1.1) {
    div.style.display = "none";
    return;
  }
  const x = ((projected.x + 1) / 2) * canvas.clientWidth + dx;
  const y = ((1 - projected.y) / 2) * canvas.clientHeight + dy;
  const w = div.offsetWidth || 80;
  const h = div.offsetHeight || 16;
  if (!always && taken.some((r) => x < r[2] && x + w > r[0] && y < r[3] && y + h > r[1])) {
    div.style.display = "none";
    return;
  }
  taken.push([x, y, x + w, y + h]);
  div.style.display = "";
  div.style.transform = `translate(${x}px, ${y}px)`;
}

function updateLabels() {
  const v = new THREE.Vector3();
  taken = [];
  // The selected and hovered notes first: they always show.
  for (const i of [S.selected, S.hovered]) if (i >= 0) place(labelFor(i), nodeWorld(i, v), 10, -8, true);
  lobeLabels.forEach((div, i) => {
    const c = S.centroids[i];
    const show = view.labels && c && c[3] > 0 && S.selected < 0 && !S.matches && (S.focusLobe === null || S.focusLobe === i);
    if (!show) {
      div.style.display = "none";
      return;
    }
    v.set(c[0] / c[3], c[1] / c[3] + 14, c[2] / c[3]).applyMatrix4(brainGroup.matrixWorld);
    place(div, v, -div.offsetWidth / 2, -div.offsetHeight / 2, true);
  });

  const wanted = new Set();
  if (S.hovered >= 0) wanted.add(S.hovered);
  if (S.selected >= 0) {
    wanted.add(S.selected);
    for (const k of S.adjacency[S.selected].slice(0, 24)) wanted.add(S.links[k].a).add(S.links[k].b);
  } else if (S.matches) {
    [...S.matches].slice(0, 14).forEach((i) => wanted.add(i));
  } else if (view.labels && S.focusLobe === null && performance.now() - S.born > 2500) {
    hubs.forEach((i) => wanted.add(i));
  }
  for (const [i, div] of nodeLabels) {
    if (!wanted.has(i)) {
      div.remove();
      nodeLabels.delete(i);
    }
  }
  for (const i of wanted) {
    const div = labelFor(i);
    div.classList.toggle("focus", i === S.selected || i === S.hovered);
    if (i !== S.selected && i !== S.hovered) place(div, nodeWorld(i, v));
  }
}

// ------------------------------------------------------------------ lobes legend

function renderLobes() {
  const list = $("lobes");
  list.replaceChildren(
    ...S.lobes.map((lobe, i) => {
      const button = el(
        "button",
        { type: "button", title: `Show only ${lobe.title}` },
        el("span", { className: "swatch" }),
        el("span", { className: "name" }, lobe.title, el("small", {}, lobe.region.name)),
        el("span", { className: "count" }, lobe.count.toLocaleString("en")),
      );
      button.style.setProperty("--c", lobe.color);
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => focusLobe(S.focusLobe === i ? null : i));
      return el("li", {}, button);
    }),
  );
}

function focusLobe(i) {
  S.focusLobe = i;
  select(-1, { keepCamera: true });
  clearSearch();
  [...$("lobes").querySelectorAll("button")].forEach((b, k) => b.setAttribute("aria-pressed", String(k === i)));
  paint();
  if (i === null) {
    flyHome();
    return;
  }
  const c = S.centroids[i];
  if (c && c[3]) flyTo(new THREE.Vector3(c[0] / c[3], c[1] / c[3], c[2] / c[3]).applyMatrix4(brainGroup.matrixWorld), 210);
}

// ------------------------------------------------------------------ camera moves

function flyTo(target, distance) {
  const dir = camera.position.clone().sub(controls.target).normalize();
  S.fly = {
    fromPos: camera.position.clone(),
    fromTarget: controls.target.clone(),
    toTarget: target.clone(),
    toPos: target.clone().add(dir.multiplyScalar(distance)),
    start: performance.now(),
    duration: REDUCED ? 1 : 1100,
  };
}

function flyHome(duration = REDUCED ? 1 : 1400) {
  S.fly = {
    fromPos: camera.position.clone(),
    fromTarget: controls.target.clone(),
    toTarget: new THREE.Vector3(),
    toPos: HOME.clone(),
    start: performance.now(),
    duration,
  };
}

function stepFly(now) {
  if (!S.fly) return;
  const f = S.fly;
  const t = Math.min(1, (now - f.start) / f.duration);
  const e = t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
  camera.position.lerpVectors(f.fromPos, f.toPos, e);
  controls.target.lerpVectors(f.fromTarget, f.toTarget, e);
  if (t >= 1) S.fly = null;
}

// ------------------------------------------------------------------ selection

function pathOf(i) {
  const names = [];
  let node = S.nodes[i];
  const seen = new Set();
  while (node?.parent && S.byId.has(node.parent) && !seen.has(node.parent)) {
    seen.add(node.parent);
    node = S.nodes[S.byId.get(node.parent)];
    names.unshift(node.title);
  }
  return names;
}

function select(i, { keepCamera = false } = {}) {
  S.selected = i;
  const panel = $("inspector");
  if (i < 0) {
    panel.hidden = true;
    paint();
    return;
  }
  S.focusLobe = null;
  [...$("lobes").querySelectorAll("button")].forEach((b) => b.setAttribute("aria-pressed", "false"));
  const node = S.nodes[i];
  const lobe = S.lobes[node.lobeIdx];
  panel.style.setProperty("--c", lobe?.color || LOOSE_COLOR);
  $("insp-lobe").textContent = lobe ? lobe.title : "";
  $("insp-title").textContent = `${node.icon ? `${node.icon} ` : ""}${node.title}`;
  const path = pathOf(i);
  const kind = node.kind === "database" ? "Database" : "Page";
  const edited = ago(node.edited);
  $("insp-path").textContent = [path.length ? `${kind} in ${path.join(" / ")}` : `${kind} at the top of your workspace`, edited && `edited ${edited}`]
    .filter(Boolean)
    .join(", ");
  const excerpt = $("insp-excerpt");
  excerpt.textContent = node.excerpt || (node.kind === "database" ? "A database. Its entries are the notes linked below." : "No text on this page yet.");
  excerpt.classList.toggle("empty", !node.excerpt);
  const open = $("insp-open");
  const app = $("insp-app");
  open.href = node.url || "#";
  app.href = (node.url || "").replace(/^https:\/\//, "notion://");
  open.hidden = app.hidden = !node.url || S.graph.sample;

  const list = $("insp-links");
  const neighbours = S.adjacency[i]
    .map((k) => {
      const l = S.links[k];
      const other = l.a === i ? l.b : l.a;
      const word = l.kind === "child" ? (S.nodes[other].parent === node.id ? "inside" : "parent") : KIND_WORDS[l.kind];
      return { other, word };
    })
    .sort((x, y) => S.nodes[y.other].degree - S.nodes[x.other].degree);
  $("insp-links-title").textContent = neighbours.length ? `Connected notes (${neighbours.length})` : "No connected notes";
  list.replaceChildren(
    ...neighbours.slice(0, 60).map(({ other, word }) => {
      const o = S.nodes[other];
      const b = el("button", { type: "button" }, el("span", { className: "dot" }), el("span", { className: "name" }, o.title), el("small", {}, word));
      b.style.setProperty("--c", S.lobes[o.lobeIdx]?.color || LOOSE_COLOR);
      b.addEventListener("click", () => select(other));
      return el("li", {}, b);
    }),
  );
  panel.hidden = false;
  paint();
  if (!keepCamera) flyTo(nodeWorld(i), 175);
  // Send a burst of pulses out of the selected neuron.
  if (S.adjacency[i].length) S.pulses.forEach((p, k) => k % 2 === 0 && Object.assign(p, newPulse(Math.random, i)));
}

// ------------------------------------------------------------------ pointer

let pointer = null;
let downAt = null;

function pick(x, y) {
  const rect = canvas.getBoundingClientRect();
  const w = rect.width;
  const h = rect.height;
  const v = new THREE.Vector3();
  const lit = visibleSet();
  let best = -1;
  let bestScore = Infinity;
  for (let i = 0; i < S.nodes.length; i++) {
    if (lit && !lit.has(i)) continue;
    nodeWorld(i, v).project(camera);
    if (v.z > 1) continue;
    const sx = ((v.x + 1) / 2) * w + rect.left;
    const sy = ((1 - v.y) / 2) * h + rect.top;
    const d = Math.hypot(sx - x, sy - y);
    const reach = 7 + S.nodes[i].size * 0.6;
    if (d < reach && d + v.z * 4 < bestScore) {
      best = i;
      bestScore = d + v.z * 4;
    }
  }
  return best;
}

canvas.addEventListener("pointermove", (e) => {
  pointer = { x: e.clientX, y: e.clientY };
});
canvas.addEventListener("pointerleave", () => {
  pointer = null;
});
canvas.addEventListener("pointerdown", (e) => {
  downAt = { x: e.clientX, y: e.clientY };
  canvas.classList.add("dragging");
  hideHint();
});
canvas.addEventListener("pointerup", (e) => {
  canvas.classList.remove("dragging");
  if (!downAt || Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 5) return;
  const i = pick(e.clientX, e.clientY);
  if (i >= 0) select(i);
  else if (S.selected >= 0) select(-1);
});
canvas.addEventListener("wheel", hideHint, { passive: true });

function updateHover() {
  if (!pointer || S.fly) return;
  const i = pick(pointer.x, pointer.y);
  if (i !== S.hovered) {
    S.hovered = i;
    canvas.classList.toggle("pointing", i >= 0);
    paint();
  }
}

let spinPausedUntil = 0;
controls.addEventListener("start", () => {
  spinPausedUntil = Infinity;
});
controls.addEventListener("end", () => {
  spinPausedUntil = performance.now() + 6000;
});

function hideHint() {
  $("hint").classList.add("gone");
}

// ------------------------------------------------------------------ search

const search = $("search");
const results = $("results");
let resultItems = [];
let active = -1;

function clearSearch() {
  search.value = "";
  S.matches = null;
  results.hidden = true;
  search.setAttribute("aria-expanded", "false");
}

function runSearch() {
  const q = fold(search.value.trim());
  if (!q) {
    clearSearch();
    paint();
    return;
  }
  const hits = [];
  S.nodes.forEach((n, i) => {
    const t = fold(n.title);
    const at = t.indexOf(q);
    if (at >= 0) hits.push([at === 0 ? 0 : 1, -n.degree, i]);
  });
  hits.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  showResults(
    hits.map((h) => h[2]),
    `No note called "${search.value.trim()}"`,
  );
}

// Lights up these notes and lists the first ones under the search field.
function showResults(indices, emptyText) {
  S.matches = new Set(indices);
  if (S.selected >= 0) select(-1, { keepCamera: true });
  resultItems = indices.slice(0, 8);
  active = resultItems.length ? 0 : -1;
  results.replaceChildren(
    ...(resultItems.length
      ? resultItems.map((i, k) => {
          const n = S.nodes[i];
          const lobe = S.lobes[n.lobeIdx];
          const li = el("li", { role: "option", id: `r${k}` }, el("span", { className: "dot" }), el("span", { className: "name" }, n.title), el("small", {}, lobe?.title || ""));
          li.querySelector(".dot").style.color = lobe?.color || LOOSE_COLOR;
          li.addEventListener("mousedown", (e) => {
            e.preventDefault();
            choose(i);
          });
          return li;
        })
      : [el("li", { className: "empty" }, emptyText)]),
  );
  highlightResult();
  results.hidden = false;
  search.setAttribute("aria-expanded", "true");
  paint();
}

function highlightResult() {
  [...results.children].forEach((li, k) => li.setAttribute("aria-selected", String(k === active)));
  search.setAttribute("aria-activedescendant", active >= 0 ? `r${active}` : "");
}

function choose(i) {
  clearSearch();
  search.blur();
  select(i);
}

search.addEventListener("input", runSearch);
search.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!resultItems.length) return;
    active = (active + (e.key === "ArrowDown" ? 1 : -1) + resultItems.length) % resultItems.length;
    highlightResult();
  } else if (e.key === "Enter" && active >= 0) {
    choose(resultItems[active]);
  } else if (e.key === "Escape") {
    clearSearch();
    paint();
    search.blur();
  }
});

// ------------------------------------------------------------------ tools and keys

function setTool(id, on) {
  $(id).setAttribute("aria-pressed", String(on));
}
function applyView() {
  bloom.enabled = view.glow;
  controls.autoRotate = view.spin;
  setTool("tool-glow", view.glow);
  setTool("tool-labels", view.labels);
  setTool("tool-spin", view.spin);
  localStorage.setItem("rubai.brain.glow", view.glow ? "on" : "off");
  localStorage.setItem("rubai.brain.labels", view.labels ? "on" : "off");
  localStorage.setItem("rubai.brain.spin", view.spin ? "on" : "off");
}
$("tool-glow").addEventListener("click", () => { view.glow = !view.glow; applyView(); });
$("tool-labels").addEventListener("click", () => { view.labels = !view.labels; applyView(); });
$("tool-spin").addEventListener("click", () => { view.spin = !view.spin; applyView(); });
$("tool-home").addEventListener("click", () => { select(-1); focusLobe(null); });
$("inspector-close").addEventListener("click", () => select(-1));

document.addEventListener("keydown", (e) => {
  if (e.target instanceof HTMLInputElement) return;
  if (e.key === "/") {
    e.preventDefault();
    search.focus();
  } else if (e.key === "Escape") {
    if (S.selected >= 0) select(-1);
    else if (S.focusLobe !== null) focusLobe(null);
  } else if (e.key === "l" || e.key === "L") $("tool-labels").click();
  else if (e.key === "g" || e.key === "G") $("tool-glow").click();
  else if (e.key === "s" || e.key === "S") $("tool-spin").click();
  else if (e.key === "0") $("tool-home").click();
});

// ------------------------------------------------------------------ data

const syncButton = $("sync");
let polling = null;

function showStatus(status, graph) {
  const line = $("sync-line");
  const syncing = status.state === "syncing";
  const problem = status.configured && (status.state === "error" || status.state === "empty");
  line.classList.toggle("error", status.state === "error");
  line.classList.toggle("warn", status.state === "empty");
  syncButton.disabled = syncing;
  $("sync-label").textContent = syncing ? "Syncing" : "Sync Notion";
  $("progress").hidden = !syncing;
  const where = status.workspace ? ` (${status.workspace})` : "";
  if (syncing) {
    const pct = status.total ? Math.round((status.done / status.total) * 100) : 4;
    $("progress-bar").style.width = `${pct}%`;
    line.textContent = status.total ? `${status.message}: ${status.done} of ${status.total} pages` : status.message;
  } else if (status.state === "error") {
    line.textContent = "The Notion sync failed.";
  } else if (status.state === "empty") {
    line.textContent = `No page is shared with ${status.connection || "R.U.B.A.I"} yet${where}.`;
  } else if (!status.configured) {
    line.textContent = "Sample brain. Connect Notion to see your own notes.";
  } else if (graph) {
    line.textContent = `Synced with Notion${where} ${ago(status.synced_at || graph.synced_at)}`;
  } else {
    line.textContent = "Your notes appear after the first sync.";
  }

  // The setup panel explains what to fix when something is wrong.
  const box = $("setup-problem");
  box.hidden = !problem;
  box.textContent = problem ? status.message : "";
  box.classList.toggle("error", status.state === "error");
  $("setup-intro").hidden = problem;
  $("setup-sync").hidden = !problem;
  // Nothing shared yet: the message says what to do, the setup steps are done.
  $("setup").querySelector("ol").hidden = status.state === "empty";
  $("setup-title").textContent =
    status.state === "empty" ? "Share your pages with R.U.B.A.I" : status.state === "error" ? "Notion could not be read" : "Connect your Notion";
  if (problem) $("setup").hidden = false;
  else if (status.configured && !syncing) $("setup").hidden = true;
}

async function poll() {
  clearTimeout(polling);
  const status = await fetch("/api/brain/status").then((r) => r.json());
  if (status.state === "syncing") {
    showStatus(status, S.graph);
    polling = setTimeout(poll, 1200);
    return;
  }
  start(false);
}

async function refresh() {
  const res = await fetch("/api/brain/refresh", { method: "POST" });
  if (!res.ok) {
    const { detail } = await res.json().catch(() => ({}));
    showStatus({ state: "error", message: detail || "The sync could not start." });
    if (res.status === 400) $("setup").hidden = false;
    return;
  }
  showStatus(await res.json(), S.graph);
  poll();
}
syncButton.addEventListener("click", refresh);
$("setup-sync").addEventListener("click", refresh);
$("setup-close").addEventListener("click", () => {
  $("setup").hidden = true;
});

async function start(firstTime = true) {
  let data;
  try {
    data = await fetch("/api/brain").then((r) => r.json());
  } catch {
    data = { status: { configured: false, state: "idle" }, graph: null };
  }
  const { status, graph } = data;
  const real = graph && graph.nodes.length;
  if (real && (firstTime || graph.synced_at !== S.graph?.synced_at)) load(graph);
  else if (!real && !S.graph) load(sampleGraph());
  if (firstTime) $("setup").hidden = status.configured;
  showStatus(status, real ? graph : null);
  syncButton.hidden = !status.configured;
  if (status.state === "syncing") poll();
  else if (firstTime && status.configured && !real && status.state !== "error") refresh();
}

// ------------------------------------------------------------------ voice commands

// Used by brain-voice.js and common.js: "find Lab 7 DNS in the brain" opens
// this page and flies to the note. Right after loading, the neurons are
// still moving: the camera waits until they settle.
const waiting = [];

function whenSettled(fn) {
  waiting.push(fn);
}

function applyFocus({ id, focus, query, candidates }) {
  id = id || focus;
  $("setup").hidden = true;
  const i = id ? S.byId.get(id) : undefined;
  if (i !== undefined) {
    clearSearch();
    select(i);
  } else if (candidates?.length) {
    // R.U.B.A.I hesitates: light up the notes it thinks of, best first.
    search.value = query || "";
    showResults(
      candidates.map((c) => S.byId.get(c)).filter((k) => k !== undefined),
      "No matching note",
    );
  } else if (query) {
    search.value = query;
    runSearch();
  }
}

window.rubaiBrain = {
  focus: (id, query) => whenSettled(() => applyFocus({ id, query })),
  show: (cmd) => whenSettled(() => applyFocus(cmd)),
  search: (query) => whenSettled(() => applyFocus({ query })),
  sync: () => refresh(),
  // What the user sees, in one line for the AI.
  state() {
    const note = S.nodes?.[S.selected];
    const lobe = S.focusLobe !== null ? S.lobes?.[S.focusLobe] : null;
    return `page=brain; note=${note ? `"${note.title}" (id ${note.id})` : "none"}; lobe=${lobe ? lobe.title : "none"}`;
  },
  view(tool, on) {
    if (tool === "home") {
      select(-1);
      focusLobe(null);
    } else if (tool === "close") {
      select(-1);
    } else if (tool in view) {
      view[tool] = on;
      applyView();
    }
  },
  lobe: (id) => whenSettled(() => S.lobeIndex.has(id) && focusLobe(S.lobeIndex.get(id))),
  // Opens the selected note in Notion; false when no note is selected.
  openNotion() {
    const node = S.nodes[S.selected];
    if (!node?.url || S.graph?.sample) return false;
    return !!window.open(node.url, "_blank", "noopener");
  },
};

// ------------------------------------------------------------------ loop

function resize() {
  const w = innerWidth;
  const h = innerHeight;
  renderer.setSize(w, h, false);
  composer.setSize(w, h);
  bloom.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
addEventListener("resize", resize);
resize();

const timer = new THREE.Timer();
let pulseTimer = 0;
function frame(now) {
  requestAnimationFrame(frame);
  timer.update(now);
  const dt = Math.min(timer.getDelta(), 0.05);
  const time = timer.getElapsed();
  if (!S.graph) return;

  // Right after loading the neurons still move: voice commands wait.
  if (waiting.length && (S.alpha <= 0.01 || now - S.born > 8000)) {
    waiting.splice(0).forEach((fn) => fn());
  }

  if (S.alpha > 0.01) {
    // As many layout steps as fit in a few milliseconds.
    const until = performance.now() + 7;
    let steps = 0;
    do tick(); while (++steps < 6 && S.alpha > 0.01 && performance.now() < until);
    writePositions();
  }

  // Entrance: the dust fades in while a light sweeps front to back.
  const since = (now - S.born) / 1000;
  shell.material.uniforms.uOpacity.value = Math.min(1, since / 2.2);
  shell.material.uniforms.uScan.value = REDUCED ? -2 : 1.3 - since * 0.9;
  nodePoints.material.uniforms.uScan.value = shell.material.uniforms.uScan.value;
  pulsePoints.material.uniforms.uOpacity.value = Math.min(1, Math.max(0, since - 1.5));
  for (const obj of S.objects) obj.material.uniforms && (obj.material.uniforms.uTime.value = time);

  // Pulses hop from neuron to neuron.
  const pp = pulsePoints.geometry.attributes.position.array;
  const pc = pulsePoints.geometry.attributes.color.array;
  const out = nodePoints.geometry.attributes.position.array;
  const lit = visibleSet();
  S.pulses.forEach((p, k) => {
    const l = S.links[p.link];
    const from = p.forward ? l.a : l.b;
    const to = p.forward ? l.b : l.a;
    p.t += dt * p.speed * (REDUCED ? 0.3 : 1);
    if (p.t >= 1) {
      Object.assign(p, p.hops < 5 && Math.random() < 0.8 ? { ...newPulse(Math.random, to), hops: p.hops + 1 } : newPulse());
      p.t = 0;
      return;
    }
    for (let c = 0; c < 3; c++) pp[k * 3 + c] = out[from * 3 + c] + (out[to * 3 + c] - out[from * 3 + c]) * p.t;
    const on = !lit || (lit.has(from) && lit.has(to));
    const col = S.nodes[to].color;
    const fade = on ? Math.sin(p.t * Math.PI) : 0;
    pc[k * 3] = (0.5 + col.r * 0.5) * fade;
    pc[k * 3 + 1] = (0.5 + col.g * 0.5) * fade;
    pc[k * 3 + 2] = (0.5 + col.b * 0.5) * fade;
  });
  pulsePoints.geometry.attributes.position.needsUpdate = true;
  pulsePoints.geometry.attributes.color.needsUpdate = true;

  controls.autoRotate = view.spin && !S.fly && S.selected < 0 && now > spinPausedUntil;
  stepFly(now);
  controls.update();
  pulseTimer += dt;
  if (pulseTimer > 0.06) {
    pulseTimer = 0;
    updateHover();
  }
  composer.render();
  updateLabels();
}

applyView();
start();
requestAnimationFrame(frame);
