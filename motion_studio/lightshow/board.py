"""What control surfaces show beside their faders: names, times and lamps, as {address: value}.

``parameters.py`` is about everything that can be moved. This is about what can
only be seen, and about the lists that somebody chooses from.
"""

import sqlite3
import time

from .drive import SOURCES
from .effects import KINDS as EFFECTS, KNOBS, MOST
from .mapping import MOST_ZONES, Content
from .sounds import MIX, PLACES as INPUTS, decibels, on_meter
from .tablets import points_of

LAYERS, ZONES, SCENES = 8, 16, 12       # with a place on a control surface
FAVORITES, SETLISTS = 72, 12
OUTPUTS = 4                             # those of the mixer
NOTE = 4.0                              # seconds that a note stays
KINDS = {"show": "The show", "visual": "One visual", "picture": "A picture", "video": "A film", "color": "A color", "black": "Black"}
MOVING = "show", "setlist"              # contents with a next one
POOLS = {"best": "the best", "all": "all", "liked": "favorites", "hidden": "hidden ones", "picks": "chosen ones"}
NOT_ON = "No zone of the mapping shows the show."
MAPPING_OFF = "The mapping is off: the show has the whole projection."
NO_FAVORITES = "No favorites yet. Press Favorite while a visual is on, or mark visuals in the library of the controls."
NO_SETLISTS = "No layer plays a setlist. Choose one under Visuals."
SETLISTS_ON = "What the layers play"
NO_EFFECTS, NO_LAYER = "No effects yet. Add them in the controls.", "There is no such layer yet."
STAYS = "Hold"
ORDERS, FROM = {"one": "Hold", "loop": "Loop", "shuffle": "Shuffle"}, {"all": "all visuals", "best": "the best", "liked": "favorites"}


