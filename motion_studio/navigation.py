"""Getting about without a phone: places that are chosen by staying on them, and the way out of every scene."""

import math

import numpy as np

from .gfx import GOLD, GREEN, WHITE
from .stage import H, TAU, W, bounce, clamp
from .turns import ANIMALS, animal

ENOUGH = 2000.0         # square pixels of a place that a hand or a foot covers
DOTS = 24
NIGHT = (24, 14, 58)


class Spot:
    """A place on the picture that is chosen by staying on it for ``hold`` seconds."""

    def __init__(self, x, y, w, h, hold=1.4, *, again=False):
        self.x, self.y, self.w, self.h, self.hold, self.again = x, y, w, h, hold, again
        self.fill = 0.0
        self.ready = False  # only after it was free: whoever stands there when it appears did not choose it

    def cover(self, field):
        """How many square pixels of it are covered."""
        left, right = max(0, round((self.x - self.w / 2) / 8)), round((self.x + self.w / 2) / 8)
        top, bottom = max(0, round((self.y - self.h / 2) / 8)), round((self.y + self.h / 2) / 8)
        return float(field.occupied[top:bottom, left:right].sum()) * 64

    def ring(self, gfx, radius=64.0, x=None, y=None):
        """Dots around the middle that show how long to stay."""
        progress(gfx, self.x if x is None else x, self.y if y is None else y, radius, self.fill)


def progress(gfx, x, y, radius, share):
    if share <= 0.02:
        return
    lit = np.arange(DOTS) < share * DOTS
    angle = np.arange(DOTS) * (TAU / DOTS) - TAU / 4
    size = np.where(lit, radius * 0.27, radius * 0.15)
    gfx.draw(gfx.disc, x, y, radius * 2.6, color=NIGHT, alpha=0.62)
    gfx.ren.sprites(gfx.disc, x + np.cos(angle) * radius, y + np.sin(angle) * radius, size, size, color=np.where(lit[:, None], GOLD, WHITE),
                    alpha=np.where(lit, 1.0, 0.5))


def stay(spots, field, dt):
    """Fill the spot that is covered most, empty the others. Returns a spot once it is full."""
    best, most = None, 0.0
    for spot in spots:
        area = spot.cover(field)
        if area < ENOUGH:
            spot.ready = True
        elif spot.ready and area * (1 + spot.fill) > most:
            best, most = spot, area * (1 + spot.fill)
    for spot in spots:
        spot.fill = min(1.0, spot.fill + dt / spot.hold) if spot is best else max(0.0, spot.fill - 2.5 * dt)
    if best is None or best.fill < 1:
        return None
    best.fill, best.ready = 0.0, best.again
    return best


def card(gfx, spot, color, title, *, size=38):
    """A big plate to stand on or to touch."""
    grow = 1 + 0.05 * math.sin(spot.fill * TAU / 4)
    gfx.plate(spot.x, spot.y, spot.w * grow, spot.h * grow, color, 1.0, 44)
    gfx.text(title, spot.x, spot.y + spot.h / 2 - 40, size, fit=spot.w - 34)


def in_front(spot, room):
    """Whether somebody stands in front of the wall there. A body covers more than a corner."""
    return room.view_mode != "floor" and room.field.covers(spot.x, spot.y - 200, 44) > 0.35


