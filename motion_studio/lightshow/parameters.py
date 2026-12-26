"""Everything that can be moved from outside, under one name each: ``/layer/1/opacity``.

OSC, the layout for TouchOSC and the buttons of controllers build on this table.
Layers and zones have fixed places here, so that a fader keeps its meaning. A
place without a layer has the value None, and setting it does nothing.
"""

from dataclasses import replace
import math
import threading

from .board import FAVORITES, LAYERS, SCENES, SETLISTS, ZONES
from .mapping import BLENDS, CHANGES, Content

KINDS = "float", "int", "bool", "choice", "trigger"
MOST_VISUALS = 9_999_999    # the highest number that a visual can have


class Parameter:
    """One control. ``get`` returns its value and ``set`` takes a checked one. ``label`` may be a function, because names change.

    ``unit`` follows the value in what people read. ``named`` is False where the names of so many controls would only fill the network.
    """

    def __init__(self, path, kind, label, get, set, low=0.0, high=1.0, choices=(), unit="", named=True):  # noqa: A002
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        self.path, self.kind, self._label, self.get, self.set = path, kind, label, get, set
        self.low, self.high, self.choices, self.named = low, high, tuple(choices), named
        self.unit = unit

    @property
    def label(self):
        return self._label() if callable(self._label) else self._label

    def read(self, value):
        """A value from outside as this parameter needs it, or ValueError."""
        number = isinstance(value, (int, float)) and math.isfinite(value)
        if self.kind == "choice":
            if value in self.choices:
                return value
            if number and 0 <= int(value) < len(self.choices):  # also by its place
                return self.choices[int(value)]
            raise ValueError(f"{self.path} has to be one of {', '.join(self.choices)}")
        if not number:
            raise ValueError(f"{self.path} has to be a number")
        if self.kind in ("bool", "trigger"):
            return value >= 0.5
        value = min(self.high, max(self.low, value))
        return round(value) if self.kind == "int" else float(value)


class Registry:
    """All parameters by their path. May be used by several threads."""

    def __init__(self):
        self._all, self._lock = {}, threading.Lock()
        self._stamp, self._known = 0, {}        # path: (value, when it changed)

    def add(self, parameter):
        if parameter.path in self._all:
            raise ValueError(f"{parameter.path} is there already")
        self._all[parameter.path] = parameter
        return parameter

    def get(self, path):
        """The parameter with this path, or None."""
        return self._all.get(path)

    def __iter__(self):
        return iter(self._all.values())

    def __len__(self):
        return len(self._all)

    def set(self, path, value):
        """Move a control. Raises KeyError for an unknown path and ValueError for a value that makes no sense."""
        parameter = self._all[path]
        value = parameter.read(value)
        if parameter.kind != "trigger":
            parameter.set(value)
        elif value:     # letting go of a button is no second press
            parameter.set(True)

    def changed(self, since=0):
        """(stamp, {path: value}) of everything that has changed after an earlier stamp. Triggers have no value."""
        with self._lock:
            now = {path: parameter.get() for path, parameter in self._all.items() if parameter.kind != "trigger"}
            fresh = [path for path, value in now.items() if path not in self._known or self._known[path][0] != value]
            if fresh:
                self._stamp += 1
                self._known.update((path, (now[path], self._stamp)) for path in fresh)
            return self._stamp, {path: value for path, (value, when) in self._known.items() if when > since}


