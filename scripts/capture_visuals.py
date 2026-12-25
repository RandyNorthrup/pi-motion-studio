#!/usr/bin/env python3
"""Take the pictures of the visuals that come with the studio, for its library: ``assets/lightshow/<name>.jpg``.

Usage: python scripts/capture_visuals.py            after a change of one of them
       python scripts/capture_visuals.py --sheet    one large picture of all of them, for the README
"""

import argparse
from io import BytesIO
from pathlib import Path
import sys

from PIL import Image

from import_presets import THUMB, Reader, Stage, title

ROOT = Path(__file__).resolve().parent.parent
OWN, SHEET = ROOT / "motion_studio" / "assets" / "lightshow", ROOT / "docs" / "screenshots" / "visuals.jpg"
COLUMNS, LARGE = 3, (640, 360)


def main():
    parser = argparse.ArgumentParser(description="Take the pictures of the visuals that come with the studio")
    parser.add_argument("--sheet", action="store_true", help=f"make {SHEET.relative_to(ROOT).as_posix()} instead")
    sheet = parser.parse_args().sheet
    stage, read, pictures = Stage(LARGE if sheet else THUMB), Reader({}), []
    for file in sorted(OWN.glob("*.milk")):
        entry = stage.judge(title(file.name), file.read_text(encoding="latin-1"), read)
        if isinstance(entry, str):
            sys.exit(f"{file.name}: {entry}")
        print(f"{file.stem}: grade {entry.score:.2f}, {entry.flashes:.1f} flashes in a second")
        pictures.append(entry.thumb)
        if not sheet:
            file.with_suffix(".jpg").write_bytes(entry.thumb)
    if sheet:
        width, height = LARGE
        whole = Image.new("RGB", (COLUMNS * width, -(-len(pictures) // COLUMNS) * height))
        for number, picture in enumerate(pictures):
            whole.paste(Image.open(BytesIO(picture)), (number % COLUMNS * width, number // COLUMNS * height))
        whole = whole.resize((whole.width * 2 // 3, whole.height * 2 // 3), Image.Resampling.LANCZOS)
        whole.save(SHEET, quality=84, optimize=True, progressive=True)


if __name__ == "__main__":
    main()
