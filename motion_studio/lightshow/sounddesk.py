"""The sound mixer at the projection itself, for a controller, a keyboard, the mouse or a finger.

Each input and each output is a row with its fader, its meter, and what can be switched. One page leads to the next: the
mixer, and everything about one of them.
"""

import math
from time import monotonic

import numpy as np

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, GREEN, KEY, RED, SOFT, WHITE
from ..settings import beside
from .helpsheet import buttons_of
from .rows import Row, Rows
from .sounds import LOW_CUTS, OFF, SIDES, STRIP, WAY, decibels, level_at, on_meter, share

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "backspace": "close", "mouse right": "close", "pad menu": "leave", "f3": "leave",
    "pad l1": "page back", "page up": "page back", "mouse back": "page back", "pad r1": "page on", "page down": "page on", "mouse forward": "page on",
    "pad x": "picture", "p": "picture", "pad y": "mute", "m": "mute", "pad l2": "solo", "s": "solo", "pad r2": "speaker", "l": "speaker",
    "pad l3": "mend", "e": "mend", "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "pad home": "help", "pad r3": "default", "home": "default", "mouse": "touch",
}
KINDS = {"computer": "Network", "phone": "Bluetooth", "line": "Cable", "camera": "Webcam microphone", "inside": "On this Raspberry Pi"}
SIDE_NAMES = {"both": "Stereo", "mixed": "Mono", "left": "Only left", "right": "Only right", "swapped": "Swapped"}
SWITCHES = {"picture": "Picture", "speaker": "Speakers", "mute": "Mute", "solo": "Solo", "on": "On"}
LIT = {"picture": GREEN, "speaker": AMBER, "mute": RED, "solo": WHITE, "on": AMBER}
STEPS = {"middle_at": 100, "pan": 5, "even": 5, "gate": 2, "late": 5}       # how far one press goes, if not by 1
REACT = 25, 400             # the ends of the sensitivity in %. Half and twice as much are equally far from the middle
NEAR, NEAR_ZERO = 0.015, 1.5            # how near to its default a fader stays there in the hand: as a part of its way, and in dB
SWITCH_AT, SWITCH_WIDE = 330, 92        # where the switches of a row begin, and from one to the next
CHOSEN = 4                  # width of the line around the chosen row
VIEWS = "", "phones", "together"        # the pages that are not about one input or output
SCAN = 3.0                  # seconds that a search is given
QUIET = 4.0                 # seconds without sound until somebody should know
SURE = 3.0                  # seconds to press again
CLIP = 3.0                  # seconds that a meter stays red after something was too loud
FALL = 1.6                  # how fast a meter falls, as a part of its width in a second
NOTHING = "Nothing that gives sound is connected. Plug in a recorder, an audio interface or a webcam."
SILENT, FAINT = (f"It is connected, but {how}. Is the music on, and the level up?" for how in ("silent", "very quiet"))
ABOUT = {
    "auto": "The best input that has music moves the picture. To choose others, press Picture at them.",
    "usual": "The sound comes out where that of all other apps does.", "usual idle": "The sound already comes out where that of all other apps does.",
    "sensitivity": "How much the picture reacts to the sound. How loud the music is played does not matter.",
    "phones": "The studio works like a Bluetooth speaker: play music on the phone, and it moves the picture.",
    "together": "For a picture that jumps exactly when you hear the beat.",
    "scan": "New devices appear by themselves. This also tries those again that have not worked.",
    "input": "Left, right: the level. Press for tone, sides, voice and more.", "inside": "It comes out of the speakers already, so here it only moves the picture. Press for tone and more.", "output": "Left, right: the volume. Press for a delay and the sides.",
    "waits": "It is on, and starts as soon as an input with Speakers gives sound. Left, right: the volume.", "master": "The volume of all outputs together.",
    "stranger": "A computer that can send its sound, and that you have not chosen yet. Press to let it in.",
    "level": "How much of it goes to the picture and to the speakers.", "picture": "It moves the picture. Several inputs can do that together.", "speaker": "It comes out of the speakers.",
    "mute": "Silent, for the picture and the speakers.", "solo": "Only this one, until you switch it off again.",
    "gain": "Before everything else. Raise it for a soft microphone until the meter is mostly green.", "low_cut": "Takes away rumble and hum. 80 to 120 Hz for voices.",
    "bass": "Below 200 Hz.", "middle": "Around the frequency in the next row.", "middle_at": "Which tones the row above makes louder or softer.", "treble": "Above 4 kHz.",
    "side": "Mono is right for one single speaker or microphone.", "pan": "More to the left or to the right.", "voice": "A voice: the others get softer while it speaks.",
    "even": "Loud parts get softer, and soft parts louder.", "gate": "Silent below this level, so that the noise of a room does not move the picture.",
    "defaults": "Everything on this page as in the beginning.", "remove": "It is not connected. This takes it from the mixer, with everything that was set for it.",
    "on": "The speakers get their sound here.", "volume": "How loud this output is.", "late": "Later than the others, for speakers that are heard too early.", "test": "Two short notes at this output.",
    "pair": "Then open the Bluetooth settings of the phone and choose Motion Studio.", "phone": "Press twice to forget this phone. It has to be connected anew after that.",
    "clicks": "One click a second at all outputs. The picture below should jump exactly when you hear one.", "offset": "If the picture comes too late, move this to the right.",
}
LABELS = {
    "level": "Level", "gain": "Gain", "low_cut": "Low cut", "bass": "Bass", "middle": "Middle", "middle_at": "Middle frequency", "treble": "Treble", "side": "Sides", "pan": "Balance",
    "voice": "A voice", "even": "Even out", "gate": "Gate", "picture": "Moves the picture", "speaker": "Comes out of the speakers", "mute": "Mute", "solo": "Solo", "late": "Later", "on": "On",
}
STRIP_PAGE = "level", "picture", "speaker", "mute", "solo", "gain", "low_cut", "bass", "middle", "middle_at", "treble", "side", "pan", "voice", "even", "gate"


