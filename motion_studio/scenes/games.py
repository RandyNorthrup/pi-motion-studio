"""Rounds for the whole room: balloons, sheep, sweets, lava, a picnic, moles and fruit."""

import math

import numpy as np

from ..engine.render import Texture
from ..stage import GOLD, GREEN, RAINBOW, RED, TAU, WHITE, Flock, Game, H, W, bounce, clamp, ease


class BalloonParty(Game):
    id, name = "balloon_party", "Balloon Party"
    camera = "front"
    hint = "Pop as many balloons as you can"
    description = "Balloons drift up through the clouds. Pop them, catch the golden stars, keep your streak alive."
    accent = (255, 132, 170)
    versus = True
    medals = (60, 120, 200)
    COUNT = 26

    def build(self):
        self.bg, self.toys = self.gfx.backdrop("party"), self.gfx.sheet("party")
        n = self.COUNT
        self.x, self.y, self.vx, self.vy, self.size, self.sway = np.zeros((6, n))
        self.kind, self.color = np.zeros(n, int), np.zeros((n, 3))
        for i in range(n):
            self._launch(i, self.random(-100, H + 200))
        self.gifts = []

    def _launch(self, i, y=None):
        rng = self.rng
        self.x[i], self.y[i] = rng.uniform(70, W - 70), H + rng.uniform(80, 420) if y is None else y
        self.kind[i] = 2 if rng.random() < 0.09 else 1 if rng.random() < 0.25 else 0
        self.size[i] = rng.uniform(112, 168)
        self.vx[i], self.vy[i] = 0, -rng.uniform(70, 130)
        self.sway[i] = rng.uniform(0, TAU)
        self.color[i] = GOLD if self.kind[i] == 2 else RAINBOW[rng.integers(len(RAINBOW))]

    def _fly(self, dt, room, faster=1.0):
        f = room.field
        near = f.near(self.x, self.y)
        px, py = f.push(self.x, self.y)
        self.vx += (px * near * 1500 + np.sin(self.age * 1.1 + self.sway) * 26 - self.vx * 1.4) * dt
        self.vy += (py * near * 900 + (-105 * faster * (150 / self.size) - self.vy) * 1.4) * dt
        self.x = np.clip(self.x + self.vx * dt, 40, W - 40)
        self.y += self.vy * dt
        for i in np.flatnonzero(self.y < -130):
            self._launch(i)

    def ambient(self, dt, room):
        self._fly(dt, room)

    def play(self, dt, room):
        self._fly(dt, room, 1 + 0.9 * (1 - self.clock / self.seconds))
        hit = (room.field.hit(self.x, self.y - 6, self.size * 0.36) > 0.5) & (self.y > 40)
        for i in np.flatnonzero(hit)[:4]:
            star = self.kind[i] == 2
            x, y, color = self.x[i], self.y[i], tuple(self.color[i])
            self.award(5 if star else 2 if self.streak >= 10 else 1, x, y - 30, team=self.side(x), color=color)
            self.fx.confetti(x, y, 16, colors=np.array([color, (255, 255, 255), color]))
            self.fx.ring(x, y, color, self.size[i] * 1.7, 0.35)
            if star:
                self.fx.star(x, y, 9)
                self.sound.play_chime(7)
            self.sound.play("pop")
            self._launch(i)

    def draw(self, room):
        self.background(self.bg, room)
        order = np.argsort(self.size)
        x, y, size = self.x[order], self.y[order], self.size[order]
        lean = np.sin(self.age * 1.1 + self.sway[order]) * 0.10 + self.vx[order] * 0.0012
        knots = np.arange(7) / 6
        drop = size[:, None] * (0.49 + 0.62 * knots)
        px = x[:, None] - np.sin(lean)[:, None] * drop + np.sin(self.age * 2.2 + self.sway[order][:, None] - knots * 3) * 9 * knots
        py = y[:, None] + np.cos(lean)[:, None] * drop
        dx, dy = np.diff(px).ravel(), np.diff(py).ravel()  # a string of six short pieces bends in the wind
        self.ren.sprites(self.gfx.white, (px[:, 1:] + px[:, :-1]).ravel() / 2, (py[:, 1:] + py[:, :-1]).ravel() / 2, np.hypot(dx, dy) + 1, 2.4,
                         np.arctan2(dy, dx), alpha=0.8)
        self.toys.draw(self.kind[order], x, y, size, angle=lean, color=np.minimum(self.color[order] * 1.06, 255))


