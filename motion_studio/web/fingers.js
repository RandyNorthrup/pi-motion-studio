"use strict";

/* The canvas of the Mapping page under fingers and the mouse. gestures.js knows which finger has what in its hand and how far it went.
   Here that becomes a changed zone, another part of the projection to look at, and a magnifier beside a finger that covers a corner.
   Places of fingers are points of the projection as the whole canvas shows them, whatever part of it can be seen. */

const WIDE = 1280, HIGH = 720, RIM = 44;     // of the projection, and what the canvas shows around it
const CORNER = 24, SPOT = 22;                // points of the page around a corner, and around everything else, that belong to it: 44 across at least
const SLACK = 8, MOUSE_SLACK = 5;            // points of the page that a finger may move while it only taps, and of the projection for the mouse
const TWIST = 5, LEAST = 24;                 // degrees that two fingers turn without meaning it, and points that a shape is wide at least
const PALM = 90;                             // points of the page: whatever touches more than that is no finger
const MOST_ZOOM = 6, TWICE = 350;            // and the milliseconds between two taps
const LOUPE = 116, LARGER = 2.5;             // how wide the magnifier is, in points of the page, and how much larger things are in it

const canvas = $("map-canvas");
const hands = new Hands();
const places = new Map();   // how each zone was when it was taken, by its number, and the view with ""
const loupes = new Map();   // the magnifiers, by the number of their finger
const view = { x: 0, y: 0, k: 1 };          // the upper left of what can be seen, from the edge of the rim, and how many times larger that is
let guides = [], gesture = "", coming = 0, tapped = null, free = false;
let touching = matchMedia("(pointer: coarse)").matches;     // whether somebody uses a finger here

const busy = () => hands.fingers.size > 0;
/* How many points of the projection one point of the page covers: with all of it in the canvas, and now. */
const fullScale = () => (WIDE + 2 * RIM) / (canvas.clientWidth || 900);
const scaleOf = () => fullScale() / view.k;
const covers = ({ shape, points, outside }) => shape === "rectangle" && !outside && JSON.stringify(points) === "[[0,0],[1,0],[1,1],[0,1]]";

/* ---------- places ---------- */
const spotOf = (e) => { const box = canvas.getBoundingClientRect(), scale = (WIDE + 2 * RIM) / box.width; return [(e.clientX - box.left) * scale, (e.clientY - box.top) * scale]; };
const onGlass = ([x, y]) => [(x * WIDE + RIM - view.x) * view.k, (y * HIGH + RIM - view.y) * view.k];
const offGlass = ([x, y]) => [(x / view.k + view.x - RIM) / WIDE, (y / view.k + view.y - RIM) / HIGH];
const between = (points, i) => middle([points[i], points[(i + 1) % points.length]]);
const apart = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/* The small dots that add a corner or a point of the path: [which, where]. A finger only gets those that have enough room between their neighbors. */
function dots(points, closed) {
  const room = touching ? 2 * (CORNER + SPOT) * fullScale() : 0;
  return points.map((point, i) => [i + 1, between(points, i), apart(onGlass(point), onGlass(points[(i + 1) % points.length]))]).slice(0, closed ? undefined : -1).filter(([,, far]) => far >= room);
}

/* What somebody means who touches a place: a corner or a point of the path of a zone with handles, a dot that adds one, or a zone. */
function meant(e, at) {
  const near = [], now = zone(zoneId), scale = fullScale();
  const check = (kind, id, place, point, reach) => { const far = apart(onGlass(point), at) / scale; if (far <= reach) near.push({ kind, id, place, far }); };
  for (const id of new Set([zoneId, ...hands.zones])) {
    zone(id)?.points.forEach((point, i) => check("corner", id, i, point, CORNER));
    if (id === zoneId) zone(id)?.path.forEach((point, i) => check("stop", id, i, point, SPOT));
  }
  if (!near.length && now && !hands.on(zoneId).length) {
    const reach = touching ? SPOT : 9;
    if (now.shape === "polygon") for (const [i, point] of dots(now.points, true)) check("add", zoneId, i, point, reach);
    if (now.path.length) for (const [i, point] of dots(now.path, now.way === "loop")) check("add stop", zoneId, i, point, reach);
  }
  const zones = [...new Set(document.elementsFromPoint(e.clientX, e.clientY).map((node) => node.closest("#map-canvas [data-zone]")?.dataset.zone).filter(Boolean))];
  return { zones, near: near.sort((a, b) => a.far - b.far)[0] || null };
}

