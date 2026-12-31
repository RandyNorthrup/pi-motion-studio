"use strict";

/* The Sound page: a mixer. Everything that is connected has a strip of its own, and so has every output. The faders take
   several fingers at once. The meters come as a stream of their own while somebody looks. */

const TAPER = [[0, -60], [0.25, -30], [0.5, -12], [0.75, 0], [1, 10]];       // where a fader is, and what that means in dB. The most room is where it matters
const LOWEST = -60;                     // dB. There, a fader is silent, and a meter empty
const NEAR = 1.5;                       // dB. As near to 0, a fader in the hand stays there
const LOW_CUTS = [0, 40, 50, 60, 70, 80, 90, 100, 110, 120, 140, 160, 180, 200, 250, 300, 350, 400];     // Hz. Below 40 nobody hears a difference
const SIDE_NAMES = { both: "Stereo", mixed: "Mono", left: "Only left", right: "Only right", swapped: "Swapped" };
const FIRST_SOUND = { level: 0, gain: 0, low_cut: 0, bass: 0, middle: 0, middle_at: 1000, treble: 0, pan: 0, even: 0, gate: -80, late: 0 };
const decibels = (value) => (value <= LOWEST ? "Off" : `${value > 0 ? "+" : ""}${Math.round(value * 10) / 10} dB`);
const sideways = (value) => (value === 0 ? "Center" : `${Math.abs(value)} % ${value < 0 ? "left" : "right"}`);
const hertz = (value) => (value >= 1000 ? `${value / 1000} kHz` : `${value} Hz`);

const ownSound = new Map();             // what somebody is changing right now: the studio may lag behind. "id name": [value, until when]
const unsent = new Map();               // how to tell the studio the newest of what it does not know yet, in this order
const strips = new Map();               // the parts of each strip that move, by its id
let loudest = {}, meterLine = null, meterFrame = 0, sending = false, turn = 0, more = null;

const between2 = (x, from, to) => { let i = 1; while (i < TAPER.length - 1 && x > TAPER[i][from]) i++; const a = TAPER[i - 1], b = TAPER[i]; return a[to] + (Math.min(Math.max(x, a[from]), b[from]) - a[from]) / (b[from] - a[from]) * (b[to] - a[to]); };
const faderAt = (value) => between2(value, 1, 0), faderSays = (place) => between2(place, 0, 1);
const meterAt = (peak) => Math.min(1, Math.max(0, 1 + 20 * Math.log10(Math.max(peak, 1e-5)) / -LOWEST));

/* ---------- telling the studio ---------- */
/* A fader that moves only sends its newest place, and never more than one message at a time. */
function setSound(kind, id, name, value) {
  ownSound.set(`${id} ${name}`, [value, Date.now() + 1500]);
  unsent.set(`${turn} ${kind} ${id} ${name}`, async () => {
    const { error } = await post("/api/audio", kind === "master" ? { action: "master", level: value } : { action: kind, id, set: { [name]: value } });
    if (error) { toast(error); ownSound.delete(`${id} ${name}`); }
    ownSound.has(`${id} ${name}`) && (ownSound.get(`${id} ${name}`)[1] = Date.now() + 700);
  });
  showMixer();
  sendSound();
}

/* What changes all of an input, or all of them if there is no ``id``. It waits for what is on its way, which would undo it, and what the hand has set before does not count any more. */
function inTurn(data, id = "") {
  turn += 1;
  for (const key of [...ownSound.keys()]) if (!id || key.startsWith(`${id} `)) ownSound.delete(key);
  return new Promise((done) => { unsent.set(`${turn}`, async () => done(await audio(data))); sendSound(); });
}

async function sendSound() {
  if (sending) return;
  sending = true;
  while (unsent.size) {
    const [key, tell] = unsent.entries().next().value;
    unsent.delete(key);
    await tell();
  }
  sending = false;
}

const soundOf = (each, name) => { const own = ownSound.get(`${each.id} ${name}`); return own && own[1] > Date.now() ? own[0] : each[name]; };

