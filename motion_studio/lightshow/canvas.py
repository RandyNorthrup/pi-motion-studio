"""Draws what the engine computes.

MilkDrop never clears its picture. Every frame bends the last one a little, fades
it, and draws waves and shapes on top. What people see is a copy of it with more
contrast and, if the preset wants that, an echo of itself.

Many presets bring shaders of their own, one for each of these two steps. They
may also ask for blurred copies of the last picture, for noise, and for images.

Every visual has a ``Canvas`` of its own, so that two of them can live side by side
while a ``Melt`` leads from one to the other.
"""

from functools import cache
from itertools import product
import math

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W, Texture
from .shaders import BLURS, NOISE, TURNS, VOLUMES, K

SIZE = (1024, 576)           # of the picture that is bent again and again
MOST_QUADS = 14000
MOST_AREA = 10.0             # pictures that the shapes of one frame may cover; the graphics chip fills no more in time

_COMMON = """
precision highp float; varying vec2 uv; uniform sampler2D t0;
#ifdef WRAP
#define at(p) (p)
#else
#define at(p) clamp(p, 0.0, 1.0)
#endif
"""
# The colors have 8 bits. Without the small step down, faint trails would never fade away.
BEND = _COMMON + """
uniform vec2 u_fade;
void main() { gl_FragColor = vec4(texture2D(t0, at(uv)).rgb * u_fade.x - u_fade.y, 1.0); }
"""
# See ``place`` in engine.c for the meaning of uv.
INK = """
precision highp float; varying vec2 uv; varying vec4 rgba;
void main() {
  float a = rgba.a * clamp(abs(uv.x) + 0.5 - abs(uv.y), 0.0, 1.0);
  gl_FragColor = vec4(rgba.rgb * a, uv.x > 0.0 ? a : 0.0);
}
"""
IMAGE = _COMMON + """
varying vec4 rgba; uniform float u_solid;
void main() { gl_FragColor = vec4(texture2D(t0, at(uv)).rgb * rgba.rgb * rgba.a, rgba.a * u_solid); }
"""
# For quads of both kinds, see ``unite`` in engine.c.
MIXED = _COMMON + """
varying vec4 rgba;
void main() {
  float kind = floor(uv.x / 64.0 + 0.5); float a = rgba.a * clamp(abs(uv.x) + 0.5 - abs(uv.y), 0.0, 1.0);
  vec3 image = texture2D(t0, at(vec2(uv.x - 64.0 * kind, uv.y))).rgb;
  gl_FragColor = kind > 0.5 ? vec4(image * rgba.rgb * rgba.a, kind < 1.5 ? rgba.a : 0.0) : vec4(rgba.rgb * a, uv.x > 0.0 ? a : 0.0);
}
"""
# Every part costs time, so there is one shader for each combination.
SHOW = _COMMON + """
uniform vec2 u_gamma; uniform vec2 u_echo; uniform vec4 u_filter;
uniform vec3 u_c0; uniform vec3 u_c1; uniform vec3 u_c2; uniform vec3 u_c3;
void main() {
  vec3 c = texture2D(t0, uv).rgb * u_gamma.x;
#ifdef ECHO
  c += texture2D(t0, at((uv - 0.5) * u_echo + 0.5)).rgb * u_gamma.y;
#endif
#ifdef SHADE
  c *= mix(mix(u_c0, u_c1, uv.x), mix(u_c2, u_c3, uv.x), uv.y);
#endif
#ifdef FILTER
  c = min(c, 1.0);
  c = mix(c, c * (2.0 - c), u_filter.x);
  c = mix(c, c * c, u_filter.y);
  c = mix(c, 2.0 * c * (1.0 - c), u_filter.z);
  c = mix(c, 1.0 - c, u_filter.w);
#endif
  gl_FragColor = vec4(c, 1.0);
}
"""
# The blur of MilkDrop: first along the rows, then along the columns. Two neighbors are read at once, between them.
BLUR_ROWS = """
precision highp float; varying vec2 uv; uniform sampler2D t0; uniform vec2 u_pixel; uniform vec2 u_range;
#define pair(d) (texture2D(t0, uv + vec2(d * u_pixel.x, 0.0)).rgb + texture2D(t0, uv - vec2(d * u_pixel.x, 0.0)).rgb)
void main() {
  vec3 c = pair(0.9744) * 0.21311 + pair(2.9062) * 0.17486 + pair(4.7742) * 0.0847 + pair(6.6) * 0.02732;
  gl_FragColor = vec4(c * u_range.x + u_range.y, 1.0);
}
"""
BLUR_COLUMNS = """
precision highp float; varying vec2 uv; uniform sampler2D t0; uniform vec2 u_pixel; uniform float u_edge;
#define pair(d) (texture2D(t0, uv + vec2(0.0, d * u_pixel.y)).rgb + texture2D(t0, uv - vec2(0.0, d * u_pixel.y)).rgb)
void main() {
  vec2 side = min(uv, 1.0 - uv);
  float edge = 1.0 - u_edge + u_edge * clamp(sqrt(max(0.0, min(side.x, side.y))) * 5.0, 0.0, 1.0);
  gl_FragColor = vec4((pair(0.9014) * 0.38798 + pair(2.4878) * 0.11202) * edge, 1.0);
}
"""
FEED = """
precision highp float; varying vec2 uv; uniform sampler2D t0; uniform float u_much;
void main() { gl_FragColor = vec4(texture2D(t0, uv).rgb, 1.0) * u_much; }
"""
# uv.x is when a place takes part in a change, from 0 for the first to 1 for the last ones.
MELT = """
precision highp float; varying vec2 uv; varying vec2 spot; uniform sampler2D t0; uniform sampler2D t1; uniform vec2 u_part;
void main() {
  float part = clamp(uv.x * u_part.x + u_part.y, 0.0, 1.0);
  gl_FragColor = vec4(mix(texture2D(t0, spot).rgb, texture2D(t1, spot).rgb, part * part * (3.0 - 2.0 * part)), 1.0);
}
"""


