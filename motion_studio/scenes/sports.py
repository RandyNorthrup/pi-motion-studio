"""Full-Featured Production Sports Games — Real optical-flow velocity, 2D rigid-body physics,
full match structures, rounds, official scoring, 1P vs CPU & 2P Versus, and Championship Scorecards!

1. Stadium Soccer (Full First-to-5 Match, Animated Foosball Player Characters, 1P vs CPU & 2P Versus)
2. Neon Air Hockey (Full First-to-7 Match, Speedometer, Rally Counter, 1P vs CPU & 2P Versus)
3. Rock 'Em Sock 'Em Robots (Best-of-3 Championship, Telescoping Fists, Spring Pop-Off Head KO, 1P & 2P)
4. Glass Marbles Tournament (3-Stage Championship Racks, Heavy King Marble, Par Timer & Star Rating)
5. 10-Pin Pro Bowling (Official 10-Frame Scoreboard, True Strike/Spare Bonus Math, 1P & 2P Alternating)
6. Reflex Boxing Championship (3-Round Bout, Combo & Accuracy Stats, 1P Solo & 2P Split-Ring Versus)
7. Neon Arcade Pinball (3-Ball Cabinet, Ball Save, 1x-5x Multiplier, Extra Ball & Multiball Jackpot)
"""

import math
import random
import numpy as np
import pygame

from ..vision import SCREEN_W, SCREEN_H, sample_flow_at, split_player_blobs
from .base import BaseScene


# ==============================================================================
# 1. STADIUM SOCCER (Full First-to-5 Match — Animated Foosball Player Characters!)
# ==============================================================================

