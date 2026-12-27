"use strict";

/* The help of the page: how to do what people want to do, and what each part is for. A part that is named here
   can be shown: the help closes, and the part blinks where it is. */

const HELP = {
  show: {
    title: "Show",
    about: "What the projection shows now, and all visuals to choose from.",
    how: [
      ["Keep one visual on", ["Tap a visual in the library. It comes, and it stays.", "Or tap Stay on this one while you like what you see."]],
      ["Let the visuals change by themselves", ["Tap the yellow button Staying on this one. Now they change.", "Under Sequence, choose Loop for the order of the library, or Shuffle for any order.", "Change every says how long each one stays."]],
      ["Find a visual again", ["Tap Favorite while it is on. In the library, tap Favorites to see all of them.", "Or remember its number, type it into the search field and press Enter."]],
      ["Play only what I like", ["Make some visuals favorites.", "Under Sequence, choose Loop or Shuffle, then Play from: Favorites."]],
      ["A complete show for a party or a concert", ["Tap Choose a show.", "Pick one, type the name of the person if it asks for one, and tap Start.", "Undo brings back what was there before."]],
      ["The picture does not follow the music", ["Look at the bar under Audio in. If it does not move, there is no sound: open System and choose another audio input.", "If it moves only a little, raise Sensitivity."]],
      ["Go dark for a break", ["Blackout is dark at once, Fade out takes a few seconds. Tap the same button again to come back."]],
      ["Never see a visual again", ["Tap Hide while it is on. In the library, Hidden brings it back."]],
    ],
    parts: [
      ["The picture", "[data-page=show] .monitor", "The projection, live. The yellow line at its lower edge is the time until the next visual."],
      ["Back and Next", "#back, #next", "The visual before, and another one."],
      ["Stay on this one", "#stay", "Yellow: this visual stays until you change it. Gray: another one follows by itself."],
      ["Blackout and Fade out", "#blackout, #fade", "Red while the projection is dark. The show goes on behind it."],
      ["Audio in", "[data-page=show] .meter", "How loud the studio hears the music."],
      ["Sensitivity", "[data-setting=show_sensitivity]", "How strongly the visuals react to the music."],
      ["Sequence", "[data-setting=show_order]", "Hold keeps one visual. Loop and Shuffle go on by themselves."],
      ["Transition", "[data-setting=show_change]", "How one visual turns into the next."],
    ],
  },
  library: {
    title: "Library",
    about: "All visuals. Tap one, and it is on and stays.",
    how: [
      ["Find one", ["Type a part of its name, or its number and Enter."]],
      ["See only my favorites", ["Tap Favorites. A visual gets there with the button Favorite on the Show page."]],
      ["Bring back a hidden one", ["Tap Hidden, then the visual."]],
    ],
    parts: [["Search", "#search", "A name or a number."], ["All, Favorites, Hidden", "#pool", "Which visuals you see here."]],
  },
  ready: {
    title: "Ready shows",
    about: "Complete light shows with shapes, words and movement. Everything in them can be changed afterwards.",
    how: [
      ["Start one", ["Tap a picture. Type a name if it asks for one. Tap Start."]],
      ["Change the words", ["Tap Words while the show is on."]],
      ["Fit it to my wall", ["Tap Make it yours. The Mapping page opens with the shapes of the show, and you drag them to where they belong."]],
      ["Go back to what I had", ["Tap Undo. What you saved before stays in any case."]],
    ],
    parts: [],
  },
  mapping: {
    title: "Mapping",
    about: "Puts light only where you want it: on a wall, a window, a box, a drum. Each place is called a zone.",
    how: [
      ["Put a visual on one thing in the room", ["Tap + Rectangle, or another shape.", "Drag its corners until the light fits the thing. Look at the thing, not at this page.", "On the right, give it a visual of its own."]],
      ["Move, turn or size a shape", ["One finger in the shape moves it.", "Two fingers in the shape turn it and make it larger or smaller.", "A finger on a white dot moves only that corner."]],
      ["Write a name on the wall", ["Tap + Text, type it, and drag it into place."]],
      ["Let a shape travel", ["Tap the shape. On the right, under Movement, choose a path.", "Drag the numbered points to where it should go."]],
      ["See the lines on the wall while I drag", ["Tap Outlines on the wall. They are off at first, so that nobody sees them by accident."]],
      ["Let the studio find the things", ["Tap Find shapes. With a camera at the Raspberry Pi it takes half a minute.", "Tap the shapes that you want, then Add."]],
      ["Draw on a picture of my room", ["Tap Camera, then Live video. The projection shows black squares for a moment, so that the picture fits.", "No camera at the Raspberry Pi? Tap Photo there, and take one with this device.", "Too dark to see anything? Tap Light up the room."]],
      ["Get the whole picture back", ["Tap Mapping off. Your zones stay for later.", "Undo takes back single steps."]],
      ["Keep this for the next time", ["Tap Save or load, type a name, and tap Save."]],
      ["Look closer", ["Two fingers beside the shapes zoom in. A double tap there shows everything again."]],
    ],
    parts: [
      ["Mapping off and on", "#map-on", "Off: one visual fills the projection. On: light only on your zones. It goes on by itself as soon as you change something."],
      ["The picture", "#map-canvas", "The whole projection with your zones. What you drag here moves on the wall at once."],
      ["Snap", "#map-snap", "Corners jump to edges and to other corners when they are close."],
      ["Outlines on the wall", "#map-outlines", "The wall shows the line around the zone that you change."],
      ["Camera", "#map-camera", "What lies behind the shapes here: the projection, your room, or nothing. On the wall nothing changes."],
      ["Zones", "[data-part=zones]", "The places in your room."],
      ["Layers", "[data-part=layers]", "What there is to see: the show, one visual, a color, a picture. A zone shows one or more of them."],
      ["Setlists", "[data-part=setlists]", "Visuals one after the other, each for its own time, for a layer."],
      ["How busy the Pi is", ".map-load", "Each visual costs power. Close to 100 %, use fewer visuals at the same time."],
    ],
  },
  effects: {
    title: "Effects",
    about: "Changes how the picture looks: blur, trails, mirrors, colors and more.",
    how: [
      ["Add an effect", ["Tap Add effect and choose one. The projection changes at once.", "Drag its sliders until you like it."]],
      ["Only for one layer", ["Tap the name of the layer at the top, instead of Everything. Then add the effect."]],
      ["Let it move with the music", ["Below a slider, choose what moves it: the bass, the beat, or time."]],
      ["Compare with and without", ["Turn the switch of the effect off and on."]],
      ["Fade between two pictures", ["On the Mapping page, make two layers.", "Here, put one on side A and one on side B.", "Move the crossfader, or tap To B."]],
      ["Take it all away", ["Tap Remove all. Undo brings it back."]],
    ],
    parts: [
      ["Whose effects", "#fx-whose", "Everything, or one layer."],
      ["Crossfader", "#fx-mix", "Fades from the layers of side A to those of side B. Layers without a side always stay."],
    ],
  },
  system: {
    title: "System",
    about: "Sound, phones and tablets, safety, and the Raspberry Pi itself.",
    how: [
      ["Choose where the music comes from", ["Under Audio input, tap one. Automatic takes the best that is there."]],
      ["Play music from a phone", ["Under Phones, with Bluetooth, tap Connect a phone.", "On the phone, open Bluetooth and choose Motion Studio. Then play music."]],
      ["Connect another phone or tablet", ["Under Connect another device, scan the code with its camera."]],
      ["Use TouchOSC", ["Open this page on the tablet and follow the four steps under TouchOSC."]],
      ["Get ready for people", ["Turn on Only the show on the projection. No menu and no note appears there then."]],
      ["Something is strange", ["Tap Reset all settings. What you made stays: favorites, mappings, setlists and the password."]],
    ],
    parts: [],
  },
};

