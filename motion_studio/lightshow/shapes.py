"""The geometry of mapping: places on the stage, outlines, and the perspective of flat surfaces.

Everything that is saved lies between 0 and 1, across the width and the height
of the projection. Four corners always come in this order: top left, top right,
bottom right, bottom left.
"""

import math

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W

STAGE = np.array((SCREEN_W, SCREEN_H), np.float64)
UNIT = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
WHOLE = 0.0, 0.0, float(SCREEN_W), float(SCREEN_H)


def pixels(points):
    """Places on the stage as places on the display."""
    return np.asarray(points, np.float64).reshape(-1, 2) * STAGE


def area(points):
    """How much an outline covers. Below zero if it runs counterclockwise on the display."""
    x, y = np.asarray(points, np.float64).T
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def convex(corners, least=1e-5):
    """Whether four corners can be a flat surface that somebody looks at."""
    points = [(float(x), float(y)) for x, y in corners]     # so few numbers are quicker without numpy, and each step of a drag asks
    turns = [(x - a) * (d - y) - (y - b) * (c - x) for (a, b), (x, y), (c, d) in zip((points[-1], *points), points, (*points[1:], points[0]), strict=False)]
    return all(turn > least for turn in turns) or all(turn < -least for turn in turns)


def crossing(points):
    """Whether an outline cuts through itself."""
    points = [tuple(map(float, point)) for point in points]
    sides = [(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i, (a, b) in enumerate(sides):
        for j in range(i + 2, len(sides) - (i == 0)):
            c, d = sides[j]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def on_stage(points):
    """Which share of an outline is on the stage, from 0 to 1. ``points`` lie between 0 and 1 there. For one that is larger than the stage, the share of the stage that it covers."""
    size = min(1.0, abs(area(points)))
    rest = [(float(x), float(y)) for x, y in points]
    for axis, edge, side in (0, 0.0, 1), (0, 1.0, -1), (1, 0.0, 1), (1, 1.0, -1):      # what is beyond each edge goes
        kept = []
        for before, here in zip((rest[-1:] + rest[:-1]), rest, strict=True):
            was, now = (before[axis] - edge) * side, (here[axis] - edge) * side
            if (was < 0) != (now < 0):
                part = was / (was - now)
                kept.append(tuple(a + (b - a) * part for a, b in zip(before, here, strict=True)))
            if now >= 0:
                kept.append(here)
        rest = kept
        if len(rest) < 3:
            return 0.0
    return abs(area(rest)) / size if size else 1.0


def perspective(corners):
    """The matrix that leads from the unit square to four corners."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = np.asarray(corners, np.float64)
    sx, sy = x0 - x1 + x2 - x3, y0 - y1 + y2 - y3
    dx1, dx2, dy1, dy2 = x1 - x2, x3 - x2, y1 - y2, y3 - y2
    size = dx1 * dy2 - dx2 * dy1
    g, h = (sx * dy2 - dx2 * sy) / size, (dx1 * sy - sx * dy1) / size
    return np.array(((x1 - x0 + g * x1, x3 - x0 + h * x3, x0), (y1 - y0 + g * y1, y3 - y0 + h * y3, y0), (g, h, 1.0)))


def inverse(matrix):
    """The way back. For three rows of three, single numbers are much quicker than what numpy has for matrices of any size."""
    (a, b, c), (d, e, f), (g, h, i) = np.asarray(matrix, np.float64).tolist()
    first, second, third = e * i - f * h, f * g - d * i, d * h - e * g
    size = a * first + b * second + c * third
    return np.array(((first, c * h - b * i, b * f - c * e), (second, a * i - c * g, c * d - a * f), (third, b * g - a * h, a * e - b * d))) / size


def through(matrix, points):
    """Places as a matrix sees them."""
    matrix = np.asarray(matrix, np.float64).T
    seen = np.asarray(points, np.float64).reshape(-1, 2) @ matrix[:2] + matrix[2]
    return seen[:, :2] / seen[:, 2:]


def box(points, more=0.0):
    """Left, top, right and bottom of an outline on the display, at most as large as the display."""
    points = np.asarray(points, np.float64)
    low, high = np.floor(points.min(0) - more), np.ceil(points.max(0) + more)
    (left, top), (right, bottom) = np.clip(low, 0, STAGE), np.clip(high, 0, STAGE)
    return float(left), float(top), float(max(right, left)), float(max(bottom, top))


def rectangle(left, top, right, bottom):
    return (left, top), (right, top), (right, bottom), (left, bottom)


def proportion(corners):
    """About how many times as wide as high four corners are."""
    p = np.asarray(corners, np.float64)
    wide = math.dist(p[0], p[1]) + math.dist(p[3], p[2])
    high = math.dist(p[0], p[3]) + math.dist(p[1], p[2])
    return wide / max(high, 1e-6)