/* The zone on top at a place. One that covers everything is only the ground below the others until somebody chooses it. */
const topOf = (zones) => zones.find((id) => !covers(zone(id))) || "";

/* The number of the shape that the camera has found at a place, the one on top of all, or null. */
function offerAt(e) {
  const node = document.elementsFromPoint(e.clientX, e.clientY).map((each) => each.closest("#map-canvas [data-offer]")).find(Boolean);
  return node ? Number(node.dataset.offer) : null;
}

/* ---------- fingers and the mouse ---------- */
function pointerDown(e) {
  const touch = e.pointerType === "touch";
  if (e.button || touch && Math.max(e.width, e.height) > PALM) return;
  if (touch && e.isPrimary && busy()) letGo();        // the first finger of all, so the others have gone without a word
  touching = touch;
  pull();
  const at = spotOf(e), { zones, near } = meant(e, at), first = !busy();
  if (first) gesture = `fingers ${gestures += 1}`;
  let place = near?.place ?? null;
  if (near?.kind === "add") place = addCorner(near.place, gesture);
  if (near?.kind === "add stop") place = addStop(near.place, gesture);
  const kind = place === null ? "" : near.kind.includes("stop") ? "stop" : "corner";
  const id = kind ? near.id : !touch ? zones[0] || "" : zones.includes(zoneId) ? zoneId : topOf(zones);
  const grip = hands.down(e.pointerId, at, e.timeStamp / 1000, { zone: id, zones, chosen: zoneId, corner: kind === "corner" ? place : null, stop: kind === "stop" ? place : null });
  const finger = Object.assign(hands.fingers.get(e.pointerId), { touch, offer: kind ? null : offerAt(e) });
  if (finger.offer === null) takeUp(grip, touch);
  canvas.focus({ preventScroll: true });
  try { canvas.setPointerCapture(e.pointerId); } catch { /* the pointer is gone already */ }
  drawMapping();
}

/* What somebody has in the hand is the chosen one from now on. */
function takeUp(grip, touch) {
  if (grip.zone || !touch && grip.kind === "ground") chooseZone(grip.zone, grip.kind === "corner" ? grip.place : null, grip.kind === "stop" ? grip.place : null);
  if (grip.zone && grip.kind !== "stop") act("point", { zone: zoneId, corner });
}

function chooseZone(id, place = null, point = null) {
  if (id !== zoneId) part = "zones";
  [zoneId, corner, stop] = [id, place, point];
}

function pointerMove(e) {
  const finger = hands.fingers.get(e.pointerId);
  if (!finger) return;
  free = e.altKey;
  hands.move(e.pointerId, spotOf(e), finger.touch ? SLACK * fullScale() : MOUSE_SLACK, !finger.touch);
  if (finger.offer !== null && finger.moved) {      // no tap on a found shape, but a drag of what lies below it
    finger.offer = null;
    takeUp(hands.of(e.pointerId), finger.touch);
  }
  coming ||= requestAnimationFrame(() => { coming = 0; pull(); });
}

function pointerUp(e) {
  const finger = hands.fingers.get(e.pointerId);
  if (!finger) return;
  pull();
  const [grip, tap] = hands.up(e.pointerId);
  if (tap && e.type === "pointerup" && finger.offer !== null) toggleOffer(finger.offer);
  else if (tap && finger.touch && e.type === "pointerup") tapOn(grip, finger, e.timeStamp);
  settle();
}

/* The end of a gesture. Whatever was in a hand stays where it is. */
function settle() {
  if (!busy()) { guides = []; places.clear(); }
  drawMapping();
}

/* Everybody lets go: the page is not looked at any more, or a finger went away without a word. */
function letGo() {
  if (!busy()) return;
  pull();
  hands.clear();
  holding.clear();
  settle();
}

/* A finger that was only there for a moment chooses what is on top, as a click does. Two taps beside all zones bring back the whole picture. */
function tapOn(grip, { landed, zones }, now) {
  const top = topOf(zones), beside = !top && ["zone", "ground"].includes(grip.kind);
  if (beside && tapped && now - tapped.now < TWICE && apart(landed, tapped.landed) < 2 * CORNER * fullScale()) {
    chooseZone(tapped.before);
    look({ x: 0, y: 0, k: 1 });
    tapped = null;
    return;
  }
  tapped = beside ? { now, landed, before: zoneId } : null;
  if (beside) chooseZone(grip.kind === "zone" ? grip.zone : zones[0] || "");
  else if (grip.kind === "zone") chooseZone(top || grip.zone);
}

