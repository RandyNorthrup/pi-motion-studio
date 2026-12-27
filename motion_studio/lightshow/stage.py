"""Shows a mapping: runs the streams of its layers and puts them on the zones.

Every layer costs time, and nobody knows how much before it runs. So the stage
measures it: now and then it waits for the graphics chip before and after a
layer. From these times it knows the load, makes layers smaller before anything
gets slow, lets them take turns if that is not enough, and refuses one more if
even that would not help.
"""

from collections import OrderedDict, deque
import logging
import statistics
from time import monotonic, perf_counter

from ..engine.render import Texture
from . import media, mixer, paths
from .compose import Compositor
from .player import SIZES, scaled
from .rack import Rack
from .setlist import Metronome, SetPlayer

log = logging.getLogger(__name__)

FRAME = 1000 / 60               # milliseconds
SLOWEST = 1000 / 24            # of all displays
FULL, ROOMY, AIM = 0.97, 0.70, 0.88  # of a frame: from where layers have to shrink, below which they may grow, and the most that may lead to
SAMPLES, SOON, SELDOM = 5, 9, 150  # measurements that count, and frames between two of them, at first and later
STEADY, PAUSE = 6.0, 1.0        # seconds without any trouble before a layer grows, and between two changes
TURNS = 3                       # a layer moves at least in every so many frames
AFTER_SLOW = 40.0               # seconds without growing after frames have been late
KINDS = {"show": "visual", "visual": "visual", "setlist": "visual"}  # these need the engine


def busy(mapping):
    """The layers that a zone shows, from the lowest."""
    shown = {number for zone in mapping.zones if zone.on for number in zone.layers}
    return [layer for layer in mapping.layers if layer.on and layer.id in shown]


class Costs:
    """What one frame of a layer takes, for each size: milliseconds of the processor, of the graphics chip, and of the core that computes hard visuals."""

    def __init__(self, guess=(0.0, 0.0, 0.0)):
        self.samples, self.guess = {}, guess    # what others have cost at the smallest size, until this one has been measured

    def note(self, level, cpu, gpu, other=0.0):
        self.samples.setdefault(level, deque(maxlen=SAMPLES)).append((cpu, gpu, other))

    def count(self, level):
        return len(self.samples.get(level, ()))

    def at(self, level):
        """(processor, graphics chip, other core). For a size that has not been measured, what another one says about it."""
        known = min(self.samples, key=lambda other: abs(other - level), default=len(SIZES) - 1)
        cpu, gpu, other = (statistics.median(values) for values in zip(*self.samples.get(known, (self.guess,)), strict=True))
        return cpu, scaled(gpu, SIZES[level], SIZES[known]), other


class Measured:
    """What visuals have cost until now."""

    def __init__(self):
        self.known, self.typical = OrderedDict(), deque(maxlen=60)

    def of(self, number):
        """The costs of a visual, from the last time if it has been on before."""
        costs = self.known.pop(number, None) or Costs(self.usual() or (0.0, 0.0, 0.0))
        self.known[number] = costs
        while len(self.known) > 500:
            self.known.popitem(last=False)
        return costs

    def learn(self, costs):
        self.typical.append(costs.at(len(SIZES) - 1))

    def usual(self):
        """What a visual costs at the smallest size. None as long as nothing has been measured."""
        return tuple(statistics.mean(values) for values in zip(*self.typical, strict=True)) if self.typical else None


class Still:
    """A picture, a color or a film."""

    moving, problem = False, ""

    def __init__(self, ren, content):
        self.content, self.film, self._image, self.looks = content, None, None, {}
        if content.kind == "video":
            self.film = media.Film(ren, content.key)
        elif content.kind == "picture":
            pixels = media.pixels(content.key)
            if pixels is None:
                self.problem = "The picture is gone"
            else:
                self._image = Texture.from_array(ren, pixels)
        else:
            self._image = content.color if content.kind == "color" else (0, 0, 0)

    def step(self, _dt, _now):
        if self.film is not None:
            self._image, self.problem = self.film.image(), self.film.problem
        return self._image is not None

    def dress(self, looks):
        """``looks`` are the layers that show this: {layer: (its rack, its effects)}."""
        self.looks = looks

    def image(self, layer):
        rack, chain = self.looks[layer]
        return rack.once(self._image, chain)

    def report(self):
        return {"problem": self.problem}

    def close(self):
        if self.film is not None:
            self.film.close()


