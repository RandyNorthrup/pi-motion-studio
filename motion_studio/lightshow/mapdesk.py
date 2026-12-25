"""Works on the mapping at the projection itself, with a controller, a keyboard or a mouse.

The zones get lines and handles, right on the walls where they belong. A strip
at the lower edge has everything that can be set, on three pages. All of it goes
away with one button, by itself after a while, and always when the show is live.
"""

from collections import namedtuple
from dataclasses import replace
import math
from time import monotonic

import numpy as np
import pygame

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, PANEL, SOFT, WHITE
from . import finder, shapes
from .mapping import BLENDS, FAR, FITS, MOST_LAYERS, MOST_ZONES, SHAPES, Content, Layer, Mistake, Zone, fresh_id

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "m": "close", "mouse right": "close",
    "pad l1": "page back", "page up": "page back", "pad r1": "page on", "page down": "page on", "tab": "page on",
    "pad x": "corner", "c": "corner", "pad y": "zone", "v": "zone", "backspace": "undo", "z": "undo", "y": "redo", "n": "new", "delete": "delete",
    "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "mouse": "touch", "pad menu": "close",
}
PATIENCE = 120.0        # seconds until the editor closes by itself
SPEED, SPIN, GROW = 340.0, 60.0, 0.9    # points, degrees and the power of e for each second that a stick is held
SLOW, SOON = 0.18, 0.5  # how fast keys begin, and the seconds until they are at full speed
GESTURE = 0.8           # seconds of rest that end what one undo takes back
STRIP, ROW = 154, 86    # the height of the strip, and where the middle of its buttons is
REACH = 30              # points around a corner that belong to it
STEP = 0.05
SHAPE_NAMES = {"rectangle": "Rectangle", "ellipse": "Ellipse", "polygon": "Polygon"}
FIT_NAMES = {"window": "Window", "cover": "Fill", "contain": "Whole", "stretch": "Stretch"}
COLORS = ((98, 176, 240), (240, 127, 168), (142, 219, 138), (199, 162, 255), (245, 208, 96), (85, 211, 200), (255, 148, 102), (170, 185, 255),
          (217, 224, 122), (247, 154, 224), (159, 211, 232), (216, 180, 140))   # of layers, the same as on the page

Button = namedtuple("Button", "caption value press change", defaults=(None,))


def outline(zone):
    """The border of a zone in points of the display."""
    points = shapes.pixels(zone.points)
    if zone.shape != "ellipse":
        return points
    turn = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    return shapes.through(shapes.perspective(points), np.stack((0.5 + np.cos(turn) / 2, 0.5 + np.sin(turn) / 2), 1))


def inside(points, x, y):
    """Whether an outline surrounds a place."""
    around = False
    for (x1, y1), (x2, y2) in zip(points, np.roll(points, 1, 0), strict=True):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            around = not around
    return around


def lines(points, width):
    """A closed line as quads for the renderer, with the place in the image left open."""
    ends = np.roll(points, -1, 0)
    way = ends - points
    way = way / np.maximum(np.hypot(*way.T), 1e-6)[:, None] * width / 2
    across = np.stack((-way[:, 1], way[:, 0]), 1)
    quads = np.zeros((len(points), 4, 4), np.float32)
    quads[:, :, :2] = np.stack((points - way + across, ends + way + across, points - way - across, ends + way - across), 1)
    return quads


