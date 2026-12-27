"""Puts a ready show on the stage, without losing what somebody had there.

A show becomes an ordinary mapping with ordinary setlists, so everybody can go on
with it in the editors. What was there before comes back with one undo, however
many shows somebody has tried in between. If it was not saved, it is also saved
under a name of its own first, because a restart forgets what can be undone.
"""

from dataclasses import replace
import logging
import threading

from ... import config
from ..mapping import MOST_SAVED, Content, Mapping, Mistake
from . import CATALOG
from .parts import BEAT

log = logging.getLogger(__name__)

GESTURE = "ready show"      # all shows in a row are one step to undo


# -- in time --------------------------------------------------------------------------------------
def _drive(drive, time, beats):
    if drive is None or drive.source not in ("time", "beat"):
        return drive
    return replace(drive, lead=round((drive.lead - (time if drive.source == "time" else beats) / drive.length) % 1, 5))


def from_now(mapping, time, beats):
    """A mapping in which everything that moves is where it is drawn, now. ``time`` and ``beats`` are those of the stage."""
    beats = round(beats / BEAT) * BEAT        # a bar stays a bar

    def effects(chain):
        return tuple(replace(effect, moves=tuple(_drive(move, time, beats) for move in effect.moves)) for effect in chain)
    zones = tuple(replace(zone, lead=round((zone.lead - (time / zone.lap if zone.lap_unit == "seconds" else beats / BEAT / zone.lap)) % 1, 5)) if zone.path else zone for zone in mapping.zones)
    layers = tuple(replace(layer, move=_drive(layer.move, time, beats), effects=effects(layer.effects)) for layer in mapping.layers)
    return replace(mapping, zones=zones, layers=layers, effects=effects(mapping.effects))


def _resting(mapping):
    """The same mapping for a comparison: it does not matter when it began."""
    def drive(move):
        return move and replace(move, lead=0.0)

    def effects(chain):
        return tuple(replace(effect, moves=tuple(drive(move) for move in effect.moves)) for effect in chain)
    return replace(mapping, zones=tuple(replace(zone, lead=0.0) for zone in mapping.zones), effects=effects(mapping.effects),
                   layers=tuple(replace(layer, move=drive(layer.move), effects=effects(layer.effects)) for layer in mapping.layers))


