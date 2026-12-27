"""What a mapping consists of, checked, and kept in a file.

A mapping has layers and zones. A layer is a stream of pictures: the show, a
visual, a setlist, a picture, a film or a color. A zone is a place on the stage
that shows one or more layers. All of these are values that never change; an
edit makes a new mapping. The display loop can therefore use one for a whole
frame while a phone is editing the next.
"""

from dataclasses import asdict, dataclass, field, fields, replace
from functools import cached_property
import json
import logging
import os
import threading

from .. import config
from . import checks, effects, forms, paths
from .checks import Mistake
from .drive import Drive
from .library import POOLS
from .shapes import UNIT, area, convex, crossing, pixels, proportion, rectangle

log = logging.getLogger(__name__)

SHAPES = "rectangle", "ellipse", "polygon", "figure", "text"      # a figure is one of the ready shapes of forms.py
FITS = "window", "cover", "contain", "stretch"  # the zone is a window to the stage, or the picture fills it, lies in it as a whole, or is stretched to its size
BLENDS = "normal", "add", "screen", "multiply", "lighten", "darken", "subtract", "exclusion"
SIDES = "", "a", "b"    # of the crossfader
CONTENTS = "show", "visual", "setlist", "picture", "video", "color", "black"
CHANGES = "melt", "fade", "cut", "black"        # how one visual of a setlist follows another
UNITS = "seconds", "bars"
MOST_LAYERS, MOST_ZONES, MOST_POINTS, MOST_ENTRIES, MOST_PICKS, MOST_SAVED = 12, 32, 32, 200, 200, 200
FAR = 0.5               # how far outside of the stage a corner may be
STEPS = 100             # that can be undone
EDGE = 0.04             # how far from the edge of the stage something new stands


def _points(value, least, most, what):
    points = tuple((checks.number(p[0], -FAR, 1 + FAR, "a corner"), checks.number(p[1], -FAR, 1 + FAR, "a corner")) if isinstance(p, (list, tuple)) and len(p) == 2
                   else checks.list_of(None, 0, what) for p in checks.list_of(value, most, what))
    if len(points) < least:
        raise Mistake(f"{what} need at least {least} corners")
    return points


# -- the parts of a mapping -----------------------------------------------------------------
@dataclass(frozen=True)
class Content:
    """What a layer shows. ``key`` is that of a visual, the name of a setlist, or that of a file."""

    kind: str = "show"
    key: str = ""
    name: str = ""
    color: tuple = (255, 255, 255)

    @classmethod
    def read(cls, data):
        data = checks.table(data, "the content of a layer")
        kind = checks.one(data.get("kind", "show"), CONTENTS, "the content")
        key, color = checks.text(data.get("key", ""), 80), checks.list_of(data.get("color", (255, 255, 255)), 3, "colors")
        if kind in ("visual", "setlist", "picture", "video") and not key:
            raise Mistake("choose what this layer shows")
        if kind in ("picture", "video") and (key.startswith(".") or "/" in key or "\\" in key):
            raise Mistake("there is no such file")
        if len(color) != 3:
            raise Mistake("a color has three numbers")
        return cls(kind, key, checks.text(data.get("name", ""), 120), tuple(int(checks.number(c, 0, 255, "a color")) for c in color))


@dataclass(frozen=True)
class Layer:
    id: str
    name: str = "Layer"
    content: Content = Content()
    on: bool = True
    opacity: float = 1.0
    blend: str = "normal"
    side: str = ""                  # of the crossfader. Without one it is always there
    move: Drive | None = None       # what moves the opacity
    effects: tuple = ()

    @classmethod
    def read(cls, data):
        data = checks.table(data, "a layer")
        return cls(checks.id_of(data.get("id")), checks.text(data.get("name", "")) or "Layer", Content.read(data.get("content", {})), checks.yes(data.get("on", True), "on"),
                   checks.number(data.get("opacity", 1.0), 0, 1, "the opacity"), checks.one(data.get("blend", "normal"), BLENDS, "the blend"),
                   checks.one(data.get("side", ""), SIDES, "the side"), Drive.read(data["move"]) if data.get("move") else None, effects.read_all(data.get("effects")))


