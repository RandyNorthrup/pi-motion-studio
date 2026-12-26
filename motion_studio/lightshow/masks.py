"""Paints the outlines of zones into images that tell how much of a zone is at each place.

A shader that asks every point how far it is from every side takes a Raspberry Pi 3
up to 178 ms for a zone with many corners. So the outline is drawn as what it is.
First a fan of triangles, one for each side: every triangle turns the points it
covers over, and in the end only the points inside are lit. Then a thin quad along
each side makes the edge smooth, or a wide one makes it soft.

That fills the zone about once. The images of large zones still take too long for
one frame of a show that is running, so there is a budget. What does not fit is
painted small at once, and in full size a few rows at a time as soon as the zone rests.
"""

from functools import cache
import math

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W
from .shapes import perspective, through

BUDGET = 1_600_000      # points that all zones together may fill in a frame. That takes a Raspberry Pi 3 about 2 milliseconds.
SPARE = BUDGET / 2      # the same for what nobody waits for
TOUCH = 4               # getting a point of an image from the memory and putting it back takes as long as filling so many
TILE = 64               # rows that its graphics chip works on at once
REST = 10               # frames that an outline has to stay the same before it is painted in full size
COARSE = 4, 8           # how many times smaller an outline may be until then
LARGEST = 2048          # points along a side of an image. The graphics chip of a Raspberry Pi 3 knows no larger ones.
SOFTER = 16             # a soft edge is painted this many times smaller than it is wide, which nobody can see

# For both, uv.y is the way from the side. A smooth edge ends at 0.5. Where uv.x is 1, the shader turns everything over.
_SMOOTH = "precision highp float; varying vec2 uv; void main() { gl_FragColor = vec4(clamp(0.5 - abs(uv.y) + uv.x, 0.0, 1.0)); }"
_SOFT = "precision highp float; varying vec2 uv; void main() { gl_FragColor = vec4(smoothstep(0.0, 1.0, length(uv))); }"
_FULL = ((1, 0),) * 4
_WAYS = np.array(((-1, -1), (1, -1), (-1, 1), (1, 1)), np.float64)


@cache
def _steps(counts):
    """The numbers of the next and of the last corner, for each. ``counts`` are the corners of each line."""
    starts = np.r_[0, np.cumsum(counts)[:-1]]
    return tuple(np.concatenate([start + np.roll(np.arange(count), by) for start, count in zip(starts, counts, strict=True)]) for by in (-1, 1))


def ellipse(corners):
    """The ellipse that touches the four sides of a surface, as a polygon. No place is further off than an eighth of a point."""
    size = np.ptp(np.asarray(corners), 0).max() / 2
    turn = np.linspace(0, 2 * math.pi, max(16, math.ceil(2 * math.pi * math.sqrt(size))), endpoint=False)
    return through(perspective(corners), np.c_[0.5 + 0.5 * np.cos(turn), 0.5 + 0.5 * np.sin(turn)])


def _cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _quads(count, places, uv):
    """Quads for the renderer, from four arrays of places and what each corner tells the shader."""
    result = np.empty((count, 4, 4))
    result[:, :, 2:] = uv
    for corner, place in enumerate(places):
        result[:, corner, :2] = place
    return result


def _without_doubles(ring):
    """A closed line without sides that have no length, because those have no direction."""
    ring = np.asarray(ring, np.float64)
    if len(ring) <= 3:
        return ring
    long = np.hypot(*(np.roll(ring, -1, 0) - ring).T)
    return ring[long >= 1e-3] if long.min() < 1e-3 and (long >= 1e-3).sum() >= 3 else ring