class SoccerScene(BaseScene):
    id = "soccer"
    name = "Stadium Soccer"
    category = "sports"
    accent = (52, 211, 153)
    description = "Full first-to-5 soccer match with animated foosball player characters — 1P vs CPU or 2P Versus!"

    WIN_GOALS = 5

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("soccer", self._build_pitch_tex)
        self.ball_r = 35.0
        self.goal_top = 262.0
        self.goal_bot = 462.0
        self.left_line = 96.0
        self.right_line = SCREEN_W - 96.0
        self.top_line = 58.0
        self.bot_line = SCREEN_H - 52.0
        self.mid_y = (self.top_line + self.bot_line) * 0.5
        self._start_match()

    def _build_pitch_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        stripe_w = 80
        for i in range(0, SCREEN_W, stripe_w):
            col = (34, 118, 56) if (i // stripe_w) % 2 == 0 else (28, 104, 49)
            pygame.draw.rect(s, col, (i, 0, stripe_w, SCREEN_H))
        rng = np.random.default_rng(11)
        arr = pygame.surfarray.pixels3d(s)
        noise = rng.integers(-6, 7, size=(SCREEN_W, SCREEN_H, 1), dtype=np.int16)
        arr[:] = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        del arr
        lc = (232, 246, 236)
        pygame.draw.rect(s, lc, (78, 72, SCREEN_W - 156, SCREEN_H - 102), 4)
        cx, cy = SCREEN_W // 2, (72 + SCREEN_H - 30) // 2
        pygame.draw.line(s, lc, (cx, 72), (cx, SCREEN_H - 30), 4)
        pygame.draw.circle(s, lc, (cx, cy), 92, 4)
        return self.gfx.make_tex(s)

    def _start_match(self):
        self.you_goals = 0
        self.cpu_goals = 0
        self.shots = 0
        self.saves = 0
        self.match_elapsed = 0.0
        self.match_over = False
        self.rematch_t = 0.0
        self.winner_title = ""
        self.winner_sub = ""
        self.goal_banner = "KICKOFF — FIRST TO 5!"
        self.goal_banner_until = 0.0
        self.kickoff_freeze = 0.9
        self.kick_cd = 0.0

        # Animated Foosball Player characters roaming freely on the grass pitch (NO metal rods!)
        self.p1_char = {"x": 260.0, "y": self.mid_y, "kick": 0.0, "cd": 0.0, "dir": 1, "active": False}
        self.cpu_gk = {"x": self.right_line - 68.0, "y": self.mid_y, "kick": 0.0, "cd": 0.0, "dir": -1}
        self.cpu_fwd = {"x": 850.0, "y": self.mid_y, "kick": 0.0, "cd": 0.0, "dir": -1}
        self._kickoff(toward_right=True)

    def _kickoff(self, toward_right=True):
        self.bx = SCREEN_W * 0.45 if toward_right else SCREEN_W * 0.55
        self.by = self.mid_y + random.uniform(-42, 42)
        self.bvx = 0.0
        self.bvy = 0.0
        self.ball_ang = 0.0
        self.kick_cd = 0.28
        self.kickoff_freeze = 0.65

    def reset(self):
        super().reset()
        self._start_match()

    def _collide_character(self, ch, is_blue: bool, boost=0.0):
        if ch["cd"] > 0:
            return False
        dx = self.bx - ch["x"]
        dy = self.by - ch["y"]
        dist = math.hypot(dx, dy)
        if 0.1 < dist < self.ball_r + 42.0:
            nx, ny = dx / dist, dy / dist
            self.bx = ch["x"] + nx * (self.ball_r + 44.0)
            self.by = ch["y"] + ny * (self.ball_r + 44.0)
            d_sign = 1.0 if is_blue else -1.0
            kick_spd = min(1240.0, max(520.0, abs(self.bvx) * 0.92 + 340.0 + boost))
            self.bvx = d_sign * kick_spd
            self.bvy = max(-660.0, min(660.0, ny * 420.0 + random.uniform(-110, 110)))
            ch["kick"] = 1.0
            ch["cd"] = 0.22
            self.sound.play("kick")
            col = (56, 189, 248) if is_blue else (251, 113, 133)
            self.emit_burst(ch["x"] + d_sign * 28, ch["y"], col, 14, 290.0, 22.0)
            return True
        return False

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        self.match_elapsed += dt
        self.kick_cd = max(0.0, self.kick_cd - dt)
        self.kickoff_freeze = max(0.0, self.kickoff_freeze - dt)
        for ch in (self.p1_char, self.cpu_gk, self.cpu_fwd):
            ch["kick"] = max(0.0, ch["kick"] - dt * 4.0)
            ch["cd"] = max(0.0, ch["cd"] - dt)

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        left_blobs, right_blobs = split_player_blobs(blobs, SCREEN_W * 0.5)

        # ---- PLAYER 1 (Blue Foosball Character on Left + Direct Kicks!) ----
        p1_blobs = left_blobs if is_2p else blobs
        p1_boost = 0.0
        if p1_blobs:
            lead = p1_blobs[0]
            self.p1_char["active"] = True
            tx = max(self.left_line + 52, min(SCREEN_W * 0.5 - 35 if is_2p else SCREEN_W - 220, lead.x))
            ty = max(self.top_line + 55, min(self.bot_line - 55, lead.y))
            lerp = min(1.0, dt * 16.0)
            self.p1_char["x"] += (tx - self.p1_char["x"]) * lerp
            self.p1_char["y"] += (ty - self.p1_char["y"]) * lerp
            p1_boost = min(380.0, lead.speed * 0.35)
            if lead.speed > 440 and self.p1_char["kick"] <= 0.1:
                self.p1_char["kick"] = 0.78

        # ---- OPPONENT: Player 2 in 2P mode OR Animated Foosball CPU Goalie + Striker in 1P mode! ----
        p2_boost = 0.0
        if is_2p:
            if right_blobs:
                lead2 = right_blobs[0]
                tx2 = max(SCREEN_W * 0.5 + 35, min(self.right_line - 52, lead2.x))
                ty2 = max(self.top_line + 55, min(self.bot_line - 55, lead2.y))
                lerp2 = min(1.0, dt * 16.0)
                self.cpu_fwd["x"] += (tx2 - self.cpu_fwd["x"]) * lerp2
                self.cpu_fwd["y"] += (ty2 - self.cpu_fwd["y"]) * lerp2
                p2_boost = min(380.0, lead2.speed * 0.35)
                if lead2.speed > 440 and self.cpu_fwd["kick"] <= 0.1:
                    self.cpu_fwd["kick"] = 0.78
            # Gentle goalie cover in 2P
            gk_ty = max(self.goal_top + 40, min(self.goal_bot - 40, self.by))
            self.cpu_gk["y"] += max(-210 * dt, min(210 * dt, (gk_ty - self.cpu_gk["y"]) * 4.0 * dt))
        else:
            # Animated Red Foosball CPU Goalie guards right crease smoothly
            gk_ty = max(self.goal_top + 38, min(self.goal_bot - 38, self.by + self.bvy * 0.16))
            self.cpu_gk["y"] += max(-315 * dt, min(315 * dt, (gk_ty - self.cpu_gk["y"]) * 6.0 * dt))
            # Roaming Red Foosball CPU Defender challenges midfield shots!
            want_fx = max(690.0, min(980.0, self.bx + 75.0 if self.bx > 520 else 840.0))
            want_fy = max(self.top_line + 75, min(self.bot_line - 75, self.by + self.bvy * 0.14))
            self.cpu_fwd["x"] += max(-240 * dt, min(240 * dt, (want_fx - self.cpu_fwd["x"]) * 3.2 * dt))
            self.cpu_fwd["y"] += max(-260 * dt, min(260 * dt, (want_fy - self.cpu_fwd["y"]) * 4.2 * dt))

        if self.kickoff_freeze > 0:
            return

        # Direct hand/foot optical-flow kick interaction on the ball
        if self.kick_cd <= 0:
            kick_blobs = (left_blobs[:3] + right_blobs[:3]) if is_2p else blobs[:5]
            fx, fy = sample_flow_at(flow, self.bx, self.by, 70.0)
            for b in kick_blobs:
                dx = self.bx - b.x
                dy = self.by - b.y
                dist = math.hypot(dx, dy)
                if dist < self.ball_r + b.r * 0.82:
                    nx, ny = (dx / dist, dy / dist) if dist > 1 else (1.0, 0.0)
                    kvx = b.vx * 0.85 + fx * 0.45 + nx * 420.0
                    kvy = b.vy * 0.85 + fy * 0.45 + ny * 420.0
                    spd = math.hypot(kvx, kvy)
                    if spd < 360.0:
                        kvx, kvy = nx * 460.0, ny * 460.0
                    elif spd > 1280.0:
                        sc = 1280.0 / spd
                        kvx, kvy = kvx * sc, kvy * sc
                    self.bvx, self.bvy = kvx, kvy
                    self.kick_cd = 0.14
                    if kvx > 250:
                        self.shots += 1
                    self.sound.play("kick")
                    if b.x < SCREEN_W * 0.5 or not is_2p:
                        self.p1_char["kick"] = 1.0
                    else:
                        self.cpu_fwd["kick"] = 1.0
                    self.emit_burst(self.bx - nx * 24, self.by - ny * 24, (190, 255, 200), 12, 260.0, 18.0)
                    break

        # Character collisions with animated foosball kicking swing!
        if self.p1_char["active"]:
            if self._collide_character(self.p1_char, True, p1_boost):
                self.shots += 1
        if self._collide_character(self.cpu_fwd, False, p2_boost if is_2p else 80.0):
            if not is_2p:
                self.saves += 1
        if self._collide_character(self.cpu_gk, False, 140.0):
            self.saves += 1

        # Ball roll physics
        self.bx += self.bvx * dt
        self.by += self.bvy * dt
        drag = math.exp(-1.05 * dt)
        self.bvx *= drag
        self.bvy *= drag
        spd = math.hypot(self.bvx, self.bvy)
        self.ball_ang = (self.ball_ang + spd * dt * 0.55 * (1 if self.bvx >= 0 else -1)) % 360.0

        # Sidelines
        if self.by < self.top_line + self.ball_r:
            self.by, self.bvy = self.top_line + self.ball_r, abs(self.bvy) * 0.85
            self.sound.play("clack")
        elif self.by > self.bot_line - self.ball_r:
            self.by, self.bvy = self.bot_line - self.ball_r, -abs(self.bvy) * 0.85
            self.sound.play("clack")

        # Goal detection & First-to-5 Match Victory!
        in_goal_y = self.goal_top + 12 < self.by < self.goal_bot - 12
        l_lbl = "P1 BLUE" if is_2p else "YOU"
        r_lbl = "P2 RED" if is_2p else "CPU"
        if self.bx > self.right_line - self.ball_r:
            if in_goal_y:
                self.you_goals += 1
                self.add_score(100, now, (self.right_line - 120, self.by), (52, 211, 153), "GOAL!")
                self.sound.play("goal")
                self.emit_burst(self.right_line - 20, self.by, (52, 211, 153), 38, 460.0, 28.0, 140.0, "star")
                if self.you_goals >= self.WIN_GOALS:
                    self.match_over = True
                    self.rematch_t = 5.0
                    self.winner_title = f"{l_lbl} WINS THE CUP!"
                    self.winner_sub = f"Final Score: {l_lbl} {self.you_goals} - {self.cpu_goals} {r_lbl}"
                else:
                    self.goal_banner = f"GOAL!  {l_lbl} {self.you_goals} - {self.cpu_goals} {r_lbl}"
                    self.goal_banner_until = now + 2.0
                    self._kickoff(toward_right=False)
            else:
                self.bx, self.bvx = self.right_line - self.ball_r, -abs(self.bvx) * 0.85
                self.sound.play("clack")
        elif self.bx < self.left_line + self.ball_r:
            if in_goal_y:
                self.cpu_goals += 1
                self.sound.play("bomb")
                self.emit_burst(self.left_line + 20, self.by, (251, 113, 133), 28, 380.0, 24.0, 120.0, "star")
                if self.cpu_goals >= self.WIN_GOALS:
                    self.match_over = True
                    self.rematch_t = 5.0
                    self.winner_title = f"{r_lbl} WINS THE CUP!"
                    self.winner_sub = f"Final Score: {l_lbl} {self.you_goals} - {self.cpu_goals} {r_lbl}"
                else:
                    self.goal_banner = f"{r_lbl} SCORES!  {self.you_goals} - {self.cpu_goals}"
                    self.goal_banner_until = now + 2.0
                    self._kickoff(toward_right=True)
            else:
                self.bx, self.bvx = self.left_line + self.ball_r, abs(self.bvx) * 0.85
                self.sound.play("clack")

    def _draw_foos_char(self, ch, is_blue: bool, label: str):
        tkey = "foosball_blue" if is_blue else "foosball_red"
        swing = math.sin(ch["kick"] * math.pi) if ch["kick"] > 0 else 0.0
        d = 1.0 if is_blue else -1.0
        px = ch["x"] + d * (18.0 * swing)
        py = ch["y"]
        w = 88.0 * (1.0 + 0.34 * swing)
        h = 124.0 * (1.0 - 0.06 * swing)
        ang = d * (-14.0 * swing)
        self.gfx.draw_tex(self.gfx.tex["shadow"], px + 10, py + 15, w * 0.92, h * 0.78, alpha=125)
        if tkey in self.gfx.tex:
            self.gfx.draw_tex(self.gfx.tex[tkey], px, py, w, h, angle=ang)
        else:
            self.gfx.draw_tex(self.gfx.tex["mallet_p" if is_blue else "mallet_ai"], px, py, 86, 86)
        if swing > 0.35:
            col = (56, 189, 248) if is_blue else (255, 110, 140)
            self.gfx.draw_tex(self.gfx.tex["glow_white"], px + d * 34, py, 68, 68, alpha=int(swing * 145), color=col)
        self.gfx.draw_text(label, px, py + 62, "sm", (235, 248, 255), "center")

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (120, 255, 180))

        is_2p = getattr(state, "play_mode", "1p") == "2p"

        # Draw animated Foosball Player characters roaming freely on the pitch (NO rods!)
        if self.p1_char["active"]:
            self._draw_foos_char(self.p1_char, True, "P1" if is_2p else "YOU")
        self._draw_foos_char(self.cpu_fwd, False, "P2" if is_2p else "CPU")
        self._draw_foos_char(self.cpu_gk, False, "GK")

        # Ball shadow + spinning Nano Banana soccer ball
        self.gfx.draw_tex(self.gfx.tex["shadow"], self.bx + 9, self.by + 15, 72, 52, alpha=145)
        self.gfx.draw_tex(self.gfx.tex["soccer_ball"], self.bx, self.by, 72, 72, angle=self.ball_ang)

        # Match scoreboard + clock header
        mins = int(self.match_elapsed // 60)
        secs = int(self.match_elapsed % 60)
        l_lbl = "P1" if is_2p else "YOU"
        r_lbl = "P2" if is_2p else "CPU"
        self.gfx.draw_rect(SCREEN_W * 0.5 - 235, 62, 470, 44, (8, 14, 28, 200))
        self.gfx.draw_rect_outline(SCREEN_W * 0.5 - 235, 62, 470, 44, (52, 211, 153, 220))
        self.gfx.draw_text(f"{l_lbl}  {self.you_goals}  :  {self.cpu_goals}  {r_lbl}   •   {mins:02d}:{secs:02d}",
                           SCREEN_W * 0.5, 70, "md", (255, 255, 255), "center")
        tag = "2P VERSUS  •  FIRST TO 5 GOALS" if is_2p else "1P VS CPU  •  FIRST TO 5 GOALS"
        self.gfx.draw_text(tag, SCREEN_W * 0.5, SCREEN_H - 36, "sm", (215, 245, 225), "center")

        if now < self.goal_banner_until and not self.match_over:
            self.gfx.draw_text(self.goal_banner, SCREEN_W * 0.5, SCREEN_H * 0.42, "xl", (255, 232, 80), "center")

        if self.match_over:
            rank = "S" if (self.you_goals >= self.WIN_GOALS and self.cpu_goals <= 1) else ("A" if self.you_goals >= self.WIN_GOALS else "B")
            self.draw_match_card(
                self.winner_title,
                self.winner_sub,
                [
                    ("Match Duration", f"{mins:02d}:{secs:02d}"),
                    ("Shots Taken", str(self.shots)),
                    ("Keeper Saves", str(self.saves)),
                ],
                accent=(52, 211, 153) if self.you_goals >= self.WIN_GOALS else (251, 113, 133),
                countdown=self.rematch_t,
                rank=rank,
            )
        self.draw_fx()


# ==============================================================================
# 2. NEON AIR HOCKEY (Full First-to-7 Match — 1P vs CPU & 2P Versus)
# ==============================================================================

class AirHockeyScene(BaseScene):
    id = "air_hockey"
    name = "Neon Air Hockey"
    category = "sports"
    accent = (34, 211, 238)
    description = "Full first-to-7 neon air hockey championship — play 1P vs CPU or 2P head-to-head!"

    WIN_SCORE = 7

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("air_hockey", self._build_table_tex)
        self.L, self.R = 54.0, SCREEN_W - 54.0
        self.T, self.B = 56.0, SCREEN_H - 52.0
        self.goal_top, self.goal_bot = 258.0, 462.0
        self.puck_r = 28.0
        self.mal_r = 42.0
        self._start_match()

    def _build_table_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((10, 14, 26))
        cx, cy = SCREEN_W // 2, (74 + SCREEN_H - 34) // 2
        pygame.draw.line(s, (244, 63, 140), (cx, 74), (cx, SCREEN_H - 34), 3)
        pygame.draw.circle(s, (34, 211, 238), (cx, cy), 88, 3)
        return self.gfx.make_tex(s)

    def _start_match(self):
        self.p_score = 0
        self.ai_score = 0
        self.rally = 0
        self.max_rally = 0
        self.peak_mph = 0
        self.match_over = False
        self.rematch_t = 0.0
        self.winner_title = ""
        self.px, self.py = 240.0, (self.T + self.B) * 0.5
        self.pvx, self.pvy = 0.0, 0.0
        self.ax, self.ay = SCREEN_W - 210.0, (self.T + self.B) * 0.5
        self.avx, self.avy = 0.0, 0.0
        self.banner = "FIRST TO 7 GOALS!"
        self.banner_until = 0.0
        self.trail = []
        self._serve(1)

    def _serve(self, side=1):
        self.bx = SCREEN_W * 0.5 + side * 90
        self.by = (self.T + self.B) * 0.5 + random.uniform(-40, 40)
        self.bvx = side * -190.0
        self.bvy = random.uniform(-160, 160)
        self.rally = 0
        self.trail.clear()

    def reset(self):
        super().reset()
        self._start_match()

    def _collide_mallet(self, mx, my, mvx, mvy, spark_col):
        dx = self.bx - mx
        dy = self.by - my
        dist = math.hypot(dx, dy)
        min_d = self.puck_r + self.mal_r
        if 0.1 < dist < min_d:
            nx, ny = dx / dist, dy / dist
            self.bx = mx + nx * (min_d + 2.0)
            self.by = my + ny * (min_d + 2.0)
            rel_vx, rel_vy = self.bvx - mvx, self.bvy - mvy
            vn = rel_vx * nx + rel_vy * ny
            if vn < 0:
                self.bvx -= 1.85 * vn * nx
                self.bvy -= 1.85 * vn * ny
            self.bvx += mvx * 0.65 + nx * 185.0
            self.bvy += mvy * 0.65 + ny * 185.0
            spd = math.hypot(self.bvx, self.bvy)
            if spd > 1380.0:
                sc = 1380.0 / spd
                self.bvx, self.bvy = self.bvx * sc, self.bvy * sc
                spd = 1380.0
            self.rally += 1
            self.max_rally = max(self.max_rally, self.rally)
            self.peak_mph = max(self.peak_mph, int(spd / 14.0))
            self.sound.play("clack")
            self.emit_burst(self.bx - nx * self.puck_r, self.by - ny * self.puck_r, spark_col, 10, 260.0, 16.0)

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        left_blobs, right_blobs = split_player_blobs(blobs, SCREEN_W * 0.5)

        old_px, old_py = self.px, self.py
        chosen_p1 = left_blobs[0] if left_blobs else (None if is_2p else (blobs[0] if blobs else None))
        if chosen_p1 is not None:
            tx = max(self.L + self.mal_r, min(SCREEN_W * 0.5 - self.mal_r, chosen_p1.x))
            ty = max(self.T + self.mal_r, min(self.B - self.mal_r, chosen_p1.y))
            lerp = min(1.0, dt * 24.0)
            self.px += (tx - self.px) * lerp
            self.py += (ty - self.py) * lerp
        self.pvx, self.pvy = (self.px - old_px) / dt, (self.py - old_py) / dt

        old_ax, old_ay = self.ax, self.ay
        if is_2p:
            if right_blobs:
                chosen_p2 = right_blobs[0]
                tx2 = max(SCREEN_W * 0.5 + self.mal_r, min(self.R - self.mal_r, chosen_p2.x))
                ty2 = max(self.T + self.mal_r, min(self.B - self.mal_r, chosen_p2.y))
                lerp2 = min(1.0, dt * 24.0)
                self.ax += (tx2 - self.ax) * lerp2
                self.ay += (ty2 - self.ay) * lerp2
        else:
            if self.bx > SCREEN_W * 0.48:
                target_ax = max(SCREEN_W * 0.55, min(self.R - 65, self.bx - 12 if self.bvx < 40 else self.R - 95))
                target_ay = max(self.T + self.mal_r, min(self.B - self.mal_r, self.by + self.bvy * 0.12))
            else:
                target_ax = self.R - 105
                target_ay = (self.T + self.B) * 0.5 + (self.by - (self.T + self.B) * 0.5) * 0.45
            self.ax += max(-480 * dt, min(480 * dt, (target_ax - self.ax) * 7.0 * dt))
            self.ay += max(-480 * dt, min(480 * dt, (target_ay - self.ay) * 7.0 * dt))
        self.avx, self.avy = (self.ax - old_ax) / dt, (self.ay - old_ay) / dt

        self._collide_mallet(self.px, self.py, self.pvx, self.pvy, (34, 211, 238))
        self._collide_mallet(self.ax, self.ay, self.avx, self.avy, (244, 63, 140))

        self.bx += self.bvx * dt
        self.by += self.bvy * dt
        drag = math.exp(-0.28 * dt)
        self.bvx *= drag
        self.bvy *= drag
        self.trail.append((self.bx, self.by))
        if len(self.trail) > 10:
            self.trail.pop(0)

        if self.by < self.T + self.puck_r:
            self.by, self.bvy = self.T + self.puck_r, abs(self.bvy) * 0.94
            self.sound.play("clack")
        elif self.by > self.B - self.puck_r:
            self.by, self.bvy = self.B - self.puck_r, -abs(self.bvy) * 0.94
            self.sound.play("clack")

        in_goal = self.goal_top + 10 < self.by < self.goal_bot - 10
        l_name = "P1 CYAN" if is_2p else "YOU"
        r_name = "P2 PINK" if is_2p else "CPU"
        if self.bx > self.R - self.puck_r:
            if in_goal:
                self.p_score += 1
                self.add_score(100, now, (self.R - 110, self.by), (34, 211, 238), "SCORE!")
                self.sound.play("goal")
                self.emit_burst(self.R - 15, self.by, (34, 211, 238), 32, 420.0, 26.0, 0.0, "star")
                if self.p_score >= self.WIN_SCORE:
                    self.match_over = True
                    self.rematch_t = 5.0
                    self.winner_title = f"{l_name} WINS!"
                else:
                    self.banner = f"{l_name} SCORES!  {self.p_score} - {self.ai_score}"
                    self.banner_until = now + 1.9
                    self._serve(-1)
            else:
                self.bx, self.bvx = self.R - self.puck_r, -abs(self.bvx) * 0.94
                self.sound.play("clack")
        elif self.bx < self.L + self.puck_r:
            if in_goal:
                self.ai_score += 1
                self.sound.play("bomb")
                self.emit_burst(self.L + 15, self.by, (244, 63, 140), 26, 360.0, 22.0)
                if self.ai_score >= self.WIN_SCORE:
                    self.match_over = True
                    self.rematch_t = 5.0
                    self.winner_title = f"{r_name} WINS!"
                else:
                    self.banner = f"{r_name} SCORES!  {self.p_score} - {self.ai_score}"
                    self.banner_until = now + 1.9
                    self._serve(1)
            else:
                self.bx, self.bvx = self.L + self.puck_r, abs(self.bvx) * 0.94
                self.sound.play("clack")

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]
        for i, (tx, ty) in enumerate(self.trail):
            frac = (i + 1) / max(1, len(self.trail))
            self.gfx.draw_tex(glow, tx, ty, 52 * frac, 52 * frac, alpha=int(frac * 95), color=(255, 90, 150))

        self.gfx.draw_tex(self.gfx.tex["puck"], self.bx, self.by, 76, 76)
        self.gfx.draw_tex(self.gfx.tex["mallet_p"], self.px, self.py, 108, 108)
        self.gfx.draw_tex(self.gfx.tex["mallet_ai"], self.ax, self.ay, 108, 108)

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        cur_mph = int(math.hypot(self.bvx, self.bvy) / 14.0)
        self.gfx.draw_text(f"{self.p_score}   :   {self.ai_score}", SCREEN_W * 0.5, 68, "xl", (240, 250, 255), "center")
        self.gfx.draw_text(
            f"{'2P VERSUS' if is_2p else '1P VS CPU'}  •  FIRST TO 7  •  PUCK {cur_mph} MPH  •  RALLY {self.rally}",
            SCREEN_W * 0.5, SCREEN_H - 36, "sm", (180, 235, 250), "center",
        )
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, SCREEN_H * 0.44, "lg", (255, 225, 70), "center")
        if self.match_over:
            self.draw_match_card(
                self.winner_title,
                f"Final Match Score: {self.p_score} - {self.ai_score}",
                [
                    ("Longest Rally", f"{self.max_rally} hits"),
                    ("Peak Puck Speed", f"{self.peak_mph} MPH"),
                ],
                accent=(34, 211, 238) if self.p_score >= self.WIN_SCORE else (244, 63, 140),
                countdown=self.rematch_t,
                rank="S" if (self.p_score >= self.WIN_SCORE and self.ai_score <= 2) else "A",
            )
        self.draw_fx()


