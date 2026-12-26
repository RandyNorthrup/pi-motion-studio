#!/usr/bin/env python3
"""Measure what the effects cost: each of them, several together, a knob that moves by itself, and the crossfader.

It needs the display for itself, so stop the studio first, or try it with --hidden.
It keeps its settings and visuals in a folder of its own, so that an installed
studio stays as it is.

Usage: python scripts/bench_effects.py --out effects.json                  about three minutes on a Raspberry Pi 3
       python scripts/bench_effects.py --quick --hidden                    a quick look on a workstation
       python scripts/bench_effects.py --size 640x360 --only alone         one part, with a smaller picture
"""

import argparse
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import statistics
import sys
import tempfile
from time import perf_counter, sleep
from types import SimpleNamespace

BARE = sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if BARE:
    os.environ.setdefault("SDL_VIDEODRIVER", "offscreen" if "--hidden" in sys.argv else "kmsdrm")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pygame

from motion_studio import config
from motion_studio.engine.render import Texture
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import library, mixer
from motion_studio.lightshow.compose import Compositor
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.effects import KINDS, Effect
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Zone
from motion_studio.lightshow.rack import Rack, Rig, passes
from motion_studio.studio import Studio

FRAME = 1000 / 60
PARTS = "alone", "together", "crossfader", "show"
TOGETHER = {
    "three that share a pass": ("hue", "mirror", "vignette"), "three that need more passes": ("blur", "glow", "trails"), "a usual three": ("kaleido", "trails", "hue"),
    "six that share a pass": ("hue", "mirror", "vignette", "waves", "levels", "spin"),
}
MOVES = {"beat": {"source": "beat"}, "bass": {"source": "bass"}, "wander": {"source": "time", "shape": "wander"}}


def one(kind, number=1, **facts):
    return Effect.read({"id": f"e{number}", "kind": kind, **facts})


def moved(kind, number=1):
    """An effect with everything that it has moving by itself."""
    ways = list(MOVES.values())
    return one(kind, number, moves=[{**ways[place % len(ways)], "low": 0.2, "high": 0.8} for place in range(len(KINDS[kind].knobs) + 1)])


def measure(ren, work, frames, warm=10):
    """The usual frame of many, in milliseconds: (Python alone, the processor with the driver, the graphics chip). ``work`` records what is measured."""
    taken = []
    for number in range(frames + warm):
        ren.clear()
        ren.finish()
        began = perf_counter()
        work(number / 60)
        recorded = perf_counter()
        ren.flush()
        sent = perf_counter()
        ren.finish()
        done = perf_counter()
        ren.present()
        if number >= warm:
            taken.append(((recorded - began) * 1000, (sent - began) * 1000, (done - recorded) * 1000))
    return tuple(round(statistics.median(values), 3) for values in zip(*taken, strict=True))


