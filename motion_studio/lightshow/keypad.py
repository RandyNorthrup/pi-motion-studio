"""Keys on the projection, for a controller or a mouse: a number, a search, or a word. A real keyboard just types."""

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, PANEL, SOFT, WHITE

WORDS = {
    "pad a": "ok", "pad b": "close", "pad x": "erase", "pad y": "shift", "pad menu": "done", "pad view": "blackout", "pad home": "help", "f1": "help",
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "return": "done", "escape": "close", "backspace": "erase", "mouse": "touch", "mouse right": "close",
}
NUMBER = ("123", "456", "789", ("erase", "0", "done"))
LETTERS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL&", "ZXCVBNM.-!", ("shift", "space", "erase", "done"))
LABELS = {"erase": "Delete", "space": "Space"}
WIDTHS = {"shift": 2, "space": 3, "erase": 2, "done": 3}    # of the last row of letters, in keys
KEY_W, KEY_H, GAP = 78, 50, 6
SIDE = 560                  # the room for a picture beside the numbers


class Keypad:
    """``ask`` opens it. ``done`` gets the text, and ``live`` every change of it."""

    def __init__(self, gfx):
        self.gfx = gfx
        self.title, self.rows, self.done, self.live, self.button = "", NUMBER, None, None, ""
        self.text, self.most, self.small, self.back, self.preview = "", 40, False, "", False
        self.row = self.at = 0

    def ask(self, title, rows, done, *, live=None, button="Done", text="", most=40, small=False, back="", preview=False):
        """``back`` is the menu that was open before. ``preview`` leaves room for a picture of what has been typed."""
        self.title, self.rows, self.done, self.live, self.button, self.most = title, rows, done, live, button, most
        self.text, self.small, self.back, self.preview = text, small, back, preview
        self.row, self.at = 0, 0

    # -- what people do --------------------------------------------------------------------
    def _change(self, text):
        self.text = text[:self.most]
        if self.live:
            self.live(self.text)

    def type(self, letters):
        """From a keyboard, and from the keys here."""
        if self.rows is NUMBER:
            letters = "".join(letter for letter in letters if letter in "0123456789")
        if letters:
            self._change(self.text + letters)

    def press(self, what):
        row = self.rows[self.row]
        if what in ("left", "right"):
            self.at = (self.at + (1 if what == "right" else -1)) % len(row)
        elif what in ("up", "down"):
            x = self._keys(self.row)[self.at][1]
            self.row = (self.row + (1 if what == "down" else -1)) % len(self.rows)
            keys = self._keys(self.row)
            self.at = min(range(len(keys)), key=lambda number: abs(keys[number][1] - x))
        elif what == "ok":
            self._use(row[self.at])
        elif what in ("erase", "shift", "done"):
            self._use(what)

    def _use(self, key):
        if key == "erase":
            self._change(self.text[:-1])
        elif key == "shift":
            self.small = not self.small
        elif key == "done":
            self.done(self.text.strip())
        else:
            self.type(" " if key == "space" else key.lower() if self.small else key)

    # -- where everything is ----------------------------------------------------------------
    @property
    def middle(self):
        return W / 2 - (SIDE / 2 if self.preview else 0)

    @property
    def high(self):
        return 76 + len(self.rows) * (KEY_H + GAP) + 10

    def _keys(self, row):
        """The keys of a row: (key, middle, width)."""
        keys = self.rows[row]
        units = [WIDTHS.get(key, 1) if self.rows is LETTERS else 1 for key in keys]
        unit = KEY_W if self.rows is LETTERS else KEY_W * 1.5
        left, result = self.middle - (sum(units) * (unit + GAP) - GAP) / 2, []
        for key, count in zip(keys, units, strict=True):
            wide = count * (unit + GAP) - GAP
            result.append((key, left + wide / 2, wide))
            left += wide + GAP
        return result

    def _y(self, row):
        return H - self.high + 76 + row * (KEY_H + GAP) + KEY_H / 2

    def under(self, x, y):
        """(row, key) at a place, or None."""
        for row in range(len(self.rows)):
            if abs(y - self._y(row)) < KEY_H / 2:
                return next(((row, at) for at, (_, middle, wide) in enumerate(self._keys(row)) if abs(x - middle) < wide / 2), None)
        return None

    # -- how it looks -------------------------------------------------------------------------
    def draw(self, alpha, playstation, pads):
        shown = alpha, self.title, self.rows is NUMBER, self.text, self.small, self.row, self.at, playstation, pads, self.preview
        self.gfx.keep("keypad", shown, lambda: self._paint(alpha, playstation, pads))

    def _paint(self, alpha, playstation, pads):
        gfx, top = self.gfx, H - self.high
        wide = 10 * (KEY_W + GAP) + 40 if self.rows is LETTERS else 3 * (KEY_W * 1.5 + GAP) + 40
        left = self.middle - wide / 2
        gfx.plate(W / 2, top + self.high / 2 + 10, wide + (SIDE if self.preview else 0), self.high + 20, PANEL, 0.97 * alpha, 10)
        gfx.text(self.text or self.title, left + 22, top + 28, 30, WHITE if self.text else SOFT, align=0.0, alpha=alpha, fit=wide - 44)
        if pads and self.rows is LETTERS:
            x, y, menu = ("Square", "Triangle", "Options") if playstation else ("X", "Y", "Menu")
            gfx.text(f"{x}: delete   {y}: small letters   {menu}: {self.button.lower()}", left + 22, top + 58, 18, SOFT, align=0.0, alpha=alpha, fit=wide - 44)
        for row in range(len(self.rows)):
            for at, (key, x, width) in enumerate(self._keys(row)):
                here = (row, at) == (self.row, self.at)
                label = self.button if key == "done" else ("ABC" if self.small else "abc") if key == "shift" else LABELS.get(key) or (key.lower() if self.small else key)
                gfx.plate(x, self._y(row), width, KEY_H, AMBER if here else KEY, alpha, 6)
                gfx.text(label, x, self._y(row), 28 if len(label) == 1 else 24, BLACK if here else WHITE, alpha=alpha, fit=width - 10)
