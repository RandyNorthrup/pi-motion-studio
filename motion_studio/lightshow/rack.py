"""Puts effects on pictures.

Every pass over a picture costs time on the graphics chip. So the pieces of
``effects.py`` are joined into as few shaders as possible: anything that only
changes colors or places goes into the pass before it. Only an effect that looks
at several places, or at its own last result, needs a new one.
"""

from collections import namedtuple
from functools import lru_cache

import numpy as np

from ..engine.gl import RGBA
from ..engine.render import Target, Texture
from .drive import Mover, heard
from .effects import COMMON, KINDS

LARGEST, SMALLEST = (1024, 576), (512, 288)     # of a picture with effects. Those of visuals keep their size
STEADY = 3.0            # flashes in a second that are safe for nearly everybody
FREE = 1000.0           # flashes for each beat, if there is no limit
AGAIN = 4096.0          # seconds after which the time in the shaders begins again, because their numbers are not exact enough for more

_HEAD = """
precision highp float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1;
uniform float time; uniform float beat; uniform float passed; uniform float dt; uniform float ratio; uniform float most; uniform vec2 px;
float shade = 1.0; float alpha = 1.0;
vec3 at(vec2 p) { return texture2D(t0, p).rgb; }
vec3 before(vec2 p) { return texture2D(t1, p).rgb; }
float lasting(float k) { return exp2(-dt / mix(0.02, 2.5, k * k)); }
"""
_WAYS = {"color": ("vec3", "vec3 c, vec2 uv"), "place": ("vec2", "vec2 uv"), "picture": ("vec3", "vec2 uv"), "memory": ("vec3", "vec3 c, vec2 uv")}

Moment = namedtuple("Moment", "dt time beat passed most")


def passes(kinds):
    """How to do these effects in as few passes as possible: [(the places of the effects in ``kinds``, whether the last one remembers)]."""
    found, now = [], []
    for place, kind in enumerate(kinds):
        way = KINDS[kind].way
        if way == "picture" and now:
            found.append((tuple(now), False))
            now = []
        now.append(place)
        if way == "memory":
            found.append((tuple(now), True))
            now = []
    return found + [(tuple(now), False)] if now else found


@lru_cache(maxsize=300)
def source(kinds, clear):
    """The shader of one pass. ``clear`` tells whether the picture before it has clear parts.

    It goes back from a place of the result to where the picture comes from, and forward again with its color.
    """
    parts, back, on = [_HEAD, COMMON], [], []
    for i, kind in enumerate(kinds):
        one = KINDS[kind]
        result, takes = _WAYS[one.way]
        parts.append(f"uniform float m{i}; uniform vec4 k{i}; uniform vec2 run{i};\n{result} e{i}({takes}) {{ {one.code.replace('@', str(i))} }}\n")
        if one.way == "place":
            back.append(f"p{i} = mix(p{i + 1}, e{i}(p{i + 1}), m{i});")
        else:
            back.append(f"p{i} = p{i + 1};")
            if one.way == "color":
                on.append(f"c = mix(c, e{i}(c, p{i + 1}), m{i});")
            elif one.way == "picture":
                on.append(f"c = mix(c, e{i}(p{i + 1}), m{i});")
            else:
                on.append(f"c = mix(c, e{i}(c, p{i + 1}), m{i});")
    places = " ".join(f"vec2 p{i};" for i in range(len(kinds)))
    start = "vec4 s = texture2D(t0, p0); vec3 c = s.rgb;" + (" alpha = s.a;" if clear else "")
    # The amount of a color belongs to the picture as it is there, so a dark place stays dark whatever comes after it.
    lines = [places, f"vec2 p{len(kinds)} = uv;", *reversed(back), start, *on, "gl_FragColor = vec4(c * shade * alpha, alpha);"]
    return "".join(parts) + "void main() {\n  " + "\n  ".join(lines) + "\n}\n"


class Rig:
    """What all effects share: the time, the beat, the music, and what moves the knobs."""

    def __init__(self):
        self.mover, self.moment, self._beats = Mover(), Moment(1 / 60, 0.0, 0.0, 0.0, FREE), None

    def tick(self, dt, time, clock, levels, loud, calm):
        """Begin a frame. ``calm`` limits how often anything may flash."""
        beats, tempo = (clock.place, clock.tempo) if clock is not None else (time * 2, None)
        passed = 0.0 if self._beats is None else max(0.0, beats - self._beats)
        self._beats = beats
        self.moment = Moment(dt, time % AGAIN, beats % 1024.0, min(passed, 16.0), STEADY * 60 / (tempo or 120.0) if calm else FREE)
        self.mover.tick(dt, time, beats, heard(levels, loud))