class Bench:
    """A picture that is new in every frame, and a clock with 120 beats in a minute."""

    def __init__(self, ren, size, frames):
        self.ren, self.frames, self.rig = ren, frames, Rig()
        noise = np.random.default_rng(1).integers(0, 256, (size[1] // 16, size[0] // 16, 3), np.uint8)
        self.photo, self.picture = Texture.from_array(ren, np.kron(noise, np.ones((16, 16, 1), np.uint8))), ren.target(*size)
        self.clock = SimpleNamespace(place=0.0, tempo=120.0)
        ren.draw_to(self.picture)
        ren.backdrop(self.photo)
        ren.draw_to(None)

    def tick(self, time):
        self.clock.place = time * 2
        self.rig.tick(1 / 60, 20 + time, self.clock, lambda: (1.2, 1.0, 0.8), 0.5, True)

    def with_effects(self, *effects):
        """What showing the picture takes, with these effects on it."""
        rack, mapping = Rack(self.ren, self.rig), Mapping(effects=effects)

        def frame(time):
            self.tick(time)
            rack.show(self.picture, mapping.chain())

        return measure(self.ren, frame, self.frames)

    def layers(self, mapping, mix):
        """What two layers on two sides take, with their effects."""
        compositor, racks = Compositor(self.ren), {layer.id: Rack(self.ren, self.rig) for layer in mapping.layers}
        fader = mixer.Crossfader(SimpleNamespace(mix=mix, mix_goal=None, mix_seconds=4))

        def frame(time):
            self.tick(time)
            fader.tick(1 / 60)
            shares, places = fader.shares(mapping, self.rig.mover), compositor.places(mapping.zones)
            for layer in mapping.layers:
                much = shares.get(("z", layer.id), 0)
                if much > 0:
                    compositor.draw(places[0][1], racks[layer.id].run(self.picture, mapping.chain(layer.id)), much, layer.blend)

        return measure(self.ren, frame, self.frames)


def alone(bench):
    """Each effect on its own, the same with knobs that move by themselves for a few, and what there is without any."""
    result = {"no effect": bench.with_effects()}
    for kind, facts in KINDS.items():
        result[facts.title] = bench.with_effects(one(kind))
    for kind in "levels", "kaleido", "blur":
        result[f"{KINDS[kind].title}, moving by itself"] = bench.with_effects(moved(kind))
    return result


def together(bench):
    result = {}
    for name, kinds in TOGETHER.items():
        result[f"{name} ({len(passes(kinds))})"] = bench.with_effects(*(one(kind, number) for number, kind in enumerate(kinds)))
        result[f"{name}, all moving ({len(passes(kinds))})"] = bench.with_effects(*(moved(kind, number) for number, kind in enumerate(kinds)))
    return result


def crossfader(bench):
    result, zones = {}, (Zone("z", layers=("a", "b")),)
    for name, blend, chain in ("two layers", "normal", ()), ("two layers, add", "add", ()), ("two layers with an effect each", "normal", (one("hue"),)):
        mapping = Mapping((Layer("a", side="a", effects=chain), Layer("b", side="b", blend=blend, effects=chain)), zones)
        for place, mix in ("on the left", 0), ("in the middle", 50):
            result[f"{name}, {place}"] = bench.layers(mapping, mix)
    return result


def show(ren, gfx, folder, frames):
    """The whole studio with its own visuals: milliseconds of the processor for a frame, and of the graphics chip."""
    from motion_studio.app import Show

    config.CONFIG_FILE, library.PATH = folder / "studio.json", folder / "lightshow.db"
    studio = Studio()
    studio.ears = Ears(studio, invent=True)
    studio.apply({"live": True, "show_order": "one"})
    stage, now, result = Show(studio, gfx, studio.ears), 0.0, {}

    def run(count):
        nonlocal now
        taken = []
        for _ in range(count):
            ren.finish()
            began = perf_counter()
            stage.frame(1 / 60, now)
            recorded = perf_counter()
            ren.flush()
            sent = perf_counter()
            ren.finish()
            taken.append(((recorded - began) * 1000, (sent - began) * 1000, (perf_counter() - recorded) * 1000))
            ren.present()
            now += 1 / 60
        return tuple(round(statistics.median(values), 3) for values in zip(*taken, strict=True))

    def usual(name):
        """What a frame takes, after the measurements at the start."""
        run(90)
        result[name] = run(frames * 3)

    until = perf_counter() + 90
    while stage.lights is None or stage.lights.picture is None:
        run(1)
        sleep(0.02)
        if perf_counter() > until:
            raise SystemExit(f"no visual has come on: {stage.lights and stage.lights.problem}")
    plans, three = studio.plans, tuple(one(kind, number) for number, kind in enumerate(TOGETHER["a usual three"]))
    usual("the show, no effect")
    for name, chain in ("one effect", three[2:]), ("three effects", three), ("three effects, all moving", tuple(moved(effect.kind, number) for number, effect in enumerate(three))):
        plans.change(Mapping(effects=chain))
        usual(f"the show, {name}")
    layers = Layer("a", side="a"), Layer("b", content=Content("color", color=(90, 20, 160)), side="b", blend="add")
    plans.change(Mapping(layers, (Zone("z", layers=("a", "b")),)))
    plans.switch(True)
    usual("a mapping, no effect, crossfader on the left")
    studio.apply({"mix": 50})
    usual("a mapping, no effect, crossfader in the middle")
    plans.change(Mapping(layers, (Zone("z", layers=("a", "b")),), three[2:]))
    usual("a mapping, one effect, crossfader in the middle")
    stage.close()
    studio.ears.close()
    return result


def size_of(text):
    width, _, height = text.partition("x")
    try:
        size = int(width), int(height)
    except ValueError:
        size = 0, 0
    if not all(16 <= side <= 2048 for side in size):
        raise argparse.ArgumentTypeError("a size looks like 1024x576")
    return size


def main():
    parser = argparse.ArgumentParser(description="Measure what the effects cost")
    parser.add_argument("--size", type=size_of, default=(1024, 576), help="of the picture (default: 1024x576, the largest one of the show)")
    parser.add_argument("--out", type=Path, help="write the results here as well")
    parser.add_argument("--hidden", action="store_true", help="without a window, and without a display on a Raspberry Pi")
    parser.add_argument("--quick", action="store_true", help="fewer frames")
    parser.add_argument("--only", nargs="+", choices=PARTS, metavar="PART", help=f"only some parts: {', '.join(PARTS)}")
    parser.add_argument("--no-vsync", action="store_true", help="do not wait for the display")
    options = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    folder = Path(tempfile.mkdtemp(prefix="bench-"))
    try:
        run(options, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(options, folder):
    def say(*words):
        print(*words, file=sys.stderr, flush=True)

    config.CONFIG_FILE = folder / "studio.json"
    try:
        gfx = GfxEngine(hidden=options.hidden, vsync=not options.no_vsync)
    except pygame.error as error:
        raise SystemExit(f"there is no way to draw: {error}. " + ("SDL cannot work without a display here: stop the studio and leave out --hidden." if options.hidden else "Is the studio still on?")) from error
    ren, frames = gfx.ren, 20 if options.quick else 60
    report = {"computer": platform.platform(), "graphics": ren.description, "driver": pygame.display.get_driver(), "display": pygame.display.get_window_size(),
              "size": options.size, "columns": ["Python", "processor", "graphics chip"]}
    bench = Bench(ren, options.size, frames)
    say(f"milliseconds of a frame, out of {FRAME:.1f}: Python, the processor as a whole, and the graphics chip")
    for part, work in {"alone": lambda: alone(bench), "together": lambda: together(bench), "crossfader": lambda: crossfader(bench), "show": lambda: show(ren, gfx, folder, frames)}.items():
        if part in (options.only or PARTS):
            say(part)
            report[part] = work()
            for name, costs in report[part].items():
                say(f"  {name:58}", *(f"{value:8.3f}" for value in costs))
    pygame.quit()
    text = json.dumps(report, indent=1)
    if options.out:
        options.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
