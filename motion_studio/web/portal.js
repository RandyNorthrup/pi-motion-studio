"use strict";

const $ = (id) => document.getElementById(id);
const all = (query, root = document) => [...root.querySelectorAll(query)];

const SIZES = {
  small: { min_area: 44, threshold: 30, smoothing: 30 },
  medium: { min_area: 24, threshold: 26, smoothing: 28 },
  huge: { min_area: 14, threshold: 22, smoothing: 34 },
};
const VIEW_HELP = {
  wall: "The camera looks at the wall or screen that shows the picture.",
  floor: "The camera looks down at the picture on the floor.",
  mirror: "The camera stands at the screen and looks at the players, who see themselves in the picture.",
};
const SURFACES = { above: "Floor", front: "Wall", any: "Floor or wall" };
const PHONES_HELP = {
  turns: "Whoever starts a game has the remote. Others get in line, and nobody can disturb a running game. You can always step in.",
  everyone: "Every phone can change everything at any time.",
  host: "Guests choose games on the picture itself. Their phones only show what is on.",
};
const ORDER_HELP = {
  one: "The visual on now stays for good, also after switching the studio off and on. Tap another one below to change it.",
  loop: "The visuals follow each other in the order of the list below, and then begin again.",
  shuffle: "The visuals come in random order. Each one comes once before any comes twice.",
};
const MENU = "menu";
const POLL = 1000;

let me = { csrf: "", role: null };
let status = {};
let categories = {};
let scenes = [];
let animals = [];
let category = "all";
let tab = "play";
let remote = false;       // the page shows the running game instead of all games
let wish = "";            // the game to play when the turn comes
let begun = false;        // whether "your turn" has been announced
let step = 0;
let corners = null;       // points marked so far, or null
let list = { pool: "all", page: 0, shown: 0, count: 0, asked: 0 };  // of the pictures for the light show
const held = new Map();   // settings the user is changing: the server may lag behind

/* ---------- talking to the studio ---------- */
async function get(path) {
  const answer = await fetch(path, { cache: "no-store" });
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return answer.json();
}

async function post(path, data = {}) {
  let answer;
  try {
    answer = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf },
      body: JSON.stringify(data),
    });
  } catch {
    toast("The studio does not answer. Is this phone still on its Wi-Fi?");
    return null;
  }
  const result = await answer.json().catch(() => ({}));
  if (answer.ok) return result;
  if (answer.status === 401 && path !== "/api/auth/login") start();
  else if (path !== "/api/auth/login") toast(result.error || "That did not work");
  return { error: result.error || "That did not work" };
}

const isAdmin = () => me.role === "admin";
const change = async (data) => {
  Object.assign(status, data);
  show();
  const result = await post(isAdmin() ? "/api/config" : "/api/play", data);
  await refresh();
  return Boolean(result && !result.error);
};

function toast(text) {
  const box = $("toast");
  box.textContent = text;
  box.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => box.classList.remove("show"), 2600);
}

/* ---------- signing in ---------- */
async function start() {
  try {
    me = await get("/api/auth/me");
    if (!me.authenticated && !me.player_pin_required) {
      // Nothing to ask: go straight to the controls.
      const result = await post("/api/auth/login", { role: "player" });
      if (result && !result.error) me = { ...me, ...result, authenticated: true };
    }
    $("gate").hidden = Boolean(me.authenticated);
    $("studio").hidden = !me.authenticated;
    if (me.authenticated) await enter();
  } catch {
    toast("Connecting to the studio…");
    setTimeout(start, 1500);
  }
}

async function enter() {
  if (!scenes.length) {
    const catalog = await get("/api/catalog");
    ({ categories, scenes, animals } = catalog);
    build();
  }
  all(".admin").forEach((e) => { e.hidden = !isAdmin(); });
  all(".guest").forEach((e) => { e.hidden = isAdmin(); });
  if (isAdmin()) {
    const now = new Date();
    post("/api/admin/clock", { local_seconds: now.getTime() / 1000 - now.getTimezoneOffset() * 60 });
    loadAccess();
  }
  openTab(isAdmin() ? tab : "play");
  await refresh();
  if (lightShow()) return;
  if (status.turn?.yours && status.scene !== MENU) openRemote();
  if (isAdmin() && !me.setup_complete) openWizard();
}

