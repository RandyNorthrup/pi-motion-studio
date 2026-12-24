"""Ball games and a robot boxing match, each with its own small physics."""

import math

import numpy as np

from ..stage import BLUE, GOLD, GREEN, RED, TAU, WHITE, Game, H, W, bounce, clamp


class Duel(Game):
    """A match of two sides. Without a second player the computer takes the right one."""

    versus = computer = True

    def update(self, dt, room):
        self.versus_people = room.players == 2
        super().update(dt, room)
        self.teams = True

    def headline(self):
        red, blue = self.points
        if red != blue and not self.versus_people:
            return ("You win!", GOLD) if red > blue else ("The computer wins!", BLUE)
        return super().headline()

    def stars(self):
        return int(self.points[0] != self.points[1])


class Soccer(Duel):
    id, name = "soccer", "Soccer"
    camera = "above"
    hint = "Red shoots to the right, blue to the left"
    description = "Kick the ball with your feet. Alone you meet a robot that wants to score as well. A second ball joins at the end."
    accent = (120, 226, 110)
    music = "sport"
    seconds = 120
    LEFT, RIGHT, TOP, BOTTOM, GOAL = 64, 1216, 57, 660, (268, 450)
    HOME, REACH = 950.0, 76  # where the robot waits, and how far away it kicks
    KEEPER = 112             # drawn size

    def build(self):
        self.bg, self.sheet, self.team = self.gfx.backdrop("pitch"), self.gfx.sheet("sport"), self.gfx.sheet("players")
        self.balls = [self._ball()]
        self.keepers, self.shuffle = [H / 2, H / 2], [0.0, 0.0]
        self.robot, self.heading, self.stride, self.kicked = np.array([self.HOME, H / 2]), math.pi, 0.0, 9.0
        self.cheer = 0.0

    def _ball(self):
        angle = self.random(0, TAU)
        return {"x": W / 2, "y": H / 2, "vx": math.cos(angle) * 60, "vy": math.sin(angle) * 60, "turn": 0.0, "wait": 0.9, "kick": 0.0}

    def start(self, room):
        self.balls = [self._ball()]
        self.robot[:] = self.HOME, H / 2

    def ambient(self, dt, room):
        self._roll(dt, room, False)

    def _run(self, dt):
        """The computer's striker gets behind the nearest ball and shoots at the left goal."""
        self.kicked += dt
        robot = self.robot
        ball = min(self.balls, key=lambda b: math.hypot(b["x"] - robot[0], b["y"] - robot[1]))
        spot = np.array([ball["x"], ball["y"]], float)
        corner = self.GOAL[0] + 34 if self.keepers[0] > H / 2 else self.GOAL[1] - 34
        aim = (self.LEFT, corner) - spot
        aim /= max(np.hypot(*aim), 1.0)
        gap = spot - robot
        far = np.hypot(*gap)
        if ball["wait"] > 0 or ball["x"] < W * 0.24 and math.hypot(ball["vx"], ball["vy"]) > 50:  # it leaves a ball in play there to the players
            goal = np.array([self.HOME, H / 2 + (spot[1] - H / 2) * 0.5])
        elif gap[0] > 12:  # it must not push the ball towards its own goal
            goal = spot + (90, 88 if gap[1] < 0 else -88)
        else:
            goal = spot - aim * 58
        # It hurries when it is behind, and takes it easy when it leads.
        pace = clamp(235 + 28 * (self.points[0] - self.points[1]), 170, 320)
        way = goal - robot
        length = np.hypot(*way)
        step = way * min(1.0, pace * dt / max(length, 1e-3))
        robot += step
        robot[0], robot[1] = clamp(robot[0], self.LEFT + 60, self.RIGHT - 40), clamp(robot[1], self.TOP + 60, self.BOTTOM - 40)
        walked = np.hypot(*step)
        self.stride += walked * 0.045
        look = aim if self.kicked < 0.3 else way if length > 20 else gap  # where it runs, or else at the ball
        self.heading += ((math.atan2(look[1], look[0]) - self.heading + math.pi) % TAU - math.pi) * min(1, (20 if self.kicked < 0.3 else 8) * dt)
        if far < self.REACH and gap[0] < 12 and ball["wait"] <= 0 and self.kicked > 0.9:
            self.kicked = 0.0
            power = self.random(600, 840) * (1 - 0.12 * clamp(self.points[1] - self.points[0], 0, 3))
            ball["vx"], ball["vy"] = aim[0] * power, aim[1] * power + self.random(-60, 60)
            self.sound.play("kick")
            self.fx.burst(ball["x"], ball["y"], (150, 230, 255), 9, 280, 24)

    def play(self, dt, room):
        if self.clock < 30 and len(self.balls) == 1:
            self.balls.append(self._ball())
            self.fx.word("Extra ball!", W / 2, H / 2 - 90, GOLD, 80, 1.8)
            self.sound.play("whistle")
        self._roll(dt, room, True)

    def _roll(self, dt, room, scoring):
        f = room.field
        self.cheer = max(0, self.cheer - dt)
        if not self.versus_people:
            self._run(dt)
        for side in (0, 1):
            ahead = min(self.balls, key=lambda b: abs(b["x"] - side * W))
            pace = 130 if self.versus_people or side else 100  # alone, the player defends as well
            near = abs(ahead["x"] - side * W) < W * 0.4
            goal = clamp(ahead["y"] if near else H / 2 + 62 * math.sin(self.age * 1.3 + side), self.GOAL[0] + 30, self.GOAL[1] - 30)
            step = clamp(goal - self.keepers[side], -pace * dt, pace * dt)
            self.keepers[side] += step
            self.shuffle[side] += abs(step) * 0.08
        for ball in list(self.balls):
            if ball["wait"] > 0:
                ball["wait"] -= dt
                continue
            ball["kick"] -= dt
            x, y = ball["x"], ball["y"]
            near = float(f.near(x, y))
            if near > 0.12:
                px, py = (float(v) for v in f.push(x, y))
                fx, fy = (float(v) for v in f.velocity(x, y))
                length = math.hypot(px, py) + 1e-4
                ball["vx"] += (px / length * near * 2300 + fx * near * 5) * dt
                ball["vy"] += (py / length * near * 2300 + fy * near * 5) * dt
                if ball["kick"] < 0 and math.hypot(fx, fy) > 200:
                    ball["kick"] = 0.35
                    self.sound.play("kick")
                    self.fx.burst(x, y, (220, 255, 200), 8, 260, 22)
            wide = y - clamp(y, self.GOAL[0] + 30, self.GOAL[1] - 30)
            if abs(ball["vx"]) > 350 and abs(x - W / 2) > 120 and (ball["vx"] > 0) == (x > W / 2):
                ball["vy"] -= wide * 9 * dt  # a hard shot that would miss bends a little towards the goal
            pace = math.hypot(ball["vx"], ball["vy"])
            limit = min(1.0, 1250 / max(pace, 1)) * (1 - 0.55 * dt)
            ball["vx"], ball["vy"] = ball["vx"] * limit, ball["vy"] * limit
            ball["x"] += ball["vx"] * dt
            ball["y"] += ball["vy"] * dt
            ball["turn"] += ball["vx"] * dt / 40
            self._walls(ball, scoring)

    def _walls(self, ball, scoring):
        r = 34
        if not self.TOP + r < ball["y"] < self.BOTTOM - r:
            ball["y"] = clamp(ball["y"], self.TOP + r, self.BOTTOM - r)
            ball["vy"] *= -0.8
            self.sound.play("clack")
        for side, line, sign in ((0, self.LEFT, 1), (1, self.RIGHT, -1)):
            keeper = line + sign * 40
            if abs(ball["x"] - keeper) < r + 14 and abs(ball["y"] - self.keepers[side]) < 40 and ball["vx"] * sign < 0:
                ball["vx"] = abs(ball["vx"]) * sign * 0.95 + sign * 160
                ball["vy"] += (ball["y"] - self.keepers[side]) * 5
                self.sound.play("bonk")
                self.fx.word("Saved!", line + sign * 130, self.keepers[side] - 60, RED if side == 0 else BLUE, 44)
            beyond = (ball["x"] - line) * sign
            if beyond < r:
                if self.GOAL[0] + 14 < ball["y"] < self.GOAL[1] - 14:
                    if beyond < -10 and scoring:
                        self._goal(ball, 1 - side)
                    elif beyond < -10:
                        ball.update(self._ball())
                else:
                    ball["x"] = line + sign * r
                    ball["vx"] = abs(ball["vx"]) * sign * 0.8
                    self.sound.play("clack")

    def _goal(self, ball, team):
        self.award(1, W / 2, H / 2 - 60, team=team, color=(RED, BLUE)[team], text="GOAL!")
        self.fx.words[-1][4:] = [130, 1.6, 1.6]
        self.fx.confetti(ball["x"], ball["y"], 70, 900)
        self.sound.play("goal")
        self.cheer = 1.0
        ball.update(self._ball())

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        for side, x in ((0, self.LEFT + 40), (1, self.RIGHT - 40)):
            y = self.keepers[side]
            gfx.draw(gfx.shadow, x + 6, y + 10, 84, 124, alpha=0.45, color=(0, 30, 0))
            self.team.draw(4 + 4 * side + int(self.shuffle[side]) % 4, x, y, self.KEEPER, angle=side * math.pi)
        if not self.versus_people:
            self._draw_robot()
        for ball in self.balls:
            grow = float(bounce(1 - ball["wait"], 0.5)) if ball["wait"] > 0 else 1.0
            gfx.draw(gfx.shadow, ball["x"] + 8, ball["y"] + 14, 92 * grow, 78 * grow, alpha=0.55, color=(0, 30, 0))
            self.sheet.draw(0, ball["x"], ball["y"], 78 * grow, angle=ball["turn"])

    def _draw_robot(self):
        gfx, (x, y) = self.gfx, self.robot
        lunge = math.sin(min(self.kicked / 0.3, 1) * math.pi) * 20
        x, y = x + math.cos(self.heading) * lunge, y + math.sin(self.heading) * lunge
        gfx.draw(gfx.shadow, x + 8, y + 14, 142, 142, alpha=0.5, color=(0, 30, 0))
        self.team.draw(int(self.stride) % 4, x, y, 146, angle=self.heading)


