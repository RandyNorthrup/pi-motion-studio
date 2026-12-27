"use strict";

/* What lies behind the shapes on the canvas: the live picture of the projection (see eye.js), the room as a camera sees it, or nothing.
   A camera at the Raspberry Pi gives its pictures as they are. Here they are opened, and bent so that the projection in them fits the
   canvas. For that the studio tells where the camera sees the four corners of the projection, or somebody drags them into place. */

const FLAT_ROOM = [[0, 0], [1, 0], [1, 1], [0, 1]];         // the corners of the projection in a picture that shows nothing else
const HOW_STRONG = { faint: ["Faint", 0.35], medium: ["Medium", 0.65], strong: ["Strong", 1] };
const STILL_ON = 5000, ONCE_MORE = 3000;                    // milliseconds until the page says again that it wants light, and until it asks for a video again
const roomPicture = $("map-room").getContext("2d");
const roomCopies = new Set();   // other canvases that show the same picture: magnifiers, and the one on which somebody drags the corners
/* wish: what somebody wants behind the shapes, or "". kind: "live", "still" or "found", the picture of the last search. camera: its number and name. */
const behind = { wish: "", kind: "", camera: null, corners: null, still: 0, strong: "medium", light: 0, note: "", stop: null, run: 0, next: 0, busy: false };

const behindNow = () => behind.wish || (status.eye && Source ? "projection" : "nothing");
const seesRoom = () => behindNow() === "camera" && Boolean(behind.corners);

/* ---------- bending ---------- */
/* What brings a picture to where its four corners belong, as 3 x 3 numbers: from the picture, in parts of its width and height, to the projection. */
function unbent(corners) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = corners, [dx1, dx2, dx3, dy1, dy2, dy3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3, y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
  const all4 = dx1 * dy2 - dx2 * dy1, g = (dx3 * dy2 - dx2 * dy3) / all4, h = (dx1 * dy3 - dx3 * dy1) / all4;
  const [a, b, c, d, e, f] = [x1 - x0 + g * x1, x3 - x0 + h * x3, x0, y1 - y0 + g * y1, y3 - y0 + h * y3, y0];
  return [e - f * h, c * h - b, b * f - c * e, f * g - d, a - c * g, c * d - a * f, d * h - e * g, b * g - a * h, a * e - b * d];
}

/* The same for CSS: the picture has its own size in points, and the projection lies at x and y with a width and a height. */
function bending([wide, high], corners, [x, y, width, height]) {
  const m = unbent(corners), row = (i) => [m[i] / wide, m[i + 1] / high, m[i + 2]], [first, second, last] = [row(0), row(3), row(6)];
  const across = first.map((value, i) => value * width + last[i] * x), down = second.map((value, i) => value * height + last[i] * y);
  return `matrix3d(${[across[0], down[0], 0, last[0], across[1], down[1], 0, last[1], 0, 0, 1, 0, across[2], down[2], 0, last[2]].map((value) => (value / last[2]).toFixed(9)).join(",")})`;
}

/* Puts a canvas with the room to where the projection is: x, y, width and height in points of the page. */
function bend(node, place) {
  if (node.width && behind.corners) node.style.transform = bending([node.width, node.height], behind.corners, place);
}

function mirror(node) {
  const { canvas: from } = roomPicture;
  if (!from.width) return;
  if (node.width !== from.width || node.height !== from.height) Object.assign(node, { width: from.width, height: from.height });
  node.getContext("2d").drawImage(from, 0, 0);
}

async function paint(data) {
  const picture = await createImageBitmap(new Blob([data], { type: "image/jpeg" })), { canvas: node } = roomPicture;
  const fresh = node.width !== picture.width || node.height !== picture.height;
  if (fresh) Object.assign(node, { width: picture.width, height: picture.height });
  roomPicture.drawImage(picture, 0, 0);
  picture.close();
  for (const each of roomCopies) if (each.isConnected) mirror(each); else roomCopies.delete(each);
  if (fresh && plan) drawCanvas();
}