def _variant(source, **parts):
    return "".join(f"#define {name}\n" for name, wanted in parts.items() if wanted) + source


def tints(time, amount):
    """Slowly changing colors for the four corners, which some presets ask for."""
    result = []
    for i in range(4):
        color = [0.6 + 0.3 * math.sin(time * 30 * speed + start + i * apart)
                 for speed, start, apart in ((0.0143, 3, 21), (0.0107, 1, 13), (0.0129, 6, 9))]
        most = max(color)
        result.append(tuple(1 - amount + amount * (0.5 + 0.5 * c / most) for c in color))
    return result


# -- noise ------------------------------------------------------------------------------
def _between(values, zoom, axis):
    """Keep every ``zoom``-th value along an axis and lay a smooth curve through them."""
    size = values.shape[axis]
    at = np.arange(size)
    first = at // zoom * zoom
    y0, y1, y2, y3 = (np.take(values, (first + zoom * i) % size, axis) for i in (-1, 0, 1, 2))
    t = (at % zoom / zoom).reshape([-1 if i == axis else 1 for i in range(values.ndim)])
    a = y3 - y2 - y0 + y1
    return ((a * t + y0 - y1 - a) * t + y2 - y0) * t + y1


@cache
def noise(name):
    """The pixels of a noise texture of MilkDrop. The slices of a volume lie side by side, see ``volume`` in shaders.py.

    The first time takes up to a third of a second on a Raspberry Pi, see ``prepare``.
    """
    zoom = {"noise_mq": 4, "noise_hq": 8, "noisevol_hq": 4}.get(name, 1)
    size, axes = (32, 3) if name in VOLUMES else (NOISE[name], 2)
    random = np.random.default_rng(sum(name.encode()))
    values = random.integers(0, 256, (size,) * axes + (4,)) if zoom == 1 else random.integers(108, 324, (size,) * axes + (4,)) % 256
    for axis in range(axes if zoom > 1 else 0):
        values = _between(values, zoom, axis)
    pixels = np.clip(values, 0, 255).astype(np.uint8)
    if axes == 2:
        return pixels
    tiles = np.pad(pixels, ((0, 0), (1, 1), (1, 1), (0, 0)), "wrap")
    return tiles.reshape(4, 8, 34, 34, 4).swapaxes(1, 2).reshape(136, 272, 4)


