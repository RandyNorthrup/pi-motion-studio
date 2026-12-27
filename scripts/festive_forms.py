"""The ready shapes for parties and stages, drawn by hand in numbers. ``build_forms.py`` turns them into outlines.

A drawing is a list of parts that are painted one after the other: ``+`` lights a place, ``-`` makes it dark again.
Each part is a closed line, or with a width a stroke with round ends. The unit is about a hundredth of the height,
and y goes down.
"""

import math

import cv2
import numpy as np

FINE = 4000             # points of the canvas on which a drawing is painted
CLOSE = 2.6             # of these points that an outline may be off


def circle(x, y, radius, high=None, count=72):
    turn = np.linspace(0, 2 * math.pi, count, endpoint=False)
    return np.c_[x + radius * np.cos(turn), y + (high or radius) * np.sin(turn)]


def arc(x, y, radius, begin, end, count=40, high=None):
    """Points on a circle, in degrees. 0 is at the right, 90 at the bottom."""
    turn = np.radians(np.linspace(begin, end, count))
    return np.c_[x + radius * np.cos(turn), y + (high or radius) * np.sin(turn)]


def smooth(points, closed=True, fine=12):
    """A soft line through some points, as in a curve of Catmull and Rom."""
    p = np.asarray(points, float)
    count = len(p)
    near = (lambda i: p[i % count]) if closed else (lambda i: p[min(count - 1, max(0, i))])
    t, pieces = (np.arange(fine) / fine)[:, None], []
    for i in range(count if closed else count - 1):
        a, b, c, d = near(i - 1), near(i), near(i + 1), near(i + 2)
        pieces.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3))
    return np.concatenate(pieces if closed else [*pieces, p[-1:]])


def box(left, top, right, bottom):
    return np.array(((left, top), (right, top), (right, bottom), (left, bottom)), float)


def rounded(left, top, right, bottom, radius):
    """A box with round corners."""
    return np.concatenate([arc(x, y, radius, begin, begin + 90, 14) for x, y, begin in
                           ((right - radius, bottom - radius, 0), (left + radius, bottom - radius, 90), (left + radius, top + radius, 180), (right - radius, top + radius, 270))])


def turned(points, angle, around=(0, 0)):
    """The same points, turned clockwise by degrees."""
    a = math.radians(angle)
    return (np.asarray(points, float) - around) @ np.array(((math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a)))) + around


def mirrored(points):
    """The other half of something that is the same on both sides of x = 0."""
    return np.asarray(points, float)[::-1] * (-1, 1)


def moved(points, x, y, size=1.0):
    return np.asarray(points, float) * size + (x, y)


FLAME = smooth([(0, -20), (5, -11), (8.5, -3), (6, 5), (0, 8), (-6, 5), (-8, -2), (-4, -9)])
DROP = smooth([(0, -9), (3.4, -3), (3.6, 1.5), (0, 4.2), (-3.6, 1.5), (-3.4, -3)])


# -- parties ---------------------------------------------------------------------------------------------------
def cake():
    parts = [("+", rounded(-50, 62, 50, 70, 4)), ("+", rounded(-42, 30, 42, 58, 5)), ("+", rounded(-27, 4, 27, 34, 5))]
    for left, right, top, deep in (-42, 42, 36, 9), (-27, 27, 9, 8):
        count = 6 if right > 30 else 4
        wide = (right - left) / count
        line = [(left - 1, top)] + [(left + wide * (i + part), top + (deep if part == 0.5 else 1)) for i in range(count) for part in (0.12, 0.5, 0.88)] + [(right + 1, top)]
        parts.append(("-", smooth(line, False), 2.6))
    for x in -15, 0, 15:
        parts += [("+", box(x - 2.4, -16, x + 2.4, 1)), ("+", moved(DROP, x, -23, 1.25))]
    return parts


def candle():
    return [("+", rounded(-13, 0, 13, 78, 4)), ("+", rounded(-24, 72, 24, 82, 4)), ("-", smooth([(-14, 9), (-7, 8), (-4, 26), (0, 26), (2, 12), (7, 12), (9, 19), (14, 15)], False), 2.6),
            ("+", np.array(((0, -2), (0, -8))), 3), ("+", moved(FLAME, 0, -22, 1.5)), ("-", moved(DROP, 0, -17, 1.1))]