@dataclass(frozen=True)
class Zone:
    """A place on the stage. All but a polygon have four corners, which may lie as those of a flat surface seen from the side."""

    id: str
    name: str = "Zone"
    shape: str = "rectangle"
    points: tuple = UNIT
    frame: tuple | None = None      # the four corners of the picture in a polygon. None: as large as the polygon
    layers: tuple = ()
    fit: str = "window"
    turn: int = 0                   # quarters, clockwise
    flip: bool = False
    soft: float = 0.0               # how much of the way to the middle the edge fades
    outside: bool = False           # everything but this place
    on: bool = True
    opacity: float = 1.0
    figure: str = ""                # which of the ready shapes
    text: str = ""                  # letters, a number or a word
    path: tuple = ()                # points on the stage that the zone travels along, see paths.py. The first is where it rests.
    way: str = "loop"
    curved: bool = True
    facing: str = "still"
    lap: float = 8.0                # how long it takes to go around once, in seconds or bars
    lap_unit: str = "seconds"
    lead: float = 0.0               # which part of a lap it is ahead of the others
    moves: bool = True

    @classmethod
    def read(cls, data, layers=None):
        data = checks.table(data, "a zone")
        shape = checks.one(data.get("shape", "rectangle"), SHAPES, "the shape")
        figure = checks.one(data.get("figure"), tuple(forms.FIGURES), "the ready shape") if shape == "figure" else ""
        text = checks.text(data.get("text", ""), forms.MOST_LETTERS).strip() if shape == "text" else ""
        if shape == "text" and not text:
            raise Mistake("type some letters or a number")
        if forms.missing(text):
            raise Mistake(f"there is no outline for {forms.missing(text)}")
        points = _points(data.get("points", UNIT), 3 if shape == "polygon" else 4, MOST_POINTS if shape == "polygon" else 4, "zones")
        frame = data.get("frame") and _points(data["frame"], 4, 4, "pictures")
        path = _points(data.get("path") or (), 0, paths.MOST_STOPS, "points of a path")
        if len(path) == 1:
            raise Mistake("a path needs at least 2 points")
        for corners in ([frame] if frame else []) + ([points] if shape != "polygon" else []):
            if not convex(corners):
                raise Mistake("the corners do not lie on a flat surface")
        if shape == "polygon" and (abs(area(points)) < 1e-5 or crossing(points)):
            raise Mistake("the outline crosses itself")
        turn = data.get("turn", 0)
        shown = tuple(dict.fromkeys(checks.id_of(number) for number in checks.list_of(data.get("layers", ()), MOST_LAYERS, "layers")))
        return cls(checks.id_of(data.get("id")), checks.text(data.get("name", "")) or "Zone", shape, points, frame or None,
                   shown if layers is None else tuple(number for number in shown if number in layers), checks.one(data.get("fit", "window"), FITS, "the fit"),
                   turn if type(turn) is int and 0 <= turn < 4 else 0, checks.yes(data.get("flip", False), "flip"), checks.number(data.get("soft", 0.0), 0, 1, "the soft edge"),
                   checks.yes(data.get("outside", False), "outside"), checks.yes(data.get("on", True), "on"), checks.number(data.get("opacity", 1.0), 0, 1, "the opacity"),
                   figure, text, path, checks.one(data.get("way", "loop"), paths.WAYS, "the way"), checks.yes(data.get("curved", True), "curved"),
                   checks.one(data.get("facing", "still"), paths.FACINGS, "the facing"), checks.number(data.get("lap", 8.0), 0.25, 600, "the time"),
                   checks.one(data.get("lap_unit", "seconds"), UNITS, "the unit"), checks.number(data.get("lead", 0.0), 0, 1, "the start"), checks.yes(data.get("moves", True), "moves"))

    @property
    def travels(self):
        """Whether it is on its way along a path."""
        return self.moves and len(self.path) > 1

    @property
    def covers(self):
        """Whether this is the whole projection. Nothing that shows the same can be seen on top of it."""
        return self.shape == "rectangle" and self.points == UNIT and not self.outside