async function signIn(role, data, form) {
  const result = await post("/api/auth/login", { role, ...data });
  form.querySelector(".error").textContent = result?.error || "";
  if (!result || result.error) return;
  form.reset();
  all("dialog[open]").forEach((d) => d.close());
  await start();
}

/* ---------- building the page from the catalog ---------- */
function card(scene, onclick, mark) {
  const button = document.createElement("button");
  button.className = "scene";
  button.dataset.scene = scene.id;
  const picture = document.createElement("img");
  picture.src = scene.thumb;
  picture.alt = "";
  picture.loading = "lazy";
  const name = document.createElement("b");
  name.textContent = scene.name;
  const surface = document.createElement("small");
  surface.textContent = SURFACES[scene.camera];
  button.append(picture, name, surface);
  if (mark) {
    const badge = document.createElement("span");
    badge.className = "mark";
    badge.innerHTML = '<svg><use href="#i-check"/></svg>';
    button.append(badge);
  }
  button.onclick = onclick;
  return button;
}

function build() {
  for (const [id, name] of [["all", "All"], ...Object.entries(categories)]) {
    const button = document.createElement("button");
    button.textContent = name;
    button.dataset.category = id;
    button.onclick = () => { category = id; filter(); };
    $("categories").append(button);
  }
  for (const scene of scenes) {
    if (scene.id !== MENU) $("scenes").append(card(scene, () => play(scene.id)));
    if (scene.category !== "setup") $("playlist").append(card(scene, () => togglePlaylist(scene.id), true));
  }
  filter();
}

function filter() {
  all("button", $("categories")).forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.category === category));
    b.hidden = b.dataset.category === "setup" && !isAdmin();
  });
  all(".scene", $("scenes")).forEach((b) => {
    const own = scenes.find((s) => s.id === b.dataset.scene).category;
    b.hidden = category === "all" ? own === "setup" : own !== category;
  });
}

const playable = () => scenes.filter((s) => s.category !== "setup").map((s) => s.id);

// An empty list means every scene that suits the surface.
const suited = () => playable().filter((id) => status.view_mode !== "floor" || scenes.find((s) => s.id === id).floor);
const program = () => status.playlist?.length ? status.playlist : suited();

function togglePlaylist(id) {
  const chosen = new Set(program());
  if (chosen.has(id)) chosen.delete(id); else chosen.add(id);
  if (!chosen.size) { toast("Keep at least one scene"); return; }
  const list = playable().filter((s) => chosen.has(s));
  change({ playlist: list.join() === suited().join() ? [] : list });
}

/* ---------- whose turn it is ---------- */
const named = (id) => scenes.find((s) => s.id === id);
const turn = () => status.turn || { free: true };
const mayPlay = () => isAdmin() || turn().rule === "everyone" || turn().rule === "turns" && (turn().yours || turn().free);

async function play(id) {
  if (!mayPlay()) {
    if (turn().rule === "host") return;
    wish = wish === id && turn().place !== null ? "" : id;
    await takeTurn("ask");
    if (!mayPlay()) { scrollTo({ top: 0, behavior: "smooth" }); return; }
  }
  wish = "";
  if (await change({ scene: id, paused: false })) openRemote();
}

async function takeTurn(action) {
  const result = await post("/api/turn", { action });
  await refresh();
  return Boolean(result && !result.error);
}

function openRemote() {
  if (!remote) history.pushState({ remote: true }, "");
  remote = true;
  show();
  scrollTo({ top: 0 });
}

function openGames() {
  if (history.state?.remote) history.back(); else { remote = false; show(); }
}

function minutes(seconds) {
  const n = Math.ceil(seconds / 60);
  return n > 1 ? `In about ${n} minutes` : "In about a minute";
}

