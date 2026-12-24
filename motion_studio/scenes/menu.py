"""The menu on the picture itself: stand on a game or touch it, and it starts. No phone needed."""

import math

import cv2
import numpy as np

from ..auth import load_wifi_info
from ..engine.render import Texture
from ..gfx import ASSETS_DIR, Sheet
from ..navigation import NIGHT, Spot, card, progress, stay
from ..overlays import code_texture
from ..qr_util import build_wifi_qr_payload
from ..stage import BLUE, FEET, GOLD, HAND, RED, WHITE, Scene, W, bounce, clamp, ease
from ..turns import ANIMALS, animal

PITCH, PICTURE, ROW = 259, 232, 318     # distance and size of the cards, and the middle of their row
ON_PAGE, COLUMNS = 4, 8                 # cards on a page, and pictures side by side in the texture
FLIP = 7.0                              # seconds until the next page while nobody is there
TEAMS_WAIT = 9.0
ORDER = ("games", "nature", "world", "music", "pets")
SOFT = (206, 198, 240)
# Which part of a wide card its square shows, from 0 (left) to 1 (right), where the middle would miss the point.
LOOK = {"planet_earth": 0.0, "sheep_roundup": 0.0, "soccer": 0.0, "crab_beach": 0.0, "frosty_window": 0.15, "safari": 0.9, "cloud_sweep": 0.9,
        "cat_and_mouse": 0.8}


