#!/usr/bin/env python3
"""Turn a typeface into outlines, and draw the ready shapes, for the zones of a mapping. Run on a workstation (needs fontTools)."""

import json
import math
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont
import numpy as np
import pygame

from festive_forms import DRAWINGS, outlined

ASSETS = Path(__file__).resolve().parent.parent / "motion_studio" / "assets"
FACE = ASSETS / "fonts" / "Barlow-ExtraBold.ttf"
HEBREW_FACE = ASSETS / "fonts" / "Heebo-Hebrew-ExtraBold.ttf"      # the other one has no Hebrew letters
ASCII = "".join(map(chr, range(33, 127)))
CHARACTERS = ASCII + "".join(map(chr, (*range(0xC0, 0x180), *range(0x1EA0, 0x1EFA)))) + "ƠơƯưȘșȚț€£¿¡•"      # names from all of Europe, and from Vietnam
HEBREW = "".join(map(chr, range(0x5D0, 0x5EB)))
CLOSE = 0.4             # units of the font that a side may be off the curve. A capital letter is 700 high.
SIZE = 1000             # of a ready shape


# -- letters ----------------------------------------------------------------------------
def curve(start, middle, end):
    """A quadratic curve as points, without its start."""
    start, middle, end = (np.array(p, float) for p in (start, middle, end))
    count = max(1, math.ceil(math.sqrt(np.hypot(*(start - 2 * middle + end)) / (4 * CLOSE))))
    t = np.linspace(0, 1, count + 1)[1:, None]
    return ((1 - t) ** 2 * start + 2 * t * (1 - t) * middle + t * t * end).tolist()


def contours(glyphs, name, size=1.0):
    """The closed lines of a letter, with y downward."""
    pen, rings, ring = DecomposingRecordingPen(glyphs), [], []
    glyphs[name].draw(pen)
    for what, points in pen.value:
        if what == "moveTo":
            ring = [points[0]]
        elif what == "lineTo":
            ring.append(points[0])
        elif what == "qCurveTo":
            if points[-1] is None:      # a line without any corner
                off = list(points[:-1])
                ring = [((off[-1][0] + off[0][0]) / 2, (off[-1][1] + off[0][1]) / 2)]
                points = (*off, ring[0])
            off, end = points[:-1], points[-1]
            for number, middle in enumerate(off):
                to = end if number == len(off) - 1 else ((middle[0] + off[number + 1][0]) / 2, (middle[1] + off[number + 1][1]) / 2)
                ring += curve(ring[-1], middle, to)
        elif what == "closePath":
            rings.append([(x * size, -y * size) for x, y in ring])
        else:
            raise SystemExit(f"cannot draw {what}")
    return rings


def area(ring):
    x, y = np.asarray(ring, float).T
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def inside(ring, x, y):
    ring, around = np.asarray(ring, float), False
    for (x1, y1), (x2, y2) in zip(ring, np.roll(ring, 1, 0), strict=True):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            around = not around
    return around


def tidy(rings):
    """Whole numbers, no point twice, and every line runs so that what is lit is on its right hand, also around a hole."""
    result = []
    for ring in rings:
        points = [tuple(round(value) for value in point) for point in ring]
        points = [point for number, point in enumerate(points) if point != points[number - 1]]
        if len(points) > 2 and abs(area(points)) >= 1:
            result.append(points)
    for number, ring in enumerate(result):
        hole = sum(inside(other, *ring[0]) for place, other in enumerate(result) if place != number) % 2
        if (area(ring) > 0) == bool(hole):
            result[number] = ring[::-1]
    return result


# -- ready shapes ---------------------------------------------------------------------------
def arc(x, y, radius, begin, end, count=48, high=None):
    """Points on a circle, in degrees. 0 is at the right, 90 at the bottom."""
    turn = np.radians(np.linspace(begin, end, count))
    return np.c_[x + radius * np.cos(turn), y + (high or radius) * np.sin(turn)].tolist()


def regular(corners, begin=-90.0):
    return arc(0, 0, 1, begin, begin + 360, corners + 1)[:-1]


def star(points, inner):
    return [(math.cos(a) * r, math.sin(a) * r) for i in range(points * 2) for a, r in [(math.pi * i / points - math.pi / 2, inner if i % 2 else 1)]]


def heart():
    turn = np.linspace(0, 2 * math.pi, 90, endpoint=False)
    return np.c_[16 * np.sin(turn) ** 3, -(13 * np.cos(turn) - 5 * np.cos(2 * turn) - 2 * np.cos(3 * turn) - np.cos(4 * turn))].tolist()