// Everybody in the line is an animal, so that the picture can call them.
const animal = (n) => animals[n % animals.length] + (n < animals.length ? "" : ` ${Math.floor(n / animals.length) + 1}`);
function face(id, n) {
  $(id).hidden = n === null || n === undefined;
  if (!$(id).hidden) $(id).style.backgroundPosition = `${n % 4 / 3 * 100}% ${Math.floor(n % 12 / 4) / 2 * 100}%`;
}

function showTurn(scene) {
  const t = turn();
  const invited = t.yours && t.start > 0 && t.rule === "turns", waiting = !t.yours && !t.free && t.rule === "turns", inLine = waiting && t.place !== null && t.place !== undefined;
  let title = "", line = "", action = "";
  if (isAdmin()) {
    if (waiting) {
      title = t.by === "host" ? "Another host is playing" : "Somebody is playing";
      line = t.waiting ? `${t.waiting} waiting in line.` : "Nobody is waiting.";
      action = "End this game";
    }
  } else if (t.rule === "host") {
    title = "Pick a game on the picture!";
    line = status.view_mode === "floor" ? "Stand on it, and it starts." : "Touch it, and it starts.";
  } else if (invited) {
    title = `${animal(t.animal)}, it is your turn!`;
    line = `Pick a game here or on the picture. ${t.start} seconds left.`;
    if (named(wish)) action = `Play ${named(wish).name}`;
  } else if (inLine) {
    title = `You are ${animal(t.animal)}!`;
    line = `${t.place === 0 ? "You are next" : t.place === 1 ? "One more before you" : `${t.place} more before you`}. `
      + `${minutes(t.wait)} the picture calls ${animal(t.animal)}. Until then, put your phone away and watch!`;
  } else if (waiting) {
    title = scene.id === MENU ? "Somebody is choosing" : "Somebody is playing";
    line = "You can play right after them.";
    action = "I am next!";
  }
  $("turn").hidden = !title;
  $("turn").classList.toggle("yours", invited && !isAdmin());
  text("turn-title", title);
  text("turn-text", line);
  text("turn-action", action);
  $("turn-action").hidden = !action;
  $("turn-leave").hidden = !inLine || isAdmin();
  face("turn-animal", (invited || inLine) && !isAdmin() ? t.animal : null);
  $("turn-picture").hidden = !$("turn-animal").hidden;
  if ($("turn-picture").getAttribute("src") !== scene.thumb) $("turn-picture").src = scene.thumb;
  text("games-title", !mayPlay() ? "What do you want to play next?" : "Pick a game!");
  $("games").classList.toggle("closed", t.rule === "host" && !isAdmin());

  if (invited && !begun) {
    navigator.vibrate?.([200, 100, 200, 100, 400]);
    scrollTo({ top: 0 });
  }
  begun = invited;
  document.title = invited ? "Your turn! – Motion Studio" : "Motion Studio";
  const ask = Boolean(t.asked || t.called) && !isAdmin();
  face("asked-animal", t.called ? t.animal : null);
  if (t.asked) {
    text("asked-title", "Are you still playing?");
    text("asked-text", `Somebody else is waiting. ${t.asked} seconds to answer.`);
    text("asked-yes", "Yes, I am playing!");
    text("asked-no", "I am done");
  } else if (t.called) {
    text("asked-title", `${animal(t.animal)}, you are next!`);
    text("asked-text", `Are you still here? ${t.called} seconds to answer.`);
    text("asked-yes", "Yes, I am here!");
    text("asked-no", "I am not playing");
  }
  if (ask && !$("asked").open) { navigator.vibrate?.(300); $("asked").showModal(); }
  else if (!ask && $("asked").open) $("asked").close();
}

function takeAction() {
  if (isAdmin()) takeTurn("stop");
  else if (turn().yours) play(wish);
  else takeTurn("ask");
}

