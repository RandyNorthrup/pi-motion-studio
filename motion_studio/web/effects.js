"use strict";

/* The Effects page: what happens to the pictures on their way to the projection, what moves the knobs, and the crossfader. mapping.js has the parts that it is made of. */

const STILL = { source: "beat", shape: "sine", length: 4, low: 0, high: 1, lead: 0, calm: 0.3 };     // what a knob does at first when it moves by itself
const percent = (value) => `${Math.round(value * 100)} %`;
const inDegrees = ([low, high]) => (value) => `${Math.round(low + (high - low) * value)}°`;

let catalog = null;         // all effects, and what can move a knob
let whose = "";             // the layer whose effects are open. Without one they are those of everything
let openEffect = "", openKnob = "";

function loadEffects() {
  Object.assign($("fx-off"), { hidden: true }).style.minHeight = "";
  if (!catalog) get("/api/effects").then((answer) => { catalog = answer; drawMapping(); }).catch(() => { /* the next look tries again */ });
  return loadMapping();
}

function openEffects(id) {
  whose = id;
  openTab("effects");
}

const chainOf = () => (whose ? layer(whose).effects : plan.mapping.effects);
const kindOf = (kind) => catalog.kinds.find((each) => each.kind === kind);

/* ---------- changing them ---------- */
/* Changes an effect here at once, and in the studio soon. A knob that is still turning only sends its newest place. */
function rewire(id, data, gesture = `step ${gestures += 1}`) {
  if (whose) comeOn(gesture);
  const each = chainOf().find((one) => one.id === id), waiting = data.do === "turn" && batches.find((batch) => batch.request?.do === "turn" && batch.gesture === gesture);
  if (data.do === "turn") for (const [knob, to] of data.turns) { if (knob) each.knobs[knob - 1] = to; else each.amount = to; }
  if (data.do === "drive") {
    const moves = each.moves.length ? each.moves : [null, ...each.knobs.map(() => null)];
    moves[data.knob] = data.drive && { ...STILL, ...moves[data.knob], ...data.drive };
    each.moves = moves.some(Boolean) ? moves : [];
  }
  if (data.do === "set") Object.assign(each, data.value);
  if (waiting) waiting.request.turns = [...new Map([...waiting.request.turns, ...data.turns])];
  else batches.push({ gesture, request: { action: "effect", layer: whose, id, ...data, gesture } });
  drawMapping();
  pump();
}

/* One more, one less, or another order. The studio gives the numbers, so this waits for its answer. */
async function rechain(data) {
  const answer = await actThen("effect", { layer: whose, ...data });
  if (answer) await loadMapping();
  return answer;
}

function chooseEffect(title, onPick) {
  const heads = catalog.groups.map((group) => el("h3", { textContent: group }));
  openDialog(title, [
    el("div", { className: "chips jumps" }, catalog.groups.map((group, i) => press(group, () => heads[i].scrollIntoView({ block: "start" })))),
    ...catalog.groups.flatMap((group, i) => [heads[i], el("div", { className: "kinds" }, catalog.kinds.filter((kind) => kind.group === group && (whose || !kind.below)).map((kind) => el("button", {
      type: "button", onClick: () => { closeDialog(); onPick(kind.kind); } }, el("b", { textContent: kind.title }), el("small", { textContent: kind.about }))))]),
  ]);
}

const addEffect = () => chooseEffect("Add an effect", async (kind) => { const answer = await rechain({ do: "add", kind }); if (answer) { openEffect = ""; toast(`${kindOf(kind).title} is on`); } });

