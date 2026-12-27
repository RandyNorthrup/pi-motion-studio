"""Puts effects on pictures.

Every pass over a picture costs time on the graphics chip. So the pieces of
``effects.py`` are joined into as few shaders as possible: anything that only
changes colors or places goes into the pass before it. Only an effect that looks
at several places, or at its own last result, needs a new one.

The processor of a small computer has little time as well. So everything about a
chain that does not change from frame to frame is prepared once, and all numbers
for a shader lie in one piece of memory that goes to the graphics chip at once.
"""

from functools import cached_property, lru_cache
from struct import Struct

import numpy as np

from ..engine.gl import RGBA
from ..engine.render import Target, Texture, numbers
from .drive import Mover, heard
from .effects import COMMON, KINDS

LARGEST, SMALLEST = (1024, 576), (512, 288)     # of a picture with effects. Those of visuals keep their size
JOINED = 6              # effects in one pass. More would need more room than a small graphics chip has for a shader
STEADY = 3.0            # flashes in a second that are safe for nearly everybody
FREE = 1000.0           # flashes for each beat, if there is no limit
AGAIN = 4096.0          # seconds after which the time in the shaders begins again, because their numbers are not exact enough for more

# The numbers of a pass: eight for the frame, and then eight for each effect.
_HEAD = """
precision highp float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform vec4 u[{}];
#define time u[0].x
#define beat u[0].y
#define passed u[0].z
#define dt u[0].w
#define ratio u[1].x
#define most u[1].y
#define px u[1].zw
float shade = 1.0; float alpha = 1.0;
vec3 at(vec2 p) {{ return texture2D(t0, p).rgb; }}
vec3 before(vec2 p) {{ return texture2D(t1, p).rgb; }}
float lasting(float k) {{ return exp2(-dt / mix(0.02, 2.5, k * k)); }}
"""
_EFFECT = """
#define k{0} u[{1}]
#define m{0} u[{2}].x
#define run{0} u[{2}].yz
{3} e{0}({4}) {{ {5} }}
"""
_WAYS = {"color": ("vec3", "vec3 c, vec2 uv"), "place": ("vec2", "vec2 uv"), "picture": ("vec3", "vec2 uv"), "memory": ("vec3", "vec3 c, vec2 uv")}
_EIGHT = Struct("8f")


def passes(kinds):
    """How to do these effects in as few passes as possible: [(the places of the effects in ``kinds``, whether the last one remembers)]."""
    found, now = [], []
    for place, kind in enumerate(kinds):
        way = KINDS[kind].way
        if now and (way == "picture" or len(now) == JOINED):
            found.append((tuple(now), False))
            now = []
        now.append(place)
        if way == "memory":
            found.append((tuple(now), True))
            now = []
    return found + [(tuple(now), False)] if now else found


@lru_cache(maxsize=300)
def source(kinds, clear, last=False):
    """The shader of one pass. ``clear`` tells whether the picture before it has clear parts. The ``last`` one draws on the display, where nothing is clear.

    It goes back from a place of the result to where the picture comes from, and forward again with its color.
    """
    parts, back, on = [_HEAD.format(2 + 2 * len(kinds)), COMMON], [], []
    for i, kind in enumerate(kinds):
        one = KINDS[kind]
        result, takes = _WAYS[one.way]
        parts.append(_EFFECT.format(i, 2 + 2 * i, 3 + 2 * i, result, takes, one.code.replace("@", str(i))))
        if one.way == "place":
            back.append(f"p{i} = mix(p{i + 1}, e{i}(p{i + 1}), m{i});")
        else:
            back.append(f"p{i} = p{i + 1};")
            on.append(f"c = mix(c, e{i}({'' if one.way == 'picture' else 'c, '}p{i + 1}), m{i});")
    places = " ".join(f"vec2 p{i};" for i in range(len(kinds)))
    start = "vec4 s = texture2D(t0, p0); vec3 c = s.rgb;" + (" alpha = s.a;" if clear else "")
    solid = last or not clear and not any(KINDS[kind].clear for kind in kinds)
    # The amount of a color belongs to the picture as it is there, so a dark place stays dark whatever comes after it.
    lines = [places, f"vec2 p{len(kinds)} = uv;", *reversed(back), start, *on, f"gl_FragColor = vec4(c * shade * alpha, {'1.0' if solid else 'alpha'});"]
    return "".join(parts) + "void main() {\n  " + "\n  ".join(lines) + "\n}\n"