def balloon():
    body = np.concatenate((arc(0, -14, 36, 180, 360, 50, high=37), smooth([(36, -14), (32, 2), (20, 19), (4, 31), (-4, 31), (-20, 19), (-32, 2), (-36, -14)], False)))
    return [("+", body), ("+", np.array(((0, 29), (6, 39), (-6, 39)), float)), ("+", smooth([(0, 38), (4, 50), (-4, 62), (3, 74), (0, 84)], False), 2.2),
            ("-", smooth([(-21, -14), (-20, -25), (-12, -34)], False), 4.5)]


def rings():
    """Two rings that go through each other, one of them with a stone."""
    left, right, high = (-19, 6), (19, 6), math.sqrt(28 ** 2 - 19 ** 2)
    stone = np.array(((-9, -39), (9, -39), (14, -32), (0, -17), (-14, -32)), float) + (-19, 0)
    return [("+", circle(*left, 32)), ("-", circle(*left, 24)), ("weave", [("+", circle(*right, 32)), ("-", circle(*right, 24))], [circle(0, 6 - high, 13)], 2.2),
            ("-", stone, 3.5), ("+", stone), ("-", np.array(((-33, -32), (-5, -32)), float), 1.8)]


def flute(side):
    """A champagne glass that leans to the other one."""
    glass = [("+", smooth([(-11, -46), (11, -46), (10, -14), (4, 0), (-4, 0), (-10, -14)])), ("+", box(-11, -48, 11, -40)), ("-", np.array(((-12, -34), (12, -34)), float), 2.6), ("+", box(-1.7, -2, 1.7, 34)),
             ("+", rounded(-13, 33, 13, 38, 2))]
    return [(sign, moved(turned(part, side * 17), side * -21, 6), *more) for sign, part, *more in glass]


def glasses():
    return [*flute(1), *flute(-1), *[("+", circle(x, y, r)) for x, y, r in ((0, -56, 3.4), (-9, -64, 2.4), (8, -67, 3), (-1, -76, 2.2))]]


def david():
    """The Star of David as two woven triangles."""
    up = np.array([(math.sin(math.radians(120 * i)), -math.cos(math.radians(120 * i))) for i in range(3)])
    crossings = [circle(*(np.array((math.sin(math.radians(a)), -math.cos(math.radians(a)))) * 25.6), 9) for a in (30, 150, 270)]
    return [("+", up * 52), ("-", up * 37), ("weave", [("+", up * -52), ("-", up * -37)], crossings, 2.2)]


def cap():
    board = np.array(((0, -30), (56, -9), (0, 12), (-56, -9)), float)
    return [("+", smooth([(-30, 4), (-29, 24), (-14, 33), (0, 35), (14, 33), (29, 24), (30, 4), (0, 12)])), ("-", board, 4.5), ("+", board), ("-", np.array(((0, -9), (43, -4), (43, 24)), float), 2.4),
            ("+", np.array(((43, 0), (43, 26)), float), 3), ("+", np.array(((40, 27), (46, 27), (49, 45), (37, 45)), float))]


def crown():
    half = [(0, -40), (13, -10), (30, -30), (34, 0), (52, -22), (44, 26)]
    return [("+", np.concatenate((half, mirrored(half)))), ("-", np.array(((-48, 17), (48, 17)), float), 2.6), *[("+", circle(x, y, 4.6)) for x, y in ((0, -44), (30, -34), (-30, -34), (52, -27), (-52, -27))],
            *[("-", moved(((0, -5), (4.5, 0), (0, 5), (-4.5, 0)), x, 7)) for x in (-24, 0, 24)]]


def tiara():
    """A fine crown for the queen of the day: a band, scrolls, and stones."""
    parts = [("+", arc(0, 70, 78, 212, 328, 60), 6)]
    for lean, high in (0, 40), (-18, 28), (18, 28), (-34, 19), (34, 19):
        x, y = arc(0, 70, 78, 270 + lean, 270 + lean, 1)[0]
        wide = 5 + high * 0.1
        for side in -1, 1:
            parts.append(("+", moved(turned(smooth([(side * wide, 0), (side * wide, -high * 0.45), (0, -high)], False), lean), x, y), 2.8))
        parts += [("+", moved(turned(moved(DROP, 0, -high - 1, 0.6 + high * 0.01), lean), x, y)), ("+", moved(turned(circle(0, -high * 0.36, 1.6 + high * 0.05), lean), x, y))]
    return parts