class Rack:
    """The effects of one layer, with everything that they have to remember."""

    def __init__(self, ren, rig):
        self.ren, self.rig = ren, rig
        self._kept, self._runs = {}, {}     # what an effect with a memory has drawn last, and how far the speeds have led
        self._spare, self._flat = {}, None
        self.clear = False

    def run(self, picture, chain, every=1):
        """The picture with all effects of a chain, which are pairs of a key and an effect. ``picture`` is an image, or a color of three numbers up to 255.

        This is called in ``every`` so many frames.
        """
        chain = [(key, effect) for key, effect in chain if effect.works]
        there = {key for key, _ in chain}
        for known in (self._kept, self._runs):
            for key in known.keys() - there:
                del known[key]
        if not chain:
            return picture
        picture = self._image(picture)
        image = getattr(picture, "tex", picture)
        clear = image.clear if isinstance(picture, Target) else image.fmt == RGBA
        size = self._size(image)
        moment = self.rig.moment
        if every > 1:
            moment = moment._replace(dt=moment.dt * every, passed=moment.passed * every)
        shared = {**moment._asdict(), "ratio": size[0] / size[1], "px": (1 / size[0], 1 / size[1])}
        kinds, turn = tuple(effect.kind for _, effect in chain), 0
        for places, remembers in passes(kinds):
            values = dict(shared)
            for i, place in enumerate(places):
                values.update(self._values(i, *chain[place], moment.dt))
            shader = self.ren.shader(source(tuple(kinds[place] for place in places), clear))
            clear = clear or any(KINDS[kinds[place]].clear for place in places)
            if remembers:
                before, target = self._memory(chain[places[-1]][0], size, picture)
            else:
                before, target = None, self._target(turn, size)
                turn += 1
            self.ren.draw_to(target)
            self.ren.fullscreen(shader, picture, before, **values)
            self.ren.draw_to(None)
            target.tex.clear = clear
            picture = target
        return picture

    def _image(self, picture):
        """A color as an image."""
        if not isinstance(picture, tuple):
            return picture
        if self._flat is None or self._flat[0] != picture:
            self._flat = picture, Texture.from_array(self.ren, np.full((1, 1, 3), picture, np.uint8))
        return self._flat[1]

    @staticmethod
    def _size(image):
        """How large the results are. Photos do not need all of their points, and a color needs some."""
        width, height = image.width, image.height
        if width < 8:
            return SMALLEST
        smaller = min(1.0, LARGEST[0] / width, LARGEST[1] / height)
        return max(2, round(width * smaller)), max(2, round(height * smaller))

    def _target(self, turn, size):
        """Somewhere to draw to. Passes that follow each other use two in turns."""
        there = self._spare.get(turn % 2)
        if there is None or (there.tex.width, there.tex.height) != size:
            there = self._spare[turn % 2] = self.ren.target(*size)
        return there

    def _memory(self, key, size, picture):
        """(what this effect has drawn last, where it draws now). At first it remembers the picture, or everything would begin in the dark."""
        old, new = self._kept.get(key, (None, None))
        if new is None or (new.tex.width, new.tex.height) != size:
            old, new = self.ren.target(*size), self.ren.target(*size)
            self.ren.draw_to(new)
            self.ren.backdrop(picture)
            self.ren.draw_to(None)
        self._kept[key] = new, old
        return new, old

    def _values(self, i, key, effect, dt):
        """The numbers for the shader."""
        of, kind = self.rig.mover.of, KINDS[effect.kind]
        knobs = [of(effect.move(number), value) for number, value in enumerate(effect.knobs, 1)]
        runs = self._runs.get(key, (0.0, 0.0))
        if kind.runs:
            runs = tuple((far + (knobs[which] - still) * dt) % AGAIN for far, (which, still) in zip(runs, kind.runs, strict=False)) + runs[len(kind.runs):]
            self._runs[key] = runs
        return {f"m{i}": of(effect.move(0), effect.amount), f"k{i}": tuple(knobs + [0.0] * (4 - len(knobs))), f"run{i}": runs}


def kinds_of(chain):
    """What a chain costs depends on this."""
    return tuple(effect.kind for _, effect in chain if effect.works)
