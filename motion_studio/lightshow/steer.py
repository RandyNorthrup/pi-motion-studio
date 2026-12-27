"""Hands in the picture: bends what a visual shows, on top of the movement it has by itself.

Every frame of a visual begins with the frame before, drawn on a grid that tells
where each point comes from. Moving these places a little moves everything that
is on display, and the visual goes on from there.

Many visuals paint over all of that at once, though. So the finished picture also
hangs on the hand: it goes along a little, and comes back when the hand lets go.
It is drawn on a net then instead of two triangles, which costs the graphics chip
next to nothing, and nothing at all happens while nobody touches it.
"""

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W

SPEED = 0.45            # widths of the picture in a second, with a stick at its end
TURN, SWIRL = 1.3, 3.2  # radians in a second
GROW = 1.1              # the picture grows by e times this in a second
SOFT = 9.0              # how quickly the picture follows the hand
BRUSH = 0.085           # reach of a stroke, as share of the width
WAVE, WAVE_SECONDS = 0.9, 0.7  # how far the ring of a splash runs, in widths in a second, and for how long
TALL = SCREEN_H / SCREEN_W
SPEEDS = np.array((SPEED, SPEED, TURN, GROW, SWIRL))    # what a hand does to a visual in a second,
REACH = np.array((0.14, 0.14, 0.4, 0.4, 1.2))           # and how far the finished picture goes along
RIPPLE, DENT = 0.035, 4.0       # how far a splash pushes the finished picture away, in widths, and how quickly the mark of a stroke goes away
COLUMNS, ROWS = 32, 18          # of the net
_X, _Y = (side.ravel() for side in np.meshgrid(np.linspace(0, 1, COLUMNS + 1), np.linspace(0, TALL, ROWS + 1)))    # its points, in widths of the picture
RING_PARTS = 48                 # pieces of the ring of light
_AROUND = np.linspace(0, 2 * np.pi, RING_PARTS + 1)
_AROUND = np.stack((np.cos(_AROUND), np.sin(_AROUND)), -1)
THICK = 0.035                   # half of the width of that ring, in widths of the picture
# A bright line with a dark edge, so that it can be seen on any picture. v runs across the ring from -1 to 1, and u is how strong it is.
RING = """
precision mediump float; varying vec2 uv;
void main() {
  float far = abs(uv.y); float light = max(0.0, 1.0 - 2.0 * far);
  gl_FragColor = vec4(vec3(1.0, 0.96, 0.88) * light, light + (1.0 - light) * 0.8 * (1.0 - far)) * uv.x;
}
"""


