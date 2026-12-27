"use strict";

/* The Mapping page: zones on a canvas, layers, files, and finding zones. Setlists have their own file, and so has what fingers and the mouse do on the canvas. */

const SVG = "http://www.w3.org/2000/svg";
const COLORS = ["#62b0f0", "#f07fa8", "#8edb8a", "#c7a2ff", "#f5d060", "#55d3c8", "#ff9466", "#aab9ff", "#d9e07a", "#f79ae0", "#9fd3e8", "#d8b48c"];
const SHAPE_NAMES = { rectangle: "Rectangle", ellipse: "Ellipse", polygon: "Polygon" };
const PATH_NAMES = { line: "Line", circle: "Circle", square: "Square", eight: "Figure 8", wave: "Wave" };
const WAY_NAMES = { loop: "Loop", back: "Back and forth", again: "One way" };
const WAY_HELP = { loop: "Around and around. The last point leads to the first.", back: "To the end of the path, and back.", again: "To the end of the path, then from the start again." };
const FACING_NAMES = { still: "Upright", along: "Along the path", spin: "Spin" };
const LAPS = { seconds: [0.5, 1, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600], bars: [0.25, 0.5, 1, 2, 4, 8, 16, 32, 64] };
const MOST_STOPS = 24, MOST_CORNERS = 32, MOST_ZONES = 32;
const FIT_NAMES = { window: "Window", cover: "Fill", contain: "Whole", stretch: "Stretch" };
const FIT_HELP = {
  window: "The zone is a window. Several zones show parts of one large picture.",
  cover: "The picture fills the zone. What does not fit is cut off.",
  contain: "The whole picture is visible. The rest of the zone stays empty.",
  stretch: "The picture is pulled to the size of the zone.",
};
const BLEND_NAMES = { normal: "Normal", add: "Add", screen: "Screen", multiply: "Multiply", lighten: "Lighten", darken: "Darken", subtract: "Subtract", exclusion: "Exclusion" };
const BLEND_HELP = {
  normal: "Covers the layers below.", add: "Adds its light to the layers below. Black is invisible.",
  screen: "Like Add, but softer in bright places.", multiply: "Darkens the layers below. White is invisible.",
  lighten: "Of both pictures, the brighter one in each place.", darken: "Of both pictures, the darker one in each place.",
  subtract: "Takes its light away from the layers below. Black is invisible.", exclusion: "White turns the colors below into their opposite. Black is invisible.",
};
const CONTENT_NAMES = { show: "Show", visual: "Visual", setlist: "Setlist", picture: "Picture", video: "Film", color: "Color", black: "Mask" };

let plan = null;            // the last answer of /api/mapping, with the changes of this page
let live = {};              // what the stage reports: load, crowded, layers
let zoneId = "", corner = null, stop = null, part = "zones", openLayer = "";
let snapping = true, room = true, gestures = 0, sent = 0;
const holding = new Map();  // what each finger and the mouse is on, by the number of the pointer
let offers = null;          // proposed zones: { revision, zones, taken }
const ONLY_SHAPES = "Light only falls on your shapes now. Undo brings the whole picture back.";
const batches = [];         // edits, and other requests, that the studio does not know yet
let staysOff = false;       // whether somebody has switched the mapping off on this page, so that a change does not switch it on
const SEEN = ["form", "reform", "travel", "setlist", "load"];      // requests that change what the zones show
let forms = null;           // the ready shapes: { figures, letters, most }
const words = new Map();    // the outlines of texts, as far as they are known

/* ---------- small helpers ---------- */
function el(tag, attributes = {}, ...children) {
  const { style, data, svg, ...rest } = attributes;
  const node = svg ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [name, value] of Object.entries(rest)) {
    if (name.startsWith("on")) node[name.toLowerCase()] = value;
    else if (value === false || value === null || value === undefined) continue;
    else if (!svg && name in node && !name.startsWith("aria")) node[name] = value;
    else node.setAttribute(name, value);
  }
  Object.assign(node.dataset, data || {});
  for (const [name, value] of Object.entries(style || {})) node.style.setProperty(name, value);
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}
const draw = (tag, attributes, ...children) => el(tag, { ...attributes, svg: true }, ...children);
const press = (label, onClick, more = {}) => el("button", { type: "button", onClick, textContent: label, ...more, data: { key: more.key || label } });
const choose1 = (names, value, onPick, key) => el("div", { className: "choice", role: "group" },
  Object.entries(names).map(([id, label]) => press(label, () => onPick(id), { "aria-pressed": String(id === value), key: `${key} ${id}` })));
const copy = (value) => JSON.parse(JSON.stringify(value));

function fader(label, value, onSlide, key, show = (v) => `${Math.round(v * 100)} %`) {
  const gesture = `fader ${key} ${gestures += 1}`;
  const output = el("output", { textContent: show(value) });
  const input = el("input", { type: "range", min: 0, max: 1, step: 0.01, data: { key } });
  input.value = value;
  input.oninput = () => { output.textContent = show(Number(input.value)); onSlide(Number(input.value), gesture); };
  return el("label", { className: "fader" }, `${label} `, output, input);
}

const tick = (label, on, onTick, key) => {
  const input = el("input", { type: "checkbox", data: { key } });
  input.checked = on;
  input.onchange = () => onTick(input.checked);
  return el("label", { className: "switch" }, `${label} `, input);
};

const named = (value, onName, key) => {
  const input = el("input", { type: "text", maxLength: 40, value, "aria-label": "Name", autocomplete: "off", data: { key } });
  input.onchange = () => { if (input.value.trim()) onName(input.value.trim()); else input.value = value; };
  input.onkeydown = (e) => { if (e.key === "Enter") input.blur(); };
  return input;
};

/* Fills a box again, unless somebody is using something in it. The focus stays where it was, and it only comes to a fader after the first step of the mouse. */
function fill(box, known, make) {
  const active = document.activeElement, inside = box.contains(active);
  if (box.dataset.known === known) return;
  if ([...holding.values()].some((target) => box.contains(target)) || inside && active.matches("input[type=text], input[type=number], input[type=search]")) return;
  const key = inside ? active.dataset.key : "";
  box.dataset.known = known;
  box.replaceChildren(...[make()].flat().filter(Boolean));
  if (key) all("[data-key]", box).find((node) => node.dataset.key === key)?.focus({ preventScroll: true });
}

/* ---------- the studio ---------- */
async function loadMapping() {
  if (!forms) get("/api/forms").then((answer) => { forms = answer; drawMapping(); }).catch(() => { /* the next look tries again */ });
  try {
    const report = await get("/api/mapping");
    if (!plan || !busy()) take(report);     // or the next look does it, once nobody holds a zone
  } catch { /* the next look tries again */ }
}

function take(report) {
  letGo();
  plan = { ...plan, ...report };
  if (zoneId && !zone(zoneId)) { zoneId = ""; corner = stop = null; }
  const found = plan.finder;
  if (found.revision && found.revision !== offers?.revision) {
    const fresh = offers !== null;
    offers = { revision: found.revision, zones: fresh ? found.proposals : [], taken: new Set(found.proposals.map((_, i) => i)) };
    if (fresh) {
      toast(found.proposals.length ? `${shapesOf(found.proposals.length)} found` : "No shapes found. You can draw them on the picture of the room.");
      part = "zones";
      zoneId = "";
      corner = stop = null;
    }
  } else offers ??= { revision: found.revision, zones: [], taken: new Set() };
  drawMapping();
}

/* Whoever changes something wants to see it: the first change of a gesture switches the mapping on. Not if somebody has just switched it off here. */
function comeOn(gesture) {
  const goesOn = gesture && gesture === comeOn.gesture;
  comeOn.gesture = gesture;
  if (goesOn || staysOff || !plan || plan.on) return false;
  plan.on = true;
  batches.push({ gesture: "", request: { action: "switch", on: true, brief: true } });
  toast("Mapping is on");
  return true;
}

/* Changes the mapping here at once, and in the studio soon. Edits of one gesture are undone together. */
function edit(edits, gesture = `step ${gestures += 1}`) {
  comeOn(gesture);
  for (const change of edits) apply(plan.mapping, change);
  let batch = batches.at(-1);
  if (!batch || batch.gesture !== gesture) batches.push(batch = { gesture, edits: [] });
  for (const change of edits) {
    const same = !change.do && batch.edits.slice(batch.edits.findLastIndex((each) => each.do) + 1).find((each) => each.id === change.id && each.part === change.part);
    if (same) Object.assign(same.value, copy(change.value));
    else batch.edits.push(copy(change));
  }
  drawMapping();
  pump();
}