def butterfly():
    upper = smooth([(3, -6), (14, -34), (38, -46), (54, -34), (48, -10), (28, 2), (4, 4)])
    lower = smooth([(4, 4), (26, 4), (42, 14), (38, 34), (24, 44), (12, 32), (4, 14)])
    parts = []
    for wing, hole in (upper, moved(circle(0, 0, 8.5, 6), 38, -30)), (lower, moved(circle(0, 0, 5, 6), 27, 24)):
        parts += [("+", wing), ("+", mirrored(wing)), ("-", hole), ("-", mirrored(hole))]
    parts += [("-", np.array(((3, 3), (40, 3)), float), 2.2), ("-", np.array(((-3, 3), (-40, 3)), float), 2.2), ("-", circle(0, 6, 5.4, 28)), ("+", circle(0, 6, 3.2, 25))]
    for side in -1, 1:
        parts += [("+", smooth([(0, -16), (side * 5, -32), (side * 13, -41)], False), 1.8), ("+", circle(side * 14, -42, 2.4))]
    return parts


def flower():
    petal = smooth([(0, -8), (13, -22), (19, -38), (11, -50), (0, -46), (-11, -50), (-19, -38), (-13, -22)])
    parts = []
    for i in range(5):
        parts += [("-", turned(petal, 72 * i), 3), ("+", turned(petal, 72 * i))]
    return [*parts, *[("-", turned(np.array(((0, -17), (0, -31)), float), 72 * i), 2.4) for i in range(5)], ("-", circle(0, 0, 12)), ("+", circle(0, 0, 8.5))]


def snowflake():
    parts = []
    for i in range(6):
        for line in ((0, 0), (0, -48)), ((0, -30), (11, -41)), ((0, -30), (-11, -41)), ((0, -17), (9, -25)), ((0, -17), (-9, -25)):
            parts.append(("+", turned(np.array(line, float), 60 * i), 4.6))
    return parts


def tree():
    parts = [("+", box(-6, 44, 6, 58))]
    for top, bottom, wide in (12, 47, 40), (-14, 21, 31), (-40, -4, 22):
        tier = np.concatenate((np.array(((0, top),), float), smooth([(wide, bottom - 3), (wide * 0.5, bottom + 2), (0, bottom + 3), (-wide * 0.5, bottom + 2), (-wide, bottom - 3)], False)))
        parts += [("-", tier, 5), ("+", tier)]
    return parts


def menorah():
    """The nine arms of a Hanukkah menorah with their candles. The one in the middle stands higher: it lights the others."""
    parts = [("+", np.array(((0, -10), (0, 58)), float), 5.5), ("+", smooth([(-24, 66), (-16, 58), (0, 55), (16, 58), (24, 66)])), ("+", rounded(-26, 63, 26, 69, 3))]
    for i in range(1, 5):
        parts.append(("+", np.concatenate((((-i * ARM, -2),), arc(0, -2 + 6, i * ARM, 180, 0, 60, high=i * ARM * 0.86), ((i * ARM, -2),))), 4.2))
    for i in range(-4, 5):
        high = -14 if i == 0 else -3
        parts += [("+", rounded(i * ARM - 5, high - 3, i * ARM + 5, high + 2, 1.6)), ("+", box(i * ARM - 2.5, high - 24, i * ARM + 2.5, high - 5))]
    return parts


ARM = 15.5              # between two candles of the menorah


def flames():
    """The nine flames of the menorah, for a zone of the same width above it."""
    return [("+", moved(DROP, i * ARM, -11 if i == 0 else 0, 1.15)) for i in range(-4, 5)]


def pumpkin():
    parts = []
    for x, wide in (-31, 19), (31, 19), (-17, 21), (17, 21), (0, 20):
        parts += [("-", circle(x, 8, wide, 35), 3.4), ("+", circle(x, 8, wide, 35))]
    stem = smooth([(-5, -26), (-4, -36), (4, -45), (11, -42), (5, -34), (6, -26)])
    return [*parts, ("-", stem, 3.4), ("+", stem), ("-", smooth([(-9, -27), (-20, -36), (-30, -30), (-22, -25)]), 3), ("+", smooth([(-9, -27), (-20, -36), (-30, -30), (-22, -25)]))]


def bat():
    half = np.concatenate((((0, -8), (3, -9), (6, -17), (9, -8)), smooth([(9, -8), (16, -11), (30, -24), (58, -19)], False)[1:], smooth([(58, -19), (50, -6), (48, 7)], False)[1:],
                           arc(39, 9, 9, 350, 190, 14), arc(22, 11, 8.5, 350, 190, 14), ((7, 11), (0, 24))))
    return [("+", np.concatenate((half, mirrored(half))))]