class SheepRoundup(Game):
    id, name = "sheep_roundup", "Sheep Roundup"
    camera = "above"
    hint = "Drive the sheep into the pen on the right"
    description = "You are the sheepdog. Work together to steer the whole woolly flock through the gate."
    accent = (150, 224, 110)
    music = "world"
    seconds = 100
    medals = (15, 30, 50)
    noun = "sheep"
    WALL, GATE = 1010.0, (270.0, 438.0)

    def build(self):
        self.bg, self.animals = self.gfx.backdrop("pasture"), self.gfx.sheet("farm")
        self._flock(10)

    def _flock(self, count):
        s = self.sheep = Flock(count, self.rng, speed=60, margin=60)
        s.x = self.rng.uniform(80, self.WALL * 0.7, count).astype(np.float32)
        self.dark_wool = self.rng.random(count) < 0.15
        self.inside, self.panic = np.zeros(count, bool), np.zeros(count)
        self.cleared = 0.0

    def start(self, room):
        self.level = 0
        self._flock(10)

    def _walk(self, dt, room):
        f, s = room.field, self.sheep
        near = np.maximum(f.near(s.x, s.y), f.near(s.x + 40, s.y) * 0.7)
        px, py = f.push(s.x, s.y)
        self.panic = np.maximum(near > 0.16, self.panic - 0.8 * dt)
        sx, sy, d = s.spread(78)
        loose = ~self.inside
        close = (d < 260) & loose[:, None] & loose
        n = np.maximum(close.sum(1), 1)
        cx, cy = (close * s.x).sum(1) / n - s.x, (close * s.y).sum(1) / n - s.y
        mates = close.any(1) & loose
        graze = np.sin(self.age * 0.4 + s.phase * 4)
        ax = px * 8800 * loose + sx * 560 + mates * cx * 0.8 + np.cos(s.heading) * graze * 40
        ay = py * 8800 * loose + sy * 560 + mates * cy * 0.8 + np.sin(s.heading) * graze * 40
        # The gateway gently draws in a sheep that stands right before it.
        door = (np.abs(s.y - H / 2) < 150) & (s.x > self.WALL - 170) & loose
        ax += door * 260 * self.panic
        ay += door * (H / 2 - s.y) * 3
        ax += self.inside * ((self.WALL + 130) - s.x) * 1.2
        ay += self.inside * np.sin(self.age * 0.3 + s.phase * 6) * 60
        before = s.x.copy()
        pace = s.steer(dt, ax, ay, top=np.where(self.panic > 0, 270, 26), low=0, turn=7, drag=1.4, edge=2600)
        blocked = ~((s.y > self.GATE[0]) & (s.y < self.GATE[1]))
        out = loose & (s.x > self.WALL - 34) & blocked
        s.x[out], s.vx[out] = self.WALL - 34, -40
        s.x[self.inside] = np.maximum(s.x[self.inside], self.WALL + 44)
        s.phase += dt * (0.4 + pace * 0.05)
        entered = loose & (before <= self.WALL + 30) & (s.x > self.WALL + 30)
        self.inside |= s.x > self.WALL + 30
        return np.flatnonzero(entered)

    def ambient(self, dt, room):
        self._walk(dt, room)

    def play(self, dt, room):
        for i in self._walk(dt, room):
            self.award(3 if self.dark_wool[i] else 1, self.WALL - 40, self.sheep.y[i] - 40)
            self.sound.play("sheep")
            self.fx.star(self.sheep.x[i], self.sheep.y[i], 4)
        if self.inside.all():
            if not self.cleared:
                self.fx.word("All in!", W / 2, H / 2, GOLD, 110, 1.8)
                self.fx.confetti(self.WALL, H / 2, 60, 800)
                self.sound.play("win")
                self.clock = min(self.clock + 10, self.seconds)
            self.cleared += dt
            if self.cleared > 2.2:
                self.level += 1
                self._flock(min(22, 10 + 4 * self.level))

    def draw(self, room):
        self.background(self.bg, room)
        s = self.sheep
        hop = np.abs(np.sin(s.phase * 3)) * np.minimum(1, self.panic * 2) * 9
        self.ren.sprites(self.gfx.shadow, s.x + 8 + hop, s.y + 14 + hop, 124, 92, s.heading, color=(10, 44, 6), alpha=0.42)
        self.animals.draw(self.dark_wool * 4 + (s.phase * 2 % 4).astype(int), s.x, s.y, 128 + hop, angle=s.heading)  # a hop brings it closer
        if self.playing and not self.inside.any() and self.clock > self.seconds - 14:
            x = self.WALL - 60 + math.sin(self.age * 5) * 16
            self.gfx.text("Gate", x - 110, H / 2, 46, GOLD)
            self.gfx.text("»", x, H / 2 - 6, 92, GOLD)

    def hud(self):
        super().hud()
        left = int((~self.inside).sum())
        self.gfx.plate(W / 2, H - 40, 270, 52, self.dark(), 0.85, 26)
        self.gfx.text(f"{left} still outside" if left else "Well done!", W / 2, H - 40, 32)


