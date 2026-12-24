"""Playgrounds for cats and dogs. Fast small prey, squeaky toys, no score."""

import math

import numpy as np

from ..engine.render import Texture
from ..stage import TAU, WHITE, Flock, H, Scene, W, clamp


class CatAndMouse(Scene):
    id, name, category = "cat_and_mouse", "Cat and Mouse", "pets"
    camera = "above"
    hint = "For cats: catch the mice"
    description = "Three quick mice scurry over the floor, stop, listen and dash off again. A yarn ball rolls when patted."
    accent = (255, 190, 120)

    def build(self):
        self.bg, self.animals = self.gfx.backdrop("livingroom"), self.gfx.sheet("critters")
        self.mice = Flock(3, self.rng, speed=300, margin=110)
        self.pause, self.run, self.bend = np.zeros(3), self.random(0.5, 2, 3), np.zeros(3)
        self.caught = np.zeros(3)
        self.yarn = [420.0, 300.0, 0.0, 0.0, 0.0]
        self.string = [(420.0, 300.0)]
        self.wool = self._wool()

    def _wool(self):
        """A ball of wool out of shaded, crossing threads."""
        y, x = np.mgrid[-1:1:160j, -1:1:160j]
        r = np.hypot(x, y)
        z = np.sqrt(np.clip(1 - (r / 0.95) ** 2, 0, 1))
        light = np.clip(0.35 + 0.75 * (-0.45 * x - 0.5 * y + 0.74 * z), 0.2, 1.15)
        a, b = np.sin((x * 0.9 + y * 0.5 + z * 0.4) * 34), np.sin((x * 0.3 - y * 0.95 + z * 0.5) * 34)
        thread = np.where(np.sin(np.arctan2(y, x) * 2 + z * 3) > 0, a, b) * 0.17 + 0.95
        rgb = np.array([236, 96, 150]) * (light * thread)[:, :, None]
        alpha = np.clip((0.95 - r) * 45, 0, 1)
        return Texture.from_array(self.ren, np.dstack((np.clip(rgb, 0, 255) * alpha[:, :, None], alpha * 255)).astype(np.uint8), mipmap=True)

    def update(self, dt, room):
        f, m = room.field, self.mice
        self.pause -= dt
        self.run -= dt
        self.caught = np.maximum(0, self.caught - dt)
        stop = (self.run < 0) & (self.pause < -0.01)
        n = int(stop.sum())
        if n:
            self.pause[stop], self.run[stop] = self.random(0.3, 1.5, n), 0
            self.run[stop] = self.pause[stop] + self.random(0.7, 2.4, n)
            self.bend[stop] = self.random(-2.6, 2.6, n)
        near = f.near(m.x, m.y)
        scared = near > 0.2
        self.pause[scared] = np.minimum(self.pause[scared], 0)
        px, py = f.push(m.x, m.y)
        still = (self.pause > 0) & ~scared
        turn = np.sin(self.age * 2.6 + m.phase) * 500 + self.bend * 220
        ax = px * 15000 - np.sin(m.heading) * turn + np.cos(m.heading) * 200
        ay = py * 15000 + np.cos(m.heading) * turn + np.sin(m.heading) * 200
        top = np.where(still, 0.5, np.where(scared, 620, 330))
        pace = m.steer(dt, ax, ay, top=top, low=np.where(still, 0, 170), turn=11, edge=2600)
        m.phase += dt * pace * 0.045
        for i in np.flatnonzero((f.hit(m.x, m.y, 26) > 0.6) & (self.caught <= 0)):
            self.caught[i] = 1.2
            self.sound.play("squeak")
            self.fx.star(m.x[i], m.y[i], 5)
            self.score += 1
        self._roll(dt, f)

    def _roll(self, dt, f):
        y = self.yarn
        near = float(f.near(y[0], y[1]))
        px, py = (float(v) for v in f.push(y[0], y[1]))
        vx, vy = (float(v) for v in f.velocity(y[0], y[1]))
        y[2] += (px * near * 5200 + vx * near * 4 - y[2] * 0.9) * dt
        y[3] += (py * near * 5200 + vy * near * 4 - y[3] * 0.9) * dt
        y[0] += y[2] * dt
        y[1] += y[3] * dt
        for axis, size in ((0, W), (1, H)):
            if not 70 < y[axis] < size - 70:
                y[axis] = clamp(y[axis], 70, size - 70)
                y[axis + 2] *= -0.7
        y[4] += y[2] * dt / 60
        if math.hypot(self.string[-1][0] - y[0], self.string[-1][1] - y[1]) > 22:
            self.string.append((y[0], y[1]))
            del self.string[:-46]

    def draw(self, room):
        self.background(self.bg, room)
        gfx, m, y = self.gfx, self.mice, self.yarn
        trail = [*self.string, (y[0], y[1])]
        for i in range(1, len(trail)):
            gfx.line(*trail[i - 1], *trail[i], (214, 78, 130), min(1, i / 12), 6)
        gfx.draw(gfx.shadow, y[0] + 9, y[1] + 16, 142, 128, alpha=0.5, color=(60, 20, 0))
        gfx.draw(self.wool, y[0], y[1], 116, angle=y[4])
        self.ren.sprites(gfx.shadow, m.x + 8, m.y + 14, 170, 74, m.heading, color=(60, 20, 0), alpha=0.45)
        spin = np.where(self.caught > 0.7, (1.2 - self.caught) * 12.6, 0)
        self.animals.draw((m.phase % 4).astype(int), m.x, m.y, 236 * (1 + 0.15 * (self.caught > 0.8)), angle=m.heading + spin)


