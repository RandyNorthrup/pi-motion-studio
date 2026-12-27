"""The effects that a layer or the whole projection can have, and what they do to a picture.

An effect is a small piece of a shader with up to four knobs, all from 0 to 1.
There are four ways to work, and ``rack.py`` puts as many pieces as possible
into one shader, because every pass over the picture costs time:

* ``color`` gets the color ``c`` of a place ``uv`` and returns another one.
* ``place`` returns where the picture at ``uv`` comes from. A ``shade`` of 0
  leaves a place dark, and has to follow the amount ``m@``.
* ``picture`` looks at several places with ``at(uv)`` and returns a color.
* ``memory`` also sees its own last result, with ``before(uv)``.

In the code, ``k@`` are the knobs of this effect. All can use ``time`` in
seconds, ``beat`` in beats, ``ratio`` (width by height), ``px`` (the size of a
point) and the functions of ``COMMON``. ``alpha`` tells how solid a place is.
A knob for a speed is in ``runs``: ``run@.x`` is then how far that speed has led
until now. With ``time`` times a knob, the picture would race whenever somebody
moves the knob.
"""

from dataclasses import asdict, dataclass, replace
from functools import cached_property

from . import checks
from .drive import Drive

MOST = 6                # effects of a layer, and of the whole projection
KNOBS = 4               # that an effect can have

COMMON = """
float gray(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
vec3 hue(float h) { return clamp(abs(fract(h + vec3(0.0, 0.6667, 0.3333)) * 6.0 - 3.0) - 1.0, 0.0, 1.0); }
vec3 turned(vec3 c, float a) { vec3 w = vec3(0.57735); float s = sin(a), o = cos(a); return c * o + cross(w, c) * s + w * dot(w, c) * (1.0 - o); }
float chance(vec2 p) { p = fract(p * vec2(0.1031, 0.1137)); p += dot(p, p.yx + 33.33); return fract((p.x + p.y) * p.x * 17.31); }
vec2 fold(vec2 p) { return 1.0 - abs(fract(p * 0.5) * 2.0 - 1.0); }
vec2 rolled(vec2 p, float a) { float s = sin(a), o = cos(a); return vec2(o * p.x - s * p.y, s * p.x + o * p.y); }
float pick(float k, float n) { return min(floor(k * n), n - 1.0); }
float every(float k) { return exp2(pick(k, 6.0) - 2.0); }
float hit(float length, float fall) { return exp2(-fract(beat / length) * length * mix(14.0, 1.0, fall)); }
"""
EVERY = "¼ beat", "½ beat", "Beat", "2 beats", "4 beats", "8 beats"      # what ``every`` makes of a knob


@dataclass(frozen=True)
class Knob:
    label: str
    start: float = 0.5
    options: tuple = ()     # names, if the knob only has steps
    turn: tuple = ()        # an angle: how many degrees it is at 0 and at 1

    def option(self, value):
        """The number of the step that a knob is on."""
        return min(len(self.options) - 1, int(value * len(self.options)))


@dataclass(frozen=True)
class Kind:
    title: str
    group: str
    about: str
    way: str                # color, place, picture or memory
    knobs: tuple
    code: str
    pad: bool = False       # whether the first two knobs are a place in the picture
    lively: bool = False    # whether it moves although the picture does not
    clear: bool = False     # whether it makes parts of the picture clear
    below: bool = False     # whether one only sees something of it if there is a layer below
    runs: tuple = ()        # up to two knobs that are a speed: (which, and where it stands still)

    def spoken(self, number, value):
        """Where the amount (0) or a knob (from 1) is, for people."""
        knob = self.knobs[number - 1] if number else None
        if knob and knob.turn:
            return f"{round(knob.turn[0] + (knob.turn[1] - knob.turn[0]) * value)}°"
        return knob.options[knob.option(value)] if knob and knob.options else f"{value * 100:.0f}%"


ROUND, BOTH_WAYS = (0, 360), (-180, 180)
ANGLES = {"Hue": ROUND, "Angle": ROUND, "Turn": BOTH_WAYS}      # what a knob with such a name is, unless it says something else


def _knob(label, start=0.5, options=(), turn=None):
    return Knob(label, start, options, ANGLES.get(label, ()) if turn is None else turn)


def _knobs(*wanted):
    return tuple(_knob(*(one if isinstance(one, tuple) else (one,))) for one in wanted)


COLOR, LIGHT, BEND, MIRROR, RETRO, TIME, BEAT, CUT = GROUPS = "Color", "Blur and light", "Bend", "Mirror and repeat", "Retro", "Trails", "Beat", "Cut out"
MIDDLE = ("Across", 0.5), ("Down", 0.5)

