"use strict";

const $ = (id) => document.getElementById(id);
const all = (query, root = document) => [...root.querySelectorAll(query)];

const ORDER_HELP = {
  one: "The visual stays until you change it, also after a restart. So does one that you choose in the library.",
  loop: "The visuals follow each other in the order of the library.",
  shuffle: "Random order. Each visual comes once before any comes twice.",
};
const POOL_HELP = {
  all: "Next, Loop and Shuffle take any visual of the library.",
  best: "Next, Loop and Shuffle only take the best visuals: those with the most color, detail and movement.",
  liked: "Next, Loop and Shuffle only take your favorites. As long as you have none, they take all.",
};
const NOTHING = {
  all: "There are no visuals.",
  liked: "No favorites yet. Press Favorite while a visual is on.",
  hidden: "No visual is hidden.",
};
const KEYS = [  // what, and how: controller, keyboard, mouse
  ["Next visual", "RT or A / R2 or Cross", "Space or →", "Wheel button"],
  ["Previous visual", "LT or B / L2 or Circle", "Backspace or ←", "Side button"],
  ["Go to a number", "In the bar: Visual", "Type the number", "In the bar: Visual"],
  ["Blackout", "View / Create", ". or 0", ""],
  ["Splash", "X / Square", "B", "Click"],
  ["Favorite", "Y / Triangle", "F", ""],
  ["Sensitivity", "LB RB / L1 R1", "↑ ↓", ""],
  ["Push the picture", "Left stick", "W A S D", "Drag"],
  ["Turn and zoom", "Right stick", "Q E and + −", "Wheel"],
  ["Swirl", "Press a stick", "Z X", ""],
  ["Bar with everything", "Menu / Options", "Enter", "Right click"],
  ["The same while live", "Hold Menu", "Hold Enter", "Hold right button"],
  ["Library", "In the bar", "L, then type", "In the bar"],
  ["Mapping", "In the bar", "M", "In the bar"], ["Ready shows", "In the bar", "F5", "In the bar"],
  ["Sound", "In the bar", "F3", "In the bar"], ["Effects", "In the bar", "F4", "In the bar"],
  ["Tap the tempo", "In the bar", "T", "In the bar"],
  ["Move the beat", "", "[ and ]", ""],
  ["Help", "Xbox or PS button", "H or F1", "In the bar"],
  ["Back to a default", "Press the right stick, in a menu", "Home, in a menu", ""],
];
const TO_HOME = ["Home screen", "Hold the Xbox, PS or Steam button", "", ""];     // only if there is one
const KINDS = { line: "Cable", camera: "Webcam", phone: "Bluetooth", computer: "Network" };
const CYCLES = [5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600];      // seconds that a visual may stay, as at the projection
const POLL = 330;         // milliseconds between two looks at the state while the show page is open. Otherwise every third.

let csrf = "";
let status = {};
let list = { pool: "all", page: 0, shown: 0, count: 0, asked: 0 };
let notes = null;         // how many notes of the studio have been shown
const held = new Map();   // settings that are being changed: the studio may lag behind
const told = {};          // the state as the studio has told it the last time, without what somebody has just changed here
const SILENT = 3000;      // milliseconds without an answer until the page says so
let heard = 0, looked = 0;                // when the last answer came, and when the page has looked the last time

/* ---------- talking to the studio ---------- */
async function get(path, more) {
  const key = csrf, answer = await fetch(path, { cache: "no-store", ...more });
  if (answer.status === 401) refused(key);
  if (answer.status === 404 && (path === "/api/status" || path === "/api/me")) location.replace("/");  // the home screen has come back, with a page of its own
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return answer.json();
}

async function post(path, data = {}) {
  const key = csrf;
  let answer;
  try {
    answer = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(data) });
  } catch {
    toast("No connection. Is this device still on the Wi-Fi of the studio?");
    return { error: "No connection" };
  }
  const result = await answer.json().catch(() => ({}));
  if (answer.ok) return result;
  if (answer.status === 401 && path !== "/api/login" && path !== "/api/link") refused(key);
  return { error: result.error || "That did not work" };
}

