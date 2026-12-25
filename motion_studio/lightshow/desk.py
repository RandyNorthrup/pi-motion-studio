"""Works the show from the studio itself, with a game controller, a keyboard or a mouse.

The most common things need no menu. A bar at the lower edge has everything that
can be set, and a wall of pictures all visuals. Both close by themselves. While
the show is live, they only open after their button has been held for a while,
so that the audience never sees them by accident.
"""

from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
import sqlite3
from time import monotonic

import numpy as np
from PIL import Image
import pygame

from ..engine.render import SCREEN_H as H, SCREEN_W as W, Texture
from ..gfx import AMBER, BLACK, KEY, PANEL, RED, SOFT, WHITE
from .inputs import Inputs
from .mapdesk import KEYS as MAP, PATIENCE as MAP_PATIENCE, MapDesk
from .sync.clock import KINDS
from .sync.hub import STEP

log = logging.getLogger(__name__)

# What the buttons do while no menu is open, and while one is.
DIRECT = {
    "pad a": "next", "pad b": "back", "pad x": "splash", "pad y": "like", "pad l1": "calmer", "pad r1": "wilder",
    "pad menu": "bar", "pad view": "blackout", "pad up": "bar", "pad down": "bar", "pad left": "bar", "pad right": "bar",
    "space": "next", "n": "next", "right": "next", "backspace": "back", "left": "back", "up": "wilder", "down": "calmer",
    "b": "splash", "f": "like", "delete": "hide", "o": "order", "l": "list", "return": "bar", "tab": "bar", "h": "help", "f1": "help", "i": "card", "m": "map",
    ".": "blackout", "0": "blackout", "t": "tap", "[": "later", "]": "earlier",
    "mouse": "touch", "mouse middle": "next", "mouse right": "bar", "mouse back": "back", "mouse forward": "next",
}
MENU = {
    "pad a": "ok", "pad b": "close", "pad x": "pool", "pad y": "like", "pad l1": "page back", "pad r1": "page on", "pad menu": "close", "pad view": "blackout",
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "return": "ok", "escape": "close", "tab": "pool", "f1": "help", "f2": "like", "page up": "page back", "page down": "page on", "backspace": "erase",
    "delete": "hide", "mouse": "touch", "mouse right": "close", "mouse back": "page back", "mouse forward": "page on",
}
ORDERS = {"one": "Hold", "loop": "Loop", "shuffle": "Shuffle"}
POOLS = {"all": "All", "best": "Best", "liked": "Favorites"}
MENUS = {"bar", "list", "help", "card", "map"}
LONG, LONG_FOR = ("pad menu", "return", "mouse right"), 1.0  # what opens the bar while the show is live, and after how many seconds
TIMES = 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600
REACTIONS = tuple(range(25, 401, 25))
PATIENCE = 12.0         # seconds until an open menu closes
POINTER = 2.5           # seconds until the pointer of the mouse disappears
COLUMNS, ROWS = 4, 3
CARD, STEP_X, STEP_Y, TOP = (272, 153), 296, 194, 194
BAR_Y, PLACE = 652, 97        # and the most room for one of its buttons
EMPTY = {"all": "Nothing found", "best": "Nothing found", "liked": "No favorites yet. Y or F2 makes one."}

