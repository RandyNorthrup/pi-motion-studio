"""What every scene is built on: the room, particles, the score display and rounds."""

from dataclasses import dataclass, field as attribute
import math

import numpy as np

from .engine.field import Field
from .gfx import BLUE, GOLD, GREEN, INK, RED, WHITE
from .vision import SCREEN_H as H, SCREEN_W as W

TAU = math.tau
RAINBOW = np.array([(255, 92, 108), (255, 158, 66), (255, 214, 72), (110, 214, 110), (72, 196, 240), (120, 132, 255),
                    (222, 116, 240)], np.float32)
# Cells of the "ui" sheet.
TROPHY, STAR, CROWN, HEART, CLOCK, HAND, FEET, POPPER, MEDAL = range(9)


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def ease(value):
    """Smooth 0..1, for a number or an array."""
    value = np.minimum(np.maximum(value, 0.0), 1.0) if isinstance(value, np.ndarray) else clamp(value)
    return value * value * (3 - 2 * value)


def bounce(age, length=0.45):
    """Pop-in scale that overshoots once and settles at 1."""
    if isinstance(age, np.ndarray):
        t = np.minimum(np.maximum(age / length, 0), 1)
        return 1 - np.cos(t * 7.5) * (1 - t) ** 2
    t = clamp(age / length)
    return 1 - math.cos(t * 7.5) * (1 - t) ** 2


@dataclass
class Room:
    """What the scene may know about the people in front of it."""

    field: Field = attribute(default_factory=Field)
    blobs: list = attribute(default_factory=list)
    view_mode: str = "wall"
    players: int = 1
    mirror: object = None
    mirror_alpha: float = 0.38
    present: float = 0.0  # seconds since somebody arrived, 0 when empty
    absent: float = 0.0   # seconds since the last person left
    problem: str = ""     # why tracking cannot work, for the operator
    news: bool = True     # whether the field changed since the last frame. The camera is slower than the display
    touch: bool = True    # whether games are chosen on the picture itself
    code: bool = False    # whether the menu shows how to join with a phone
    invited: int | None = None  # the animal of the phone that has its turn and should choose a game

    def advance(self, dt):
        if self.field.coverage > 0.0015:
            self.present += dt
            self.absent = 0.0
        else:
            self.absent += dt
            if self.absent > 1.5:
                self.present = 0.0


class Particles:
    """A fixed pool of particles that move and draw as arrays."""

    def __init__(self, capacity=700):
        self.data = np.zeros((11, capacity), np.float32)
        self.x, self.y, self.vx, self.vy, self.life, self.span, self.size, self.gravity, self.drag, self.spin, self.turn = self.data
        self.color = np.zeros((capacity, 3), np.float32)
        self.cell = np.zeros(capacity, np.intp)
        self._next = 0
        self.alive = 0

    def add(self, x, y, vx, vy, color, *, life=0.7, size=20.0, gravity=0.0, drag=1.5, spin=0.0, cell=0):
        n = len(np.atleast_1d(x))
        at = (self._next + np.arange(n)) % len(self.x)
        self._next = (self._next + n) % len(self.x)
        for row, value in ((self.x, x), (self.y, y), (self.vx, vx), (self.vy, vy), (self.life, life), (self.span, life),
                           (self.size, size), (self.gravity, gravity), (self.drag, drag), (self.spin, spin)):
            row[at] = value
        self.turn[at] = np.random.uniform(0, TAU, n)
        self.color[at], self.cell[at] = color, cell
        self.alive = max(self.alive, float(np.max(life)))

    def update(self, dt):
        if self.alive <= 0:
            return
        self.life -= dt
        self.alive = float(self.life.max())
        keep = np.maximum(0, 1 - self.drag * dt)
        self.vx *= keep
        self.vy *= keep
        self.vy += self.gravity * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.turn += self.spin * dt

    def live(self):
        return np.flatnonzero(self.life > 0) if self.alive > 0 else np.empty(0, np.intp)


