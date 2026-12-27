"""What the studio writes on the projection: notes, the start, and how to connect a phone."""

from collections import deque, namedtuple
import logging
import threading
import time

import numpy as np

from .auth import load_wifi_info
from .engine.render import SCREEN_H as H, SCREEN_W as W, Region, Texture
from .gfx import AMBER, BLACK, KEY, PANEL, SOFT, WHITE
from .qr_util import build_wifi_qr_payload, make_qr_matrix

log = logging.getLogger(__name__)

WAY_OUT = "Mapping in the bar has a page Mapping, which switches it off."
ROOM = 780      # points for a reason beside a column with a menu


def other_way(wifi):
    """(network, address) for phones that are not in the hotspot, or nothing if there is no such way."""
    addresses = wifi.get("addresses") if wifi.get("ap_enabled") else None
    return (wifi.get("wifi") or "the same network", addresses[0].replace("http://", "")) if addresses else None


def code_texture(ren, modules):
    """A QR code, one pixel for each of its squares. None without the qrcode package."""
    if modules is None:
        return None
    gray = np.where(modules, 0, 255).astype(np.uint8)
    return Texture.from_array(ren, np.repeat(gray[:, :, None], 3, axis=2), smooth=False)


Way = namedtuple("Way", "title code line detail hint joins", defaults=("", False))       # one code: what it is for, what is in it, what stands below it, and what leads to the next one


def ways(wifi, word=""):
    """How a device gets to the controls, one code after the other. The one that needs nothing else comes first.

    ``word`` signs in the device that reads it.
    """
    into, other, found = f"/?in={word}" if word else "", other_way(wifi), []
    own = other[1] if other else "" if wifi.get("ap_enabled") else wifi["eth_url"].removeprefix("http://").rstrip("/")
    if own:
        network = wifi.get("wifi")
        found.append(Way("Scan this with the camera", f"http://{own}{into}", own, f"In the Wi-Fi {network}" if network else "In the same network as the studio",
                         "Not in this Wi-Fi? Press right, or tap this" if other else ""))
    if wifi.get("ap_enabled"):
        password, address = wifi.get("password", ""), wifi["portal_url"].rstrip("/")
        found.append(Way("1 of 2: Join the Wi-Fi", build_wifi_qr_payload(wifi["ssid"], password), wifi["ssid"], f"Password  {password}" if password else "", "In it now? Press right, or tap this", True))
        found.append(Way("2 of 2: Open the controls", address + into, address.removeprefix("http://"), "", ""))
    return found


