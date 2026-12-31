"""Text, plates and simple shapes on top of the GLES2 renderer in ``engine``."""

from pathlib import Path

import numpy as np
import pygame

from .engine.render import SCREEN_H as H, SCREEN_W as W, Region, Renderer, Texture
from .letters import Letters

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
# The studio is worked in the dark, so everything it draws is black and gray. Amber is what is chosen, red is live.
BLACK, PANEL, KEY = (13, 12, 11), (23, 22, 20), (46, 43, 38)
WHITE, SOFT = (242, 239, 233), (163, 157, 146)
SMALLEST, DOTS = 15, "…"      # size of letters that somebody can still read from a few steps away, and the end of a text that is too long
AMBER, RED, GREEN = (255, 171, 46), (255, 72, 56), (123, 216, 143)


class GfxEngine:
    """Owns the renderer, the lettering and the shapes."""

    def __init__(self, *, hidden=False, vsync=True):
        pygame.display.init()  # and nothing else: the sound output stays free for the music of a phone
        # Before the window: SDL shows an arrow with it, and moves it. On a display that is still off, because the app
        # before us has crashed, that crashes the graphics driver of the Raspberry Pi, and only the plug helps then.
        pygame.mouse.set_visible(False)
        self.ren = Renderer(hidden=hidden, vsync=vsync)
        self.letters = Letters(self.ren, ASSETS_DIR / "fonts")
        self._build_shapes()

    def _build_shapes(self):
        """A disc and a plate with round corners in one image, so that they need only one draw call."""
        y, x = np.mgrid[-1:1:128j, -1:1:128j].astype(np.float32) * 32
        corner = np.hypot(np.maximum(np.abs(x) - 1, 0), np.maximum(np.abs(y) - 1, 0))
        shapes = np.zeros((128, 256, 4), np.uint8)
        shapes[:, :128] = np.clip((31 - np.hypot(x, y)) * 1.3, 0, 1)[:, :, None] * 255
        shapes[:, 128:] = np.clip((30.5 - corner) * 1.5, 0, 1)[:, :, None] * 255
        tex = Texture.from_array(self.ren, shapes, mipmap=True)
        self.disc, self._plate = Region(tex, (0.0, 0.0, 0.5, 1.0), 128, 128), Region(tex, (0.5, 0.0, 1.0, 1.0), 128, 128)
        self.white = Region(tex, (0.74, 0.48, 0.76, 0.52), 128, 128)
        # The corners of the nine parts of a plate, as shares of its size and radius, and of the image.
        half, inset, at = (-0.5, -0.5, 0.5, 0.5), (0, 1, -1, 0), (0.0, 0.48, 0.52, 1.0)  # outer edge, inner, inner, outer
        parts = [[(c + i % 2, r + i // 2) for i in range(4)] for r in range(3) for c in range(3)]
        rows = [[(half[c], inset[c], half[r], inset[r], at[c], at[r]) for c, r in part] for part in parts]
        self._nine_spots = np.array(rows, np.float32).transpose(2, 0, 1)
        self._plates, self._kept = {}, {}

    def keep(self, name, key, paint, alpha=1.0, down=0.0):
        """Draw a menu. ``paint`` does it, but only if ``key`` is new: until then the last one is repeated, which takes a tenth of the time.

        ``key`` holds everything that the menu shows. That also keeps its images alive. While the menu comes, it has less opacity
        (``alpha``) or is further ``down``. ``paint`` leaves that out, so that it does not have to begin again for each step.
        """
        kept = self._kept.get(name)
        if kept is None or kept[0] != key:
            self._kept[name] = key, self.ren.record(paint, alpha, down)
        else:
            self.ren.repeat(kept[1], alpha, down)

    def draw(self, tex, x, y, w, h=None, *, color=WHITE, alpha=1.0):
        """Draw one image around its center."""
        self.ren.quad(tex, x, y, w, w * tex.height / tex.width if h is None else h, color, alpha)

    def picture(self, tex, x, y, w, h, alpha=1.0):
        """Draw one image around its center, in its own colors."""
        self.draw(tex, x, y, w, h, color=(255, 255, 255), alpha=alpha)

    def rect(self, x, y, w, h, color, alpha=1.0):
        self.ren.quad(self.white, x + w / 2, y + h / 2, w, h, color, alpha)

    def plate(self, x, y, w, h, color=PANEL, alpha=0.94, radius=8):
        """A flat plate with round corners around its center."""
        key = round(w), round(h), radius
        shape = self._plates.get(key)
        if shape is None:
            if len(self._plates) > 200:
                self._plates.clear()
            shape = self._plates[key] = self._shape(*key)
        self.ren.patches(self._plate, x, y, shape, color, alpha)

    def _shape(self, w, h, radius):
        """The nine parts of a plate around its center, as corners of (x, y, u, v)."""
        uv, spots, r = self._plate.uv, self._nine_spots, min(radius, w / 2, h / 2)
        out = np.empty((9, 4, 4), np.float32)
        out[:, :, 0], out[:, :, 1] = spots[0] * w + spots[1] * r, spots[2] * h + spots[3] * r
        out[:, :, 2], out[:, :, 3] = uv[0] + (uv[2] - uv[0]) * spots[4], uv[1] + (uv[3] - uv[1]) * spots[5]
        return out

    def width(self, text, size=40):
        """How wide ``text`` will be, to size things around it."""
        return self.letters.word(str(text), size).width

    def fitted(self, text, size, fit):
        """(the text, how much smaller it has to be) to fit into a width. What cannot be read any more when it is so small gets shorter instead."""
        wide = self.width(text, size)
        if not fit or wide <= fit:
            return text, 1.0
        least = min(1.0, max(0.66, SMALLEST / size))
        if wide * least <= fit:
            return text, fit / wide
        few, many = 0, len(text)        # the most letters that have room
        while many - few > 1:
            half = (few + many) // 2
            few, many = (half, many) if self.width(text[:half].rstrip() + DOTS, size) * least <= fit else (few, half)
        text = text[:few].rstrip() + DOTS
        return text, min(1.0, fit / self.width(text, size))

    def told(self, about, value, size, fit):
        """An explanation, or the whole value in its place if that has no room on its button and the explanation does not say it."""
        return about if value in about or self.fitted(value, size, fit)[0] == value else value

    def text(self, text, x, y, size=40, color=WHITE, *, align=0.5, alpha=1.0, fit=None):
        """Draw text around (x, y). ``align`` 0 puts its left edge there, 1 its right edge. ``fit`` is the most it may be wide."""
        text, scale = self.fitted(str(text), size, fit)
        word = self.letters.word(text, size)
        if word.face is None:
            return
        self.ren.patches(self.letters.tex, x + (0.5 - align) * word.width * scale, y, word.face, color, alpha, scale)

    def screen(self, color, alpha):
        """Cover everything."""
        self.rect(0, 0, W, H, color, alpha)
