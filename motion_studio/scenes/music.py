"""Instruments to play with the whole body, and light that dances along."""

import math

import numpy as np

from ..stage import GOLD, GREEN, RAINBOW, STAR, TAU, WHITE, H, Scene, W


class DrumStage(Scene):
    id, name, category = "drum_stage", "Drum Stage", "music"
    camera = "front"
    hint = "Hit the drums, or follow the star to play a beat"
    description = "A giant drum kit on a big stage. Play freely, or follow the star from drum to drum and learn four beats."
    accent = (255, 176, 74)
    music = ""
    # cell, sound, x, y, size, color of the flash
    KIT = ((4, "drum_hihat", 176, 424, 268, GOLD), (5, "drum_crash", 1090, 300, 300, GOLD), (2, "drum_tom_hi", 500, 336, 226, (255, 160, 60)),
           (2, "drum_tom_lo", 770, 336, 250, (255, 160, 60)), (6, "bongo", 208, 170, 250, (200, 130, 255)), (7, "tambourine", 872, 120, 170, (255, 214, 140)),
           (0, "drum_kick", 636, 556, 344, (255, 90, 90)), (1, "drum_snare", 352, 600, 262, (220, 235, 255)), (3, "drum_floor", 956, 586, 306, (80, 230, 210)))
    # Places in the kit, in the order to hit them.
    BEATS = ((6, 0, 7, 0, 6, 0, 7, 1), (6, 6, 7, 6, 6, 6, 7, 1), (4, 5, 4, 8, 4, 5, 4, 1), (2, 2, 3, 3, 8, 8, 6, 1))

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("stage"), self.gfx.sheet("drums")
        self.since, self.power = np.full(len(self.KIT), 9.0), np.zeros(len(self.KIT))
        self.energy = 0.0
        self.beat, self.step, self.star = 0, 0, [W / 2, 300.0]

    def update(self, dt, room):
        self.since += dt
        self.energy = max(0, self.energy - 0.35 * dt)
        x, y = np.array([k[2] for k in self.KIT]), np.array([k[3] for k in self.KIT])
        size = np.array([k[4] for k in self.KIT])
        hit = room.field.hit(x, y, size * 0.36)
        for i in np.flatnonzero((hit > 0.5) & (self.since > 0.2)):
            _, sound, px, py, big, color = self.KIT[i]
            self.since[i] = 0
            self.energy = min(1, self.energy + 0.12)
            self.sound.play(sound)
            self.fx.ring(px, py, color, big * 1.5, 0.45)
            self.fx.burst(px, py - big * 0.2, color, 12, 420, 34)
            if self.energy > 0.9 and self.rng.random() < 0.25:
                self.fx.confetti(self.random(100, W - 100), 90, 16)
            if i == self.BEATS[self.beat][self.step]:
                self._follow(px, py)
        _, _, px, py, big, _ = self.KIT[self.BEATS[self.beat][self.step]]
        for axis, goal in ((0, px), (1, py - big * 0.12)):
            self.star[axis] += (goal - self.star[axis]) * min(1, 12 * dt)

    def _follow(self, x, y):
        """The right drum: the star moves on, and a whole beat earns applause."""
        self.fx.star(x, y, 3)
        self.step += 1
        if self.step == len(self.BEATS[self.beat]):
            self.beat, self.step = (self.beat + 1) % len(self.BEATS), 0
            self.score += 1
            self.energy = 1.0
            self.fx.word("What a beat!", W / 2, 210, GOLD, 100, 1.8)
            for spot in range(160, W, 240):
                self.fx.confetti(spot, 120, 22)
            self.sound.play("win", 0.7)

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        for k, (x, color) in enumerate(((250, (255, 90, 200)), (640, (255, 200, 90)), (1030, (90, 230, 230)))):
            swing = math.sin(self.age * (1.2 + self.energy) + k * 2.1) * 0.4
            gfx.draw(gfx.glow, x + swing * 260, 420, 560, 900, angle=swing * 0.5, color=color, alpha=0.10 + 0.4 * self.energy, additive=True)
        for i, (cell, _, x, y, size, color) in enumerate(self.KIT):
            t = self.since[i]
            jolt = math.exp(-t * 9)
            metal = cell in (4, 5, 7)
            angle = math.sin(t * 26) * 0.16 * math.exp(-t * 4) if metal else 0.0
            if not metal and cell != 6:
                gfx.draw(gfx.shadow, x, y + size * 0.42, size * 1.05, size * 0.26, alpha=0.55, color=(30, 0, 40))
            if t < 0.6:
                gfx.draw(gfx.glow, x, y, size * 2.1, color=color, alpha=0.8 * (1 - t / 0.6), additive=True)
            self.sheet.draw(cell, x, y + jolt * 12, size * (1 + 0.10 * jolt), size * (1 - 0.12 * jolt), angle=angle)
        x, y = self.star
        hop = abs(math.sin(self.age * 4)) * 26
        gfx.draw(gfx.glow, x, y - hop, 180, color=GOLD, alpha=0.7, additive=True)
        self.fx.ui.draw(STAR, x, y - hop, 88, angle=math.sin(self.age * 2) * 0.2)
        for k in range(len(self.BEATS[self.beat])):
            gfx.draw(gfx.disc, W / 2 + (k - 3.5) * 34, 32, 22, color=GOLD if k < self.step else (74, 52, 110))