class SweetMatch(Game):
    id, name = "sweet_match", "Sweet Match"
    camera = "above"
    hint = "Touch only the sweets shown at the top"
    description = "Look, think and grab: collect only the candy on the sign before it changes."
    accent = (255, 146, 196)
    medals = (30, 60, 100)
    NAMES = ("hearts", "bonbons", "stars", "jelly cubes", "lollipops", "gems", "donuts", "cookies", "rainbow balls")

    def build(self):
        self.bg, self.candy = self.gfx.backdrop("candy"), self.gfx.sheet("candies")
        self.x, self.y, self.vx, self.vy, self.born, self.hold = np.zeros((6, 16))
        self.kind = np.zeros(16, int)
        self.goal, self.need, self.got, self.shown = 0, 5, 0, 0.0
        for i in range(16):
            self._place(i)

    def _place(self, i, kind=None):
        rng = self.rng
        for _ in range(12):
            x, y = rng.uniform(90, W - 90), rng.uniform(210, H - 80)
            if np.min(np.hypot(self.x - x, self.y - y) + (np.arange(16) == i) * 999) > 128:
                break
        self.x[i], self.y[i], self.born[i], self.hold[i] = x, y, 0.0, 0.5
        angle = rng.uniform(0, TAU)
        self.vx[i], self.vy[i] = math.cos(angle) * 34, math.sin(angle) * 34
        self.kind[i] = rng.integers(9) if kind is None else kind

    def start(self, room):
        self._ask()

    def _ask(self):
        self.goal = int(self.rng.choice([k for k in range(9) if k != self.goal]))
        self.got, self.shown = 0, 0.0
        for i in self.rng.permutation(16)[:5]:
            if self.kind[i] != self.goal:
                self._place(i, self.goal)
        self.sound.play("whoosh")

    def _drift(self, dt):
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vx = np.where((self.x < 80) | (self.x > W - 80), np.sign(W / 2 - self.x) * np.abs(self.vx), self.vx)
        self.vy = np.where((self.y < 200) | (self.y > H - 70), np.sign(H * 0.64 - self.y) * np.abs(self.vy), self.vy)
        dx, dy = self.x[:, None] - self.x, self.y[:, None] - self.y
        d = np.hypot(dx, dy) + np.eye(16) * 1e6
        close = np.maximum(0, 126 - d) / d
        self.x += (dx * close).sum(1) * 0.2
        self.y += (dy * close).sum(1) * 0.2
        self.born += dt
        self.hold -= dt

    def ambient(self, dt, room):
        self._drift(dt)

    def play(self, dt, room):
        self._drift(dt)
        self.shown += dt
        hit = (room.field.hit(self.x, self.y, 50) > 0.5) & (self.hold < 0)
        for i in np.flatnonzero(hit)[:3]:
            x, y = self.x[i], self.y[i]
            if self.kind[i] == self.goal:
                self.award(2 if self.streak < 6 else 3, x, y - 30)
                self.fx.burst(x, y, GOLD, 16)
                self.fx.star(x, y, 4)
                self.sound.play_chime(min(7, self.got + 1))
                self.got += 1
                self._place(i, self.goal if (self.kind == self.goal).sum() < 4 and self.rng.random() < 0.8 else None)
            elif self.shown > 0.8:
                self.award(-1, x, y - 30, text="Oops!")
                self.fx.ring(x, y, RED, 180, 0.35)
                self.sound.play("bonk")
                self.hold[i] = 1.4
        if self.got >= self.need or self.shown > 14:
            self._ask()

    def draw(self, room):
        self.background(self.bg, room)
        grow = bounce(self.born, 0.45)
        shake = np.where(self.hold > 0.9, np.sin(self.age * 50) * 7, 0)
        want = self.playing & (self.kind == self.goal)
        size = 122 * grow * (1 + 0.05 * np.sin(self.age * 5 + self.x) * want)
        self.ren.sprites(self.gfx.shadow, self.x + 6, self.y + 14, size * 1.08, size * 0.95, color=(70, 20, 60), alpha=0.34)
        self.candy.draw(self.kind, self.x + shake, self.y, size, angle=np.sin(self.age * 1.2 + self.y) * 0.14)

    def hud(self):
        super().hud()
        gfx, grow = self.gfx, float(bounce(self.shown, 0.5))
        gfx.plate(W / 2, 132, 560, 92, self.dark(), 0.94, 46)
        self.candy.draw(self.goal, W / 2 - 214, 130, 112 * grow, angle=math.sin(self.age * 3) * 0.12)
        gfx.text(f"Collect the {self.NAMES[self.goal]}!", W / 2 + 30, 118, 38, GOLD, fit=390)
        for i in range(self.need):
            gfx.draw(gfx.disc, W / 2 - 40 + i * 34, 154, 20, color=GREEN if i < self.got else (96, 78, 130))


