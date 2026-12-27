"""Puts pictures on the zones of a mapping.

The outline of a zone is painted once into an image of its own, see ``masks``.
After that a zone costs one rectangle that looks up two images, no matter how
many corners it has. A zone that travels takes its image along.
"""

from functools import cached_property, lru_cache
import math

import numpy as np

from ..engine.gl import RGBA
from ..engine.render import SCREEN_H, SCREEN_W, Texture, columns_of
from . import forms, masks
from .paths import RESTS
from .shapes import WHOLE, box, inverse, perspective, pixels, proportion, rectangle

STILL = 3e-5            # of the stage. Corners that keep their distance as exactly as that have moved together
STRETCH = 2.0           # how much larger or smaller an image may be shown while somebody sizes its shape

_PLACE = """
precision highp float; varying vec2 uv; varying vec3 spot; uniform float u_much;
#ifdef COLOR
uniform vec3 u_color;
#define light vec4(u_color, 1.0)
#elif defined(CLEAR)
uniform sampler2D t0;
#define light texture2D(t0, spot.xy / spot.z)
#else
uniform sampler2D t0;
#define light vec4(texture2D(t0, spot.xy / spot.z).rgb, 1.0)
#endif
#ifdef MASK
uniform sampler2D t1;
#endif
#ifdef MOVED
uniform vec3 u_across; uniform vec3 u_down;
#define there vec2(dot(u_across, vec3(uv, 1.0)), dot(u_down, vec3(uv, 1.0)))
#else
#define there uv
#endif
void main() {
  float a = u_much;
#ifdef AROUND
  a *= 1.0 - texture2D(t1, there).a;
#elif defined(MASK)
  a *= texture2D(t1, there).a;
#endif
#ifdef EDGE
  vec2 q = abs(spot.xy / spot.z - 0.5); a *= step(max(q.x, q.y), 0.5);
#endif
#ifdef DARKEN
  gl_FragColor = 1.0 - a * (1.0 - light);
#else
  gl_FragColor = light * a;
#endif
}
"""


_UNIT = columns_of(np.eye(3))


@lru_cache(maxsize=300)
def _shader(colored, clear, masked, edge, darken, moved, around):
    """The shader for a picture or a color on a place."""
    wanted = ("COLOR", colored), ("CLEAR", clear), ("MASK", masked), ("EDGE", edge), ("DARKEN", darken), ("MOVED", moved), ("AROUND", around)
    return "".join(f"#define {name}\n" for name, there in wanted if there) + _PLACE


def _turned(turn, flip):
    """The matrix that turns the unit square by quarters, clockwise, and mirrors it."""
    matrix = np.array(((-1.0, 0, 1), (0, 1, 0), (0, 0, 1))) if flip else np.eye(3)
    for _ in range(turn % 4):
        matrix = matrix @ np.array(((0.0, 1, 0), (-1, 0, 1), (0, 0, 1)))
    return matrix


def _then(first, second):
    """Two ways as one. A way is (a, b, x, y): a place (p, q) goes to (a p - b q + x, b p + a q + y), so it may turn and size what moves along."""
    a, b, x, y = first
    cos, sin, right, down = second
    return cos * a - sin * b, sin * a + cos * b, cos * x - sin * y + right, sin * x + cos * y + down


def _way(old, new):
    """The way that leads from corners to others, or None if the shape is another one now."""
    from_x, from_y = (old - old.mean(0)).T
    to_x, to_y = (new - new.mean(0)).T
    size = float((from_x ** 2 + from_y ** 2).sum()) or 1.0
    a, b = float((from_x * to_x + from_y * to_y).sum()) / size, float((from_x * to_y - from_y * to_x).sum()) / size
    if not 1 / STRETCH <= math.hypot(a, b) <= STRETCH or max(np.abs(a * from_x - b * from_y - to_x).max(), np.abs(b * from_x + a * from_y - to_y).max()) > STILL * SCREEN_W:
        return None
    (x, y), (right, down) = old.mean(0).tolist(), new.mean(0).tolist()
    return a, b, right - a * x + b * y, down - b * x - a * y


def _moved(box, way, around):
    """What a zone covers that is not where its image was made: (the rectangle to draw, two rows that lead from there into the image of its outline).

    With ``around`` that is the whole display.
    """
    left, top, right, bottom = box
    cos, sin, x, y = way
    if around:
        area = WHOLE
    else:
        across = [cos * a - sin * b + x for a in (left, right) for b in (top, bottom)]
        down = [sin * a + cos * b + y for a in (left, right) for b in (top, bottom)]
        area = (max(0.0, math.floor(min(across))), max(0.0, math.floor(min(down))), min(WHOLE[2], math.ceil(max(across))), min(WHOLE[3], math.ceil(max(down))))
    wide, high, from_x, from_y = right - left, bottom - top, area[0] - x, area[1] - y
    size_x, size_y = area[2] - area[0], area[3] - area[1]
    size = cos * cos + sin * sin
    cos, sin = cos / size, sin / size       # the way back
    return area, ((cos * size_x / wide, sin * size_y / wide, (cos * from_x + sin * from_y - left) / wide),
                  (-sin * size_x / high, cos * size_y / high, (cos * from_y - sin * from_x - top) / high))