class PuppyPark(Scene):
    id, name, category = "puppy_park", "Puppy Park", "pets"
    camera = "above"
    hint = "For dogs: chase the balls"
    description = "Bouncy tennis balls, squeaky bones and waddling ducklings on the lawn for dogs to chase."
    accent = (190, 236, 96)

    def build(self):
        self.bg, self.toys, self.animals = self.gfx.backdrop("lawn"), self.gfx.sheet("sport"), self.gfx.sheet("critters")
        n, rng = 7, self.rng
        self.cell = np.array([4, 4, 4, 4, 5, 5, 0])
        self.size = np.array([104, 104, 92, 92, 150, 150, 128.0])
        self.x, self.y = rng.uniform(150, W - 150, n), rng.uniform(150, H - 150, n)
        self.vx, self.vy = rng.uniform(-240, 240, n), rng.uniform(-240, 240, n)
        self.z, self.vz, self.turn = np.zeros(n), rng.uniform(200, 460, n), rng.uniform(0, TAU, n)
        self.rest, self.quiet = np.zeros(n), np.zeros(n)
        self.ducks = Flock(4, rng, speed=70, margin=110)

    def update(self, dt, room):
        f = room.field
        near, (fx, fy), (px, py) = f.near(self.x, self.y), f.velocity(self.x, self.y), f.push(self.x, self.y)
        self.vx += (px * 13000 * near + fx * near * 6) * dt
        self.vy += (py * 13000 * near + fy * near * 6) * dt
        self.quiet -= dt
        for i in np.flatnonzero((near > 0.3) & (self.quiet < 0) & (self.z < 60)):
            self.quiet[i] = 0.6
            self.vz[i] = self.random(320, 560)
            self.sound.play("squeak" if self.cell[i] == 5 else "boing")
            self.fx.burst(self.x[i], self.y[i], WHITE, 7, 240, 22)
            self.score += 1
        pace = np.hypot(self.vx, self.vy)
        self.rest = np.where(pace < 40, self.rest + dt, 0)
        for i in np.flatnonzero(self.rest > 1.8):  # a toy that lies still is boring
            a = self.random(0, TAU)
            self.vx[i], self.vy[i], self.vz[i] = math.cos(a) * 420, math.sin(a) * 420, 480
        keep = np.minimum(1, 780 / np.maximum(pace, 1)) * (1 - np.where(self.z > 1, 0.15, 0.7) * dt)
        self.vx *= keep
        self.vy *= keep
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vx = np.where(self.x < 80, np.abs(self.vx), np.where(self.x > W - 80, -np.abs(self.vx), self.vx))
        self.vy = np.where(self.y < 80, np.abs(self.vy), np.where(self.y > H - 80, -np.abs(self.vy), self.vy))
        self.vz -= 1100 * dt
        self.z += self.vz * dt
        land = self.z < 0
        self.vz[land] = np.where(np.abs(self.vz[land]) > 90, np.abs(self.vz[land]) * 0.68, 0)
        self.z[land] = 0
        self.turn += self.vx * dt / 52
        d = self.ducks
        scared = f.near(d.x, d.y) > 0.2
        if scared.any() and self.rng.random() < dt * 4:
            self.sound.play("duck")
        px, py = f.push(d.x, d.y)
        lead_x, lead_y = np.roll(d.x, 1), np.roll(d.y, 1)  # ducklings follow one another
        ax = px * 9000 + np.where(np.arange(4) > 0, (lead_x - d.x) * 1.6, np.cos(self.age * 0.5) * 120)
        ay = py * 9000 + np.where(np.arange(4) > 0, (lead_y - d.y) * 1.6, np.sin(self.age * 0.7) * 120)
        sx, sy, _ = d.spread(120)
        pace = d.steer(dt, ax + sx * 700, ay + sy * 700, top=np.where(scared, 340, 74), low=10, turn=6)
        d.phase += dt * pace * 0.05

    def draw(self, room):
        self.background(self.bg, room)
        d, gfx = self.ducks, self.gfx
        self.ren.sprites(gfx.shadow, d.x + 8, d.y + 14, 116, 92, d.heading, color=(10, 44, 6), alpha=0.4)
        self.animals.draw(8 + (d.phase % 4).astype(int), d.x, d.y, 136, angle=d.heading + np.sin(d.phase * 1.57) * 0.12)
        self.ren.sprites(gfx.shadow, self.x + 6 + self.z * 0.3, self.y + 14 + self.z * 0.35, self.size * (1.1 + self.z * 0.0014), color=(10, 44, 6),
                         alpha=0.5 / (1 + self.z * 0.006))
        self.toys.draw(self.cell, self.x, self.y, self.size * (1 + self.z * 0.0022), angle=self.turn)


SCENES = (CatAndMouse, PuppyPark)