/* ---------- a fader ---------- */
/* It moves by as much as the finger does, so a touch alone changes nothing. A finger has to take it by its knob: beside that it scrolls the page, and nobody makes the room silent by accident. */
/* It stands, or it lies down in a strip that has the row to itself. */
function mixerFader(label, read, write) {
  const knob = el("i"), says = el("output"), track = el("div", { className: "ride", role: "slider", tabIndex: 0, "aria-label": label, "aria-valuemin": LOWEST, "aria-valuemax": 10, "aria-orientation": "vertical" }, ...marks([10, 0, -12, -30, LOWEST], faderAt), knob);
  let from = null, tapped = 0;
  const lies = () => track.getAttribute("aria-orientation") === "horizontal";
  const to = (value) => write(Math.min(10, Math.max(LOWEST, Math.round(value))));
  track.onpointerdown = (e) => {
    if (e.button || e.pointerType === "touch" && e.target !== knob) return;
    e.preventDefault();
    track.setPointerCapture(e.pointerId);
    track.focus({ preventScroll: true });
    from = { x: e.clientX, y: e.clientY, at: faderAt(read()), moved: false, knob: e.target === knob };
  };
  track.onpointermove = (e) => {
    if (!from) return;
    const way = lies() ? e.clientX - from.x : from.y - e.clientY;
    if (!from.moved && Math.abs(way) < 4) return;
    from.moved = true;
    const value = faderSays(from.at + way / (lies() ? track.clientWidth : track.clientHeight));
    to(Math.abs(value) < NEAR ? 0 : value);
  };
  track.onpointerup = track.onpointercancel = () => {
    if (from && !from.moved && from.knob) {
      if (Date.now() - tapped < 400) to(0);
      tapped = Date.now();
    }
    from = null;
  };
  track.onkeydown = (e) => {
    const step = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 6, PageDown: -6 }[e.key];
    if (step) to(read() + step); else if (e.key === "Home") to(0); else if (e.key === "End") to(LOWEST); else return;
    e.preventDefault();
  };
  const show = (value) => {
    track.style.setProperty("--now", faderAt(value));
    track.setAttribute("aria-valuenow", value);
    track.setAttribute("aria-valuetext", decibels(value));
    if (says.textContent !== decibels(value)) says.textContent = decibels(value);
  };
  return { track, says, show, held: () => from !== null, lie: (flat) => track.setAttribute("aria-orientation", flat ? "horizontal" : "vertical") };
}

const marks = (values, at) => values.map((mark) => el("small", { textContent: mark === LOWEST && at === faderAt ? "Off" : mark > 0 ? `+${mark}` : mark, style: { "--at": at(mark) } }));
const meterBars = () => { const bars = [el("i"), el("i")], box = el("div", { className: "bars", "aria-hidden": "true" }, bars); return { box, bars, tops: [0, 0] }; };

function toggle(label, title, act) {
  return el("button", { type: "button", textContent: label, title, onClick: act });
}

/* ---------- the strips ---------- */
/* The studio says what there is to do about each device, see channels() in ears.py. The rest of its strip is not there. */
function deviceStrip(each, out) {
  const now = () => (out ? status.audio.outputs : status.audio.channels).find((one) => one.id === each.id) || each;
  const ride = mixerFader(`Level of ${each.name}`, () => soundOf(now(), "level"), (value) => setSound(out ? "way" : "set", each.id, "level", value)), meter = meterBars();
  const parts = {
    ride, meter, about: el("span", { className: "kind" }), says: el("small", { className: "state" }), scale: el("div", { className: "scale", "aria-hidden": "true" }, ...marks([0, -20, -40, LOWEST], (value) => 1 - value / LOWEST)),
    main: toggle("", "", () => audio({ action: out ? "output" : "play", id: each.id, on: !now().on })),
    solo: toggle("Solo", "Only this one at the speakers", () => setSound("set", each.id, "solo", !soundOf(now(), "solo"))),
    more: toggle("", "", () => (now().details.length ? detailsOf(each.id) : testOf(parts.more, each.id))),
  };
  parts.main.className = "power";
  parts.solo.className = "solo";
  parts.more.className = "details";
  parts.column = el("div", { className: "column" }, ride.track, parts.scale, meter.box);
  parts.box = el("article", { className: out ? "desk-strip out" : "desk-strip", "aria-label": each.name, data: { id: each.id } }, el("h4", { textContent: each.name }), parts.about, parts.says, parts.main, parts.column, ride.says, parts.solo, parts.more);
  return parts;
}