class Moving:
    """A stream of visuals: the show, or a setlist."""

    moving = True

    def __init__(self, player, measured):
        self.player, self.measured, self.costs = player, measured, Costs()
        self.level, self.turns, self.phase = None, 1, 0     # which size, and in every how many frames it moves
        self._of = None                                     # what the costs belong to: a visual, and the effects
        self._kinds, self._groups, self._dressed = (), [], {}   # the effects of the layers that show this, and for each layer the picture with them

    def dress(self, looks):
        """``looks`` are the layers that show this: {layer: (its rack, its effects)}. Those with the same effects share the result."""
        groups = {}
        for layer, (rack, chain) in looks.items():
            if chain:
                groups.setdefault(chain.looks, (rack, chain, []))[2].append(layer)
        self._groups, self._kinds = list(groups.values()), tuple(dict.fromkeys(chain.kinds for _, chain, _ in groups.values()))
        self._dressed = {layer: self._dressed.get(layer) for _, _, layers in self._groups for layer in layers}

    def step(self, dt, now):
        there = self.player.step(dt, now)
        picture = self.player.picture
        if picture is not None and (picture.id, self._kinds) != self._of:
            self._of = picture.id, self._kinds
            self.costs = self.measured.of(self._of)
            if self.level is None:
                self.level = 1 if self.player.now.level == 0 else min(len(SIZES) - 1, self.player.now.level + 1)
        return there

    def resize(self):
        """Give the visuals the size of the present level."""
        size = SIZES[self.level or 0]
        self.player.size = size
        for act in (self.player.now, self.player.old):
            if act is not None:
                act.canvas.resize(size)

    @property
    def calm(self):
        """Whether one visual is on, and not two."""
        return self.player.change >= 1

    def draw(self, steer, sharing):
        self.player.turns = self.turns
        self.player.move(steer, sharing)
        if self._groups:
            picture = self.player.image()
            for rack, chain, layers in self._groups:
                dressed = rack.run(picture, chain, self.turns)
                for layer in layers:
                    self._dressed[layer] = dressed

    def due(self, frame):
        return not self.player.now.frames or (frame + self.phase) % self.turns == 0

    def image(self, layer):
        return self._dressed[layer] if layer in self._dressed else self.player.image()

    def cost(self, level=None, turns=None):
        """What it takes in a frame, see ``Costs.at``."""
        return tuple(value / (turns or self.turns) for value in self.costs.at(self.level or 0 if level is None else level))

    def report(self):
        player = self.player
        mine = player.report() if isinstance(player, SetPlayer) else {"visual": player.picture.name if player.picture else "", "id": player.picture.id if player.picture else None}
        cpu, gpu, other = self.costs.at(self.level or 0)
        return {**mine, "cpu": round(cpu + other, 1), "gpu": round(gpu, 1), "size": SIZES[self.level or 0], "turns": self.turns}

    def close(self):
        pass


