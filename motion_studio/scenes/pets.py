"""Interactive Pet Scenes — Engineered specifically for Cat & Dog vision & prey instincts:
8.  Cat: Mouse & Laser Hunt (Prey-drive mouse peeking from baseboards + darting laser dot)
9.  Cat: High-Contrast Fish Pond (Vivid darting orange/cyan fish on dark water + splashes)
10. Cat: Flutter Butterfly Garden (Flapping butterflies that land to tempt pounces)
11. Dog: Tennis Ball & Squirrel Yard (Canine yellow/blue dichromatic high-contrast palette!)
"""

import math
import random
import numpy as np
import pygame
from pygame._sdl2.video import Texture

from ..vision import SCREEN_W, SCREEN_H
from .base import BaseScene


# ==============================================================================
# 8. CAT: MOUSE & LASER HUNT
# ==============================================================================

class CatMouseLaserScene(BaseScene):
    id = "pet_cat_mouse"
    name = "Cat: Mouse & Laser"
    category = "pets"
    accent = (244, 114, 182)
    uses_score = False
    description = "Erratic furry mouse peeking from baseboard holes + jittering red laser dot with squeaks!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("pet_hardwood", self._build_floor_tex)
        self.holes = [(110, 125), (SCREEN_W - 110, 125), (110, SCREEN_H - 90), (SCREEN_W - 110, SCREEN_H - 90)]
        self.mouse = {
            "x": 220.0, "y": 360.0, "ang": 0.0, "spd": 0.0,
            "state": "dart", "timer": 1.4, "tx": 860.0, "ty": 420.0,
            "tail": [[200.0, 360.0] for _ in range(7)],
            "paw_cd": 0.0,
        }
        self.laser = {
            "x": 640.0, "y": 360.0, "tx": 780.0, "ty": 300.0,
            "timer": 0.9, "pause": False, "jit": 0.0, "paw_cd": 0.0,
        }

    def _build_floor_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        # Warm muted oak hardwood floor (low visual clutter so mouse & laser pop!)
        for y in range(0, SCREEN_H, 64):
            v = 38 + ((y // 64) % 3) * 5
            pygame.draw.rect(s, (v + 16, v + 8, v), (0, y, SCREEN_W, 64))
            pygame.draw.line(s, (22, 16, 12), (0, y), (SCREEN_W, y), 2)
        # 4 dark mouse burrow holes near corners
        for hx, hy in ((110, 125), (SCREEN_W - 110, 125), (110, SCREEN_H - 90), (SCREEN_W - 110, SCREEN_H - 90)):
            pygame.draw.circle(s, (14, 10, 8), (hx, hy), 42)
            pygame.draw.circle(s, (56, 42, 30), (hx, hy), 42, 4)
        return self.gfx.make_tex(s)

    def _pick_mouse_target(self, away_from=None):
        m = self.mouse
        for _ in range(8):
            tx = random.uniform(130, SCREEN_W - 130)
            ty = random.uniform(120, SCREEN_H - 110)
            if away_from is None or math.hypot(tx - away_from[0], ty - away_from[1]) > 340:
                m["tx"], m["ty"] = tx, ty
                return

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        # --- MOUSE PREY-DRIVE AI (peek -> pause/twitch -> erratic dart!) ---
        m = self.mouse
        m["paw_cd"] = max(0.0, m["paw_cd"] - dt)
        m["timer"] -= dt

        # Check cat paw swat!
        if m["paw_cd"] <= 0:
            for b in blobs[:6]:
                if (m["x"] - b.x) ** 2 + (m["y"] - b.y) ** 2 <= (58 + b.r * 0.7) ** 2:
                    m["paw_cd"] = 0.55
                    m["state"] = "bolt"
                    m["timer"] = 0.9
                    self._pick_mouse_target(away_from=(b.x, b.y))
                    self.sound.play("squeak")
                    self.emit_burst(m["x"], m["y"], (255, 210, 235), 14, 300.0, 20.0, 0.0, "star")
                    break

        if m["state"] in ("dart", "bolt"):
            dx, dy = m["tx"] - m["x"], m["ty"] - m["y"]
            dist = math.hypot(dx, dy)
            target_spd = 520.0 if m["state"] == "bolt" else 285.0
            if dist < 32 or m["timer"] <= 0:
                m["state"] = "pause"
                m["timer"] = random.uniform(0.55, 1.5)
                m["spd"] = 0.0
            else:
                want_a = math.atan2(dy, dx) + math.sin(now * 14.0) * 0.12
                diff = (want_a - m["ang"] + math.pi) % math.tau - math.pi
                m["ang"] += max(-9.0 * dt, min(9.0 * dt, diff * 10.0 * dt))
                m["spd"] += (target_spd - m["spd"]) * min(1.0, dt * 8.0)
                m["x"] = max(70, min(SCREEN_W - 70, m["x"] + math.cos(m["ang"]) * m["spd"] * dt))
                m["y"] = max(85, min(SCREEN_H - 65, m["y"] + math.sin(m["ang"]) * m["spd"] * dt))
        else:
            # Twitch slightly while frozen — drives cats crazy!
            m["ang"] += math.sin(now * 22.0) * 0.04
            if m["timer"] <= 0:
                m["state"] = "dart"
                m["timer"] = random.uniform(1.0, 2.2)
                self._pick_mouse_target()

        # Update sinuous pink tail segments
        tail = m["tail"]
        bx = m["x"] - math.cos(m["ang"]) * 34
        by = m["y"] - math.sin(m["ang"]) * 34
        tail[0][0], tail[0][1] = bx, by
        for i in range(1, len(tail)):
            px, py = tail[i - 1]
            cx, cy = tail[i]
            ang = math.atan2(cy - py, cx - px) + math.sin(now * 16.0 - i * 0.9) * 0.04
            tail[i][0] = px + math.cos(ang) * 11.0
            tail[i][1] = py + math.sin(ang) * 11.0

        # --- DARTING RED LASER DOT ---
        ls = self.laser
        ls["paw_cd"] = max(0.0, ls["paw_cd"] - dt)
        ls["timer"] -= dt
        ls["jit"] += dt * 32.0
        if ls["paw_cd"] <= 0:
            for b in blobs[:6]:
                if (ls["x"] - b.x) ** 2 + (ls["y"] - b.y) ** 2 <= (46 + b.r * 0.65) ** 2:
                    ls["paw_cd"] = 0.45
                    ls["pause"] = False
                    ls["timer"] = 0.7
                    ls["tx"] = random.uniform(140, SCREEN_W - 140)
                    ls["ty"] = random.uniform(110, SCREEN_H - 100)
                    self.sound.play("squeak")
                    self.emit_burst(ls["x"], ls["y"], (255, 65, 85), 16, 320.0, 22.0)
                    break
        if ls["timer"] <= 0:
            ls["pause"] = random.random() < 0.35
            ls["timer"] = random.uniform(0.35, 1.1) if ls["pause"] else random.uniform(0.5, 1.3)
            ls["tx"] = random.uniform(120, SCREEN_W - 120)
            ls["ty"] = random.uniform(100, SCREEN_H - 90)
        if not ls["pause"]:
            ls["x"] += (ls["tx"] - ls["x"]) * min(1.0, dt * 6.5)
            ls["y"] += (ls["ty"] - ls["y"]) * min(1.0, dt * 6.5)

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        m = self.mouse
        deg = math.degrees(m["ang"])
        self.gfx.draw_tex(self.gfx.tex["shadow_wide"], m["x"] + 8, m["y"] + 12, 118, 66, angle=deg, alpha=115)
        self.gfx.draw_tex(self.gfx.tex["pet_mouse"], m["x"], m["y"], 128, 86, angle=deg)

        # Jittering crisp red laser dot with subtle halo
        ls = self.laser
        lx = ls["x"] + math.sin(ls["jit"]) * 3.5
        ly = ls["y"] + math.cos(ls["jit"] * 1.3) * 3.5
        self.gfx.draw_tex(self.gfx.tex["glow_white"], lx, ly, 54, 54, alpha=155, color=(255, 30, 50))
        self.gfx.draw_tex(self.gfx.tex["glow_white"], lx, ly, 20, 20, alpha=255, color=(255, 220, 220))
        self.draw_fx()


# ==============================================================================
# 9. CAT: HIGH-CONTRAST FISH TANK
# ==============================================================================

class CatFishScene(BaseScene):
    id = "pet_cat_fish"
    name = "Cat: Fish Splash"
    category = "pets"
    accent = (251, 146, 60)
    uses_score = False
    description = "Ultra-high-contrast darting orange & electric-blue minnows that splash when pawed!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zen_koi")
        self.fish = []
        self.ripples = []
        styles = [
            ((255, 118, 25), (255, 240, 210)),
            ((255, 215, 35), (255, 252, 200)),
            ((38, 218, 255), (225, 252, 255)),
            ((255, 78, 52), (255, 248, 242)),
        ]
        for i in range(8):
            bc, sc = styles[i % len(styles)]
            x, y = random.uniform(140, SCREEN_W - 140), random.uniform(120, SCREEN_H - 120)
            a = random.uniform(0, math.tau)
            self.fish.append({
                "x": x, "y": y, "ang": a, "spd": 110.0, "base": random.uniform(95, 145),
                "bc": bc, "sc": sc, "sz": random.uniform(14, 19), "ph": random.uniform(0, math.tau),
                "cd": 0.0, "spine": [[x - k * 10 * math.cos(a), y - k * 10 * math.sin(a)] for k in range(5)],
            })

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        for f in self.fish:
            f["cd"] = max(0.0, f["cd"] - dt)
            f["ph"] += dt * (6.0 + f["spd"] * 0.035)
            f["ang"] += math.sin(now * 1.4 + f["ph"] * 0.2) * 0.9 * dt
            # Soft wall turn
            sx = sy = 0.0
            if f["x"] < 95: sx += 2.0
            elif f["x"] > SCREEN_W - 95: sx -= 2.0
            if f["y"] < 125: sy += 2.6
            elif f["y"] > SCREEN_H - 95: sy -= 2.0
            for b in blobs[:6]:
                dx, dy = f["x"] - b.x, f["y"] - b.y
                d = math.hypot(dx, dy)
                if d < 165 and d > 2:
                    sx += (dx / d) * 5.0
                    sy += (dy / d) * 5.0
                    f["spd"] = 440.0
                    if f["cd"] <= 0 and d < 115:
                        f["cd"] = 0.55
                        self.sound.play("plop")
                        self.ripples.append([b.x, b.y, 14.0, 175.0])
                        self.emit_burst(f["x"], f["y"], (165, 243, 252), 12, 260.0, 16.0)
            if sx != 0 or sy != 0:
                want = math.atan2(sy, sx)
                diff = (want - f["ang"] + math.pi) % math.tau - math.pi
                f["ang"] += max(-7.0 * dt, min(7.0 * dt, diff * 5.0 * dt))
            f["spd"] += (f["base"] - f["spd"]) * min(1.0, dt * 2.5)
            f["x"] = max(30, min(SCREEN_W - 30, f["x"] + math.cos(f["ang"]) * f["spd"] * dt))
            f["y"] = max(65, min(SCREEN_H - 30, f["y"] + math.sin(f["ang"]) * f["spd"] * dt))
            sp = f["spine"]
            sp[0][0], sp[0][1] = f["x"], f["y"]
            for i in range(1, len(sp)):
                px, py = sp[i - 1]
                ang = math.atan2(sp[i][1] - py, sp[i][0] - px) + math.sin(f["ph"] - i * 0.9) * 0.08
                sp[i][0] = px + math.cos(ang) * f["sz"] * 0.78
                sp[i][1] = py + math.sin(ang) * f["sz"] * 0.78

        self.ripples = [[x, y, r + 150 * dt, mr] for x, y, r, mr in self.ripples if r < mr][-20:]

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        ring = self.gfx.tex["ripple_ring"]
        for x, y, r, mr in self.ripples:
            a = int((1.0 - r / mr) * 210)
            self.gfx.draw_tex(ring, x, y, r * 2, r * 2, alpha=a, color=(150, 240, 255))
        has_art = "koi_kohaku" in self.gfx.tex and "koi_gold" in self.gfx.tex
        for idx, f in enumerate(self.fish):
            wiggle = math.sin(f["ph"]) * 6.5
            deg = math.degrees(f["ang"]) + wiggle
            scale = f["sz"] / 15.0
            if has_art:
                tkey = "koi_kohaku" if idx % 2 == 0 else "koi_gold"
                w, h = 138 * scale, 74 * scale
                self.gfx.draw_tex(self.gfx.tex["shadow_wide"], f["x"] + 8, f["y"] + 12, w * 0.9, h * 0.85, angle=deg, alpha=95)
                self.gfx.draw_tex(self.gfx.tex[tkey], f["x"], f["y"], w, h, angle=deg)
            else:
                self.gfx.draw_tex(self.gfx.tex["glow_white"], f["x"], f["y"], f["sz"] * 4.0, f["sz"] * 4.0, alpha=210, color=f["bc"])
        self.draw_fx()


# ==============================================================================
# 10. CAT: BUTTERFLY & BUG GARDEN
# ==============================================================================

class CatButterflyScene(BaseScene):
    id = "pet_cat_butterfly"
    name = "Cat: Butterflies"
    category = "pets"
    accent = (56, 189, 248)
    uses_score = False
    description = "Flapping Monarch & Blue Morpho butterflies that flutter, land to tempt pounces, and scatter!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("whack_meadow")
        self.bflies = []
        for i in range(7):
            self.bflies.append({
                "x": random.uniform(140, SCREEN_W - 140), "y": random.uniform(120, SCREEN_H - 120),
                "tx": random.uniform(140, SCREEN_W - 140), "ty": random.uniform(120, SCREEN_H - 120),
                "ang": 0.0, "color": "orange" if i % 2 == 0 else "blue",
                "state": "fly", "timer": random.uniform(1.0, 2.5), "flap": random.uniform(0, 10), "cd": 0.0,
            })

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        for bf in self.bflies:
            bf["cd"] = max(0.0, bf["cd"] - dt)
            bf["timer"] -= dt
            bf["flap"] += dt * (15.0 if bf["state"] == "fly" else 3.5)
            for b in blobs[:6]:
                if bf["cd"] <= 0 and (bf["x"] - b.x) ** 2 + (bf["y"] - b.y) ** 2 <= (64 + b.r * 0.7) ** 2:
                    bf["cd"] = 0.6
                    bf["state"] = "fly"
                    bf["timer"] = 1.6
                    bf["tx"] = random.uniform(120, SCREEN_W - 120)
                    bf["ty"] = random.uniform(100, SCREEN_H - 100)
                    self.sound.play("squeak")
                    col = (255, 165, 50) if bf["color"] == "orange" else (80, 210, 255)
                    self.emit_burst(bf["x"], bf["y"], col, 16, 300.0, 20.0, 0.0, "star")
                    break
            if bf["state"] == "fly":
                dx, dy = bf["tx"] - bf["x"], bf["ty"] - bf["y"]
                dist = math.hypot(dx, dy)
                if dist < 35 or bf["timer"] <= 0:
                    bf["state"] = "rest"
                    bf["timer"] = random.uniform(0.9, 2.2)
                else:
                    spd = 225.0
                    a = math.atan2(dy, dx) + math.sin(now * 6.0 + bf["flap"] * 0.2) * 0.45
                    bf["ang"] = a
                    bf["x"] = max(60, min(SCREEN_W - 60, bf["x"] + math.cos(a) * spd * dt))
                    bf["y"] = max(80, min(SCREEN_H - 60, bf["y"] + math.sin(a) * spd * dt))
            else:
                if bf["timer"] <= 0:
                    bf["state"] = "fly"
                    bf["timer"] = random.uniform(1.4, 2.8)
                    bf["tx"] = random.uniform(140, SCREEN_W - 140)
                    bf["ty"] = random.uniform(110, SCREEN_H - 110)

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        for bf in self.bflies:
            frame = 0 if math.sin(bf["flap"]) >= 0 else 1
            tkey = f"bfly_{bf['color']}_{frame}"
            deg = math.degrees(bf["ang"]) + 90.0
            self.gfx.draw_tex(self.gfx.tex["shadow"], bf["x"] + 8, bf["y"] + 12, 68, 56, alpha=80)
            self.gfx.draw_tex(self.gfx.tex[tkey], bf["x"], bf["y"], 86, 74, angle=deg)
        self.draw_fx()


# ==============================================================================
# 11. DOG: TENNIS BALL & SQUIRREL YARD (Canine Dichromatic Yellow/Blue Palette!)
# ==============================================================================

class DogBallYardScene(BaseScene):
    id = "pet_dog_yard"
    name = "Dog: Ball & Squirrel"
    category = "pets"
    accent = (234, 242, 42)
    uses_score = False
    description = "Canine yellow/blue high-contrast bouncing squeaky tennis ball & dashing squirrel!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("pet_dog_yard")
        self.bx, self.by = SCREEN_W * 0.45, 220.0
        self.bvx, self.bvy = 240.0, 0.0
        self.bang = 0.0
        self.boop_cd = 0.0
        self.sq = {"x": 220.0, "y": SCREEN_H - 108.0, "vx": 260.0, "pause": 0.0, "hop": 0.0, "cd": 0.0}

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.boop_cd = max(0.0, self.boop_cd - dt)

        # Bouncing squeaky tennis ball with real gravity + nose/paw boops!
        self.bvy += 680.0 * dt
        self.bx += self.bvx * dt
        self.by += self.bvy * dt
        self.bang = (self.bang + self.bvx * dt * 0.55) % 360.0

        floor_y = SCREEN_H - 104.0
        if self.by > floor_y:
            self.by = floor_y
            self.bvy = -max(360.0, abs(self.bvy) * 0.84)
            self.sound.play("boing")
            self.emit_burst(self.bx, floor_y + 32, (245, 240, 60), 8, 180.0, 18.0)
        if self.by < 105.0:
            self.by = 105.0
            self.bvy = abs(self.bvy) * 0.85
        if self.bx < 56.0:
            self.bx, self.bvx = 56.0, abs(self.bvx) * 0.92
            self.sound.play("boing")
        elif self.bx > SCREEN_W - 56.0:
            self.bx, self.bvx = SCREEN_W - 56.0, -abs(self.bvx) * 0.92
            self.sound.play("boing")

        if self.boop_cd <= 0:
            for b in blobs[:6]:
                dx, dy = self.bx - b.x, self.by - b.y
                d = math.hypot(dx, dy)
                if d < 54 + b.r * 0.85 and d > 1:
                    self.boop_cd = 0.25
                    nx, ny = dx / d, dy / d
                    self.bvx = b.vx * 0.75 + nx * 460.0
                    self.bvy = min(-320.0, b.vy * 0.65 + ny * 380.0 - 240.0)
                    self.sound.play("boing")
                    self.emit_burst(self.bx, self.by, (245, 245, 65), 18, 360.0, 26.0, 120.0, "star")
                    break

        # Dashing canine-contrast squirrel along the yard
        sq = self.sq
        sq["cd"] = max(0.0, sq["cd"] - dt)
        sq["hop"] += dt * 14.0
        if sq["pause"] > 0:
            sq["pause"] -= dt
        else:
            sq["x"] += sq["vx"] * dt
            if sq["x"] < 90:
                sq["x"], sq["vx"] = 90, abs(sq["vx"])
                sq["pause"] = random.uniform(0.5, 1.3)
            elif sq["x"] > SCREEN_W - 90:
                sq["x"], sq["vx"] = SCREEN_W - 90, -abs(sq["vx"])
                sq["pause"] = random.uniform(0.5, 1.3)
            elif random.random() < dt * 0.4:
                sq["pause"] = random.uniform(0.4, 1.1)

        if sq["cd"] <= 0:
            for b in blobs[:6]:
                if (sq["x"] - b.x) ** 2 + (sq["y"] - b.y) ** 2 <= (74 + b.r * 0.75) ** 2:
                    sq["cd"] = 0.6
                    sq["pause"] = 0.0
                    sq["vx"] = (420.0 if sq["x"] < SCREEN_W * 0.5 else -420.0)
                    self.sound.play("squeak")
                    self.emit_burst(sq["x"], sq["y"], (80, 180, 255), 16, 320.0, 22.0, 100.0, "star")
                    break

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        # Bouncing yellow tennis ball + dynamic height shadow
        h_frac = max(0.25, 1.0 - (SCREEN_H - 104 - self.by) / 600.0)
        self.gfx.draw_tex(self.gfx.tex["shadow_wide"], self.bx, SCREEN_H - 64, 96 * h_frac, 34 * h_frac, alpha=int(150 * h_frac))
        self.gfx.draw_tex(self.gfx.tex["tennis_ball"], self.bx, self.by, 100, 100, angle=self.bang)

        # Hopping high-contrast blue & yellow squirrel
        sq = self.sq
        hop_y = abs(math.sin(sq["hop"])) * (22.0 if sq["pause"] <= 0 else 4.0)
        self.gfx.draw_tex(self.gfx.tex["shadow_wide"], sq["x"], SCREEN_H - 64, 96, 28, alpha=110)
        self.gfx.draw_tex(self.gfx.tex["dog_squirrel"], sq["x"], sq["y"] - hop_y, 134, 88, flip_x=(sq["vx"] < 0))
        self.draw_fx()


# ==============================================================================
# 12. CAT: AUTUMN LEAF RUSTLE & HIDDEN CRICKETS (NEW!)
# ==============================================================================

class CatAutumnLeavesScene(BaseScene):
    id = "pet_cat_leaves"
    name = "Cat: Autumn Leaves"
    category = "pets"
    accent = (245, 158, 11)
    uses_score = False
    description = "Swipe scattered maple & oak leaves across a forest floor to flush out chirping hidden crickets!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("autumn_leaves")
        self.leaves = []
        self.crickets = []
        self._populate()

    def _populate(self):
        self.leaves = []
        for i in range(28):
            self.leaves.append({
                "x": random.uniform(110, SCREEN_W - 110),
                "y": random.uniform(110, SCREEN_H - 95),
                "vx": 0.0, "vy": 0.0,
                "ang": random.uniform(0, 360), "vang": 0.0,
                "tex": "leaf_maple" if i % 2 == 0 else "leaf_oak",
                "sc": random.uniform(0.82, 1.18),
            })
        self.crickets = []
        for _ in range(4):
            self.crickets.append({
                "x": random.uniform(180, SCREEN_W - 180),
                "y": random.uniform(160, SCREEN_H - 140),
                "ang": random.uniform(0, math.tau),
                "spd": 0.0, "timer": random.uniform(0.4, 1.8),
                "tx": 640.0, "ty": 360.0, "cd": 0.0,
            })

    def reset(self):
        super().reset()
        self._populate()

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        # Scatter autumn leaves physically when swiped!
        for lf in self.leaves:
            for b in blobs[:6]:
                dx, dy = lf["x"] - b.x, lf["y"] - b.y
                d = math.hypot(dx, dy)
                if 1.0 < d < 78.0 + b.r * 0.7:
                    nx, ny = dx / d, dy / d
                    push = 280.0 + min(420.0, b.speed * 0.55)
                    lf["vx"] += (nx * push + b.vx * 0.35) * dt * 8.0
                    lf["vy"] += (ny * push + b.vy * 0.35) * dt * 8.0
                    lf["vang"] += random.uniform(-420, 420) * dt
            lf["x"] += lf["vx"] * dt
            lf["y"] += lf["vy"] * dt
            drag = math.exp(-3.4 * dt)
            lf["vx"] *= drag
            lf["vy"] *= drag
            lf["ang"] = (lf["ang"] + lf["vang"] * dt) % 360.0
            lf["vang"] *= math.exp(-2.8 * dt)
            # Soft bounce back inside forest path
            if lf["x"] < 65: lf["x"], lf["vx"] = 65, abs(lf["vx"]) * 0.6
            elif lf["x"] > SCREEN_W - 65: lf["x"], lf["vx"] = SCREEN_W - 65, -abs(lf["vx"]) * 0.6
            if lf["y"] < 85: lf["y"], lf["vy"] = 85, abs(lf["vy"]) * 0.6
            elif lf["y"] > SCREEN_H - 55: lf["y"], lf["vy"] = SCREEN_H - 55, -abs(lf["vy"]) * 0.6

        # Scurrying hidden emerald crickets darting between leaves
        for cr in self.crickets:
            cr["cd"] = max(0.0, cr["cd"] - dt)
            cr["timer"] -= dt
            for b in blobs[:6]:
                if cr["cd"] <= 0 and (cr["x"] - b.x) ** 2 + (cr["y"] - b.y) ** 2 <= (68 + b.r * 0.75) ** 2:
                    cr["cd"] = 0.55
                    cr["timer"] = 0.85
                    cr["spd"] = 480.0
                    # Bolt to another leaf!
                    dest = random.choice(self.leaves)
                    cr["tx"], cr["ty"] = dest["x"], dest["y"]
                    self.sound.play("squeak")
                    self.emit_burst(cr["x"], cr["y"], (132, 240, 120), 12, 260.0, 18.0)
                    break
            if cr["spd"] > 20.0:
                dx, dy = cr["tx"] - cr["x"], cr["ty"] - cr["y"]
                if math.hypot(dx, dy) < 28 or cr["timer"] <= 0:
                    cr["spd"] = 0.0
                    cr["timer"] = random.uniform(0.8, 2.2)
                else:
                    cr["ang"] = math.atan2(dy, dx) + math.sin(now * 24.0) * 0.14
                    cr["x"] = max(75, min(SCREEN_W - 75, cr["x"] + math.cos(cr["ang"]) * cr["spd"] * dt))
                    cr["y"] = max(95, min(SCREEN_H - 65, cr["y"] + math.sin(cr["ang"]) * cr["spd"] * dt))
            elif cr["timer"] <= 0:
                dest = random.choice(self.leaves)
                cr["tx"], cr["ty"] = dest["x"], dest["y"]
                cr["spd"] = 250.0
                cr["timer"] = 1.4

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        # Draw crickets peeking beneath/between the rustling leaves!
        for cr in self.crickets:
            deg = math.degrees(cr["ang"])
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], cr["x"] + 4, cr["y"] + 6, 76, 44, angle=deg, alpha=95)
            self.gfx.draw_tex(self.gfx.tex["bug_cricket"], cr["x"], cr["y"], 84, 52, angle=deg)
        for lf in self.leaves:
            w, h = 114 * lf["sc"], 122 * lf["sc"]
            self.gfx.draw_tex(self.gfx.tex["shadow"], lf["x"] + 7, lf["y"] + 10, w * 0.9, h * 0.9, alpha=95)
            self.gfx.draw_tex(self.gfx.tex[lf["tex"]], lf["x"], lf["y"], w, h, angle=lf["ang"])
        self.draw_fx()