/* ---------- a knob ---------- */
/* What moves a fader by itself. ``set`` gets what changes, or null for nothing at all, and ``says`` writes a place of the fader. */
function mover(now, set, key, says) {
  const timed = now && ["beat", "time"].includes(now.source), unit = now?.source === "time" ? "s" : now?.length > 1 ? "beats" : "beat";
  const pick = (names, chosen, name) => el("div", { className: "steps" }, Object.entries(names).map(([id, label]) => press(label, () => set({ [name]: id }), { "aria-pressed": String(id === chosen), key: `${key} ${name} ${id}` })));
  const sources = pick(catalog.sources, now?.source, "source");
  sources.prepend(press("Off", () => set(null), { "aria-pressed": String(!now), key: `${key} off` }));
  const slide = (label, name, written) => fader(label, now[name], (value, gesture) => set({ [name]: value }, gesture), `${key} ${name}`, written);
  return el("div", { className: "mover stack" }, sources,
    timed ? pick(catalog.shapes, now.shape, "shape") : null,
    timed ? stepper("Once around", now.length, catalog.lengths, (length) => `${length} ${unit}`, (length) => set({ length }), `${key} length`) : null,
    now ? el("div", { className: "pair" }, slide("From", "low", says), slide("To", "high", says)) : null,
    timed ? slide("Starts ahead by", "lead") : now ? slide("Falls back slowly", "calm") : null);
}

/* A fader, and the button that says what moves it. While something moves it, there is nothing to slide. */
function moving(label, value, now, turn, drive, key, options = [], says = percent) {
  const open = openKnob === key, at = Math.min(options.length - 1, Math.floor(value * options.length));
  const body = now ? el("div", { className: "fader driven" }, el("span", { textContent: label }), el("output", { textContent: `${says(now.low).replace(" %", "")} to ${says(now.high)}` }),
    el("i", { style: { "--from": percent(Math.min(now.low, now.high)).replace(" ", ""), "--to": percent(1 - Math.max(now.low, now.high)).replace(" ", "") } }))
    : options.length ? el("div", { className: "picks" }, el("span", { textContent: label }),
      el("div", { className: "steps", role: "group", "aria-label": label }, options.map((option, i) => press(option, () => turn((i + 0.5) / options.length), { "aria-pressed": String(i === at), key: `${key} ${option}` }))))
      : fader(label, value, turn, key, says);
  return el("div", { className: "knob" }, body, moves(label, now, key), open ? mover(now, drive, key, says) : null);
}

const moves = (label, now, key) => press(now ? catalog.sources[now.source] : "Follow the music", () => { openKnob = openKnob === key ? "" : key; drawMapping(); },
  { className: "moves", "aria-pressed": String(Boolean(now)), "aria-expanded": String(openKnob === key), "aria-label": now ? `${label} moves: ${catalog.sources[now.source]}` : `Let ${label} follow the music, or move by itself`, key: `moves ${key}` });

const knobKey = (each, number) => `${whose || "all"} ${each.id} ${number}`;
const driven = (each, number) => (drive, gesture) => rewire(each.id, { do: "drive", knob: number, drive }, gesture);

function knob(each, kind, number) {
  const { label, options, turn } = number ? kind.knobs[number - 1] : { label: "Amount", options: [], turn: [] };
  return moving(label, number ? each.knobs[number - 1] : each.amount, each.moves[number], (to, gesture) => rewire(each.id, { do: "turn", turns: [[number, to]] }, gesture), driven(each, number), knobKey(each, number), options, turn.length ? inDegrees(turn) : percent);
}

/* Two knobs that are a place in the picture. */
function placePad(each, kind) {
  const dot = el("i"), show = (x, y) => { dot.style.setProperty("--x", `${x * 100}%`); dot.style.setProperty("--y", `${y * 100}%`); };
  const free = [1, 2].filter((number) => !each.moves[number]);
  let gesture = "";
  const go = (place) => {
    const turns = free.map((number) => [number, Math.round(Math.min(1, Math.max(0, place[number - 1])) * 1000) / 1000]);
    const to = [...each.knobs.slice(0, 2)];
    for (const [number, value] of turns) to[number - 1] = value;
    show(...to);
    if (turns.length) rewire(each.id, { do: "turn", turns }, gesture);
  };
  const box = el("div", { className: "spot", tabIndex: 0, role: "application", "aria-label": `${kind.title}: the place in the picture. Arrow keys move it.`, data: { key: `spot ${knobKey(each, 1)}` } }, dot);
  const at = (e) => { const edge = box.getBoundingClientRect(); return [(e.clientX - edge.left) / edge.width, (e.clientY - edge.top) / edge.height]; };
  box.onpointerdown = (e) => { gesture = `spot ${gestures += 1}`; try { box.setPointerCapture(e.pointerId); } catch { /* the finger is gone already */ } go(at(e)); };
  box.onpointermove = (e) => { if (gesture && e.buttons) go(at(e)); };
  box.onkeydown = (e) => {
    const way = { ArrowLeft: [-0.02, 0], ArrowRight: [0.02, 0], ArrowUp: [0, -0.02], ArrowDown: [0, 0.02] }[e.key];
    if (!way) return;
    e.preventDefault();
    gesture = soon(`spot ${each.id}`);
    go(each.knobs.slice(0, 2).map((value, i) => value + way[i]));
  };
  show(...each.knobs);
  const names = [1, 2].map((number) => [number, kind.knobs[number - 1].label]);
  return el("div", { className: "place" }, box,
    el("div", { className: "line" }, names.map(([number, label]) => el("span", { className: "of" }, label, moves(label, each.moves[number], knobKey(each, number))))),
    names.map(([number]) => (openKnob === knobKey(each, number) ? mover(each.moves[number], driven(each, number), knobKey(each, number)) : null)));
}