/* A row of buttons for things that are only known while the studio runs. */
function choices(id, options, current, pick) {
  const box = $(id), known = JSON.stringify(options);
  if (box.dataset.options !== known) {
    box.dataset.options = known;
    box.replaceChildren(...options.map((option) => {
      const button = Object.assign(document.createElement("button"), { textContent: option.name });
      button.dataset.option = option.id;
      button.onclick = () => pick(option.id);
      return button;
    }));
  }
  all("button", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.option === current)));
}

/* ---------- light show ---------- */
const lightShow = () => status.mode === "lightshow";
const lights = async (data) => {
  const result = await post("/api/lights", data);
  await refresh();
  return Boolean(result && !result.error);
};

function showLights() {
  const now = status.show || {};
  $("light-picture").hidden = !now.id;
  if (now.id && $("light-picture").getAttribute("src") !== `/light/${now.id}.jpg`) $("light-picture").src = `/light/${now.id}.jpg`;
  text("light-name", now.name || "The show is getting ready…");
  for (const id of ["light-back", "light-next", "light-like", "light-hide"]) $(id).disabled = !now.id;
  $("light-like").setAttribute("aria-pressed", String(Boolean(now.liked)));
  text("order-help", ORDER_HELP[status.show_order] || "");
  $("cycle").hidden = status.show_order === "one";
  $("light-level").style.width = `${Math.round((now.level || 0) * 100)}%`;
  text("light-ear", now.microphone ? `Listening to ${now.microphone}` : "");
  const ears = now.microphones || [];
  $("hearing").hidden = ears.length < 2;
  choices("microphone", [{ id: "", name: "Best one" }, ...ears], status.microphone, (id) => lights({ action: "microphone", id }));
  all(".scene", $("light-list")).forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.light) === now.id)));
  if (now.id && !list.asked) loadPictures(true);
  showDownload(status.download || {}, now);
}

/* The studio comes with a few visuals, and fetches the large collection if the admin wants it. */
function showDownload(download, now) {
  if (list.own && now.own === false) loadPictures(true);  // it has arrived
  list.own = now.own ?? list.own;  // unknown while the show begins again
  const busy = Boolean(download.state), percent = Math.floor((download.done || 0) * 100);
  $("more-lights").hidden = !download.size || !(busy || now.own);
  text("more-title", `Get ${(download.visuals || 0).toLocaleString("en-US")} more visuals`);
  text("more-help", download.problem || (download.state === "loading" ? `Downloading: ${percent}%. The show goes on, and you can close this page.`
    : busy ? "Almost done. Checking the file."
      : `The studio fetches them by itself (${(download.size / 1e9).toFixed(1)} GB). For this it needs the internet: connect it with a network cable.`));
  $("more-start").hidden = busy;
  $("more-meter").hidden = !busy;
  $("more-meter").setAttribute("aria-valuenow", percent);
  $("more-done").style.width = `${percent}%`;
}

async function loadPictures(fresh) {
  if (fresh) list = { ...list, page: 0, shown: 0 };
  const asked = list.asked += 1;
  let found;
  try {
    found = await get(`/api/lights?pool=${list.pool}&page=${list.page}&q=${encodeURIComponent($("light-search").value)}`);
  } catch { return; }
  if (asked !== list.asked) return;  // something else has been typed since
  const box = $("light-list");
  if (fresh) box.replaceChildren();
  for (const picture of found.pictures) {
    const button = document.createElement("button");
    button.className = "scene";
    button.dataset.light = picture.id;
    const image = Object.assign(document.createElement("img"), { alt: "", loading: "lazy", src: `/light/${picture.id}.jpg` });
    const name = Object.assign(document.createElement("b"), { textContent: picture.name });
    const note = Object.assign(document.createElement("small"), { textContent: [picture.liked && "Favorite", picture.strobe && "Strobing"].filter(Boolean).join(", ") });
    button.append(image, name, note);
    button.onclick = () => choosePicture(picture);
    box.append(button);
  }
  list.shown += found.pictures.length;
  list.page += 1;
  const words = $("light-search").value.trim();
  text("light-count", `${found.count.toLocaleString("en-US")}${words ? " found" : ""}`);
  text("light-help", found.count ? (list.pool === "hidden" ? "Tap a visual to bring it back." : "Tap a visual to see it now.")
    : words ? "No visual has this name."
      : { all: "There are no visuals yet.", liked: "No favorites yet. Tap the heart when you like what you see.", hidden: "No visual is hidden." }[list.pool]);
  $("light-more").hidden = list.shown >= found.count;
}