# ==============================================================================
# 3. ROCK 'EM SOCK 'EM ROBOTS (Best-of-3 Championship — Grounded Toy Pedestals & Spring KO!)
# ==============================================================================

class RockEmSockEmScene(BaseScene):
    id = "rock_em_sock_em"
    name = "Rock 'Em Sock 'Em Robots"
    category = "sports"
    accent = (239, 68, 68)
    description = "Best-of-3 championship! Red Rocker vs Blue Bomber — throw piston punches until a head pops off!"

    ROUNDS_TO_WIN = 2

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("robot_ring")
        self._start_bout()

    def _make_bot(self, side: str, x: float):
        return {
            "side": side, "x": x, "base_x": x, "y": 428.0,
            "hp": 100.0, "l_punch": 0.0, "r_punch": 0.0,
            "l_hit": False, "r_hit": False, "next_arm": "r",
            "punch_cd": 0.0, "guard": 0.0, "telegraph": 0.0,
            "recoil": 0.0, "head_jiggle": 0.0,
            "ko": False, "head_pop_y": 0.0, "head_pop_vy": 0.0, "head_pop_ang": 0.0,
            "pwr": 1.0, "hits": 0, "blocks": 0, "combo": 0,
        }

    def _start_bout(self):
        self.red_wins = 0
        self.blue_wins = 0
        self.round_num = 1
        self.total_hits = 0
        self.total_blocks = 0
        self.max_bot_combo = 0
        self.match_over = False
        self.rematch_t = 0.0
        self.shake_t = 0.0
        self._init_round()

    def _init_round(self):
        self.red = self._make_bot("red", 482.0)
        self.blue = self._make_bot("blue", 798.0)
        self.ko_timer = 0.0
        self.round_intro = 1.25
        self.banner = f"ROUND {self.round_num} — FIGHT!"
        self.banner_until = 0.0
        self.ai_think = 0.65

    def reset(self):
        super().reset()
        self._start_bout()

    def _trigger_punch(self, bot, power=1.0):
        if bot["ko"] or bot["punch_cd"] > 0 or self.round_intro > 0:
            return
        arm = bot["next_arm"]
        bot["next_arm"] = "l" if arm == "r" else "r"
        bot[f"{arm}_punch"] = 1.0
        bot[f"{arm}_hit"] = False
        bot["punch_cd"] = 0.24
        bot["guard"] = 0.0
        bot["pwr"] = max(0.85, min(1.5, power))
        self.sound.play("slice")

    def _apply_player_input(self, bot, p_blobs, is_left: bool, dt: float):
        if bot["ko"] or self.round_intro > 0:
            return
        if not p_blobs:
            bot["x"] += (bot["base_x"] - bot["x"]) * min(1.0, dt * 3.5)
            return
        lead = p_blobs[0]
        if is_left:
            target_x = 408.0 + max(0.0, min(1.0, lead.x / (SCREEN_W * 0.5))) * 150.0
        else:
            target_x = 722.0 + max(0.0, min(1.0, (lead.x - SCREEN_W * 0.5) / (SCREEN_W * 0.5))) * 150.0
        bot["x"] += (target_x - bot["x"]) * min(1.0, dt * 7.5)
        if lead.speed >= 210.0 or (is_left and lead.vx > 180.0) or ((not is_left) and lead.vx < -180.0):
            self._trigger_punch(bot, 0.9 + min(0.6, lead.speed / 1200.0))
        elif lead.y < 290.0:
            bot["guard"] = 0.28

    def _resolve_punch(self, atk, dfn, now):
        if atk["ko"] or dfn["ko"]:
            return
        d_sign = 1.0 if atk["side"] == "red" else -1.0
        for arm in ("l", "r"):
            p = atk[f"{arm}_punch"]
            if p <= 0.0 or atk[f"{arm}_hit"]:
                continue
            ext = math.sin(p * math.pi)
            if ext < 0.72:
                continue
            fist_tip_x = atk["x"] + d_sign * (86.0 + 148.0 * ext)
            if (d_sign > 0 and fist_tip_x >= dfn["x"] - 80.0) or (d_sign < 0 and fist_tip_x <= dfn["x"] + 80.0):
                atk[f"{arm}_hit"] = True
                impact_x = (atk["x"] + dfn["x"]) * 0.5 + d_sign * 22.0
                impact_y = dfn["y"] - 90.0 + (-16.0 if arm == "l" else 14.0)
                if dfn["guard"] > 0:
                    dmg = 4.0 * atk["pwr"]
                    dfn["hp"] = max(0.0, dfn["hp"] - dmg)
                    dfn["recoil"] = 0.35
                    dfn["blocks"] += 1
                    self.total_blocks += 1
                    atk["combo"] = 0
                    self.sound.play("clack")
                    self.emit_burst(impact_x, impact_y, (140, 235, 255), 10, 240.0, 16.0)
                    self.add_popup(impact_x, impact_y - 25, "BLOCKED!", (140, 235, 255), 0.65)
                else:
                    atk["combo"] += 1
                    atk["hits"] += 1
                    self.total_hits += 1
                    self.max_bot_combo = max(self.max_bot_combo, atk["combo"])
                    super_hit = atk["combo"] >= 3
                    dmg = (24.0 if super_hit else 16.0) * atk["pwr"]
                    dfn["hp"] = max(0.0, dfn["hp"] - dmg)
                    dfn["recoil"] = 1.0
                    dfn["head_jiggle"] = 1.0
                    dfn["combo"] = 0
                    dfn["x"] += d_sign * (32.0 if super_hit else 24.0)
                    self.shake_t = 0.22 if super_hit else 0.14
                    self.sound.play("robot_clang")
                    col = (255, 225, 60) if super_hit else ((255, 115, 115) if atk["side"] == "red" else (96, 185, 255))
                    tag = "MEGA UPPERCUT!" if super_hit else random.choice(("SMASH!", "POW!", "BAM!", "WHAM!"))
                    self.emit_burst(impact_x, impact_y, col, 24 if super_hit else 16, 390.0, 26.0, 100.0, "star")
                    if atk["side"] == "red":
                        self.add_score(int(dmg * 3), now, (impact_x, impact_y - 28), col, tag)
                    else:
                        self.add_popup(impact_x, impact_y - 28, tag, col, 0.85)

                if dfn["hp"] <= 0.0 and not dfn["ko"]:
                    dfn["ko"] = True
                    dfn["head_pop_vy"] = -920.0
                    dfn["head_pop_ang"] = -d_sign * 16.0
                    self.shake_t = 0.36
                    self.ko_timer = 2.9
                    self.sound.play("robot_ko")
                    self.emit_burst(dfn["x"], dfn["y"] - 140.0, (255, 225, 65), 36, 480.0, 30.0, 120.0, "star")
                    if atk["side"] == "red":
                        self.red_wins += 1
                        self.add_score(250, now, (SCREEN_W * 0.5, 210), (255, 225, 60), "KNOCKOUT +250!")
                        self.banner = "BLOCK KNOCKED OFF!!  RED ROCKER TAKES THE ROUND!"
                    else:
                        self.blue_wins += 1
                        self.banner = "BLOCK KNOCKED OFF!!  BLUE BOMBER TAKES THE ROUND!"
                    self.banner_until = now + 2.8

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.shake_t = max(0.0, self.shake_t - dt)
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        if self.round_intro > 0:
            self.round_intro = max(0.0, self.round_intro - dt)
            self.banner = f"ROUND {self.round_num} — FIGHT!"
            self.banner_until = now + 0.3

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        left_blobs, right_blobs = split_player_blobs(blobs, SCREEN_W * 0.5)

        if self.ko_timer > 0:
            self.ko_timer -= dt
            if self.ko_timer <= 0:
                if self.red_wins >= self.ROUNDS_TO_WIN or self.blue_wins >= self.ROUNDS_TO_WIN:
                    self.match_over = True
                    self.rematch_t = 5.2
                else:
                    self.round_num += 1
                    self._init_round()
                return

        for bot in (self.red, self.blue):
            bot["punch_cd"] = max(0.0, bot["punch_cd"] - dt)
            bot["guard"] = max(0.0, bot["guard"] - dt)
            bot["telegraph"] = max(0.0, bot["telegraph"] - dt)
            bot["recoil"] = max(0.0, bot["recoil"] - dt * 3.4)
            bot["head_jiggle"] = max(0.0, bot["head_jiggle"] - dt * 4.5)
            bot["l_punch"] = max(0.0, bot["l_punch"] - dt * 3.3)
            bot["r_punch"] = max(0.0, bot["r_punch"] - dt * 3.3)
            if bot["ko"]:
                spring_target = -124.0
                acc = (spring_target - bot["head_pop_y"]) * 48.0 - bot["head_pop_vy"] * 3.2
                bot["head_pop_vy"] += acc * dt
                bot["head_pop_y"] += bot["head_pop_vy"] * dt
                bot["head_pop_ang"] = math.sin(now * 14.0) * 16.0

        self._apply_player_input(self.red, left_blobs if is_2p else blobs, True, dt)
        if is_2p:
            self._apply_player_input(self.blue, right_blobs, False, dt)
        elif not self.blue["ko"] and not self.red["ko"] and self.round_intro <= 0:
            # Escalating AI skill in Round 2 & 3!
            aggro = 0.62 + 0.08 * (self.round_num - 1)
            desired_x = max(702.0, min(872.0, self.red["x"] + 250.0 + math.sin(now * 2.6) * 44.0))
            self.blue["x"] += (desired_x - self.blue["x"]) * min(1.0, dt * 4.5)
            self.ai_think -= dt
            if self.blue["telegraph"] > 0 and self.blue["telegraph"] - dt <= 0:
                self._trigger_punch(self.blue, random.uniform(0.95, 1.25))
            elif self.ai_think <= 0:
                dist = self.blue["x"] - self.red["x"]
                roll = random.random()
                if dist < 312.0 and roll < aggro:
                    self.blue["telegraph"] = 0.28
                    self.ai_think = random.uniform(0.50, 0.90)
                elif roll < 0.85:
                    self.blue["guard"] = 0.45
                    self.ai_think = random.uniform(0.45, 0.72)
                else:
                    self.ai_think = 0.35

        self.red["x"] = max(365.0, min(585.0, self.red["x"]))
        self.blue["x"] = max(695.0, min(915.0, self.blue["x"]))
        if self.blue["x"] - self.red["x"] < 210.0:
            mid = (self.red["x"] + self.blue["x"]) * 0.5
            self.red["x"], self.blue["x"] = mid - 105.0, mid + 105.0

        self._resolve_punch(self.red, self.blue, now)
        self._resolve_punch(self.blue, self.red, now)

    def _draw_thick_coil_spring(self, x0, y0, x1, y1):
        """Draw thick gleaming chrome coil spring linking torso socket to popped-off head!"""
        coils = 6
        pts = [(x0, y0)]
        for i in range(1, coils):
            t = i / coils
            side = 22.0 if i % 2 == 0 else -22.0
            pts.append((x0 + (x1 - x0) * t + side, y0 + (y1 - y0) * t))
        pts.append((x1, y1))
        for i in range(len(pts) - 1):
            p1, p2 = pts[i], pts[i + 1]
            for ox in range(-4, 5):
                col = (55, 65, 80, 255) if abs(ox) >= 3 else ((242, 248, 255, 255) if abs(ox) <= 1 else (160, 175, 195, 255))
                self.gfx.draw_line((p1[0] + ox, p1[1]), (p2[0] + ox, p2[1]), col)

    def _draw_robot_base(self, bx, base_y, side: str):
        """Draw molded toy robot legs & sliding ring track pedestal firmly anchored to the mat!"""
        c_main = (210, 32, 42, 255) if side == "red" else (28, 108, 224, 255)
        c_hi = (255, 105, 115, 255) if side == "red" else (115, 185, 255, 255)
        c_dark = (120, 16, 24, 255) if side == "red" else (16, 56, 130, 255)
        # Dual articulated toy legs connecting waist pivot down to ring mat slider
        for lx_off in (-32, 10):
            self.gfx.draw_rect(bx + lx_off, base_y - 44, 22, 42, c_main)
            self.gfx.draw_rect(bx + lx_off + 3, base_y - 42, 6, 38, c_hi)
            self.gfx.draw_rect_outline(bx + lx_off, base_y - 44, 22, 42, c_dark)
        # Wide toy foot/sliding track base planted squarely on dark mat
        self.gfx.draw_rect(bx - 56, base_y - 6, 112, 20, c_main)
        self.gfx.draw_rect(bx - 52, base_y - 4, 104, 6, c_hi)
        self.gfx.draw_rect_outline(bx - 56, base_y - 6, 112, 20, c_dark)
        # Chrome pivot bolt
        self.gfx.draw_rect(bx - 12, base_y - 48, 24, 12, (200, 212, 226, 255))

    def _draw_robot_body(self, bot, now, sx, sy):
        side = bot["side"]
        d = 1.0 if side == "red" else -1.0
        bob = math.sin(now * 6.5 + (0.0 if side == "red" else 2.2)) * (0.0 if bot["ko"] else 5.0)
        bx = bot["x"] + sx - d * (bot["recoil"] * 20.0)
        by = bot["y"] + sy + bob
        mat_y = 548.0 + sy
        torso_ang = -d * (bot["recoil"] * 15.0)
        guard_lift = -26.0 if bot["guard"] > 0 else 0.0

        # Grounded shadow + molded plastic legs & sliding pedestal
        self.gfx.draw_tex(self.gfx.tex["shadow_wide"], bx, mat_y + 12, 220, 56, alpha=175)
        self._draw_robot_base(bx, mat_y, side)

        # Back telescoping piston arm (slides cleanly out of shoulder socket!)
        l_ext = math.sin(bot["l_punch"] * math.pi) if bot["l_punch"] > 0 else 0.0
        l_fx = bx + d * (44.0 + 150.0 * l_ext)
        l_fy = by - 44.0 + guard_lift - 10.0 * l_ext
        if f"robot_{side}_fist" in self.gfx.tex:
            self.gfx.draw_tex(self.gfx.tex[f"robot_{side}_fist"], l_fx, l_fy, 204, 94, color=(215, 215, 225))

        # Thick gleaming chrome coil spring behind popped-off head!
        neck_x, neck_y = bx + d * 4.0, by - 96.0
        jiggle_x = math.sin(now * 46.0) * bot["head_jiggle"] * 10.0
        head_x = bx + d * 6.0 + jiggle_x
        head_y = by - 144.0 + bot["head_pop_y"]
        if bot["ko"] or bot["head_pop_y"] < -4.0:
            self._draw_thick_coil_spring(neck_x, neck_y, head_x, head_y + 52.0)

        # Torso
        if f"robot_{side}_torso" in self.gfx.tex:
            self.gfx.draw_tex(self.gfx.tex[f"robot_{side}_torso"], bx, by, 194, 224, angle=torso_ang)

        # Head + orbiting dizzy stars on KO
        if f"robot_{side}_head" in self.gfx.tex:
            h_ang = bot["head_pop_ang"] if bot["ko"] else (torso_ang * 1.15)
            self.gfx.draw_tex(self.gfx.tex[f"robot_{side}_head"], head_x, head_y, 146, 168, angle=h_ang)

        if bot["ko"]:
            for i in range(3):
                a = now * 5.2 + i * (math.tau / 3.0)
                self.gfx.draw_tex(self.gfx.tex["star"], head_x + math.cos(a) * 86.0,
                                  head_y - 44.0 + math.sin(a) * 22.0, 34, 34, angle=(now * 160) % 360)

        return bx, by, d, guard_lift

    def _draw_robot_front_arm(self, bot, bx, by, d, guard_lift):
        side = bot["side"]
        r_ext = math.sin(bot["r_punch"] * math.pi) if bot["r_punch"] > 0 else 0.0
        r_fx = bx + d * (36.0 + 158.0 * r_ext)
        r_fy = by - 8.0 + guard_lift - 18.0 * r_ext
        if bot["telegraph"] > 0:
            self.gfx.draw_tex(self.gfx.tex["glow_white"], r_fx + d * 45, r_fy, 130, 130, alpha=180, color=(255, 224, 55))
        if f"robot_{side}_fist" in self.gfx.tex:
            self.gfx.draw_tex(self.gfx.tex[f"robot_{side}_fist"], r_fx, r_fy, 222, 102)
        if bot["guard"] > 0:
            self.gfx.draw_tex(self.gfx.tex["aura_ring"], bx + d * 88, by - 45, 130, 130, alpha=170, color=(120, 235, 255))

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        sx = random.randint(-8, 8) if self.shake_t > 0 else 0
        sy = random.randint(-6, 6) if self.shake_t > 0 else 0
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (255, 210, 75))

        # Draw bodies first, then front punching piston arms ON TOP (punching robot draws highest!)
        r_pose = self._draw_robot_body(self.red, now, sx, sy)
        b_pose = self._draw_robot_body(self.blue, now, sx, sy)
        if self.red["r_punch"] >= self.blue["r_punch"]:
            self._draw_robot_front_arm(self.blue, *b_pose)
            self._draw_robot_front_arm(self.red, *r_pose)
        else:
            self._draw_robot_front_arm(self.red, *r_pose)
            self._draw_robot_front_arm(self.blue, *b_pose)

        # Arcade Championship HUD (Health bars + Best-of-3 Round Win Gold Pips)
        is_2p = getattr(state, "play_mode", "1p") == "2p"
        bw, bh = 410, 24
        lx, ly = 44, 68
        self.gfx.draw_rect(lx, ly, bw, bh, (15, 20, 34, 230))
        rw = int(bw * max(0.0, self.red["hp"] / 100.0))
        self.gfx.draw_rect(lx, ly, rw, bh, (239, 68, 68, 255))
        self.gfx.draw_rect(lx, ly, rw, 7, (255, 145, 145, 180))
        self.gfx.draw_rect_outline(lx, ly, bw, bh, (255, 220, 120, 230))
        self.gfx.draw_text(f"RED ROCKER ({'P1' if is_2p else 'YOU'})", lx, ly + 29, "sm", (255, 195, 195))
        self.draw_hearts(lx + 360, ly + 38, self.red_wins, self.ROUNDS_TO_WIN, (255, 215, 45))

        rx = SCREEN_W - 44 - bw
        self.gfx.draw_rect(rx, ly, bw, bh, (15, 20, 34, 230))
        blw = int(bw * max(0.0, self.blue["hp"] / 100.0))
        self.gfx.draw_rect(rx + (bw - blw), ly, blw, bh, (37, 139, 255, 255))
        self.gfx.draw_rect(rx + (bw - blw), ly, blw, 7, (150, 215, 255, 180))
        self.gfx.draw_rect_outline(rx, ly, bw, bh, (255, 220, 120, 230))
        self.gfx.draw_text(f"BLUE BOMBER ({'P2' if is_2p else 'CPU'})", rx + bw, ly + 29, "sm", (175, 220, 255), "right")
        self.draw_hearts(rx + 20, ly + 38, self.blue_wins, self.ROUNDS_TO_WIN, (255, 215, 45))

        self.gfx.draw_text(f"RD {self.round_num}", SCREEN_W * 0.5, 62, "lg", (255, 224, 65), "center")
        self.gfx.draw_text("2P VERSUS" if is_2p else "1P VS CPU", SCREEN_W * 0.5, 96, "sm", (230, 240, 255), "center")

        # Bottom-skirt KO / Round banner (sits cleanly over the yellow ring rim — NEVER blocks fighters or spring!)
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_rect(SCREEN_W * 0.5 - 420, 588, 840, 56, (10, 14, 28, 235))
            self.gfx.draw_rect_outline(SCREEN_W * 0.5 - 420, 588, 840, 56, (255, 224, 65, 255))
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, 602, "md", (255, 228, 65), "center")
        else:
            hint = "P1 (LEFT) VS P2 (RIGHT)  •  SWIPE TO PUNCH  •  HOLD HIGH TO BLOCK" if is_2p else "SWIPE FAST FOR PISTON PUNCHES  •  3-HIT COMBO = MEGA UPPERCUT!"
            self.gfx.draw_text(hint, SCREEN_W * 0.5, SCREEN_H - 34, "sm", (255, 240, 175), "center")

        if self.match_over:
            red_champ = self.red_wins >= self.ROUNDS_TO_WIN
            self.draw_match_card(
                "RED ROCKER CHAMPION!" if red_champ else "BLUE BOMBER CHAMPION!",
                f"Best-of-3 Final: RED {self.red_wins} - {self.blue_wins} BLUE",
                [
                    ("Total Punches Landed", str(self.total_hits)),
                    ("Max Punch Combo", f"{self.max_bot_combo}x"),
                    ("Attacks Blocked", str(self.total_blocks)),
                ],
                accent=(239, 68, 68) if red_champ else (37, 139, 255),
                countdown=self.rematch_t,
                rank="S" if (red_champ and self.blue_wins == 0) else "A",
            )
        self.draw_fx()