class AirHockey(Duel):
    id, name = "air_hockey", "Air Hockey"
    camera = "above"
    hint = "Your hand is the mallet. Red left, blue right"
    description = "The fast one from the arcade. Play against the computer or a friend on the other half."
    accent = (120, 200, 255)
    music = "sport"
    seconds = 100
    LEFT, RIGHT, TOP, BOTTOM, GOAL = 62, 1218, 62, 656, (262, 458)
    PUCK, MALLET = 33, 58

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("rink"), self.gfx.sheet("sport")
        self.mallets = np.array([[250.0, H / 2], [W - 250.0, H / 2]])
        self.speeds = np.zeros((2, 2))
        self.trail = []
        self._serve(0)

    def _serve(self, side):
        self.puck = np.array([W / 2 + (-150 if side == 0 else 150), H / 2 + self.random(-90, 90)])
        self.motion, self.wait, self.stuck = np.zeros(2), 0.8, 0.0
        self.trail.clear()

    def start(self, room):
        self._serve(0)

    def _steer(self, dt, room, demo):
        for side in (0, 1):
            mine = [b for b in room.blobs if (b.x > W / 2) == bool(side)]
            place = self.mallets[side]
            if not demo and mine and (side == 0 or self.versus_people):
                blob = min(mine, key=lambda b: math.hypot(b.x - self.puck[0], b.y - self.puck[1]) - b.speed * 0.4)
                goal, rate = np.array([blob.x, blob.y]), 20.0
            else:
                rate = 6.5
                home = W - 210 if side else 210
                coming = (self.puck[0] > W / 2) == bool(side)
                goal = self.puck - self.motion * 0.02 + (40 if side else -40, 0) if coming else np.array([home, H / 2 + (self.puck[1] - H / 2) * 0.55])
                if coming and np.hypot(*(self.puck - place)) < 150:
                    goal, rate = self.puck + (-30 if side else 30, 0), 9.0
            low, high = (W / 2 + self.MALLET, self.RIGHT - self.MALLET) if side else (self.LEFT + self.MALLET, W / 2 - self.MALLET)
            goal = np.array([clamp(goal[0], low, high), clamp(goal[1], self.TOP + self.MALLET, self.BOTTOM - self.MALLET)])
            step = (goal - place) * min(1, rate * dt)
            if side and not self.versus_people:  # the computer has a speed limit
                length = np.hypot(*step)
                step *= min(1, 640 * dt / max(length, 1e-3))
            place += step
            self.speeds[side] = self.speeds[side] * 0.5 + step / max(dt, 1e-3) * 0.5

    def ambient(self, dt, room):
        self._steer(dt, room, True)
        self._slide(dt, False)

    def play(self, dt, room):
        self._steer(dt, room, False)
        self._slide(dt, True)

    def _slide(self, dt, scoring):
        if self.wait > 0:
            self.wait -= dt
            return
        puck, motion = self.puck, self.motion
        for _ in range(3):
            puck += motion * dt / 3
            for place, speed in zip(self.mallets, self.speeds, strict=True):
                gap = puck - place
                d = np.hypot(*gap)
                reach = self.PUCK + self.MALLET
                if d < reach:
                    normal = gap / max(d, 1e-3)
                    puck[:] = place + normal * reach
                    into = (motion - speed) @ normal
                    if into < 0:
                        motion -= 1.85 * into * normal
                        self.fx.burst(*(place + normal * self.MALLET), (255, 250, 180), 7, 260, 22)
                        self.sound.play("clack")
            r = self.PUCK
            if not self.TOP + r < puck[1] < self.BOTTOM - r:
                puck[1] = clamp(puck[1], self.TOP + r, self.BOTTOM - r)
                motion[1] *= -0.94
                self.sound.play("clack")
            in_goal = self.GOAL[0] < puck[1] < self.GOAL[1]
            for side, line, sign in ((0, self.LEFT, 1), (1, self.RIGHT, -1)):
                beyond = (puck[0] - line) * sign
                if beyond < r and not in_goal:
                    puck[0] = line + sign * r
                    motion[0] = abs(motion[0]) * sign * 0.94
                    self.sound.play("clack")
                elif beyond < -20:
                    if scoring:
                        team = 1 - side
                        self.award(1, W / 2, H / 2 - 60, team=team, color=(RED, BLUE)[team], text="GOAL!")
                        self.fx.words[-1][4:] = [130, 1.4, 1.4]
                        self.fx.confetti(puck[0], puck[1], 60, 900)
                        self.sound.play("goal")
                    self._serve(side)
                    return
        pace = np.hypot(*motion)
        motion *= min(1.0, 1500 / max(pace, 1)) * (1 - 0.12 * dt)
        self.stuck = self.stuck + dt if pace < 40 else 0.0
        if self.stuck > 2.5:  # nobody can reach it: let it drift to the middle
            motion += (np.array([W / 2, H / 2]) - puck) * 0.6
            self.stuck = 0.0
        self.trail.append((*puck, 1.0))
        self.trail = [(x, y, a - dt * 4) for x, y, a in self.trail if a > dt * 4]

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        if self.trail:
            t = np.array(self.trail)
            self.ren.points(gfx.glow, t[:, 0], t[:, 1], 110 * t[:, 2], color=(255, 196, 40), alpha=0.35 * t[:, 2], additive=0.0)
        grow = float(bounce(0.8 - self.wait, 0.5)) if self.wait > 0 else 1.0
        x, y = self.puck
        gfx.draw(gfx.shadow, x + 5, y + 9, 88 * grow, alpha=0.4, color=(20, 40, 90))
        self.sheet.draw(3, x, y, 92 * grow)
        for side, (x, y) in enumerate(self.mallets):
            gfx.draw(gfx.shadow, x + 9, y + 16, 156, 148, alpha=0.5, color=(20, 40, 90))
            self.sheet.draw(1 + side, x, y, 128)