class Mask:
    """The outline of a zone. ``image`` is what can be shown now, and ``done`` tells whether that is as good as it gets.

    ``points`` are the corners of one closed line, or a list of several lines. Those around holes have to run the other way.
    """

    def __init__(self, points, box, soft, outside):
        self._rings = [_without_doubles(ring) for ring in (points if isinstance(points, list) and np.ndim(points[0]) == 2 else [points])]
        points = np.concatenate(self._rings)
        ahead, behind = _steps(tuple(map(len, self._rings)))
        along = points[ahead] - points
        long = np.hypot(along[:, 0], along[:, 1])
        along /= np.maximum(long, 1e-3)[:, None]
        self.box, self.soft, self.outside = box, soft if soft > 1 else 0.0, outside
        self.size = int(box[2] - box[0]), int(box[3] - box[1])
        self.fine = min(COARSE[-1], max(1, int(self.soft / SOFTER), math.ceil(max(self.size) / LARGEST)))
        self.image, self.done = None, False
        self._next, self._row, self._rest = None, 0, 0
        self._points, self._ahead = points, points[ahead]
        self._middle, turned, covered = self._fan()
        self._across = along[:, ::-1] * ((-1, 1) if turned > 0 else (1, -1))    # to the inside
        # A corner that points inward is the nearest place for everything around it.
        self._inward = points[_cross(along[behind], along) * (1 if turned > 0 else -1) < -1e-6] if self.soft else None
        if self.soft:
            covered += 2 * self.soft * (long.sum() + 4 * self.soft * len(self._inward))
        self._work = covered + self.size[0] * self.size[1] * (TOUCH + outside)

    def _fan(self):
        """The middles of the fans with the smallest triangles, for each corner, which way they turn together, and how many points they cover."""
        fans = [self._best(ring, np.roll(ring, -1, 0)) for ring in self._rings]
        return (np.concatenate([np.broadcast_to(middle, ring.shape) for (middle, _, _), ring in zip(fans, self._rings, strict=True)]),
                sum(turned for _, turned, _ in fans), sum(covered for _, _, covered in fans))

    @staticmethod
    def _best(points, ahead):
        middle = points.sum(0) / len(points)
        covered = _cross(points - middle, ahead - middle)
        turned, best = covered.sum(), np.abs(covered).sum()
        if best > abs(turned) * 1.01:       # some triangles lie outside. Maybe there is a better place.
            middles = points[::max(1, len(points) // 16), None]
            sizes = np.abs(_cross(points - middles, ahead - middles)).sum(1)
            if sizes.min() < best:
                middle, best = middles[sizes.argmin()], sizes.min()
        return middle, turned, best / 2

    def work(self, scale):
        """What it takes to paint it ``scale`` times smaller, in points."""
        return self._work / scale ** 2

    def _onto(self, quads):
        """An offscreen image takes the numbers of the whole display, however large it is."""
        left, top, right, bottom = self.box
        quads[:, :, :2] = (quads[:, :, :2] - (left, top)) * (SCREEN_W / (right - left), SCREEN_H / (bottom - top))
        return quads

    def _paint(self, ren, image, scale, rows=None):
        points, ahead, smooth = self._points, self._ahead, ren.grid_shader(_SMOOTH)
        left, top, right, bottom = self.box
        whole = _quads(1, ((left, top), (right, top), (left, bottom), (right, bottom)), _FULL)
        parts = [_quads(len(points), (self._middle, points, ahead, ahead), _FULL)]
        if not self.soft:
            reach = self._across * (scale / 2)
            parts.append(_quads(len(points), (points - reach, ahead - reach, points + reach, ahead + reach), ((0, -0.5), (0, -0.5), (0, 0.5), (0, 0.5))))
            if self.outside:
                parts.append(whole)
        ren.draw_to(image, None if rows else (0, 0, 0, 0))
        if rows:
            ren.quads(smooth, self._onto(whole.copy()), blend="empty", rows=rows)
        ren.quads(smooth, self._onto(np.concatenate(parts)), blend="invert", rows=rows)
        if self.soft:
            inside, around = self._across * self.soft, self._inward[:, None] + _WAYS * self.soft
            edges = np.concatenate((_quads(len(points), (points, ahead, points + inside, ahead + inside), ((0, 0), (0, 0), (0, 1), (0, 1))),
                                    _quads(len(around), around.swapaxes(0, 1), _WAYS)))
            ren.quads(ren.grid_shader(_SOFT), self._onto(edges), blend="least", rows=rows)
            if self.outside:
                ren.quads(smooth, self._onto(whole), blend="invert", rows=rows)
        ren.draw_to(None)

    def _image(self, ren, scale):
        return ren.target(*(max(1, math.ceil(side / scale)) for side in self.size), empty=False)

    def begin(self, ren, left):
        """Paint it as good as ``left`` points allow. Returns how many it took."""
        scale = next((scale for scale in (self.fine, *COARSE) if scale >= self.fine and self.work(scale) <= left), COARSE[-1])
        self.image, self.done = self._image(ren, scale), scale == self.fine
        self._paint(ren, self.image, scale)
        return self.work(scale)

    def improve(self, ren, left):
        """Paint some more rows of the image in full size. Returns how many points that took."""
        self._rest += 1
        if self.done or self._rest <= REST:
            return 0
        rows = max(1, math.ceil(self.size[1] / self.fine))
        tiles = int(left / self.work(self.fine) * rows / TILE)
        if not tiles and left < SPARE:
            return 0            # others have already done something in this frame
        self._next = self._next or self._image(ren, self.fine)
        until = min(rows, self._row + max(1, tiles) * TILE)
        self._paint(ren, self._next, self.fine, (self._row, until))
        took, self._row = self.work(self.fine) * (until - self._row) / rows, until
        if until == rows:
            self.image, self._next, self.done = self._next, None, True
        return took


def paint(ren, masks):
    """Paint what is missing, as far as the budget of a frame goes. Call it before anything is drawn on the display. Returns how many points it took."""
    new, took = [mask for mask in masks if mask.image is None], 0
    least = sum(mask.work(COARSE[-1]) for mask in new)      # every zone gets something in its first frame
    for mask in new:
        least -= mask.work(COARSE[-1])
        took += mask.begin(ren, BUDGET - took - least)
    for mask in masks:
        took += mask.improve(ren, SPARE - took)
    return took
