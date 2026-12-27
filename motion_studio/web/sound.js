"use strict";

/* The Sound page: a mixer. Everything that is connected has a strip of its own, and so has every output. The faders take
   several fingers at once. The meters come as a stream of their own while somebody looks. */

const SOUND_KINDS = { line: "Cable", camera: "Webcam microphone", phone: "Bluetooth", computer: "Network", inside: "On this Raspberry Pi" };
const TAPER = [[0, -60], [0.25, -30], [0.5, -12], [0.75, 0], [1, 10]];       // where a fader is, and what that means in dB. The most room is where it matters
const LOWEST = -60;                     // dB. There, a fader is silent, and a meter empty
const NEAR = 1.5;                       // dB. As near to 0, a fader in the hand stays there
const LOW_CUTS = [0, 40, 50, 60, 70, 80, 90, 100, 110, 120, 140, 160, 180, 200, 250, 300, 350, 400];     // Hz. Below 40 nobody hears a difference
const SIDE_NAMES = { both: "Stereo", mixed: "Mono", left: "Only left", right: "Only right", swapped: "Swapped" };
const FIRST_SOUND = { gain: 0, low_cut: 0, bass: 0, middle: 0, middle_at: 1000, treble: 0, pan: 0, even: 0, gate: -80, late: 0 };
const decibels = (value) => (value <= LOWEST ? "Off" : `${value > 0 ? "+" : ""}${Math.round(value * 10) / 10} dB`);
const ALREADY = "What other apps play comes out of the speakers already. Here it only moves the picture.";
const QUIET = 4000;                     // milliseconds without sound until somebody should know
const sideways = (value) => (value === 0 ? "Center" : `${Math.abs(value)} % ${value < 0 ? "left" : "right"}`);
const hertz = (value) => (value >= 1000 ? `${value / 1000} kHz` : `${value} Hz`);

const ownSound = new Map();             // what somebody is changing right now: the studio may lag behind. "id name": [value, until when]
const unsent = new Map();               // how to tell the studio the newest of what it does not know yet, in this order
const strips = new Map();               // the parts of each strip that move, by its id
let loudest = {}, heardAt = Date.now(), shownAt = 0, meterLine = null, meterFrame = 0, sending = false, turn = 0, more = null;      // ``shownAt``: when a meter of what moves the picture has last shown anything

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
const flip = (kind, each, name) => setSound(kind, each.id, name, !soundOf(each, name));

