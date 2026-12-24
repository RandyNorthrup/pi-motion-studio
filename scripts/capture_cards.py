#!/usr/bin/env python3
"""Take the pictures of all scenes that the controls show: ``assets/cards/<scene>.jpg``.

Usage: python scripts/capture_cards.py [scene ...]
       python scripts/capture_cards.py --large scene ...    full size, for docs/screenshots
"""

import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from PIL import Image

from motion_studio.gfx import ASSETS_DIR, GfxEngine
from motion_studio.scenes import SCENES
from motion_studio.simulation import players
from motion_studio.stage import Room

SIZE = 480, 270
RATE = 60
# The most telling moment, in seconds.
MOMENTS = {"safari": 8.6, "planet_earth": 9.0, "world_explorer": 7.0, "map_quest": 9.0, "bowling": 11.0, "thin_ice": 7.0, "frosty_window": 7.0, "picnic_patrol": 20.0, "light_trails": 42.0, "robot_boxing": 7.6}
AGAINST_THE_COMPUTER = ("soccer",)


class Silence:
    def __getattr__(self, _name):
        return lambda *_args, **_options: None


def capture(gfx, cls, seconds, hud=False):
    scene, room = cls(gfx, Silence()), Room(players=1 if cls.id in AGAINST_THE_COMPUTER else 2)
    for frame in range(int(seconds * RATE)):
        blobs, mask, flow = players(2, frame / RATE)
        if frame % 2 == 0:
            room.field.update(mask, flow, 2 / RATE)
        room.blobs = blobs
        room.advance(1 / RATE)
        scene.advance(1 / RATE, room)
        # Every frame has to be drawn: trails, water and frost build up on the graphics chip.
        gfx.ren.clear()
        scene.render(room, hud=hud)
        if frame < int(seconds * RATE) - 1:
            gfx.ren.present()
    picture = Image.fromarray(gfx.ren.screenshot()).convert("RGB")
    gfx.ren.present()
    return picture


def main():
    names = [name for name in sys.argv[1:] if name != "--large"]
    large = len(names) < len(sys.argv) - 1
    gfx = GfxEngine(hidden=True, vsync=False)
    folder = ASSETS_DIR.parent.parent / "docs" / "screenshots" if large else ASSETS_DIR / "cards"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names or SCENES:
        started = time.monotonic()
        picture = capture(gfx, SCENES[name], MOMENTS.get(name, 6.5), hud=large)
        if not large:
            picture = picture.resize(SIZE, Image.Resampling.LANCZOS)
        picture.save(folder / f"{name}.jpg", quality=84, optimize=True, progressive=True)
        print(f"{name}: {time.monotonic() - started:.1f} s")


if __name__ == "__main__":
    main()