def controls(studio):
    """The table of a studio."""
    table, plans, board = Registry(), studio.plans, studio.board

    def add(path, kind, label, get, set, *more, **others):  # noqa: A002
        table.add(Parameter(path, kind, label, get, set, *more, **others))

    def setting(path, kind, label, name, *more, scale=1, **others):
        def put(value):
            studio.apply({name: value if kind in ("bool", "choice") else round(value * scale)})

        def get():
            value = getattr(studio, name)
            return value / scale if scale != 1 else value
        add(path, kind, label, get, put, *more, **others)

    def wish(what):
        return lambda _value: setattr(studio, "show_wish", what)

    def press(path, label, act):
        add(path, "trigger", label, lambda: None, lambda _value: act())

    # The show
    add("/show/next", "trigger", "Next", lambda: None, wish("next"))
    add("/show/back", "trigger", "Back", lambda: None, wish("back"))
    add("/show/random", "trigger", "Random", lambda: None, wish("random"))
    setting("/show/blackout", "bool", "Blackout", "blackout")
    setting("/show/fade", "bool", "Fade out", "fade")
    setting("/show/brightness", "float", "Brightness", "brightness", scale=100)
    setting("/show/live", "bool", "Live", "live")
    setting("/show/sequence", "choice", "Sequence", "show_order", choices=("one", "loop", "shuffle"))
    setting("/show/pool", "choice", "Play from", "show_pool", choices=("all", "best", "liked"))
    setting("/show/seconds", "int", "Change every", "show_seconds", 5, 600, unit=" s")
    setting("/show/change", "choice", "Transition", "show_change", choices=CHANGES)
    setting("/show/sensitivity", "int", "Sensitivity", "show_sensitivity", 25, 400, unit="%")
    add("/show/liked", "bool", "Favorite", lambda: bool(board.show_is_on and studio.show.get("liked")), board.like)
    add("/show/play", "int", "Favorite to show", lambda: board.place(studio.show.get("id")) if board.show_is_on else 0, lambda number: show_favorite(studio, number), 0, FAVORITES)
    add("/show/number", "int", "Number of the visual", lambda: studio.show.get("id") or 0, lambda number: show_number(studio, number), 0, MOST_VISUALS)
    press("/show/favorite", "Favorite", lambda: studio.desk_wishes.append("like"))
    press("/show/splash", "Splash", lambda: studio.desk_wishes.append("splash"))
    for name, label in {"push_x": "Push sideways", "push_y": "Push up and down", "turn": "Turn", "zoom": "Zoom", "swirl": "Swirl"}.items():
        add(f"/hand/{name}", "float", label, lambda name=name: studio.hand[name], lambda value, name=name: studio.hand.__setitem__(name, value), -1.0, 1.0)

    # The mapping
    add("/mapping/on", "bool", "Mapping", lambda: plans.on, plans.switch)
    press("/mapping/undo", "Undo", plans.undo)
    press("/mapping/redo", "Redo", lambda: plans.undo(back=False))
    for number in range(SCENES):
        def name(number=number):
            names = board.scenes()
            return names[number] if number < len(names) else ""

        press(f"/mapping/load/{number + 1}", lambda name=name: name() or "Empty", lambda name=name: name() in plans.saved and plans.load(name()))

    def part(things, kind, number, what, label, field, *more, **others):
        def one():
            all_of_them = getattr(plans.mapping, things)
            return all_of_them[number] if number < len(all_of_them) else None

        def get():
            return getattr(one(), field) if one() else None

        def put(value):
            with plans.lock:
                there = one()
                if there is not None:
                    fresh = tuple(replace(thing, **{field: value}) if thing is there else thing for thing in getattr(plans.mapping, things))
                    plans.change(replace(plans.mapping, **{things: fresh}), gesture=path)

        path = f"/{things[:-1]}/{number + 1}/{what}"
        add(path, kind, lambda: f"{one().name if one() else things[:-1].title() + ' ' + str(number + 1)} {label}".strip(), get, put, *more, **others)

    for number in range(LAYERS):
        def layer(number=number):
            return plans.mapping.layers[number].id if number < len(plans.mapping.layers) else ""

        part("layers", "float", number, "opacity", "", "opacity")
        part("layers", "bool", number, "on", "on", "on")
        part("layers", "choice", number, "blend", "blend", "blend", choices=BLENDS)
        press(f"/layer/{number + 1}/blend/next", "Next blend", lambda number=number: next_blend(table, f"/layer/{number + 1}/blend"))
        for what in "next", "back":
            press(f"/layer/{number + 1}/{what}", what.title(), lambda layer=layer, what=what: studio.layer_wishes.append((layer(), what)))
        add(f"/layer/{number + 1}/entry", "int", "Entry of the setlist", lambda layer=layer: entry_of(studio, layer()),
            lambda value, layer=layer: studio.layer_wishes.append((layer(), value - 1)), 1, 200)
        add(f"/layer/{number + 1}/pause", "bool", "Pause the setlist", lambda number=number: paused(board, number),
            lambda value, layer=layer: studio.layer_wishes.append((layer(), "pause" if value else "go on")))
        # What a layer shows, chosen from the lists that a control surface has.
        add(f"/layer/{number + 1}/play", "int", "Favorite to show", lambda number=number: board.place(board.plays(board.layer(number))) if board.layer(number) else None,
            lambda value, number=number: board.put_favorite(number, value), 0, FAVORITES)
        add(f"/layer/{number + 1}/setlist", "int", "Setlist to play", lambda number=number: setlist_of(board, number),
            lambda value, number=number: board.put_setlist(number, value), 0, SETLISTS)
        press(f"/layer/{number + 1}/show", "Play the show", lambda number=number: board.put(number, Content("show")))
    for number in range(ZONES):
        part("zones", "float", number, "opacity", "", "opacity")
        part("zones", "bool", number, "on", "on", "on")
        part("zones", "float", number, "soft", "soft edge", "soft")
        part("zones", "bool", number, "moves", "moves", "moves")
        for other in range(LAYERS):
            add(f"/zone/{number + 1}/layer/{other + 1}", "bool", "", lambda number=number, other=other: shows(plans, number, other),
                lambda value, number=number, other=other: let_show(plans, number, other, value), named=False)
    return table


