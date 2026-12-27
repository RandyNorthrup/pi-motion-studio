"""The hearing of the light show: finds everything that can give it music, brings all of it to the mixer, and gives the picture what comes out of there.

Which inputs move the picture is up to somebody at the mixer, see sounds.py. While nobody
has chosen, it is the best one that has something to hear: a computer that somebody has
chosen before, then a phone, then anything with a cable, and the simple microphone of a
webcam comes last. What the Raspberry Pi plays itself is only used if somebody wants that,
because listening to it takes some of its power.
"""

from collections import namedtuple
import logging
import math
import os
from pathlib import Path
import threading
import time

from .bluetooth import Bluetooth, connections
from .link import Link
from .soundmix import OUTPUTS, RATE, Mixer
from .sounds import OFF, SIDES, on_meter, times
from .sources import DEAF, PATIENT, PIECE, STOCK, Input, Music, ahead, clicks, play_test, player, record, sound_inputs, speakers

log = logging.getLogger(__name__)

LOUD = 36.0                     # how loud music gets on average, of 128. That leaves room for its beats.
MOST_GAIN = 1500.0              # any more would turn the noise of a quiet room into a show
NOISE, FULL = 0.006, 0.2        # the ends of the scale for ``level``
SETTLED = 5.0                   # seconds after which everything knows a new sound card
LOOK, TEND = 2.0, 0.2           # seconds between two searches, and between two looks at what is open
REST = 5.0                      # seconds until something that has worked before is tried again
SLOW, LONG_REST = 1.0, 60.0     # the same for one that has not given any sound yet. It may only be slow to start, so this begins short, and each time it is twice as long, up to the second number
QUIET, LIVELY = 8.0, 0.5        # seconds without music until another input may take over, and how much of the last seconds has to be music before a better one is back
WORRY = 4.0                     # seconds without anything that moves the picture until somebody should know
LINGER, BRIEF = 30.0, 4.0       # seconds that an output stays open while nothing comes that it could play, and while nobody wants to hear anything there. A player needs a tenth of a processor even then
LEAVE = 2.0                     # seconds that the end waits for the search, which may be asking a program
KINDS = "computer", "phone", "line", "camera"
RESTING = "line", "camera"      # microphones and cables rest while nobody needs them. A webcam that is awake for nothing takes much of the power that a Raspberry Pi has
LOOKED = 10.0                   # seconds that all of them stay awake after somebody has looked at their meters
MUSIC_ON, TURN_UP = "Is the music on, and the level up?", "Its own volume is 0: turn it up there"        # what to do about one that is silent, and about a phone that has turned itself down
NONE_FOUND = "No audio input. The visuals move to music of their own."

Heard = namedtuple("Heard", "input")            # what moves the picture. Several of them have their names together
Trouble = namedtuple("Trouble", "text short end act")       # why nothing can be heard although everything is there: the reason, the same in few words and in fewer, what a button that ends it is called, and what that does


class Line:
    """Something that is open at the mixer: an input or an output, and the program that serves it."""

    def __init__(self, number, place, program):
        self.id, self.place, self.program = number, place, program
        self.fed = 0.0          # when somebody has brought sound for it


class Loudness:
    """Finds out how much music has to be amplified, whether it is played softly or loudly."""

    def __init__(self):
        self.usual, self.heard = LOUD / MOST_GAIN, 0.0

    def gain(self, now, dt):
        """``now`` is how loud it is, from 0 to 1."""
        self.usual += (now - self.usual) * (1 - math.exp(-dt / (0.25 if now > self.usual else 6.0)))
        self.heard += (now - self.heard) * (1 - math.exp(-dt / 0.1))
        return min(MOST_GAIN, LOUD / max(self.usual, 1e-6))

    @property
    def level(self):
        """From 0 for a quiet room to 1 for loud music, for a display."""
        return min(1.0, max(0.0, math.log(max(self.heard, 1e-6) / NOISE) / math.log(FULL / NOISE)))


