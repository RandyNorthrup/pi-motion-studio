"""Runs the light show: listens, chooses pictures, and leads from one to the next."""

from concurrent.futures import ThreadPoolExecutor
import logging
import random
import sqlite3
import threading
import time
from time import perf_counter

import numpy as np

from ..engine.gl import GLError
from ..engine.render import Texture
from .canvas import MOST_AREA, Canvas, Effects, Melt, prepare
from .eel import EelError
from .library import Library
from .native import EngineError, engine
from .steer import Steer

log = logging.getLogger(__name__)

MELT, SHORT, HURRY = 4.5, 2.5, 0.6  # seconds from one visual to the next, if somebody has asked for it, and if one more is waiting
PART = 0.6              # share of the time of a visual that a change may take
DARK, PATIENCE, REST = 10, 3, 20  # the light of 255 that counts as none, how often it is seen until help comes, and seconds until the next help
SIZES = (1024, 576), (768, 432), (640, 360), (512, 288)  # of the picture. The smaller ones are for what the graphics chip cannot draw in time.
COSTS = 100, 240, 420   # calculations for a point of the picture, up to which the first sizes are tried
SLOW, BUSY = 1 / 54, 0.015  # seconds for a frame, and of them for the engine
WATCH = 1.5             # seconds until it is clear how quick a picture is
PAST = 50
NOTHING = "Every visual is hidden. Bring one back in the controls."
UNREADABLE = "The collection of visuals cannot be read. Copy it to the studio again and restart."


class Act:
    """A visual that is on, or that is still leaving."""

    def __init__(self, ren, picture, running, effects, level):
        self.picture, self.running, self.level = picture, running, level
        self.canvas = Canvas(ren, SIZES[level], effects)
        self.age, self.frames = 0.0, 0

    def draw(self, engine, time, fps, progress, steer):
        """Make the next frame. Returns how many seconds the engine took."""
        address, room = self.canvas.lend()
        started = perf_counter()
        engine.frame(self.running, time, fps, progress, address, room, MOST_AREA)
        took = perf_counter() - started
        steer.bend(engine.grid, 1 / fps)
        self.canvas.draw(engine, time, age=self.age, fps=fps, frame=self.frames, progress=progress)
        self.frames += 1
        return took