async function pump() {
  if (pump.busy || !batches.length) return;
  pump.busy = true;
  await new Promise((done) => { setTimeout(done, Math.max(0, 60 - (Date.now() - sent))); });
  const { gesture, edits, request } = batches.shift();
  sent = Date.now();
  const result = await post("/api/mapping", request || { action: "edit", gesture, edits, brief: Boolean(busy() || holding.size || batches.length) });
  pump.busy = false;
  if (result.error) {
    letGo();
    batches.length = 0;
    explain(result.error);
    loadMapping();
  } else if (!result.mapping) noted(result);
  else if (!batches.length && !busy()) take(result);
  pump();
}

/* A short answer: only what has changed with this request. If somebody else has changed something in between, the revision stays the old one, and so the next look reads everything. */
function noted({ before, made, ok, ...state }) {
  if (before !== plan.revision) delete state.revision;
  Object.assign(plan, state);
  if (!busy() && !batches.length) drawMapping();
}

function apply(mapping, { part: list, id, do: what = "set", value = {}, to }) {
  const things = mapping[list], at = things.findIndex((thing) => thing.id === id);
  if (what === "add") things.splice(to ?? things.length, 0, { ...defaults[list], ...value, id });
  else if (at < 0) return;
  else if (what === "delete") {
    things.splice(at, 1);
    if (list === "layers") for (const each of mapping.zones) each.layers = each.layers.filter((layer) => layer !== id);
  } else if (what === "move") things.splice(to, 0, ...things.splice(at, 1));
  else Object.assign(things[at], value);
}
const defaults = {
  layers: { name: "Layer", content: { kind: "show", key: "", name: "", color: [255, 255, 255] }, on: true, opacity: 1, blend: "normal", side: "", move: null, effects: [] },
  zones: { name: "Zone", shape: "rectangle", points: [], frame: null, layers: [], fit: "window", turn: 0, flip: false, soft: 0, outside: false, on: true, opacity: 1,
    figure: "", text: "", path: [], way: "loop", curved: true, facing: "still", lap: 8, lap_unit: "seconds", lead: 0, moves: true },
};
const WHOLE = Object.entries({ ...defaults.zones, name: "Everything", points: [[0, 0], [1, 0], [1, 1], [0, 1]], layers: ["l1"] });

/* The zone from the beginning, as long as it is the only one and nobody has changed it. It covers everything, so nobody could see
   another one that shows the same on top of it. That is why the first shape takes its place. The studio does so too, see ``kept``. */
function untouched() {
  const [first, more] = plan.mapping.zones;
  return first && !more && WHOLE.every(([name, value]) => JSON.stringify(first[name]) === JSON.stringify(value)) ? first : null;
}

const PICTURE = ["fit", "turn", "flip", "soft", "opacity", "outside", "on"], TRAVEL = ["way", "curved", "facing", "lap", "lap_unit", "lead", "moves"];

/* A button that brings back the defaults of these settings. */
function backToDefaults(kind, each, names, set, key) {
  const first = Object.fromEntries(names.map((name) => [name, name === "fit" && formed(each) ? "cover" : defaults[kind][name]]));
  return press("Back to defaults", () => set(first), { disabled: names.every((name) => each[name] === first[name]), key });
}

async function act(action, data = {}) {
  if ((SEEN.includes(action) || action === "effect" && data.layer) && comeOn()) { pump(); await allSent(); }
  const result = await post("/api/mapping", { action, ...data });
  if (result.error) explain(result.error);
  else if (result.mapping) take(result);
  else if (result.revision) noted(result);
  return result.error ? null : result;
}

async function allSent() {
  while (pump.busy || batches.length) await new Promise((done) => { setTimeout(done, 40); });
}

/* The same after everything that is still on its way to the studio. */
async function actThen(action, data) {
  await allSent();
  return act(action, data);
}

/* On or off, by somebody who means it. */
function switchMapping(on) {
  staysOff = !on;
  return act("switch", { on });
}

/* Short things pass by, long ones have to be read. */
function explain(message) {
  if (message.length < 90) toast(message);
  else openDialog("This does not fit", [el("p", { textContent: message }), press("OK", closeDialog, { className: "main" })]);
}

const zone = (id) => plan.mapping.zones.find((each) => each.id === id);
const layer = (id) => plan.mapping.layers.find((each) => each.id === id);
const colorOf = (id) => COLORS[(Number(id.replace(/\D/g, "")) + 11) % COLORS.length];
const freeId = (letter, list) => { for (let i = 1; ; i += 1) if (!list.some((thing) => thing.id === letter + i)) return letter + i; };
const setZone = (id, value, gesture) => edit([{ part: "zones", id, value }], gesture);
const setLayer = (id, value, gesture) => edit([{ part: "layers", id, value }], gesture);

function thumbOf(content, id) {
  if (["show", "visual", "setlist"].includes(content.kind)) {
    const number = live.layers?.[id]?.id ?? (content.kind === "show" ? status.show?.id : null);
    return number ? `/light/${number}.jpg` : content.kind === "visual" ? `/light/key/${content.key}.jpg` : "";
  }
  return ["picture", "video"].includes(content.kind) ? `/media/${encodeURIComponent(content.key)}` : "";
}
const cssColor = ([r, g, b]) => `rgb(${r} ${g} ${b})`;

/* ---------- geometry ---------- */
const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
function convex(points) {
  const turns = points.map((p, i) => side(p, points[(i + 1) % points.length], points[(i + 2) % points.length]));
  return turns.every((t) => t > 1e-5) || turns.every((t) => t < -1e-5);
}
function crossing(points) {
  const n = points.length;
  for (let i = 0; i < n; i += 1) {
    for (let j = i + 2; j < n; j += 1) {
      if ((j + 1) % n === i) continue;
      const [a, b, c, d] = [points[i], points[i + 1], points[j], points[(j + 1) % n]];
      if (side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0) return true;
    }
  }
  return false;
}
const good = (shape, points) => (shape === "polygon" ? !crossing(points) : convex(points));
const middle = (points) => [0, 1].map((i) => points.reduce((sum, p) => sum + p[i], 0) / points.length);
const clamp = (value) => Math.min(1.5, Math.max(-0.5, value));
const short = (value) => Math.round(value * 1e5) / 1e5;

/* Where a place in the unit square comes to lie between four corners. */
function perspective(points) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = points;
  const [dx1, dx2, dx3, dy1, dy2, dy3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3, y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
  const all4 = dx1 * dy2 - dx2 * dy1, g = (dx3 * dy2 - dx2 * dy3) / all4, h = (dx1 * dy3 - dx3 * dy1) / all4;
  return ([u, v]) => {
    const w = g * u + h * v + 1;
    return [((x1 - x0 + g * x1) * u + (x3 - x0 + h * x3) * v + x0) / w, ((y1 - y0 + g * y1) * u + (y3 - y0 + h * y3) * v + y0) / w];
  };
}
const ROUND = Array.from({ length: 48 }, (_, i) => [0.5 + Math.cos(i * Math.PI / 24) / 2, 0.5 + Math.sin(i * Math.PI / 24) / 2]);
const formed = ({ shape }) => shape === "figure" || shape === "text";

/* The outline of a ready shape or a text in the unit square. A new text comes from the studio, and until then it is a box. */
function formOf({ shape, figure, text: letters }) {
  if (shape === "figure") return forms?.figures[figure]?.lines;
  if (!words.has(letters)) {
    words.set(letters, null);
    get(`/api/word?text=${encodeURIComponent(letters)}`).then((answer) => { words.set(letters, answer.lines); drawMapping(); }).catch(() => words.delete(letters));
  }
  return words.get(letters);
}

/* The closed lines around what is lit in a zone. */
function outlines(each) {
  if (each.shape === "polygon" || each.shape === "rectangle") return [each.points];
  const rings = each.shape === "ellipse" ? [ROUND] : formOf(each);
  return rings ? rings.map((ring) => ring.map(perspective(each.points))) : [each.points];
}
const spot = ([x, y]) => `${(x * WIDE).toFixed(1)} ${(y * HIGH).toFixed(1)}`;
const area = (rings) => rings.map((ring) => `M${ring.map(spot).join("L")}Z`).join("");

