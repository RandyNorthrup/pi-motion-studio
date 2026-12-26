"""What a mapping consists of, checked, and kept in a file.

A mapping has layers and zones. A layer is a stream of pictures: the show, a
visual, a setlist, a picture, a film or a color. A zone is a place on the stage
that shows one or more layers. All of these are values that never change; an
edit makes a new mapping. The display loop can therefore use one for a whole
frame while a phone is editing the next.
"""

from dataclasses import asdict, dataclass, field, fields, replace
import json
import logging
import math
import os
import threading

from .. import config
from . import forms, paths
from .library import POOLS
from .shapes import UNIT, area, convex, crossing, pixels, proportion, rectangle

log = logging.getLogger(__name__)

SHAPES = "rectangle", "ellipse", "polygon", "figure", "text"      # a figure is one of the ready shapes of forms.py
FITS = "window", "cover", "contain", "stretch"  # the zone is a window to the stage, or the picture fills it, lies in it as a whole, or is stretched to its size
BLENDS = "normal", "add", "screen", "multiply"
CONTENTS = "show", "visual", "setlist", "picture", "video", "color", "black"
CHANGES = "melt", "fade", "cut", "black"        # how one visual of a setlist follows another
UNITS = "seconds", "bars"
MOST_LAYERS, MOST_ZONES, MOST_POINTS, MOST_ENTRIES, MOST_PICKS, MOST_SAVED = 12, 32, 32, 200, 200, 200
FAR = 0.5               # how far outside of the stage a corner may be
STEPS = 100             # that can be undone


class Mistake(ValueError):
    """Something that somebody has sent makes no sense. The text says what."""


# -- reading ----------------------------------------------------------------------------
def _text(value, most=60):
    if not isinstance(value, str):
        raise Mistake("a name has to be text")
    return "".join(c for c in " ".join(value.split()) if c.isprintable())[:most]