function masterStrip() {
  const ride = mixerFader("Level of all outputs", () => soundOf({ id: "master", level: status.audio.master }, "level"), (value) => setSound("master", "master", "level", value)), meter = meterBars();
  const limit = el("small", { className: "state" });
  return { ride, meter, says: limit, box: el("article", { className: "desk-strip master", "aria-label": "All outputs", data: { id: "master" } }, el("h4", { textContent: "All outputs" }), el("span", { className: "kind" }), limit, el("div", { className: "power" }), el("div", { className: "column" }, ride.track, meter.box), ride.says) };
}

const pressed = (button, on) => button.setAttribute("aria-pressed", String(Boolean(on)));

function showStrip(each) {
  const parts = strips.get(each.id), power = each.button === "on" || each.button === undefined;       // an output is on or off as well
  say(parts.about, each.about);
  say(parts.says, each.state);
  say(parts.main, power ? (each.on ? "On" : "Off") : "Speakers");
  pressed(parts.main, each.on);
  pressed(parts.solo, soundOf(each, "solo"));
  parts.main.hidden = each.button === "";
  parts.ride.track.hidden = parts.ride.says.hidden = !each.fader;
  parts.scale.hidden = each.fader;
  parts.column.hidden = each.button === undefined ? !each.fader : each.button === "on" && !each.on;
  parts.column.classList.toggle("still", !each.fader);
  parts.solo.hidden = !each.solos;
  parts.more.hidden = each.button !== undefined && !each.details.length;
  say(parts.more, each.details.length ? "Details" : "Test");          // an output that has nothing to set now can still be tried
  parts.more.title = each.details.length ? "What else can be set" : "Two short notes there";
  parts.more.classList.toggle("changed", each.changed);
  parts.ride.show(soundOf(each, "level"));
  parts.box.classList.toggle("leads", Boolean(each.leads));
  parts.box.classList.toggle("lit", each.on);
  parts.box.classList.toggle("bad", each.mood === "bad");
}

const say = (box, words) => { if (box.textContent !== words) box.textContent = words; };

/* The one choice at the top. */
function showFollow({ follow = [], hint = "", says = "" }) {
  const box = $("follow"), known = JSON.stringify(follow.map((each) => [each.id, each.name, each.there]));
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    box.replaceChildren(...follow.map((each) => press(each.there ? each.name : `${each.name}, not connected`, () => audio({ action: "follow", id: each.id }))));
  }
  follow.forEach((each, at) => { pressed(box.children[at], each.on); box.children[at].classList.toggle("away", !each.there); });
  box.parentElement.hidden = !follow.length;       // with only one input there is nothing to choose
  text("follow-hint", hint);
  text("mixer-now", says);
}

