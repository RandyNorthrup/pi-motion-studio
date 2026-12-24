"""Works the light show from the studio itself, with a game controller, a keyboard or a mouse.

A bar at the lower edge has everything that can be set, and a wall of pictures
all visuals. Both close by themselves. The most common things need neither.
"""

from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
import sqlite3

import numpy as np
from PIL import Image
import pygame

from ..engine.render import Texture
from ..gfx import GOLD, GREEN, WHITE
from ..overlays import NIGHT, SOFT
from ..vision import SCREEN_H as H, SCREEN_W as W
from .inputs import Inputs

log = logging.getLogger(__name__)

# What the buttons do while no menu is open, and while one is.
DIRECT = {
    "pad a": "next", "pad b": "back", "pad x": "splash", "pad y": "like", "pad l1": "calmer", "pad r1": "wilder",
    "pad menu": "bar", "pad view": "help", "pad up": "bar", "pad down": "bar", "pad left": "bar", "pad right": "bar",
    "space": "next", "n": "next", "right": "next", "backspace": "back", "left": "back", "up": "wilder", "down": "calmer",
    "b": "splash", "f": "like", "delete": "hide", "o": "order", "l": "list", "return": "bar", "tab": "bar", "h": "help", "f1": "help", "i": "card",
    "mouse": "touch", "mouse middle": "next", "mouse right": "bar", "mouse back": "back", "mouse forward": "next",
}
MENU = {
    "pad a": "ok", "pad b": "close", "pad x": "pool", "pad y": "like", "pad l1": "page back", "pad r1": "page on", "pad menu": "close", "pad view": "help",
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "return": "ok", "escape": "close", "tab": "pool", "f1": "help", "f2": "like", "page up": "page back", "page down": "page on", "backspace": "erase",
    "delete": "hide", "mouse": "touch", "mouse right": "close", "mouse back": "page back", "mouse forward": "page on",
}
ORDERS = {"one": "One stays", "loop": "Loop", "shuffle": "Shuffle"}
POOLS = {"all": "All", "best": "The best", "liked": "Favorites"}
TIMES = 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600
REACTIONS = tuple(range(25, 401, 25))
PATIENCE = 12.0         # seconds until an open menu closes
POINTER = 2.5           # seconds until the pointer of the mouse disappears
COLUMNS, ROWS = 4, 3
CARD, STEP_X, STEP_Y, TOP = (272, 153), 296, 194, 194
BAR_Y, PLACE = 640, 136
EMPTY = {"all": "Nothing found", "best": "Nothing found", "liked": "No favorites yet. Y or F2 makes one."}

Button = namedtuple("Button", "caption value press change")


def _seconds(value):
    return f"{value} s" if value < 60 else f"{value / 60:g} min"


def step(values, now, by, *, around=False):
    """The value ``by`` places further on, beginning at the one closest to ``now``."""
    at = min(range(len(values)), key=lambda i: abs(values[i] - now)) if isinstance(now, (int, float)) else values.index(now)
    return values[(at + by) % len(values) if around else min(len(values) - 1, max(0, at + by))]


def _short(text, count):
    return text if len(text) <= count else text[:count - 3].rstrip() + "..."


