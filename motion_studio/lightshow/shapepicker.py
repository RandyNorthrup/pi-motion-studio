"""A wall of ready shapes, letters and numbers for the mapping, at the projection itself."""

import numpy as np

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, SOFT, WHITE
from . import forms, keypad

PLAIN = {"rectangle": "Rectangle", "ellipse": "Ellipse", "polygon": "Polygon"}
SHAPES = tuple({"shape": shape} for shape in PLAIN) + tuple({"shape": "figure", "figure": key} for key in forms.FIGURES)
LETTERS = tuple({"shape": "text", "text": letter} for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789&!?#+-.*/@$%")
PAGES = (("Shapes", SHAPES, 9, 3), ("Letters and numbers", LETTERS, 12, 4), ("Word", (), 1, 1))    # title, what is there, columns, rows
TOP, LOW = 150, H - 84
TABS = 74, 226, 540         # the left edges of the titles, for the mouse


def _sample(facts):
    """(lines in the unit square, proportion) for the wall."""
    if facts["shape"] == "rectangle":
        return (np.array(((0, 0), (1, 0), (1, 1), (0, 1)), float),), 1.5
    if facts["shape"] == "ellipse":
        turn = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        return (np.c_[0.5 + np.cos(turn) / 2, 0.5 + np.sin(turn) / 2],), 1.5
    if facts["shape"] == "polygon":
        return (np.array(((0.2, 0), (0.75, 0.1), (1, 0.6), (0.6, 1), (0, 0.8)), float),), 1.3
    return forms.figure(facts["figure"])


class ShapePicker:
    """``begin`` opens it. ``done`` gets what somebody has chosen: the ``shape`` of a zone, and its ``figure`` or ``text``."""

    def __init__(self, desk):
        self.desk, self.gfx = desk, desk.gfx
        self.page, self.spot, self.done, self.title = 0, 0, None, ""

    def begin(self, title, done, *, page=0):
        self.title, self.done, self.page, self.spot = title, done, page, 0

    def _choose(self, facts):
        self.desk.close_menu()
        self.done(facts)

    def word(self, letters=""):
        """Type a word. The keys lead back here if nobody wants one."""
        def ready(text):
            if text:
                self.desk.open = "map"
                self.done({"shape": "text", "text": text})
            else:
                self.desk.open = "shapes"
        self.desk.ask("Type a word", keypad.LETTERS, ready, button="Add", text=letters, most=forms.MOST_LETTERS)

    def press(self, what):
        _, things, columns, rows = PAGES[self.page]
        last = len(things) - 1
        if what in ("page on", "page back"):
            page = (self.page + (1 if what == "page on" else -1)) % len(PAGES)
            if page == 2:
                self.word()
            else:
                self.page, self.spot = page, 0
        elif what == "ok":
            self._choose(dict(things[self.spot]))
        elif what in ("left", "right"):
            self.spot = (self.spot + (1 if what == "right" else -1)) % (last + 1)
        elif what in ("up", "down"):
            spot = (self.spot + (columns if what == "down" else -columns)) % (columns * rows)
            self.spot = min(last, spot)

    def _cell(self, spot):
        """The middle of a cell and its size."""
        _, _, columns, rows = PAGES[self.page]
        wide, high = (W - 116) / columns, (LOW - TOP) / rows
        return 58 + (spot % columns + 0.5) * wide, TOP + (spot // columns + 0.5) * high, wide, high

    def under(self, x, y):
        """The number of a cell, "tab 0" to "tab 2", or None."""
        if 84 < y < 136:
            return f"tab {sum(x > left for left in TABS[1:])}"
        _, things, columns, rows = PAGES[self.page]
        column, row = int((x - 58) // ((W - 116) / columns)), int((y - TOP) // ((LOW - TOP) / rows))
        spot = row * columns + column
        return spot if 0 <= column < columns and 0 <= row < rows and spot < len(things) else None

    def touch(self, x, y):
        under = self.under(x, y)
        if isinstance(under, str):
            page = int(under[-1])
            if page == 2:
                self.word()
            else:
                self.page, self.spot = page, 0
        elif under is not None:
            self.spot = under
            self.press("ok")

    def draw(self, alpha):
        inputs = self.desk.inputs
        left, right, back = ("L1", "R1", "Circle") if inputs.playstation else ("LB", "RB", "B")
        hint = "Tap beside the shapes: back" if inputs.touched else f"{left}, {right}: other page     {back}: back" if inputs.pads else "Tab: other page     Type a word     Esc: back"
        shown = 1.0, self.page, self.spot, self.title, hint
        self.gfx.keep("shapes", shown, lambda: self._paint(*shown), alpha)

    def _paint(self, alpha, page, spot, title, hint):
        gfx = self.gfx
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(title, 74, 54, 38, WHITE, align=0.0, alpha=alpha)
        for number, (name, *_) in enumerate(PAGES):
            gfx.text(name, TABS[number], 110, 28, AMBER if number == page else SOFT, align=0.0, alpha=alpha)
        for number, facts in enumerate(PAGES[page][1]):
            x, y, wide, high = self._cell(number)
            here = number == spot
            gfx.plate(x, y, wide - 10, high - 10, AMBER if here else KEY, alpha, 8)
            ink = BLACK if here else WHITE
            if facts["shape"] == "text":
                gfx.text(facts["text"], x, y, 60, ink, alpha=alpha)
                continue
            rings, proportion = _sample(facts)
            size = min(high - 62, (wide - 44) / max(proportion, 1))
            for ring in rings:
                self.desk.map.line((ring - 0.5) * (size * proportion, size) + (x, y - 14), ink, alpha, 3, under=not here)
            gfx.text(PLAIN.get(facts["shape"]) or forms.FIGURES[facts["figure"]], x, y + high / 2 - 24, 20, ink, alpha=alpha, fit=wide - 20)
        gfx.text(hint, 74, H - 44, 22, SOFT, align=0.0, alpha=alpha)