async function choosePicture(picture) {
  if (list.pool === "hidden") {
    if (await lights({ action: "hide", id: picture.id, on: false })) { toast(`${picture.name} may be shown again`); loadPictures(true); }
  } else if (await lights({ action: "show", id: picture.id })) scrollTo({ top: 0, behavior: "smooth" });
}

async function judge(action, on) {
  if (await lights({ action, id: status.show.id, on }) && list.pool !== "all") loadPictures(true);
}

/* ---------- showing the state ---------- */
const icon = (button, name) => button.querySelector("use").setAttribute("href", `#i-${name}`);
function text(id, value) {
  if ($(id).textContent !== value) $(id).textContent = value;
}

async function refresh() {
  try {
    const fresh = await get("/api/status");
    for (const [name, until] of held) if (until > Date.now()) delete fresh[name]; else held.delete(name);
    Object.assign(status, fresh);
    show();
  } catch { /* the next poll tries again */ }
}

function stateText(scene) {
  if (status.asleep) return "The picture is off";
  if (status.paused) return "Paused";
  if (!scene.game) return "Now playing";
  if (status.phase === "play") return `Round running: ${status.score} points`;
  return status.best ? `Best score: ${status.best}` : "Waiting for players";
}

function show() {
  const scene = scenes.find((s) => s.id === status.scene);
  if (!scene) return;
  const dark = lightShow();
  $("play").hidden = dark;
  $("lights").hidden = !dark || !isAdmin();
  $("enjoy").hidden = !dark || isAdmin();
  all(".games-only").forEach((e) => { e.hidden = dark; });
  if (dark) {
    $("mini").hidden = true;
    if ($("asked").open) $("asked").close();
    if (isAdmin()) showLights();
    if (tab === "camera") { openTab("play"); return; }
  } else if (!showGame(scene)) return;
  $("problem").hidden = !status.problem || dark && !isAdmin();
  text("problem", !status.problem || isAdmin() ? status.problem || "" : "The picture cannot see you right now. Please tell the host.");

  for (const box of all("[data-setting]")) {
    const value = status[box.dataset.setting];
    if (value === undefined) continue;
    if (box.classList.contains("choice")) {
      all("button", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === value)));
    } else if (box.type === "checkbox") box.checked = value;
    else if (box !== document.activeElement || box.type === "range") {
      box.value = value;
      showOutput(box);
    }
  }
  if (isAdmin()) showAdmin();
}

// Returns false if the page changes to another view.
function showGame(scene) {
  showTurn(scene);
  if (remote && (scene.id === MENU || !mayPlay())) { openGames(); return false; }
  $("back").hidden = $("now").hidden = !remote;
  $("games").hidden = remote;
  $("mini").hidden = remote || tab !== "play" || scene.id === MENU || !mayPlay();
  for (const id of ["now-picture", "mini-picture"]) if ($(id).getAttribute("src") !== scene.thumb) $(id).src = scene.thumb;
  text("now-name", scene.name);
  text("mini-name", scene.name);
  text("now-description", scene.description);
  text("now-state", stateText(scene));
  $("players").hidden = !scene.versus;
  $("players").firstElementChild.textContent = scene.computer ? "Against the computer" : "1 team";
  $("wipe").hidden = !scene.clears;
  for (const id of ["pause", "mini-pause"]) icon($(id), status.paused ? "play" : "pause");
  $("pause").querySelector("span").textContent = status.paused ? "Resume" : "Pause";
  icon($("sound"), status.audio_on ? "sound" : "mute");
  $("sound").setAttribute("aria-pressed", String(Boolean(status.audio_on)));
  all(".scene", $("scenes")).forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.scene === status.scene));
    b.classList.toggle("wish", b.dataset.scene === wish);
  });
  return true;
}