/* ---------- the pictures ---------- */
/* The video is a row of JPEGs, each with a few lines that tell its size. Whoever is slow gets the newest one, and never those that have waited. */
async function readRoom(reader, mine) {
  let data = new Uint8Array(0), newest = null, painting = false;
  const headEnd = () => { for (let i = 3; i < Math.min(data.length, 1000); i += 1) if (data[i] === 10 && data[i - 1] === 13 && data[i - 2] === 10 && data[i - 3] === 13) return i + 1; return 0; };
  const show = () => {
    if (painting || !newest || mine !== behind.run) return;
    const picture = newest;
    [painting, newest] = [true, null];
    paint(picture).then(() => { if (!behind.busy && mine === behind.run) noteRoom(""); }, () => { /* a broken picture: the next one comes soon */ }).then(() => { painting = false; show(); });
  };
  for (;;) {
    for (let begin = headEnd(); begin; begin = headEnd()) {
      const size = Number(/content-length: *(\d+)/i.exec(String.fromCharCode(...data.subarray(0, begin)))?.[1] || 0);
      if (data.length < begin + size) break;
      if (size) newest = data.slice(begin, begin + size);
      data = data.slice(begin + size);
    }
    show();
    const { done, value } = await reader.read();
    if (done) return;
    const more = new Uint8Array(data.length + value.length);
    more.set(data);
    more.set(value, data.length);
    data = more;
  }
}

/* The video begins, goes on or stops, whatever fits what the page shows. This is called again and again. */
function showRoom() {
  const here = !document.hidden && csrf && document.body.dataset.tab === "mapping", wanted = here && behindNow() === "camera" && behind.kind === "live" && !plan?.finder.state;
  if (!here && behind.light) lightRoom(false);
  if (!wanted) stopRoom();
  else if (!behind.stop && !behind.busy && Date.now() >= behind.next) watchRoom(behind.camera);
}

function stopRoom() {
  behind.stop?.();
  behind.stop = null;
}

async function watchRoom(camera) {
  const cancel = new AbortController(), mine = behind.run += 1;
  behind.stop = () => { behind.run += 1; cancel.abort(); };
  let why = "";
  try {
    const answer = await fetch(`/api/camera.mjpg?id=${encodeURIComponent(camera.id)}`, { cache: "no-store", signal: cancel.signal });
    if (answer.status === 401) signedOut();
    if (!answer.ok) why = (await answer.json()).error;
    else {
      await readRoom(answer.body.getReader(), mine);
      why = "The camera has stopped. Looking for it again.";
    }
  } catch { why = "The camera cannot be reached. Trying again."; }
  if (mine !== behind.run) return;
  behind.stop = null;
  behind.next = Date.now() + ONCE_MORE;
  noteRoom(why);
}

async function loadRoom(path) {
  try {
    const answer = await fetch(path, { cache: "no-store" });
    if (answer.ok) await paint(await answer.arrayBuffer());
  } catch { toast("The picture did not get through. Try again."); }
}

function noteRoom(says) {
  behind.note = says;
  text("map-room-note", says);
  $("map-room-note").hidden = !says || behindNow() !== "camera";
}

/* ---------- asking the studio ---------- */
/* One thing after the other. Returns what the studio knows now, or an error. */
async function askRoom(data, says = "") {
  behind.busy = true;
  noteRoom(says);
  const answer = await post("/api/camera", data);
  behind.busy = false;
  noteRoom("");
  if (!answer.error) learn(answer, data.do === "take");
  return answer;
}

/* fresh: the answer comes with a picture of this page. Otherwise the picture may be one that another device has taken meanwhile. */
function learn({ cameras, corners, still, light }, fresh = false) {
  if (behind.kind === "live") behind.corners = cameras.find((each) => each.id === behind.camera.id)?.corners || behind.corners;
  if (behind.kind === "still" && (fresh || still === behind.still)) Object.assign(behind, { corners, still });
  behind.light = light ? Date.now() + light * 1000 : 0;
}

