"""The mixer in sound.c as an object. It knows numbers of places, files and amplifications, and nothing about devices: that is up to ears.py."""

import contextlib
import ctypes as C
from pathlib import Path
import threading
import time

from .native import EngineError, build

SOURCE = Path(__file__).with_name("sound.c")
RATE = 44100
PIECE = 220                     # frames that it mixes at once
CHANNELS, OUTPUTS = 12, 6       # places


class Strip(C.Structure):
    """What somebody has set for an input, as the mixer wants it."""

    _fields_ = [(name, C.c_float) for name in ("gain", "level", "pan", "low_cut", "bass", "middle", "middle_at", "treble", "even", "gate")] + [
        (name, C.c_int32) for name in ("mute", "solo", "picture", "speaker", "side", "voice")]


class Way(C.Structure):
    """The same for an output."""

    _fields_ = [("level", C.c_float), ("mute", C.c_int32), ("side", C.c_int32), ("late", C.c_int32)]


class Meter(C.Structure):
    """What the mixer has measured, see sound.c."""

    _fields_ = [("peak", C.c_float * 2), ("loud", C.c_float), ("held", C.c_float), ("clips", C.c_int32), ("heard", C.c_int32), ("stock", C.c_int32), ("gaps", C.c_int32),
                ("quiet", C.c_float), ("over", C.c_int32), ("deaf", C.c_float), ("lively", C.c_float), ("wanted", C.c_int32), ("late", C.c_int32)]


def _load():
    try:
        library = C.CDLL(str(build(SOURCE, "sound")))
    except OSError as error:
        raise EngineError(f"cannot load the mixer: {error}") from error
    desk, number, data = C.c_void_p, C.c_int, C.c_char_p
    for name, result, *arguments in (
        ("mix_new", desk), ("mix_free", None, desk), ("mix_start", number, desk), ("mix_master", None, desk, C.c_float),
        ("mix_strip", C.POINTER(Strip), desk, number), ("mix_way", C.POINTER(Way), desk, number),
        ("mix_channel_meter", C.POINTER(Meter), desk, number), ("mix_output_meter", C.POINTER(Meter), desk, number),
        ("mix_open", None, desk, number, number, number), ("mix_close", None, desk, number), ("mix_feed", None, desk, number, data, number),
        ("mix_play_to", None, desk, number, number, number), ("mix_leave", None, desk, number), ("mix_take", None, desk, number, C.c_void_p, number),
        ("mix_sample", None, desk, data, number, number, number), ("mix_step", None, desk, number, C.c_double), ("mix_sum", None, desk, C.c_void_p),
        ("mix_picture", None, desk, C.c_void_p, number, C.c_double, C.c_double, C.c_double),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return library


class Mixer:
    """Many sounds in, one for the picture and any number for speakers out. May be used by several threads."""

    def __init__(self, *, alone=False):
        """``alone``: nothing happens by itself, only with ``step``."""
        self._library = _load()
        self._desk = self._library.mix_new()
        if not self._desk:
            raise EngineError("there is not enough memory for the mixer")
        self.strips = [self._library.mix_strip(self._desk, number).contents for number in range(CHANNELS)]
        self.ways = [self._library.mix_way(self._desk, number).contents for number in range(OUTPUTS)]
        self.heard = [self._library.mix_channel_meter(self._desk, number).contents for number in range(CHANNELS)]
        self.played = [self._library.mix_output_meter(self._desk, number).contents for number in range(OUTPUTS)]
        self._closing = threading.Lock()
        self._alone, self.works, self._next = alone, False, None

    def _begin(self):
        """From the first input or output on it works by itself. There is no such thread on Windows, so there ``picture`` does it."""
        if not self._alone and not self.works:
            self.works = bool(self._library.mix_start(self._desk))

    def open(self, place, file=-1, stock=0):
        """Take sound from an open file, which does not wait, or from ``feed``."""
        self._begin()
        self._library.mix_open(self._desk, place, file, stock)

    def close_input(self, place):
        self._library.mix_close(self._desk, place)

    def feed(self, place, data):
        """Two sides with 16 bits, 44100 times a second."""
        with self._closing:                 # it comes from other threads, also when the studio ends
            if self._desk:
                self._library.mix_feed(self._desk, place, data, len(data))

    def play_to(self, place, file=-1, stock=0):
        """Give the sound to an open file, which does not wait."""
        self._begin()
        self._library.mix_play_to(self._desk, place, file, stock)

    def leave(self, place):
        self._library.mix_leave(self._desk, place)

    def sample(self, sound, to=-1, every=0):
        """Play a short sound once, or again and again after ``every`` frames until there is another one. The picture hears it if it is for all outputs."""
        self._library.mix_sample(self._desk, sound, len(sound) // 4, to, every)

    def master(self, level):
        self._library.mix_master(self._desk, level)

    def total(self):
        """(left, right, gain of the limiter, gain of the others while somebody speaks) of the sound for the speakers."""
        numbers = (C.c_float * 4)()
        self._library.mix_sum(self._desk, numbers)
        return tuple(numbers)

    def picture(self, frames, now, ago=0.0, ago_ours=0.0):
        """The newest sound for the picture. ``ago``: seconds by which it should be older. ``ago_ours``: the same for what comes out of our own speakers."""
        if not self.works and not self._alone:
            self.pump(now)
        sound = C.create_string_buffer(frames * 4)
        self._library.mix_picture(self._desk, sound, frames, now, ago, ago_ours)
        return sound.raw

    def pump(self, now):
        """Do what the thread would have done until now."""
        if self._next is None or now - self._next > 0.25:
            self._next = now
        due = int((now - self._next) * RATE / PIECE)
        if due > 0:
            self._next += due * PIECE / RATE
            self.step(due, self._next)

    def step(self, pieces=1, now=None):
        self._library.mix_step(self._desk, pieces, time.monotonic() if now is None else now)

    def take(self, place, pieces=1):
        """What an output plays next."""
        sound = C.create_string_buffer(pieces * PIECE * 4)
        self._library.mix_take(self._desk, place, sound, pieces)
        return sound.raw

    def close(self):
        with self._closing, contextlib.suppress(AttributeError):
            desk, self._desk = self._desk, None
            if desk:
                self.strips = self.ways = self.heard = self.played = ()     # these are in its memory
                self._library.mix_free(desk)
