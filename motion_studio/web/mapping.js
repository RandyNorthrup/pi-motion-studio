"use strict";

/* The Mapping page: zones on a canvas, layers, files, and finding zones. Setlists have their own file. */

const SVG = "http://www.w3.org/2000/svg";
const WIDE = 1280, HIGH = 720, RIM = 44;     // of the projection, and what the canvas shows around it
const COLORS = ["#62b0f0", "#f07fa8", "#8edb8a", "#c7a2ff", "#f5d060", "#55d3c8", "#ff9466", "#aab9ff", "#d9e07a", "#f79ae0", "#9fd3e8", "#d8b48c"];
const SHAPE_NAMES = { rectangle: "Rectangle", ellipse: "Ellipse", polygon: "Polygon" };
const FIT_NAMES = { window: "Window", cover: "Fill", contain: "Whole", stretch: "Stretch" };
const FIT_HELP = {
  window: "The zone is a window. Several zones show parts of one large picture.",
  cover: "The picture fills the zone. What does not fit is cut off.",
  contain: "The whole picture is visible. The rest of the zone stays empty.",
  stretch: "The picture is pulled to the size of the zone.",
};
const BLEND_NAMES = { normal: "Normal", add: "Add", screen: "Screen", multiply: "Multiply" };
const BLEND_HELP = {
  normal: "Covers the layers below.", add: "Adds its light to the layers below. Black is invisible.",
  screen: "Like Add, but softer in bright places.", multiply: "Darkens the layers below. White is invisible.",
};
const CONTENT_NAMES = { show: "Show", visual: "Visual", setlist: "Setlist", picture: "Picture", video: "Film", color: "Color", black: "Mask" };

let plan = null;            // the last answer of /api/mapping, with the changes of this page
let live = {};              // what the stage reports: load, crowded, layers
let zoneId = "", corner = null, part = "zones", openLayer = "";
let snapping = true, room = true, drag = null, holding = false, gestures = 0, sent = 0;
let offers = null;          // proposed zones: { revision, zones, taken }
const batches = [];         // edits that the studio does not know yet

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

/* Fills a box again, unless somebody is using something in it. The focus stays where it was. */
function fill(box, known, make) {
  const active = document.activeElement, inside = box.contains(active);
  if (box.dataset.known === known) return;
  if (inside && (holding || active.matches("input[type=text], input[type=number], input[type=search]"))) return;
  const key = inside ? active.dataset.key : "";
  box.dataset.known = known;
  box.replaceChildren(...[make()].flat().filter(Boolean));
  if (key) all("[data-key]", box).find((node) => node.dataset.key === key)?.focus({ preventScroll: true });
}

/* ---------- the studio ---------- */
async function loadMapping() {
  try { take(await get("/api/mapping")); } catch { /* the next look tries again */ }
}

function take(report) {
  plan = { ...plan, ...report };
  if (zoneId && !zone(zoneId)) { zoneId = ""; corner = null; }
  const found = plan.finder;
  if (found.revision && found.revision !== offers?.revision) {
    const fresh = offers !== null;
    offers = { revision: found.revision, zones: fresh ? found.proposals : [], taken: new Set(found.proposals.map((_, i) => i)) };
    if (fresh) { toast(found.proposals.length ? `${found.proposals.length} shapes found` : "No shapes found. You can draw them on the picture of the room."); part = "zones"; zoneId = ""; }
  } else offers ??= { revision: found.revision, zones: [], taken: new Set() };
  drawMapping();
}

/* Changes the mapping here at once, and in the studio soon. Edits of one gesture are undone together. */
function edit(edits, gesture = `step ${gestures += 1}`) {
  for (const change of edits) apply(plan.mapping, change);
  let batch = batches.at(-1);
  if (!batch || batch.gesture !== gesture) batches.push(batch = { gesture, edits: [] });
  for (const change of edits) {
    const same = batch.edits.at(-1);
    if (edits.length === 1 && same && !change.do && !same.do && same.id === change.id && same.part === change.part) Object.assign(same.value, change.value);
    else batch.edits.push(copy(change));
  }
  drawMapping();
  pump();
}