# ==============================================================================
# 4. GLASS MARBLES TOURNAMENT (Full 3-Stage Championship + Heavy King Marble!)
# ==============================================================================

class MarblesScene(BaseScene):
    id = "marbles"
    name = "Glass Marbles"
    category = "sports"
    accent = (251, 191, 36)
    description = "Full 3-stage marbles tournament — clear Hex, Diamond King & Twin Fortress rings!"

    MAX_STAGES = 3

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.ring_cx, self.ring_cy = SCREEN_W * 0.5, SCREEN_H * 0.50
        self.ring_r = 255.0
        self.bg_tex = self.gfx.load_bg("marbles", self._build_arena_tex)
        self.colors = ["blue", "emerald", "ruby", "amber", "violet", "teal"]
        self._start_tournament()

    def _build_arena_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((48, 34, 22))
        cx, cy = int(self.ring_cx), int(self.ring_cy)
        pygame.draw.circle(s, (195, 158, 72), (cx, cy), int(self.ring_r + 12))
        pygame.draw.circle(s, (24, 72, 54), (cx, cy), int(self.ring_r))
        return self.gfx.make_tex(s)

    def _start_tournament(self):
        self.stage = 1
        self.stage_time = 0.0
        self.total_time = 0.0
        self.knockouts = 0
        self.match_over = False
        self.rematch_t = 0.0
        self.banner = "STAGE 1: CLASSIC HEX RING"
        self.banner_until = 0.0
        self._spawn_stage(1)

    def _spawn_stage(self, stage: int):
        self.marbles = []
        self.stage_time = 0.0
        if stage == 1:
            coords = [(0, 0)]
            for i in range(6):
                a = i * math.tau / 6
                coords.append((math.cos(a) * 62, math.sin(a) * 62))
            for i in range(5):
                a = i * math.tau / 5 + 0.3
                coords.append((math.cos(a) * 120, math.sin(a) * 120))
            king_idx = -1
        elif stage == 2:
            # Diamond Cross with heavy Gold King Marble dead center!
            coords = [(0, 0)]
            for d in (62, 124):
                coords.extend([(d, 0), (-d, 0), (0, d), (0, -d)])
            for d in (88,):
                coords.extend([(d, d), (-d, d), (d, -d), (-d, -d)])
            king_idx = 0
        else:
            # Twin Fortress clusters!
            coords = [(-92, 0), (92, 0)]
            for cx_o in (-92, 92):
                for i in range(6):
                    a = i * math.tau / 6
                    coords.append((cx_o + math.cos(a) * 56, math.sin(a) * 56))
            king_idx = 0

        for idx, (ox, oy) in enumerate(coords):
            is_king = idx == king_idx
            c = "amber" if is_king else self.colors[idx % len(self.colors)]
            self.marbles.append({
                "x": self.ring_cx + ox, "y": self.ring_cy + oy,
                "vx": 0.0, "vy": 0.0, "r": 32.0 if is_king else 24.0,
                "mass": 2.0 if is_king else 1.0, "pts": 100 if is_king else 25,
                "tex": f"marble_{c}", "shooter": False, "king": is_king,
                "scored": False, "ang": random.uniform(0, 360),
            })
        # Shooter marble(s) — 2 shooters in 2P mode!
        self.marbles.append({
            "x": 220.0, "y": SCREEN_H - 140.0, "vx": 0.0, "vy": 0.0, "r": 31.0,
            "mass": 1.65, "pts": 0, "tex": "marble_shooter", "shooter": True, "king": False,
            "scored": False, "ang": 0.0,
        })

    def reset(self):
        super().reset()
        self._start_tournament()

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        self.stage_time += dt
        self.total_time += dt

        for m in self.marbles:
            for b in blobs[:6]:
                dx, dy = m["x"] - b.x, m["y"] - b.y
                dist = math.hypot(dx, dy)
                if 0.5 < dist < m["r"] + b.r * 0.78:
                    nx, ny = dx / dist, dy / dist
                    push = 1.2 if m["shooter"] else 0.75
                    m["vx"] += (b.vx * 0.65 + nx * 360.0) * push * dt * 10.0
                    m["vy"] += (b.vy * 0.65 + ny * 360.0) * push * dt * 10.0
                    spd = math.hypot(m["vx"], m["vy"])
                    if spd > 1180.0:
                        sc = 1180.0 / spd
                        m["vx"], m["vy"] = m["vx"] * sc, m["vy"] * sc

        n = len(self.marbles)
        for i in range(n):
            a = self.marbles[i]
            for j in range(i + 1, n):
                b = self.marbles[j]
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                dist = math.hypot(dx, dy)
                min_d = a["r"] + b["r"]
                if 0.01 < dist < min_d:
                    nx, ny = dx / dist, dy / dist
                    ov = (min_d - dist) * 0.52
                    a["x"] -= nx * ov
                    a["y"] -= ny * ov
                    b["x"] += nx * ov
                    b["y"] += ny * ov
                    rvx, rvy = b["vx"] - a["vx"], b["vy"] - a["vy"]
                    vn = rvx * nx + rvy * ny
                    if vn < 0:
                        imp = -1.94 * vn / (1.0 / a["mass"] + 1.0 / b["mass"])
                        a["vx"] -= (imp / a["mass"]) * nx
                        a["vy"] -= (imp / a["mass"]) * ny
                        b["vx"] += (imp / b["mass"]) * nx
                        b["vy"] += (imp / b["mass"]) * ny
                        if abs(vn) > 90:
                            self.sound.play("marble")
                            self.emit_burst((a["x"] + b["x"]) * 0.5, (a["y"] + b["y"]) * 0.5, (255, 248, 215), 6, 170.0, 14.0)

        drag = math.exp(-1.08 * dt)
        remaining = 0
        for m in self.marbles:
            m["x"] += m["vx"] * dt
            m["y"] += m["vy"] * dt
            m["vx"] *= drag
            m["vy"] *= drag
            m["ang"] = (m["ang"] + math.hypot(m["vx"], m["vy"]) * dt * 0.4) % 360.0
            if m["x"] < m["r"] + 16: m["x"], m["vx"] = m["r"] + 16, abs(m["vx"]) * 0.85
            elif m["x"] > SCREEN_W - m["r"] - 16: m["x"], m["vx"] = SCREEN_W - m["r"] - 16, -abs(m["vx"]) * 0.85
            if m["y"] < m["r"] + 62: m["y"], m["vy"] = m["r"] + 62, abs(m["vy"]) * 0.85
            elif m["y"] > SCREEN_H - m["r"] - 16: m["y"], m["vy"] = SCREEN_H - m["r"] - 16, -abs(m["vy"]) * 0.85
            if not m["shooter"]:
                if not m["scored"] and math.hypot(m["x"] - self.ring_cx, m["y"] - self.ring_cy) > self.ring_r + m["r"]:
                    m["scored"] = True
                    self.knockouts += 1
                    lbl = "KING KNOCKOUT +100!" if m["king"] else f"KNOCKOUT +{m['pts']}"
                    self.add_score(m["pts"], now, (m["x"], m["y"]), (255, 224, 65), lbl)
                    self.sound.play("goal")
                    self.emit_burst(m["x"], m["y"], (255, 225, 95), 22 if m["king"] else 14, 300.0, 22.0, 0.0, "star")
                if not m["scored"]:
                    remaining += 1

        if remaining == 0:
            if self.stage >= self.MAX_STAGES:
                self.match_over = True
                self.rematch_t = 5.5
                self.add_score(250, now, (self.ring_cx, self.ring_cy), (52, 211, 153), "TOURNAMENT CHAMPION!")
                self.sound.play("goal")
            else:
                self.stage += 1
                names = {2: "STAGE 2: DIAMOND KING RING!", 3: "FINAL STAGE 3: TWIN FORTRESS!"}
                self.banner = names[self.stage]
                self.banner_until = now + 2.2
                self.add_score(100, now, (self.ring_cx, self.ring_cy), (52, 211, 153), f"STAGE {self.stage}!")
                self.sound.play("goal")
                self._spawn_stage(self.stage)

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (251, 191, 36))
        rem = sum(1 for m in self.marbles if (not m["shooter"]) and (not m["scored"]))
        for m in self.marbles:
            sz = int(m["r"] * 2)
            a = 135 if m["scored"] else 255
            self.gfx.draw_tex(self.gfx.tex["shadow"], m["x"] + 6, m["y"] + 8, sz, sz, alpha=int(a * 0.5))
            if m["king"] and not m["scored"]:
                self.gfx.draw_tex(self.gfx.tex["glow_white"], m["x"], m["y"], sz * 1.9, sz * 1.9, alpha=130, color=(255, 224, 65))
            extra = 14 if m["shooter"] else 0
            self.gfx.draw_tex(self.gfx.tex[m["tex"]], m["x"], m["y"], sz + extra, sz + extra, angle=m["ang"], alpha=a)

        self.gfx.draw_text(
            f"STAGE {self.stage} / {self.MAX_STAGES}  •  MARBLES LEFT: {rem}  •  TIME {self.total_time:.1f}s",
            SCREEN_W * 0.5, SCREEN_H - 36, "sm", (245, 225, 175), "center",
        )
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, 86, "lg", (255, 228, 70), "center")
        if self.match_over:
            rank = "S" if self.total_time < 70 else ("A" if self.total_time < 120 else "B")
            self.draw_match_card(
                "MARBLES CHAMPION!",
                "All 3 Championship Rings Cleared!",
                [
                    ("Final Score", str(self.score)),
                    ("Marbles Knocked Out", str(self.knockouts)),
                    ("Clear Time", f"{self.total_time:.1f}s"),
                ],
                accent=(251, 191, 36),
                countdown=self.rematch_t,
                rank=rank,
            )
        self.draw_fx()