/* ---------- the chain ---------- */
function effectCard(each, at, count) {
  const kind = kindOf(each.kind), open = openEffect === each.id;
  return el("article", { className: `effect${each.on ? "" : " off"}` },
    el("div", { className: "effect-top" }, el("b", {}, el("i", { textContent: at + 1 }), kind.title),
      press(each.on ? "On" : "Off", () => rewire(each.id, { do: "set", value: { on: !each.on } }), { "aria-pressed": String(each.on), "aria-label": `${kind.title} is ${each.on ? "on" : "off"}`, key: `on ${each.id}` }),
      press(open ? "Less" : "More", () => { openEffect = open ? "" : each.id; drawMapping(); }, { "aria-expanded": String(open), key: `more ${each.id}` })),
    open ? el("div", { className: "stack more" }, el("p", { textContent: kind.about }),
      el("div", { className: "steps pairs" },
        press("Earlier", () => rechain({ do: "move", id: each.id, to: at - 1 }), { disabled: !at, key: `up ${each.id}` }), press("Later", () => rechain({ do: "move", id: each.id, to: at + 1 }), { disabled: at === count - 1, key: `down ${each.id}` }),
        press("Another effect", () => chooseEffect(`Instead of ${kind.title}`, (fresh) => rechain({ do: "set", id: each.id, value: { kind: fresh } })), { key: `swap ${each.id}` }),
        press("Back to defaults", () => rewire(each.id, { do: "set", value: { amount: 1, knobs: kind.knobs.map((one) => one.start), moves: [] } }), { key: `defaults ${each.id}` }),
        press("Remove", () => rechain({ do: "delete", id: each.id }), { key: `remove ${each.id}` }))) : null,
    knob(each, kind, 0),
    kind.pad ? placePad(each, kind) : null,
    kind.knobs.map((_, i) => (kind.pad && i < 2 ? null : knob(each, kind, i + 1))));
}

const redoes = () => (plan.redo && status.ready?.redo) || "";       // the ready show that would begin again

function chainHead(chain) {
  const full = chain.length >= catalog.most;
  return [press("Add effect", addEffect, { className: "main", disabled: full, key: "add effect" }),
    el("span", { textContent: full ? `All ${catalog.most} places are taken` : chain.length ? `${chain.length} of ${catalog.most}` : "" }),
    el("span", { className: "last" }, press("Undo", () => act("undo"), { disabled: !plan.undo }), press(redoes() ? `Redo: ${redoes()}` : "Redo", () => act("redo"), { disabled: !plan.redo, key: "redo" }),
      press("Remove all", () => rechain({ do: "clear" }), { disabled: !chain.length }))];
}

const EMPTY = "No effect yet. Add one and turn its knobs while the show is on. A picture goes through them from the first to the last.";

/* How a layer lies on those below it. */
function layerMix(each) {
  const set = (value, gesture) => setLayer(each.id, value, gesture), key = `opacity ${each.id}`;
  return [el("h3", { textContent: "Mix with the layers below" }),
    moving("Opacity", each.opacity, each.move, (opacity, gesture) => set({ opacity }, gesture), (drive, gesture) => set({ move: drive && { ...STILL, ...each.move, ...drive } }, gesture), key),
    blends(each, set), el("p", { textContent: BLEND_HELP[each.blend] })];
}