WHOLE = Zone("z1", "Everything", layers=("l1",))        # what there is at first
ONLY_SHAPES = "Light only falls on your shapes now. Undo brings the whole picture back."


@dataclass(frozen=True)
class Mapping:
    """``layers`` begins with the lowest one. ``effects`` are those of everything, also while the show has the whole projection."""

    layers: tuple = (Layer("l1", "Show"),)
    zones: tuple = (WHOLE,)
    effects: tuple = ()

    @classmethod
    def read(cls, data):
        data = checks.table(data, "the mapping")
        layers = checks.unique(tuple(map(Layer.read, checks.list_of(data.get("layers", ()), MOST_LAYERS, "layers"))), "layers")
        numbers = {layer.id for layer in layers}
        return cls(layers, checks.unique(tuple(Zone.read(zone, numbers) for zone in checks.list_of(data.get("zones", ()), MOST_ZONES, "zones")), "zones"),
                   effects.read_all(data.get("effects")))

    def layer(self, number):
        return next((layer for layer in self.layers if layer.id == number), None)

    def zone(self, number):
        return next((zone for zone in self.zones if zone.id == number), None)

    @property
    def kept(self):
        """The zones that stay when somebody adds a shape. The one from the beginning goes, as long as it is alone and nobody has changed it:
        it covers everything, so a shape that shows the same could not be seen. The page does so too, see ``untouched`` in mapping.js."""
        return () if self.zones == (WHOLE,) else self.zones

    @cached_property
    def _chains(self):
        everything = [(("all", effect.id), effect) for effect in self.effects]
        own = {layer.id: effects.Chain.of([*((("layer", effect.id), effect) for effect in layer.effects), *everything]) for layer in self.layers}
        return {"": effects.Chain.of(everything), **own}

    def chain(self, layer=""):
        """The effects of a layer and then those of everything, or only these without a ``layer``, see ``effects.Chain``."""
        return self._chains[layer]

    def without_effects(self):
        """No effects, no sides of the crossfader, and nothing that moves a fader by itself."""
        return replace(self, layers=tuple(replace(layer, effects=(), side="", move=None) for layer in self.layers), effects=())

    def with_effects(self, layer, chain):
        """Other effects for a layer, or for everything with ``""``."""
        return self.with_layer(layer, effects=chain) if layer else replace(self, effects=chain)

    def effects_of(self, layer):
        """The effects of a layer, or of everything for ``""``."""
        if not layer:
            return self.effects
        there = self.layer(layer)
        if there is None:
            raise Mistake("somebody has deleted this")
        return there.effects

    def with_layer(self, number, **changes):
        return replace(self, layers=tuple(replace(layer, **changes) if layer.id == number else layer for layer in self.layers))

    def with_zone(self, number, **changes):
        return replace(self, zones=tuple(replace(zone, **changes) if zone.id == number else zone for zone in self.zones))


def covers(layer, zone):
    """Whether nothing of what is below a layer can be seen in a zone."""
    return (layer.blend == "normal" and layer.opacity >= 1 and layer.move is None and layer.content.kind != "picture" and zone.fit != "contain"
            and not any(effect.works and effects.KINDS[effect.kind].clear for effect in layer.effects))


def at_first(thing, *names):
    """The defaults of these settings of a zone or a layer."""
    values = {fact.name: fact.default for fact in fields(thing) if fact.name in names}
    if "fit" in values and thing.shape in ("figure", "text"):       # see ``with_form``
        values["fit"] = "cover"
    return values


def dressed(mapping, number, content):
    """A mapping in which this zone shows something of its own, and all others what they have shown before.

    A layer that shows the same already is used again, because every stream of visuals costs time.
    """
    zone = mapping.zone(number)
    if zone is None:
        raise Mistake("somebody has deleted this")
    shared = {layer for other in mapping.zones if other.id != number for layer in other.layers}
    own = [layer for layer in mapping.layers if layer.id in zone.layers and layer.id not in shared]
    same = next((layer for layer in mapping.layers if content.kind != "color" and (layer.content.kind, layer.content.key) == (content.kind, content.key) and layer.on), None)
    if same is None and own:
        return mapping.with_zone(number, layers=(own[-1].id,)).with_layer(own[-1].id, content=content, on=True)
    if same is None:
        if len(mapping.layers) >= MOST_LAYERS:
            raise Mistake(f"there is room for {MOST_LAYERS} layers. Delete one that you do not need")
        name = fresh_id("l", {layer.id for layer in mapping.layers})
        same = Layer(name, f"Layer {name[1:]}", content)
        mapping = replace(mapping, layers=(*mapping.layers, same))
    return mapping.with_zone(number, layers=(same.id,))