KINDS = {
    # -- color ----------------------------------------------------------------------------------------
    "hue": Kind("Hue", COLOR, "Turns all colors around the color wheel.", "color", _knobs(("Hue", 0.33), ("Saturation", 0.5), ("Drift", 0.0)),
                "c = mix(vec3(gray(c)), c, k@.y * 2.0); return clamp(turned(c, 6.2832 * (k@.x + run@.x * 0.5)), 0.0, 1.0);", lively=True, runs=((2, 0),)),
    "levels": Kind("Levels", COLOR, "Brightness, contrast and the middle tones.", "color", _knobs(("Brightness", 0.5), ("Contrast", 0.8), ("Middle", 0.5)),
                   "return pow(clamp((c - 0.5) * exp2(k@.y * 4.0 - 2.0) + k@.x, 0.0, 1.0), vec3(exp2((0.5 - k@.z) * 4.0)));"),
    "tint": Kind("One color", COLOR, "The whole picture in one color.", "color", _knobs(("Hue", 0.05), ("Saturation", 0.8), ("Light", 0.6)),
                 "float g = gray(c); return min(mix(vec3(1.0), hue(k@.x), k@.y) * g * k@.z * 2.5 + max(0.0, g - 0.7) * 0.8, 1.0);"),
    "duotone": Kind("Two colors", COLOR, "One color for the dark parts, another for the bright ones.", "color", _knobs(("Dark", 0.7, (), ROUND), ("Bright", 0.1, (), ROUND), ("Contrast", 0.5)),
                    "float g = smoothstep(0.5 - 0.5 * (1.0 - k@.z), 0.5 + 0.5 * (1.0 - k@.z) + 0.01, gray(c)); return mix(hue(k@.x) * 0.4, hue(k@.y), g);"),
    "heat": Kind("Heat", COLOR, "Colors by brightness, like a thermal camera.", "color", _knobs(("Palette", 0.0, ("Fire", "Ice", "Acid", "Rainbow")), ("Shift", 0.0), ("Drift", 0.0)),
                 """float g = gray(c), p = pick(k@.x, 4.0), s = fract(g * 0.98 + k@.y + run@.x * 0.4); vec3 fire = clamp(vec3(s * 3.0, s * 3.0 - 1.0, s * 3.0 - 2.0), 0.0, 1.0);
                 return p < 0.5 ? fire : p < 1.5 ? fire.zyx : p < 2.5 ? vec3(fire.y, sqrt(s), 0.6 * fire.z + 0.3 * s) : hue(s) * min(1.0, g * 3.0);""", lively=True, runs=((2, 0),)),
    "invert": Kind("Negative", COLOR, "Dark becomes bright, and each color its opposite.", "color", (), "return 1.0 - c;"),
    "posterize": Kind("Poster", COLOR, "Only a few steps of each color.", "color", _knobs(("Steps", 0.2), ("Saturation", 0.65)),
                      "float n = 1.0 + floor(k@.x * 10.0); c = mix(vec3(gray(c)), c, k@.y * 2.0); return clamp(floor(c * n + 0.5) / n, 0.0, 1.0);"),
    "stencil": Kind("Stencil", COLOR, "Only black and one color, cut at a brightness.", "color", _knobs(("Cut", 0.35), ("Softness", 0.1), ("Hue", 0.0), ("Saturation", 0.0)),
                    "return mix(vec3(1.0), hue(k@.z), k@.w) * smoothstep(k@.x - k@.y * 0.5 - 0.005, k@.x + k@.y * 0.5 + 0.005, gray(c));"),
    "solarize": Kind("Solarize", COLOR, "The brightest parts turn dark again.", "color", _knobs(("Turning point", 0.5),),
                     "vec3 t = vec3(clamp(k@.x, 0.05, 0.95)); return mix(c / t, (1.0 - c) / (1.0 - t), step(t, c));"),
    "swap": Kind("Swap colors", COLOR, "Red, green and blue change places.", "color", _knobs(("Order", 0.2, ("GBR", "BRG", "GRB", "BGR", "RBG")),),
                 "float p = pick(k@.x, 5.0); return p < 0.5 ? c.gbr : p < 1.5 ? c.brg : p < 2.5 ? c.grb : p < 3.5 ? c.bgr : c.rbg;"),
    "rainbow": Kind("Rainbow", COLOR, "Bands of all colors run over the picture.", "color", _knobs(("Angle", 0.12), ("Size", 0.4), ("Speed", 0.3)),
                    "return min(hue(dot(uv - 0.5, vec2(cos(k@.x * 6.2832) * ratio, sin(k@.x * 6.2832))) * (3.2 - 3.0 * k@.y) - run@.x * 0.8) * gray(c) * 1.8, 1.0);", lively=True, runs=((2, 0),)),
    "vignette": Kind("Vignette", COLOR, "Darker towards the edges.", "color", _knobs(("Size", 0.75), ("Softness", 0.6)),
                     "float d = length((uv - 0.5) * vec2(min(ratio, 1.4), 1.0)) * 1.4, s = 0.1 + k@.x * 1.1; return c * (1.0 - smoothstep(s * (1.0 - k@.y), s + 0.02, d));"),
    "gradient": Kind("Gradient", COLOR, "The color slides into another one and gets darker, from one side to the other.", "color", _knobs(("Angle", 0.25), ("Hue", 0.42, (), BOTH_WAYS), ("Darkness", 0.35)),
                     "vec2 d = vec2(cos(k@.x * 6.2832), sin(k@.x * 6.2832)); float s = smoothstep(0.0, 1.0, 0.5 + dot(uv - 0.5, d) / (abs(d.x) + abs(d.y))); return clamp(turned(c, 6.2832 * (k@.y - 0.5) * s), 0.0, 1.0) * (1.0 - k@.z * s);"),
    "mono": Kind("Black and white", COLOR, "No colors at all.", "color", _knobs(("Contrast", 0.5),), "return vec3(clamp((gray(c) - 0.5) * exp2(k@.x * 4.0 - 2.0) + 0.5, 0.0, 1.0));"),
    "neon": Kind("Neon", COLOR, "Strong colors on black.", "color", _knobs(("Strength", 0.5), ("Darkness", 0.4)),
                 "float g = gray(c), m = max(c.r, max(c.g, c.b)); return clamp(mix(vec3(g), c, 1.0 + k@.x * 3.0) * smoothstep(0.0, 0.05 + k@.y, m) * 1.2, 0.0, 1.0);"),
    # -- blur and light ---------------------------------------------------------------------------------
    "blur": Kind("Blur", LIGHT, "Out of focus.", "picture", _knobs(("Size", 0.35),),
                 """vec2 r = vec2(1.0 / ratio, 1.0) * (k@.x * k@.x * 0.06 + 0.001), s = r * 0.7, q = r * 0.45; vec3 c = at(uv) * 2.0;
                 c += at(uv + vec2(s.x, s.y)) + at(uv + vec2(-s.x, s.y)) + at(uv + vec2(s.x, -s.y)) + at(uv - s);
                 return (c + (at(uv + vec2(q.x, 0.0)) + at(uv - vec2(q.x, 0.0)) + at(uv + vec2(0.0, q.y)) + at(uv - vec2(0.0, q.y))) * 1.5) / 12.0;"""),
    "glow": Kind("Glow", LIGHT, "Bright parts shine into what is around them.", "picture", _knobs(("Size", 0.4), ("From", 0.35), ("Strength", 0.5)),
                 """vec2 r = vec2(1.0 / ratio, 1.0) * (0.004 + k@.x * 0.06), s = r * 0.7; vec3 g = max(at(uv + s) - k@.y, 0.0) + max(at(uv - s) - k@.y, 0.0);
                 g += max(at(uv + vec2(s.x, -s.y)) - k@.y, 0.0) + max(at(uv + vec2(-s.x, s.y)) - k@.y, 0.0) + max(at(uv + vec2(r.x * 0.4, 0.0)) - k@.y, 0.0);
                 g += max(at(uv - vec2(r.x * 0.4, 0.0)) - k@.y, 0.0) + max(at(uv + vec2(0.0, r.y * 0.4)) - k@.y, 0.0) + max(at(uv - vec2(0.0, r.y * 0.4)) - k@.y, 0.0);
                 return min(at(uv) + g * k@.z * 0.7, 1.0);"""),
    "sharpen": Kind("Sharpen", LIGHT, "Fine lines stand out.", "picture", _knobs(("Strength", 0.5),),
                    """vec3 c = at(uv); vec2 p = px * 1.3; vec3 n = at(uv + vec2(p.x, 0.0)) + at(uv - vec2(p.x, 0.0)) + at(uv + vec2(0.0, p.y)) + at(uv - vec2(0.0, p.y));
                    return clamp(c + (c * 4.0 - n) * k@.x * 1.5, 0.0, 1.0);"""),
    "edges": Kind("Outlines", LIGHT, "Only the outlines, in their own colors or in one.", "picture", _knobs(("Width", 0.3), ("Strength", 0.5), ("Color", 0.0, ("Own", "One")), ("Hue", 0.5)),
                  """vec2 p = px * (0.7 + k@.x * 4.0); vec3 a = at(uv + p) - at(uv - p), b = at(uv + vec2(p.x, -p.y)) - at(uv + vec2(-p.x, p.y));
                  vec3 e = sqrt(a * a + b * b) * (0.8 + k@.y * 5.0); return min(k@.z < 0.5 ? e : hue(k@.w) * gray(e) * 1.6, 1.0);"""),
    "emboss": Kind("Relief", LIGHT, "As if the picture were pressed into metal.", "picture", _knobs(("Angle", 0.12), ("Depth", 0.5), ("Color", 0.3)),
                   """vec2 d = vec2(cos(k@.x * 6.2832), sin(k@.x * 6.2832)) * px * 1.6; float e = gray(at(uv - d) - at(uv + d)) * (1.0 + k@.y * 6.0);
                   return clamp(mix(vec3(0.45), at(uv), k@.z) + e, 0.0, 1.0);"""),
    "streak": Kind("Streaks", LIGHT, "Blurred in one direction.", "picture", _knobs(("Angle", 0.0), ("Length", 0.4), ("Light", 0.3)),
                   """vec2 d = vec2(cos(k@.x * 6.2832) / ratio, sin(k@.x * 6.2832)) * k@.y * 0.045; vec3 c = at(uv) + at(uv + d) + at(uv - d) + at(uv + d * 2.0) + at(uv - d * 2.0);
                   return min((c + at(uv + d * 3.0) + at(uv - d * 3.0)) * (0.143 + k@.z * 0.12), 1.0);"""),
    "rays": Kind("Rays", LIGHT, "Light streams out of one place.", "picture", _knobs(*MIDDLE, ("Length", 0.5), ("Light", 0.4)),
                 """vec2 d = (k@.xy - uv) * k@.z * 0.11; vec3 c = at(uv), s = c; float w = 1.0; vec2 p = uv;
                 for (int i = 0; i < 7; i++) { p += d; w *= 0.86; s += at(p) * w; } return min(s * (0.2 + k@.w * 0.3), 1.0);""", pad=True),
    # -- bend ----------------------------------------------------------------------------------------------
    "waves": Kind("Waves", BEND, "The picture sways like water.", "place", _knobs(("Size", 0.6), ("Strength", 0.35), ("Speed", 0.4)),
                  "float f = 40.0 - k@.x * 37.0; return uv + sin(uv.yx * f + run@.x * vec2(6.0, 4.7)) * k@.y * vec2(0.09, 0.13);", lively=True, runs=((2, 0),)),
    "ripple": Kind("Ripples", BEND, "Rings run out of one place.", "place", _knobs(*MIDDLE, ("Size", 0.5), ("Strength", 0.4)),
                   "vec2 p = (uv - k@.xy) * vec2(ratio, 1.0); float d = length(p) + 0.0001; return uv + p / d * sin(d * (70.0 - k@.z * 60.0) - time * 5.0) * k@.w * 0.08;", pad=True, lively=True),
    "twirl": Kind("Twirl", BEND, "Turns the middle further than the edge.", "place", _knobs(*MIDDLE, ("Turn", 0.7, (), (-516, 516)), ("Size", 0.7)),
                  """vec2 p = (uv - k@.xy) * vec2(ratio, 1.0); float d = max(0.0, 1.0 - length(p) / (0.05 + k@.w));
                  return k@.xy + rolled(p, d * d * (k@.z - 0.5) * 18.0) / vec2(ratio, 1.0);""", pad=True),
    "bulge": Kind("Bulge", BEND, "A lens that swells or pinches the picture.", "place", _knobs(*MIDDLE, ("Swell", 0.8), ("Size", 0.7)),
                  """vec2 p = (uv - k@.xy) * vec2(ratio, 1.0); float d = min(1.0, length(p) / (0.05 + k@.w)), s = (k@.z - 0.5) * 1.8;
                  return k@.xy + p * mix(1.0 - s, 1.0, d * d * (3.0 - 2.0 * d)) / vec2(ratio, 1.0);""", pad=True),
    "tunnel": Kind("Tunnel", BEND, "A flight through a tube that shows the picture.", "place", _knobs(("Speed", 0.6), ("Twist", 0.5), ("Pieces", 0.3), ("Depth", 0.4)),
                   """vec2 p = (uv - 0.5) * vec2(ratio, 1.0); float d = length(p) + 0.001, a = atan(p.y, p.x) / 6.2832; shade *= mix(1.0, smoothstep(0.0, 0.18, d), m@);
                   float t = (0.1 + k@.w * 0.35) / d; return fold(vec2(a * 2.0 * (1.0 + floor(k@.z * 5.0)) + t * (k@.y - 0.5), t + run@.x * 2.0));""", lively=True, runs=((0, 0.5),)),
    "ball": Kind("Ball", BEND, "The picture on a ball that turns.", "place", _knobs(("Size", 0.7), ("Speed", 0.6), ("Tilt", 0.5)),
                 """vec2 p = (uv - 0.5) * vec2(ratio, 1.0) / (0.1 + k@.x * 0.5); float d = dot(p, p); shade *= mix(1.0, smoothstep(1.0, 0.96, d), m@); float z = sqrt(max(0.0, 1.0 - d));
                 vec2 q = rolled(vec2(p.y, z), (k@.z - 0.5) * 2.4); shade *= mix(1.0, 0.35 + 0.65 * z, m@); return fold(vec2(atan(p.x, q.y) / 3.1416 + run@.x, 0.5 + asin(clamp(q.x, -1.0, 1.0)) / 3.1416));""", lively=True, runs=((1, 0.5),)),
    "liquid": Kind("Liquid", BEND, "Flows like oil on water.", "place", _knobs(("Strength", 0.4), ("Size", 0.5), ("Speed", 0.35)),
                   """vec2 p = uv * (14.0 - k@.y * 11.0); float t = run@.x * 2.0; p += sin(p.yx * 1.3 + t) * 0.7; p += sin(p.yx * 1.9 - t * 1.3) * 0.5;
                   return uv + (sin(p + t * 0.5) + cos(p.yx)) * k@.x * 0.05;""", lively=True, runs=((2, 0),)),
    "tilt": Kind("Tilt", BEND, "The picture as a wall that leans in space.", "place", _knobs(("Sideways", 0.75), ("Forward", 0.5), ("Zoom", 0.45)),
                 "vec2 p = (uv - 0.5) * (1.9 - k@.z * 1.8), t = (k@.xy - 0.5) * 1.9; return fold(p / max(0.08, 1.0 + dot(p, t)) + 0.5);", pad=True),
    "stretch": Kind("Stretch", BEND, "From one line on, the picture is drawn out into stripes.", "place", _knobs(("Line", 0.5), ("Side", 0.0, ("Right", "Left", "Down", "Up"))),
                    "float p = pick(k@.y, 4.0); return p < 0.5 ? vec2(min(uv.x, k@.x), uv.y) : p < 1.5 ? vec2(max(uv.x, k@.x), uv.y) : p < 2.5 ? vec2(uv.x, min(uv.y, k@.x)) : vec2(uv.x, max(uv.y, k@.x));"),
    "steps": Kind("Stairs", BEND, "Rows that are moved a little further each.", "place", _knobs(("Rows", 0.4), ("Shift", 0.6), ("Direction", 0.0, ("Across", "Down"))),
                  """float n = 2.0 + floor(k@.x * 22.0); vec2 q = k@.z < 0.5 ? uv : uv.yx; q.x = q.x + (floor(q.y * n) / n - 0.5) * (k@.y - 0.5) * 3.0;
                  q = fold(q); return k@.z < 0.5 ? q : q.yx;"""),
    # -- mirror and repeat -----------------------------------------------------------------------------------
    "mirror": Kind("Mirror", MIRROR, "One half of the picture on both sides.", "place", _knobs(("Kind", 0.0, ("Left", "Right", "Top", "Bottom", "All four")), ("Line", 0.5)),
                   """float p = pick(k@.x, 5.0), m = k@.y; vec2 d = abs(uv - m); return p < 0.5 ? vec2(m - d.x, uv.y) : p < 1.5 ? vec2(m + d.x, uv.y)
                   : p < 2.5 ? vec2(uv.x, m - d.y) : p < 3.5 ? vec2(uv.x, m + d.y) : m - d;"""),
    "kaleido": Kind("Kaleidoscope", MIRROR, "Pieces of the picture around a middle.", "place", _knobs(*MIDDLE, ("Pieces", 0.35), ("Turn", 0.5)),
                    """vec2 p = (uv - 0.5) * vec2(ratio, 1.0); float d = length(p), w = 3.1416 / (2.0 + floor(k@.z * 11.0)), a = abs(mod(atan(p.y, p.x) + 6.2832, 2.0 * w) - w);
                    return fold(k@.xy + rolled(vec2(d, 0.0), a + (k@.w - 0.5) * 6.2832) / vec2(ratio, 1.0));""", pad=True),
    "tiles": Kind("Tiles", MIRROR, "The picture many times, side by side.", "place", _knobs(("Across", 0.3), ("Down", 0.3), ("Mirrored", 0.9, ("No", "Yes"))),
                  "vec2 p = uv * (1.0 + floor(k@.xy * 9.0)); return k@.z < 0.5 ? fract(p) : fold(p);", pad=True),
    "facets": Kind("Facets", MIRROR, "Mirrors within mirrors, like a cut stone.", "place", _knobs(("Size", 0.4), ("Angle", 0.35, (), (23, 115)), ("Turn", 0.5)),
                   """vec2 p = rolled((uv - 0.5) * vec2(ratio, 1.0), (k@.z - 0.5) * 6.2832); float s = 0.1 + k@.x * 0.4, a = 0.4 + k@.y * 1.6;
                   p = rolled(abs(p) - s, a); p = rolled(abs(p) - s * 0.6, a); p = abs(p) - s * 0.35; return fold(p / vec2(ratio, 1.0) + 0.5);"""),
    "move": Kind("Move", MIRROR, "Moves, turns and zooms the picture.", "place", _knobs(*MIDDLE, ("Zoom", 0.6), ("Turn", 0.53)),
                 "vec2 p = rolled((uv - 0.5) * vec2(ratio, 1.0), (k@.w - 0.5) * 6.2832) * exp2((0.5 - k@.z) * 5.0); return fold(p / vec2(ratio, 1.0) + 1.0 - k@.xy);", pad=True),
    "scroll": Kind("Scroll", MIRROR, "The picture runs by without end.", "place", _knobs(("Across", 0.6), ("Down", 0.5)), "return fold(uv - run@ * 1.2);", pad=True, lively=True, runs=((0, 0.5), (1, 0.5))),
    "slices": Kind("Slices", MIRROR, "Strips that run against each other.", "place", _knobs(("Strips", 0.4), ("Shift", 0.3), ("Speed", 0.3), ("Direction", 0.0, ("Across", "Down"))),
                   """vec2 q = k@.w < 0.5 ? uv : uv.yx; float n = 2.0 + floor(k@.x * 22.0); q.x += (mod(floor(q.y * n), 2.0) * 2.0 - 1.0) * (k@.y * 0.5 + run@.x * 0.4);
                   q = fold(q); return k@.w < 0.5 ? q : q.yx;""", lively=True, runs=((2, 0),)),
    "spin": Kind("Spin", MIRROR, "Turns around and around.", "place", _knobs(("Speed", 0.6), ("Zoom", 0.55)),
                 "return fold(rolled((uv - 0.5) * vec2(ratio, 1.0), run@.x * 5.0) * exp2((0.5 - k@.y) * 4.0) / vec2(ratio, 1.0) + 0.5);", lively=True, runs=((0, 0.5),)),
    # -- retro ---------------------------------------------------------------------------------------------------
    "pixels": Kind("Pixels", RETRO, "Large squares instead of points.", "place", _knobs(("Size", 0.3),), "vec2 g = vec2(ratio, 1.0) * floor(120.0 * exp2(-k@.x * 5.0) + 2.0); return (floor(uv * g) + 0.5) / g;"),
    "dots": Kind("Print dots", RETRO, "Dots of different sizes, like in a newspaper.", "picture", _knobs(("Size", 0.4), ("Angle", 0.12), ("Color", 0.9, ("No", "Yes"))),
                 """vec2 g = vec2(ratio, 1.0) * (90.0 - k@.x * 78.0); vec2 p = rolled((uv - 0.5) * g, k@.y * 6.2832), m = floor(p) + 0.5; vec3 c = at(rolled(m, -k@.y * 6.2832) / g + 0.5);
                 float s = sqrt(gray(c)) * 0.78, d = 1.0 - smoothstep(s - 0.12, s + 0.12, length(p - m)); return k@.z < 0.5 ? vec3(d) : min(c * 1.4, 1.0) * d;"""),
    "led": Kind("LED wall", RETRO, "Round lamps with dark gaps.", "picture", _knobs(("Size", 0.4), ("Lamp", 0.6), ("Light", 0.5)),
                """vec2 g = vec2(ratio, 1.0) * floor(100.0 - k@.x * 86.0), p = uv * g, m = floor(p) + 0.5; float d = length(p - m), s = 0.12 + k@.y * 0.42;
                return min(at(m / g) * (1.0 - smoothstep(s - 0.1, s + 0.1, d)) * (0.8 + k@.z * 1.6), 1.0);"""),
    "lines": Kind("Scan lines", RETRO, "Dark lines run over the picture.", "color", _knobs(("Lines", 0.5), ("Strength", 0.6), ("Roll", 0.3)),
                  "float y = uv.y * (240.0 - k@.x * 220.0) - run@.x * 12.0; return c * (1.0 - k@.y * (0.5 + 0.5 * cos(y * 6.2832)));", lively=True, runs=((2, 0),)),
    "tube": Kind("Old TV", RETRO, "A bent screen with lines and colored edges.", "picture", _knobs(("Bend", 0.4), ("Lines", 0.5), ("Colors", 0.4)),
                 """vec2 p = uv - 0.5; p *= 1.0 + dot(p, p) * k@.x * 0.9; vec2 q = p + 0.5, o = p * k@.z * 0.03; float inside = step(max(abs(p.x), abs(p.y)), 0.5);
                 vec3 c = vec3(at(q + o).r, at(q).g, at(q - o).b); return c * inside * (1.0 - k@.y * 0.6 * (0.5 + 0.5 * cos(q.y * 6.2832 * 110.0))) * (1.0 - dot(p, p) * 0.7);"""),
    "split": Kind("Color split", RETRO, "Red and blue leave the picture on both sides.", "picture", _knobs(("Distance", 0.35), ("Angle", 0.0), ("Wobble", 0.0)),
                  """float a = k@.y * 6.2832 + sin(time * 3.0) * k@.z * 3.0; vec2 d = vec2(cos(a) / ratio, sin(a)) * k@.x * k@.x * 0.16;
                  return vec3(at(uv + d).r, at(uv).g, at(uv - d).b);""", lively=True),
    "glitch": Kind("Glitch", RETRO, "Blocks jump, and colors slip.", "picture", _knobs(("Strength", 0.4), ("Blocks", 0.4), ("Speed", 0.5)),
                   """float t = floor(time * 2.0 + run@.x * 22.0), n = 3.0 + floor(k@.y * 28.0), row = floor(uv.y * n); float a = chance(vec2(row, t)), b = chance(vec2(row + 7.0, t * 1.7));
                   float s = step(1.0 - k@.x * 0.8, a) * (b - 0.5) * 0.5 * k@.x; vec2 p = vec2(fold(vec2(uv.x + s, 0.0)).x, uv.y); float o = s * 0.12 + 0.004 * k@.x;
                   return vec3(at(p + vec2(o, 0.0)).r, at(p).g, at(p - vec2(o, 0.0)).b);""", lively=True, runs=((2, 0),)),
    "film": Kind("Old film", RETRO, "Grain, flicker and scratches.", "color", _knobs(("Grain", 0.4), ("Flicker", 0.3), ("Scratches", 0.4), ("Brown", 0.5)),
                 """float t = floor(time * 18.0); float g = chance(uv * 431.0 + t) - 0.5, x = chance(vec2(t, 3.0)), l = step(abs(uv.x - x), 0.0015) * step(1.0 - k@.z, chance(vec2(t, 9.0)));
                 c = mix(c, vec3(1.1, 0.88, 0.62) * gray(c), k@.w); return clamp(c * (1.0 - k@.y * 0.6 * chance(vec2(t, 1.0))) + g * k@.x * 0.6 + l * 0.5, 0.0, 1.0);""", lively=True),
    "tape": Kind("Video tape", RETRO, "Wavy edges, noise and bleeding colors.", "picture", _knobs(("Wobble", 0.4), ("Noise", 0.4), ("Bleed", 0.5)),
                 """float t = floor(time * 24.0), y = uv.y; float w = (chance(vec2(floor(y * 90.0), t)) - 0.5) * 0.012 + sin(y * 9.0 + time * 2.0) * 0.006;
                 float band = smoothstep(0.08, 0.0, abs(fract(y - time * 0.11) - 0.5)); vec2 p = uv + vec2(w * k@.x * 2.0 + band * k@.x * 0.03, 0.0); vec2 b = vec2(k@.z * 0.014, 0.0);
                 vec3 c = at(p), s = (at(p + b) + at(p - b)) * 0.5; c = s + gray(c - s); return clamp(c + (chance(uv * 317.0 + t) - 0.5) * k@.y * (0.25 + band), 0.0, 1.0);""", lively=True),
    "hatching": Kind("Hatching", RETRO, "Drawn with strokes, closer where it is dark.", "color", _knobs(("Size", 0.4), ("Paper", 0.0, ("Black", "White")), ("Color", 0.9, ("No", "Yes"))),
                     """vec2 p = uv * vec2(ratio, 1.0) * (110.0 - k@.x * 90.0); float g = gray(c), a = abs(fract((p.x + p.y)) - 0.5) * 2.0, b = abs(fract((p.x - p.y)) - 0.5) * 2.0;
                     float s = max(step(a, g * 1.5), step(b, g * 1.5 - 0.6)); vec3 ink = k@.z < 0.5 ? vec3(1.0) : min(c / (g + 0.05), 1.0);
                     return k@.y < 0.5 ? ink * s : mix(1.0 - ink * 0.9, vec3(1.0), s);"""),
    "comic": Kind("Comic", RETRO, "Flat colors with black outlines.", "picture", _knobs(("Lines", 0.5), ("Colors", 0.3)),
                  """vec2 p = px * 1.4; vec3 c = at(uv), a = at(uv + p) - at(uv - p), b = at(uv + vec2(p.x, -p.y)) - at(uv + vec2(-p.x, p.y)); float n = 2.0 + floor(k@.y * 8.0);
                  c = clamp(mix(vec3(gray(c)), c, 1.5), 0.0, 1.0); return floor(c * n + 0.5) / n * (1.0 - smoothstep(0.55 - k@.x * 0.5, 0.75 - k@.x * 0.5, length(a) + length(b)));"""),
    # -- trails ------------------------------------------------------------------------------------------------------
    "trails": Kind("Trails", TIME, "Light stays for a while where it has been.", "memory", _knobs(("Length", 0.5),), "return max(c, before(uv) * lasting(k@.x) - 0.004);"),
    "echo": Kind("Feedback", TIME, "The picture flies into itself.", "memory", _knobs(("Zoom", 0.6), ("Turn", 0.5, (), (-10, 10)), ("Length", 0.6), ("Colors", 0.2)),
                 """vec2 p = rolled((uv - 0.5) * vec2(ratio, 1.0), (k@.y - 0.5) * 0.35) * exp2((0.5 - k@.x) * 0.35) / vec2(ratio, 1.0) + 0.5;
                 return max(c, clamp(turned(before(p), k@.w * 0.3), 0.0, 1.0) * lasting(k@.z) - 0.004);"""),
    "ghosts": Kind("Ghosts", TIME, "The picture follows slowly, and fast things blur.", "memory", _knobs(("Slowness", 0.5),), "return mix(before(uv), c, max(1.0 - lasting(k@.x), 0.02));"),
    "afterglow": Kind("Afterglow", TIME, "Trails that change their color as they fade.", "memory", _knobs(("Length", 0.6), ("Hue", 0.6)),
                      "return max(c, before(uv) * mix(vec3(lasting(k@.x)), vec3(lasting(k@.x * 0.4)), 1.0 - hue(k@.y)) - 0.004);"),
    "stutter": Kind("Stutter", TIME, "The picture stands still and jumps on with the beat.", "memory", _knobs(("Every", 0.35, EVERY),),
                    "float n = every(k@.x); return floor(beat / n) != floor((beat - passed) / n) ? c : before(uv);", lively=True),
    "drip": Kind("Drip", TIME, "Bright parts run down like paint.", "memory", _knobs(("Speed", 0.4), ("Length", 0.7), ("Direction", 0.0, ("Down", "Up"))),
                 "vec2 d = vec2(0.0, (0.0015 + k@.x * 0.02) * (k@.z < 0.5 ? 1.0 : -1.0)); return max(c, before(uv - d * (0.3 + chance(vec2(floor(uv.x * 160.0), 1.0)))) * lasting(k@.y) - 0.004);"),
    "smoke": Kind("Smoke", TIME, "What was there drifts away in swirls.", "memory", _knobs(("Speed", 0.4), ("Length", 0.6), ("Size", 0.5)),
                  """vec2 p = uv * vec2(ratio, 1.0) * (16.0 - k@.z * 13.0); vec2 d = vec2(sin(p.y + time) + sin(p.y * 1.7 + p.x - time * 0.7), cos(p.x - time * 0.8) - 0.6);
                  return max(c, before(uv - d * k@.x * 0.009) * lasting(k@.y) - 0.004);""", lively=True),
    # -- beat -----------------------------------------------------------------------------------------------------------
    "strobe": Kind("Strobe", BEAT, "Light and dark with the beat. While the strobe filter is on, it flashes no more than three times in a second.", "color",
                   _knobs(("Flashes", 0.5, ("Every 2 beats", "1 in a beat", "2 in a beat", "4 in a beat", "8 in a beat")), ("Light", 0.5), ("Between", 0.0, ("Black", "White", "Negative"))),
                   """float n = min(exp2(pick(k@.x, 5.0) - 1.0), most), p = pick(k@.z, 3.0); return fract(beat * n) < 0.05 + k@.y * 0.9 ? c : p < 0.5 ? vec3(0.0) : p < 1.5 ? vec3(1.0) : 1.0 - c;""", lively=True),
    "flash": Kind("Flash", BEAT, "A flash of light on the beat.", "color", _knobs(("Every", 0.6, EVERY), ("Length", 0.4), ("Hue", 0.0), ("Saturation", 0.0)),
                  "return min(c + mix(vec3(1.0), hue(k@.z), k@.w) * hit(max(every(k@.x), 1.0 / most), k@.y), 1.0);", lively=True),
    "bounce": Kind("Bounce", BEAT, "The picture jumps closer on the beat.", "place", _knobs(("Every", 0.4, EVERY), ("Strength", 0.4), ("Length", 0.5)),
                   "return (uv - 0.5) * (1.0 - k@.y * 0.6 * hit(every(k@.x), k@.z)) + 0.5;", lively=True),
    "swing": Kind("Swing", BEAT, "Rocks from side to side with the beat.", "place", _knobs(("Every", 0.6, EVERY), ("Strength", 0.3)),
                  "float a = sin(beat / every(k@.x) * 3.1416) * k@.y * 0.8; return fold(rolled((uv - 0.5) * vec2(ratio, 1.0), a) * (1.0 - abs(a) * 0.3) / vec2(ratio, 1.0) + 0.5);", lively=True),
    "colors": Kind("Color steps", BEAT, "Another color with each beat.", "color", _knobs(("Every", 0.4, EVERY), ("Step", 0.35, (), ROUND)),
                   "return clamp(turned(c, floor(beat / every(k@.x)) * k@.y * 6.2832), 0.0, 1.0);", lively=True),
    "shutter": Kind("Shutter", BEAT, "Strips that open and close with the beat.", "color", _knobs(("Every", 0.6, EVERY), ("Strips", 0.3), ("Direction", 0.0, ("Across", "Down"))),
                    """float n = 1.0 + floor(k@.y * 20.0), q = (k@.z < 0.5 ? uv.x : uv.y) * n, o = 1.0 - abs(fract(beat / (2.0 * every(k@.x))) * 2.0 - 1.0);
                    return c * step(abs(fract(q) - 0.5) * 2.0, o * 1.02);""", lively=True),
    # -- cut out ----------------------------------------------------------------------------------------------------------
    "dark": Kind("Without the dark", CUT, "Dark or bright parts become clear, and the layer below shows.", "color", _knobs(("Up to", 0.2), ("Softness", 0.3), ("Clear", 0.0, ("Dark", "Bright"))),
                 """float g = max(c.r, max(c.g, c.b)), s = smoothstep(k@.x - k@.y * 0.5, k@.x + k@.y * 0.5 + 0.01, k@.z < 0.5 ? g : 1.0 - g); alpha *= mix(1.0, s, m@); return c;""", clear=True, below=True),
    "green": Kind("Without a color", CUT, "One color becomes clear, like in front of a green screen.", "color", _knobs(("Hue", 0.33), ("Range", 0.35), ("Softness", 0.3)),
                  """vec3 n = c / (max(c.r, max(c.g, c.b)) + 0.001), w = hue(k@.x); float d = distance(n, w) / 1.2 + (1.0 - max(c.r, max(c.g, c.b))) * 0.25; float s = smoothstep(k@.y, k@.y + 0.02 + k@.z * 0.5, d);
                  alpha *= mix(1.0, s, m@); return c;""", clear=True),
    "iris": Kind("Spotlight", CUT, "Only a round part of the picture is left.", "color", _knobs(*MIDDLE, ("Size", 0.4), ("Softness", 0.2)),
                 "float d = length((uv - k@.xy) * vec2(ratio, 1.0)), r = k@.z * 1.1; alpha *= mix(1.0, 1.0 - smoothstep(r * (1.0 - k@.w), r + 0.005, d), m@); return c;", pad=True, clear=True),
    "blinds": Kind("Blinds", CUT, "Clear strips between strips of the picture.", "color", _knobs(("Strips", 0.35), ("Open", 0.5), ("Move", 0.5), ("Direction", 0.0, ("Across", "Down", "Slanted"))),
                   """float p = pick(k@.w, 3.0), q = p < 0.5 ? uv.x * ratio : p < 1.5 ? uv.y : uv.x * ratio + uv.y; float s = step(fract(q * (1.0 + floor(k@.x * 24.0)) + run@.x * 3.0), k@.y);
                   alpha *= mix(1.0, s, m@); return c;""", lively=True, clear=True, runs=((2, 0.5),)),
}


