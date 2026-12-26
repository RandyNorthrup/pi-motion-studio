"""Ready shapes, letters and words for the zones of a mapping, as outlines.

An outline is a list of closed lines. A place is lit if an odd number of them runs
around it, so the hole in an O is just one more line. What is lit is always on the
right hand of a line. Here the outlines lie in the unit square, and four corners
bring them to their place on the stage, as they do with a picture.

``scripts/build_forms.py`` makes ``forms.json`` from two typefaces, one of them for Hebrew.
"""

from functools import cache, lru_cache
import json
from pathlib import Path
import re

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W
from .shapes import perspective, pixels, rectangle, through

_DATA = json.loads((Path(__file__).resolve().parent.parent / "assets" / "forms.json").read_text(encoding="utf-8"))
FIGURES = {key: name for key, (name, _) in _DATA["figures"].items()}
LETTERS = frozenset(_DATA["letters"])
MOST_LETTERS = 24
CAPITAL = 700                   # how high a capital letter is, in units of the typeface
WIDEST, HIGHEST = 0.8, 0.4      # of the stage, for something new


def _rings(flat):
    return [np.array(ring, np.float64).reshape(-1, 2) for ring in flat]


def _fitted(rings):
    """(the lines in the unit square, how many times as wide as high they were)"""
    every = np.concatenate(rings)
    low, size = every.min(0), np.maximum(np.ptp(every, 0), 1)
    return tuple((ring - low) / size for ring in rings), float(size[0] / size[1])


_HEBREW = re.compile("[\u05d0-\u05ea](?:.*[\u05d0-\u05ea])?")          # from the first Hebrew letter to the last one
_OTHER = re.compile("[^\\W\u05d0-\u05ea](?:[^\u05d0-\u05ea]*[^\\W\u05d0-\u05ea])?")     # a number, or some words of another language


def shown(text):
    """The letters of a text from left to right, as they stand there. Hebrew is read from the right, but the numbers in it are not."""
    first = next((letter for letter in text if letter.isalpha()), "")
    if _HEBREW.match(first):
        return _OTHER.sub(lambda part: part[0][::-1], text[::-1])
    return _HEBREW.sub(lambda part: shown(part[0]), text) if _HEBREW.search(text) else text


@lru_cache(maxsize=256)
def _set(text):
    """(the lines of some letters, where the next letter begins), in units of the typeface. The letters stand on 0."""
    pen, before, rings = 0.0, "", []
    for letter in shown(text):
        pen += _DATA["pulls"].get(before + letter, 0)
        wide, lines = _DATA["letters"].get(letter, (_DATA["space"], ()))
        rings += [ring + (pen, 0) for ring in _rings(lines)]
        pen, before = pen + wide, letter
    return rings, pen


@lru_cache(maxsize=256)
def word(text):
    """The outline of some letters and its proportion."""
    return _fitted(_set(text)[0])


def measured(text):
    """Left, top, right and bottom of what is lit of a text, in units of the typeface. The letters stand on 0, and ``CAPITAL`` is above them, so below zero."""
    every = np.concatenate(_set(text)[0])
    return *every.min(0).tolist(), *every.max(0).tolist()


def beside(text, points, more):
    """Four corners for ``more`` letters that go on after a text, in the same size and on the same line. None if there is no room, if the text is tilted, or if it is Hebrew, which goes on at the other end."""
    (left, top), (right, high), (end, bottom), (begin, low) = points
    if max(abs(top - high), abs(bottom - low), abs(left - begin), abs(right - end)) > 1e-3 or right <= left or bottom <= top or shown(text + more) != text + more:
        return None
    (rings, pen), (fresh, _) = _set(text), _set(more)
    every, new = np.concatenate(rings), np.concatenate(fresh) + (pen + _DATA["pulls"].get(text[-1] + more[0], 0), 0)
    scale = np.array((right - left, bottom - top)) / np.maximum(np.ptp(every, 0), 1)
    a, b = ((edge - every.min(0)) * scale + (left, top) for edge in (new.min(0), new.max(0)))
    return tuple((round(x, 5), round(y, 5)) for x, y in rectangle(*a.tolist(), *b.tolist())) if b[0] <= 1 and b[1] <= 1 else None


@cache
def figure(key):
    """The outline of a ready shape and its proportion."""
    return _fitted(_rings(_DATA["figures"][key][1]))


def missing(text):
    """The letters of a text that have no outline."""
    return "".join(dict.fromkeys(letter for letter in text if letter != " " and letter not in LETTERS))


def outline(zone):
    """(lines in the unit square, proportion) of a zone that is a ready shape or a text."""
    return word(zone.text) if zone.shape == "text" else figure(zone.figure)


def placed(zone):
    """The lines of such a zone in points of the display."""
    matrix = perspective(pixels(zone.points))
    return [through(matrix, ring) for ring in outline(zone)[0]]


def widened(points, much):
    """Four corners that are so many times as wide, around their middle line, but not wider than the stage."""
    ends = np.asarray(points, np.float64)
    middles = (ends + ends[[1, 0, 3, 2]]) / 2
    wide = np.abs(np.ptp((ends - middles) * much, 0)).max()
    return tuple(map(tuple, (middles + (ends - middles) * min(much, much / wide if wide > 1 else much)).round(5).tolist()))


def corners(proportion, middle=(0.5, 0.45), high=HIGHEST):
    """Four corners on the stage for something new, in its own proportion."""
    wide = high * proportion * SCREEN_H / SCREEN_W
    if wide > WIDEST:
        wide, high = WIDEST, high * WIDEST / wide
    x, y = middle
    return tuple((round(a, 5), round(b, 5)) for a, b in rectangle(x - wide / 2, y - high / 2, x + wide / 2, y + high / 2))
