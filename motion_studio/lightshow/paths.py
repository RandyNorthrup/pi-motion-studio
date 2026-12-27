"""Zones that travel: a path of points on the stage, and where on it a zone is at a time.

The first point of a path is where the zone stands while it rests. All zones share
one time, so those with the same path and speed keep their distance from each other,
like the letters of a word that runs around the stage.
"""

from bisect import bisect_right
from collections import namedtuple
from functools import lru_cache
import math

import numpy as np

from .shapes import STAGE, pixels

WAYS = "loop", "back", "again"          # around, there and back, or to the end and then from the start once more
FACINGS = "still", "along", "spin"      # upright, the way it goes, or once around itself on each lap
MOST_STOPS = 24
LEAST = 0.4             # how small a ready path may get, so that it stays on the stage
READY = {"line": "Line", "circle": "Circle", "square": "Square", "eight": "Figure 8", "wave": "Wave"}
_FINE = 24              # straight pieces for each part of a curve
_LOOK = 14.0            # points before and behind a place that tell which way the path goes there. So corners are no sudden turn.
_CIRCLE = [(math.sin(turn * math.pi / 4), 1 - math.cos(turn * math.pi / 4)) for turn in range(8)]
# From the start, in parts of the height of the stage: the points, how a zone goes along them, and whether they are a curve.
_READY = {
    "line": ([(0, 0), (0.7, 0)], "back", False),
    "circle": ([(x * 0.25, y * 0.25) for x, y in _CIRCLE], "loop", True),
    "square": ([(0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5)], "loop", False),
    "eight": ([(0, 0), (0.2, -0.16), (0.4, 0), (0.2, 0.16), (-0.2, -0.16), (-0.4, 0), (-0.2, 0.16)], "loop", True),
    "wave": ([(0, 0), (0.2, 0.15), (0.4, 0), (0.6, 0.15), (0.8, 0)], "back", True),
}

# Where a zone is now: every place of the resting zone turned by an angle, and then moved. This is made for each zone in
# each frame, and single numbers are much quicker than small arrays.
Shift = namedtuple("Shift", "cos sin x y")
RESTS = Shift(1.0, 0.0, 0.0, 0.0)


def ready(kind, middle, half=(0.0, 0.0)):
    """(points, way, whether they are a curve) of a ready path that begins at a place. It leads to where there is more room, and is
    small enough that something with ``half`` this width and height stays on the stage all the way, as long as that leaves a path."""
    points, way, curved = _READY[kind]
    if kind != "eight":
        toward = [1 if place <= 0.5 else -1 for place in middle]
        points = [(x * toward[0], y * toward[1]) for x, y in points]
    points = [(x * float(STAGE[1] / STAGE[0]), y) for x, y in points]
    size = 1.0
    for place, room, ways in zip(middle, half, zip(*points, strict=True), strict=True):
        for edge, far in (room, min(ways)), (1 - room, max(ways)):
            if far:
                size = min(size, max(LEAST, (edge - place) / far))
    return tuple((round(middle[0] + x * size, 5), round(middle[1] + y * size, 5)) for x, y in points), way, curved


@lru_cache(maxsize=128)
def name_of(path):
    """What a path is called: a ready one by its name, wherever and however large it is, and another one by its number of points."""
    if not path:
        return "None"
    ways = np.abs(np.subtract(path, path[0]))
    for kind, name in READY.items():
        plan = np.abs(np.subtract(_READY[kind][0], _READY[kind][0][0])) * (STAGE[1] / STAGE[0], 1)
        if len(plan) == len(ways) and np.allclose(plan / plan.max(), ways / max(ways.max(), 1e-6), atol=0.01):
            return name
    return f"{len(path)} points"


@lru_cache(maxsize=128)
def track(path, closed, curved):
    """(places on the display, how far each is from the start) along a path."""
    points = pixels(path)
    count = len(points)
    if closed:
        points = np.concatenate((points, points[:1]))
    if curved and count > 2:
        before = np.concatenate((points[-2:-1] if closed else points[:1], points[:-1]))
        after = np.concatenate((points[1:], points[1:2] if closed else points[-1:]))
        lean = (after - before) / 6         # as in a curve of Catmull and Rom
        t = (np.arange(_FINE) / _FINE)[:, None, None]
        a, b, c, d = points[:-1], points[:-1] + lean[:-1], points[1:] - lean[1:], points[1:]
        curve = (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c + t ** 3 * d
        points = np.concatenate((curve.swapaxes(0, 1).reshape(-1, 2), points[-1:]))
    return points.tolist(), [0.0, *np.cumsum(np.hypot(*np.diff(points, axis=0).T)).tolist()]


def _at(line, far, closed):
    """The place on a track so far from its start."""
    points, lengths = line
    far = far % lengths[-1] if closed else min(lengths[-1], max(0.0, far))
    after = min(len(points) - 1, bisect_right(lengths, far))
    (x0, y0), (x1, y1), long = points[after - 1], points[after], lengths[after] - lengths[after - 1]
    much = (far - lengths[after - 1]) / long if long > 0 else 0.0
    return x0 + (x1 - x0) * much, y0 + (y1 - y0) * much


def progress(zone, seconds, beats):
    """How much of its lap a zone has done, from 0 to 1."""
    laps = seconds / zone.lap if zone.lap_unit == "seconds" else beats / 4 / zone.lap
    return (laps + zone.lead) % 1.0


def shift(zone, seconds, beats):
    """How a zone that travels has moved and turned until now, in points of the display."""
    done, closed = progress(zone, seconds, beats), zone.way == "loop"
    line = track(zone.path, closed, zone.curved)
    whole = line[1][-1]
    start, angle = line[0][0], 0.0
    if whole < 1e-6:
        now = start
    else:
        far = whole * (1 - abs(2 * done - 1) if zone.way == "back" else done)
        now = _at(line, far, closed)
        if zone.facing == "along":
            (x0, y0), (x1, y1) = _at(line, far - _LOOK, closed), _at(line, far + _LOOK, closed)
            angle = math.atan2(y1 - y0, x1 - x0)
    if zone.facing == "spin":
        angle = 2 * math.pi * done
    cos, sin = math.cos(angle), math.sin(angle)
    return Shift(cos, sin, now[0] - cos * start[0] + sin * start[1], now[1] - sin * start[0] - cos * start[1])
