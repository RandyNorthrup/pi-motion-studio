"""What ready shows are drawn with: lights, shapes, words and ways to move.

The stage is 16 wide and 9 high here, so a circle is as wide as it is high, and
(0, 0) is its upper left corner. A ``Draft`` collects layers and zones; what comes
first lies below. In the end everything passes through the same checks as a
mapping that comes from a phone.

A visual costs far more time than a color. So most shows have one stream of
visuals, and none has more than two. A stream is added to what is below it. On the
dark ground it looks as it always does, and on a letter that has a color already it
is a shimmer. This way one stream does both.
"""

import math
import unicodedata

from .. import forms
from ..checks import Mistake
from ..drive import RAMP
from ..mapping import MOST_ZONES, Mapping, Setlist

WIDE, HIGH = 16, 9
BEAT = 4                    # beats in a bar
EDGE = 0.2                  # how far words stay away from the upper and the lower edge
SPIN_BACK = 5 / 720 * HIGH      # the radius of the little circle for turning to the left


def spot(x, y):
    """A place on the stage as a mapping wants it."""
    return round(x / WIDE, 5), round(y / HIGH, 5)


def turned(points, degrees, x, y):
    """Points turned clockwise around a place."""
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x + (a - x) * cos - (b - y) * sin, y + (a - x) * sin + (b - y) * cos) for a, b in points]


def corners(x, y, wide, high, degrees=0):
    """Four corners around a middle."""
    a, b = wide / 2, high / 2
    return turned([(x - a, y - b), (x + a, y - b), (x + a, y + b), (x - a, y + b)], degrees, x, y)


# -- ways to move ---------------------------------------------------------------------------
# Each one is a function of the middle of a zone, and returns the facts about its path. Times are in bars, or in seconds.
def _time(bars, seconds):
    return {"lap": bars or seconds, "lap_unit": "bars" if bars else "seconds"}


def spin(*, bars=0, seconds=0, lead=0.0, back=False):
    """Turn on the spot. ``back``: to the left. A path knows no such turn, so the zone looks along a circle that nobody can see."""
    def way(x, y):
        circle = [(x + SPIN_BACK * math.sin(math.tau * i / 8), y - SPIN_BACK * (1 - math.cos(math.tau * i / 8))) for i in range(8)]
        path = circle if back else [(x, y), (x, y)]
        return {"path": [spot(*place) for place in path], "way": "loop", "facing": "along" if back else "spin", "lead": lead, **_time(bars, seconds)}
    return way


def through(*places, bars=0, seconds=0, lead=0.0, way="again", curved=False, facing="still"):
    """From where the zone is over these places, given as steps from its middle."""
    def found(x, y):
        return {"path": [spot(x, y), *(spot(x + a, y + b) for a, b in places)], "way": way, "curved": curved, "facing": facing, "lead": lead % 1, **_time(bars, seconds)}
    return found


def sway(across, down=0.0, **time):
    """There and back."""
    return through((across, down), way="back", **time)


def orbit(middle, *, bars=0, seconds=0, lead=0.0, back=False, high=None, facing="still"):
    """Around another place, from where the zone is. ``high``: how high the circle is for its width, to see it from the side."""
    def way(x, y):
        flat = high or 1.0
        far, begin = math.hypot(x - middle[0], (y - middle[1]) / flat), math.atan2((y - middle[1]) / flat, x - middle[0])
        turns = [begin + (-1 if back else 1) * math.tau * i / 12 for i in range(12)]
        return {"path": [spot(middle[0] + far * math.cos(a), middle[1] + far * flat * math.sin(a)) for a in turns], "way": "loop", "facing": facing, "lead": lead % 1, **_time(bars, seconds)}
    return way


def swing(up, degrees, *, bars=0, seconds=0, lead=0.0):
    """Hang from a place that is so far ``up`` (or, below zero, stand on one below), and swing to both sides.

    A zone looks along its path, so it leans like the string. Where it is drawn is one end of the way.
    """
    end = math.radians(degrees)

    def way(x, y):
        path = [(x + abs(up) * (math.sin(end) - math.sin(a)), y + up * (math.cos(a) - math.cos(end))) for a in (end * (1 - i / 4) for i in range(9))]
        return {"path": [spot(*place) for place in path], "way": "back", "facing": "along", "lead": lead % 1, **_time(bars, seconds)}
    way.aside = abs(up) * math.sin(end), up * (1 - math.cos(end))
    return way


# -- what moves a fader or a knob ---------------------------------------------------------------
def pulse(beats, low, high, *, shape="sine", lead=0.0):
    """Up and down with the beat."""
    return {"source": "beat", "shape": shape, "length": beats, "low": low, "high": high, "lead": lead % 1}


def slow(seconds, low=0.0, high=1.0, *, shape="sine", lead=0.0):
    """Up and down in time."""
    return {"source": "time", "shape": shape, "length": seconds, "low": low, "high": high, "lead": lead % 1}