// Shows the change at once, and takes it back if it does not arrive. Returns whether the studio has accepted it.
async function change(data) {
  Object.assign(status, data);
  show();
  const { error } = await post("/api/config", data);
  if (error) {
    toast(error);
    takeBack(Object.keys(data));
  }
  await refresh();
  return !error;
}

/* What somebody has changed here has not arrived. So the page shows again what the studio has told. */
function takeBack(names) {
  for (const name of names) { held.delete(name); status[name] = told[name]; }
  show();
}

async function lights(data) {
  const { error } = await post("/api/lights", data);
  if (error) toast(error);
  await refresh();
  return !error;
}

/* Another visual takes a moment to load, and nobody should press twice because nothing seems to happen. */
const asked = { id: null, until: 0 };
function loading() {
  Object.assign(asked, { id: status.show?.id, until: Date.now() + 700 });      // by then the studio says so itself
  show();
}
function want(data) {
  loading();
  return lights(data);
}

/* Whoever taps twice hits what has just come or gone under the finger. So for a moment after a dialog has opened or closed, a second tap at the same place does not count. A tap elsewhere does, and a key. */
const BOUNCE = 500, SAME_PLACE = 40;
let turned = 0, tapSpot = [0, 0];
new MutationObserver(() => { turned = Date.now(); }).observe($("map-dialog"), { attributes: true, attributeFilter: ["open"] });
document.addEventListener("click", (e) => {
  if (!e.detail) return;
  if (Date.now() - turned < BOUNCE && Math.hypot(e.clientX - tapSpot[0], e.clientY - tapSpot[1]) < SAME_PLACE) { e.preventDefault(); e.stopPropagation(); } else tapSpot = [e.clientX, e.clientY];
}, true);

async function audio(data) {
  const { error } = await post("/api/audio", data);
  if (error) toast(error);
  await refresh();
}

function toast(text) {
  const box = $("toast");
  box.textContent = text;
  if (box.showPopover) { box.popover = "manual"; if (box.matches(":popover-open")) box.hidePopover(); box.showPopover(); }      // in front of a dialog as well
  box.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => box.classList.remove("show"), Math.max(2600, text.length * 65));
}

function text(id, value) {
  if ($(id).textContent !== value) $(id).textContent = value;
}

/* ---------- signing in ---------- */
function signedOut() {
  csrf = "";
  $("gate").hidden = false;
  $("studio").hidden = true;
  showEye();
}

/* The studio does not know this device. If a question was still on its way while the password changed, the answer is for the ``key`` of before, and says nothing about the new one. */
let changing = false;
function refused(key) {
  if (key === csrf && !changing) signedOut();
}

let word = new URLSearchParams(location.search).get("in");       // from the code on the projection
if (word) history.replaceState(null, "", "/");

async function start() {
  try {
    let me = await get("/api/me");
    if (word && !me.signed_in) {
      me = await post("/api/link", { word });
      word = "";
      if (me.error) toast(me.error);
    }
    if (me.signed_in) enter(me.csrf); else signedOut();
  } catch {
    toast("Connecting to the studio…");
    setTimeout(start, 1500);
  }
}

/* How another device gets here: one code at a time, and it signs the device in as well. The hotspot of the Raspberry Pi may come and go. */
const way = { all: [], now: 0, asked: 0 };
async function loadWays() {
  way.asked = Date.now();
  try {
    const found = await get("/api/ways");
    if (found.ways.length !== way.all.length) way.now = 0;
    way.all = found.ways;
    $("bluetooth-way").hidden = !found.bluetooth;
    text("bluetooth-way", found.bluetooth && `Without any Wi-Fi: a paired phone or tablet also reaches these controls, and TouchOSC the studio, at ${found.bluetooth.replace("http://", "")}`);
    showWay();
  } catch { /* they come with the next look at this page */ }
}