class Rig:
    """What all effects share: the time, the beat, the music, and what moves the knobs."""

    def __init__(self):
        self.mover = Mover()
        self.dt, self.time, self.beats, self.passed, self.most = 1 / 60, 0.0, 0.0, 0.0, FREE

    def tick(self, dt, time, clock, listen, loud, calm):
        """Begin a frame. ``listen`` returns the levels of the music, and ``loud`` is how loud it is. ``calm`` limits how often anything may flash."""
        beats, before = clock.place if clock is not None else time * 2, self.beats
        self.dt, self.time, self.beats = dt, time, beats
        self.passed = min(16.0, max(0.0, beats - before))
        self.most = STEADY * 60 / (clock is not None and clock.tempo or 120.0) if calm else FREE
        self.mover.tick(time, beats, lambda: heard(listen(), loud), (1 / self.most, 1 / STEADY) if calm else (0.0, 0.0))


class _Pass:
    """One pass over the picture, ready to run: its shader, its numbers, and the effects whose numbers change all the time."""

    def __init__(self, ren, steps, clear, remembers):
        kinds = tuple(effect.kind for _, effect in steps)
        self.first = clear                                              # whether the picture that it gets has clear parts
        self.clear = clear or any(KINDS[kind].clear for kind in kinds)  # and the one that it makes
        self.ren, self.kinds, self.shader = ren, kinds, ren.shader(source(kinds, clear))
        self.memory = steps[-1][0] if remembers else None
        self.plain = not remembers and KINDS[kinds[0]].way != "picture"     # whether it looks at the picture once for each point
        self.values = numbers(2 + 2 * len(steps))
        self.uniforms = {"u": self.values}
        self.restless = []
        for row, (key, effect) in enumerate(steps, 1):
            kind = KINDS[effect.kind]
            self.write(row, effect.knobs, effect.amount, (0.0, 0.0))
            if effect.moves or kind.runs:
                self.restless.append((row, key, effect, kind.runs))

    def write(self, row, knobs, amount, runs):
        _EIGHT.pack_into(self.values, 32 * row, *knobs, *(0.0,) * (4 - len(knobs)), amount, *runs, 0.0)

    @cached_property
    def on_display(self):
        """The shader of this pass if it is the last one, right on the display."""
        return self.ren.shader(source(self.kinds, self.first, True))


