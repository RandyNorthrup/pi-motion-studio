"""The sound mixer at the projection itself, for a controller, a keyboard, the mouse or a finger.

Each input and each output is a row with its fader, its meter, and what can be switched. One page leads to the next: the
mixer, and everything about one of them.
"""

import math
from time import monotonic

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, GREEN, KEY, RED, SOFT, WHITE
from .rows import Row, Rows
from .sounds import OFF, SIDES, STRIP, WAY, level_at, share

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "backspace": "close", "mouse right": "close", "pad menu": "leave", "f3": "leave",
    "pad l1": "page back", "page up": "page back", "mouse back": "page back", "pad r1": "page on", "page down": "page on", "mouse forward": "page on",
    "pad x": "picture", "p": "picture", "pad y": "mute", "m": "mute", "pad l2": "solo", "s": "solo", "pad r2": "speaker", "l": "speaker",
    "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "pad home": "help", "pad r3": "default", "home": "default", "mouse": "touch",
}
KINDS = {"computer": "Network", "phone": "Bluetooth", "line": "Cable", "camera": "Webcam microphone", "inside": "On this Raspberry Pi"}
SIDE_NAMES = {"both": "Stereo", "mixed": "Mono", "left": "Only left", "right": "Only right", "swapped": "Swapped"}
SWITCHES = {"picture": "Picture", "speaker": "Speakers", "mute": "Mute", "solo": "Solo", "on": "On"}
LIT = {"picture": GREEN, "speaker": AMBER, "mute": RED, "solo": WHITE, "on": AMBER}
STEPS = {"low_cut": 10, "middle_at": 100, "pan": 5, "even": 5, "gate": 2, "late": 5}       # how far one press goes, if not by 1
SWITCH_AT, SWITCH_WIDE = 330, 92        # where the switches of a row begin, and from one to the next
SCAN = 3.0                  # seconds that a search is given
QUIET = 4.0                 # seconds without sound until somebody should know
SURE = 3.0                  # seconds to press again
CLIP = 3.0                  # seconds that a meter stays red after something was too loud
FALL = 1.6                  # how fast a meter falls, as a part of its width in a second
NOTHING = "Nothing that gives sound is connected. Plug in a recorder, an audio interface or a webcam."
SILENT = "It is connected, but silent. Is the music on, and the level up?"
ABOUT = {
    "auto": "The best input that has music moves the picture. Or press Picture at one or more of them, and only those do.",
    "sensitivity": "How much the picture reacts to the sound. How loud the music is played does not matter.",
    "phones": "The studio works like a Bluetooth speaker: play music on the phone, and it moves the picture.",
    "together": "For a picture that jumps exactly when you hear the beat.",
    "scan": "New devices appear by themselves. This also tries those again that have not worked.",
    "input": "Left, right: the level. Press for tone, sides, voice and more.", "output": "Left, right: the volume. Press for a delay and the sides.", "master": "The volume of all outputs together.",
    "usual": "The sound comes out where that of all other apps does.",
    "stranger": "A computer that can send its sound, and that you have not chosen yet. Press to let it in.",
    "level": "How much of it goes to the picture and to the speakers.", "picture": "It moves the picture. Several inputs can do that together.", "speaker": "It comes out of the speakers.",
    "mute": "Silent, for the picture and the speakers.", "solo": "Only this one, until you switch it off again.",
    "gain": "Before everything else. Raise it for a soft microphone until the meter is mostly green.", "low_cut": "Takes away rumble and hum. 80 to 120 Hz for voices.",
    "bass": "Below 200 Hz.", "middle": "Around the frequency below.", "middle_at": "Where the middle works.", "treble": "Above 4 kHz.",
    "side": "Mono is right for one single speaker or microphone.", "pan": "More to the left or to the right.", "voice": "A voice: the others get softer while it speaks.",
    "even": "Loud parts get softer, and soft parts louder.", "gate": "Silent below this level, so that the noise of a room does not move the picture.",
    "defaults": "Everything on this page as in the beginning.", "remove": "It is not connected. This takes it from the mixer, with everything that was set for it.",
    "on": "The speakers get their sound here.", "volume": "How loud this output is.", "late": "Later than the others, for speakers that are heard too early.", "test": "Two short notes at this output.",
    "pair": "Then open the Bluetooth settings of the phone and choose Motion Studio.", "phone": "Press twice to forget this phone. It has to be connected anew after that.",
    "clicks": "One click a second at all outputs. The picture should jump exactly when you hear one.", "offset": "If the picture comes too late, move this to the right.",
}
LABELS = {
    "level": "Level", "gain": "Gain", "low_cut": "Low cut", "bass": "Bass", "middle": "Middle", "middle_at": "Where the middle is", "treble": "Treble", "side": "Sides", "pan": "Balance",
    "voice": "A voice", "even": "Even out", "gate": "Gate", "picture": "Moves the picture", "speaker": "Comes out of the speakers", "mute": "Mute", "solo": "Solo", "late": "Later", "on": "On",
}
STRIP_PAGE = "level", "picture", "speaker", "mute", "solo", "gain", "low_cut", "bass", "middle", "middle_at", "treble", "side", "pan", "voice", "even", "gate"


