"""Runs the light show: chooses visuals from the collection and lets them follow each other."""

import random
import statistics
import time

from .player import SHORT, SIZES, House, Player, scaled
from .effects import Chain
from .rack import Rack, Rig

MELT = 4.5              # seconds from one visual to the next, if nobody has asked for it
PART = 0.6              # share of the time of a visual that a change may take
SLOW, BUSY = 1 / 54, 0.015  # seconds for a frame, and of them for the engine
WATCH = 1.5             # seconds until it is clear how quick a picture is
PROBES = 3, 5, 7        # frames of a new visual that are measured, while it is still faint
FULL = 15.5             # milliseconds that the graphics chip may take for a frame
DISPLAY = 6.0           # and those of them for the display, until that has been measured
PAST = 500              # visuals that somebody can go back to
NOTHING = "Every visual is hidden. Bring one back in the controls."
STROBING = "Only visuals that strobe are left, and they stay out. Bring others back in the controls."


class LightShow(Player):
    """``frame`` advances and draws. The slow parts get ready in the background, ``ready`` tells when."""

    def __init__(self, studio, ren, ears, *, path=None):
        super().__init__(House(ren, ears, path))
        self.studio, self.ears, self.steer = studio, ears, self.house.steer
        self.past, self.list, self._list_of, self.deck = [], [], None, []
        self._watched, self._took = 0.0, 0.0
        self._probes, self._display = [], ([], [])      # milliseconds for a frame of a new visual, and to put a picture on the display in both ways
        self._asked, self._nothing = False, ""          # whether somebody waits for the next one, and why there is none
        self._onward = False                            # and whether that is one that has not been on before
        self._order, self._began = "", 0.0              # the order until now, and how old the visual was when the show began to go on by itself
        self._bar = None                                # the bar in which the next one has begun to wait
        self._told = self._last = 0.0
        self.rig = Rig()                                # time, beat and music for all effects
        self.rack, self._chain, self._since = Rack(ren, self.rig), Chain(), 0   # the effects of everything, and from which frame of a visual it is measured
        self._shown = None                              # the size of the visuals for which showing them has been measured

    @property
    def engine(self):
        return self.house.engine

    @property
    def library(self):
        return self.house.library

    @property
    def failed(self):
        return self.house.failed

    @property
    def ready(self):
        return self.library is not None

    @property
    def problem(self):
        return self.failed or self._nothing or self.ears.problem

    @property
    def seconds(self):
        return self.studio.show_seconds

    @property
    def _on_its_way(self):
        return self._coming is not None or self._getting_ready is not None

    @property
    def loading(self):
        """What somebody waits for: "#number  name", or only "Another visual" until it has been chosen. Nothing if nobody waits."""
        ahead = self.ahead
        return "" if not (self._asked and self._on_its_way) else f"#{ahead[0]}  {ahead[1]}" if ahead else "Another visual"

    # -- choosing ------------------------------------------------------------------------------
    def _next(self, choice=None):
        """The number of the visual that follows. None if there is nothing to show."""
        number = (choice or self._choice)()
        self._nothing = "" if number is not None else STROBING if self.studio.show_calm and self.library.ids("all", False) else NOTHING
        return number

    def _choice(self):
        """The next one of the list in a loop, otherwise a random one. Whoever asks again before one has come goes on from that one."""
        self._look()
        ahead = self.ahead
        on = ahead[0] if ahead else self.picture.id if self.picture else None
        if self.studio.show_order == "loop":
            start = self.list.index(on) + 1 if on in self.list else 0
            return next((number for number in self.list[start:] + self.list[:start] if number not in self._broken), None)
        return self._random()

    def _look(self):
        """Renew the list if something else shall be played from now on."""
        studio, library = self.studio, self.library
        wanted = studio.show_pool, studio.show_calm, library.changes
        if wanted != self._list_of:
            self._list_of = wanted
            self._broken.clear()
            self.list = library.ids(studio.show_pool, studio.show_calm) or library.ids("all", studio.show_calm)
            allowed = set(self.list)
            self.deck = [number for number in self.deck if number in allowed]

    def _random(self):
        """Any visual. Each comes once before one comes twice."""
        self._look()
        on = self.picture.id if self.picture else None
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

    def _failed(self, _number):
        # If nobody asked for just this one, the next one follows.
        if self._chosen and not self._nothing:
            self._ask(self._next)
        else:
            self.ahead = None

    def recall(self, number):
        """Bring back a visual that was on, without holding it. If it still is, it stays."""
        self._asked = self.picture is None or self.picture.id != number
        self._coming = self._getting_ready = None
        self.house.worker.submit(setattr, self, "ahead", None)      # after the one that is being chosen just now
        if self._asked:
            self._ask(number)

    def _choose(self):
        studio, wish = self.studio, self.studio.show_wish
        studio.show_wish = None
        if studio.show_order != self._order:
            if self._order == "one" and self.now is not None:       # its time only begins now
                self._began = self.now.age
            self._order = studio.show_order
        waited, self._asked = self._asked, self._asked or wish is not None
        if wish is not None:
            onward, self._onward, self._told = self._onward and waited and self._on_its_way, wish in ("next", "random"), 0.0
        if wish == "back" and onward and self.past:     # not that one, then
            self.recall(self.past[-1])
        elif wish == "back":
            # The one that comes is the last of the past at once, so that somebody can go back several steps without waiting for each.
            self.past = [number for number in self.past if number not in self._broken]
            if len(self.past) > 1:
                self.past.pop()
                self._ask(self.past[-1])
            else:
                studio.set_toast("There was no visual before this one")
        elif wish == "next":
            if waited or not self._on_its_way:      # the one that comes by itself comes at once now
                self._ask(self._next)
        elif wish == "random":
            self._ask(lambda: self._next(self._random))
        elif wish is not None:
            self._ask(wish)
            studio.stay()
        elif self._coming is None and self._getting_ready is None and not self.failed:
            if self.now is None:
                self._ask(self._next if self.past else self._first)
            elif studio.show_order != "one" and self.now.age - self._began > studio.show_seconds:
                self._ask(self._next)
        self._get_ready()

    def _may_begin(self):
        """A change that nobody waits for comes with the first beat of a bar, if the beat is known."""
        clock = self.studio.clock
        if self._asked or self.now is None or clock is None or not clock.tempo:
            return True
        waited, self._bar = self._bar, clock.bar
        return clock.bar_position < 0.25 or waited is not None and waited != clock.bar

    def _begin(self, picture, effects, _seconds=0.0, _way="melt"):
        seconds = min(SHORT if self._asked or self.now is None else MELT, self.studio.show_seconds * PART)
        super()._begin(picture, effects, seconds, self.studio.show_change)
        self._asked, self._bar = self._asked and self._coming is not None, None     # somebody may wait for one more already
        self.studio.remember_visual(picture.key)
        if self.past[-1:] != [picture.id]:
            self.past = [*self.past[-PAST:], picture.id]
        self._watched = self._took = self._engine_took = 0.0
        self._probes, self._since = [], 0
        self._told = self._began = 0.0

    # -- effects ------------------------------------------------------------------------
    def attend(self, dt, clock=None):
        """Begin a frame: listen, and let the time go on for everything."""
        house, studio = self.house, self.studio
        house.listen(dt, studio.show_sensitivity / 100)
        house.time += dt
        self.rig.tick(dt, house.time, clock or studio.clock, house.engine.levels, self.ears.loudness.level, studio.show_calm)

    def _attach(self):
        """Take the effects of everything. Others take another time, so the size of the visual that is on has to be found again."""
        chain = self.studio.plans.mapping.chain()
        if chain is self._chain:
            return
        if chain.kinds != self._chain.kinds:
            self._since, self._probes, self._shown = self.now.frames, [], None
            self.house.heavy.clear()
        if not chain:
            self.rack.rest()
        self._chain = chain

    def show(self, direct=None):
        """Put the picture on the display, with its effects. The last ones may work ``direct`` on the display, and only the graphics chip knows whether that is quicker."""
        if self._chain:
            self.rack.show(self.image(), self._chain, self._quicker if direct is None else direct)
        else:
            super().show()

    @property
    def _quicker(self):
        copied, direct = self._display
        return bool(direct) and statistics.median(direct) < statistics.median(copied)

    def _show_measured(self):
        """Show the picture. The first times for a size of the visuals tell how long that takes."""
        size = self.now.canvas.size if self._chain else SIZES[0]    # without effects it always takes as long
        if size != self._shown:
            self._shown, self._display = size, ([], [])
        ways = self._display if self._chain else self._display[:1]
        way = next((way for way, taken in enumerate(ways) if len(taken) < len(PROBES)), None)
        if way is None or self.change < 1:
            self.show()
        else:
            ways[way].append(self._measure(self.show, way == 1))

    # -- frames ----------------------------------------------------------------------
    def step(self, dt, now):
        """Everything of a frame but the picture. Returns False while there is no visual yet."""
        self._choose()
        self._tell(now)
        if self.now is None:
            return False
        self._pass(dt)
        return True

    def frame(self, dt):
        """Draw the next frame. Returns False while there is none yet."""
        if not self.ready:
            return False
        now, dt = time.monotonic(), max(dt, 1e-3)
        self.attend(dt)
        if not self.step(dt, now):
            return False
        self._attach()
        self._watch(now)
        self.steer.advance(dt)
        act = self.now
        if act.frames - self._since in PROBES and act.picture.id not in self.house.heavy:
            took = self._measure(self.move, self.steer)
            if act.frames - self._since - 1 in PROBES:    # and not the visual that is leaving
                self._probes.append(took)
                self._fit(act)
        else:
            self.move(self.steer)
        self._show_measured()
        self._light_up(now, self.glance if self._chain else self._seen)     # an effect may well make everything dark
        return True

    def _measure(self, work, *arguments):
        """How many milliseconds the graphics chip takes for something. Waiting for it costs a moment, so this is rare."""
        self.ren.finish()
        work(*arguments)
        began = time.perf_counter()
        self.ren.finish()
        return (time.perf_counter() - began) * 1000

    def _fit(self, act):
        """Once a new visual has been measured, give it the largest size that the graphics chip draws in time."""
        if len(self._probes) < len(PROBES):
            return
        took, room = statistics.median(self._probes), FULL - min((statistics.median(taken) for taken in self._display if taken), default=DISPLAY)
        level = next((level for level, size in enumerate(SIZES) if scaled(took, size, act.canvas.size) <= room), len(SIZES) - 1)
        self.house.heavy[act.picture.id] = level
        if level != act.level:
            act.level = level
            act.canvas.resize(SIZES[level])

    def _seen(self):
        seen = self.ren.sample_scene()
        return None if seen is None else seen[1]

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
                self.house.heavy[act.picture.id] = act.level
            self._took = self._watched = self._engine_took = 0.0

    def _tell(self, now):
        """Let the controls know what is on."""
        if now - self._told < 0.2:
            return
        self._told, picture = now, self.picture
        self.studio.show = {
            "id": picture.id if picture else None, "name": picture.name if picture else "", "liked": bool(picture and picture.id in self.library.liked),
            "left": None if self.now is None or self.studio.show_order == "one" else max(0, round(self.studio.show_seconds + self._began - self.now.age)),
            "level": round(self.ears.loudness.level, 2), "own": self.library.own,
            "coming": bool(self.loading), "loading": self.loading, "first": len(self.past) < 2,
        }

    def close(self):
        self.house.close()
