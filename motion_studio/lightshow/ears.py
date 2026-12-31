"""The hearing of the light show: finds everything that can give it music, brings all of it to the mixer, and gives the show what it follows.

What the show follows is up to somebody at the mixer, see sounds.py: one input as it comes in,
or everything that is played as loud as each of them is there. While nobody has chosen, it is the
best one that has something to hear: a computer that somebody has let in, then a phone, then
anything with a cable, and the simple microphone of a webcam comes last. What the Raspberry Pi
plays itself is only used if somebody wants that, because listening to it takes some of its power.

What there is to do about each input and output depends on what it is and how it is set. That is
decided in ``channels`` and ``outputs``, for the page, the projection and TouchOSC together.
"""

from collections import namedtuple
import logging
import math
import os
from pathlib import Path
import threading
import time

from ..settings import beside
from .bluetooth import Bluetooth, connections
from .link import Link
from .soundmix import OUTPUTS, RATE, Mixer
from .sounds import MASTER, MIX, OFF, SIDES, WAY, on_meter, times, useful
from .sources import APPS, DEAF, PATIENT, PIECE, STOCK, Input, Music, ahead, clicks, displays, others_play, play_test, player, record, sound_inputs, speakers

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
LINGER, BRIEF = 30.0, 4.0       # seconds that an output stays open while nothing comes that it could play, and while nobody wants to hear anything there, or after somebody has switched it off, who may switch it on again. A player needs a tenth of a processor even then
LEAVE = 2.0                     # seconds that the end waits for the search, which may be asking a program
KINDS = "computer", "phone", "line", "camera"
RESTING = "line", "camera"      # microphones and cables rest while nobody needs them. A webcam that is awake for nothing takes much of the power that a Raspberry Pi has
LOOKED = 10.0                   # seconds that all of them stay awake after somebody has looked at their meters
MUSIC_ON, TURN_UP = "Is the music on, and the level up?", "Its own volume is 0: turn it up there"        # what to do about one that is silent, and about a phone that has turned itself down
NONE_FOUND = "No audio input. The visuals move to music of their own."

WORDS = {"computer": "Network", "phone": "Bluetooth", "line": "Cable", "camera": "Microphone", "inside": "Raspberry Pi", "hdmi": "HDMI", "jack": "3.5 mm", "usb": "USB", "bluetooth": "Bluetooth", "": ""}     # what is told about each kind
ALL = "Everything in the mix"

Heard = namedtuple("Heard", "input")            # what the show follows. Several of them have their names together
Trouble = namedtuple("Trouble", "text short end act")       # why nothing can be heard although everything is there: the reason, the same in few words and in fewer, what a button that ends it is called, and what that does


class Line:
    """Something that is open at the mixer: an input or an output, and the program that serves it."""

    def __init__(self, number, place, program, wanted=0.0):
        self.id, self.place, self.program = number, place, program
        self.fed, self.wanted = 0.0, wanted          # when somebody has brought sound for it, and when an output was last on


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
    """Changes whenever a sound device comes or goes, also headphones with Bluetooth and a plug at HDMI, and when somebody chooses another output for all apps, such as in Pi Home. WirePlumber writes that down."""
    try:
        cards = Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        cards = ""
    try:
        chosen = (Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "wireplumber/default-nodes").stat().st_mtime_ns
    except OSError:
        chosen = 0
    return cards, chosen, connections(), displays()


