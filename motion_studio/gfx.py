"""Art, text and interface pieces on top of the GLES2 renderer in ``engine``."""

import json
import math
from pathlib import Path
import weakref

import cv2
import numpy as np
import pygame

from .calibration import SCREEN_POINTS
from .engine.render import FEW, Region, Renderer, Texture, corners, each, each_color
from .letters import Letters
from .vision import SCREEN_H, SCREEN_W

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
INK = (38, 24, 74)
WHITE = (255, 255, 255)
GOLD = (255, 209, 72)
RED = (255, 92, 92)
BLUE = (74, 152, 255)
GREEN = (92, 214, 124)


def premultiplied(bgra):
    """Convert OpenCV pixels to premultiplied RGBA."""
    rgba = cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGBA)
    alpha = cv2.cvtColor(rgba[:, :, 3], cv2.COLOR_GRAY2RGB)
    rgba[:, :, :3] = cv2.multiply(rgba[:, :, :3], alpha, scale=1 / 255)
    return rgba


_LEFT_RIGHT, _TOP_BOTTOM = np.array((-0.5, 0.5, -0.5, 0.5), np.float32), np.array((-0.5, -0.5, 0.5, 0.5), np.float32)


class Sheet:
    """Equal cells in one image, so that any mix of them is a single draw call.

    ``fill`` is the share of each cell, around its center, that holds paint.
    Only that part is drawn: empty pixels cost the graphics chip as much as
    painted ones.
    """

    def __init__(self, tex, columns, rows, fill):
        self.tex, self.columns, self.rows = tex, columns, rows
        u, v = np.meshgrid(np.arange(columns), np.arange(rows))
        middle = np.stack(((u.ravel() + 0.5) / columns, (v.ravel() + 0.5) / rows), 1)
        self.fill = np.tile(np.asarray(fill, np.float32), (2, 1))
        reach = self.fill[:len(middle)] * (0.5 / columns, 0.5 / rows)
        uv = np.concatenate((middle - reach, middle + reach), 1).astype(np.float32)
        # The second half holds the mirrored cells.
        self.count = len(uv)
        both = np.concatenate((uv, uv[:, (2, 1, 0, 3)]))
        self._corners = corners(both)
        self._cells = [(tuple(place), *share) for place, share in zip(both.tolist(), self.fill.tolist(), strict=True)]
        self.aspect = (tex.height / rows) / (tex.width / columns)

    def whole(self, cell):
        """Texture coordinates of a complete cell."""
        r, c = divmod(cell, self.columns)
        return c / self.columns, r / self.rows, (c + 1) / self.columns, (r + 1) / self.rows

    def place(self, cell, x, y, width, angle):
        """Corners of many cells for ``Renderer.patches``. Things that rarely move can keep them."""
        fill = self.fill[cell]
        px, py = (width * fill[:, 0])[:, None] * _LEFT_RIGHT, (width * self.aspect * fill[:, 1])[:, None] * _TOP_BOTTOM
        c, s = np.cos(angle)[:, None], np.sin(angle)[:, None]
        out = np.empty((len(cell), 4, 4), np.float32)
        out[:, :, 0], out[:, :, 1], out[:, :, 2:] = px * c - py * s + x[:, None], px * s + py * c + y[:, None], self._corners[cell]
        return out

    def draw(self, cell, x, y, width, height=None, angle=0.0, flip=False, color=WHITE, alpha=1.0, **options):
        """Draw arrays (or one) of cells. Angles are in radians."""
        if height is None:
            height = width * self.aspect
        if not isinstance(x, np.ndarray) or not x.ndim:
            uv, wide, high = self._cells[int(cell) + (self.count if flip else 0)]
            self.tex.ren.quad(self.tex, x, y, width * wide, height * high, angle, uv, color, alpha)
            return
        n = len(x)
        if isinstance(flip, np.ndarray) or flip:
            cell = cell + np.asarray(flip) * self.count
        if n <= FEW and not options:
            quad, tex, cells = self.tex.ren.quad, self.tex, self._cells
            for c, px, py, w, h, turn, tint, a in zip(each(cell, n), each(x, n), each(y, n), each(width, n), each(height, n), each(angle, n),
                                                      each_color(color, n), each(alpha, n), strict=False):
                uv, wide, high = cells[int(c)]
                quad(tex, px, py, w * wide, h * high, turn, uv, tint, a)
            return
        fill = self.fill[cell]
        self.tex.ren.sprites(self.tex, x, y, width * fill[..., 0], height * fill[..., 1], angle, corners=self._corners[cell],
                             color=color, alpha=alpha, **options)