class Effects:
    """Sparks, confetti, stars, rings and floating text, on top of any scene."""

    def __init__(self, gfx, pull=1.0):
        """``pull`` is how much things fall towards the lower edge: not at all when the camera looks straight down."""
        self.gfx, self.rng, self.pull = gfx, np.random.default_rng(), pull
        self.sparks, self.paper, self.stars = Particles(700), Particles(400), Particles(120)
        self.rings, self.words = [], []
        self.ui = gfx.sheet("ui")

    def _spray(self, count, speed):
        angle, power = self.rng.uniform(0, TAU, count), speed * self.rng.uniform(0.25, 1.0, count)
        return np.cos(angle) * power, np.sin(angle) * power

    def burst(self, x, y, color=GOLD, count=18, speed=420.0, size=34.0, gravity=300.0, life=0.7):
        vx, vy = self._spray(count, speed)
        self.sparks.add(np.full(count, x), y, vx, vy, color, life=life * self.rng.uniform(0.6, 1.1, count),
                        size=size * self.rng.uniform(0.5, 1.2, count), gravity=gravity * self.pull, drag=2.6)

    def confetti(self, x, y, count=26, speed=620.0, colors=RAINBOW):
        vx, vy = self._spray(count, speed)
        self.paper.add(np.full(count, x), y, vx, vy - speed * 0.35 * self.pull, colors[self.rng.integers(len(colors), size=count)],
                       life=self.rng.uniform(1.0, 1.9, count), size=self.rng.uniform(9, 17, count), gravity=560.0 * self.pull, drag=1.9,
                       spin=self.rng.uniform(-9, 9, count))

    def star(self, x, y, count=6, speed=420.0, size=44.0):
        vx, vy = self._spray(count, speed)
        self.stars.add(np.full(count, x), y, vx, vy - 120 * self.pull, WHITE, life=self.rng.uniform(0.7, 1.1, count),
                       size=size * self.rng.uniform(0.6, 1.1, count), gravity=500.0 * self.pull, spin=self.rng.uniform(-5, 5, count), cell=STAR)

    def ring(self, x, y, color=WHITE, size=220.0, life=0.5):
        self.rings.append([x, y, color, size, life, life])
        del self.rings[:-24]

    def word(self, text, x, y, color=WHITE, size=48, life=0.95):
        self.words.append([text, clamp(x, 90, W - 90), clamp(y, 90, H - 40), color, size, life, life])
        del self.words[:-10]

    def update(self, dt):
        for pool in (self.sparks, self.paper, self.stars):
            pool.update(dt)
        for item in self.rings:
            item[4] -= dt
        for item in self.words:
            item[5] -= dt
            item[2] -= 62 * dt
        self.rings = [r for r in self.rings if r[4] > 0]
        self.words = [w for w in self.words if w[5] > 0]

    def draw(self):
        ren = self.gfx.ren
        for x, y, color, size, life, span in self.rings:
            t = life / span
            self.gfx.draw(self.gfx.ring, x, y, size * (1 - t * t * 0.85), color=color, alpha=t)
        p = self.paper
        at = p.live()
        if len(at):
            # Paper tumbles: its apparent height follows a second rotation.
            ren.sprites(self.gfx.white, p.x[at], p.y[at], p.size[at], p.size[at] * (0.25 + 0.75 * np.abs(np.cos(p.turn[at] * 2.3))), p.turn[at],
                        color=p.color[at], alpha=np.minimum(1, p.life[at] * 3))
        p = self.stars
        at = p.live()
        if len(at):
            self.ui.draw(p.cell[at], p.x[at], p.y[at], p.size[at], angle=np.sin(p.turn[at]) * 0.6, alpha=np.minimum(1, p.life[at] * 3))
        p = self.sparks
        at = p.live()
        if len(at):
            t = p.life[at] / p.span[at]
            ren.points(self.gfx.spark, p.x[at], p.y[at], p.size[at] * (0.35 + 0.65 * t), color=p.color[at], alpha=t)
        for text, x, y, color, size, life, span in self.words:
            self.gfx.text(text, x, y, size, color, alpha=min(1, life * 4), scale=float(bounce(span - life, 0.35)))