def sent(mapping, number, kind):
    """A mapping in which this zone travels along a ready path. Without a ``kind`` it stays where it is."""
    zone = mapping.zone(number)
    if zone is None:
        raise Mistake("somebody has deleted this")
    if not kind:
        return mapping.with_zone(number, path=())
    middle = [sum(place) / len(zone.points) for place in zip(*zone.points, strict=True)]
    half = [max(abs(value - at) for value in place) for place, at in zip(zip(*zone.points, strict=True), middle, strict=True)]
    path, way, curved = paths.ready(checks.one(kind, tuple(paths.READY), "the path"), middle, half)
    return mapping.with_zone(number, path=path, way=way, curved=curved, moves=True)


def adjusted(mapping, edits):
    """A mapping with other settings of some zones and layers, or None if the ``edits`` are more than that. See ``edited``.

    This is what somebody sends many times a second while dragging a shape or a fader, so only what has a new setting is read again.
    """
    if not isinstance(edits, list) or not 0 < len(edits) <= 200:
        return None
    for edit in edits:
        if not isinstance(edit, dict) or edit.get("do", "set") != "set" or not isinstance(edit.get("value"), dict) or edit.get("part") not in ("zones", "layers"):
            return None
        part = edit["part"]
        things = getattr(mapping, part)
        before = next((thing for thing in things if thing.id == edit.get("id")), None)
        if before is None:
            raise Mistake("somebody has deleted this")
        data = {**asdict(before), **edit["value"], "id": before.id}
        after = Zone.read(data, {layer.id for layer in mapping.layers}) if part == "zones" else Layer.read(data)
        mapping = replace(mapping, **{part: tuple(after if thing is before else thing for thing in things)})
    return mapping


def reformed(mapping, number, facts):
    """A mapping in which this zone has another shape. It stays where it is and as high as it is, and gets the proportion of the new shape.

    ``facts`` are the new ``shape``, and its ``figure`` or ``text``.
    """
    zone = mapping.zone(number)
    if zone is None:
        raise Mistake("somebody has deleted this")
    points, shape = zone.points, facts.get("shape")
    if shape != "polygon" and (len(points) != 4 or not convex(points)):
        (left, top), (right, bottom) = (tuple(edge(place) for place in zip(*points, strict=True)) for edge in (min, max))
        points = rectangle(left, top, right, bottom)
    named = zone.name in (forms.FIGURES.get(zone.figure), zone.text[:40])       # nobody has given it a name of its own
    data = {**asdict(zone), "figure": "", "text": "", **facts, "points": points, "frame": None}
    fresh = Zone.read(data)
    if shape in ("figure", "text"):
        before = forms.outline(zone)[1] if zone.shape in ("figure", "text") else proportion(pixels(points))
        wider = forms.widened(points, forms.outline(fresh)[1] / before)
        fresh = Zone.read({**data, "points": wider, "name": (forms.FIGURES.get(fresh.figure) or fresh.text)[:40] if named else zone.name})
    return replace(mapping, zones=tuple(fresh if each.id == number else each for each in mapping.zones))


