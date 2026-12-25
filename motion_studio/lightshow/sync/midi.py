"""MIDI clock: 24 ticks for each beat, and what tells the place in the song.

It comes from a cable, which on Linux is a file, or from a computer in the
network, where Motion Studio Link passes it on. The single ticks come at uneven
times, so the tempo is that of the straight line through the last of them.
"""

from collections import deque
import glob
import logging
import os
import sys
import time

import numpy as np

from .loop import Source

log = logging.getLogger(__name__)

DEVICES = "/dev/snd/midiC*D*"
LOOK = 2.0                      # seconds between two looks for new devices
TICKS = 24                      # for a beat
SOME, MOST = 12, 96             # ticks until the tempo is known, and ticks that are looked at
CLOCK, START, CONTINUE, STOP, POSITION = 0xF8, 0xFA, 0xFB, 0xFC, 0xF2
PAUSE = 0.5                     # seconds without a tick, after which everything begins again


class Ticks:
    """Turns ticks into beats. ``number`` is that of the next tick."""

    def __init__(self, clock, name, detail):
        self.clock, self.name, self.detail = clock, name, detail
        self.number, self.placed, self.playing = 0, False, True  # placed: it is clear where a bar begins
        self._seen = deque(maxlen=MOST)

    def tick(self, now, number=None):
        number = self.number if number is None else number
        if self._seen and (now - self._seen[-1][0] > PAUSE or not 0 < number - self._seen[-1][1] < TICKS):
            self._seen.clear()
        self._seen.append((now, number))
        self.number = number + 1
        if len(self._seen) >= SOME and number % 3 == 0:
            times, numbers = np.array(self._seen).T
            middle, center = times.mean(), numbers.mean()
            spread = ((times - middle) ** 2).sum()
            if spread <= 0:
                return
            pace = float(((times - middle) * (numbers - center)).sum() / spread)
            # The line tells more precisely than the last tick alone where the music is.
            self.clock.report(self.name, (center + (now - middle) * pace) / TICKS, pace * 60 / TICKS, now=now, bar=self.placed, playing=self.playing,
                              quality=min(1.0, len(self._seen) / TICKS), detail=self.detail)

    def go_to(self, number):
        self.number, self.placed = number, True
        self._seen.clear()


class Reader:
    """Understands the bytes of a cable as far as the clock is concerned."""

    def __init__(self, ticks):
        self.ticks, self._position = ticks, None

    def read(self, data, now):
        ticks = self.ticks
        for byte in data:
            if byte == CLOCK:
                ticks.tick(now)
            elif byte == START:
                ticks.go_to(0)
                ticks.playing = True
            elif byte == CONTINUE:
                ticks.playing = True
            elif byte == STOP:
                ticks.playing = False
            elif byte == POSITION:
                self._position = []
            elif byte >= 0xF8:
                pass  # may come in the middle of another message
            elif byte >= 0x80:
                self._position = None
            elif self._position is not None:
                self._position.append(byte)
                if len(self._position) == 2:  # in sixteenths
                    ticks.go_to((self._position[0] | self._position[1] << 7) * TICKS // 4)
                    self._position = None


class Cable(Source):
    """Everything with MIDI that is plugged in."""

    name = "midi"

    def __init__(self, clock, loop, pattern=DEVICES):
        super().__init__(clock, loop)
        self.pattern, self._open, self._looked = pattern if sys.platform == "linux" else "", {}, -LOOK

    def tick(self, now):
        if not self.pattern or now - self._looked < LOOK:
            return
        self._looked = now
        for path in set(glob.glob(self.pattern)) - self._open.keys():
            try:
                device = Device(path)
            except OSError as error:  # another program has it
                log.debug("cannot read %s: %s", path, error)
                continue
            self._open[path] = device
            reader = Reader(Ticks(self.clock, self.name, _title(path)))
            self.loop.listen(device, lambda path=path, device=device, reader=reader: self._read(path, device, reader))
            log.info("listening to %s", reader.ticks.detail)

    def _read(self, path, device, reader):
        try:
            data = device.read()
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if data:
            reader.read(data, time.monotonic())
        else:  # unplugged
            self.loop.forget(device)
            self._open.pop(path, None)

    def close(self):
        for device in self._open.values():
            self.loop.forget(device)
        self._open.clear()


class Device:
    """A file with the manners of a socket."""

    def __init__(self, path):
        self._file = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def fileno(self):
        return self._file

    def setblocking(self, _on):
        pass

    def read(self):
        return os.read(self._file, 1024)

    def close(self):
        os.close(self._file)


def _title(path):
    """The name of the sound card that a device belongs to."""
    try:
        with open(f"/proc/asound/card{path.split('midiC')[1].split('D')[0]}/id", encoding="utf-8") as file:
            return file.read().strip() or "MIDI"
    except (OSError, IndexError):
        return "MIDI"


class Relay:
    """MIDI clock that computers in the network pass on. ``hear`` is called by link.py, from its own thread."""

    OFTEN = 256                 # messages after which the clocks of both computers are compared anew

    def __init__(self, clock):
        self.clock, self._from = clock, {}

    def hear(self, number, name, stamp, tick, flags, now):
        """``stamp`` is the time of the other computer in microseconds. Its messages are late by different times, and the quickest tells most."""
        ticks, late, count = self._from.get(number) or (Ticks(self.clock, "midi", name), None, 0)
        there = stamp / 1e6
        if late is None or abs(now - there - late) > 1.0:
            late, count = now - there, 0
        late = min(late + 1e-5, now - there)  # the two clocks may drift apart a little
        ticks.placed, ticks.playing = bool(flags & 1), not flags & 2
        ticks.tick(there + late, tick)
        self._from[number] = ticks, late, count + 1
        if len(self._from) > 8:
            del self._from[next(iter(self._from))]
