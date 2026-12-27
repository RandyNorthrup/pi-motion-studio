"""Builds engine.c with the C compiler of this computer, once, and makes it callable.

Raspberry Pi OS brings the compiler. The result stays in the cache folder of the
user under a name that depends on the source, so an update builds it again.
"""

from concurrent.futures import ThreadPoolExecutor
import contextlib
import ctypes as C
import functools
import hashlib
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from time import perf_counter

import numpy as np

log = logging.getLogger(__name__)

SOURCE = Path(__file__).with_name("engine.c")
CACHE = Path.home() / ".cache" / "motion_studio"
WINDOW = 1024                       # moments that ``hear`` wants
MOST_DRAWS = 4096
QUAD = 80                           # bytes: four corners with x, y, u, v and a color


class EngineError(RuntimeError):
    """The engine cannot be built or loaded here."""


class Draw(C.Structure):
    _fields_ = [("first", C.c_int32), ("count", C.c_int32), ("textured", C.c_int32)]


class Look(C.Structure):
    """How the finished picture is shown, and what the frame has cost."""

    _fields_ = [(name, C.c_float) for name in (
        "decay", "gamma", "echo_zoom", "echo_alpha", "echo_flip_x", "echo_flip_y", "wrap", "shade", "brighten", "darken", "solarize",
        "invert", "bass", "mid", "treb", "volume", "area")] + [(name, C.c_int32) for name in ("quads", "draws", "work")] + [
        ("smooth", C.c_float * 3), ("blur", C.c_float * 7), ("q", C.c_float * 32)]


def _compiler():
    found = next(filter(None, map(shutil.which, ("cc", "gcc", "clang"))), None)
    usual = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "LLVM/bin/clang.exe"
    if not found and usual.is_file():
        found = str(usual)
    if not found:
        raise EngineError("the light show needs a C compiler: sudo apt install gcc")
    return found


def build(path=SOURCE, name="lightshow"):
    """The path of the library for this computer. Builds it first if it is not there."""
    source = path.read_bytes()
    version = hashlib.sha256(source + platform.machine().encode()).hexdigest()[:16]
    library = CACHE / f"{name}-{version}{'.dll' if sys.platform == 'win32' else '.so'}"
    if library.is_file():
        return library
    CACHE.mkdir(parents=True, exist_ok=True)
    fresh = library.with_name(f"{os.getpid()}-{library.name}")
    command = [_compiler(), "-O3", "-funsafe-math-optimizations", "-fno-math-errno", "-shared", str(path), "-o", str(fresh)]
    if sys.platform != "win32":
        command += ["-fPIC", "-fvisibility=hidden", "-pthread", "-lm"]
    log.info("building %s", path.name)
    # First for exactly this processor, then for any of its kind.
    for special in (["-mcpu=native"] if platform.machine().startswith(("arm", "aarch64")) else ["-march=native"]), []:
        done = subprocess.run(command + special, capture_output=True, text=True, timeout=300, check=False)
        if done.returncode == 0:
            try:
                fresh.replace(library)
            except OSError:  # a virus scanner looks at it, or another program was quicker
                return library if library.is_file() else fresh
            for old in CACHE.glob(f"{name}-*{library.suffix}"):
                if old != library:
                    with contextlib.suppress(OSError):  # another program may still use it
                        old.unlink()
            return library
    fresh.unlink(missing_ok=True)
    raise EngineError(f"cannot build {path.name}: {done.stderr.strip()[-500:]}")


class Sheet:
    """What the engine has computed for a frame: ``grid``, ``draws`` and ``look``, and with ``room`` also the quads."""

    def __init__(self, columns, rows, room=0):
        self.columns, self.rows = columns, rows
        self.grid = np.zeros(((columns + 1) * (rows + 1), 4), np.float32)
        self.draws, self.look = (Draw * MOST_DRAWS)(), Look()
        self.quads, self.time = np.empty((room, QUAD), np.uint8), 0.0

    def lay(self, address, room):
        """Copy the quads to where the graphics chip gets them from. There may be less room than when they were computed."""
        used = min(self.look.quads, room)
        C.memmove(address, self.quads.ctypes.data, used * QUAD)
        if used < self.look.quads:
            for draw in self.draws[:self.look.draws]:
                draw.count = max(0, min(draw.count, room - draw.first))