function putBehind(wish, facts = {}) {
  stopRoom();
  Object.assign(behind, { wish, next: 0 }, facts);
  if (facts.kind !== undefined) roomPicture.canvas.width = 0;     // the picture before was of something else
  if (wish !== "camera") lightRoom(false);
  drawMapping();
  showRoom();
  showEye();
}

/* The live picture of a camera. The first time the projector shows its markers, so that the camera finds the projection. */
async function liveRoom(camera) {
  closeDialog();
  putBehind("camera", { kind: "live", camera, corners: camera.corners });
  if (!camera.corners) await lineUp();
}

async function lineUp() {
  const { camera, kind } = behind;
  behind.next = 0;
  if (kind === "live") {
    const answer = await askRoom({ do: "line up", camera: camera.id }, "Lining up. The projection shows black squares for a moment.");
    if (behind.camera !== camera) return;
    if (!answer.error) { toast("The camera is lined up"); drawMapping(); showRoom(); return; }
    showRoom();
    byHand(answer.error);
  } else byHand("");
}

async function takeRoom(camera) {
  closeDialog();
  putBehind("camera", { kind: "still", camera, corners: null, still: -1 });
  let answer = {};
  if (!camera.corners) answer = await askRoom({ do: "line up", camera: camera.id }, "Lining up. The projection shows black squares for a moment.");
  const why = answer.error;
  answer = await askRoom({ do: "take", camera: camera.id }, "Taking a picture. The projection gets bright for a moment.");
  if (answer.error) { explain(answer.error); putBehind("", { kind: "" }); return; }
  await loadRoom(`/api/room.jpg?${behind.still}`);
  drawMapping();
  if (!behind.corners) byHand(why || "");
}

/* A photo of this device. The projector shows its markers until it is there. */
async function photoRoom() {
  const answer = await askRoom({ do: "markers" });
  const send = async (file) => {
    const result = await sendFile("/api/room", file, false);
    if (!result) return;
    closeDialog();
    putBehind("camera", { kind: "still", camera: null, corners: null });
    learn(result, true);
    await loadRoom(`/api/room.jpg?${behind.still}`);
    drawMapping();
    if (!behind.corners) byHand(answer.error ? "" : "The photo does not show enough of the black squares.");
  };
  openDialog("Photo of the room", [
    el("p", { textContent: answer.error ? `The projection cannot show its markers: ${answer.error}. You can line up the photo by hand.`
      : "The projection shows black squares now. Stand where you see all of it, hold the device still, and take a photo. No flash." }),
    fileInput("Take a photo", "image/*", send, { capture: "environment" }), fileInput("Choose a photo", "image/*", send),
    press("Stop", closeDialog)]);
  $("map-dialog").dataset.photo = "1";
}

/* Light for a dark room. The page says again and again that it still wants it, so that it goes off if the page goes away. */
async function lightRoom(on) {
  clearInterval(lightRoom.timer);
  lightRoom.timer = 0;
  if (!on && !behind.light) return;
  if (on) {
    const timer = lightRoom.timer = setInterval(async () => {
      if (behind.light < Date.now() + 1000 || document.hidden) { lightRoom(false); return; }
      const answer = await post("/api/camera", { do: "light", on: true });
      if (!answer.error && timer === lightRoom.timer) learn(answer);
      drawMapping();
    }, STILL_ON);
  }
  behind.light = 0;
  const answer = await post("/api/camera", { do: "light", on });
  if (answer.error) { clearInterval(lightRoom.timer); explain(answer.error); } else learn(answer);
  if (plan) drawMapping();
}