def score_card(rolls):
    """(marks, total, closed) of every bowling frame begun, and the score so far.

    The total of a frame is None while a strike or spare waits for the next throws to count.
    """
    frames, at, score = [], 0, 0
    for n in range(10):
        if at >= len(rolls):
            break
        strike = rolls[at] == 10
        bonus = strike or sum(rolls[at:at + 2]) == 10
        size = (3 if bonus else 2) if n == 9 else 1 if strike else 2
        own, counted = rolls[at:at + size], rolls[at:at + (3 if bonus else 2)]
        score += sum(counted)
        marks, standing = "", 10
        for pins in own:
            if pins == standing:
                marks += "X" if marks[-1:] in ("", "X", "/") else "/"
                standing = 10
            else:
                marks += str(pins or "-")
                standing -= pins
        frames.append((marks, score if len(counted) == (3 if bonus else 2) else None, len(own) == size))
        at += size
    return frames, score


class Bowling(Game):
    id, name = "bowling", "Bowling"
    camera = "front"
    hint = "Move to aim, swing forward to bowl"
    description = "Ten frames with the real rules for strikes and spares, alone or two teams in turn. Aim by moving, then swing."
    accent = (255, 170, 90)
    music = "sport"
    versus = True
    seconds = 160       # plenty for ten frames, twice that for two teams
    medals = (70, 110, 160)
    noun = "points"
    # Perspective of the painted lane: rows above this line are the far wall.
    HORIZON, DEPTH = 247.0, 473.0
    HEAD, BACK = 4.1, 6.0

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("lane"), self.gfx.sheet("bowling")
        self.aim = 0.0
        self.rolls, self.turn = [[], []], 0
        self._keep_card()
        self._rack()

    def _rack(self):
        spots = [((k - row / 2) * 0.305, row * 0.264) for row in range(4) for k in range(row + 1)]
        self.pins = np.array([(x, y, 0.0, 0.0) for x, y in spots])
        self.fallen, self.gone = np.full(10, -1.0), 0
        self.lean = np.zeros(10)
        self.drop = 0.7
        self.ball, self.rest = None, 0.0

    def start(self, room):
        self.rolls, self.turn = [[], []], 0
        self._keep_card()
        if self.teams:
            self.clock = 2.0 * self.seconds
        self._rack()

    def _keep_card(self):
        """Work out the score card. It only changes after a throw."""
        self.cards = [score_card(rolls)[0] for rolls in self.rolls]
        self.kept_card = None

    def place(self, x, z):
        """Screen position and scale of a point on the lane: x in meters, z in depth units."""
        scale = 1 / z
        return W / 2 + x / 0.527 * self.DEPTH * 1.62 * scale, self.HORIZON + self.DEPTH * scale, scale

    def deck(self, y):
        """Depth of a place among the pins, y meters behind the first pin."""
        return self.HEAD + y / 0.792 * (self.BACK - self.HEAD)

    def ambient(self, dt, room):
        self.aim += (0.3 * math.sin(self.age) - self.aim) * min(1, 3 * dt)
        self._tumble(dt)

    def play(self, dt, room):
        self.drop = max(0, self.drop - dt)
        # Small steps of nearly the same length, or a slow frame would leave more pins standing.
        steps = max(1, math.ceil(dt * 120 - 0.01))
        for _ in range(steps):
            self._tumble(dt / steps)
            if self.ball:
                self._bowl(dt / steps)
        if self.ball is None:
            if self.rest > 0:
                self.rest -= dt
                if self.rest <= 0:
                    self._next()
                return
            if room.blobs:
                blob = max(room.blobs, key=lambda b: b.y + b.speed * 0.3)
                want = clamp((blob.x - W / 2) / 520, -1, 1) * 0.42
                self.aim += (want - self.aim) * min(1, 9 * dt)
                if self.drop <= 0 and blob.speed > 480 and (blob.vy < -300 or room.view_mode != "floor" and blob.speed > 900):
                    self.ball = [self.aim, 1.12, clamp(blob.vx / 5200, -0.11, 0.11), 3.4 + min(2.2, blob.speed / 700), 0.0]
                    self.sound.play("roll")

    def _bowl(self, dt):
        ball = self.ball
        for _ in range(2):
            step = dt / 2
            ball[1] += ball[3] * step
            ball[0] += ball[2] * ball[3] * step
            ball[4] += ball[3] * step * 5
            if abs(ball[0]) > 0.47:
                ball[0] = clamp(ball[0], -0.47, 0.47)
                ball[2] *= -0.5
            if ball[1] < self.HEAD - 0.6:
                continue
            y = (ball[1] - self.HEAD) * 0.792 / (self.BACK - self.HEAD)
            gap = self.pins[:, :2] - (ball[0], y)
            d = np.hypot(gap[:, 0], gap[:, 1])
            for i in np.flatnonzero((d < 0.168) & (self.fallen < 0.05)):
                normal = gap[i] / max(d[i], 1e-3)
                power = max(0.8, normal[1]) * ball[3] * 0.9
                self.pins[i, 2:] += normal * power
                self._hit(i)
                ball[2] -= normal[0] * 0.05
        if ball[1] > self.BACK + 0.8:
            self.ball = None
            self.rest = 1.7
            rolls = self.rolls[self.turn]
            pins = int((self.fallen >= 0).sum()) - self.gone
            self.gone += pins
            rolls.append(pins)
            self._keep_card()
            mark = self.cards[self.turn][-1][0][-1]
            strike, spare = mark == "X", mark == "/"
            if pins:
                gain = score_card(rolls)[1] - self.points[self.turn]
                self.award(gain, W / 2, 246, team=self.turn, text="STRIKE!" if strike else "SPARE!" if spare else f"+{pins}")
            else:
                self.fx.word("So close!", W / 2, 246, (220, 220, 255), 60)
            if strike or spare:
                self.fx.words[-1][4:] = [130, 1.8, 1.8]
                self.fx.confetti(W / 2, 260, 80, 900)
                self.fx.star(W / 2, 260, 10, 600)
                self.sound.play("win")

    def _next(self):
        """Set up the next throw, hand over to the other team, or end the round."""
        card = self.cards[self.turn]
        if card[-1][2]:
            if self.teams:
                self.turn = 1 - self.turn
            card = self.cards[self.turn]
            if len(card) == 10 and card[-1][2]:
                self.finish()
                return
            self._rack()
        elif self.gone == 10:
            self._rack()

    def _hit(self, i):
        if self.fallen[i] < 0:
            self.fallen[i] = 0
            self.lean[i] = clamp(self.pins[i, 2] * 0.8, -1, 1) or self.random(-0.6, 0.6)
            self.sound.play("pins")

    def _tumble(self, dt):
        """Falling pins slide on and knock over their neighbors."""
        down = self.fallen >= 0
        self.fallen[down] += dt
        moving = np.flatnonzero(down & (self.fallen < 0.8))
        self.pins[:, :2] += self.pins[:, 2:] * dt
        self.pins[:, 2:] *= max(0, 1 - 3.2 * dt)
        for i in moving:
            gap = self.pins[:, :2] - self.pins[i, :2]
            d = np.hypot(gap[:, 0], gap[:, 1])
            for j in np.flatnonzero((d < 0.178) & (self.fallen < 0)):  # a fallen pin sweeps a wide space
                normal = gap[j] / max(d[j], 1e-3)
                push = float(self.pins[i, 2:] @ normal)
                if push > 0.35:
                    self.pins[j, 2:] += normal * push * 0.8
                    self._hit(j)

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        ball_z = self.ball[1] if self.ball else 0
        order = np.argsort(-self.pins[:, 1])
        drawn = False
        for i in order:
            z = self.deck(self.pins[i, 1])
            if self.ball and not drawn and ball_z > z:
                self._draw_ball()
                drawn = True
            age = self.fallen[i]
            if age > 1.1:
                continue
            x, y, scale = self.place(self.pins[i, 0], max(z, 1.2))
            size = 430 * scale
            fall = min(1.0, max(age, 0) * 3.2)
            angle = self.lean[i] * 1.6 * fall
            lift = self.drop * 260 if age < 0 else math.sin(fall * math.pi) * 26
            alpha = 1.0 if age < 0.6 else 1 - (age - 0.6) * 2
            gfx.draw(gfx.shadow, x + 3, y + 1, size * 0.52, size * 0.15, alpha=0.5 * alpha, color=(40, 16, 0))
            base = size * 0.48
            self.sheet.draw(0, x + math.sin(angle) * base, y - math.cos(angle) * base - lift, size, angle=angle, alpha=alpha)
        if self.ball and not drawn:
            self._draw_ball()
        if self.ball is None and self.rest <= 0:
            x, y, scale = self.place(self.aim, 1.2)
            for k in range(1, 9):  # dotted line of aim
                dx, dy, s = self.place(self.aim * (1 - k * 0.03), 1.2 + k * 0.34 + self.age % 0.5 * 0.68)
                gfx.draw(gfx.disc, dx, dy, 34 * s, 20 * s, color=GOLD, alpha=0.8 - k * 0.08)
            self._ball_at(x, y, scale, self.age)

    def _draw_ball(self):
        x, y, scale = self.place(self.ball[0], self.ball[1])
        self._ball_at(x, y, scale, self.ball[4])

    def _ball_at(self, x, y, scale, turn):
        size = 236 * scale
        self.gfx.draw(self.gfx.shadow, x + 4, y + 2, size * 1.12, size * 0.34, alpha=0.6, color=(40, 16, 0))
        self.sheet.draw(1, x, y - size * 0.46, size, angle=turn)

    def hud(self):
        super().hud()
        if self.kept_card is None:
            self.kept_card = self.ren.keep(self._draw_card)
        else:
            self.ren.repeat(self.kept_card)
        standing = self.fallen < 0
        top = 100 if self.teams else 15
        self.gfx.plate(W - 100, top + 62, 160, 124, self.dark(), 0.88, 30)
        k = 0
        for row in range(4):
            for c in range(row + 1):
                self.gfx.draw(self.gfx.disc, W - 100 + (c - row / 2) * 33, top + 104 - row * 27, 23, color=(250, 248, 255) if standing[k] else (90, 74, 126))
                k += 1
        if self.teams and self.ball is None and self.rest <= 0:
            color = (RED, BLUE)[self.turn]
            self.gfx.plate(W / 2, H - 34, 330, 50, color, 0.95, 25)
            self.gfx.text(("Red team, your turn!", "Blue team, your turn!")[self.turn], W / 2, H - 34, 30, fit=300)

    def _draw_card(self):
        """Ten boxes with the marks and the running total, one row for each team."""
        gfx, wide = self.gfx, 82
        for team in range(1 + self.teams):
            y, color = 112 + 58 * team, (RED, BLUE)[team] if self.teams else self.dark()
            card = self.cards[team]
            now = len(card) - 1 if card and not card[-1][2] else len(card)
            gfx.plate(W / 2, y, wide * 10 + 16, 54, color, 0.9, 18)
            for n in range(10):
                x = W / 2 + (n - 4.5) * wide
                mine = n == now and team == self.turn
                gfx.rect(x - wide / 2 + 2, y - 23, wide - 4, 46, WHITE if mine else (20, 10, 44), 0.30 if mine else 0.38)
                if n < len(card):
                    marks, total, _ = card[n]
                    gfx.text(" ".join(marks), x, y - 11, 22, GOLD, edge=None)
                    if total is not None:
                        gfx.text(total, x, y + 10, 26, edge=None)
                else:
                    gfx.text(n + 1, x, y, 22, (190, 178, 224), edge=None)


