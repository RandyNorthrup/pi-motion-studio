"""The sound mixer at the projection itself, for a controller, a keyboard, the mouse or a finger.

The first row says what the show follows. Then each input and each output is a row, with what there is to do about it, see
``channels`` in ears.py: a fader, a meter, a switch. One page leads to the next: the mixer, and everything about one of them.
"""

import math
from time import monotonic

import numpy as np

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, GREEN, KEY, RED, SOFT, WHITE
from ..settings import beside
from .ears import TURN_UP
from .helpsheet import buttons_of
from .rows import Row, Rows
from .sounds import LOW_CUTS, MIX, OFF, SIDES, STRIP, WAY, decibels, level_at, on_meter, share

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "backspace": "close", "mouse right": "close", "pad menu": "leave", "f3": "leave",
    "pad l1": "page back", "page up": "page back", "mouse back": "page back", "pad r1": "page on", "page down": "page on", "mouse forward": "page on",
    "pad x": "follow", "p": "follow", "pad r2": "on", "l": "on", "pad y": "on", "m": "on", "pad l2": "solo", "s": "solo",
    "pad l3": "mend", "e": "mend", "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "pad home": "help", "pad r3": "default", "home": "default", "mouse": "touch",
}
SIDE_NAMES = {"both": "Stereo", "mixed": "Mono", "left": "Only left", "right": "Only right", "swapped": "Swapped"}
SWITCHES = {"speaker": "Speakers", "solo": "Solo"}       # what stands on them. An output, and a microphone that only listens, are on or off
LIT = {"speaker": AMBER, "on": AMBER, "solo": WHITE}
MOODS = {"good": GREEN, "bad": AMBER, "": SOFT}
STEPS = {"middle_at": 100, "pan": 5, "even": 5, "gate": 2, "late": 5}       # how far one press goes, if not by 1
REACT = 25, 400             # the ends of the sensitivity in %. Half and twice as much are equally far from the middle
NEAR, NEAR_ZERO = 0.015, 1.5            # how near to its default a fader stays there in the hand: as a part of its way, and in dB
SWITCH_AT, SWITCH_WIDE = 330, 92        # where the switches of a row begin, and from one to the next
CHOSEN = 4                  # width of the line around the chosen row
VIEWS = {"": "Sound", "follow": "The show follows", "phones": "Phones, with Bluetooth", "together": "Show and sound together", "away": "Not connected now"}       # the pages that are not about one input or output
SCAN = 3.0                  # seconds that a search is given
SURE = 3.0                  # seconds to press again
CLIP = 3.0                  # seconds that a meter stays red after something was too loud
FALL = 1.6                  # how fast a meter falls, as a part of its width in a second
NOTHING = "Nothing that gives sound is connected. Plug in a recorder, an audio interface or a webcam."
ABOUT = {
    "follow": "Left, right: another one. Press to see all of them, with how loud they are.", "auto": "The best input that has music.", MIX: "All that is played, as loud as each of them is at the speakers.",
    "one": "As it comes in, whatever its fader does.", "usual": "The sound comes out where that of all other apps does.",
    "sensitivity": "How much the show reacts to the sound. How loud the music is played does not matter.",
    "phones": "The studio works like a Bluetooth speaker: play music on the phone, and the show follows it.",
    "together": "For a show that jumps exactly when you hear the beat.",
    "scan": "New devices appear by themselves. This also tries those again that have not worked.",
    "played": "Left, right: how loud it is at the speakers. Press for details.", "silent": "Switch on Speakers to hear it there. Press for details.", "silent plain": "Press to hear it at the speakers.", "unheard": "All outputs are off, so nobody hears it.",
    "room": "It listens to the room for the show. Press for details.", "room plain": "Press to switch it on. It listens to the room for the show.", "failed": "It does not work now. It is tried again by itself.", "nothing": "Nothing is played now. Press to test it.",
    "inside": "Other apps play this. It comes out of the speakers already, and the show can follow it.", "output": "Left, right: how loud it is. Press for details.", "off": "Switch it on to hear something there. Press to test it.",
    "master": "How loud all outputs are together.", "away": "What was here before. How they are set waits for them.", "gone": "Press twice to forget it, with everything that was set for it.",
    "stranger": "A computer that can send its sound, and that nobody has let in yet. Press to do that.",
    "level": "How loud it is at the speakers.", "speaker": "Whether you hear it at the speakers.", "on": "It listens to the room. When it is off, it hears nothing.",
    "solo": "Only this one at the speakers, until you switch it off again.", "leads": "It moves the show as it comes in, whatever its fader does.",
    "gain": "Before everything else. Raise it for a soft microphone until the meter is mostly green.", "low_cut": "Takes away rumble and hum. 80 to 120 Hz for voices.",
    "bass": "Below 200 Hz.", "middle": "Around the frequency in the next row.", "middle_at": "Which tones the row above makes louder or softer.", "treble": "Above 4 kHz.",
    "side": "Mono is right for one single speaker or microphone.", "pan": "More to the left or to the right.", "voice": "The others get softer while it speaks.",
    "room voice": "The music gets softer while somebody speaks. Keep the microphone away from the speakers, or it howls.",
    "even": "Loud parts get softer, and soft parts louder.", "gate": "Silent below this level, so that the noise of a room does not move the show.",
    "defaults": "All of this as in the beginning. It stays as loud as it is.", "power": "Whether sound comes out here.", "volume": "How loud this output is.", "late": "Later than the others, for speakers that are heard too early.", "test": "Two short notes at this output.",
    "pair": "Then open the Bluetooth settings of the phone and choose Motion Studio.", "phone": "Press twice to forget this phone. It has to be connected anew after that.",
    "clicks": "One click a second at all outputs. The show below should jump exactly when you hear one.", "offset": "If the show comes too late, move this to the right.",
}
LABELS = {
    "level": "Level", "gain": "Gain", "low_cut": "Low cut", "bass": "Bass", "middle": "Middle", "middle_at": "Middle frequency", "treble": "Treble", "side": "Sides", "pan": "Balance",
    "voice": "A voice", "even": "Even out", "gate": "Gate", "speaker": "Speakers", "solo": "Solo", "late": "Later", "on": "On",
}