class WayOut:
    """The small house in the corner. During a round it asks first, so that nobody ends a game by accident."""

    PATIENCE, REST = 8.0, 8.0

    def __init__(self, gfx):
        self.gfx = gfx
        self.house = Spot(62, H - 62, 112, 112, 1.8)
        self._kept = self._look = None
        self._waited = 0.0
        self.keep, self.leave = Spot(W / 2 - 195, H / 2 + 40, 330, 270, 1.1), Spot(W / 2 + 195, H / 2 + 40, 330, 270, 1.4)
        self.reset()

    def reset(self):
        self.asking, self.age, self.rest = False, 0.0, 0.0
        self.house.fill, self.house.ready = 0.0, False

    def update(self, dt, room, free):
        """Returns True when people want to leave. ``free``: no round is running, so there is no need to ask."""
        self.age += dt
        self._waited += dt
        if not room.news:
            return False  # nobody can have moved
        dt, self._waited = min(0.1, self._waited), 0.0
        if self.asking:
            # Who stays on "Keep playing" decides for everybody.
            kept = self.keep.cover(room.field) >= ENOUGH
            chosen = stay([self.keep] if kept else [self.keep, self.leave], room.field, dt)
            if chosen is self.leave:
                self.reset()
                return True
            if chosen is self.keep or self.age > self.PATIENCE:
                self.reset()
                self.rest = self.REST
            return False
        self.rest = max(0.0, self.rest - dt)
        self.house.y = 268 if room.view_mode == "mirror" else H - 62
        # Somebody who stands in front of a wall covers more than the corner.
        passing = in_front(self.house, room)
        if self.rest > 0 or passing:
            self.house.fill = max(0.0, self.house.fill - 2.5 * dt)
            return False
        if stay([self.house], room.field, dt) is None:
            return False
        if free:
            self.reset()
            return True
        self.asking, self.age = True, 0.0
        for spot in (self.keep, self.leave):
            spot.fill, spot.ready = 0.0, False
        return False

    def draw(self):
        gfx, house = self.gfx, self.house
        if self.asking:
            self._question()
            return
        fill = house.fill
        if fill <= 0.02:
            # It is there all the time, so it is drawn as cheaply as possible.
            look = house.y, self.rest > 0
            if look != self._look:
                self._look, self._kept = look, gfx.ren.keep(self._badge)
            else:
                gfx.ren.repeat(self._kept)
            return
        if fill > 0.05:
            width = 90 + gfx.width("All games", 36)
            gfx.plate(house.x + 20 + width / 2, house.y, width, 66, NIGHT, 0.92 * clamp(fill * 5), 33)
            gfx.text("All games", house.x + 74, house.y, 36, GOLD, align=0, alpha=clamp(fill * 5))
        gfx.plate(house.x, house.y, 78, 78, NIGHT, 0.86, 39)
        house.ring(gfx, 48)
        gfx.draw(gfx.house, house.x, house.y, 50 + 10 * fill)

    def _badge(self):
        gfx, house, rests = self.gfx, self.house, self.rest > 0
        gfx.plate(house.x, house.y, 78, 78, NIGHT, 0.62 if rests else 0.86, 39)
        gfx.draw(gfx.house, house.x, house.y, 50, alpha=0.5 if rests else 1.0)

    def _question(self):
        gfx, grow = self.gfx, float(bounce(self.age, 0.4))
        gfx.rect(0, 0, W, H, (10, 6, 30), 0.55)
        gfx.plate(W / 2, H / 2, 860 * grow, 470 * grow, NIGHT, 0.96, 60)
        if self.age < 0.2:
            return
        gfx.text("Stop playing?", W / 2, H / 2 - 168, 64, GOLD)
        for spot, color, sign, title in ((self.keep, (38, 134, 74), gfx.play, "Keep playing"), (self.leave, (196, 84, 40), gfx.house, "All games")):
            card(gfx, spot, color, title)
            gfx.draw(sign, spot.x, spot.y - 26, 120)
            spot.ring(gfx, 84, y=spot.y - 26)
            if spot.fill > 0.02:
                gfx.draw(sign, spot.x, spot.y - 26, 104)
        left = clamp(1 - self.age / self.PATIENCE)
        gfx.rect(W / 2 - 330, H / 2 + 204, 660 * left, 8, GREEN, 0.9)


class Callout:
    """Calls the next one in the line, in the corner across from the house. Nobody has to hold a phone for it."""

    AGAIN = 9.0             # seconds until it chimes once more

    def __init__(self, gfx, sound):
        self.gfx, self.sound = gfx, sound
        self.faces = gfx.sheet("animals")
        self.spot = Spot(W - 72, H - 72, 132, 132, 1.0)
        self.shown, self.age, self.touch, self.surface = None, 0.0, True, "wall"

    def update(self, dt, room, called, touch):
        """``called`` is (animal, whether it has answered) or None. Returns True when it answers on the picture."""
        if called != self.shown:
            self.shown, self.age, self.spot.fill, self.spot.ready = called, 0.0, 0.0, False
            if called is not None:
                self.sound.play("chime_2" if called[1] else "chime_6")
        if called is None:
            return False
        before, self.age = self.age, self.age + dt
        self.touch, self.surface = touch, room.view_mode
        if called[1]:
            return False
        if int(before / self.AGAIN) != int(self.age / self.AGAIN):
            self.sound.play("chime_6")
        return touch and not in_front(self.spot, room) and stay([self.spot], room.field, dt) is self.spot

    def draw(self):
        if self.shown is None:
            return
        gfx, spot, (number, answered) = self.gfx, self.spot, self.shown
        if answered:
            title, how = f"{animal(number)} plays next", ""
        else:
            title = f"{animal(number)}, you are next!"
            how = ("Stand here!" if self.surface == "floor" else "Touch here!") if self.touch else "Look at your phone!"
        grow = float(bounce(self.age, 0.5))
        fade = clamp(6 - self.age) if answered else 1.0  # then the face alone is enough
        if fade > 0:
            width = max(gfx.width(title, 38), gfx.width(how, 28) if how else 0) + 150
            gfx.plate(W - 24 - width / 2, spot.y, width, 104 if how else 74, NIGHT, 0.93 * fade, 40)
            gfx.text(title, W - width + 6, spot.y - (18 if how else 0), 38, GOLD, align=0, alpha=fade)
            if how:
                gfx.text(how, W - width + 6, spot.y + 26, 28, edge=None, align=0, alpha=fade)
        beat = 1 if answered else 1 + 0.06 * math.sin(self.age * 6)
        gfx.draw(gfx.disc, spot.x, spot.y, 118 * grow * beat, color=GREEN if answered else GOLD)
        self.faces.draw(number % len(ANIMALS), spot.x, spot.y, 104 * grow * beat)
        spot.ring(gfx, 62)
