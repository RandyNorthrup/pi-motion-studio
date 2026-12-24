"""What the studio itself draws on top of a scene: messages, the pause sign and how to connect."""

import numpy as np

from .auth import load_wifi_info
from .engine.render import Texture
from .gfx import GOLD, INK, WHITE
from .qr_util import build_wifi_qr_payload, make_qr_matrix
from .vision import SCREEN_H as H, SCREEN_W as W

NIGHT = (24, 14, 58)
SOFT = (206, 198, 240)


def portal_address(wifi):
    return wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]


def code_texture(ren, text):
    """The QR code of a text, one pixel for each of its squares. None without the qrcode package."""
    modules = make_qr_matrix(text)
    if modules is None:
        return None
    gray = np.where(modules, 24, 255).astype(np.uint8)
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
            # The card may stay for hours. As one finished picture it hardly costs the scene behind it anything.
            self.picture, self.shown = self.picture or ren.target(W, H), first_password
            ren.draw_to(self.picture, (0, 0, 0, 0))
            self._paint(first_password)
            ren.draw_to(None)
        w, h = 1020, 640  # the plate and its shadow
        ren.quad(self.picture.tex, W / 2, H / 2, w, h, uv=(0.5 - w / W / 2, 0.5 - h / H / 2, 0.5 + w / W / 2, 0.5 + h / H / 2))

    def _paint(self, first_password):
        gfx = self.gfx
        gfx.plate(W / 2, H / 2, 980, 600, NIGHT, 1.0, 56)
        gfx.text("Control the studio with your phone", W / 2, 112, 48, GOLD, fit=880)
        steps = ("Join the Wi-Fi", self.wifi["ssid"], self.wifi.get("password", "")), ("Open the controls", self.address.replace("http://", ""), "")
        for x, number, code, (title, line, detail) in zip((W / 2 - 230, W / 2 + 230), "12", self.codes, steps, strict=True):
            gfx.text(f"{number}. {title}", x, 176, 34)
            gfx.plate(x, 342, 270, 270, WHITE, 1.0, 26)
            if code is not None:
                gfx.draw(code, x, 342, 250, 250)
            gfx.text(line, x, 506, 32, edge=None, fit=420)
            if detail:
                gfx.text(f"Password: {detail}", x, 546, 28, SOFT, edge=None, fit=420)
        note = f"First admin password: {first_password}" if first_password else "The controls open by themselves after joining."
        gfx.text(note, W / 2, 600, 34 if first_password else 28, GOLD if first_password else SOFT, edge=None, fit=880)


class Messages:
    """Short notes for whoever operates the studio."""

    PROBLEM_SECONDS, PROBLEM_EVERY = 12.0, 300.0

    def __init__(self, gfx):
        self.gfx = gfx
        self._problem, self._since = "", 0.0

    def draw(self, now, toast, problem):
        text, color, until = toast
        left = until - now
        if text and left > 0:
            self._note(text, 60, color, min(1.0, left * 4))
        if problem != self._problem:
            self._problem, self._since = problem, now
        if problem and (now - self._since) % self.PROBLEM_EVERY < self.PROBLEM_SECONDS:
            self._note(problem, H - 44, (255, 150, 90), 1.0)

    def _note(self, text, y, color, alpha):
        width = min(W - 60, self.gfx.width(text, 28, edge=None) + 100)
        self.gfx.plate(W / 2, y, width, 58, NIGHT, 0.92 * alpha, 29)
        self.gfx.draw(self.gfx.disc, W / 2 - width / 2 + 32, y, 18, color=color, alpha=alpha)
        self.gfx.text(text, W / 2 + 12, y, 28, edge=None, alpha=alpha, fit=width - 90)

    def paused(self):
        gfx = self.gfx
        gfx.rect(0, 0, W, H, (10, 6, 30), 0.45)
        gfx.plate(W / 2, H / 2, 420, 150, NIGHT, 0.95, 48)
        for x in (-1, 1):
            gfx.plate(W / 2 - 130 + x * 15, H / 2, 18, 64, GOLD, 1.0, 8)
        gfx.text("Paused", W / 2 + 34, H / 2, 72, GOLD)

    def curtain(self, name, accent, alpha):
        """Covers a change of scenes."""
        gfx = self.gfx
        gfx.rect(0, 0, W, H, INK, alpha)
        if name:
            gfx.text(name, W / 2, H / 2, 76, accent, alpha=alpha, fit=1100)
