"""Works on the mapping at the projection itself, with a controller, a keyboard or a mouse.

The zones get lines and handles, right on the walls where they belong. A strip
at the lower edge has everything that can be set, on four pages. All of it goes
away with one button, by itself after a while, and always when the show is live.
"""

from dataclasses import replace
import functools
import math
import random
from time import monotonic

import numpy as np
import pygame

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, PANEL, SOFT, WHITE
from . import finder, forms, paths, shapes
from .effectdesk import BLENDS_ABOUT
from .grasp import REACH, Grasp, Sight, hit, leaves, outlines, stands
from .helpsheet import Button, buttons_of
from .mapping import BLENDS, FAR, FITS, MOST_LAYERS, MOST_ZONES, ONLY_SHAPES, Content, Layer, Mistake, Zone, at_first, dressed, fresh_id, reformed, sent, stand_free, with_form
from .mixer import empty

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "m": "close", "mouse right": "close",
    "pad l1": "page back", "page up": "page back", "pad r1": "page on", "page down": "page on", "tab": "page on",
    "pad l2": "visual back", "pad r2": "visual next", ",": "visual back", "/": "visual next",
    "pad x": "corner", "c": "corner", "pad y": "zone", "v": "zone", "backspace": "undo", "z": "undo", "y": "redo", "n": "new", "delete": "delete",
    "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "mouse": "touch", "pad menu": "close",
    "pad home": "help", "pad r3": "default", "home": "default",
}
ZONES, MOVEMENT, LAYERS, MAPPING, FOUND = range(5)      # the pages. The last one is only there while there are shapes that were found
PATIENCE = 120.0        # seconds until the editor closes by itself
SPEED, SPIN, GROW = 340.0, 60.0, 0.9    # points, degrees and the power of e for each second that a stick is held
SLOW, SOON = 0.18, 0.5  # how fast keys begin, and the seconds until they are at full speed
GESTURE = 0.8           # seconds of rest that end what one undo takes back
STRIP, ROW = 182, 116    # the height of the strip, and where the middle of its buttons is
TABS, TAB = 58, 122      # where the titles of the pages begin, and from one to the next
STEP = 0.05
UNDER = 0.6             # how much can be seen of the black line below each line
SHAPE_NAMES = {"rectangle": "Rectangle", "ellipse": "Ellipse", "polygon": "Polygon"}
PLAIN = tuple(SHAPE_NAMES)
CHARACTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
FIT_NAMES = {"window": "Window", "cover": "Fill", "contain": "Whole", "stretch": "Stretch"}
FITS_ABOUT = {
    "window": "Window: the zone is a hole through which the big picture of the whole wall can be seen.", "cover": "Fill: the whole zone is full of its own picture. Some of its edge is cut off.",
    "contain": "Whole: all of the picture fits into the zone. There may be dark edges.", "stretch": "Stretch: the picture is pulled into the shape of the zone.",
}
WAYS_ABOUT = {
    "loop": "Loop: from the last point it goes on to the first, round and round.", "back": "Back, forth: at the last point it turns around.",
    "again": "One way: at the last point it jumps to the first and begins again.",
}
FACINGS_ABOUT = {"still": "Upright: the shape never turns.", "along": "Along path: the shape turns with the path, like a car on a road.", "spin": "Spins: the shape turns around once for each time around the path."}
WAY_NAMES = {"loop": "Loop", "back": "Back, forth", "again": "One way"}
FACING_NAMES = {"still": "Upright", "along": "Along path", "spin": "Spins"}
LAPS = {"seconds": (0.5, 1, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600), "bars": (0.25, 0.5, 1, 2, 4, 8, 16, 32, 64)}
COLORS = ((98, 176, 240), (240, 127, 168), (142, 219, 138), (199, 162, 255), (245, 208, 96), (85, 211, 200), (255, 148, 102), (170, 185, 255),
          (217, 224, 122), (247, 154, 224), (159, 211, 232), (216, 180, 140))   # of layers, the same as on the page


@functools.lru_cache(maxsize=100)
def color_of(layer):
    """The color of a layer by its number, and that of a zone without one."""
    digits = "".join(letter for letter in layer if letter.isdecimal())
    return COLORS[(int(digits or 1) + 11) % len(COLORS)] if layer else SOFT


def lines(rings, *widths):
    """Closed lines as quads for the renderer, for each width, with the place in the image left open."""
    points, ends = np.concatenate(rings), np.concatenate([part for ring in rings for part in (ring[1:], ring[:1])])
    way = ends - points
    way *= (0.5 / np.maximum(np.hypot(way[:, 0], way[:, 1]), 1e-6))[:, None]
    across = way[:, ::-1] * (-1, 1)
    places, rim = np.empty((2, len(points), 4, 2))
    places[:, 0::2], places[:, 1::2] = points[:, None], ends[:, None]
    rim[:, 0], rim[:, 1] = across - way, across + way
    rim[:, 2], rim[:, 3] = -rim[:, 1], -rim[:, 0]
    found = []
    for width in widths:
        quads = np.zeros((len(points), 4, 4), np.float32)
        quads[:, :, :2] = places + rim * width
        found.append(quads)
    return found


@functools.lru_cache(maxsize=200)
def strokes(outline, width, uv):
    """The outline of a zone as ``MapDesk.lines`` draws it, around its first corner: (quads, whether they are the black ones below, how much of them can be seen).

    ``outline`` is (shape, figure, text, points), and ``uv`` a white place in an image. A word has many lines, so what has been worked out is kept.
    """
    shape, figure, text, points = outline
    zone, found = Zone("", "", shape, points, figure=figure, text=text), []
    groups = [(outlines(zone), 1.0, width)] + ([([shapes.pixels(points)], 0.5, 1)] if shape in ("figure", "text") else [])
    for rings, share, wide in groups:
        for black, quads in zip((True, False), lines(rings, wide + 4, wide), strict=True):
            quads[:, :, 2:] = uv
            found.append((quads, black, share * UNDER if black else share))
    return found


