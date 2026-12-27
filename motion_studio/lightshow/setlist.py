"""Plays a setlist: which visual is on, how long it stays, and what comes next.

Times are seconds, or bars of the music. A clock counts the beats all the time,
so an entry that lasts eight bars ends on the first beat of a bar.
"""

from dataclasses import dataclass
import random

from .mapping import Entry, Setlist
from .player import Player

LEAD = 6.0              # seconds before a change in which the next visual gets ready
MEAN = 120.0            # beats in a minute as long as nobody knows the tempo


class Metronome:
    """A clock without music."""

    bar_beats, tempo, track = 4, None, None

    def __init__(self):
        self.beat = 0.0

    @property
    def place(self):
        """Beats, counted so that 0, 4, 8 and so on begin a bar."""
        return self.beat

    def tick(self, dt):
        self.beat += dt * MEAN / 60


@dataclass(frozen=True)
class Step:
    """One visual of a setlist: the number of its entry, and which of its visuals it is."""

    at: int
    part: int = 0


class Runner:
    """Knows the time of a setlist. It draws nothing."""

    def __init__(self, setlist, clock):
        self.setlist, self.clock, self.time = setlist, clock, 0.0
        self.step = None                        # what is on
        self._entry_begun = self._step_begun = None  # when, as seconds and as beats
        self._due = False                       # somebody wants to go on now
        self._wanted = Step(0) if setlist.entries else None
        self._paused, self._lost = None, 0.0    # the beat at which somebody has stopped the time, and the beats that have been left out

    # -- time ---------------------------------------------------------------------------
    @property
    def now(self):
        return {"seconds": self.time, "bars": (self.clock.place if self._paused is None else self._paused) - self._lost}

    @property
    def paused(self):
        return self._paused is not None

    def pause(self, on):
        """Stop the time of the setlist, or let it go on. The music does not stop, so only whole bars are left out: changes stay on the first beat."""
        if on and self._paused is None:
            self._paused = self.clock.place
        elif not on and self._paused is not None:
            bar = self.clock.bar_beats
            self._lost += round((self.clock.place - self._paused) / bar) * bar
            self._paused = None

    def pass_by(self, dt):
        if self._paused is None:
            self.time += dt

    def _long(self, much, unit):
        """A length in seconds or beats."""
        return much if unit == "seconds" else much * self.clock.bar_beats

    def _pace(self, unit):
        """How many seconds a second or a beat has."""
        return 1.0 if unit == "seconds" else 60 / (self.clock.tempo or MEAN)

    def seconds(self, much, unit):
        return self._long(much, unit) * self._pace(unit)

    @property
    def entry(self):
        return self.setlist.entries[self.step.at] if self.step else None

    def _ends(self):
        """When the entry is over and when its visual, or None for each that stays."""
        entry = self.entry
        if entry is None:
            return None, None
        return (None if entry.hold else self._entry_begun[entry.unit] + self._long(entry.length, entry.unit),
                self._step_begun[entry.unit] + self._long(entry.every, entry.unit) if entry.kind == "shuffle" and entry.every else None)

    def left(self):
        """Seconds until the next visual. None if this one stays."""
        if self.step is None:
            return 0.0
        ends = [end for end in self._ends() if end is not None]
        return max(0.0, min(ends) - self.now[self.entry.unit]) * self._pace(self.entry.unit) if ends and self.wanted else None

    def passed(self):
        """How much of the entry is over, from 0 to 1, or None if it stays."""
        entry = self.entry
        if entry is None or entry.hold:
            return None
        return min(1.0, max(0.0, (self.now[entry.unit] - self._entry_begun[entry.unit]) / self._long(entry.length, entry.unit)))

    # -- order ----------------------------------------------------------------------------
    @property
    def wanted(self):
        """The step that follows, or None if this one is the last."""
        if self._wanted is not None or self.step is None:
            return self._wanted
        entry_ends, step_ends = self._ends()
        if step_ends is not None and (entry_ends is None or step_ends < entry_ends - 1e-6):
            return Step(self.step.at, self.step.part + 1)
        return self._after(self.step.at)

    def _after(self, at, by=1):
        count = len(self.setlist.entries)
        if not count or self.setlist.end == "stop" and not 0 <= at + by < count:
            return None
        return Step((at + by) % count)

    @property
    def due(self):
        """Whether the next visual should be on."""
        if self.wanted is None:
            return False
        left = self.left()
        return self._due or left is not None and left <= 0

    def go(self, by=1):
        """Somebody wants the next entry, or the one before."""
        target = self._after(self.step.at if self.step else 0, by)
        if target is not None:
            self._wanted, self._due = target, True

    def jump(self, at):
        """Somebody wants just this entry."""
        if 0 <= at < len(self.setlist.entries):
            self._wanted, self._due = Step(at), True

    def leave_out(self):
        """What should follow is damaged. Take the one after it."""
        wanted = self.wanted
        if wanted is not None:
            self._wanted = self._after(wanted.at)

    def begin(self, step):
        """The visual of this step comes on now."""
        begun, before, ends = self.now, self.entry, self._ends()
        if self.setlist.entries[step.at].unit == "bars":
            bar, ended = self.clock.bar_beats, ends[step.part > 0]
            on_time = not self._due and before is not None and before.unit == "bars" and ended is not None and abs(ended - begun["bars"]) < bar
            begun["bars"] = ended if on_time else round(begun["bars"] / bar) * bar
        if step.part == 0:
            self._entry_begun = begun
        self._step_begun = begun
        self.step, self._wanted, self._due = step, None, False

    def edit(self, setlist):
        """Go on with a changed setlist. The entry that is on stays, if it is still there."""
        old, place, self.setlist, self._wanted, self._due = self.entry, self.step.at if self.step else 0, setlist, None, False
        at = next((i for i, entry in enumerate(setlist.entries) if old and entry.id == old.id and (entry.kind, entry.key) == (old.kind, old.key)), None)
        if at is not None:
            self.step = Step(at, self.step.part)
        else:
            self.step, self._wanted, self._due = None, Step(min(place, len(setlist.entries) - 1)) if setlist.entries else None, True