function showOutput(input) {
  const output = input.parentElement.querySelector("output");
  if (output) output.textContent = `${input.value}${input.dataset.unit || ""}`;
}

function showAdmin() {
  const chosen = program();
  all(".scene", $("playlist")).forEach((b) => b.setAttribute("aria-pressed", String(chosen.includes(b.dataset.scene))));
  text("playlist-count", `${chosen.length} of ${playable().length}`);
  $("hours").hidden = status.display !== "hours";
  text("clock", status.clock || "unknown");
  text("view-help", VIEW_HELP[status.view_mode] || "");
  const cameras = (status.cameras || []).map(({ id, label }) => ({ id, name: label }));
  $("camera-jobs").hidden = cameras.length < 2;
  for (const job of ["screen", "player"]) {
    choices(`${job}-camera`, cameras, status[`${job}_cam_id`], async (id) => { await post("/api/admin/cameras", { [`${job}_cam_id`]: id }); refresh(); });
  }
  text("phones-help", PHONES_HELP[status.phones] || "");
  $("turn-minutes").hidden = status.phones !== "turns";
  $("calibration").hidden = status.view_mode === "mirror";
  all(".mirror-only").forEach((e) => { e.hidden = status.view_mode !== "mirror"; });
  all(".floor-only").forEach((e) => { e.hidden = status.view_mode !== "floor"; });
  for (const id of ["calibration-state", "wizard-state"]) {
    text(id, status.calib_status || "");
    $(id).classList.toggle("good", Boolean(status.calibrated && !status.problem));
  }
  all("[data-size]").forEach((b) => {
    const size = SIZES[b.dataset.size];
    b.setAttribute("aria-pressed", String(Object.entries(size).every(([k, v]) => status[k] === v)));
  });
  const facts = {
    Picture: `${Math.round(status.game_fps || 0)} frames per second`,
    Camera: lightShow() ? "resting during the light show" : status.cam_fps ? `${Math.round(status.cam_fps)} frames per second` : "no picture",
    "People tracked": String(status.blobs ?? 0),
    Temperature: status.temp,
    "Power supply": status.power_ok ? "good" : "too weak: use a 5 V, 2.5 A supply",
  };
  const list = $("facts");
  if (!list.children.length) for (const name of Object.keys(facts)) {
    list.append(Object.assign(document.createElement("dt"), { textContent: name }), document.createElement("dd"));
  }
  all("dd", list).forEach((e, i) => { e.textContent = Object.values(facts)[i]; });
}

/* ---------- admin pages ---------- */
function openTab(name) {
  tab = name;
  all("[data-page]").forEach((p) => { p.hidden = p.dataset.page !== name; });
  all("[data-tab]").forEach((b) => b.setAttribute("aria-current", String(b.dataset.tab === name)));
  stream($("stream"), name === "camera");
  filter();
  show();
}

function stream(image, on) {
  if (on && !image.hasAttribute("src")) image.src = `/stream.mjpg?t=${Date.now()}`;
  else if (!on) image.removeAttribute("src");
}

async function loadAccess() {
  try {
    const wifi = await get("/api/admin/wifi");
    text("wifi-name", wifi.ssid);
    text("wifi-password", wifi.password ? `Password: ${wifi.password}` : "");
    text("wifi-address", wifi.address.replace("http://", ""));
    $("new-pin").placeholder = wifi.player_pin_required ? "A PIN is set. Leave empty to remove it." : "No PIN";
    $("code-wifi").src = "/api/qr/wifi.png";
    $("code-address").src = "/api/qr/url.png";
  } catch { /* shown again with the next sign-in */ }
}

async function calibrate() {
  if (await post("/api/calibrate")) toast("Calibrating. Please keep clear of the picture.");
}