def moon():
    # Two circles that meet at the tips.
    tip, far = 40, math.degrees(math.asin(math.sin(math.radians(40)) / 0.8))
    middle = math.cos(math.radians(tip)) - 0.8 * math.cos(math.radians(far))
    return arc(0, 0, 1, tip, 360 - tip, 80) + arc(middle, 0, 0.8, 360 - far, far, 60)[1:-1]


def cloud():
    """The outer edge of some circles on a flat ground."""
    circles, points = ((-1.0, 0.1, 0.55), (-0.35, -0.4, 0.72), (0.5, -0.25, 0.62), (1.1, 0.15, 0.5)), []
    for x in np.linspace(-1.55, 1.6, 140):
        tops = [y - math.sqrt(r * r - (x - cx) ** 2) for cx, y, r in circles if abs(x - cx) < r]
        if tops:
            points.append((x, min(tops)))
    return [*points, *arc(1.1, 0.15, 0.5, 0, 90, 20), *arc(-1.0, 0.1, 0.55, 90, 180, 20)]


FIGURES = {
    "triangle": ("Triangle", [[(0.5, 0), (1, 0.87), (0, 0.87)]]),
    "diamond": ("Diamond", [[(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)]]),
    "pentagon": ("Pentagon", [regular(5)]),
    "hexagon": ("Hexagon", [regular(6, 0)]),
    "octagon": ("Octagon", [regular(8, 22.5)]),
    "trapezoid": ("Trapezoid", [[(0.25, 0), (1.05, 0), (1.3, 0.8), (0, 0.8)]]),
    "star": ("Star", [star(5, 0.42)]),
    "burst": ("Burst", [star(12, 0.7)]),
    "heart": ("Heart", [heart()]),
    "arrow": ("Arrow", [[(0, 0.3), (0.65, 0.3), (0.65, 0), (1.25, 0.5), (0.65, 1), (0.65, 0.7), (0, 0.7)]]),
    "chevron": ("Chevron", [[(0, 0), (0.45, 0), (0.95, 0.5), (0.45, 1), (0, 1), (0.5, 0.5)]]),
    "plus": ("Plus", [[(0.33, 0), (0.67, 0), (0.67, 0.33), (1, 0.33), (1, 0.67), (0.67, 0.67), (0.67, 1), (0.33, 1), (0.33, 0.67), (0, 0.67), (0, 0.33), (0.33, 0.33)]]),
    "bolt": ("Lightning", [[(0.42, 0), (0.9, 0), (0.62, 0.38), (0.92, 0.38), (0.22, 1.2), (0.42, 0.62), (0.1, 0.62)]]),
    "moon": ("Moon", [moon()]),
    "ring": ("Ring", [arc(0, 0, 1, 0, 360, 97)[:-1], arc(0, 0, 0.62, 0, 360, 73)[:-1]]),
    "frame": ("Frame", [[(0, 0), (1.6, 0), (1.6, 0.9), (0, 0.9)], [(0.14, 0.14), (1.46, 0.14), (1.46, 0.76), (0.14, 0.76)]]),
    "square": ("Square frame", [[(0, 0), (1, 0), (1, 1), (0, 1)], [(0.13, 0.13), (0.87, 0.13), (0.87, 0.87), (0.13, 0.87)]]),
    "half": ("Half circle", [arc(0, 0, 1, 180, 360, 60)]),
    "drop": ("Drop", [[(0, -1.7), *arc(0, 0, 1, -36, 216, 80)]]),
    "shield": ("Shield", [[(0, 0), (1, 0), *arc(0, 0.45, 1, 0, 60, 24), *[(1 - x, y) for x, y in arc(0, 0.45, 1, 60, 0, 24)]]]),
    "arch": ("Arch", [[*arc(0, 0, 1, 180, 360, 60), (1, 1.6), (-1, 1.6)]]),
    "cloud": ("Cloud", [cloud()]),
    "note": ("Music note", [[*arc(0.3, 1.45, 0.3, 0, 360, 40, high=0.23)[:-1]], [(1.35, -0.18), (1.35, 0.12), (0.6, 0.28), (0.6, 1.45), (0.42, 1.45), (0.42, 0)]]),
}


