#!/usr/bin/env python3
"""Take the pictures of the visuals that come with the studio, for its library: ``assets/lightshow/<name>.jpg``.

Usage: python scripts/capture_visuals.py            after a change of one of them
"""

from pathlib import Path
import sys

from import_presets import THUMB, Reader, Stage, title

OWN = Path(__file__).resolve().parent.parent / "motion_studio" / "assets" / "lightshow"


def main():
    stage, read = Stage(THUMB), Reader({})
    for file in sorted(OWN.glob("*.milk")):
        entry = stage.judge(title(file.name), file.read_text(encoding="latin-1"), read)
        if isinstance(entry, str):
            sys.exit(f"{file.name}: {entry}")
        print(f"{file.stem}: grade {entry.score:.2f}, {entry.flashes:.1f} flashes in a second")
        file.with_suffix(".jpg").write_bytes(entry.thumb)


if __name__ == "__main__":
    main()