def stand_free(points, zones):
    """The points of something new, moved to where it covers the ``zones`` the least. If it covers none, it stays where it is."""
    def box(points):
        return [edge(place) for edge in (min, max) for place in zip(*points, strict=True)]
    (left, top, right, bottom), others = box(points), [box(zone.points) for zone in zones]

    def covers(way):
        x, y = way
        much = sum(max(0.0, min(end, right + x) - max(begin, left + x)) * max(0.0, min(low, bottom + y) - max(high, top + y)) for begin, high, end, low in others)
        return round(much, 2), abs(x) + abs(y)
    ways = [[EDGE - low + (1 - 2 * EDGE - high + low) * part / 8 for part in range(9)] for low, high in ((left, right), (top, bottom))]
    x, y = min(((0.0, 0.0), *((x, y) for x in ways[0] for y in ways[1])), key=covers)
    return tuple((round(a + x, 5), round(b + y, 5)) for a, b in points)


def with_form(mapping, facts, beside=None):
    """(a mapping with one more zone that is a ready shape or a text, its number). ``facts`` are its ``shape`` and ``figure`` or ``text``.

    It shows what the zone ``beside`` shows, if that is anything. A letter comes next to the letter before. All of the picture lies in it,
    because the part of a large one that is behind a letter may well be dark.
    """
    zones, before = mapping.kept, mapping.zone(beside)
    if facts.get("shape") not in ("figure", "text"):
        facts = {**facts, "points": forms.corners(1.5)}
    if len(zones) >= MOST_ZONES:
        raise Mistake(f"there is room for {MOST_ZONES} zones")
    number = fresh_id("z", {zone.id for zone in zones})
    shown = before and before.layers or tuple(layer.id for layer in mapping.layers[:1])
    name = forms.FIGURES.get(facts.get("figure"), "") or str(facts.get("text", "")) or f"{str(facts.get('shape')).title()} {number[1:]}"
    fresh = Zone.read({"id": number, "name": name[:40], "layers": shown, "fit": "cover" if facts.get("shape") in ("figure", "text") else "window", **facts})
    if fresh.shape not in ("figure", "text"):
        return replace(mapping, zones=(*zones, replace(fresh, points=stand_free(fresh.points, zones)))), number
    points = before and before.shape == fresh.shape == "text" and forms.beside(before.text, before.points, fresh.text)
    return replace(mapping, zones=(*zones, replace(fresh, points=points or stand_free(forms.corners(forms.outline(fresh)[1], (0.5, 0.42)), zones)))), number


# -- setlists -------------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    """A part of a setlist: one visual, or one after the other from a pool, for a while."""

    id: str
    kind: str = "visual"            # or "shuffle"
    key: str = ""
    name: str = ""
    pool: str = "best"              # of a shuffle: a pool of the library, or "picks"
    picks: tuple = ()               # (key, name) of visuals
    every: float = 0.0              # how long each visual of a shuffle stays, in units. 0: one for the whole entry
    length: float = 30.0
    unit: str = "seconds"
    hold: bool = False              # stay until somebody goes on
    change: str = "melt"            # how this entry begins
    change_seconds: float = 2.5

    @classmethod
    def read(cls, data):
        data = checks.table(data, "an entry")
        kind = checks.one(data.get("kind", "visual"), ("visual", "shuffle"), "the entry")
        key, pool = checks.text(data.get("key", ""), 80), checks.one(data.get("pool", "best"), (*POOLS, "picks"), "the pool")
        picks = tuple((checks.text(pick[0], 80), checks.text(pick[1], 120)) if isinstance(pick, (list, tuple)) and len(pick) == 2 else checks.list_of(None, 0, "visuals")
                      for pick in checks.list_of(data.get("picks", ()), MOST_PICKS, "visuals"))
        if kind == "visual" and not key:
            raise Mistake("choose a visual for the entry")
        if kind == "shuffle" and pool == "picks" and not picks:
            raise Mistake("choose some visuals to shuffle")
        unit = checks.one(data.get("unit", "seconds"), UNITS, "the unit")
        return cls(checks.id_of(data.get("id")), kind, key, checks.text(data.get("name", ""), 120), pool, picks, checks.number(data.get("every", 0), 0, 3600, "the time of a visual"),
                   checks.number(data.get("length", 30), 1, 36000, "the length"), unit, checks.yes(data.get("hold", False), "hold"),
                   checks.one(data.get("change", "melt"), CHANGES, "the transition"), checks.number(data.get("change_seconds", 2.5), 0.1, 20, "the transition"))


