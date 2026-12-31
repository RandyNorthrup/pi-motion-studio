"""Everything that can be moved from outside, under one name each: ``/layer/1/opacity``.

OSC, the layout for TouchOSC and the buttons of controllers build on this table.
Layers and zones have fixed places here, so that a fader keeps its meaning. A
place without a layer has the value None, and setting it does nothing.
"""

from dataclasses import replace
from functools import partial
import math
import threading

from ..settings import Number, Switch, beside
from .board import FAVORITES, INPUTS, LAYERS, OUTPUTS, SCENES, SETLISTS, ZONES
from .effects import KNOBS, MOST
from .mapping import BLENDS, CHANGES, Content, rewired
from .shows import CATALOG
from .sounds import MIX, STRIP, WAY, level_at, share

KINDS = "float", "int", "bool", "choice", "trigger"
MOST_VISUALS = 9_999_999    # the highest number that a visual can have
SIDES = {"always": "", "a": "a", "b": "b"}      # of the crossfader. "" would be no address


class Parameter:
    """One control. ``get`` returns its value and ``set`` takes a checked one. ``label`` may be a function, because names change.

    ``unit`` follows the value in what people read. ``named`` is False where the names of so many controls would only fill the network,
    and ``text`` where the board tells it. ``of`` returns what the value is a part of: while that is the same thing, nobody has to ask for the value again.
    """

    def __init__(self, path, kind, label, get, set, low=0.0, high=1.0, choices=(), unit="", named=True, text=True, of=None):  # noqa: A002
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        self.path, self.kind, self._label, self.get, self.set = path, kind, label, get, set
        self.low, self.high, self.choices, self.named = low, high, tuple(choices), named
        self.unit, self.text, self.of = unit, text, of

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
        self._groups, self._seen = {}, {}       # the parameters by what they are a part of, and that thing at the last look

    def add(self, parameter):
        if parameter.path in self._all:
            raise ValueError(f"{parameter.path} is there already")
        self._all[parameter.path] = parameter
        if parameter.kind != "trigger":         # these have no value
            self._groups.setdefault(parameter.of, []).append(parameter)
            self._seen.pop(parameter.of, None)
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
            known, stamp = self._known, self._stamp + 1
            for of, parameters in self._groups.items():
                if of is not None:
                    thing = of()
                    if self._seen.get(of) is thing:
                        continue
                    self._seen[of] = thing
                for parameter in parameters:
                    path, value = parameter.path, parameter.get()
                    if path not in known or known[path][0] != value:
                        known[path], self._stamp = (value, stamp), stamp
            return self._stamp, {path: value for path, (value, when) in known.items() if when > since} if since < self._stamp else {}


def controls(studio):
    """The table of a studio."""
    table, plans, board = Registry(), studio.plans, studio.board

    def mapping():
        return plans.mapping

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

    # The ready shows, by their number or their name
    add("/ready/show", "choice", "Ready show", lambda: studio.shows.on() or "none", lambda key: key != "none" and studio.shows.start(key), choices=("none", *CATALOG))
    press("/ready/undo", "End the ready show", studio.shows.end)

    # The mapping
    add("/mapping/on", "bool", "Mapping", lambda: plans.on, plans.switch)
    setting("/mapping/outlines", "bool", "Outlines on the wall", "outlines")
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
        add(path, kind, lambda: f"{one().name if one() else things[:-1].title() + ' ' + str(number + 1)} {label}".strip(), get, put, *more, of=mapping, **others)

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
                lambda value, number=number, other=other: let_show(plans, number, other, value), named=False, of=mapping)

    # The crossfader
    setting("/mix/fader", "float", "Crossfader", "mix", scale=100)
    add("/mix/to", "choice", "Go to", lambda: going_to(studio), lambda side: setattr(studio, "mix_goal", int(side == "b")), choices=("a", "b"))
    setting("/mix/seconds", "int", "Goes by itself in", "mix_seconds", 0, 60, unit=" s")
    for number in range(LAYERS):
        add(f"/layer/{number + 1}/side", "choice", "Side", lambda number=number: side_of(board.layer(number)),
            lambda name, number=number: put_side(plans, board, number, SIDES[name], f"/layer/{number + 1}/side"), choices=SIDES, named=False, of=mapping)

    # The effects, first those of everything
    for owner in range(LAYERS + 1):
        for place in range(MOST):
            path = f"/layer/{owner}/effect/{place + 1}" if owner else f"/effect/{place + 1}"
            see, change = partial(board.effect, owner, place), partial(rewire, plans, board, owner, place)
            add(f"{path}/on", "bool", "On", lambda see=see: getattr(see(), "on", None), lambda on, change=change: change("set", value={"on": on}), named=False, of=mapping)
            for number in range(KNOBS + 1):
                knob = f"{path}/knob/{number}" if number else f"{path}/amount"
                add(knob, "float", "", lambda see=see, number=number: standing(see(), number),
                    lambda to, change=change, knob=knob, number=number: change("turn", gesture=knob, turns=[[number, to]]),
                    named=False, text=False, of=mapping)
    _sound(add, studio)
    return table