/* Strips are only built again when something has come or gone. */
function showMixer() {
  const { channels = [], outputs = [], master = 0, sum, trouble, usual = {}, silence = "", away = [] } = status.audio || {};
  if (document.body.dataset.tab !== "sound") return;
  const known = JSON.stringify([channels.map((each) => [each.id, each.name]), outputs.map((each) => [each.id, each.name])]), box = $("mixer-in");
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    strips.clear();
    for (const each of channels) strips.set(each.id, deviceStrip(each, false));
    for (const each of outputs) strips.set(each.id, deviceStrip(each, true));
    strips.set("master", masterStrip());
    box.replaceChildren(...channels.map((each) => strips.get(each.id).box));
    $("mixer-out").replaceChildren(...outputs.map((each) => strips.get(each.id).box), strips.get("master").box);
  }
  const all_out = strips.get("master"), halves = box.closest(".desk-halves");
  all_out.box.hidden = !(sum || all_out.ride.held());         // a hand at it brings it to 0, and it must not disappear under that
  all_out.ride.show(soundOf({ id: "master", level: master }, "level"));
  halves.style.setProperty("--in", `${Math.max(channels.length, 2)}fr`);
  halves.style.setProperty("--out", `${Math.max(outputs.length + !all_out.box.hidden, 2)}fr`);
  for (const each of [...channels, ...outputs]) showStrip(each);
  for (const [row, many] of [[channels, channels.length], [outputs, outputs.length + !all_out.box.hidden]]) {
    for (const each of row) { const { box: strip, ride } = strips.get(each.id); strip.classList.toggle("lies", many === 1); ride.lie(many === 1); }       // the whole row is there for one, and what comes below is seen earlier
  }
  showFollow(status.audio || {});
  $("mixer-trouble").hidden = !trouble;
  if (trouble) { $("mixer-trouble").firstElementChild.textContent = trouble.text; $("mixer-trouble").lastElementChild.textContent = trouble.end; }
  $("mixer-none").hidden = channels.some((each) => each.kind !== "inside");
  $("mixer-outs").hidden = !outputs.length;
  $("out-home").hidden = !(usual.on && usual.home);
  $("out-usual").hidden = Boolean(usual.on);
  text("out-usual", `Back to ${usual.name}`);
  text("mixer-silent", silence);
  $("mixer-silent").hidden = !silence;
  $("away").hidden = !away.length;
  if ($("away-list").dataset.known !== JSON.stringify(away)) {
    $("away-list").dataset.known = JSON.stringify(away);
    $("away-list").replaceChildren(...away.map(({ id, name }) => el("div", { className: "line" }, name, press("Forget", () => inTurn({ action: "remove", id }, id)))));
  }
  followMore();
}

/* ---------- the meters ---------- */
/** Follow them while the page is open and somebody sees it. */
function followMeters() {
  const wanted = Boolean(csrf) && document.body.dataset.tab === "sound" && !document.hidden;
  if (wanted === Boolean(meterLine)) return;
  if (!wanted) { meterLine.abort(); meterLine = null; loudest = {}; return; }
  const own = meterLine = new AbortController();
  readMeters(own).catch(() => { /* the page is closed, or the studio has gone */ }).finally(() => { if (meterLine === own) { meterLine = null; setTimeout(followMeters, 1000); } });
  cancelAnimationFrame(meterFrame);
  meterFrame = requestAnimationFrame(moveMeters);
}

async function readMeters(own) {
  const answer = await fetch("/api/meters", { cache: "no-store", signal: own.signal }), reader = answer.body.getReader(), decode = new TextDecoder();
  if (!answer.ok) throw new Error(answer.status);
  for (let rest = ""; ;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + decode.decode(value, { stream: true })).split("\n");
    rest = lines.pop();
    if (lines.length) loudest = JSON.parse(lines.at(-1));      // only the newest counts
  }
}

function moveMeters() {
  if (!meterLine) { for (const { meter } of strips.values()) for (const bar of meter.bars) bar.style.setProperty("--level", 0); return; }
  for (const [id, parts] of strips) {
    const [left = 0, right = 0, held = 1, clips = 0] = id === "master" ? loudest.sum || [] : loudest.in?.[id] || loudest.out?.[id] || [];
    [left, right].forEach((peak, side) => {
      const { tops } = parts.meter, goal = meterAt(peak);
      tops[side] = goal > tops[side] ? goal : tops[side] + (goal - tops[side]) * 0.25;
      parts.meter.bars[side].style.setProperty("--level", tops[side].toFixed(3));
    });
    if (id === "master") {
      const busy = held < 0.97 ? `Limiter: ${Math.round(20 * Math.log10(held))} dB` : "";
      if (parts.says.textContent !== busy) parts.says.textContent = busy;
    } else if (clips > (parts.clips ?? clips)) { parts.meter.box.classList.add("clip"); parts.clipped = Date.now(); }
    else if (parts.clipped && Date.now() - parts.clipped > 3000) { parts.meter.box.classList.remove("clip"); parts.clipped = 0; }
    parts.clips = clips;
  }
  $("mixer-level").style.setProperty("--level", `${Math.round((loudest.picture || 0) * 40) * 2.5}%`);
  meterFrame = requestAnimationFrame(moveMeters);
}