class SetPlayer(Player):
    """Shows a setlist. One visual that stays is a setlist with one entry."""

    def __init__(self, house, clock, calm=lambda: True):
        super().__init__(house)
        self.clock, self.calm = clock, calm             # ``calm`` says whether visuals that strobe stay out
        self.runner = Runner(Setlist(), clock)
        self._loaded = None                             # the step whose visual is on its way
        self._decks, self._failures = {}, 0
        self.problem = ""

    def play(self, setlist, *, keep=False):
        """Go on with this setlist, or with ``keep`` with a changed version of the same."""
        if keep:
            self.runner.edit(setlist)
        else:
            self.runner = Runner(setlist, self.clock)
        self._loaded, self._coming, self._getting_ready, self._failures, self.problem = None, None, None, 0, ""

    def play_visual(self, key, name=""):
        self.play(Setlist((Entry("e1", key=key, name=name, hold=True),), "stop"))

    @property
    def seconds(self):
        entry = self.runner.entry
        if entry is None or entry.hold:
            return 30.0
        return max(1.0, self.runner.seconds(entry.every if entry.kind == "shuffle" and entry.every else entry.length, entry.unit))

    # -- choosing, in the background ------------------------------------------------------------
    def _pick(self, entry):
        """The number of a visual for an entry, or None."""
        library = self.house.library
        if entry.kind == "visual":
            return library.find(entry.key)
        deck = self._decks.get(entry)       # not by its number: another setlist may have the same ones
        if not deck:
            if entry.pool == "picks":
                numbers = [number for number in (library.find(key) for key, _ in entry.picks) if number is not None] or entry.picks and library.ids("best", self.calm())
            else:
                numbers = library.ids(entry.pool, self.calm())
            numbers = numbers or library.ids("all", self.calm())
            deck = [number for number in numbers if number not in self._broken]
            random.shuffle(deck)
            on = self.picture.id if self.picture else None
            if len(deck) > 1 and deck[-1] == on:
                deck[0], deck[-1] = deck[-1], deck[0]
            self._decks = {**dict(list(self._decks.items())[-20:]), entry: deck}
        return deck.pop() if deck else None

    def _failed(self, _number):
        self._failures += 1
        self._loaded = None
        entries = self.runner.setlist.entries
        wanted = self.runner.wanted
        if wanted is not None and entries[wanted.at].kind == "visual":
            self.runner.leave_out()
        if self._failures > len(entries) + 3 or self.runner.wanted is None:
            self.problem = "This is not in the collection of visuals."

    def _may_begin(self):
        return self.now is None or self.runner.due

    def _begin(self, picture, effects, seconds=0.0, way="melt"):
        step = self._loaded
        entry = self.runner.setlist.entries[step.at]
        way, seconds = (entry.change, entry.change_seconds) if step.part == 0 else ("melt", min(2.5, self.seconds / 2))
        super()._begin(picture, effects, seconds, way)
        self.runner.begin(step)
        self._loaded, self._failures, self.problem = None, 0, ""

    # -- frames ------------------------------------------------------------------------------------
    def step(self, dt, _now=None):
        """Everything of a frame but the picture. Returns False while there is no visual yet."""
        runner = self.runner
        runner.pass_by(dt)
        wanted = runner.wanted
        if wanted != self._loaded and self._loaded is not None:  # somebody has changed the plan
            self._loaded = self._coming = self._getting_ready = None
        if self._loaded is None and wanted is not None and not self.problem and not self.house.failed:
            left = runner.left()
            if runner.due or left is not None and left < LEAD:
                self._loaded, entry = wanted, runner.setlist.entries[wanted.at]
                self._ask(lambda: self._pick(entry))
        self._get_ready()
        if self.now is None:
            return False
        self._pass(dt)
        return True

    def report(self):
        """For the controls."""
        runner, left = self.runner, self.runner.left()
        return {
            "visual": self.picture.name if self.picture else "", "id": self.picture.id if self.picture else None,
            "entry": runner.entry.id if runner.entry else "", "left": None if left is None or runner.step is None else round(left, 1),
            "passed": None if runner.passed() is None else round(runner.passed(), 3), "paused": runner.paused, "problem": self.problem,
        }