def _within(box):
    """Whether a rectangle lies on the display as a whole."""
    left, top, right, bottom = box
    return left > 0 and top > 0 and right < WHOLE[2] and bottom < WHOLE[3]


def _middle(wide, high):
    """The matrix that shows only the middle of the unit square."""
    return np.array(((wide, 0, (1 - wide) / 2), (0, high, (1 - high) / 2), (0, 0, 1)))


class Place:
    """The geometry of a zone on the display, and the image of its outline.

    The image of a zone that travels has all of the outline, also what is outside of the display
    now, and a rim that is empty in every size. What lies beyond the image looks like that rim.

    A shape that somebody moves, turns or sizes takes its image along (``lent``), because a new one for each step costs more
    than the whole zone. It then lies between the points of the display, so it gets one of its ``own`` as soon as it rests.
    ``box`` and ``first`` are where the image and the corners were made, and ``way`` leads from there to where they are now.
    """

    RIM = 12

    def __init__(self, zone, before=None):
        self.zone, self.facts, self.made = zone, self._facts(zone), 0
        self.lent, self.own, self._warps, self._columns = False, None, {}, {}
        self.points = self.first = points = pixels(zone.points)
        self.way = None
        if before is not None and self._take_along(before):
            return
        left, top, right, bottom = box(points, 1)
        self.box = WHOLE if zone.outside else (left, top, right, bottom)
        self.masked, self.mask = True, None
        size = min(right - left, bottom - top)
        if zone.travels:
            self.box, size = (*np.floor(points.min(0) - self.RIM).tolist(), *np.ceil(points.max(0) + self.RIM).tolist()), float(np.ptp(points, 0).min())
        if not zone.travels and zone.shape == "rectangle" and not zone.soft and not zone.outside and self._upright(points):
            self.masked, self.box = False, tuple(float(round(value)) for value in (*points[0], *points[2]))
        elif self.visible:
            outline = masks.ellipse(points) if zone.shape == "ellipse" else forms.placed(zone) if zone.shape in ("figure", "text") else points
            self.mask = masks.Mask(outline, self.box, zone.soft * size / 2, zone.outside and not zone.travels)

    def _take_along(self, before):
        """Go on with the image of an earlier place, if the outline is still the same or has only moved, or was turned and sized as a whole."""
        old, new = before.zone.points, self.zone.points
        if before.mask is None or before.facts[0] != self.facts[0] or len(old) != len(new):
            return False
        x, y = new[0][0] - old[0][0], new[0][1] - old[0][1]
        if before.way or any(abs(b[0] - a[0] - x) > STILL or abs(b[1] - a[1] - y) > STILL for a, b in zip(old, new, strict=True)):
            way = _way(before.first, self.points) if self.zone.travels or not self.zone.outside and _within(before.box) else None
            if way is None:
                return False
            self.masked, self.mask, self.box, self.first, self.way, self.lent = True, before.mask, before.box, before.first, way, True
            return True
        left, top, right, bottom = before.box
        moved = left + x * SCREEN_W, top + y * SCREEN_H, right + x * SCREEN_W, bottom + y * SCREEN_H
        if x or y:
            # What was outside of the display is only in the image of a zone that travels.
            if not self.zone.travels and (self.zone.outside or not (_within(before.box) and _within(moved))):
                return False
            self.lent = True
        self.masked, self.mask, self.box, self.lent = True, before.mask, moved, self.lent or before.lent
        return True

    @staticmethod
    def _facts(zone):
        """What this depends on beside its corners: first the outline, then how the picture lies in it."""
        return (zone.shape, zone.soft, zone.outside, zone.figure, zone.text, zone.travels), (zone.frame, zone.fit, zone.turn, zone.flip)

    def holds(self, zone):
        """Whether this is right for a zone. Then it takes over the rest of it, such as a fader."""
        if self.zone is not zone:
            if self.zone.points != zone.points or self.facts != self._facts(zone):
                return False
            self.zone = zone
        return True

    @cached_property
    def corners(self):
        """Where the corners of the picture are."""
        zone = self.zone
        return self.points if zone.shape != "polygon" else pixels(zone.frame) if zone.frame else pixels(rectangle(*self._around(zone.points)))

    @cached_property
    def proportion(self):
        return proportion(self.corners)

    @cached_property
    def from_stage(self):
        return inverse(perspective(self.corners))

    @staticmethod
    def _around(points):
        low, high = np.min(points, 0), np.max(points, 0)
        return *low, *np.maximum(high, low + 1e-3)

    @staticmethod
    def _upright(corners):
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
        return max(abs(x0 - x3), abs(x1 - x2), abs(y0 - y1), abs(y2 - y3)) < 0.5 and x1 > x0 and y2 > y1

    @property
    def visible(self):
        return self.box[2] - self.box[0] >= 1 and self.box[3] - self.box[1] >= 1

    def warp(self, shape):
        """From places on the display to places in a picture that is ``shape`` times as wide as high."""
        if shape not in self._warps:
            zone = self.zone
            if zone.fit == "window":
                to_unit, seen = np.diag((1 / SCREEN_W, 1 / SCREEN_H, 1.0)), SCREEN_W / SCREEN_H
            else:
                to_unit, seen = _turned(zone.turn, zone.flip) @ self.from_stage, 1 / self.proportion if zone.turn % 2 else self.proportion
            fit = max if zone.fit == "contain" else min
            crop = np.eye(3) if zone.fit == "stretch" else _middle(fit(1.0, seen / shape), fit(1.0, shape / seen))
            self._warps[shape] = crop @ to_unit
        return self._warps[shape]


    def columns(self, shape):
        """The same for the shader."""
        if shape not in self._columns:
            self._columns[shape] = columns_of(self.warp(shape))
        return self._columns[shape]