# Scale steps from middle C. All tunes are in the public domain.
SONGS = (
    ("Twinkle, Twinkle", "0044554 3322110 4433221 4433221 0044554 3322110"),
    ("Ode to Joy", "223443210012211 223443210012100"),
    ("Frere Jacques", "01200120 234234 454320454320 040040"),
    ("Jingle Bells", "222222 24012 33333222221121 4 222222 24012 33333222 44310"),
    ("Mary's Lamb", "2101222 111 244 2101222211210"),
)


class RainbowPiano(Scene):
    id, name, category = "rainbow_piano", "Rainbow Piano", "music"
    camera = "any"
    hint = "Walk on the keys, follow the star to play a song"
    description = "A floor piano for everyone. Play freely, or follow the bouncing star through five well-known songs."
    accent = (190, 150, 255)
    music = ""
    KEYS, TOP = 10, 236

    def build(self):
        self.down, self.since = np.zeros(self.KEYS, bool), np.full(self.KEYS, 9.0)
        self.color = np.array([RAINBOW[i % 7] for i in range(self.KEYS)])
        self.board = self._paint_board()
        self.song, self.step, self.idle, self.notes = 0, 0, 0.0, []
        self.star = [W / 2, 120.0]
        self.cheer = 0.0
        self._load()

    def _paint_board(self):
        """The stage with all keys at rest. Only keys in motion are drawn on top of it."""
        ren, gfx, board = self.ren, self.gfx, self.ren.target(W, H)
        ren.draw_to(board)
        ren.backdrop(gfx.backdrop("stage"))
        gfx.rect(0, self.TOP - 16, W, H, (26, 14, 50), 0.88)
        for i in range(self.KEYS):
            self._key(i, 0, 0)
        ren.draw_to(None)
        ren.flush()
        return board

    def _key(self, i, push, flash):
        gfx, wide, high = self.gfx, W / self.KEYS, H - self.TOP - 20
        x = (i + 0.5) * wide
        color = self.color[i] * (1 - 0.025 * push) + (255 - self.color[i]) * 0.5 * flash
        if push:
            gfx.rect(x - wide / 2, self.TOP - 4, wide, 44, (26, 14, 50))
        gfx.plate(x, self.TOP + high / 2 + 16, wide - 10, high, tuple(self.color[i] * 0.45), 1.0, 26, shadow=False)
        gfx.plate(x, self.TOP + high / 2 + push, wide - 10, high - 6, tuple(np.minimum(color, 255)), 1.0, 26, shadow=False)
        gfx.draw(gfx.glow, x, self.TOP + 90 + push, wide * 0.9, 150, alpha=0.35, additive=True)
        gfx.text("CDEFGABCDE"[i], x, H - 58 + push, 54, WHITE)

    def _load(self):
        self.title, line = SONGS[self.song]
        self.tune, self.step = [int(c) for c in line if c != " "], 0

    def update(self, dt, room):
        f = room.field
        self.since += dt
        width = 160 // self.KEYS
        rows = f.occupied[self.TOP // 8 + 2:]
        load = rows.reshape(len(rows), self.KEYS, width).mean((0, 2))
        fresh = f.fresh[self.TOP // 8 + 2:].reshape(len(rows), self.KEYS, width).max((0, 2))
        pressed = (load > np.where(self.down, 0.03, 0.06)) & (load > load.max() * 0.35)
        strike = (pressed & ~self.down | pressed & (fresh > 0.8) & (self.since > 0.45)) & (self.since > 0.16)
        self.down = pressed
        for i in np.flatnonzero(strike):
            self.since[i] = 0
            self.sound.play_note(int(i))
            x = (i + 0.5) * W / self.KEYS
            self.fx.burst(x, self.TOP + 60, tuple(self.color[i]), 10, 380, 34)
            self.notes.append([x + self.random(-20, 20), self.TOP, self.random(-0.3, 0.3), 1.4, tuple(self.color[i])])
            if i == self.tune[self.step] and not self.cheer:
                self.fx.star(x, self.TOP + 40, 3)
                self.step += 1
                if self.step == len(self.tune):
                    self.cheer = 4.0
                    self.sound.play("win")
                    self.fx.word("Bravo!", W / 2, 150, GOLD, 110, 2.4)
                    for x in range(160, W, 190):
                        self.fx.confetti(x, 140, 30)
        if self.cheer:
            self.cheer = max(0.0, self.cheer - dt)
            if not self.cheer:
                self.step = 0
                self.song = (self.song + 1) % len(SONGS)
                self._load()
        self.notes = [[x + math.sin(life * 6) * 0.8, y - 90 * dt, a, life - dt, c] for x, y, a, life, c in self.notes[-24:] if life > dt]
        goal = (self.tune[min(self.step, len(self.tune) - 1)] + 0.5) * W / self.KEYS
        self.star[0] += (goal - self.star[0]) * min(1, 10 * dt)

    def draw(self, room):
        self.background(self.board, room)
        gfx = self.gfx
        flash = np.exp(-self.since * 4)
        for i in np.flatnonzero(self.down | (flash > 0.03)):
            self._key(i, 14 if self.down[i] else 0, flash[i])
        for i in np.flatnonzero(flash > 0.05):
            gfx.draw(gfx.glow, (i + 0.5) * W / self.KEYS, self.TOP + 180, 420, 760, color=tuple(self.color[i]), alpha=flash[i] * 0.7, additive=True)
        for x, y, _, life, color in self.notes:
            # A little eighth note: head, stem and flag.
            alpha = min(1, life * 2)
            gfx.draw(gfx.disc, x, y, 30, 23, angle=-0.4, color=color, alpha=alpha)
            gfx.line(x + 12, y, x + 12, y - 48, color, alpha, 5)
            gfx.line(x + 12, y - 48, x + 30, y - 34, color, alpha, 7)
        if not self.cheer:
            hop = abs(math.sin(self.age * 4)) * 34
            gfx.draw(gfx.glow, self.star[0], self.TOP + 128 - hop, 190, color=GOLD, alpha=0.7, additive=True)
            self.fx.ui.draw(STAR, self.star[0], self.TOP + 128 - hop, 92, angle=math.sin(self.age * 2) * 0.2)
        if self.age > 5:
            gfx.plate(W / 2, 46, 420, 58, self.dark(), 0.85, 29)
            gfx.text(self.title, W / 2, 46, 36, GOLD, fit=390)
            gfx.rect(W / 2 - 170, 84, 340 * self.step / len(self.tune), 8, GREEN)


# Half a pixel to and fro softens old light evenly, and leaves it where it is.
_FADE = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform float u_keep; uniform vec2 u_shift;
void main() {
  vec3 c = texture2D(t0, uv + u_shift).rgb;
  gl_FragColor = vec4(max(c * u_keep - 0.0030, 0.0), 1.0);
}
"""
_SHOW = """
precision mediump float; varying vec2 uv; uniform sampler2D t0;
void main() {
  vec3 c = texture2D(t0, uv).rgb;
  float light = max(c.r, max(c.g, c.b));
  float r = length((uv - 0.5) * vec2(1.7778, 1.0));
  vec3 night = mix(vec3(0.13, 0.05, 0.27), vec3(0.03, 0.07, 0.25), uv.y) * (1.2 - 0.85 * r);
  gl_FragColor = vec4(night * (1.0 - 0.6 * light) + c * 1.35 + pow(light, 3.0) * 0.2, 1.0);
}
"""


class LightTrails(Scene):
    id, name, category = "light_trails", "Light Trails", "music"
    camera = "any"
    hint = "Paint with light"
    description = "Move and draw glowing ribbons in the air. Every now and then the picture turns into a kaleidoscope."
    accent = (130, 180, 255)
    music = "space"

    def build(self):
        self.fade, self.show = self.ren.shader(_FADE), self.ren.shader(_SHOW)
        self.canvas = [self.ren.target(640, 360) for _ in range(2)]
        n = 420
        self.x, self.y, self.vx, self.vy, self.life, self.hue = np.zeros((6, n), np.float32)
        self.next, self.fold, self.side = 0, False, 0.5

    def clear(self):
        for canvas in self.canvas:
            self.ren.draw_to(canvas, (0, 0, 0, 255))
        self.ren.draw_to(None)

    def update(self, dt, room):
        f = room.field
        speed = np.hypot(f.flow[:, :, 0], f.flow[:, :, 1]) * (f.occupied > 0.3)
        rows, columns = np.nonzero(speed > 60)
        if len(rows):
            n = self.rng.poisson(min(len(rows) / 14, 3.5) * (24 if self.fold else 60) * dt)
            pick = self.rng.integers(len(rows), size=n)
            at = (self.next + np.arange(n)) % len(self.x)
            self.next = (self.next + n) % len(self.x)
            r, c = rows[pick], columns[pick]
            self.x[at], self.y[at] = c * 8 + self.random(0, 8, n), r * 8 + self.random(0, 8, n)
            self.vx[at], self.vy[at] = f.flow[r, c, 0] * self.random(0.3, 0.8, n), f.flow[r, c, 1] * self.random(0.3, 0.8, n)
            self.life[at] = self.random(0.6, 2.2, n)
            self.hue[at] = (self.age * 0.05 + c / 160 * 0.7 + self.random(0, 0.16, n)) % 1
        else:  # three lights keep dancing while nobody is here
            which = np.flatnonzero(self.rng.random(3) < (8 if self.fold else 40) * dt)
            n = len(which)
            at = (self.next + np.arange(n)) % len(self.x)
            self.next = (self.next + n) % len(self.x)
            a = self.age * 0.8 + which * TAU / 3
            self.x[at], self.y[at] = W / 2 + np.cos(a) * 400 * math.sin(self.age * 0.31 + 1), H / 2 + np.sin(a * 1.5) * 240
            self.vx[at], self.vy[at] = self.random(-60, 60, n), self.random(-60, 60, n)
            self.life[at], self.hue[at] = self.random(0.2, 1.8, n), (self.age * 0.03 + which / 3) % 1
        self.life -= dt
        # Neighbors follow the same slow eddies, so their lines curl together.
        swirl_x = np.sin(self.y * 0.017 + self.age * 0.9) + np.sin(self.y * 0.006 - self.x * 0.004 + self.age * 0.5)
        swirl_y = np.cos(self.x * 0.015 - self.age * 0.7) + np.cos(self.x * 0.007 + self.y * 0.005 - self.age * 0.6)
        self.vx += (swirl_x * 560 - self.vx * 1.4) * dt
        self.vy += (swirl_y * 560 - self.vy * 1.4) * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.fold = self.age % 60 > 34

    def draw(self, room):
        ren = self.ren
        self.canvas.reverse()
        ren.draw_to(self.canvas[0], (0, 0, 0, 255))
        self.side = -self.side
        ren.fullscreen(self.fade, self.canvas[1], u_keep=0.98, u_shift=(self.side / 640, self.side / 360))
        at = np.flatnonzero(self.life > 0)
        if len(at):
            x, y, copies = self.x[at], self.y[at], 1
            if self.fold:
                # Six mirrored copies around the middle.
                copies = 6
                turn = np.repeat(np.arange(3) * TAU / 3, 2)[:, None]
                dx, dy = (x - W / 2) * np.array([1, -1] * 3)[:, None], y - H / 2
                x = (W / 2 + dx * np.cos(turn) - dy * np.sin(turn)).ravel()
                y = (H / 2 + dx * np.sin(turn) + dy * np.cos(turn)).ravel()
            h = self.hue[at, None] * TAU + np.array([0, 4.19, 2.09])
            # Pure colors, which mostly cover each other: added up, they would turn into flat patches.
            color = np.clip(110 + 160 * np.cos(h), 14, 255) * (0.75 + 0.25 * np.sin(at * 1.7))[:, None]
            # Light that hardly moves would only pile up to a flat patch.
            t = np.minimum(1, self.life[at] * 2)
            glow = t * np.minimum(1, 0.25 + np.hypot(self.vx[at], self.vy[at]) / 420)
            color, t, glow = np.tile(color, (copies, 1)), np.tile(t, copies), np.tile(glow, copies)
            ren.points(self.gfx.glow, x, y, 60 * t + 12, color=color, alpha=0.05 * glow)
            ren.points(self.gfx.spark, x, y, 16 * t + 6, color=color, alpha=0.6 * glow, additive=0.25)
        ren.draw_to(None)
        ren.fullscreen(self.show, self.canvas[0])
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha * 0.6)


class GalaxyDance(Scene):
    id, name, category = "galaxy_dance", "Galaxy Dance", "music"
    camera = "any"
    hint = "Stir the stars and roll the planets"
    description = "Thousands of stars swirl around you. Push a planet and it sings while it rolls through space."
    accent = (214, 150, 255)
    music = "space"

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("galaxy"), self.gfx.sheet("planets")
        n, rng = 1800, self.rng
        r, a = np.sqrt(rng.uniform(0.004, 1, n)) * 720, rng.uniform(0, TAU, n)
        self.x, self.y = (W / 2 + np.cos(a) * r).astype(np.float32), (H / 2 + np.sin(a) * r * 0.75).astype(np.float32)
        self.vx, self.vy = np.zeros((2, n), np.float32)
        self.size = rng.uniform(5, 19, n).astype(np.float32)
        self.tint = np.array([(255, 240, 214), (190, 210, 255), (255, 190, 240), (170, 255, 236)], np.float32)[rng.integers(4, size=n)]
        self.radius = np.array([88, 44, 60, 62, 50, 92, 104, 82, 70.0])
        angle = np.arange(9) * TAU / 9
        self.px, self.py = W / 2 + np.cos(angle) * 430, H / 2 + np.sin(angle) * 240
        self.pv, self.pw = -np.sin(angle) * 40, np.cos(angle) * 40
        self.turn, self.quiet = rng.uniform(0, TAU, 9), np.zeros(9)
        self.reach = np.where(np.arange(9)[:, None] < np.arange(9), (self.radius[:, None] + self.radius) * 0.9, -1)
        self.half = 0

    def update(self, dt, room):
        f = room.field
        # Every star moves in each frame, but takes a new course in every second one.
        self.half = 1 - self.half
        x, y, sx, sy = (values[self.half::2] for values in (self.x, self.y, self.vx, self.vy))
        dx, dy = W / 2 - x, H / 2 - y
        pull = 90 / np.sqrt(dx * dx + dy * dy * 1.6 + 9000)
        near = f.near(x, y)
        px, py = f.push(x, y)
        vx, vy = f.velocity(x, y)
        sx += (dx * pull * 0.45 + dy * pull * 1.1 + near * (vx * 5 - py * 1500) - sx * 0.7) * 2 * dt
        sy += (dy * pull * 0.45 - dx * pull * 1.1 + near * (vy * 5 + px * 1500) - sy * 0.7) * 2 * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        out = (np.abs(self.x - W / 2) > W * 0.62) | (np.abs(self.y - H / 2) > H * 0.72)
        n = int(out.sum())
        if n:
            a = self.random(0, TAU, n)
            self.x[out], self.y[out] = W / 2 + np.cos(a) * self.random(20, 700, n), H / 2 + np.sin(a) * self.random(20, 400, n)
            self.vx[out] = self.vy[out] = 0
        self._planets(dt, f)

    def _planets(self, dt, f):
        near = f.near(self.px, self.py)
        px, py = f.push(self.px, self.py)
        vx, vy = f.velocity(self.px, self.py)
        self.pv += (px * near * 5200 + vx * near * 3.4 + (W / 2 - self.px) * 0.05 - self.pv * 0.35) * dt
        self.pw += (py * near * 5200 + vy * near * 3.4 + (H / 2 - self.py) * 0.05 - self.pw * 0.35) * dt
        self.quiet -= dt
        for i in np.flatnonzero((near > 0.3) & (np.hypot(vx, vy) > 140) & (self.quiet < 0)):
            self.quiet[i] = 0.7
            self.sound.play_chime(int(i) % 8)
            self.fx.ring(self.px[i], self.py[i], (230, 200, 255), self.radius[i] * 3.2, 0.6)
        gap_x, gap_y = self.px - self.px[:, None], self.py - self.py[:, None]
        apart = np.hypot(gap_x, gap_y)
        for i, j in np.argwhere(apart < self.reach):  # planets bump into each other like marbles
            nx, ny = gap_x[i, j] / max(apart[i, j], 1), gap_y[i, j] / max(apart[i, j], 1)
            into = (self.pv[i] - self.pv[j]) * nx + (self.pw[i] - self.pw[j]) * ny
            push = max(into, 0) + 12
            self.pv[i] -= nx * push * 0.9
            self.pw[i] -= ny * push * 0.9
            self.pv[j] += nx * push * 0.9
            self.pw[j] += ny * push * 0.9
            if into > 60 and self.quiet[i] < 0:
                self.quiet[i] = 0.4
                self.sound.play_chime(int(i + j) % 8)
        low_x, low_y = self.radius, self.radius
        self.pv = np.where(self.px < low_x, np.abs(self.pv), np.where(self.px > W - low_x, -np.abs(self.pv), self.pv))
        self.pw = np.where(self.py < low_y, np.abs(self.pw), np.where(self.py > H - low_y, -np.abs(self.pw), self.pw))
        self.px += self.pv * dt
        self.py += self.pw * dt
        self.turn += self.pv * dt / self.radius * 0.6

    def draw(self, room):
        self.background(self.bg, room)
        glow = np.clip(np.hypot(self.vx, self.vy) / 260, 0.35, 1)
        self.ren.points(self.gfx.spark, self.x, self.y, self.size * (0.8 + glow * 0.7), color=self.tint, alpha=glow)
        self.ren.sprites(self.gfx.glow, self.px, self.py, self.radius * 3.6, color=(200, 170, 255), alpha=0.35, additive=1.0)
        ringed = np.isin(np.arange(9), (6, 7))
        self.sheet.draw(np.arange(9), self.px, self.py, self.radius * 2, angle=np.where(ringed, np.sin(self.turn) * 0.3, self.turn))


SCENES = (DrumStage, RainbowPiano, LightTrails, GalaxyDance)