def turns(seconds=0, beats=0, *, lead=0.0, low=0.0, high=1.0):
    """There for half of the time, and gone for the other half. With a ``lead`` of 0.5 it comes when another one has gone."""
    return {"source": "beat" if beats else "time", "shape": "stay", "length": beats or seconds, "low": low, "high": high, "lead": (lead + RAMP) % 1}      # it begins fully there


def music(what, low, high, *, calm=0.6):
    """With the music: "bass", "mid", "treble" or "volume"."""
    return {"source": what, "low": low, "high": high, "calm": calm}


def effect(kind, *knobs, amount=1.0, moves=()):
    """An effect with its knobs. ``moves`` are (which knob, what moves it), where 0 is the amount."""
    many = [None] * (max((which for which, _ in moves), default=-1) + 1)
    for which, move in moves:
        many[which] = move
    return {"kind": kind, "amount": amount, **({"knobs": list(knobs)} if knobs else {}), **({"moves": many} if many else {})}


def fade(*, turn=0.0, dark=0.35, angle=90):
    """A color that slides into another one, ``turn`` of the way around the color wheel, and gets darker, at first downward. On a plain color this costs nothing: it is painted once."""
    return effect("gradient", (angle % 360) / 360, 0.5 + turn, dark)


def ball():
    """A color that is darker toward the edges, so that a flat shape looks round. It costs nothing on a plain color either."""
    return effect("vignette", 0.95, 0.85)


def scene(name, picks, *, every, minutes=0, bars=0, change="melt", seconds=2.5):
    """A part of the evening: some visuals, each for ``every`` seconds or bars. Without a length it stays until somebody goes on."""
    return {"kind": "shuffle", "pool": "picks", "name": name, "picks": [list(pick) for pick in picks], "every": every, "length": bars or minutes * 60 or 600,
            "unit": "bars" if bars else "seconds", "hold": not (bars or minutes), "change": change, "change_seconds": seconds}


# -- words ----------------------------------------------------------------------------------
_PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u00b4": "'", "`": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2013": "-", "\u2014": "-", "\u2212": "-",
                        "\u05f3": "'", "\u05f4": '"', "\u05be": "-", "\u2026": "...", "\u00a0": " ", "\u202f": " ", "\t": " ", "\n": " "})


def cleaned(text):
    """A text with letters that there are outlines for. A phone likes to write curly quotes, and may send an accent as a letter of its own."""
    text = " ".join(unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).translate(_PLAIN)).split())
    for letter in forms.missing(text):
        plain = "".join(each for each in unicodedata.normalize("NFKD", letter) if each in forms.LETTERS)
        invisible = unicodedata.category(letter) in ("Cf", "Mn", "Cc")
        if not plain and not invisible:
            raise Mistake(f"There is no \u201c{letter}\u201d among the letters yet. Please leave it out or write it another way.")
        text = text.replace(letter, plain)
    return " ".join(text.split())


def halves(text):
    """A text as two lines that are about as long. None if it is one word."""
    places = [place for place, letter in enumerate(text) if letter == " "]
    if not places:
        return None

    def longest(place):
        return max(forms.measured(part)[2] - forms.measured(part)[0] for part in (text[:place], text[place + 1:]))
    best = min(places, key=longest)
    return text[:best], text[best + 1:]


def fitted(text, wide, high):
    """How large letters may be, as the height of a capital one, so that a text is not wider than ``wide``, and capitals not higher than ``high``."""
    left, _, right, _ = forms.measured(text)
    return min(high, wide * forms.CAPITAL / max(right - left, 1))