function pick(on) {
  corners = on ? [] : null;
  $("corner-help").hidden = !on;
  $("stream").parentElement.classList.toggle("picking", on);
  $("corners").textContent = on ? "Stop marking" : "Mark corners by hand";
  drawMarks();
  if (on) $("stream").scrollIntoView({ behavior: "smooth", block: "center" });
}

function drawMarks() {
  const canvas = $("marks"), pen = canvas.getContext("2d");
  pen.clearRect(0, 0, canvas.width, canvas.height);
  if (!corners?.length) return;
  pen.strokeStyle = pen.fillStyle = "#ffd148";
  pen.lineWidth = 4;
  pen.beginPath();
  corners.forEach(([x, y]) => pen.lineTo(x * 2, y * 2));
  pen.stroke();
  for (const [x, y] of corners) { pen.beginPath(); pen.arc(x * 2, y * 2, 9, 0, 7); pen.fill(); }
}

async function mark(event) {
  if (!corners) return;
  const box = event.target.getBoundingClientRect();
  // The upper 320 x 240 of the 320 x 420 preview is the camera picture.
  const x = (event.clientX - box.left) / box.width * 320, y = (event.clientY - box.top) / box.height * 420;
  if (y > 240) { toast("Tap in the upper view"); return; }
  corners.push([Math.round(x), Math.round(y)]);
  drawMarks();
  if (corners.length < 4) return;
  const result = await post("/api/manual_quad", { points: corners });
  if (result && !result.error) toast("Corners saved. Now the colors: please keep clear of the picture.");
  pick(false);
  refresh();
}

/* ---------- setup guide ---------- */
function openWizard() {
  step = 0;
  $("wizard").showModal();
  showStep();
}

async function showStep() {
  const steps = all("[data-step]");
  if (status.view_mode === "mirror" && step === 3) step = steps.length - 1;
  steps.forEach((s, i) => { s.hidden = i !== step; });
  text("step-count", `Step ${step + 1} of ${steps.length}`);
  $("step-back").disabled = step === 0;
  $("step-next").textContent = step === steps.length - 1 ? "Done" : "Next";
  stream($("aim"), step === 2);
  if (step === 1) showCameras();
  if (Boolean(status.show_grid) !== (step === steps.length - 1)) change({ show_grid: step === steps.length - 1 });
}

async function showCameras() {
  const box = $("cameras");
  const { cameras, screen_cam_id: current } = await get("/api/admin/cameras");
  box.replaceChildren();
  if (!cameras.length) box.append(Object.assign(document.createElement("p"), { textContent: "No camera found. Plug one in, go back and try again." }));
  for (const camera of cameras) {
    const button = document.createElement("button");
    const picture = Object.assign(document.createElement("img"), { alt: "", src: `/api/admin/camera_snap.jpg?cam_id=${encodeURIComponent(camera.id)}&t=${Date.now()}` });
    button.append(picture, camera.label);
    button.setAttribute("aria-pressed", String(camera.id === current));
    button.onclick = async () => {
      await post("/api/admin/cameras", { screen_cam_id: camera.id });
      showCameras();
    };
    box.append(button);
  }
}

async function nextStep() {
  if (step < all("[data-step]").length - 1) { step += 1; showStep(); return; }
  await post("/api/admin/wizard_complete");
  me.setup_complete = true;
  $("wizard").close();
}

