"""What the studio writes on the projection: notes, the start, and how to connect a phone."""

import numpy as np

from .auth import load_wifi_info
from .engine.render import SCREEN_H as H, SCREEN_W as W, Region, Texture
from .gfx import AMBER, BLACK, PANEL, SOFT, WHITE
from .qr_util import build_wifi_qr_payload, make_qr_matrix


def portal_address(wifi):
    return wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]


def code_texture(ren, text):
    """The QR code of a text, one pixel for each of its squares. None without the qrcode package."""
    modules = make_qr_matrix(text)
    if modules is None:
        return None
    gray = np.where(modules, 0, 255).astype(np.uint8)
    return Texture.from_array(ren, np.repeat(gray[:, :, None], 3, axis=2), smooth=False)


class ConnectCard:
    """The two codes that bring a phone to the controls."""

    def __init__(self, gfx):
        self.gfx = gfx
        self.wifi = load_wifi_info()
        self.address = portal_address(self.wifi)
        self.codes = [code_texture(gfx.ren, text) for text in (build_wifi_qr_payload(self.wifi["ssid"], self.wifi.get("password", "")), self.address)]
        self.picture, self.shown = None, None

    def draw(self, first_password=""):
        ren = self.gfx.ren
        if self.shown != first_password:
            # The card may stay for hours. As one finished picture it hardly costs the show behind it anything.
            self.picture, self.shown = self.picture or ren.target(W, H), first_password
            ren.draw_to(self.picture, (0, 0, 0, 0))
            self._paint(first_password)
            ren.draw_to(None)
        w, h = 940 / W / 2, 600 / H / 2  # only the part with the card
        ren.quad(Region(self.picture.tex, (0.5 - w, 0.5 - h, 0.5 + w, 0.5 + h), 940, 600), W / 2, H / 2, 940, 600)

    def _paint(self, first_password):
        gfx, left = self.gfx, W / 2 - 430
        gfx.plate(W / 2, H / 2, 940, 600, PANEL, 1.0, 10)
        gfx.text("Connect a phone or a laptop", left, 104, 40, align=0.0)
        hotspot = self.wifi.get("ap_enabled")
        steps = ("1  Join the Wi-Fi", self.wifi["ssid"], self.wifi.get("password", "")), ("2  Open the controls", self.address.replace("http://", ""), "")
        for x, code, (title, line, detail) in list(zip((left, W / 2 + 20), self.codes, steps, strict=True))[0 if hotspot else 1:]:
            gfx.text(title, x, 162, 26, SOFT, align=0.0)
            gfx.plate(x + 135, 322, 270, 270, (255, 255, 255), 1.0, 6)
            if code is not None:
                gfx.picture(code, x + 135, 322, 246, 246)
            gfx.text(line, x, 488, 30, align=0.0, fit=400)
            if detail:
                gfx.text(f"Password  {detail}", x, 524, 24, SOFT, align=0.0, fit=400)
        if not hotspot:
            gfx.text("1  Use the same network", left, 162, 26, SOFT, align=0.0)
            for number, line in enumerate(("Bring it into the network of", "the studio, or put a cable", "between the two.")):
                gfx.text(line, left, 206 + number * 36, 28, align=0.0)
        gfx.rect(left, 556, 860, 1, SOFT, 0.35)
        if first_password:
            gfx.text("Password for the controls", left, 602, 26, SOFT, align=0.0)
            gfx.text(first_password, W / 2 + 20, 602, 40, AMBER, align=0.0)
        else:
            gfx.text("The controls open by themselves after joining." if hotspot else "Any device in the same network can open them.", left, 602, 26, SOFT, align=0.0)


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