class Engine(Sheet):
    """The functions of engine.c, and the last frame that did not get a sheet of its own. There is one show per process."""

    def __init__(self):
        try:
            library = C.CDLL(str(build()))
        except (OSError, subprocess.SubprocessError) as error:
            raise EngineError(f"cannot load the light show engine: {error}") from error
        for name, result, *arguments in (
            ("start", None, C.c_uint32), ("preset_open", C.c_void_p, C.c_char_p, C.c_int), ("preset_close", None, C.c_void_p),
            ("loudness", C.c_double, C.c_char_p), ("hear", None, C.c_char_p, C.c_double, C.c_double, C.c_double),
            ("frame", C.c_int, C.c_void_p, C.c_double, C.c_double, C.c_double, C.c_void_p, C.c_void_p, C.c_int, C.c_void_p, C.c_int,
             C.c_float, C.c_void_p),
            ("names", C.c_char_p), ("hidden_names", C.c_char_p), ("operations", C.c_char_p), ("columns", C.c_int), ("rows", C.c_int),
            ("number", C.c_double, C.c_void_p, C.c_int, C.c_int),
            ("levels", None, C.c_void_p),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self.library = library
        self.names = tuple((library.names() + library.hidden_names()).decode().split())
        self.operations = tuple(library.operations().decode().split())
        super().__init__(library.columns(), library.rows())
        self._helper, self._ahead = ThreadPoolExecutor(1, "visuals"), []

    def _alone(self):
        """All presets share the sound and some memory. So nothing else may happen while one is computed in the background."""
        while self._ahead:
            self._ahead.pop().exception()       # whoever wanted that frame finds out what is wrong

    def start(self, seed=1):
        self._alone()
        self.library.start(seed)

    def open(self, data):
        """A running preset from the bytes that ``translate`` made."""
        self._alone()
        return Running(self.library, data)

    def loudness(self, sound):
        """How loud a piece of sound is, from 0 to 1. For the format see ``hear``."""
        return self.library.loudness(self._checked(sound))

    def hear(self, sound, gain, fps, extra=1.0):
        """Listen to the newest sound: 1024 moments, each with 16 bits for left and right, 44100 in a second.

        ``gain`` brings the sound of this room to a range of about -128 to 128, ``extra`` makes the show react more.
        """
        self._alone()
        self.library.hear(self._checked(sound), gain, extra, fps)

    def levels(self):
        """How much bass, mids and treble there is now. Each is about 1 on average, however loud the music is."""
        found = (C.c_double * 3)()
        self.library.levels(found)
        return tuple(found)

    @staticmethod
    def _checked(sound):
        if len(sound) != WINDOW * 4:
            raise ValueError("the engine listens to 1024 moments of two sides")
        return sound

    def frame(self, preset, time, fps, progress, quads, room, area_limit=1e9):
        """Compute a frame. ``quads`` is the address of ``room`` quads of 80 bytes. The result is in grid, draws and look."""
        self._alone()
        return self._frame(self, preset, time, fps, progress, quads, room, area_limit)

    def _frame(self, sheet, preset, time, fps, progress, quads, room, area_limit):
        done = self.library.frame(preset.handle, time, fps, progress, sheet.grid.ctypes.data, quads, room, C.addressof(sheet.draws),
                                  MOST_DRAWS, area_limit, C.addressof(sheet.look))
        if not done:
            raise EngineError("the show has not been started")
        sheet.time = time
        return sheet.look

    def ahead(self, sheet, preset, time, fps, progress, room, area_limit=1e9):
        """Compute a frame on a ``sheet`` while this thread does something else. The ``result`` of what this returns is how many seconds it took."""
        def work():
            began = perf_counter()
            self._frame(sheet, preset, time, fps, progress, sheet.quads.ctypes.data, min(room, len(sheet.quads)), area_limit)
            return perf_counter() - began

        self._ahead.append(self._helper.submit(work))
        return self._ahead[-1]


class Running:
    """A preset with its state."""

    def __init__(self, library, data):
        self.library, self.handle = library, library.preset_open(data, len(data))
        if not self.handle:
            raise EngineError("the preset is damaged")

    def number(self, index, unit=0):
        """The present value of a variable, for tests."""
        return self.library.number(self.handle, unit, index)

    def __del__(self):
        if getattr(self, "handle", None):
            self.library.preset_close(self.handle)


@functools.cache
def engine():
    """The engine of this process."""
    return Engine()
