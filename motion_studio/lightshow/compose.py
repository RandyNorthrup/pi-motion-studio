"""Puts pictures on the zones of a mapping.

The outline of a zone is painted once into an image of its own, with smooth or
soft edges. After that a zone costs one rectangle that looks up two images, no
matter how many corners it has.
"""

import numpy as np

from ..engine.gl import RGBA
from ..engine.render import SCREEN_H, SCREEN_W, Texture
from .shapes import WHOLE, box, perspective, pixels, proportion, rectangle

EDGES = 4, 8, 16, 32            # sizes of the shader for outlines, which has to know the number of corners

_SOFT = """
  float cover = u_soft > 1.0 ? smoothstep(0.0, 1.0, clamp(-far / u_soft, 0.0, 1.0)) : clamp(0.5 - far, 0.0, 1.0);
  gl_FragColor = vec4(u_outside > 0.5 ? 1.0 - cover : cover);
}
"""
# How far a place is from the outline. Inside it is below zero.
_POLYGON = """
precision highp float; varying vec2 uv; uniform vec4 u_box; uniform float u_soft; uniform float u_outside; uniform vec4 u_side[SIDES];
void main() {
  vec2 p = mix(u_box.xy, u_box.zw, uv); float near = 1.0e9; float sign = 1.0;
  for (int i = 0; i < SIDES; i++) {
    vec2 a = u_side[i].xy; vec2 b = u_side[i].zw; vec2 e = b - a; vec2 w = p - a;
    vec2 r = w - e * clamp(dot(w, e) / max(dot(e, e), 1.0e-6), 0.0, 1.0);
    near = min(near, dot(r, r));
    bvec3 c = bvec3(p.y >= a.y, p.y < b.y, e.x * w.y > e.y * w.x);
    if (all(c) || all(not(c))) sign = -sign;
  }
  float far = sign * sqrt(near);
""" + _SOFT
_ELLIPSE = """
precision highp float; varying vec2 uv; uniform vec4 u_box; uniform float u_soft; uniform float u_outside;
uniform vec3 u_x; uniform vec3 u_y; uniform vec3 u_1;
float out_of(vec2 p) { vec3 q = u_x * p.x + u_y * p.y + u_1; return length(q.xy / q.z - 0.5) * 2.0 - 1.0; }
void main() {
  vec2 p = mix(u_box.xy, u_box.zw, uv); float o = out_of(p);
  float far = o / max(length(vec2(out_of(p + vec2(1.0, 0.0)) - o, out_of(p + vec2(0.0, 1.0)) - o)), 1.0e-6);
""" + _SOFT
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
void main() {
  float a = u_much;
#ifdef MASK
  a *= texture2D(t1, uv).a;
#endif
#ifdef EDGE
  vec2 q = abs(spot.xy / spot.z - 0.5); a *= step(max(q.x, q.y), 0.5);
#endif
  gl_FragColor = light * a;
}
"""


def _turned(turn, flip):
    """The matrix that turns the unit square by quarters, clockwise, and mirrors it."""
    matrix = np.array(((-1.0, 0, 1), (0, 1, 0), (0, 0, 1))) if flip else np.eye(3)
    for _ in range(turn % 4):
        matrix = matrix @ np.array(((0.0, 1, 0), (-1, 0, 1), (0, 0, 1)))
    return matrix


def _middle(wide, high):
    """The matrix that shows only the middle of the unit square."""
    return np.array(((wide, 0, (1 - wide) / 2), (0, high, (1 - high) / 2), (0, 0, 1)))


class Place:
    """A zone on the display, ready to be drawn. It is made again when the zone changes."""

    def __init__(self, zone):
        self.zone = zone
        self.points = pixels(zone.points)
        corners = self.points if zone.shape != "polygon" else pixels(zone.frame) if zone.frame else pixels(rectangle(*self._around(zone.points)))
        self.corners, self.proportion = corners, proportion(corners)
        self.from_stage = np.linalg.inv(perspective(corners))
        left, top, right, bottom = box(self.points, 1)
        self.box = WHOLE if zone.outside else (left, top, right, bottom)
        self.soft = zone.soft * min(right - left, bottom - top) / 2
        plain = zone.shape == "rectangle" and not zone.soft and not zone.outside and self._upright(corners)
        self.mask = None
        if plain:
            self.box = tuple(float(round(value)) for value in (*corners[0], *corners[2]))
        self.masked = not plain
        self._warps = {}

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


class Compositor:
    def __init__(self, ren):
        self.ren, self._places = ren, {}

    def place(self, zone):
        """The place of a zone, from the last time if it has not changed."""
        place = self._places.get(zone.id)
        if place is None or place.zone is not zone and place.zone != zone:
            place = self._places[zone.id] = Place(zone)
        return place

    def forget(self, zones):
        """Drop the places of all zones but these."""
        kept = {zone.id for zone in zones}
        self._places = {key: place for key, place in self._places.items() if key in kept}

    def outline(self, place):
        """Paint the mask of a place. Call it before anything is drawn on the display."""
        if not place.masked or place.mask is not None or not place.visible:
            return
        ren, zone = self.ren, place.zone
        left, top, right, bottom = place.box
        place.mask = ren.target(int(right - left), int(bottom - top))
        common = {"u_box": place.box, "u_soft": place.soft, "u_outside": float(zone.outside)}
        ren.draw_to(place.mask)
        if zone.shape == "ellipse":
            columns = {name: tuple(map(float, column)) for name, column in zip(("u_x", "u_y", "u_1"), place.from_stage.T, strict=True)}
            ren.fullscreen(ren.shader(_ELLIPSE), **common, **columns)
        else:
            sides = np.c_[place.points, np.roll(place.points, -1, 0)].astype(np.float32)
            most = next(count for count in EDGES if count >= len(sides))
            # Sides without a length change nothing.
            sides = np.concatenate((sides, np.repeat(np.tile(sides[:1, :2], 2), most - len(sides), 0))).astype(np.float32)
            ren.fullscreen(ren.shader(_POLYGON.replace("SIDES", str(most))), **common, u_side=sides)
        ren.draw_to(None)

    def draw(self, place, picture, much=1.0, blend="normal"):
        """Draw a picture, or a color of three numbers up to 255, on a place."""
        if not place.visible or much <= 0:
            return
        color = picture if isinstance(picture, tuple) else None
        clear = isinstance(picture, Texture) and picture.fmt == RGBA  # a picture may have holes, and a visual has none
        edge = color is None and place.zone.fit == "contain"
        parts = "".join(f"#define {name}\n" for name, wanted in (("COLOR", color is not None), ("CLEAR", clear), ("MASK", place.masked), ("EDGE", edge)) if wanted)
        shader = self.ren.patch_shader(parts + _PLACE)
        if color is not None:
            textures, values, warp = [None], {"u_color": tuple(c / 255 for c in color)}, np.eye(3)
        else:
            image = getattr(picture, "tex", picture)
            textures, values, warp = [picture], {}, place.warp(round(image.width / image.height, 4))
        if place.masked:
            textures.append(place.mask)
        self.ren.patch(shader, place.box, warp, *textures, blend=blend, u_much=min(1.0, much), **values)

