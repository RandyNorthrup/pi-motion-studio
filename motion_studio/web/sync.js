"use strict";
/* The beat, and OSC. portal.js calls showSync with each look at the state. */

const OSC_HELP = {
  off: "Nobody can move the show over OSC.",
  paired: "Devices that you let in, and those that are signed in to this page. Move something on another device, and it shows up here.",
  open: "OSC knows no passwords: everybody in this network can move the show.",
};
let tapping = 0;          // until when somebody taps along
let pulse = null;         // where the music is: beats at the time 0 of this page, beats in a millisecond, and beats in a bar

const within = (beats, bar) => ((beats % bar) + bar) % bar;

async function sync(data) {
  const { error } = await post("/api/sync", data);
  if (error) toast(error);
  await refresh();
}

function showSync(state) {
  $("sync").hidden = $("sync-box").hidden = !state;
  $("osc-box").hidden = !state?.osc;
  if (!state) return;
  text("tempo", state.tempo ? state.tempo.toFixed(1) : "");
  text("beat-from", Date.now() < tapping && !state.tempo ? "Go on: tap with each beat" : state.title || (state.tempo ? "Goes on with the last tempo" : "Nobody gives a beat. Tap along."));
  $("downbeat").disabled = !state.tempo;
  $("track").hidden = !state.track;
  text("track", state.track ? [state.track.artist, state.track.title].filter(Boolean).join(" – ") : "");
  text("offset", status.sync_offset ? `${Math.abs(status.sync_offset)} ms ${status.sync_offset > 0 ? "earlier" : "later"}` : "On time");
  follow(state);

  const there = new Map(state.sources.map((source) => [source.name, source]));
  const instead = status.sync_source !== "auto" && state.source && state.source !== status.sync_source;       // the chosen one gives nothing, so the best of the others does
  const about = ({ name, tempo, detail, fits, playing }) => [instead && name === state.source && "in use meanwhile", `${tempo.toFixed(1)} BPM`, detail, !playing && "stopped", !fits && "not this music"].filter(Boolean).join(", ");
  const kinds = [{ name: "auto", title: "Automatic" }, ...state.kinds];
  listOf("sync-sources", kinds.map(({ name, title }) => ({
    id: name, name: title, hint: name === "auto" ? (state.title || "") : there.has(name) ? about(there.get(name)) : instead && name === status.sync_source ? "gives no beat now" : "",
  })), status.sync_source, (id) => change({ sync_source: id }));
  $("sync-hearing").hidden = state.source !== "audio";
  if (state.osc) showOsc(state.osc);
}

/* Buttons with a hint that may change all the time, so they stay the same ones. */
function listOf(id, options, chosen, act) {
  const box = $(id);
  if (box.children.length !== options.length) {
    box.replaceChildren(...options.map((option) => {
      const button = Object.assign(document.createElement("button"), { textContent: option.name, onclick: () => act(option.id) });
      button.append(document.createElement("small"));
      return button;
    }));
  }
  options.forEach((option, i) => {
    const button = box.children[i], hint = button.lastChild;
    button.setAttribute("aria-pressed", String(option.id === chosen));
    if (hint.textContent !== option.hint) hint.textContent = option.hint;
  });
}

function showOsc({ mode, port, addresses, bluetooth, devices, wired, asking, paired, problem }) {
  text("osc-help", problem || OSC_HELP[mode]);
  const lines = [
    ...wired.map((id) => ({ id, label: `${id}, connected` })),
    ...asking.map((id) => ({ id, label: `${id} wants to take part`, action: "Let in", on: true })),
    ...(mode === "paired" ? paired : []).map((id) => ({ id, label: devices.includes(id) ? `${id}, connected` : id, action: "Remove", on: false })),
    ...(mode === "open" ? devices.filter((id) => !wired.includes(id)) : []).map((id) => ({ id, label: `${id}, connected` })),
  ];
  const box = $("osc-devices"), known = JSON.stringify(lines);
  if (box.dataset.known !== known) {
    box.dataset.known = known;
    box.replaceChildren(...lines.map(({ id, label, action, on }) => {
      const line = Object.assign(document.createElement("div"), { className: "line", textContent: label });
      if (action) line.append(Object.assign(document.createElement("button"), { textContent: action, className: on ? "main" : "", onclick: () => sync({ action: "pair", id, on }) }));
      return line;
    }));
  }
  rows("osc-facts", mode === "off" ? [] : [
    ["Over the network", `UDP, host ${addresses.join(" or ") || "missing: no network"}`],
    ...(bluetooth ? [["Over Bluetooth, once paired", `UDP, host ${bluetooth}`]] : []),
    ["iPad or iPhone at the USB cable", "TCP Server"],
    ["Send port", String(port)], ["Receive port", "9000"],
  ]);
}

/* The lights count on by themselves between two looks at the state. */
function follow({ tempo, place, bar_beats }) {
  if (!tempo) { pulse = null; return; }
  const pace = tempo / 60000, now = performance.now();
  let here = place;
  if (pulse) {
    const before = now * pulse.pace + pulse.start, apart = within(place - before + bar_beats / 2, bar_beats) - bar_beats / 2;
    if (Math.abs(apart) < 0.3) here = before + apart * 0.2;  // answers take different times, so only a part of a small difference counts
  }
  pulse = { pace, bar_beats, start: here - now * pace };
}

function blink() {
  if (!document.hidden && document.body.dataset.tab !== "system") {
    const beat = pulse ? within(performance.now() * pulse.pace + pulse.start, pulse.bar_beats) : -1;
    [...$("beats").children].forEach((light, i) => light.classList.toggle("on", i === Math.floor(beat) && beat % 1 < 0.5));
  }
  requestAnimationFrame(blink);
}

document.addEventListener("DOMContentLoaded", () => {  // portal.js is there by then
  const tap = () => { tapping = Date.now() + 2500; return sync({ action: "tap", at: performance.timeOrigin + performance.now() }); };       // when it was, because the way to the studio takes a different time each time
  $("tap").onpointerdown = tap;
  $("tap").onkeydown = (e) => { if (!e.repeat && (e.key === " " || e.key === "Enter")) tap(); };
  $("downbeat").onclick = () => sync({ action: "downbeat" });
  all("[data-nudge]").forEach((b) => { b.onclick = () => sync({ action: "nudge", by: Number(b.dataset.nudge) }); });
  all("[data-sync]").forEach((b) => { b.onclick = () => sync({ action: b.dataset.sync }); });
  requestAnimationFrame(blink);
});