# ==============================================================================
# 13. DOG: GIANT IRIDESCENT BUBBLE POP (NEW!)
# ==============================================================================

class DogBubbleYardScene(BaseScene):
    id = "pet_dog_bubbles"
    name = "Dog: Bubble Pop"
    category = "pets"
    accent = (56, 189, 248)
    uses_score = False
    description = "Oversized blue & golden soap bubbles bobbing across a canine-vision backyard — pop them with a nose boop!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("pet_dog_yard")
        self.bubbles = []
        for _ in range(9):
            self._spawn_bubble(random_y=True)

    def _spawn_bubble(self, random_y=False):
        r = random.uniform(44.0, 74.0)
        self.bubbles.append({
            "x": random.uniform(110, SCREEN_W - 110),
            "y": random.uniform(110, SCREEN_H - 90) if random_y else SCREEN_H + r + 15,
            "vy": -random.uniform(42.0, 92.0),
            "r": r,
            "ph": random.uniform(0, math.tau),
            "col": (255, 242, 95) if random.random() < 0.5 else (95, 215, 255),
        })

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        alive = []
        for bb in self.bubbles:
            bb["ph"] += dt * 2.4
            bb["x"] += math.sin(bb["ph"]) * 44.0 * dt
            bb["y"] += bb["vy"] * dt
            if bb["y"] < -bb["r"] - 20:
                continue
            popped = False
            for b in blobs[:6]:
                if (bb["x"] - b.x) ** 2 + (bb["y"] - b.y) ** 2 <= (bb["r"] + b.r * 0.72) ** 2:
                    popped = True
                    self.sound.play("plop")
                    self.emit_burst(bb["x"], bb["y"], bb["col"], 22, 340.0, 24.0, 90.0)
                    break
            if not popped:
                alive.append(bb)
        self.bubbles = alive
        while len(self.bubbles) < 9:
            self._spawn_bubble(random_y=False)

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        tex = self.gfx.tex["bubble"]
        glow = self.gfx.tex["glow_white"]
        for bb in self.bubbles:
            wobble = 1.0 + math.sin(bb["ph"] * 2.1) * 0.05
            w = bb["r"] * 2.0 * wobble
            h = bb["r"] * 2.0 / wobble
            self.gfx.draw_tex(glow, bb["x"], bb["y"], w * 1.25, h * 1.25, alpha=45, color=bb["col"])
            self.gfx.draw_tex(tex, bb["x"], bb["y"], w, h, alpha=235)
        self.draw_fx()


