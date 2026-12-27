"use strict";

/* Setlists: a timeline of visuals, and the wall of pictures to choose them from. */

const CHANGE_NAMES = { melt: "Melt", fade: "Fade", cut: "Cut", black: "Through black" };
const POOL_NAMES = { all: "All", best: "Best", liked: "Favorites", picks: "My choice" };
const LENGTHS = { seconds: [10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600], bars: [1, 2, 4, 8, 16, 32, 64, 128] };
const editing = { name: "", setlist: null, entry: "", timer: 0 };     // the setlist that is open

const beatsPerSecond = () => (live.tempo || 120) / 60;
const secondsOf = (much, unit) => (unit === "bars" ? much * 4 / beatsPerSecond() : much);
const clock = (seconds) => `${Math.floor(Math.round(seconds) / 60)}:${String(Math.round(seconds) % 60).padStart(2, "0")}`;
const lengthOf = (entry) => (entry.hold ? "Until Next" : entry.unit === "bars" ? `${entry.length} ${entry.length === 1 ? "bar" : "bars"}` : clock(entry.length));
const titleOf = (entry) => (entry.kind === "visual" ? entry.name || "Visual" : `Shuffle: ${entry.pool === "picks" ? `${entry.picks.length} chosen` : POOL_NAMES[entry.pool]}`);
const faceOf = (entry) => (entry.kind === "visual" ? entry.key : entry.pool === "picks" ? entry.picks[0]?.[0] : "");

/* The timeline of a setlist: one block for each entry, as wide as it is long. */
function strip(setlist, onPick, chosen = "") {
  return setlist.entries.map((entry, i) => {
    const key = faceOf(entry), block = el("button", { type: "button", className: `block${entry.hold ? " hold" : ""}`, title: `${titleOf(entry)}, ${lengthOf(entry)}`, onClick: () => onPick(i),
      "aria-pressed": String(entry.id === chosen), data: { entry: entry.id, key: `block ${entry.id}` }, style: { "flex-grow": Math.sqrt(secondsOf(entry.length, entry.unit)) } },
    key ? el("img", { alt: "", loading: "lazy", src: `/light/key/${key}.jpg` }) : el("i", { textContent: "Shuffle" }), el("small", { textContent: lengthOf(entry) }));
    return block;
  });
}

/* Marks where a layer is in its setlist. */
function showPlace(box, { entry, passed }) {
  if (!box) return;
  for (const block of all(".block", box)) {
    const now = block.dataset.entry === entry;
    block.classList.toggle("now", now);
    block.style.setProperty("--passed", now && passed ? `${passed * 100}%` : "0%");
  }
}

/* The same for every setlist that is on the page, while a layer plays it. */
function showPlaces() {
  for (const box of all("[data-setlist]", $("map-setlists"))) {
    const player = plan.mapping.layers.find(({ content }) => content.kind === "setlist" && content.key === box.dataset.setlist);
    showPlace(box, player && live.layers?.[player.id] || {});
  }
}

/* ---------- the list and the editor ---------- */
function drawSetlists() {
  const { name } = editing;
  if (name && !plan.setlists[name]) editing.name = "";
  // What is on the page works on this very setlist. So it is only replaced by one that is different.
  if (editing.name && !editing.timer && JSON.stringify(editing.setlist) !== JSON.stringify(plan.setlists[editing.name])) editing.setlist = copy(plan.setlists[editing.name]);
  fill($("map-setlists"), JSON.stringify([editing.name, editing.entry, editing.name ? editing.setlist : plan.setlists, live.tempo && Math.round(live.tempo)]),
    () => (editing.name ? setlistEditor(editing.setlist) : setlistList()));
}

function setlistList() {
  const names = Object.keys(plan.setlists);
  return [
    el("p", { textContent: "A setlist plays visuals one after the other, each for as long as you say. A layer can play it, and every layer can have its own." }),
    press("New setlist", () => newSetlist(), { className: "main" }),
    ...names.map((name) => {
      const setlist = plan.setlists[name], seconds = setlist.entries.reduce((sum, entry) => sum + secondsOf(entry.length, entry.unit), 0);
      return el("article", { className: "panel stack" },
        el("div", { className: "line" }, el("h3", { textContent: name }), el("span", { textContent: `${setlist.entries.length} ${setlist.entries.length === 1 ? "part" : "parts"}, ${clock(seconds)}` })),
        el("div", { className: "strip", data: { setlist: name } }, strip(setlist, (i) => { editing.entry = setlist.entries[i].id; openSetlist(name); })),
        press("Edit", () => openSetlist(name), { key: `edit ${name}` }));
    }),
  ];
}

function openSetlist(name) {
  editing.name = name;
  part = "setlists";
  drawMapping();
}