/* ---------- more about one of them ---------- */
/* The dialog shows what counts now, also if the projection, a fader of TouchOSC or another phone has changed it. Each part of it that can change has a ``follow``. */
function followMore() {
  if (!more) return;
  const each = [...status.audio.channels, ...status.audio.outputs].find((one) => one.id === more.id);
  if (!$("map-dialog").open || !more.parts[0].isConnected) more = null;       // closed, or another one has taken its place
  else if (each?.details.length) for (const part of more.parts) part.follow(each);
  else closeDialog();         // it has been unplugged, or has nothing to set now
}

const following = (node, follow) => Object.assign(node, { follow });

function openMore(each, parts) {
  openDialog(each.name, parts);
  more = { id: each.id, parts: all("*", $("map-dialog")).filter((part) => part.follow) };
  followMore();
}

/* ``ends``: the lowest and the highest value and the step, or with ``stops`` all that it can be, equally far from each other. */
function soundSlider(kind, each, name, title, ends, says, help, stops) {
  const [low, high, step] = stops ? [0, stops.length - 1, 1] : ends, at = (value) => (stops ? stops.findLastIndex((stop) => stop <= value) : value);
  const input = el("input", { type: "range", min: low, max: high, step }), output = el("output");
  const back = el("button", { type: "button", className: "default", textContent: `Back to ${says(FIRST_SOUND[name])}`, onClick: () => setSound(kind, each.id, name, FIRST_SOUND[name]) });
  input.oninput = () => setSound(kind, each.id, name, stops ? stops[input.value] : Number(input.value));
  return following(el("div", { className: "stack tight" }, el("label", { className: "fader" }, title, output, input), help ? el("p", { textContent: help }) : null, back), (now) => {
    const value = soundOf(now, name);
    if (Number(input.value) !== at(value)) input.value = at(value);
    if (output.textContent !== says(value)) output.textContent = says(value);
    input.setAttribute("aria-valuetext", says(value));
    back.hidden = value === FIRST_SOUND[name];
  });
}

function sideChoice(kind, each, names) {
  const buttons = names.map((name) => press(SIDE_NAMES[name], () => setSound(kind, each.id, "side", name)));
  return following(el("div", { className: "choice wrap", role: "group", "aria-label": "Sides" }, buttons), (now) => names.forEach((name, at) => pressed(buttons[at], soundOf(now, "side") === name)));
}

async function testOf(button, id) {
  button.disabled = true;
  await audio({ action: "test", id });
  button.disabled = false;
}

/* All that there can be about one kind of thing. What does nothing at the moment is hidden, as the studio says it, and comes while the dialog is open. */
function detailsOf(id) {
  const output = status.audio.outputs.find((each) => each.id === id), each = output || status.audio.channels.find((one) => one.id === id), kind = output ? "way" : "set", room = each.kind === "camera";
  const about = (names, part) => { const { follow } = part; return following(part, (now) => { part.hidden = !names.some((name) => now.details.includes(name)); follow?.(now); }); };
  const slider = (name, ...rest) => about([name], soundSlider(kind, each, name, ...rest)), db = (low, high) => [low, high, 1], title = (words, ...names) => about(names, el("h3", { textContent: words }));
  const voice = el("input", { type: "checkbox", onChange: (e) => setSound("set", id, "voice", e.target.checked) });
  const speaks = about(["voice"], el("div", { className: "stack tight" }, el("label", { className: "switch" }, room ? "Use it as a voice through the speakers" : "A voice: the others get softer while it speaks", voice),
    room ? el("p", { textContent: "The music gets softer while somebody speaks. Keep the microphone away from the speakers, or it howls." }) : null)), { follow } = speaks;
  following(speaks, (now) => { voice.checked = soundOf(now, "voice"); follow(now); });
  const restore = following(press("Back to defaults", async () => { if (await inTurn({ action: "default", id }, id)) toast("As in the beginning, and as loud as before"); }), (now) => { restore.hidden = !now.changed; });
  const sides = (names) => about(["side"], sideChoice(kind, each, names));
  openMore(each, output ? [
    slider("late", "Later than the others", [0, 500, 5], (value) => `${value} ms`, "For speakers that are heard too early, such as the ones on the stage when the TV is late. The show waits for the first output that is on. For headphones with Bluetooth, the others wait by themselves."),
    title("Sides", "side"), sides(["both", "mixed", "left", "right"]), about(["side"], el("p", { textContent: "Mono is right for one single speaker." })),
    press("Play a test sound", (e) => testOf(e.target, id)),
  ] : [
    room ? speaks : null,
    slider("gain", "Gain", db(-20, 40), decibels, "Before everything else. Raise it for a soft microphone until the meter is mostly green."),
    title("Tone", "low_cut", "bass", "middle", "treble"),
    slider("low_cut", "Low cut", [], (value) => (value ? hertz(value) : "Off"), "Takes away rumble and hum. 80 to 120 Hz for voices.", LOW_CUTS),
    slider("bass", "Bass", db(-15, 15), decibels), slider("middle", "Middle", db(-15, 15), decibels), slider("middle_at", "Middle frequency", [200, 6000, 100], hertz), slider("treble", "Treble", db(-15, 15), decibels),
    title("Sides", "side", "pan"), sides(Object.keys(SIDE_NAMES)),
    slider("pan", "Balance", [-100, 100, 5], sideways),
    title("Voice and noise", ...room ? [] : ["voice"], "even", "gate"), room ? null : speaks,
    slider("even", "Even out", [0, 100, 5], (value) => `${value} %`, "Loud parts softer, soft parts louder."),
    slider("gate", "Gate", [-80, -20, 2], (value) => (value <= -80 ? "Off" : `${value} dB`), "Silent below this level, so that the noise of a room does not move the show."),
    restore,
  ]);
}

