"""Living landscapes that answer to every step: savanna, leaves, flowers, beach, ice, frost, pond, reef and glade."""

import math

import cv2
import numpy as np

from ..engine.render import Texture
from ..stage import GOLD, GREEN, HEART, TAU, WHITE, Flock, H, Scene, W, bounce, ease


class LeafScatter(Scene):
    id, name, category = "leaf_scatter", "Autumn Leaves", "nature"
    camera = "above"
    hint = "Run through the leaves!"
    description = "Hundreds of leaves swirl away from every step. Who is hiding underneath?"
    accent = (255, 156, 64)
    COUNT = 330

    def build(self):
        self.bg, self.leaves, self.animals = self.gfx.backdrop("forest", 0.75), self.gfx.sheet("leaves"), self.gfx.sheet("critters")
        n, rng = self.COUNT, self.rng
        self.state = np.zeros((9, n), np.float32)
        self.x, self.y, self.z, _, _, _, self.angle, _, self.size = self.state  # three speeds and the spin are only used in _blow
        self.x[:], self.y[:] = rng.uniform(-20, W + 20, n), rng.uniform(-20, H + 20, n)
        self.angle[:], self.size[:] = rng.uniform(0, TAU, n), rng.uniform(64, 106, n)
        self.cell = rng.integers(0, 9, n)
        self.stir = np.zeros(n, bool)
        self.corners = self.leaves.place(self.cell, self.x, self.y, self.size, self.angle)
        self.shade = self.ren.tint(n, rng.uniform(0.82, 1.0, (n, 1)) * np.array([255, 255, 255]), 1.0)
        self.gust_in = 9.0
        self.friends = Flock(5, rng, speed=60)
        self.friends.kind = np.array([0, 1, 2, 2, 0])
        self.fright = np.zeros(5, np.float32)
        self.felt = self.felt_by_friends = None

    def update(self, dt, room):
        f, rng = room.field, self.rng
        if room.news or self.felt is None:
            x, y = self.x, self.y
            self.felt = np.stack((f.near(x, y), *f.push(x, y), *f.velocity(x, y), f.at(x, y)))
            pets = self.friends
            self.felt_by_friends = f.near(pets.x, pets.y) > 0.3, *f.push(pets.x, pets.y)
        awake = self.stir | (self.felt[0] > 0.02)
        self.gust_in -= dt
        front = None
        if self.gust_in < 0:
            # A breeze crosses the clearing and moves everything a little.
            if self.gust_in < -2.2:
                self.gust_in = rng.uniform(9, 16)
            front = np.abs(self.x - (-self.gust_in / 2.2) * (W + 400) + 200) < 170
            awake |= front
        at = np.flatnonzero(awake)
        if len(at):
            self._blow(dt, at, None if front is None else front[at])
        self._hide(dt)

    def _blow(self, dt, at, front):
        """Move the leaves ``at`` these places in the arrays. All others lie still."""
        rng, n = self.rng, len(at)
        x, y, z, vx, vy, vz, angle, spin, size = self.state[:, at]
        near, px, py, fx, fy, kick = self.felt[:, at]
        low = z < 60
        near, kick = near * low, kick * low
        vx += (px * near * 2600 + fx * kick * 5.0) * dt
        vy += (py * near * 2600 + fy * kick * 5.0) * dt
        lift = kick * np.minimum(np.hypot(fx, fy), 900) * dt * 6
        vz += lift * rng.uniform(0.2, 1.0, n)
        spin += lift * 0.03 * (vx - vy) / (1 + np.abs(vx) + np.abs(vy))
        if front is not None:
            vx += front * 900 * dt
            vz += front * rng.uniform(0, 900, n) * dt
        air = z > 1
        keep = np.where(air, 1 - 1.2 * dt, 1 - 6.5 * dt)
        vx = vx * keep + air * np.sin(self.age * 3 + size) * 70 * dt
        vy *= keep
        vz = np.where(air, np.maximum(vz - 420 * dt, -95), vz)
        z = np.maximum(0, z + vz * dt)
        vz[z <= 0] = 0
        spin *= np.where(z > 1, 1 - 0.6 * dt, 1 - 5 * dt)
        x += vx * dt
        y += vy * dt
        angle += spin * dt * 60
        gone = (x < -70) | (x > W + 70) | (y < -70) | (y > H + 70)
        n = np.count_nonzero(gone)
        if n:  # leaves pushed off the floor come down again from the trees
            x[gone], y[gone], z[gone] = rng.uniform(0, W, n), rng.uniform(0, H, n), rng.uniform(260, 640, n)
            vx[gone] = vy[gone] = 0
            vz[gone] = -80
            spin[gone] = rng.uniform(-0.05, 0.05, n)
        self.state[:, at] = x, y, z, vx, vy, vz, angle, spin, size
        self.stir[at] = (z > 0) | (vz > 0) | (np.abs(vx) + np.abs(vy) > 1.5) | (np.abs(spin) > 0.0004)
        self.corners[at] = self.leaves.place(self.cell[at], x, y, size, angle)

    def _hide(self, dt):
        """The animals under the leaves."""
        pets = self.friends
        scared, px, py = self.felt_by_friends
        if (scared & (self.fright <= 0)).any():
            self.sound.play("squeak")
        self.fright = np.where(scared, 1.6, self.fright - dt)
        run = self.fright > 0
        wander = np.sin(self.age * 0.7 + pets.phase * 3) * 80
        pets.steer(dt, px * 4200 + np.cos(pets.heading + 1.57) * wander, py * 4200 + np.sin(pets.heading + 1.57) * wander,
                   top=np.where(run, 380, 26), low=np.where(run, 200, 0), drag=0.6)
        pets.phase += dt * np.where(run, 16, 3)

    def draw(self, room):
        self.background(self.bg, room)
        pets = self.friends
        self.ren.sprites(self.gfx.shadow, pets.x, pets.y + 10, 100, 70, color=(30, 12, 0), alpha=0.35)
        self.animals.draw(pets.kind * 4 + (pets.phase % TAU / TAU * 4).astype(int) % 4, pets.x, pets.y, 128, angle=pets.heading)
        flying = np.flatnonzero(self.z > 6)
        lying = np.flatnonzero(self.z <= 6) if len(flying) else slice(None)
        self.ren.patches(self.leaves.tex, 0, 0, self.corners[lying], self.shade[lying])
        if len(flying):
            z = self.z[flying]
            tumble = np.cos(self.angle[flying] * 1.7 + z * 0.05)
            self.ren.sprites(self.gfx.shadow, self.x[flying] + z * 0.25, self.y[flying] + z * 0.3, self.size[flying] * 0.8, color=(30, 12, 0),
                             alpha=0.4 / (1 + z * 0.012))
            size = self.size[flying] * (1 + z * 0.0016)
            self.leaves.draw(self.cell[flying], self.x[flying], self.y[flying] - z * 0.25, size, size * (0.45 + 0.55 * np.abs(tumble)),
                             angle=self.angle[flying])


