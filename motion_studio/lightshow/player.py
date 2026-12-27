"""Plays visuals one after the other, for the show and for every layer of a mapping.

The slow parts happen elsewhere: another thread fetches a visual from the
collection, and its shaders are compiled in small steps. What is on goes on in
the meantime, and then one picture grows out of the other.
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import random
import sqlite3
import threading
from time import perf_counter

import numpy as np

from ..engine.gl import GLError
from ..engine.render import Texture
from .canvas import MOST_AREA, MOST_QUADS, Canvas, Effects, Melt, prepare
from .eel import EelError
from .library import Library
from .native import EngineError, Sheet, engine
from .steer import Steer

log = logging.getLogger(__name__)

SHORT, HURRY = 2.5, 0.6     # seconds from one visual to the next, if somebody has asked for it, and if one more is waiting
DARK, PATIENCE, REST = 10, 3, 20  # the light of 255 that counts as none, how often it is seen until help comes, and seconds until the next help
SIZES = (1024, 576), (768, 432), (640, 360), (512, 288), (384, 216)  # of the picture. The smaller ones are for what the graphics chip cannot draw in time.
COSTS = 100, 240, 420       # calculations for a point of the picture, up to which the first sizes are tried
FIXED = 0.16                # share of the time for the largest picture that does not depend on its size. Measured with 150 visuals on a Pi 3.
HARD, OFTEN = 0.004, 3      # seconds that the engine may take for a frame, and after how many longer ones another core computes them
UNREADABLE = "The collection of visuals cannot be read. Copy it to the studio again and restart."


def scaled(took, size, measured):
    """How long the graphics chip takes for a picture of another ``size``, if it ``took`` so long for one that was ``measured``."""
    full = SIZES[0][0] * SIZES[0][1]
    effort, known = (FIXED + (1 - FIXED) * w * h / full for w, h in (size, measured))
    return took * effort / known


class House:
    """What all visuals share: the engine, the collection, the music and the hands. Getting ready takes a moment, in the background."""

    def __init__(self, ren, ears, path=None):
        self.ren, self.ears = ren, ears
        self.engine = self.library = None
        self.steer, self.failed = Steer(), ""
        self.time, self.fps = 20.0, 60.0
        self.heavy, self.stock = {}, {}     # for which visuals a smaller size is known to be better, and textures for all of them
        self.black = Texture.from_array(ren, np.zeros((1, 1, 3), np.uint8))
        self.worker = ThreadPoolExecutor(1, "pictures")
        threading.Thread(target=self._prepare, args=(path,), daemon=True, name="light show").start()

    def _prepare(self, path):
        try:
            self.engine = engine()
            self.engine.start(random.getrandbits(31) | 1)
            self.library = Library(self.engine, path)
        except EngineError as error:
            self.failed = str(error)
            log.error("%s", error)
        except Exception as error:  # a broken collection must not stop the studio
            self.failed = f"The collection of pictures cannot be opened: {error}"
            log.exception("cannot prepare the light show")

    def listen(self, dt, sensitivity=1.0):
        """Begin a frame."""
        self.fps += (1 / dt - self.fps) * 0.05
        self.ears.listen(self.engine, dt, self.fps, sensitivity)

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)


class Act:
    """A visual that is on, or that is still leaving."""

    def __init__(self, ren, picture, running, effects, level, size=None):
        self.picture, self.running, self.level = picture, running, level
        self.canvas = Canvas(ren, size or SIZES[level], effects)
        self.age, self.frames = 0.0, 0
        self._hard, self._sheet, self._next = 0, None, None     # how many frames were hard to compute, and the next one if another core works on it

    @property
    def ahead(self):
        """Whether another core computes the frames. They then follow the music one frame later."""
        return self._sheet is not None

    def draw(self, engine, time, fps, progress, steer, sharing=1):
        """Make the next frame. Returns how many seconds the engine took."""
        address, room = self.canvas.lend(sharing)
        if self._next is None:
            sheet, started = engine, perf_counter()
            engine.frame(self.running, time, fps, progress, address, room, MOST_AREA)
            took = perf_counter() - started
        else:
            sheet, took, self._next = self._sheet, self._next.result(), None
            sheet.lay(address, room)
        self.canvas.hand = steer
        if steer is not None:
            steer.bend(sheet.grid, 1 / fps)
        self.canvas.draw(sheet, sheet.time, age=self.age, fps=fps, frame=self.frames, progress=progress)
        self.frames += 1
        self._hard += took > HARD
        if self._hard >= OFTEN:
            self._sheet = self._sheet or Sheet(engine.columns, engine.rows, MOST_QUADS)
            self._next = engine.ahead(self._sheet, self.running, time + 1 / fps, fps, progress, room, MOST_AREA)
        return took


class Player:
    """Leads from one visual to the next. What comes next is decided by those who build on it."""

    seconds = 30.0          # how long a visual stays, as far as it is known
    turns = 1               # it moves in every so many frames of the display

    def __init__(self, house):
        self.house, self.ren = house, house.ren
        self.now = self.old = self.melt = None          # the visual that is on, the one that is leaving, and how
        self.change, self._length, self._turn, self._way = 1.0, SHORT, 0.0, "melt"
        self._coming, self._chosen = None, False        # a visual on its way, and whether it was chosen by a function
        self._asks = 0                                  # how many times somebody has asked for one
        self.ahead = None                               # the number and the name of the one on its way, as soon as it has been chosen
        self._getting_ready = None                      # the next picture and its shaders while they are compiled
        self._broken = set()                            # numbers of visuals
        self._mixed, self._peek = None, None
        self._looked, self._dark, self._helped, self._help = 0, 0, -1e9, None
        self._engine_took = 0.0
        self.computed = 0.0                             # seconds that another core has worked on the last frame
        self.size = None                                # of all pictures, if somebody else decides it

    @property
    def picture(self):
        return self.now.picture if self.now else None

    # -- fetching, in the background, because a collection may have a hundred thousand visuals -----------
    def _ask(self, what):
        """Fetch a visual. ``what`` is its number, or a function that chooses one."""
        self._chosen = callable(what)
        self._asks += 1
        self._coming = self.house.worker.submit(self._fetch, what, self._asks)

    def _fetch(self, what, ask):
        """(number, picture or None, what is wrong with it or None). If somebody has asked again meanwhile, nobody takes this one, and it is only chosen."""
        number = None if callable(what) else what
        try:
            number = what() if callable(what) else what
            self.ahead = None if number is None else (number, self.house.library.name(number))
            picture = self.house.library.picture(number) if number is not None and ask == self._asks else None
        except sqlite3.Error as error:
            # Perhaps somebody has just copied another collection over this one.
            log.error("cannot read the collection: %s", error)
            self.house.failed = UNREADABLE
            return number, None, None
        except EelError as error:
            return number, None, error
        if picture is not None:
            prepare(picture)
        return number, picture, None

    def _leave_out(self, number, error):
        """A damaged visual must not hold up the others."""
        log.warning("left out visual %s: %s", number, error)
        self._broken.add(number)
        self._failed(number)

    def _failed(self, number):
        """There is no visual with this number, or it is damaged."""

    def _may_begin(self):
        """Whether the visual that is ready may come on."""
        return True

    def _get_ready(self):
        """Go on with the visual that is on its way. Returns True once it is on."""
        if self._coming is not None and self._coming.done():
            (number, picture, error), self._coming = self._coming.result(), None
            if error is not None:
                self._leave_out(number, error)
            elif picture is not None:
                self._getting_ready = picture, Effects(self.ren, picture, self.house.stock) if picture.warp or picture.comp else None
            elif not self.house.failed:
                self._failed(number)
        elif self._getting_ready is not None:
            picture, effects = self._getting_ready
            try:
                # Compiling takes a moment, so there is only one step in a frame.
                if effects is not None and not effects.finish() or not self._may_begin():
                    return False
                if self.change < 1:
                    self._length = min(self._length, HURRY)
                else:
                    self._getting_ready = None
                    self._begin(picture, effects)
                    return True
            except (EngineError, GLError) as error:
                self._getting_ready = None
                self._leave_out(picture.id, error)
        return False

    # -- one visual after the other ------------------------------------------------------------------------
    def _begin(self, picture, effects, seconds=SHORT, way="melt"):
        """Bring a visual on. ``way`` is one of ``CHANGES`` in mapping.py."""
        level = self.house.heavy.get(picture.id, sum(picture.cost > cost for cost in COSTS))
        fresh = Act(self.ren, picture, self.house.engine.open(picture.data), effects, level, self.size)
        # A visual grows out of the picture of the one before. The first one has only a memory of itself.
        if self.now is not None and way in ("melt", "fade"):
            fresh.canvas.feed(self.now.canvas.last)
        elif picture.thumb is not None:
            fresh.canvas.feed(Texture.from_array(self.ren, picture.thumb))
        self.old, self.now, self.melt = self.now, fresh, Melt(self.ren, plain=way != "melt")
        if self.ahead and self.ahead[0] == picture.id:
            self.ahead = None
        self.change, self._turn, self._length, self._way = 1.0 if way == "cut" else 0.0, 1.0, max(seconds, 1e-3), way
        self._dark, self._help = 0, None

    def _pass(self, dt):
        """Let time go by."""
        self.change = min(1.0, self.change + dt / self._length)
        if self.change >= 1:
            self.old = self.melt = None
        for one in (self.now, self.old):
            if one:
                one.age += dt

    def move(self, steer=None, sharing=1):
        """Give a visual its next frame. Two at once would take too long, so they take turns, and little by little the new one gets them all."""
        act, share = self.now, 1.0
        if self.old is not None:
            share = min(1.0, 1.3 * self.change * self.change * (3 - 2 * self.change))
            self._turn += share
            if self._turn < 1:
                act, share = self.old, 1 - share
            else:
                self._turn -= 1
        house = self.house
        self.computed = act.draw(house.engine, house.time, house.fps * max(0.2, share) / self.turns, min(1.0, act.age / self.seconds), steer, sharing)
        self._engine_took += self.computed
        if not act.ahead:
            self.computed = 0.0

    def _mix(self):
        """Draw what leads from the old picture to the new one."""
        old, new = self.old.canvas.picture() if self.old else self.house.black, self.now.canvas.picture()
        return old, new

    def show(self):
        """Put the picture on the display."""
        if self.melt is None:
            self.now.canvas.show()
        else:
            self._draw_melt(*self._mix())

    def _draw_melt(self, old, new):
        if self._way == "black":
            much = abs(2 * self.change - 1)
            self.ren.backdrop(old if self.change < 0.5 else new, (much,) * 3)
        else:
            self.melt.draw(old, new, self.change)

    def image(self):
        """The picture as an image, for a mapping."""
        if self.melt is None:
            self._mixed = None
            return self.now.canvas.picture()
        old, new = self._mix()
        size = self.now.canvas.size
        if self._mixed is None or (self._mixed.tex.width, self._mixed.tex.height) != size:
            self._mixed = self.ren.target(*size)
        self.ren.draw_to(self._mixed)
        self._draw_melt(old, new)
        self.ren.draw_to(None)
        return self._mixed

    # -- help for visuals that have gone dark -----------------------------------------------------------------
    def _light_up(self, now, look):
        """Some visuals only play with what they get, and nothing comes back once everything is dark. They get some light again.

        ``look`` returns pixels of the picture, or None.
        """
        if self._help is not None:
            much, texture = self._help
            self.now.canvas.feed(texture, 0.1)
            self._help = (much - 1, texture) if much > 1 else None
        self._looked += 1
        if self._looked % 60 or self.change < 1 or self.picture.thumb is None:
            return
        seen = look()
        self._dark = self._dark + 1 if seen is not None and seen[:, :, :3].max() < DARK and self.house.ears.loudness.level > 0.1 else 0
        if self._dark > PATIENCE and now - self._helped > REST:
            self._helped, self._dark, self._help = now, 0, (30, Texture.from_array(self.ren, self.picture.thumb))

    def glance(self):
        """A small copy of the picture, as it was at the last call. That never waits for the graphics chip."""
        fresh, before = self.ren.target(64, 36), self._peek
        self.ren.draw_to(fresh)
        self.ren.backdrop(self.now.canvas.picture())
        self.ren.draw_to(None)
        self._peek = fresh
        return None if before is None else self.ren.read(before)