/* ---------- everything about sound that is not a strip ---------- */
function showAudio({ strangers = [], no_phones, visible, phones = [], clicks }) {
  const [stranger] = strangers;
  $("stranger").hidden = !stranger;
  if (stranger) {
    text("stranger-name", `${stranger.name} can send its sound.`);
    $("stranger-use").onclick = () => audio({ action: "use", id: stranger.id });
  }
  text("bluetooth-help", no_phones ? `${no_phones}.`
    : visible ? `Open the Bluetooth settings of the phone and choose Motion Studio. ${visible} seconds left.`
      : "The studio works like a Bluetooth speaker: play music on the phone, and the show follows it. The phone itself is silent then, so its music comes out of the outputs above.");
  text("bluetooth", visible ? "Stop" : "Connect a phone");
  $("bluetooth").hidden = Boolean(no_phones);
  $("bluetooth").classList.toggle("main", !visible);
  $("bluetooth").onclick = () => audio({ action: "visible", on: !visible });
  const box = $("phones"), known = JSON.stringify(phones);
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    box.replaceChildren(...phones.map(({ id, name, on, plays, turned_down }) => el("div", { className: "line" }, turned_down ? `${name}, connected. Its own volume is 0: turn it up there` : plays ? `${name}, connected` : on ? `${name}, connected, but it sends no music` : `${name}, not connected`, press("Forget", () => inTurn({ action: "forget", id }, `phone:${id}`)))));
  }
  pressed($("clicks"), clicks);
  text("clicks", clicks ? "Stop the clicks" : "Play one click a second");
  $("together").hidden = !(status.audio.outputs || []).length;
  showMixer();
  followMeters();
}

$("mixer-trouble").lastElementChild.onclick = () => inTurn({ action: "mend" });
$("out-usual").onclick = () => audio({ action: "usual" });
/* Whoever goes to another page does not want to hear the clicks any more that this one has begun. */
let clicking = false;
function endClicks() {
  if (clicking) audio({ action: "click", on: false });
  clicking = false;
}
$("clicks").onclick = () => { clicking = !status.audio.clicks; audio({ action: "click", on: clicking }); };
$("scan").onclick = async () => {
  const before = new Set((status.audio.channels || []).map((each) => each.id));
  toast("Searching…");
  await audio({ action: "scan" });
  setTimeout(() => {
    const there = status.audio.channels, fresh = there.filter((each) => !before.has(each.id));
    toast(fresh.length ? `Found: ${fresh.map((each) => each.name).join(", ")}` : there.length ? `${there.length} found, nothing new` : "Nothing found");
  }, 3000);
};
$("open-sound").onclick = $("open-sound-too").onclick = () => openTab("sound");
document.addEventListener("visibilitychange", followMeters);
