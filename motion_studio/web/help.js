"use strict";

/* The help of the page: how to do what people want to do, and what each part is for. A part that is named here
   can be shown: the help closes, and the part blinks where it is. */

const HELP = {
  show: {
    title: "Show",
    about: "What the projection shows now, and all visuals to choose from.",
    how: [
      ["Keep one visual on", ["Tap a visual in the library. It comes, and it stays.", "Or tap Stay on this one while you like what you see."]],
      ["Let the visuals change by themselves", ["Tap the yellow button Staying on this one. Now they change.", "Under Sequence, choose Loop for the order of the library, or Shuffle for any order.", "Under Change every, tap a time. With − and + you get the times between."]],
      ["Find a visual again", ["Tap Favorite while it is on. In the library, tap Favorites to see all of them.", "Or remember its number, type it into the search field and press Enter."]],
      ["Play only what I like", ["Make some visuals favorites.", "Under Play from, choose Favorites. From then on, Next, Loop and Shuffle only take those."]],
      ["A complete show for a party or a concert", ["Tap Choose a show.", "Pick one, type the name of the person if it asks for one, and tap Start.", "End this show brings back what was there before."]],
      ["The picture does not follow the music", ["Look at the bar under Audio in. If it does not move, there is no sound: tap Inputs, outputs and mixer, and look which strip has a meter that moves. Choose that one under The show follows.", "If it moves only a little, raise Sensitivity."]],
      ["Go dark for a break", ["Blackout is dark at once, Fade out takes a few seconds. Tap the same button again to come back."]],
      ["It is too bright", ["Pull Brightness down. Everything on the projection gets darker."]],
      ["Never see a visual again", ["Tap Hide while it is on. In the library, Hidden brings it back. On the projection, the same button brings it back for some seconds."]],
    ],
    parts: [
      ["The picture", "[data-page=show] .monitor", "The projection, live. The yellow line at its lower edge is the time until the next visual."],
      ["Back and Next", "#back, #next", "The visual before, and another one."],
      ["Stay on this one", "#stay", "Yellow: this visual stays until you change it. Gray: another one follows by itself."],
      ["Blackout and Fade out", "#blackout, #fade", "Red while the projection is dark. The show goes on behind it."],
      ["Favorite", "#like", "Remembers this visual. In the library, tap Favorites to see all that you like."],
      ["Hide", "#hide", "This visual does not come up anymore. In the library, under Hidden, you find it again."],
      ["Brightness", "label:has([data-setting=brightness])", "How bright the whole projection is."],
      ["Ready shows", "#ready-now", "Complete light shows. While one is on, its parts are here, and the button that ends it."],
      ["Audio in", "[data-page=show] .meter", "How loud the studio hears the music."],
      ["Sensitivity", "label:has([data-setting=show_sensitivity])", "How strongly the visuals react to the music."],
      ["Beat", "#sync", "The tempo that the light follows. Is it wrong? Tap Tap in time with the music, four times or more. Beat 1 now says where the bar begins."],
      ["Sequence", "[data-setting=show_order]", "Hold keeps one visual. Loop goes through them in the order of the library, Shuffle in any order."],
      ["Change every", "#cycle", "How long each visual stays, with Loop and Shuffle."],
      ["Play from", "[data-setting=show_pool]", "Which visuals come up: all, only the best, or only your favorites."],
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
      ["Go back to what I had", ["Tap End this show, and once more to say yes. What you had before comes back.", "If you changed the show, it is saved under a name of its own. You find it on the Mapping page, under Save or load."]],
    ],
    parts: [
      ["What is on", "[data-page=ready] .ready-now", "The ready show that runs now, its parts, and the button that ends it."],
      ["The shows", "#ready-wall", "Tap a picture to read about it and to type the words. The show begins with Start."],
    ],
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
      ["Let it move with the music", ["Beside a slider, tap Follow the music.", "Choose what moves it: the beat, the bass, or the volume. Time moves it without any music.", "From and To say how far it goes. Off holds it still again."]],
      ["Compare with and without", ["Turn the switch of the effect off and on."]],
      ["Fade between two pictures", ["On the Mapping page, make two layers.", "Here, put one on side A and one on side B.", "Move the crossfader, or tap To B."]],
      ["Take it all away", ["Tap Remove all. Undo brings it back."]],
    ],
    parts: [
      ["Whose effects", "#fx-whose", "Everything, or one layer."],
      ["Add effect", "#fx-head .main", "One more effect, after those that are there. The picture goes through them from the first to the last."],
      ["Undo and Redo", "#fx-head .last", "Undo takes back your last change, Redo makes it again. The Mapping page has the same two."],
      ["The effects", "#fx-chain", "On and Off are for comparing. More has the order, another effect in this place, the defaults, and Remove."],
      ["Follow the music", ".moves", "Lets the slider beside it move with the beat, the bass or the volume. The button then says what moves it."],
      ["Crossfader", "#fx-mix", "Fades from the layers of side A to those of side B. Layers without a side always stay."],
      ["Sides of the crossfader", ".fx-setup", "Puts each layer on side A or side B, and says how long To A and To B take."],
    ],
  },
  sound: {
    title: "Sound",
    about: "A mixer. On the left is everything that comes in, on the right where it comes out. The show finds the best input by itself, so you only need this page if you want something else. What does nothing at the moment is not there: it comes as soon as it does something.",
    how: [
      ["Choose what the show follows", ["Tap one of the inputs under The show follows. With only one input there is nothing to choose.", "Automatic goes back to the best input that has music. Everything in the mix is all that is played, as loud as you hear it."]],
      ["Nothing can be heard, or the show stands still", ["An orange line at the lower edge says why: a Solo, a fader at its lower end, or outputs that are off. The button in it ends that."]],
      ["Hear an input from the speakers", ["Tap Speakers at the input. A phone and a computer are played from the start.", "On the right, tap On at the output: the TV, the audio jack, or both.", "Nothing to play means that no input is played yet."]],
      ["Play music from a phone", ["Tap Connect a phone below the mixer.", "On the phone, open Bluetooth and choose Motion Studio. Then play music. It comes out of the outputs on the right."]],
      ["Use a mixer, a guitar or a phone with a cable", ["Plug a USB sound adapter with a line input into the Raspberry Pi. It appears here by itself.", "Tap Speakers there if you want to hear it. The show can follow it also without that.", "The round jack of the Raspberry Pi only plays sound. It cannot record."]],
      ["Talk over the music", ["With a microphone at a cable: tap Speakers there, then Details, and turn on A voice. The music gets softer while somebody speaks.", "With the webcam: tap Details, and turn on Use it as a voice through the speakers. Keep it away from the speakers, or it howls."]],
      ["Let the show follow other apps on the Raspberry Pi", ["Play something in another app. Other apps then has a strip here, and you can choose it under The show follows. It comes out of the speakers already, so there is nothing else to set."]],
      ["An input is gone", ["The show follows the best of the others for now, and yours again as soon as it is back. To stay with another one, tap that under The show follows."]],
      ["One of them is too soft or too loud", ["Move its fader by the knob. Two or more fingers move several faders at once.", "If the meter stays low, tap Details and raise Gain.", "Two quick taps on the knob put it back to 0."]],
      ["The room is quiet, but the show moves", ["Tap Details at the microphone, and raise Gate until the noise is gone."]],
      ["The TV is later than the speakers", ["Tap Details at the output that is too early, and move Later than the others to the right. The clicks below help to hear it."]],
      ["The show is too early or too late", ["Tap Play one click a second. Move Show ahead of the sound until the show jumps exactly when you hear the click."]],
      ["Get the usual output back", ["Tap the button Back to beside Where it comes out. Pi Home sets which one that is for all apps."]],
    ],
    parts: [
      ["The show follows", "#follow", "Green: what moves the show. It is only here if there is something to choose."],
      ["Speakers", "#mixer-in .desk-strip > .power", "Yellow: this input is heard at the speakers. A webcam has On and Off instead, because it only listens."],
      ["Fader", ".desk-strip .ride", "How loud it is at the speakers. Take it by the knob. Near 0, it stays at 0."],
      ["Meter", ".desk-strip .bars", "How loud it is now. Green is good, orange is loud, red is too loud, and gray means that nobody can hear it."],
      ["Solo", "#mixer-in .solo", "Only this one is heard, until you tap it again. It is here as soon as two inputs are played."],
      ["Details", ".desk-strip .details", "Gain, tone, sides, voice, delay, and what else it has. A dot says that something there is not as it was at first. An output that plays nothing has Test instead: two short notes."],
      ["All outputs", "[data-id=master]", "The volume of everything together, while there is more than one output on. If it would get too loud, the limiter holds it back and says so."],
      ["Sensitivity", "[data-page=sound] [data-setting=show_sensitivity]", "How strongly the show reacts. How loud the music is does not matter."],
    ],
  },
  system: {
    title: "System",
    about: "Phones and tablets, safety, and the Raspberry Pi itself. Everything about sound has a page of its own.",
    how: [
      ["Play music from a phone", ["Under Phones, with Bluetooth, tap Connect a phone.", "On the phone, open Bluetooth and choose Motion Studio. Then play music."]],
      ["Connect another phone or tablet", ["Under Connect another device, scan the code with its camera."]],
      ["Use TouchOSC", ["Open this page on the tablet and follow the four steps under TouchOSC."]],
      ["Get ready for people", ["Turn on Only the show on the projection. No menu and no note appears there then."]],
      ["Something is strange", ["Tap Reset all settings. It also ends a ready show, takes away the effects and switches the mapping off.", "What you made stays: favorites, mappings, setlists and the password."]],
    ],
    parts: [
      ["Only the show on the projection", ".panel:has([data-setting=live])", "Keeps menus, notes and codes off the projection. Turn it on before people come."],
      ["TouchOSC and other OSC", "#osc-box", "Faders and buttons in the app TouchOSC on a tablet or a phone. Here you say which devices may move the show."],
      ["Strobe filter", ".panel:has([data-setting=show_calm])", "Leaves out visuals with fast flashes. They can trigger seizures."],
      ["Playing by hand", ".panel:has(#device)", "What each button of a controller, a keyboard or a mouse does."],
      ["Connect another device", ".panel:has(#way-code)", "The code for one more phone or tablet. The button below it has the next code, for a device that is not in this Wi-Fi."],
      ["Defaults", ".panel:has(#reset)", "Puts all settings back to how they were at first."],
      ["Password", "#change-password", "A new password for this page. All other devices have to sign in again."],
      ["Raspberry Pi", ".panel:has(#facts)", "How the Raspberry Pi is doing. Sign out is here as well."],
    ],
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