/* ---------- lining up by hand ---------- */
/* The picture as the camera gives it, with four corners to drag. A finger may be anywhere near a corner, so that it does not cover it. */
async function byHand(why) {
  const { kind, camera } = behind, live = kind === "live", refused = live && (await askRoom({ do: "frame" })).error || "", reason = why || refused;
  if (behind.camera !== camera || behindNow() !== "camera" || document.body.dataset.tab !== "mapping") { if (live && !refused) post("/api/camera", { do: "dark" }); return; }     // somebody has gone on to something else
  const copy = el("canvas"), top = draw("svg", { viewBox: "0 0 1000 1000", preserveAspectRatio: "none", "aria-hidden": "true" }), box = el("div", { className: "room-corners" }, copy, top);
  const corners = (behind.corners || [[0.15, 0.15], [0.85, 0.15], [0.85, 0.85], [0.15, 0.85]]).map((point) => [...point]), taken = new Map(), NAMES = ["upper left", "upper right", "lower right", "lower left"];
  const dots4 = NAMES.map((name, i) => el("button", { type: "button", "aria-label": `Corner at the ${name}. Arrow keys move it.`, onkeydown: (e) => {
    const go = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (go) { e.preventDefault(); move(i, corners[i].map((value, axis) => value + go[axis] * (e.shiftKey ? 0.01 : 0.001))); }
  } }));
  const show4 = () => {
    top.replaceChildren(draw("polygon", { points: corners.map((point) => point.map((value) => value * 1000).join(",")).join(" ") }));
    dots4.forEach((dot, i) => { dot.style.left = `${corners[i][0] * 100}%`; dot.style.top = `${corners[i][1] * 100}%`; });
  };
  const move = (i, point) => {
    const next = corners.map((each, at) => (at === i ? point.map((value) => Math.min(1, Math.max(0, value))) : each));
    if (convex(next)) { corners[i] = next[i]; show4(); }
  };
  const at = (e) => { const edge = box.getBoundingClientRect(); return [(e.clientX - edge.left) / edge.width, (e.clientY - edge.top) / edge.height]; };
  box.onpointerdown = (e) => {
    const from = at(e), size = [box.clientWidth, box.clientHeight], far = corners.map((point) => Math.hypot(...point.map((value, axis) => (value - from[axis]) * size[axis])));
    const free = corners.map((_, i) => i).filter((i) => ![...taken.values()].some((each) => each.i === i)), i = free.reduce((best, each) => (far[each] < far[best] ? each : best), free[0]);
    if (i === undefined) return;
    taken.set(e.pointerId, { i, from, before: corners[i] });
    try { box.setPointerCapture(e.pointerId); } catch { /* the finger is gone already */ }
    e.preventDefault();
    dots4[i].focus({ preventScroll: true });
  };
  box.onpointermove = (e) => { const hold = taken.get(e.pointerId); if (hold) { const now = at(e); move(hold.i, hold.before.map((value, axis) => value + now[axis] - hold.from[axis])); } };
  box.onpointerup = box.onpointercancel = (e) => taken.delete(e.pointerId);
  box.append(...dots4);
  mirror(copy);
  roomCopies.add(copy);
  show4();
  openDialog("Line up the picture", [el("div", { className: "room-by-hand" }, el("div", {},
    reason ? el("p", { className: "problem", textContent: `${reason.replace(/[.]$/, "")}.` }) : null,
    el("p", { textContent: `Drag the four corners to the corners of the light on the wall.${live && !refused ? " The projection has a bright border meanwhile." : ""}` })), box,
    press("Use it like this", async () => {
      const answer = await askRoom({ do: "corners", corners, ...(live ? { camera: camera.id } : {}) });
      if (answer.error) { toast(answer.error); return; }
      closeDialog();
      drawMapping();
    }, { className: "main" }))]);
  $("map-dialog").dataset.photo = "1";
}