class GfxEngine:
    """Owns the renderer, the font and shared images."""

    def __init__(self, *, hidden=False, vsync=True):
        pygame.init()
        self.ren = Renderer(hidden=hidden, vsync=vsync)
        pygame.mouse.set_visible(False)
        # Scenes own their art. It leaves graphics memory together with them.
        self._images = weakref.WeakValueDictionary()
        self._layout = json.loads((ASSETS_DIR / "sheets.json").read_text(encoding="utf-8"))
        self.letters = Letters(self.ren, ASSETS_DIR / "fonts")
        self._mirror = None
        self._build_shapes()

    # -- images -------------------------------------------------------------------
    def image(self, name, *, mipmap=True, repeat=False, smooth=True, share=1.0):
        """Load ``assets/<name>`` once and share it while anyone holds on to it. ``share`` reduces its size."""
        key = name, share
        tex = self._images.get(key)
        if tex is None:
            half = share == 0.5 and name.endswith(".jpg")  # the decoder can do that by itself, in much less time
            pixels = cv2.imread(str(ASSETS_DIR / name), cv2.IMREAD_REDUCED_COLOR_2 if half else cv2.IMREAD_UNCHANGED)
            if pixels is None:
                raise FileNotFoundError(ASSETS_DIR / name)
            if share != 1 and not half:
                pixels = cv2.resize(pixels, None, fx=share, fy=share, interpolation=cv2.INTER_AREA)
            if pixels.ndim == 3:
                pixels = premultiplied(pixels) if pixels.shape[2] == 4 else cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB)
            tex = Texture.from_array(self.ren, pixels, mipmap=mipmap and smooth, repeat=repeat, smooth=smooth)
            self._images[key] = tex
        return tex

    def backdrop(self, name, share=1.0):
        """A full-screen picture. Reading it is a good part of a frame, so dim or blurred ones should be smaller."""
        return self.image(f"bg/{name}.jpg", mipmap=False, share=share)

    def sheet(self, name):
        return Sheet(self.image(f"sheets/{name}.png"), **self._layout[name])

    def _build_shapes(self):
        """Soft shapes that are cheaper to compute than to ship."""
        def pixels(alpha, light=255):
            gray = alpha * light
            return np.clip(np.dstack((gray, gray, gray, alpha * 255)), 0, 255).astype(np.uint8)

        def sign(*outlines, hole=None, filled=True):
            """A white sign with round corners. The points are on a field of 128."""
            large = np.zeros((512, 512), np.uint8)
            for points in outlines:
                points = np.array(points, np.int32) * 4
                if filled:
                    cv2.fillPoly(large, [points], 255)
                cv2.polylines(large, [points], filled, 255, 48 if filled else 88, cv2.LINE_AA)
            if hole:
                cv2.fillPoly(large, [np.array(hole, np.int32) * 4], 0)
            return pixels(cv2.resize(large, (128, 128), interpolation=cv2.INTER_AREA).astype(np.float32) / 255)

        y, x = np.mgrid[-1:1:128j, -1:1:128j].astype(np.float32)
        r = np.hypot(x, y)
        shine = np.clip(1 - np.hypot(x + 0.36, y + 0.42) * 3.2, 0, 1) ** 1.4
        rim = np.clip((r - 0.62) * 2.6, 0, 1) * (r < 0.98)
        core = np.clip(1 - np.abs(x) * 9, 0, 1) * np.clip(1 - np.abs(y), 0, 1) ** 2
        # One corner radius for every plate, stretched from its middle when drawn.
        py, px = y * 32, x * 32
        d = np.hypot(np.maximum(np.abs(px) - 1, 0), np.maximum(np.abs(py) - 1, 0))
        shapes = {
            "glow": pixels(np.clip(1 - r, 0, 1) ** 2.2),
            "spark": pixels(np.clip(np.clip(1 - r, 0, 1) ** 4 * 1.6 + (r < 0.16), 0, 1)),
            "disc": pixels(np.clip((0.97 - r) * 40, 0, 1)),
            "shadow": pixels(np.clip(1.05 - r * 1.05, 0, 1) ** 1.4),
            "ring": pixels(np.clip(1 - np.abs(r - 0.86) * 9, 0, 1) ** 1.3),
            "bubble": pixels(np.clip(rim * 0.8 + shine + 0.1, 0, 1) * np.clip((0.98 - r) * 40, 0, 1)),
            "twinkle": pixels(np.clip(core + core.T + np.clip(1 - r * 2.4, 0, 1) ** 2, 0, 1)),
            "_plate": pixels(np.clip((30.5 - d) * 1.5, 0, 1), 226 + np.clip(-py, -32, 32) * 0.9),
            "_plate_shadow": pixels(np.clip((31 - d) / 12, 0, 1)),
            "house": sign([(64, 24), (108, 62), (20, 62)], [(32, 62), (96, 62), (96, 104), (32, 104)], hole=[(54, 78), (74, 78), (74, 114), (54, 114)]),
            "play": sign([(42, 28), (100, 64), (42, 100)]),
            "arrow": sign([(46, 24), (88, 64), (46, 104)], filled=False),
        }
        # All of them share one image, so that shadows, plates and lights in a row are one draw call.
        # The gaps between them keep small copies free of their neighbors.
        cell, size, atlas = 128, 116, np.zeros((512, 512, 4), np.uint8)
        atlas[-cell:, -cell:] = 255
        places = {name: (i % 4 * cell + 6, i // 4 * cell + 6) for i, name in enumerate(shapes)}
        for name, (left, top) in places.items():
            atlas[top:top + size, left:left + size] = cv2.resize(shapes[name], (size, size), interpolation=cv2.INTER_AREA)
        self._shapes = Texture.from_array(self.ren, atlas, mipmap=True)
        for name, (left, top) in places.items():
            uv = tuple(v / 512 for v in (left, top, left + size, top + size))
            whole = Texture.from_array(self.ren, shapes[name], mipmap=True) if name in ("glow", "spark", "bubble") else None
            setattr(self, name, Region(self._shapes, uv, cell, cell, whole))
        self.white = Region(self._shapes, (0.85, 0.85, 0.9, 0.9), cell, cell)
        # The corners of the nine parts of a plate, as shares of its size and radius, and of the image.
        half, inset, at = (-0.5, -0.5, 0.5, 0.5), (0, 1, -1, 0), (0.0, 0.48, 0.52, 1.0)  # outer edge, inner, inner, outer
        parts = [[(c + i % 2, r + i // 2) for i in range(4)] for r in range(3) for c in range(3)]
        rows = [[(half[c], inset[c], half[r], inset[r], at[c], at[r]) for c, r in part] for part in parts]
        self._nine_spots = np.array(rows, np.float32).transpose(2, 0, 1)
        self._plates = {}

    # -- one object at a time -------------------------------------------------------
    def draw(self, tex, x, y, w=None, h=None, *, angle=0.0, alpha=1.0, color=WHITE, additive=False):
        """Draw one image around its center. The angle is in radians."""
        if w is None:
            w = tex.width
        self.ren.quad(tex, x, y, w, w * tex.height / tex.width if h is None else h, angle, None, color, alpha, additive)

    def rect(self, x, y, w, h, color, alpha=1.0):
        self.ren.quad(self.white, x + w / 2, y + h / 2, w, h, 0.0, None, color, alpha)

    def line(self, x0, y0, x1, y1, color=WHITE, alpha=1.0, width=3.0):
        self.ren.quad(self.white, (x0 + x1) / 2, (y0 + y1) / 2, math.hypot(x1 - x0, y1 - y0), width,
                      math.atan2(y1 - y0, x1 - x0), None, color, alpha)

    def plate(self, x, y, w, h, color=INK, alpha=0.86, radius=26, *, shadow=True):
        """A rounded, softly lit plate around its center, with a drop shadow."""
        key = round(w), round(h), radius
        shapes = self._plates.get(key)
        if shapes is None:
            if len(self._plates) > 200:
                self._plates.clear()
            shapes = self._plates[key] = [self._shape(*key, *layer) for layer in ((self._plate_shadow, 14, 7), (self._plate, 0, 0))]
        if shadow:
            self.ren.patches(self._plate, x, y, shapes[0], (10, 6, 30), alpha * 0.42)
        self.ren.patches(self._plate, x, y, shapes[1], color, alpha)

    def _shape(self, w, h, radius, region, grow, drop):
        """The nine parts of a plate around its center, as corners of (x, y, u, v)."""
        w, h, uv, spots = w + grow, h + grow, region.uv, self._nine_spots
        r = min(radius + grow / 2, w / 2, h / 2)
        out = np.empty((9, 4, 4), np.float32)
        out[:, :, 0], out[:, :, 1] = spots[0] * w + spots[1] * r, spots[2] * h + spots[3] * r + drop
        out[:, :, 2], out[:, :, 3] = uv[0] + (uv[2] - uv[0]) * spots[4], uv[1] + (uv[3] - uv[1]) * spots[5]
        return out

    # -- text -------------------------------------------------------------------------
    def width(self, text, size=40, *, edge=INK):
        """How wide ``text`` will be, to size things around it."""
        return self.letters.word(str(text), size, edge is not None).width

    def text(self, text, x, y, size=40, color=WHITE, *, edge=INK, align=0.5, alpha=1.0, scale=1.0, fit=None):
        """Draw chunky lettering around (x, y). ``align`` 0 puts its left edge there, 1 its right edge."""
        word, sheet, patches = self.letters.word(str(text), size, edge is not None), self.letters.tex, self.ren.patches
        if word.face is None:
            return
        if fit and word.width * scale > fit:
            scale = fit / word.width
        x += (0.5 - align) * word.width * scale
        if edge is not None:
            patches(sheet, x, y, word.rim, edge, alpha, scale)
        patches(sheet, x, y, word.face, color, alpha, scale)

    # -- shared overlays ----------------------------------------------------------------
    def mirror(self, rgb, alpha):
        """Blend the player-facing camera over the scene."""
        if self._mirror is None or (self._mirror.height, self._mirror.width) != rgb.shape[:2]:
            self._mirror = Texture.from_array(self.ren, rgb)
        else:
            self._mirror.update(rgb)
        self.draw(self._mirror, SCREEN_W / 2, SCREEN_H / 2, SCREEN_W, SCREEN_H, alpha=alpha)

    def draw_alignment_grid(self, blobs):
        for i in range(5):
            x, y = i * (SCREEN_W - 1) / 4, i * (SCREEN_H - 1) / 4
            self.line(x, 0, x, SCREEN_H, GREEN, 0.45, 2)
            self.line(0, y, SCREEN_W, y, GREEN, 0.45, 2)
        for x, y in SCREEN_POINTS:
            self.draw(self.ring, x, y, 46, color=GREEN)
        for b in blobs:
            self.draw(self.ring, b.x, b.y, 34, color=GOLD)
            self.line(b.x - 20, b.y, b.x + 20, b.y, GOLD)
            self.line(b.x, b.y - 20, b.x, b.y + 20, GOLD)

    def draw_calibration_frame(self, dot, subtitle):
        self.ren.clear((16, 20, 28, 255))
        if dot is not None:
            self.draw(self.disc, *dot, 104)
        self.text(subtitle, SCREEN_W / 2, 215, 26, (130, 165, 200), edge=None)  # between the rows of dots
        self.ren.present()

    def draw_chart(self, colors):
        """Fill the display with patches: an array of (rows, columns, 3)."""
        self.ren.clear()
        chart = Texture.from_array(self.ren, colors, smooth=False)
        self.ren.backdrop(chart)
        self.ren.present()

    def pump_events(self, state, inputs=None):
        """Keys and the window. The light show has ``inputs`` of its own."""
        for event in pygame.event.get():
            key = event.key if event.type == pygame.KEYDOWN else None
            if event.type == pygame.QUIT or key == pygame.K_q and event.mod & pygame.KMOD_CTRL:
                state.running = False
            elif inputs is not None:
                inputs.handle(event)
            elif key is not None:
                if key == pygame.K_ESCAPE:
                    state.open_scene("menu")
                elif key == pygame.K_c:
                    state.calib_request = "all"
                elif key == pygame.K_SPACE:
                    state.paused = not state.paused
                elif key == pygame.K_h:
                    state.minimal_hud = not state.minimal_hud
                elif key == pygame.K_i:
                    state.show_qr_overlay = not state.show_qr_overlay