def _sound(add, studio):
    """The sound mixer: its inputs by their places there, and the outputs in their order.

    What surfaces and layouts for the mixer before this one send still works: ``mute``, ``speaker`` and ``picture`` of an input, ``mute`` of an output, and ``auto``.
    """
    board, sounds = studio.board, studio.sounds
    units = {"gain": " dB", "bass": " dB", "middle": " dB", "treble": " dB", "gate": " dB", "low_cut": " Hz", "middle_at": " Hz", "even": "%", "late": " ms"}

    def strip(path, settings, see, write):
        for name, setting in settings.items():
            def get(name=name):
                one = see()
                return None if one is None else share(one["level"]) if name == "level" else one[name]

            def put(value, name=name):
                if studio.ears:
                    studio.ears.looked()        # whoever is at the mixer wants to see all of its meters
                if one := see():
                    write(one, name, level_at(value) if name == "level" else value)
            label, about = name.replace("_", " ").capitalize(), {"named": False, "of": board.desk}
            if name == "level":
                add(f"{path}/level", "float", label, get, put, text=False, **about)
            elif isinstance(setting, Number):
                add(f"{path}/{name}", "int", label, get, put, setting.low, setting.high, unit=units.get(name, ""), **about)
            elif isinstance(setting, Switch):
                add(f"{path}/{name}", "bool", label, get, put, **about)
            else:
                add(f"{path}/{name}", "choice", label, get, put, choices=setting.options, **about)

    def set_input(one, name, value):
        ears, number = studio.ears, one["id"]
        if name == "picture":
            ears.show(number, value)
        elif name == "on":
            if one["button"]:
                ears.play(number, value)
        elif name == "speaker":
            sounds.set(number, speaker=value, **{} if value else {"solo": False})
        else:
            ears.set(number, **{name: value})

    def followed():
        """What the show follows, as it is called here. None if that has no name here: several inputs, one that is not there, or none."""
        chosen = [number for number in range(INPUTS) if (one := board.heard(number)) and sounds.chosen == [one["id"]]]
        return "auto" if sounds.auto else "mix" if sounds.mix else str(chosen[0] + 1) if chosen else None

    def follow(what):
        one = board.heard(int(what) - 1) if what.isdigit() else None
        if studio.ears and (one or not what.isdigit()):
            studio.ears.follow(one["id"] if one else MIX if what == "mix" else "")

    def set_output(one, name, value):
        if name == "on":
            sounds.switch(one["id"], value, studio.ears.speakers)
        else:
            sounds.set_way(one["id"], **{name: value})

    for number in range(INPUTS):
        strip(f"/sound/{number + 1}", {"on": Switch(True), **STRIP}, partial(board.heard, number), set_input)
    for number in range(OUTPUTS):
        strip(f"/sound/out/{number + 1}", {"on": Switch(True), **WAY}, partial(board.played, number), set_output)
    add("/sound/out/level", "float", "All outputs", lambda: share(sounds.master), lambda place: sounds.set_master(level_at(place)), text=False)
    add("/sound/follow", "choice", "The show follows", followed, follow, choices=("auto", *(str(number + 1) for number in range(INPUTS)), "mix"), text=False, of=board.desk)
    add("/sound/auto", "bool", "Choose by itself", lambda: sounds.auto, lambda on: studio.ears.lead(on) if studio.ears else sounds.listen())


def going_to(studio):
    """The side that the crossfader is on, or on its way to. None between the two."""
    return {0: "a", 1: "b"}.get(studio.mix / 100 if studio.mix_goal is None else studio.mix_goal)


def side_of(layer):
    """The side of the crossfader that a layer is on, as it is called here. None without a layer."""
    return None if layer is None else layer.side or "always"


def put_side(plans, board, number, side, gesture):
    with plans.lock:
        layer = board.layer(number)
        if layer is not None and layer.side != side:
            plans.change(plans.mapping.with_layer(layer.id, side=side), gesture=gesture)


def standing(effect, number):
    """Where the amount (0) or a knob (from 1) of an effect is. None if there is no such knob."""
    return effect.value(number) if effect is not None and number <= len(effect.knobs) else None


def rewire(plans, board, owner, place, do, *, gesture="", **facts):
    """Change the effect at a place, if there is one, see ``mapping.rewired``."""
    with plans.lock:
        effect = board.effect(owner, place)
        if effect is not None and (do != "turn" or facts["turns"][0][0] <= len(effect.knobs)):
            plans.change(rewired(plans.mapping, board.layer(owner - 1).id if owner else "", do, {"id": effect.id, **facts})[0], gesture=gesture)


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
        blend.set(beside(BLENDS, blend.get(), 1, around=True))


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