def _plugged_in():
    """Changes whenever a sound device comes or goes, also headphones with Bluetooth, and when somebody chooses another output for all apps, such as in Pi Home. WirePlumber writes that down."""
    try:
        cards = Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        cards = ""
    try:
        chosen = (Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "wireplumber/default-nodes").stat().st_mtime_ns
    except OSError:
        chosen = 0
    return cards, chosen, connections()


class Ears:
    """``studio.sounds`` says what somebody has set. ``listen`` is called for each frame."""

    def __init__(self, studio, *, invent=False):
        """``invent``: do not look for anything. The visuals move to music that is made up."""
        self.studio, self.invent, self.loudness = studio, invent, Loudness()
        self.sounds, self.mixer = studio.sounds, Mixer()
        self.source, self.heard, self._music = None, (), None           # what moves the picture, and the ids of that
        self.found, self.speakers = [], []
        self._lines, self._players = {}, {}                             # what is open, by its id
        self._failed, self._slow = {}, {}                               # until when something is left alone, and how often it has failed without any sound
        self._looked = -LOOKED          # when somebody has last looked at the meters
        self._used, self._clicking, self._lock = 0.0, False, self.sounds.lock       # one lock for both, or each could wait for the other. It is never held for long: the menu at the projection needs it too
        self._tending = threading.Lock()
        self._idle, self._ours, self.lag = True, False, 0.0             # for ``listen``, which must not wait for that lock: nobody can be heard, it comes out of our own speakers, and how late those are in seconds
        self.quiet, self._watched, self._moved, self._shown = "", (), 0.0, 0.0      # what to tell somebody, see ``_watch``: whom that is about, when it has last moved the picture, and when a meter has last shown anything of it
        self.bluetooth = self.link = None
        self.beat = None                # somebody who finds the beat in the sound, with ``hear`` and ``forget``
        self._seen_trouble = None, None         # the answer of ``trouble``, and for what it was
        self._asked, self._look, self._over, self._cards, self._worker = threading.Event(), True, False, None, None
        self.sounds.changed = self._changed
        if not invent:
            self.bluetooth, self.link = Bluetooth(), Link(known=studio.computers, identity=studio.identity)
            self.link.heard = self._fed
            self.link.start()
            self._worker = threading.Thread(target=self._work, daemon=True, name="ears")
            self._worker.start()

    # -- searching, in the background ------------------------------------------------
    def _work(self):
        cables, known, changed, looked = [], None, 0.0, 0.0
        while not self._over:
            now = time.monotonic()
            try:
                if self._look or now - looked > LOOK:
                    looked, self._look = now, False
                    cards = _plugged_in()
                    if cards != self._cards:
                        changed = now
                    if cards != self._cards or changed:         # and a few times more, because PipeWire needs a moment for a new one, and headphones need even longer
                        changed = changed if now - changed <= SETTLED else 0.0
                        cables, self.speakers, self._cards = sound_inputs(), speakers(), cards
                    self.bluetooth.look()
                    computers = self.link.inputs()
                    self.found = [*computers, *self.bluetooth.inputs, *cables]
                    strangers = {sound.id: sound.name for sound in computers if sound.id not in self.studio.computers}
                    for name in (strangers[key] for key in strangers.keys() - (known or set())):
                        self.studio.set_toast(f"{name} can send its sound. Choose it as audio input.", seconds=5.0, quiet=True)
                    known = set(strangers)
                self.tend(now)
            except Exception:  # whatever goes wrong with one of them must not stop the rest
                log.exception("cannot look after the audio inputs")
            self._asked.wait(TEND)
            self._asked.clear()

    def look(self, *, again=False):
        """Search without waiting. With ``again`` nothing counts as known: cards are listed anew, and what has failed gets another chance."""
        if again:
            self._cards, self._failed, self._slow = None, {}, {}
        if self.bluetooth is not None:
            self.bluetooth.again()
        self._look = True
        self._asked.set()

    def _soon(self):
        """Something is different, so ``tend`` should not wait."""
        if self._worker is None:
            self.tend(time.monotonic())
        else:
            self._asked.set()

    def failed(self, number):
        """Whether something has not worked, and is left alone for a while."""
        return self._failed.get(number, 0) > time.monotonic()

    def _fail(self, number, now, *, worked=True):
        """Leave something alone for a while. ``worked``: whether it has given any sound before."""
        if worked:
            self._slow.pop(number, None)
            self._failed[number] = now + REST
        else:
            self._slow[number] = self._slow.get(number, 0) + 1
            self._failed[number] = now + min(LONG_REST, SLOW * 2 ** (self._slow[number] - 1))

    # -- what is open ----------------------------------------------------------------------
    def tend(self, now):
        """Open what has come, close what has gone, and see who moves the picture. Programs start and end outside of the lock, because that may take a while."""
        with self._tending:
            with self._lock:
                if self._over:
                    return
                ended, fresh = self._sort(now)
                away, silent = self._sort_players(now)
            for program in ended + away:
                program.close()
            for sound, place in fresh:
                self._open(sound, place, now)
            for device in silent:
                self._play(device, now)
            if own := self._lines.get("inside"):
                own.program.look(now)
            with self._lock:
                if not self._over:
                    self._choose()
                    self._settle()
                    self._watch(now)

    def _sort(self, now):
        """Which inputs are over, as their programs, and which have to be opened, with their places."""
        ended, fresh, there = [], [], [one.id for one in self.found]
        needed, (heard, _, _) = self._needed(now), self.mixer.meters()
        wanted = {sound.id: sound for sound in self.found if self._useful(sound) and (sound.kind not in RESTING or sound.id in needed)}
        for sound in self.found:
            if sound.kind in RESTING and sound.id not in needed:
                self.sounds.place(sound.id, sound.name, there)          # people see it at the mixer although it rests
        for number in {*self._failed, *self._slow} - {*there, *(speaker.id for speaker in self.speakers)}:      # when it is plugged in again, it begins anew
            self._failed.pop(number, None)
            self._slow.pop(number, None)
        for line in list(self._lines.values()):
            meter = heard[line.place]
            if line.id not in wanted:
                ended.append(self._close(line))
            elif meter.over or meter.deaf > DEAF and wanted[line.id].kind not in PATIENT:
                log.warning("%s is gone", wanted[line.id].name)
                self._fail(line.id, now, worked=bool(meter.heard))
                ended.append(self._close(line))
                self._look = True
        for sound in wanted.values():
            if sound.id not in self._lines and self._failed.get(sound.id, 0) <= now:
                place = self.sounds.place(sound.id, sound.name, there)
                if place is not None and all(line.place != place for line in self._lines.values()):
                    fresh.append((sound, place))
        return ended, fresh

    def _useful(self, sound):
        """Whether an input should be open. A computer that nobody has chosen yet has to wait: anybody in the network could send something."""
        if sound.kind == "computer":
            return sound.id in self.studio.computers
        return sound.kind != "inside" or sound.id in self.sounds.chosen

    def _needed(self, now):
        """The ids of the microphones and cables that somebody needs now. All others rest."""
        sounds, inputs = self.sounds, [sound for sound in self.found if sound.kind in RESTING]
        if now - self._looked < LOOKED:
            return {sound.id for sound in inputs}
        chosen, works = sounds.chosen, {sound.id for sound in self.found if not self.failed(sound.id)}
        needed = {sound.id for sound in inputs if sound.id in chosen or (own := sounds.channel(sound.id))["speaker"] or own["solo"]}
        if not sounds.auto and (not chosen or works & set(chosen)):
            return needed
        # The best one is looked for. Those that come after it only matter once it is silent.
        order = sorted((sound for sound in self.found if sound.kind in KINDS), key=lambda sound: KINDS.index(sound.kind))
        line = self._lines.get(self.heard[0]) if len(self.heard) == 1 else None
        if line is not None and self.mixer.meters()[0][line.place].quiet < QUIET and line.id in self._sounding([line.id]):
            order = order[:next((at for at, sound in enumerate(order) if sound.id == line.id), len(order)) + 1]
        return needed | {sound.id for sound in order}

    def looked(self):
        """Somebody looks at the meters, so everything has to be awake."""
        now = time.monotonic()
        asleep, self._looked = now - self._looked >= LOOKED, now
        if asleep:
            self._soon()

    def _open(self, sound, place, now):
        try:
            program = record(sound)
        except OSError as error:
            log.warning("cannot use %s: %s", sound.name, error)
            self._fail(sound.id, now)
            return
        with self._lock:
            if not self._over:
                log.info("%s is at the mixer", sound.name)
                self._lines[sound.id] = Line(sound.id, place, program)
                self._settle()
                self.mixer.open(place, program.file, round(STOCK[sound.kind] * RATE))
                return
        program.close()

    def _close(self, line):
        """Take an input from the mixer. Its program has to be closed after that, because the mixer uses its file until now."""
        self.mixer.close_input(line.place)
        del self._lines[line.id]
        return line.program

    def _fed(self, number, sound):
        """A computer has sent something."""
        with self._lock:                # or its place could belong to another device meanwhile
            line, now = self._lines.get(number), time.monotonic()
            if line is None:
                return
            self.mixer.feed(line.place, sound)
            begins, line.fed = now - line.fed > DEAF, now
        if begins:                      # an output may have waited for that
            self._asked.set()

    def _sort_players(self, now):
        """The same for the outputs. They are only open while something comes that they can play: a player needs its time also for silence, and others may want the output."""
        ended, loud, (heard, played, _) = [], self._loud(), self.mixer.meters()
        if self._clicking or any(heard[line.place].heard and heard[line.place].deaf < DEAF for line in loud):
            self._used = now
        wanted = self.sounds.outputs(self.speakers)[:OUTPUTS] if self._used and now - self._used < (LINGER if loud else BRIEF) else []
        for line in list(self._players.values()):
            over = played[line.place].over
            if over or line.id not in wanted:
                if over:
                    log.warning("%s does not play", line.id)
                    self._fail(line.id, now)
                ended.append(self._hush(line))
        return ended, [device for device in wanted if device not in self._players and self._failed.get(device, 0) <= now]

    def _loud(self):
        """What is open and should be heard at the speakers."""
        return [line for line in self._lines.values() if line.id != "inside" and self.sounds.channel(line.id)["speaker"]]

    def _play(self, device, now):
        try:
            program = player(device)
        except OSError as error:
            log.warning("cannot play to %s: %s", device, error)
            self._fail(device, now)
            return
        with self._lock:
            if not self._over:
                taken = {line.place for line in self._players.values()}
                line = self._players[device] = Line(device, next(place for place in range(OUTPUTS) if place not in taken), program)
                self._settle()
                self.mixer.play_to(line.place, program.file, round(STOCK["player"] * RATE))
                if any(speaker.id == device and speaker.late for speaker in self.speakers):
                    self._cards = None          # headphones only tell how late they are when they play, so they are looked at once more
                return
        program.close()

    def _hush(self, line):
        self.mixer.leave(line.place)
        del self._players[line.id]
        return line.program

    # -- who moves the picture -----------------------------------------------------------------
    def _here(self):
        """What is open, and what would be as soon as somebody needs it."""
        return [*self._lines, *(sound.id for sound in self.found if sound.kind in RESTING and sound.id not in self._lines and not self.failed(sound.id))]

    def _alone(self):
        """The inputs whose Solo is on. All others are silent then."""
        return [number for number in self._here() if self.sounds.channel(number)["solo"]]

    def _sounding(self, numbers):
        """Those of some inputs that neither a Mute nor the Solo of another one silences."""
        alone = self._alone()
        return [number for number in numbers if not self.sounds.channel(number)["mute"] and (not alone or number in alone)]

    def _best(self):
        """The one that moves the picture while nobody has chosen."""
        sounding = self._sounding(self._lines)
        inputs = [sound for sound in self.found if sound.id in sounding and sound.kind in KINDS]
        inputs.sort(key=lambda sound: KINDS.index(sound.kind))
        now, (heard, _, _) = next((sound for sound in inputs if (sound.id,) == self.heard), None), self.mixer.meters()
        for sound in inputs:
            meter = heard[self._lines[sound.id].place]
            if sound is now and meter.quiet < QUIET or sound is not now and (meter.lively > LIVELY or now is None and meter.quiet < QUIET):
                return sound
        return now or next(iter(inputs), None)

    def _choose(self):
        chosen = self.sounds.chosen
        heard = [sound for sound in self.found if sound.id in chosen and sound.id in self._lines]
        if not heard and (self.sounds.auto or chosen):          # what somebody has chosen is not there, so the best takes its place
            best = self._best()
            heard = [best] if best else []
        ids = tuple(sound.id for sound in heard)
        if ids != self.heard:
            self.heard = ids
            self.loudness = Loudness()
            if self.beat is not None:
                self.beat.forget()
            if ids:
                log.info("listening to %s", " + ".join(sound.name for sound in heard))
        self.source = Heard(Input("+".join(ids), " + ".join(sound.name for sound in heard), heard[0].kind)) if heard else None
        self._idle = not heard and bool(self.sounds.auto or chosen) and not self._clicking
        self._ours = self._clicking or bool(heard) and self.sounds.channel(heard[0].id)["speaker"]
        self.lag = self._late()
        if self.link is not None:
            self.link.chosen = frozenset(number for number in self._lines if number in self.studio.computers and (self.sounds.auto or number in ids or self.sounds.channel(number)["speaker"]))

    def _wait(self, device):
        """By how many seconds an output has to wait for the headphones that play as well, or everybody without them would hear the music first."""
        late = {speaker.id: speaker.late for speaker in self.speakers}
        return max((late.get(one, 0.0) for one in self.sounds.outputs(self.speakers)), default=0.0) - late.get(device, 0.0)

    def _late(self):
        """How late our own speakers are, in seconds. An output that waits for something to play counts as if it played, or the picture would jump as soon as it does."""
        on = self.sounds.outputs(self.speakers)
        if not on or not (self._clicking or self._loud()):
            return 0.0
        first = next((device for device in on if device in self._players), on[0])
        stock = self.mixer.meters()[1][self._players[first].place].stock / RATE if first in self._players else 0.0
        on_the_way = next(speaker.late for speaker in self.speakers if speaker.id == first)
        return ahead(first) + on_the_way + (stock or STOCK["player"] + self.sounds.way(first)["late"] / 1000 + self._wait(first))

    # -- what somebody has set ---------------------------------------------------------------------
    def _changed(self):
        """Somebody has moved a fader. That is heard at once, and the rest follows."""
        self._settle()
        self._asked.set()

    def _settle(self):
        """Tell the mixer how everything is set."""
        with self._lock:
            if self._over:
                return
            self.mixer.master = times(self.sounds.master)
            for line in self._lines.values():
                own, strip = self.sounds.channel(line.id), self.mixer.strips[line.place]
                strip.gain, strip.level, strip.pan, strip.side = 10 ** (own["gain"] / 20), times(own["level"]), own["pan"] / 100, SIDES.index(own["side"])
                for name in ("low_cut", "bass", "middle", "middle_at", "treble", "mute", "solo", "voice"):
                    setattr(strip, name, own[name])
                strip.even, strip.gate = own["even"] / 100, 0.0 if own["gate"] <= -80 else 10 ** (own["gate"] / 20)
                strip.picture, strip.speaker = line.id in self.heard, own["speaker"] and line.id != "inside"
            for line in self._players.values():
                own, way = self.sounds.way(line.id), self.mixer.ways[line.place]
                way.level, way.mute, way.side, way.late = times(own["level"]), own["mute"], SIDES.index(own["side"]), round((own["late"] / 1000 + max(0.0, self._wait(line.id))) * RATE)
            self.mixer.settle()

    def show(self, number, on):
        """Let one input more move the picture, or one less. Returns what to tell somebody who may not know that others stay on."""
        alone = self.sounds.auto
        self.sounds.show(number, on, self.heard)
        self._soon()
        chosen = self._names(self.sounds.chosen)
        return f"Chosen for the picture: {chosen}" if alone and chosen else ""

    def lead(self, on):
        """Let the best input move the picture by itself, or again what somebody had chosen before. Returns what to tell them."""
        sounds = self.sounds
        if on == sounds.auto:
            return ""
        if on:
            dropped = self._names(sounds.chosen)
            sounds.listen()
            self._soon()
            return f"The best input moves the picture now, instead of {dropped}. The same button brings that back." if dropped else "The best input moves the picture now."
        again = [number for number in sounds.before if number in sounds.names] or self.heard
        if not again:
            return "There is no input to choose. The visuals move to music of their own."
        sounds.listen(*again)
        self._soon()
        return f"Chosen for the picture: {self._names(again)}"

    def _names(self, numbers):
        """The names of some inputs, in the order of all of them."""
        names = {**{sound.id: sound.name for sound in self.found}, **self.sounds.names}
        return " + ".join(name for number, name in names.items() if number in numbers)

    # -- why nothing can be heard ------------------------------------------------------------------
    def _watch(self, now):
        """See whether what moves the picture has been too quiet for that for a while. Silent is only what no meter shows. What somebody has set is another reason, see ``trouble``."""
        heard = self.mixer.meters()[0]
        if self.heard != self._watched or self.loudness.level > 0 or self.trouble():
            self._watched, self._moved = self.heard, now
        shown = {line.id for line in self._lines.values() if on_meter(max(heard[line.place].peak)) > 0}
        if shown & set(self.heard):
            self._shown = now
        if shown & self.turned_down:        # Bluetooth is only asked now and then, and this is newer
            self.bluetooth.turned_down -= shown
        worries = self.source is not None and now - self._moved > WORRY
        self.quiet = f"{self.source.input.name} {'is' if len(self.heard) == 1 else 'are'} {'very quiet' if now - self._shown < WORRY else 'silent'}" if worries else ""

    @property
    def turned_down(self):
        """The phones whose own volume is 0. They look connected and dead, and only somebody at the phone can change that."""
        return self.bluetooth.turned_down if self.bluetooth else frozenset()

    @property
    def advice(self):
        """What to do when what moves the picture is too quiet."""
        return f"{TURN_UP}." if len(self.heard) == 1 and self.heard[0] in self.turned_down else MUSIC_ON

    def trouble(self):
        """What somebody has set that keeps the picture or the speakers silent, as a ``Trouble``. None if it is nothing like that."""
        seal = self.seal()
        if seal != self._seen_trouble[0]:       # the menus ask in every frame
            self._seen_trouble = seal, self._find_trouble()
        return self._seen_trouble[1]

    def _find_trouble(self):
        with self._lock:
            sounds, moving = self.sounds, [number for number in self.heard if number in self._lines]
            if not self._sounding(moving) and not set(moving) & set(sounds.chosen):         # another one takes its place at once, if there is one that sounds. It may still rest
                here = self._here()
                moving = [sound.id for sound in self.found if sound.id in here and sound.kind in KINDS and (sounds.auto or sounds.chosen)]
            playing = [number for number in self._lines if number != "inside" and sounds.channel(number)["speaker"]]
            return self._silenced(moving) or self._silenced(playing) or (self._closed() if playing or self._clicking else None)

    def _silenced(self, numbers):
        """Why none of some inputs can be heard."""
        sounds, alone, sounding = self.sounds, self._alone(), self._sounding(numbers)

        def every(which, **changes):
            return lambda: [sounds.set(number, **changes) for number in which]
        if not numbers or any(sounds.channel(number)["level"] > OFF for number in sounding):
            return None
        if sounding:
            return Trouble(f"Level is off: {self._names(sounding)}", ("Level is off", "No level"), "Set it to 0 dB", every(sounding, level=0))
        if alone and not set(alone) & set(numbers):
            return Trouble(f"Solo is on: {self._names(alone)}", ("Solo is on", "Solo on"), "End Solo", every(alone, solo=False))
        muted = [number for number in alone or numbers if number in numbers and sounds.channel(number)["mute"]]
        return Trouble(f"Muted: {self._names(muted)}", ("Muted",), "Unmute", every(muted, mute=False))

    def _closed(self):
        """Why nothing comes out, although an input should be heard at the speakers."""
        sounds, on = self.sounds, self.sounds.outputs(self.speakers)
        if not self.speakers:
            return None
        if not on:
            return Trouble("All outputs are off", ("Outputs off", "All off"), "Switch one on", lambda: sounds.play_to(None))
        ways, names = {device: sounds.way(device) for device in on}, {speaker.id: speaker.name for speaker in self.speakers}
        if all(way["mute"] for way in ways.values()):
            return Trouble(f"Muted: {' + '.join(names[device] for device in on)}", ("Muted",), "Unmute", lambda: [sounds.set_way(device, mute=False) for device in on])
        if sounds.master <= OFF:
            return Trouble("Level is off: All outputs", ("Level is off", "No level"), "Set it to 0 dB", lambda: sounds.set_master(0))
        return None

    def mend(self):
        """End what keeps everything silent."""
        trouble = self.trouble()
        if trouble:
            trouble.act()

    def test(self, device=""):
        """Play two notes at an output, or at the first one that is on. Returns whether that worked."""
        device = device or next(iter(self.sounds.outputs(self.speakers)), "")
        return bool(device) and play_test(device)

    def click(self, on):
        """One click a second at all outputs, to see and hear whether the picture and the sound come together."""
        with self._lock:
            self._clicking = on
            self.mixer.sample(clicks() if on else b"", every=RATE if on else 0)
        self._soon()

    @property
    def problem(self):
        return "" if self.invent or self.source is not None or not (self.sounds.auto or self.sounds.chosen) else NONE_FOUND

    # -- listening ---------------------------------------------------------------------
    def listen(self, engine, dt, fps, sensitivity=1.0):
        """Give the newest sound to the engine."""
        now = time.monotonic()
        if self._idle:
            self._music = self._music or Music()
            sound = self._music.listen(dt)
            when = now
        else:
            # The picture should move when the music can be heard, and earlier if the display is late.
            offset = self.studio.sync_offset / 1000
            ago, ago_ours = max(0.0, -offset), max(0.0, self.lag - offset)
            sound = self.mixer.picture(PIECE // 4, now, ago, ago_ours)
            when = now + (self.lag - ago_ours if self._ours and self.lag else -ago)         # the clock adds what somebody has chosen by itself
        if self.beat is not None and (self.source is not None or self.invent):
            self.beat.hear(sound, when)
        engine.hear(sound, self.loudness.gain(engine.loudness(sound), dt), fps, sensitivity)

    # -- for the controls -----------------------------------------------------------------------
    @property
    def clicking(self):
        return self._clicking

    def seal(self):
        """Different whenever ``channels``, ``outputs`` or ``status`` are. Asking for this needs no time and no lock."""
        bluetooth = self.bluetooth
        return (self.sounds.changes, self.quiet, tuple(self.found), tuple(self.speakers), self.heard, tuple(self._lines), tuple(self._players), tuple(number for number in list(self._failed) if self.failed(number)),
                self._clicking, bool(bluetooth and bluetooth.ready), bluetooth.visible if bluetooth else 0, tuple(bluetooth.paired) if bluetooth else (), self.turned_down, len(self.studio.computers))

    def channels(self):
        """Everything at the mixer, in its order: also devices that are not there now, because they keep their places.

        ``picture``: whether it moves the picture because somebody wants that, or because it is the best while nobody has
        chosen. ``instead``: it only does so until one is back that somebody has chosen.
        """
        with self._lock:
            found, chosen = {sound.id: sound for sound in self.found}, self.heard if self.sounds.auto else self.sounds.chosen
            places = [number for number in self.sounds.places] + [number for number, sound in found.items() if number not in self.sounds.places and sound.kind == "inside"]
            return [{
                "place": place, "id": number, "name": found[number].name if number in found else self.sounds.names.get(number, "Unknown"), "kind": found[number].kind if number in found else _kind(number),
                "there": number in found, "open": number in self._lines, "rests": number in found and found[number].kind in RESTING and number not in self._lines and not self.failed(number), "failed": self.failed(number), **self.sounds.channel(number),
                "turned_down": number in self.turned_down, "picture": number in chosen, "instead": number in self.heard and number not in chosen,
            } for place, number in enumerate(places) if number]

    def outputs(self):
        with self._lock:
            on = self.sounds.outputs(self.speakers)
            return [{"id": device, "name": name, "on": device in on, "open": device in self._players, "failed": self.failed(device), "waits": device in on and device not in self._players and not self.failed(device),
                     **self.sounds.way(device)} for device, name, *_ in self.speakers]

    def missing(self):
        """The names of what somebody has chosen for the picture while none of it is there, and nothing otherwise."""
        with self._lock:
            chosen = self.sounds.chosen
            return "" if not chosen or set(chosen) & self._lines.keys() else self._names(chosen) or "your input"        # settings from before the mixer have no names

    def meters(self):
        """What moves all the time: [left, right, how much the compressor holds it back, how often it was too loud] for each input and output, and the sum."""
        def read(meter):
            return [round(meter.peak[0], 4), round(meter.peak[1], 4), round(meter.held, 3), meter.clips]
        with self._lock:
            if self._over:
                return {}
            heard, played, total = self.mixer.meters()
            return {"in": {line.id: read(heard[line.place]) for line in self._lines.values()}, "out": {line.id: read(played[line.place]) for line in self._players.values()},
                    "sum": [round(number, 4) for number in (*(total[:2] if self._sounds() else (0, 0)), *total[2:])], "picture": round(self.loudness.level, 3)}

    def loud(self):
        """{input or output: (left, right, how often it was too loud)}, for the menu at the projection, with "master" for everything together."""
        self.looked()
        heard, played, total = self.mixer.meters()
        lines = [(line, heard) for line in list(self._lines.values())] + [(line, played) for line in list(self._players.values())]
        return {line.id: (*meters[line.place].peak, meters[line.place].clips) for line, meters in lines} | {"master": (*total[:2], 0) if self._sounds() else (0.0, 0.0, 0)}

    def _sounds(self):
        """Whether anything comes out at all."""
        return any(not self.sounds.way(device)["mute"] for device in list(self._players))

    @property
    def no_phones(self):
        """Why no phone can connect, or nothing if they can."""
        return "No Bluetooth found" if not self.bluetooth else "" if self.bluetooth.ready else self.bluetooth.why

    def phones(self):
        """All phones that know the studio, as (address, name, whether it is connected, whether it can send its music)."""
        ready = {sound.id for sound in self.found if sound.kind == "phone"}
        return [(address, name, on, f"phone:{address}" in ready) for address, name, on in (list(self.bluetooth.paired) if self.bluetooth else ())]

    def status(self):
        studio, bluetooth, trouble = self.studio, self.bluetooth, self.trouble()
        return {
            "now": self.source.input._asdict() if self.source else None, "auto": self.sounds.auto, "wanted": studio.input,
            "strangers": [{"id": sound.id, "name": sound.name} for sound in self.found if sound.kind == "computer" and sound.id not in studio.computers],
            "channels": self.channels(), "outputs": self.outputs(), "usual": self.sounds.out is None, "master": self.sounds.master, "clicks": self._clicking,
            "missing": self.missing(), "no_phones": self.no_phones, "visible": bluetooth.visible if bluetooth else 0,
            "phones": [{"id": address, "name": name, "on": on, "plays": plays, "turned_down": f"phone:{address}" in self.turned_down} for address, name, on, plays in self.phones()],
            "quiet": self.quiet, "advice": self.advice, "trouble": {"text": trouble.text, "end": trouble.end} if trouble else None,
        }

    def forget(self, address):
        """A phone is not known any more, and leaves the mixer as well. Returns whether that worked."""
        if not (self.bluetooth and self.bluetooth.forget(address)):
            return False
        self.sounds.forget(f"phone:{address}")
        self.look()
        return True

    def close(self):
        self._over = True
        self._asked.set()
        if self._worker is not None:
            self._worker.join(LEAVE)
        for service in (self.bluetooth, self.link):
            if service:
                service.close()
        with self._lock:
            ended = [self._close(line) for line in list(self._lines.values())] + [self._hush(line) for line in list(self._players.values())]
            self.mixer.close()
        for program in ended:
            program.close()


def _kind(number):
    """What a device was that is not there now, from its id."""
    kind = number.partition(":")[0]
    return kind if kind in ("computer", "phone", "inside") else "line"