async function newSetlist(done) {
  const taken = Object.keys(plan.setlists);
  let name = "Setlist 1";
  for (let i = 2; taken.includes(name); i += 1) name = `Setlist ${i}`;
  const entries = [{ id: "e1", kind: "shuffle", pool: "best", every: 30, length: 300, unit: "seconds" }];
  if (!await act("setlist", { name, setlist: { entries, end: "loop" } })) return;
  editing.entry = "";
  if (done) done(name);
  openSetlist(name);
}

/* Every change is saved, and a layer that plays the setlist goes on with it. */
function saveSetlist() {
  clearTimeout(editing.timer);
  const { name, setlist } = editing;
  editing.timer = setTimeout(async () => { await act("setlist", { name, setlist }); editing.timer = 0; drawMapping(); }, 250);
  drawMapping();
}

function setlistEditor(setlist) {
  const chosen = setlist.entries.find((entry) => entry.id === editing.entry);
  const player = plan.mapping.layers.find((each) => each.content.kind === "setlist" && each.content.key === editing.name);
  const add = (entry) => {
    const { entries } = editing.setlist, id = freeId("e", entries), at = entries.findIndex((each) => each.id === editing.entry) + 1 || entries.length;
    entries.splice(at, 0, { pool: "best", picks: [], every: 0, length: 30, unit: "seconds", hold: false, change: "melt", change_seconds: 2.5, key: "", name: "", ...entry, id });
    editing.entry = id;
    saveSetlist();
  };
  const rename = async (name) => { if (await act("setlist", { name, setlist, old: editing.name })) { editing.name = name; drawMapping(); } };
  return [
    el("div", { className: "line" }, named(editing.name, rename, "setlist name"), press("All setlists", () => { editing.name = ""; editing.entry = ""; drawMapping(); })),
    el("div", { className: "strip tall", data: { setlist: editing.name } }, strip(setlist, (i) => { editing.entry = setlist.entries[i].id; drawMapping(); }, editing.entry)),
    player ? el("div", { className: "line" }, el("span", { textContent: `${player.name} plays it` }), el("span", {},
      press("Back", () => act("wish", { layer: player.id, what: "back" })), pause(player.id, "editor"), press("Next", () => act("wish", { layer: player.id, what: "next" }))))
      : press("Play it on a layer", () => playOn(editing.name)),
    chosen ? entryPanel(setlist, chosen) : el("p", { textContent: setlist.entries.length ? "Tap a part of the timeline to change it." : "Add the first visual." }),
    el("div", { className: "line" },
      press("Add visuals", () => pickVisual({ many: true, onPick: (visuals) => visuals.forEach((visual) => add({ kind: "visual", key: visual.key, name: visual.name })) }), { className: "main" }),
      press("Add shuffle", () => add({ kind: "shuffle", length: 120, every: 30 }))),
    el("div", { className: "panel stack" },
      el("h3", { textContent: "At the end" }),
      choose1({ loop: "Begin again", stop: "Stay on the last" }, setlist.end, (end) => { setlist.end = end; saveSetlist(); }, "end"),
      setlist.entries.some((entry) => entry.unit === "bars") ? el("p", { textContent: live.tempo ? `Bars follow the music: ${Math.round(live.tempo)} beats per minute.` : "Nobody tells the tempo now. Bars count at 120 beats per minute." }) : null),
    press("Delete setlist", async (e) => {
      if (!e.target.dataset.sure) { e.target.dataset.sure = "1"; e.target.textContent = "Tap again to delete"; return; }
      const { name } = editing;
      editing.name = "";
      act("delete setlist", { name });
    }),
  ];
}

function playOn(name) {
  const content = { kind: "setlist", key: name, name, color: [255, 255, 255] };
  openDialog(`Play ${name}`, [el("div", { className: "options" }, [...plan.mapping.layers].reverse().map((each) => option(each.name, `Now: ${contentName(each.content)}`, () => { closeDialog(); setLayer(each.id, { content }); })))]);
}