def decibels(value):
    return "Off" if value <= OFF else f"{value:+g} dB" if value else "0 dB"


def _hertz(value):
    return f"{value / 1000:g} kHz" if value >= 1000 else f"{value} Hz"


SAYS = {
    "low_cut": lambda value: _hertz(value) if value else "Off", "middle_at": _hertz, "pan": lambda value: f"{abs(value)} % {'left' if value < 0 else 'right'}" if value else "Middle",
    "even": lambda value: f"{value} %", "gate": lambda value: "Off" if value <= STRIP["gate"].low else f"{value} dB", "late": lambda value: f"{value} ms", "side": SIDE_NAMES.get,
}


def on_meter(peak):
    """Where the light of a meter ends, from 0 to 1."""
    return min(1.0, max(0.0, 1 - 20 * math.log10(max(peak, 1e-5)) / OFF))


class SoundDesk(Rows):
    """A part of the desk: it is asked while ``desk.open`` is "sound"."""

    wide, first, step, most, fader, track = 1164, 116, 50, 11, 716, 330

    def __init__(self, desk):
        super().__init__(desk)
        self.left, self.open = (W - self.wide) / 2, ""      # ``open``: the id of an input or output, "phones", "together", or nothing for the mixer
        self._made, self._known = None, ()                  # the rows, and what they were made of
        self._scan, self._before, self._heard, self._sure = 0.0, set(), 0.0, ("", 0.0)
        self._lights, self._clips = {}, {}                  # where each meter is, and [how often it was too loud, until when that is shown]
        self._drawn = 0.0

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
        self.open, self.chosen, self._first, self._heard = "", {}, 0, monotonic()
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
            self._known = ()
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
        if not any(one["there"] and one["kind"] != "inside" for one in channels):
            yield Row("", NOTHING)
        for one in channels:
            state = "Not connected" if not one["there"] else "Not working" if one["failed"] else "Off until you press Picture" if one["kind"] == "inside" and not one["open"] else KINDS[one["kind"]]
            names = [name for name in ("picture", "speaker", "mute", "solo") if name != "speaker" or one["kind"] != "inside"]
            yield self._level(one["id"], one["name"], state, "input", one["level"], lambda value, one=one: sounds.set(one["id"], level=value), lambda one=one: self._enter(one["id"]),
                              tuple((name, one[name], lambda one=one, name=name: self._flip(one, name)) for name in names))
        for sound in list(ears.found):
            if sound.kind == "computer" and sound.id not in studio.computers:
                yield Row(sound.id, sound.name, "New", ABOUT["stranger"], lambda sound=sound: (studio.know(sound.id, sound.name), ears.look()))
        if outputs:
            yield Row("", "Where it comes out")
        for one in outputs:
            yield self._level(one["id"], one["name"], "Not working" if one["failed"] else "" if one["on"] else "Off", "output", one["level"], lambda value, one=one: sounds.set_way(one["id"], level=value),
                              lambda one=one: self._enter(one["id"]), (("on", one["on"], lambda one=one: self._switch(one)), ("mute", one["mute"], lambda one=one: sounds.set_way(one["id"], mute=not one["mute"]))))
        if outputs:
            yield self._level("master", "All outputs", "", "master", sounds.master, sounds.set_master, None, ())
            if sounds.out is not None:
                yield Row("usual", "As set in Pi Home" if studio.home else "Back to the usual one", "", ABOUT["usual"], lambda: sounds.play_to(None))
        yield Row("", "What moves the picture")
        yield Row("auto", "Choose by itself", "On" if sounds.auto else "Off", ABOUT["auto"], sounds.listen, lit=sounds.auto, default=sounds.listen)
        yield self._number("sensitivity", "Sensitivity", studio.show_sensitivity, (25, 400, 25), f"{studio.show_sensitivity} %", lambda value: studio.apply({"show_sensitivity": value}), 100)
        phones = [name for _, name, on in ears.bluetooth.paired if on] if ears.bluetooth else []
        yield Row("phones", "Phones, with Bluetooth", ", ".join(phones) or "None", ABOUT["phones"], lambda: self._enter("phones"))
        if outputs:
            yield Row("together", "Picture and sound together", f"{studio.sync_offset:+} ms" if studio.sync_offset else "", ABOUT["together"], lambda: self._enter("together"))
        yield Row("scan", "Search again", "Searching..." if self._scan > monotonic() else "", ABOUT["scan"], self.scan)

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
        bluetooth = self.ears.bluetooth
        if not (bluetooth and bluetooth.ready):
            yield Row("none", "No Bluetooth found", "", ABOUT["phones"])
            return
        left = bluetooth.visible
        yield Row("pair", "Stop waiting" if left else "Connect a phone", f"{left} s left" if left else "", ABOUT["pair"], lambda: self._pair(not left), lit=bool(left))
        for address, name, on in list(bluetooth.paired):
            sure = self._sure[0] == address and self._sure[1] > monotonic()
            yield Row(address, name, "Press again to forget" if sure else "Connected" if on else "Known", ABOUT["phone"], lambda address=address, name=name: self._forget(address, name), lit=on)

    def _together(self):
        studio, ears = self.studio, self.ears
        yield Row("clicks", "One click a second", "On" if ears.clicking else "Off", ABOUT["clicks"], lambda: ears.click(not ears.clicking), lit=ears.clicking)
        yield self._number("offset", "Picture ahead of the sound", studio.sync_offset, (-500, 500, 10), f"{studio.sync_offset:+} ms" if studio.sync_offset else "0 ms", lambda value: studio.apply({"sync_offset": value}), 0)

    # -- kinds of rows ----------------------------------------------------------------------------------
    @staticmethod
    def _level(key, label, state, about, value, write, press, switches):
        """A row with a fader for a level. The switches of an input or an output are right in it."""
        return Row(key, label, state, ABOUT[about], press, lambda by: write(min(10, max(OFF, round(value) + by))), lambda to: write(level_at(to)), share(value), None, lambda: write(0), switches or (("", value, None),))

    @staticmethod
    def _number(key, label, value, scale, said, write, first):
        """A row with a fader for any other number. ``scale``: its ends, and how far one press goes."""
        low, high, step = scale

        def to(place):
            write(min(high, max(low, round((low + place * (high - low)) / step) * step)))
        return Row(key, label, said, ABOUT[key], None, lambda by: write(min(high, max(low, value + by * step))), to, (value - low) / (high - low), None, lambda: write(first))

    def _setting(self, name, value, setting, write, flip):
        """A row for one of the settings of a strip."""
        if isinstance(setting.default, bool):
            flip = flip or (lambda: write(not value))
            return Row(name, LABELS[name], "Yes" if value else "No", ABOUT[name], flip, lambda _by: flip(), lit=bool(value), default=lambda: write(setting.default))
        if name == "side":
            sides = setting.options

            def turn(by):
                write(sides[(sides.index(value) + by) % len(sides)])
            return Row(name, LABELS[name], SIDE_NAMES[value], ABOUT[name], lambda: turn(1), turn, default=lambda: write(SIDES[0]))
        if name == "level":
            about = "level" if setting is STRIP["level"] else "volume"
            return self._level(name, LABELS[name], "", about, value, write, None, ())._replace(value=decibels(value), switches=())
        return self._number(name, LABELS[name], value, (setting.low, setting.high, STEPS.get(name, 1)), SAYS.get(name, decibels)(value), write, setting.default)

    # -- what can be done ----------------------------------------------------------------------
    def _flip(self, one, name):
        if name == "picture":
            self.ears.show(one["id"], not one["picture"])
            self._heard = monotonic()
        else:
            self.sounds.set(one["id"], **{name: not one[name]})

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

    def _forget(self, address, name):
        """Has to be asked for twice."""
        if self._sure[0] != address or self._sure[1] < monotonic():
            self._sure = address, monotonic() + SURE
            return
        self._sure = "", 0.0

        def told(worked):
            self.studio.set_toast(f"{name} is forgotten" if worked else "That did not work", "info" if worked else "bad")
            self.ears.look()
        self.desk.later(lambda: self.ears.bluetooth.forget(address), told)

    def _test(self, device):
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
        elif what in SWITCHES:
            act = next((act for name, _, act in row.switches if name == what or name == "on" and what in ("picture", "speaker")), None)
            act = act or next((one.press for one in self.rows if self.open and one.key == what), None)      # on the page of one of them, it is a row
            if act:
                act()

    def _default(self, row):
        if row.switches:        # its value is what kind of device it is
            row.default()
            self.studio.set_toast(f"{row.label}: 0 dB")
        else:
            super()._default(row)

    def _other(self, by):
        """The page of the next input or output. At the mixer itself, the picture reacts more or less."""
        pages = [one["id"] for one in (*self.ears.channels(), *self.ears.outputs())]
        if self.open in pages:
            self._enter(pages[(pages.index(self.open) + by) % len(pages)])
        else:
            self.desk.do("wilder" if by > 0 else "calmer")

    def roll(self, wheel):
        if self.row.change and self.row.share is not None:
            self.row.change(1 if wheel > 0 else -1)
        else:
            self._go(-1 if wheel > 0 else 1)

    def touch(self, x, y):
        """Also a switch in a row."""
        row, at = self._hit(x, y), (x - self.left - SWITCH_AT) / SWITCH_WIDE
        if row and 0 <= at < len(row.switches) and row.switches[int(at)][2]:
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
        """What the buttons do."""
        inputs, deep = self.desk.inputs, bool(self.open)
        if inputs.touched:
            return "Tap beside the rows: back" if deep else "Tap a name: tone, sides and more     Swipe up, down: more rows     Tap beside the rows: close"
        if inputs.pads:
            picture, speaker, mute, solo, back, pages = ("Square", "R2", "Triangle", "L2", "Circle", "L1, R1") if inputs.playstation else ("X", "RT", "Y", "LT", "B", "LB, RB")
        else:
            picture, speaker, mute, solo, back, pages = "P", "L", "M", "S", "Esc", "Page up, down"
        first = f"{picture}: picture     {speaker}: speakers     {mute}: mute     {solo}: solo     " if self.open not in ("phones", "together") else ""
        return f"{first}{pages}: {'the next one' if deep and first else 'sensitivity'}     {back}: {'back' if deep else 'close'}"

    def draw(self, alpha):
        ears, now = self.ears, monotonic()
        if self._scan and now > self._scan:
            fresh = [sound.name for sound in ears.found if sound.id not in self._before]
            self._scan = 0.0
            self.studio.set_toast(f"Found: {', '.join(fresh)}" if fresh else f"{len(ears.found)} found, nothing new" if ears.found else "Nothing found", "good" if fresh else "info", 3.0)
        source, level = ears.source, ears.loudness.level if ears.source else 0.0
        if level > 0:
            self._heard = now
        silent = bool(source) and now - self._heard > QUIET
        seen, solo = self._seen(), any(on for row in self.rows for name, on, _ in row.switches if name == "solo")
        shown = tuple((row.key, row.label, row.value, row.share, row.lit, bool(row.change), tuple((name, on) for name, on, _ in row.switches), y) for row, y in seen)
        deep = self.open not in ("", "phones", "together")
        says = "Its level now" if deep else SILENT if silent else f"Now: {source.input.name}" if source else "Now: music of its own" if self.sounds.auto else "Nothing moves the picture"
        page = 1.0, self._title(), says, silent and not deep, shown, self.row.key, self.row.about, self._part(seen), self._hints(), solo, self.desk.inputs.touched
        self.gfx.keep("sound", page, lambda: self._paint(*page), alpha)
        self._draw_meters(seen, level, now, alpha)

    def _draw_meters(self, seen, level, now, alpha):
        """They move all the time, so they are no part of the page."""
        gfx, loud, begin = self.gfx, self.ears.loud(), self.left + self.fader
        fall, self._drawn = min(1.0, now - self._drawn) * FALL, now
        total = self.ears.mixer.total() if self.ears.speakers else (0.0, 0.0)
        if self.open in ("", "phones", "together"):
            gfx.rect(begin, 75, self.track * level, 10, GREEN, alpha)
        places = [(row.key, y) for row, y in seen if row.switches] if not self.open else [(self.open, 67)]
        for key, y in places:
            left, right, clips = (*total[:2], 0) if key == "master" else loud.get(key, (0.0, 0.0, 0))
            known = self._clips.setdefault(key, [clips, 0.0])
            if clips > known[0]:
                known[1] = now + CLIP
            known[0] = clips
            for side, peak in enumerate((left, right)):
                at = self._lights[key, side] = max(on_meter(peak), self._lights.get((key, side), 0.0) - fall)
                if at > 0:
                    gfx.rect(begin, y + 8 + side * 6, self.track * at, 4, RED if known[1] > now else AMBER if at > 0.8 else GREEN, alpha)

    def _paint(self, alpha, title, says, silent, rows, chosen, about, place, hints, solo, finger):
        gfx, begin, edge = self.gfx, self.left, self.left + self.wide
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(title, begin, 54, 38, WHITE, align=0.0, alpha=alpha, fit=self.fader - 20)
        gfx.text(says, begin + self.fader, 46, 22, AMBER if silent else SOFT, align=0.0, alpha=alpha, fit=self.wide - self.fader)
        gfx.rect(begin + self.fader, 75, self.track, 10, KEY, alpha)
        for key, label, value, share_, lit, changes, switches, y in rows:
            if not key:
                gfx.text(label, begin, y + 6, 22, SOFT, align=0.0, alpha=alpha, fit=self.wide)
                continue
            here, states = key == chosen, dict(switches)
            ink, soft = (BLACK, BLACK) if here else (WHITE, SOFT)
            quiet = states.get("mute") or states.get("on") is False or solo and states.get("solo") is False
            gfx.plate(begin + self.wide / 2, y, self.wide, self.step - 5, AMBER if here else KEY, alpha, 6)
            left = begin + 14
            if lit is not None:
                gfx.draw(gfx.disc, left + 5, y, 14, color=(BLACK if here else GREEN) if lit else SOFT, alpha=alpha * (1.0 if lit else 0.35))
                left += 22
            if switches:
                gfx.text(label, left, y - (9 if value else 0), 22, ink, align=0.0, alpha=alpha * (0.6 if quiet else 1.0), fit=SWITCH_AT - 24)
                gfx.text(value, left, y + 11, 17, soft, align=0.0, alpha=alpha, fit=SWITCH_AT - 24)
                self._paint_switches(switches, begin + SWITCH_AT, y, here, alpha)
            else:
                gfx.text(label, left, y, 23, ink, align=0.0, alpha=alpha, fit=self.fader - 40)
            if share_ is not None:
                self._paint_fader(begin + self.fader, y, share_, key == chosen, switches, alpha)
            said = value if not switches else decibels(states[""]) if "" in states else decibels(level_at(share_))
            if share_ is None and changes:
                gfx.text(said, begin + self.fader + self.track / 2, y, 22, ink, alpha=alpha, fit=self.track - 60)
                for sign, x in (("<", 16), (">", self.track - 16)) if finger else ():
                    gfx.text(sign, begin + self.fader + x, y, 22, soft, alpha=alpha)
            elif said:
                gfx.text(said, edge - 14, y, 22, ink if switches else soft, align=1.0, alpha=alpha, fit=self.wide - self.fader - (self.track + 18 if share_ is not None else 14))
        if place:
            top, high = rows[0][-1] - self.step / 2 + 3, len(rows) * self.step - 6
            for start, end, color in (0, 1, KEY), (*place, SOFT):
                gfx.rect(edge + 8, top + start * high, 5, (end - start) * high, color, alpha)
        gfx.text(about, begin, H - 56, 22, WHITE, align=0.0, alpha=alpha, fit=self.wide)
        gfx.text(hints, begin, H - 26, 19, SOFT, align=0.0, alpha=alpha, fit=self.wide)

    def _paint_switches(self, switches, x, y, here, alpha):
        for number, (name, on) in enumerate(switches):
            if name:
                middle = x + number * SWITCH_WIDE + SWITCH_WIDE / 2 - 3
                self.gfx.plate(middle, y, SWITCH_WIDE - 6, self.step - 14, LIT[name] if on else BLACK, alpha * (1.0 if on else 0.16 if here else 0.45), 5)
                self.gfx.text(SWITCHES[name], middle, y, 20, (WHITE if name == "mute" else BLACK) if on else BLACK if here else SOFT, alpha=alpha, fit=SWITCH_WIDE - 14)

    def _paint_fader(self, x, y, at, here, meter, alpha):
        """The way of a fader, a mark for 0 dB, its cap, and the way of the meter below it."""
        gfx, middle = self.gfx, y - 8 if meter else y
        gfx.rect(x, middle - 3, self.track, 6, BLACK, (0.35 if here else 0.6) * alpha)
        if meter:
            gfx.rect(x + self.track * share(0) - 1, middle - 11, 2, 22, BLACK if here else SOFT, 0.6 * alpha)
            gfx.rect(x, y + 8, self.track, 10, BLACK, (0.35 if here else 0.6) * alpha)
        gfx.plate(x + self.track * at, middle, 16, 26, BLACK if here else WHITE, alpha, 4)