class MapDesk:
    """A part of the desk: it is asked while ``desk.open`` is "map"."""

    def __init__(self, desk):
        self.desk, self.studio, self.gfx = desk, desk.studio, desk.gfx
        self.page = self._place = 0
        self._chosen = None                                     # the button that is chosen, and where it was then
        self.number, self.corner, self.layer = "", None, ""     # what is chosen: a zone, one of its corners, a layer
        self.stop, self._ready = None, -1                       # a point of the path, and which of the ready paths was the last
        self.top = H - STRIP        # the upper edge of the strip. It gets out of the way.
        self.held = False                                       # whether the mouse or a finger drags something
        self.grasp = Grasp(self.studio.plans, "desk")           # what the fingers on a touch screen have
        self.sight = Sight(self.studio.plans)
        self.offers, self.taken, self.offer, self._found = [], set(), 0, None
        self._gesture, self._moved, self._keys, self._sure = 0, 0.0, 0.0, 0.0
        self._stood = None          # what the strip has got out of the way of
        self._tried = {}            # the visuals that somebody has gone through on a layer, by its number
        plans = self.studio.plans
        undo = Button("Step back", lambda: "Undo", lambda: plans.undo(), None, "Takes back what was changed last. Press it again to go further back.")
        done = Button("Editor", lambda: "Done", self.desk.close_menu, None, "Closes the editor. Everything stays as it is, and is there again after a restart.")
        zone = Button("Zone", lambda: self.zone.name if self.zone else "None", lambda: self._other_zone(1), self._other_zone,
                      "A zone is one shape in the room that shows a picture. This one is chosen.",
                      self._first_zone)
        self.pages = (("Zones", (
            zone,
            Button("Corner", self._corner_name, lambda: self._other_corner(1), self._other_corner, "What you move: one corner, or all of the zone. A click on a corner chooses it too.", self._straighten),
            Button("Shape", self._shape_name, self._pick_shape, self._reshape, "What the zone looks like. Press for all shapes, letters and numbers. Up and down: the next one."),
            Button("Visual", lambda: "Choose" if self.zone else "", self._dress, lambda by: self._turn_visual("next" if by > 0 else "back"),
                   "Gives this zone a visual of its own. Press to choose one. Up and down: another one."),
            Button("Shows", self._shown_names, lambda: self._other_layers(1), self._other_layers,
                   "Which layers can be seen in this zone. A layer is a picture, and zones with the same layer share it.", self._first_layer),
            Button("Picture", lambda: FIT_NAMES[self.zone.fit] if self.zone else "", lambda: self._cycle("fit", FITS, 1), lambda by: self._cycle("fit", FITS, by),
                   lambda: FITS_ABOUT[self.zone.fit] if self.zone else "", lambda: self._first("fit")),
            Button("Turn", lambda: f"{self.zone.turn * 90} deg" if self.zone else "", lambda: self._cycle("turn", range(4), 1), lambda by: self._cycle("turn", range(4), by),
                   "Turns the picture in the zone, and not the zone itself.", lambda: self._first("turn")),
            Button("Soft edge", lambda: self._percent(self.zone, "soft"), lambda: self._slide(self.zone, "soft", 4), lambda by: self._slide(self.zone, "soft", by),
                   "How far the light fades out toward the edge. 0 % is a sharp edge.", lambda: self._first("soft")),
            Button("Opacity", lambda: self._percent(self.zone, "opacity"), lambda: self._slide(self.zone, "opacity", -4), lambda by: self._slide(self.zone, "opacity", by),
                   "How bright the zone is. 0 % cannot be seen.", lambda: self._first("opacity")),
            Button("Area", lambda: "" if not self.zone else "Outside" if self.zone.outside else "Inside", self._turn_out, None,
                   "Inside: the light is in the shape. Outside: it is everywhere but there, to leave out a window for example.", lambda: self._first("outside")),
            Button("New shape", lambda: "Add", self.add, None, lambda: "Adds a ready shape, a letter, a number or a word." + (" It takes the place of the whole picture." if self._whole else "")),
            Button("This zone", lambda: "" if not self.zone else "Sure?" if self._sure > monotonic() else "Delete", self.delete, None, "Removes this zone. Press it twice."), undo, done)),
            ("Movement", (
                zone,
                Button("Path", lambda: "" if not self.zone else paths.name_of(self.path), lambda: self._other_path(1), self._other_path,
                       "The way that this zone travels. Up and down: a line, a circle, a square, an eight, a wave, or none.", lambda: self._stay()),
                Button("Point", lambda: "" if not self.path else "All" if self.stop is None else f"{self.stop + 1} of {len(self.path)}", lambda: self._other_stop(1), self._other_stop,
                       "What you move: one point of the path, or all of it with the zone."),
                Button("New point", lambda: "Add" if self.path else "", self.add_stop, None, "Adds a point after the chosen one. Then move it to its place."),
                Button("This point", lambda: "Remove" if self.path and self.stop is not None else "", self._remove_stop, None, "Takes the chosen point out of the path."),
                Button("At the end", lambda: WAY_NAMES[self.zone.way] if self.path else "", lambda: self._path_cycle("way", paths.WAYS, 1), lambda by: self._path_cycle("way", paths.WAYS, by),
                       lambda: WAYS_ABOUT[self.zone.way] if self.zone else "", lambda: self._first("way")),
                Button("Once around", self._lap_name, self._other_unit, self._other_lap,
                       "How long the whole path takes. Less is quicker. Press to change between seconds and bars of the music.", lambda: self._first("lap", "lap_unit")),
                Button("Lines", lambda: "" if not self.path else "Curves" if self.zone.curved else "Straight", lambda: self._path_cycle("curved", (True, False), 1), None,
                       "Whether the path is round at its points, or has corners.", lambda: self._first("curved")),
                Button("Facing", lambda: FACING_NAMES[self.zone.facing] if self.path else "", lambda: self._path_cycle("facing", paths.FACINGS, 1), lambda by: self._path_cycle("facing", paths.FACINGS, by),
                       lambda: FACINGS_ABOUT[self.zone.facing] if self.zone else "", lambda: self._first("facing")),
                Button("Begins at", lambda: self._percent(self.zone, "lead") if self.path else "", lambda: self._lead(1), self._lead,
                       "Where on the path it begins. With different numbers, zones on the same path follow one another.", lambda: self._first("lead")),
                Button("State", lambda: "" if not self.path else "Moves" if self.zone.moves else "Rests", lambda: self._path_cycle("moves", (True, False), 1), None,
                       "Rests: the zone waits at the first point, and the path stays for later.", lambda: self._first("moves")), undo, done)),
            ("Layers", (
                Button("Layer", lambda: self.level.name if self.level else "None", lambda: self._other_layer(1), self._other_layer,
                       "A layer is a picture for one zone or many. Later layers lie over earlier ones.", lambda: self._first_of_layer("on", "opacity", "blend", "content") or "all of it"),
                Button("State", lambda: "" if not self.level else "On" if self.level.on else "Off", self._switch_layer, None, "Shows or hides this layer in all of its zones.", lambda: self._first_of_layer("on")),
                Button("Opacity", lambda: self._percent(self.level, "opacity"), lambda: self._slide(self.level, "opacity", -4), lambda by: self._slide(self.level, "opacity", by),
                       "How much of this layer can be seen.", lambda: self._first_of_layer("opacity")),
                Button("Mix", lambda: self.level.blend.capitalize() if self.level else "", lambda: self._blend(1), self._blend,
                       lambda: BLENDS_ABOUT[self.level.blend] if self.level else "", lambda: self._first_of_layer("blend")),
                Button("Plays", self._content_name, lambda: self._content(1), self._content,
                       "Show: what the whole show plays. Or one of your setlists, white light, or a mask that makes dark.", lambda: self._first_of_layer("content")),
                Button("One visual", lambda: "Choose" if self.level else "", self._choose_visual, None, "Gives this layer one visual that stays."),
                Button("Visual", lambda: "Back" if self.level else "", lambda: self._turn_visual("back"), None, "The visual before, or what this layer has played before that. All other layers stay."),
                Button("Visual", lambda: "Next" if self.level else "", lambda: self._turn_visual("next"), None, "Another visual, for this layer only. A setlist goes to its next part."),
                Button("New layer", lambda: "Add", self._new_layer, None, "One more picture, over the others. The chosen zone shows it at once."),
                Button("This layer", lambda: "" if not self.level else "Sure?" if self._sure > monotonic() else "Delete", self.delete, None, "Removes this layer from all zones. Press it twice."), undo, done)),
            ("Mapping", (
                Button("Mapping", lambda: "On" if plans.on else "Off", lambda: self.sight.switch(not plans.on), None,
                       "On: light only where your shapes are. Off: the show as one big picture. The zones stay for later."),
                Button("Saved", lambda: plans.name or "None", lambda: self._load(1), self._load, "Loads a mapping that you have saved, for example of another room. Up and down: the next one."),
                Button("Save as", self._save_name, self._save, None, "Keeps this mapping under a name. The page on a phone can give it another one."),
                Button("With a camera", lambda: "Find shapes", self._find, None, "A webcam looks at the room and finds windows, frames and furniture for you."),
                Button("Everything", lambda: "Sure?" if self._sure > monotonic() else "Start over", self._start_over, None,
                       "Back to one zone and one layer. Saved mappings stay, and Undo brings this one back. Press it twice."),
                undo, Button("Step on", lambda: "Redo", lambda: plans.undo(False), None, "Brings back what Undo has taken away."), done)),
            ("Shapes found", (
                Button("Shape", lambda: f"{self.offer + 1} of {len(self.offers)}", lambda: self._other_offer(1), self._other_offer, "One of the shapes that the camera has seen."),
                Button("Use it", lambda: "Yes" if self.offer in self.taken else "No", lambda: self.taken.symmetric_difference_update({self.offer}), None, "Whether this shape becomes a zone."),
                Button("Add", lambda: "1 shape" if len(self.taken) == 1 else f"{len(self.taken)} shapes", self._take, None, "Makes zones of the shapes that you want. Your own zones stay as they are."),
                Button("All", lambda: "Leave out", self._discard, None, "Forgets what the camera has seen."))))

    # -- what is chosen ------------------------------------------------------------------------------
    @property
    def mapping(self):
        return self.studio.plans.mapping

    @property
    def zone(self):
        zones = self.mapping.zones
        return self.mapping.zone(self.number) or (zones[0] if zones else None)

    @property
    def path(self):
        return self.zone.path if self.zone else ()

    @property
    def resting(self):
        """The zone that is being adjusted. It waits at the start of its path, so that its corners can be brought into place."""
        return self.zone.id if self.page == ZONES and self.zone else ""

    @property
    def level(self):
        layers = self.mapping.layers
        return self.mapping.layer(self.layer) or (layers[-1] if layers else None)

    @property
    def count(self):
        """How many pages there are now."""
        return FOUND + bool(self.offers)

    @property
    def buttons(self):
        """Those of this page that can do something now. The others have no value."""
        return [button for button in self.pages[self.page][1] if button.value()]

    @property
    def focus(self):
        """The place of the chosen button. It stays the same button if others come or go."""
        return self._among(self.buttons)

    def _among(self, buttons):
        """Which of these buttons is the chosen one."""
        return next((at for at, button in enumerate(buttons) if button is self._chosen), min(self._place, len(buttons) - 1))

    @focus.setter
    def focus(self, at):
        self._place, self._chosen = at, None
        buttons = self.buttons
        self._chosen = buttons[at] if at < len(buttons) else None

    @staticmethod
    def _room(count):
        """How much of the strip each of so many buttons gets."""
        return min(120, (W - 18) / count)

    def _at(self, number, count=0):
        """The middle of a button of this page, or of ``count`` buttons if somebody knows already how many there are."""
        count = count or len(self.buttons)
        return W / 2 + (number - (count - 1) / 2) * self._room(count)

    @staticmethod
    def _percent(thing, name):
        return f"{getattr(thing, name) * 100:.0f} %" if thing else ""

    def _shape_name(self):
        zone = self.zone
        return "" if zone is None else zone.text if zone.shape == "text" else SHAPE_NAMES.get(zone.shape) or forms.FIGURES[zone.figure]

    def _corner_name(self):
        zone = self.zone
        return "" if zone is None else "All" if self.corner is None else f"{self.corner + 1} of {len(zone.points)}"

    def _shown_names(self):
        zone, layers = self.zone, self.mapping.layers
        if zone is None:
            return ""
        if not zone.layers:
            return "Nothing"
        return "All layers" if len(zone.layers) == len(layers) > 1 else ", ".join(layer.name for layer in layers if layer.id in zone.layers)

    def _content_name(self):
        if self.level is None:
            return ""
        content = self.level.content
        return content.name or {"show": "Show", "color": "Color", "black": "Mask"}.get(content.kind, content.key)

    # -- changes ------------------------------------------------------------------------------------
    def _put(self, mapping, gesture=""):
        """Go on with a changed mapping, if it fits."""
        if self.studio.refusal(mapping):
            self.studio.set_toast("One layer too many. Turn off a layer with visuals first.", "bad", 4.0)
            return False
        if mapping != self.mapping:
            self.studio.plans.change(mapping, gesture)
            self._changed(gesture)
        return True

    @property
    def _whole(self):
        """Whether the whole picture is all there is. The first shape takes its place."""
        return self.mapping.kept != self.mapping.zones

    def _add(self, mapping):
        """Go on with a mapping that has more zones."""
        first = self._whole
        if not self._put(mapping):
            return False
        if not self.studio.plans.on:        # whoever adds something wants to see it
            self.sight.switch(True)
            self.studio.set_toast("Mapping is on", "good")
        if first:
            self.studio.set_toast(ONLY_SHAPES, "good", 5.0)
        return True

    def _changed(self, gesture=""):
        if self.sight.changed(gesture):
            self.studio.set_toast("Mapping is on", "good")

    def leave(self):
        """The editor has been closed. A mapping without anything to see would leave the projection dark, so the whole picture comes back."""
        plans = self.studio.plans
        if plans.on and empty(plans.mapping):
            plans.switch(False)
            self.studio.set_toast("Nothing of the mapping can be seen any more, so it is off now. The whole picture is back.", seconds=6.0)

    def _set_zone(self, gesture="", **changes):
        if self.zone:
            self._put(self.mapping.with_zone(self.zone.id, **changes), gesture)

    def _set_layer(self, gesture="", **changes):
        if self.level:
            self._put(self.mapping.with_layer(self.level.id, **changes), gesture)

    def _cycle(self, name, values, by):
        if self.zone:
            values = tuple(values)
            self._set_zone(**{name: values[(values.index(getattr(self.zone, name)) + by) % len(values)]})

    def _slide(self, thing, name, by):
        if thing is None:
            return
        value = getattr(thing, name) + by * STEP
        if abs(by) > 1:     # a press goes round
            value = value % (1 + STEP)
        value = round(min(1.0, max(0.0, value)), 3)
        (self._set_zone if isinstance(thing, Zone) else self._set_layer)(self._stroke(), **{name: value})

    def _stroke(self):
        """The name of what one undo takes back: everything until a short rest."""
        now = monotonic()
        if now - self._moved > GESTURE:
            self._gesture += 1
        self._moved = now
        return f"desk {self._gesture}"

    def _turn_out(self):
        if self.zone:
            self._set_zone(outside=not self.zone.outside)

    def _other_zone(self, by):
        zones = self.mapping.zones
        if zones:
            self.number, self.corner, self.stop, self._ready = zones[(zones.index(self.zone) + by) % len(zones)].id, None, None, -1

    def _other_corner(self, by):
        if self.zone:
            count = len(self.zone.points) + 1       # one more for all of them together
            at = (0 if self.corner is None else self.corner + 1) + by
            self.corner = None if at % count == 0 else at % count - 1

    def _reshape(self, by):
        """The next plain shape, ready shape or letter, whatever this is now."""
        zone = self.zone
        if zone is None:
            return
        if zone.shape == "figure":
            keys = tuple(forms.FIGURES)
            self._form({"shape": "figure", "figure": keys[(keys.index(zone.figure) + by) % len(keys)]})
        elif zone.shape == "text":
            at = CHARACTERS.find(zone.text.upper())
            if at >= 0:     # words are typed
                self._form({"shape": "text", "text": CHARACTERS[(at + by) % len(CHARACTERS)]})
        else:
            self._form({"shape": PLAIN[(PLAIN.index(zone.shape) + by) % len(PLAIN)]})

    def _form(self, facts):
        """Give the chosen zone another shape, at the place where it is."""
        if self.zone:
            self.corner = None
            self._try(lambda: reformed(self.mapping, self.zone.id, facts))

    def _try(self, make, put=None):
        """Go on with the mapping that ``make`` returns, or tell why it cannot be made."""
        try:
            return (put or self._put)(make())
        except Mistake as error:
            said = str(error)
            self.studio.set_toast(said[:1].upper() + said[1:], "bad", 4.0)
            return False

    def _pick_shape(self):
        if self.zone:
            self._wall("Another shape for this zone", self._form)
        else:
            self.add()

    def _wall(self, title, done):
        zone, self.desk.open = self.zone, "shapes"
        self.desk.shapes.begin(title, done, zone and {"shape": zone.shape, **({"figure": zone.figure} if zone.figure else {}), **({"text": zone.text} if zone.text else {})})

    def add(self):
        """One more zone, with a shape, a letter or a word from the wall."""
        def chosen(facts):
            known = {zone.id for zone in self.mapping.kept}
            if self._try(lambda: with_form(self.mapping, facts, self.zone.id if self.zone else None)[0], self._add):
                self.number, self.corner, self.page = next((zone.id for zone in reversed(self.mapping.zones) if zone.id not in known), self.mapping.zones[-1].id), None, 0
        self._wall("Add a shape, a letter or a number", chosen)

    # -- as it was at first ----------------------------------------------------------------------------------
    def _first(self, *names):
        """Put settings of the zone back to their defaults."""
        if self.zone:
            self._set_zone(**at_first(self.zone, *names))

    def _first_zone(self):
        """The whole zone: in the middle of the wall, with its settings as in the beginning."""
        zone = self.zone
        if zone is None:
            return False
        low, high = np.min(zone.points, 0), np.max(zone.points, 0)
        by = 0.5 - (low + high) / 2

        def moved(points):
            return tuple(map(tuple, np.clip(np.asarray(points) + by, -FAR, 1 + FAR).round(5).tolist()))
        self.corner = self.stop = None
        self._set_zone(**at_first(zone, "fit", "turn", "flip", "soft", "opacity", "outside", "on"), points=moved(zone.points), frame=moved(zone.frame) if zone.frame else None, path=moved(zone.path) if zone.path else ())
        return "in the middle, its picture, edge and area"

    def _first_of_layer(self, *names):
        if self.level:
            self._set_layer(**at_first(self.level, *names))

    def _first_layer(self):
        self._set_zone(layers=tuple(layer.id for layer in self.mapping.layers[:1]))

    def _straighten(self):
        """Corners that have been pulled or turned become an upright rectangle again, of about the same size and around the same middle."""
        zone = self.zone
        if zone is None or zone.shape == "polygon":
            return False
        places = shapes.pixels(zone.points)
        sides = np.hypot(*(np.roll(places, -1, 0) - places).T)
        half = np.array(((sides[0] + sides[2]) / 4, (sides[1] + sides[3]) / 4))
        (left, top), (right, bottom) = (np.array((places.mean(0) - half, places.mean(0) + half)) / shapes.STAGE).round(5).tolist()
        self.corner = None
        self._set_zone(points=shapes.rectangle(left, top, right, bottom), frame=None)
        return "straight again"

    def _stay(self):
        """No path."""
        self.stop, self._ready = None, -1
        self._try(lambda: sent(self.mapping, self.zone.id, "")) if self.zone else None

    def _start_over(self):
        """The whole mapping as in the beginning. It has to be asked for twice."""
        if self._sure < monotonic():
            self._sure = monotonic() + 3
            return
        self._sure, self.corner, self.stop = 0.0, None, None
        self.studio.plans.start_over()
        self.studio.set_toast("The mapping starts over. Undo brings the old one back.", "good", 5.0)

    # -- movement ------------------------------------------------------------------------------------------
    def _other_path(self, by):
        """No path, or one of the ready ones."""
        if self.zone is None:
            return
        kinds = tuple(paths.READY)
        self._ready = (self._ready + 1 + by) % (len(kinds) + 1) - 1
        kind = kinds[self._ready] if self._ready >= 0 else ""
        self.stop = None
        if self._try(lambda: sent(self.mapping, self.zone.id, kind)):
            self.studio.set_toast(f"Path: {paths.READY[kind]}" if kind else "No path")

    def _other_stop(self, by):
        if self.path:
            count = len(self.path) + 1      # one more for all of them together
            at = (0 if self.stop is None else self.stop + 1) + by
            self.stop = None if at % count == 0 else at % count - 1

    def _path_cycle(self, name, values, by):
        if self.path:
            self._cycle(name, values, by)

    def _lead(self, by):
        if self.path:
            self._set_zone(self._stroke(), lead=round((self.zone.lead + by * STEP) % 1, 3))

    def _lap_name(self):
        if not self.path:
            return ""
        lap = self.zone.lap
        return f"{lap:g} s" if self.zone.lap_unit == "seconds" else f"{lap:g} bars" if lap > 1 else f"{lap:g} bar"

    def _other_lap(self, by):
        """Longer or shorter."""
        if self.path:
            values = LAPS[self.zone.lap_unit]
            at = min(range(len(values)), key=lambda place: abs(values[place] - self.zone.lap))
            self._set_zone(self._stroke(), lap=float(values[min(len(values) - 1, max(0, at + by))]))

    def _other_unit(self):
        """Seconds, or bars of the music. It stays about as quick as it is."""
        if self.path:
            bar = 240 / (self.studio.clock and self.studio.clock.tempo or 120)
            bars = self.zone.lap_unit == "seconds"
            long = self.zone.lap / bar if bars else self.zone.lap * bar
            unit = "bars" if bars else "seconds"
            self._set_zone(lap_unit=unit, lap=float(min(LAPS[unit], key=lambda value: abs(value - long))))

    def add_stop(self, place=None):
        """One more point, at a place of the display, or between the chosen one and the next."""
        path = self.path
        if not path:
            self._other_path(1)
            return
        if len(path) >= paths.MOST_STOPS:
            self.studio.set_toast(f"There is room for {paths.MOST_STOPS} points", "bad")
            return
        at = len(path) if self.stop is None or place is not None else self.stop + 1
        if place is not None:
            fresh = tuple(value / size for value, size in zip(place, (W, H), strict=True))
        else:
            before, after = path[at - 1], path[at % len(path)] if at < len(path) or self.zone.way == "loop" else None
            if after is None:       # it goes on from the end
                after = tuple(min(0.95, max(0.05, end + (end - last))) for end, last in zip(before, path[at - 2], strict=True))
            fresh = tuple((a + b) / 2 for a, b in zip(before, after, strict=True))
        self._set_zone(path=(*path[:at], tuple(round(value, 5) for value in fresh), *path[at:]))
        self.stop = at

    def _remove_stop(self):
        path = self.path
        if self.stop is None or not path:
            return
        if len(path) < 3:
            self.studio.set_toast("A path needs two points", "bad")
            return
        rest, zone = tuple(point for place, point in enumerate(path) if place != self.stop), self.zone
        by = np.subtract(rest[0], path[0])      # the zone stands where its path begins

        def moved(points):
            return tuple(map(tuple, (np.asarray(points) + by).tolist()))
        self._set_zone(path=rest, points=moved(zone.points), frame=moved(zone.frame) if zone.frame else None)
        self.stop = None

    def _bend(self, x, y, turn=0.0, grow=0.0):
        """Move the chosen point of the path, or the zone with all of it. Turn and scale the path around its start."""
        zone = self.zone
        if zone is None or not (x or y or turn or grow):
            return
        if self.stop is None and not (turn or grow) or not zone.path:
            self.corner = None
            self._move(x, y, turn, grow)
            return
        stop = self.stop if self.stop is not None and self.stop < len(zone.path) else None
        places = shapes.pixels(zone.path)
        if turn or grow:
            places = (places - places[0]) @ self._turned(turn, grow) + places[0]
        changes = {}
        if stop is not None and stop > 0:
            places[stop] += (x, y)
        elif x or y:        # its first point takes the zone along
            places[slice(None) if stop is None else 0] += (x, y)
            changes = {name: tuple(map(tuple, ((shapes.pixels(points) + (x, y)) / shapes.STAGE).tolist())) for name, points in (("points", zone.points), ("frame", zone.frame)) if points}
        places = places / shapes.STAGE
        every = np.concatenate((places, *(changes.values())))
        if every.min() >= -FAR and every.max() <= 1 + FAR and not leaves(zone.points, changes.get("points", zone.points)):
            self._set_zone(self._stroke(), path=tuple(map(tuple, places.tolist())), **changes)

    @staticmethod
    def _turned(turn, grow):
        """The matrix that turns rows of places by degrees and makes them larger."""
        size = math.exp(grow)
        cos, sin = math.cos(math.radians(turn)) * size, math.sin(math.radians(turn)) * size
        return np.array(((cos, sin), (-sin, cos)))

    # -- visuals of a zone ------------------------------------------------------------------------------
    def _dress(self):
        """Choose a visual for this zone alone."""
        zone = self.zone
        if zone:
            self.desk.choose(lambda entry: self._try(lambda: dressed(self.mapping, zone.id, Content("visual", entry["key"], entry["name"][:120]))))

    def _turn_visual(self, what):
        """Another visual, or the one before, for the chosen zone alone, or for the chosen layer on the page of the layers. A setlist goes on instead."""
        chosen = self.level if self.page == LAYERS else self.zone
        layer = self._top(chosen)
        if chosen is None:
            return
        if layer and layer.content.kind == "setlist":
            self.studio.layer_wishes.append((layer.id, what))
            return
        tried, lights, desk = self._tried.setdefault(chosen.id, []), self.desk.lights, self.desk
        if what == "back":
            if tried:
                self._put(self._dressed_as(chosen, *tried.pop()), f"visuals of {chosen.id}")
            return

        def look():
            numbers = lights.list or lights.library.ids(self.studio.show_pool, self.studio.show_calm)
            on = lights.library.find(layer.content.key) if layer and layer.content.kind == "visual" else None
            other = next((number for number in random.sample(numbers, min(2, len(numbers))) if number != on), None)
            return lights.library.search(f"#{other}", "all", 0, 1)[0] if other else []

        def show(entries):
            now = self.mapping.zone(chosen.id) or self.mapping.layer(chosen.id)
            if not entries or now is None:
                return
            content, before = Content("visual", entries[0]["key"], entries[0]["name"][:120]), (now.layers if isinstance(now, Zone) else (now.id,), self._top(now))
            if self._try(lambda: dressed(self.mapping, now.id, content) if isinstance(now, Zone) else self.mapping.with_layer(now.id, content=content), lambda mapping: self._put(mapping, f"visuals of {now.id}")):
                del tried[:-100]
                tried.append(before)
        desk.later(look, show)

    def _top(self, thing):
        """The layer of a layer, or the upper one of those that only this zone shows."""
        if not isinstance(thing, Zone):
            return thing
        shared = {layer for zone in self.mapping.zones if zone.id != thing.id for layer in zone.layers}
        return next((layer for layer in reversed(self.mapping.layers) if layer.id in thing.layers and layer.id not in shared), None)

    def _dressed_as(self, thing, layers, layer):
        """The mapping in which a zone or a layer shows again what it has shown before. A layer that was only made for that goes."""
        mapping = self.mapping if layer is None else self.mapping.with_layer(layer.id, content=layer.content)
        if not isinstance(thing, Zone):
            return mapping
        made = self._top(thing)
        mapping = mapping.with_zone(thing.id, layers=layers)
        return mapping if made is None or made.id in layers else replace(mapping, layers=tuple(each for each in mapping.layers if each.id != made.id))

    def _other_layers(self, by):
        """Nothing, each layer on its own, or all of them."""
        if self.zone is None:
            return
        every = tuple(layer.id for layer in self.mapping.layers)
        choices = [(), *((number,) for number in every), *([every] if len(every) > 1 else [])]
        now = tuple(number for number in every if number in self.zone.layers)
        at = choices.index(now) if now in choices else len(choices) - 1
        self._set_zone(layers=choices[(at + by) % len(choices)])

    def _other_layer(self, by):
        layers = self.mapping.layers
        if layers:
            self.layer = layers[(layers.index(self.level) + by) % len(layers)].id

    def _switch_layer(self):
        if self.level:
            self._set_layer(on=not self.level.on)

    def _blend(self, by):
        if self.level:
            self._set_layer(blend=BLENDS[(BLENDS.index(self.level.blend) + by) % len(BLENDS)])

    def _content(self, by):
        """The show, the setlists, white light, or a mask. Everything else has more choices than a strip can show."""
        if self.level is None:
            return
        choices = [Content(), *(Content("setlist", name, name) for name in sorted(self.studio.plans.setlists, key=str.lower)), Content("color", name="White"), Content("black", name="Mask")]
        now = self.level.content
        at = next((place for place, choice in enumerate(choices) if (choice.kind, choice.key) == (now.kind, now.key)), 0 if by < 0 else -1)
        self._set_layer(content=choices[(at + by) % len(choices)])

    def _choose_visual(self):
        level = self.level
        if level:
            self.desk.choose(lambda entry: self._put(self.mapping.with_layer(level.id, content=Content("visual", entry["key"], entry["name"][:120]))))

    def _new_layer(self):
        layers = self.mapping.layers
        if len(layers) >= MOST_LAYERS:
            self.studio.set_toast(f"There is room for {MOST_LAYERS} layers", "bad")
            return
        number = fresh_id("l", {layer.id for layer in layers})
        fresh = replace(self.mapping, layers=(*layers, Layer(number, f"Layer {number[1:]}", Content("color", name="White"))))
        if self.zone:
            fresh = fresh.with_zone(self.zone.id, layers=(*self.zone.layers, number))
        if self._put(fresh):
            self.layer = number

    def new(self):
        """One more zone, in the middle and as the chosen one."""
        zones = self.mapping.kept
        if len(zones) >= MOST_ZONES:
            self.studio.set_toast(f"There is room for {MOST_ZONES} zones", "bad")
            return
        number, shape = fresh_id("z", {zone.id for zone in zones}), self.zone.shape if self.zone and self.zone.shape in PLAIN else "rectangle"
        shown = self.zone and self.zone.layers or tuple(layer.id for layer in self.mapping.layers[:1])
        self._add(replace(self.mapping, zones=(*zones, Zone(number, f"Zone {number[1:]}", shape, stand_free(shapes.rectangle(0.35, 0.3, 0.65, 0.6), zones), layers=shown))))
        self.number, self.corner, self.page = number, None, 0

    def delete(self):
        """Delete the zone or the layer of this page. It has to be asked for twice."""
        thing = self.level if self.page == LAYERS else self.zone
        if thing is None or self.page in (MAPPING, FOUND):
            return
        if self._sure < monotonic():
            self._sure = monotonic() + 3
            return
        self._sure, self.corner = 0.0, None
        if self.page == ZONES:
            self._put(replace(self.mapping, zones=tuple(zone for zone in self.mapping.zones if zone.id != thing.id)))
        else:
            self._put(replace(self.mapping, layers=tuple(layer for layer in self.mapping.layers if layer.id != thing.id),
                              zones=tuple(replace(zone, layers=tuple(number for number in zone.layers if number != thing.id)) for zone in self.mapping.zones)))

    # -- saved mappings -----------------------------------------------------------------------------------
    def _load(self, by):
        plans = self.studio.plans
        names = sorted(plans.saved, key=str.lower)
        if names:
            plans.load(names[(names.index(plans.name) + by) % len(names) if plans.name in names else 0])
            self._changed()
        else:
            self.studio.set_toast("Nothing has been saved yet")

    def _save_name(self):
        plans = self.studio.plans
        return plans.name or next(f"Mapping {i}" for i in range(1, 1000) if f"Mapping {i}" not in plans.saved)

    def _save(self):
        try:
            self.studio.plans.save_as(self._save_name())
            self.studio.set_toast(f"Saved as {self.studio.plans.name}", "good")
        except Mistake as error:
            self.studio.set_toast(str(error).capitalize(), "bad")

    # -- finding shapes --------------------------------------------------------------------------------------
    def _find(self):
        cameras = finder.cameras()
        if not finder.works():
            self.studio.set_toast(finder.NO_OPENCV, "bad", 6.0)
        elif not cameras:
            self.studio.set_toast("Connect a camera, or use the page on a phone and its camera", "bad", 5.0)
        elif self.studio.finder.start(cameras[0]["id"]):
            self._found = self.studio.finder.revision

    def _look(self):
        """Whether the studio has found something since somebody asked for it here."""
        looking = self.studio.finder
        if self._found is None or looking.state:
            return
        before, self._found = self._found, None
        if looking.revision != before and looking.proposals:
            self.offers = [Zone.read({"id": "offer", **proposal}) for proposal in looking.proposals]
            self.taken, self.offer, self.page, self.focus = set(range(len(self.offers))), 0, FOUND, 0
        else:
            self.studio.set_toast(looking.problem or "No shapes found", "bad", 6.0)

    def _other_offer(self, by):
        self.offer = (self.offer + by) % len(self.offers)

    def _take(self):
        """Make zones of the shapes that somebody wants."""
        zones = list(self.mapping.kept) if self.taken else []
        shown = tuple(layer.id for layer in self.mapping.layers[:1])
        for place in sorted(self.taken)[:MOST_ZONES - len(zones)]:
            number = fresh_id("z", {zone.id for zone in zones})
            zones.append(replace(self.offers[place], id=number, name=f"{SHAPE_NAMES[self.offers[place].shape]} {number[1:]}", layers=shown))
        if self.taken:
            self._add(replace(self.mapping, zones=tuple(zones)))
        self._discard()

    def _discard(self):
        self.offers, self.page, self.focus = [], 0, 0

    # -- moving -----------------------------------------------------------------------------------------------
    def _move(self, x, y, turn=0.0, grow=0.0):
        """Move the chosen corner or the whole zone by points of the display, and turn and scale the zone around its middle."""
        zone = self.zone
        if zone is None or not (x or y or turn or grow):
            return
        corner = self.corner if self.corner is not None and self.corner < len(zone.points) else None

        def moved(points):
            places = shapes.pixels(points)
            if turn or grow:
                middle = shapes.pixels(zone.points).mean(0)
                places = (places - middle) @ self._turned(turn, grow) + middle
            return places

        points = moved(zone.points)
        points[slice(None) if corner is None else corner] += (x, y)
        points = points / shapes.STAGE
        if not stands(zone.shape, points) or leaves(zone.points, points):
            return
        frame, path = zone.frame, zone.path
        if frame and corner is None:
            frame = tuple(map(tuple, ((moved(frame) + (x, y)) / shapes.STAGE).tolist()))
        if path and corner is None and (x or y):
            path = tuple(map(tuple, np.clip(np.asarray(path) + np.array((x, y)) / shapes.STAGE, -FAR, 1 + FAR).tolist()))
        self._set_zone(self._stroke(), points=tuple(map(tuple, points.tolist())), frame=frame, path=path)

    def steer(self, dt, drags):
        """Sticks, keys and the mouse move the zone."""
        self._look()
        inputs = self.desk.inputs
        if self.page == FOUND:
            self.grasp.clear()
            return
        if inputs.touches or self.grasp.busy:
            self._feel(inputs.touches)
        x, y = inputs.held("a", "d"), inputs.held("w", "s")
        turn, grow = inputs.held("q", "e"), inputs.held("-", "+")
        # Keys begin slowly, so that a short press is a small step.
        self._keys = self._keys + dt if x or y or turn or grow else 0.0
        fast = min(1.0, SLOW + max(0.0, self._keys - SOON))
        x, y, turn, grow = (value * fast for value in (x, y, turn, grow))
        x, y = x + inputs.stick(pygame.CONTROLLER_AXIS_LEFTX), y + inputs.stick(pygame.CONTROLLER_AXIS_LEFTY)
        turn, grow = turn + inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX), grow - inputs.stick(pygame.CONTROLLER_AXIS_RIGHTY)
        dragged = np.sum([drag[2:] for drag in drags], 0) if drags and self.held and not inputs.touched else (0.0, 0.0)
        (self._bend if self.page == MOVEMENT else self._move)(x * SPEED * dt + float(dragged[0]), y * SPEED * dt + float(dragged[1]), turn * SPIN * dt, grow * GROW * dt)

    def let_go(self):
        """Neither the mouse nor a finger drags anything any more."""
        self.grasp.clear()
        self.held = False

    def _feel(self, touches):
        """Every finger on the picture has something of its own in its hand: a corner, a point of the path, or a zone. Two on one zone move, turn and size it."""
        grasp, before = self.grasp, self.mapping
        if grasp.travels != (self.page == MOVEMENT):
            grasp.clear()
            grasp.travels = self.page == MOVEMENT
        for what, number, x, y in touches:
            if what == "move":
                grasp.move(number, x, y)
            elif what == "up":
                self._tapped(*grasp.up(number), x, y)
            elif not 0 <= y - self.top <= STRIP:
                grip = grasp.down(number, x, y, self.zone.id if self.zone else "", monotonic())
                if grip.zone:
                    self.number = grip.zone
                    self.corner, self.stop = (grip.place if grip.kind == kind else None for kind in ("corner", "stop"))
        grasp.apply()
        if self.mapping is not before:
            self._changed(grasp.gesture)
        self.held = grasp.busy

    def _tapped(self, grip, tapped, x, y):
        """A finger that was only down for a moment chooses what is on top. Beside all zones it adds a point to the path."""
        if grip is None or grip.kind not in ("ground", "zone") or not tapped:
            return
        top = self.grasp.top(x, y)
        if self.page == MOVEMENT and self.path and not top:
            self.add_stop((x, y))
            return
        self.corner = self.stop = None
        self.number = top or self.number

    # -- pressing ------------------------------------------------------------------------------------------------
    def press(self, what):
        button = self.buttons[self.focus]
        if what in ("left", "right"):
            self.focus = (self.focus + (1 if what == "right" else -1)) % len(self.buttons)
        elif what == "ok":
            button.press()
        elif what in ("up", "down"):
            if button.change:
                button.change(1 if what == "up" else -1)
        elif what == "default":
            self.desk.to_default(button)
        elif what in ("page on", "page back"):
            self.page, self.focus = (self.page + (1 if what == "page on" else -1)) % self.count, 0
        elif self.page == FOUND and what in ("corner", "zone"):
            self._other_offer(1)
        elif self.page == FOUND and what not in ("undo", "redo", "new"):
            return
        elif what == "corner":
            (self._other_stop if self.page == MOVEMENT else self._other_corner)(1)
        elif what == "zone":
            self._other_zone(1)
        elif what in ("undo", "redo"):
            self.studio.plans.undo(what == "undo")
        elif what in ("visual back", "visual next"):
            self._turn_visual(what[7:])
        elif what in ("new", "delete"):
            movement = {"new": self.add_stop, "delete": self._remove_stop} if self.page == MOVEMENT else {}
            movement.get(what, getattr(self, what))()

    def under(self, x, y):
        """The number of the button at a place, or None."""
        if abs(y - self.top - ROW) >= 46:
            return None
        count = len(self.buttons)
        at = round((x - self._at(0, count)) / self._room(count))
        return at if 0 <= at < count else None

    def touch(self, x, y):
        """A click: a button, a page, a handle, or a zone."""
        self.held = False
        under = self.under(x, y)
        if under is not None:
            self.focus = under
            self.press(self.desk.part(self.buttons[under], x, self._at(under), self._room(len(self.buttons))))
        elif 0 <= y - self.top <= STRIP:
            tab = int((x - TABS) // TAB)
            if 0 <= tab < self.count and y < self.top + 44:
                self.page, self.focus = tab, 0
        elif self.page == FOUND:
            found = [place for place, zone in enumerate(self.offers) if hit(zone, x, y)]
            if found:
                self.offer = found[-1]
                self.taken.symmetric_difference_update({self.offer})
        elif not self.desk.inputs.touched:      # fingers: see _feel
            self._grab(x, y)

    def _grab(self, x, y):
        zone = self.zone
        if self.page == MOVEMENT and self.path:
            far = np.hypot(*(shapes.pixels(self.path) - (x, y)).T)
            if far.min() < REACH:
                self.stop, self.held = int(far.argmin()), True
            elif not any(hit(other, x, y) for other in self.mapping.zones):
                self.add_stop((x, y))
                self.held = True
            else:
                self.stop = None
            if self.held:
                return
        if zone is not None and self.page != MOVEMENT:
            far = np.hypot(*(shapes.pixels(zone.points) - (x, y)).T)
            if far.min() < REACH:
                self.corner, self.held = int(far.argmin()), True
                return
        found = [zone.id for zone in self.mapping.zones if hit(zone, x, y)]
        self.corner = self.stop = None
        if found:
            # Of several zones the chosen one stays. A double click cannot be told from a drag that begins.
            self.number, self.held = self.zone.id if self.zone.id in found else found[-1], True

    # -- drawing ---------------------------------------------------------------------------------------------------
    def lines(self, zone, color, alpha=1.0, width=3):
        """The outline of a zone, and a thin box around letters and ready shapes, which shows what their corners belong to.

        Each zone is kept by itself, so that only the one that moves is drawn anew.
        """
        def paint():
            x, y = zone.points[0]
            around = tuple((round(a - x, 5), round(b - y, 5)) for a, b in zone.points)      # the same wherever the zone is
            for quads, black, share in strokes((zone.shape, zone.figure, zone.text, around), width, self._white):
                self.gfx.ren.patches(self.gfx.white, x * W, y * H, quads, BLACK if black else color, alpha * share)
        self.gfx.keep(("outline", zone.id, width), (zone.shape, zone.figure, zone.text, zone.points, color, alpha), paint)

    @property
    def _white(self):
        left, top, right, bottom = self.gfx.white.uv
        return (left + right) / 2, (top + bottom) / 2

    def line(self, points, color, alpha=1.0, width=3, *, under=True, open_end=False):
        """A closed line that can be seen on every picture, because a wider black one lies under it."""
        kinds = ((width + 4, BLACK), (width, color))[not under:]
        for (_, tint), quads in zip(kinds, lines([np.asarray(points, np.float64)], *(wide for wide, _ in kinds)), strict=True):
            quads = quads[:-1 if open_end else None]
            quads[:, :, 2:] = self._white
            self.gfx.ren.patches(self.gfx.white, 0, 0, quads, tint, alpha * (UNDER if tint is BLACK else 1.0))

    def _color(self, zone):
        return color_of(next((layer.id for layer in reversed(self.mapping.layers) if layer.id in zone.layers), ""))

    def mark(self, number, corner, alpha=1.0):
        """Show which zone somebody means who works on the page."""
        zone = self.mapping.zone(number)
        if zone is not None:
            self.lines(zone, AMBER, alpha, 5)
            if corner is not None and corner < len(zone.points):
                self._handle(*shapes.pixels(zone.points)[corner], AMBER, alpha, 30)

    def _handle(self, x, y, color, alpha, size=22):
        self.gfx.draw(self.gfx.disc, x, y, size + 8, color=BLACK, alpha=0.8 * alpha)
        self.gfx.draw(self.gfx.disc, x, y, size, color=color, alpha=alpha)

    def draw(self, alpha):
        offered = (tuple(self.offers), frozenset(self.taken), self.offer) if self.page == FOUND else None
        held = frozenset((grip.zone, grip.kind, grip.place) for grip in self.grasp.hands.grips)
        self.gfx.keep("zones", (self.mapping, self.zone, self.corner, offered, self.page, self.stop, held), lambda: self._draw_zones(held), alpha)
        self._dodge()
        report, inputs = self.studio.stage_report, self.desk.inputs
        load = f"Pi load {report['load'] * 100:.0f} %" if report else ""
        valued = [(button, value) for button in self.pages[self.page][1] if (value := button.value())]      # as ``buttons``, in one go
        focus, buttons = self._among([button for button, _ in valued]), [(button.caption, value, bool(button.change) and inputs.touched) for button, value in valued]
        chosen = valued[focus][0]
        about, names = inputs.told(chosen.about() if callable(chosen.about) else chosen.about), buttons_of(inputs.playstation)
        turns = inputs.say((names["l1"], names["r1"]), ("", "Tab"), ("", ""))
        shown = self.top, self.page, self.count, focus, load, bool(report and report["crowded"]), about, self.desk.default_hint(chosen), turns, self._ways(), buttons
        self.gfx.keep("strip", shown, lambda: self._draw_strip(*shown), alpha)

    def _ways(self):
        """What works on this page without a button of the strip."""
        say, names, page, home = self.desk.inputs.say, buttons_of(self.desk.inputs.playstation), self.page, self.desk.inputs.home
        if page == FOUND:
            return "Touch or click the shapes that you want"
        gap, more = "     ", "" if self.count > FOUND else say(f"{home}: help", "F1: help")     # there is less room beside one more page
        if page == LAYERS:
            more = say(f"{names['l2']}, {names['r2']}: another visual{gap}{more}", f"Comma, slash: another visual{gap}{more}")
        elif page != MAPPING and self.zone:
            thing = "corner" if page == ZONES and self.corner is not None else "zone" if page == ZONES or not self.path else "path" if self.stop is None else "point"
            more = say(f"Left stick: move the {thing}{gap}Right stick: turn, size{gap}{more}", f"W A S D: move the {thing}{gap}Q, E, +, -: turn, size{gap}{more}", f"Drag: move{gap}Two fingers: turn, size")
        return more.strip()

    def _draw_zones(self, held):
        chosen, busy = self.zone, {number for number, _, _ in held}
        if self.page == FOUND:
            for zone in self.mapping.kept:
                self.lines(zone, self._color(zone), 0.5, 2)
            for place, zone in enumerate(self.offers):
                self.lines(zone, AMBER if place in self.taken else SOFT, 1.0, 6 if place == self.offer else 3)
        else:
            for zone in self.mapping.zones:
                if zone is not chosen:
                    self.lines(zone, self._color(zone), 0.9 if zone.on else 0.4, 5 if zone.id in busy else 2)
            if chosen is not None:
                self.lines(chosen, self._color(chosen), 1.0, 5)
                if self.page == MOVEMENT:
                    if chosen.path:
                        self.gfx.keep("path", (chosen.path, chosen.way, chosen.curved, self.stop, held), lambda: self._draw_path(chosen, held))
                    return
            if self.page != MOVEMENT:
                for zone in self.mapping.zones:
                    if zone is chosen or zone.id in busy:
                        self._draw_corners(zone, {place for place in range(len(zone.points)) if zone is chosen and place == self.corner or (zone.id, "corner", place) in held})

    def _draw_corners(self, zone, near):
        for place, (x, y) in enumerate(shapes.pixels(zone.points)):
            self._handle(min(W - 8, max(8, x)), min(H - 8, max(8, y)), AMBER if place in near else WHITE, 1.0, 30 if place in near else 20)

    def _draw_path(self, zone, held):
        """The path and its points. The first one is where the zone rests."""
        self.line(paths.track(zone.path, zone.way == "loop", zone.curved)[0], AMBER, open_end=True)
        for place, (x, y) in enumerate(shapes.pixels(zone.path)):
            x, y, near = min(W - 14, max(14, x)), min(H - 14, max(14, y)), place == self.stop or (zone.id, "stop", place) in held
            self._handle(x, y, AMBER if near else WHITE, 1.0, 34 if near else 26)
            self.gfx.text(str(place + 1), x, y, 20, BLACK)

    def _dodge(self):
        """Put the strip where it covers the least, above all of what somebody works on. It only moves if that is clearly better."""
        zone = self.offers[self.offer] if self.page == FOUND else self.zone
        stands = self.mapping, zone, self.page, self.corner, self.stop
        if zone is None or self.held or stands == self._stood:
            return
        self._stood = stands
        path = zone.path if self.page == MOVEMENT else ()
        near = shapes.pixels(path or zone.points)[:, 1]
        at = self.stop if path else self.corner if self.page == ZONES else None
        near = near[at:at + 1] if at is not None and at < len(near) else near
        things = [(6, near.min() - 30, near.max() + 30), *((1, *np.sort(shapes.pixels(other.points)[:, 1])[[0, -1]]) for other in self.mapping.zones if other is not zone)]
        above, below = (sum(much * max(0.0, min(high, top + STRIP) - max(low, top)) for much, low, high in things) for top in (0, H - STRIP))
        if abs(above - below) > STRIP / 3 or above == below == 0:
            self.top = 0 if above < below else H - STRIP

    def _draw_strip(self, top, page, count, focus, load, crowded, about, default, turns, ways, buttons):
        gfx, end, room = self.gfx, TABS + TAB * count, self._room(len(buttons))
        gfx.rect(0, top, W, STRIP, PANEL, 0.95)
        for number, (title, _) in enumerate(self.pages[:count]):
            gfx.text(title, TABS + (number + 0.5) * TAB, top + 24, 26, AMBER if number == page else SOFT, fit=TAB - 8)
        for name, x in zip(turns, (TABS - 22, end + 22), strict=True):      # what leads from page to page
            if name:
                gfx.plate(x, top + 24, 40, 26, KEY, 1.0, 5)
                gfx.text(name, x, top + 24, 18, WHITE, fit=36)
        gfx.text(ways, W - 160, top + 24, 20, SOFT, align=1.0, fit=W - 160 - end - 56)
        gfx.text(load, W - 22, top + 24, 22, AMBER if crowded else WHITE, align=1.0)
        self.desk.explain(top + 57, about, buttons[focus][1], room - 16, default)
        for number, (caption, value, finger) in enumerate(buttons):
            x, here, up = self._at(number, len(buttons)), number == focus, 7 * finger
            gfx.plate(x, top + ROW + 4, room - 6, 76, AMBER if here else KEY, 1.0, 6)
            gfx.text(caption, x, top + ROW - 14 - up, 18, BLACK if here else SOFT, fit=room - 11)
            gfx.text(value, x, top + ROW + 14 - up, 25, BLACK if here else WHITE, fit=room - 16)
            for sign, side in (("<", -1), (">", 1)) if finger else ():      # where a finger goes back and on
                gfx.text(sign, x + side * (room / 2 - 16), top + ROW + 30, 24, BLACK if here else WHITE)