# ==============================================================================
# 14. DOG: INTERACTIVE DIGGING HOLE & BURIED TREASURE YARD! (NEW!)
# ==============================================================================

class DogDigHoleScene(BaseScene):
    id = "pet_dog_dig"
    name = "Dog: Digging Hole"
    category = "pets"
    accent = (250, 204, 21)
    uses_score = False
    description = "Scratch and paw at the backyard soil to dig real 3D holes and unearth squeaky hidden bones & toys!"

    DW, DH = 160, 90

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("pet_dog_yard")
        self.depth = np.zeros((self.DH, self.DW), dtype=np.float32)
        self.rgba = np.zeros((self.DH, self.DW, 4), dtype=np.uint8)
        self.hole_tex = None
        self.dirty = True
        self.dig_cd = 0.0
        self.rebury_t = 0.0
        self.treasures = []
        self.bone_tex = self._build_bone_tex()
        self._bury_treasures()

    def _build_bone_tex(self):
        s = pygame.Surface((120, 64), pygame.SRCALPHA)
        col = (255, 240, 82)
        rim = (195, 165, 25)
        for x, y in ((24, 22), (24, 42), (96, 22), (96, 42)):
            pygame.draw.circle(s, rim, (x, y), 17)
            pygame.draw.circle(s, col, (x, y), 14)
        pygame.draw.rect(s, rim, (24, 20, 72, 24), border_radius=8)
        pygame.draw.rect(s, col, (26, 23, 68, 18), border_radius=6)
        return self.gfx.make_tex(s)

    def _bury_treasures(self):
        self.depth.fill(0.0)
        self.dirty = True
        self.treasures = []
        kinds = ["bone", "tennis", "bone", "squirrel", "bone"]
        for k in kinds:
            self.treasures.append({
                "x": random.uniform(200, SCREEN_W - 200),
                "y": random.uniform(365, SCREEN_H - 95),
                "kind": k,
                "found": False,
                "vx": 0.0, "vy": 0.0, "ang": random.uniform(-25, 25),
            })

    def clear_canvas(self):
        super().clear_canvas()
        self._bury_treasures()

    def reset(self):
        super().reset()
        self._bury_treasures()

    def _rebuild_hole_tex(self):
        # Render realistic layered dug soil pit (dark rim, raised dirt bank, deep pit center)
        d = self.depth
        # Raised displaced dirt mound right outside the pit rim
        gx = np.zeros_like(d)
        gy = np.zeros_like(d)
        gx[:, 1:-1] = d[:, 2:] - d[:, :-2]
        gy[1:-1, :] = d[2:, :] - d[:-2, :]
        slope = np.clip(1.0 + (-gx * 0.6 - gy * 0.8) * 1.4, 0.45, 1.35)

        visible = d > 0.05
        # Deep rich soil tones getting darker as the dog digs deeper!
        deep = np.clip(d, 0.0, 1.0)
        self.rgba.fill(0)
        self.rgba[:, :, 0] = np.where(visible, np.clip((118 - 72 * deep) * slope, 22, 165), 0).astype(np.uint8)
        self.rgba[:, :, 1] = np.where(visible, np.clip((84 - 52 * deep) * slope, 16, 125), 0).astype(np.uint8)
        self.rgba[:, :, 2] = np.where(visible, np.clip((48 - 32 * deep) * slope, 10, 82), 0).astype(np.uint8)
        self.rgba[:, :, 3] = np.where(visible, np.clip(deep * 340.0, 0, 245), 0).astype(np.uint8)

        surf = pygame.image.frombuffer(self.rgba.tobytes(), (self.DW, self.DH), "RGBA")
        if self.hole_tex is None:
            self.hole_tex = Texture.from_surface(self.gfx.ren, surf)
            self.hole_tex.blend_mode = 1
        else:
            self.hole_tex.update(surf)
        self.dirty = False

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.dig_cd = max(0.0, self.dig_cd - dt)

        for b in blobs[:5]:
            # Dig anywhere on the golden backyard meadow (below the fence horizon y > 290)
            if b.y > 280:
                cx = int(b.x * self.DW / SCREEN_W)
                cy = int(b.y * self.DH / SCREEN_H)
                rad = max(6, min(14, int(b.r * self.DW / SCREEN_W * 0.45)))
                y0, y1 = max(int(self.DH * 0.38), cy - rad), min(self.DH - 1, cy + rad + 1)
                x0, x1 = max(1, cx - rad), min(self.DW - 1, cx + rad + 1)
                if y1 > y0 and x1 > x0:
                    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
                    dist = np.hypot(xx - cx, yy - cy)
                    scoop = np.clip(1.0 - dist / max(1.0, rad), 0.0, 1.0)
                    self.depth[y0:y1, x0:x1] = np.minimum(1.0, self.depth[y0:y1, x0:x1] + scoop * dt * 2.2)
                    self.dirty = True
                # Kick flying dirt clods + golden dust behind the paw!
                if self.dig_cd <= 0:
                    self.dig_cd = 0.14
                    self.sound.play("dig")
                    self.emit_burst(b.x, b.y, (132, 92, 48), 8, 280.0, 16.0, 420.0)
                    self.emit_burst(b.x, b.y, (238, 210, 75), 4, 240.0, 12.0, 340.0)

        # Check if any buried dog toy has been dug up!
        for tr in self.treasures:
            if not tr["found"]:
                gx = max(0, min(self.DW - 1, int(tr["x"] * self.DW / SCREEN_W)))
                gy = max(0, min(self.DH - 1, int(tr["y"] * self.DH / SCREEN_H)))
                if self.depth[gy, gx] >= 0.48:
                    tr["found"] = True
                    tr["vx"] = random.uniform(-140, 140)
                    tr["vy"] = -380.0
                    self.sound.play("boing")
                    self.sound.play("squeak")
                    self.emit_burst(tr["x"], tr["y"], (255, 238, 65), 24, 380.0, 26.0, 180.0, "star")
                    if all(t["found"] for t in self.treasures):
                        self.rebury_t = 4.5
                        self.sound.play("goal")
            else:
                tr["vy"] += 720.0 * dt
                tr["x"] = max(70, min(SCREEN_W - 70, tr["x"] + tr["vx"] * dt))
                tr["y"] += tr["vy"] * dt
                if tr["y"] > SCREEN_H - 85:
                    tr["y"] = SCREEN_H - 85
                    tr["vy"] = -abs(tr["vy"]) * 0.55
                    tr["vx"] *= 0.8
                for b in blobs[:5]:
                    if (tr["x"] - b.x) ** 2 + (tr["y"] - b.y) ** 2 <= (56 + b.r * 0.7) ** 2 and abs(tr["vy"]) < 140:
                        tr["vy"] = -410.0
                        tr["vx"] = random.uniform(-240, 240)
                        self.sound.play("squeak")

        if self.rebury_t > 0:
            self.rebury_t -= dt
            if self.rebury_t <= 0:
                self._bury_treasures()

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        if self.dirty or self.hole_tex is None:
            self._rebuild_hole_tex()
        self.hole_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))

        # Subtle glowing hint sparkle over buried toys so dogs are tempted to dig there!
        glow = self.gfx.tex["glow_white"]
        for tr in self.treasures:
            if not tr["found"]:
                p = 0.55 + 0.45 * math.sin(now * 3.5 + tr["x"] * 0.02)
                self.gfx.draw_tex(glow, tr["x"], tr["y"], 48 * p, 48 * p, alpha=int(75 * p), color=(255, 242, 90))
            else:
                if tr["kind"] == "bone":
                    self.gfx.draw_tex(self.bone_tex, tr["x"], tr["y"], 114, 60, angle=tr["ang"])
                elif tr["kind"] == "tennis":
                    self.gfx.draw_tex(self.gfx.tex["tennis_ball"], tr["x"], tr["y"], 78, 78, angle=tr["ang"])
                else:
                    self.gfx.draw_tex(self.gfx.tex["dog_squirrel"], tr["x"], tr["y"], 118, 78)
        self.draw_fx()
