"""The hearing of the light show: finds everything that can give it music, and listens to one of them.

What somebody has chosen comes first. Otherwise it is a computer that somebody
has chosen before, then a phone, then anything with a cable, and the simple
microphone of a webcam comes last.
"""

import logging
import math
from pathlib import Path
import threading
import time

from .bluetooth import Bluetooth
from .link import Link
from .sources import Computer, Music, Phone, Recorder, play_test, sound_inputs, speakers

log = logging.getLogger(__name__)

LOUD = 36.0                     # how loud music gets on average, of 128. That leaves room for its beats.
MOST_GAIN = 1500.0              # any more would turn the noise of a quiet room into a show
NOISE, FULL = 0.006, 0.2        # the ends of the scale for ``level``
SETTLED = 5.0                   # seconds after which everything knows a new sound card
LOOK, REST = 2.0, 5.0           # seconds between two searches, and until an input that has failed is tried again
KINDS = "computer", "phone", "line", "camera"
NONE_FOUND = "No audio input. The visuals move to music of their own."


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
    """Changes whenever a sound device comes or goes."""
    try:
        return Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


class Ears:
    """``studio`` says what somebody has chosen: ``input``, ``speaker`` and ``computers``. ``listen`` is called for each frame."""

    def __init__(self, studio, *, invent=False):
        self.studio, self.invent, self.loudness = studio, invent, Loudness()
        self.source, self._music, self._failed = None, None, {}  # inputs that did not work, and until when they are left alone
        self.found, self.speakers = [], []
        self.bluetooth = self.link = None
        self.beat = None                # somebody who finds the beat in the sound, with ``hear`` and ``forget``
        self._asked, self._over, self._cards = threading.Event(), False, None
        if not invent:
            self.bluetooth, self.link = Bluetooth(), Link(known=studio.computers, identity=studio.identity)
            self.link.start()
            threading.Thread(target=self._search, daemon=True, name="ears").start()

    # -- searching, in the background ------------------------------------------------
    def _search(self):
        cables, known, changed = [], None, 0.0
        while not self._over:
            try:
                cards = _plugged_in()
                if cards != self._cards:
                    changed = time.monotonic()
                if cards != self._cards or changed and time.monotonic() - changed > SETTLED:    # once more a little later, because PipeWire needs a moment for a new one
                    changed = changed if cards != self._cards else 0.0
                    cables, self.speakers, self._cards = sound_inputs(), speakers(), cards
                self.bluetooth.look()
                computers = self.link.inputs()
                self.found = [*computers, *self.bluetooth.inputs, *cables]
                strangers = {sound.id: sound.name for sound in computers if sound.id not in self.studio.computers}
                for name in (strangers[key] for key in strangers.keys() - (known or set())):
                    self.studio.set_toast(f"{name} can send its sound. Choose it as audio input.", seconds=5.0, quiet=True)
                known = set(strangers)
            except Exception:  # whatever goes wrong with one of them must not stop the search
                log.exception("cannot look for audio inputs")
            self._asked.wait(LOOK)
            self._asked.clear()

    def look(self, *, again=False):
        """Search without waiting. With ``again`` nothing counts as known: cards are listed anew, and what has failed gets another chance."""
        if again:
            self._cards, self._failed = None, {}
        if self.bluetooth is not None:
            self.bluetooth.again()
        self._asked.set()

    def failed(self, number):
        """Whether an input has not worked, and is left alone for a while."""
        return self._failed.get(number, 0) > time.monotonic()

    def test(self):
        """Play two notes where the music of a phone comes out. Returns whether that worked."""
        speaker = self._speaker()
        return bool(speaker) and play_test(speaker)

    @property
    def problem(self):
        return "" if self.invent or self.source is not None else NONE_FOUND

    # -- listening ---------------------------------------------------------------------
    def _best(self, now):
        """The input that should be on."""
        usable = [sound for sound in self.found if self._failed.get(sound.id, 0) <= now]
        for sound in usable:
            if sound.id == self.studio.input:
                return sound
        # A computer that nobody has chosen yet has to wait. Anybody in the network could send something.
        usable = [sound for sound in usable if sound.kind != "computer" or sound.id in self.studio.computers]
        return min(usable, key=lambda sound: KINDS.index(sound.kind), default=None)

    def _open(self, sound):
        if sound.kind == "computer":
            return Computer(sound, self.link)
        if sound.kind == "phone":
            return Phone(sound, self._speaker())
        return Recorder(sound)

    def _speaker(self):
        """Where the music of a phone comes out: as chosen, or else the first one, which is the headphone jack."""
        devices, wanted = [device for device, _ in self.speakers], self.studio.speaker
        return "" if wanted == "off" else wanted if wanted in devices else devices[0] if devices else ""

    def _choose(self, now):
        """Change to a better input if there is one."""
        source, best = self.source, self._best(now)
        same = source is not None and best is not None and source.input.id == best.id and getattr(source, "speaker", None) in (None, self._speaker())
        if same or source is None and best is None:
            return
        self.leave()
        if best is None:
            return
        try:
            self.source = self._open(best)
        except OSError as error:
            log.warning("cannot use %s: %s", best.name, error)
            self._failed[best.id] = now + REST
        else:
            log.info("listening to %s", best.name)
            self.link.chosen = best.id
            self.loudness = Loudness()
            if self.beat is not None:
                self.beat.forget()

    def listen(self, engine, dt, fps, sensitivity=1.0):
        """Give the newest sound to the engine."""
        now = time.monotonic()
        if self.source is not None and not self.source.works:
            log.warning("%s is gone", self.source.input.name)
            # One that has never given any sound is not worth many attempts.
            self._failed[self.source.input.id] = now + (REST if self.source.heard else 60.0)
            self.leave()
            self.look()
        if not self.invent:
            self._choose(now)
        if self.source is None:
            self._music = self._music or Music()
        source = self.source or self._music
        # The picture should move when the music can be heard, and earlier if the display is late.
        ago = 0.0 if source.ahead is None else max(0.0, source.ahead - self.studio.sync_offset / 1000)
        sound = source.listen(dt, ago)
        if self.beat is not None and (self.source is not None or self.invent):
            self.beat.hear(sound, now + (0.0 if source.ahead is None else source.ahead - ago))      # the clock adds what somebody has chosen by itself
        engine.hear(sound, self.loudness.gain(engine.loudness(sound), dt), fps, sensitivity)

    def leave(self):
        if self.source is not None:
            self.source.close()
            self.source = None
            self.link.chosen = ""

    def status(self):
        """For the controls."""
        studio, bluetooth = self.studio, self.bluetooth
        return {
            "now": self.source.input._asdict() if self.source else None, "wanted": studio.input,
            "inputs": [{**sound._asdict(), "known": sound.kind != "computer" or sound.id in studio.computers} for sound in self.found],
            "bluetooth": bool(bluetooth and bluetooth.ready), "visible": bluetooth.visible if bluetooth else 0,
            "phones": [{"id": address, "name": name, "on": on} for address, name, on in (bluetooth.paired if bluetooth else ())],
            "speaker": "off" if studio.speaker == "off" else self._speaker(), "speakers": [{"id": device, "name": name} for device, name in self.speakers],
        }

    def close(self):
        self._over = True
        self._asked.set()
        self.leave()
        for service in (self.bluetooth, self.link):
            if service:
                service.close()