/* The path of a zone. Curves are those of the studio, see paths.py. */
function route({ path, way, curved }) {
  const n = path.length, closed = way === "loop", at = (i) => (closed ? path[(i + n) % n] : path[Math.min(n - 1, Math.max(0, i))]);
  let d = `M${spot(path[0])}`;
  for (let i = 0; i < (closed ? n : n - 1); i += 1) {
    const [before, from, to, after] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    d += curved && n > 2 ? `C${spot(from.map((v, axis) => v + (to[axis] - before[axis]) / 6))} ${spot(to.map((v, axis) => v - (after[axis] - from[axis]) / 6))} ${spot(to)}` : `L${spot(to)}`;
  }
  return d;
}
const line = (points) => points.map(([x, y]) => `${(x * WIDE).toFixed(1)},${(y * HIGH).toFixed(1)}`).join(" ");

/* ---------- the canvas ---------- */
function drawCanvas() {
  const scale = scaleOf(), found = plan.finder.revision, handles = [];
  const parts = [draw("rect", { class: "ground", x: 0, y: 0, width: WIDE, height: HIGH })];
  if (room && found) parts.push(draw("image", { href: `/api/found.jpg?${found}`, width: WIDE, height: HIGH, preserveAspectRatio: "none" }));
  else for (let i = 1; i < 16; i += 1) parts.push(draw("path", { class: i === 8 ? "grid middle" : "grid", d: `M${i * WIDE / 16} 0V${HIGH}${i < 9 ? `M0 ${i * HIGH / 9}H${WIDE}` : ""}` }));
  parts.push(...plan.mapping.zones.map(drawZone), ...(offers?.zones || []).map((offer, i) => drawOffer(offer, i, scale)));
  const now = zone(zoneId);
  if (now?.path.length) { parts.push(...drawPath(now, scale)); handles.push(...drawStops(now, scale)); }
  if (now?.shape === "polygon") handles.push(...dots(now.points, true).map(([i, at]) => drawDot(at, scale, { "data-add": i })));
  for (const each of plan.mapping.zones) if (each === now || hands.on(each.id).length) handles.push(...drawCorners(each, scale));
  for (const [axis, value] of guides) parts.push(draw("path", { class: "guide", d: axis ? `M${-RIM} ${value * HIGH}H${WIDE + RIM}` : `M${value * WIDE} ${-RIM}V${HIGH + RIM}` }));
  canvas.setAttribute("viewBox", `${view.x - RIM} ${view.y - RIM} ${(WIDE + 2 * RIM) / view.k} ${(HIGH + 2 * RIM) / view.k}`);
  canvas.style.setProperty("--thin", `${1 / view.k}px`);
  // What can be seen, for something that lies behind the canvas: the upper left corner as parts of its width and height, and how much larger it is.
  for (const [name, value] of [["x", view.x / (WIDE + 2 * RIM)], ["y", view.y / (HIGH + 2 * RIM)], ["k", view.k]]) canvas.parentNode.style.setProperty(`--view-${name}`, value);
  canvas.replaceChildren(draw("g", { id: "map-scene", class: "map-scene" }, ...parts), ...handles);
  text("map-zoom", view.k > 1 ? "Whole picture" : "Zoom");
  drawLoupes();
}

const inHand = (id, kind, place) => hands.on(id).some((grip) => grip.kind === kind && grip.place === place);
const placed = ([x, y]) => ({ cx: x * WIDE, cy: y * HIGH });

/* Each corner can be taken in a circle that is large enough for a finger. */
function drawCorners(each, scale) {
  return each.points.flatMap((point, i) => [draw("circle", { class: "reach", ...placed(point), r: CORNER * scale, "data-corner": i }),
    draw("circle", { class: each.id === zoneId && i === corner || inHand(each.id, "corner", i) ? "corner chosen" : "corner", ...placed(point), r: 9 * scale, "data-corner": i })]);
}

const drawDot = (at, scale, data) => draw("circle", { class: "add", ...placed(at), r: 7 * scale, ...data });

/* The path of the chosen zone, and a light that shows how fast it goes. */
function drawPath(now, scale) {
  const { way } = now, d = route(now), parts = [draw("path", { class: "path under", d }), draw("path", { class: "path", d })];
  if (now.moves && now.lap_unit === "seconds") {
    parts.push(draw("circle", { class: "runner", r: 6 * scale }, draw("animateMotion", { path: d, dur: `${now.lap}s`, begin: `${-now.lead * now.lap}s`, repeatCount: "indefinite", calcMode: "linear",
      ...(way === "back" ? { keyPoints: "0;1;0", keyTimes: "0;0.5;1" } : { keyPoints: "0;1", keyTimes: "0;1" }) })));
  }
  return parts;
}

/* The points of a path, and small dots that add more. */
function drawStops({ id, path, way }, scale) {
  return [...path.length < MOST_STOPS ? dots(path, way === "loop").map(([i, at]) => drawDot(at, scale, { "data-add-stop": i })) : [], ...path.flatMap((point, i) => {
    const at = placed(point);
    return [draw("circle", { class: "reach", ...at, r: SPOT * scale, "data-stop": i }), draw("circle", { class: `stop${i === stop || inHand(id, "stop", i) ? " chosen" : ""}`, ...at, r: 10 * scale }),
      draw("text", { class: "stop-name", x: at.cx, y: at.cy + 4.5 * scale, "text-anchor": "middle", "font-size": 13 * scale }, String(i + 1))];
  })];
}

/* As much of a name as has room in the width of a zone. A letter is about half as wide as it is high. */
function fitting(name, wide, size) {
  const most = Math.floor(wide / size / 0.5);
  return name.length <= most ? name : most < 3 ? "" : `${name.slice(0, most - 1).trimEnd()}…`;
}