function showWay() {
  const now = way.all[way.now], next = way.all[way.now + 1];
  if (!now) return;
  text("way-title", now.title);
  text("way-line", now.line);
  text("way-detail", now.detail);
  $("way-code").src = `/api/way.png?n=${way.now}&${way.asked}`;
  $("way-next").hidden = way.all.length < 2;
  text("way-next", !next ? "Back to the first code" : now.joins ? "It is in the Wi-Fi now: next code" : "The device is not in this Wi-Fi");
}
$("way-next").onclick = () => { way.now = (way.now + 1) % way.all.length; showWay(); if (status.show_qr_overlay) post("/api/way", { n: way.now }); };

async function enter(token) {
  csrf = token;
  $("gate").hidden = true;
  $("studio").hidden = false;
  list.asked = 0;
  await refresh();
  loadWays();
}

/* ---------- showing the state ---------- */
async function refresh() {
  try {
    const fresh = await get("/api/status", { signal: AbortSignal.timeout?.(5000) });      // in a Wi-Fi that is gone, a question may wait for minutes
    heard = Date.now();
    Object.assign(told, fresh);
    for (const [name, until] of held) if (until > Date.now()) delete fresh[name]; else held.delete(name);
    Object.assign(status, fresh);
    show();
  } catch { /* the next look tries again */ }
  showLost();
}

/* Without an answer, the page would look as if everything were all right. */
function showLost() {
  const lost = Date.now() - heard > SILENT;
  if (lost !== $("lost").hidden) return;
  $("lost").hidden = !lost;
  if (lost) takeBack([...held.keys()]);
  else if (plan) loadMapping();       // what somebody has changed there meanwhile has not arrived
}

function picture(image, number) {
  const source = `/light/${number}.jpg`;
  image.hidden = !number;
  if (number && image.getAttribute("src") !== source) image.src = source;
}

function show() {
  const now = status.show || {};
  picture($("now-picture"), now.id);
  const coming = now.coming || asked.id === now.id && asked.until > Date.now();
  text("now-name", !now.name ? "Loading visuals…" : coming ? "The visual that you want is loading…" : `#${now.id}  ${now.name}`);
  const away = status.mapping?.show === false;        // the mapping or a ready show has visuals of its own, so nobody sees this one
  for (const id of ["back", "next", "like", "hide"]) $(id).disabled = !now.id || id === "back" && now.first && !coming && !away || away && (id === "like" || id === "hide");
  $("like").setAttribute("aria-pressed", String(Boolean(now.liked)));
  for (const id of ["blackout", "fade"]) {
    $(id).setAttribute("aria-pressed", String(Boolean(status[id])));
    $(id).lastElementChild.textContent = status[id] ? "Tap to bring the light back" : "";
  }
  showWhy();
  $("left").style.width = away || now.left === null || now.left === undefined ? "0" : `${now.left / status.show_seconds * 100}%`;
  $("level").style.setProperty("--level", `${Math.round((now.level || 0) * 40) * 2.5}%`);
  const sound = status.audio || {};
  text("ear", sound.now ? sound.now.name : now.id ? "No input: made-up music" : "");
  text("order-help", ORDER_HELP[status.show_order] || "");
  text("pool-help", POOL_HELP[status.show_pool] || "");
  const staying = status.show_order === "one";
  $("cycle").hidden = staying;
  text("every", withUnit(status.show_seconds, " s"));
  for (const [by, end] of [["-1", 0], ["1", -1]]) $("cycle").querySelector(`[data-every="${by}"]`).disabled = status.show_seconds === CYCLES.at(end);
  $("order").hidden = $("stay").hidden = away;
  $("order-away").hidden = !away;
  if (away) text("order-away", status.ready?.on ? `${status.ready.title} has an order of its own. ${status.ready.parts.length > 1 ? "Next and Back go from one part to the other." : "Next brings another visual of it."}` : "The mapping has visuals of its own. Give a layer a setlist there, and Next and Back go through it.");
  $("stay").setAttribute("aria-pressed", String(staying));
  text("stay-name", staying ? "Staying on this one" : "Stay on this one");
  text("stay-help", staying ? "Tap to let the visuals change by themselves again" : now.left === null || now.left === undefined ? "" : `The next one comes in ${withUnit(now.left, " s")}`);
  $("problem").hidden = !status.problem;
  text("problem", status.problem || "");
  if ($("home").hidden === Boolean(status.home)) { $("home").hidden = !status.home; showKeys(showKeys.device); }

  for (const box of all("[data-setting]")) {
    const value = status[box.dataset.setting];
    if (value === undefined) continue;
    if (box.type === "checkbox") box.checked = value;
    else if (box.type === "range") { box.value = value; showOutput(box); }
    else all("button", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === String(value))));
    showDefault(box, value);
  }

  all(".visual[data-visual]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.visual) === now.id)));
  if (now.id && !list.asked) loadVisuals(true);
  if (away) text("now-name", "The mapping is on");
  showAudio(sound);
  showSync(status.sync);
  showCollection(status.download || {}, now);
  showFacts();
  showMapping(status.mapping);
  showReady();
  showEye();

  // What the studio has to say appears here as well, because the projection is silent while it is live.
  const [count, note] = status.note || [0, ""];
  if (notes !== null && count > notes && note) toast(note);
  notes = count;
}