@dataclass(frozen=True)
class Setlist:
    entries: tuple = ()
    end: str = "loop"               # or "stop": stay on the last visual

    @classmethod
    def read(cls, data):
        data = checks.table(data, "the setlist")
        return cls(checks.unique(tuple(map(Entry.read, checks.list_of(data.get("entries", ()), MOST_ENTRIES, "entries"))), "entries"),
                   checks.one(data.get("end", "loop"), ("loop", "stop"), "the end"))


# -- the file -------------------------------------------------------------------------------
def _facts(thing):
    """A zone, a layer or anything else from here as a table, for the file."""
    return {each.name: getattr(thing, each.name) for each in fields(thing)}


@dataclass
class _Past:
    """What can be undone. Edits that belong to one movement of a hand are one step."""

    before: list = field(default_factory=list)
    after: list = field(default_factory=list)
    gesture: str = ""

    def note(self, old, gesture):
        if not gesture or gesture != self.gesture:
            self.before = [*self.before[-STEPS + 1:], old]
        self.after, self.gesture = [], gesture


class Plans:
    """The mapping that is on, everything that was saved by name, and the setlists. May be used by several threads."""

    def __init__(self, path=None):
        self.path = path or config.CONFIG_FILE.with_name(".motion_studio_mapping.json")
        self.lock = threading.RLock()
        self.mapping, self.on, self.name = Mapping(), False, ""
        self.saved, self.setlists = {}, {}
        self.revision, self._past, self._dirty = 1, _Past(), False
        self._whole = []        # what undo and redo also bring back, for a mapping that was exchanged: (the mapping, whether it was on, its name)
        self._read()

    # -- reading and writing ----------------------------------------------------------------
    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            log.warning("cannot read the mappings: %s", error)
            try:  # perhaps somebody can still save something from it
                self.path.replace(self.path.with_suffix(".damaged"))
            except OSError:
                pass
            return
        data = data if isinstance(data, dict) else {}
        self.setlists = dict(self._all(data.get("setlists"), Setlist.read))
        self.saved = dict(self._all(data.get("saved"), Mapping.read))
        self.mapping = next((mapping for _, mapping in self._all({"now": data.get("now", {})}, Mapping.read)), self.mapping) if data.get("now") else self.mapping
        self.on, self.name = data.get("on") is True, data["name"] if data.get("name") in self.saved else ""

    @staticmethod
    def _all(table, read):
        """Everything of a table that makes sense."""
        for name, value in (table if isinstance(table, dict) else {}).items():
            try:
                yield checks.text(name), read(value)
            except Mistake as error:
                log.warning("left out %s of the mappings: %s", name, error)

    def save(self):
        """Write what has changed. Called every few seconds."""
        with self.lock:
            if not self._dirty:
                return
            self._dirty = False
            data = {"on": self.on, "name": self.name, "now": self.mapping, "saved": self.saved, "setlists": self.setlists}
        text = json.dumps(data, default=_facts, separators=(",", ":"))
        fresh = self.path.with_suffix(".new")
        try:
            with fresh.open("w", encoding="utf-8") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            fresh.replace(self.path)
        except OSError as error:
            log.warning("cannot save the mappings: %s", error)

    def _changed(self):
        self.revision += 1
        self._dirty = True

    # -- the mapping that is on -------------------------------------------------------------------
    def switch(self, on):
        with self.lock:
            if self.on != on:
                self.on = on
                self._changed()

    @property
    def show_is_on(self):
        """Whether the show can be seen. Without a mapping it has the whole projection, and otherwise a zone has to show its layer, with none on top that covers it."""
        return not self.on or any(zone.on and self._has_show(zone) for zone in self.mapping.zones)

    def _has_show(self, zone):
        shown = [layer for layer in self.mapping.layers if layer.on and layer.id in zone.layers]
        lowest = max((place for place, layer in enumerate(shown) if not layer.side and covers(layer, zone)), default=0)
        return any(layer.content.kind == "show" for layer in shown[lowest:])

    def change(self, mapping, gesture=""):
        """Go on with another mapping. Changes with the same ``gesture`` are undone together."""
        with self.lock:
            if mapping != self.mapping:
                self._past.note(self.mapping, gesture)
                self.mapping = mapping
                self._changed()

    def exchange(self, mapping, gesture):
        """Another mapping instead of this one, and switched on. Undo also brings back the name, and whether the mapping was on."""
        with self.lock:
            if not self.exchanged(gesture):
                self._whole = [*self._whole[-9:], (self.mapping, self.on, self.name)]
            self.change(mapping, gesture)
            self.name = ""
            self.switch(True)

    def exchanged(self, gesture):
        """Whether the last step was an exchange with this gesture."""
        return bool(self._past.before) and self._past.gesture == gesture

    def played(self):
        """The names of the setlists in all mappings, also in those that undo and redo bring back."""
        with self.lock:
            return {layer.content.key for mapping in (self.mapping, *self.saved.values(), *self._past.before, *self._past.after) for layer in mapping.layers if layer.content.kind == "setlist"}

    def start_over(self):
        """One zone with the show, as in the beginning. Everything that was saved stays, and undo brings back what was there."""
        with self.lock:
            self.change(Mapping())
            self.name = ""

    @property
    def again(self):
        """The mapping that a redo would bring, or None."""
        after = self._past.after
        return after[-1] if after else None

    def undo(self, back=True):
        """Take back the last step, or with ``back=False`` the last undo. Returns whether there was one."""
        with self.lock:
            source, target = (self._past.before, self._past.after) if back else (self._past.after, self._past.before)
            if not source:
                return False
            target.append(self.mapping)
            left, self.mapping, self._past.gesture = self.mapping, source.pop(), ""
            whole = next((whole for whole in self._whole if whole[0] is self.mapping), None)
            if whole:
                self._whole = [*(each for each in self._whole if each is not whole), (left, self.on, self.name)]
                _, self.on, self.name = whole
            self._changed()
            return True

    # -- by name ----------------------------------------------------------------------------------
    def take_back(self, gesture):
        """End this gesture as if it had never been, if it is still the last one. There is nothing to undo or to redo after that."""
        with self.lock:
            if not gesture or self._past.gesture != gesture or not self._past.before:
                return False
            self.mapping, self._past.gesture = self._past.before.pop(), ""
            self._changed()
            return True

    @staticmethod
    def _named(name, table):
        name = checks.text(name)
        if not name:
            raise Mistake("this needs a name")
        if name not in table and len(table) >= MOST_SAVED:
            raise Mistake(f"no more than {MOST_SAVED} can be saved")
        return name

    def save_as(self, name):
        with self.lock:
            self.name = name = self._named(name, self.saved)
            self.saved = {**self.saved, name: self.mapping}
            self._changed()

    def load(self, name):
        with self.lock:
            if name not in self.saved:
                raise Mistake("there is no such mapping")
            self.change(self.saved[name])
            self.name = name
            self._changed()

    def delete(self, name):
        with self.lock:
            self.saved = {key: value for key, value in self.saved.items() if key != name}
            self.name = "" if self.name == name else self.name
            self._changed()

    def put_setlist(self, name, setlist, old=""):
        """Save a setlist. ``old`` is its name until now; layers that play it follow."""
        with self.lock:
            name = self._named(name, self.setlists)
            if old and old != name:
                if name in self.setlists:
                    raise Mistake("another setlist has this name")
                self.setlists = {key: value for key, value in self.setlists.items() if key != old}
                self.mapping = replace(self.mapping, layers=tuple(
                    replace(layer, content=replace(layer.content, key=name, name=name)) if layer.content.kind == "setlist" and layer.content.key == old else layer
                    for layer in self.mapping.layers))
            self.setlists = {**self.setlists, name: setlist}
            self._changed()

    def delete_setlist(self, name):
        with self.lock:
            self.setlists = {key: value for key, value in self.setlists.items() if key != name}
            self._changed()

    # -- reports --------------------------------------------------------------------------------------
    def state(self):
        """What changes with every step, for the controls. This is short enough for a knob that somebody is turning."""
        with self.lock:
            return {"revision": self.revision, "on": self.on, "name": self.name, "changed": bool(self.name) and self.saved.get(self.name) != self.mapping,
                    "undo": bool(self._past.before), "redo": bool(self._past.after)}

    def report(self):
        """Everything, for the controls."""
        with self.lock:
            return {
                **self.state(), "mapping": asdict(self.mapping), "saved": sorted(self.saved, key=str.lower),
                "setlists": {name: asdict(self.setlists[name]) for name in sorted(self.setlists, key=str.lower)},
            }