def web():
    """A quarter of a spider's web, for the upper left corner."""
    ways = [0, 22.5, 45, 67.5, 90]

    def at(way, far):
        return np.array((math.cos(math.radians(way)), math.sin(math.radians(way)))) * far
    parts = [("+", np.array(((0, 0), at(way, 100))), 1.7) for way in ways]
    t = np.linspace(0, 1, 12)[:, None]
    for far in 28, 45, 62, 79, 96:
        for a, b in zip(ways, ways[1:], strict=False):
            parts.append(("+", (1 - t) ** 2 * at(a, far) + 2 * t * (1 - t) * at((a + b) / 2, far * 0.76) + t ** 2 * at(b, far), 1.5))
    return parts


def firework():
    """Sparks that fly apart, in two rounds, each with a tail."""
    parts = [("+", circle(0, 0, 3.4))]
    for i in range(12):
        near, far, last, thick = (13, 37, 46, 1.9) if i % 2 == 0 else (18, 28, 35, 1.5)
        parts += [("+", turned(np.array(((-0.5, -near), (0.5, -near), (thick, -far), (-thick, -far))), 30 * i)), ("+", turned(circle(0, -last, thick * 1.5), 30 * i))]
    for i in range(12):
        parts.append(("+", turned(circle(0, -24 if i % 2 else -51, 1.3), 30 * i + 15)))
    return parts


# -- holidays with letters --------------------------------------------------------------------------------------
def dreidel(letter):
    """A spinning top with a Hebrew letter on it, which comes as its closed lines."""
    every = np.concatenate([np.asarray(ring, float) for ring in letter])
    low, size = every.min(0), np.ptp(every, 0)
    tip = [np.array(side, float) for side in (((27, 20), (18, 36), (0, 56)), ((0, 56), (-18, 36), (-27, 20)))]
    body = np.concatenate((((-27, -22), (27, -22)), *[smooth(side, False) for side in tip]))
    return [("+", rounded(-4.5, -48, 4.5, -18, 3)), ("+", body), *[("-", (np.asarray(ring, float) - low - size / 2) / size.max() * 34 + (0, 1)) for ring in letter]]


# -- stages ----------------------------------------------------------------------------------------------------
def record():
    """A record with a mark on its label, so that everybody can see how it turns."""
    parts = [("+", circle(0, 0, 50))]
    for far in 42, 34, 26:
        parts += [("-", arc(0, 0, far, 12, 168, 60), 1.6), ("-", arc(0, 0, far, 192, 348, 60), 1.6)]
    return [*parts, ("-", circle(0, 0, 19)), ("+", circle(0, 0, 16.5)), ("-", np.concatenate((arc(0, 0, 13, 200, 340, 24), arc(0, 0, 7, 340, 200, 24)))), ("-", circle(0, 0, 2.6))]


def guitar():
    body = smooth([(-14, -2), (-27, -14), (-33, -8), (-27, 6), (-30, 22), (-38, 36), (-31, 54), (-8, 60), (16, 57), (33, 44), (33, 28), (25, 14), (27, 0), (33, -8), (27, -12), (15, -3)])
    neck, head = np.array(((-4.4, -88), (4.4, -88), (5.4, 12), (-5.4, 12)), float), np.array(((-5.5, -87), (-8, -108), (-1, -116), (9, -110), (6, -87)), float)
    pegs = [("+", circle(-11, y, 2.6)) for y in (-93, -101, -109)]
    whole = [("+", body), ("-", neck, 3.4), ("+", neck), ("+", head), *pegs, *[("-", rounded(-11, y, 11, y + 5.5, 2)) for y in (18, 29)], ("-", rounded(-9, 43, 9, 46.5, 1.5)), ("-", circle(20, 44, 3)), ("-", circle(23, 34, 3))]
    return [(sign, turned(part, 32), *more) for sign, part, *more in whole]


def sax():
    """The bell on the right, the mouthpiece on the left."""
    tube = [("+", np.array(((-44, -46), (-30, -52), (-14, -50)), float), 6), ("+", np.array(((-52, -42), (-42, -47)), float), 9)]
    body = np.concatenate((smooth([(-17, -54), (-9, -52), (4, 14), (9, 28), (18, 32), (26, 26), (28, 12), (30, -4), (24, -18)], False), smooth([(56, -26), (47, -8), (47, 20), (40, 44), (20, 56), (-1, 50), (-10, 34), (-13, 10), (-21, -40)], False)))
    keys = [("-", circle(*place, 3.7)) for place in ((-9, -26), (-6, -12), (-3, 2), (1, 16), (7, 30), (20, 43))]
    return [*tube, ("+", body), *keys, ("+", smooth([(20, -20), (40, -29), (60, -29)], False), 5), *[("+", np.array((a, b), float), 3.4) for a, b in (((-15, -8), (-24, -5)), ((-12, 8), (-21, 11)))],
            *[("+", circle(*place, 4.4)) for place in ((-26, -5), (-23, 12))]]