async function pump() {
  if (pump.busy || !batches.length) return;
  pump.busy = true;
  await new Promise((done) => { setTimeout(done, Math.max(0, 60 - (Date.now() - sent))); });
  const { gesture, edits } = batches.shift();
  sent = Date.now();
  const result = await post("/api/mapping", { action: "edit", gesture, edits });
  pump.busy = false;
  if (result.error) {
    batches.length = 0;
    drag = null;
    explain(result.error);
    loadMapping();
  } else if (!batches.length && !drag) take(result);
  pump();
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
  layers: { name: "Layer", content: { kind: "show", key: "", name: "", color: [255, 255, 255] }, on: true, opacity: 1, blend: "normal" },
  zones: { name: "Zone", shape: "rectangle", points: [], frame: null, layers: [], fit: "window", turn: 0, flip: false, soft: 0, outside: false, on: true, opacity: 1 },
};

async function act(action, data = {}) {
  const result = await post("/api/mapping", { action, ...data });
  if (result.error) explain(result.error);
  else if (result.mapping) take(result);
  return !result.error;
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

/* The ellipse in a square that is seen from the side. */
function outline({ shape, points }) {
  if (shape !== "ellipse") return points;
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = points;
  const [dx1, dx2, dx3, dy1, dy2, dy3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3, y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
  const all4 = dx1 * dy2 - dx2 * dy1, g = (dx3 * dy2 - dx2 * dy3) / all4, h = (dx1 * dy3 - dx3 * dy1) / all4;
  return Array.from({ length: 48 }, (_, i) => {
    const u = 0.5 + Math.cos(i * Math.PI / 24) / 2, v = 0.5 + Math.sin(i * Math.PI / 24) / 2, w = g * u + h * v + 1;
    return [((x1 - x0 + g * x1) * u + (x3 - x0 + h * x3) * v + x0) / w, ((y1 - y0 + g * y1) * u + (y3 - y0 + h * y3) * v + y0) / w];
  });
}
const line = (points) => points.map(([x, y]) => `${(x * WIDE).toFixed(1)},${(y * HIGH).toFixed(1)}`).join(" ");

/* ---------- the canvas ---------- */
/* How many points of the projection one point of the page covers. */
const scaleOf = () => (WIDE + 2 * RIM) / ($("map-canvas").clientWidth || 900);

function drawCanvas() {
  const canvas = $("map-canvas"), scale = scaleOf(), found = plan.finder.revision;
  const parts = [draw("rect", { class: "ground", x: 0, y: 0, width: WIDE, height: HIGH })];
  if (room && found) parts.push(draw("image", { href: `/api/found.jpg?${found}`, width: WIDE, height: HIGH, preserveAspectRatio: "none" }));
  else for (let i = 1; i < 16; i += 1) parts.push(draw("path", { class: i === 8 ? "grid middle" : "grid", d: `M${i * WIDE / 16} 0V${HIGH}${i < 9 ? `M0 ${i * HIGH / 9}H${WIDE}` : ""}` }));
  if (!offers?.zones.length) parts.push(...plan.mapping.zones.map(drawZone));
  if (offers) offers.zones.forEach((offer, i) => parts.push(draw("polygon", {
    class: "offer", points: line(outline(offer)), "aria-pressed": String(offers.taken.has(i)), onclick: () => toggleOffer(i) })));
  const now = zone(zoneId);
  if (now && !offers?.zones.length) {
    now.points.forEach((point, i) => {
      const at = point.map((value, axis) => value * [WIDE, HIGH][axis]), next = now.points[(i + 1) % now.points.length];
      if (now.shape === "polygon") parts.push(draw("circle", { class: "add", cx: (at[0] + next[0] * WIDE) / 2, cy: (at[1] + next[1] * HIGH) / 2, r: 7 * scale, "data-add": i + 1 }));
      parts.push(draw("circle", { class: "reach", cx: at[0], cy: at[1], r: 24 * scale, "data-corner": i }));
      parts.push(draw("circle", { class: i === corner ? "corner chosen" : "corner", cx: at[0], cy: at[1], r: 9 * scale, "data-corner": i }));
    });
  }
  for (const [axis, value] of drag?.guides || []) parts.push(draw("path", { class: "guide", d: axis ? `M${-RIM} ${value * HIGH}H${WIDE + RIM}` : `M${value * WIDE} ${-RIM}V${HIGH + RIM}` }));
  canvas.replaceChildren(...parts);
}

function drawZone(each) {
  const shown = each.layers.map(layer).filter((one) => one && one.on), top = plan.mapping.layers.filter((one) => shown.includes(one)).at(-1);
  const color = top ? colorOf(top.id) : "#8a857c", points = line(outline(each)), [x, y] = middle(each.points), clip = `clip-${each.id}`;
  const source = top && each.on ? thumbOf(top.content, top.id) : "", xs = each.points.map((p) => p[0] * WIDE), ys = each.points.map((p) => p[1] * HIGH);
  const spot = each.fit === "window" ? [0, 0, WIDE, HIGH] : [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  const flat = top?.content.kind === "color" ? cssColor(top.content.color) : top?.content.kind === "black" ? "#000" : color;
  return draw("g", { class: `zone${each.id === zoneId ? " chosen" : ""}${each.on ? "" : " off"}`, "data-zone": each.id },
    draw("clipPath", { id: clip }, draw("polygon", { points })),
    source && draw("image", { href: source, x: spot[0], y: spot[1], width: spot[2], height: spot[3], "clip-path": `url(#${clip})`, opacity: room && plan.finder.revision ? 0.55 : 0.6,
      preserveAspectRatio: { cover: "xMidYMid slice", contain: "xMidYMid meet" }[each.fit] || "none" }),
    draw("polygon", { points, fill: flat, "fill-opacity": source ? 0.12 : 0.4, stroke: color }),
    draw("text", { x: x * WIDE, y: y * HIGH, "text-anchor": "middle", "font-size": 15 * scaleOf() }, each.name));
}

function spotOf(e) {
  const box = $("map-canvas").getBoundingClientRect(), scale = (WIDE + 2 * RIM) / box.width;
  return [((e.clientX - box.left) * scale - RIM) / WIDE, ((e.clientY - box.top) * scale - RIM) / HIGH];
}

/* Moves points by a distance so that one of them meets an edge, a middle or a corner of another zone, if it is close. */
function snap(points, by, free) {
  if (!snapping || free) return [by, []];
  const reach = 9 * scaleOf(), moving = zone(zoneId), guides = [];
  const others = plan.mapping.zones.filter((each) => each.id !== zoneId).flatMap((each) => each.points);
  if (drag.corner !== null) others.push(...moving.points.filter((_, i) => i !== drag.corner));
  const snapped = by.map((distance, axis) => {
    const size = [WIDE, HIGH][axis], lines = [0, 0.5, 1, ...others.map((point) => point[axis])];
    let best = reach / size, result = distance;
    for (const point of points) for (const value of lines) {
      const gap = value - point[axis] - distance;
      if (Math.abs(gap) < Math.abs(best)) { best = gap; result = distance + gap; }
    }
    if (result !== distance || Math.abs(best) < 1e-6) guides.push(...points.map((point) => point[axis] + result).filter((value) => lines.some((each) => Math.abs(each - value) < 1e-6)).map((value) => [axis, value]));
    return result;
  });
  return [snapped, guides];
}

function pointerDown(e) {
  if (e.button || offers?.zones.length) return;
  const { target } = e, holder = target.closest("[data-zone]");
  if (target.dataset.corner !== undefined) corner = Number(target.dataset.corner);
  else if (target.dataset.add !== undefined) {
    const now = zone(zoneId), at = Number(target.dataset.add), points = copy(now.points);
    if (points.length >= 32) return;
    points.splice(at, 0, middle([points[at - 1], points[at % points.length]]));
    corner = at;
    setZone(zoneId, { points });
  } else {
    corner = null;
    const id = holder?.dataset.zone || "";
    if (id !== zoneId) part = "zones";
    zoneId = id;
  }
  $("map-canvas").focus({ preventScroll: true });
  if (zoneId) {
    drag = { corner, from: spotOf(e), points: copy(zone(zoneId).points), frame: copy(zone(zoneId).frame), gesture: `drag ${gestures += 1}`, guides: [], moved: false };
    try { $("map-canvas").setPointerCapture(e.pointerId); } catch { /* the pointer is gone already */ }
    act("point", { zone: zoneId, corner });
  }
  drawMapping();
}

function pointerMove(e) {
  if (!drag) return;
  const at = spotOf(e), whole = drag.corner === null, moving = whole ? drag.points : [drag.points[drag.corner]];
  let by = [at[0] - drag.from[0], at[1] - drag.from[1]];
  if (!drag.moved && Math.hypot(by[0] * WIDE, by[1] * HIGH) < 5) return;
  drag.moved = true;
  [by, drag.guides] = snap(moving, by, e.altKey);
  movePoints(drag.points, drag.corner, by, drag.gesture, drag.frame);
}

/* Moves a corner, or everything if there is none. Shapes that no projector can show are left out. */
function movePoints(points, which, by, gesture, frame) {
  const now = zone(zoneId);
  const moved = points.map((point, i) => (which === null || which === i ? point.map((value, axis) => Math.round(clamp(value + by[axis]) * 1e5) / 1e5) : point));
  if (!good(now.shape, moved)) return;
  const value = { points: moved };
  if (which === null && frame) value.frame = frame.map((point) => point.map((v, axis) => clamp(v + by[axis])));
  setZone(zoneId, value, gesture);
}

function pointerUp() {
  if (!drag) return;
  drag = null;
  drawMapping();
}

function nudge(x, y, step = 1) {
  if (!zoneId) return;
  const now = zone(zoneId);
  if (nudge.of !== `${zoneId} ${corner}` || Date.now() - nudge.at > 1500) nudge.gesture = `nudge ${gestures += 1}`;
  Object.assign(nudge, { of: `${zoneId} ${corner}`, at: Date.now() });
  movePoints(now.points, corner, [x * step / WIDE, y * step / HIGH], nudge.gesture, now.frame);
  if (Date.now() - (nudge.told || 0) > 700) { nudge.told = Date.now(); act("point", { zone: zoneId, corner }); }
}

function canvasKey(e) {
  const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") act(e.shiftKey ? "redo" : "undo");
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") act("redo");
  else if (!zoneId) return;
  else if (way) nudge(...way, e.shiftKey ? 10 : 1);
  else if (e.key === "Delete" || e.key === "Backspace") removeCornerOrZone();
  else if (e.key === "Escape") { if (corner !== null) corner = null; else zoneId = ""; drawMapping(); }
  else return;
  e.preventDefault();
}

/* ---------- zones ---------- */
function addZone(shape, points) {
  const zones = plan.mapping.zones, id = freeId("z", zones), n = zones.length % 5 * 0.04;
  points ??= shape === "polygon" ? [[0.4, 0.3], [0.6, 0.3], [0.7, 0.5], [0.6, 0.7], [0.4, 0.7], [0.3, 0.5]].map(([x, y]) => [x + n, y + n])
    : [[0.3, 0.25], [0.7, 0.25], [0.7, 0.75], [0.3, 0.75]].map(([x, y]) => [x + n, y + n]);
  const layers = zone(zoneId)?.layers.length ? [...zone(zoneId).layers] : plan.mapping.layers.slice(0, 1).map((each) => each.id);
  zoneId = id;
  corner = null;
  part = "zones";
  return { part: "zones", do: "add", id, value: { ...defaults.zones, name: `${SHAPE_NAMES[shape]} ${id.slice(1)}`, shape, points, layers } };
}

function removeCornerOrZone() {
  const now = zone(zoneId);
  if (corner !== null && now.shape === "polygon" && now.points.length > 3) {
    const points = now.points.filter((_, i) => i !== corner);
    if (good("polygon", points)) { corner = null; setZone(zoneId, { points }); }
  } else if (corner === null) {
    const id = zoneId;
    zoneId = "";
    edit([{ part: "zones", do: "delete", id }]);
  } else toast("This shape needs all of its corners. Press Escape first to delete the whole zone.");
}

function reshape(now, shape) {
  let { points } = now;
  if (shape !== "polygon" && points.length !== 4 || !good(shape, points)) {
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    points = [[left, top], [right, top], [right, bottom], [left, bottom]];
  }
  corner = null;
  setZone(now.id, { shape, points, frame: null });
}

function zonePanel(now) {
  const set = (value, gesture) => setZone(now.id, value, gesture);
  const layers = [...plan.mapping.layers].reverse();
  return [
    el("div", { className: "line" }, named(now.name, (name) => set({ name }), "zone name"), press("All zones", () => { zoneId = ""; corner = null; drawMapping(); })),
    el("div", { className: "panel stack" },
      el("h3", { textContent: "Shows" }),
      el("div", { className: "chips" }, layers.map((each) => press(each.name, () => {
        set({ layers: now.layers.includes(each.id) ? now.layers.filter((id) => id !== each.id) : [...now.layers, each.id] });
      }, { "aria-pressed": String(now.layers.includes(each.id)), style: { "--mark": colorOf(each.id) }, key: `shows ${each.id}` }))),
      now.layers.length ? null : el("p", { textContent: "This zone stays dark until you choose a layer." })),
    el("div", { className: "panel stack" },
      el("h3", { textContent: "Shape" }),
      choose1(SHAPE_NAMES, now.shape, (shape) => reshape(now, shape), "shape"),
      el("div", { className: "nudge" },
        el("p", { textContent: corner === null ? "Move the zone in small steps. Tap a corner to move only that one." : `Corner ${corner + 1} of ${now.points.length}. Watch the wall, not this page.` }),
        el("div", { className: "pad" }, [["Up", 0, -1], ["Left", -1, 0], ["Right", 1, 0], ["Down", 0, 1]].map(([label, x, y]) => {
          const button = press(label, () => {}, { className: label.toLowerCase(), key: `nudge ${label}` });
          repeat(button, () => nudge(x, y));
          return button;
        }))),
      el("div", { className: "line" },
        press("Whole projection", () => { corner = null; set({ shape: now.shape === "polygon" ? "rectangle" : now.shape, points: [[0, 0], [1, 0], [1, 1], [0, 1]], frame: null }); }),
        corner !== null && now.shape === "polygon" && now.points.length > 3 && press("Remove corner", removeCornerOrZone)),
      now.shape === "polygon" ? el("p", { textContent: "Drag a small dot between two corners to add another one." }) : null),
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
      tick("On", now.on, (on) => set({ on }), "zone on")),
    el("div", { className: "line" },
      press("Duplicate", () => {
        const fresh = addZone(now.shape, now.points.map(([x, y]) => [clamp(x + 0.03), clamp(y + 0.05)]));
        edit([{ ...fresh, value: { ...copy(now), id: undefined, name: `${now.name} copy`.slice(0, 40), points: fresh.value.points, frame: null } }]);
      }),
      press("Delete zone", () => { corner = null; removeCornerOrZone(); })),
  ];
}

function zoneList() {
  const { zones } = plan.mapping;
  if (offers?.zones.length) return offerPanel();
  return [
    el("p", { textContent: zones.length ? "A zone is a place on your stage: a wall, a screen, a box. Tap one to change it." : "There is no zone yet. Add one, or let the studio find the surfaces in your room." }),
    el("div", { className: "list" }, zones.map((each) => el("button", { type: "button", onClick: () => { zoneId = each.id; corner = null; act("point", { zone: each.id }); drawMapping(); }, data: { key: each.id } },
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
        content.kind === "color" ? el("i", { style: { background: cssColor(content.color) } }) : content.kind === "black" ? el("i", { style: { background: "#000" } }) : el("img", { alt: "", data: { face: "" } })),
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
      choose1(BLEND_NAMES, each.blend, (blend) => set({ blend }), `blend ${each.id}`),
      el("p", { textContent: BLEND_HELP[each.blend] }),
      el("p", { data: { cost: "" } }),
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
  openDialog(`What does ${each.name} show?`, [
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
function toggleOffer(i) {
  if (offers.taken.has(i)) offers.taken.delete(i); else offers.taken.add(i);
  drawMapping();
}

function offerPanel() {
  const count = offers.taken.size;
  return [
    el("h3", { textContent: "Shapes in your room" }),
    el("p", { textContent: "Tap the shapes that you want to use. You can change them later." }),
    el("div", { className: "list" }, offers.zones.map((offer, i) => press(`${SHAPE_NAMES[offer.shape]} ${i + 1}`, () => toggleOffer(i), { "aria-pressed": String(offers.taken.has(i)), key: `offer ${i}` }))),
    press(count === 1 ? "Add 1 zone" : `Add ${count} zones`, () => {
      const chosen = offers.zones.filter((_, i) => offers.taken.has(i)), edits = [];
      const everything = plan.mapping.zones.length === 1 && plan.mapping.zones[0].name === "Everything" ? plan.mapping.zones[0] : null;
      const known = { mapping: copy(plan.mapping) };
      for (const offer of chosen) {
        const fresh = addZone(offer.shape, offer.points);
        plan.mapping.zones.push({ ...fresh.value, id: fresh.id });      // so that the next one gets another number
        edits.push(fresh);
      }
      plan.mapping = known.mapping;
      if (everything) edits.push({ part: "zones", do: "delete", id: everything.id });
      offers.zones = [];
      zoneId = "";
      edit(edits);
    }, { className: "main", disabled: !count, key: "take offers" }),
    press("Discard", () => { offers.zones = []; drawMapping(); }),
  ];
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
  const name = el("input", { type: "text", maxLength: 40, value: plan.name, placeholder: "Name, such as the venue", "aria-label": "Name" });
  openDialog("Mappings", [
    el("div", { className: "line save" }, name, press("Save", async () => { if (await act("save", { name: name.value })) { closeDialog(); toast(`Saved as ${plan.name}`); } }, { className: "main" })),
    ...plan.saved.map((each) => el("div", { className: "line row" }, el("b", { textContent: each }),
      el("span", {}, press("Load", async () => { if (await act("load", { name: each })) { closeDialog(); toast(`${each} is on. Undo brings back what was there.`); } }),
        press("Delete", async (e) => {
          if (e.target.dataset.sure) { if (await act("delete", { name: each })) savedMappings(); } else { e.target.dataset.sure = "1"; e.target.textContent = "Tap again"; }
        })))),
    plan.saved.length ? null : el("p", { textContent: "Save the zones and layers for each place where you play." }),
  ]);
}

/* ---------- dialog ---------- */
function openDialog(title, children) {
  const box = $("map-dialog");
  delete box.dataset.finding;
  box.replaceChildren(el("div", { className: "line" }, el("h2", { textContent: title }), press("Close", closeDialog)), ...children.filter(Boolean));
  if (!box.open) box.showModal();
  box.scrollTop = 0;
}
function closeDialog() { if ($("map-dialog").open) $("map-dialog").close(); }

/* ---------- drawing everything ---------- */
function drawMapping() {
  if (!plan || document.body.dataset.tab !== "mapping") return;
  drawCanvas();
  all("[data-on]", $("map-on")).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.on === String(plan.on))));
  $("map-undo").disabled = !plan.undo;
  $("map-redo").disabled = !plan.redo;
  text("map-saved", plan.name ? `${plan.name}${plan.changed ? " (changed)" : ""}` : "Save or load");
  $("map-off").hidden = plan.on;
  $("map-room").hidden = !plan.finder.revision;
  $("map-room").setAttribute("aria-pressed", String(room));
  $("map-snap").setAttribute("aria-pressed", String(snapping));
  all("[data-part]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.part === part)));
  for (const name of ["zones", "layers", "setlists"]) $(`map-${name}`).hidden = part !== name;
  const now = zone(zoneId), { layers, zones } = plan.mapping;
  if (part === "zones") fill($("map-zones"), JSON.stringify([now && { ...now, points: now.points.length }, corner, layers.map((each) => [each.id, each.name]), now ? 0 : zones.map((each) => [each.name, each.on, each.layers]),
    offers?.zones.length, [...offers?.taken || []]]), () => (now ? zonePanel(now) : zoneList()));
  if (part === "layers") fill($("map-layers"), JSON.stringify([layers, openLayer, zones.map((each) => each.layers), plan.setlists]), layersPanel);
  if (part === "setlists") drawSetlists();
  drawLive();
}

/* What changes all the time: the pictures of the layers, how far the setlists are, and the load. */
function drawLive() {
  const load = plan.on ? Math.round((live.load || 0) * 100) : 0;
  $("map-load").style.setProperty("--level", `${Math.min(100, load)}%`);
  text("map-percent", plan.on ? `${load} %` : "");
  $("map-crowded").hidden = !live.crowded;
  for (const card of all(".layer", $("map-layers"))) {
    const id = card.dataset.layer, each = layer(id), report = live.layers?.[id] || {};
    if (!each) continue;
    const face = card.querySelector("[data-face]"), source = thumbOf(each.content, id);
    if (face) { face.hidden = !source; if (source && face.getAttribute("src") !== source) face.src = source; }
    const now = card.querySelector("[data-now]"), says = ["show", "setlist"].includes(each.content.kind) && report.visual ? `${each.content.kind === "show" ? "Show" : each.content.name}: ${report.visual}` : contentName(each.content);
    if (now.textContent !== says) now.textContent = says;
    const problem = card.querySelector("[data-problem]");
    problem.hidden = !report.problem;
    problem.textContent = report.problem || "";
    const cost = card.querySelector("[data-cost]");
    if (cost) cost.textContent = report.size ? `Now ${report.size.join(" × ")} points, ${Math.max(report.cpu, report.gpu).toFixed(1)} ms for each picture${["", ", every second frame", ", every third frame"][report.turns - 1]}.` : "Pictures and colors cost almost nothing.";
    showPlace(card.querySelector("[data-strip]"), report);
  }
  for (const button of all("[data-key^='pause ']")) button.setAttribute("aria-pressed", String(Boolean(live.layers?.[button.dataset.key.split(" ")[1]]?.paused)));
}

/* The state of the studio, several times a second. */
function showMapping(report) {
  live = report || {};
  if (document.body.dataset.tab !== "mapping" || !csrf) return;
  const looking = plan?.finder.state && Date.now() - (showMapping.asked || 0) > 600;
  if (!plan || looking || report.revision !== plan.revision && !drag && !batches.length && !pump.busy) {
    showMapping.asked = Date.now();
    loadMapping().then(() => { if ($("map-dialog").dataset.finding) finding(); });
    return;
  }
  drawLive();
  const faces = JSON.stringify(plan.mapping.layers.map((each) => thumbOf(each.content, each.id)));
  if (!drag && faces !== showMapping.faces) { showMapping.faces = faces; drawCanvas(); }
}

/* ---------- events ---------- */
const canvas = $("map-canvas");
canvas.setAttribute("viewBox", `${-RIM} ${-RIM} ${WIDE + 2 * RIM} ${HIGH + 2 * RIM}`);
canvas.onpointerdown = pointerDown;
canvas.onpointermove = pointerMove;
canvas.onpointerup = canvas.onpointercancel = pointerUp;
canvas.onkeydown = canvasKey;
all("[data-on]").forEach((b) => { b.onclick = () => act("switch", { on: b.dataset.on === "true" }); });
all("[data-part]").forEach((b) => { b.onclick = () => { part = b.dataset.part; drawMapping(); }; });
all("[data-add-zone]").forEach((b) => { b.onclick = () => { if (plan.mapping.zones.length >= 32) toast("There is room for 32 zones"); else edit([addZone(b.dataset.addZone)]); }; });
$("map-undo").onclick = () => act("undo");
$("map-redo").onclick = () => act("redo");
$("map-saved").onclick = savedMappings;
$("map-find").onclick = findShapes;
$("map-snap").onclick = () => { snapping = !snapping; drawMapping(); };
$("map-room").onclick = () => { room = !room; drawMapping(); };
$("map-dialog").oncancel = () => { if ($("map-dialog").dataset.finding) stopFinding(); };
$("map-dialog").onclick = (e) => { if (e.target === e.currentTarget && !e.target.dataset.finding) closeDialog(); };
document.addEventListener("pointerdown", () => { holding = true; });
for (const end of ["pointerup", "pointercancel"]) document.addEventListener(end, () => { holding = false; setTimeout(drawMapping, 0); });
document.addEventListener("focusout", () => setTimeout(drawMapping, 0));
addEventListener("resize", () => { if (plan) drawMapping(); });