def edited(mapping, edits):
    """A mapping after some changes: {"part": "layers" or "zones", "id", "do": "set", "add", "move" or "delete", "value", "to"}.

    Each change touches only what it names, so that several people and faders can work at the same time.
    """
    data = {"layers": [asdict(layer) for layer in mapping.layers], "zones": [asdict(zone) for zone in mapping.zones], "effects": [asdict(effect) for effect in mapping.effects]}
    for edit in checks.list_of(edits, 200, "changes"):
        edit = checks.table(edit, "a change")
        part, do = checks.one(edit.get("part"), ("layers", "zones"), "the part"), checks.one(edit.get("do", "set"), ("set", "add", "move", "delete"), "the change")
        things, number = data[part], edit.get("id")
        value, to = checks.table(edit.get("value", {}), "the value"), edit.get("to", len(things))
        at = next((place for place, thing in enumerate(things) if thing["id"] == number), None)
        if type(to) is not int:
            raise Mistake("the place must be a number")
        if do == "add":
            things.insert(max(0, to), {**value, "id": fresh_id(part[0], {thing["id"] for thing in things}) if at is not None or not number else number})
        elif at is None:
            raise Mistake("somebody has deleted this")
        elif do == "delete":
            del things[at]
        elif do == "move":
            things.insert(max(0, to), things.pop(at))
        else:
            things[at] = {**things[at], **value, "id": number}
    return Mapping.read(data)