class LightShow:
    """``frame`` advances and draws. The slow parts get ready in the background, ``ready`` tells when."""

    def __init__(self, studio, ren, ears, *, path=None):
        self.studio, self.ren, self.ears = studio, ren, ears
        self.engine = self.library = None
        self.steer = Steer()
        self.failed = ""
        self.now = self.old = self.melt = None        # the visual that is on, the one that is leaving, and how
        self.past, self.list, self._list_of, self.deck = [], [], None, []
        self.time, self.change, self._length, self._turn = 20.0, 1.0, MELT, 0.0
        self._fps, self._watched, self._took, self._engine_took = 60.0, 0.0, 0.0, 0.0
        self._bar = None                              # the bar in which the next picture has begun to wait
        self._getting_ready, self._asked = None, False  # the next picture and its shaders while they are compiled, and whether somebody waits for it
        self._heavy, self._stock = {}, {}             # for which visuals a smaller size is known to be better, and textures for all of them
        self._black = Texture.from_array(ren, np.zeros((1, 1, 3), np.uint8))
        self._looked, self._dark, self._helped, self._help = 0, 0, 0.0, None
        self._broken = set()                          # numbers of visuals
        self._told = self._last = 0.0
        self._worker = ThreadPoolExecutor(1, "pictures")
        self._coming, self._chosen, self._nothing = None, False, False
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

    @property
    def picture(self):
        return self.now.picture if self.now else None

    @property
    def ready(self):
        return self.library is not None

    @property
    def problem(self):
        return self.failed or (NOTHING if self._nothing else "") or self.ears.problem

    # -- choosing, in the background, because a collection may have a hundred thousand visuals -------
    def _next(self):
        """The number of the visual that follows. None if there is nothing to show."""
        number = self._choice()
        self._nothing = number is None
        return number

    def _choice(self):
        """The next one of the list in a loop, otherwise a random one."""
        studio, library, order = self.studio, self.library, self.studio.show_order
        wanted = studio.show_pool, studio.show_calm, library.changes
        if wanted != self._list_of:
            self._list_of = wanted
            self._broken.clear()
            self.list = library.ids(studio.show_pool, studio.show_calm) or library.ids("all", studio.show_calm) or library.ids("all", False)
            allowed = set(self.list)
            self.deck = [number for number in self.deck if number in allowed]
        on = self.picture.id if self.picture else None
        if order == "loop":
            start = self.list.index(on) + 1 if on in self.list else 0
            return next((number for number in self.list[start:] + self.list[:start] if number not in self._broken), None)
        # Every visual comes once before any comes twice.
        for _ in range(2):
            while self.deck:
                number = self.deck.pop()
                if number not in self._broken:
                    return number
            self.deck = [number for number in self.list if number != on] or list(self.list)
            random.shuffle(self.deck)
        return None

    def _first(self):
        """Go on with the visual that was on last, unless the order is random."""
        last = self.library.find(self.studio.show_key) if self.studio.show_key and self.studio.show_order != "shuffle" else None
        return self._next() if last is None or self.library.opinion(last)[1] else last

    def _ask(self, what):
        """Fetch a visual. ``what`` is its number, or a function that chooses one."""
        self._chosen = callable(what)
        self._coming = self._worker.submit(self._fetch, what)

    def _fetch(self, what):
        """(number, picture or None, what is wrong with it or None)"""
        number = None if callable(what) else what
        try:
            number = what() if callable(what) else what
            picture = self.library.picture(number) if number is not None else None
        except sqlite3.Error as error:
            # Perhaps somebody has just copied another collection over this one.
            log.error("cannot read the collection: %s", error)
            self.failed = UNREADABLE
            return number, None, None
        except EelError as error:
            return number, None, error
        if picture is not None:
            prepare(picture)
        return number, picture, None

    def _leave_out(self, number, error):
        """A damaged visual must not hold up the others. If nobody asked for just this one, the next one follows."""
        log.warning("left out visual %s: %s", number, error)
        self._broken.add(number)
        if self._chosen:
            self._ask(self._next)

    def _choose(self, dt):
        studio, wish = self.studio, self.studio.show_wish
        studio.show_wish = None
        self._asked |= wish is not None
        if wish == "back":
            if len(self.past) > 1:
                self.past.pop()
                self._ask(self.past.pop())
        elif wish == "next":
            self._ask(self._next)
        elif wish is not None:
            self._ask(wish)
        elif self._coming is None and self._getting_ready is None and not self.failed:
            if self.now is None:
                self._ask(self._next if self.past else self._first)
            elif studio.show_order != "one" and self.now.age > studio.show_seconds:
                self._ask(self._next)
        if self._coming is not None and self._coming.done():
            (number, picture, error), self._coming = self._coming.result(), None
            if error is not None:
                self._leave_out(number, error)
            elif picture is not None:
                self._getting_ready = picture, Effects(self.ren, picture, self._stock) if picture.warp or picture.comp else None
        elif self._getting_ready is not None:
            picture, effects = self._getting_ready
            try:
                # Compiling takes a moment, so there is only one step in a frame.
                if effects is not None and not effects.finish() or not self._may_begin():
                    return
                if self.change < 1:
                    self._length = min(self._length, HURRY)
                else:
                    self._getting_ready = None
                    self._begin(picture, effects)
            except (EngineError, GLError) as error:
                self._getting_ready = None
                self._leave_out(picture.id, error)

    def _may_begin(self):
        """A change that nobody waits for comes with the first beat of a bar, if the beat is known."""
        clock = self.studio.clock
        if self._asked or self.now is None or clock is None or not clock.tempo:
            return True
        waited, self._bar = self._bar, clock.bar
        return clock.bar_position < 0.25 or waited is not None and waited != clock.bar

    def _begin(self, picture, effects):
        level = self._heavy.get(picture.id, sum(picture.cost > cost for cost in COSTS))
        fresh = Act(self.ren, picture, self.engine.open(picture.data), effects, level)
        # Every visual grows out of the picture of the one before. The first one has only a memory of itself.
        if self.now is not None:
            fresh.canvas.feed(self.now.canvas.last)
        elif picture.thumb is not None:
            fresh.canvas.feed(Texture.from_array(self.ren, picture.thumb))
        self.old, self.now, self.melt = self.now, fresh, Melt(self.ren)
        self.change, self._turn, self._bar = 0.0, 1.0, None
        self._length, self._asked = min(SHORT if self._asked or self.old is None else MELT, self.studio.show_seconds * PART), False
        self.studio.remember_visual(picture.key)
        self.past = [*self.past[-PAST:], picture.id]
        self._watched = self._took = self._engine_took = 0.0
        self._dark, self._help = 0, None
        self._told = 0.0

    # -- frames ----------------------------------------------------------------------
    def frame(self, dt):
        """Draw the next frame. Returns False while there is none yet."""
        if not self.ready:
            return False
        studio, now = self.studio, time.monotonic()
        dt = max(dt, 1e-3)
        self._fps += (1 / dt - self._fps) * 0.05
        self.ears.listen(self.engine, dt, self._fps, studio.show_sensitivity / 100)
        self._choose(dt)
        self._tell(now)
        if self.now is None:
            return False
        self.time += dt
        self.change = min(1.0, self.change + dt / self._length)
        if self.change >= 1:
            self.old = self.melt = None
        self._watch(now)
        self._advance(dt)
        if self.melt is None:
            self.now.canvas.show()
        else:
            self.melt.draw(self.old.canvas.picture() if self.old else self._black, self.now.canvas.picture(), self.change)
        self._light_up(now)
        return True

    def _advance(self, dt):
        """Give a visual its next frame. Two at once would take too long, so they take turns, and little by little the new one gets them all."""
        act, share = self.now, 1.0
        for one in (self.now, self.old):
            if one:
                one.age += dt
        if self.old is not None:
            share = min(1.0, 1.3 * self.change * self.change * (3 - 2 * self.change))
            self._turn += share
            if self._turn < 1:
                act, share = self.old, 1 - share
            else:
                self._turn -= 1
        self.steer.advance(dt)
        self._engine_took += act.draw(self.engine, self.time, self._fps * max(0.2, share), min(1.0, act.age / self.studio.show_seconds), self.steer)

    def _light_up(self, now):
        """Some visuals only play with what they get, and nothing comes back once everything is dark. They get some light again."""
        if self._help is not None:
            much, texture = self._help
            self.now.canvas.feed(texture, 0.1)
            self._help = (much - 1, texture) if much > 1 else None
        self._looked += 1
        if self._looked % 60 or self.change < 1 or self.picture.thumb is None:
            return
        seen = self.ren.sample_scene()
        self._dark = self._dark + 1 if seen is not None and seen[1][:, :, :3].max() < DARK and self.ears.loudness.level > 0.1 else 0
        if self._dark > PATIENCE and now - self._helped > REST:
            self._helped, self._dark, self._help = now, 0, (30, Texture.from_array(self.ren, self.picture.thumb))

    def _watch(self, now):
        """Use a smaller picture for visuals that the graphics chip cannot draw in time."""
        took, self._last = now - self._last, now
        act = self.now
        if self.change < 1 or took > 0.5 or act.level == len(SIZES) - 1:
            self._took = self._watched = self._engine_took = 0.0
            return
        self._took += took
        self._watched += 1
        if self._took > WATCH:
            if self._took / self._watched > SLOW and self._engine_took / self._watched < BUSY:
                act.level += 1
                act.canvas.resize(SIZES[act.level])
                self._heavy[act.picture.id] = act.level
            self._took = self._watched = self._engine_took = 0.0

    def _tell(self, now):
        """Let the controls know what is on."""
        if now - self._told < 0.2:
            return
        self._told, picture = now, self.picture
        self.studio.show = {
            "id": picture.id if picture else None, "name": picture.name if picture else "", "liked": bool(picture and picture.id in self.library.liked),
            "left": None if self.now is None or self.studio.show_order == "one" else max(0, round(self.studio.show_seconds - self.now.age)),
            "level": round(self.ears.loudness.level, 2), "own": self.library.own,
        }

    def close(self):
        self._worker.shutdown(wait=False, cancel_futures=True)