class Steer:
    def __init__(self):
        self.let_go()                   # what the hand wants, each from -1 to 1
        self._now = np.zeros(5)
        self._strokes, self._splashes = [], []
        self._dent = None               # how far strokes have pulled each point of the net, two numbers for each
        self._net = None

    def stroke(self, x, y, dx, dy):
        """Drag the picture at a point. All numbers are pixels of the display."""
        stroke = x / SCREEN_W, y / SCREEN_W, dx / SCREEN_W, dy / SCREEN_W
        self._strokes.append(stroke)
        self._dent = (0.0 if self._dent is None else self._dent) + np.stack(_drag(_X, _Y, stroke))

    def splash(self, x=SCREEN_W / 2, y=SCREEN_H / 2):
        """Let a ring run through the picture from a point."""
        self._splashes = [*self._splashes[-7:], [x / SCREEN_W, y / SCREEN_W, 0.0]]

    def let_go(self):
        """Nobody pushes the picture any more."""
        self.push_x = self.push_y = self.turn = self.zoom = self.swirl = 0.0

    def advance(self, dt):
        """Follow the hand. Call it once for every frame of the display, before ``bend``."""
        self._now += (np.array((self.push_x, self.push_y, self.turn, self.zoom, self.swirl)) - self._now) * min(1.0, dt * SOFT)
        self._now[np.abs(self._now) < 1e-3] = 0
        for splash in self._splashes:
            splash[2] += dt
        self._splashes = [splash for splash in self._splashes if splash[2] < WAVE_SECONDS]
        if self._dent is not None:
            self._dent *= max(0.0, 1 - dt * DENT)
            if np.abs(self._dent).max() < 5e-4:
                self._dent = None
        self._net = None

    @property
    def _rests(self):
        return not (self._splashes or self._now.any())

    def net(self):
        """The net for ``Renderer.fullscreen`` on which the finished picture hangs, or None while no hand touches it."""
        if self._rests and self._dent is None:
            return None
        if self._net is None:
            u, v = self._carry(_X, _Y, _X - 0.5, _Y - TALL / 2, self._now * REACH, RIPPLE)
            if self._dent is not None:
                u, v = u - self._dent[0], v - self._dent[1]
            points = np.empty((len(_X), 4), np.float32)
            points[:, 0], points[:, 1] = _X * 2 - 1, 1 - _Y * 2 / TALL
            points[:, 2], points[:, 3] = _inside(u + 0.5) - _X, _inside(v / TALL + 0.5) - _Y / TALL
            self._net = COLUMNS, points
        return self._net

    def light(self, ren):
        """Draw the ring of each splash on top of a finished picture."""
        for x, y, age in self._splashes:
            middle, strong = age * WAVE, (1 - age / WAVE_SECONDS) ** 0.5
            inner, outer = (np.array((x, y)) + _AROUND * max(0.0, middle + side) for side in (-THICK, THICK))
            corners = np.empty((RING_PARTS, 4, 4), np.float32)
            corners[:, 0, :2], corners[:, 1, :2], corners[:, 2, :2], corners[:, 3, :2] = inner[:-1], inner[1:], outer[:-1], outer[1:]
            corners[:, :, :2] *= SCREEN_W
            corners[:, :, 2] = strong
            corners[:, :2, 3], corners[:, 2:, 3] = -min(1.0, middle / THICK), 1.0
            ren.quads(ren.grid_shader(RING), corners)

    def bend(self, grid, seconds):
        """Change the grid of a frame: rows of x, y in pixels and u, v from 0 to 1. ``seconds`` have passed since the last one."""
        strokes, self._strokes = self._strokes, []
        if self._rests and not strokes:
            return
        # In widths of the picture, so that a turn is a turn.
        x, y = grid[:, 0] / SCREEN_W, grid[:, 1] / SCREEN_W
        u, v = self._carry(x, y, grid[:, 2] - 0.5, (grid[:, 3] - 0.5) * TALL, self._now * SPEEDS * seconds, seconds * 1.1)
        for stroke in strokes:
            dx, dy = _drag(x, y, stroke)
            u, v = u - dx, v - dy
        grid[:, 2], grid[:, 3] = u + 0.5, v / TALL + 0.5

    def _carry(self, x, y, u, v, hand, force):
        """Where the points at ``x`` and ``y`` come from once the ``hand`` has pushed, turned, enlarged and swirled the picture, and each splash has pushed it away with some ``force``."""
        push_x, push_y, turn, zoom, swirl = hand
        if turn or zoom or swirl:
            angle = -turn - swirl * np.exp((u * u + v * v) * -9)
            cos, sin, size = np.cos(angle), np.sin(angle), np.exp(-zoom)
            u, v = (u * cos - v * sin) * size, (u * sin + v * cos) * size
        u, v = u - push_x, v - push_y
        for at_x, at_y, age in self._splashes:
            out_x, out_y = x - at_x, y - at_y
            far = np.sqrt(out_x * out_x + out_y * out_y) + 1e-3
            much = np.exp(((far - age * WAVE) / 0.06) ** 2 * -0.5) * (1 - age / WAVE_SECONDS) * force / far
            u, v = u - out_x * much, v - out_y * much
        return u, v


def _drag(x, y, stroke):
    """How far a stroke pulls the points at ``x`` and ``y``."""
    at_x, at_y, dx, dy = stroke
    near = np.exp(((x - at_x) ** 2 + (y - at_y) ** 2) * (-0.5 / BRUSH ** 2))
    return dx * near, dy * near


def _inside(place):
    """A place in the picture from 0 to 1. Beyond the edge there is its mirror image."""
    return np.clip(1 - np.abs(1 - np.abs(place)), 0, 1)
