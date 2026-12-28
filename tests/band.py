"""Invented sound devices that play invented music, for the tests, the pictures of the documentation and the benchmarks. Nobody hears them."""

import time
from types import SimpleNamespace

import numpy as np

from motion_studio.lightshow import ears as hearing
from motion_studio.lightshow.ears import TEND
from motion_studio.lightshow.soundmix import PIECE, RATE, Mixer
from motion_studio.lightshow.sources import INSIDE, Input, Music, Speaker

LINE, WEBCAM, LAPTOP = Input("line", "USB sound card", "line"), Input("webcam", "HD Webcam", "camera"), Input("computer:1", "DJ laptop", "computer")
PHONE, OWN = Input("phone:AA", "Living room phone", "phone"), Input("inside", INSIDE, "inside")
EVERYTHING = LINE, WEBCAM, LAPTOP, PHONE, OWN
SPEAKERS = Speaker("hdmi", "TV or monitor", usual=True, kind="hdmi"), Speaker("jack", "Audio jack", kind="jack")
AT_ONCE = 8                     # pieces of 5 ms
HOW_LOUD = {"line": 0.8, "camera": 0.12, "computer": 0.9, "phone": 0.6, "inside": 0.3}


def two_phones():
    """Bluetooth with a phone that plays, and a tablet that is away."""
    return SimpleNamespace(ready=True, visible=0, turned_down=frozenset(), paired=[("AA", PHONE.name, True), ("BB", "Tablet", False)], inputs=[PHONE], look=lambda: None, again=lambda: None, close=lambda: None, show=lambda _on: True, forget=lambda _address: True)


class Program:
    """Takes the place of arecord and aplay."""

    file = -1

    def __init__(self, what):
        self.what = what

    def look(self, _now):
        pass

    def close(self):
        pass


class Band:
    """Plays into the mixer of a studio for as long as somebody calls ``play``."""

    def __init__(self, ears, inputs=EVERYTHING, speakers=SPEAKERS):
        ears.mixer.close()
        hearing.record = hearing.player = Program
        self.ears, ears.mixer = ears, Mixer(alone=True)
        ears.link = SimpleNamespace(chosen=frozenset(), close=lambda: None)
        ears.found, ears.speakers, ears.others = list(inputs), list(speakers), OWN in inputs
        self._music, self._rest, self._played, self._tended = {}, 0.0, 0, 0.0
        self.soft = {}                  # how loud one of them is, from 0 to 1, by its id
        for sound in inputs:
            if sound.kind == "computer":
                ears.studio.computers[sound.id] = sound.name
        self.play(0.6)

    def _of(self, sound):
        """Its music, as loud as such a device is."""
        if sound.id not in self._music:
            tune = np.frombuffer(Music(seed=len(self._music) + 3)._sound, "<i2")[:RATE * 8]         # four seconds, and the first of them once more
            self._music[sound.id] = np.tile(tune * HOW_LOUD[sound.kind], 2).astype("<i2").tobytes()
        return self._music[sound.id]

    def play(self, seconds):
        self._rest += seconds * RATE / PIECE
        devices = {sound.id: sound for sound in self.ears.found}
        while self._rest >= 1:
            pieces = min(int(self._rest), AT_ONCE)
            self._rest -= pieces
            if self._played >= self._tended:
                self._tended = self._played + TEND * RATE / PIECE
                self.ears.tend(time.monotonic())
            for line in [line for line in self.ears._lines.values() if line.id in devices]:
                music = self._of(devices[line.id])
                at = self._played * PIECE * 4 % (len(music) // 2)
                piece = music[at:at + pieces * PIECE * 4]
                if line.id in self.soft:
                    piece = (np.frombuffer(piece, "<i2") * self.soft[line.id]).astype("<i2").tobytes()
                self.ears.mixer.feed(line.place, piece)
            self._played += pieces
            self.ears.mixer.step(pieces, time.monotonic())
