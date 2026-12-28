"""What somebody has set at the sound mixer. It is kept by the name of each device, so everything is as before when it is plugged in again.

The show follows what is best (``auto``), one input that somebody has chosen, or everything that is played (``mix``). Settings from before there was that
choice may have several inputs chosen. The numbers are the ones that people see: decibels, hertz and percent.
"""

import itertools
import math
import threading

from ..settings import Choice, Number, Switch

PLACES = 8                      # channels at the mixer. A device keeps its place, so that a fader keeps its meaning.
OFF = -60                       # dB. A fader at its lower end is silent
TAPER = (0, OFF), (0.25, -30), (0.5, -12), (0.75, 0), (1, 10)       # places of a fader, and what they mean in dB
SIDES = "both", "mixed", "left", "right", "swapped"
STRIP = {
    "level": Number(0, OFF, 10), "gain": Number(0, -20, 40), "mute": Switch(False), "solo": Switch(False, keep=False), "picture": Switch(False), "speaker": Switch(False),
    "pan": Number(0, -100, 100), "side": Choice("both", SIDES),
    "low_cut": Number(0, 0, 400), "bass": Number(0, -15, 15), "middle": Number(0, -15, 15), "middle_at": Number(1000, 200, 6000), "treble": Number(0, -15, 15),
    "even": Number(0, 0, 100), "gate": Number(-80, -80, -20), "voice": Switch(False),
}
LOW_CUTS = (0, *range(40, 130, 10), 140, 160, 180, 200, 250, 300, 350, 400)       # Hz. Below 40 nobody hears a difference
WAY = {"level": Number(0, OFF, 10), "mute": Switch(False), "side": Choice("both", SIDES[:4]), "late": Number(0, 0, 500)}
MASTER = Number(0, OFF, 10)
MIX = "mix"                     # takes the place of an input where somebody says what the show follows: everything that is played
PLAYED = "phone:", "computer:"  # how the ids of music begin that somebody sends here, so it is played from the start
ON_THE_STRIP = "mute", "solo", "picture", "speaker"     # what the buttons of an input do. The rest are numbers and choices, which have a default
TONE = "bass", "middle", "middle_at", "treble"
SETTINGS = {                    # what does anything for each kind of input: while its level counts, and while it does not
    "line": (("gain", "low_cut", *TONE, "side", "pan", "voice", "even", "gate"), ("gain", "gate")),
    "phone": ((*TONE, "pan"), ()), "computer": ((*TONE, "pan"), ()),
    "camera": (("voice", "gain", "low_cut", *TONE, "pan", "even", "gate"), ("voice", "gate")),
    "inside": ((), ()),
}
MOST_KNOWN = 40                 # devices whose settings are kept


def times(level):
    """How much louder that many decibels are."""
    return 0.0 if level <= OFF else 10 ** (level / 20)


def share(level):
    """Where a fader is for a level in dB, from 0 to 1. The most room is where it matters."""
    return _between(TAPER, level, 1, 0)


def level_at(place, near=0.7):
    """The level in dB of a place of a fader. It likes to stay at 0, if it is as ``near`` as that."""
    level = _between(TAPER, place, 0, 1)
    return 0 if abs(level) < near else round(level)


def on_meter(peak):
    """Where the light of a meter ends, from 0 to 1. ``peak`` is from 0 to 1 too."""
    return min(1.0, max(0.0, 1 - 20 * math.log10(max(peak, 1e-5)) / OFF))


def decibels(level):
    """For people."""
    return "Off" if level <= OFF else f"{level:+g} dB" if level else "0 dB"


def _between(table, x, of, to):
    """The number in one column of a table for one in the other column. Between two rows it is on the straight line."""
    x = min(max(x, table[0][of]), table[-1][of])
    a, b = next((a, b) for a, b in itertools.pairwise(table) if x <= b[of])
    return a[to] + (x - a[of]) / (b[of] - a[of]) * (b[to] - a[to])


def _read(table, changes):
    """The changes as they are allowed. Raises ValueError."""
    good = {}
    for name, value in changes.items():
        if name not in table:
            raise ValueError(f"{name} is unknown")
        try:
            good[name] = table[name].read(value)
        except (TypeError, OverflowError) as error:
            raise ValueError(f"{name}: {error}") from error
    return good


def _kept(table, saved):
    """What a settings file has for one device. It may have been changed by hand."""
    good = {}
    for name, value in saved.items() if isinstance(saved, dict) else ():
        try:
            good |= _read(table, {name: value}) if name in table and table[name].keep else {}
        except ValueError:
            continue
    return good