class Pinball(Game):
    id, name = "pinball", "Cosmic Pinball"
    camera = "above"
    hint = "Move left or right to swing that flipper"
    description = "A pinball table the size of a wall. Movement on the left or right half swings the flipper there."
    accent = (190, 140, 255)
    music = "sport"
    seconds = 100
    medals = (150, 350, 700)
    # x, y, radius, cell of the pinball sheet
    BUMPERS = ((470, 210, 62, 0), (640, 140, 62, 1), (810, 210, 62, 2), (640, 300, 56, 6))
    STARS = ((300, 170), (980, 170), (230, 330), (1050, 330))
    WALLS = ((60, 420, 440, 616), (W - 60, 420, W - 440, 616))  # slopes that lead to the flippers
    PIVOTS, LENGTH, RADIUS = ((450, 622), (W - 450, 622)), 152, 21

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("pinball"), self.gfx.sheet("pinball")
        self.angle, self.spin = np.array([0.42, 0.42]), np.zeros(2)
        self.glow, self.lit = np.zeros(len(self.BUMPERS)), np.zeros(len(self.STARS))
        self.star_flash = np.zeros(len(self.STARS))
        self.balls, self.wait = [], 0.4

    def start(self, room):
        self.balls, self.wait = [], 0.2
        self.lit[:] = 0

    def _launch(self):
        self.balls.append([W / 2 + self.random(-260, 260), 74.0, self.random(-160, 160), 60.0, 0.0])
        self.sound.play("whoosh")

    def ambient(self, dt, room):
        self._table(dt, [math.sin(self.age * 2 + k * 2) > 0.8 for k in (0, 1)])

    def play(self, dt, room):
        f = room.field
        speed = np.hypot(f.flow[:, :, 0], f.flow[:, :, 1]) * f.occupied
        self._table(dt, [float((half > 260).mean()) > 0.006 for half in (speed[:, :80], speed[:, 80:])])

    def _table(self, dt, up):
        self.glow = np.maximum(0, self.glow - 3 * dt)
        self.star_flash = np.maximum(0, self.star_flash - 2 * dt)
        if not self.balls:
            self.wait -= dt
            if self.wait < 0:
                self._launch()
                self.wait = 0.8
        for side in (0, 1):
            want = -0.55 if up[side] else 0.42
            if up[side] and self.angle[side] > 0.35:
                self.sound.play("flip")
            before = self.angle[side]
            self.angle[side] += clamp(want - before, -13 * dt, 9 * dt)
            self.spin[side] = (self.angle[side] - before) / max(dt, 1e-3)
        for ball in list(self.balls):
            for _ in range(5):
                self._step(ball, dt / 5)
            if ball[1] > H + 40:
                self.balls.remove(ball)

    def _step(self, ball, dt):
        ball[3] += 760 * dt
        pace = math.hypot(ball[2], ball[3])
        if pace > 1500:
            ball[2], ball[3] = ball[2] * 1500 / pace, ball[3] * 1500 / pace
        ball[0] += ball[2] * dt
        ball[1] += ball[3] * dt
        ball[4] += ball[2] * dt / self.RADIUS
        r = self.RADIUS
        if not 52 + r < ball[0] < W - 52 - r:
            ball[0] = clamp(ball[0], 52 + r, W - 52 - r)
            ball[2] *= -0.82
        if ball[1] < 48 + r:
            ball[1], ball[3] = 48 + r, abs(ball[3]) * 0.8
        for i, (x, y, size, _) in enumerate(self.BUMPERS):
            if self._bounce(ball, x, y, size + r, 1.0, 560):
                self.glow[i] = 1
                self.award(5)
                self.fx.word("+5", x, y - 60, GOLD, 40, 0.6)
                self.fx.ring(x, y, (255, 240, 200), 240, 0.35)
                self.sound.play("bumper")
        for i, (x, y) in enumerate(self.STARS):
            if self._bounce(ball, x, y, 40 + r, 0.9, 260):
                self.star_flash[i] = 1
                if not self.lit[i]:
                    self.lit[i] = 1
                    self.award(10, x, y - 50)
                    self.sound.play_chime(2 + int(self.lit.sum()))
                if self.lit.all():
                    self.lit[:] = 0
                    self.award(50, W / 2, H / 2, text="MULTIBALL!  +50")
                    self.fx.confetti(W / 2, 200, 70, 900)
                    self.sound.play("win")
                    for _ in range(min(2, 4 - len(self.balls))):
                        self._launch()
        for x0, y0, x1, y1 in self.WALLS:
            self._segment(ball, x0, y0, x1, y1, 14, 0.45, 0.0, 0.0)
        for side, (x, y) in enumerate(self.PIVOTS):
            sign = 1 if side == 0 else -1
            a = self.angle[side]
            self._segment(ball, x, y, x + sign * math.cos(a) * self.LENGTH, y + math.sin(a) * self.LENGTH, 17, 0.35, self.spin[side], sign)

    def _bounce(self, ball, x, y, reach, keep, kick):
        dx, dy = ball[0] - x, ball[1] - y
        d = math.hypot(dx, dy)
        if d >= reach:
            return False
        nx, ny = dx / max(d, 1e-3), dy / max(d, 1e-3)
        ball[0], ball[1] = x + nx * reach, y + ny * reach
        into = ball[2] * nx + ball[3] * ny
        if into >= 0:
            return False
        ball[2] -= (1 + keep) * into * nx
        ball[3] -= (1 + keep) * into * ny
        out = ball[2] * nx + ball[3] * ny
        if out < kick:
            ball[2] += (kick - out) * nx
            ball[3] += (kick - out) * ny
        return True

    def _segment(self, ball, x0, y0, x1, y1, thick, keep, spin, sign):
        ex, ey = x1 - x0, y1 - y0
        t = clamp(((ball[0] - x0) * ex + (ball[1] - y0) * ey) / (ex * ex + ey * ey))
        px, py = x0 + ex * t, y0 + ey * t
        dx, dy = ball[0] - px, ball[1] - py
        d = math.hypot(dx, dy)
        reach = self.RADIUS + thick
        if d >= reach:
            return
        nx, ny = dx / max(d, 1e-3), dy / max(d, 1e-3)
        ball[0], ball[1] = px + nx * reach, py + ny * reach
        # Speed of the flipper surface at the contact point.
        sx, sy = -(py - y0) * spin * sign, (px - x0) * spin * sign
        into = (ball[2] - sx) * nx + (ball[3] - sy) * ny
        if into < 0:
            ball[2] -= (1 + keep) * into * nx
            ball[3] -= (1 + keep) * into * ny

    def draw(self, room):
        self.background(self.bg, room)
        gfx = self.gfx
        for x0, y0, x1, y1 in self.WALLS:
            gfx.line(x0, y0 + 10, x1, y1 + 10, (10, 0, 30), 0.4, 30)
            gfx.line(x0, y0, x1, y1, (120, 96, 210), 1, 28)
            gfx.line(x0, y0 - 6, x1, y1 - 6, (196, 180, 255), 1, 7)
            gfx.draw(gfx.disc, x1, y1, 28, color=(120, 96, 210))
        for i, (x, y) in enumerate(self.STARS):
            on = self.lit[i]
            size = 104 * (1 + 0.25 * self.star_flash[i])
            if on:
                gfx.draw(gfx.glow, x, y, 250, color=GOLD, alpha=0.5 + 0.2 * math.sin(self.age * 5 + i), additive=True)
            self.sheet.draw(5, x, y, size, color=WHITE if on else (150, 140, 190), angle=math.sin(self.age + i) * 0.1)
        for i, (x, y, size, cell) in enumerate(self.BUMPERS):
            hot = self.glow[i]
            gfx.draw(gfx.shadow, x + 8, y + 14, size * 2.6, alpha=0.5, color=(10, 0, 30))
            self.sheet.draw(cell, x, y, size * 2.15 * (1 + 0.16 * hot))
            if hot > 0:
                gfx.draw(gfx.glow, x, y, size * 4.4, alpha=hot * 0.8, additive=True)
        for side, (x, y) in enumerate(self.PIVOTS):
            sign = 1 if side == 0 else -1
            a = self.angle[side] * sign
            width = self.LENGTH * 1.36
            cx, cy = x + sign * math.cos(self.angle[side]) * self.LENGTH * 0.46, y + math.sin(self.angle[side]) * self.LENGTH * 0.46
            gfx.draw(gfx.shadow, cx + 5, cy + 12, width, 62, angle=a, alpha=0.5, color=(10, 0, 30))
            self.sheet.draw(4, cx, cy, width, angle=a, flip=side == 1)
        for x, y, _, _, turn in self.balls:
            gfx.draw(gfx.shadow, x + 6, y + 10, self.RADIUS * 2.7, alpha=0.6, color=(10, 0, 30))
            self.sheet.draw(3, x, y, self.RADIUS * 2.3, angle=math.sin(turn) * 0.2)