class Compositor:
    NEW = 2     # geometries that are made in one frame. Each takes a Raspberry Pi 3 some milliseconds.

    def __init__(self, ren):
        self.ren, self._places, self._frame = ren, {}, 0

    def places(self, zones):
        """[(zone, place)] for all zones that can be drawn, with their masks. Call it before anything is drawn on the display.

        If many zones change at once, this takes some frames. Until then a zone stays where it was, or is not there yet.
        """
        self._frame += 1
        places = self._places
        changed = [zone for zone in zones if zone.id not in places or not places[zone.id].holds(zone)]
        changed.sort(key=lambda zone: places[zone.id].made if zone.id in places else 0)    # who waits longest comes first
        for zone in changed[:self.NEW]:
            places[zone.id] = Place(zone, places.get(zone.id))
            places[zone.id].made = self._frame
        if not changed:
            self._settle(zones)
        ready = [(zone, places[zone.id]) for zone in zones if zone.id in places]
        masks.paint(self.ren, [mask for _, place in ready for mask in (place.mask, place.own and place.own.mask) if mask is not None])
        return ready

    def _settle(self, zones):
        """Make an image of its own for one shape that was moved and rests now. The other one is shown until it is done."""
        places = self._places
        zone = next((zone for zone in zones if places[zone.id].lent and self._frame - places[zone.id].made > masks.REST), None)
        if zone is None:
            return
        place = places[zone.id]
        if place.own is None or not place.own.holds(zone):
            place.own = Place(zone)
        elif place.own.mask is None or place.own.mask.done:
            places[zone.id] = place.own

    def forget(self, zones):
        """Drop the places of all zones but these."""
        kept = {zone.id for zone in zones}
        self._places = {key: place for key, place in self._places.items() if key in kept}

    def draw(self, place, picture, much=1.0, blend="normal", shift=RESTS):
        """Draw a picture, or a color of three numbers up to 255, on a place. ``shift`` tells where a zone that travels is now."""
        if not place.visible or much <= 0:
            return
        area, values, travels = place.box, {}, place.zone.travels
        if travels or place.way:
            area, (values["u_across"], values["u_down"]) = _moved(place.box, _then(place.way, shift) if place.way else shift, place.zone.outside)
            if area[2] - area[0] < 1 or area[3] - area[1] < 1:
                return      # it is not on the stage now
        color = picture if isinstance(picture, tuple) else None
        clear = isinstance(picture, Texture) and picture.fmt == RGBA or getattr(getattr(picture, "tex", None), "clear", False)  # a picture may have holes, and a visual has none
        blend = self.ren.blend(blend)
        edge = color is None and place.zone.fit == "contain"
        shader = self.ren.patch_shader(_shader(color is not None, clear, place.masked, edge, blend == "darken", bool(travels or place.way), travels and place.zone.outside))
        if color is not None:
            textures, warp = [None], _UNIT
            values["u_color"] = tuple(c / 255 for c in color)
        else:
            image = getattr(picture, "tex", picture)
            shape = round(image.width / image.height, 4)
            textures, warp = [picture], place.columns(shape)
            if travels and place.zone.fit != "window":     # the picture goes along
                cos, sin, x, y = shift
                warp = place.warp(shape) @ np.array(((cos, sin, -cos * x - sin * y), (-sin, cos, sin * x - cos * y), (0, 0, 1)))
        if place.masked:
            textures.append(place.mask.image)
        self.ren.patch(shader, area, warp, *textures, blend=blend, u_much=min(1.0, much), **values)