def spoken_time(seconds):
    """1:05 for people."""
    seconds = max(0, round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class Board:
    """Everything about one studio. Only the thread of the network looks here."""

    def __init__(self, studio):
        self.studio = studio
        self._library, self._changes, self._favorites, self._places = None, -1, [], {}
        self._points = None, {}                         # what is told about the corners of a mapping
        self._effects, self._named = (None, {}), {}     # what is told about the effects of a mapping, and about each of them
        self._desk, self._mixer = (None, None), (None, {})      # everything at the sound mixer, and what is told about that

    # -- lists that somebody chooses from ----------------------------------------------------------
    @property
    def favorites(self):
        """[(number, key, name, whether it strobes)]"""
        library = self.studio.library
        if library is None:
            return []
        if library is not self._library or library.changes != self._changes:
            changes = library.changes
            try:
                found = library.favorites(FAVORITES)
            except sqlite3.Error:       # another collection takes its place just now
                return []
            self._library, self._changes, self._favorites = library, changes, found
            self._places = {name: place for place, (number, key, _, _) in enumerate(found, 1) for name in (number, key)}
        return self._favorites

    def place(self, visual):
        """Which favorite this is, beginning with 1. 0: none of them."""
        return self._places.get(visual, 0) if self.favorites else 0

    def setlists(self):
        return sorted(self.studio.plans.setlists, key=str.lower)[:SETLISTS]

    def scenes(self):
        return sorted(self.studio.plans.saved, key=str.lower)[:SCENES]

    # -- layers ---------------------------------------------------------------------------------------
    def layer(self, number):
        """The layer at a place, beginning with 0, or None."""
        layers = self.studio.plans.mapping.layers
        return layers[number] if number < len(layers) else None

    def effect(self, owner, place):
        """The effect at a place, beginning with 0, of a layer from 1 on, or of everything for the ``owner`` 0. None if there is none."""
        layer = self.layer(owner - 1) if owner else self.studio.plans.mapping
        return layer.effects[place] if layer is not None and place < len(layer.effects) else None

    def report(self, layer):
        """What the stage tells about a layer."""
        return self.studio.stage_report.get("layers", {}).get(layer.id, {})

    def plays(self, layer):
        """The number or the key of the visual that a layer shows."""
        return self.report(layer).get("id") or (layer.content.key if layer.content.kind == "visual" else "")

    def put(self, number, content):
        """Let a layer show something else, unless that would be too much."""
        studio, plans = self.studio, self.studio.plans
        with plans.lock:
            layer = self.layer(number)
            if layer is None:
                return
            fresh = plans.mapping.with_layer(layer.id, content=content)
            why = studio.refusal(fresh)
            if not why:
                plans.change(fresh)
        if why:
            studio.set_toast(why.partition(". ")[0].rstrip(".") + ".", "bad", NOTE, quiet=True)

    def put_favorite(self, number, place):
        if 0 < place <= len(self.favorites):
            _, key, name, _ = self.favorites[place - 1]
            self.put(number, Content("visual", key, name))

    def put_setlist(self, number, place):
        names = self.setlists()
        if 0 < place <= len(names):
            self.put(number, Content("setlist", names[place - 1], names[place - 1]))

    # -- the sound mixer -------------------------------------------------------------------------------
    def desk(self):
        """({place: input}, the outputs, the volume of all of them, what the show can follow). The same thing again until something changes."""
        ears = self.studio.ears
        seal = None if ears is None else ears.seal()
        if self._desk[1] is None or self._desk[0] != seal:
            inputs, outputs = ({}, []) if ears is None else ({one["place"]: one for one in ears.channels() if one["place"] < INPUTS}, ears.outputs()[:OUTPUTS])
            self._desk = seal, (inputs, outputs, self.studio.sounds.master, [] if ears is None else ears.choices())
        return self._desk[1]

    def heard(self, number):
        """The input at a place, beginning with 0, or None."""
        return self.desk()[0].get(number)

    def played(self, number):
        """The same for an output."""
        outputs = self.desk()[1]
        return outputs[number] if number < len(outputs) else None

    def mixer(self):
        """The names at the mixer, the levels for people, and which controls do anything now, see ``channels`` in ears.py. The others are hidden."""
        desk = self.desk()
        if self._mixer[0] is not desk:
            inputs, _, master, choices = desk
            seen = {"/sound/out/level/text": decibels(master), "/sound/out/there": float(self.studio.ears is not None and self.studio.ears.shows_master)}
            seen |= {"/sound/follow/there": float(bool(choices)), "/sound/follow/mix/there": float(any(one["id"] == MIX for one in choices))}
            for number in range(INPUTS):
                seen[f"/sound/follow/{number + 1}/name"] = inputs[number]["name"] if number in inputs else ""
            for path, one in [(f"/sound/{number + 1}", self.heard(number)) for number in range(INPUTS)] + [(f"/sound/out/{number + 1}", self.played(number)) for number in range(OUTPUTS)]:
                seen |= {f"{path}/there": float(one is not None), f"{path}/name": f"{one['name']} (asleep)" if one and one.get("rests") else one["name"] if one else ""}
                button = one.get("button", "on") if one else ""
                seen |= {
                    f"{path}/level/there": float(bool(one and one["fader"])), f"{path}/level/text": decibels(one["level"]) if one and one["fader"] else "", f"{path}/state": one["state"] or one["about"] if one else "",
                    f"{path}/on/there": float(bool(button)), f"{path}/on/name": "Speakers" if button == "speaker" else "" if not button else "On" if one["on"] else "Off", f"{path}/solo/there": float(bool(one and one.get("solos"))),
                }
            self._mixer = desk, seen
        return self._mixer[1]

    def _meters(self):
        """How far each meter of the mixer goes, and how loud it is for the show."""
        loud = (self.studio.ears.meters() if self.studio.ears is not None else None) or {"in": {}, "out": {}, "sum": None}
        seen = {"/sound/out/meter": loud["sum"]}
        for what, path, most, see in ("in", "/sound", INPUTS, self.heard), ("out", "/sound/out", OUTPUTS, self.played):
            seen |= {f"{path}/{number + 1}/meter": loud[what].get(one["id"]) if (one := see(number)) else None for number in range(most)}
        return {path: round(on_meter(max(peaks[:2])), 2) if peaks else 0.0 for path, peaks in seen.items()} | {"/sound/level": round(loud.get("picture", 0.0), 2)}

    # -- the show --------------------------------------------------------------------------------------
    @property
    def show_is_on(self):
        return self.studio.plans.show_is_on

    def like(self, yes):
        """The visual of the show becomes a favorite, or not any more."""
        if self.show_is_on:
            self.studio.desk_wishes.append("liked" if yes else "not liked")
        else:
            self.studio.set_toast(NOT_ON, "bad", NOTE, quiet=True)

    def _name(self, layer):
        """What a layer shows now."""
        content = layer.content
        if content.kind in ("show", "visual", "setlist"):
            return self.report(layer).get("visual") or (self.studio.show.get("name", "") if content.kind == "show" else content.name)
        return content.name or content.key or content.kind.capitalize()

    def line(self):
        """A note if there is a new one, otherwise what happens at all."""
        studio, plans = self.studio, self.studio.plans
        note, until = studio.told
        if note and time.monotonic() < until:
            return note
        order = studio.show_order
        show = ORDERS[order] + (f" from {FROM[studio.show_pool]}" if order != "one" else "")
        return "  ·  ".join(filter(None, (show if self.show_is_on else "", f"Scene: {plans.name}" if plans.on and plans.name else "")))

    def _left(self, seconds):
        """The time until a change for people."""
        return STAYS if seconds is None else spoken_time(seconds)

    def playing(self):
        if self.show_is_on:
            return self.studio.show.get("name", "")
        return " + ".join(filter(None, (self._name(layer) for layer in self.studio.plans.mapping.layers if layer.on and layer.opacity > 0)))

    # -- what there is to see ------------------------------------------------------------------------------
    def quick(self):
        """What changes while something plays."""
        show = self.studio.show
        seen = {
            "/show/visual": self.playing(), "/show/left": self._left(show.get("left")) if self.show_is_on else "",
            "/studio/line": self.line(), **self._meters(),
        }
        for number in range(LAYERS):
            layer = self.layer(number)
            if layer is None:
                continue
            path, kind, report = f"/layer/{number + 1}", layer.content.kind, self.report(layer)
            left = self._left(show.get("left") if kind == "show" else report.get("left")) if kind in MOVING else ""
            seen |= {f"{path}/visual": self._name(layer), f"{path}/left": left, f"{path}/passed": round(report.get("passed") or 0.0, 2)}
        return seen

    def slow(self):
        """What changes when somebody edits something."""
        studio, plans = self.studio, self.studio.plans
        mapping, setlists = plans.mapping, plans.setlists
        ears = studio.ears
        source, trouble, quiet = (ears.source, ears.trouble(), ears.quiet) if ears is not None else (None, None, "")
        seen = {"/sound/input": trouble.text if trouble else quiet or source.input.name if source else "No input: made-up music" if ears is not None else "", "/sound/says": ears.moves()[0] if ears is not None else "", "/mapping/hint": f"Scene: {plans.name}" if plans.on and plans.name else "" if plans.on else MAPPING_OFF}
        with_setlist = 0
        for number in range(LAYERS):
            path, layer = f"/layer/{number + 1}", self.layer(number)
            content = layer.content if layer else Content("black")
            setlist = setlists.get(content.key) if content.kind == "setlist" else None
            with_setlist += setlist is not None
            seen |= {
                f"{path}/there": float(layer is not None), f"{path}/name": layer.name if layer else "", f"{path}/setlist/there": float(setlist is not None), f"{path}/steps/there": float(content.kind in MOVING),
                f"{path}/content": "" if layer is None else KINDS.get(content.kind) or f"Setlist: {content.key}",
            }
            seen |= self._places_of(path, setlist, self.report(layer).get("entry") if layer else None)
        for number in range(ZONES):
            zone = mapping.zones[number] if number < len(mapping.zones) else None
            seen |= {f"/zone/{number + 1}/there": float(zone is not None), f"/zone/{number + 1}/name": zone.name if zone else ""}
        for what, most, names in (
            ("mapping/load", SCENES, self.scenes()), ("setlist", SETLISTS, self.setlists()),
            ("favorite", FAVORITES, [name + " (strobes)" * strobes for _, _, name, strobes in self.favorites]),
        ):
            for number in range(most):
                there = number < len(names)
                seen |= {f"/{what}/{number + 1}/there": float(there), f"/{what}/{number + 1}/name": names[number] if there else ""}
        seen |= {"/favorite/hint": "" if self.favorites or studio.library is None else NO_FAVORITES, "/setlist/hint": SETLISTS_ON if with_setlist else NO_SETLISTS}
        return seen

    def effects(self):
        """Which effects there are, what their knobs do and where they stand. This is the same thing again until somebody changes something."""
        mapping = self.studio.plans.mapping
        before, seen = self._effects
        if before is mapping:
            return seen
        seen, named = {}, {}
        for owner in range(LAYERS + 1):
            path, layer = f"/layer/{owner}/effect" if owner else "/effect", self.layer(owner - 1) if owner else mapping
            chain = layer.effects if layer is not None else ()
            seen[f"{path}/hint"] = f"{len(chain)} effect{'s' * (len(chain) > 1)}" if chain else NO_EFFECTS if layer is not None else NO_LAYER
            for place in range(1, MOST + 1):
                effect, one = chain[place - 1] if place <= len(chain) else None, f"{path}/{place}"
                known = self._named.get(one)
                named[one] = known if known and known[0] is effect else (effect, _told_about(one, effect))
                seen |= named[one][1]
        self._effects, self._named = (mapping, seen), named
        return seen

    def points(self):
        """The corners of all zones, for devices that show them. The same thing again until somebody moves something."""
        mapping = self.studio.plans.mapping
        if self._points[0] is not mapping:
            self._points = mapping, points_of(mapping.zones, MOST_ZONES)
        return self._points[1]

    def _places_of(self, path, setlist, on):
        """Where a setlist is, and what follows. ``on`` is the number of the entry that is on."""
        if setlist is None or not setlist.entries:
            return {f"{path}/place": "", f"{path}/coming": ""}
        entries = setlist.entries
        at = next((place for place, entry in enumerate(entries) if entry.id == on), -1)
        after = (at + 1) % len(entries) if setlist.end == "loop" else at + 1
        return {f"{path}/place": f"{at + 1} of {len(entries)}" if at >= 0 else "", f"{path}/coming": f"Next: {self._entry(entries[after])}" if after < len(entries) else "Then it ends"}

    @staticmethod
    def _entry(entry):
        """An entry of a setlist for people."""
        return entry.name or (f"Shuffle: {POOLS.get(entry.pool, entry.pool)}" if entry.kind == "shuffle" else entry.key)


def _told_about(path, effect):
    """The names of an effect and of its knobs, and where these stand. For a knob that something moves, that is what moves it."""
    seen = {f"{path}/there": float(effect is not None)}
    if effect is None:
        return seen
    kind = EFFECTS[effect.kind]
    seen[f"{path}/name"] = kind.title
    for number in range(1, KNOBS + 1):
        seen[f"{path}/knob/{number}/there"] = float(number <= len(kind.knobs))
    for number, label in enumerate(("Amount", *(knob.label for knob in kind.knobs))):
        knob, move = f"{path}/knob/{number}" if number else f"{path}/amount", effect.move(number)
        seen |= {f"{knob}/name": label, f"{knob}/text": SOURCES[move.source] if move else kind.spoken(number, effect.value(number))}
    return seen