/* Why the projection is dark, in the picture of every page. Otherwise somebody looks for a fault that is not there. */
function showWhy() {
  const [what, how] = status.blackout ? ["Blackout", "Tap Blackout on the Show page to bring the light back."] : status.fade ? ["Faded out", "Tap Fade out on the Show page to bring the light back."]
    : status.brightness === 0 ? ["Brightness is at 0 %", "Raise it on the Show page."] : status.mapping?.dark ? ["Nothing to see", status.mapping.dark] : [];
  const known = `${what} ${how}`;
  if (showWhy.known === known) return;
  showWhy.known = known;
  for (const box of all(".why")) {
    box.hidden = !what;
    box.replaceChildren(...(what ? [el("b", { textContent: what }), el("span", { textContent: how })] : []));
  }
}

const withUnit = (value, unit) => (unit === " s" && value >= 60 ? `${Math.floor(value / 60)} min${value % 60 ? ` ${value % 60} s` : ""}` : `${value}${unit}`);
function showOutput(input) {
  input.parentElement.querySelector("output").textContent = withUnit(Number(input.value), input.dataset.unit);
}

/* Under a setting that has been changed, a button that brings back its default. A switch needs none. */
function showDefault(box, value) {
  const name = box.dataset.setting, first = status.defaults?.[name];
  if (first === undefined || box.type === "checkbox") return;
  if (!box.back) {
    const says = box.type === "range" ? withUnit(first, box.dataset.unit) : all("button", box).find((b) => b.dataset.value === String(first)).textContent;
    box.back = Object.assign(document.createElement("button"), { type: "button", className: "default", textContent: `Back to default: ${says}`, onclick: () => { held.delete(name); change({ [name]: first }); } });
    (box.closest("label, .every") || box).after(box.back);
  }
  box.back.hidden = value === first;
}

/* A button that has to be tapped twice. The second half of a double tap is no answer: nobody has read the question by then. */
function twice(button, question, action) {
  const label = button.textContent;
  let until = 0;
  button.onclick = () => {
    const left = until - Date.now();
    if (left > 4000 - BOUNCE) return;
    if (left > 0) { until = 0; button.textContent = label; action(); return; }
    until = Date.now() + 4000;
    button.textContent = question;
    setTimeout(() => { if (Date.now() >= until) button.textContent = label; }, 4050);
  };
}

/* A list of buttons that is only built again when something has come or gone. */
function choices(id, options, chosen, action) {
  const box = $(id), known = JSON.stringify(options);
  if (box.dataset.options !== known) {
    box.dataset.options = known;
    box.replaceChildren(...options.map((option) => {
      const button = Object.assign(document.createElement("button"), { textContent: option.name, onclick: () => audio({ action, id: option.id }) });
      if (option.hint) button.append(Object.assign(document.createElement("small"), { textContent: option.hint }));
      button.dataset.id = option.id;
      return button;
    }));
  }
  all("button", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.id === chosen)));
}