class Rack:
    """The effects of one layer, with everything that they have to remember."""

    def __init__(self, ren, rig):
        self.ren, self.rig = ren, rig
        self._chain, self._clear, self._passes = (), None, []
        self._kept, self._runs = {}, {}     # what an effect with a memory has drawn last, and how far the speeds have led
        self._spare, self._flat = {}, None
        self._done = None                   # what ``once`` has made last: ((chain, picture, its name), result)

    def run(self, picture, chain, every=1):
        """The picture with all effects of a ``Chain``. ``picture`` is an image, or a color of three numbers up to 255.

        This is called in ``every`` so many frames.
        """
        if chain:
            return self._run(picture, chain, every, False)
        self.rest()
        return picture

    def show(self, picture, chain, direct=True):
        """Put the picture on the display with all effects of a ``Chain``.

        With ``direct`` the last pass draws right on the display if it can. That saves a copy, but it works on more points then.
        """
        done = self._run(picture, chain, 1, direct) if chain else self.run(picture, chain)
        if done is not None:
            self.ren.backdrop(done)

    def once(self, picture, chain):
        """Like ``run`` for a picture that seldom changes. The last result is good for as long as nothing moves."""
        if not chain:
            return self.run(picture, chain)
        there = chain, picture, None if isinstance(picture, tuple) else picture.name     # a film has another name for each of its frames
        if self._done is None or self._done[0] != there:
            result = self._run(picture, chain, 1, False)
            self._done = (there, result) if chain.still and chain == self._chain else None
            return result
        return self._done[1]

    def rest(self):
        """There are no effects. What they have remembered is of no use any more."""
        if self._chain:
            self._chain, self._passes, self._done = (), [], None
            for known in self._kept, self._runs, self._spare:
                known.clear()

    def _run(self, picture, chain, every, direct):
        """The picture with all effects, or None if it is on the display already."""
        ren = self.ren
        picture = self._image(picture)
        image, clear = getattr(picture, "tex", picture), self._has_holes(picture)
        if chain is not self._chain or clear != self._clear:
            if self.ready(picture, chain):
                self._arrange(chain, clear)
            elif not self._passes:
                return picture      # otherwise the effects from before go on until all of the new ones are there
        size, turn, last = self._size(image), 0, self._passes[-1]
        rig = self.rig
        dt = rig.dt * every
        shared = rig.time % AGAIN, rig.beats % 1024.0, rig.passed * every, dt, size[0] / size[1], rig.most, 1 / size[0], 1 / size[1]
        for one in self._passes:
            _EIGHT.pack_into(one.values, 0, *shared)
            for step in one.restless:
                self._move(one, *step, dt)
            if one is last and direct and one.plain:
                ren.draw_to(None)
                ren.fullscreen(one.on_display, picture, **one.uniforms)
                return None
            if one.memory is None:
                target = self._target(turn, size)
                turn += 1
                ren.draw_to(target)
                ren.fullscreen(one.shader, picture, **one.uniforms)
            else:
                before, target = self._memory(one.memory, size, picture)
                ren.draw_to(target)
                ren.fullscreen(one.shader, picture, before, **one.uniforms)
            target.tex.clear = one.clear
            picture = target
        ren.draw_to(None)
        return picture

    @staticmethod
    def _has_holes(picture):
        return picture.tex.clear if isinstance(picture, Target) else isinstance(picture, Texture) and picture.fmt == RGBA

    def ready(self, picture, chain):
        """Whether all shaders for a chain are there. Each call makes one at most, so that no frame waits for all of them."""
        clear, made = self._has_holes(picture), 0
        for places, _ in passes(chain.kinds):
            kinds = tuple(chain.kinds[place] for place in places)
            text = source(kinds, clear)
            if not self.ren.compiled(text):
                if made:
                    return False
                self.ren.shader(text)
                made = 1
            clear = clear or any(KINDS[kind].clear for kind in kinds)
        return True

    def _arrange(self, chain, clear):
        """Get ready for a chain. Effects that were there before go on."""
        if chain != self._chain or clear != self._clear:
            there = {key for key, _ in chain}
            for known in (self._kept, self._runs):
                for key in known.keys() - there:
                    del known[key]
            self._passes = []
            for places, remembers in passes(chain.kinds):
                self._passes.append(_Pass(self.ren, [chain[place] for place in places], clear if not self._passes else self._passes[-1].clear, remembers))
        self._chain, self._clear = chain, clear

    def _move(self, one, row, key, effect, speeds, dt):
        """Find the numbers of an effect that change all the time."""
        of, moves = self.rig.mover.of, effect.moves
        knobs, amount = effect.knobs, effect.amount
        if moves:
            knobs, amount = [of(move, still) for move, still in zip(moves[1:], knobs, strict=True)], of(moves[0], amount)
        runs = self._runs.get(key, (0.0, 0.0))
        if speeds:
            runs = tuple((far + (knobs[which] - still) * dt) % AGAIN for far, (which, still) in zip(runs, speeds, strict=False)) + runs[len(speeds):]
            self._runs[key] = runs
        one.write(row, knobs, amount, runs)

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
        self._kept[key] = new, old
        return new, old