# ==============================================================================
# 5. 10-PIN PRO BOWLING (Complete Official 10-Frame Scoreboard & 1P/2P Alternating!)
# ==============================================================================

class BowlingScene(BaseScene):
    id = "bowling"
    name = "10-Pin Bowling"
    category = "sports"
    accent = (168, 85, 247)
    description = "Full official 10-frame bowling with live Strike/Spare scoreboard — 1P Solo or 2P Alternating!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("bowling", self._build_alley_tex)
        self._start_game()

    def _build_alley_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((14, 16, 28))
        pygame.draw.polygon(s, (216, 174, 114), [(390, 125), (890, 125), (1055, SCREEN_H), (225, SCREEN_H)])
        return self.gfx.make_tex(s)

    def _start_game(self):
        self.frame_num = 1
        self.ball_num = 1
        self.cur_player = 0  # 0 = P1, 1 = P2 (in 2P mode)
        self.rolls = [[], []]  # list of pin counts per roll for P1 & P2
        self.frame_marks = [[[] for _ in range(10)], [[] for _ in range(10)]]
        self.first_ball_down = 0
        self.strikes = [0, 0]
        self.spares = [0, 0]
        self.match_over = False
        self.rematch_t = 0.0
        self.banner = "FRAME 1 — SWING UP TO BOWL!"
        self.banner_until = 0.0
        self.settle_t = 0.0
        self._rack_pins()
        self._reset_ball()

    @staticmethod
    def _compute_bowling_frames(rolls: list[int]):
        """Official 10-pin bowling cumulative frame scorer (supports Strikes, Spares & 300 Perfect Game)."""
        totals = [None] * 10
        idx = 0
        running = 0
        for f in range(10):
            if idx >= len(rolls):
                break
            if f < 9:
                if rolls[idx] == 10:
                    if idx + 2 < len(rolls):
                        running += 10 + rolls[idx + 1] + rolls[idx + 2]
                        totals[f] = running
                    idx += 1
                else:
                    if idx + 1 >= len(rolls):
                        break
                    s = rolls[idx] + rolls[idx + 1]
                    if s == 10:
                        if idx + 2 < len(rolls):
                            running += 10 + rolls[idx + 2]
                            totals[f] = running
                    else:
                        running += s
                        totals[f] = running
                    idx += 2
            else:
                # 10th frame sum of all balls bowled in frame 10
                rem = rolls[idx:]
                if rem:
                    running += sum(rem)
                    totals[9] = running
                break
        return totals, running

    def _lane_bounds(self, y):
        t = max(0.0, min(1.0, (y - 185.0) / (SCREEN_H - 185.0)))
        return 515.0 + (225.0 - 515.0) * t, 765.0 + (1055.0 - 765.0) * t

    def _rack_pins(self):
        self.pins = []
        rows = [
            (298.0, [0.0]),
            (266.0, [-30.0, 30.0]),
            (236.0, [-58.0, 0.0, 58.0]),
            (208.0, [-84.0, -28.0, 28.0, 84.0]),
        ]
        for y, xs in rows:
            for ox in xs:
                self.pins.append({
                    "x": 640.0 + ox, "y": y, "vx": 0.0, "vy": 0.0,
                    "down": False, "ang": 0.0, "vang": 0.0, "r": 16.0,
                })

    def _reset_ball(self):
        self.ball = {"x": 640.0, "y": 640.0, "vx": 0.0, "vy": 0.0, "ang": 0.0, "gutter": False}
        self.roll_state = "ready"

    def reset(self):
        super().reset()
        self._start_game()

    def _advance_turn(self, is_2p: bool, now: float):
        if is_2p and self.cur_player == 0:
            self.cur_player = 1
            self.ball_num = 1
            self.first_ball_down = 0
            self._rack_pins()
            self.banner = f"PLAYER 2  •  FRAME {self.frame_num}"
            self.banner_until = now + 1.5
        else:
            self.cur_player = 0
            self.frame_num += 1
            self.ball_num = 1
            self.first_ball_down = 0
            if self.frame_num > 10:
                self.match_over = True
                self.rematch_t = 6.0
                self.sound.play("goal")
            else:
                self._rack_pins()
                if is_2p:
                    self.banner = f"PLAYER 1  •  FRAME {self.frame_num}"
                    self.banner_until = now + 1.5

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 4.0 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        b = self.ball
        if self.roll_state == "ready":
            low_blobs = [bl for bl in blobs if bl.y > 400]
            lead = low_blobs[0] if low_blobs else (blobs[0] if blobs else None)
            if lead is not None:
                b["x"] += (max(260.0, min(1020.0, lead.x)) - b["x"]) * min(1.0, dt * 10.0)
                if lead.vy < -220.0 or (lead.y < 540 and lead.speed > 310):
                    b["vy"] = -max(540.0, min(1060.0, abs(lead.vy) * 0.95 + 320.0))
                    b["vx"] = max(-280.0, min(280.0, lead.vx * 0.45))
                    self.roll_state = "rolling"
                    self.sound.play("kick")
                    self.emit_burst(b["x"], b["y"], (192, 132, 252), 10, 220.0, 18.0)

        elif self.roll_state == "rolling":
            b["x"] += b["vx"] * dt
            b["y"] += b["vy"] * dt
            b["ang"] = (b["ang"] + b["vy"] * dt * 0.65) % 360.0
            left, right = self._lane_bounds(b["y"])
            if not b["gutter"] and (b["x"] < left + 16 or b["x"] > right - 16):
                b["gutter"] = True
                b["vx"] *= 0.15
                b["x"] = left - 18 if b["x"] < left + 16 else right + 18
                self.banner = "GUTTER BALL!"
                self.banner_until = now + 1.3
            if not b["gutter"]:
                for p in self.pins:
                    if p["down"]:
                        continue
                    dx, dy = p["x"] - b["x"], p["y"] - b["y"]
                    d = math.hypot(dx, dy)
                    if 0.1 < d < 42.0:
                        nx, ny = dx / d, dy / d
                        p["down"] = True
                        p["vx"] = b["vx"] * 0.55 + nx * 380.0 + random.uniform(-80, 80)
                        p["vy"] = b["vy"] * 0.55 + ny * 380.0
                        p["vang"] = random.choice((-1, 1)) * random.uniform(320, 620)
                        b["vx"] -= nx * 45.0
                        self.sound.play("pins")
                        self.emit_burst(p["x"], p["y"], (255, 240, 190), 8, 220.0, 14.0)
            for i, a in enumerate(self.pins):
                if not a["down"]:
                    continue
                for j, c in enumerate(self.pins):
                    if i == j or c["down"]:
                        continue
                    dx, dy = c["x"] - a["x"], c["y"] - a["y"]
                    d = math.hypot(dx, dy)
                    if 0.1 < d < 36.0 and math.hypot(a["vx"], a["vy"]) > 90.0:
                        nx, ny = dx / d, dy / d
                        c["down"] = True
                        c["vx"] = a["vx"] * 0.72 + nx * 240.0
                        c["vy"] = a["vy"] * 0.72 + ny * 240.0
                        c["vang"] = random.choice((-1, 1)) * random.uniform(280, 560)
                        self.sound.play("pins")
            if b["y"] < 190.0:
                self.roll_state = "settle"
                self.settle_t = 1.35

        elif self.roll_state == "settle":
            self.settle_t -= dt
            if self.settle_t <= 0.0:
                p_idx = self.cur_player
                f_idx = self.frame_num - 1
                knocked = sum(1 for p in self.pins if p["down"])
                self.rolls[p_idx].append(knocked)
                marks = self.frame_marks[p_idx][f_idx]

                if self.ball_num == 1:
                    self.first_ball_down = knocked
                    if knocked == 10:
                        marks.append("X")
                        self.strikes[p_idx] += 1
                        self.banner = "STRIKE!!"
                        self.banner_until = now + 1.8
                        self.sound.play("goal")
                        self.emit_burst(640, 250, (255, 225, 60), 34, 460.0, 28.0, 100.0, "star")
                        if self.frame_num == 10:
                            self.ball_num = 2
                            self._rack_pins()
                        else:
                            self._advance_turn(is_2p, now)
                    else:
                        marks.append("-" if knocked == 0 else str(knocked))
                        self.pins = [p for p in self.pins if not p["down"]]
                        self.ball_num = 2
                elif self.ball_num == 2:
                    all_down = len(self.pins) == knocked
                    if self.frame_num == 10 and self.first_ball_down == 10:
                        marks.append("X" if knocked == 10 else ("-" if knocked == 0 else str(knocked)))
                        if knocked == 10:
                            self.strikes[p_idx] += 1
                            self._rack_pins()
                        else:
                            self.pins = [p for p in self.pins if not p["down"]]
                        self.ball_num = 3
                    elif all_down:
                        marks.append("/")
                        self.spares[p_idx] += 1
                        self.banner = "SPARE!!"
                        self.banner_until = now + 1.8
                        self.sound.play("goal")
                        self.emit_burst(640, 250, (52, 211, 153), 26, 400.0, 24.0, 100.0, "star")
                        if self.frame_num == 10:
                            self.ball_num = 3
                            self._rack_pins()
                        else:
                            self._advance_turn(is_2p, now)
                    else:
                        marks.append("-" if knocked == 0 else str(knocked))
                        self._advance_turn(is_2p, now)
                else:
                    # 10th Frame 3rd bonus ball!
                    marks.append("X" if knocked == 10 else ("-" if knocked == 0 else str(knocked)))
                    if knocked == 10:
                        self.strikes[p_idx] += 1
                    self._advance_turn(is_2p, now)

                _, p1_tot = self._compute_bowling_frames(self.rolls[0])
                self.score = p1_tot
                self.best = max(self.best, self.score)
                self._reset_ball()

        for p in self.pins:
            if p["down"]:
                p["x"] = max(420.0, min(860.0, p["x"] + p["vx"] * dt))
                p["y"] = max(188.0, min(425.0, p["y"] + p["vy"] * dt))
                p["vx"] *= math.exp(-2.6 * dt)
                p["vy"] *= math.exp(-2.6 * dt)
                p["ang"] = (p["ang"] + p["vang"] * dt) % 360.0

    def _draw_scoreboard(self, is_2p: bool):
        p_idx = self.cur_player
        totals, cur_tot = self._compute_bowling_frames(self.rolls[p_idx])
        sx, sy, fw, fh = 110, 62, 106, 56
        self.gfx.draw_rect(sx - 6, sy - 4, fw * 10 + 12, fh + 8, (8, 12, 24, 222))
        col = (34, 211, 238) if p_idx == 0 else (244, 114, 182)
        for i in range(10):
            fx = sx + i * fw
            act = (i + 1) == self.frame_num
            self.gfx.draw_rect(fx + 2, sy, fw - 4, fh, (28, 38, 66, 235) if act else (14, 20, 36, 215))
            self.gfx.draw_rect_outline(fx + 2, sy, fw - 4, fh, (*col, 255) if act else (95, 115, 148, 160))
            self.gfx.draw_text(str(i + 1), fx + 8, sy + 2, "sm", (150, 175, 205), shadow=False)
            mk = " ".join(self.frame_marks[p_idx][i])
            if mk:
                self.gfx.draw_text(mk, fx + fw - 8, sy + 2, "sm", (255, 225, 75), "right", shadow=False)
            if totals[i] is not None:
                self.gfx.draw_text(str(totals[i]), fx + fw * 0.5, sy + 28, "md", (255, 255, 255), "center", shadow=False)
        lbl = f"{'P1' if p_idx == 0 else 'P2'} BOWLING  •  FRAME {min(10, self.frame_num)}/10  •  TOTAL {cur_tot}"
        if is_2p:
            _, t1 = self._compute_bowling_frames(self.rolls[0])
            _, t2 = self._compute_bowling_frames(self.rolls[1])
            lbl = f"{'P1 TURN' if p_idx == 0 else 'P2 TURN'}  •  P1: {t1}  |  P2: {t2}  •  FRAME {min(10, self.frame_num)}/10"
        self.gfx.draw_text(lbl, SCREEN_W * 0.5, sy + fh + 10, "sm", (230, 220, 255), "center")

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        is_2p = getattr(state, "play_mode", "1p") == "2p"
        self._draw_scoreboard(is_2p)

        for p in sorted(self.pins, key=lambda item: item["y"]):
            scale = 0.70 + (p["y"] - 190.0) / 500.0 * 0.44
            w, h = 44 * scale, 96 * scale
            self.gfx.draw_tex(self.gfx.tex["shadow"], p["x"] + 5, p["y"] + h * 0.38, w * 1.1, w * 0.55, alpha=115)
            self.gfx.draw_tex(self.gfx.tex["bowling_pin"], p["x"], p["y"], w, h, angle=p["ang"])

        b = self.ball
        if self.roll_state != "settle" and b["y"] >= 190.0 and not self.match_over:
            bscale = 0.48 + max(0.0, (b["y"] - 190.0) / (SCREEN_H - 190.0)) * 0.72
            bsz = 104 * bscale
            self.gfx.draw_tex(self.gfx.tex["shadow"], b["x"] + 8, b["y"] + bsz * 0.25, bsz, bsz * 0.5, alpha=130)
            self.gfx.draw_tex(self.gfx.tex["bowling_ball"], b["x"], b["y"], bsz, bsz, angle=b["ang"])

        if self.roll_state == "ready" and not self.match_over:
            self.gfx.draw_text("SWING UP TO BOWL!", b["x"], b["y"] - 72, "sm", (255, 232, 110), "center")
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, SCREEN_H * 0.44, "xl", (255, 225, 65), "center")

        if self.match_over:
            _, t1 = self._compute_bowling_frames(self.rolls[0])
            _, t2 = self._compute_bowling_frames(self.rolls[1])
            if is_2p:
                title = "PLAYER 1 WINS!" if t1 > t2 else ("PLAYER 2 WINS!" if t2 > t1 else "TIE GAME!")
                stats = [("Player 1 Final", f"{t1} ({self.strikes[0]} Strikes)"), ("Player 2 Final", f"{t2} ({self.strikes[1]} Strikes)")]
            else:
                title = "10-FRAME GAME COMPLETE!"
                stats = [("Final Score", f"{t1} / 300"), ("Strikes", str(self.strikes[0])), ("Spares", str(self.spares[0]))]
            rank = "S" if max(t1, t2) >= 200 else ("A" if max(t1, t2) >= 140 else "B")
            self.draw_match_card(title, "Official 10-Pin Championship", stats, (168, 85, 247), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 6. REFLEX BOXING CHAMPIONSHIP (3-Round Bout + 2P Split-Ring Versus!)
# ==============================================================================

class BoxingScene(BaseScene):
    id = "boxing"
    name = "Reflex Boxing"
    category = "sports"
    accent = (244, 63, 94)
    description = "Full 3-round boxing championship with punch power & accuracy — 1P Solo or 2P Split-Ring!"

    CALLOUTS = [("JAB!", "box_pad_cyan", (34, 211, 238)),
                ("CROSS!", "box_pad_red", (244, 63, 94)),
                ("HOOK!", "box_pad_gold", (251, 191, 36))]
    ROUND_LEN = 30.0
    MAX_ROUNDS = 3

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("boxing", self._build_ring_tex)
        self._start_bout()

    def _build_ring_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((18, 16, 30))
        return self.gfx.make_tex(s)

    def _start_bout(self):
        self.pads = []
        self.round_num = 1
        self.round_t = self.ROUND_LEN
        self.intermission = 1.4
        self.spawn_t = 0.25
        self.last_power = 0.0
        self.peak_power = 0.0
        self.hits = 0
        self.missed = 0
        self.p1_pts = 0
        self.p2_pts = 0
        self.shake_t = 0.0
        self.match_over = False
        self.rematch_t = 0.0

    def reset(self):
        super().reset()
        self._start_bout()

    def _spawn_pad(self, now, is_2p: bool):
        lbl, tkey, col = random.choice(self.CALLOUTS)
        life = max(1.15, 2.15 - (self.round_num - 1) * 0.28)
        if is_2p:
            # Spawn mirrored fair pads on Left (P1) and Right (P2)
            for side, rx0, rx1, s_tex, s_col in (
                (1, 160, 560, "box_pad_cyan", (34, 211, 238)),
                (2, 720, 1120, "box_pad_red", (244, 63, 94)),
            ):
                self.pads.append({
                    "x": random.uniform(rx0, rx1), "y": random.uniform(175, SCREEN_H - 185),
                    "label": lbl, "tex": s_tex, "col": s_col, "side": side,
                    "life": life, "max_life": life, "born": now,
                })
        else:
            self.pads.append({
                "x": random.uniform(220, SCREEN_W - 220), "y": random.uniform(175, SCREEN_H - 185),
                "label": lbl, "tex": tkey, "col": col, "side": 0,
                "life": life, "max_life": life, "born": now,
            })

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.shake_t = max(0.0, self.shake_t - dt)
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        if self.intermission > 0:
            self.intermission -= dt
            return

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        self.round_t -= dt
        if self.round_t <= 0:
            self.pads.clear()
            if self.round_num >= self.MAX_ROUNDS:
                self.match_over = True
                self.rematch_t = 5.5
                self.sound.play("goal")
                return
            self.round_num += 1
            self.round_t = self.ROUND_LEN
            self.intermission = 1.8
            self.sound.play("robot_ko")
            return

        self.spawn_t -= dt
        cap = 4 if is_2p else 3
        if self.spawn_t <= 0 and len(self.pads) < cap:
            self._spawn_pad(now, is_2p)
            self.spawn_t = max(0.45, 0.95 - (self.round_num - 1) * 0.16)

        alive = []
        for p in self.pads:
            p["life"] -= dt
            if p["life"] <= 0:
                self.missed += 1
                continue
            hit_b = None
            if now - p["born"] > 0.20:
                for b in blobs[:6]:
                    if (p["x"] - b.x) ** 2 + (p["y"] - b.y) ** 2 <= (68 + b.r * 0.72) ** 2:
                        hit_b = b
                        break
            if hit_b is not None:
                fx, fy = sample_flow_at(flow, p["x"], p["y"], 70.0)
                pwr = min(100.0, max(22.0, (hit_b.speed * 0.65 + math.hypot(fx, fy) * 0.45) / 11.5))
                self.last_power = pwr
                self.peak_power = max(self.peak_power, pwr)
                self.hits += 1
                self.shake_t = 0.14
                self.sound.play("punch")
                pts = 50 if pwr >= 78 else (25 if pwr >= 48 else 15)
                tag = f"KO SMASH! {int(pwr)}%" if pwr >= 78 else (f"HEAVY! {int(pwr)}%" if pwr >= 48 else f"SOLID! {int(pwr)}%")
                tc = (255, 225, 60) if pwr >= 78 else p["col"]
                if p["side"] == 1:
                    self.p1_pts += pts
                elif p["side"] == 2:
                    self.p2_pts += pts
                self.add_score(pts, now, (p["x"], p["y"] - 20), tc, tag)
                self.emit_burst(p["x"], p["y"], tc, 18 if pwr >= 75 else 10, 380.0, 26.0, 90.0, "star")
            else:
                alive.append(p)
        self.pads = alive

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        sx = random.randint(-7, 7) if self.shake_t > 0 else 0
        sy = random.randint(-5, 5) if self.shake_t > 0 else 0
        is_2p = getattr(state, "play_mode", "1p") == "2p"
        if is_2p:
            self.gfx.draw_line((SCREEN_W * 0.5, 64), (SCREEN_W * 0.5, SCREEN_H - 60), (255, 255, 255, 65))
            self.gfx.draw_text(f"P1: {self.p1_pts}", 180, 74, "lg", (34, 211, 238), "center")
            self.gfx.draw_text(f"P2: {self.p2_pts}", SCREEN_W - 180, 74, "lg", (244, 63, 94), "center")

        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (255, 110, 130))

        ring = self.gfx.tex["aura_ring"]
        for p in self.pads:
            frac = max(0.0, min(1.0, p["life"] / p["max_life"]))
            px, py = p["x"] + sx, p["y"] + sy
            self.gfx.draw_tex(ring, px, py, 126 + frac * 72, 126 + frac * 72, alpha=165, color=p["col"])
            self.gfx.draw_tex(self.gfx.tex["shadow"], px + 10, py + 12, 128, 152, alpha=110)
            self.gfx.draw_tex(self.gfx.tex[p["tex"]], px, py, 118, 150)
            self.gfx.draw_text(p["label"], px, py - 12, "md", (255, 255, 255), "center")

        self.draw_timer_bar(
            SCREEN_W * 0.5 - 190, 92, 380, self.round_t / self.ROUND_LEN,
            (251, 191, 36) if self.round_t < 8 else (244, 63, 94),
            f"ROUND {self.round_num} / {self.MAX_ROUNDS}  •  {int(math.ceil(self.round_t))}s",
        )
        # Bottom punch power meter
        self.draw_timer_bar(
            SCREEN_W * 0.5 - 160, SCREEN_H - 40, 320, self.last_power / 100.0,
            (255, 220, 50) if self.last_power >= 75 else (244, 63, 94),
            f"PUNCH POWER: {int(self.last_power)}%",
        )

        if self.intermission > 0 and not self.match_over:
            self.gfx.draw_text(f"ROUND {self.round_num} — HANDS UP!", SCREEN_W * 0.5, SCREEN_H * 0.44, "xl", (255, 224, 65), "center")

        if self.match_over:
            acc = int(100.0 * self.hits / max(1, self.hits + self.missed))
            title = ("P1 WINS THE BOUT!" if self.p1_pts > self.p2_pts else ("P2 WINS THE BOUT!" if self.p2_pts > self.p1_pts else "DRAW BOUT!")) if is_2p else "CHAMPIONSHIP BOUT COMPLETE!"
            stats = [
                ("Total Score", str(self.score)),
                ("Punches Landed / Accuracy", f"{self.hits} ({acc}%)"),
                ("Peak Punch Power", f"{int(self.peak_power)}%"),
            ]
            if is_2p:
                stats = [("P1 Cyan Score", str(self.p1_pts)), ("P2 Red Score", str(self.p2_pts)), ("Peak Punch Power", f"{int(self.peak_power)}%")]
            rank = "S" if acc >= 82 and self.hits >= 25 else ("A" if acc >= 65 else "B")
            self.draw_match_card(title, "3-Round Reflex Boxing Results", stats, (244, 63, 94), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 7. NEON ARCADE PINBALL (Complete 3-Ball Cabinet + Multiplier, Ball Save & Extra Ball!)
# ==============================================================================

class NeonPinballScene(BaseScene):
    id = "neon_pinball"
    name = "Neon Arcade Pinball"
    category = "sports"
    accent = (34, 211, 238)
    description = "Full 3-ball neon pinball cabinet with Ball Save, 5x Multiplier, Extra Ball & Multiball!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("pinball")
        self.bumpers = [
            {"x": 640.0, "y": 245.0, "r": 42.0, "tex": "bumper_cyan", "col": (34, 211, 238), "flash": 0.0, "pts": 50},
            {"x": 510.0, "y": 355.0, "r": 38.0, "tex": "bumper_gold", "col": (251, 191, 36), "flash": 0.0, "pts": 40},
            {"x": 770.0, "y": 355.0, "r": 38.0, "tex": "bumper_pink", "col": (244, 63, 140), "flash": 0.0, "pts": 40},
        ]
        self.targets = [
            {"x": 360.0, "y": 170.0, "lit": False},
            {"x": 540.0, "y": 135.0, "lit": False},
            {"x": 740.0, "y": 135.0, "lit": False},
            {"x": 920.0, "y": 170.0, "lit": False},
        ]
        self.fl_left = {"px": 455.0, "py": 625.0, "ang": 0.42, "rest": 0.42, "up": -0.48, "len": 152.0, "active": 0.0}
        self.fl_right = {"px": 825.0, "py": 625.0, "ang": math.pi - 0.42, "rest": math.pi - 0.42, "up": math.pi + 0.48, "len": 152.0, "active": 0.0}
        self._start_cabinet()

    def _start_cabinet(self):
        self.balls_left = 3
        self.ball_num = 1
        self.mult = 1
        self.extra_ball_awarded = False
        self.ball_save_t = 4.5
        self.multiballs_hit = 0
        self.bumper_hits = 0
        self.match_over = False
        self.rematch_t = 0.0
        self.balls = []
        for t in self.targets:
            t["lit"] = False
        self.banner = "BALL 1 — BALL SAVE ACTIVE!"
        self.banner_until = 0.0
        self._launch_ball()

    def _launch_ball(self, x=None, y=None):
        self.balls.append({
            "x": x if x is not None else random.uniform(520, 760),
            "y": y if y is not None else 118.0,
            "vx": random.uniform(-220, 220), "vy": random.uniform(60, 140),
            "r": 21.0, "trail": [],
        })

    def reset(self):
        super().reset()
        self._start_cabinet()

    def _collide_segment(self, b, x1, y1, x2, y2, boost_vy=0.0, boost_vx=0.0, bounce=0.88):
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 < 1.0:
            return False
        t = max(0.0, min(1.0, ((b["x"] - x1) * dx + (b["y"] - y1) * dy) / l2))
        cx, cy = x1 + t * dx, y1 + t * dy
        nx, ny = b["x"] - cx, b["y"] - cy
        dist = math.hypot(nx, ny)
        min_d = b["r"] + 12.0
        if 0.05 < dist < min_d:
            nx /= dist
            ny /= dist
            b["x"], b["y"] = cx + nx * (min_d + 1.5), cy + ny * (min_d + 1.5)
            vn = b["vx"] * nx + b["vy"] * ny
            if vn < 0:
                b["vx"] -= (1.0 + bounce) * vn * nx
                b["vy"] -= (1.0 + bounce) * vn * ny
            b["vx"] += boost_vx
            b["vy"] += boost_vy
            return True
        return False

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.8 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        self.ball_save_t = max(0.0, self.ball_save_t - dt)
        if not self.extra_ball_awarded and self.score >= 2000:
            self.extra_ball_awarded = True
            self.balls_left += 1
            self.banner = "EXTRA BALL AWARDED!"
            self.banner_until = now + 2.2
            self.sound.play("goal")

        left_trig = any(b.x < SCREEN_W * 0.52 for b in blobs[:6])
        right_trig = any(b.x > SCREEN_W * 0.48 for b in blobs[:6])
        if left_trig:
            if self.fl_left["active"] <= 0.02:
                self.sound.play("clack")
            self.fl_left["active"] = 0.20
        if right_trig:
            if self.fl_right["active"] <= 0.02:
                self.sound.play("clack")
            self.fl_right["active"] = 0.20

        for fl in (self.fl_left, self.fl_right):
            fl["active"] = max(0.0, fl["active"] - dt)
            fl["ang"] += ((fl["up"] if fl["active"] > 0 else fl["rest"]) - fl["ang"]) * min(1.0, dt * 28.0)
        for bmp in self.bumpers:
            bmp["flash"] = max(0.0, bmp["flash"] - dt * 3.5)

        l_tip = (self.fl_left["px"] + math.cos(self.fl_left["ang"]) * self.fl_left["len"],
                 self.fl_left["py"] + math.sin(self.fl_left["ang"]) * self.fl_left["len"])
        r_tip = (self.fl_right["px"] + math.cos(self.fl_right["ang"]) * self.fl_right["len"],
                 self.fl_right["py"] + math.sin(self.fl_right["ang"]) * self.fl_right["len"])

        alive_balls = []
        for b in self.balls:
            b["vy"] += 590.0 * dt
            spd = math.hypot(b["vx"], b["vy"])
            if spd > 1250.0:
                s = 1250.0 / spd
                b["vx"], b["vy"] = b["vx"] * s, b["vy"] * s
            b["x"] += b["vx"] * dt
            b["y"] += b["vy"] * dt
            b["trail"].append((b["x"], b["y"]))
            if len(b["trail"]) > 10:
                b["trail"].pop(0)

            if b["x"] < 148.0 + b["r"]: b["x"], b["vx"] = 148.0 + b["r"], abs(b["vx"]) * 0.85
            elif b["x"] > SCREEN_W - 148.0 - b["r"]: b["x"], b["vx"] = SCREEN_W - 148.0 - b["r"], -abs(b["vx"]) * 0.85
            if b["y"] < 82.0 + b["r"]: b["y"], b["vy"] = 82.0 + b["r"], abs(b["vy"]) * 0.85

            self._collide_segment(b, 148.0, 505.0, self.fl_left["px"], self.fl_left["py"], bounce=0.72)
            self._collide_segment(b, SCREEN_W - 148.0, 505.0, self.fl_right["px"], self.fl_right["py"], bounce=0.72)

            if self._collide_segment(
                b, self.fl_left["px"], self.fl_left["py"], l_tip[0], l_tip[1],
                boost_vy=-620.0 if self.fl_left["active"] > 0 else 0.0,
                boost_vx=random.uniform(90, 240) if self.fl_left["active"] > 0 else 0.0, bounce=0.92,
            ) and self.fl_left["active"] > 0:
                self.sound.play("kick")
                self.emit_burst(b["x"], b["y"], (34, 211, 238), 10, 280.0, 18.0)

            if self._collide_segment(
                b, self.fl_right["px"], self.fl_right["py"], r_tip[0], r_tip[1],
                boost_vy=-620.0 if self.fl_right["active"] > 0 else 0.0,
                boost_vx=-random.uniform(90, 240) if self.fl_right["active"] > 0 else 0.0, bounce=0.92,
            ) and self.fl_right["active"] > 0:
                self.sound.play("kick")
                self.emit_burst(b["x"], b["y"], (244, 63, 140), 10, 280.0, 18.0)

            for bmp in self.bumpers:
                dx, dy = b["x"] - bmp["x"], b["y"] - bmp["y"]
                d = math.hypot(dx, dy)
                md = b["r"] + bmp["r"]
                if 0.1 < d < md:
                    nx, ny = dx / d, dy / d
                    b["x"], b["y"] = bmp["x"] + nx * (md + 2.0), bmp["y"] + ny * (md + 2.0)
                    b["vx"] = nx * 690.0 + random.uniform(-60, 60)
                    b["vy"] = ny * 690.0 - 80.0
                    bmp["flash"] = 1.0
                    self.bumper_hits += 1
                    pts = bmp["pts"] * self.mult
                    self.sound.play("marble")
                    self.add_score(pts, now, (bmp["x"], bmp["y"] - 36), bmp["col"], f"+{pts}")
                    self.emit_burst(bmp["x"] + nx * bmp["r"], bmp["y"] + ny * bmp["r"], bmp["col"], 14, 340.0, 22.0)

            for tgt in self.targets:
                if not tgt["lit"] and (b["x"] - tgt["x"]) ** 2 + (b["y"] - tgt["y"]) ** 2 < 46.0 ** 2:
                    tgt["lit"] = True
                    pts = 75 * self.mult
                    self.sound.play("goal")
                    self.add_score(pts, now, (tgt["x"], tgt["y"]), (251, 191, 36), f"TARGET +{pts}")
                    self.emit_burst(tgt["x"], tgt["y"], (251, 191, 36), 14, 280.0, 22.0, 0.0, "star")
                    if all(t["lit"] for t in self.targets):
                        for t in self.targets:
                            t["lit"] = False
                        self.mult = min(5, self.mult + 1)
                        self.multiballs_hit += 1
                        self.banner = f"MULTIBALL + {self.mult}x MULTIPLIER!"
                        self.banner_until = now + 2.2
                        self.add_score(250 * self.mult, now, (640, 290), (52, 211, 153), "MULTIBALL!")
                        self.sound.play("goal")
                        if len(self.balls) < 3:
                            self._launch_ball(640.0, 120.0)

            if b["y"] < SCREEN_H + 45:
                alive_balls.append(b)

        self.balls = alive_balls
        if not self.balls:
            if self.ball_save_t > 0:
                self.banner = "BALL SAVED! FREE RELAUNCH!"
                self.banner_until = now + 1.5
                self._launch_ball()
            else:
                self.balls_left -= 1
                if self.balls_left <= 0:
                    self.match_over = True
                    self.rematch_t = 5.5
                    self.sound.play("bomb")
                else:
                    self.ball_num += 1
                    self.mult = 1
                    self.ball_save_t = 4.5
                    self.banner = f"BALL {self.ball_num}  •  BALL SAVE ACTIVE!"
                    self.banner_until = now + 1.8
                    self._launch_ball()

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]

        for tgt in self.targets:
            col = (255, 224, 64) if tgt["lit"] else (60, 180, 210)
            self.gfx.draw_tex(glow, tgt["x"], tgt["y"], 64 if tgt["lit"] else 42, 64 if tgt["lit"] else 42,
                              alpha=210 if tgt["lit"] else 115, color=col)
            self.gfx.draw_rect(tgt["x"] - 18, tgt["y"] - 8, 36, 16, (*col, 240))

        for bmp in self.bumpers:
            sz = bmp["r"] * 2 + 24 + bmp["flash"] * 22
            self.gfx.draw_tex(self.gfx.tex["shadow"], bmp["x"] + 6, bmp["y"] + 8, sz, sz, alpha=125)
            self.gfx.draw_tex(self.gfx.tex[bmp["tex"]], bmp["x"], bmp["y"], sz, sz)
            if bmp["flash"] > 0.05:
                self.gfx.draw_tex(glow, bmp["x"], bmp["y"], sz * 1.5, sz * 1.5, alpha=int(bmp["flash"] * 170), color=bmp["col"])

        for fl, tkey, col in ((self.fl_left, "flipper_cyan", (34, 211, 238)),
                              (self.fl_right, "flipper_pink", (244, 63, 140))):
            mid_x = fl["px"] + math.cos(fl["ang"]) * (fl["len"] * 0.46)
            mid_y = fl["py"] + math.sin(fl["ang"]) * (fl["len"] * 0.46)
            deg = math.degrees(fl["ang"])
            if fl["active"] > 0:
                self.gfx.draw_tex(glow, mid_x, mid_y, 190, 96, angle=deg, alpha=115, color=col)
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], mid_x + 5, mid_y + 8, 174, 46, angle=deg, alpha=110)
            self.gfx.draw_tex(self.gfx.tex[tkey], mid_x, mid_y, 174, 46, angle=deg)

        for b in self.balls:
            for i, (tx, ty) in enumerate(b["trail"]):
                frac = (i + 1) / max(1, len(b["trail"]))
                self.gfx.draw_tex(glow, tx, ty, 38 * frac, 38 * frac, alpha=int(frac * 90), color=(140, 235, 255))
            self.gfx.draw_tex(self.gfx.tex["shadow"], b["x"] + 5, b["y"] + 7, 46, 46, alpha=130)
            self.gfx.draw_tex(self.gfx.tex["pinball"], b["x"], b["y"], 48, 48)

        save_str = "  •  BALL SAVE!" if self.ball_save_t > 0 else ""
        self.gfx.draw_text(
            f"BALLS LEFT: {self.balls_left}  •  BONUS {self.mult}x{save_str}  •  WAVE LEFT / RIGHT TO FLIP",
            SCREEN_W * 0.5, SCREEN_H - 36, "sm", (180, 235, 255), "center",
        )
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, SCREEN_H * 0.46, "lg", (255, 228, 70), "center")
        if self.match_over:
            rank = "S" if self.score >= 3000 else ("A" if self.score >= 1500 else "B")
            self.draw_match_card(
                "PINBALL GAME OVER!",
                f"High Score: {self.best}",
                [
                    ("Final Score", str(self.score)),
                    ("Bumper Hits", str(self.bumper_hits)),
                    ("Multiballs Unlocked", str(self.multiballs_hit)),
                ],
                accent=(34, 211, 238),
                countdown=self.rematch_t,
                rank=rank,
            )
        self.draw_fx()