const sideOf = (each) => el("div", { className: "side", style: { "--mark": colorOf(each.id) } }, el("b", { textContent: each.name }),
  choose1({ a: "A", "": "Always", b: "B" }, each.side, (to) => setLayer(each.id, { side: to }), `side ${each.id}`));

/* ---------- drawing everything ---------- */
function drawEffects() {
  if (!catalog) return;
  if (whose && !layer(whose)) whose = "";
  const { layers } = plan.mapping, up = [...layers].reverse(), now = whose ? layer(whose) : null, chain = chainOf();
  tellOff();
  const names = up.map((each) => [each.id, each.name, each.effects.length]);
  fill($("fx-whose"), JSON.stringify([whose, names, plan.mapping.effects.length]), () => [["", "Everything", plan.mapping.effects.length], ...names].map(([id, name, count]) => press(count ? `${name} · ${count}` : name,
    () => { whose = id; openEffect = openKnob = ""; drawMapping(); }, { "aria-pressed": String(id === whose), style: { "--mark": id ? colorOf(id) : "var(--bone)" }, key: `whose ${id}` })));
  fill($("fx-head"), JSON.stringify([whose, chain.length, plan.undo, plan.redo, redoes()]), () => chainHead(chain));
  fill($("fx-chain"), JSON.stringify([whose, chain, openEffect, openKnob]), () => (chain.length ? chain.map((each, at) => effectCard(each, at, chain.length)) : el("p", { textContent: EMPTY })));
  $("fx-layer").hidden = !now;
  if (now) fill($("fx-layer"), JSON.stringify([now.id, now.opacity, now.move, now.blend, openKnob === `opacity ${now.id}`]), () => layerMix(now));
  fill($("fx-layers"), JSON.stringify(up.map((each) => [each.id, each.name, each.side])), () => up.map(sideOf));
  const on = (side) => up.filter((each) => each.side === side).map((each) => each.name).join(", ");
  text("fx-sides", on("a") || on("b") ? `${on("a") || "Nothing"} | ${on("b") || "Nothing"}` : "No layer has a side yet");
  showMix();
}

/* Tells that the mapping is off. Once that is on again, the box stays with other words until somebody opens the page the next time,
   and it does not come while somebody holds something: all below it would jump, and a finger would be on something else. */
function tellOff() {
  const box = $("fx-off");
  if (!plan.on && box.hidden) { if (holding.size) return; box.hidden = false; }
  if (box.hidden) return;
  text("fx-told", plan.on ? "The mapping is on. Layers and the crossfader work now." : "The mapping is off: the projection shows one visual on the whole surface, so only the effects of everything work. Layers and the crossfader need the mapping.");
  $("fx-zones").setAttribute("aria-pressed", String(plan.on));
  if (!plan.on) box.style.minHeight = `${box.offsetHeight}px`;
}

/* ---------- the crossfader ---------- */
function showMix() {
  const slider = $("fx-mix"), { mix } = status;
  if (Number(slider.value) !== mix) slider.value = mix;
  for (const [id, end] of [["fx-a", 0], ["fx-b", 100]]) $(id).setAttribute("aria-pressed", String(mix === end));
}

/* Follows a hand on the crossfader. The studio gets the newest place, and never more of them than it needs for a smooth way. */
async function glide(mix) {
  held.set("mix", Date.now() + 1500);
  status.mix = glide.next = mix;
  showMix();
  if (glide.busy) return;
  glide.busy = true;
  while (glide.next !== null) {
    const place = glide.next;
    glide.next = null;
    const { error } = await post("/api/config", { mix: place });
    if (error) { toast(error); takeBack(["mix"]); }
    await new Promise((done) => { setTimeout(done, 60); });
  }
  glide.busy = false;
}

$("fx-mix").oninput = (e) => glide(Number(e.target.value));
for (const side of ["a", "b"]) $(`fx-${side}`).onclick = () => { held.delete("mix"); act("mix", { to: side }); };
$("fx-zones").onclick = () => switchMapping(true);
