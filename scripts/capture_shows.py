#!/usr/bin/env python3
"""Take the pictures of the ready shows again, for the gallery at the projection and on the page of the controls.

    python scripts/capture_shows.py                         # all of them, into the app
    python scripts/capture_shows.py wedding rock            # only these
    python scripts/capture_shows.py --sheet shows.jpg       # and all pictures on one sheet

Do this after a show has got another look. The names in the pictures are invented. It takes the large collection of visuals,
which is only read. Without it, the shows would look like something else here than they do later.
"""

import argparse
from pathlib import Path
import random
import tempfile

from PIL import Image, ImageDraw, ImageFont
from screenshots import Scene

from motion_studio.lightshow.shows import CATALOG, PICTURES

SIZE = 480, 270
EXAMPLES = {        # what somebody might have typed, after how many seconds the show looks best, and which visuals chance chooses
    "birthday": ({"name": "Emma", "age": "30"}, 6, 1), "kids": ({"name": "Leo", "age": "5"}, 10, 1), "sweet": ({"kind": "quince", "name": "Isabella"}, 10, 1),
    "wedding": ({"names": "Emma & Noah", "date": "June 12, 2027"}, 10, 1), "anniversary": ({"names": "Ruth & Carl", "years": "50"}, 10, 1), "mitzvah": ({"name": "Noa", "kind": "bat"}, 6, 1),
    "graduation": ({}, 13, 1), "trance": ({}, 20, 1),
}


def shot(scene, key, words, seconds, seed):
    """The picture of a show after some seconds."""
    random.seed(seed)
    scene.studio.shows.start(key, words)
    streams = scene.show.stage.streams
    scene.wait(lambda: streams and all(stream.player.now is not None for stream in streams.values() if stream.moving), f"{key}: no visual came")
    scene.studio.shows.start(key, words)        # from the beginning, now that everything has been read
    scene.studio.set_toast("", seconds=0)
    scene.run(seconds)
    scene.show.frame(1 / 60, scene.now)
    picture = scene.picture().resize(SIZE, Image.Resampling.LANCZOS)
    scene.gfx.ren.present()
    return picture


def sheet(path, keys):
    """All pictures side by side, with their names."""
    columns, wide, high = 5, 384, 216
    page = Image.new("RGB", (columns * (wide + 8) + 8, -(-len(keys) // columns) * (high + 30) + 8), (24, 24, 28))
    draw, font = ImageDraw.Draw(page), ImageFont.truetype(PICTURES.parent / "fonts/BarlowSemiCondensed-Medium.ttf", 20)
    for number, key in enumerate(keys):
        x, y = 8 + number % columns * (wide + 8), 8 + number // columns * (high + 30)
        with Image.open(PICTURES / f"{key}.jpg") as picture:
            page.paste(picture.resize((wide, high), Image.Resampling.LANCZOS), (x, y))
        draw.text((x + 2, y + high + 3), f"{list(CATALOG).index(key) + 1}  {CATALOG[key].title}", fill=(255, 255, 255), font=font)
    page.save(path, quality=90)


def main():
    parser = argparse.ArgumentParser(description="Take the pictures of the ready shows.")
    parser.add_argument("shows", nargs="*", metavar="show", help=f"only these: {', '.join(CATALOG)}")
    parser.add_argument("--sheet", type=Path, help="also put all pictures on one sheet, into this file")
    arguments = parser.parse_args()
    unknown = [key for key in arguments.shows if key not in CATALOG]
    if unknown:
        parser.error(f"there is no show {', '.join(unknown)}")
    PICTURES.mkdir(exist_ok=True)
    if not (arguments.sheet and not arguments.shows and all((PICTURES / f"{key}.jpg").is_file() for key in CATALOG)):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            scene = Scene(Path(folder), PICTURES)
            for key in arguments.shows or CATALOG:
                shot(scene, key, *EXAMPLES.get(key, ({}, 10, 1))).save(PICTURES / f"{key}.jpg", quality=84, optimize=True, progressive=True)
                print("  ", key)
    if arguments.sheet:
        sheet(arguments.sheet, list(CATALOG))


if __name__ == "__main__":
    main()