def show_favorite(studio, number):
    """Let the show go on with a favorite."""
    favorites = studio.board.favorites
    if 0 < number <= len(favorites):
        studio.show_wish = favorites[number - 1][0]


def show_number(studio, number):
    """Let the show go on with the visual that has this number, if there is one."""
    if studio.library is not None and number and studio.library.opinion(number) is not None:
        studio.show_wish = number


def next_blend(table, path):
    blend = table.get(path)
    if blend.get() is not None:
        blend.set(BLENDS[(BLENDS.index(blend.get()) + 1) % len(BLENDS)])


def paused(board, number):
    """Whether somebody has stopped the setlist of a layer. None if it plays none."""
    layer = board.layer(number)
    return bool(board.report(layer).get("paused")) if layer and layer.content.kind == "setlist" else None


def setlist_of(board, number):
    """Which setlist a layer plays, beginning with 1. 0: none. None if there is no such layer."""
    layer, names = board.layer(number), board.setlists()
    if layer is None:
        return None
    return names.index(layer.content.key) + 1 if layer.content.kind == "setlist" and layer.content.key in names else 0


def shows(plans, zone, layer):
    """Whether a zone shows a layer, both by their places. None if one of them is not there."""
    mapping = plans.mapping
    return mapping.layers[layer].id in mapping.zones[zone].layers if zone < len(mapping.zones) and layer < len(mapping.layers) else None


def let_show(plans, zone, layer, on):
    with plans.lock:
        mapping = plans.mapping
        if shows(plans, zone, layer) not in (None, on):
            there, one = mapping.zones[zone], mapping.layers[layer].id
            plans.change(mapping.with_zone(there.id, layers=(*there.layers, one) if on else tuple(number for number in there.layers if number != one)))


def entry_of(studio, number):
    """Which entry of its setlist a layer plays, beginning with 1, or None."""
    layer = studio.plans.mapping.layer(number)
    setlist = studio.plans.setlists.get(layer.content.key) if layer and layer.content.kind == "setlist" else None
    on = studio.stage_report.get("layers", {}).get(number, {}).get("entry")
    return next((i for i, entry in enumerate(setlist.entries, 1) if entry.id == on), None) if setlist else None