def palm():
    trunk = np.concatenate((smooth([(-3, -14), (4, 14), (3, 42), (-4, 66)], False), smooth([(8, 66), (12, 42), (11, 14), (4, -14)], False)))
    parts = [("+", trunk)]
    for end, bend, thick in ((-56, -4), (-34, -34), 10), ((-44, 20), (-34, -12), 9), ((-26, -48), (-16, -36), 8.5), ((20, -52), (12, -38), 8.5), ((54, -20), (30, -40), 10), ((50, 14), (36, -14), 9):
        middle = np.array(bend, float)
        way = np.array(end, float) - (0, -16)
        out = np.array((-way[1], way[0])) / np.hypot(*way) * thick
        leaf = smooth([(0, -16), *[(middle + out * 0.75)], end, *[(middle - out * 0.75)]])
        parts += [("-", leaf, 1.8), ("+", leaf)]
    return [*parts, *[("+", circle(x, y, 5)) for x, y in ((-6, -9), (7, -8))]]


def sun():
    ray = np.array(((-9, -33), (9, -33), (0, -52)), float)
    return [("+", circle(0, 0, 27)), *[("+", turned(ray, 30 * i)) for i in range(12)]]


def disco():
    """A mirror ball: rows of tiles that get narrower toward the edge."""
    parts = [("+", circle(0, 0, 46)), ("+", box(-1.6, -74, 1.6, -44)), ("+", rounded(-7, -51, 7, -43, 2))]
    for row in range(-4, 5):
        y = 46 * math.sin(math.radians(row * 20 + 10))
        parts.append(("-", np.array(((-48, y), (48, y)), float), 1.9))
    for column in range(-4, 5):
        wide = 46 * math.sin(math.radians(column * 20))
        parts.append(("-", np.array([(wide * math.cos(math.radians(a)), 46 * math.sin(math.radians(a))) for a in range(-90, 91, 6)]), 1.9))
    return parts


def saw():
    teeth = []
    for i in range(14):
        turn = 360 / 14 * i
        teeth += [turned(((0, -50),), turn)[0], turned(((0, -39),), turn + 2)[0]]
    return [("+", np.array(teeth)), *[("-", turned(np.concatenate((arc(0, 0, 31, 200, 250, 16), arc(0, 0, 22, 250, 200, 16))), 72 * i)) for i in range(5)], ("-", circle(0, 0, 9))]


def garland():
    """Every other flag of a line. A second one, moved by a flag, brings the other color."""
    parts = [("+", box(0, 0, 160, 1.6))]
    return [*parts, *[("+", np.array(((i * 32 + 1, 0), (i * 32 + 15, 0), (i * 32 + 8, 20)), float)) for i in range(5)]]


def boombox():
    parts = [("+", rounded(-56, -22, 56, 36, 6)), ("+", rounded(-42, -42, 42, -18, 8)), ("-", rounded(-35, -35, 35, -20, 3)), ("+", rounded(-56, -22, 56, 36, 6))]
    for x in -33, 33:
        parts += [("-", circle(x, 12, 19)), ("+", circle(x, 12, 16)), ("-", circle(x, 12, 7.5)), ("+", circle(x, 12, 4))]
    return [*parts, ("-", rounded(-11, 0, 11, 16, 2)), *[("+", circle(x, 8, 3.6)) for x in (-5, 5)], ("-", rounded(-50, -16, 50, -11, 2)), *[("-", rounded(x - 3.4, 22, x + 3.4, 28, 1.2)) for x in (-8, 0, 8)]]


def maraca():
    parts = [("+", circle(0, -26, 21, 27)), ("+", rounded(-3.8, -4, 3.8, 50, 3.6)), ("+", circle(0, 50, 5.5)), ("-", np.array(((-24, -34), (24, -34)), float), 2.6), ("-", np.array(((-24, -18), (24, -18)), float), 2.6)]
    return [*parts, *[("-", circle(x, -26, 3)) for x in (-11, 0, 11)]]


