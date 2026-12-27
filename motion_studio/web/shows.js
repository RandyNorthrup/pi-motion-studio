"use strict";

/* The ready shows: choose one by its picture, type the words for it, and make it your own. mapping.js has the parts that this is made of. */

const NOT_LOST = "Nothing is lost: when the show ends, what you have now comes back, and what you saved stays.";

let ready = null;           // { groups, shows }: everything that there is to choose from

async function loadReady() {
  try { ready = await get("/api/ready"); } catch { return; }      // the next look tries again
  drawReady();
}

const readyShow = (key) => ready?.shows.find((show) => show.key === key);
const readyNow = () => status.ready || { on: "", parts: [] };

/* ---------- the wall of pictures ---------- */
function drawReady() {
  if (!ready) return;
  const { on } = readyNow();
  $("ready-wall").replaceChildren(...Object.entries(ready.groups).flatMap(([group, title]) => [
    el("h3", { textContent: title }),
    el("div", { className: "ready-wall" }, ready.shows.filter((show) => show.group === group).map((show) => el("button", {
      type: "button", className: "ready-card", "aria-pressed": String(show.key === on), onClick: () => openReady(show.key), data: { key: `show ${show.key}` },
    }, el("img", { alt: "", loading: "lazy", src: `/ready/${show.key}.jpg` }), el("span", {}, el("small", { textContent: show.number }), show.title)))),
  ]));
}

/* ---------- one show, with its words ---------- */
async function openReady(key) {
  await loadReady();          // somebody at the projection may have typed other words meanwhile
  const show = readyShow(key);
  if (!show) return;
  const words = Object.fromEntries(show.fields.map((field) => [field.key, field.value]));
  const line = (field) => {
    if (!field.options.length) {
      const input = el("input", { type: "text", maxLength: field.most, value: field.value === field.usual ? "" : field.value, placeholder: field.usual || "Optional", autocomplete: "off", inputMode: field.digits ? "numeric" : "text", data: { key: field.key } });
      input.oninput = () => { if (field.digits) input.value = input.value.replace(/\D/g, ""); words[field.key] = input.value.trim(); };
      return el("label", {}, field.label, input);
    }
    if (field.options.length > 4) {
      const input = el("select", { data: { key: field.key } }, field.options.map(([value, name]) => el("option", { value, textContent: name })));
      input.value = field.value;
      input.onchange = () => { words[field.key] = input.value; };
      return el("label", {}, field.label, input);
    }
    const box = el("div", { className: "choice" }, field.options.map(([value, name]) => press(name, () => {
      words[field.key] = value;
      all("button", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.key === `${field.key} ${value}`)));
    }, { "aria-pressed": String(value === field.value), key: `${field.key} ${value}` })));
    return el("div", { role: "group", "aria-label": field.label }, el("span", { textContent: field.label }), box);
  };
  const form = el("form", { className: "stack ready-words" }, ...show.fields.map(line), el("button", { className: "main", textContent: readyNow().on !== key ? "Start" : show.fields.length ? "Use these words" : "Start again" }));
  form.onsubmit = (e) => { e.preventDefault(); startReady(show, words); };
  openDialog(show.title, [el("img", { className: "ready-large", alt: "", src: `/ready/${key}.jpg` }), el("p", { textContent: show.about }), form, el("p", { textContent: `${show.fields.some((field) => field.key.startsWith("name")) ? "The words in the picture are examples. " : ""}The show begins at once. ${NOT_LOST}` })]);
}

async function startReady(show, words) {
  if (startReady.busy) return;
  startReady.busy = true;
  const again = readyNow().on === show.key;
  const { error } = await post("/api/ready", { action: "start", show: show.key, words });
  startReady.busy = false;
  if (error) { toast(error); return; }
  closeDialog();
  toast(`${show.title} begins${again ? ` again${show.fields.length ? ", with your words" : ""}` : ""}`);
  await refresh();
  openTab("show");
}

async function endReady(title) {
  const { error, kept } = await post("/api/ready", { action: "end" });
  toast(error || `${title} has ended. ${kept ? `Your changes to it are saved as ${kept}, on the Mapping page.` : "It is as it was before."}`);
  await refresh();
}

/* ---------- what is on now ---------- */
function showReady() {
  const now = readyNow(), entry = live.layers?.[now.layer]?.entry, title = now.title || "";
  if (now.on) {       // the visual of the show itself, and not the one that waits until the show is over
    const visual = live.layers?.[now.layer]?.id;
    picture($("now-picture"), visual);
    text("now-name", [title, now.parts.length > 1 && now.parts.find(([id]) => id === entry)?.[1]].filter(Boolean).join(": ") + (visual ? `  #${visual}` : ""));
    for (const id of ["like", "hide"]) { $(id).disabled = true; $(id).setAttribute("aria-pressed", "false"); }
  }
  const known = JSON.stringify([now, entry]);
  if (showReady.known === known) return;
  showReady.known = known;
  for (const box of all(".ready-now")) box.replaceChildren(...readyParts(now, entry, box.id === "ready-now"));
  drawReady();
  if (plan && document.body.dataset.tab === "effects") drawEffects();     // Redo there names the show that it would begin
}

function readyParts(now, entry, small) {
  const open = small && press(now.on ? "All shows" : "Choose a show", () => openTab("ready"), now.on ? {} : { className: "main" });
  if (!now.on) return small ? [el("h3", { textContent: "Ready shows" }), el("p", { textContent: "Complete light shows for parties, weddings and concerts. Choose one, type a name, and make it yours." }), open] : [el("p", { textContent: NOT_LOST })];
  const end = press("End this show", () => {});
  twice(end, "Tap again to end it", () => endReady(now.title));
  const jump = (place) => async () => { const { error } = await post("/api/mapping", { action: "wish", layer: now.layer, what: place }); if (error) toast(error); await refresh(); };
  return [
    el("div", { className: "line" }, el("b", { textContent: `${now.title} is on` })),
    now.parts.length > 1 && el("div", { className: "ready-parts", role: "group", "aria-label": "Parts of the show" }, now.parts.map(([id, name], place) => press(name, jump(place), { "aria-pressed": String(id === entry), key: `part ${id}` }))),
    el("div", { className: "ready-do" },
      now.words && press("Words", () => openReady(now.on)),
      press("Make it yours", () => { openTab("mapping"); toast("Move, change or delete everything. Save it under a name to keep it."); }),
      end, open),
    now.undo && now.kept && el("p", { textContent: `What was there before is also saved as ${now.kept}.` }),
  ].filter(Boolean);
}

$("ready-back").onclick = () => openTab("show");
