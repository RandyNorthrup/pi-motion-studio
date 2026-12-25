#!/usr/bin/env python3
"""Draw every letter of the typeface into one image, for the menus on the projection. Run on a workstation."""

import json
from pathlib import Path
import unicodedata

import numpy as np
from PIL import Image
import pygame

FONTS = Path(__file__).resolve().parent.parent / "motion_studio" / "assets" / "fonts"
FACE = "BarlowSemiCondensed-SemiBold.ttf"
SIZES = 20, 28, 40, 60
ASCII = "".join(map(chr, range(32, 127)))
CHARACTERS = ASCII + "".join(chr(c) for c in range(161, 383) if unicodedata.category(chr(c)) != "Cf") + "–—‘’“”•…−×→←"
WIDE = 1024


def gray(font, text):
    return pygame.surfarray.array_alpha(font.render(text, True, (255, 255, 255))).T.copy(order="C")


def main():
    pygame.init()
    cells, sizes = [], {}
    for size in SIZES:
        font = pygame.font.Font(str(FONTS / FACE), size)
        letters = {}
        for char in CHARACTERS:
            if font.metrics(char)[0] is None:
                continue
            # Some letters reach beyond their own width.
            face = np.pad(gray(font, char), 4)
            letters[char] = [font.size(char)[0], None]
            if face.any():
                ys, xs = np.nonzero(face.any(1))[0], np.nonzero(face.any(0))[0]
                y, x = ys[0] - 1, xs[0] - 1  # with one empty pixel around it
                # Offsets from the pen and from the middle of the line.
                letters[char][1] = [int(x) - 4, float(y - 4 - font.get_height() / 2)]
                cells.append((face[y:ys[-1] + 2, x:xs[-1] + 2], letters[char][1]))
        missing = [unicodedata.name(char) for char in ASCII if char not in letters]
        if missing:
            raise SystemExit(f"the font has no {', '.join(missing)}")
        sizes[size] = letters
    large = pygame.font.Font(str(FONTS / FACE), 100)
    pulls = ((a + b, large.size(a + b)[0] - large.size(a)[0] - large.size(b)[0]) for a in ASCII for b in ASCII)
    kerning = {pair: pull / 100 for pair, pull in pulls if pull}

    # Tall cells first, in rows.
    x = y = row = 0
    spots = []
    for image, place in sorted(cells, key=lambda cell: -len(cell[0])):
        h, w = image.shape
        if x + w > WIDE:
            x, y, row = 0, y + row, 0
        spots.append((x, y, image, place))
        x, row = x + w, max(row, h)
    sheet = np.zeros((y + row, WIDE), np.uint8)
    for x, y, image, place in spots:
        h, w = image.shape
        sheet[y:y + h, x:x + w] = image
        place += [w, h, x, y]
    Image.fromarray(sheet).save(FONTS / "letters.png", optimize=True)
    lines = [f'  "{size}": {json.dumps(letters, separators=(",", ":"))}' for size, letters in sizes.items()]
    text = '{\n "kerning": ' + json.dumps(kerning, separators=(",", ":")) + ',\n "sizes": {\n' + ",\n".join(lines) + "\n }\n}\n"
    (FONTS / "letters.json").write_text(text, encoding="utf-8", newline="\n")
    print(sheet.shape, len(sizes[SIZES[0]]), "characters", len(kerning), "kerning pairs")


if __name__ == "__main__":
    main()