_LAVA = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform float u_time;
void main() {
  vec2 p = uv * vec2(1.9, 1.07);
  vec2 warp = texture2D(t1, p * 0.6 + vec2(u_time * 0.011, -u_time * 0.007)).rb - 0.5;
  float web = texture2D(t1, p + warp * 0.22 + vec2(u_time * 0.008, u_time * 0.012)).g;
  float heat = texture2D(t1, p * 0.8 - warp * 0.2 - vec2(u_time * 0.014, 0.0)).r;
  float pulse = 0.85 + 0.15 * sin(u_time * 2.0 + heat * 9.0);
  vec3 c = mix(vec3(0.34, 0.03, 0.04), vec3(0.90, 0.20, 0.03), heat * pulse);
  c = mix(c, vec3(1.0, 0.72, 0.16), clamp(web * 0.85 + max(0.0, heat - 0.74) * 2.2, 0.0, 1.0));
  c += web * web * vec3(0.35, 0.30, 0.18);
  gl_FragColor = vec4(c, 1.0);
}
"""


class LavaFloor(Game):
    id, name = "lava_floor", "The Floor Is Lava"
    camera = "above"
    hint = "Stand on the green stones before the lava rises"
    description = "The classic living room game. Find a safe stone in time, then the floor floods with lava."
    accent = (255, 150, 60)
    seconds = 90
    medals = (30, 60, 90)
    COLUMNS, ROWS = 8, 5

    def build(self):
        self.noise, self.shader = self.gfx.image("noise.png", repeat=True), self.ren.shader(_LAVA)
        self.lava = self.ren.target(640, 360)  # it glows and has no fine detail
        gx, gy = np.meshgrid(np.arange(self.COLUMNS), np.arange(self.ROWS))
        self.x = (gx.ravel() + 0.5) * W / self.COLUMNS + self.rng.uniform(-9, 9, 40)
        self.y = (gy.ravel() + 0.5) * H / self.ROWS + self.rng.uniform(-7, 7, 40)
        self.turn = self.rng.uniform(-0.08, 0.08, 40)
        self.safe, self.depth = np.ones(40, bool), np.zeros(40)
        self.stage, self.timer, self.wave = "calm", 2.0, 0
        self.burn = 0.0
        self.rock = self._stone()

    def _stone(self):
        """A chunky stone tile, seen from above, that takes any tint."""
        y, x = np.mgrid[-1:1:160j, -1:1:160j]
        d = (np.abs(x) ** 5 + np.abs(y) ** 5) ** 0.2
        wobble = 0.025 * np.sin(np.arctan2(y, x) * 7) + 0.015 * np.sin(np.arctan2(y, x) * 13 + 1)
        body, side = np.clip((0.87 + wobble - d) * 40, 0, 1), np.clip((0.96 + wobble - d) * 40, 0, 1)
        grain = self.rng.normal(0, 1, (20, 20)).repeat(8, 0).repeat(8, 1) * 4
        light = np.clip(214 - 30 * (x + y) + 30 * np.clip((d - 0.67) * 6, 0, 1) * np.sign(-(x + y)) + grain, 90, 255)
        out = np.zeros((160, 160, 4))
        rim = np.clip(104 - 52 * (x + y), 44, 170)  # the light comes from the upper left
        out[:, :, :3] = (light * body + rim * side * (1 - body))[:, :, None]
        out[:, :, 3] = np.maximum(body, side) * 255
        return Texture.from_array(self.ren, out.astype(np.uint8), mipmap=True)

    def start(self, room):
        self.wave = 0
        self._show()

    def _show(self):
        self.wave += 1
        count = max(5, 15 - self.wave)
        self.safe[:] = False
        self.safe[self.rng.permutation(40)[:count]] = True
        self.stage, self.timer = "show", max(2.6, 5.2 - 0.25 * self.wave)
        self.sound.play("whoosh")

    def ambient(self, dt, room):
        self.safe[:] = True
        self.stage = "calm"
        self.depth = np.maximum(0, self.depth - 1.6 * dt)

    def play(self, dt, room):
        f, before = room.field, self.timer
        self.timer -= dt
        up = self.safe | (self.stage != "lava")
        self.depth = np.clip(self.depth + np.where(up, -2.4, 2.6) * dt, 0, 1)
        if self.stage == "show":
            if int(before * 2) != int(self.timer * 2) and self.timer < 2:
                self.sound.play("tick")
            if self.timer <= 0:
                self.stage, self.timer = "lava", 3.4
                self.sound.play("bomb")
                self.wet = 0.0
        elif self.stage == "lava":
            standing = f.grid(self.COLUMNS, self.ROWS).ravel()
            if self.timer < 2.7:  # a moment of grace while the stones go down
                wrong = float((standing * ~self.safe).sum())
                right = float((standing * self.safe).sum())
                self.wet = max(self.wet, wrong / max(0.35, wrong + right))
                self.burn = clamp(self.burn + (3 if wrong > 0.35 else -2) * dt)
                if wrong > 0.35 and self.rng.random() < dt * 9:
                    i = int((standing * ~self.safe).argmax())
                    self.fx.burst(self.x[i], self.y[i], (255, 190, 70), 14, 420, 40, -200)
                    self.sound.play("sizzle")
            if self.timer <= 0:
                present = standing.sum() > 0.25
                if present and self.wet < 0.45:
                    self.award(10, W / 2, H / 2, color=GREEN, text="Safe!  +10")
                    self.fx.star(W / 2, H / 2, 10, 600)
                    self.sound.play("goal")
                elif present:
                    self.award(-3, W / 2, H / 2, text="Too hot!")
                    self.sound.play("bonk")
                self.burn = 0.0
                self._show()

    def draw(self, room):
        self.ren.draw_to(self.lava, (0, 0, 0, 255))
        self.ren.fullscreen(self.shader, self.noise, self.noise, u_time=self.age % 1000)
        self.ren.draw_to(None)
        self.ren.backdrop(self.lava)
        order = np.argsort(self.y)
        depth = self.depth[order]
        sink = ease(depth)
        blink = 0.5 + 0.5 * math.sin(self.age * 12)
        warn = self.stage == "show" and self.timer < 1.6
        gray = np.array([[176, 158, 170]]) * (1 - 0.35 * blink * warn)
        tint = np.where(self.safe[order][:, None] & (self.stage != "calm"), [[126, 236, 130]], gray)
        size = 168 * (1 - 0.24 * sink)  # it goes down, away from the eye
        seen = depth < 0.98
        if seen.any():
            self.ren.sprites(self.gfx.shadow, self.x[order][seen], self.y[order][seen] + 16, size[seen] * 1.16, size[seen] * 1.02,
                             color=(60, 0, 0), alpha=(1 - sink[seen]) * 0.6)
            self.ren.sprites(self.rock, self.x[order][seen], self.y[order][seen], size[seen], size[seen] * 0.88, self.turn[order][seen],
                             color=tint[seen] if len(tint) > 1 else tint[0], alpha=1 - sink[seen] ** 3)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        if self.burn > 0:
            self.gfx.rect(0, 0, W, H, (255, 60, 0), 0.25 * self.burn)

    def hud(self):
        super().hud()
        if self.stage == "show" and self.phase_age > 0.8:
            left = math.ceil(self.timer)
            text = f"Find a green stone!  {left}"
            self.gfx.plate(W / 2, H - 48, 560, 72, RED if left <= 2 else self.dark(), 0.92, 36)
            self.gfx.text(text, W / 2, H - 48, 46, GREEN if left > 2 else WHITE)


class PicnicPatrol(Game):
    id, name = "picnic_patrol", "Picnic Patrol"
    camera = "above"
    hint = "Chase the bugs away from the cupcake"
    description = "Hungry bugs march on the picnic from all sides. Shoo them off, and stop the giant beetle queen at the end."
    accent = (255, 120, 110)
    medals = (35, 70, 110)
    MOST = 26
    FINALE, STRENGTH = 26, 12  # when the queen comes, and how many hits she takes

    def build(self):
        self.bg, self.bugs, self.meal = self.gfx.backdrop("picnic"), self.gfx.sheet("bugs"), self.gfx.sheet("picnic")
        self.queen = None
        n = self.MOST
        self.x, self.y, self.angle, self.speed, self.step, self.away = np.zeros((6, n))
        self.away[:] = -1
        self.kind = np.zeros(n, int)
        self.wait, self.bites, self.shake = 0.0, 0, 0.0

    def start(self, room):
        self.away[:] = -1
        self.x[:] = -999
        self.wait, self.bites, self.queen = 0.5, 0, None

    def _spawn(self):
        free = np.flatnonzero(self.x < -500)
        if not len(free):
            return
        i, a = free[0], self.rng.uniform(0, TAU)
        self.x[i], self.y[i] = W / 2 + math.cos(a) * 780, H / 2 + math.sin(a) * 480
        self.kind[i] = self.rng.choice(3, p=(0.45, 0.2, 0.35))
        self.speed[i] = (66, 112, 84)[self.kind[i]] * (1 + 0.8 * (1 - self.clock / self.seconds))
        self.angle[i], self.away[i] = a + math.pi, -1

    def ambient(self, dt, room):
        self._crawl(dt)
        self.wait -= dt
        if self.wait < 0 and (self.x > -500).sum() < 7:
            self.wait = 1.2
            self._spawn()
        self.away = np.where((np.hypot(self.x - W / 2, self.y - H / 2) < 190) & (self.away < 0), 0, self.away)

    def _crawl(self, dt):
        here = self.x > -500
        run = self.away >= 0
        self.away[run] += dt
        goal = np.arctan2(H / 2 - self.y, W / 2 - self.x) + np.sin(self.age * 1.6 + np.arange(self.MOST) * 2.3) * 0.7 + np.pi * run
        self.angle += ((goal - self.angle + math.pi) % TAU - math.pi) * min(1, 5 * dt)
        pace = np.where(run, 560, self.speed)
        self.x = np.where(here, self.x + np.cos(self.angle) * pace * dt, self.x)
        self.y += np.sin(self.angle) * pace * dt
        self.step += pace * dt * 0.09
        gone = here & run & ((np.abs(self.x - W / 2) > 760) | (np.abs(self.y - H / 2) > 480))
        self.x[gone] = -999

    def _reign(self, dt, room):
        """The queen walks slowly and takes many hits. Every one throws her back a little."""
        queen = self.queen
        if queen is None:
            if self.clock < self.FINALE <= self.clock + dt:
                side = self.rng.choice((-1, 1))
                self.queen = {"x": W / 2 + side * 800, "y": H / 2 + self.random(-120, 120), "left": self.STRENGTH, "step": 0.0, "hold": 0.0, "speed": 74.0, "gone": 0.0}
                self.fx.word("The queen is coming!", W / 2, 190, GOLD, 84, 2.0)
                self.sound.play("whistle")
            return
        if queen["gone"]:
            queen["gone"] += dt
            return
        to_x, to_y = W / 2 - queen["x"], H / 2 - queen["y"]
        far = math.hypot(to_x, to_y)
        queen["hold"] -= dt
        queen["speed"] += (74 - queen["speed"]) * min(1, 5 * dt)
        queen["x"] += to_x / max(far, 1) * queen["speed"] * dt
        queen["y"] += to_y / max(far, 1) * queen["speed"] * dt
        queen["step"] += abs(queen["speed"]) * dt * 0.05
        x, y = queen["x"], queen["y"]
        if queen["hold"] < 0 and 0 < x < W and float(room.field.hit(np.array([x]), np.array([y]), 80)[0]) > 0.5:
            queen["left"] -= 1
            queen["hold"], queen["speed"] = 0.28, -330.0
            self.award(2, x, y - 90)
            self.fx.burst(x, y, GOLD, 16, 460, 34)
            self.sound.play("bonk")
            if queen["left"] <= 0:
                queen["gone"] = 1e-3
                self.award(20, x, y - 60, text="+20")
                self.fx.words[-1][4:] = [110, 1.6, 1.6]
                self.fx.confetti(x, y, 80, 900)
                self.fx.star(x, y, 12, 640)
                self.sound.play("win")
        elif far < 110:
            queen["gone"], self.shake = 1e-3, 1.0
            self.bites = min(6, self.bites + 3)
            self.award(-5, W / 2, H / 2 - 90, text="Yum!  -5")
            self.sound.play("munch")

    def _draw_queen(self):
        queen, gfx = self.queen, self.gfx
        size = 270 * max(0.0, 1 - queen["gone"] * 2.5)
        if size <= 0:
            return
        x, y = queen["x"], queen["y"]
        angle = math.atan2(H / 2 - y, W / 2 - x) + queen["gone"] * 9
        gfx.draw(gfx.shadow, x + 14, y + 22, size * 1.02, size * 0.8, angle=angle, alpha=0.45, color=(70, 10, 10))
        self.meal.draw(int(queen["step"]) % 4, x, y, size, angle=angle, color=WHITE if queen["hold"] < 0 else (255, 180, 170))
        width = 150 * queen["left"] / self.STRENGTH
        gfx.plate(x, y - size * 0.62, 166, 24, self.dark(), 0.9, 12)
        if width > 8:
            gfx.plate(x - 75 + width / 2, y - size * 0.62, width, 13, GOLD, 1.0, 6, shadow=False)

    def play(self, dt, room):
        self._crawl(dt)
        self._reign(dt, room)
        self.shake = max(0, self.shake - 2 * dt)
        self.wait -= dt
        if self.wait < 0:
            self.wait = self.random(0.35, 0.95) * (0.45 + 0.75 * self.clock / self.seconds)
            self._spawn()
        here = (self.x > -500) & (self.away < 0)
        for i in np.flatnonzero(here & (room.field.hit(self.x, self.y, 42) > 0.5))[:4]:
            self.away[i] = 0
            self.award((1, 3, 2)[self.kind[i]], self.x[i], self.y[i] - 30)
            self.fx.burst(self.x[i], self.y[i], GOLD, 10, 300, 26)
            self.sound.play("boing")
        for i in np.flatnonzero(here & (np.hypot(self.x - W / 2, self.y - H / 2) < 70)):
            self.away[i], self.shake = 0, 1.0
            self.bites = min(6, self.bites + 1)
            self.award(-2, W / 2, H / 2 - 90, text="Yum!")
            self.fx.burst(W / 2, H / 2, (255, 214, 190), 18, 340, 30)
            self.sound.play("munch")

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        gfx.draw(gfx.shadow, W / 2 + 8, H / 2 + 16, 300, 270, alpha=0.5, color=(70, 10, 10))
        gfx.draw(gfx.disc, W / 2, H / 2, 236, color=(252, 250, 246))
        gfx.draw(gfx.ring, W / 2, H / 2, 214, color=(160, 200, 236), alpha=0.7)
        left = (4, 5, 5, 6, 6, 6, 7)[self.bites]  # whole, bitten, half, crumbs
        self.meal.draw(left, W / 2 + math.sin(self.age * 40) * 9 * self.shake, H / 2, 176)
        i = np.flatnonzero(self.x > -500)
        if len(i):
            run = self.away[i] >= 0
            size = np.array([104, 92, 100])[self.kind[i]] * (1 + 0.25 * np.exp(-self.away[i] * 6) * run)
            self.ren.sprites(gfx.shadow, self.x[i] + 7, self.y[i] + 11, size, size * 0.72, self.angle[i], color=(70, 10, 10), alpha=0.4)
            self.bugs.draw(self.kind[i] * 4 + (self.step[i] % 4).astype(int), self.x[i], self.y[i], size, angle=self.angle[i])
        if self.queen:
            self._draw_queen()


class WhackAMole(Game):
    id, name = "whack_a_mole", "Whack-a-Mole"
    camera = "front"
    hint = "Bonk the moles when they pop up"
    description = "Cheeky moles at the funfair. Helmets need two hits, golden ones are worth more, and a gold rush ends every round."
    accent = (255, 176, 80)
    versus = True
    medals = (30, 70, 120)
    SPOTS = ((190, 380), (490, 360), (790, 360), (1090, 380), (150, 600), (440, 610), (840, 610), (1130, 600))
    FINALE = 14  # seconds at the end when most moles are golden

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("carnival"), self.gfx.sheet("moles")
        n = len(self.SPOTS)
        self.up, self.stay, self.hits, self.dizzy, self.hold = np.zeros((5, n))
        self.kind = np.zeros(n, int)
        self.hammer = np.full(n, 9.0)
        self.wait = 0.6

    def start(self, room):
        self.up[:], self.stay[:], self.dizzy[:] = 0, 0, 0
        self.wait = 0.4

    def _pop(self, late=0.0):
        free = np.flatnonzero((self.stay <= 0) & (self.up <= 0.02))
        if len(free):
            i = self.rng.choice(free)
            rush = self.playing and self.clock < self.FINALE
            self.kind[i] = self.rng.choice((0, 1, 3, 4, 5), p=(0.2, 0.12, 0.6, 0.04, 0.04) if rush else (0.42, 0.24, 0.1, 0.12, 0.12))
            self.stay[i], self.hits[i], self.dizzy[i] = self.random(1.3, 2.2) * (1 - 0.45 * late), 2 if self.kind[i] > 3 else 1, 0
            self.sound.play("squeak")

    def _move(self, dt):
        self.stay -= dt
        self.dizzy = np.maximum(0, self.dizzy - dt)
        self.hold -= dt
        self.hammer += dt
        want = (self.stay > 0) | (self.dizzy > 0.25)
        self.up = np.clip(self.up + np.where(want, 5.5, -4.5) * dt, 0, 1)

    def ambient(self, dt, room):
        self._move(dt)
        self.wait -= dt
        if self.wait < 0:
            self.wait = 1.0
            self._pop()

    def play(self, dt, room):
        self._move(dt)
        late = 1 - self.clock / self.seconds
        if self.clock < self.FINALE <= self.clock + dt:
            self.fx.word("Gold rush!", W / 2, H / 2 - 40, GOLD, 120, 1.8)
            self.fx.confetti(W / 2, 200, 60, 900, np.array([GOLD], np.float32))
            self.sound.play("whistle")
        self.wait -= dt
        if self.wait < 0:
            self.wait = self.random(0.3, 0.9) * (1.1 - 0.6 * late)
            self._pop(late)
        spots = np.array(self.SPOTS, float)
        scale = 0.72 + 0.28 * (spots[:, 1] > 500)
        hit = (room.field.hit(spots[:, 0], spots[:, 1] - 60 * scale, 74 * scale) > 0.5) & (self.up > 0.6) & (self.dizzy <= 0) & (self.hold < 0)
        for i in np.flatnonzero(hit):
            x, y = spots[i] - (0, 90)
            self.hits[i] -= 1
            self.hold[i], self.hammer[i] = 0.3, 0
            self.sound.play("bonk")
            self.fx.burst(x, y, GOLD, 12, 360, 32)
            if self.hits[i] > 0:
                self.kind[i] = 0
                self.fx.word("Clang!", x, y - 40, (200, 220, 255), 46)
                self.sound.play("clack")
                continue
            gold = self.kind[i] == 3
            self.award(5 if gold else 2, x, y - 40, team=self.side(x))
            self.stay[i], self.dizzy[i] = 0, 0.75
            self.fx.star(x, y, 10 if gold else 4)

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        for i, (x, y) in enumerate(self.SPOTS):
            size = 230 if y > 500 else 178
            gfx.draw(gfx.shadow, x, y + size * 0.17, size * 1.3, size * 0.5, alpha=0.5, color=(12, 40, 6))
            self.sheet.draw(6, x, y, size * 1.12)
            rise = float(bounce(self.up[i], 1.0)) if self.stay[i] > 0 else self.up[i]
            if self.up[i] > 0.02:
                cell = 2 if self.dizzy[i] > 0 else self.kind[i]
                squash = 1 + 0.35 * max(0, self.dizzy[i] - 0.55) * 5
                self._peek(cell, x, y + size * 0.06, size * 0.86, rise / squash, squash)
            self.sheet.draw(7, x, y + size * 0.13, size * 1.12)
            if self.hammer[i] < 0.28:
                swing = self.hammer[i] / 0.28
                self.sheet.draw(8, x + size * 0.36, y - size * (0.95 - 0.25 * math.sin(swing * 3.1)), size * 0.8, angle=-0.6 + math.sin(swing * 3.1) * -0.9)

    def _peek(self, cell, x, ground, size, rise, squash):
        """Draw the part of a mole that is above the ground."""
        rise = clamp(rise, 0, 1.12)
        shown = min(1.0, rise)
        u0, v0, u1, v1 = self.sheet.whole(cell)
        height = size * shown
        self.ren.quad(self.sheet.tex, x, ground - height / 2 - size * max(0, rise - 1), size * squash, height, uv=(u0, v0, u1, v0 + (v1 - v0) * shown))


class FruitSlice(Game):
    id, name = "fruit_slice", "Fruit Splash"
    camera = "front"
    hint = "Slice the fruit, mind the bombs"
    description = "Fruit flies through the air. Swipe through it with a fast hand, and leave the bombs alone."
    accent = (255, 110, 96)
    versus = True
    medals = (40, 80, 130)
    HALF = {0: 3, 1: 4, 2: 5, 6: 6, 7: 7}
    JUICE = {0: (255, 70, 80), 1: (255, 170, 40), 2: (255, 60, 90), 6: (255, 224, 90), 7: (160, 230, 70)}

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("glade"), self.gfx.sheet("fruit")
        self.fruit, self.halves, self.trails, self.splats = [], [], [], []
        self.wait = 0.5
        self.flash = 0.0

    def start(self, room):
        self.fruit.clear()
        self.wait = 0.3

    def _throw(self, bombs):
        rng = self.rng
        kind = 8 if bombs and rng.random() < 0.15 else int(rng.choice(list(self.HALF)))
        x = rng.uniform(150, W - 150)
        self.fruit.append([kind, x, H + 80, (W / 2 - x) * rng.uniform(0.15, 0.55), -rng.uniform(930, 1130), rng.uniform(0, TAU), rng.uniform(-3, 3),
                           rng.uniform(140, 172)])

    def _fall(self, dt):
        for group in (self.fruit, self.halves):
            for o in group:
                o[4] += 860 * dt
                o[1] += o[3] * dt
                o[2] += o[4] * dt
                o[5] += o[6] * dt
        self.fruit = [o for o in self.fruit if o[2] < H + 120]
        self.halves = [o for o in self.halves if o[2] < H + 160]
        self.splats = [[*s[:5], s[5] - dt] for s in self.splats if s[5] > 0]
        self.trails = [[*t[:4], t[4] - dt * 4] for t in self.trails if t[4] > 0]
        self.flash = max(0, self.flash - 2.5 * dt)

    def ambient(self, dt, room):
        self._fall(dt)
        self.wait -= dt
        if self.wait < 0:
            self.wait = 1.3
            self._throw(False)

    def play(self, dt, room):
        self._fall(dt)
        self.wait -= dt
        if self.wait < 0:
            late = 1 - self.clock / self.seconds
            self.wait = self.random(0.5, 1.3) * (1.1 - 0.5 * late)
            for _ in range(self.rng.integers(1, 3 + int(2 * late))):
                self._throw(True)
        for b in room.blobs:
            if b.speed > 260:
                self.trails.append([b.x, b.y, b.x - b.vx * 0.06, b.y - b.vy * 0.06, 1.0])
        del self.trails[:-60]
        if not self.fruit:
            return
        x, y = np.array([o[1] for o in self.fruit]), np.array([o[2] for o in self.fruit])
        vx, vy = room.field.velocity(x, y)
        cut = (room.field.hit(x, y, 58) > 0.45) & (np.hypot(vx, vy) + room.field.fresh.max() * 200 > 220) & (y < H - 10)
        for i in np.flatnonzero(cut)[::-1]:
            self._cut(self.fruit.pop(i), math.atan2(vy[i], vx[i] + 0.01))

    def _cut(self, o, angle):
        kind, x, y, vx, vy, turn, _, size = o
        if kind == 8:
            self.award(-5, x, y, team=self.side(x), text="Boom!  -5")
            self.fx.burst(x, y, (255, 180, 60), 50, 900, 60)
            self.fx.ring(x, y, (255, 160, 60), 620, 0.6)
            self.flash = 1.0
            self.sound.play("bomb")
            return
        color = self.JUICE[kind]
        self.award(3 if self.streak >= 8 else 2, x, y - 40, team=self.side(x), color=color)
        side = 150
        nx, ny = -math.sin(angle), math.cos(angle)
        for s in (-1, 1):
            self.halves.append([self.HALF[kind], x + nx * 16 * s, y + ny * 16 * s, vx + nx * side * s, min(vy, 0) * 0.5 + ny * side * s - 80, turn + (s > 0) * math.pi,
                                4 * s, size * (0.95 if kind < 3 else 0.72)])
        self.fx.burst(x, y, color, 26, 620, 42, 900)
        self.splats.append([x, y, size * self.random(1.1, 1.6), self.random(0, TAU), color, 2.6])
        del self.splats[:-18]
        self.sound.play("slice")

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        for x, y, size, angle, color, life in self.splats:
            for k in range(5):
                a = angle + k * 1.257
                r = size * (0.12 + 0.07 * (k % 3))
                gfx.draw(gfx.disc, x + math.cos(a) * r * 2.1, y + math.sin(a) * r * 2.1 + (2.6 - life) * 12, r * 1.7, color=color, alpha=min(0.5, life * 0.4))
        for x0, y0, x1, y1, life in self.trails:
            gfx.line(x0, y0, x1, y1, (210, 240, 255), life * 0.35, 22 * life)
            gfx.line(x0, y0, x1, y1, (255, 255, 255), life * 0.9, 6 * life)
        for group in (self.halves, self.fruit):
            for kind, x, y, _, _, angle, _, size in group:
                self.sheet.draw(kind, x, y, size, angle=angle)
                if kind == 8:
                    gfx.draw(gfx.glow, x + math.cos(angle - 0.9) * size * 0.45, y + math.sin(angle - 0.9) * size * 0.45, 90 + 30 * math.sin(self.age * 40),
                             color=(255, 170, 60), additive=True)
        if self.flash > 0:
            gfx.rect(0, 0, W, H, (255, 236, 200), self.flash * 0.7)


SCENES = (BalloonParty, SheepRoundup, SweetMatch, LavaFloor, PicnicPatrol, WhackAMole, FruitSlice)
