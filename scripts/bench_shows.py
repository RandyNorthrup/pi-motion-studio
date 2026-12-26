#!/usr/bin/env python3
"""Play every ready show for some seconds, and measure how smoothly it runs.

It needs the display for itself, so stop the studio first, or try it with --hidden.
It keeps its settings and favorites in a folder of its own, so that an installed
studio stays as it is. The large collection of visuals is only read.

Usage: python scripts/bench_shows.py --out shows.json              about seven minutes on a Raspberry Pi 3
       python scripts/bench_shows.py --only wedding rock --words   some of them, with names, which take a few zones more
       python scripts/bench_shows.py --hidden --quick              a quick look on a workstation

For each show, in the size and at the pace that the studio settles on by itself:
the frames in a second, the usual frame, the slowest of 20 and the slowest of all in
milliseconds, how many frames came late, then what a frame takes without the wait
for the display: Python, the processor as a whole, and the graphics chip. At the
end the size of the visuals, and in every how many frames they move.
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

BARE = sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if BARE:
    os.environ.setdefault("SDL_VIDEODRIVER", "offscreen" if "--hidden" in sys.argv else "kmsdrm")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pygame

from motion_studio import config
from motion_studio.app import Show
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import library
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.shows import CATALOG
from motion_studio.studio import Studio

FRAME = 1000 / 60
LATE = 1.5              # so many times the usual length of a frame of the display is late
COLUMNS = {"fps": 6, "usual": 7, "1 in 20": 8, "worst": 7, "late %": 7, "Python": 7, "cpu": 7, "gpu": 7, "zones": 6}


def middle(values):
    return round(statistics.median(values), 2)


class Bench:
    """A studio of its own that plays to made-up music."""

    def __init__(self, options, folder):
        real, config.CONFIG_FILE, library.PATH = library.PATH, folder / "studio.json", folder / "lightshow.db"
        if real.is_file():
            os.link(real, library.PATH)     # favorites are written beside it, so into the folder that is thrown away
        self.gfx, self.options = GfxEngine(hidden=options.hidden, vsync=not options.no_vsync), options
        self.studio = Studio()
        self.studio.ears = Ears(self.studio, invent=True)
        self.studio.apply({"live": True})
        self.show, self.last = Show(self.studio, self.gfx, self.studio.ears), perf_counter()
        self.play(120, until=lambda: self.show.lights.picture is not None)
        if self.show.lights.picture is None:
            raise SystemExit(f"no visual has come on: {self.show.lights.problem}")

    def frame(self):
        """One frame as the studio draws it. Returns the milliseconds since the one before."""
        now = perf_counter()
        took, self.last = now - self.last, now
        self.show.frame(min(took, 0.1), now)
        self.gfx.ren.present()
        return took * 1000

    def play(self, seconds, until=None):
        """Let time pass. Returns the lengths of all frames."""
        end, taken = perf_counter() + seconds, []
        while perf_counter() < end and not (until and until()):
            taken.append(self.frame())
            if self.options.no_vsync or self.options.hidden:
                sleep(max(0.0, FRAME / 1000 - (perf_counter() - self.last)))
        return taken

    def costs(self, count):
        """What a frame takes: (Python, the processor with the driver, the graphics chip)."""
        ren, taken = self.gfx.ren, []
        for _ in range(count):
            ren.finish()
            began = perf_counter()
            self.show.frame(1 / 60, began)
            recorded = perf_counter()
            ren.flush()
            sent = perf_counter()
            ren.finish()
            taken.append(((recorded - began) * 1000, (sent - began) * 1000, (perf_counter() - recorded) * 1000))
            ren.present()
        self.last = perf_counter()
        return [middle(values) for values in zip(*taken, strict=True)]

    def streams(self):
        return [stream for stream in self.show.stage.streams.values() if stream.moving]

    def measure(self, key):
        """Play one show, and tell how it ran."""
        options, studio = self.options, self.studio
        studio.shows.start(key, words(CATALOG[key]) if options.words else {})
        self.play(30, until=lambda: self.streams() and all(stream.player.picture is not None for stream in self.streams()))
        self.play(options.settle)           # the studio finds the size and the pace that this computer can draw
        taken = sorted(self.play(options.seconds))
        python, cpu, gpu = self.costs(40)
        report = studio.stage_report
        visuals = [f"{layer['size'][0]}x{layer['size'][1]} every {layer['turns']}" for layer in report.get("layers", {}).values() if "size" in layer]
        return {
            "fps": round(1000 * len(taken) / sum(taken), 1), "usual": middle(taken), "1 in 20": round(taken[int(len(taken) * 0.95)], 1), "worst": round(taken[-1], 1),
            "late %": round(100 * sum(each > LATE * FRAME for each in taken) / len(taken), 1), "Python": python, "cpu": cpu, "gpu": gpu, "zones": len(studio.plans.mapping.zones),
            "visuals": visuals, "crowded": report.get("crowded", False), "problems": [layer["problem"] for layer in report.get("layers", {}).values() if layer.get("problem")],
        }

    def close(self):
        library = self.show.lights.library
        self.show.close()
        self.studio.ears.close()
        if library is not None:
            library.close()
        pygame.quit()


def words(show):
    """Something for every field of a show."""
    return {field.key: field.options[-1][0] if field.options else "50"[:field.most] if field.digits else "Maximiliana & Bartholomew"[:field.most].strip(" &") for field in show.fields}


def main():
    parser = argparse.ArgumentParser(description="Measure how smoothly the ready shows run")
    parser.add_argument("--only", nargs="+", choices=CATALOG, metavar="SHOW", help=f"only some of them: {', '.join(CATALOG)}")
    parser.add_argument("--seconds", type=float, default=8, help="to measure each one (default: 8)")
    parser.add_argument("--settle", type=float, default=6, help="to wait before that, until the studio has found its pace (default: 6)")
    parser.add_argument("--words", action="store_true", help="with a name and a number in every show that has them")
    parser.add_argument("--quick", action="store_true", help="one second for each")
    parser.add_argument("--out", type=Path, help="write the results here as well")
    parser.add_argument("--hidden", action="store_true", help="without a window, and without a display on a Raspberry Pi")
    parser.add_argument("--no-vsync", action="store_true", help="do not wait for the display")
    options = parser.parse_args()
    if options.quick:
        options.seconds, options.settle = 1, 0.5
    logging.basicConfig(level=logging.WARNING)
    # Beside the collection, because a file can only have a second name on the same disk.
    folder = Path(tempfile.mkdtemp(prefix="bench-", dir=library.PATH.parent if library.PATH.is_file() else None))
    try:
        run(options, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(options, folder):
    def say(*parts):
        print(*parts, file=sys.stderr, flush=True)

    try:
        bench = Bench(options, folder)
    except pygame.error as error:
        raise SystemExit(f"there is no way to draw: {error}. " + ("SDL cannot work without a display here: stop the studio and leave out --hidden." if options.hidden else "Is the studio still on?")) from error
    report = {"computer": platform.platform(), "graphics": bench.gfx.ren.description, "driver": pygame.display.get_driver(), "display": pygame.display.get_window_size(),
              "collection": library.PATH.is_file(), "words": options.words, "shows": {}}
    say(f"{'':14}" + "".join(f"{name:>{wide}}" for name, wide in COLUMNS.items()) + "  visuals")
    try:
        for key in options.only or CATALOG:
            found = report["shows"][key] = bench.measure(key)
            more = ", ".join([*found["visuals"], *(["too much for this computer"] if found["crowded"] else []), *found["problems"]])
            say(f"{key:14}" + "".join(f"{found[name]:>{wide}}" for name, wide in COLUMNS.items()) + f"  {more}")
    finally:
        bench.close()
    text = json.dumps(report, indent=1)
    if options.out:
        options.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