@dataclass(frozen=True)
class Effect:
    """An effect at work. ``amount`` mixes it with the picture before. ``moves`` belong to the amount and then to each knob."""

    id: str
    kind: str = "hue"
    on: bool = True
    amount: float = 1.0
    knobs: tuple = ()
    moves: tuple = ()

    @classmethod
    def read(cls, data):
        data = checks.table(data, "an effect")
        kind = checks.one(data.get("kind"), tuple(KINDS), "the effect")
        there = KINDS[kind].knobs
        knobs = checks.list_of(data.get("knobs") or (), KNOBS, "knobs")
        moves = checks.list_of(data.get("moves") or (), KNOBS + 1, "movements")
        knobs = tuple(checks.number(knobs[i], 0, 1, "a knob") if i < len(knobs) else knob.start for i, knob in enumerate(there))
        moves = tuple(Drive.read(moves[i]) if i < len(moves) and moves[i] else None for i in range(len(there) + 1))
        return cls(checks.id_of(data.get("id")), kind, checks.yes(data.get("on", True), "on"), checks.number(data.get("amount", 1.0), 0, 1, "the amount"),
                   knobs, moves if any(moves) else ())

    def move(self, number):
        """What moves the amount (0) or a knob (from 1), or None."""
        return self.moves[number] if number < len(self.moves) else None

    def _place(self, number):
        """Checks the number of a knob, where 0 is the amount."""
        if type(number) is not int or not 0 <= number <= len(self.knobs):
            raise checks.Mistake("this effect has no such knob")
        return number

    def value(self, number):
        """Where somebody has set the amount (0) or a knob (from 1)."""
        return self.knobs[number - 1] if number else self.amount

    def turned(self, number, to):
        """The same with the amount (0) or a knob (from 1) somewhere else."""
        number, to = self._place(number), checks.number(to, 0, 1, "a knob")
        return replace(self, knobs=(*self.knobs[:number - 1], to, *self.knobs[number:])) if number else replace(self, amount=to)

    def driven(self, number, drive):
        """The same with something else that moves the amount or a knob. ``drive`` has what changes of it, and None takes it away."""
        moves = list(self.moves or (None,) * (len(self.knobs) + 1))
        there = moves[self._place(number)]
        moves[number] = None if drive is None else Drive.read({**(asdict(there) if there else {}), **checks.table(drive, "what moves a knob")})
        return replace(self, moves=tuple(moves) if any(moves) else ())

    @property
    def works(self):
        return self.on and (self.amount > 0 or self.move(0) is not None)