class Scene:
    """A world to play in, without score or end. Subclasses fill in build, update and draw."""

    id = name = hint = ""
    category = "nature"  # nature | world | games | music | pets
    # Where the picture is seen from. All art of a scene has to share this view, or the illusion breaks:
    # "above" looks straight down and suits a floor, "front" stands upright and suits a wall, "any" has no up or down.
    camera = ""
    accent = (90, 200, 240)
    description = ""
    music = "calm"

    def __init__(self, gfx, sound):
        self.gfx, self.ren, self.sound = gfx, gfx.ren, sound
        self.rng = np.random.default_rng()
        self.fx = Effects(gfx, 0.0 if self.camera == "above" else 1.0)
        self.age = 0.0
        self.score = self.best = 0
        self.build()

    def build(self):
        """Load the art and set up the state."""

    def update(self, dt, room):
        """Move everything by dt seconds."""

    def draw(self, room):
        """Draw the frame below the shared effects."""

    def clear(self):
        """Wipe whatever the players left behind."""

    # Called by the main loop.
    def advance(self, dt, room):
        self.age += dt
        self.update(dt, room)
        self.fx.update(dt)

    def render(self, room, *, hud=True):
        self.draw(room)
        self.fx.draw()
        if hud:
            self.overlay(room)

    def overlay(self, room):
        left = 5.0 - self.age
        if left > 0 and self.hint:
            self.title_card(min(1.0, left * 2, self.age * 4))

    def title_card(self, alpha):
        self.gfx.plate(W / 2, H - 92, max(620, self.gfx.width(self.hint, 30) + 90), 116, self.dark(), 0.86 * alpha, 40)
        self.gfx.text(self.name, W / 2, H - 116, 46, self.accent, alpha=alpha)
        self.gfx.text(self.hint, W / 2, H - 70, 30, alpha=alpha, edge=None)

    def dark(self):
        """A deep plate color that suits the scene."""
        return tuple(int(c * 0.16 + i * 0.75) for c, i in zip(self.accent, INK, strict=True))

    @classmethod
    def suits(cls, surface):
        """Whether the scene looks right there. Things that stand upright look fallen over on a floor."""
        return surface != "floor" or cls.camera != "front"

    # Helpers for scenes.
    def background(self, tex, room):
        self.ren.backdrop(tex)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)

    def random(self, low, high, size=None):
        return self.rng.uniform(low, high, size)