def _hertz(value):
    return f"{value / 1000:g} kHz" if value >= 1000 else f"{value} Hz"


SAYS = {
    "low_cut": lambda value: _hertz(value) if value else "Off", "middle_at": _hertz, "pan": lambda value: f"{abs(value)} % {'left' if value < 0 else 'right'}" if value else "Center",
    "even": lambda value: f"{value} %", "gate": lambda value: "Off" if value <= STRIP["gate"].low else f"{value} dB", "late": lambda value: f"{value} ms", "side": SIDE_NAMES.get,
}


def _reaction(value):
    """Where the fader of the sensitivity is, from 0 to 1."""
    low, high = REACT
    return math.log(value / low) / math.log(high / low)


def _under(row, y):
    """Where the meter of a row begins: below its fader, and in the middle if it has none."""
    return y + 8 if row.share is not None else y - 5


class SoundDesk(Rows):
    """A part of the desk: it is asked while ``desk.open`` is "sound"."""

    wide, first, step, most, fader, track = 1164, 116, 50, 11, 716, 330
    grip = 30                   # beside a knob, a finger goes through the rows and changes nothing by accident: how loud it is matters too much for that

    def __init__(self, desk):
        super().__init__(desk)
        self.left, self.open = (W - self.wide) / 2, ""      # ``open``: the id of an input or output, "phones", "together", or nothing for the mixer
        self._made, self._known = None, ()                  # the rows, and what they were made of
        self._trouble, self._states = None, {}              # why nothing can be heard, and how each input and output is, as (state, mood), by its id
        self._scan, self._before, self._sure = 0.0, set(), ("", 0.0)
        self._lights, self._clips = {}, {}                  # where each meter is, and [how often it was too loud, until when that is shown]
        self._drawn, self._clicks = 0.0, False              # ``_clicks``: this page has begun them

    @property
    def ears(self):
        return self.desk.lights.ears

    @property
    def sounds(self):
        return self.studio.sounds

    def _place(self):
        return self.open

    def begin(self):
        """Somebody has opened the page."""
        self.open, self._first = "", 0
        self.chosen = {"": next((one["id"] for one in self.ears.channels()), "")}
        self.ears.look()

    def back(self):
        """One page back. False if there is none, and the menu closes."""
        was, self.open, self._first = self.open, "", 0
        return bool(was)

    def _enter(self, page):
        self.open, self._first = page, 0

    # -- the rows of each page -------------------------------------------------------------------------
    @property
    def rows(self):
        """All rows of the open page. They are only made again after a change."""
        studio, now = self.studio, monotonic()
        made = self.open, self.ears.seal(), studio.show_sensitivity, studio.sync_offset, self._scan > now, self._sure[1] > now
        if made != self._made:
            channels, outputs = ({one["id"]: one for one in what()} for what in (self.ears.channels, self.ears.outputs))
            self._trouble, self._known = self.ears.trouble(), ()
            self._states = {number: (one["state"], one["mood"]) for number, one in (*channels.items(), *outputs.items())}
            if self.sounds.master <= OFF:
                self._states["master"] = "Level is off", "bad"
            pages = {"follow": self._choices, "phones": self._phones, "together": self._together, "away": self._away}
            if self.open == "away" and not self.ears.away() or self.open == "follow" and not self.ears.choices():
                self.open = ""
            if self.open in channels:
                self._known = tuple(self._strip(channels[self.open]))
            elif self.open in outputs:
                self._known = tuple(self._way(outputs[self.open]))
            elif self.open in pages:
                self._known = tuple(pages[self.open]())
            else:       # also if somebody has just unplugged what was open
                self.open = ""
                self._known = tuple(self._mixer([*channels.values()], [*outputs.values()]))
            self._made = (self.open, *made[1:])
        return self._known

    def _mixer(self, channels, outputs):
        """Everything in one view."""
        studio, sounds, ears = self.studio, self.sounds, self.ears
        now = next((one for one in ears.choices() if one["on"]), None)
        if ears.choices():
            yield Row("follow", "The show follows", self._called(now) if now else "Nothing", ABOUT["follow"], lambda: self._enter("follow"), ears.turn, default=lambda: ears.follow(""), mood="good" if now and now["there"] else "bad")
        yield self._number("sensitivity", "Sensitivity", studio.show_sensitivity, range(REACT[0], REACT[1] + 1, REACT[0]), f"{studio.show_sensitivity} %", lambda value: studio.apply({"show_sensitivity": value}), 100, _reaction)
        yield Row("", "What comes in")
        if not any(one["kind"] != "inside" for one in channels):
            yield Row("", NOTHING)
        for one in channels:
            about = "inside" if one["kind"] == "inside" else "failed" if one["failed"] else "played" if one["fader"] else "unheard" if one["button"] == "speaker" and one["on"] else ("room" if one["button"] == "on" else "silent") + " plain" * (not one["details"])
            yield self._device(one, about, lambda value, one=one: sounds.set(one["id"], level=value), lambda one=one: ears.play(one["id"], not one["on"]))
        for sound in list(ears.found):
            if sound.kind == "computer" and sound.id not in studio.computers:
                yield Row(f"new {sound.id}", sound.name, "New", ABOUT["stranger"], lambda sound=sound: (studio.know(sound.id, sound.name), ears.look()))
        if outputs:
            usual, as_usual = ears.usual
            home = ", as set in Pi Home" if as_usual and any(speaker.usual for speaker in ears.speakers) else ""
            yield Row("", f"Where it comes out{home}" + (f". {ears.silence}" if ears.silence else ""))
            for one in outputs:
                yield self._device(one, "failed" if one["failed"] else "output" if one["fader"] else "nothing" if one["on"] else "off", lambda value, one=one: sounds.set_way(one["id"], level=value), lambda one=one: self._switch(one))
            if ears.shows_master or self._pulled == "master" or self._turned and self._turned[0] == "master":       # not while somebody holds it
                yield self._level("master", "All outputs", "master", sounds.master, sounds.set_master)._replace(meter=True, value=self._states.get("master", ("", ""))[0], mood="bad")
            if not as_usual:
                yield Row("usual", f"Back to {usual}", "", ABOUT["usual"], lambda: (sounds.as_usual(ears.speakers), self.focus(outputs[0]["id"])))
        yield Row("", "More")
        yield Row("phones", VIEWS["phones"], self._connected(), ABOUT["phones"], lambda: self._enter("phones"))
        if outputs:
            yield Row("together", VIEWS["together"], f"{studio.sync_offset:+} ms" if studio.sync_offset else "", ABOUT["together"], lambda: self._enter("together"))
        if away := ears.away():
            yield Row("away", VIEWS["away"], ", ".join(name for _, name in away), ABOUT["away"], lambda: self._enter("away"))
        yield Row("scan", "Search again", "Searching..." if self._scan > monotonic() else "", ABOUT["scan"], self.scan)

    def _device(self, one, about, write, flip):
        """The row of an input or an output: what is not of any use for it now is not there."""
        button, switches = one.get("button", "on"), []
        row = self._level(one["id"], one["name"], about, one["level"], write) if one["fader"] else Row(one["id"], one["name"], "", ABOUT[about])
        if button:
            switches.append((button, one["on"], flip))
        if one.get("solos"):
            switches.append(("solo", one["solo"], lambda: self.sounds.set(one["id"], solo=not one["solo"])))
        says = one["state"] if one["mood"] else ". ".join(filter(None, (one["about"], one["state"])))
        deeper = one["details"] or "button" not in one          # an output has its test. Without any page, a press does what the button does
        return row._replace(value=says, press=(lambda: self._enter(one["id"])) if deeper else flip if button and not one["on"] else None, switches=tuple(switches), meter=one["fader"] or button != "on" or "button" in one and one["on"], mood=one["mood"])

    @staticmethod
    def _called(one):
        return one["name"] if one["there"] else f"{one['name']}, not connected"

    def _choices(self):
        """All that the show can follow, with how loud it is there now."""
        for one in self.ears.choices():
            number = one["id"] or "auto"
            yield Row(number, self._called(one), "On" if one["on"] else "", ABOUT.get(number, ABOUT["one"]), (lambda one=one: self.ears.follow(one["id"])) if number != "+" else None, lit=True if one["on"] else None, meter=number not in ("auto", "+", MIX))

    def _away(self):
        """What is not connected now, and can be forgotten."""
        for number, name in self.ears.away():
            yield Row(number, name, "Press again to forget" if self._sure[0] == number and self._sure[1] > monotonic() else "", ABOUT["gone"], lambda number=number: self._surely(number) and self.sounds.forget(number))

    def _connected(self):
        """The phones that are there, in short."""
        phones = self.ears.phones()
        there = [name if plays else f"{name} (no music)" for _, name, on, plays in phones if on]
        return ", ".join(there) or ("None connected" if phones else "None")

    def _strip(self, one):
        """Everything about one input."""
        ears, number, button = self.ears, one["id"], one["button"]
        follows = self.sounds.chosen == [number]
        if button:
            yield Row(button, LABELS[button], "Yes" if one["on"] else "No", ABOUT[button], lambda: ears.play(number, not one["on"]), lambda _by: ears.play(number, not one["on"]), lit=one["on"])
        if one["fader"]:
            yield self._setting(one, "level", STRIP["level"], self.sounds.set, "level")
        if one["solos"]:
            yield self._setting(one, "solo", STRIP["solo"], self.sounds.set)
        if ears.choices():
            yield Row("leads", "The show follows this", "Yes" if follows else "No", ABOUT["leads"], lambda: self._follow(number), lambda _by: self._follow(number), lit=follows)
        for name in one["details"]:
            yield self._setting(one, name, STRIP[name], ears.set, "room voice" if name == "voice" and one["kind"] == "camera" else "")
        if one["changed"]:
            yield Row("defaults", "Back to defaults", "", ABOUT["defaults"], lambda: (ears.restore(number), self.studio.set_toast("As in the beginning, and as loud as before")))

    def _way(self, one):
        """Everything about one output."""
        yield Row("on", "On", "Yes" if one["on"] else "No", ABOUT["power"], lambda: self._switch(one), lambda _by: self._switch(one), lit=one["on"])
        for name in ("level",) * one["fader"] + tuple(one["details"]):
            yield self._setting(one, name, WAY[name], self.sounds.set_way, "volume" if name == "level" else "")
        yield Row("test", "Play a test sound", "", ABOUT["test"], lambda: self._test(one["id"]))

    def _phones(self):
        if self.ears.no_phones:
            yield Row("none", self.ears.no_phones, "", ABOUT["phones"])
            return
        left = self.ears.bluetooth.visible
        yield Row("pair", "Stop waiting" if left else "Connect a phone", f"{left} s left" if left else "", ABOUT["pair"], lambda: self._pair(not left))
        for address, name, on, plays in self.ears.phones():
            sure = self._sure[0] == address and self._sure[1] > monotonic()
            state = "Press again to forget" if sure else f"Connected. {TURN_UP}" if f"phone:{address}" in self.ears.turned_down else "Connected" if plays else "Connected, but it sends no music" if on else "Not connected"
            yield Row(address, name, state, ABOUT["phone"], lambda address=address, name=name: self._forget(address, name))

    def _together(self):
        studio, ears = self.studio, self.ears
        yield Row("clicks", "One click a second", "On" if ears.clicking else "Off", ABOUT["clicks"], lambda: self._click(not ears.clicking), lit=ears.clicking)
        yield self._number("offset", "Show ahead of the sound", studio.sync_offset, range(-500, 501, 10), f"{studio.sync_offset:+} ms" if studio.sync_offset else "0 ms", lambda value: studio.apply({"sync_offset": value}), 0)

    # -- kinds of rows ----------------------------------------------------------------------------------
    @staticmethod
    def _level(key, label, about, value, write):
        """A row with a fader for a level."""
        return Row(key, label, decibels(value), ABOUT[about], None, lambda by: write(min(10, max(OFF, round(value) + by))), lambda to: write(level_at(to, NEAR_ZERO)), share(value), None, lambda: write(0), (), share(0))

    @staticmethod
    def _number(key, label, value, stops, said, write, first, place=None):
        """A row with a fader for any other number. ``stops``: all that it can be. They are equally far from each other, or where ``place`` says."""
        stops = tuple(stops)
        places = np.array([place(stop) for stop in stops]) if place else np.linspace(0, 1, len(stops))
        mark, at = (float(np.interp(one, stops, places)) for one in (first, value))

        def to(there):
            write(first if abs(there - mark) < NEAR else stops[int(np.abs(places - there).argmin())])

        def change(by):
            further = [stop for stop in stops if (stop - value) * by > 0]
            write(further[0 if by > 0 else -1] if further else value)
        return Row(key, label, said, ABOUT[key], None, change, to, at, None, lambda: write(first), mark=mark)

    def _setting(self, one, name, setting, send, about=""):
        """A row for one of the settings of an input or an output."""
        value, label = one[name], "A voice through the speakers" if about == "room voice" else LABELS[name]
        about = about or name

        def write(value):
            send(one["id"], **{name: value})
        if isinstance(setting.default, bool):
            return Row(name, label, "Yes" if value else "No", ABOUT[about], lambda: write(not value), lambda _by: write(not value), lit=bool(value), default=lambda: write(setting.default))
        if name == "side":
            def turn(by):
                write(beside(setting.options, value, by, around=True))
            return Row(name, label, SIDE_NAMES[value], ABOUT[about], lambda: turn(1), turn, default=lambda: write(SIDES[0]))
        if name == "level":
            return self._level(name, label, about, value, write)
        return self._number(name, label, value, LOW_CUTS if name == "low_cut" else range(setting.low, setting.high + 1, STEPS.get(name, 1)), SAYS.get(name, decibels)(value), write, setting.default)

    # -- what can be done ----------------------------------------------------------------------
    @property
    def _which(self):
        """The input or output that somebody is at: the one of the page, or that of the chosen row."""
        return self.open if self.open not in VIEWS else self.row.key

    def _follow(self, number):
        """The show follows this one, or the best again."""
        self.ears.follow("" if self.sounds.chosen == [number] else number)

    def _switch(self, one):
        self.sounds.switch(one["id"], not one["on"], self.ears.speakers)

    def scan(self):
        """Ask all devices again, also those that have not worked."""
        if self._scan < monotonic():
            self._before, self._scan = {sound.id for sound in self.ears.found}, monotonic() + SCAN
            self.ears.look(again=True)

    def _pair(self, on):
        def told(worked):
            if on:
                self.studio.set_toast("Open the Bluetooth settings of the phone and choose Motion Studio" if worked else "Bluetooth does not answer", "good" if worked else "bad", 6.0)
        self.desk.later(lambda: self.ears.bluetooth.show(on), told)

    def _surely(self, what):
        """Whether somebody has asked for this twice."""
        sure = self._sure[0] == what and self._sure[1] > monotonic()
        self._sure = ("", 0.0) if sure else (what, monotonic() + SURE)
        return sure

    def _forget(self, address, name):
        if not self._surely(address):
            return

        def told(worked):
            self.studio.set_toast(f"{name} is forgotten" if worked else "That did not work", "info" if worked else "bad")
        self.desk.later(lambda: self.ears.forget(address), told)

    def _click(self, on):
        self._clicks = on
        self.ears.click(on)

    def rest(self):
        """In each frame: nobody needs the clicks any more who has left the page about them."""
        if self._clicks and (self.desk.open != "sound" or self.open != "together"):
            self._click(False)

    def _test(self, device):
        name = next((speaker.name for speaker in self.ears.speakers if speaker.id == device), "")
        self.studio.set_toast(f"Two notes play at {name}")
        self.desk.later(lambda: self.ears.test(device), lambda worked: None if worked else self.studio.set_toast("This output is busy, or nothing is connected to it", "bad", 4.0))

    def press(self, what):
        row = self.row
        if what in ("up", "down"):
            self._go(1 if what == "down" else -1)
        elif what in ("left", "right") and row.change:
            row.change(1 if what == "right" else -1)
        elif what == "ok" and row.press:
            row.press()
        elif what == "default":
            self._default(row)
        elif what in ("page back", "page on"):
            self._other(1 if what == "page on" else -1)
        elif what == "leave":
            self.desk.open = ""
        elif what == "mend":
            self.ears.mend()
        elif what == "follow":
            if any(one["id"] == self._which for one in self.ears.choices()):
                self._follow(self._which)
        elif what in ("on", "solo"):
            names = ("speaker", "on") if what == "on" else ("solo",)
            act = next((act for name, _, act in row.switches if name in names), None) or next((one.press for one in self.rows if self.open not in VIEWS and one.key in names), None)      # on the page of one of them, it is a row
            if act:
                act()

    def _default(self, row):
        if row.key in ("follow", "master") or row.switches and row.default:      # the value of the others is what kind of device it is
            row.default()
            self.studio.set_toast("The show follows the best input" if row.key == "follow" else f"{row.label}: 0 dB")
        else:
            super()._default(row)

    def _other(self, by):
        """The page of the next input or output. At the mixer itself, the show reacts more or less."""
        if self.open not in VIEWS:
            self._enter(beside(self._pages(), self.open, by, around=True))
        else:
            self.desk.do("wilder" if by > 0 else "calmer")

    def _pages(self):
        """The inputs and outputs that have a page now, and the one that is open."""
        return [one["id"] for one in (*self.ears.channels(), *self.ears.outputs()) if one["details"] or "button" not in one or one["id"] == self.open]

    def roll(self, wheel):
        if self.row.change and self.row.share is not None:
            self.row.change(1 if wheel > 0 else -1)
        else:
            self._go(-1 if wheel > 0 else 1)

    @property
    def trouble(self):
        """Why nothing can be heard, on the pages that say so."""
        return self._trouble if self.open in VIEWS else None

    def beside(self, x, y):
        """Whether a finger closes the page here: below the rows and at their sides, but not at the title, a heading or the bar that shows where one is."""
        top, high = self.first - self.step / 2, len(self._seen()) * self.step
        return y > top and not (self.left < x < self.left + self.wide + 24 and y < top + high)

    def touch(self, x, y):
        """Also a switch in a row, and what ends a silence."""
        row, at = self._hit(x, y), (x - self.left - SWITCH_AT) / SWITCH_WIDE
        if self.trouble and x > self.left + self.fader and y < self.first - self.step / 2:
            self._pulled = ""
            self.ears.mend()
        elif row and 0 <= at < len(row.switches) and row.switches[int(at)][2]:
            self._pulled = ""
            self.focus(row.key)
            row.switches[int(at)][2]()
        else:
            super().touch(x, y)

    # -- how it looks ---------------------------------------------------------------------------------
    def _title(self):
        return VIEWS[self.open] if self.open in VIEWS else next((one["name"] for one in (*self.ears.channels(), *self.ears.outputs()) if one["id"] == self.open), "Sound")

    def _does(self):
        """[(button, what it does)] for the buttons that do something with the chosen row, and only for some."""
        deep = bool(self.open)
        there = {name for name, *_ in self.row.switches} or {one.key for one in self.rows if deep and self.open not in VIEWS}       # in its row, or on its page
        found = ("x", "the show follows this", any(one["id"] == self._which for one in self.ears.choices())), ("r2", "speakers", "speaker" in there), ("r2", "on, off", "on" in there), ("l2", "solo", "solo" in there)
        return [(key, what) for key, what, wanted in found if wanted]

    def useful(self):
        """{button: a word or two} for a phone that shows this picture."""
        words = {"the show follows this": "Follow this", "speakers": "Speakers", "on, off": "On, off", "solo": "Solo"}
        found = {"a": "OK", "b": "Back" if self.open else "Close"} | {{"x": "x", "r2": "rt", "l2": "lt"}[key]: words[what] for key, what in self._does()}
        if self.open in VIEWS:
            found |= {"lb": "Calmer", "rb": "Wilder"}
        elif len(self._pages()) > 1:
            found |= {"lb": "One before", "rb": "Next one"}
        return found

    def _hints(self):
        """What the buttons do with the chosen row, for what somebody works with."""
        inputs, row, deep = self.desk.inputs, self.row, bool(self.open)
        leave = "back" if deep else "close"
        if inputs.touched:
            return f"{'Swipe up, down: more rows     ' if len(self.rows) > self.most else ''}Tap this line: {leave}"
        names, level = buttons_of(inputs.playstation), bool(row.to) and (row.meter or row.key == "level")
        ways = [(names[key] if inputs.by_pad else {"x": "P", "r2": "L", "l2": "S"}[key], what) for key, what in self._does()]
        first = "0 dB" if level else "automatic" if row.key == "follow" else "default"
        if row.change and not row.to and row.lit is None:
            ways.append(("Left, right", "another one"))
        if inputs.by_pad and row.to:
            ways.append(("Right stick", f"{'level' if level else 'change'}, press it: {first}"))
        elif row.default:
            ways.append(("Press right stick" if inputs.by_pad else "Home", first))
        if self.open in VIEWS or len(self._pages()) > 1:
            ways.append((f"{names['l1']}, {names['r1']}" if inputs.by_pad else "Page up, down", "sensitivity" if self.open in VIEWS else "the next one"))
        ways.append((names["b"] if inputs.by_pad else "Esc", leave))
        return "     ".join(f"{key}: {what}" for key, what in ways)

    def _head(self):
        """The lines above the meter, and whether they are a warning."""
        if self.open not in VIEWS:
            state, mood = self._states.get(self.open, ("", ""))
            return (state or "Its level now",), mood == "bad"
        if self.ears.quiet:
            return (f"{self.ears.quiet}.", self.ears.advice), True
        says, warns = self.ears.moves()
        return (says,), warns

    def _look(self, row):
        """A row without what it does, in the words for what somebody works with."""
        told = self.desk.inputs.told
        return row._replace(label=row.label if row.key else told(row.label), value=told(row.value), about="", press=None, change=bool(row.change), to=None, default=None, switches=tuple(switch[:2] for switch in row.switches))

    def draw(self, alpha):
        ears, inputs, now = self.ears, self.desk.inputs, monotonic()
        if self._scan and now > self._scan:
            fresh = [sound.name for sound in ears.found if sound.id not in self._before]
            self._scan = 0.0
            self.studio.set_toast(f"Found: {', '.join(fresh)}" if fresh else f"{len(ears.found)} found, nothing new" if ears.found else "Nothing found", "good" if fresh else "info", 3.0)
        level, loud = ears.loudness.level if ears.source else 0.0, ears.loud()
        seen, row = self._seen(), self.row
        shown = tuple((self._look(one), y) for one, y in seen)
        trouble = self.trouble and (self.trouble.text, f"{inputs.say('Press left stick', 'E, or a click here', 'Tap here')}: {self.trouble.end}")
        text, color, until = self.studio.toast
        note = (text, color) if text and until > now else (inputs.told(row.about), None)
        page = 1.0, self._title(), *self._head(), trouble, shown, row.key, note, self._part(seen), self._hints(), inputs.touched, self.open == "together"
        self.gfx.keep("sound", page, lambda: self._paint(*page), alpha)
        self._draw_meters(seen, level, loud, now, alpha)

    def _draw_meters(self, seen, level, loud, now, alpha):
        """They move all the time, so they are no part of the page. What nobody can hear is gray."""
        gfx, begin = self.gfx, self.left + self.fader
        fall, self._drawn = min(1.0, now - self._drawn) * FALL, now
        if self.open in VIEWS and not self.trouble:
            gfx.rect(begin, 75, self.track * level, 10, GREEN, alpha)
        places = [(row.key, _under(row, y)) for row, y in seen if row.meter] if self.open in VIEWS else [(self.open, 75)]
        for key, y in places:
            left, right, clips = loud.get(key, (0.0, 0.0, 0))
            known = self._clips.setdefault(key, [clips, 0.0])
            if clips > known[0]:
                known[1] = now + CLIP
            known[0] = clips
            for side, peak in enumerate((left, right)):
                at = self._lights[key, side] = max(on_meter(peak), self._lights.get((key, side), 0.0) - fall)
                if at > 0:
                    color = RED if known[1] > now else SOFT if self._states.get(key, ("", ""))[1] == "bad" else AMBER if at > 0.8 else GREEN
                    gfx.rect(begin, y + side * 6, self.track * at, 4, color, alpha)

    def _paint(self, alpha, title, says, warns, trouble, rows, chosen, note, place, hints, finger, free):
        gfx, begin, edge = self.gfx, self.left, self.left + self.wide
        if free:        # the picture is what somebody has to look at here
            high = self.first + len(rows) * self.step - self.step / 2 + 12
            gfx.rect(0, 0, W, high, BLACK, 0.92 * alpha)
            gfx.rect(0, H - 80, W, 80, BLACK, 0.92 * alpha)
        else:
            gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(title, begin, 54, 38, WHITE, align=0.0, alpha=alpha, fit=self.fader - 20)
        if trouble:
            self._paint_trouble(*trouble, alpha)
        else:
            for number, line in enumerate(says):
                gfx.text(line, begin + self.fader, (46 if len(says) == 1 else 32) + number * 25, 22, AMBER if warns else SOFT, align=0.0, alpha=alpha, fit=self.wide - self.fader)
            gfx.rect(begin + self.fader, 75, self.track, 10, KEY, alpha)
        for row, y in rows:
            if row.key:
                self._paint_row(row, y, row.key == chosen, alpha)
            else:
                gfx.text(row.label, begin, y + 6, 22, SOFT, align=0.0, alpha=alpha, fit=self.wide)
        if place:
            top, high = rows[0][-1] - self.step / 2 + 3, len(rows) * self.step - 6
            for start, end, color in (0, 1, KEY), (*place, SOFT):
                gfx.rect(edge + 8, top + start * high, 5, (end - start) * high, color, alpha)
        about, color = note
        if color:
            gfx.rect(begin, H - 69, 6, 26, color, alpha)
        gfx.text(about, begin + (18 if color else 0), H - 56, 22, WHITE, align=0.0, alpha=alpha, fit=self.wide - 18)
        gfx.text(hints, begin, H - 26, 19, SOFT, align=0.0, alpha=alpha, fit=self.wide)

    def _paint_trouble(self, text, way, alpha):
        """Why nothing can be heard, and what ends that. It takes the place of the level, which would only be at rest."""
        gfx, x, wide = self.gfx, self.left + self.fader, self.wide - self.fader
        gfx.plate(x + wide / 2, 54, wide, 66, AMBER, alpha, 6)
        gfx.text(text, x + 14, 41, 25, BLACK, align=0.0, alpha=alpha, fit=wide - 28)
        gfx.text(way, x + 14, 69, 21, BLACK, align=0.0, alpha=alpha, fit=wide - 28)

    def _paint_row(self, row, y, here, alpha):
        """One row. The chosen one has a line around it and a bar at its left, so that the colors in it stay what they are."""
        gfx, left, wide, high = self.gfx, self.left + 20, self.wide, self.step - 5
        if here:
            gfx.plate(self.left + wide / 2, y, wide, high, AMBER, alpha, 6)
        inset, bar = (CHOSEN, 12) if here else (0, 0)
        gfx.plate(self.left + (wide + bar - inset) / 2, y, wide - bar - inset, high - 2 * inset, KEY, alpha, 4 if here else 6)
        ink, right, two = SOFT if row.idle else WHITE, self.left + self.fader, row.meter and row.lit is None or bool(row.switches)
        room = (SWITCH_AT if two or row.lit is not None else self.fader) - 30
        if two and row.value:
            gfx.text(row.label, left, y - 9, 21, ink, align=0.0, alpha=alpha, fit=room)
            gfx.text(row.value, left, y + 9, 17, MOODS[row.mood], align=0.0, alpha=alpha, fit=room)
        else:
            gfx.text(row.label, left, y, 22 if two else 23, ink, align=0.0, alpha=alpha * (0.6 if row.idle else 1.0), fit=room)
        for number, (name, on) in enumerate(row.switches):
            self._paint_switch(SWITCHES.get(name, "On" if on else "Off"), on, LIT[name], number, y, alpha)
        if row.lit is not None:
            self._paint_switch(row.value, row.lit, LIT.get(row.key, GREEN), 0, y, alpha)
        if row.meter:
            gfx.rect(right, _under(row, y), self.track, 10, BLACK, alpha)
        if row.share is not None:
            self._paint_fader(right, y - 7 if row.meter else y, row.share, row.mark, alpha)
        if row.share is None and row.change and row.lit is None:
            gfx.text(row.value, right + self.track / 2, y, 22, MOODS[row.mood] if row.mood else WHITE, alpha=alpha, fit=self.track - 60)
            for sign, x in ("<", 16), (">", self.track - 16):
                gfx.text(sign, right + x, y, 22, SOFT, alpha=alpha)
            return
        said = "" if two and row.share is None or row.lit is not None and not row.note else row.note if row.lit is not None else decibels(level_at(row.share)) if two else row.value
        if said:
            gfx.text(said, self.left + wide - 14, y, 22, WHITE if two else SOFT, align=1.0, alpha=alpha, fit=wide - self.fader - (self.track + 18 if row.share is not None else 14))

    def _paint_switch(self, text, on, color, number, y, alpha):
        """A plate that is full of its color when it is on, and black when it is not."""
        middle = self.left + SWITCH_AT + number * SWITCH_WIDE + SWITCH_WIDE / 2 - 3
        self.gfx.plate(middle, y, SWITCH_WIDE - 6, self.step - 16, color if on else BLACK, alpha, 5)
        self.gfx.text(text, middle, y, 20, BLACK if on else SOFT, alpha=alpha, fit=SWITCH_WIDE - 14)

    def _paint_fader(self, x, y, at, mark, alpha):
        """The way of a fader, a mark for its default, and its knob."""
        gfx = self.gfx
        gfx.rect(x, y - 3, self.track, 6, BLACK, alpha)
        if mark and mark < 1:
            gfx.rect(x + self.track * mark - 1, y - 10, 2, 20, SOFT, 0.6 * alpha)
        gfx.plate(x + self.track * at, y, 16, 22, WHITE, alpha, 4)