function showAudio({ now, wanted = "", inputs = [], bluetooth, visible, phones = [], speaker, speakers = [] }) {
  const there = inputs.some((input) => input.id === wanted);
  choices("inputs", [{ id: "", name: "Automatic", hint: now && !there ? now.name : "" }, ...inputs.map(({ id, name, kind }) => ({ id, name, hint: KINDS[kind] }))],
    there ? wanted : "", "input");
  const stranger = inputs.find((input) => !input.known);
  $("stranger").hidden = !stranger;
  if (stranger) {
    text("stranger-name", `${stranger.name} can send its sound.`);
    $("stranger-use").onclick = () => audio({ action: "input", id: stranger.id });
  }

  $("inputs-none").hidden = inputs.length > 0;
  $("speaker-test").hidden = !speakers.length || speaker === "off";

  text("bluetooth-help", !bluetooth ? "No Bluetooth found on this Raspberry Pi."
    : visible ? `Open the Bluetooth settings of the phone and choose Motion Studio. ${visible} seconds left.`
      : "The studio works like a Bluetooth speaker: play music on the phone, and it moves the picture.");
  text("bluetooth", visible ? "Stop" : "Connect a phone");
  $("bluetooth").hidden = !bluetooth;
  $("bluetooth").classList.toggle("main", !visible);
  $("bluetooth").onclick = () => audio({ action: "visible", on: !visible });
  const box = $("phones"), known = JSON.stringify(phones);
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    box.replaceChildren(...phones.map(({ id, name, on }) => {
      const line = Object.assign(document.createElement("div"), { className: "line", textContent: on ? `${name}, connected` : name });
      line.append(Object.assign(document.createElement("button"), { textContent: "Forget", onclick: () => audio({ action: "forget", id }) }));
      return line;
    }));
  }
  $("speaker-box").hidden = !bluetooth || !phones.length;
  choices("speakers", [...speakers, { id: "off", name: "Nowhere" }], speaker, "speaker");
}

/* The studio comes with a few visuals, and fetches the large collection if somebody wants it. */
function showCollection(download, now) {
  if (list.own && now.own === false) loadVisuals(true);  // it has arrived
  list.own = now.own ?? list.own;  // unknown while the show begins again
  const busy = Boolean(download.state), percent = Math.floor((download.done || 0) * 100);
  $("collection").hidden = !download.size || !(busy || now.own);
  text("collection-title", `${(download.visuals || 0).toLocaleString("en-US")} more visuals`);
  text("collection-help", download.problem || (download.state === "loading" ? `Downloading: ${percent} %. The show goes on, and you can close this page.`
    : busy ? "Almost done. Checking the file."
      : `The studio downloads them by itself (${(download.size / 1e9).toFixed(1)} GB). Connect the Raspberry Pi to the internet first, by cable or Wi-Fi.`));
  $("collection-start").hidden = busy;
  $("collection-meter").hidden = !busy;
  $("collection-meter").setAttribute("aria-valuenow", percent);
  $("collection-done").style.width = `${percent}%`;
}

function rows(id, pairs) {
  const box = $(id);
  if (box.children.length !== pairs.length * 2) box.replaceChildren(...pairs.flatMap(() => [document.createElement("dt"), document.createElement("dd")]));
  pairs.flat().forEach((value, i) => { if (box.children[i].textContent !== value) box.children[i].textContent = value; });
}

function showFacts() {
  rows("facts", [
    ["Frame rate", `${Math.round(status.fps || 0)} per second`],
    ["Temperature", status.temperature || "n/a"],
    ["Power supply", status.power_ok === false ? "Too weak. Use 5 V with 2.5 A or more." : "Good"],
  ]);
}