class Chain(tuple):
    """The effects that work, in the order in which a picture goes through them, each as a pair with a key of its own.

    A chain never changes, so what follows from it is found out once and not in every frame.
    """

    @classmethod
    def of(cls, pairs):
        return cls(pair for pair in pairs if pair[1].works)

    @cached_property
    def kinds(self):
        """What the chain costs depends on this."""
        return tuple(effect.kind for _, effect in self)

    @cached_property
    def looks(self):
        """The same for two chains that make the same of a picture."""
        return tuple(effect for _, effect in self)

    @cached_property
    def still(self):
        """Whether the same picture always comes out the same."""
        return not any(effect.moves or KINDS[effect.kind].lively or KINDS[effect.kind].way == "memory" for _, effect in self)


def fresh(kind, number):
    """An effect as it is at first."""
    return Effect.read({"id": number, "kind": kind})


def read_all(data):
    """The effects of a layer or of everything, in their order."""
    return checks.unique(tuple(map(Effect.read, checks.list_of(data or (), MOST, "effects"))), "effects")


def catalog():
    """All kinds, for the controls."""
    return [{"kind": key, "title": kind.title, "group": kind.group, "about": kind.about, "pad": kind.pad, "clear": kind.clear, "below": kind.below,
             "knobs": [{"label": knob.label, "start": knob.start, "options": knob.options, "turn": knob.turn} for knob in kind.knobs]} for key, kind in KINDS.items()]
