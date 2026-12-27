"""What the studio writes on the projection: notes, the start, and how to connect a phone."""

from collections import deque
import logging
import threading
import time

import numpy as np

from .auth import load_wifi_info
from .engine.render import SCREEN_H as H, SCREEN_W as W, Region, Texture
from .gfx import AMBER, BLACK, PANEL, SOFT, WHITE
from .qr_util import build_wifi_qr_payload, make_qr_matrix

log = logging.getLogger(__name__)


def portal_address(wifi, own=""):
    """Of the controls. ``own``: the address that a phone has used to get here. It can only use one in the same network."""
    if own:
        for address in wifi.get("addresses") or ():
            if address.split("//")[-1].split(":")[0] == own:
                return address
    return wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]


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


class ConnectCard:
    """The codes that bring a phone to the controls. The address depends on the network of the phone: with a hotspot beside
    another network there are three, one for phones in that network and two for all others. Without a hotspot there is one."""

    LOOK = 2.0  # seconds between two looks at the network, while the card is shown. They take longer than a frame, so another thread does it

    def __init__(self, gfx, invite=None):
        self.gfx, self.invite = gfx, invite     # ``invite`` gives the word that signs in the device that reads the code
        self.wifi, self.address, self.codes, self._word = None, "", [], ""
        self._looked, self._drawn, self.current = -1e9, -1e9, False
        self.wide = 940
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
                wifi = load_wifi_info()
                other, word = other_way(wifi), self.invite() if self.invite else ""
                into = f"/?in={word}" if word else ""
                texts = [f"http://{other[1]}{into}"] if other else []
                if wifi.get("ap_enabled"):
                    texts.append(build_wifi_qr_payload(wifi["ssid"], wifi.get("password", "")))
                self._found.append((wifi, word, [make_qr_matrix(text) for text in (*texts, portal_address(wifi).rstrip("/") + into)]))
            except Exception:  # the card stays as it is, and the next look tries again
                log.exception("cannot look at the network")

    def _look(self):
        """Take over what the other thread has found."""
        now = time.monotonic()
        if now - self._drawn > 5:       # the card has just come. What the network was like the last time does not count
            self.current, self._looked = False, -1e9
            self._found.clear()
        self._drawn = now
        if now - self._looked >= self.LOOK:
            self._looked = now
            self._asked.set()
        if not self._found:
            return
        self.current, (wifi, word, codes) = True, self._found.pop()
        if (wifi, word) != (self.wifi, self._word):
            self.wifi, self._word = wifi, word
            self.address, self.shown, self.wide = portal_address(self.wifi), None, 1180 if other_way(self.wifi) else 940
            self.codes = [code_texture(self.gfx.ren, modules) for modules in codes]

    def draw(self, first_password=""):
        self._look()
        if not self.current:
            return              # it takes a moment
        ren = self.gfx.ren
        if self.shown != first_password:
            # The card may stay for hours. As one finished picture it hardly costs the show behind it anything.
            self.picture, self.shown = self.picture or ren.target(W, H), first_password
            ren.draw_to(self.picture, (0, 0, 0, 0))
            self._paint(first_password)
            ren.draw_to(None)
        w, h = self.wide / W / 2, 600 / H / 2  # only the part with the card
        ren.quad(Region(self.picture.tex, (0.5 - w, 0.5 - h, 0.5 + w, 0.5 + h), self.wide, 600), W / 2, H / 2, self.wide, 600)

    def _paint(self, first_password):
        gfx, left = self.gfx, W / 2 - self.wide / 2 + 40
        gfx.plate(W / 2, H / 2, self.wide, 600, PANEL, 1.0, 10)
        gfx.text("Connect a phone, a tablet or a laptop", left, 104, 40, align=0.0)
        hotspot = self.wifi.get("ap_enabled")
        password, other = self.wifi.get("password", ""), other_way(self.wifi)
        steps = [("1  Join the Wi-Fi", self.wifi["ssid"], f"Password  {password}" if password else "")] if hotspot else []
        steps.append(("2  Open the controls", self.address.replace("http://", ""), ""))
        places = (left, W / 2 + 20) if hotspot else (W / 2 + 20,)
        if other:
            steps.insert(0, (f"In {other[0]}", other[1], "Nothing else is needed there"))
            places = left, left + 390, left + 770
            gfx.rect(left + 355, 150, 1, 386, SOFT, 0.35)
        for x, code, (title, line, detail) in zip(places, self.codes, steps, strict=True):
            gfx.text(title, x, 162, 26, SOFT, align=0.0, fit=330)
            gfx.plate(x + 135, 322, 270, 270, (255, 255, 255), 1.0, 6)
            if code is not None:
                gfx.picture(code, x + 135, 322, 246, 246)
            gfx.text(line, x, 488, 30, align=0.0, fit=330 if other else 400)
            if detail:
                gfx.text(detail, x, 524, 24, SOFT, align=0.0, fit=330 if other else 400)
        if not hotspot:
            gfx.text("1  Use the same network", left, 162, 26, SOFT, align=0.0)
            network = self.wifi.get("wifi")
            lines = ("Your phone has to be in the", "same Wi-Fi as the studio:") if network else ("Bring it into the network of", "the studio, or put a cable", "between the two.")
            for number, line in enumerate(lines):
                gfx.text(line, left, 206 + number * 36, 28, align=0.0)
            if network:
                gfx.text(network, left, 296, 34, align=0.0, fit=410)
        gfx.rect(left, 556, self.wide - 80, 1, SOFT, 0.35)
        if first_password:
            gfx.text("Password for the controls", left, 602, 26, SOFT, align=0.0)
            gfx.text(first_password, W / 2 + 20, 602, 40, AMBER, align=0.0)
        else:
            gfx.text("Point the camera at the code. It signs in one device, without the password.", left, 602, 26, SOFT, align=0.0, fit=self.wide - 80)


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

    def loading(self):
        self.gfx.screen(BLACK, 1.0)
        self.gfx.text("Loading visuals", W / 2, H / 2, 32, SOFT)