def useful(kind, own, first, *, fader, voice):
    """The settings of an input that do something just now, in their order: what it needs, and what somebody has changed, so that it can be undone.

    ``fader``: its level counts, and the balance with it. The level is no setting, it has a fader. ``voice``: whether it is one does something.
    """
    wanted = {*SETTINGS[kind][not fader], "middle_at"}         # as soon as there is a middle
    idle = {"level", *["pan"] * (not fader), *["middle_at"] * (not own["middle"]), *["voice"] * (not voice)}
    names = [name for name in SETTINGS["line"][0] if name not in idle and kind != "inside" and (name in wanted or own[name] != first[name])]
    return sorted(names, key=lambda name: kind != "camera" or name != "voice")


class Sounds:
    """``changed`` is called after each change, with what cannot wait until the next look."""

    def __init__(self, saved=None, *, input="", speaker=""):  # noqa: A002
        """``input`` and ``speaker`` are how that was kept before there was a mixer. They stay in the file, so they only count until there is something newer."""
        saved = saved if isinstance(saved, dict) else {}
        if saved:
            input = speaker = ""  # noqa: A001
        self.lock, self.dirty, self.changed, self.changes = threading.RLock(), False, lambda: None, 0       # ``changes``: how many there were
        self.mix = saved.get(MIX) is True
        self.auto = saved.get("auto", not input) is not False and not self.mix
        self.places = [str(one) for one in saved.get("places", ())][:PLACES] if isinstance(saved.get("places"), list) else []
        self.names = {str(key): str(name)[:60] for key, name in (saved.get("names") or {}).items()} if isinstance(saved.get("names"), dict) else {}
        strips, ways = (saved.get(name) if isinstance(saved.get(name), dict) else {} for name in ("strips", "ways"))
        self._strips = {str(key): _kept(STRIP, one) for key, one in strips.items()}
        if saved and MIX not in saved:          # from before computers were played from the start. Nobody should hear one all at once
            for number in {*self._strips, *self.places, *self.names}:
                if number.startswith("computer:"):
                    self._strips.setdefault(number, {}).setdefault("speaker", False)
        self.before = []                # what the show followed when the best took over
        self._ways = {str(key): _kept(WAY, one) for key, one in ways.items()}
        if input:
            self._strips.setdefault(input, {})["picture"] = True
        out = saved.get("out", [] if speaker == "off" else [speaker] if speaker else None)
        self.out = [str(one) for one in out] if isinstance(out, list) else None     # the outputs that are on, or None for the usual one
        try:
            self.master = MASTER.read(saved.get("master", MASTER.default))
        except (TypeError, ValueError, OverflowError):
            self.master = MASTER.default

    def saved(self):
        with self.lock:
            self.dirty = False
            known = [*filter(None, self.places), *(key for key in reversed(self._strips) if key not in self.places)][:MOST_KNOWN]
            return {
                "auto": self.auto or self.mix, MIX: self.mix, "places": list(self.places), "names": {key: self.names[key] for key in known if key in self.names}, "out": self.out, "master": self.master,
                "strips": {key: kept for key in known if (kept := {name: value for name, value in self._strips.get(key, {}).items() if STRIP[name].keep})},
                "ways": {key: dict(one) for key, one in list(self._ways.items())[-MOST_KNOWN:]},
            }

    def _say(self):
        self.dirty = True
        self.changes += 1
        self.changed()

    @staticmethod
    def _put(table, number, first, changes):
        """Keep what is not as in the beginning. Returns whether anything is different now: a fader that is held at its end sets the same again and again."""
        before = table.pop(number, {})
        own = {name: value for name, value in (before | changes).items() if value != first[name]}
        if own:
            table[number] = own
        return own != before

    # -- inputs ---------------------------------------------------------------------------
    @staticmethod
    def first(number):
        """What a new device begins with. Whoever connects a phone or a computer wants to hear its music."""
        return {name: setting.default for name, setting in STRIP.items()} | {"speaker": number.startswith(PLAYED)}

    def channel(self, number):
        with self.lock:
            return self.first(number) | self._strips.get(number, {})

    def plays(self, number):
        """Whether an input should be heard at the speakers. ``mute`` only comes from control surfaces, and from settings that are older: it takes an input away, and without it all is as before."""
        own = self.channel(number)
        return own["speaker"] and not own["mute"] and number != "inside"

    def set(self, number, **changes):
        """Change something of an input. Raises ValueError."""
        changes = _read(STRIP, changes)
        if changes.get("speaker"):
            changes = {"mute": False} | changes
        if number == "inside" and changes.get("speaker"):
            raise ValueError("this comes out of the speakers already")
        with self.lock:
            if self._put(self._strips, number, self.first(number), changes):
                self._say()

    def restore(self, number):
        """An input as it was in the beginning. What its buttons and its fader do stays as it is: nobody expects that it gets louder all at once."""
        with self.lock:
            own = self._strips.pop(number, {})
            if kept := {name: own[name] for name in ("level", *ON_THE_STRIP) if name in own}:
                self._strips[number] = kept
            self._say()

    def place(self, number, name="", there=()):
        """The place of an input. A new one gets a free place, or the one of a device that is not ``there``. None if all are taken."""
        with self.lock:
            if name and self.names.get(number) != name:
                self.names[number] = name
                self.dirty = True
            if number in self.places:
                return self.places.index(number)
            free = next((at for at, one in enumerate(self.places) if not one), len(self.places))
            if free == PLACES:
                free = next((at for at, one in enumerate(self.places) if one not in there), PLACES)
            if free == PLACES:
                return None
            self.places[free:free + 1] = [number]
            self._say()
            return self.places.index(number)

    def forget(self, number):
        """Take a device that is not there from the mixer, with everything that has been set for it."""
        with self.lock:
            self.names.pop(number, None)
            self._strips.pop(number, None)
            if number in self.places:       # the others keep their places
                self.places[self.places.index(number)] = ""
                while self.places and not self.places[-1]:
                    self.places.pop()
            self._say()

    # -- what the show follows -----------------------------------------------------------------
    def listen(self, *numbers):
        """The show follows only these from now on, everything that is played with ``MIX``, or whatever is best if there are none."""
        with self.lock:
            was = self.auto, self.mix, self.chosen
            if not numbers and not self.auto:
                self.before = [MIX] if self.mix else self.chosen
            self.auto, self.mix = not numbers, MIX in numbers
            for number in {*self._strips, *numbers} - {MIX}:
                self._strips.setdefault(number, {}).pop("picture", None)
                if number in numbers and not self.mix:
                    self._strips[number]["picture"] = True
            if was != (self.auto, self.mix, self.chosen):
                self._say()

    def show(self, number, on, now=()):
        """The show follows one more, or one less. ``now``: which it follows while nobody has chosen any."""
        with self.lock:
            if self.auto or self.mix:
                self.listen(*now)
                self.auto = False
                self._say()
            self.set(number, picture=on)

    @property
    def chosen(self):
        """The inputs that somebody has chosen for the show."""
        with self.lock:
            return [] if self.auto or self.mix else [number for number, one in self._strips.items() if one.get("picture")]

    # -- outputs ---------------------------------------------------------------------------------
    def way(self, device):
        with self.lock:
            return {name: setting.default for name, setting in WAY.items()} | self._ways.get(device, {})

    def set_way(self, device, **changes):
        """Change something of an output. Raises ValueError."""
        changes = _read(WAY, changes)
        with self.lock:
            if self._put(self._ways, device, {name: setting.default for name, setting in WAY.items()}, changes):
                self._say()

    @staticmethod
    def usual(speakers):
        """The outputs that play while nobody has chosen any here: the ones that all apps have."""
        return [speaker.id for speaker in speakers if speaker.usual] or [speaker.id for speaker in speakers][:1]

    def outputs(self, speakers):
        """The devices that play, of those that are there. Somebody who has chosen one that is gone gets the usual one. ``mute`` takes one away as it does at an input."""
        with self.lock:
            if self.out == []:
                return []
            there = [speaker.id for speaker in speakers]
            return [device for device in [device for device in self.out or () if device in there] or self.usual(speakers) if not self.way(device)["mute"]]

    def play_to(self, *devices):
        """Only at these outputs. Without any it is silent. ``None`` means the usual one."""
        with self.lock:
            was, self.out = self.out, None if devices == (None,) else list(devices)
            if was != self.out:
                self._say()

    def switch(self, device, on, speakers):
        """One more output, or one less. As soon as it is only those that all apps have, these are followed again."""
        with self.lock:
            wanted = {*self.outputs(speakers)} - {device} | ({device} if on else set())
            if on:
                self.set_way(device, mute=False)
            usual = self.usual(speakers)
            self.play_to(*[None] if wanted == set(usual) else [speaker.id for speaker in speakers if speaker.id in wanted])

    def as_usual(self, speakers):
        """The outputs that all apps have."""
        with self.lock:
            for device in self.usual(speakers):
                self.set_way(device, mute=False)
            self.play_to(None)

    def set_master(self, level):
        with self.lock:
            was, self.master = self.master, MASTER.read(level)
            if was != self.master:
                self._say()

    def reset(self):
        """Everything as in the beginning. The devices keep their places."""
        with self.lock:
            self.auto, self.mix, self.out, self.master = True, False, None, MASTER.default
            self._strips.clear()
            self._ways.clear()
            self._say()