class Game(Scene):
    """A round with a clock: wait for players, count down, play, show the result, repeat."""

    category = "games"
    music = "play"
    seconds = 75
    versus = False      # can be played by two teams, one on each half of the screen
    computer = False    # the computer takes the place of a missing second team
    medals = (20, 45, 80)  # points for one, two and three stars
    noun = "points"

    def __init__(self, gfx, sound):
        self.phase, self.phase_age, self.clock = "wait", 0.0, float(self.seconds)
        self.teams = False
        self.points = [0, 0]
        self.streak, self._streak_left = 0, 0.0
        self._kept_hud = None
        self._shown = [0.0, 0.0]
        self._bump = [0.0, 0.0]
        super().__init__(gfx, sound)

    # Subclasses fill these in.
    def start(self, room):
        """Reset for a new round."""

    def play(self, dt, room):
        """Advance the running round."""

    def ambient(self, dt, room):
        """Keep the scene alive between rounds."""

    def award(self, points, x=None, y=None, *, team=0, color=GOLD, text=None):
        if self.phase == "play":  # a ball may still roll when the time is up
            self.points[team] = max(0, self.points[team] + points)
            self._bump[team] = 1.0
        if points > 0:
            self.streak, self._streak_left = self.streak + 1, 1.6
        else:
            self.streak = 0
        if x is not None:
            self.fx.word(text or f"{points:+d}", x, y, color if points > 0 else RED, 52 if points > 0 else 44)

    def finish(self):
        if self.phase == "play":
            self._enter("over")
            self.best = max(self.best, *self.points)
            self.sound.play("win")

    def _enter(self, phase):
        self.phase, self.phase_age, self._kept_hud = phase, 0.0, None

    @property
    def playing(self):
        return self.phase == "play"

    def side(self, x):
        """Team that owns a place on the screen."""
        return int(x > W / 2) if self.teams else 0

    def update(self, dt, room):
        before, self.phase_age = self.phase_age, self.phase_age + dt
        for i in (0, 1):
            self._shown[i] += (self.points[i] - self._shown[i]) * min(1, 12 * dt)
            self._bump[i] = max(0.0, self._bump[i] - 4 * dt)
        self._streak_left -= dt
        if self._streak_left < 0:
            self.streak = 0
        if self.phase == "wait":
            self.ambient(dt, room)
            if self.phase_age > 1.2 and room.present > 0.5:
                self._enter("count")
        elif self.phase == "count":
            self.ambient(dt, room)
            if int(before / 0.8) != int(self.phase_age / 0.8) or before == 0:
                self.sound.play("tick")
            if self.phase_age > 2.4:
                self.points, self.clock, self.streak = [0, 0], float(self.seconds), 0
                self.teams = self.versus and room.players == 2
                self.start(room)
                self._enter("play")
                self.sound.play("go")
        elif self.phase == "play":
            if room.absent < 10:
                last = self.clock
                self.clock -= dt
                if self.clock < 5 and int(last) != int(self.clock):
                    self.sound.play("tick")
            elif room.absent > 25:
                self._enter("wait")
            self.play(dt, room)
            if self.clock <= 0:
                self.finish()
        else:
            self.ambient(dt, room)
            if self.stars() and int(before * 5) != int(self.phase_age * 5) and self.phase_age < 2.5:
                self.fx.confetti(self.random(120, W - 120), self.random(60, 220), 14)
            if self.phase_age > 9:
                self._enter("wait")
        self.score = self.points[0]

    def stars(self):
        return sum(max(self.points) >= goal for goal in self.medals)

    # -- display ------------------------------------------------------------------------
    def overlay(self, room):
        if self.phase == "wait":
            self._title(room)
        elif self.phase == "count":
            step = self.phase_age / 0.8
            self.gfx.text(("3", "2", "1")[min(2, int(step))], W / 2, H / 2, 220, GOLD, scale=float(bounce(step % 1 * 0.8, 0.4)))
        elif self.phase == "play":
            # Lettering takes time to lay out, and half the frame rate is plenty for it.
            if self._kept_hud is None:
                self._kept_hud = self.ren.keep(self.hud)
            else:
                self.ren.repeat(self._kept_hud)
                self._kept_hud = None
            if self.phase_age < 0.8:
                self.gfx.text("GO!", W / 2, H / 2, 220, GREEN, scale=float(bounce(self.phase_age, 0.4)), alpha=min(1, (0.8 - self.phase_age) * 4))
        else:
            self._result()

    def _title(self, room):
        size = float(bounce(self.phase_age, 0.5))
        gfx = self.gfx
        gfx.plate(W / 2, H / 2, 860, 250, self.dark(), 0.9, 56)
        gfx.text(self.name, W / 2, H / 2 - 62, 92, self.accent, scale=size, fit=800)
        gfx.text(self.hint, W / 2, H / 2 + 14, 36, edge=None, fit=790)
        nod = math.sin(self.age * 5) * 8
        self.fx.ui.draw(FEET if room.view_mode == "floor" else HAND, W / 2 - 150, H / 2 + 76 + nod, 74)
        gfx.text("Step in to play!" if room.view_mode == "floor" else "Wave to play!", W / 2 - 100, H / 2 + 78, 36, GOLD, align=0)

    def hud(self):
        """The display during a round, made of quads only: images, plates and lettering."""
        gfx, ui = self.gfx, self.fx.ui
        left = max(0, math.ceil(self.clock))
        hurry = left <= 10
        beat = 1 + (0.12 * (1 - self.clock % 1) if hurry else 0)
        gfx.plate(W / 2, 44, 168, 60, RED if hurry else self.dark(), 0.88, 30)
        ui.draw(CLOCK, W / 2 - 62, 42, 66 * beat, angle=math.sin(self.age * 12) * 0.12 if hurry else 0.0)
        gfx.text(f"{left // 60}:{left % 60:02d}", W / 2 + 22, 44, 40, scale=beat)
        if self.teams:
            for team, (x, color) in enumerate(((150, RED), (W - 150, BLUE))):
                gfx.plate(x, 48, 220, 68, color, 0.95, 34)
                gfx.text(round(self._shown[team]), x, 48, 56, scale=1 + 0.35 * self._bump[team])
        else:
            text = str(round(self._shown[0]))
            width = 116 + gfx.width(text, 52)
            gfx.plate(26 + width / 2, 46, width, 64, self.dark(), 0.88, 32)
            ui.draw(STAR, 66, 44, 72 * (1 + 0.3 * self._bump[0]), angle=self._bump[0] * 0.5)
            gfx.text(text, 106, 46, 52, GOLD, align=0, scale=1 + 0.18 * self._bump[0])
        if self.streak >= 5:
            gfx.text(f"{self.streak} in a row!", W / 2, 104, 36, GOLD, scale=1 + 0.05 * math.sin(self.age * 14))

    def headline(self):
        if self.teams:
            red, blue = self.points
            return ("It's a tie!", GOLD) if red == blue else ("Red team wins!", RED) if red > blue else ("Blue team wins!", BLUE)
        return ("Good try!", "Well done!", "Fantastic!", "Superstars!")[self.stars()], GOLD

    def _result(self):
        gfx, ui, age = self.gfx, self.fx.ui, self.phase_age
        gfx.rect(0, 0, W, H, (14, 8, 40), 0.45 * clamp(age * 3))
        grow = float(bounce(age, 0.5))
        gfx.plate(W / 2, H / 2 + 24, 780 * grow, 430 * grow, self.dark(), 0.95, 60)
        if age < 0.35:
            return
        text, color = self.headline()
        gfx.text(text, W / 2, H / 2 - 62, 84, color, fit=700)
        if self.teams:
            ui.draw(TROPHY, W / 2, H / 2 - 190, 210 * float(bounce(age - 0.35)))
            for x, points, tint in ((W / 2 - 170, self.points[0], RED), (W / 2 + 170, self.points[1], BLUE)):
                gfx.plate(x, H / 2 + 74, 250, 130, tint, 1.0, 40)
                gfx.text(points, x, H / 2 + 74, 104)
        else:
            for i in range(3):
                since = age - 0.45 - 0.4 * i
                x, y = W / 2 + (i - 1) * 170, H / 2 - 178 - (24 if i == 1 else 0)
                won = i < self.stars() and since > 0
                ui.draw(STAR, x, y, 170 * (float(bounce(since)) if won else 0.8), color=WHITE if won else (70, 60, 110), angle=(i - 1) * 0.16)
            gfx.text(round(self._shown[0]), W / 2, H / 2 + 52, 124, WHITE)
            best = "New record!" if self.points[0] >= self.best > 0 else f"Best: {self.best}"
            gfx.text(f"{self.noun}    {best}", W / 2, H / 2 + 136, 36, (214, 206, 240), edge=None)
        gfx.text(f"Next round in {max(1, math.ceil(9 - age))}", W / 2, H / 2 + 204, 30, GOLD, edge=None)