# -- the show itself ---------------------------------------------------------------------------
class Draft:
    """A show while somebody draws it. Every light returns its number, for the zones that it is seen in."""

    def __init__(self, title):
        self.title, self.layers, self.zones, self.setlists, self.effects = title, [], [], {}, []

    # -- lights
    def _layer(self, name, content, *, effects=(), **facts):
        number = f"l{len(self.layers) + 1}"
        self.layers.append({"id": number, "name": name, "content": content, "effects": [{"id": f"e{place + 1}", **each} for place, each in enumerate(effects)], **facts})
        return number

    def color(self, name, color, *effects, **facts):
        """A color, given as "ff8800"."""
        return self._layer(name, {"kind": "color", "name": name, "color": list(bytes.fromhex(color))}, effects=effects, **facts)

    def black(self, name="Dark", **facts):
        return self._layer(name, {"kind": "black"}, **facts)

    def visuals(self, name, *scenes, end="loop", **facts):
        """A stream of visuals. It becomes a setlist that somebody can change later."""
        key = f"{self.title}: {name}"
        self.setlists[key] = {"end": end, "entries": [{"id": f"s{place + 1}", **each} for place, each in enumerate(scenes)]}
        return self._layer(name, {"kind": "setlist", "key": key, "name": key}, **{"blend": "add", **facts})

    # -- places
    def _zone(self, name, lights, shape, points, move=None, middle=None, **facts):
        lights = [lights] if isinstance(lights, str) else list(lights)
        if move:
            aside = getattr(move, "aside", (0, 0))
            points = [(x - aside[0], y - aside[1]) for x, y in points]
            facts |= move(middle[0] - aside[0], middle[1] - aside[1])
        self.zones.append({"id": f"z{len(self.zones) + 1}", "name": name, "layers": lights, "shape": shape, "points": [spot(*place) for place in points], **facts})
        return self

    def everything(self, lights, name="Everything", **facts):
        return self._zone(name, lights, "rectangle", [(0, 0), (WIDE, 0), (WIDE, HIGH), (0, HIGH)], **facts)

    def box(self, name, lights, x, y, wide, high, *, degrees=0, move=None, shape="rectangle", **facts):
        """A rectangle or an ellipse around a middle."""
        return self._zone(name, lights, shape, corners(x, y, wide, high, degrees), move, (x, y), **facts)

    def round(self, name, lights, x, y, size, **facts):
        return self.box(name, lights, x, y, size, size, shape="ellipse", **facts)

    def polygon(self, name, lights, points, *, move=None, middle=None, **facts):
        return self._zone(name, lights, "polygon", points, move, middle or points[0], **facts)

    def flat(self, name, lights, points, **facts):
        """A rectangle that lies in the picture, for example a floor: its four corners, from the upper left one, clockwise."""
        return self._zone(name, lights, "rectangle", points, **facts)

    def figure(self, key, lights, x, y, high, *, wide=0.0, degrees=0, move=None, name="", **facts):
        """One of the ready shapes around a middle, in its own proportion, or as wide as somebody wants."""
        return self._zone(name or forms.FIGURES[key], lights, "figure", corners(x, y, wide or high * forms.figure(key)[1], high, degrees), move, (x, y), figure=key, **{"fit": "cover", **facts})

    def line(self, text, lights, x, y, wide, high, *, name="", degrees=0, move=None, side=0, edge=EDGE, **facts):
        """One line of letters. ``y`` is the middle of its capital letters, and ``high`` how high these are at most.

        ``side`` is -1 to begin at ``x``, 1 to end there, and 0 for the middle. Accents above and tails below stay in the picture.
        """
        size = fitted(text, wide, high) / forms.CAPITAL
        left, top, right, bottom = (edge * size for edge in forms.measured(text))
        begin = x - left if side < 0 else x - right if side > 0 else x - (left + right) / 2
        base = max(edge - top, min(HIGH - edge - bottom, y + size * forms.CAPITAL / 2))
        points = turned([(begin + left, base + top), (begin + right, base + top), (begin + right, base + bottom), (begin + left, base + bottom)], degrees, x, y)
        return self._zone(name or "Text", lights, "text", points, move, (x, y), text=text, **{"fit": "cover", **facts})

    def words(self, text, lights, x, y, wide, high, *, name="Text", gap=0.45, **facts):
        """A text in one line, or in two if its letters are larger then, or if it is too long for one zone."""
        parts = halves(text)
        if parts and all(len(part) <= forms.MOST_LETTERS for part in parts):
            half = min(high / (2 + gap), *(fitted(part, wide, high) for part in parts))
            if len(text) > forms.MOST_LETTERS or half > fitted(text, wide, high) * 1.15:
                step = half * (1 + gap) / 2
                self.line(parts[0], lights, x, y - step, wide, half, name=f"{name} 1", **facts)
                return self.line(parts[1], lights, x, y + step, wide, half, name=f"{name} 2", **facts)
        if len(text) > forms.MOST_LETTERS:
            raise Mistake(f"\u201c{text}\u201d is too long. {forms.MOST_LETTERS} letters fit in a line.")
        return self.line(text, lights, x, y, wide, high, name=name, **facts)

    def quiet(self, dark, x, y, wide, high, name="Quiet place"):
        """A soft dark place under words, so that they can be read on every visual. One of these costs less than a shadow for each word."""
        return self.box(name, dark, x, y, wide, high, shape="ellipse", soft=0.6)

    def shaded(self, text, lights, dark, x, y, wide, high, *, name="Text", **facts):
        """Words with a shadow below them, so that they can be read on every ground. ``dark`` is a black light below theirs."""
        aside = 0.03 + high * 0.03
        self.words(text, dark, x + aside, y + aside, wide, high, name=f"{name}, shadow", edge=EDGE - aside, **facts)
        return self.words(text, lights, x, y, wide, high, name=name, **facts)

    def on_all(self, *effects):
        """Effects for the whole projection."""
        self.effects = [{"id": f"e{place + 1}", **each} for place, each in enumerate(effects)]

    # -- done
    def read(self):
        """(the mapping, {name: setlist}), checked."""
        if len(self.zones) > MOST_ZONES:
            raise Mistake("too many zones")
        return Mapping.read({"layers": self.layers, "zones": self.zones, "effects": self.effects}), {name: Setlist.read(setlist) for name, setlist in self.setlists.items()}