class Desk:
    def __init__(self, studio, gfx, lights):
        self.studio, self.gfx, self.lights = studio, gfx, lights
        self.inputs = Inputs()
        self.open = ""                  # "bar", "list", "help" or nothing
        self.focus, self.idle, self.shown = 1, 0.0, 0.0
        self._zoom_wheel = 0.0
        self.text, self.pool, self.page, self.spot = "", "all", 0, 0
        self.entries, self.count = [], 0
        self._pictures, self._wanted, self._coming = {}, None, None
        self._worker = ThreadPoolExecutor(1, "desk")
        self.buttons = [
            Button("Before", lambda: "Back", lambda: self.do("back"), None),
            Button("After", lambda: "Next", lambda: self.do("next"), None),
            Button("This one", lambda: "Favorite" if self._liked() else "Like", lambda: self.do("like"), None),
            Button("Order", lambda: ORDERS[studio.show_order], lambda: self._set("show_order", tuple(ORDERS), 1, around=True),
                   lambda by: self._set("show_order", tuple(ORDERS), by, around=True)),
            Button("Time for each", lambda: _seconds(studio.show_seconds), lambda: self._set("show_seconds", TIMES, 1, around=True),
                   lambda by: self._set("show_seconds", TIMES, by)),
            Button("Reaction", lambda: f"{studio.show_sensitivity} %", lambda: self._set("show_sensitivity", REACTIONS, 1, around=True),
                   lambda by: self._set("show_sensitivity", REACTIONS, by)),
            Button("Show", lambda: POOLS[studio.show_pool], lambda: self._set("show_pool", tuple(POOLS), 1, around=True),
                   lambda by: self._set("show_pool", tuple(POOLS), by, around=True)),
            Button("Pick one", lambda: "Pictures", lambda: self.do("list"), None),
            Button("Never again", lambda: "Hide", lambda: self.do("hide"), None),
        ]

    # -- what can be done -----------------------------------------------------------
    def _liked(self):
        picture = self.lights.picture
        return picture is not None and picture.id in self.lights.library.liked

    def _set(self, name, values, by, *, around=False):
        self.studio.apply({name: step(values, getattr(self.studio, name), by, around=around)})

    def _judge(self, number, **opinion):
        """The memory card may be slow, so the display does not wait for it."""
        self._worker.submit(self.lights.library.judge, number, **opinion)

    def do(self, what):
        """Do something that needs no menu."""
        studio, lights = self.studio, self.lights
        if what in ("next", "back"):
            studio.show_wish = what
        elif what == "splash":
            lights.steer.splash()
        elif what in ("wilder", "calmer"):
            self._set("show_sensitivity", REACTIONS, 1 if what == "wilder" else -1)
            studio.set_toast(f"Reaction to the music: {studio.show_sensitivity} %")
        elif what == "order":
            self._set("show_order", tuple(ORDERS), 1, around=True)
            studio.set_toast(ORDERS[studio.show_order])
        elif what == "card":
            studio.show_qr_overlay = not studio.show_qr_overlay
        elif what in ("like", "hide") and lights.picture is not None:
            if what == "like":
                liked = not self._liked()
                self._judge(lights.picture.id, liked=liked)
                studio.set_toast("Added to the favorites" if liked else "No longer a favorite", "good" if liked else "info")
            else:
                self._judge(lights.picture.id, hidden=True)
                studio.show_wish = "next"
                studio.set_toast("Hidden. The controls on your phone can bring it back.")
        elif what in ("bar", "list", "help"):
            self._show(what)

    def _show(self, what):
        self.open, self.idle = what, 0.0
        if what == "list":
            self.text, self.pool = "", self.studio.show_pool
            self._turn_to(0)
        elif what == "help":
            self.studio.set_toast("", seconds=0)  # an old note would cover the headings

    # -- the wall of pictures ----------------------------------------------------------
    @property
    def pages(self):
        return max(1, -(-self.count // (COLUMNS * ROWS)))

    def _turn_to(self, page, spot=0):
        self.page, self.spot = page, spot
        self._wanted = self.text, self.pool, page

    def _look_up(self, text, pool, page):
        library = self.lights.library
        entries, count = library.search(text, pool, page, COLUMNS * ROWS)
        pictures = {}
        for entry in entries:
            try:
                pictures[entry["id"]] = np.asarray(Image.open(BytesIO(library.thumb(entry["id"]) or b"")).convert("RGB"))
            except OSError:
                pass  # some have none
        return entries, count, pictures

    def _fetch(self):
        """Get the pages in the background, and send one picture per frame to the graphics chip."""
        if self._coming is None and self._wanted is not None:
            self._coming, self._wanted = self._worker.submit(self._look_up, *self._wanted), None
        elif self._coming is not None and self._coming.done():
            coming, self._coming = self._coming, None
            try:
                self.entries, self.count, self._pictures = coming.result()
            except sqlite3.Error as error:
                log.error("cannot read the collection: %s", error)
                self.entries, self.count, self._pictures = [], 0, {}
            self.spot = min(self.spot, max(0, len(self.entries) - 1))
        for number, pixels in self._pictures.items():
            if isinstance(pixels, np.ndarray):
                self._pictures[number] = Texture.from_array(self.gfx.ren, pixels)
                break

    def _in_list(self, what):
        last = len(self.entries) - 1
        if what == "ok" and self.entries:
            self.studio.show_wish = self.entries[self.spot]["id"]
            self.open = ""
        elif what == "left" and self.spot > 0:
            self.spot -= 1
        elif what == "right" and self.spot < last:
            self.spot += 1
        elif what == "up" and self.spot >= COLUMNS:
            self.spot -= COLUMNS
        elif what == "down" and self.spot + COLUMNS <= last:
            self.spot += COLUMNS
        elif what in ("page on", "right", "down"):
            if self.page + 1 < self.pages:
                self._turn_to(self.page + 1, self.spot % COLUMNS if what == "down" else 0)
        elif what in ("page back", "left", "up"):
            if self.page:
                self._turn_to(self.page - 1, COLUMNS * (ROWS - 1) + self.spot % COLUMNS if what == "up" else COLUMNS * ROWS - 1 if what == "left" else 0)
        elif what == "pool":
            self.pool = step(tuple(POOLS), self.pool, 1, around=True)
            self._turn_to(0)
        elif what == "erase" and self.text:
            self.text = self.text[:-1]
            self._turn_to(0)
        elif what in ("like", "hide") and self.entries:
            entry, opinion = self.entries[self.spot], "liked" if what == "like" else "hidden"
            entry[opinion] = not entry[opinion]
            self._judge(entry["id"], **{opinion: entry[opinion]})

    # -- the bar -------------------------------------------------------------------------
    def _in_bar(self, what):
        button = self.buttons[self.focus]
        if what in ("left", "right"):
            self.focus = (self.focus + (1 if what == "right" else -1)) % len(self.buttons)
        elif what == "ok":
            button.press()
        elif what in ("up", "down"):
            if button.change:
                button.change(1 if what == "up" else -1)
            elif what == "up":
                self.do("list")
        elif what in ("page back", "page on"):
            self.do("back" if what == "page back" else "next")
        elif what in ("like", "hide"):
            self.do(what)

    # -- the mouse -----------------------------------------------------------------------
    def _under(self, x, y):
        """The number of the button or picture at a place, or None."""
        if self.open == "bar":
            at = round((x - self._bar_x(0)) / PLACE)
            return at if abs(y - BAR_Y) < 46 and 0 <= at < len(self.buttons) else None
        if self.open == "list":
            column, row = round((x - self._card_at(0)[0]) / STEP_X), round((y - TOP) / STEP_Y)
            at = row * COLUMNS + column
            return at if 0 <= column < COLUMNS and 0 <= row < ROWS and at < len(self.entries) else None
        return None

    def _bar_x(self, number):
        return W / 2 + (number - (len(self.buttons) - 1) / 2) * PLACE

    @staticmethod
    def _card_at(spot):
        return W / 2 + (spot % COLUMNS - (COLUMNS - 1) / 2) * STEP_X, TOP + spot // COLUMNS * STEP_Y

    def _touch(self):
        """A click with the left button."""
        x, y = self.inputs.pointer
        under = self._under(x, y)
        if under is not None:
            self._focus(under)
            (self._in_bar if self.open == "bar" else self._in_list)("ok")
        elif self.open and not (self.open == "bar" and y > BAR_Y - 100):
            self.open = ""
        elif not self.open:
            self.lights.steer.splash(x, y)

    def _focus(self, number):
        if self.open == "bar":
            self.focus = number
        else:
            self.spot = number

    def _hover(self, moved):
        """The mouse chooses what it points at, and the lower edge opens the bar."""
        if not moved or self.inputs.pointer is None:
            return
        x, y = self.inputs.pointer
        if not self.open and y > H - 60:
            self._show("bar")
        under = self._under(x, y)
        if under is not None:
            self._focus(under)

    def _roll(self, wheel):
        if self.open == "list":
            self._in_list("page back" if wheel > 0 else "page on")
        elif self.open == "bar" and self.buttons[self.focus].change:
            self.buttons[self.focus].change(1 if wheel > 0 else -1)
        elif not self.open:
            self._zoom_wheel = max(-1.0, min(1.0, self._zoom_wheel + wheel * 0.5))

    # -- each frame ----------------------------------------------------------------------
    def update(self, dt):
        """Obey the devices."""
        inputs, moved = self.inputs, self.inputs.moved == 0
        inputs.update(dt)
        pressed, typed, drags, wheel = inputs.take()
        self.idle = 0.0 if pressed or typed or wheel or moved else self.idle + dt
        if self.open and self.idle > PATIENCE:
            self.open = ""
        searching = self.open == "list"  # already before: the key that opens the list is not a part of the text
        for name in pressed:
            self._press(name)
        if typed and searching and self.open == "list":
            self.text = (self.text + typed).lstrip()[:40]
            self._turn_to(0)
        self._hover(moved)
        if wheel:
            self._roll(wheel)
        self._steer(dt, drags)
        if self.open == "list" and self.lights.library is not None:
            self._fetch()

    def _press(self, name):
        if name in ("pad new", "pad gone"):
            menu = "Options" if self.inputs.playstation else "Menu"
            new = name == "pad new"
            self.studio.set_toast(f"Controller connected. {menu} opens the bar." if new else "Controller disconnected", "good" if new else "info", 5.0)
            return
        what = MENU.get(name) if self.open else None
        if self.open in ("", "bar"):
            what = what or DIRECT.get(name)
        if self.open == "help" and not name.startswith("stick"):
            self.open = ""
        elif self.lights.library is None or what is None:
            return
        elif what == "touch":
            self._touch()
        elif not self.open:
            self.do(what)
        elif what == "help":
            self.do(what)
        elif what == "close":
            self.open = ""
        else:
            (self._in_bar if self.open == "bar" else self._in_list)(what)

    def _steer(self, dt, drags):
        """Sticks, keys and the mouse move the picture."""
        inputs, steer, free = self.inputs, self.lights.steer, not self.open
        keys = inputs.held if free else lambda *_: 0
        left_x, left_y = (inputs.stick(axis) if free else 0.0 for axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY))
        steer.push_x, steer.push_y = left_x + keys("a", "d"), left_y + keys("w", "s")
        steer.turn = inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX) + keys("q", "e")
        steer.zoom = -inputs.stick(pygame.CONTROLLER_AXIS_RIGHTY) + keys("-", "+") + self._zoom_wheel
        steer.swirl = inputs.stick(pygame.CONTROLLER_AXIS_TRIGGERRIGHT) - inputs.stick(pygame.CONTROLLER_AXIS_TRIGGERLEFT) + keys("z", "x")
        self._zoom_wheel *= max(0.0, 1 - dt * 4)
        if free:
            for drag in drags:
                steer.stroke(*drag)

    def draw(self, dt):
        """Draw the open menu and the pointer over the picture."""
        self.shown = min(1.0, self.shown + dt * 6) if self.open else 0.0
        if self.lights.library is not None and self.open:
            {"bar": self._draw_bar, "list": self._draw_list, "help": self._draw_help}[self.open](self.shown)
        if self.inputs.pointer and self.inputs.moved < POINTER:
            x, y = self.inputs.pointer
            alpha = min(1.0, (POINTER - self.inputs.moved) * 3)
            self.gfx.draw(self.gfx.disc, x, y, 26, color=NIGHT, alpha=0.7 * alpha)
            self.gfx.draw(self.gfx.disc, x, y, 16, color=GOLD, alpha=alpha)

    def _draw_bar(self, alpha):
        gfx, y = self.gfx, BAR_Y + (1 - alpha) * 40
        gfx.plate(W / 2, y - 24, W - 24, 164, NIGHT, 0.9 * alpha, 36)
        picture = self.lights.picture
        name = _short(picture.name, 80) if picture else ""
        gfx.text(name, W / 2, y - 76, 26, GOLD if self._liked() else WHITE, edge=None, alpha=alpha, fit=W - 90)
        for number, button in enumerate(self.buttons):
            x, chosen = self._bar_x(number), number == self.focus
            gfx.plate(x, y, PLACE - 10, 84, GOLD if chosen else (66, 46, 122), alpha, 20, shadow=False)
            ink = NIGHT if chosen else WHITE
            gfx.text(button.caption, x, y - 20, 18, NIGHT if chosen else SOFT, edge=None, alpha=alpha, fit=PLACE - 22)
            gfx.text(button.value(), x, y + 11, 27, ink, edge=None, alpha=alpha, fit=PLACE - 24)

    def _draw_list(self, alpha):
        gfx = self.gfx
        gfx.rect(0, 0, W, H, NIGHT, 0.88 * alpha)
        gfx.text(self.text or "Type to search", 58, 56, 40, WHITE if self.text else SOFT, edge=None, align=0.0, alpha=alpha, fit=620)
        gfx.text(f"{POOLS[self.pool]}: {self.count:,}   Page {self.page + 1:,} of {self.pages:,}", W - 58, 56, 28, GOLD, edge=None, align=1.0, alpha=alpha)
        if not self.entries and self._coming is None and self._wanted is None:
            gfx.text(EMPTY[self.pool] if not self.text else "Nothing found", W / 2, H / 2, 44, SOFT, edge=None, alpha=alpha)
        for spot, entry in enumerate(self.entries):
            x, y = self._card_at(spot)
            chosen, pixels = spot == self.spot, self._pictures.get(entry["id"])
            if chosen:
                gfx.plate(x, y + 9, CARD[0] + 18, CARD[1] + 34, GOLD, alpha, 16, shadow=False)
            if isinstance(pixels, Texture):
                gfx.draw(pixels, x, y, *CARD, alpha=alpha * (0.3 if entry["hidden"] else 1.0))
            else:
                gfx.rect(x - CARD[0] / 2, y - CARD[1] / 2, *CARD, (52, 38, 96), alpha)
            if entry["liked"]:
                gfx.draw(gfx.disc, x + CARD[0] / 2 - 18, y - CARD[1] / 2 + 18, 24, color=GOLD, alpha=alpha)
                gfx.draw(gfx.disc, x + CARD[0] / 2 - 18, y - CARD[1] / 2 + 18, 12, color=NIGHT, alpha=alpha)
            gfx.text(_short(entry["name"], 34), x, y + CARD[1] / 2 + 11, 17, NIGHT if chosen else WHITE, edge=None, alpha=alpha, fit=CARD[0])

    def _draw_help(self, alpha):
        gfx = self.gfx
        a, b, x_, y_, menu, view, l1, r1, l2, r2 = (
            ("Cross", "Circle", "Square", "Triangle", "Options", "Create", "L1", "R1", "L2", "R2") if self.inputs.playstation
            else ("A", "B", "X", "Y", "Menu", "View", "LB", "RB", "LT", "RT"))
        lines = (
            ("Next visual", a, "Space or right", "Wheel button"),
            ("The one before", b, "Backspace or left", "Side button"),
            ("Splash", x_, "B", "Click"),
            ("Favorite", y_, "F", ""),
            ("Reaction to the music", f"{l1}, {r1}", "Up, down", ""),
            ("Push the picture", "Left stick", "W A S D", "Drag"),
            ("Turn and zoom", "Right stick", "Q E and + -", "Wheel"),
            ("Swirl", f"{l2}, {r2}", "Z, X", ""),
            ("Bar with everything", f"{menu} or cross pad", "Enter", "Right click"),
            ("All pictures", "In the bar", "L, then type", "In the bar"),
            ("One, loop, shuffle", "In the bar", "O", "In the bar"),
            ("This help", view, "H", ""),
        )
        gfx.plate(W / 2, H / 2, 1200, 680, NIGHT, 0.93 * alpha, 44)
        columns = (80, 0.0), (520, 0.0), (790, 0.0), (1030, 0.0)
        for (x, align), title in zip(columns, ("Light show", "Controller", "Keyboard", "Mouse"), strict=True):
            gfx.text(title, x, 66, 34, GOLD, edge=None, align=align, alpha=alpha)
        for number, line in enumerate(lines):
            for (x, align), text, color in zip(columns, line, (WHITE, GREEN, GREEN, GREEN), strict=True):
                if text:
                    gfx.text(text, x, 120 + number * 46, 27, color, edge=None, align=align, alpha=alpha)

    def close(self):
        self.inputs.close()
        self._worker.shutdown(wait=False)