class Menu(Scene):
    id, name, category = "menu", "All Games", "setup"
    camera = "any"
    description = "The menu on the picture. Stand on a game or touch it for a moment, and it starts."
    accent = (255, 209, 72)
    music = "calm"

    def build(self):
        from . import SCENES  # it lists this scene as well

        self.sky, self.faces = self.gfx.backdrop("galaxy", 0.5), self.gfx.sheet("animals")
        self.entries = sorted((cls for cls in SCENES.values() if cls.category in ORDER), key=lambda cls: ORDER.index(cls.category))
        self.pictures = self._pictures([cls.id for cls in self.entries])
        self.number = {cls.id: i for i, cls in enumerate(self.entries)}
        wifi = load_wifi_info()
        self.network = wifi["ssid"]
        self.code = code_texture(self.ren, build_wifi_qr_payload(self.network, wifi.get("password", "")))
        self.shown, self.page, self.surface = self.entries, 0, None
        self.cards = [Spot(W / 2 + (i - 1.5) * PITCH, ROW, 246, 316) for i in range(ON_PAGE)]
        self.arrows = [Spot(56, ROW, 104, 330, 0.7, again=True), Spot(W - 56, ROW, 104, 330, 0.7, again=True)]
        self.teams = [Spot(W / 2 - 215, ROW + 20, 370, 330), Spot(W / 2 + 215, ROW + 20, 370, 330)]
        self.game = None        # chosen, but the number of teams is still open
        self.chosen = None      # (scene, play mode or None) for the show to open
        self.since = self.slid = self.quiet = 0.0
        self.way = 1

    def _pictures(self, names):
        """A square of every card, with round corners, side by side in one texture."""
        rows, size = math.ceil(len(names) / COLUMNS), PICTURE
        atlas = np.zeros((rows * size, COLUMNS * size, 4), np.uint8)
        mask = np.zeros((size * 4, size * 4), np.uint8)
        edge, corner = size * 4 - 1, 30 * 4
        cv2.rectangle(mask, (corner, 0), (edge - corner, edge), 255, -1)
        cv2.rectangle(mask, (0, corner), (edge, edge - corner), 255, -1)
        for x in (corner, edge - corner):
            for y in (corner, edge - corner):
                cv2.circle(mask, (x, y), corner, 255, -1)
        mask = cv2.resize(mask, (size, size), interpolation=cv2.INTER_AREA)
        soft = cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)
        for i, name in enumerate(names):
            picture = cv2.imread(str(ASSETS_DIR / "cards" / f"{name}.jpg"))
            high, wide = picture.shape[:2]
            left = round((wide - high) * LOOK.get(name, 0.5))
            square = cv2.resize(picture[:, left:left + high], (size, size), interpolation=cv2.INTER_AREA)
            y, x = i // COLUMNS * size, i % COLUMNS * size
            atlas[y:y + size, x:x + size, :3] = cv2.multiply(cv2.cvtColor(square, cv2.COLOR_BGR2RGB), soft, scale=1 / 255)
            atlas[y:y + size, x:x + size, 3] = mask
        return Sheet(Texture.from_array(self.ren, atlas), COLUMNS, rows, np.ones((COLUMNS * rows, 2), np.float32))

    # -- choosing ---------------------------------------------------------------------
    @property
    def pages(self):
        return math.ceil(len(self.shown) / ON_PAGE)

    def listed(self):
        """The games on this page."""
        return self.shown[self.page * ON_PAGE:(self.page + 1) * ON_PAGE]

    def turn(self, way):
        self.page, self.way, self.slid, self.quiet = (self.page + way) % self.pages, way, 0.0, 0.0
        self._fresh(self.cards)

    @staticmethod
    def _fresh(spots):
        for spot in spots:
            spot.fill, spot.ready = 0.0, False

    def update(self, dt, room):
        if room.view_mode != self.surface:
            self.surface, self.page = room.view_mode, 0
            self.shown = [cls for cls in self.entries if cls.suits(room.view_mode)]
        self.since, self.slid, self.quiet = self.since + dt, self.slid + dt, self.quiet + dt
        if room.absent < 1.5:
            self.quiet = 0.0
        if self.chosen is not None or room.problem or not room.touch:
            pass
        elif self.game is None:
            self._choose_game(dt, room)
        else:
            self._choose_teams(dt, room)
        if self.game is None and self.quiet > FLIP:
            self.turn(1)

    def _choose_game(self, dt, room):
        cards = self.cards[:len(self.listed())]
        if self.slid > 3:  # whoever still stands there means it
            for spot in cards:
                spot.ready = True
        spot = stay([*cards, *self.arrows], room.field, dt)
        if spot is None:
            return
        self.fx.ring(spot.x, spot.y, GOLD, 420, 0.5)
        if spot in self.arrows:
            self.sound.play("flip")
            self.turn(-1 if spot is self.arrows[0] else 1)
            return
        game = self.listed()[self.cards.index(spot)]
        self.sound.play("go")
        self.fx.star(spot.x, spot.y - 40, 8)
        if getattr(game, "versus", False):
            self.game, self.since = game, 0.0
            self._fresh([*self.teams, *self.arrows])
        else:
            self.chosen = game.id, None

    def _choose_teams(self, dt, room):
        spot = stay([*self.teams, self.arrows[0]], room.field, dt)
        if spot is self.arrows[0]:
            self.sound.play("flip")
            self.game = None
            self._fresh([*self.cards, *self.arrows])
            self.slid = 0.0
        elif spot is not None:
            self.sound.play("go")
            self.fx.star(spot.x, spot.y, 8)
            self.chosen = self.game.id, "1p" if spot is self.teams[0] else "2p"
        elif self.since > TEAMS_WAIT:
            self.chosen = self.game.id, None

    # -- picture ----------------------------------------------------------------------
    def draw(self, room):
        self.ren.backdrop(self.sky, (0.62, 0.55, 0.85))
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        self._heading(room)
        touch = room.touch and not room.problem
        if self.game is None:
            self._cards()
            if self.pages > 1 and touch:
                self._arrow(self.arrows[0], math.pi)
                self._arrow(self.arrows[1], 0.0)
            if self.pages > 1:
                for i in range(self.pages):
                    here = i == self.page
                    self.gfx.draw(self.gfx.disc, W / 2 + (i - (self.pages - 1) / 2) * 30, 502, 18 if here else 12, color=GOLD if here else SOFT, alpha=1 if here else 0.6)
            if touch:
                self._show_how(room)
        else:
            self._teams()
            self._arrow(self.arrows[0], math.pi)
        if room.code and self.code is not None:
            self._connect()

    def _heading(self, room):
        gfx, sign = self.gfx, FEET if room.view_mode == "floor" else HAND
        how = {"floor": "Stand on a picture to start", "mirror": "Hold your hand on a picture to start"}.get(room.view_mode, "Touch a picture to start")
        color = WHITE
        if self.game is not None:
            title = self.game.name
        elif room.invited is not None:
            title, how, color = f"{animal(room.invited)}, it is your turn!", "Pick a game on your phone" + (", or right here" if room.touch and not room.problem else ""), GOLD
        elif room.problem or not room.touch:
            title, how, color = "Pick a game on your phone!" if room.code else "The next game starts soon!", room.problem, (255, 176, 120)
        else:
            title = "Pick a game!"
        gfx.text(title, W / 2, 56, 68, GOLD, fit=1000)
        if room.invited is not None and self.game is None:
            for x in (90, W - 90):
                gfx.draw(gfx.disc, x, 78, 128, color=GOLD)
                self.faces.draw(room.invited % len(ANIMALS), x, 78 + math.sin(self.age * 5) * 4, 112, flip=x > W / 2)
        if self.game is None and how:
            gfx.text(how, W / 2 + 26, 122, 34, color, fit=1000)
            if room.touch and not room.problem:
                wide = min(1000, gfx.width(how, 34))
                self.fx.ui.draw(sign, W / 2 + 26 - wide / 2 - 44, 120 + math.sin(self.age * 5) * 6, 62)
        elif self.game is not None:
            gfx.text("Who plays?", W / 2, 122, 34)

    def _cards(self):
        gfx, slide = self.gfx, (1 - ease(self.slid / 0.3)) * 130 * self.way
        shade = clamp(self.slid / 0.2)
        for spot, cls in zip(self.cards, self.listed(), strict=False):
            grow = 1 + 0.05 * ease(spot.fill * 3)
            gfx.plate(spot.x + slide, spot.y, spot.w * grow, spot.h * grow, tuple(int(c * 0.42 + 22) for c in cls.accent), shade, 36)
        for spot, cls in zip(self.cards, self.listed(), strict=False):
            grow = 1 + 0.05 * ease(spot.fill * 3)
            self.pictures.draw(self.number[cls.id], spot.x + slide, spot.y - 35 * grow, PICTURE * grow, alpha=shade)
        for spot, cls in zip(self.cards, self.listed(), strict=False):
            gfx.text(cls.name, spot.x + slide, spot.y + 119, 32, alpha=shade, fit=226)
            spot.ring(gfx, y=spot.y - 35)

    def _arrow(self, spot, angle):
        gfx, press = self.gfx, spot.fill
        gfx.plate(spot.x, spot.y, 88 + 10 * press, 150 + 14 * press, GOLD if press > 0.05 else NIGHT, 0.9, 44)
        gfx.draw(gfx.arrow, spot.x, spot.y, 68, angle=angle)

    def _teams(self):
        gfx, size = self.gfx, float(bounce(self.since, 0.4))
        alone = "Against the computer" if getattr(self.game, "computer", False) else "One team"
        for spot, title, color, people in ((self.teams[0], alone, (120, 72, 190), (GOLD,)), (self.teams[1], "Two teams", (38, 112, 150), (RED, BLUE))):
            card(gfx, spot, color, title)
            for i, tint in enumerate(people):
                x, y = spot.x + (i - (len(people) - 1) / 2) * 150, spot.y - 50
                gfx.draw(gfx.disc, x, y - 46 * size, 74 * size, color=tint)
                gfx.plate(x, y + 50 * size, 124 * size, 96 * size, tint, 1.0, 44, shadow=False)
            spot.ring(gfx, 84, y=spot.y - 30)

    def _show_how(self, room):
        """While nobody is there, a hand or a foot shows how to choose."""
        t = self.quiet - 1.5
        if not 0 < t < FLIP - 2:
            return
        cards = self.listed()
        spot = self.cards[(self.page + 1) % len(cards)]
        come, press = ease(t / 0.9), clamp((t - 1.1) / 1.8)
        progress(self.gfx, spot.x, spot.y - 35, 64, press)
        alpha = min(1.0, t * 3, (FLIP - 2 - t) * 3)
        self.fx.ui.draw(FEET if room.view_mode == "floor" else HAND, spot.x + (1 - come) * 160, spot.y + 40 + (1 - come) * 170, 150, alpha=alpha)

    def _connect(self):
        """How to use a phone instead."""
        gfx, y, modules = self.gfx, 622, self.code.width
        side = modules * max(3, 156 // modules)  # whole pixels keep the code sharp
        gfx.plate(W / 2, y, 860, 168, NIGHT, 0.9, 40)
        gfx.plate(W / 2 - 334, y, side + 4, side + 4, WHITE, 1.0, 10, shadow=False)
        gfx.draw(self.code, W / 2 - 334, y, side, side)
        gfx.text("Or play with your phone", W / 2 - 230, y - 38, 42, GOLD, align=0, fit=620)
        gfx.text("Point its camera at the code and join the Wi-Fi.", W / 2 - 230, y + 10, 28, edge=None, align=0, fit=620)
        gfx.text("The games open by themselves.", W / 2 - 230, y + 46, 28, SOFT, edge=None, align=0, fit=620)


SCENES = (Menu,)