class RobotBoxing(Duel):
    id, name = "robot_boxing", "Robot Boxing"
    camera = "front"
    hint = "Punch the air! Hold your hands up to block"
    description = "Two toy robots in the ring. Punch, block with raised hands, and land three in a row for a mega punch."
    accent = (255, 110, 110)
    music = "sport"
    seconds = 90
    PLACE = ((410, 470), (870, 470))

    def build(self):
        self.bg, self.sheet = self.gfx.backdrop("ring"), self.gfx.sheet("robots")
        self.health, self.shown = [100.0, 100.0], [100.0, 100.0]
        self.punch = [[9.0, 9.0], [9.0, 9.0]]  # seconds since each glove was thrown
        self.landed = [[True, True], [True, True]]
        self.hurt, self.down = [0.0, 0.0], [0.0, 0.0]
        self.cool, self.brain, self.hand = [0.0, 0.0], 1.0, [0, 0]
        self.guard, self.lift, self.combo = [0.0, 0.0], [0.0, 0.0], [0, 0]
        self.plan = 0.0  # time until the computer's punch, which it shows beforehand

    def start(self, room):
        self.health[:], self.down[:] = [100.0, 100.0], [0.0, 0.0]
        self.guard[:], self.combo[:], self.plan = [0.0, 0.0], [0, 0], 0.0

    def ambient(self, dt, room):
        self._robots(dt, [self.rng.random() < dt * 0.8, self.rng.random() < dt * 0.8], False)

    def play(self, dt, room):
        fists = [False, False]
        for blob in room.blobs:
            side = int(blob.x > W / 2)
            if side == 0 or self.versus_people or blob.x < W * 0.6:
                mine = side if self.versus_people else 0
                if blob.speed > 420:
                    fists[mine] = True
                elif blob.y < H * 0.36 and blob.speed < 240:
                    self.guard[mine] = 0.2
        if not self.versus_people:
            self._think(dt, fists)
        self._robots(dt, fists, True)

    def _think(self, dt, fists):
        """The computer winds up in plain sight before it punches, and sometimes blocks."""
        if self.plan > 0:
            self.plan -= dt
            fists[1] = self.plan <= 0
            return
        self.brain -= dt
        if self.brain < 0:
            self.brain = self.random(0.15, 1.05) * (0.75 + 0.4 * self.clock / self.seconds)
            if self.rng.random() < 0.22:
                self.guard[1] = 0.7
            else:
                self.plan = 0.45

    def _robots(self, dt, fists, scoring):
        for side in (0, 1):
            other = 1 - side
            self.cool[side] -= dt
            self.hurt[side] = max(0, self.hurt[side] - 3 * dt)
            self.guard[side] = 0.0 if fists[side] else max(0.0, self.guard[side] - dt)
            self.lift[side] += ((self.guard[side] > 0) - self.lift[side]) * min(1, 14 * dt)
            self.shown[side] += (self.health[side] - self.shown[side]) * min(1, 6 * dt)
            if self.down[side] > 0:
                self.down[side] += dt
                if self.down[side] > 2.6:
                    self.down[side], self.health[side] = 0.0, 100.0
                continue
            for k in (0, 1):
                self.punch[side][k] += dt
                if self.punch[side][k] > 0.11 and not self.landed[side][k]:
                    self.landed[side][k] = True
                    self._land(side, other, scoring)
            if fists[side] and self.cool[side] <= 0 and self.down[other] == 0:
                k = self.hand[side] = 1 - self.hand[side]
                self.punch[side][k], self.landed[side][k], self.cool[side] = 0.0, False, 0.24
                self.sound.play("swing")

    def _land(self, side, other, scoring):
        x, y = self.PLACE[other]
        spot = (x + (-50 if other else 50), y - 130)
        if self.guard[other] > 0 or min(self.punch[other]) < 0.16:
            self.combo[side] = 0
            self.fx.word("Blocked!" if self.guard[other] > 0 else "Clang!", W / 2, 250, (210, 224, 255), 60, 0.6)
            self.sound.play("clack")
            return
        self.combo[side], self.combo[other] = (self.combo[side] + 1) % 3, 0
        mega = scoring and self.combo[side] == 0  # the third hit in a row
        self.hurt[other] = 1.0
        self.fx.burst(*spot, GOLD, 34 if mega else 14, 760 if mega else 460, 44 if mega else 36)
        self.fx.ring(*spot, GOLD if mega else WHITE, 420 if mega else 180, 0.4 if mega else 0.25)
        self.sound.play("punch")
        if not scoring:
            return
        if mega:
            self.fx.word("Mega punch!", x, 250, GOLD, 72, 0.9)
            self.sound.play("bonk")
        self.health[other] -= self.random(17, 23) if mega else self.random(6, 11)
        if self.health[other] <= 0:
            self.health[other], self.down[other] = 0.0, 0.01
            self.award(1, x, 170, team=side, color=(RED, BLUE)[side], text="K.O.!")
            self.fx.words[-1][4:] = [130, 1.8, 1.8]
            self.fx.star(x, y - 180, 14, 700)
            self.sound.play("ko")

    def draw(self, room):
        self.background(self.bg, room)
        for side in (0, 1):
            self._robot(side)

    def _robot(self, side):
        gfx, (x, y), sign = self.gfx, self.PLACE[side], 1 if side == 0 else -1
        row = side * 3
        hurt, down = self.hurt[side], self.down[side]
        bob = math.sin(self.age * 4 + side * 2) * 7
        x -= sign * hurt * 34
        attack = max(math.sin(min(p / 0.26, 1) * math.pi) for p in self.punch[side])
        x += sign * attack * 26
        gfx.draw(gfx.shadow, x, y + 152, 330, 70, alpha=0.55, color=(0, 20, 30))
        spring = 0.0
        if down > 0:
            spring = float(bounce(down, 0.6)) * 130 * clamp((2.6 - down) * 3)
            for k in range(7):  # the head jumps up on its spring
                gfx.draw(gfx.ring, x, y - 78 - spring * k / 7, 66, 28, color=(214, 220, 236))
        tint = (255, 255, 255) if hurt < 0.5 else (255, 190, 190)
        self.sheet.draw(row + 1, x, y + 20 + bob * 0.4, 300, color=tint)
        self.sheet.draw(row, x - sign * hurt * 16, y - 150 - spring + bob, 226, angle=-sign * hurt * 0.35 + math.sin(down * 9) * 0.2 * (down > 0), color=tint)
        for k in (0, 1):
            p = self.punch[side][k]
            out = math.sin(min(p / 0.26, 1) * math.pi) if p < 0.26 else 0.0
            gx = x + sign * (96 + k * 24 + out * 270) - (1 - k) * sign * 150 * (1 - out)
            gy = y - 14 - out * 110 + bob * (1 if k else -1) + down * 30
            cover = self.lift[side] * (1 - out)  # both gloves in front of the face
            gx += (x + sign * (70 * k + 10) - gx) * cover
            gy += (y - 84 - gy) * cover
            if side and self.plan > 0 and k != self.hand[1]:
                gx += 34 * (1 - self.plan / 0.45)
                gfx.draw(gfx.glow, gx, gy, 300, color=GOLD, alpha=0.9, additive=True)
            self.sheet.draw(row + 2, gx, gy, 148 + out * 40, angle=sign * out * 1.1, flip=side == 1)

    def hud(self):
        super().hud()
        for side in (0, 1):
            x, color = (330, RED) if side == 0 else (W - 330, BLUE)
            width = 268
            self.gfx.plate(x + (92 if side == 0 else -92), 116, width + 18, 34, self.dark(), 0.9, 17)
            fill = width * self.shown[side] / 100
            if fill > 6:
                left = x + (92 if side == 0 else -92) - width / 2
                center = left + fill / 2 if side == 0 else left + width - fill / 2
                self.gfx.plate(center, 116, fill, 20, GREEN if self.shown[side] > 45 else GOLD if self.shown[side] > 20 else color, 1.0, 10)


SCENES = (Soccer, AirHockey, Bowling, Pinball, RobotBoxing)