function drawZone(each) {
  const shown = each.layers.map(layer).filter((one) => one && one.on), top = plan.mapping.layers.filter((one) => shown.includes(one)).at(-1);
  const color = top ? colorOf(top.id) : "#8a857c", d = area(outlines(each)), [x, y] = middle(each.points), clip = `clip-${each.id}`;
  const source = top && each.on ? thumbOf(top.content, top.id) : "", xs = each.points.map((p) => p[0] * WIDE), ys = each.points.map((p) => p[1] * HIGH);
  const seen = each.fit === "window" ? [0, 0, WIDE, HIGH] : [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  const flat = top?.content.kind === "color" ? cssColor(top.content.color) : top?.content.kind === "black" ? "#000" : color;
  return draw("g", { class: `zone${each.id === zoneId ? " chosen" : ""}${each.on ? "" : " off"}`, "data-zone": each.id },
    draw("clipPath", { id: clip }, draw("path", { d, "clip-rule": "evenodd" })),
    source && draw("image", { href: source, x: seen[0], y: seen[1], width: seen[2], height: seen[3], "clip-path": `url(#${clip})`, opacity: room && plan.finder.revision ? 0.55 : 0.6,
      preserveAspectRatio: { cover: "xMidYMid slice", contain: "xMidYMid meet" }[each.fit] || "none" }),
    draw("path", { class: "shape", d, fill: flat, "fill-rule": "evenodd", "fill-opacity": source ? 0.12 : 0.4, stroke: color }),
    formed(each) && draw("polygon", { class: "box", points: line(each.points), stroke: color }),
    !(each.shape === "text" && each.name === each.text) && draw("text", { x: x * WIDE, y: y * HIGH, "text-anchor": "middle", "font-size": 15 * scaleOf() }, fitting(each.name, Math.min(WIDE + RIM, Math.max(...xs)) - Math.max(-RIM, Math.min(...xs)), 15 * scaleOf())));
}

/* A shape that the camera has found, with its number in one of its corners, where it does not cover the name of a zone. */
function drawOffer(offer, i, scale) {
  const [ring] = outlines(offer), at = [WIDE, HIGH], mid = middle(ring).map((value, axis) => value * at[axis]), corners = ring.map((point) => point.map((value, axis) => value * at[axis]));
  const first = corners.reduce((best, each) => (each[0] + each[1] < best[0] + best[1] ? each : best)), way = Math.min(0.5, 30 * scale / Math.max(1, apart(first, mid)));
  const [x, y] = first.map((value, axis) => value + (mid[axis] - value) * way);
  return draw("g", { class: "offer", "data-offer": i, "aria-pressed": String(offers.taken.has(i)) }, draw("polygon", { class: "under", points: line(ring) }), draw("polygon", { points: line(ring) }),
    draw("circle", { cx: x, cy: y, r: 15 * scale }), draw("text", { x, y: y + 6 * scale, "text-anchor": "middle", "font-size": 18 * scale }, String(i + 1)));
}

/* A little further or less far, so that one of the points of a zone meets an edge, a middle or a corner of another zone, if it is close. ``more`` are other places that it may meet. */
function snap(id, points, by, more) {
  if (!snapping || free) return by;
  const reach = 9 * scaleOf(), others = [...plan.mapping.zones.filter((each) => each.id !== id).flatMap((each) => each.points), ...more];
  return by.map((distance, axis) => {
    const size = [WIDE, HIGH][axis], lines = [0, 0.5, 1, ...others.map((point) => point[axis])];
    let best = reach / size, result = distance;
    for (const point of points) for (const value of lines) {
      const gap = value - point[axis] - distance;
      if (Math.abs(gap) < Math.abs(best)) { best = gap; result = distance + gap; }
    }
    if (result !== distance || Math.abs(best) < 1e-6) guides.push(...points.map((point) => point[axis] + result).filter((value) => lines.some((each) => Math.abs(each - value) < 1e-6)).map((value) => [axis, value]));
    return result;
  });
}

const placeOf = ({ points, frame, path }) => copy({ points, frame, path });

/* What is different after a corner, a point of the path or everything has moved. The path begins where the zone is, so its first point takes the zone along. */
function shifted({ points, frame, path }, kind, place, by) {
  const go = (point) => point.map((value, axis) => short(clamp(value + by[axis]))), only = (list) => list.map((point, i) => (i === place ? go(point) : point));
  if (kind === "corner") return { points: only(points) };
  if (kind === "stop" && place) return { path: only(path) };
  return { points: points.map(go), frame: frame && frame.map(go), path: kind === "stop" ? only(path) : path.map(go) };
}

/* Shapes that no projector can show are left out. */
function putPoints(value, gesture) {
  const now = zone(zoneId);
  if (good(now.shape, value.points || now.points)) setZone(zoneId, value, gesture);
}

/* Turns the zone by degrees around its middle, and makes it larger or smaller. */
function turnZone(degrees, grow) {
  const { points, frame } = zone(zoneId), [x, y] = middle(points), cos = Math.cos(degrees * Math.PI / 180) * grow, sin = Math.sin(degrees * Math.PI / 180) * grow;
  const go = (point) => {
    const across = (point[0] - x) * WIDE, down = (point[1] - y) * HIGH;
    return [x + (cos * across - sin * down) / WIDE, y + (sin * across + cos * down) / HIGH].map(short);
  };
  const value = { points: points.map(go), frame: frame && frame.map(go) };
  if (value.points.flat().every((place) => place >= -0.5 && place <= 1.5)) putPoints(value, soon("turn"));
}

/* The name of a gesture that lasts until a short rest, so that one undo takes back all of it. */
function soon(what) {
  if (soon.of !== `${what} ${zoneId} ${corner} ${stop}` || Date.now() - soon.at > 1500) soon.gesture = `${what} ${gestures += 1}`;
  Object.assign(soon, { of: `${what} ${zoneId} ${corner} ${stop}`, at: Date.now() });
  return soon.gesture;
}

function nudge(x, y, step = 1) {
  if (!zoneId) return;
  putPoints(shifted(zone(zoneId), corner !== null ? "corner" : stop !== null ? "stop" : "zone", corner ?? stop, [x * step / WIDE, y * step / HIGH]), soon("nudge"));
  if (stop === null && Date.now() - (nudge.told || 0) > 700) { nudge.told = Date.now(); act("point", { zone: zoneId, corner }); }
}

function canvasKey(e) {
  const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") act(e.shiftKey ? "redo" : "undo");
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") act("redo");
  else if (!zoneId) return;
  else if (way) nudge(...way, e.shiftKey ? 10 : 1);
  else if (e.key === "Delete" || e.key === "Backspace") removeCornerOrZone();
  else if (e.key === "+" || e.key === "-") turnZone(0, e.key === "+" ? 1.03 : 1 / 1.03);
  else if (e.key === "q" || e.key === "e") turnZone(e.key === "q" ? -2 : 2, 1);
  else if (e.key === "Escape") { if (corner !== null || stop !== null) corner = stop = null; else zoneId = ""; drawMapping(); }
  else return;
  e.preventDefault();
}

/* A corner of a polygon between two others. Returns its number, or null if there are enough. */
function addCorner(at, gesture) {
  const points = copy(zone(zoneId).points);
  if (points.length >= MOST_CORNERS) return null;
  points.splice(at, 0, middle([points[at - 1], points[at % points.length]]));
  setZone(zoneId, { points }, gesture);
  return at;
}

/* ---------- zones ---------- */
const FIRST_PLACE = { polygon: [[0.4, 0.3], [0.6, 0.3], [0.7, 0.5], [0.6, 0.7], [0.4, 0.7], [0.3, 0.5]] };

/* Adds zones, each with what is known about it: its shape at least. Whoever adds them together takes them back together. */
function addZones(wanted, { copies = false } = {}) {
  const first = copies ? null : untouched(), zones = first ? [] : [...plan.mapping.zones], chosen = zone(zoneId);
  const layers = chosen?.layers.length ? [...chosen.layers] : plan.mapping.layers.slice(0, 1).map((each) => each.id);
  const edits = first ? [{ part: "zones", do: "delete", id: first.id }] : [];
  for (const facts of wanted) {
    const id = freeId("z", zones), n = zones.length % 5 * 0.04, points = (FIRST_PLACE[facts.shape] || [[0.3, 0.25], [0.7, 0.25], [0.7, 0.75], [0.3, 0.75]]).map(([x, y]) => [x + n, y + n]);
    zones.push({ id });
    edits.push({ part: "zones", do: "add", id, value: { ...defaults.zones, name: `${SHAPE_NAMES[facts.shape]} ${id.slice(1)}`, points, layers, ...facts, id: undefined } });
  }
  zoneId = wanted.length === 1 ? zones.at(-1).id : "";
  corner = stop = null;
  part = "zones";
  edit(edits);
  if (first) toast(ONLY_SHAPES);
}

function removeCornerOrZone() {
  const now = zone(zoneId);
  if (stop !== null) removeStop();
  else if (corner !== null && now.shape === "polygon" && now.points.length > 3) {
    const points = now.points.filter((_, i) => i !== corner);
    if (good("polygon", points)) { corner = stop = null; setZone(zoneId, { points }); }
  } else if (corner === null) {
    const id = zoneId;
    zoneId = "";
    edit([{ part: "zones", do: "delete", id }]);
  } else toast("This shape needs all of its corners. Press Escape first to delete the whole zone.");
}

/* One more zone from the ready shapes and letters. The studio finds its place, and puts a letter next to the last one. */
async function addForm(facts) {
  await allSent();
  const first = untouched(), answer = await act("form", { ...facts, beside: zoneId || null });
  if (!answer) return;
  if (first) toast(ONLY_SHAPES);
  zoneId = answer.made;
  corner = stop = null;
  part = "zones";
  drawMapping();
}

function reshape(now, shape) {
  if (formed(now)) { corner = stop = null; actThen("reform", { zone: now.id, shape }); return; }
  let { points } = now;
  if (shape !== "polygon" && points.length !== 4 || !good(shape, points)) {
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    points = [[left, top], [right, top], [right, bottom], [left, bottom]];
  }
  corner = stop = null;
  setZone(now.id, { shape, points, frame: null });
}

function zonePanel(now) {
  const set = (value, gesture) => setZone(now.id, value, gesture);
  return [
    el("div", { className: "line" }, named(now.name, (name) => set({ name }), "zone name"), press("All zones", () => { zoneId = ""; corner = stop = null; drawMapping(); })),
    showsPanel(now, set),
    el("div", { className: "panel stack" },
      el("h3", { textContent: "Shape" }),
      choose1(SHAPE_NAMES, now.shape, (shape) => reshape(now, shape), "shape"),
      el("div", { className: "choice" },
        press(now.shape === "figure" ? `Ready shape: ${forms?.figures[now.figure]?.name || now.figure}` : "Ready shape", () => chooseFigure("Another shape for this zone", (facts) => reform(now, facts)), { "aria-pressed": String(now.shape === "figure"), key: "shape figure" }),
        press(now.shape === "text" ? `Text: ${now.text}` : "Text", () => chooseText("Another text for this zone", now.text, (facts) => reform(now, facts)), { "aria-pressed": String(now.shape === "text"), key: "shape text" })),
      el("div", { className: "arrows" },
        el("p", { textContent: stop !== null ? `Point ${stop + 1} of the path.` : corner === null ? `Move the zone in small steps. Tap a corner to move only that one.${touching ? " Two fingers turn and size it." : ""}` : `Corner ${corner + 1} of ${now.points.length}. Watch the wall, not this page.` }),
        el("div", { className: "pad" }, [["Up", 0, -1], ["Left", -1, 0], ["Right", 1, 0], ["Down", 0, 1]].map(([label, x, y]) => {
          const button = press(label, () => {}, { className: label.toLowerCase(), key: `nudge ${label}` });
          repeat(button, () => nudge(x, y));
          return button;
        }))),
      el("div", { className: "steps pairs" }, [["Smaller", 0, 1 / 1.03], ["Larger", 0, 1.03], ["Turn left", -2, 1], ["Turn right", 2, 1]].map(([label, degrees, grow]) => {
        const button = press(label, () => {}, { key: `turn ${label}` });
        repeat(button, () => turnZone(degrees, grow));
        return button;
      })),
      el("div", { className: "line" },
        press("Whole projection", () => { corner = stop = null; set({ shape: now.shape === "polygon" ? "rectangle" : now.shape, points: [[0, 0], [1, 0], [1, 1], [0, 1]], frame: null }); }),
        corner !== null && now.shape === "polygon" && now.points.length > 3 && press("Remove corner", removeCornerOrZone)),
      now.shape === "polygon" ? el("p", { textContent: "Drag a small dot between two corners to add another one." }) : null),
    movementPanel(now, set),
    el("div", { className: "panel stack" },
      el("h3", { textContent: "Picture in the zone" }),
      choose1(FIT_NAMES, now.fit, (fit) => set({ fit }), "fit"),
      el("p", { textContent: FIT_HELP[now.fit] }),
      now.fit === "window" ? null : el("div", { className: "line" },
        press(`Turn${now.turn ? `: ${now.turn * 90}°` : ""}`, () => set({ turn: (now.turn + 1) % 4 }), { key: "turn" }),
        press("Mirror", () => set({ flip: !now.flip }), { "aria-pressed": String(now.flip) })),
      fader("Soft edge", now.soft, (soft, gesture) => set({ soft }, gesture), "soft"),
      fader("Opacity", now.opacity, (opacity, gesture) => set({ opacity }, gesture), "zone opacity"),
      tick("Everything around it instead", now.outside, (outside) => set({ outside }), "outside"),
      tick("On", now.on, (on) => set({ on }), "zone on"),
      backToDefaults("zones", now, PICTURE, set, "picture defaults")),
    el("div", { className: "line" },
      press("Duplicate", () => {
        const aside = ([x, y]) => [clamp(x + 0.03), clamp(y + 0.05)];
        roomFor(() => addZones([{ ...copy(now), name: `${now.name} copy`.slice(0, 40), points: now.points.map(aside), frame: null, path: now.path.map(aside) }], { copies: true }));
      }),
      press("Delete zone", () => { corner = stop = null; removeCornerOrZone(); })),
  ];
}

/* What can be seen in a zone: its first layer, which is what somebody changes here, and then the others that it can show as well. */
function showsPanel(now, set) {
  const first = layer(now.layers[0]), others = plan.mapping.layers.filter((each) => each !== first).reverse();
  const own = first && first.content.kind !== "show" && !plan.mapping.zones.some((each) => each.id !== now.id && each.layers.includes(first.id));
  const turn = (id) => set({ layers: now.layers.includes(id) ? now.layers.filter((each) => each !== id) : [...now.layers, id] });
  return el("div", { className: "panel stack" },
    el("h3", { textContent: "This shape shows" }),
    first ? el("div", { className: "shows", data: { layer: first.id } }, layerFace(first), el("b", { data: { now: "" }, textContent: contentName(first.content) })) : el("p", { textContent: "Nothing, so it stays dark." }),
    first && !first.on ? el("p", { className: "hint bad", textContent: `${first.name} is off, so this cannot be seen. Layers has the switch.` }) : null,
    press(own ? "Change it" : "Give it a visual of its own", () => chooseContent({ name: now.name, content: first?.content || {} }, (content) => actThen("dress", { zone: now.id, content })), { className: "main", key: "dress" }),
    others.length ? el("p", { textContent: "Also show here:" }) : null,
    others.length ? el("div", { className: "chips" }, others.map((each) => press(each.name, () => turn(each.id), { "aria-pressed": String(now.layers.includes(each.id)), style: { "--mark": colorOf(each.id) }, key: `shows ${each.id}` }))) : null);
}

/* The picture of what a layer shows, see ``drawLive``. */
const layerFace = ({ content }) => (["color", "black"].includes(content.kind) ? el("i", { style: { background: content.kind === "color" ? cssColor(content.color) : "#000" } }) : el("img", { alt: "", data: { face: "" } }));

function reform(now, facts) {
  corner = stop = null;
  actThen("reform", { zone: now.id, ...facts });
}

/* ---------- movement ---------- */
function movementPanel(now, set) {
  const { path } = now, unit = now.lap_unit, say = (value) => (unit === "bars" ? `${value} ${value > 1 ? "bars" : "bar"}` : value < 60 ? `${value} s` : clock(value));
  const ready = el("div", { className: "steps" }, Object.entries(PATH_NAMES).map(([kind, label]) => press(label, () => { corner = stop = null; actThen("travel", { zone: now.id, kind }); }, { key: `path ${kind}` })));
  if (!path.length) return el("div", { className: "panel stack" }, el("h3", { textContent: "Movement" }), el("p", { textContent: "Let this zone travel along a path. Choose one to begin with, then drag its points." }), ready);
  const other = unit === "bars" ? "seconds" : "bars", gap = (lap) => Math.abs(secondsOf(lap, other) - secondsOf(now.lap, unit));
  return el("div", { className: "panel stack" },
    el("h3", { textContent: "Movement" }),
    tick("Move", now.moves, (moves) => set({ moves }), "moves"),
    el("p", { textContent: "Drag the numbered points on the picture. A small dot between two of them adds one." }),
    choose1(WAY_NAMES, now.way, (way) => set({ way }), "way"),
    el("p", { textContent: WAY_HELP[now.way] }),
    stepper("Once around takes", now.lap, LAPS[unit], say, (lap) => set({ lap }), "lap"),
    choose1({ seconds: "Time", bars: "Bars of the music" }, unit, (fresh) => { if (fresh !== unit) set({ lap_unit: other, lap: LAPS[other].reduce((best, lap) => (gap(lap) < gap(best) ? lap : best)) }); }, "lap unit"),
    unit === "bars" ? el("p", { textContent: live.tempo ? `The zone follows the music: ${Math.round(live.tempo)} beats per minute.` : "Nobody tells the tempo now. Bars count at 120 beats per minute." }) : null,
    choose1({ true: "Curves", false: "Straight lines" }, String(now.curved), (curved) => set({ curved: curved === "true" }), "curved"),
    choose1(FACING_NAMES, now.facing, (facing) => set({ facing }), "facing"),
    fader("Begins at", now.lead, (lead, gesture) => set({ lead }, gesture), "lead"),
    el("p", { textContent: "Give several zones the same path and another beginning, and they follow each other." }),
    el("div", { className: "steps pairs" },
      press("Add point", () => addStop(stop === null ? path.length : stop + 1), { disabled: path.length >= MOST_STOPS }),
      press("Remove point", removeStop, { disabled: stop === null || path.length < 3 }),
      press("Remove path", () => { corner = stop = null; set({ path: [] }); }),
      backToDefaults("zones", now, TRAVEL, set, "movement defaults")),
    el("h3", { textContent: "Begin again with" }), ready);
}

/* A point between two others, or after the last one. Returns its number, or null if there are enough. */
function addStop(at, gesture) {
  const { path, way } = zone(zoneId), before = path[at - 1], next = path[at] || (way === "loop" ? path[0] : null), last = path[at - 2] || path[0];
  if (path.length >= MOST_STOPS) return null;
  const place = next ? middle([before, next]) : before.map((value, axis) => Math.min(0.95, Math.max(0.05, value + (value - last[axis]) / 2)));
  stop = at;
  corner = null;
  setZone(zoneId, { path: [...path.slice(0, at), place, ...path.slice(at)] }, gesture);
  return at;
}

/* The path begins where the zone is, so the zone moves to the next point if the first one goes. */
function removeStop() {
  const now = zone(zoneId), { path } = now;
  if (stop === null || path.length < 3) { if (stop !== null) toast("A path needs two points. Remove path takes away all of it."); return; }
  const by = stop ? [0, 0] : [0, 1].map((axis) => path[1][axis] - path[0][axis]), go = (point) => point.map((value, axis) => clamp(value + by[axis]));
  const value = { path: path.filter((_, i) => i !== stop), points: now.points.map(go), frame: now.frame && now.frame.map(go) };
  stop = null;
  setZone(zoneId, value);
}

/* ---------- ready shapes and letters ---------- */
const sample = ({ lines, wide }) => draw("svg", { viewBox: `-4 -4 ${100 * Math.max(1, wide) + 8} ${100 * Math.max(1, 1 / wide) + 8}`, "aria-hidden": "true" },
  draw("path", { d: lines.map((ring) => `M${ring.map(([x, y]) => `${(x * 100 * Math.max(1, wide)).toFixed(1)} ${(y * 100 * Math.max(1, 1 / wide)).toFixed(1)}`).join("L")}Z`).join(""), "fill-rule": "evenodd" }));

function chooseFigure(title, onPick) {
  if (!forms) { toast("The shapes are still loading"); return; }
  openDialog(title, [el("div", { className: "wall" }, Object.entries(forms.figures).map(([key, figure]) => el("button", { type: "button", onClick: () => { closeDialog(); onPick({ shape: "figure", figure: key }); } },
    sample(figure), el("span", { textContent: figure.name }))))]);
}

function chooseText(title, now, onPick) {
  const input = el("input", { type: "text", maxLength: forms?.most || 24, value: now, placeholder: "A word, a name or a number", "aria-label": "Text", autocomplete: "off" });
  const use = (letters) => { if (letters.trim()) { closeDialog(); onPick({ shape: "text", text: letters.trim() }); } };
  input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); use(input.value); } };     // or it would press the button that gets the focus back
  openDialog(title, [
    el("div", { className: "line save" }, input, press("Use it", () => use(input.value), { className: "main" })),
    el("p", { textContent: "Or one letter or number. Each is a zone of its own, so it can show and do something of its own." }),
    el("div", { className: "wall letters" }, [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789&!?#+-.*/@$%"].map((letter) => press(letter, () => use(letter)))),
  ]);
}

function zoneList() {
  const { zones } = plan.mapping;
  return [
    ...(offers?.zones.length ? offerPanel() : []),
    el("p", { textContent: zones.length ? "A zone is a place on your stage: a wall, a screen, a box. Tap one to change it." : "There is no zone yet. Add one, or let the studio find the surfaces in your room." }),
    touching ? el("p", { textContent: "Two fingers move, turn and size a zone. Beside the zones they zoom in, and a double tap shows the whole picture again." }) : null,
    el("div", { className: "list" }, zones.map((each) => el("button", { type: "button", onClick: () => { zoneId = each.id; corner = stop = null; act("point", { zone: each.id }); drawMapping(); }, data: { key: each.id } },
      el("span", { textContent: each.name }),
      el("small", { textContent: each.on ? each.layers.map((id) => layer(id)?.name).filter(Boolean).join(", ") || "Shows nothing" : "Off" })))),
  ];
}

/* Holding a button repeats what it does. */
function repeat(button, action) {
  let timer = 0;
  const stop = () => { clearTimeout(timer); timer = 0; };
  const go = (wait) => { action(); timer = setTimeout(go, wait, 60); };
  button.onpointerdown = (e) => { if (!e.button) { stop(); go(400); } };
  button.onpointerup = button.onpointerleave = button.onpointercancel = stop;
  button.onclick = (e) => { if (e.detail === 0) action(); };  // from the keyboard
}

/* ---------- layers ---------- */
const blends = (each, set) => el("div", { className: "steps", role: "group", "aria-label": "Mix with the layers below" },
  Object.entries(BLEND_NAMES).map(([blend, label]) => press(label, () => set({ blend }), { "aria-pressed": String(blend === each.blend), key: `blend ${each.id} ${blend}` })));

/* Stops the time of a setlist, or lets it go on. */
const pause = (id, where) => press("Pause", () => act("wish", { layer: id, what: live.layers?.[id]?.paused ? "go on" : "pause" }),
  { key: `pause ${id} ${where}`, "aria-pressed": String(Boolean(live.layers?.[id]?.paused)) });

function layerCard(each, at, count) {
  const set = (value, gesture) => setLayer(each.id, value, gesture), { content } = each, open = openLayer === each.id;
  const moving = ["show", "setlist"].includes(content.kind);
  const shown = plan.mapping.zones.filter((one) => one.layers.includes(each.id));
  return el("article", { className: `layer${each.on ? "" : " off"}`, style: { "--mark": colorOf(each.id) }, data: { layer: each.id } },
    el("div", { className: "layer-top" },
      el("button", { type: "button", className: "face", onClick: () => chooseContent(each), "aria-label": `Choose what ${each.name} shows`, data: { key: `content ${each.id}` } },
        layerFace(each)),
      el("div", { className: "layer-name" }, el("b", { textContent: each.name }), el("span", { data: { now: "" }, textContent: contentName(content) })),
      press(each.on ? "On" : "Off", () => set({ on: !each.on }), { "aria-pressed": String(each.on), key: `on ${each.id}` })),
    content.kind === "setlist" && plan.setlists[content.key] ? el("div", { className: "strip", data: { strip: content.key } }, strip(plan.setlists[content.key], (i) => act("wish", { layer: each.id, what: i }))) : null,
    fader("Opacity", each.opacity, (opacity, gesture) => set({ opacity }, gesture), `opacity ${each.id}`),
    el("div", { className: "line" },
      moving && press("Back", () => act("wish", { layer: each.id, what: "back" }), { key: `back ${each.id}` }),
      content.kind === "setlist" && pause(each.id, "card"),
      moving && press("Next", () => act("wish", { layer: each.id, what: "next" }), { key: `next ${each.id}` }),
      press(open ? "Less" : "More", () => { openLayer = open ? "" : each.id; drawMapping(); }, { key: `more ${each.id}`, "aria-expanded": String(open) })),
    open && el("div", { className: "stack" },
      named(each.name, (name) => set({ name }), `name ${each.id}`),
      press("Choose what it shows", () => chooseContent(each)),
      el("h3", { textContent: "Mix with the layers below" }),
      blends(each, set),
      el("p", { textContent: BLEND_HELP[each.blend] }),
      el("p", { data: { cost: "" } }),
      press(each.effects.length ? `Effects: ${each.effects.length}` : "Effects", () => openEffects(each.id), { key: `effects ${each.id}` }),
      backToDefaults("layers", each, ["on", "opacity", "blend"], set, `defaults ${each.id}`),
      el("div", { className: "line" },
        press("Move up", () => edit([{ part: "layers", do: "move", id: each.id, to: at + 1 }]), { disabled: at === count - 1, key: `up ${each.id}` }),
        press("Move down", () => edit([{ part: "layers", do: "move", id: each.id, to: at - 1 }]), { disabled: at === 0, key: `down ${each.id}` }),
        press("Delete layer", () => { openLayer = ""; edit([{ part: "layers", do: "delete", id: each.id }]); }))),
    shown.length ? null : el("p", { className: "hint", textContent: "No zone shows this layer." }),
    el("p", { className: "hint bad", data: { problem: "" }, hidden: true }));
}

const contentName = ({ kind, name, key }) => (name || key ? `${CONTENT_NAMES[kind]}: ${name || key}` : { show: "The show of the Show page", color: "Color", black: "Mask: black" }[kind] || CONTENT_NAMES[kind]);

function layersPanel() {
  const { layers } = plan.mapping;
  return [
    el("p", { textContent: "Layers lie on top of each other, the first one in front. Each plays its own picture, and any number of zones can show it." }),
    press("Add layer", addLayer, { className: "main", disabled: layers.length >= 12 }),
    ...layers.map((each, at) => layerCard(each, at, layers.length)).reverse(),
  ];
}

function addLayer() {
  const id = freeId("l", plan.mapping.layers);
  chooseContent({ id, name: `Layer ${id.slice(1)}`, content: { kind: "" } }, (content) => {
    const edits = [{ part: "layers", do: "add", id, value: { ...defaults.layers, name: `Layer ${id.slice(1)}`, content, blend: "normal" } }];
    if (zoneId) edits.push({ part: "zones", id: zoneId, value: { layers: [...zone(zoneId).layers, id] } });
    part = "layers";
    edit(edits);
    if (!edits[1]) toast("Now choose the zones that show this layer");
  });
}

/* What a layer can show. ``done`` gets the new content. */
function chooseContent(each, done = (content) => setLayer(each.id, { content })) {
  const pick = (content) => { closeDialog(); done({ key: "", name: "", color: [255, 255, 255], ...content }); };
  const setlists = Object.keys(plan.setlists), files = plan.media;
  const now = each.content.color || [255, 255, 255];
  const color = el("input", { type: "color", "aria-label": "Color" });
  color.value = `#${now.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
  openDialog(`Choose what “${each.name}” plays`, [
    el("div", { className: "options" },
      option("The show", "What the Show page plays, with its own sequence", () => pick({ kind: "show" })),
      option("One visual", "It stays until you change it", () => pickVisual({ onPick: (visual) => pick({ kind: "visual", key: visual.key, name: visual.name }) })),
      ...setlists.map((name) => option(name, "Setlist", () => pick({ kind: "setlist", key: name, name }))),
      option("New setlist", "Visuals one after the other, each for its own time", () => { closeDialog(); newSetlist((name) => done({ kind: "setlist", key: name, name, color: [255, 255, 255] })); }),
      option("Black mask", "Keeps light away from a place", () => pick({ kind: "black" }))),
    el("h3", { textContent: "Color" }),
    el("div", { className: "line" }, color, press("Use this color", () => pick({ kind: "color", color: [1, 3, 5].map((i) => parseInt(color.value.slice(i, i + 2), 16)) }))),
    el("h3", { textContent: "Your pictures and films" }),
    plan.films ? null : el("p", { textContent: "Films need OpenCV on the Raspberry Pi: sudo apt install python3-opencv" }),
    fileInput("Add a file", plan.films ? "image/*,video/*" : "image/*", async (file) => {
      const result = await sendFile(`/api/file?name=${encodeURIComponent(file.name)}`, file);
      if (result) pick({ kind: result.kind, key: result.key, name: result.key.replace(/\.\w+$/, "") });
    }),
    el("div", { className: "visuals" }, files.map((file) => el("button", { type: "button", className: "visual", onClick: () => pick({ kind: file.kind, key: file.key, name: file.name }) },
      el("img", { alt: "", loading: "lazy", src: `/media/${encodeURIComponent(file.key)}` }), el("span", { textContent: file.name }),
      el("small", { textContent: file.kind === "video" ? "Film" : "Picture" })))),
    files.length ? press("Delete files", () => deleteFiles()) : null,
  ]);
}
const option = (label, hint, onClick) => el("button", { type: "button", onClick }, el("span", { textContent: label }), el("small", { textContent: hint }));

function deleteFiles() {
  const used = new Set(plan.mapping.layers.map((each) => each.content.key));
  openDialog("Delete files", [el("div", { className: "options" }, plan.media.map((file) => option(file.name, used.has(file.key) ? "A layer shows it now" : "Tap to delete",
    async () => { if (await act("forget", { key: file.key })) deleteFiles(); }))), press("Done", closeDialog, { className: "main" })]);
}

function fileInput(label, accept, onFile, more = {}) {
  const input = el("input", { type: "file", accept, ...more });
  input.onchange = () => { if (input.files[0]) onFile(input.files[0]); input.value = ""; };
  return el("label", { className: "file" }, label, input);
}

async function sendFile(path, file) {
  toast("Sending the file…");
  try {
    const answer = await fetch(path, { method: "POST", headers: { "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream" }, body: file });
    const result = await answer.json();
    if (!answer.ok) { toast(result.error || "That did not work"); return null; }
    plan = { ...plan, ...result };
    return result;
  } catch {
    toast("The file did not get through. It may be too large, or the connection is gone.");
    return null;
  }
}

/* ---------- finding zones ---------- */
const shapesOf = (count) => (count === 1 ? "1 shape" : `${count} shapes`);

/* Whether somebody wants a found shape. This also brings back the panel with all of them. */
function toggleOffer(i) {
  if (!offers.taken.delete(i)) offers.taken.add(i);
  zoneId = "";
  corner = stop = null;
  part = "zones";
  drawMapping();
}

function offerPanel() {
  const wanted = offers.zones.filter((_, i) => offers.taken.has(i)), free = MOST_ZONES - (untouched() ? 0 : plan.mapping.zones.length);
  return [el("div", { className: "panel stack offers" },
    el("h3", { textContent: `${shapesOf(offers.zones.length)} found in your room` }),
    el("p", { textContent: `Tap the ones that you want, here or in the picture. ${untouched() ? "Light then only falls on them." : "Your own shapes stay as they are."}` }),
    el("div", { className: "list" }, offers.zones.map((offer, i) => press(`${i + 1}  ${SHAPE_NAMES[offer.shape]}`, () => toggleOffer(i), { "aria-pressed": String(offers.taken.has(i)), key: `offer ${i}` }))),
    press(`Add ${shapesOf(wanted.length)}`, () => {
      if (wanted.length > free) { toast(`There is room for ${MOST_ZONES} zones, so ${free} more`); return; }
      offers.zones = [];
      addZones(wanted.map(({ shape, points }) => ({ shape, points })));
    }, { className: "main", disabled: !wanted.length, key: "take offers" }),
    press("Leave them out", () => { offers.zones = []; drawMapping(); }))];
}

function findShapes() {
  const { finder, cameras } = plan;
  if (finder.state) { finding(); return; }
  if (!finder.works) {
    openDialog("Find shapes", [el("p", { textContent: "This needs OpenCV on the Raspberry Pi. Connect it to the internet and enter this command there: sudo apt install python3-opencv" }), press("OK", closeDialog, { className: "main" })]);
    return;
  }
  openDialog("Find shapes", [
    el("p", { textContent: "The studio looks where the light of the projector lands, and proposes a zone for each surface. The show stops for that time. Make the room dark." }),
    el("h3", { textContent: "With a camera at the Raspberry Pi" }),
    el("p", { textContent: "Finds things at any distance from the projector. The camera must see the whole projection and must not move. It takes about half a minute." }),
    ...cameras.map((camera) => press(`Start with ${camera.name}`, async () => { if (await act("find", { how: "camera", camera: camera.id })) finding(); }, { className: "main" })),
    cameras.length ? null : el("p", { className: "hint", textContent: "No camera is connected." }),
    el("h3", { textContent: "With this phone" }),
    el("p", { textContent: "One photo is enough for a flat wall and what hangs on it. Things that stand in front of the wall have to be moved into place by hand." }),
    press("Show the markers", async () => { if (await act("find", { how: "phone" })) finding(); }, { className: cameras.length ? "" : "main" }),
  ]);
}

function stopFinding() {
  delete $("map-dialog").dataset.finding;
  closeDialog();
  act("find", { how: "stop" });
}

/* What the dialog says while the projection shows patterns. */
function finding() {
  const { finder } = plan, box = $("map-dialog"), known = `${finder.state} ${finder.problem}`;
  if (!finder.state) {
    const problem = finder.problem && box.dataset.finding;
    if (box.open && box.dataset.finding) closeDialog();
    delete box.dataset.finding;
    if (problem) explain(finder.problem);
    return;
  }
  if (box.open && finder.state === "photo" && box.dataset.finding === known) return;    // somebody is choosing a photo
  const phone = finder.state === "photo";
  const parts = phone ? [
    finder.problem && el("p", { className: "problem", textContent: finder.problem }),
    el("p", { textContent: "The projection shows black squares now. Stand where you see all of it, hold the phone still, and take a photo. No flash." }),
    fileInput("Take a photo", "image/*", async (file) => { const result = await sendFile("/api/photo", file); if (result) { take(result); finding(); } }, { capture: "environment" }),
    fileInput("Choose a photo", "image/*", async (file) => { const result = await sendFile("/api/photo", file); if (result) { take(result); finding(); } }),
  ] : [
    el("p", { textContent: finder.state === "camera" ? "The projector shows stripes, and the camera watches. Nobody should walk through the picture." : "Looking for shapes. This takes a few seconds." }),
    el("div", { className: "progress" }, el("i", { style: { width: `${finder.progress * 100}%` } })),
  ];
  openDialog("Find shapes", [...parts, press("Stop", stopFinding)]);
  box.querySelector("button").remove();     // it only closes the dialog, but the projection has to go on as well
  box.dataset.finding = known;
}

/* ---------- saved mappings ---------- */
function savedMappings() {
  const again = press("Start over", () => {});
  twice(again, "Tap again to start over", async () => { if (await act("start over")) { closeDialog(); zoneId = openLayer = ""; corner = stop = null; drawMapping(); } });
  const name = el("input", { type: "text", maxLength: 40, value: plan.name, placeholder: "Name, such as the venue", "aria-label": "Name" });
  openDialog("Mappings", [
    el("div", { className: "line save" }, name, press("Save", async () => { if (await act("save", { name: name.value })) { closeDialog(); toast(`Saved as ${plan.name}`); } }, { className: "main" })),
    ...plan.saved.map((each) => el("div", { className: "line row" }, el("b", { textContent: each }),
      el("span", {}, press("Load", async () => { if (await act("load", { name: each })) { closeDialog(); toast(`${each} is on. Undo brings back what was there.`); } }),
        press("Delete", async (e) => {
          if (e.target.dataset.sure) { if (await act("delete", { name: each })) savedMappings(); } else { e.target.dataset.sure = "1"; e.target.textContent = "Tap again"; }
        })))),
    plan.saved.length ? null : el("p", { textContent: "Save the zones and layers for each place where you play." }),
    el("div", { className: "stack row" }, el("p", { textContent: "One zone and one layer, as at first. Saved mappings stay, and Undo brings back what is there now." }), again),
  ]);
}

/* ---------- dialog ---------- */
function openDialog(title, children) {
  const box = $("map-dialog");
  delete box.dataset.finding;
  box.replaceChildren(el("div", { className: "line head" }, el("h2", { textContent: title }), press("Close", closeDialog)), ...children.filter(Boolean));
  if (!box.open) box.showModal();
  box.scrollTop = 0;
}
function closeDialog() { if ($("map-dialog").open) $("map-dialog").close(); }

/* ---------- drawing everything ---------- */
function drawMapping() {
  if (plan && document.body.dataset.tab === "effects") drawEffects();
  if (!plan || document.body.dataset.tab !== "mapping") return;
  drawCanvas();
  all("[data-on]", $("map-on")).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.on === String(plan.on))));
  $("map-undo").disabled = !plan.undo;
  $("map-redo").disabled = !plan.redo;
  text("map-saved", plan.name ? `${plan.name}${plan.changed ? " (changed)" : ""}` : "Save or load");
  $("map-off").hidden = plan.on;
  text("map-off", staysOff ? "Mapping is off. Press Mapping on to see your shapes." : "Mapping is off. Touch a shape and it goes on.");
  $("map-room").hidden = !plan.finder.revision;
  $("map-room").setAttribute("aria-pressed", String(room));
  $("map-snap").setAttribute("aria-pressed", String(snapping));
  $("map-outlines").setAttribute("aria-pressed", String(Boolean(status.outlines)));
  all("[data-part]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.part === part)));
  for (const name of ["zones", "layers", "setlists"]) $(`map-${name}`).hidden = part !== name;
  const now = zone(zoneId), { layers, zones } = plan.mapping;
  if (part === "zones") fill($("map-zones"), JSON.stringify([now && { ...now, points: now.points.length, path: now.path.length }, corner, stop, Boolean(forms), layers.map((each) => [each.id, each.name]), now ? 0 : zones.map((each) => [each.name, each.on, each.layers]),
    now ? zones.map((each) => each.layers) : [offers?.zones.length, [...offers?.taken || []], Boolean(untouched()), touching]]), () => (now ? zonePanel(now) : zoneList()));
  if (drawMapping.panel !== `${part} ${zoneId}`) { drawMapping.panel = `${part} ${zoneId}`; panelInView(); }
  if (part === "layers") fill($("map-layers"), JSON.stringify([layers, openLayer, zones.map((each) => each.layers), plan.setlists]), layersPanel);
  if (part === "setlists") drawSetlists();
  drawLive();
}

/* Another panel begins at its top. Where the canvas stays above it while the page scrolls, that is just below the canvas, which does not move. */
function panelInView() {
  const box = document.querySelector(".map-side"), hidden = canvas.parentNode.getBoundingClientRect().bottom - box.getBoundingClientRect().top;
  box.scrollTop = 0;
  if (hidden > 0 && getComputedStyle(box).overflowY === "visible") scrollBy(0, -hidden - 12);
}

/* What changes all the time: the pictures of the layers, how far the setlists are, and the load. */
function drawLive() {
  const load = plan.on ? Math.round((live.load || 0) * 100) : 0;
  $("map-load").style.setProperty("--level", `${Math.min(100, load)}%`);
  text("map-percent", plan.on ? `${load} %` : "");
  $("map-crowded").hidden = !live.crowded;
  for (const card of [...all(".layer", $("map-layers")), ...all(".shows", $("map-zones"))]) {
    const id = card.dataset.layer, each = layer(id), report = live.layers?.[id] || {};
    if (!each) continue;
    const face = card.querySelector("[data-face]"), source = thumbOf(each.content, id);
    if (face) { face.hidden = !source; if (source && face.getAttribute("src") !== source) face.src = source; }
    const now = card.querySelector("[data-now]"), says = ["show", "setlist"].includes(each.content.kind) && report.visual ? `${each.content.kind === "show" ? "The show" : each.content.name}: ${report.visual}` : contentName(each.content);
    if (now.textContent !== says) now.textContent = says;
    const problem = card.querySelector("[data-problem]");
    if (problem) { problem.hidden = !report.problem; problem.textContent = report.problem || ""; }
    const cost = card.querySelector("[data-cost]");
    if (cost) cost.textContent = report.size ? `Now ${report.size.join(" × ")} points, ${Math.max(report.cpu, report.gpu).toFixed(1)} ms for each picture${["", ", every second frame", ", every third frame"][report.turns - 1]}.` : "Pictures and colors cost almost nothing.";
    showPlace(card.querySelector("[data-strip]"), report);
  }
  for (const button of all("[data-key^='pause ']")) button.setAttribute("aria-pressed", String(Boolean(live.layers?.[button.dataset.key.split(" ")[1]]?.paused)));
}

/* The state of the studio, several times a second. */
function showMapping(report) {
  live = report || {};
  const { tab } = document.body.dataset;
  if (!["mapping", "effects"].includes(tab) || !csrf) return;
  const looking = plan?.finder.state && Date.now() - (showMapping.asked || 0) > 600;
  if (!plan || looking || report.revision !== plan.revision && !busy() && !batches.length && !pump.busy) {
    showMapping.asked = Date.now();
    loadMapping().then(() => { if ($("map-dialog").dataset.finding) finding(); });
    return;
  }
  if (tab === "effects") { showMix(); return; }
  drawLive();
  const faces = JSON.stringify(plan.mapping.layers.map((each) => thumbOf(each.content, each.id)));
  if (!busy() && faces !== showMapping.faces) { showMapping.faces = faces; drawCanvas(); }
}

/* ---------- events ---------- */
canvas.onkeydown = canvasKey;
all("[data-on]").forEach((b) => { b.onclick = () => switchMapping(b.dataset.on === "true"); });
all("[data-part]").forEach((b) => { b.onclick = () => { part = b.dataset.part; drawMapping(); }; });
const roomFor = (go) => { if (plan.mapping.zones.length >= MOST_ZONES) toast(`There is room for ${MOST_ZONES} zones`); else go(); };
all("[data-add-zone]").forEach((b) => { b.onclick = () => roomFor(() => addZones([{ shape: b.dataset.addZone }])); });
$("map-figure").onclick = () => roomFor(() => chooseFigure("Add a shape", addForm));
$("map-text").onclick = () => roomFor(() => chooseText("Add letters or a number", "", addForm));
$("map-undo").onclick = () => act("undo");
$("map-redo").onclick = () => act("redo");
$("map-saved").onclick = savedMappings;
$("map-find").onclick = findShapes;
$("map-snap").onclick = () => { snapping = !snapping; drawMapping(); };
$("map-outlines").onclick = async () => { if (await change({ outlines: !status.outlines }) && status.outlines && zoneId) act("point", { zone: zoneId }); };
$("map-room").onclick = () => { room = !room; drawMapping(); };
$("map-dialog").oncancel = () => { if ($("map-dialog").dataset.finding) stopFinding(); };
$("map-dialog").onclick = (e) => { if (e.target === e.currentTarget && !e.target.dataset.finding) closeDialog(); };
document.addEventListener("pointerdown", (e) => { if (e.isPrimary && e.pointerType === "touch") holding.clear(); holding.set(e.pointerId, e.target); }, true);
for (const end of ["pointerup", "pointercancel"]) document.addEventListener(end, (e) => { holding.delete(e.pointerId); setTimeout(drawMapping, 0); });
document.addEventListener("focusout", () => setTimeout(drawMapping, 0));
addEventListener("resize", () => { if (plan) drawMapping(); });