def _hertz(value):
    return f"{value / 1000:g} kHz" if value >= 1000 else f"{value} Hz"


SAYS = {
    "low_cut": lambda value: _hertz(value) if value else "Off", "middle_at": _hertz, "pan": lambda value: f"{abs(value)} % {'left' if value < 0 else 'right'}" if value else "Center",
    "even": lambda value: f"{value} %", "gate": lambda value: "Off" if value <= STRIP["gate"].low else f"{value} dB", "late": lambda value: f"{value} ms", "side": SIDE_NAMES.get,
}


def _silent(one, alone):
    """Why nobody can hear an input or an output, in short. ``alone``: whether the Solo of an input is on."""
    return "Muted" if one["mute"] else "Silent: Solo is on elsewhere" if alone and not one.get("solo", True) else "Level is off" if one["level"] <= OFF else ""


def _reaction(value):
    """Where the fader of the sensitivity is, from 0 to 1."""
    low, high = REACT
    return math.log(value / low) / math.log(high / low)


class SoundDesk(Rows):
    """A part of the desk: it is asked while ``desk.open`` is "sound"."""

    wide, first, step, most, fader, track = 1164, 116, 50, 11, 716, 330

    def __init__(self, desk):
        super().__init__(desk)
        self.left, self.open = (W - self.wide) / 2, ""      # ``open``: the id of an input or output, "phones", "together", or nothing for the mixer
        self._made, self._known = None, ()                  # the rows, and what they were made of
        self._trouble, self._quiet = None, {}               # why nothing can be heard, and why one of them cannot, by its id
        self._missing = ""                                  # what somebody has chosen for the picture while it is not there
        self._scan, self._before, self._sure = 0.0, set(), ("", 0.0)
        self._heard, self._faint = 0.0, 0.0                 # when the picture has last got something that moves it, and something that a meter shows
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
        self.open, self._first, self._heard = "", 0, monotonic()
        self.chosen = {"": next((one["id"] for one in self.ears.channels() if one["there"]), "")}       # not the first row: a press there gives the picture to another input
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
            alone = any(one["solo"] and one["open"] for one in channels.values())
            self._trouble, self._missing, self._known = self.ears.trouble(), self.ears.missing(), ()
            master = {"mute": False, "level": self.sounds.master}
            self._quiet = {number: why for number, one in (*channels.items(), *outputs.items(), ("master", master)) if (why := _silent(one, alone))}
            if self.open in channels:
                self._known = tuple(self._strip(channels[self.open]))
            elif self.open in outputs:
                self._known = tuple(self._way(outputs[self.open]))
            elif self.open in ("phones", "together"):
                self._known = tuple(self._phones() if self.open == "phones" else self._together())
            else:       # also if somebody has just unplugged what was open
                self.open = ""
                self._known = tuple(self._mixer(channels.values(), outputs.values()))
            self._made = (self.open, *made[1:])
        return self._known

    def _mixer(self, channels, outputs):
        """Everything in one view."""
        studio, sounds, ears = self.studio, self.sounds, self.ears
        yield Row("auto", "Choose by itself", "On" if sounds.auto else "Off", ABOUT["auto"], lambda: self._lead(not sounds.auto), lit=sounds.auto, default=lambda: self._lead(True))
        yield self._number("sensitivity", "Sensitivity", studio.show_sensitivity, range(REACT[0], REACT[1] + 1, REACT[0]), f"{studio.show_sensitivity} %", lambda value: studio.apply({"show_sensitivity": value}), 100, _reaction)
        yield Row("", "What comes in")
        if not any(one["there"] and one["kind"] != "inside" for one in channels):
            yield Row("", NOTHING)
        for one in channels:
            names = [name for name in ("picture", "speaker", "mute", "solo") if name != "speaker" or one["kind"] != "inside"]
            yield self._level(one["id"], one["name"], self._does(one), "inside" if one["kind"] == "inside" else "input", one["level"], lambda value, one=one: sounds.set(one["id"], level=value), lambda one=one: self._enter(one["id"]),
                              tuple((name, one[name], lambda one=one, name=name: self._flip(one, name)) for name in names))
        for sound in list(ears.found):
            if sound.kind == "computer" and sound.id not in studio.computers:
                yield Row(f"new {sound.id}", sound.name, "New", ABOUT["stranger"], lambda sound=sound: (studio.know(sound.id, sound.name), ears.look()))
        if outputs:
            heard = any(one["speaker"] and one["there"] for one in channels)
            yield Row("", "Where it comes out" if heard else "Where it comes out. Nothing does at the moment: press Speakers at an input to hear it.")
        for one in outputs:
            state = "Not working" if one["failed"] else "Off" if not one["on"] else self._quiet.get(one["id"]) or ("Waiting for sound" if one["waits"] else "")
            yield self._level(one["id"], one["name"], state, "waits" if one["waits"] else "output", one["level"], lambda value, one=one: sounds.set_way(one["id"], level=value),
                              lambda one=one: self._enter(one["id"]), (("on", one["on"], lambda one=one: self._switch(one)), ("mute", one["mute"], lambda one=one: sounds.set_way(one["id"], mute=not one["mute"]))))
        if outputs:
            yield self._level("master", "All outputs", self._quiet.get("master", ""), "master", sounds.master, sounds.set_master, None, ())
            idle = sounds.out is None
            yield Row("usual", "As set in Pi Home" if studio.home else "Back to the usual one", "", ABOUT["usual idle" if idle else "usual"], None if idle else lambda: sounds.play_to(None), idle=idle)
        yield Row("", "More")
        yield Row("phones", "Phones, with Bluetooth", self._connected(), ABOUT["phones"], lambda: self._enter("phones"))
        if outputs:
            yield Row("together", "Picture and sound together", f"{studio.sync_offset:+} ms" if studio.sync_offset else "", ABOUT["together"], lambda: self._enter("together"))
        yield Row("scan", "Search again", "Searching..." if self._scan > monotonic() else "", ABOUT["scan"], self.scan)

    def _does(self, one):
        """What an input is or does, in short."""
        if not one["there"]:
            return "Not connected"
        if one["failed"]:
            return "Not working"
        if one["kind"] == "inside" and not one["open"]:
            return "Off until you press Picture"
        return self._quiet.get(one["id"]) or ("Moves the picture for now" if one["instead"] else KINDS[one["kind"]])

    def _connected(self):
        """The phones that are there, in short."""
        phones = self.ears.phones()
        there = [name if plays else f"{name} (no music)" for _, name, on, plays in phones if on]
        return ", ".join(there) or ("None connected" if phones else "None")

    def _strip(self, one):
        """Everything about one input."""
        for name in STRIP_PAGE:
            if name == "speaker" and one["kind"] == "inside":
                continue
            yield self._setting(name, one[name], STRIP[name], lambda value, name=name: self.sounds.set(one["id"], **{name: value}), (lambda name=name: self._flip(one, name)) if name in SWITCHES else None)
        yield Row("defaults", "Back to defaults", "", ABOUT["defaults"], lambda: (self.sounds.restore(one["id"]), self.studio.set_toast("As in the beginning")))
        if not one["there"]:
            yield Row("remove", "Remove from the mixer", "", ABOUT["remove"], lambda: (self.sounds.forget(one["id"]), self.back()))

    def _way(self, one):
        """Everything about one output."""
        yield Row("on", "On", "Yes" if one["on"] else "No", ABOUT["on"], lambda: self._switch(one), lambda _by: self._switch(one), lit=one["on"])
        for name in ("level", "mute", "late", "side"):
            yield self._setting(name, one[name], WAY[name], lambda value, name=name: self.sounds.set_way(one["id"], **{name: value}), None)
        yield Row("test", "Play a test sound", "", ABOUT["test"], lambda: self._test(one["id"]))

    def _phones(self):
        if self.ears.no_phones:
            yield Row("none", self.ears.no_phones, "", ABOUT["phones"])
            return
        left = self.ears.bluetooth.visible
        yield Row("pair", "Stop waiting" if left else "Connect a phone", f"{left} s left" if left else "", ABOUT["pair"], lambda: self._pair(not left))
        for address, name, on, plays in self.ears.phones():
            sure = self._sure[0] == address and self._sure[1] > monotonic()
            state = "Press again to forget" if sure else "Connected" if plays else "Connected, but it sends no music" if on else "Not connected"
            yield Row(address, name, state, ABOUT["phone"], lambda address=address, name=name: self._forget(address, name))

    def _together(self):
        studio, ears = self.studio, self.ears
        yield Row("clicks", "One click a second", "On" if ears.clicking else "Off", ABOUT["clicks"], lambda: self._click(not ears.clicking), lit=ears.clicking)
        yield self._number("offset", "Picture ahead of the sound", studio.sync_offset, range(-500, 501, 10), f"{studio.sync_offset:+} ms" if studio.sync_offset else "0 ms", lambda value: studio.apply({"sync_offset": value}), 0)

    # -- kinds of rows ----------------------------------------------------------------------------------
    @staticmethod
    def _level(key, label, state, about, value, write, press, switches):
        """A row with a fader for a level. The switches of an input or an output are right in it."""
        return Row(key, label, state, ABOUT[about], press, lambda by: write(min(10, max(OFF, round(value) + by))), lambda to: write(level_at(to, NEAR_ZERO)), share(value), None, lambda: write(0), switches or (("", value, None),), share(0))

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

    def _setting(self, name, value, setting, write, flip):
        """A row for one of the settings of a strip."""
        if isinstance(setting.default, bool):
            flip = flip or (lambda: write(not value))
            return Row(name, LABELS[name], "Yes" if value else "No", ABOUT[name], flip, lambda _by: flip(), lit=bool(value), default=lambda: write(setting.default))
        if name == "side":
            sides = setting.options

            def turn(by):
                write(beside(sides, value, by, around=True))
            return Row(name, LABELS[name], SIDE_NAMES[value], ABOUT[name], lambda: turn(1), turn, default=lambda: write(SIDES[0]))
        if name == "level":
            about = "level" if setting is STRIP["level"] else "volume"
            return self._level(name, LABELS[name], "", about, value, write, None, ())._replace(value=decibels(value), switches=())
        return self._number(name, LABELS[name], value, LOW_CUTS if name == "low_cut" else range(setting.low, setting.high + 1, STEPS.get(name, 1)), SAYS.get(name, decibels)(value), write, setting.default)

    # -- what can be done ----------------------------------------------------------------------
    def _flip(self, one, name):
        if name == "picture":
            said = self.ears.show(one["id"], not one["picture"])
            self._heard = monotonic()
            if said:
                self.studio.set_toast(said, seconds=4.0)
        else:
            self.sounds.set(one["id"], **{name: not one[name]})

    def _switch(self, one):
        self.sounds.switch(one["id"], not one["on"], self.ears.speakers)

    def _lead(self, on):
        """Let the best input move the picture, or not. Whoever has chosen others hears what happens to that."""
        self._heard = monotonic()
        self.studio.set_toast(self.ears.lead(on) or "That is on already", seconds=6.0)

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

    def _forget(self, address, name):
        """Has to be asked for twice."""
        if self._sure[0] != address or self._sure[1] < monotonic():
            self._sure = address, monotonic() + SURE
            return
        self._sure = "", 0.0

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
        elif what in SWITCHES:
            act = next((act for name, _, act in row.switches if name == what or name == "on" and what in ("picture", "speaker")), None)
            act = act or next((one.press for one in self.rows if self.open and one.key == what), None)      # on the page of one of them, it is a row
            if act:
                act()

    def _default(self, row):
        if row.key == "auto":
            row.default()       # it tells itself what that changes
        elif row.switches:      # its value is what kind of device it is
            row.default()
            self.studio.set_toast(f"{row.label}: 0 dB")
        else:
            super()._default(row)

    def _other(self, by):
        """The page of the next input or output. At the mixer itself, the picture reacts more or less."""
        pages = [one["id"] for one in (*self.ears.channels(), *self.ears.outputs())]
        if self.open in pages:
            self._enter(beside(pages, self.open, by, around=True))
        else:
            self.desk.do("wilder" if by > 0 else "calmer")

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
        names = {"": "Sound", "phones": "Phones, with Bluetooth", "together": "Picture and sound together"}
        return names[self.open] if self.open in names else next((one["name"] for one in (*self.ears.channels(), *self.ears.outputs()) if one["id"] == self.open), "Sound")

    def _hints(self):
        """What the buttons do with the chosen row, for what somebody works with."""
        inputs, row, deep = self.desk.inputs, self.row, bool(self.open)
        leave = "back" if deep else "close"
        if inputs.touched:
            return f"{'Swipe up, down: more rows     ' if len(self.rows) > self.most else ''}Tap this line: {leave}"
        names, level, first = buttons_of(inputs.playstation), bool(row.switches) or row.key == "level", "0 dB" if row.switches or row.key == "level" else "default"
        picture, speaker, mute, solo = (names[key] for key in ("x", "r2", "y", "l2")) if inputs.by_pad else "PLMS"
        there = {name for name, *_ in row.switches} or {one.key for one in self.rows if self.open not in VIEWS}       # in its row, or on its page
        does = [(picture, "picture", "picture"), (picture, "on", "on, off"), (speaker, "speaker", "speakers"), (mute, "mute", "mute"), (solo, "solo", "solo")]
        ways = [(key, what) for key, name, what in does if name in there]
        if inputs.by_pad and row.to:
            ways.append(("Right stick", f"{'level' if level else 'change'}, press it: {first}"))
        elif row.default:
            ways.append(("Press right stick" if inputs.by_pad else "Home", first))
        ways.append((f"{names['l1']}, {names['r1']}" if inputs.by_pad else "Page up, down", "sensitivity" if self.open in VIEWS else "the next one"))
        ways.append((names["b"] if inputs.by_pad else "Esc", leave))
        return "     ".join(f"{key}: {what}" for key, what in ways)

    def _head(self, source, now):
        """What stands above the meter, and whether that is a warning."""
        if self.open not in VIEWS:
            return self._quiet.get(self.open, "Its level now"), self.open in self._quiet
        if source and now - self._heard > QUIET:
            return FAINT if now - self._faint < QUIET else SILENT, True
        if not (source or self.sounds.auto or self._missing):
            return "Nothing moves the picture", False
        return f"Now: {source.input.name if source else 'music of its own'}{f', until {self._missing} is back' if self._missing else ''}", False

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
        source, level, loud = ears.source, ears.loudness.level if ears.source else 0.0, ears.loud()
        if level > 0:
            self._heard = now
        if any(on_meter(max(loud[number][:2])) > 0 for number in ears.heard if number in loud):
            self._faint = now
        seen, row = self._seen(), self.row
        shown = tuple((self._look(one), bool(one.value) and one.value == self._quiet.get(one.key), y) for one, y in seen)
        trouble = self.trouble and (self.trouble.text, f"{inputs.say('Press left stick', 'E, or a click here', 'Tap here')}: {self.trouble.end}")
        text, color, until = self.studio.toast
        note = (text, color) if text and until > now else (inputs.told(row.about), None)
        page = 1.0, self._title(), *self._head(source, now), trouble, shown, row.key, note, self._part(seen), self._hints(), inputs.touched, self.open == "together"
        self.gfx.keep("sound", page, lambda: self._paint(*page), alpha)
        self._draw_meters(seen, level, loud, now, alpha)

    def _draw_meters(self, seen, level, loud, now, alpha):
        """They move all the time, so they are no part of the page. What nobody can hear is gray."""
        gfx, begin = self.gfx, self.left + self.fader
        fall, self._drawn = min(1.0, now - self._drawn) * FALL, now
        if self.open in VIEWS and not self.trouble:
            gfx.rect(begin, 75, self.track * level, 10, GREEN, alpha)
        places = [(row.key, y) for row, y in seen if row.switches] if not self.open else [(self.open, 67)]
        for key, y in places:
            left, right, clips = loud.get(key, (0.0, 0.0, 0))
            known = self._clips.setdefault(key, [clips, 0.0])
            if clips > known[0]:
                known[1] = now + CLIP
            known[0] = clips
            for side, peak in enumerate((left, right)):
                at = self._lights[key, side] = max(on_meter(peak), self._lights.get((key, side), 0.0) - fall)
                if at > 0:
                    color = RED if known[1] > now else SOFT if key in self._quiet else AMBER if at > 0.8 else GREEN
                    gfx.rect(begin, y + 8 + side * 6, self.track * at, 4, color, alpha)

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
            gfx.text(says, begin + self.fader, 46, 22, AMBER if warns else SOFT, align=0.0, alpha=alpha, fit=self.wide - self.fader)
            gfx.rect(begin + self.fader, 75, self.track, 10, KEY, alpha)
        for row, warns, y in rows:
            if row.key:
                self._paint_row(row, y, row.key == chosen, warns, finger, alpha)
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

    def _paint_row(self, row, y, here, warns, finger, alpha):
        """One row. The chosen one has a line around it and a bar at its left, so that the colors in it stay what they are."""
        gfx, left, wide, high, meter = self.gfx, self.left + 20, self.wide, self.step - 5, bool(row.switches)
        if here:
            gfx.plate(self.left + wide / 2, y, wide, high, AMBER, alpha, 6)
        inset, bar = (CHOSEN, 12) if here else (0, 0)
        gfx.plate(self.left + (wide + bar - inset) / 2, y, wide - bar - inset, high - 2 * inset, KEY, alpha, 4 if here else 6)
        ink, right = SOFT if row.idle else WHITE, self.left + self.fader
        room = (SWITCH_AT if meter or row.lit is not None else self.fader) - 30
        if meter and row.value:
            gfx.text(row.label, left, y - 9, 21, ink, align=0.0, alpha=alpha, fit=room)
            gfx.text(row.value, left, y + 9, 17, AMBER if warns else SOFT, align=0.0, alpha=alpha, fit=room)
        else:
            gfx.text(row.label, left, y, 22 if meter else 23, ink, align=0.0, alpha=alpha * (0.6 if row.idle else 1.0), fit=room)
        self._paint_switches(row.switches, y, alpha)
        if row.share is not None:
            self._paint_fader(right, y, row.share, row.mark, meter, alpha)
        states = dict(row.switches)
        said = row.note if row.lit is not None else row.value if not meter else decibels(states[""]) if "" in states else decibels(level_at(row.share))
        if row.lit is not None:
            self._paint_switch(row.value, row.lit, LIT.get(row.key, GREEN), 0, y, alpha)
        if row.share is None and row.change and row.lit is None:
            gfx.text(said, right + self.track / 2, y, 22, WHITE, alpha=alpha, fit=self.track - 60)
            for sign, x in (("<", 16), (">", self.track - 16)) if finger else ():
                gfx.text(sign, right + x, y, 22, SOFT, alpha=alpha)
        elif said:
            gfx.text(said, self.left + wide - 14, y, 22, WHITE if meter else SOFT, align=1.0, alpha=alpha, fit=wide - self.fader - (self.track + 18 if row.share is not None else 14))

    def _paint_switches(self, switches, y, alpha):
        for number, (name, on) in enumerate(switches):
            if name:
                self._paint_switch(SWITCHES[name], on, LIT[name], number, y, alpha)

    def _paint_switch(self, text, on, color, number, y, alpha):
        """A plate that is full of its color when it is on, and black when it is not."""
        middle = self.left + SWITCH_AT + number * SWITCH_WIDE + SWITCH_WIDE / 2 - 3
        self.gfx.plate(middle, y, SWITCH_WIDE - 6, self.step - 16, color if on else BLACK, alpha, 5)
        self.gfx.text(text, middle, y, 20, (WHITE if color == RED else BLACK) if on else SOFT, alpha=alpha, fit=SWITCH_WIDE - 14)

    def _paint_fader(self, x, y, at, mark, meter, alpha):
        """The way of a fader, a mark for its default, its cap, and the way of the meter below it."""
        gfx, middle = self.gfx, y - 7 if meter else y
        gfx.rect(x, middle - 3, self.track, 6, BLACK, alpha)
        if mark and mark < 1:
            gfx.rect(x + self.track * mark - 1, middle - 10, 2, 20, SOFT, 0.6 * alpha)
        if meter:
            gfx.rect(x, y + 8, self.track, 10, BLACK, alpha)
        gfx.plate(x + self.track * at, middle, 16, 22, WHITE, alpha, 4)