def cocktail():
    return [("+", np.array(((-40, -40), (40, -40), (0, 6)), float)), ("-", np.array(((-31, -31), (31, -31)), float), 2.4), ("+", box(-2.2, 0, 2.2, 46)), ("+", rounded(-20, 44, 20, 50, 3)),
            ("-", np.array(((24, -48), (4, -14)), float), 5), ("+", np.array(((26, -52), (3, -13)), float), 2.2), ("-", circle(12, -28, 8.6)), ("+", circle(12, -28, 6.6)), ("-", circle(12, -28, 1.8))]


def piano():
    """An octave of keys."""
    parts = []
    for i in range(7):
        parts.append(("+", rounded(i * 20 + 0.9, 0, i * 20 + 19.1, 84, 2.4)))
    return [*parts, *[("-", box(x - 6.6, -2, x + 6.6, 52)) for x in (20, 40, 80, 100, 120)]]


DRAWINGS = {
    "cake": ("Cake", cake), "candle": ("Candle", candle), "balloon": ("Balloon", balloon), "glasses": ("Champagne", glasses), "rings": ("Rings", rings), "crown": ("Crown", crown), "tiara": ("Tiara", tiara),
    "butterfly": ("Butterfly", butterfly), "flower": ("Flower", flower), "cap": ("Graduation", cap), "david": ("Star of David", david), "menorah": ("Menorah", menorah), "flames": ("Nine flames", flames),
    "dreidel": ("Dreidel", dreidel), "tree": ("Fir tree", tree), "snowflake": ("Snowflake", snowflake), "pumpkin": ("Pumpkin", pumpkin), "bat": ("Bat", bat), "web": ("Web", web), "firework": ("Firework", firework), "sun": ("Sun", sun), "palm": ("Palm tree", palm),
    "garland": ("Garland", garland), "disco": ("Disco ball", disco), "record": ("Record", record), "boombox": ("Boombox", boombox), "guitar": ("Guitar", guitar), "saw": ("Saw blade", saw), "maraca": ("Maraca", maraca),
    "sax": ("Saxophone", sax), "piano": ("Piano keys", piano), "cocktail": ("Cocktail", cocktail),
}


# -- painting --------------------------------------------------------------------------------------------------------
class Canvas:
    """A large black image, and where on it a drawing lies."""

    def __init__(self, parts):
        lit = [part for sign, first, *more in parts for part in (first if sign == "weave" else [(sign, first, *more)]) if part[0] == "+"]
        wide = max((part[2] for part in lit if len(part) > 2), default=0)
        places = np.concatenate([np.asarray(part[1], float) for part in lit])
        self.low, size = places.min(0) - wide, np.ptp(places, 0) + 2 * wide
        self.scale = FINE / size.max()
        self.high, self.wide = np.ceil(size[::-1] * self.scale).astype(int) + 9
        self.image = self.painted(parts)

    def _spots(self, points):
        return np.round((np.asarray(points, float) - self.low) * self.scale).astype(np.int32)

    def painted(self, parts):
        image = np.zeros((self.high, self.wide), np.uint8)
        for sign, first, *more in parts:
            if sign == "weave":
                image = self._woven(image, self.painted(first), *more)
                continue
            light, spots = 255 if sign == "+" else 0, self._spots(first)
            if not more:
                cv2.fillPoly(image, [spots], light)
                continue
            thick = max(1, round(more[0] * self.scale))
            closed = len(first) > 4 and np.hypot(*(np.asarray(first[0]) - first[-1])) < 12
            cv2.polylines(image, [spots], bool(closed), light, thick)
            for spot in spots[0], spots[-1]:
                cv2.circle(image, tuple(map(int, spot)), thick // 2, light, -1)
        return image

    def _woven(self, first, second, crossings, gap):
        """The second lies over the first with a dark gap beside it, but around the ``crossings`` below it."""
        near = np.zeros_like(first)
        for crossing in crossings:
            cv2.fillPoly(near, [self._spots(crossing)], 255)

        def over(low, high):
            beside = cv2.distanceTransform(255 - high, cv2.DIST_L2, 5) < gap * self.scale
            return np.where(high > 0, high, np.where(beside, 0, low)).astype(np.uint8)
        return np.where(near > 0, over(second, first), over(first, second))


def outlined(parts):
    """The closed lines around what a drawing lights."""
    found, _ = cv2.findContours(Canvas(parts).image, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    return [cv2.approxPolyDP(ring, CLOSE, True).reshape(-1, 2).astype(float).tolist() for ring in found if cv2.contourArea(ring) > 60]