class Safari(Scene):
    id, name, category = "safari", "Safari", "nature"
    camera = "front"
    hint = "Hold still to feed the animals"
    description = "Elephants, giraffes, zebras and a lion on the savanna. Calm hands bring treats, fast ones start a stampede."
    accent = (255, 204, 104)
    music = "world"
    # sheet, first cell, width in the foreground, feet below the center, mouth before the center, walking speed, call
    KINDS = ((0, 0, 390, 0.31, 0.44, 52, "trumpet"), (0, 4, 440, 0.41, 0.26, 58, "gallop"), (0, 8, 270, 0.40, 0.38, 72, "gallop"),
             (1, 0, 330, 0.26, 0.28, 62, "roar"))
    HERD = (0, 0, 1, 1, 2, 2, 2, 3)
    TREATS, BIRDS = 4, 7

    def build(self):
        self.bg, self.sheets = self.gfx.backdrop("savanna"), (self.gfx.sheet("safari"), self.gfx.sheet("savanna"))
        n, rng = len(self.HERD), self.rng
        self.x, self.y = np.linspace(130, W - 130, n), np.zeros(n)
        rng.shuffle(self.x)
        for i in range(n):
            self.x[i], self.y[i] = self._ground(self.x[i], rng.uniform(300, 650))
        self.goal = np.stack((self.x, self.y), 1)
        self.face, self.step = rng.choice((-1.0, 1.0), n), rng.uniform(0, 4, n)
        self.fear, self.meal, self.joy, self.rest = np.zeros((4, n))
        self.rest += rng.uniform(0, 5, n)
        self.moving = np.zeros(n, bool)
        self.wide, self.pace, self.feet, self.mouth = (np.array([self.KINDS[k][c] for k in self.HERD], float) for c in (2, 5, 3, 4))
        self.treats, self.hearts, self.offer = [], [], 0.0
        self.bird_x, self.bird_y, self.bird_vy, self.bird_step = np.zeros((4, self.BIRDS))
        self.way, self.flight = 1, 3.0
        self.close = self.rush = np.zeros(n)

    @staticmethod
    def _ground(x, y):
        """The nearest place on the open grass: neither in the waterhole nor behind the rocks."""
        x = min(max(x, 90.0), W - 90.0)
        return x, min(max(y, 392.0 if x > 800 else 296.0), 650.0 if 320 < x < 900 else 530.0)

    def _size(self, y):
        """How large things look at a place on the ground."""
        return 0.40 + 0.62 * (y - 290) / 360

    def clear(self):
        self.treats.clear()
        self.meal[:] = 0  # nobody goes on eating what is gone

    def _room(self, i, far, away=0):
        """A place about ``far`` from here with few others around, on the side ``away`` if that is given."""
        best, spot = -1e9, (W / 2, H / 2)
        for _ in range(6):
            side = away or self.rng.choice((-1, 1))
            x, y = self._ground(self.x[i] + side * self.random(0.4, 1) * far, self.y[i] + self.random(-0.35, 0.35) * far)
            gaps = np.hypot(self.goal[:, 0] - x, (self.goal[:, 1] - y) * 2)
            gaps[i] = 1e9
            worth = min(float(gaps.min()), 260) + min(abs(x - self.x[i]), 200) - 0.25 * abs(x - W / 2)
            if worth > best:
                best, spot = worth, (x, y)
        return spot

    def _startle(self, i, away):
        """One animal bolts, and those of its kind follow."""
        if not 170 < self.x[i] + away * 200 < W - 170:
            away = -away  # there is no way out at the edge, so it dashes past
        kind = self.HERD[i]
        for j, other in enumerate(self.HERD):
            if j == i or other == kind and abs(self.x[j] - self.x[i]) < 420 and self.fear[j] <= 0:
                self.fear[j], self.meal[j] = self.random(1.5, 2.1), 0.0
                self.goal[j] = self._room(j, 700, away)
                self.fx.burst(self.x[j], self.y[j], (214, 168, 96), 9, 260, 46, 120, 0.8)
        self.sound.play(self.KINDS[kind][6])

    def update(self, dt, room):
        f, size = room.field, self.wide * self._size(self.y)
        body = self.y - size * self.feet
        if room.news:
            self.close = f.near(self.x, body)
            vx, vy = f.velocity(self.x, body)
            self.rush = np.hypot(vx, vy)
        for i in np.flatnonzero((self.close > 0.22) & (self.rush > 330) & (self.fear <= 0)):
            if self.fear[i] <= 0:
                push = float(f.push(self.x[i], body[i])[0])
                self._startle(i, math.copysign(1, push or self.face[i]))
        self.fear -= dt
        self.joy -= dt
        self._serve(dt, room)
        self._feed(dt, size)
        self._walk(dt, size)
        self._fly(dt, room)
        self.hearts = [[x + math.sin(life * 7 + x) * 0.6, y - 80 * dt, life - dt] for x, y, life in self.hearts if life > dt]

    def _serve(self, dt, room):
        """A calm hand drops a treat."""
        self.offer -= dt
        if self.offer > 0 or len(self.treats) >= self.TREATS:
            return
        for blob in room.blobs:
            x, y = self._ground(blob.x, blob.y + 50)
            if blob.speed < 170 and all(math.hypot(t["x"] - x, t["y"] - y) > 130 for t in self.treats):
                self.treats.append({"x": x, "y": y, "high": max(0.0, y - blob.y), "fall": 0.0, "cell": 8 + int(self.rng.integers(4)), "guest": None, "left": 1.0})
                self.offer = 1.1
                self.sound.play("pop")
                return

    def _feed(self, dt, size):
        for treat in list(self.treats):
            treat["fall"] += 1500 * dt
            treat["high"] = max(0.0, treat["high"] - treat["fall"] * dt)
            i = treat["guest"]
            if i is not None and self.fear[i] > 0:
                i = treat["guest"] = None
            if i is None:
                taken = {t["guest"] for t in self.treats}
                free = [k for k in range(len(self.HERD)) if k not in taken and self.fear[k] <= 0]
                if not free:
                    continue
                i = treat["guest"] = min(free, key=lambda k: math.hypot(self.x[k] - treat["x"], self.y[k] - treat["y"]))
            side = 1 if treat["x"] > self.x[i] else -1
            self.goal[i] = treat["x"] - side * size[i] * self.mouth[i], treat["y"] - 4
            if self.meal[i] > 0:
                before, self.meal[i] = self.meal[i], self.meal[i] - dt
                treat["left"] = max(0.0, self.meal[i] / 1.4)
                if self.meal[i] <= 0:
                    self.treats.remove(treat)
                    self.joy[i], self.rest[i] = 1.6, 2.0
                    self.score += 1
                    self.sound.play_chime(int(self.rng.integers(8)))
                    self.hearts += [[self.x[i] + self.random(-40, 40), self.y[i] - size[i] * (0.5 + 0.12 * k), 1.5 + 0.25 * k] for k in range(3)]
                elif int(before / 0.7) != int(self.meal[i] / 0.7):
                    self.sound.play("munch")
            elif np.hypot(*(self.goal[i] - (self.x[i], self.y[i]))) < 16 and treat["high"] <= 0:
                self.meal[i], self.face[i] = 1.4, side

    def _walk(self, dt, size):
        way_x, way_y = self.goal[:, 0] - self.x, self.goal[:, 1] - self.y
        far = np.hypot(way_x, way_y)
        guests = np.isin(np.arange(len(self.HERD)), [t["guest"] for t in self.treats if t["guest"] is not None])
        self.rest = np.where(far < 10, self.rest - dt, self.rest)
        for i in np.flatnonzero((self.rest < 0) & ~guests & (self.fear <= 0)):
            self.goal[i] = self._room(i, 480)
            self.rest[i] = self.random(1.5, 6)
        pace = self.pace * self._size(self.y) * np.where(self.fear > 0, 6.0, np.where(guests, 2.6, 1.0))
        go = np.minimum(1, pace * dt / np.maximum(far, 1e-3)) * (self.meal <= 0)
        self.x += way_x * go
        self.y += way_y * go
        self.moving = (far > 10) & (self.meal <= 0)
        self.step += pace * dt / (size * 0.13) * self.moving
        want = np.where(self.moving & (np.abs(way_x) > 14), np.sign(way_x), np.where(self.face < 0, -1, 1))
        self.face += np.clip(want - self.face, -8 * dt, 8 * dt)

    def _fly(self, dt, room):
        """Flamingos cross the sky now and then."""
        self.flight -= dt
        if self.flight < 0:
            self.flight, self.way = self.random(17, 24), int(self.rng.choice((-1, 1)))
            rank = np.abs(np.arange(self.BIRDS) - self.BIRDS // 2)
            self.bird_x[:] = (-90 if self.way > 0 else W + 90) - self.way * rank * 86
            self.bird_y[:] = self.random(120, 170) + (np.arange(self.BIRDS) - self.BIRDS // 2) * 26
            self.bird_vy[:] = 0
            self.bird_step[:] = rank * 0.7
        if room.news:
            near = room.field.near(self.bird_x, self.bird_y)
            up = (near > 0.3) & (np.abs(self.bird_x - W / 2) < W / 2) & (self.bird_vy > -60)
            if up.any():
                self.bird_vy[up] = -230
                self.sound.play("whoosh", 0.6)
                for i in np.flatnonzero(up):
                    self.fx.confetti(self.bird_x[i], self.bird_y[i], 5, 220, np.array([(255, 150, 180), (255, 190, 205)], np.float32))
        self.bird_vy *= max(0.0, 1 - 0.8 * dt)
        self.bird_x += self.way * (150 - 0.5 * self.bird_vy) * dt
        self.bird_y += self.bird_vy * dt
        self.bird_step += (5.5 - 0.03 * self.bird_vy) * dt

    def draw(self, room):
        self.background(self.bg, room)
        gfx, (_, second) = self.gfx, self.sheets
        seen = np.flatnonzero((np.abs(self.bird_x - W / 2) < W / 2 + 100) & (self.bird_y > -80))
        if len(seen):
            second.draw(4 + (self.bird_step[seen] % 4).astype(int), self.bird_x[seen], self.bird_y[seen], 128.0, flip=np.full(len(seen), self.way < 0))
        size = self.wide * self._size(self.y)
        things = [(self.y[i], i, None) for i in range(len(self.HERD))] + [(t["y"] + 1, -1, t) for t in self.treats]
        for _, i, treat in sorted(things, key=lambda thing: thing[0]):
            if treat:
                wide = 118 * self._size(treat["y"]) * (0.35 + 0.65 * treat["left"])
                gfx.draw(gfx.shadow, treat["x"], treat["y"] + 2, wide * 1.1, wide * 0.3, alpha=0.5, color=(50, 40, 0))
                second.draw(treat["cell"], treat["x"], treat["y"] - wide * 0.3 - treat["high"], wide)
                continue
            sheet, first, _, feet, _, _, _ = self.KINDS[self.HERD[i]]
            wide, turn = size[i], self.face[i]
            hop = abs(math.sin(self.joy[i] * 7)) * 20 * min(1, self.joy[i]) if self.joy[i] > 0 else 0.0
            nod = 0.05 * math.sin(self.meal[i] * 13) if self.meal[i] > 0 else 0.0
            tilt = nod + (0.05 * math.sin(self.step[i] * 1.57) if self.fear[i] > 0 else 0.0)
            gfx.draw(gfx.shadow, self.x[i], self.y[i], wide * 0.86, wide * 0.17, alpha=0.55, color=(50, 40, 0))
            cell = first + (int(self.step[i]) % 4 if self.moving[i] else 1)
            self.sheets[sheet].draw(cell, self.x[i], self.y[i] - wide * feet - hop, wide * max(0.2, abs(turn)), wide, angle=tilt if turn > 0 else -tilt, flip=turn < 0)
        for x, y, life in self.hearts:
            self.fx.ui.draw(HEART, x, y, 62, alpha=min(1, life * 2), angle=math.sin(life * 5) * 0.2)


class FlowerGarden(Scene):
    id, name, category = "flower_garden", "Magic Garden", "nature"
    camera = "above"
    hint = "Flowers grow where you walk"
    description = "Every step makes blossoms spring up, and butterflies come to visit them."
    accent = (255, 128, 178)
    WITHER = 1.5    # seconds a flower takes to disappear
    STEP = 32       # flowers painted in one frame

    def build(self):
        self.bg, self.flowers, self.wings = self.gfx.backdrop("lawn"), self.gfx.sheet("flowers"), self.gfx.sheet("butterflies")
        gx, gy = np.meshgrid(np.arange(21), np.arange(12))
        n = gx.size
        rng = self.rng
        self.x = ((gx.ravel() + 0.5 + rng.uniform(-0.36, 0.36, n)) * W / 21).astype(np.float32)
        self.y = ((gy.ravel() + 0.5 + rng.uniform(-0.36, 0.36, n)) * H / 12).astype(np.float32)
        order = rng.permutation(n)
        self.x, self.y = self.x[order], self.y[order]
        self.age_of = np.full(n, -1.0, np.float32)  # seconds since it sprouted, below 0 when absent
        self.life = np.zeros(n, np.float32)
        self.size = rng.uniform(68, 128, n).astype(np.float32)
        self.angle = rng.uniform(0, TAU, n).astype(np.float32)
        self.cell = rng.integers(0, 9, n)
        self.flies = Flock(12, rng, speed=150, margin=80)
        self.kind = rng.integers(0, 3, 12)
        self.goal = rng.integers(0, n, 12)
        self.rest = np.zeros(12, np.float32)
        self.party = 0.0
        self.chime = 0.0
        # A full garden is too much to draw in every frame. Grown flowers are therefore painted onto the lawn,
        # and a second lawn is prepared without those that are about to wither.
        self.lawns, self.painted, self.plan, self.waited = [self.ren.target(W, H) for _ in range(2)], np.zeros(n, bool), None, 0.0
        self.ren.draw_to(self.lawns[0], (0, 0, 0, 255))
        self.ren.backdrop(self.bg)
        self.ren.draw_to(None)
        gx, gy = np.meshgrid(np.linspace(0, W, 17, dtype=np.float32), np.linspace(0, H, 10, dtype=np.float32))
        at = (np.arange(9)[:, None] * 17 + np.arange(16)).reshape(-1, 1, 1) + np.array([[0, 1, 17], [1, 18, 17]])
        self.net, self.net_at = (gx.ravel(), gy.ravel()), at.reshape(-1, 3)
        self.net_uv = np.stack((gx.ravel() / W, gy.ravel() / H), 1)[self.net_at]

    def clear(self):
        self.life[:] = 0

    def update(self, dt, room):
        f, rng = room.field, self.rng
        near = f.near(self.x, self.y)
        sprout = (near > 0.42) & (self.age_of < 0) & (rng.random(len(self.x)) < dt * 9)
        self.age_of[sprout] = 0
        self.cell[sprout] = rng.integers(0, 9, np.count_nonzero(sprout))
        self.chime -= dt
        if sprout.any() and self.chime < 0:
            self.sound.play_chime(int(rng.integers(8)))
            self.chime = 0.14
            i = np.flatnonzero(sprout)[0]
            self.fx.burst(self.x[i], self.y[i], (255, 240, 170), 8, 160, 24, 0)
        self.life = np.where(near > 0.3, 26.0, self.life - dt)
        self.life[sprout] = rng.uniform(18, 30, np.count_nonzero(sprout))
        self.life[self.painted] = np.maximum(self.life[self.painted], self.WITHER)  # it waits for the next lawn
        alive = self.age_of >= 0
        self.age_of[alive] += dt
        self.age_of[alive & (self.life < 0)] = -1
        share = alive.mean()
        self.party -= dt
        if share > 0.72 and self.party < 0:
            self.party = 25
            self.sound.play("win")
            for x in range(160, W, 240):
                self.fx.confetti(x, 200, 40)
            self.fx.word("Full bloom!", W / 2, H / 2, GOLD, 96, 2.4)
        self.waited += dt
        self._fly(dt, f, alive)

    def _fly(self, dt, f, alive):
        b, rng = self.flies, self.rng
        lost = ~alive[self.goal]
        if lost.any() and alive.any():
            self.goal[lost] = rng.choice(np.flatnonzero(alive), np.count_nonzero(lost))
        has = alive[self.goal]
        dx, dy = self.x[self.goal] - b.x, self.y[self.goal] - b.y
        d = np.hypot(dx, dy) + 1
        scared = f.near(b.x, b.y) * (np.hypot(*f.velocity(b.x, b.y)) > 120)
        landed = has & (d < 16) & (scared < 0.2)
        self.rest = np.where(landed, self.rest + dt, 0)
        bored = self.rest > 2.5 + b.phase % 3
        if bored.any() and alive.any():
            self.goal[bored] = rng.choice(np.flatnonzero(alive), np.count_nonzero(bored))
            self.rest[bored] = 0
        px, py = f.push(b.x, b.y)
        flutter = np.sin(self.age * 5 + b.phase * 7)
        pull = np.where(has, 420, 0) / d
        ax = dx * pull + px * scared * 5000 + np.cos(self.age * 0.9 + b.phase) * 120 - b.vy * flutter * 1.8
        ay = dy * pull + py * scared * 5000 + np.sin(self.age * 1.1 + b.phase * 2) * 120 + b.vx * flutter * 1.8
        top = np.where(landed, 0.1, np.where(scared > 0.2, 420, np.clip(d * 2.2, 14, 150)))
        b.steer(dt, ax, ay, top=top, low=0)
        b.phase += dt * 0.02
        self.beat = np.where(landed, 0.5 + 0.5 * np.sin(self.age * 2.2 + b.phase * 5), 0.5 + 0.5 * np.sin(self.age * 21 + b.phase * 9))
        self.up = np.where(landed, 0, 26)

    def _wind(self, x, y):
        """How far the wind moves the garden at these places. The stones around it stay where they are."""
        inside = np.minimum(1, 2.2 * np.sin(x * (math.pi / W)) * np.sin(y * (math.pi / H)))
        return inside * np.sin(self.age * 1.3 + y * 0.012 + x * 0.004) * 4, inside * np.cos(self.age * 1.1 + x * 0.009) * 3

    def _plant(self, at, grow=None, wind=False):
        x, y, size, angle = self.x[at], self.y[at], self.size[at], self.angle[at]
        if grow is not None:
            size, angle = size * grow, angle + (1 - grow) * 2
        if wind:
            dx, dy = self._wind(x, y)
            x, y = x + dx, y + dy
        self.ren.sprites(self.gfx.shadow, x + 10, y + 14, size * 0.86, color=(6, 40, 10), alpha=0.5)
        self.flowers.draw(self.cell[at], x, y, size, angle=angle)

    def _paint(self):
        """Keep the painted lawn up to date, a little in each frame."""
        ren = self.ren
        if self.plan is not None:
            step, keep = self.plan
            at = keep[step * self.STEP:(step + 1) * self.STEP]
            ren.draw_to(self.lawns[1], None if step else (0, 0, 0, 255))
            if not step:
                ren.backdrop(self.bg)
            if len(at):
                self._plant(at)
            ren.draw_to(None)
            self.plan = step + 1, keep
            if (step + 1) * self.STEP >= len(keep):
                self.lawns.reverse()
                self.painted[:] = False
                self.painted[keep] = True
                self.plan, self.waited = None, 0.0
            return
        grown = np.flatnonzero((self.age_of > 0.7) & (self.life > self.WITHER) & ~self.painted)
        if len(grown) and self.waited > 0.4:
            ren.draw_to(self.lawns[0])
            self._plant(grown)
            ren.draw_to(None)
            self.painted[grown] = True
            self.waited = 0.0
        elif self.waited > 0.8 and (self.painted & (self.life <= self.WITHER)).any():
            self.plan = 0, np.flatnonzero(self.painted & (self.life > self.WITHER))

    def draw(self, room):
        self._paint()
        x, y = self.net
        dx, dy = self._wind(x, y)
        self.ren.mesh(self.lawns[0].tex, np.stack((x + dx, y + dy), 1)[self.net_at], self.net_uv)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        at = np.flatnonzero((self.age_of >= 0) & ~self.painted)
        if len(at):
            self._plant(at, bounce(self.age_of[at], 0.7) * ease(self.life[at] / self.WITHER), wind=True)
        b = self.flies
        cell = self.kind * 4 + np.clip(self.beat * 4, 0, 3).astype(int)
        self.ren.sprites(self.gfx.shadow, b.x + 14 + self.up, b.y + 18 + self.up, 58, 44, color=(6, 30, 10), alpha=0.3)
        self.wings.draw(cell, b.x, b.y - self.up * 0.3, 92, angle=b.heading + math.pi / 2)


_BEACH = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2;
uniform float u_time; uniform float u_edge; uniform float u_wet;
void main() {
  vec3 sand = texture2D(t0, uv).rgb;
  float reach = texture2D(t2, vec2(uv.x, 0.5)).r * 0.2 - 0.1 - uv.y;
  float depth = u_edge + reach;
  sand *= 1.0 - 0.26 * smoothstep(-0.02, 0.05, u_wet + reach);
  vec2 drift = vec2(u_time * 0.012, -u_time * 0.018);
  float ripple = texture2D(t1, uv * vec2(1.8, 1.0) + drift).r;
  float light = texture2D(t1, uv * vec2(2.6, 1.5) + (ripple - 0.5) * 0.16 - drift * 0.7).g;
  float deep = smoothstep(0.0, 0.42, depth);
  vec3 water = mix(sand * vec3(0.72, 1.04, 1.02) + vec3(0.02, 0.10, 0.12), mix(vec3(0.10, 0.74, 0.80), vec3(0.03, 0.42, 0.72), deep), smoothstep(0.0, 0.20, depth));
  water += light * vec3(0.55, 0.62, 0.55) * (0.62 - 0.4 * deep);
  float lace = texture2D(t1, uv * vec2(3.4, 2.4) + vec2(0.0, u_edge * 1.6)).g + 0.35 * ripple;
  float foam = smoothstep(0.0, 0.012, depth) * (1.0 - smoothstep(0.012, 0.045, depth)) + smoothstep(0.35, 0.8, lace) * smoothstep(0.0, 0.03, depth) * (1.0 - smoothstep(0.05, 0.17, depth));
  vec3 color = mix(sand, water, smoothstep(-0.004, 0.012, depth));
  gl_FragColor = vec4(mix(color, vec3(1.0, 1.0, 0.98), clamp(foam, 0.0, 0.94)), 1.0);
}
"""


_ALONG = (np.arange(160, dtype=np.float32) + 0.5) / 160


class CrabBeach(Scene):
    id, name, category = "crab_beach", "Crab Beach", "nature"
    camera = "above"
    hint = "Chase the crabs, but help the baby turtles home"
    description = "Waves roll in, crabs scuttle off sideways, footprints wash away and baby turtles race for the sea."
    accent = (255, 176, 92)
    music = "water"

    def build(self):
        self.bg, self.noise = self.gfx.backdrop("beach"), self.gfx.image("noise.png", repeat=True)
        self.things = self.gfx.sheet("beach")
        self.shader = self.ren.shader(_BEACH)
        # The bumpy waterline, one value for every eighth pixel, as an image for the shader.
        self.line = Texture.from_array(self.ren, np.zeros((1, 160), np.uint8))
        rng = self.rng
        self.crabs = Flock(9, rng, speed=60, margin=70)
        self.crabs.y = rng.uniform(330, 660, 9).astype(np.float32)
        self.scared = np.zeros(9, np.float32)
        self.turtles = Flock(5, rng, speed=40, margin=20)
        self.turtles.y = rng.uniform(560, 900, 5).astype(np.float32)
        self.turtles.x = rng.uniform(120, W - 120, 5).astype(np.float32)
        self.shells = np.column_stack((rng.uniform(80, W - 80, 9), rng.uniform(400, 670, 9), rng.uniform(0, TAU, 9), rng.integers(8, 12, 9), np.ones(9)))
        self.prints = np.zeros((60, 4), np.float32)  # x, y, direction, seconds left
        self.print_next, self.print_wait = 0, 0.0
        self.edge = self.wet = 0.25
        self.home = 0
        self.felt = self.helped = self.kept_shells = self.kept_prints = None
        self.kept_at = 0.0

    def update(self, dt, room):
        f, rng = room.field, self.rng
        swell = math.sin(self.age * 0.55)
        self.edge = 0.27 + 0.13 * swell + 0.035 * math.sin(self.age * 1.27)
        self.wet = max(self.edge, self.wet - 0.028 * dt)
        shore = self.edge * H
        crabs = self.crabs
        if room.news or self.felt is None:
            self.felt = *f.push(crabs.x, crabs.y), f.near(crabs.x, crabs.y)
            self.helped = f.near(self.turtles.x, self.turtles.y) > 0.25
        px, py, near = self.felt
        self.scared = np.where(near > 0.22, 1.2, self.scared - dt)
        run = self.scared > 0
        sx, sy, _ = crabs.spread(110)
        aside = np.sign(np.sin(self.age * 0.35 + crabs.phase * 5))
        crabs.steer(dt, px * 7000 + aside * 90 + sx * 300, py * 5200 + sy * 300 + np.maximum(0, shore + 60 - crabs.y) * 12,
                    top=np.where(run, 520, 46), low=np.where(run, 260, 6), turn=14, drag=1.0)
        crabs.y = np.maximum(crabs.y, shore - 20)
        crabs.phase += dt * np.hypot(crabs.vx, crabs.vy) * 0.11
        hit = f.hit(crabs.x, crabs.y, 30) > 0.6 if room.news else np.zeros(9, bool)
        if hit.any() and rng.random() < dt * 10:
            i = np.flatnonzero(hit)[0]
            self.fx.word("Snap!", crabs.x[i], crabs.y[i] - 50, (255, 140, 90), 46)
            self.sound.play("clack")
        self._turtles(dt, shore)
        self._steps(dt, f, shore)
        shells = self.shells
        if shells[:, 4].min() < 1:
            shells[:, 4] = np.minimum(1, shells[:, 4] + dt * 0.8)
            self.kept_shells = None
        for i in np.flatnonzero((shells[:, 4] > 0.9) & (f.hit(shells[:, 0], shells[:, 1], 40) > 0.55)) if room.news else ():
            shell = shells[i].copy()
            self.fx.star(shell[0], shell[1], 5)
            self.fx.burst(shell[0], shell[1], (255, 236, 200), 14, 300, 30)
            self.sound.play_chime(int(shell[3]) - 6)
            shells[i] = rng.uniform(80, W - 80), rng.uniform(400, 670), rng.uniform(0, TAU), rng.integers(8, 12), -1.5

    def _turtles(self, dt, shore):
        t, rng = self.turtles, self.rng
        t.vx = np.sin(self.age * 0.8 + t.phase * 4) * 16
        t.vy = np.where(t.y < shore, -90, np.where(self.helped, -74, -34)) * (0.7 + 0.3 * np.sin(self.age * 5 + t.phase * 3))
        t.x += t.vx * dt
        t.y += t.vy * dt
        t.heading = np.arctan2(t.vy, t.vx)
        for i in np.flatnonzero(t.y < shore - 130):
            self.home += 1
            self.fx.word("Home!", t.x[i], max(110, t.y[i]), GREEN, 50)
            self.fx.burst(t.x[i], t.y[i], WHITE, 16, 260, 30)
            self.sound.play_chime(6)
            t.x[i], t.y[i] = rng.uniform(100, W - 100), H + rng.uniform(40, 420)

    def _steps(self, dt, f, shore):
        self.print_wait -= dt
        if self.print_wait < 0:
            self.print_wait = 0.16
            y, x = np.nonzero(f.fresh > 0.55)
            if len(x):
                i = self.rng.integers(len(x))
                fx, fy = f.flow[y[i], x[i]]
                self.prints[self.print_next] = x[i] * 8 + 4, y[i] * 8 + 4, math.atan2(fy, fx) + math.pi / 2, 14.0
                self.print_next = (self.print_next + 1) % len(self.prints)
                self.kept_prints = None
        self.prints[:, 3] -= np.where(self.prints[:, 1] < shore, 12 * dt, dt)

    def draw(self, room):
        at, t = _ALONG, self.age
        bumps = 0.034 * np.sin(at * 7 + t * 0.13) + 0.02 * np.sin(at * 17 - t * 0.21 + 1.3) + 0.01 * np.sin(at * 41 + t * 0.4)
        self.line.update(((bumps * 5 + 0.5) * 255).astype(np.uint8)[None])
        cut = min(1.0, max(self.edge, self.wet) + bumps.max() + 0.03)  # sand further down never gets wet
        self.ren.fullscreen(self.shader, self.bg, self.noise, self.line, rows=(0.0, cut), u_time=t % 1000, u_edge=self.edge, u_wet=self.wet)
        self.ren.backdrop(self.bg, rows=(cut, 1.0))
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        # Prints fade slowly and shells just lie there, so most frames repeat them.
        if self.kept_prints is None or self.age - self.kept_at > 0.1:
            self.kept_prints, self.kept_at = self.ren.keep(self._draw_prints), self.age
        else:
            self.ren.repeat(self.kept_prints)
        if self.kept_shells is None:
            self.kept_shells = self.ren.keep(self._draw_shells)
        else:
            self.ren.repeat(self.kept_shells)
        t, c, shadow = self.turtles, self.crabs, self.gfx.shadow
        swim = t.y < self.edge * H
        self.ren.sprites(shadow, t.x + 5, t.y + 8, 84, 70, color=(70, 36, 8), alpha=np.where(swim, 0.12, 0.4))
        self.things.draw(4 + ((self.age * 6 + t.phase) % 4).astype(int), t.x, t.y, 92, angle=t.heading, alpha=np.where(swim, 0.75, 1.0))
        self.ren.sprites(shadow, c.x + 6, c.y + 12, 118, 92, color=(70, 36, 8), alpha=0.4)
        # Crabs run sideways: the body stays square to the way they go.
        self.things.draw((c.phase % 4).astype(int), c.x, c.y, 124, angle=c.heading + math.pi / 2)

    def _draw_prints(self):
        seen = np.flatnonzero(self.prints[:, 3] > 0)
        if not len(seen):
            return
        p = self.prints[seen]
        c, s, fade = np.cos(p[:, 2]), np.sin(p[:, 2]), np.minimum(0.42, p[:, 3] * 0.05)
        side = np.where(seen % 2, 15, -15)
        for ahead, wide, long in ((9, 25, 36), (-20, 20, 24)):  # sole and heel
            self.ren.sprites(self.gfx.disc, p[:, 0] + s * ahead + c * side, p[:, 1] - c * ahead + s * side, wide, long, p[:, 2],
                             color=(110, 62, 24), alpha=fade)

    def _draw_shells(self):
        s = self.shells
        size = 64 * bounce(np.maximum(s[:, 4], 0))
        self.ren.sprites(self.gfx.shadow, s[:, 0] + 5, s[:, 1] + 8, size * 1.1, color=(80, 40, 10), alpha=0.35)
        self.things.draw(s[:, 3].astype(int), s[:, 0], s[:, 1], size, angle=s[:, 2])


class ThinIce(Scene):
    id, name, category = "thin_ice", "Thin Ice", "nature"
    camera = "above"
    hint = "Step carefully... or stomp!"
    description = "The frozen lake cracks under your feet. Penguins, seals and fish swim below."
    accent = (140, 226, 255)
    music = "water"

    def build(self):
        self.deep, self.ice = self.gfx.backdrop("deep"), self.gfx.backdrop("ice")
        self.animals = self.gfx.sheet("arctic")
        self.swim = Flock(11, self.rng, speed=120, margin=60)
        self.kind = np.array([0, 0, 0, 2, 2, 1, 1, 1, 1, 1, 1])
        self._shatter()

    def _shatter(self):
        """Cut the lake into irregular plates."""
        rng, columns, rows = self.rng, 13, 8
        gx, gy = np.meshgrid(np.arange(-2, columns + 2), np.arange(-2, rows + 2))
        seeds = np.stack(((gx.ravel() + 0.5 + rng.uniform(-0.34, 0.34, gx.size)) * W / columns,
                          (gy.ravel() + 0.5 + rng.uniform(-0.34, 0.34, gx.size)) * H / rows), 1)
        plane = cv2.Subdiv2D((-400, -400, W + 800, H + 800))
        plane.insert([tuple(map(float, p)) for p in seeds])
        facets, _ = plane.getVoronoiFacetList([])
        middle, corners, owner = [], [], []
        for facet in facets:
            center = facet.mean(0)
            if (facet < 0).all(0).any() or (facet > (W, H)).all(0).any():  # beside the picture
                continue
            i = len(middle)
            middle.append(center)
            for a, b in zip(facet, np.roll(facet, -1, 0), strict=True):
                corners.append((center, a, b))
                owner.append(i)
        self.middle = np.array(middle, np.float32)
        self.corners, self.owner = np.array(corners, np.float32), np.array(owner)
        self.offset = self.corners - self.middle[self.owner][:, None]
        triangles = len(self.corners)
        self.shape, self.alpha = np.zeros((triangles, 4, 4), np.float32), np.ones(triangles, np.float32)
        self.shape[:, :3, 2:] = self.corners / np.array((W, H), np.float32)
        self.shape[:, 3, 2:] = self.shape[:, 2, 2:]
        n = len(middle)
        self.reach = np.array([np.abs(self.offset[self.owner == i]).max() for i in range(n)]) * 0.7
        self.cracks, self.hold, self.sink = np.zeros(n), np.zeros(n), np.full(n, -1.0)
        self.tilt = rng.uniform(-0.5, 0.5, n)
        self.spin, self.solid, self.loose = np.zeros((n, 2, 2), np.float32), np.ones(n, np.float32), np.ones(n, bool)
        self.shown, self.water, self.faces, self.laid = np.zeros(n), np.zeros(n, bool), (), False
        d = np.hypot(*(self.middle[:, None] - self.middle).transpose(2, 0, 1))
        self.neighbors = (d < 125) & (d > 0)

    def clear(self):
        self.cracks[:], self.sink[:], self.loose[:] = 0, -1, True

    def update(self, dt, room):
        f = room.field
        x, y = self.middle.T
        self.hold -= dt
        press = (f.hit(x, y, self.reach) > 0.5) & (self.hold < 0) & (self.sink < 0) if room.news else None
        if press is not None and press.any():
            self.cracks[press] += 1
            self.hold[press] = 0.32
            self.sound.play("crack")
            i = np.flatnonzero(press)
            for k in i[:4]:
                self.fx.burst(x[k], y[k], (220, 246, 255), 7, 220, 22)
        fall = (self.cracks >= 3) & (self.sink < 0)
        if fall.any():
            self.sink[fall] = 0
            self.sound.play("plop")
            self.cracks[self.neighbors[fall].any(0) & (self.sink < 0)] += 0.6
            for k in np.flatnonzero(fall)[:5]:
                self.fx.burst(x[k], y[k], WHITE, 14, 380, 34)
                self.fx.ring(x[k], y[k], (190, 240, 255), 210)
        under = self.sink >= 0
        if under.any():
            self.sink[under] += dt
            taken = under & (self.sink > 3) & (f.near(x, y) > 0.3)
            self.sink[taken] = 3  # never freeze over somebody
            self.loose |= taken & (self.solid > 0)
        healed = self.sink > 9
        self.cracks[healed] = 0
        self.sink[healed] = -1
        self.loose |= healed
        self.cracks = np.maximum(0, self.cracks - 0.05 * dt)
        s = self.swim
        holes = np.flatnonzero(under & (self.sink > 0.4) & (self.sink < 8))
        ax, ay = np.cos(self.age * 0.4 + s.phase * 3) * 130, np.sin(self.age * 0.5 + s.phase * 5) * 130
        if len(holes):  # holes are for looking out
            goal = holes[(np.arange(s.count) * 7) % len(holes)]
            ax, ay = ax + (x[goal] - s.x) * 1.4, ay + (y[goal] - s.y) * 1.4
        sx, sy, _ = s.spread(110)
        s.steer(dt, ax + sx * 260, ay + sy * 260, top=np.array([190, 120, 160])[self.kind], turn=4)
        s.phase += dt * 0.05

    def draw(self, room):
        self.background(self.deep, room)
        s = self.swim
        size = np.array([128, 92, 150])[self.kind]
        self.animals.draw(self.kind * 4 + ((self.age * 5 + s.phase * 4) % 4).astype(int), s.x, s.y, size, angle=s.heading, alpha=0.95)
        # Plates that fall or freeze move, in every second frame. Cracked ones only settle now and then.
        self.laid = not self.laid
        if self.laid:
            moving = (self.sink >= 0) & (self.sink < 1) | (self.sink > 7.5) | (np.abs(self.cracks - self.shown) > 0.2)
            plates, water = np.flatnonzero(moving | self.loose), (self.cracks > 0) | (self.sink >= 0)
            if len(plates) or not np.array_equal(water, self.water):
                self._lay(plates)
                self._face(water)
        for face in self.faces:
            self.ren.patches(*face)

    def _face(self, water):
        """Collect what is visible of the ice."""
        self.water, tint = water, self.ren.tint
        seen = np.flatnonzero(self.alpha > 0.01)
        # A lower face gives the ice thickness. It only shows above gaps, so most plates need none.
        rim = seen[(water | (self.neighbors & water).any(1))[self.owner[seen]]]
        below, (u0, v0, u1, v1) = self.shape[rim], self.gfx.white.uv
        below[:, :, 1] += 9
        below[:, :, 2:] = (u0 + u1) / 2, (v0 + v1) / 2
        self.faces = [(self.gfx.white, 0, 0, below, tint(len(rim), (44, 128, 178), self.alpha[rim]))] if len(rim) else []
        self.faces.append((self.ice, 0, 0, self.shape[seen], tint(len(seen), WHITE, self.alpha[seen] * 0.95)))

    def _lay(self, plates):
        """Work out the triangles of the plates that changed. The rest of the lake keeps its shape."""
        if not len(plates):
            return
        self.shown[plates], self.loose[plates] = self.cracks[plates], False
        cracks, sink = self.cracks[plates], self.sink[plates]
        gap = 1 - 0.006 - 0.028 * np.minimum(cracks, 3)
        falling = np.clip(sink / 0.9, 0, 1)
        back = ease((sink - 7.6) / 1.4)
        scale = np.where(sink < 0, gap, np.where(sink < 5, gap * (1 - 0.35 * falling), back))
        turn = np.where((sink >= 0) & (sink < 5), self.tilt[plates] * falling, 0)
        # One turn and scale for each plate, applied to all of its triangles.
        c, s = np.cos(turn) * scale, np.sin(turn) * scale
        self.spin[plates] = np.stack((c, s, -s, c), 1).reshape(-1, 2, 2)
        self.solid[plates] = np.where(sink < 0, 1.0, np.where(sink < 5, 1 - falling, back))
        changed = np.zeros(len(self.middle), bool)
        changed[plates] = True
        at = np.flatnonzero(changed[self.owner])
        who = self.owner[at]
        place = np.matmul(self.offset[at], self.spin[who]) + self.middle[who][:, None]
        # A quad with two equal corners is a triangle.
        self.shape[at, :3, :2], self.shape[at, 3, :2] = place, place[:, 2]
        self.alpha[at] = self.solid[who]


_FROST = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2;
void main() {
  float wiped = texture2D(t2, uv).r;
  vec3 frost = texture2D(t1, uv).rgb;
  float height = frost.r * 0.7 + frost.g * 0.3;
  float edge = wiped * 1.5 - 0.22;
  float cover = smoothstep(edge - 0.10, edge + 0.10, height);
  float rim = smoothstep(edge - 0.02, edge + 0.05, height) * (1.0 - smoothstep(edge + 0.05, edge + 0.22, height)) * step(0.02, wiped);
  vec3 view = texture2D(t0, uv + (height - 0.6) * 0.02 * (1.0 - wiped)).rgb;
  gl_FragColor = vec4(mix(view, frost * 0.96, cover * 0.97) + rim * vec3(0.30, 0.36, 0.42), 1.0);
}
"""


class FrostyWindow(Scene):
    id, name, category = "frosty_window", "Frosty Window", "nature"
    camera = "front"
    hint = "Wipe the frost off the window"
    description = "Rub away the ice flowers to find a snowy village behind the glass. They always grow back."
    accent = (170, 220, 255)

    def build(self):
        self.view, self.frost = self.gfx.backdrop("village"), self.gfx.backdrop("frost")
        self.shader = self.ren.shader(_FROST)
        self.wiped = np.zeros((90, 160), np.float32)
        self.mask = Texture.from_array(self.ren, np.zeros((90, 160), np.uint8))
        rng = self.rng
        self.snow = np.stack((rng.uniform(0, W, 170), rng.uniform(0, H, 170), rng.uniform(0.35, 1, 170))).astype(np.float32)
        self.proud = 0.0

    def clear(self):
        self.wiped[:] = 0

    def update(self, dt, room):
        f = room.field
        self.wiped += cv2.blur(f.occupied, (5, 5)) * dt * 7
        grow = 0.03 + 0.25 * max(0.0, self.proud - 5)
        self.wiped = np.clip(cv2.blur(self.wiped, (3, 3)) * 0.25 + self.wiped * 0.75 - grow * dt, 0, 1)
        self.proud -= dt
        if self.wiped.mean() > 0.72 and self.proud < 0:
            self.proud = 9.0
            self.sound.play("win")
            self.fx.word("What a view!", W / 2, 150, GOLD, 84, 2.4)
            for x in (260, 640, 1020):
                self.fx.star(x, 200, 8)
        x, y, near = self.snow
        y += (60 + 90 * near) * dt
        x += np.sin(self.age * 0.8 + near * 20) * 26 * dt
        self.snow[1][y > H + 8] = -8
        self.snow[0] %= W
        if self.rng.random() < dt * 2 and f.activity > 30:
            self.sound.play("wipe")

    def draw(self, room):
        self.mask.update((self.wiped * 255).astype(np.uint8))
        self.ren.fullscreen(self.shader, self.view, self.frost, self.mask)
        # Snow falls behind the glass: it shows only where the frost is gone.
        x, y, near = self.snow
        clear = self.wiped[np.clip(y / 8, 0, 89).astype(int), np.clip(x / 8, 0, 159).astype(int)]
        seen = np.flatnonzero(clear > 0.5)
        self.ren.points(self.gfx.glow, x[seen], y[seen], 8 + 15 * near[seen],
                        alpha=(0.4 + 0.55 * near[seen]) * np.minimum(1, clear[seen] * 4 - 2), additive=0.0)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha * 0.5)


_WATER = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2; uniform float u_time;
void main() {
  vec2 slope = texture2D(t1, uv).rg - 0.502;
  vec2 bend = slope * 0.16 + (texture2D(t2, uv * vec2(1.3, 0.75) + vec2(u_time * 0.010, u_time * 0.007)).rb - 0.5) * 0.007;
  vec3 c = texture2D(t0, uv + bend).rgb;
  float light = texture2D(t2, uv * vec2(2.2, 1.25) + bend * 3.0 + vec2(-u_time * 0.006, u_time * 0.011)).g;
  c += light * vec3(0.17, 0.22, 0.18);
  float shine = clamp(-slope.x * 1.5 - slope.y * 2.1, -0.5, 0.42);
  c *= 1.0 + min(shine, 0.0) * 0.7;
  shine = max(shine, 0.0);
  gl_FragColor = vec4(c + shine * shine * 2.4 * vec3(0.85, 0.97, 1.0) + shine * 0.22, 1.0);
}
"""


class Water:
    """Rippling surface over an offscreen picture."""

    def __init__(self, gfx):
        self.ren = gfx.ren
        self.noise = gfx.image("noise.png", repeat=True)
        self.shader = self.ren.shader(_WATER)
        self.under = self.ren.target(960, 540)  # the water blurs it anyway
        self.now, self.before = np.zeros((90, 160), np.float32), np.zeros((90, 160), np.float32)
        self._slope = np.full((90, 160, 3), 128, np.uint8)
        self.slopes = Texture.from_array(self.ren, self._slope)
        self._around = np.array([[0.05, 0.2, 0.05], [0.2, 0.0, 0.2], [0.05, 0.2, 0.05]], np.float32) * 2
        self._lag = 0.0

    def drop(self, x, y, force=1.0, size=2):
        cv2.circle(self.now, (int(x / 8), int(y / 8)), size, float(-force), -1)

    def update(self, dt, field):
        self._lag = min(self._lag + dt, 0.05)
        while self._lag > 0:  # a fixed step keeps the waves stable at any frame rate
            self._lag -= 1 / 60
            wave = cv2.filter2D(self.now, -1, self._around, borderType=cv2.BORDER_REPLICATE) - self.before
            self.before, self.now = self.now, wave * 0.984
        self.now -= field.fresh * min(0.3, 2.6 * dt)
        np.clip(self.now, -0.9, 0.9, self.now)

    def draw(self, age):
        # Differences of neighbors. One call subtracts, scales, rounds and limits.
        now = self.now
        self._slope[:, 1:-1, 0] = cv2.addWeighted(now[:, 2:], 80, now[:, :-2], -80, 128, dtype=cv2.CV_8U)
        self._slope[1:-1, :, 1] = cv2.addWeighted(now[2:], 80, now[:-2], -80, 128, dtype=cv2.CV_8U)
        self.slopes.update(self._slope)
        self.ren.fullscreen(self.shader, self.under.tex, self.slopes, self.noise, u_time=age % 1000)


class KoiPond(Scene):
    id, name, category = "koi_pond", "Koi Pond", "nature"
    camera = "above"
    hint = "Wade through the water"
    description = "Real ripples spread from every step. Stand still and the koi come to say hello."
    accent = (255, 168, 120)
    music = "water"

    def build(self):
        self.bed, self.fish, self.pads = self.gfx.backdrop("pond", 0.75), self.gfx.sheet("koi"), self.gfx.sheet("pond")
        self.water = Water(self.gfx)
        self.koi = Flock(11, self.rng, speed=100, margin=90)
        self.kind = self.rng.integers(0, 3, 11)
        self.size = self.rng.uniform(150, 225, 11)
        rng, n = self.rng, 12
        self.px, self.py = rng.uniform(40, W - 40, n), np.where(rng.random(n) < 0.5, rng.uniform(30, 200, n), rng.uniform(520, 690, n))
        self.pv, self.pw = np.zeros(n), np.zeros(n)
        self.pad = np.array([0, 0, 1, 1, 2, 2, 3, 3, 4, 5, 8, 7])
        self.pad_size = np.array([170, 150, 120, 130, 180, 170, 120, 110, 120, 80, 130, 44])
        self.pad_angle = rng.uniform(0, TAU, n)
        self.rain = 2.0

    def update(self, dt, room):
        f, k = room.field, self.koi
        self.water.update(dt, f)
        self.rain -= dt
        if self.rain < 0:
            self.rain = self.rng.uniform(0.7, 2.4)
            self.water.drop(self.rng.uniform(0, W), self.rng.uniform(0, H), 0.9, 1)
        speed = np.hypot(*f.velocity(k.x, k.y))
        near = f.near(k.x, k.y)
        scared = near * np.clip(speed / 160, 0, 1)
        px, py = f.push(k.x, k.y)
        ax, ay = px * scared * 9000, py * scared * 9000
        still = [b for b in room.blobs if b.speed < 90]
        if still:  # calm people attract the fish
            goal = [still[i % len(still)] for i in range(k.count)]
            dx, dy = np.array([b.x for b in goal]) - k.x, np.array([b.y for b in goal]) - k.y
            d = np.hypot(dx, dy) + 1
            pull = np.where(d > 170, 70, -90) / d
            ax, ay = ax + dx * pull, ay + dy * pull
        sx, sy, _ = k.spread(150)
        turn = np.sin(self.age * 0.5 + k.phase * 6) * 90
        ax += sx * 200 - np.sin(k.heading) * turn
        ay += sy * 200 + np.cos(k.heading) * turn
        run = scared > 0.15
        if run.any() and self.rng.random() < dt * 5:
            i = np.flatnonzero(run)[0]
            self.water.drop(k.x[i], k.y[i], 0.8)
            self.sound.play("plop")
        pace = k.steer(dt, ax, ay, top=np.where(run, 430, 96), low=36, turn=4.5)
        k.phase += dt * (0.8 + pace * 0.012)
        px, py = f.push(self.px, self.py)
        self.pv = self.pv * (1 - 0.8 * dt) + (px * 900 + np.sin(self.age * 0.2 + self.pad_angle) * 3) * dt
        self.pw = self.pw * (1 - 0.8 * dt) + (py * 900 + np.cos(self.age * 0.17 + self.pad_angle) * 3) * dt
        self.px = np.clip(self.px + self.pv * dt, 20, W - 20)
        self.py = np.clip(self.py + self.pw * dt, 20, H - 20)
        self.pad_angle += self.pv * dt * 0.004

    def draw(self, room):
        ren, k = self.ren, self.koi
        ren.draw_to(self.water.under, (0, 0, 0, 255))  # without the old picture, which would be read back first
        ren.backdrop(self.bed)
        ren.sprites(self.gfx.shadow, self.px + 26, self.py + 38, self.pad_size * 1.0, color=(10, 40, 40), alpha=0.42)
        ren.sprites(self.gfx.shadow, k.x + 24, k.y + 34, self.size * 0.95, self.size * 0.42, k.heading, color=(10, 40, 40), alpha=0.42)
        self.fish.draw(self.kind * 4 + (k.phase * 1.6 % 4).astype(int), k.x, k.y, self.size, angle=k.heading)
        ren.draw_to(None)
        self.water.draw(self.age)
        self.pads.draw(self.pad, self.px, self.py, self.pad_size, angle=self.pad_angle)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)


_REEF = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform float u_time;
void main() {
  float sway = (texture2D(t1, vec2(uv.y * 0.5 - u_time * 0.02, uv.x * 0.2)).r - 0.5) * 0.009;
  vec3 c = texture2D(t0, uv + vec2(sway, sway * 0.4)).rgb;
  vec2 p = vec2((uv.x - 0.3) / (0.5 + uv.y) * 1.2, uv.y * 0.22 + u_time * 0.004);
  float ray = texture2D(t1, vec2(p.x + u_time * 0.006, p.y)).r * texture2D(t1, vec2(p.x * 1.7 - u_time * 0.008, 0.3)).r;
  float web = texture2D(t1, uv * vec2(3.0, 2.2) + vec2(u_time * 0.01, sway * 8.0)).g;
  c += ray * (1.0 - uv.y) * vec3(0.30, 0.42, 0.36) + web * smoothstep(0.62, 1.0, uv.y) * vec3(0.20, 0.22, 0.14);
  gl_FragColor = vec4(c, 1.0);
}
"""


class CoralReef(Scene):
    id, name, category = "coral_reef", "Coral Reef", "nature"
    camera = "front"
    hint = "Say hello to the fish"
    description = "A sunlit reef full of clownfish, blue tangs and turtles that follow slow hands and dart from fast ones."
    accent = (92, 220, 230)
    music = "water"

    def build(self):
        self.bg, self.noise = self.gfx.backdrop("reef"), self.gfx.image("noise.png", repeat=True)
        self.shader, self.fish = self.ren.shader(_REEF), self.gfx.sheet("reef")
        self.kind = np.array([0] * 3 + [1] * 10 + [2] * 11)
        n = len(self.kind)
        self.school = Flock(n, self.rng, speed=110, margin=80)
        self.depth = self.rng.uniform(0.55, 1.05, n)
        self.size = np.array([230, 92, 100])[self.kind] * self.depth
        self.face = np.ones(n)
        self.bubbles = np.zeros((4, 60), np.float32)
        self.next = 0
        self.order = np.argsort(self.depth)

    def _bubble(self, x, y):
        self.bubbles[:, self.next] = x + self.rng.uniform(-24, 24), y, self.rng.uniform(12, 44), self.rng.uniform(0, TAU)
        self.next = (self.next + 1) % self.bubbles.shape[1]

    def update(self, dt, room):
        f, s = room.field, self.school
        near, (vx, vy) = f.near(s.x, s.y), f.velocity(s.x, s.y)
        fast = near * np.clip(np.hypot(vx, vy) / 260, 0, 1)
        px, py = f.push(s.x, s.y)
        same = self.kind[:, None] == self.kind
        sx, sy, d = s.spread(75)
        mates = same & (d < 260)
        count = np.maximum(mates.sum(1), 1)
        cx, cy = (mates * s.x).sum(1) / count - s.x, (mates * s.y).sum(1) / count - s.y
        mx, my = (mates * s.vx).sum(1) / count - s.vx, (mates * s.vy).sum(1) / count - s.vy
        crowd = np.where(mates.any(1) & (self.kind > 0), 1, 0)
        ax = px * fast * 9000 + sx * 420 + crowd * (cx * 0.9 + mx * 1.1) + np.cos(self.age * 0.21 + self.kind * 2.1) * 90
        ay = py * fast * 9000 + sy * 420 + crowd * (cy * 0.9 + my * 0.9) + np.sin(self.age * 0.6 + s.phase * 3) * 34 - s.vy * 0.9
        if room.blobs:
            b = min(room.blobs, key=lambda b: b.speed)
            if b.speed < 170:  # curious about slow hands
                dx, dy = b.x - s.x, b.y - s.y
                gap = np.hypot(dx, dy) + 1
                pull = np.where((gap < 420) & (gap > 130), 130, 0) / gap
                ax, ay = ax + dx * pull, ay + dy * pull
        run = fast > 0.12
        slow = np.array([55, 105, 125])[self.kind]
        pace = s.steer(dt, ax, ay, top=np.where(run, slow * 4, slow), low=slow * 0.35, turn=6)
        s.phase += dt * (0.6 + pace * 0.012)
        want = np.where(s.vx > 0, 1.0, -1.0)
        self.face += np.clip(want - self.face, -5 * dt, 5 * dt)
        if room.blobs and self.rng.random() < dt * 14:
            b = room.blobs[self.rng.integers(len(room.blobs))]
            self._bubble(b.x, b.y)
            if self.rng.random() < 0.15:
                self.sound.play("bubble")
        elif self.rng.random() < dt * 1.5:
            self._bubble(self.rng.uniform(100, W - 100), H)
        x, y, size, phase = self.bubbles
        y -= (70 + size * 2.2) * dt
        x += np.sin(self.age * 3 + phase) * 26 * dt

    def draw(self, room):
        self.ren.fullscreen(self.shader, self.bg, self.noise, u_time=self.age % 1000)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        s, o = self.school, self.order
        slope = np.clip(np.arctan2(s.vy, np.abs(s.vx) + 30), -0.6, 0.6) * np.sign(self.face)
        # A turning fish narrows and then shows its other side.
        wide = self.size * np.maximum(0.25, np.abs(self.face))
        haze = (np.array([[150, 225, 235]]) * (1 - self.depth[:, None]) + np.array([[255, 255, 255]]) * self.depth[:, None]).clip(0, 255)
        self.fish.draw(self.kind[o] * 4 + (s.phase[o] * 1.8 % 4).astype(int), s.x[o], s.y[o], wide[o], self.size[o], angle=slope[o],
                       flip=self.face[o] < 0, color=haze[o])
        x, y, size, _ = self.bubbles
        up = np.flatnonzero((size > 0) & (y > -50))
        if len(up):
            self.ren.points(self.gfx.bubble, x[up], y[up], size[up], alpha=0.85, additive=0.6)


class FireflyGlade(Scene):
    id, name, category = "firefly_glade", "Firefly Glade", "nature"
    camera = "front"
    hint = "Stand still and the fireflies come to you"
    description = "A moonlit clearing. Calm visitors collect a halo of light, quick ones send sparks flying."
    accent = (214, 246, 120)

    def build(self):
        self.bg = self.gfx.backdrop("glade")
        n, rng = 90, self.rng
        self.flies = Flock(n, rng, speed=60, margin=50)
        self.size = rng.uniform(0.6, 1.25, n)
        self.tint = np.where(rng.random((n, 1)) < 0.75, [[255, 232, 110]], [[150, 255, 190]])
        self.calm = np.zeros(n)
        self.trail = np.zeros((n, 6, 2), np.float32)
        self.trail[:, :, 0], self.trail[:, :, 1] = self.flies.x[:, None], self.flies.y[:, None]
        self.trail_in = 0.0
        self.bonus = 6.0

    def update(self, dt, room):
        f, s = room.field, self.flies
        px, py = f.push(s.x, s.y)
        fast = f.near(s.x, s.y) * np.clip(np.hypot(*f.velocity(s.x, s.y)) / 200, 0, 1)
        ax = np.cos(self.age * 0.6 + s.phase * 9) * 90 + px * fast * 11000
        ay = np.sin(self.age * 0.8 + s.phase * 7) * 90 + py * fast * 11000
        still = [b for b in room.blobs if b.speed < 110]
        held = np.zeros(s.count, bool)
        if still:
            bx, by = np.array([b.x for b in still]), np.array([b.y for b in still])
            pick = np.argmin((s.x[:, None] - bx) ** 2 + (s.y[:, None] - by) ** 2, 1)
            dx, dy = bx[pick] - s.x, by[pick] - s.y
            d = np.hypot(dx, dy) + 1
            held = d < 240
            orbit = 70 + 130 * (self.flies.phase / TAU)
            ax += dx / d * (d - orbit) * 3 - dy / d * 190
            ay += dy / d * (d - orbit) * 3 + dx / d * 190
        run = fast > 0.12
        s.steer(dt, ax, ay, top=np.where(run, 520, np.where(held, 190, 95)), low=8, drag=0.8)
        self.calm += (held - self.calm) * min(1, 2 * dt)
        self.trail_in -= dt
        if self.trail_in < 0:
            self.trail_in = 0.04
            self.trail = np.roll(self.trail, 1, 1)
        self.trail[:, 0, 0], self.trail[:, 0, 1] = s.x, s.y
        self.bonus -= dt
        if held.sum() > 45 and self.bonus < 0:
            self.bonus = 14
            self.sound.play("win")
            b = still[0]
            self.fx.word("They trust you!", b.x, b.y - 120, (230, 255, 150), 64, 2.0)
            self.fx.star(b.x, b.y, 12, 520)
        if run.any() and self.rng.random() < dt * 6:
            self.sound.play_chime(int(self.rng.integers(8)))

    def draw(self, room):
        self.background(self.bg, room)
        s = self.flies
        pulse = 0.55 + 0.45 * np.sin(self.age * 2.6 + s.phase * (1 - 0.8 * self.calm))
        light = np.clip(pulse + self.calm * 0.3, 0.12, 1)
        ren = self.ren
        tail = self.trail.shape[1]
        fade = np.repeat(light * (1 - 0.7 * self.calm), tail) * np.tile(np.linspace(0.5, 0.05, tail), s.count)
        ren.points(self.gfx.spark, self.trail[:, :, 0].ravel(), self.trail[:, :, 1].ravel(), np.repeat(self.size * 22, tail),
                   color=np.repeat(self.tint, tail, 0), alpha=fade)
        ren.points(self.gfx.glow, s.x, s.y, 150 * self.size, color=self.tint, alpha=light * (0.4 - 0.26 * self.calm))
        ren.points(self.gfx.spark, s.x, s.y, 40 * self.size, color=(255, 252, 214), alpha=light * (1 - 0.35 * self.calm))


SCENES = (Safari, LeafScatter, FlowerGarden, CrabBeach, ThinIce, FrostyWindow, KoiPond, CoralReef, FireflyGlade)