/* ---------- moving ---------- */
/* Brings everything to where the fingers are: all zones in one change, and in one step for undo. */
function pull() {
  if (!busy()) return;
  const edits = [];
  guides = [];
  for (const id of hands.zones) {
    const now = zone(id), value = now && pulled(now, taken(id, () => placeOf(now)), hands.on(id));
    if (value && good(now.shape, value.points || now.points)) edits.push({ part: "zones", id, value });
  }
  const [ground] = hands.on("");
  if (ground && !hands.zones.length) pullView(ground);
  if (edits.length) edit(edits, gesture);
  else drawCanvas();
}

/* How something was when the fingers that have it now took it. */
function taken(id, how) {
  if (places.get(id)?.times !== hands.taken[id]) places.set(id, { times: hands.taken[id], ...copy(how()) });
  return places.get(id);
}

/* What is different about a zone now, or null. */
function pulled(now, before, grips) {
  const [{ kind, fingers }] = grips.length ? grips : [{ fingers: [] }];
  if (kind === "zone" && fingers.length > 1) return spread(before, grips[0]);
  let value = null;
  for (const grip of grips) {
    const how = hands.change(grip);
    if (!how) continue;
    const by = [how[2] / view.k / WIDE, how[3] / view.k / HIGH], points = grip.kind === "corner" ? [before.points[grip.place]] : grip.kind === "stop" ? [before.path[grip.place]] : before.points;
    if (points.includes(undefined)) continue;
    const others = grip.kind === "corner" ? now.points.filter((_, i) => !grips.some((each) => each.kind === "corner" && each.place === i)) : [];
    value = { ...value, ...shifted({ ...before, ...value }, grip.kind, grip.place, snap(now.id, points, by, others)) };
  }
  return value;
}

/* Two fingers move, turn and size a zone around the point between them. Its path goes along without being turned. */
function spread({ points, frame, path }, grip) {
  const old = points.map(onGlass), sides = [0, 1].map((axis) => Math.max(...old.map((p) => p[axis])) - Math.min(...old.map((p) => p[axis])));
  const how = hands.change(grip, { slack: TWIST, least: Math.min(1, LEAST * view.k / Math.max(1e-6, Math.min(...sides))) });
  const go = (list) => carried(how, list.map(onGlass)).map(offGlass).map((point) => point.map(short));
  const fresh = go(points), [from, to] = [points, fresh].map(middle);
  if (fresh.flat().some((value) => value < -0.5 || value > 1.5)) return null;
  return { points: fresh, frame: frame && go(frame), path: path.map((point) => point.map((value, axis) => short(clamp(value + to[axis] - from[axis])))) };
}

/* Two fingers beside all zones zoom the view and move it, and one finger moves it while it is zoomed. */
function pullView(grip) {
  const { x, y, k } = taken("", () => view), how = hands.change(grip, { slack: 720, least: 1 / k, most: MOST_ZOOM / k });
  if (!how || grip.fingers.length < 2 && k === 1) return;
  const larger = how[0] * k;
  look({ x: x - how[2] / larger, y: y - how[3] / larger, k: larger });
}

/* Shows another part of the canvas, but nothing beyond its edges. */
function look({ x, y, k }) {
  const most = (size) => size * (1 - 1 / k);
  view.k = k;
  view.x = Math.min(most(WIDE + 2 * RIM), Math.max(0, x));
  view.y = Math.min(most(HIGH + 2 * RIM), Math.max(0, y));
}