def _number(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Mistake(f"{what} has to be a number")
    return round(min(high, max(low, float(value))), 5)


def _one(value, options, what):
    if value not in options:
        raise Mistake(f"{what} has to be one of {', '.join(options)}")
    return value


def _yes(value, what):
    if not isinstance(value, bool):
        raise Mistake(f"{what} has to be true or false")
    return value


def _id(value):
    if not (isinstance(value, str) and 0 < len(value) <= 16 and value.isascii() and value.isalnum()):
        raise Mistake("this has no valid number")
    return value


def _list(value, most, what):
    if not isinstance(value, (list, tuple)):
        raise Mistake(f"{what} have to be a list")
    if len(value) > most:
        raise Mistake(f"no more than {most} {what} are possible")
    return value


def _points(value, least, most, what):
    points = tuple((_number(p[0], -FAR, 1 + FAR, "a corner"), _number(p[1], -FAR, 1 + FAR, "a corner")) if isinstance(p, (list, tuple)) and len(p) == 2
                   else _list(None, 0, what) for p in _list(value, most, what))
    if len(points) < least:
        raise Mistake(f"{what} need at least {least} corners")
    return points


def _table(value, what):
    if not isinstance(value, dict):
        raise Mistake(f"{what} cannot be read")
    return value


def _unique(things, what):
    if len({thing.id for thing in things}) != len(things):
        raise Mistake(f"two {what} have the same number")
    return things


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
        data = _table(data, "the content of a layer")
        kind = _one(data.get("kind", "show"), CONTENTS, "the content")
        key, color = _text(data.get("key", ""), 80), _list(data.get("color", (255, 255, 255)), 3, "colors")
        if kind in ("visual", "setlist", "picture", "video") and not key:
            raise Mistake("choose what this layer shows")
        if kind in ("picture", "video") and (key.startswith(".") or "/" in key or "\\" in key):
            raise Mistake("there is no such file")
        if len(color) != 3:
            raise Mistake("a color has three numbers")
        return cls(kind, key, _text(data.get("name", ""), 120), tuple(int(_number(c, 0, 255, "a color")) for c in color))


@dataclass(frozen=True)
class Layer:
    id: str
    name: str = "Layer"
    content: Content = Content()
    on: bool = True
    opacity: float = 1.0
    blend: str = "normal"

    @classmethod
    def read(cls, data):
        data = _table(data, "a layer")
        return cls(_id(data.get("id")), _text(data.get("name", "")) or "Layer", Content.read(data.get("content", {})), _yes(data.get("on", True), "on"),
                   _number(data.get("opacity", 1.0), 0, 1, "the opacity"), _one(data.get("blend", "normal"), BLENDS, "the blend"))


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
        data = _table(data, "a zone")
        shape = _one(data.get("shape", "rectangle"), SHAPES, "the shape")
        figure = _one(data.get("figure"), tuple(forms.FIGURES), "the ready shape") if shape == "figure" else ""
        text = _text(data.get("text", ""), forms.MOST_LETTERS).strip() if shape == "text" else ""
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
        shown = tuple(dict.fromkeys(_id(number) for number in _list(data.get("layers", ()), MOST_LAYERS, "layers")))
        return cls(_id(data.get("id")), _text(data.get("name", "")) or "Zone", shape, points, frame or None,
                   shown if layers is None else tuple(number for number in shown if number in layers), _one(data.get("fit", "window"), FITS, "the fit"),
                   turn if type(turn) is int and 0 <= turn < 4 else 0, _yes(data.get("flip", False), "flip"), _number(data.get("soft", 0.0), 0, 1, "the soft edge"),
                   _yes(data.get("outside", False), "outside"), _yes(data.get("on", True), "on"), _number(data.get("opacity", 1.0), 0, 1, "the opacity"),
                   figure, text, path, _one(data.get("way", "loop"), paths.WAYS, "the way"), _yes(data.get("curved", True), "curved"),
                   _one(data.get("facing", "still"), paths.FACINGS, "the facing"), _number(data.get("lap", 8.0), 0.25, 600, "the time"),
                   _one(data.get("lap_unit", "seconds"), UNITS, "the unit"), _number(data.get("lead", 0.0), 0, 1, "the start"), _yes(data.get("moves", True), "moves"))

    @property
    def travels(self):
        """Whether it is on its way along a path."""
        return self.moves and len(self.path) > 1

    @property
    def covers(self):
        """Whether this is the whole projection. Nothing that shows the same can be seen on top of it."""
        return self.shape == "rectangle" and self.points == UNIT and not self.outside


@dataclass(frozen=True)
class Mapping:
    """``layers`` begins with the lowest one."""

    layers: tuple = (Layer("l1", "Show"),)
    zones: tuple = (Zone("z1", "Everything", layers=("l1",)),)

    @classmethod
    def read(cls, data):
        data = _table(data, "the mapping")
        layers = _unique(tuple(map(Layer.read, _list(data.get("layers", ()), MOST_LAYERS, "layers"))), "layers")
        numbers = {layer.id for layer in layers}
        return cls(layers, _unique(tuple(Zone.read(zone, numbers) for zone in _list(data.get("zones", ()), MOST_ZONES, "zones")), "zones"))

    def layer(self, number):
        return next((layer for layer in self.layers if layer.id == number), None)

    def zone(self, number):
        return next((zone for zone in self.zones if zone.id == number), None)

    def with_layer(self, number, **changes):
        return replace(self, layers=tuple(replace(layer, **changes) if layer.id == number else layer for layer in self.layers))

    def with_zone(self, number, **changes):
        return replace(self, zones=tuple(replace(zone, **changes) if zone.id == number else zone for zone in self.zones))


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
    path, way, curved = paths.ready(_one(kind, tuple(paths.READY), "the path"), middle)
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


def with_form(mapping, facts, beside=None):
    """(a mapping with one more zone that is a ready shape or a text, its number). ``facts`` are its ``shape`` and ``figure`` or ``text``.

    It shows what the zone ``beside`` shows. A letter comes next to the letter before. All of the picture lies in it,
    because the part of a large one that is behind a letter may well be dark.
    """
    zones, before = mapping.zones, mapping.zone(beside)
    if facts.get("shape") not in ("figure", "text"):
        facts = {**facts, "points": forms.corners(1.5)}
    if len(zones) == 1 and zones[0].covers:
        zones = ()          # it would show the same all around
    if len(zones) >= MOST_ZONES:
        raise Mistake(f"there is room for {MOST_ZONES} zones")
    number = fresh_id("z", {zone.id for zone in mapping.zones})
    shown = before.layers if before else tuple(layer.id for layer in mapping.layers[:1])
    name = forms.FIGURES.get(facts.get("figure"), "") or str(facts.get("text", "")) or f"{str(facts.get('shape')).title()} {number[1:]}"
    fresh, step = Zone.read({"id": number, "name": name[:40], "layers": shown, "fit": "cover" if facts.get("shape") in ("figure", "text") else "window", **facts}), len(zones) % 6 * 0.03
    if fresh.shape not in ("figure", "text"):
        return replace(mapping, zones=(*zones, replace(fresh, points=tuple((x + step, y + step) for x, y in fresh.points)))), number
    points = before and before.shape == fresh.shape == "text" and forms.beside(before.text, before.points, fresh.text)
    return replace(mapping, zones=(*zones, replace(fresh, points=points or forms.corners(forms.outline(fresh)[1], (0.5 + step, 0.42 + step))))), number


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
        data = _table(data, "an entry")
        kind = _one(data.get("kind", "visual"), ("visual", "shuffle"), "the entry")
        key, pool = _text(data.get("key", ""), 80), _one(data.get("pool", "best"), (*POOLS, "picks"), "the pool")
        picks = tuple((_text(pick[0], 80), _text(pick[1], 120)) if isinstance(pick, (list, tuple)) and len(pick) == 2 else _list(None, 0, "visuals")
                      for pick in _list(data.get("picks", ()), MOST_PICKS, "visuals"))
        if kind == "visual" and not key:
            raise Mistake("choose a visual for the entry")
        if kind == "shuffle" and pool == "picks" and not picks:
            raise Mistake("choose some visuals to shuffle")
        unit = _one(data.get("unit", "seconds"), UNITS, "the unit")
        return cls(_id(data.get("id")), kind, key, _text(data.get("name", ""), 120), pool, picks, _number(data.get("every", 0), 0, 3600, "the time of a visual"),
                   _number(data.get("length", 30), 1, 36000, "the length"), unit, _yes(data.get("hold", False), "hold"),
                   _one(data.get("change", "melt"), CHANGES, "the transition"), _number(data.get("change_seconds", 2.5), 0.1, 20, "the transition"))


@dataclass(frozen=True)
class Setlist:
    entries: tuple = ()
    end: str = "loop"               # or "stop": stay on the last visual

    @classmethod
    def read(cls, data):
        data = _table(data, "the setlist")
        return cls(_unique(tuple(map(Entry.read, _list(data.get("entries", ()), MOST_ENTRIES, "entries"))), "entries"),
                   _one(data.get("end", "loop"), ("loop", "stop"), "the end"))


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
                yield _text(name), read(value)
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

    def change(self, mapping, gesture=""):
        """Go on with another mapping. Changes with the same ``gesture`` are undone together."""
        with self.lock:
            if mapping != self.mapping:
                self._past.note(self.mapping, gesture)
                self.mapping = mapping
                self._changed()

    def start_over(self):
        """One zone with the show, as in the beginning. Everything that was saved stays, and undo brings back what was there."""
        with self.lock:
            self.change(Mapping())
            self.name = ""

    def undo(self, back=True):
        """Take back the last step, or with ``back=False`` the last undo. Returns whether there was one."""
        with self.lock:
            source, target = (self._past.before, self._past.after) if back else (self._past.after, self._past.before)
            if not source:
                return False
            target.append(self.mapping)
            self.mapping, self._past.gesture = source.pop(), ""
            self._changed()
            return True

    # -- by name ----------------------------------------------------------------------------------
    @staticmethod
    def _named(name, table):
        name = _text(name)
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
    data = {"layers": [asdict(layer) for layer in mapping.layers], "zones": [asdict(zone) for zone in mapping.zones]}
    for edit in _list(edits, 200, "changes"):
        edit = _table(edit, "a change")
        part, do = _one(edit.get("part"), ("layers", "zones"), "the part"), _one(edit.get("do", "set"), ("set", "add", "move", "delete"), "the change")
        things, number = data[part], edit.get("id")
        value, to = _table(edit.get("value", {}), "the value"), edit.get("to", len(things))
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


def fresh_id(letter, taken):
    """A number for something new."""
    return next(f"{letter}{i}" for i in range(1, 1000) if f"{letter}{i}" not in taken)