class MapDesk:
    """A part of the desk: it is asked while ``desk.open`` is "map"."""

    def __init__(self, desk):
        self.desk, self.studio, self.gfx = desk, desk.studio, desk.gfx
        self.page, self.focus = 0, 0
        self.number, self.corner, self.layer = "", None, ""     # what is chosen: a zone, one of its corners, a layer
        self.top = H - STRIP        # the upper edge of the strip. It gets out of the way.
        self.held = False                                       # whether the mouse drags something
        self.offers, self.taken, self.offer, self._found = [], set(), 0, None
        self._gesture, self._moved, self._keys, self._sure = 0, 0.0, 0.0, 0.0
        plans = self.studio.plans
        undo = Button("Step", lambda: "Undo", lambda: plans.undo())
        done = Button("Editor", lambda: "Done", self.desk.close_menu)
        self.pages = (("Zones", (
            Button("Zone", lambda: self.zone.name if self.zone else "None", lambda: self._other_zone(1), self._other_zone),
            Button("Corner", self._corner_name, lambda: self._other_corner(1), self._other_corner),
            Button("Shape", lambda: SHAPE_NAMES[self.zone.shape] if self.zone else "", lambda: self._reshape(1), self._reshape),
            Button("Shows", self._shown_names, lambda: self._other_layers(1), self._other_layers),
            Button("Picture", lambda: FIT_NAMES[self.zone.fit] if self.zone else "", lambda: self._cycle("fit", FITS, 1), lambda by: self._cycle("fit", FITS, by)),
            Button("Turn", lambda: f"{self.zone.turn * 90} deg" if self.zone else "", lambda: self._cycle("turn", range(4), 1), lambda by: self._cycle("turn", range(4), by)),
            Button("Soft edge", lambda: self._percent(self.zone, "soft"), lambda: self._slide(self.zone, "soft", 4), lambda by: self._slide(self.zone, "soft", by)),
            Button("Opacity", lambda: self._percent(self.zone, "opacity"), lambda: self._slide(self.zone, "opacity", -4), lambda by: self._slide(self.zone, "opacity", by)),
            Button("Area", lambda: "" if not self.zone else "Outside" if self.zone.outside else "Inside", self._turn_out),
            Button("New zone", lambda: "Add", self.new),
            Button("This zone", lambda: "Sure?" if self._sure > monotonic() else "Delete", self.delete), undo, done)),
            ("Layers", (
                Button("Layer", lambda: self.level.name if self.level else "None", lambda: self._other_layer(1), self._other_layer),
                Button("State", lambda: "" if not self.level else "On" if self.level.on else "Off", self._switch_layer),
                Button("Opacity", lambda: self._percent(self.level, "opacity"), lambda: self._slide(self.level, "opacity", -4), lambda by: self._slide(self.level, "opacity", by)),
                Button("Mix", lambda: self.level.blend.capitalize() if self.level else "", lambda: self._blend(1), self._blend),
                Button("Plays", self._content_name, lambda: self._content(1), self._content),
                Button("One visual", lambda: "Choose", self._choose_visual),
                Button("Visual", lambda: "Back", lambda: self._wish("back")),
                Button("Visual", lambda: "Next", lambda: self._wish("next")),
                Button("New layer", lambda: "Add", self._new_layer),
                Button("This layer", lambda: "Sure?" if self._sure > monotonic() else "Delete", self.delete), undo, done)),
            ("Mapping", (
                Button("Projection", lambda: "Zones" if plans.on else "Whole", lambda: plans.switch(not plans.on)),
                Button("Saved", lambda: plans.name or "None", lambda: self._load(1), self._load),
                Button("Save", self._save_name, self._save),
                Button("With a camera", lambda: "Find shapes", self._find),
                undo, Button("Step", lambda: "Redo", lambda: plans.undo(False)), done)),
            ("Shapes found", (
                Button("Shape", lambda: f"{self.offer + 1} of {len(self.offers)}", lambda: self._other_offer(1), self._other_offer),
                Button("Use it", lambda: "Yes" if self.offer in self.taken else "No", lambda: self.taken.symmetric_difference_update({self.offer})),
                Button("Add", lambda: "1 zone" if len(self.taken) == 1 else f"{len(self.taken)} zones", self._take), Button("All", lambda: "Discard", self._discard))))

    # -- what is chosen ------------------------------------------------------------------------------
    @property
    def mapping(self):
        return self.studio.plans.mapping

    @property
    def zone(self):
        zones = self.mapping.zones
        return self.mapping.zone(self.number) or (zones[0] if zones else None)

    @property
    def level(self):
        layers = self.mapping.layers
        return self.mapping.layer(self.layer) or (layers[-1] if layers else None)

    @property
    def buttons(self):
        return self.pages[self.page][1]

    @property
    def place(self):
        return min(120, (W - 18) / len(self.buttons))

    def _at(self, number):
        return W / 2 + (number - (len(self.buttons) - 1) / 2) * self.place

    @staticmethod
    def _percent(thing, name):
        return f"{getattr(thing, name) * 100:.0f} %" if thing else ""

    def _corner_name(self):
        zone = self.zone
        return "" if zone is None else "All" if self.corner is None else f"{self.corner + 1} of {len(zone.points)}"

    def _shown_names(self):
        zone, layers = self.zone, self.mapping.layers
        if zone is None or not zone.layers:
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
        self.studio.plans.change(mapping, gesture)
        return True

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
            self.number, self.corner = zones[(zones.index(self.zone) + by) % len(zones)].id, None

    def _other_corner(self, by):
        if self.zone:
            count = len(self.zone.points) + 1       # one more for all of them together
            at = (0 if self.corner is None else self.corner + 1) + by
            self.corner = None if at % count == 0 else at % count - 1

    def _reshape(self, by):
        zone = self.zone
        if zone is None:
            return
        shape, points = SHAPES[(SHAPES.index(zone.shape) + by) % len(SHAPES)], zone.points
        if shape != "polygon" and (len(points) != 4 or not shapes.convex(points)):
            (left, top), (right, bottom) = np.min(points, 0).tolist(), np.max(points, 0).tolist()
            points = shapes.rectangle(left, top, right, bottom)
        self.corner = None
        self._set_zone(shape=shape, points=points, frame=None)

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

    def _wish(self, what):
        if self.level:
            self.studio.layer_wishes.append((self.level.id, what))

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
        zones = self.mapping.zones
        if len(zones) >= MOST_ZONES:
            self.studio.set_toast(f"There is room for {MOST_ZONES} zones", "bad")
            return
        number, shape = fresh_id("z", {zone.id for zone in zones}), self.zone.shape if self.zone else "rectangle"
        shown = self.zone.layers if self.zone else tuple(layer.id for layer in self.mapping.layers[:1])
        self._put(replace(self.mapping, zones=(*zones, Zone(number, f"Zone {number[1:]}", shape, shapes.rectangle(0.35, 0.3, 0.65, 0.6), layers=shown))))
        self.number, self.corner, self.page = number, None, 0

    def delete(self):
        """Delete the zone or the layer of this page. It has to be asked for twice."""
        thing = self.level if self.page == 1 else self.zone
        if thing is None or self.page > 1:
            return
        if self._sure < monotonic():
            self._sure = monotonic() + 3
            return
        self._sure, self.corner = 0.0, None
        if self.page == 0:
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
            self.taken, self.offer, self.page, self.focus = set(range(len(self.offers))), 0, 3, 0
        else:
            self.studio.set_toast(looking.problem or "No shapes found", "bad", 6.0)

    def _other_offer(self, by):
        self.offer = (self.offer + by) % len(self.offers)

    def _take(self):
        """Make zones of the shapes that somebody wants."""
        zones = list(self.mapping.zones)
        shown = tuple(layer.id for layer in self.mapping.layers[:1])
        if len(zones) == 1 and zones[0].points == shapes.UNIT:
            zones = []      # it would cover the new ones
        for place in sorted(self.taken)[:MOST_ZONES - len(zones)]:
            number = fresh_id("z", {zone.id for zone in zones})
            zones.append(replace(self.offers[place], id=number, name=f"{SHAPE_NAMES[self.offers[place].shape]} {number[1:]}", layers=shown))
        self._put(replace(self.mapping, zones=tuple(zones)))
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
                middle, size = shapes.pixels(zone.points).mean(0), math.exp(grow)
                cos, sin = math.cos(math.radians(turn)) * size, math.sin(math.radians(turn)) * size
                places = (places - middle) @ np.array(((cos, sin), (-sin, cos))) + middle
            return places

        points = moved(zone.points)
        points[slice(None) if corner is None else corner] += (x, y)
        points = points / shapes.STAGE
        good = shapes.convex(points) if zone.shape != "polygon" else not shapes.crossing(points) and abs(shapes.area(points)) > 1e-4
        if not good or points.min() < -FAR or points.max() > 1 + FAR:
            return
        frame = zone.frame
        if frame and corner is None:
            frame = tuple(map(tuple, ((moved(frame) + (x, y)) / shapes.STAGE).tolist()))
        self._set_zone(self._stroke(), points=tuple(map(tuple, points.tolist())), frame=frame)

    def steer(self, dt, drags):
        """Sticks, keys and the mouse move the zone."""
        self._look()
        inputs = self.desk.inputs
        if self.page == 3:
            return
        x, y = inputs.held("a", "d"), inputs.held("w", "s")
        turn, grow = inputs.held("q", "e"), inputs.held("-", "+")
        # Keys begin slowly, so that a short press is a small step.
        self._keys = self._keys + dt if x or y or turn or grow else 0.0
        fast = min(1.0, SLOW + max(0.0, self._keys - SOON))
        x, y, turn, grow = (value * fast for value in (x, y, turn, grow))
        x, y = x + inputs.stick(pygame.CONTROLLER_AXIS_LEFTX), y + inputs.stick(pygame.CONTROLLER_AXIS_LEFTY)
        turn, grow = turn + inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX), grow - inputs.stick(pygame.CONTROLLER_AXIS_RIGHTY)
        dragged = np.sum([drag[2:] for drag in drags], 0) if drags and self.held else (0.0, 0.0)
        self._move(x * SPEED * dt + float(dragged[0]), y * SPEED * dt + float(dragged[1]), turn * SPIN * dt, grow * GROW * dt)

    # -- pressing ------------------------------------------------------------------------------------------------
    def press(self, what):
        button = self.buttons[min(self.focus, len(self.buttons) - 1)]
        if what in ("left", "right"):
            self.focus = (self.focus + (1 if what == "right" else -1)) % len(self.buttons)
        elif what == "ok":
            button.press()
        elif what in ("up", "down"):
            if button.change:
                button.change(1 if what == "up" else -1)
        elif self.page == 3:
            return
        elif what in ("page on", "page back"):
            self.page, self.focus = (self.page + (1 if what == "page on" else -1)) % 3, 0
        elif what == "corner":
            self._other_corner(1)
        elif what == "zone":
            self._other_zone(1)
        elif what in ("undo", "redo"):
            self.studio.plans.undo(what == "undo")
        elif what in ("new", "delete"):
            getattr(self, what)()

    def under(self, x, y):
        """The number of the button at a place, or None."""
        at = round((x - self._at(0)) / self.place)
        return at if abs(y - self.top - ROW) < 46 and 0 <= at < len(self.buttons) else None

    def touch(self, x, y):
        """A click: a button, a page, a handle, or a zone."""
        self.held = False
        under = self.under(x, y)
        if under is not None:
            self.focus = under
            self.press("ok")
        elif 0 <= y - self.top <= STRIP:
            tab = int((x - 14) // 130)
            if self.page < 3 and 0 <= tab < 3 and y < self.top + 40:
                self.page, self.focus = tab, 0
        elif self.page == 3:
            hit = [place for place, zone in enumerate(self.offers) if inside(outline(zone), x, y)]
            if hit:
                self.offer = hit[-1]
                self.taken.symmetric_difference_update({self.offer})
        else:
            self._grab(x, y)

    def _grab(self, x, y):
        zone = self.zone
        if zone is not None:
            far = np.hypot(*(shapes.pixels(zone.points) - (x, y)).T)
            if far.min() < REACH:
                self.corner, self.held = int(far.argmin()), True
                return
        hit = [zone.id for zone in self.mapping.zones if inside(outline(zone), x, y)]
        self.corner = None
        if hit:
            # Of several zones the chosen one stays. A double click cannot be told from a drag that begins.
            self.number, self.held = self.zone.id if self.zone.id in hit else hit[-1], True

    # -- drawing ---------------------------------------------------------------------------------------------------
    def line(self, points, color, alpha=1.0, width=3):
        """A closed line that can be seen on every picture."""
        gfx = self.gfx
        left, top, right, bottom = gfx.white.uv
        for wide, tint in ((width + 4, BLACK), (width, color)):
            quads = lines(np.asarray(points, np.float64), wide)
            quads[:, :, 2:] = (left + right) / 2, (top + bottom) / 2
            gfx.ren.patches(gfx.white, 0, 0, quads, tint, alpha * (0.6 if tint is BLACK else 1.0))

    def _color(self, zone):
        layers = self.mapping.layers
        number = next((layer.id for layer in reversed(layers) if layer.id in zone.layers), None)
        digits = "".join(letter for letter in number or "" if letter.isdecimal())
        return COLORS[(int(digits or 1) + 11) % len(COLORS)] if number else SOFT

    def mark(self, number, corner, alpha=1.0):
        """Show which zone somebody means who works on the page."""
        zone = self.mapping.zone(number)
        if zone is not None:
            self.line(outline(zone), AMBER, alpha, 5)
            if corner is not None and corner < len(zone.points):
                self._handle(*shapes.pixels(zone.points)[corner], AMBER, alpha, 30)

    def _handle(self, x, y, color, alpha, size=22):
        self.gfx.draw(self.gfx.disc, x, y, size + 8, color=BLACK, alpha=0.8 * alpha)
        self.gfx.draw(self.gfx.disc, x, y, size, color=color, alpha=alpha)

    def draw(self, alpha):
        offered = (tuple(self.offers), frozenset(self.taken), self.offer) if self.page == 3 else None
        self.gfx.keep("zones", (alpha, self.mapping, self.zone, self.corner, offered), lambda: self._draw_zones(alpha))
        self._dodge()
        report, pads = self.studio.stage_report, self.desk.inputs
        load = f"Load {report['load'] * 100:.0f} %" if report else ""
        buttons = [(button.caption, button.value()) for button in self.buttons]
        shown = alpha, self.top, self.page, self.focus, load, bool(report and report["crowded"]), bool(pads.pads), pads.playstation, buttons
        self.gfx.keep("strip", shown, lambda: self._draw_strip(*shown))

    def _draw_zones(self, alpha):
        chosen = self.zone
        if self.page == 3:
            for place, zone in enumerate(self.offers):
                self.line(outline(zone), AMBER if place in self.taken else SOFT, alpha, 6 if place == self.offer else 3)
        else:
            for zone in self.mapping.zones:
                if zone is not chosen:
                    self.line(outline(zone), self._color(zone), alpha * (0.9 if zone.on else 0.4), 2)
            if chosen is not None:
                self.line(outline(chosen), self._color(chosen), alpha, 5)
                for place, (x, y) in enumerate(shapes.pixels(chosen.points)):
                    near = place == self.corner
                    self._handle(min(W - 8, max(8, x)), min(H - 8, max(8, y)), AMBER if near else WHITE, alpha, 30 if near else 20)

    def _dodge(self):
        """Put the strip where it does not cover what somebody works on."""
        zone = self.offers[self.offer] if self.page == 3 else self.zone
        if zone is None or self.held:
            return
        heights = shapes.pixels(zone.points)[:, 1]
        y = heights[self.corner] if self.page != 3 and self.corner is not None and self.corner < len(heights) else (heights.min() + heights.max()) / 2
        if y > H - STRIP - 60:
            self.top = 0
        elif y < STRIP + 60 or self.top == 0 and y < H / 2 - 40:
            self.top = H - STRIP

    def _draw_strip(self, alpha, top, page, focus, load, crowded, pads, playstation, buttons):
        gfx = self.gfx
        gfx.rect(0, top, W, STRIP, PANEL, 0.95 * alpha)
        if page == 3:
            gfx.text("Choose the shapes that you want to use", 22, top + 22, 26, WHITE, align=0.0, alpha=alpha)
        else:
            for number, (title, _) in enumerate(self.pages[:3]):
                gfx.text(title, 79 + number * 130, top + 22, 26, AMBER if number == page else SOFT, alpha=alpha)
            left, right = ("L1", "R1") if playstation else ("LB", "RB")
            hint = f"Left stick moves, right stick turns and scales. {left} {right}: other page" if pads else "W A S D moves, Q E turns, + - scales. C: next corner. Tab: other page"
            gfx.text(hint, W / 2 + 120, top + 22, 20, SOFT, alpha=alpha, fit=620)
            gfx.text(load, W - 22, top + 22, 24, AMBER if crowded else WHITE, align=1.0, alpha=alpha)
        for number, (caption, value) in enumerate(buttons):
            x, here = self._at(number), number == focus
            gfx.plate(x, top + ROW + 4, self.place - 6, 76, AMBER if here else KEY, alpha, 6)
            gfx.text(caption, x, top + ROW - 14, 18, BLACK if here else SOFT, alpha=alpha, fit=self.place - 16)
            gfx.text(value, x, top + ROW + 14, 25, BLACK if here else WHITE, alpha=alpha, fit=self.place - 16)