# -- on the stage -----------------------------------------------------------------------------------
class ReadyShows:
    """What a studio knows about the ready shows. May be used by several threads."""

    def __init__(self, plans, saved=None):
        self.plans = plans
        self.moment = lambda: (0.0, 0.0)        # the time and the beats of the stage, which knows them
        self.kept = ""                          # the name of what was saved when the present show began, or nothing
        self.before = Mapping(), False, ""      # what was there before the first show: the mapping, whether it was on, and its name
        self._dirty, self._lock = False, threading.Lock()
        saved = saved if isinstance(saved, dict) else {}
        self.typed = {key: {str(name): text for name, text in words.items() if isinstance(text, str)} for key, words in saved.items() if key in CATALOG and isinstance(words, dict)}

    def save(self):
        """Write what somebody has typed, for the next time. Called every few seconds."""
        with self._lock:
            if not self._dirty:
                return
            self._dirty = False
            typed = {key: dict(words) for key, words in self.typed.items()}
        if not config.update(show_words=typed):
            self._dirty = True

    # -- what is on
    def on(self):
        """The key of the ready show that is on, also if somebody has changed it. Otherwise nothing."""
        return self._from(self.plans.mapping) if self.plans.on else ""

    @staticmethod
    def _from(mapping):
        """Which show a mapping comes from. Its setlists have the name of the show."""
        titles = {layer.content.key.split(": ")[0] for layer in mapping.layers if layer.content.kind == "setlist" and ": " in layer.content.key}
        return next((key for key, show in CATALOG.items() if show.title in titles), "")

    def _untouched(self, mapping):
        """Whether a mapping is a ready show as it came."""
        key = self._from(mapping)
        if not key:
            return False
        try:
            fresh, _ = CATALOG[key].build(self.typed.get(key))
        except Mistake:
            return False
        names = [layer.content for layer in mapping.layers]         # its setlists may have got other names
        fresh = replace(fresh, layers=tuple(replace(layer, content=there) if layer.content.kind == there.kind == "setlist" else layer for layer, there in zip(fresh.layers, names, strict=False)))
        return _resting(fresh) == _resting(mapping)

    def _lowest(self):
        """(the number of the lowest layer that plays a setlist, its entries): the parts that Next leads through."""
        with self.plans.lock:
            found = ((layer.id, self.plans.setlists.get(layer.content.key)) for layer in self.plans.mapping.layers if layer.on and layer.content.kind == "setlist")
            return next(((number, setlist.entries) for number, setlist in found if setlist), ("", ()))

    def parts(self):
        """The names of the parts of the show that is on."""
        return tuple(entry.name for entry in self._lowest()[1])

    def state(self):
        """What the controls show about it."""
        on = self.on()
        if not on:
            again = self.plans.again
            return {"on": "", "parts": [], "redo": CATALOG[key].title if again and (key := self._from(again)) else ""}
        layer, entries = self._lowest()
        return {"on": on, "title": CATALOG[on].title, "words": bool(CATALOG[on].fields), "layer": layer, "parts": [(entry.id, entry.name) for entry in entries], "undo": self.can_go_back, "kept": self.kept}

    def words(self, key):
        """What the fields of a show hold now: what somebody typed the last time, or what is usual."""
        show, typed = CATALOG[key], self.typed.get(key, {})
        found = {}
        for field in show.fields:
            try:
                found[field.key] = field.read(typed.get(field.key))
            except Mistake:         # the settings file may have been changed by hand
                found[field.key] = field.usual()
        return found

    # -- starting
    def start(self, key, typed=None):
        """Begin a show with these words, or with those of the last time. Raises ``Mistake`` before anything has changed."""
        show = CATALOG.get(key)
        if show is None:
            raise Mistake("there is no such show")
        words = self.words(key) if typed is None else show.words(typed)
        mapping, setlists = show.build(words)
        with self.plans.lock:
            again = self.plans.exchanged(GESTURE)
            if not again and not self.on():     # one show after the other, and it is still the time before the first one that counts
                self.before = self.plans.mapping, self.plans.on, self.plans.name
            kept = self._keep()
            self.kept = kept or (self.kept if again else "")
            mapping = self._lend(mapping, setlists)
            self.plans.exchange(from_now(mapping, *self.moment()), GESTURE)
            typed = {field.key: words[field.key] for field in show.fields if words[field.key] != field.usual()}
            if typed != self.typed.get(key, {}):
                with self._lock:
                    self.typed, self._dirty = {**self.typed, key: typed}, True

    def _keep(self):
        """Save what is there under a name, if somebody has made it and not saved it. Returns the name."""
        plans = self.plans
        if plans.mapping == Mapping() or plans.mapping in plans.saved.values() or self._untouched(plans.mapping) or len(plans.saved) >= MOST_SAVED:
            return ""
        name = next(name for name in (f"My setup {number}" for number in range(1, MOST_SAVED + 2)) if name not in plans.saved)
        plans.saved = {**plans.saved, name: plans.mapping}
        return name

    def _lend(self, mapping, setlists):
        """Put the setlists of a show among those of the studio. A list that somebody has changed stays, and the show gets a new one."""
        plans, names = self.plans, {}
        played = plans.played()
        there = {name: setlist for name, setlist in plans.setlists.items() if name in played or not self._lent(name, setlist)}
        for name, setlist in setlists.items():
            names[name] = next(free for free in (name, *(f"{name} {number}" for number in range(2, MOST_SAVED + 3))) if there.get(free, setlist) == setlist)
            there[names[name]] = setlist
        if len(there) > MOST_SAVED:
            raise Mistake(f"no more than {MOST_SAVED} setlists can be saved")
        plans.setlists = there
        return replace(mapping, layers=tuple(replace(layer, content=Content("setlist", names[layer.content.key], names[layer.content.key])) if layer.content.kind == "setlist" else layer
                                             for layer in mapping.layers))

    @staticmethod
    def _lent(name, setlist):
        """Whether a setlist came with a show, and nobody has changed it."""
        show = next((show for show in CATALOG.values() if name.startswith(f"{show.title}: ")), None)
        return show is not None and setlist in show.build()[1].values()

    # -- and back
    def step(self, back=True):
        """Undo or redo anything. Returns what there is to tell if a show ends or begins with that, and None if there was no step to take."""
        with self.plans.lock:
            before = self.on()
            if not self.plans.undo(back):
                return None
            after = self.on()
        if after == before:
            return ""
        return f"{CATALOG[after].title} is on again" if after else f"{CATALOG[before].title} has ended. {'Redo' if back else 'Undo'} brings it back."

    @property
    def can_go_back(self):
        """Whether nothing has been changed since the show began, so that one step brings back what was there before."""
        return self.plans.exchanged(GESTURE)

    def back(self):
        """What was there before the first of the shows that somebody has tried. Returns whether there was something."""
        with self.plans.lock:
            if not self.can_go_back or not self.plans.undo():
                return False
            if self.kept and self.plans.saved.get(self.kept) == self.plans.mapping and self.plans.name != self.kept:       # it was only saved for safety
                self.plans.saved = {name: mapping for name, mapping in self.plans.saved.items() if name != self.kept}
            self.kept = ""
            return True

    def end(self):
        """End the show that is on, also if somebody has changed it since. What was there before the first show comes back. Returns whether there was one to end.

        A show that somebody has changed is their work, so it is saved first, and ``kept`` is its name.
        """
        plans = self.plans
        with plans.lock:
            if not self.on():
                return False
            if not self.back() or self.on():
                kept, (mapping, on, name) = self._keep(), self.before
                plans.exchange(mapping, "the end of a ready show")
                plans.switch(on)
                self.kept, plans.name = kept, name if name in plans.saved else ""
            return True

    def make_room(self):
        """Somebody has chosen a visual, and wants to see it: end the show that is on, and switch a mapping off that has only visuals of its own."""
        with self.plans.lock:
            self.end()
            if not self.plans.show_is_on:
                self.plans.switch(False)