class Flock:
    """Moving creatures as arrays, with the steering rules several scenes share."""

    def __init__(self, count, rng, *, speed=90.0, margin=60.0):
        self.x, self.y = rng.uniform(80, W - 80, count).astype(np.float32), rng.uniform(80, H - 80, count).astype(np.float32)
        self.heading = rng.uniform(-math.pi, math.pi, count).astype(np.float32)
        self.vx, self.vy = np.cos(self.heading) * speed, np.sin(self.heading) * speed
        self.phase = rng.uniform(0, TAU, count).astype(np.float32)
        self.speed, self.margin, self.rng = speed, margin, rng
        self.count = count

    def spread(self, distance):
        """Unit-scale push away from close neighbors, plus the pair distances."""
        dx, dy = self.x[:, None] - self.x, self.y[:, None] - self.y
        d = np.hypot(dx, dy) + np.eye(self.count, dtype=np.float32) * 1e6
        weight = np.maximum(0, 1 - d / distance) / np.maximum(d, 1)
        return (dx * weight).sum(1), (dy * weight).sum(1), d

    def steer(self, dt, ax, ay, *, top=None, low=None, turn=9.0, edge=700.0, drag=0.0):
        """Accelerate, stay on screen, keep speeds within limits, and turn the body smoothly."""
        m = self.margin
        ax = ax + edge / m * (np.minimum(np.maximum(self.x, m), W - m) - self.x)
        ay = ay + edge / m * (np.minimum(np.maximum(self.y, m), H - m) - self.y)
        keep = max(0.0, 1 - drag * dt)
        self.vx = self.vx * keep + ax * dt
        self.vy = self.vy * keep + ay * dt
        pace = np.hypot(self.vx, self.vy) + 1e-3
        limited = np.minimum(np.maximum(pace, self.speed * 0.5 if low is None else low), self.speed if top is None else top)
        self.vx *= limited / pace
        self.vy *= limited / pace
        self.x += self.vx * dt
        self.y += self.vy * dt
        want = np.arctan2(self.vy, self.vx)
        delta = (want - self.heading + math.pi) % TAU - math.pi
        self.heading += delta * np.where(limited > 6, min(1.0, turn * dt), 0)
        return limited


__all__ = ["BLUE", "FEET", "GOLD", "GREEN", "Game", "Effects", "Flock", "HAND", "HEART", "H", "INK", "MEDAL", "POPPER", "Particles",
           "RAINBOW", "RED", "Room", "STAR", "Scene", "TAU", "TROPHY", "W", "WHITE", "CROWN", "CLOCK", "bounce", "clamp", "ease"]
