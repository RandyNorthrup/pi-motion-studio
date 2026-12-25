#!/usr/bin/env python3
"""Measure how many layers this computer can show at once, and what each kind of layer costs.

It needs the display for itself, so stop the studio first. It reads the collection
through a link in a folder of its own and builds its own copy of the engine, so
that an installed studio stays as it is.

Usage: python scripts/bench_layers.py --out layers.json              about ten minutes on a Raspberry Pi 3
       python scripts/bench_layers.py --quick --hidden                a quick look on a workstation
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
from time import perf_counter

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pygame

from motion_studio.engine.gl import GLError
from motion_studio.engine.render import Renderer, Texture
from motion_studio.lightshow import library, native
from motion_studio.lightshow.canvas import MOST_AREA, Canvas, Effects, prepare
from motion_studio.lightshow.compose import Compositor
from motion_studio.lightshow.eel import EelError
from motion_studio.lightshow.mapping import Zone
from motion_studio.lightshow.sources import Music

SIZES = (1024, 576), (768, 432), (640, 360), (512, 288), (384, 216)
MESHES = (48, 27), (32, 18), (24, 14)
KINDS = {"plain": (0, 0), "light": (1, 100), "medium": (101, 240), "heavy": (241, 420)}  # calculations of the shaders for a point
MOST, FRAME = 6, 1000 / 60
WHOLE = ((0, 0), (1, 0), (1, 1), (0, 1))


def engine_with(mesh, folder):
    """The engine, built with a net of another size."""
    original, text = native.SOURCE, native.SOURCE.read_text(encoding="utf-8")
    usual = "COLUMNS = 48, ROWS = 27"
    if usual not in text:
        raise SystemExit("the net of the engine has changed, please adapt this script")
    source = folder / f"engine-{mesh[0]}.c"
    source.write_text(text.replace(usual, f"COLUMNS = {mesh[0]}, ROWS = {mesh[1]}"), encoding="utf-8")
    native.SOURCE, native.CACHE = source, folder / f"mesh-{mesh[0]}"
    try:
        engine = native.Engine()
    finally:
        native.SOURCE = original
    engine.start(7)
    return engine


class Layer:
    """One visual that runs in a canvas of its own."""

    def __init__(self, ren, engine, picture, size, stock):
        self.ren, self.engine, self.picture = ren, engine, picture
        prepare(picture)
        effects = Effects(ren, picture, stock) if picture.warp or picture.comp else None
        while effects is not None and not effects.finish():
            pass
        self.running, self.canvas, self.frames = engine.open(picture.data), Canvas(ren, size, effects), 0
        if picture.thumb is not None:
            self.canvas.feed(Texture.from_array(ren, picture.thumb))

    def draw(self, time, sharing=1):
        address, room = self.canvas.lend(sharing)
        self.engine.frame(self.running, time, 60, 0.3, address, room, MOST_AREA)
        self.canvas.draw(self.engine, time, age=self.frames / 60, frame=self.frames)
        self.frames += 1
        return self.canvas.picture()


def choose(shelf, each):
    """Some visuals of each kind, always the same ones."""
    found = {kind: [] for kind in KINDS}
    ids = shelf.ids("best") or shelf.ids("all")
    for number in ids[::max(1, len(ids) // 3000)]:
        if all(len(pictures) >= each for pictures in found.values()):
            break
        try:
            picture = shelf.picture(number)
        except EelError:
            continue
        for kind, (low, high) in KINDS.items():
            if low <= picture.cost <= high and len(found[kind]) < each:
                found[kind].append(picture)
    return found


def measure(ren, engine, work, frames, warm=12):
    """(milliseconds of the processor, of the graphics chip), the usual frame of many. ``work`` records what is measured."""
    music, taken = Music(), []
    for number in range(frames + warm):
        ren.clear()
        engine.hear(music.listen(1 / 60), 60, 60)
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
            taken.append(((sent - began) * 1000, (done - recorded) * 1000))
    return tuple(round(statistics.median(values), 2) for values in zip(*taken, strict=True))


def play(ren, engine, layers, compositor, seconds, turns=1):
    """Show layers for a while. With ``turns`` above 1 only every such layer moves in a frame. Returns (frames in a second, slow ones in percent)."""
    music, places = Music(), [compositor.place(Zone(id=f"p{i}", name="", points=WHOLE)) for i in range(len(layers))]
    pictures, times, number, last = [None] * len(layers), [], 0, perf_counter()
    until = last + seconds + 0.5
    while last < until:
        ren.clear()
        engine.hear(music.listen(1 / 60), 60, 60)
        moving = [i for i in range(len(layers)) if pictures[i] is None or (i + number) % turns == 0]
        for place, i in enumerate(moving):
            pictures[i] = layers[i].draw(number / 60, len(moving) - place)
        for i, picture in enumerate(pictures):
            compositor.draw(places[i], picture, 1.0 if i == 0 else 0.5, "normal" if i == 0 else "screen")
        ren.present()
        now = perf_counter()
        times.append(now - last)
        number, last = number + 1, now
    times = times[len(times) // 6:]
    return round(len(times) / sum(times), 1), round(100 * sum(taken > 1.5 / 60 for taken in times) / len(times), 1)


def cheap(ren, engine, frames):
    """What everything costs that no engine has to calculate."""
    random = np.random.default_rng(1)
    photo = Texture.from_array(ren, random.integers(0, 256, (720, 1280, 3), np.uint8))
    film, stills = Texture.from_array(ren, np.zeros((360, 640, 3), np.uint8)), random.integers(0, 256, (4, 360, 640, 3), np.uint8)
    soft = Zone(id="soft", name="", points=WHOLE, soft=0.2)
    corners = Zone(id="corners", name="", points=((0.1, 0.05), (0.9, 0.2), (0.85, 0.95), (0.05, 0.8)), fit="stretch")
    small = Zone(id="small", name="", points=((0.1, 0.1), (0.5, 0.1), (0.5, 0.5), (0.1, 0.5)))
    whole = Zone(id="whole", name="", points=WHOLE)
    star = Zone(id="star", name="", shape="polygon", points=tuple(
        (0.5 + 0.45 * (1 - i % 2 * 0.4) * np.cos(i * np.pi / 16), 0.5 + 0.45 * (1 - i % 2 * 0.4) * np.sin(i * np.pi / 16)) for i in range(32)))
    compositor, result = Compositor(ren), {}

    def shown(zone, picture, blend="normal"):
        place = compositor.place(zone)
        compositor.outline(place)
        return lambda _time: compositor.draw(place, picture, 0.8, blend)

    def outlined(zone):
        def work(_time):
            place = compositor.place(zone)
            place.mask = None
            compositor.outline(place)
        return work

    def video(time):
        film.update(stills[int(time * 60) % 4])
        compositor.draw(compositor.place(whole), film)

    for name, work in {
        "nothing": lambda _time: None, "color, whole": shown(whole, (200, 30, 30)), "picture, whole": shown(whole, photo),
        "picture, whole, add": shown(whole, photo, "add"), "picture, whole, multiply": shown(whole, photo, "multiply"),
        "picture, soft edge": shown(soft, photo), "picture, four corners": shown(corners, photo), "picture, quarter of the width": shown(small, photo),
        "video 640x360, new in every frame": video, "outline, 4 corners": outlined(corners), "outline, 32 corners": outlined(star),
    }.items():
        result[name] = measure(ren, engine, work, frames)
    return result


def decoding(folder):
    """Milliseconds to decode a frame of a film, or why that is not possible."""
    try:
        import cv2
    except ImportError:
        return "OpenCV is not installed"
    result = {}
    for code, suffix in (("mp4v", ".mp4"), ("avc1", ".mp4"), ("MJPG", ".avi")):
        for size in ((640, 360), (1280, 720)):
            path = str(folder / f"{code}-{size[0]}{suffix}")
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*code), 25, size)
            if not writer.isOpened():
                continue
            for i in range(50):
                frame = np.full((size[1], size[0], 3), 30, np.uint8)
                cv2.circle(frame, (i * 12, size[1] // 2), size[1] // 3, (40, 200, 240), -1)
                writer.write(frame)
            writer.release()
            reader, times = cv2.VideoCapture(path), []
            while True:
                began = perf_counter()
                if not reader.read()[0]:
                    break
                times.append((perf_counter() - began) * 1000)
            if times:
                result[f"{code} {size[0]}x{size[1]}"] = round(statistics.mean(times), 2)
    return result


def main():
    parser = argparse.ArgumentParser(description="Measure how many layers this computer can show at once")
    parser.add_argument("--visuals", type=Path, default=library.PATH, help="the collection (default: %(default)s)")
    parser.add_argument("--out", type=Path, help="write the results here as well")
    parser.add_argument("--hidden", action="store_true", help="without a window")
    parser.add_argument("--quick", action="store_true", help="fewer visuals and shorter")
    parser.add_argument("--no-vsync", action="store_true", help="do not wait for the display")
    options = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    folder = Path(tempfile.mkdtemp(prefix="bench-", dir=options.visuals.parent if options.visuals.is_file() else None))
    try:
        run(options, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(options, folder):
    def say(*words):
        print(*words, file=sys.stderr, flush=True)

    each, frames, seconds = (1, 20, 1.0) if options.quick else (3, 45, 4.0)
    shelf_file = folder / "lightshow.db"
    if options.visuals.is_file():
        os.link(options.visuals, shelf_file)
    say("building the engine")
    engines = {mesh: engine_with(mesh, folder) for mesh in (MESHES[:1] if options.quick else MESHES)}
    engine = engines[MESHES[0]]
    pygame.display.init()
    ren = Renderer(hidden=options.hidden, vsync=not options.no_vsync)
    shelf = library.Library(engine, shelf_file)
    found = choose(shelf, each)
    stock, report = {}, {
        "computer": platform.platform(), "graphics": ren.description, "driver": pygame.display.get_driver(), "display": pygame.display.get_window_size(),
        "visuals": {kind: [picture.name for picture in pictures] for kind, pictures in found.items()}, "frame": round(FRAME, 2),
    }

    say("what one visual costs: milliseconds of the processor and of the graphics chip")
    solo = report["solo"] = {}
    for kind, pictures in found.items():
        for size in SIZES:
            costs = []
            for picture in pictures:
                try:
                    layer = Layer(ren, engine, picture, size, stock)
                except (GLError, native.EngineError) as error:
                    say("  left out", picture.name, error)
                    continue
                costs.append(measure(ren, engine, layer.draw, frames))
            if costs:
                usual = [round(statistics.mean(values), 2) for values in zip(*costs, strict=True)]
                solo.setdefault(kind, {})["{}x{}".format(*size)] = {"cpu": usual[0], "gpu": usual[1], "each": costs}
                say(f"  {kind:7} {size[0]:4} x {size[1]:3}: {usual[0]:6.2f} {usual[1]:6.2f}")

    say("with a coarser net")
    nets = report["nets"] = {}
    for mesh, other in engines.items():
        costs = [measure(ren, other, Layer(ren, other, picture, SIZES[2], stock).draw, frames) for picture in found["plain"]]
        if costs:
            nets["{}x{}".format(*mesh)] = usual = [round(statistics.mean(values), 2) for values in zip(*costs, strict=True)]
            say(f"  {mesh[0]} x {mesh[1]}: {usual[0]:6.2f} {usual[1]:6.2f}")

    say("without an engine")
    report["cheap"] = cheap(ren, engine, frames)
    for name, (cpu, gpu) in report["cheap"].items():
        say(f"  {name:36} {cpu:6.2f} {gpu:6.2f}")

    say("together: frames in a second and slow ones in percent, all moving in each frame, and taking turns")
    together = report["together"] = []
    mixed = [picture for group in zip(*([p for p in pictures] for pictures in found.values() if pictures), strict=False) for picture in group]
    sets = {"plain": found["plain"], "mixed": mixed}
    for name, pictures in sets.items():
        for size in SIZES if pictures else ():
            for count in range(1, (3 if options.quick else MOST) + 1):
                layers = []
                for i in range(count):
                    try:
                        layers.append(Layer(ren, engine, pictures[i % len(pictures)], size, stock))
                    except (GLError, native.EngineError):
                        continue
                full = play(ren, engine, layers, Compositor(ren), seconds)
                turns = play(ren, engine, layers, Compositor(ren), seconds, 2) if count > 1 else full
                together.append({"visuals": name, "size": "{}x{}".format(*size), "layers": count, "all": full, "turns": turns})
                say(f"  {name:6} {size[0]:4} x {size[1]:3} x {count}: {full[0]:5.1f} ({full[1]:5.1f} %)   {turns[0]:5.1f} ({turns[1]:5.1f} %)")
                if turns[0] < 12:
                    break
    report["decoding"] = decoding(folder)
    say("decoding a film:", report["decoding"])
    shelf.close()
    pygame.quit()
    text = json.dumps(report, indent=1)
    if options.out:
        options.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