class ConnectCard:
    """The code that brings a phone or a tablet to the controls. It is always only one, so that nobody has to choose.
    What is in it depends on the network. If there is another way, right leads to it, or a tap on the line that says so. Anything else puts the card away."""

    LOOK = 2.0  # seconds between two looks at the network, while the card is shown. They take longer than a frame, so another thread does it
    WIDE, HIGH, CODE, MIDDLE = 620, 700, 392, 312     # of the card, and of the code: its size, and where its middle is
    NEXT, TALL = 632, 42                    # the line that leads to the next code

    def __init__(self, gfx, invite=None):
        self.gfx, self.invite = gfx, invite     # ``invite`` gives the word that signs in the device that reads the code
        self.ways, self.codes, self.page = [], [], 0
        self.wanted, self.led = None, False     # the number of the code that somebody has on their page, and whether that page leads this card
        self._looked, self._drawn, self._turned, self.current = -1e9, -1e9, 0.0, False
        self.picture, self.shown = None, None
        self._asked, self._found = threading.Event(), deque(maxlen=1)
        self._asked.set()       # so that the codes are ready when somebody wants to see them
        threading.Thread(target=self._search, daemon=True, name="codes").start()

    def _search(self):
        """The hotspot comes and goes, and so do the codes."""
        while True:
            self._asked.wait()
            self._asked.clear()
            try:
                there = ways(load_wifi_info(), self.invite() if self.invite else "")
                self._found.append((there, [make_qr_matrix(way.code) for way in there]))
            except Exception:  # the card stays as it is, and the next look tries again
                log.exception("cannot look at the network")

    def _look(self):
        """Take over what the other thread has found."""
        now = time.monotonic()
        if now - self._drawn > 5:       # the card has just come. What the network was like the last time does not count
            self.current, self._looked, self.page, self.led = False, -1e9, 0, False
            self._found.clear()
        self._drawn = now
        if now - self._looked >= self.LOOK:
            self._looked = now
            self._asked.set()
        if not self._found:
            return
        self.current, (there, codes) = True, self._found.pop()
        if there != self.ways:
            if [way.title for way in there] != [way.title for way in self.ways]:
                self.page = 0
            self.ways, self.shown = there, None
            self.codes = [code_texture(self.gfx.ren, modules) for modules in codes]

    def turn(self, step):
        """To the next code, or back. Returns whether there is another one."""
        self._to(self.page + step)
        return len(self.ways) > 1

    @classmethod
    def leads_on(cls, x, y):
        """Whether a place is on the line that leads to the next code."""
        return abs(x - W / 2) < cls.WIDE / 2 and abs(y - cls.NEXT) < cls.TALL / 2

    def _to(self, page, led=False):
        self.page, self._turned, self.led, self.shown = page % max(1, len(self.ways)), time.monotonic(), led, None

    def draw(self, first_password="", joined=0.0):
        """``joined`` is when a device has come into the hotspot for the last time."""
        self._look()
        if not self.current:
            return              # it takes a moment
        if self.wanted is not None:
            wanted, self.wanted = self.wanted, None
            self._to(wanted, led=True)
        if self.ways[self.page].joins and joined > self._turned:
            self.turn(1)
        ren, wanted = self.gfx.ren, (self.page, first_password)
        if self.shown != wanted:
            # The card may stay for hours. As one finished picture it hardly costs the show behind it anything.
            self.picture = self.picture or ren.target(W, H)
            ren.draw_to(self.picture, (0, 0, 0, 0))
            self._paint(self.ways[self.page], self.codes[self.page], first_password)
            ren.draw_to(None)
            self.shown = wanted
        w, h = self.WIDE / W / 2, self.HIGH / H / 2  # only the part with the card
        ren.quad(Region(self.picture.tex, (0.5 - w, 0.5 - h, 0.5 + w, 0.5 + h), self.WIDE, self.HIGH), W / 2, H / 2, self.WIDE, self.HIGH)

    def _paint(self, way, code, first_password):
        gfx, room = self.gfx, self.WIDE - 60
        gfx.plate(W / 2, H / 2, self.WIDE, self.HIGH, PANEL, 1.0, 10)
        gfx.text("Control it with your phone", W / 2, 46, 40, fit=room)
        gfx.text(way.title, W / 2, 88, 26, SOFT, fit=room)
        gfx.plate(W / 2, self.MIDDLE, self.CODE, self.CODE, (255, 255, 255), 1.0, 8)
        if code is not None:
            gfx.picture(code, W / 2, self.MIDDLE, self.CODE - 24, self.CODE - 24)
        lines = [(way.line, 32, WHITE), (way.detail, 24, SOFT), (f"Without a camera, the password is  {first_password}" if first_password and not way.joins else "", 24, AMBER)]
        for number, (line, size, color) in enumerate(line for line in lines if line[0]):
            gfx.text(line, W / 2, 532 + number * 32, size, color, fit=room)
        if way.hint and not self.led:
            gfx.plate(W / 2, self.NEXT, room, self.TALL, KEY, 1.0, 6)
            gfx.text(way.hint, W / 2, self.NEXT, 24, WHITE, fit=room - 40)
        gfx.text(f"Any button or a tap here: {'start without it' if first_password else 'close this'}", W / 2, 680, 26, AMBER, fit=room)


class Messages:
    """Short notes for whoever works the studio."""

    PROBLEM_SECONDS, PROBLEM_EVERY = 12.0, 300.0

    def __init__(self, gfx):
        self.gfx = gfx
        self._problem, self._since = "", 0.0

    def draw(self, now, toast, problem):
        text, color, until = toast
        left = until - now
        if text and left > 0:
            self._note(text, 52, color, min(1.0, left * 4))
        if problem != self._problem:
            self._problem, self._since = problem, now
        if problem and (now - self._since) % self.PROBLEM_EVERY < self.PROBLEM_SECONDS:
            self._note(problem, H - 44, AMBER, 1.0)

    def _note(self, text, y, color, alpha):
        width = min(W - 60, self.gfx.width(text, 26) + 52)
        self.gfx.plate(W / 2, y, width, 50, PANEL, 0.94 * alpha, 6)
        self.gfx.rect(W / 2 - width / 2, y - 25, 5, 50, color, alpha)
        self.gfx.text(text, W / 2, y, 26, WHITE, alpha=alpha, fit=width - 40)

    def why(self, reason, x):
        """Why nobody can see anything of the mapping, if there is a reason. ``x`` is the middle of the room for it."""
        if reason:
            lines = (*(f"{line.removesuffix('.')}." for line in reason.split(". ")), WAY_OUT)
            self.gfx.keep("why", (lines, x), lambda: self._why(lines, x))

    def _why(self, lines, x):
        self.gfx.text("Nothing to see", x, H / 2 - 70, 40, WHITE)
        for number, line in enumerate(lines):
            self.gfx.text(line, x, H / 2 - 20 + number * 34, 25, SOFT, fit=ROOM)

    def loading(self):
        self.gfx.screen(BLACK, 1.0)
        self.gfx.text("Loading visuals", W / 2, H / 2, 32, SOFT)