function showHelp() {
  const { tab } = document.body.dataset, { title, about, how } = HELP[tab];
  const both = tab === "show" && all("#visuals").some((part) => part.getClientRects().length);     // a large screen shows the library beside the show
  const parts = [...HELP[tab].parts, ...(both ? HELP.library.parts : [])];
  openDialog(`Help: ${title}`, [
    el("p", { textContent: about }),
    el("h3", { textContent: "What do you want to do?" }),
    el("div", { className: "help-how" }, how.map(([question, steps]) => el("details", { name: "how" }, el("summary", { textContent: question }),
      steps.length > 1 ? el("ol", {}, steps.map((step) => el("li", { textContent: step }))) : el("p", { textContent: steps[0] })))),
    parts.length ? el("h3", { textContent: "What is what? Tap one to see where it is." }) : null,
    el("div", { className: "help-parts" }, parts.map(([name, where, says]) => el("button", { type: "button", onClick: () => pointAt(where) }, el("b", { textContent: name }), el("span", { textContent: says })))),
  ]);
}

/** Close the help, and let the part blink where it is. */
function pointAt(where) {
  closeDialog();
  const parts = all(where).filter((part) => part.getClientRects().length);
  if (!parts.length) { toast("It is not here at the moment"); return; }
  parts[0].scrollIntoView({ block: "center", behavior: "smooth" });
  for (const part of parts) {
    part.classList.remove("here");
    part.getBoundingClientRect();       // so that it begins anew
    part.classList.add("here");
    setTimeout(() => part.classList.remove("here"), 3600);
  }
}

$("help").onclick = showHelp;