/* ---------- a fader ---------- */
/* It moves by as much as the finger does, so a touch alone changes nothing. */
function verticalFader(label, read, write) {
  const cap = el("i"), says = el("output"), track = el("div", { className: "ride", role: "slider", tabIndex: 0, "aria-label": label, "aria-valuemin": LOWEST, "aria-valuemax": 10, "aria-orientation": "vertical" },
    ...[10, 0, -12, -30, LOWEST].map((mark) => el("small", { textContent: mark === LOWEST ? "Off" : mark > 0 ? `+${mark}` : mark, style: { "--at": faderAt(mark) } })), cap);
  let from = null, tapped = 0;
  const to = (value) => write(Math.min(10, Math.max(LOWEST, Math.round(value * 2) / 2)));
  track.onpointerdown = (e) => {
    if (e.button) return;
    e.preventDefault();
    track.setPointerCapture(e.pointerId);
    track.focus({ preventScroll: true });
    from = { y: e.clientY, at: faderAt(read()), moved: false };
  };
  track.onpointermove = (e) => {
    if (!from) return;
    const way = from.y - e.clientY;
    if (!from.moved && Math.abs(way) < 4) return;
    from.moved = true;
    const value = faderSays(from.at + way / track.clientHeight);
    to(Math.abs(value) < NEAR ? 0 : value);
  };
  track.onpointerup = track.onpointercancel = () => {
    if (from && !from.moved) {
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
  return { track, says, show };
}

const meterBars = () => { const bars = [el("i"), el("i")], box = el("div", { className: "bars", "aria-hidden": "true" }, bars); return { box, bars, tops: [0, 0] }; };

function toggle(label, title, act) {
  return el("button", { type: "button", textContent: label, title, onClick: act });
}

/* ---------- the strips ---------- */
function inputStrip(each) {
  const now = () => (status.audio.channels.find((one) => one.id === each.id) || each);
  const ride = verticalFader(`Level of ${each.name}`, () => soundOf(now(), "level"), (value) => setSound("set", each.id, "level", value)), meter = meterBars();
  const parts = {
    ride, meter, says: el("small", { className: "state" }),
    picture: toggle("Picture", "It moves the picture", () => audio({ action: "picture", id: each.id, on: !now().picture })),
    speaker: toggle("Speakers", "It comes out of the speakers", () => (each.kind === "inside" ? toast(ALREADY) : flip("set", now(), "speaker"))),
    mute: toggle("Mute", "Silent, for the picture and the speakers", () => flip("set", now(), "mute")),
    solo: toggle("Solo", "Only this one", () => flip("set", now(), "solo")),
    more: toggle("More", "Tone, sides and more", () => moreOf(each.id)),
  };
  parts.box = el("article", { className: "desk-strip", "aria-label": each.name, data: { id: each.id } },
    el("h4", { textContent: each.name }), parts.says, el("div", { className: "column" }, ride.track, meter.box), ride.says, parts.picture, parts.speaker, el("div", { className: "pair" }, parts.mute, parts.solo), parts.more);
  return parts;
}

function outputStrip(each) {
  const now = () => (status.audio.outputs.find((one) => one.id === each.id) || each);
  const ride = verticalFader(`Volume of ${each.name}`, () => soundOf(now(), "level"), (value) => setSound("way", each.id, "level", value)), meter = meterBars();
  const parts = {
    ride, meter, says: el("small", { className: "state" }),
    on: toggle("On", "The speakers get their sound here", () => audio({ action: "output", id: each.id, on: !now().on })),
    mute: toggle("Mute", "Silent, until you tap again", () => flip("way", now(), "mute")),
    test: toggle("Test", "Two short notes", async (e) => { e.target.disabled = true; await audio({ action: "test", id: each.id }); e.target.disabled = false; }),
    more: toggle("More", "Delay and sides", () => moreOf(each.id)),
  };
  parts.box = el("article", { className: "desk-strip out", "aria-label": each.name, data: { id: each.id } },
    el("h4", { textContent: each.name }), parts.says, el("div", { className: "column" }, ride.track, meter.box), ride.says, parts.on, parts.mute, parts.test, parts.more);
  return parts;
}

function masterStrip() {
  const ride = verticalFader("Volume of all outputs", () => soundOf({ id: "master", level: status.audio.master }, "level"), (value) => setSound("master", "master", "level", value)), meter = meterBars();
  const limit = el("small", { className: "state" });
  return { ride, meter, says: limit, box: el("article", { className: "desk-strip master", "aria-label": "All outputs", data: { id: "master" } }, el("h4", { textContent: "All outputs" }), limit, el("div", { className: "column" }, ride.track, meter.box), ride.says) };
}

/* Why nobody can hear an input or an output, in short. The projection says the same. */
function whySilent(each, solo) {
  return soundOf(each, "mute") ? "Muted" : solo && soundOf(each, "solo") === false ? "Silent: Solo is on elsewhere" : soundOf(each, "level") <= LOWEST ? "Level is off" : "";
}

const pressed = (button, on) => button.setAttribute("aria-pressed", String(Boolean(on)));

function inputState(each) {
  if (!each.there) return "Not connected";
  if (each.failed) return "Not working";
  if (each.kind === "inside" && !each.open) return "Off until you tap Picture";
  return "";
}

/* What moves the picture, in a sentence. */
function whatMoves({ channels = [], auto, trouble, now, missing }) {
  if (trouble && !now) return `${trouble.text}.`;
  if (now && !trouble && Date.now() - heardAt > QUIET) return `${now.name} is connected, but ${Date.now() - shownAt < QUIET ? "very quiet" : "silent"}. Is the music on, and the level up?`;
  if (missing) return now ? `Until ${missing} is back, ${now.name} moves the picture.` : `Until ${missing} is back, the visuals move to music of their own.`;
  if (auto) return now ? `The best input that has music moves the picture. Now: ${now.name}` : "Nothing is connected, so the visuals move to music of their own.";
  const chosen = channels.filter((each) => each.picture).map((each) => each.name).join(" + ");
  return chosen ? `Chosen for the picture: ${chosen}` : "Nothing moves the picture. Tap Picture at an input, or Choose by itself.";
}

/* Strips are only built again when something has come or gone. */
function showMixer() {
  const { channels = [], outputs = [], master = 0, auto, trouble } = status.audio || {}, solo = channels.some((each) => each.open && soundOf(each, "solo"));
  if (document.body.dataset.tab !== "sound") return;
  const known = JSON.stringify([channels.map((each) => [each.id, each.name, each.kind]), outputs.map((each) => [each.id, each.name])]), box = $("mixer-in");
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    strips.clear();
    for (const each of channels) strips.set(each.id, inputStrip(each));
    for (const each of outputs) strips.set(each.id, outputStrip(each));
    strips.set("master", masterStrip());
    const halves = box.closest(".desk-halves");
    halves.style.setProperty("--in", `${Math.max(channels.length, 2)}fr`);
    halves.style.setProperty("--out", `${outputs.length + 1}fr`);
    box.replaceChildren(...channels.map((each) => strips.get(each.id).box));
    $("mixer-out").replaceChildren(...[...outputs.map((each) => each.id), ...outputs.length ? ["master"] : []].map((id) => strips.get(id).box));
  }
  for (const each of channels) {
    const parts = strips.get(each.id), silent = whySilent(each, solo), says = inputState(each) || silent || (each.instead ? "Moves the picture for now" : SOUND_KINDS[each.kind]);
    parts.ride.show(soundOf(each, "level"));
    for (const name of ["speaker", "mute", "solo"]) pressed(parts[name], soundOf(each, name));
    pressed(parts.picture, each.picture);
    parts.picture.classList.toggle("auto", Boolean(auto && each.picture));
    parts.speaker.setAttribute("aria-disabled", String(each.kind === "inside"));
    parts.box.classList.toggle("gone", !each.there || each.failed);
    parts.box.classList.toggle("quiet", Boolean(silent));
    parts.more.classList.toggle("changed", Object.entries(FIRST_SOUND).some(([name, first]) => name !== "late" && soundOf(each, name) !== first) || soundOf(each, "side") !== "both" || soundOf(each, "voice"));
    if (parts.says.textContent !== says) parts.says.textContent = says;
  }
  for (const each of outputs) {
    const parts = strips.get(each.id), silent = whySilent(each), says = each.failed ? "Not working" : each.on ? silent || (each.waits ? "Waiting for sound" : soundOf(each, "late") ? `${soundOf(each, "late")} ms later` : "") : "Off";
    parts.ride.show(soundOf(each, "level"));
    pressed(parts.on, each.on);
    pressed(parts.mute, soundOf(each, "mute"));
    parts.box.classList.toggle("gone", !each.on || each.failed);
    parts.box.classList.toggle("quiet", Boolean(silent));
    parts.more.classList.toggle("changed", Boolean(soundOf(each, "late")) || soundOf(each, "side") !== "both");
    if (parts.says.textContent !== says) parts.says.textContent = says;
  }
  strips.get("master")?.ride.show(soundOf({ id: "master", level: master }, "level"));
  pressed($("mixer-auto"), auto);
  text("mixer-now", whatMoves(status.audio || {}));
  $("mixer-trouble").hidden = !trouble;
  if (trouble) { $("mixer-trouble").firstElementChild.textContent = trouble.text; $("mixer-trouble").lastElementChild.textContent = trouble.end; }
  $("mixer-none").hidden = channels.some((each) => each.there && each.kind !== "inside");
  $("mixer-outs").hidden = !outputs.length;
  $("out-usual").disabled = Boolean(status.audio?.usual);        // it keeps its place, so that nothing else gets there under a finger
  text("out-usual", status.home ? "As set in Pi Home" : "Back to the usual one");
  $("mixer-silent").hidden = !outputs.length || channels.some((each) => each.there && soundOf(each, "speaker"));
  followMore();
}

/* ---------- the meters ---------- */
/** Follow them while the page is open and somebody sees it. */
function followMeters() {
  const wanted = Boolean(csrf) && document.body.dataset.tab === "sound" && !document.hidden;
  if (wanted === Boolean(meterLine)) return;
  heardAt = Date.now();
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
  if (loudest.picture > 0) heardAt = Date.now();
  if (status.audio?.channels.some((each) => (each.picture || each.instead) && meterAt(Math.max(...(loudest.in?.[each.id] || [0]).slice(0, 2))) > 0)) shownAt = Date.now();
  $("mixer-level").style.setProperty("--level", `${Math.round((loudest.picture || 0) * 40) * 2.5}%`);
  meterFrame = requestAnimationFrame(moveMeters);
}

/* ---------- more about one of them ---------- */
/* The dialog shows what counts now, also if the projection, a fader of TouchOSC or another phone has changed it. Each part of it that can change has a ``follow``. */
function followMore() {
  if (!more) return;
  const each = [...status.audio.channels, ...status.audio.outputs].find((one) => one.id === more.id);
  if (!$("map-dialog").open || !more.parts[0].isConnected) more = null;       // closed, or another one has taken its place
  else if (each) for (const part of more.parts) part.follow(each);
  else closeDialog();         // somebody else has taken it from the mixer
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

function moreOf(id) {
  const channel = status.audio.channels.find((each) => each.id === id), output = status.audio.outputs.find((each) => each.id === id);
  if (output) {
    openMore(output, [
      soundSlider("way", output, "late", "Later than the others", [0, 500, 5], (value) => `${value} ms`, "For speakers that are heard too early, such as the ones on the stage when the TV is late. The picture waits for the first output that is on."),
      el("h3", { textContent: "Sides" }), sideChoice("way", output, ["both", "mixed", "left", "right"]), el("p", { textContent: "Mono is right for one single speaker." }),
    ]);
    return;
  }
  const slider = (...rest) => soundSlider("set", channel, ...rest), db = (low, high) => [low, high, 1], voice = el("input", { type: "checkbox", onChange: (e) => setSound("set", id, "voice", e.target.checked) });
  const remove = press("Remove from the mixer", () => { closeDialog(); inTurn({ action: "remove", id }, id); });
  openMore(channel, [
    channel.kind === "inside" ? el("p", { textContent: ALREADY }) : null,
    slider("gain", "Gain", db(-20, 40), decibels, "Before everything else. Raise it for a soft microphone until the meter is mostly green."),
    el("h3", { textContent: "Tone" }),
    slider("low_cut", "Low cut", [], (value) => (value ? hertz(value) : "Off"), "Takes away rumble and hum. 80 to 120 Hz for voices.", LOW_CUTS),
    slider("bass", "Bass", db(-15, 15), decibels), slider("middle", "Middle", db(-15, 15), decibels), slider("middle_at", "Middle frequency", [200, 6000, 100], hertz), slider("treble", "Treble", db(-15, 15), decibels),
    el("h3", { textContent: "Sides" }), sideChoice("set", channel, Object.keys(SIDE_NAMES)),
    slider("pan", "Balance", [-100, 100, 5], sideways),
    el("h3", { textContent: "Voice and noise" }),
    following(el("label", { className: "switch" }, "A voice: the others get softer while it speaks", voice), (now) => { voice.checked = soundOf(now, "voice"); }),
    slider("even", "Even out", [0, 100, 5], (value) => `${value} %`, "Loud parts softer, soft parts louder."),
    slider("gate", "Gate", [-80, -20, 2], (value) => (value <= -80 ? "Off" : `${value} dB`), "Silent below this level, so that the noise of a room does not move the picture."),
    el("div", { className: "line row" },
      press("Back to defaults", async () => { if (await inTurn({ action: "default", id }, id)) toast("As in the beginning"); }),
      following(remove, (now) => { remove.hidden = now.there; })),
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
      : "The studio works like a Bluetooth speaker: play music on the phone, and it moves the picture. The phone itself is silent then, so its music comes out of the outputs above.");
  text("bluetooth", visible ? "Stop" : "Connect a phone");
  $("bluetooth").hidden = Boolean(no_phones);
  $("bluetooth").classList.toggle("main", !visible);
  $("bluetooth").onclick = () => audio({ action: "visible", on: !visible });
  const box = $("phones"), known = JSON.stringify(phones);
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    box.replaceChildren(...phones.map(({ id, name, on, plays }) => el("div", { className: "line" }, plays ? `${name}, connected` : on ? `${name}, connected, but it sends no music` : `${name}, not connected`, press("Forget", () => inTurn({ action: "forget", id }, `phone:${id}`)))));
  }
  pressed($("clicks"), clicks);
  text("clicks", clicks ? "Stop the clicks" : "Play one click a second");
  $("together").hidden = !(status.audio.outputs || []).length;
  showMixer();
  followMeters();
}

$("mixer-auto").onclick = () => audio({ action: "auto", on: !status.audio.auto });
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
  const before = new Set((status.audio.channels || []).filter((each) => each.there).map((each) => each.id));
  toast("Searching…");
  await audio({ action: "scan" });
  setTimeout(() => {
    const there = status.audio.channels.filter((each) => each.there), fresh = there.filter((each) => !before.has(each.id));
    toast(fresh.length ? `Found: ${fresh.map((each) => each.name).join(", ")}` : there.length ? `${there.length} found, nothing new` : "Nothing found");
  }, 3000);
};
$("open-sound").onclick = $("open-sound-too").onclick = () => openTab("sound");
document.addEventListener("visibilitychange", followMeters);