/* ---------- events ---------- */
addEventListener("popstate", () => { remote = false; show(); });
$("back").onclick = openGames;
$("mini-open").onclick = openRemote;
$("stop").onclick = () => takeTurn("stop");
$("turn-action").onclick = takeAction;
$("turn-leave").onclick = () => { wish = ""; takeTurn("leave"); };
$("asked-yes").onclick = () => takeTurn("stay");
$("asked-no").onclick = () => takeTurn(turn().yours ? "stop" : "leave");
// Looking through the games is a sign that somebody uses the turn.
for (const kind of ["pointerdown", "scroll"]) addEventListener(kind, () => {
  if (!begun || Date.now() - (takeTurn.last || 0) < 4000) return;
  takeTurn.last = Date.now();
  post("/api/turn", { action: "stay" });
}, { passive: true });
for (const box of all("[data-setting]")) {
  const name = box.dataset.setting;
  if (box.classList.contains("choice")) {
    box.onclick = (e) => { if (e.target.dataset.value) change({ [name]: e.target.dataset.value }); };
  } else if (box.type === "checkbox") box.onchange = () => change({ [name]: box.checked });
  else if (box.type === "range") {
    box.oninput = () => {
      held.set(name, Date.now() + 1500);
      status[name] = Number(box.value);
      showOutput(box);
      clearTimeout(box.timer);
      box.timer = setTimeout(() => change({ [name]: Number(box.value) }), 150);
    };
  } else box.onchange = () => { if (box.value) change({ [name]: box.value }); };
}
all("[data-tab]").forEach((b) => { b.onclick = () => openTab(b.dataset.tab); });
all("[data-open]").forEach((b) => { b.onclick = () => (b.dataset.open === "wizard" ? openWizard() : $(b.dataset.open).showModal()); });
all("[data-size]").forEach((b) => { b.onclick = () => change(SIZES[b.dataset.size]); });
$("light-next").onclick = () => lights({ action: "next" });
$("more-start").onclick = () => lights({ action: "download" });
$("light-back").onclick = () => lights({ action: "back" });
$("light-like").onclick = () => judge("like", !status.show.liked);
$("light-hide").onclick = () => judge("hide", true);
$("light-more").onclick = () => loadPictures(false);
$("light-search").oninput = () => {
  clearTimeout(list.timer);
  list.timer = setTimeout(() => loadPictures(true), 250);
};
all("[data-pool]").forEach((b) => {
  b.onclick = () => {
    list.pool = b.dataset.pool;
    all("[data-pool]").forEach((other) => other.setAttribute("aria-pressed", String(other === b)));
    loadPictures(true);
  };
});
$("pause").onclick = $("mini-pause").onclick = () => change({ paused: !status.paused });
$("restart").onclick = () => { change({ reset_scene: true, paused: false }); toast("Starting again"); };
$("wipe").onclick = () => change({ clear_canvas: true });
$("sound").onclick = () => change({ audio_on: !status.audio_on });
$("playlist-all").onclick = () => change({ playlist: [] });
$("calibrate").onclick = $("wizard-calibrate").onclick = calibrate;
$("corners").onclick = () => pick(!corners);
$("stream").onclick = mark;
$("uncalibrate").onclick = async () => { await post("/api/clear_calib"); refresh(); };
$("step-back").onclick = () => { step = Math.max(0, step - 1); showStep(); };
$("step-next").onclick = nextStep;
$("wizard").onclose = () => { stream($("aim"), false); if (status.show_grid) change({ show_grid: false }); };
$("logout").onclick = async () => { await post("/api/auth/logout"); tab = "play"; start(); };
$("pin-form").onsubmit = (e) => { e.preventDefault(); signIn("player", { pin: $("pin").value }, e.target); };
$("admin-form").onsubmit = (e) => { e.preventDefault(); signIn("admin", { password: $("password").value }, e.target); };
$("access-form").onsubmit = async (e) => {
  e.preventDefault();
  const data = { player_pin: $("new-pin").value };
  if ($("new-password").value) data.admin_password = $("new-password").value;
  const result = await post("/api/admin/auth_settings", data);
  e.target.querySelector(".error").textContent = result?.error || "";
  if (result && !result.error) { e.target.reset(); toast(result.message); loadAccess(); }
};
let beats = 0;
setInterval(() => {
  // The display of the microphone wants quicker news than the rest.
  const often = isAdmin() && lightShow() && tab === "play";
  if (!document.hidden && me.authenticated && (often || beats++ % 3 === 0)) refresh();
}, POLL / 3);
start();