function showKeys(device) {
  showKeys.device = device;
  all("[data-device]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.device === device)));
  rows("keys", [...KEYS, ...(status.home ? [TO_HOME] : [])].filter((line) => line[device]).map((line) => [line[0], line[device]]));
}

/* ---------- the library ---------- */
async function loadVisuals(fresh) {
  if (fresh) list = { ...list, page: 0, shown: 0 };
  const asked = list.asked += 1;
  let found;
  try {
    found = await get(`/api/lights?pool=${list.pool}&page=${list.page}&q=${encodeURIComponent($("search").value)}`);
  } catch { return; }
  if (asked !== list.asked) return;  // something else has been typed since
  if (fresh) $("visuals").replaceChildren();
  $("visuals").append(...found.pictures.map((visual) => {
    const button = Object.assign(document.createElement("button"), { className: "visual", onclick: () => choose(visual) });
    button.dataset.visual = visual.id;
    button.append(
      Object.assign(document.createElement("img"), { alt: "", loading: "lazy", src: `/light/${visual.id}.jpg` }),
      Object.assign(document.createElement("span"), { textContent: visual.name }),
      Object.assign(document.createElement("small"), { textContent: [`#${visual.id}`, visual.liked && "Favorite", visual.strobe && "Strobe"].filter(Boolean).join("  ") }),
    );
    return button;
  }));
  list.shown += found.pictures.length;
  list.page += 1;
  list.count = found.count;
  showCount();
}

function showCount() {
  const count = list.count.toLocaleString("en-US");
  text("found", !list.count ? ($("search").value.trim() ? "No visual has this name or number." : NOTHING[list.pool])
    : list.pool === "hidden" ? `${count} hidden. Tap one to bring it back.` : `${count} ${list.count === 1 ? "visual" : "visuals"}. Tap one to play it.`);
  $("more").hidden = list.shown >= list.count;
}

async function choose(visual) {
  if (list.pool !== "hidden") playVisual(visual.id);
  else if (await lights({ action: "hide", id: visual.id, on: false })) { toast(`${visual.name} is back`); loadVisuals(true); }
}

/* The studio asks back if nobody would see this visual, because a ready show or a mapping is on, and if it strobes. */
async function playVisual(id, sure = false) {
  const { error, ask } = await post("/api/lights", { action: "show", id, sure });
  if (ask) {
    openDialog(ask.title, [el("p", { textContent: ask.text }), press(ask.yes, () => { closeDialog(); playVisual(id, true); }, { className: "main" }), press("Leave it as it is", closeDialog)]);
    return;
  }
  toast(error || "Coming up. It stays until you change it.");
  if (!error) loading();
  await refresh();
}

async function judge(action, on) {
  const { id } = status.show, { error } = await post("/api/lights", { action, id, on });
  if (error) { toast(error); return; }
  if (action === "hide") {
    toast(`Number ${id} is hidden and will not come up anymore. In the library, under Hidden, you find it again.`);
    loading();
    if (list.pool !== "hidden") all(`#visuals [data-visual="${id}"]`).forEach((card) => { card.remove(); list.shown -= 1; list.count -= 1; showCount(); });
  }
  if (list.pool === (action === "hide" ? "hidden" : "liked")) loadVisuals(true);
  await refresh();
}

/* ---------- events ---------- */
function openTab(name) {
  document.body.dataset.tab = name;
  all("#tabs button").forEach((b) => b.setAttribute("aria-current", String(b.dataset.tab === (name === "ready" ? "show" : name))));      // the ready shows belong to the show
  scrollTo(0, 0);
  if (csrf) showEye();
  if (name === "ready" && csrf) loadReady();
  if (name === "mapping" && csrf) loadMapping();
  if (name === "effects" && csrf) loadEffects();
  if (name === "system" && csrf) loadWays();
}
all("#tabs button").forEach((b) => { b.onclick = () => openTab(b.dataset.tab); });
all("[data-device]").forEach((b) => { b.onclick = () => showKeys(b.dataset.device); });
for (const box of all("[data-setting]")) {
  const name = box.dataset.setting;
  if (box.type === "checkbox") box.onchange = () => change({ [name]: box.checked });
  else if (box.type === "range") {
    box.oninput = () => {
      held.set(name, Date.now() + 1500);
      status[name] = Number(box.value);
      showOutput(box);
      clearTimeout(box.timer);
      box.timer = setTimeout(() => change({ [name]: Number(box.value) }), 150);
    };
  } else box.onclick = ({ target: { dataset: { value } } }) => { if (value) change({ [name]: typeof status[name] === "number" ? Number(value) : value }); };
}
all("[data-every]").forEach((b) => {
  b.onclick = () => {
    const now = status.show_seconds, next = b.dataset.every === "1" ? CYCLES.find((each) => each > now) : CYCLES.findLast((each) => each < now);
    held.set("show_seconds", Date.now() + 1000);       // somebody taps several times, and the answers come later
    if (next) change({ show_seconds: next });
  };
});
$("on-the-wall").onchange = async (e) => {        // the same code as here
  if (e.target.checked) await post("/api/way", { n: way.now });
  change({ show_qr_overlay: e.target.checked });
};
$("stay").onclick = () => change({ show_order: status.show_order === "one" ? status.moving : "one" });
$("next").onclick = () => want({ action: "next" });
$("back").onclick = () => want({ action: "back" });
$("blackout").onclick = () => change({ blackout: !status.blackout });
$("fade").onclick = () => change({ fade: !status.fade });
$("like").onclick = () => judge("like", !status.show.liked);
$("hide").onclick = () => judge("hide", true);
$("more").onclick = () => loadVisuals(false);
$("search").oninput = () => {
  clearTimeout(list.timer);
  list.timer = setTimeout(() => loadVisuals(true), 250);
};
// A number and Enter play this visual at once.
$("search").onkeydown = async (e) => {
  const number = e.key === "Enter" && e.target.value.trim().match(/^#?\s*(\d{1,9})$/);
  if (number) { playVisual(Number(number[1])); e.target.blur(); }
};
all("[data-pool]").forEach((b) => {
  b.onclick = () => {
    list.pool = b.dataset.pool;
    all("[data-pool]").forEach((other) => other.setAttribute("aria-pressed", String(other === b)));
    loadVisuals(true);
  };
});
$("scan").onclick = async () => { toast("Searching…"); await audio({ action: "scan" }); };
$("speaker-test").onclick = () => audio({ action: "test" });
$("collection-start").onclick = () => lights({ action: "download" });
twice($("reset"), "Tap again to reset everything", async () => {
  const { error } = await post("/api/reset");
  held.clear();
  toast(error || "All settings are back to their defaults");
  await refresh();
});
twice($("home"), "Tap again to end the show", async () => {
  if ((await post("/api/home")).error) return;
  toast("The home screen opens. This page follows.");
  // The home screen has a page of its own at the same address.
  const follow = () => fetch("/api/me", { cache: "no-store" }).then((answer) => { if (answer.ok) throw answer; location.replace("/"); }).catch(() => setTimeout(follow, 1500));
  setTimeout(follow, 3000);
});
$("sign-out").onclick = async () => { await post("/api/logout"); signedOut(); };
$("sign-in").onsubmit = async (e) => {
  e.preventDefault();
  const form = e.target, result = await post("/api/login", { password: $("password").value });
  form.querySelector(".error").textContent = result.error || "";
  if (!result.error) { form.reset(); openTab("show"); enter(result.csrf); }
};
$("change-password").onsubmit = async (e) => {
  e.preventDefault();
  changing = true;
  const form = e.target, result = await post("/api/password", { password: $("new-password").value });
  form.querySelector(".error").textContent = result.error || "";
  if (!result.error) { csrf = result.csrf; form.reset(); toast("Password changed"); }
  changing = false;
};
let beats = 0;
setInterval(() => {
  const now = Date.now();
  if (document.hidden || !csrf || now - looked > 1500) heard = now;       // nobody has asked, or the device has slept
  looked = now;
  showLost();
  if (!document.hidden && !csrf && beats++ % 4 === 0) get("/api/me").catch(() => {});
  // The meter wants quicker news than the rest.
  if (!document.hidden && csrf && document.body.dataset.tab === "system" && Date.now() - way.asked > 45000) loadWays();     // a code is good for a minute and a half
  if (!document.hidden && csrf && (document.body.dataset.tab !== "system" || beats++ % 3 === 0)) refresh();
}, POLL);
openTab("show");
showKeys("1");
document.addEventListener("DOMContentLoaded", start);   // the other scripts are there by then