/* ---------- choosing ---------- */
async function chooseRoom() {
  let known;
  try { known = await get("/api/camera"); } catch { toast("No connection. Is this device still on the Wi-Fi of the studio?"); return; }
  const names = { ...(status.eye && Source ? { projection: "Projection" } : {}), camera: "Camera", nothing: "Nothing" }, sources = [];
  for (const camera of known.cameras) {
    sources.push(option(`Live video from ${camera.name}`, camera.corners ? "Lined up" : "The projection shows black squares once", () => liveRoom(camera)),
      option(`Take a picture with ${camera.name}`, "It stays as it is", () => takeRoom(camera)));
  }
  openDialog("See your room behind the shapes, and draw on it", [
    el("h3", { textContent: "Behind the shapes" }),
    choose1(names, behindNow(), (wish) => {
      if (wish === "camera" && !behind.kind) { toast("Choose a picture of your room below"); return; }
      closeDialog();
      putBehind(wish);
    }, "behind"),
    el("h3", { textContent: "A picture of your room" }),
    known.works ? null : el("p", { textContent: "A camera at the Raspberry Pi needs OpenCV there: sudo apt install python3-opencv" }),
    known.works && !known.cameras.length ? el("p", { textContent: "No camera is connected to the Raspberry Pi. A photo works without one." }) : null,
    el("div", { className: "options" }, sources, option(`Photo with this ${touching ? "phone or tablet" : "computer"}`, "Take one, or choose one", photoRoom),
      plan.finder.revision ? option("The picture of the last search", "From Find shapes", () => { closeDialog(); foundRoom(); }) : null)]);
}

/* What the finder has seen lies there as the projector sees it. */
function foundRoom() {
  putBehind("camera", { kind: "found", camera: null, corners: FLAT_ROOM });
  loadRoom(`/api/found.jpg?${plan.finder.revision}`);
}

/* ---------- drawing ---------- */
/* Called with the canvas: everything here lies behind it or belongs to it. */
function drawBehind() {
  const now = behindNow(), stage = canvas.parentNode, scale = canvas.clientWidth * view.k / (WIDE + 2 * RIM), node = roomPicture.canvas, sees = seesRoom() && node.width > 0;
  for (const each of ["projection", "camera", "nothing"]) stage.classList.toggle(`behind-${each}`, each === now);
  stage.toggleAttribute("data-eye", now === "projection");
  node.hidden = !sees;
  if (sees) {
    node.style.opacity = HOW_STRONG[behind.strong][1];
    bend(node, [(RIM - view.x) * scale, (RIM - view.y) * scale, WIDE * scale, HIGH * scale]);
  }
}

/* The same for a magnifier, that shows size units of the canvas from there on. */
function drawRoomIn(node, size, [x, y]) {
  const scale = node.parentNode.clientWidth / size;
  node.hidden = !seesRoom() || !node.width;
  node.style.opacity = HOW_STRONG[behind.strong][1];
  if (!node.hidden) bend(node, [-x * scale, -y * scale, WIDE * scale, HIGH * scale]);
}

function drawRoomTools() {
  const camera = behindNow() === "camera", lit = behind.light > Date.now();
  $("map-camera").setAttribute("aria-pressed", String(camera));
  $("map-room-tools").hidden = !camera;
  $("map-room-note").hidden = !camera || !behind.note;
  if (camera) fill($("map-room-tools"), JSON.stringify([behind.strong, lit, behind.kind]), () => [
    choose1(Object.fromEntries(Object.entries(HOW_STRONG).map(([key, [name]]) => [key, name])), behind.strong, (strong) => { behind.strong = strong; drawMapping(); }, "strong"),
    press("Light up the room", () => lightRoom(!lit), { "aria-pressed": String(lit) }), behind.kind === "found" ? null : press("Line up again", lineUp)]);
}

$("map-camera").onclick = chooseRoom;
$("map-dialog").addEventListener("close", () => {      // whatever the projection has shown for this dialog is over
  if (!$("map-dialog").dataset.photo) return;
  delete $("map-dialog").dataset.photo;
  post("/api/camera", { do: "dark" });
  if (behindNow() !== "camera" || behind.corners) return;
  stopRoom();
  behind.next = Infinity;
  noteRoom("The picture is not lined up yet. Tap Line up again.");
});
document.addEventListener("visibilitychange", showRoom);
addEventListener("pagehide", () => { stopRoom(); lightRoom(false); });
setInterval(showRoom, 1000);