Button = namedtuple("Button", "caption value press change", defaults=(None,))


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
        self.open = ""                  # "bar", "list", "help", "map" or nothing
        self.pick = None                # who gets the visual that is chosen in the list, if it is not for the show
        self.focus, self.idle, self.shown, self._fresh = 1, 0.0, 0.0, True
        self._zoom_wheel = 0.0
        self.text, self.pool, self.page, self.spot = "", "all", 0, 0
        self.entries, self.count = [], 0
        self._pictures, self._wanted, self._coming = {}, None, None
        self._worker = ThreadPoolExecutor(1, "desk")
        self.buttons = [
            Button("Previous", lambda: "Back", lambda: self.do("back")),
            Button("Next up", lambda: "Next", lambda: self.do("next")),
            Button("Output", lambda: "Black" if studio.blackout else "Blackout", lambda: self.do("blackout")),
            Button("Favorite", lambda: "Yes" if self._liked() else "No", lambda: self.do("like")),
            Button("Sequence", lambda: ORDERS[studio.show_order], lambda: self._set("show_order", tuple(ORDERS), 1, around=True),
                   lambda by: self._set("show_order", tuple(ORDERS), by, around=True)),
            Button("Change every", lambda: _seconds(studio.show_seconds), lambda: self._set("show_seconds", TIMES, 1, around=True),
                   lambda by: self._set("show_seconds", TIMES, by)),
            Button("Play from", lambda: POOLS[studio.show_pool], lambda: self._set("show_pool", tuple(POOLS), 1, around=True),
                   lambda by: self._set("show_pool", tuple(POOLS), by, around=True)),
            Button("Sensitivity", lambda: f"{studio.show_sensitivity} %", lambda: self._set("show_sensitivity", REACTIONS, 1, around=True),
                   lambda by: self._set("show_sensitivity", REACTIONS, by)),
            Button("Audio input", lambda: _short(self._input(), 14), lambda: self._listen(1), self._listen),
            Button("Library", lambda: "Browse", lambda: self.do("list")),
            Button("Mapping", lambda: "Locked" if studio.live else "Edit", lambda: self.do("map")),
            Button("This visual", lambda: "Hide", lambda: self.do("hide")),
            Button("Projection", lambda: "Live" if studio.live else "Go live", self._go_live),
            Button("Controls", lambda: "Help", lambda: self.do("help")),
        ]
        if studio.sync is not None:
            self.buttons.insert(9, Button(self._beat_from, lambda: f"{studio.clock.tempo:.0f}" if studio.clock.tempo else "Tap", lambda: self.do("tap"), self._follow))
        if studio.home:
            self.buttons.append(Button("Studio", lambda: "Home", self._go_home))
        self.place = min(PLACE, (W - 18) / len(self.buttons))
        self.map = MapDesk(self)

    # -- what can be done -----------------------------------------------------------
    def _liked(self):
        picture = self.lights.picture
        return picture is not None and picture.id in self.lights.library.liked

    def _input(self):
        source = self.lights.ears.source
        return source.input.name if source else "None"

    def _listen(self, by):
        """Go to another audio input."""
        ears = self.lights.ears
        inputs = {sound.id: sound for sound in ears.found}
        if inputs:
            sound = inputs[step(tuple(inputs), ears.source.input.id, by, around=True) if ears.source and ears.source.input.id in inputs else next(iter(inputs))]
            self.studio.choose_input(sound.id, sound.name)
            self.studio.set_toast(f"Audio input: {sound.name}")

    def _beat_from(self):
        source = self.studio.clock.source
        return KINDS[source].short if source else "Tempo"

    def _follow(self, by):
        """Take the beat from another source."""
        self._set("sync_source", ("auto", *(source["name"] for source in sorted(self.studio.clock.sources, key=lambda source: source["title"]))), by, around=True)
        chosen = self.studio.sync_source
        self.studio.set_toast("The best source gives the beat" if chosen == "auto" else f"Beat from: {KINDS[chosen].title}")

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
            studio.set_toast(f"Sensitivity {studio.show_sensitivity} %")
        elif what == "order":
            self._set("show_order", tuple(ORDERS), 1, around=True)
            studio.set_toast(f"Sequence: {ORDERS[studio.show_order]}")
        elif what == "blackout":
            studio.apply({"blackout": not studio.blackout})
        elif what in ("tap", "earlier", "later"):
            if studio.sync is not None and what == "tap":
                studio.sync.tap()
            elif studio.sync is not None:
                studio.sync.nudge(STEP if what == "earlier" else -STEP)
                studio.set_toast(f"Beat {studio.sync_offset:+} ms")
        elif what == "card":
            studio.show_qr_overlay = not studio.show_qr_overlay
        elif what in ("like", "liked", "not liked", "hide") and lights.picture is not None:
            if what != "hide":
                liked = not self._liked() if what == "like" else what == "liked"
                if liked == self._liked():      # to like it again would move it to the end of the favorites
                    return
                self._judge(lights.picture.id, liked=liked)
                studio.set_toast("Added to favorites" if liked else "Removed from favorites", "good" if liked else "info")
            else:
                self._judge(lights.picture.id, hidden=True)
                studio.show_wish = "next"
                studio.set_toast("Hidden. The controls can bring it back.")
        elif what == "map":
            if not studio.live:     # the audience must not see the lines of the editor
                studio.plans.switch(True)
                self._show(what)
        elif what in ("bar", "list", "help"):
            self._show(what)

    def choose(self, pick):
        """Let somebody choose a visual for the mapping."""
        self._show("list")
        self.pick = pick

    def close_menu(self):
        """Close what is open. A list that was opened from the editor leads back there."""
        self.open, self.pick = "map" if self.pick else "", None

    def _go_live(self):
        self.studio.apply({"live": not self.studio.live})
        self.open = ""

    def _go_home(self):
        self.studio.running = False

    def _show(self, what):
        self.open, self.idle, self.pick = what, 0.0, None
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
            if self.pick:
                self.pick(self.entries[self.spot])
            else:
                self.studio.show_wish = self.entries[self.spot]["id"]
            self.close_menu()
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
            at = round((x - self._bar_x(0)) / self.place)
            return at if abs(y - BAR_Y) < 46 and 0 <= at < len(self.buttons) else None
        if self.open == "map":
            return self.map.under(x, y)
        if self.open == "list":
            column, row = round((x - self._card_at(0)[0]) / STEP_X), round((y - TOP) / STEP_Y)
            at = row * COLUMNS + column
            return at if 0 <= column < COLUMNS and 0 <= row < ROWS and at < len(self.entries) else None
        return None

    def _bar_x(self, number):
        return W / 2 + (number - (len(self.buttons) - 1) / 2) * self.place

    @staticmethod
    def _card_at(spot):
        return W / 2 + (spot % COLUMNS - (COLUMNS - 1) / 2) * STEP_X, TOP + spot // COLUMNS * STEP_Y

    def _touch(self):
        """A click with the left button."""
        x, y = self.inputs.pointer
        if self.open == "map":
            self.map.touch(x, y)
            return
        under = self._under(x, y)
        if under is not None:
            self._focus(under)
            (self._in_bar if self.open == "bar" else self._in_list)("ok")
        elif self.open and not (self.open == "bar" and y > BAR_Y - 100):
            self.close_menu()
        elif not self.open:
            self.lights.steer.splash(x, y)

    def _focus(self, number):
        if self.open == "bar":
            self.focus = number
        elif self.open == "map":
            self.map.focus = number
        else:
            self.spot = number

    def _hover(self, moved):
        """The mouse chooses what it points at, and the lower edge opens the bar."""
        if not moved or self.inputs.pointer is None:
            return
        x, y = self.inputs.pointer
        if not self.open and not self.studio.live and y > H - 60:
            self._show("bar")
        under = self._under(x, y)
        if under is not None:
            self._focus(under)

    def _roll(self, wheel):
        if self.open == "list":
            self._in_list("page back" if wheel > 0 else "page on")
        elif self.open == "bar" and self.buttons[self.focus].change:
            self.buttons[self.focus].change(1 if wheel > 0 else -1)
        elif self.open == "map":
            self.map.press("up" if wheel > 0 else "down")
        elif not self.open:
            self._zoom_wheel = max(-1.0, min(1.0, self._zoom_wheel + wheel * 0.5))

    # -- each frame ----------------------------------------------------------------------
    def update(self, dt):
        """Obey the devices."""
        inputs, moved = self.inputs, self.inputs.moved == 0
        inputs.update(dt)
        pressed, typed, drags, wheel = inputs.take()
        self.idle = 0.0 if pressed or typed or wheel or moved else self.idle + dt
        if self.open == "map" and (drags or any(inputs.stick(axis) for axis in range(4))):
            self.idle = 0.0
        if self.open and self.idle > (MAP_PATIENCE if self.open == "map" or self.pick else PATIENCE) or self.studio.live and (self.open == "map" or self.pick):
            self.open, self.pick = "", None
        searching = self.open == "list"  # already before: the key that opens the list is not a part of the text
        for name in pressed:
            self._press(name)
        self._hold()
        if typed and searching and self.open == "list":
            self.text = (self.text + typed).lstrip()[:40]
            self._turn_to(0)
        while self.studio.desk_wishes:
            self.do(self.studio.desk_wishes.popleft())
        self._hover(moved)
        if wheel:
            self._roll(wheel)
        self._steer(dt, drags)
        if self.open == "list" and self.lights.library is not None:
            self._fetch()

    def wait(self, dt):
        """The projection shows patterns for a camera. Any button ends that."""
        self.inputs.update(dt)
        self.open, self.idle = "map" if self.open == "map" else "", 0.0     # the editor gets what has been found
        if any(name not in ("pad new", "pad gone") for name in self.inputs.take()[0]):
            self.studio.finder.stop()

    def _hold(self):
        """While the show is live, holding a button opens the bar. It has to be let go before it counts again."""
        held = any(self.inputs.long(name, LONG_FOR) for name in LONG)
        if held and self._fresh and self.studio.live and not self.open:
            self._show("bar")
        self._fresh = not held

    def _press(self, name):
        if name in ("pad new", "pad gone"):
            menu = "Options" if self.inputs.playstation else "Menu"
            new = name == "pad new"
            self.studio.set_toast(f"Controller connected. {menu} opens the bar." if new else "Controller disconnected", "good" if new else "bad", 5.0)
            return
        what = MAP.get(name) if self.open == "map" else MENU.get(name) if self.open else None
        if self.open in ("", "bar"):
            what = what or DIRECT.get(name)
        if self.studio.live and not self.open and what in MENUS:
            return
        if self.open == "help" and not name.startswith("stick") and what != "blackout":
            self.open = ""
        elif self.lights.library is None or what is None:
            return
        elif what == "touch":
            self._touch()
        elif not self.open:
            self.do(what)
        elif what in ("help", "blackout"):
            self.do(what)
        elif what == "close":
            self.close_menu()
        else:
            {"bar": self._in_bar, "map": self.map.press, "list": self._in_list}[self.open](what)

    def _steer(self, dt, drags):
        """Sticks, keys and the mouse move the picture, or a zone of the mapping."""
        if self.open == "map":
            self.map.steer(dt, drags)
        inputs, steer, free = self.inputs, self.lights.steer, not self.open
        keys = inputs.held if free else lambda *_: 0
        left_x, left_y = (inputs.stick(axis) if free else 0.0 for axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY))
        hand = self.studio.hand
        steer.push_x, steer.push_y = left_x + keys("a", "d") + hand["push_x"], left_y + keys("w", "s") + hand["push_y"]
        steer.turn = inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX) + keys("q", "e") + hand["turn"]
        steer.zoom = -inputs.stick(pygame.CONTROLLER_AXIS_RIGHTY) + keys("-", "+") + self._zoom_wheel + hand["zoom"]
        steer.swirl = inputs.stick(pygame.CONTROLLER_AXIS_TRIGGERRIGHT) - inputs.stick(pygame.CONTROLLER_AXIS_TRIGGERLEFT) + keys("z", "x") + hand["swirl"]
        self._zoom_wheel *= max(0.0, 1 - dt * 4)
        if free:
            for drag in drags:
                steer.stroke(*drag)

    def draw(self, dt):
        """Draw the open menu and the pointer over the picture."""
        self.shown = min(1.0, self.shown + dt * 6) if self.open else 0.0
        if self.lights.library is not None and self.open:
            {"bar": self._draw_bar, "list": self._draw_list, "help": self._draw_help, "map": self.map.draw}[self.open](self.shown)
        pointing = self.studio.pointing
        if pointing and not self.open and not self.studio.live and self.studio.plans.on:
            left = pointing[2] - monotonic()
            if left > 0:
                self.map.mark(*pointing[:2], min(1.0, left * 3))
            else:
                self.studio.pointing = None
        if self.inputs.pointer and self.inputs.moved < POINTER and (self.open or not self.studio.live):
            x, y = self.inputs.pointer
            alpha = min(1.0, (POINTER - self.inputs.moved) * 3)
            self.gfx.draw(self.gfx.disc, x, y, 18, color=BLACK, alpha=0.8 * alpha)
            self.gfx.draw(self.gfx.disc, x, y, 10, color=WHITE, alpha=alpha)

    def _draw_bar(self, alpha):
        studio, picture = self.studio, self.lights.picture
        buttons = [(button.caption() if callable(button.caption) else button.caption, button.value(), button.caption == self._beat_from) for button in self.buttons]
        beat = int(studio.clock.bar_position) if studio.clock and studio.clock.tempo else None
        shown = alpha, picture.name if picture else "", studio.live, studio.blackout, self.focus, beat, buttons
        self.gfx.keep("bar", shown, lambda: self._paint_bar(*shown))

    def _paint_bar(self, alpha, name, live, blackout, focus, now, buttons):
        gfx, y = self.gfx, BAR_Y + (1 - alpha) * 24
        gfx.rect(0, y - 78, W, H, PANEL, 0.95 * alpha)
        gfx.text(_short(name, 90), 22, y - 54, 24, WHITE, align=0.0, alpha=alpha, fit=W - 220)
        if live:
            gfx.plate(W - 52, y - 54, 64, 28, RED, alpha, 4)
            gfx.text("LIVE", W - 52, y - 54, 20, WHITE, alpha=alpha)
        for number, (caption, value, ticks) in enumerate(buttons):
            x, chosen = self._bar_x(number), number == focus
            on = caption == "Output" and blackout or caption == "Projection" and live
            gfx.plate(x, y + 8, self.place - 6, 76, AMBER if chosen else RED if on else KEY, alpha, 6)
            gfx.text(caption, x, y - 10, 18, BLACK if chosen else WHITE if on else SOFT, alpha=alpha, fit=self.place - 16)
            gfx.text(value, x, y + 18, 25, BLACK if chosen else WHITE, alpha=alpha, fit=self.place - 16)
            if ticks and now is not None:   # four little lights, one for each beat of the bar
                for beat in range(4):
                    lit = now == beat
                    gfx.rect(x + (beat - 1.5) * (self.place - 16) / 4 - 6, y + 36, 12, 4, (BLACK if chosen else AMBER) if lit else SOFT, alpha * (1.0 if lit else 0.35))

    def _draw_list(self, alpha):
        pictures = {number: picture for number, picture in self._pictures.items() if isinstance(picture, Texture)}
        cards = [(entry["id"], entry["name"], entry["liked"], entry["hidden"], pictures.get(entry["id"])) for entry in self.entries]
        waiting = self._coming is not None or self._wanted is not None
        self.gfx.keep("list", (alpha, self.text, self.pool, self.count, self.page, self.pages, self.spot, waiting, cards), lambda: self._paint_list(alpha, pictures))

    def _paint_list(self, alpha, pictures):
        gfx = self.gfx
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(self.text or "Type to search", 58, 56, 38, WHITE if self.text else SOFT, align=0.0, alpha=alpha, fit=620)
        gfx.text(f"{POOLS[self.pool]}  {self.count:,}    Page {self.page + 1:,} of {self.pages:,}", W - 58, 56, 26, SOFT, align=1.0, alpha=alpha)
        if not self.entries and self._coming is None and self._wanted is None:
            gfx.text(EMPTY[self.pool] if not self.text else "Nothing found", W / 2, H / 2, 32, SOFT, alpha=alpha)
        for spot, entry in enumerate(self.entries):
            x, y = self._card_at(spot)
            chosen, picture = spot == self.spot, pictures.get(entry["id"])
            if chosen:
                gfx.plate(x, y + 11, CARD[0] + 12, CARD[1] + 34, AMBER, alpha, 6)
            if picture is not None:
                gfx.picture(picture, x, y, *CARD, alpha=alpha * (0.3 if entry["hidden"] else 1.0))
            else:
                gfx.rect(x - CARD[0] / 2, y - CARD[1] / 2, *CARD, KEY, alpha)
            if entry["liked"]:
                gfx.plate(x + CARD[0] / 2 - 46, y - CARD[1] / 2 + 16, 80, 22, BLACK, 0.85 * alpha, 4)
                gfx.text("Favorite", x + CARD[0] / 2 - 46, y - CARD[1] / 2 + 16, 18, AMBER, alpha=alpha)
            gfx.text(_short(entry["name"], 40), x - CARD[0] / 2 + 2, y + CARD[1] / 2 + 13, 18, BLACK if chosen else WHITE, align=0.0, alpha=alpha, fit=CARD[0] - 4)

    def _draw_help(self, alpha):
        self.gfx.keep("help", (alpha, self.inputs.playstation), lambda: self._paint_help(alpha))

    def _paint_help(self, alpha):
        gfx = self.gfx
        a, b, x_, y_, menu, view, l1, r1, l2, r2 = (
            ("Cross", "Circle", "Square", "Triangle", "Options", "Create", "L1", "R1", "L2", "R2") if self.inputs.playstation
            else ("A", "B", "X", "Y", "Menu", "View", "LB", "RB", "LT", "RT"))
        lines = (
            ("Next visual", a, "Space or right", "Wheel button"),
            ("Previous visual", b, "Backspace or left", "Side button"),
            ("Blackout", view, "Period or 0", ""),
            ("Splash", x_, "B", "Click"),
            ("Favorite", y_, "F", ""),
            ("Sensitivity", f"{l1}, {r1}", "Up, down", ""),
            ("Push the picture", "Left stick", "W A S D", "Drag"),
            ("Turn and zoom", "Right stick", "Q E and + -", "Wheel"),
            ("Swirl", f"{l2}, {r2}", "Z, X", ""),
            ("Bar with everything", f"{menu} or cross pad", "Enter", "Right click"),
            ("Bar while live", f"Hold {menu}", "Hold Enter", "Hold right"),
            ("Library", "In the bar", "L, then type", "In the bar"),
            ("Sequence", "In the bar", "O", "In the bar"),
            ("Mapping", "In the bar", "M", "In the bar"),
            ("Tap the tempo, move the beat", "In the bar", "T, and [ or ]", "In the bar"),
        )
        gfx.screen(BLACK, 0.92 * alpha)
        columns = 80, 480, 760, 1020
        for x, title in zip(columns, ("Controls", "Controller", "Keyboard", "Mouse"), strict=True):
            gfx.text(title, x, 60, 32, WHITE, align=0.0, alpha=alpha)
        for number, line in enumerate(lines):
            y = 106 + number * 40
            gfx.rect(80, y - 20, W - 160, 1, SOFT, 0.25 * alpha)
            for x, text, color in zip(columns, line, (SOFT, WHITE, WHITE, WHITE), strict=True):
                if text:
                    gfx.text(text, x, y, 25, color, align=0.0, alpha=alpha)

    def close(self):
        self.inputs.close()
        self._worker.shutdown(wait=False)