def rewired(mapping, layer, do, facts):
    """A mapping after a change to the effects of a layer, or to those of everything for ``layer`` ``""``: (the mapping, the effect or "").

    ``do`` is "add" with a ``kind``, "set" with what changes, "turn" with ``turns``, which are pairs of the number of a knob and where it goes,
    "drive" with a ``knob`` and what moves it, "delete", "move" with ``to``, or "clear".
    """
    chain = list(mapping.effects_of(layer))
    checks.one(do, ("add", "set", "turn", "drive", "delete", "move", "clear"), "the change")
    number = facts.get("id")
    at = next((place for place, effect in enumerate(chain) if effect.id == number), None)
    if do == "clear":
        return mapping.with_effects(layer, ()), ""
    if do == "add":
        if len(chain) >= effects.MOST:
            raise Mistake(f"there is room for {effects.MOST} effects. Remove one that you do not need")
        number = fresh_id("e", {effect.id for effect in chain})
        chain.append(effects.Effect.read({**checks.table(facts.get("value", {}), "the effect"), "id": number, "kind": facts.get("kind")}))
    elif at is None:
        raise Mistake("somebody has deleted this")
    elif do == "delete":
        del chain[at]
    elif do == "turn":
        for turn in checks.list_of(facts.get("turns"), effects.KNOBS + 1, "knobs"):
            chain[at] = chain[at].turned(*checks.pair(turn, "a knob"))
    elif do == "drive":
        chain[at] = chain[at].driven(facts.get("knob"), facts.get("drive"))
    elif do == "move":
        to = facts.get("to")
        if type(to) is not int:
            raise Mistake("the place must be a number")
        chain.insert(max(0, to), chain.pop(at))
    else:
        there = asdict(chain[at])
        value = checks.table(facts.get("value", {}), "the value")
        kind = value.get("kind", there["kind"])
        start = there if kind == there["kind"] else {"on": there["on"], "amount": there["amount"]}
        chain[at] = effects.Effect.read({**start, **value, "id": number, "kind": kind})
    return mapping.with_effects(layer, tuple(chain)), number


def fresh_id(letter, taken):
    """A number for something new."""
    return next(f"{letter}{i}" for i in range(1, 1000) if f"{letter}{i}" not in taken)