class Ears:
    """``studio.sounds`` says what somebody has set. ``listen`` is called for each frame."""

    def __init__(self, studio, *, invent=False):
        """``invent``: do not look for anything. The visuals move to music that is made up."""
        self.studio, self.invent, self.loudness = studio, invent, Loudness()
        self.sounds, self.mixer = studio.sounds, Mixer()
        self.source, self.heard, self._music = None, (), None           # what the show follows, and the ids of that
        self._mixed = False             # whether that is several of them, as loud as each is in the mix. One alone is heard as it comes in
        self.others = False             # whether another app plays on the Raspberry Pi. Only somebody who looks at the mixer wants to know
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
        self._seen_trouble = self._seen_choices = None, None            # the answers of ``trouble`` and ``choices``, and for what they were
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
        cables, known, changed, looked, asked = [], None, 0.0, 0.0, 0.0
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
                if self._watching(now) and now - asked > APPS and any(sound.kind == "inside" for sound in self.found):
                    asked, self.others = now, others_play()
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
        """Open what has come, close what has gone, and see what the show follows. Programs start and end outside of the lock, because that may take a while."""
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
            if sound.kind in RESTING and (sound.id not in needed or self._off(sound)):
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

    def _off(self, sound):
        """Whether somebody has switched a room microphone off. Then it is not even open."""
        return sound.kind == "camera" and self.sounds.channel(sound.id)["mute"]

    def _useful(self, sound):
        """Whether an input should be open. A computer that nobody has let in yet has to wait: anybody in the network could send something."""
        if sound.kind == "computer":
            return sound.id in self.studio.computers
        if sound.kind == "inside":
            return self.shows_others
        return not self._off(sound)

    @property
    def shows_others(self):
        """Whether what other apps play has a place at the mixer: while there is something, for somebody who looks, or because the show follows it."""
        return "inside" in self.sounds.chosen or self.others and self._watching(time.monotonic())

    def _watching(self, now):
        """Whether somebody sees the meters."""
        return now - self._looked < LOOKED

    def _candidates(self):
        """What the show may follow by itself, the best first. If something is played alone, it is that."""
        inputs = sorted((sound for sound in self.found if sound.kind in KINDS and self._useful(sound)), key=lambda sound: KINDS.index(sound.kind))
        alone = self._alone()
        return [sound for sound in inputs if sound.id in alone] or inputs

    def _wanted(self):
        """The ids of what somebody has chosen for the show. None of them may be there."""
        return {sound.id for sound in self.found if self._useful(sound) and self.sounds.plays(sound.id)} if self.sounds.mix else set(self.sounds.chosen)

    @property
    def _follows(self):
        """Whether the show follows anything. Settings from before there was a choice at the top may say that it does not."""
        return bool(self.sounds.auto or self.sounds.mix or self.sounds.chosen)

    def _needed(self, now):
        """The ids of the microphones and cables that somebody needs now. All others rest."""
        sounds, inputs = self.sounds, [sound for sound in self.found if sound.kind in RESTING]
        if self._watching(now):
            return {sound.id for sound in inputs}
        wanted, works = self._wanted(), {sound.id for sound in self.found if self._useful(sound) and not self.failed(sound.id)}
        needed = {sound.id for sound in inputs if sound.id in wanted or sounds.plays(sound.id)}
        if not self._follows or works & wanted:
            return needed
        # The best one is looked for. Those that come after it only matter once it is silent.
        order = [sound.id for sound in self._candidates()]
        line = self._lines.get(self.heard[0]) if len(self.heard) == 1 else None
        if line is not None and self.mixer.meters()[0][line.place].quiet < QUIET and line.id in order:
            order = order[:order.index(line.id) + 1]
        return needed | set(order)

    def looked(self):
        """Somebody looks at the meters, so everything has to be awake."""
        now = time.monotonic()
        asleep, self._looked = not self._watching(now), now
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
        awake = self._used and now - self._used < (LINGER if loud else BRIEF)
        wanted, there = self.sounds.outputs(self.speakers)[:OUTPUTS] if awake else [], {speaker.id for speaker in self.speakers}
        for line in list(self._players.values()):
            over = played[line.place].over
            if line.id in wanted:
                line.wanted = now
            just_off = awake and line.id in there and now - line.wanted < LINGER and len({*wanted, *self._players}) <= OUTPUTS        # it fades out, and is there at once if somebody wants it back
            if over or line.id not in wanted and not just_off:
                if over:
                    log.warning("%s does not play", line.id)
                    self._fail(line.id, now)
                ended.append(self._hush(line))
        return ended, [device for device in wanted if device not in self._players and self._failed.get(device, 0) <= now]

    def _loud(self):
        """What is open and should be heard at the speakers."""
        return [line for line in self._lines.values() if self.sounds.plays(line.id)]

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
                line = self._players[device] = Line(device, next(place for place in range(OUTPUTS) if place not in taken), program, now)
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

    # -- what the show follows -----------------------------------------------------------------
    def _playing(self):
        """The inputs that should be heard at the speakers and are there, also those that still rest."""
        return [sound.id for sound in self.found if self.sounds.plays(sound.id) and not self.failed(sound.id) and (sound.id in self._lines or sound.kind in RESTING)]

    def _alone(self):
        """The inputs whose Solo is on. All others are silent at the speakers then. It only counts while that one is played itself."""
        return [number for number in self._playing() if self.sounds.channel(number)["solo"]]

    def _best(self):
        """The one that the show follows while nobody has chosen."""
        inputs = [sound for sound in self._candidates() if sound.id in self._lines]
        now, (heard, _, _) = next((sound for sound in inputs if (sound.id,) == self.heard), None), self.mixer.meters()
        for sound in inputs:
            meter = heard[self._lines[sound.id].place]
            if sound is now and meter.quiet < QUIET or sound is not now and (meter.lively > LIVELY or now is None and meter.quiet < QUIET):
                return sound
        return now or next(iter(inputs), None)

    def _choose(self):
        sounds, wanted = self.sounds, self._wanted()
        heard = [sound for sound in self.found if sound.id in wanted and sound.id in self._lines]
        self._mixed = bool(heard) and (sounds.mix or len(wanted) > 1)
        if not heard and self._follows:         # what somebody has chosen is not there, so the best takes its place
            best = self._best()
            heard = [best] if best else []
        ids = tuple(sound.id for sound in heard)
        if ids != self.heard:
            if not set(ids) & set(self.heard):          # one more in the mix is no other music
                self.loudness = Loudness()
                if self.beat is not None:
                    self.beat.forget()
            self.heard = ids
            if ids:
                log.info("listening to %s", " + ".join(sound.name for sound in heard))
        self.source = Heard(Input("+".join(ids), " + ".join(sound.name for sound in heard), heard[0].kind)) if heard else None
        self._idle = not heard and self._follows and not self._clicking
        self._ours = self._clicking or bool(heard) and sounds.plays(heard[0].id)
        self.lag = self._late()
        if self.link is not None:
            self.link.chosen = frozenset(number for number in self._lines if number in self.studio.computers and (sounds.auto or number in ids or sounds.plays(number) or sounds.mix and not self._mixed))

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
                for name in ("low_cut", "bass", "middle", "middle_at", "treble", "solo", "voice"):
                    setattr(strip, name, own[name])
                strip.even, strip.gate = own["even"] / 100, 0.0 if own["gate"] <= -80 else 10 ** (own["gate"] / 20)
                strip.picture, strip.speaker = (1 + self._mixed) * (line.id in self.heard), self.sounds.plays(line.id)
            on = self.sounds.outputs(self.speakers)
            for line in self._players.values():
                own, way = self.sounds.way(line.id), self.mixer.ways[line.place]
                way.level, way.mute, way.side, way.late = times(own["level"]), line.id not in on, SIDES.index(own["side"]), round((own["late"] / 1000 + max(0.0, self._wait(line.id))) * RATE)
            self.mixer.settle()

    def follow(self, what):
        """The show follows this from now on: the id of an input, ``MIX``, or "" for the best. Whoever chooses a microphone that is off wants it on."""
        if any(sound.id == what and self._off(sound) for sound in self.found):
            self.sounds.set(what, mute=False)
        self.sounds.listen(*filter(None, [what]))
        self._soon()

    def show(self, number, on):
        """The show follows one input more, or one less, for control surfaces that ask for that."""
        self.sounds.show(number, on, self.heard)
        self._soon()

    def lead(self, on):
        """The show follows the best input, or again what somebody had chosen before."""
        sounds = self.sounds
        again = [number for number in sounds.before if number == MIX or number in sounds.names] or self.heard
        if on or sounds.auto and again:
            sounds.listen(*() if on else again)
            self._soon()

    def choices(self):
        """What the show can follow, in the order in which people see it: {"id", "name", "on", "there"}. What somebody has chosen is among it also while it is not there. Nothing while there is nothing to choose, because all of it would be the same."""
        seal = self.seal()
        if seal != self._seen_choices[0]:       # the menus ask in every frame
            self._seen_choices = seal, self._find_choices()
        return self._seen_choices[1]

    def _find_choices(self):
        with self._lock:
            sounds, chosen = self.sounds, self.sounds.chosen
            there = [{"id": one["id"], "name": one["name"], "on": chosen == [one["id"]], "there": True} for one in self.channels()]
            gone = [{"id": number, "name": self._names([number]) or "Your input", "on": True, "there": False} for number in chosen if len(chosen) == 1 and all(number != one["id"] for one in there)]
            several = [{"id": "+", "name": self._names(chosen), "on": True, "there": True}] if len(chosen) > 1 else []
            mix = [{"id": MIX, "name": ALL, "on": sounds.mix, "there": True}] if sounds.mix or len(self._playing()) > 1 else []
            if len(there) < 2 and (sounds.auto or len(chosen) == 1 and not gone):
                return []
            return [{"id": "", "name": "Automatic", "on": sounds.auto, "there": True}, *there, *gone, *several, *mix]

    def turn(self, by):
        """The show follows the next one of these choices, or the one before. Returns its name."""
        choices = [one for one in self.choices() if one["id"] != "+"]
        wanted = beside([one["id"] for one in choices], next((one["id"] for one in choices if one["on"]), ""), by, around=True)
        self.follow(wanted)
        return next(one["name"] for one in choices if one["id"] == wanted)

    @property
    def hint(self):
        """What that choice means, in a few words."""
        sounds, chosen = self.sounds, self.sounds.chosen
        return "" if not self.choices() else ("The best input that has music." if sounds.auto else "As loud as each of them is at the speakers." if sounds.mix else "Choose what it should follow." if not chosen else "It takes over again as soon as it is back." if self.missing() and not any(sound.id in chosen for sound in self.found)
                else "As it comes in, whatever its fader does." if len(chosen) == 1 else "As loud as each of them is at its fader.")

    @property
    def silence(self):
        """Why the speakers have nothing to play, and what somebody can do about it. Nothing if there is something."""
        if self._playing() or not self.speakers:
            return ""
        if any(one["button"] == "speaker" for one in self.channels()):
            return "Nothing is played. Switch on Speakers at an input to hear it."
        return "Nothing is played: the microphone only listens for the show. Connect a phone or a computer to hear music here." if self.found else "Nothing is played. Connect a phone or a computer to hear music here."

    def _kind(self, number):
        """What an input is that is there."""
        return next((sound.kind for sound in self.found if sound.id == number), "line")

    def play(self, number, on):
        """The button of an input: whether it comes out of the speakers, and whether a microphone that only listens is on."""
        own = self.sounds.channel(number)
        if self._kind(number) == "camera" and not (own["speaker"] or own["voice"]):
            self.sounds.set(number, mute=not on)
        else:
            self.sounds.set(number, speaker=on, **{} if on else {"solo": False})

    def set(self, number, **changes):
        """Change something of an input. A room microphone that is a voice comes out of the speakers. Raises ValueError."""
        if "voice" in changes and self._kind(number) == "camera":
            changes["speaker"] = changes["voice"]
        self.sounds.set(number, **changes)

    def restore(self, number):
        """An input as it was in the beginning. What its buttons do stays, but a room microphone only listens then."""
        if self._kind(number) == "camera":
            self.sounds.set(number, speaker=False)
        self.sounds.restore(number)

    def _names(self, numbers):
        """The names of some inputs, in the order of all of them."""
        names = {**{sound.id: sound.name for sound in self.found}, **self.sounds.names}
        return " + ".join(name for number, name in names.items() if number in numbers)

    # -- why nothing can be heard ------------------------------------------------------------------
    def _watch(self, now):
        """See whether what the show follows has been too quiet for that for a while. Silent is only what no meter shows. What somebody has set is another reason, see ``trouble``."""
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
        """What to do when what the show follows is too quiet."""
        return f"{TURN_UP}." if len(self.heard) == 1 and self.heard[0] in self.turned_down else MUSIC_ON

    def trouble(self):
        """What somebody has set that keeps the show or the speakers silent, as a ``Trouble``. None if it is nothing like that."""
        seal = self.seal()
        if seal != self._seen_trouble[0]:       # the menus ask in every frame
            self._seen_trouble = seal, self._find_trouble()
        return self._seen_trouble[1]

    def _find_trouble(self):
        with self._lock:
            sounds, playing = self.sounds, self._playing()
            off = next((sound for sound in self.found if self._off(sound) and (not sounds.chosen or sound.id in sounds.chosen)), None) if self._follows and not self.heard and not self._candidates() else None
            if off:
                return Trouble(f"{off.name} is off", ("Microphone off", "Mic off", "Off"), "Switch it on", lambda: sounds.set(off.id, mute=False))
            return (self._silenced(self.heard) if self._mixed else None) or (self._closed() if playing or self._clicking else None) or self._silenced(playing)

    def _silenced(self, numbers):
        """Why none of some inputs can be heard in the mix."""
        sounds, alone = self.sounds, self._alone()
        sounding = [number for number in numbers if not alone or number in alone or not sounds.plays(number)]

        def every(which, **changes):
            return lambda: [sounds.set(number, **changes) for number in which]
        if not numbers or any(sounds.channel(number)["level"] > OFF for number in sounding):
            return None
        if sounding:
            return Trouble(f"Level is off: {self._names(sounding)}", ("Level is off", "No level"), "Set it to 0 dB", every(sounding, level=0))
        return Trouble(f"Solo is on: {self._names(alone)}", ("Solo is on", "Solo on"), "End Solo", every(alone, solo=False))

    def _closed(self):
        """Why nothing comes out, although an input should be heard at the speakers."""
        sounds, on = self.sounds, self.sounds.outputs(self.speakers)
        if not self.speakers:
            return None
        if not on:
            return Trouble("All outputs are off", ("Outputs off", "All off"), "Switch one on", lambda: sounds.as_usual(self.speakers))
        if all(sounds.way(device)["level"] <= OFF for device in on):
            names = " + ".join(speaker.name for speaker in self.speakers if speaker.id in on)
            return Trouble(f"Level is off: {names}", ("Level is off", "No level"), "Set it to 0 dB", lambda: [sounds.set_way(device, level=0) for device in on])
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
        return "" if self.invent or self.source is not None or not self._follows else NONE_FOUND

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
                self.shows_others, self._clicking, bool(bluetooth and bluetooth.ready), bluetooth.visible if bluetooth else 0, tuple(bluetooth.paired) if bluetooth else (), self.turned_down, len(self.studio.computers))

    def channels(self):
        """Everything at the mixer that is there, in its order, and what there is to do about it.

        ``place``: its number at the mixer, which it keeps. ``button``: what its button is about, "speaker" for something that can
        be heard, "on" for a room microphone that only listens, or nothing. ``on``: whether that is lit. ``fader``: its level
        does something now. ``solos``: there is somebody to play alone against. ``details``: what else does something now, see
        ``useful``. ``changed``: any of that is not as in the beginning. ``leads``: the show follows it now. ``picture``: somebody
        wants that. ``state`` and ``mood``: how it is, in a few words, and whether that is "good", "bad" or neither.
        """
        with self._lock:
            sounds, found, playing = self.sounds, {sound.id: sound for sound in self.found}, self._playing()
            chosen, alone, out = self.heard if sounds.auto or sounds.mix else sounds.chosen, self._alone(), bool(sounds.outputs(self.speakers))
            numbers = [*sounds.places, *(number for number, sound in found.items() if number not in sounds.places and sound.kind == "inside")]
            strips = []
            for place, number in enumerate(numbers):
                if number not in found or number == "inside" and not self.shows_others:
                    continue
                sound, own, first = found[number], sounds.channel(number), sounds.first(number)
                plays, voice, off, works = sounds.plays(number), own["voice"] or sound.kind == "camera" and own["speaker"], self._off(sound), not self.failed(number)
                fader = works and (plays and (out or sounds.mix) or len(chosen) > 1 and number in chosen)           # without any output, only the show can hear it
                room = sound.kind == "camera" and not voice
                strip = {
                    "place": place, "id": number, "name": sound.name, "kind": sound.kind, "about": WORDS[sound.kind], **own, "speaker": plays, "voice": voice,
                    "open": number in self._lines, "rests": sound.kind in RESTING and number not in self._lines and not off and not self.failed(number), "failed": not works, "turned_down": number in self.turned_down,
                    "button": "" if number == "inside" else "on" if room else "speaker", "on": not off if room else plays, "fader": fader, "solos": fader and plays and (len(playing) > 1 or own["solo"]),
                    "leads": number in self.heard, "picture": number in chosen,
                }
                strip["details"] = useful(sound.kind, own | {"voice": voice}, first, fader=fader, voice=out or voice if sound.kind == "camera" else plays and out and len(playing) > 1) if works and not off else []
                strip["changed"] = any(strip[name] != first[name] for name in strip["details"])
                strip["state"], strip["mood"] = self._state(strip, off=off, silent=plays and bool(alone) and number not in alone)
                strips.append(strip)
            return strips

    def _state(self, strip, *, off, silent):
        """How an input is, in a few words, and whether that is good or bad."""
        chosen = self.sounds.chosen
        for true, says, mood in (
            (strip["failed"], "Not working", "bad"), (off, "Hears nothing", ""), (strip["turned_down"], "Its own volume is\u00a00", "bad"), (silent, "Silent: Solo is on elsewhere", "bad"),
            (strip["fader"] and strip["level"] <= OFF, "Level is off", "bad"),
            (strip["leads"], "The show follows this" if not chosen or strip["id"] in chosen else "The show follows this for now", "good"),
            (strip["button"] == "speaker" and not strip["speaker"], "Not on the speakers", ""),
        ):
            if true:
                return says, mood
        return "", ""

    def outputs(self):
        """The same for everything that sound can come out of."""
        with self._lock:
            sounds, on, plays = self.sounds, self.sounds.outputs(self.speakers), bool(self._playing()) or self._clicking
            ways = []
            for speaker in self.speakers:
                own, lit = sounds.way(speaker.id), speaker.id in on
                fader = lit and plays and not self.failed(speaker.id)           # without anything to play, none of that does anything
                details = [name for name in ("side", "late") if fader and (name == "side" or len(on) > 1 or own[name] != WAY[name].default)]
                ways.append({
                    "id": speaker.id, "name": speaker.name, "kind": speaker.kind, "about": WORDS[speaker.kind], **own, "on": lit, "fader": fader, "open": speaker.id in self._players, "failed": self.failed(speaker.id), "details": details,
                    "waits": (waits := lit and speaker.id not in self._players and not self.failed(speaker.id)),
                    "changed": any(own[name] != WAY[name].default for name in details),
                    "state": "Not working" if self.failed(speaker.id) else "" if not lit else "Nothing to play" if not plays else "Level is off" if own["level"] <= OFF else "Waiting for sound" if waits else f"{own['late']} ms later" if own["late"] else "",
                    "mood": "bad" if self.failed(speaker.id) or fader and own["level"] <= OFF else "",
                })
            return ways

    @property
    def shows_master(self):
        """Whether one fader for all outputs does anything that the only one does not do itself."""
        on = self.sounds.outputs(self.speakers)
        return (len(on) > 1 or bool(on) and self.sounds.master != MASTER.default) and (self._clicking or bool(self._playing()))

    @property
    def usual(self):
        """The names of the outputs that all apps have, and whether those are the ones that play here."""
        ids = self.sounds.usual(self.speakers)
        return " + ".join(speaker.name for speaker in self.speakers if speaker.id in ids), self.sounds.out is None and set(self.sounds.outputs(self.speakers)) == set(ids)

    def away(self):
        """What is not connected now and has a place at the mixer, as (id, name). Its settings wait for it. Phones that can be forgotten are among the phones already."""
        with self._lock:
            there = {sound.id for sound in self.found} | {f"phone:{address}" for address, *_ in self.phones()}
            return [(number, self.sounds.names.get(number, "Unknown")) for number in self.sounds.places if number and number != "inside" and number not in there]

    def moves(self):
        """What the show follows now, in a sentence, and whether that is something to look after."""
        trouble, now, missing = self.trouble(), self.source.input.name if self.source else "", self.missing()
        if trouble and not now:
            return f"{trouble.text}.", True
        if self.quiet:
            return f"{self.quiet}. {self.advice}", True
        if missing:
            off = any(self._off(sound) for sound in self.found if sound.id in self.sounds.chosen)
            return f"{missing} is off. Now: {now}" if off else f"Now: {now}, until {missing} is back" if now else f"Until {missing} is back, the visuals move to music of their own.", True
        if not self._follows:
            return "The show follows nothing.", True
        return (f"{'Now' if self.choices() else 'The show follows'}: {now}", False) if now else ("Nothing is connected, so the visuals move to music of their own.", False)

    def missing(self):
        """The names of what somebody has chosen for the show while none of it is there, and nothing otherwise."""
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
        on = self.sounds.outputs(self.speakers)
        return any(device in on for device in list(self._players))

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
        usual, as_usual = self.usual
        return {
            "now": self.source.input._asdict() if self.source else None, "follow": self.choices(), "auto": self.sounds.auto, "says": self.moves()[0], "hint": self.hint, "silence": self.silence,
            "strangers": [{"id": sound.id, "name": sound.name} for sound in self.found if sound.kind == "computer" and sound.id not in studio.computers],
            "channels": self.channels(), "outputs": self.outputs(), "away": [{"id": number, "name": name} for number, name in self.away()], "master": self.sounds.master, "sum": self.shows_master,
            "usual": {"name": usual, "on": as_usual, "home": any(speaker.usual for speaker in self.speakers)}, "clicks": self._clicking,
            "no_phones": self.no_phones, "visible": bluetooth.visible if bluetooth else 0,
            "phones": [{"id": address, "name": name, "on": on, "plays": plays, "turned_down": f"phone:{address}" in self.turned_down} for address, name, on, plays in self.phones()],
            "quiet": self.quiet, "trouble": {"text": trouble.text, "end": trouble.end} if trouble else None,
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