# -- shaders of presets -------------------------------------------------------------------
def rotations(rng):
    """How the rotations that a preset may use begin, how fast they turn, and where they move to: (24, 3, 3)."""
    speed = 0.9 * (np.arange(24) // 4 * 4 / 8) ** 3.2
    return np.stack((rng.random((24, 3)) * 6.28, (rng.random((24, 3)) * 2 - 1) * speed[:, None], rng.random((24, 3)) * 2 - 1), 1)


def turned(rotation, time):
    """One of them as a 4 x 4 matrix. A row of HLSL is a column of GLSL, so it can be sent as it is."""
    angles = rotation[0] + rotation[1] * time
    (cx, cy, cz), (sx, sy, sz) = np.cos(angles), np.sin(angles)
    around_x = np.array([[1, 0, 0], [0, cx, sx], [0, -sx, cx], rotation[2]])
    around_z, around_y = np.array([[cz, sz, 0], [-sz, cz, 0], [0, 0, 1]]), np.array([[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]])
    return np.pad(around_x @ around_z @ around_y, ((0, 0), (0, 1))).astype(np.float32)


def blur_ranges(blur):
    """Which brightness fills the range of each blurred copy: [(low, high), ...], never too close to each other."""
    ranges = []
    for low, high in zip(blur[0:6:2], blur[1:6:2], strict=True):
        if ranges:
            low, high = max(ranges[-1][0], low), min(ranges[-1][1], high)
        if not high - low >= 0.1:
            middle = (low + high) / 2 if math.isfinite(low + high) else 0.5
            low, high = middle - 0.05, middle + 0.05
        ranges.append((low, high))
    return ranges


def prepare(picture):
    """Compute what the shaders of a preset need. This may happen in another thread, before there are any ``Effects``."""
    for shader in picture.warp, picture.comp:
        for name in shader.textures if shader else ():
            if name in NOISE or name in VOLUMES:
                noise(name)


class Effects:
    """The shaders of one preset. ``finish`` does the slow part, a step with each call.

    ``stock`` is a dictionary that all of them share. It keeps the noise textures.
    """

    def __init__(self, ren, picture, stock):
        self.ren, self.stock = ren, stock
        self.wanted = [(name, shader) for name, shader in (("warp", picture.warp), ("comp", picture.comp)) if shader is not None]
        self.images = dict(picture.images)
        self.warp = self.comp = None        # (compiled, translated)
        self.textures = {}
        names = {name for _, shader in self.wanted for name in shader.textures}
        self.blurs = max((BLURS.index(name) + 1 for name in names if name in BLURS), default=0)
        self.noises = [name for name in names if name in NOISE or name in VOLUMES]
        self.rng = np.random.default_rng()
        self.rand, self.turns = self.rng.random(4), rotations(self.rng)

    def finish(self):
        """Returns whether everything is ready."""
        if self.images:
            name, pixels = self.images.popitem()
            self.textures[name] = Texture.from_array(self.ren, pixels, mipmap=True, repeat=True)
        elif self.noises:
            name = self.noises.pop()
            if name not in self.stock:
                self.stock[name] = Texture.from_array(self.ren, noise(name), mipmap=name not in VOLUMES, repeat=True)
            self.textures[name] = self.stock[name]
        elif self.wanted:
            name, shader = self.wanted.pop()
            setattr(self, name, (self.ren.own_shader(shader.code, grid=name == "warp"), shader))
        return not (self.wanted or self.images or self.noises)

    def numbers(self, look, size, time, age, fps, frame, progress):
        """The array k of the shaders. For the order see ``K`` in shaders.py."""
        (low1, high1), (low2, high2), (low3, high3) = blur_ranges(look.blur)
        slow = np.array([0.329, 1.293, 5.070, 20.051, 0.0050, 0.0085, 0.0133, 0.0217]) * time + [1.2, 3.9, 2.5, 5.4, 2.7, 5.3, 4.5, 3.8]
        cos, sin = 0.5 + 0.5 * np.cos(slow), 0.5 + 0.5 * np.sin(slow)
        width, height = size
        k = np.array([
            *self.rng.random(4), *self.rand, age % 10000, fps, frame, progress,
            look.bass, look.mid, look.treb, look.treb / 3, *look.smooth, look.smooth[2] / 3,  # MilkDrop takes only the treble for the volume
            high1 - low1, low1, high2 - low2, low2, high3 - low3, low3, low1, high1, low2, high2, low3, high3,
            width, height, 1 / width, 1 / height, *cos[:4], *sin[:4], *cos[4:], *sin[4:], *look.q,
            *(value for color in tints(time, 1.0) for value in (*color, 1.0))], np.float32).reshape(len(K), 4)
        return np.nan_to_num(k, copy=False, posinf=1e30, neginf=-1e30)

    def rotated(self, shader, time):
        """The array r of a shader, if it has one."""
        if not shader.turns:
            return {}
        # The last four are new in every frame.
        return {"r": np.stack([turned(self.turns[i] if i < 20 else self.rng.random((3, 3)) * [[6.28], [0], [1]], time) for i in map(TURNS.index, shader.turns)])}


class Canvas:
    """The picture of one visual. ``draw`` makes its next frame, and ``show`` puts it on the display."""

    def __init__(self, ren, size=SIZE, effects=None):
        self.ren, self.size, self.effects = ren, size, effects
        self.last, self.next = self._targets()
        self._blurs = []
        self._finished, self._stale = None, True  # the picture as people see it, if a shader makes it or somebody has asked for it
        self._look = None                   # how to show the last frame, unless a shader did it
        self.hand = None                    # a ``Steer`` on which the finished picture hangs
        self.bend = [ren.grid_shader(_variant(BEND, WRAP=wrap)) for wrap in (False, True)]
        self.looks = {parts: ren.shader(_variant(SHOW, WRAP=parts[0], ECHO=parts[1], SHADE=parts[2], FILTER=parts[3]))
                      for parts in product((False, True), repeat=4) if parts[1] or not parts[0]}
        self.blur = ren.shader(BLUR_ROWS), ren.shader(BLUR_COLUMNS)
        ink = ren.quad_shader(INK)
        images, mixed = ([ren.quad_shader(_variant(source, WRAP=wrap)) for wrap in (False, True)] for source in (IMAGE, MIXED))
        self.brushes = [[(ink, {}), (images[wrap], {"u_solid": 1.0}), (images[wrap], {"u_solid": 0.0}), (mixed[wrap], {})] for wrap in (0, 1)]

    def _targets(self):
        return [self.ren.target(*self.size, repeat=True) for _ in range(2)]

    def feed(self, picture, much=1.0):
        """Mix another picture into this one. Some visuals draw nothing themselves and only play with what they get."""
        self.ren.draw_to(self.last)
        self.ren.fullscreen(self.ren.shader(FEED), picture, blend=much < 1, u_much=much)
        self.ren.draw_to(None)

    def resize(self, size):
        """Give the picture another size, before ``draw``. A smaller one is softer and quicker."""
        if size == self.size:
            return
        self.size, old = size, self.last
        self.last, self.next = self._targets()
        self._stale, self._blurs = self._look is not None, []  # what a shader has made stays until it makes the next one
        self.feed(old)

    def lend(self, sharing=1):
        """Memory for the quads of the coming frame, as address and number. ``sharing`` visuals still want some in this frame."""
        address, room = self.ren.lend(MOST_QUADS)
        return address, room // sharing

    def draw(self, sheet, time, *, age=0.0, fps=60.0, frame=0, progress=0.0):
        """Draw the frame that the engine has computed on a ``sheet``. The engine itself is one, too."""
        ren, look, wrap, effects = self.ren, sheet.look, sheet.look.wrap > 0.5, self.effects
        warp, comp = (effects.warp, effects.comp) if effects else (None, None)
        k = effects.numbers(look, self.size, time, age, fps, frame, progress) if effects else None
        if effects and effects.blurs:
            self._blur(effects.blurs, look.blur)
        ren.draw_to(self.next)
        points = sheet.grid.copy()  # another frame may be on the sheet before this one is drawn
        if warp:
            compiled, shader = warp
            ren.grid(compiled, points, sheet.columns, *self._images(shader), k=k, **effects.rotated(shader, time))
        else:
            fade = look.decay, 0.5 / 255 if look.decay < 0.9999 else 0.0
            ren.grid(self.bend[wrap], points, sheet.columns, self.last, u_fade=fade)
        for draw in sheet.draws[:look.draws]:
            ren.taken(draw.count, self.last, self.brushes[wrap][draw.textured])
        self.last, self.next = self.next, self.last
        if comp:
            compiled, shader = comp
            self._draw_to_finished()
            self._finish(compiled, *self._images(shader), k=k, **effects.rotated(shader, time))
        else:
            self._look, self._stale = (type(look).from_buffer_copy(look), time), True
        ren.draw_to(None)

    def _finish(self, shader, *images, **values):
        """Draw the picture as people see it, with whatever a hand does to it at the moment."""
        hand = self.hand
        self.ren.fullscreen(shader, *images, net=hand and hand.net(), **values)
        if hand:
            hand.light(self.ren)

    def _draw_to_finished(self):
        if self._finished is None or (self._finished.tex.width, self._finished.tex.height) != self.size:
            self._finished = self.ren.target(*self.size)
        self.ren.draw_to(self._finished)
        self._stale = False

    def show(self):
        """Put the last frame on the display."""
        if self._look is None:
            self.ren.backdrop(self._finished)
        else:
            self._present(*self._look)

    def picture(self):
        """The last frame as an image, as people see it."""
        if self._stale:
            self._draw_to_finished()
            self._present(*self._look)
            self.ren.draw_to(None)
        return self._finished

    def _images(self, shader):
        """What the units t0, t1, ... of a shader show."""
        return [self.last if name == "main" else self._blurs[BLURS.index(name) * 2 + 1] if name in BLURS else self.effects.textures[name]
                for name in shader.textures]

    def _blur(self, count, numbers):
        """Make the first ``count`` blurred copies of the picture, each from the one before."""
        ren = self.ren
        while len(self._blurs) < 2 * count:
            part = (2, 4, 8, 8, 16, 16)[len(self._blurs)]
            self._blurs.append(ren.target(*(max(16, side // part) for side in self.size)))
        source, before = self.last, (0.0, 1.0)
        for i, (low, high) in enumerate(blur_ranges(numbers)[:count]):
            scale = (before[1] - before[0]) / (high - low)
            edge = min(1.0, max(0.0, numbers[6])) if i == 0 else 0.0
            for shader, target, more in ((self.blur[0], self._blurs[2 * i], {"u_range": (scale, (before[0] - low) / (high - low))}),
                                         (self.blur[1], self._blurs[2 * i + 1], {"u_edge": edge})):
                ren.draw_to(target)
                ren.fullscreen(shader, source, u_pixel=(1 / source.tex.width, 1 / source.tex.height), **more)
                source = target
            before = low, high

    def _present(self, look, time):
        """Draw the finished picture without a shader of the preset."""
        filters = look.brighten, look.darken, look.solarize, look.invert
        echo, shade, gamma = look.echo_alpha > 0.001, look.shade > 0.001, look.gamma
        values = {"u_gamma": (gamma, 0.0)}
        if echo:
            zoom = 1 / look.echo_zoom
            values["u_echo"] = zoom * (-1 if look.echo_flip_x else 1), zoom * (-1 if look.echo_flip_y else 1)
            values["u_gamma"] = gamma * (1 - look.echo_alpha), gamma * look.echo_alpha
        if shade:
            values.update((f"u_c{i}", color) for i, color in enumerate(tints(time, look.shade)))
        if any(filters):
            values["u_filter"] = filters
        self._finish(self.looks[echo and look.wrap > 0.5, echo, shade, any(filters)], self.last, **values)


class Melt:
    """A soft change from one picture to another. No two of them take the same way, unless they are ``plain``."""

    COLUMNS, ROWS = 32, 18

    def __init__(self, ren, rng=None, *, plain=False):
        self.ren, self.shader = ren, ren.grid_shader(MELT)
        rng = rng or np.random.default_rng()
        x, y = np.meshgrid(np.linspace(0, 1, self.COLUMNS + 1), np.linspace(0, 1, self.ROWS + 1))
        px, py = (x - 0.5) * 16 / 9, y - 0.5
        far, turn, (a, b, c) = np.hypot(px, py), rng.random() * 2 * math.pi, rng.random(3) * 2 * math.pi
        when = (
            np.zeros_like(x),                                                                           # everywhere at once
            far * rng.choice((-1, 1)) + 0.12 * np.cos(rng.integers(2, 7) * np.arctan2(py, px) + a),     # from the middle or to it, as a flower
            px * math.cos(turn) + py * math.sin(turn) + 0.1 * np.sin(5 * (px * math.sin(turn) - py * math.cos(turn)) + a),  # as a wave from one side
            np.sin(3.1 * px + a + 1.3 * np.sin(4 * py + b)) + np.sin(4.3 * py + c + 1.3 * np.sin(3 * px + a)),              # in clouds
        )[0 if plain else rng.integers(4)]
        size = np.ptp(when)
        self.soft = rng.uniform(0.6, 0.8) if size else 1.0  # which part of the time every place takes for itself
        when = (when - when.min()) / (size or 1.0)
        self.points = np.stack((x * SCREEN_W, y * SCREEN_H, when, np.zeros_like(x)), -1).reshape(-1, 4).astype(np.float32)

    def draw(self, old, new, change):
        """``change`` runs from 0, where only the old picture is there, to 1."""
        self.ren.grid(self.shader, self.points, self.COLUMNS, old, new, u_part=(1 - 1 / self.soft, change / self.soft))