function entryPanel(setlist, entry) {
  const at = setlist.entries.indexOf(entry);
  const set = (value) => { Object.assign(editing.setlist.entries.find((each) => each.id === entry.id) || {}, value); saveSetlist(); };
  const swap = (to) => { setlist.entries.splice(to, 0, ...setlist.entries.splice(at, 1)); saveSetlist(); };
  const lengths = LENGTHS[entry.unit], show = (value) => (entry.unit === "bars" ? `${value} ${value === 1 ? "bar" : "bars"}` : clock(value));
  return el("div", { className: "panel stack entry" },
    el("div", { className: "line" }, el("h3", { textContent: `${at + 1}. ${titleOf(entry)}` })),
    entry.kind === "visual" ? press("Choose another visual", () => pickVisual({ onPick: (visual) => set({ key: visual.key, name: visual.name }) })) : [
      choose1(POOL_NAMES, entry.pool, (pool) => { if (pool === "picks" && !entry.picks.length) choosePicks(entry, set); else set({ pool }); }, "pool"),
      entry.pool === "picks" ? press(`Change the ${entry.picks.length} visuals`, () => choosePicks(entry, set), { key: "picks" }) : null,
      stepper("Each visual stays", entry.every, [0, ...lengths], (value) => (value ? show(value) : "To the end"), (every) => set({ every }), "every"),
    ],
    choose1({ seconds: "Time", bars: "Bars" }, entry.unit, (unit) => {
      const near = (much) => LENGTHS[unit].reduce((best, each) => (Math.abs(secondsOf(each, unit) - much) < Math.abs(secondsOf(best, unit) - much) ? each : best));
      set({ unit, length: near(secondsOf(entry.length, entry.unit)), every: entry.every ? near(secondsOf(entry.every, entry.unit)) : 0 });
    }, "unit"),
    entry.hold ? null : stepper("Length", entry.length, lengths, show, (length) => set({ length }), "length"),
    tick("Wait until somebody presses Next", entry.hold, (hold) => set({ hold }), "hold"),
    el("h3", { textContent: "How it begins" }),
    choose1(CHANGE_NAMES, entry.change, (change) => set({ change }), "change"),
    entry.change === "cut" ? null : stepper("Transition", entry.change_seconds, [0.5, 1, 1.5, 2.5, 4, 6, 10, 15], (value) => `${value} s`, (seconds) => set({ change_seconds: seconds }), "transition"),
    el("div", { className: "line" },
      press("Earlier", () => swap(at - 1), { disabled: at === 0 }), press("Later", () => swap(at + 1), { disabled: at === setlist.entries.length - 1 }),
      press("Remove", () => { setlist.entries.splice(at, 1); editing.entry = ""; saveSetlist(); })));
}

/* A value with a smaller and a larger one next to it. */
function stepper(label, value, values, show, onStep, key) {
  const less = [...values].reverse().find((each) => each < value), more = values.find((each) => each > value);
  return el("div", { className: "stepper" }, el("span", { textContent: label }),
    press("−", () => onStep(less), { disabled: less === undefined, "aria-label": `${label}: less`, key: `${key} less` }), el("b", { textContent: show(value) }),
    press("+", () => onStep(more), { disabled: more === undefined, "aria-label": `${label}: more`, key: `${key} more` }));
}

const choosePicks = (entry, set) => pickVisual({ many: true, chosen: entry.picks, onPick: (visuals) => set({ pool: "picks", picks: visuals.map((visual) => [visual.key, visual.name]) }) });

/* ---------- the wall of pictures ---------- */
/* Calls ``onPick`` with a visual, or with a list if ``many`` may be chosen. */
function pickVisual({ onPick, many = false, chosen = [] }) {
  const picked = new Map(chosen.map(([key, name]) => [key, { key, name }]));
  const wall = el("div", { className: "visuals" }), search = el("input", { type: "search", placeholder: "Name or number", "aria-label": "Search visuals", autocomplete: "off" });
  const more = press("Show more", () => look(false)), found = el("p"), pools = choose1({ all: "All", best: "Best", liked: "Favorites" }, "all", (id) => { pool = id; mark(); look(true); }, "wall");
  const finish = press("Add", () => { closeDialog(); onPick([...picked.values()]); }, { className: "main" });
  let pool = "all", page = 0, shown = 0, asked = 0, timer = 0;
  const count = () => { finish.textContent = picked.size === 1 ? "Use 1 visual" : `Use ${picked.size} visuals`; finish.disabled = !picked.size; };
  const mark = () => all("button", pools).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.key === `wall ${pool}`)));
  async function look(fresh) {
    if (fresh) page = shown = 0;
    const mine = asked += 1;
    let answer;
    try { answer = await get(`/api/lights?pool=${pool}&page=${page}&q=${encodeURIComponent(search.value)}`); } catch { return; }
    if (mine !== asked) return;
    if (fresh) wall.replaceChildren();
    wall.append(...answer.pictures.map((visual) => {
      const button = el("button", { type: "button", className: "visual", "aria-pressed": String(picked.has(visual.key)), onClick: () => {
        if (!many) { closeDialog(); onPick(visual); return; }
        if (picked.has(visual.key)) picked.delete(visual.key); else picked.set(visual.key, visual);
        button.setAttribute("aria-pressed", String(picked.has(visual.key)));
        count();
      } }, el("img", { alt: "", loading: "lazy", src: `/light/${visual.id}.jpg` }), el("span", { textContent: visual.name }), el("small", { textContent: visual.strobe ? `#${visual.id}  Strobe` : `#${visual.id}` }));
      return button;
    }));
    shown += answer.pictures.length;
    page += 1;
    more.hidden = shown >= answer.count;
    found.textContent = answer.count ? `${answer.count.toLocaleString("en-US")} visuals` : "Nothing found";
  }
  search.oninput = () => { clearTimeout(timer); timer = setTimeout(() => look(true), 250); };
  openDialog(many ? "Choose visuals" : "Choose a visual", [el("div", { className: "find" }, search, pools), many ? finish : null, found, wall, more]);
  count();
  look(true);
}
