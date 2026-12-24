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
const POLL = 1000;

let me = { csrf: "", role: null };
let status = {};
let categories = {};
let scenes = [];
let category = "all";
let tab = "play";
let step = 0;
let corners = null;       // points marked so far, or null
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
  await post(isAdmin() ? "/api/config" : "/api/play", data);
  await refresh();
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
    ({ categories, scenes } = catalog);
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
    $("scenes").append(card(scene, () => {
      change({ scene: scene.id, paused: false });
      scrollTo({ top: 0, behavior: "smooth" });
    }));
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
  all(".scene", $("scenes")).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.scene === status.scene)));
  $("problem").hidden = !status.problem;
  text("problem", status.problem || "");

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
    Camera: status.cam_fps ? `${Math.round(status.cam_fps)} frames per second` : "no picture",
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
  watchHero();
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
  if (result && !result.error) toast("Calibration saved");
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
      const other = cameras.find((c) => c.id !== camera.id) || camera;
      await post("/api/admin/cameras", { screen_cam_id: camera.id, player_cam_id: other.id });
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
const hero = new IntersectionObserver(([entry]) => { $("mini").hidden = entry.isIntersecting || tab !== "play"; });
function watchHero() { hero.disconnect(); hero.observe($("now")); }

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
$("pause").onclick = $("mini-pause").onclick = () => change({ paused: !status.paused });
$("restart").onclick = () => { change({ reset_scene: true, paused: false }); toast("Starting again"); };
$("wipe").onclick = () => change({ clear_canvas: true });
$("sound").onclick = () => change({ audio_on: !status.audio_on });
$("playlist-all").onclick = () => change({ playlist: [] });
$("calibrate").onclick = $("wizard-calibrate").onclick = calibrate;
$("corners").onclick = () => pick(!corners);
$("stream").onclick = mark;
$("uncalibrate").onclick = async () => { await post("/api/clear_calib"); refresh(); };
$("swap").onclick = async () => { await post("/api/admin/cameras", { swap: true }); toast("Cameras swapped"); refresh(); };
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
setInterval(() => { if (!document.hidden && me.authenticated) refresh(); }, POLL);
start();