def united(rings, close=2.5):
    """One outline around parts that lie over each other, with the holes in them. Drawn large, traced, and made simple again, in the same size and place."""
    import cv2
    every = np.concatenate([np.asarray(ring, float) for ring in rings])
    low, scale = every.min(0), 4000 / np.ptp(every, 0).max()
    count = np.zeros(np.ceil(np.ptp(every, 0)[::-1] * scale).astype(int) + 9, np.int8)
    for ring in rings:      # a hole runs the other way around
        part = np.zeros(count.shape, np.uint8)
        cv2.fillPoly(part, [np.round((np.asarray(ring, float) - low) * scale + 4).astype(np.int32)], 1)
        count += part.astype(np.int8) * (1 if area(ring) > 0 else -1)
    found, _ = cv2.findContours((count > 0).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    return [((cv2.approxPolyDP(ring, close, True).reshape(-1, 2) - 4) / scale + low).tolist() for ring in found if cv2.contourArea(ring) > 60]


def hanging(rings, deep):
    """The same on a string, as over the bed of a baby. ``deep`` is how far the string goes into it."""
    every = np.concatenate([np.asarray(ring, float) for ring in rings])
    low, high = every.min(0), np.ptp(every, 0)[1]
    rings = [((np.asarray(ring, float) - low) / high).tolist() for ring in rings]
    middle = float(np.ptp(every, 0)[0] / high / 2)
    top = min(y for ring in rings for x, y in ring if abs(x - middle) < 0.1)      # a heart has a dent there
    return united([*rings, [(middle - 0.022, -2), (middle + 0.022, -2), (middle + 0.022, top + deep), (middle - 0.022, top + deep)]])


def figure(rings):
    """Its larger side is SIZE long, and it begins at 0."""
    every = np.concatenate([np.asarray(ring, float) for ring in rings])
    low, scale = every.min(0), SIZE / np.ptp(every, 0).max()
    return tidy([((np.asarray(ring, float) - low) * scale).tolist() for ring in rings])


def alphabet(font, characters, *, most=False, unite=False):
    """{letter: [how far it is to the next one, its closed lines]}, in the size of FACE. With ``most`` a few may be missing. ``unite`` letters whose strokes lie over each other."""
    glyphs, names, widths, size = font.getGlyphSet(), font.getBestCmap(), font["hmtx"], 1000 / font["head"].unitsPerEm
    absent = [char for char in characters if ord(char) not in names]
    if absent and not most:
        raise SystemExit(f"the font has no {''.join(absent)}")
    drawn = {char: contours(glyphs, names[ord(char)], size) for char in characters if char not in absent}
    return {char: [round(widths[names[ord(char)]][0] * size), tidy(united(rings, 1.5) if unite and len(rings) > 1 else rings)] for char, rings in drawn.items()}


def main():
    font = TTFont(FACE)
    names, widths = font.getBestCmap(), font["hmtx"]
    letters = {**alphabet(font, CHARACTERS, most=True), **alphabet(TTFont(HEBREW_FACE), HEBREW, unite=True)}
    pygame.init()
    large = pygame.font.Font(str(FACE), font["head"].unitsPerEm)
    pulls = {a + b: large.size(a + b)[0] - large.size(a)[0] - large.size(b)[0] for a in ASCII for b in ASCII}
    flat = {char: [wide, [[value for point in ring for value in point] for ring in rings]] for char, (wide, rings) in letters.items()}
    figures = {key: [name, [[value for point in ring for value in point] for ring in figure(united(rings) if key == "note" else rings)]]
               for key, (name, rings) in FIGURES.items()}
    figures |= {key: [name, [[value for point in ring for value in point] for ring in figure(outlined(draw(letters["\u05e9"][1]) if key == "dreidel" else draw()))]]
                for key, (name, draw) in DRAWINGS.items()}
    figures |= {f"hanging {key}": [f"Hanging {key}", [[value for point in ring for value in point] for ring in figure(hanging(FIGURES[key][1], deep))]] for key, deep in (("moon", 0.04), ("star", 0.2), ("cloud", 0.1), ("heart", 0.2))}

    def lines(table):
        return ",\n".join(f"  {json.dumps(key, ensure_ascii=False)}: {json.dumps(value, separators=(',', ':'))}" for key, value in table.items())
    text = (f'{{\n "space": {widths[names[32]][0]},\n "pulls": {json.dumps({pair: pull for pair, pull in pulls.items() if abs(pull) > 3}, separators=(",", ":"))},\n'
            f' "figures": {{\n{lines(figures)}\n }},\n "letters": {{\n{lines(flat)}\n }}\n}}\n')
    (ASSETS / "forms.json").write_text(text, encoding="utf-8", newline="\n")
    counts = {char: sum(map(len, rings)) for char, (_, rings) in letters.items()}
    print(len(letters), "letters,", max(counts, key=counts.get), "has the most corners:", max(counts.values()), "·", len(figures), "shapes,", len(text) // 1000, "kB")


if __name__ == "__main__":
    main()
