"""What the menus at the projection have in common that are a column of rows, some of them with a fader.

A controller goes up and down through them and changes a row with left and right. The mouse and a finger go right to a
fader. If there are more rows than have room, they move, but never away under a finger.
"""

from collections import namedtuple

import pygame

from ..settings import beside

SPEED = 0.6                 # how far a fader goes in a second with the right stick

# ``change`` gets 1 or -1, ``to`` a place from 0 to 1 for a row with a fader, whose place is ``share``. Without a ``key`` it is a heading.
# ``switches``: what can be switched right in the row, as (name, whether it is on, what a press does). ``mark``: where the default is on the fader.
# ``note``: a few words beside the value. ``idle``: there is nothing to do here now. ``meter``: how loud it is now is shown here. ``mood``: whether the value is "good", "bad" or neither.
Row = namedtuple("Row", "key label value about press change to share lit default switches mark note idle meter mood", defaults=("", "", None, None, None, None, None, None, (), None, "", False, False, ""))


class Rows:
    """A page of the desk. Whoever makes one says what ``rows`` there are, which page is open (``_place``), and where all of that is."""

    wide, first, step, most = 400, 118, 40, 11      # of the rows: their width, the middle of the first one, from one to the next, and how many have room
    fader, track = 218, 176                         # where the fader of a row begins, and its width

    def __init__(self, desk):
        self.desk, self.studio, self.gfx = desk, desk.studio, desk.gfx
        self.left = 0                           # where the rows begin
        self.chosen, self._first = {}, 0        # the row on each page, and the first one that is seen
        self._pulled, self._turned = "", None   # the fader in the mouse, and the one at the right stick, with its place
        self._beside = 0.0                      # how far beside its knob a finger holds it

    rows, grip = (), 0          # ``grip``: how far beside the knob of a fader a finger may come down to take it. With 0, the fader comes to the finger

    def _place(self):
        """The name under which the chosen row of this page is remembered."""
        return ""

    @property
    def row(self):
        """The row that is chosen."""
        rows, key = [row for row in self.rows if row.key], self.chosen.get(self._place())
        return next((row for row in rows if row.key == key), rows[0])

    def focus(self, key):
        self.chosen[self._place()] = key

    def _go(self, by):
        """To the next row. One can see what comes after it."""
        self.focus(beside([one.key for one in self.rows if one.key], self.row.key, by, around=True))
        at = self._at(self.row.key)
        self._first = min(max(self._first, at - self.most + 2), at - 1)

    def _default(self, row):
        """One row as in the beginning. The note tells what that is."""
        if row.default is None:
            self.studio.set_toast("This has no default")
            return
        row.default()
        fresh = next((one for one in self.rows if one.key == row.key), row)
        self.studio.set_toast(f"Back to its default. {row.label}: {fresh.value}")

    # -- where they are ------------------------------------------------------------------------------------
    def _at(self, key):
        """The place of a row. All of them may be new ones from one moment to the next, because somebody changes something on a phone."""
        return next((place for place, row in enumerate(self.rows) if row.key == key), 0)

    def _seen(self):
        """[(row, its middle)] of what has room, with the chosen row among it. The rows only move if they have to."""
        rows, at = self.rows, self._at(self.row.key)
        first = self._first = max(0, min(max(self._first, at - self.most + 1), at, len(rows) - self.most))
        return [(row, self.first + place * self.step) for place, row in enumerate(rows[first:first + self.most])]

    def _part(self, seen):
        """Which part of the rows can be seen, from 0 to 1, or None if that is all of them."""
        first, count = self._first, max(len(self.rows), self._first + len(seen))
        return None if len(seen) == count else (first / count, (first + len(seen)) / count)

    def _hit(self, x, y):
        """The row at a place, or None."""
        return next((row for row, middle in self._seen() if row.key and self.left < x < self.left + self.wide and abs(y - middle) < self.step / 2), None)

    def under(self, x, y):
        """Its key, or None."""
        row = self._hit(x, y)
        return row.key if row else None

    def _along(self, x):
        """Where a place is on a fader."""
        return (x - self.left - self.fader) / self.track

    # -- the mouse, a finger and the right stick ------------------------------------------------------------
    def touch(self, x, y):
        """A click: a fader goes there, and stays in the hand. With a ``grip``, a finger takes it by its knob, and moves it by as much as it moves itself. Beside its fader, a row is pressed."""
        row, self._pulled = self._hit(x, y), ""
        if row is None:
            return
        self.focus(row.key)
        if self._takes(row, x):
            self._pulled, self._beside = row.key, row.share - self._along(x) if self._by_knob else 0.0
            if not self._beside:
                row.to(self._along(x))
        elif row.to and self._along(x) >= 0:
            return
        elif row.change and self._along(x) >= 0:
            row.change(-1 if self.desk.inputs.touched and self._along(x) < 0.5 else 1)
        elif row.press:
            row.press()

    def pulls(self, x, y):
        """Whether somebody gets hold of a fader at a place."""
        row = self._hit(x, y)
        return bool(row) and self._takes(row, x)

    @property
    def _by_knob(self):
        return bool(self.grip) and self.desk.inputs.touched

    def _takes(self, row, x):
        """The mouse takes a fader anywhere, and a finger as ``grip`` says."""
        return bool(row.to) and (abs(self._along(x) - row.share) * self.track <= self.grip if self._by_knob else self._along(x) >= 0)

    @property
    def pulling(self):
        """Whether a fader is in the hand. Then nothing else is chosen on the way."""
        return bool(self._pulled) and self.desk.inputs.held("", "mouse") > 0

    def let_go(self):
        self._pulled = ""

    def scroll(self, by):
        """Go through the rows with a finger. The chosen one stays, as long as it can be seen."""
        rows, first = self.rows, self._first + by
        if 0 <= first <= len(rows) - self.most:
            at = min(max(self._at(self.row.key), first), first + self.most - 1)
            self._first = first
            self.focus(rows[at].key or rows[at + by].key)

    def steer(self, dt, drags):
        """In each frame: the mouse holds a fader, and the right stick turns one."""
        row = self.row
        if drags and row.to and row.key == self._pulled:
            row.to(min(1.0, max(0.0, self._along(drags[-1][0]) + self._beside)))
        if not self.desk.inputs.held("", "mouse"):
            self.let_go()
        self._turn_row(dt)

    def _turn_row(self, dt):
        row, x = self.row, self.desk.inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX)
        if not (x and row.to):
            self._turned = None
            return
        place = self._turned[1] if self._turned and self._turned[0] == row.key else row.share       # not always from where it is, or a slow turn would be lost in its steps
        self._turned = row.key, min(1.0, max(0.0, place + x * SPEED * dt))
        row.to(self._turned[1])