class Stage:
    """``frame`` draws the show, on its own or as a part of a mapping."""

    def __init__(self, studio, ren, lights, *, clock=None, timer=perf_counter):
        self.studio, self.ren, self.lights, self.timer = studio, ren, lights, timer
        self.metronome = None if clock else Metronome()
        self.clock = clock or self.metronome
        self.compositor = Compositor(ren)
        self.streams, self._of = {}, {}         # by the number of a layer, and what each of them plays
        self._matched = None, None, {}, False   # for which mapping and setlists the streams are right, those that are seen, and whether the show is one of them
        self.racks, self.shares = {}, {}        # the effects of each layer, and how much of a layer each zone shows
        self.fader = mixer.Crossfader(studio)
        self.output = Costs()                   # what putting everything on the zones takes
        self.measured = Measured()
        self.number, self._show = 0, None
        self._last, self._usual, self._slow_until = None, FRAME, 0.0
        self._tuned, self._steady = 0.0, 0.0
        self._told, self.load, self.crowded = 0.0, 0.0, False
        self.active, self.running = [], []      # the streams that need the engine, and those of them that nobody has faded out
        self.pace = FRAME                       # milliseconds between two frames of the display
        studio.refusal = self.refusal
        studio.shows.moment = lambda: (lights.house.time, self.clock.place)

    @property
    def library(self):
        return self.lights.library

    # -- streams ------------------------------------------------------------------------------------
    def _stream(self, layer, setlists):
        """The stream of a layer. It is made or changed if its content has changed."""
        content, stream = layer.content, self.streams.get(layer.id)
        setlist = setlists.get(content.key) if content.kind == "setlist" else None
        wanted = (content.kind, content.key, content.color, setlist)
        before = self._of.get(layer.id)
        if stream is not None and wanted == before:
            return stream
        self._of[layer.id] = wanted
        if content.kind == "show":
            self._show = self._show or Moving(self.lights, self.measured)
            stream = self._show
        elif content.kind in ("visual", "setlist"):
            if stream is None or stream is self._show or not stream.moving:
                self._drop(stream)
                stream = Moving(SetPlayer(self.lights.house, self.clock, lambda: self.studio.show_calm), self.measured)
            if content.kind == "visual":
                stream.player.play_visual(content.key, content.name)
            elif setlist is not None:
                stream.player.play(setlist, keep=before is not None and before[:2] == wanted[:2])
            if content.kind == "setlist" and setlist is None:
                stream.player.problem = "The setlist is gone"
        else:
            self._drop(stream)
            stream = Still(self.ren, content)
        self.streams[layer.id] = stream
        return stream

    def _drop(self, stream):
        if stream is not None and stream is not self._show:
            stream.close()

    def _match(self, mapping, setlists):
        """The streams of all layers that can be seen, and whether one of them is the show. There is only something to do after a change."""
        if self._matched[0] is not mapping or self._matched[1] is not setlists:
            self._matched = mapping, setlists, *self._made(mapping, setlists)
        return self._matched[2:]

    def _made(self, mapping, setlists):
        self.lights.rack.rest()     # each layer has a rack of its own now
        for number in self.streams.keys() - {layer.id for layer in mapping.layers}:
            self._drop(self.streams.pop(number))
            self._of.pop(number, None)
            self.racks.pop(number, None)
        self.compositor.forget(mapping.zones)
        layers, looks = busy(mapping), {}
        streams = {layer.id: self._stream(layer, setlists) for layer in layers}
        for layer in layers:
            if layer.id not in self.racks:
                self.racks[layer.id] = Rack(self.ren, self.lights.rig)
            looks.setdefault(streams[layer.id], {})[layer.id] = self.racks[layer.id], mapping.chain(layer.id)
        for stream, those in looks.items():
            stream.dress(those)
        return streams, any(layer.content.kind == "show" for layer in layers)

    def _wishes(self):
        """What somebody wants from a layer: next, back, pause, go on, or the number of an entry."""
        while self.studio.layer_wishes:
            number, what = self.studio.layer_wishes.popleft()
            stream = self.streams.get(number)
            if stream is None or not stream.moving:
                continue
            if stream is self._show:
                if what in ("next", "back"):
                    self.studio.show_wish = what
            elif what in ("next", "back"):
                stream.player.runner.go(1 if what == "next" else -1)
            elif what in ("pause", "go on"):
                stream.player.runner.pause(what == "pause")
            elif isinstance(what, int):
                stream.player.runner.jump(what)

    def _without_show(self, shown):
        """Somebody works the show, but it is no part of the mapping. Next and back then belong to the lowest setlist."""
        wish, self.studio.show_wish = self.studio.show_wish, None
        if wish is None:
            return
        first = next((stream for number, stream in shown.items() if stream.moving and self._of[number][0] == "setlist"), None)
        if wish in ("next", "back") and first is not None:
            first.player.runner.go(1 if wish == "next" else -1)
        else:
            self.studio.set_toast("The mapping has visuals of its own. Choose them on the Mapping page, under Layers.", "bad", 4.0, quiet=True)

    # -- frames -------------------------------------------------------------------------------------
    def frame(self, dt):
        """Draw the next frame. Returns False while there is nothing yet."""
        plans, lights = self.studio.plans, self.lights
        if self.metronome:
            self.metronome.tick(dt)
        if not plans.on:
            self._leave()
            return lights.frame(dt)
        if not lights.ready:
            return False
        now, dt = monotonic(), max(dt, 1e-3)
        mapping, setlists = plans.mapping, plans.setlists
        self._time()
        lights.attend(dt, self.clock)
        self.fader.tick(dt)
        lights.steer.advance(dt)
        self._wishes()
        streams, with_show = self._match(mapping, setlists)
        shown = {number: stream for number, stream in streams.items() if stream.step(dt, now)}
        self.active = [stream for stream in dict.fromkeys(shown.values()) if stream.moving]
        if self._show is None or self._show not in self.active:
            lights._tell(now)
        if not with_show or not plans.show_is_on:
            self._without_show(shown)
        self._move(mapping, shown)
        self._compose(mapping, shown)
        for stream in self.active:
            stream.player._light_up(now, stream.player.glance)
        self._tune(now)
        self._tell(now)
        self.number += 1
        return True

    def _time(self):
        """How long frames really take."""
        now = self.timer()
        if self._last is not None and (now - self._last) < 0.25:
            self._usual += ((now - self._last) * 1000 - self._usual) * 0.05
        self._last = now

    def _move(self, mapping, shown):
        """Let the visuals of this frame move. One of them may be measured."""
        self.shares = self.fader.shares(mapping, self.lights.rig.mover)
        # A layer that nobody can see waits.
        seen = {layer for (_, layer), much in self.shares.items() if much > 0}
        self.running = list(dict.fromkeys(shown[layer.id] for layer in mapping.layers if layer.id in shown and shown[layer.id].moving and layer.id in seen))
        due = [stream for stream in self.running if stream.due(self.number)]
        hand = self._show if self._show in due else due[0] if due else None
        probe = self._probe(due)
        for place, stream in enumerate(due):
            if stream.player.size != SIZES[stream.level]:
                stream.resize()
            if stream is probe:
                self.ren.finish()
                began = self.timer()
            stream.draw(self.lights.steer if stream is hand else None, len(due) - place)
            if stream is probe:
                self._note(stream.costs, stream.level, began, stream.player.computed)
                if stream.costs.count(stream.level) == 3:
                    self.measured.learn(stream.costs)

    def _note(self, costs, level, began, computed=0.0):
        """Wait for the graphics chip, and write down what the work since ``began`` has taken. Another core has ``computed`` for so many seconds."""
        recorded = self.timer()
        self.ren.flush()
        sent = self.timer()
        self.ren.finish()
        costs.note(level, (sent - began) * 1000, (self.timer() - recorded) * 1000, computed * 1000)

    def _probe(self, due):
        """The stream that is measured in this frame, if any. Measuring costs a little, so it is rare."""
        waiting = [stream for stream in due if stream.calm and stream.costs.count(stream.level) < 3]
        if waiting:
            return waiting[0] if self.number % SOON == 0 else None
        calm = [stream for stream in due if stream.calm]
        return calm[self.number // SELDOM % len(calm)] if calm and self.number % SELDOM < 2 else None

    def _resting(self):
        """The zones that somebody is adjusting. They wait at the start of their path, unless the audience is there."""
        studio = self.studio
        pointing = studio.pointing
        return set() if studio.live else {studio.resting, pointing[0] if pointing and pointing[2] > monotonic() else ""}

    def _compose(self, mapping, shown):
        """Put the streams on the zones, layer by layer."""
        compositor, shares = self.compositor, self.shares
        zones = compositor.places([zone for zone in mapping.zones if zone.on and zone.opacity > 0])
        measured = self.number % (SOON if self.output.count(0) < 3 else SELDOM) == SOON // 2
        if measured:
            self.ren.finish()
            began = self.timer()
        resting, time, beats = self._resting(), self.lights.house.time, self.clock.place
        shifts = {zone.id: paths.shift(zone, time, beats) for zone, _ in zones if zone.travels and zone.id not in resting}
        for layer in mapping.layers:
            wanted = [(zone, place) for zone, place in zones if shares.get((zone.id, layer.id), 0) > 0] if layer.id in shown else ()
            image = shown[layer.id].image(layer.id) if wanted else None
            if image is None:
                continue
            for zone, place in wanted:
                compositor.draw(place, image, shares[zone.id, layer.id], layer.blend, shifts.get(zone.id, paths.RESTS))
        if measured:
            self._note(self.output, 0, began)

    def _leave(self):
        """The mapping is off. The show gets the whole display again."""
        if not self.streams and self._show is None:
            return
        for stream in self.streams.values():
            self._drop(stream)
        self.streams, self._of, self.racks, self.active, self._show = {}, {}, {}, [], None
        self._matched = None, None, {}, False
        lights = self.lights
        lights.size, lights.turns = None, 1
        for act in (lights.now, lights.old):
            if act is not None:
                act.canvas.resize(SIZES[act.level])
        self.studio.stage_report = {}
        self.load, self.crowded = 0.0, False

    # -- the load -------------------------------------------------------------------------------------
    def _sum(self, costs):
        """The part of a frame that is taken, from all costs in milliseconds, and what is busy for so long: see ``Costs.at``."""
        sums = [sum(values) for values in zip(self.output.at(0), *costs, strict=True)]
        return max(sums) / self.pace, sums.index(max(sums))

    def _tune(self, now):
        """Keep every frame in time: shrink layers, let them take turns, and take it back when there is room."""
        load, scarce = self._sum([stream.cost() for stream in self.active])
        measured = all(stream.costs.count(stream.level) >= 3 for stream in self.running if stream.calm)
        # Some displays show fewer frames than others. Then frames are late although there is little to do.
        if self._usual < self.pace * 0.96 or measured and load < ROOMY and self._usual > self.pace * 1.06:
            self.pace = min(SLOWEST, max(FRAME, self._usual))
        late = self._usual / self.pace
        if late > 1.06 and now > self._slow_until - AFTER_SLOW + PAUSE:
            self._slow_until = now + AFTER_SLOW
        self.load = max(load, late if late > 1.06 else 0.0)
        for place, stream in enumerate(self.active):
            stream.phase = place
        if self.load > ROOMY:
            self._steady = now
        if now - self._tuned < PAUSE or not measured:
            return
        self._tuned = now
        if self.load > FULL:
            self.crowded = not self._shrink(scarce)
        else:
            self.crowded = False
            if now - self._steady > STEADY and now > self._slow_until:
                self._grow()

    def _shrink(self, scarce):
        """Make one layer cheaper. Returns whether there was something left to do."""
        def most(streams):
            return max(streams, key=lambda stream: stream.cost()[scarce], default=None)

        # A smaller picture only helps the graphics chip.
        smaller = None if scarce != 1 else most([stream for stream in self.active if stream.level < len(SIZES) - 1])
        if smaller is not None:
            smaller.level += 1
            return True
        # If every layer waits for all others, only one of them moves in a frame, and everything else stays smooth.
        turns = min((stream.turns for stream in self.active), default=TURNS)
        if turns < min(TURNS, len(self.active)):
            most([stream for stream in self.active if stream.turns == turns]).turns += 1
            return True
        return False

    def _grow(self):
        """Give one layer more, if the times that were measured say that there is room."""
        for stream in sorted(self.active, key=lambda stream: (-stream.turns, -stream.level)):
            level, turns = (stream.level, stream.turns - 1) if stream.turns > 1 else (stream.level - 1, 1)
            if level < stream.player.now.level:
                continue
            others = [other.cost() for other in self.active if other is not stream]
            if self._sum([*others, stream.cost(level, turns)])[0] < AIM:
                stream.level, stream.turns = level, turns
                return

    def refusal(self, new):
        """Why a mapping with more layers than now does not fit, or "". Any thread may ask."""
        for _ in range(5):
            try:
                return self._refusal(new)
            except RuntimeError:
                continue    # a frame has just been measured
        return ""

    def _refusal(self, new):
        now = {layer.id for layer in busy(self.studio.plans.mapping) if layer.content.kind in KINDS} if self.studio.plans.on else set()
        more = [layer for layer in busy(new) if layer.content.kind in KINDS and layer.id not in now]
        usual = self.measured.usual()
        if not more or usual is None or not self.active:
            return ""
        least = [stream.cost(len(SIZES) - 1, TURNS) for stream in self.active]
        before, after = self._sum(least)[0], self._sum([*least, *[tuple(value / TURNS for value in usual)] * len(more)])[0]
        if after <= FULL:
            return ""
        return (f"This is one layer too many. The visuals that are on need {before * 100:.0f} % of the time for a frame, even at their smallest size, "
                f"and another one would bring that to {after * 100:.0f} %. Turn off a layer with visuals, or show a picture or a color here: those cost very little.")

    def _tell(self, now):
        """Let the controls know what is on."""
        if now - self._told < 0.25:
            return
        self._told = now
        # A layer that is off keeps its stream. Once it is to show something else, that one tells the wrong thing.
        contents = {layer.id: (layer.content.kind, layer.content.key, layer.content.color) for layer in self.studio.plans.mapping.layers}
        self.studio.stage_report = {
            "load": round(self.load, 2), "crowded": self.crowded,
            "layers": {number: stream.report() for number, stream in self.streams.items() if self._of[number][:3] == contents.get(number)},
            "tempo": self.clock.tempo, "beat": round(self.clock.place % self.clock.bar_beats, 2),
        }

    def close(self):
        for stream in self.streams.values():
            self._drop(stream)
        self.lights.close()
