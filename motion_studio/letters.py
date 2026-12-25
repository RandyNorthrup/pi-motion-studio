"""Words as groups of ready letters from one image.

Drawing a new word with a font takes the Pi several frames. Placing letters
takes a fraction of a millisecond, and all text shares one draw call.
"""

from collections import OrderedDict, namedtuple
import json
import unicodedata

import numpy as np
from PIL import Image

from .engine.render import Texture

Word = namedtuple("Word", "width face")  # the face: the corners (x, y, u, v) of its letters around its center, or None


class Letters:
    KEEP = 300

    def __init__(self, ren, folder):
        layout = json.loads((folder / "letters.json").read_text(encoding="utf-8"))
        pixels = np.asarray(Image.open(folder / "letters.png").convert("L"))
        self.tex = Texture.from_array(ren, np.dstack((pixels, pixels)))
        self._kerning = layout["kerning"]
        self._sizes = [(int(size), letters) for size, letters in layout["sizes"].items()]
        self._words = OrderedDict()

    def word(self, text, size):
        """Place the letters of ``text``, from the drawn size that fits best."""
        key = text, size
        word = self._words.get(key)
        if word is None:
            word = self._words[key] = self._place(text, size)
            if len(self._words) > self.KEEP:
                self._words.popitem(last=False)
        else:
            self._words.move_to_end(key)
        return word

    def _place(self, text, size):
        drawn, letters = next((entry for entry in self._sizes if entry[0] * 1.08 >= size), self._sizes[-1])
        if not all(c in letters for c in text):
            text = "".join(c if c in letters else plain(c, letters) for c in text)
        pen, before, boxes = 0.0, "", []
        for c in text:
            pen += self._kerning.get(before + c, 0.0) * drawn
            advance, found = letters[c]
            if found:
                x, y, w, h, u, v = found
                boxes.append((pen + x, y, pen + x + w, y + h, u, v, u + w, v + h))
            pen += advance
            before = c
        scale = size / drawn
        return Word((pen + 4) * scale, self._corners(boxes, scale, pen / 2))

    def _corners(self, boxes, scale, middle):
        if not boxes:
            return None
        b = np.array(boxes, np.float32)
        b[:, (0, 2)] -= middle
        b *= (scale, scale, scale, scale, 1 / self.tex.width, 1 / self.tex.height, 1 / self.tex.width, 1 / self.tex.height)
        return b[:, ((0, 1, 4, 5), (2, 1, 6, 5), (0, 3, 4, 7), (2, 3, 6, 7))]


def plain(char, letters):
    """The closest letter that the font has."""
    base = unicodedata.normalize("NFKD", char)[0]
    return base if base in letters else "?"
