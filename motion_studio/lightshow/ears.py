"""Where the light show gets its sound: a microphone, that of the webcam, or invented music.

Nothing that the microphone hears is kept or sent anywhere. The last fortieth of
a second is all there ever is of it.
"""

from collections import Counter
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import numpy as np

from .native import WINDOW

log = logging.getLogger(__name__)

RATE = 44100
PIECE = WINDOW * 4              # bytes of a piece of sound: two sides with 16 bits
LOUD = 36.0                     # how loud music gets on average, of 128. That leaves room for its beats.
MOST_GAIN = 1500.0              # any more would turn the noise of a quiet room into a show
NOISE, FULL = 0.006, 0.2        # the ends of the scale for ``level``
RETRY = 5.0                     # seconds between two looks for microphones
DEAF = 1.5                      # seconds without any sound data until it counts as lost


def plugged_in():
    """Changes whenever a sound device comes or goes."""
    try:
        return Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _of_a_camera(card):
    """Whether a sound card belongs to a webcam."""
    return any(Path(f"/sys/class/sound/card{card}/device").resolve().parent.glob("*/video4linux"))


def microphones():
    """The sound inputs of this computer, as (device for arecord, name). The best is the first: a webcam has only a simple microphone."""
    if not shutil.which("arecord"):
        return []
    try:
        listing = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=5, check=False,
                                 env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = re.findall(r"^card (\d+): (\S+) \[(.*?)\], device (\d+):", listing, re.MULTILINE)
    found.sort(key=lambda sound: _of_a_camera(sound[0]))
    seen, named = Counter(), []
    for _, card, name, device in found:
        seen[name] += 1
        named.append((f"plughw:CARD={card},DEV={device}", name if seen[name] == 1 else f"{name} ({seen[name]})"))
    return named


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


class Music:
    """A made-up tune with drums, for demonstrations and for a studio without a microphone."""

    name, works = "", False

    def __init__(self, seed=3):
        rng, seconds = np.random.default_rng(seed), 16
        t = np.arange(RATE * seconds) / RATE
        beat = t % 0.5
        low = np.sin(2 * np.pi * (50 * beat + 14 * (1 - np.exp(-beat * 30)))) * np.exp(-beat * 9)
        notes = np.array([110, 130.8, 164.8, 98, 110, 146.8, 174.6, 123.5])[(t // 2).astype(int) % 8]
        phase = 2 * np.pi * np.cumsum(notes) / RATE
        tune = sum(np.sin(phase * k) / k for k in (1, 2, 3, 4)) * (0.6 + 0.4 * np.sin(2 * np.pi * t / 4))
        lead = np.sin(phase * np.array([4, 5, 6, 8])[(t * 4).astype(int) % 4]) * np.exp(-(t % 0.25) * 8)
        hiss = np.diff(rng.normal(0, 1, len(t) + 1)) * np.exp(-((t + 0.25) % 0.5) * 28)
        part = 0.65 + 0.35 * np.sin(2 * np.pi * t / seconds)
        both = np.stack([low + 0.24 * tune + 0.3 * lead * part + 0.14 * hiss, low + 0.24 * tune + 0.22 * lead + 0.16 * hiss * part])
        self._sound = np.tile((both * 0.4 * 32767).clip(-32768, 32767).T.astype("<i2"), (2, 1)).tobytes()
        self._length, self._at = RATE * seconds, 0.0

    def listen(self, dt):
        self._at = (self._at + dt * RATE) % self._length
        at = int(self._at) * 4
        return self._sound[at:at + PIECE]

    def close(self):
        pass


class Microphone:
    """Reads a sound input through arecord, which never blocks here."""

    def __init__(self, device, name):
        self.device, self.name, self.works, self.heard = device, name, True, False
        self._process = subprocess.Popen(
            ["arecord", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), "--buffer-time=200000", "--period-time=10000"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        os.set_blocking(self._process.stdout.fileno(), False)
        self._rest, self._last = b"", time.monotonic()
        self._sound = bytes(PIECE)

    def listen(self, _dt):
        """The newest piece of sound."""
        now, data = time.monotonic(), self._rest
        while True:
            try:
                fresh = os.read(self._process.stdout.fileno(), 1 << 16)
            except BlockingIOError:
                break
            if not fresh:
                self.works = False  # arecord has ended
                break
            data += fresh
        whole = len(data) // 4 * 4
        if whole:
            self._last, self.heard = now, True
            self._sound = (self._sound + data[:whole])[-PIECE:]
        elif now - self._last > DEAF:
            self.works = False
        self._rest = data[whole:]
        return self._sound

    def close(self):
        self._process.terminate()
        try:
            self._process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._process.stdout.close()


class Ears:
    """Sound for the show, from the microphone if there is one. ``problem`` says what is wrong with it."""

    def __init__(self, invent=False):
        self.invent, self.loudness = invent, Loudness()
        self.source, self._music, self._look_again = None, None, 0.0
        self.found, self.wanted = [], ""        # all microphones, and the device that somebody has chosen
        self._plugged_in, self._mute = "", set()  # what was there at the last look, and devices that have never given any sound

    @property
    def problem(self):
        return "" if self.invent or self.source is not None else "No microphone was found. The show moves to music of its own."

    def listen(self, engine, dt, fps, sensitivity=1.0):
        """Give the newest sound to the engine."""
        now = time.monotonic()
        if self.source is not None and not self.source.works:
            log.warning("the microphone is gone")
            if not self.source.heard:
                self._mute.add(self.source.device)
            self.close()
            self._look_again = now + RETRY
        if not self.invent and now >= self._look_again:
            self._look_again = now + RETRY
            there = plugged_in()
            if there != self._plugged_in:
                self._plugged_in = there
                self._mute.clear()
                self._find()
            elif self.source is None:
                self._find()
        if self.source is None:
            self._music = self._music or Music()
        sound = (self.source or self._music).listen(dt)
        engine.hear(sound, self.loudness.gain(engine.loudness(sound), dt), fps, sensitivity)

    def choose(self, device):
        """Listen to this one, or to the best for "". While it is not plugged in, the best takes its place."""
        self.wanted, self._plugged_in, self._look_again = device, None, 0.0

    def _find(self):
        """Listen to the best microphone, also if a better one than now has been plugged in."""
        self.found = microphones()
        usable = sorted((sound for sound in self.found if sound[0] not in self._mute), key=lambda sound: sound[0] != self.wanted)
        if not usable:
            self._mute.clear()      # perhaps they work the next time
            return
        device, name = usable[0]
        if self.source is not None:
            if self.source.device == device:
                return
            self.close()
        try:
            self.source = Microphone(device, name)
        except OSError as error:
            log.warning("cannot use the microphone %s: %s", name, error)
        else:
            log.info("listening to %s", name)
            self.loudness = Loudness()

    def close(self):
        if self.source is not None:
            self.source.close()
            self.source = None