/* For whoever has only one finger, or a mouse: closer to the chosen zone or corner, and back. */
function zoom() {
  letGo();
  const now = zone(zoneId), points = !now ? [[0.5, 0.5]] : corner !== null ? [now.points[corner]] : stop !== null ? [now.path[stop]] : now.points;
  const [xs, ys] = [0, 1].map((axis) => points.map((point) => point[axis] * [WIDE, HIGH][axis] + RIM)), wide = [WIDE + 2 * RIM, HIGH + 2 * RIM];
  const size = Math.max(...[xs, ys].map((list, axis) => (Math.max(...list) - Math.min(...list)) / wide[axis]));
  const k = view.k > 1 ? 1 : points.length < 2 ? 3 : Math.min(MOST_ZOOM, Math.max(1.5, 0.6 / size));
  look({ x: (Math.max(...xs) + Math.min(...xs) - wide[0] / k) / 2, y: (Math.max(...ys) + Math.min(...ys) - wide[1] / k) / 2, k });
  drawMapping();
}

/* ---------- the magnifier ---------- */
/* A finger covers the corner that it drags, so that is shown once more beside it, as far as possible from all fingers. */
function drawLoupes() {
  const box = { wide: canvas.clientWidth, high: canvas.clientHeight }, scale = fullScale(), half = LOUPE / 2;
  const fingers = [...hands.fingers.values()].map(({ at }) => at.map((value) => value / scale));
  const shown = [...hands.fingers].filter(([number, finger]) => finger.touch && finger.moved && ["corner", "stop"].includes(hands.of(number)?.kind)).slice(0, 2);
  for (const [number, loupe] of loupes) if (!shown.some(([each]) => each === number)) { loupe.node.remove(); loupes.delete(number); }
  const others = [];
  for (const [number, { at }] of shown) {
    const { zone: id, kind, place } = hands.of(number), point = zone(id)?.[kind === "corner" ? "points" : "path"][place];
    if (!point) continue;
    const loupe = loupes.get(number) || newLoupe();
    if (!loupes.has(number)) { loupes.set(number, loupe); canvas.parentNode.append(loupe.node); mirror(loupe.room); }
    const inside = (value, size) => Math.min(size - half - 4, Math.max(half + 4, value)), finger = at.map((value) => value / scale);
    const ways = Array.from({ length: 12 }, (_, i) => {
      const where = [inside(finger[0] + Math.cos(i * Math.PI / 6) * (half + 46), box.wide), inside(finger[1] + Math.sin(i * Math.PI / 6) * (half + 46), box.high)];
      const near = Math.min(...fingers.map((each) => apart(each, where)), ...others.map((each) => apart(each, where) - half + 20));
      return { where, worth: Math.min(near, half + 46) + (finger[1] - where[1]) * 0.15 + (i === loupe.way ? 20 : 0) };      // it is better above a hand, and it does not hop
    });
    loupe.way = ways.reduce((best, each, i) => (each.worth > ways[best].worth ? i : best), 0);
    const [x, y] = ways[loupe.way].where, size = LOUPE * scale / view.k / LARGER, [cx, cy] = [point[0] * WIDE, point[1] * HIGH], arm = size / 8;
    others.push([x, y]);
    loupe.glass.setAttribute("viewBox", `${cx - size / 2} ${cy - size / 2} ${size} ${size}`);
    loupe.node.style.setProperty("--thin", `${1.5 / view.k / LARGER}px`);
    loupe.node.style.transform = `translate(${x - half}px, ${y - half}px)`;
    loupe.glass.lastChild.setAttribute("d", `M${cx - arm} ${cy}H${cx + arm}M${cx} ${cy - arm}V${cy + arm}`);
    drawRoomIn(loupe.room, size, [cx - size / 2, cy - size / 2]);
  }
}

/* What lies behind the canvas also lies behind the shapes in the glass. */
function newLoupe() {
  const room = el("canvas", { hidden: true, width: 0 }), glass = draw("svg", {}, draw("use", { href: "#map-scene" }), draw("path", { class: "cross" }));
  roomCopies.add(room);
  return { node: el("div", { className: "map-loupe", "aria-hidden": "true" }, room, glass), room, glass, way: -1 };
}

/* ---------- events ---------- */
canvas.onpointerdown = pointerDown;
canvas.onpointermove = pointerMove;
canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = pointerUp;
canvas.oncontextmenu = (e) => { if (busy()) e.preventDefault(); };       // a finger that rests would open a menu
for (const what of ["gesturestart", "gesturechange"]) canvas.parentNode.addEventListener(what, (e) => e.preventDefault());       // Safari would zoom the page
for (const what of ["blur", "pagehide"]) addEventListener(what, letGo);
document.addEventListener("visibilitychange", () => { if (document.hidden) letGo(); });
$("map-zoom").onclick = zoom;
