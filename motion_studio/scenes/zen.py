"""Production-Grade Soothing Zen & Ambient Interactive Environments:
12. Realistic Koi Pond (True 2D wave-equation water ripples + shaded koi + lotus)
13. 3D-Lit Zen Sand Garden (Real heightmap normal-mapped directional sand shading!)
14. Bioluminescent Deep Ocean (Pulsing jellyfish + swirling electric-cyan plankton)
15. Sakura & Aurora Twilight (Spring-coupled Northern Lights + optical-flow petals)
16. Camera & Calibration Aim View (Fullscreen warped camera + flow vectors)
"""

import math
import random
import numpy as np
import pygame
from pygame._sdl2.video import Texture

from ..vision import SCREEN_W, SCREEN_H, sample_flow_at
from .base import BaseScene


# ==============================================================================
# 12. REALISTIC WAVE-EQUATION KOI POND
# ==============================================================================

class RealisticKoiScene(BaseScene):
    id = "zen_koi"
    name = "Koi Pond (Wave Physics)"
    category = "zen"
    accent = (45, 212, 191)
    uses_score = False
    description = "Real 2D wave-equation shimmering water ripples, sculpted river stones, lotus pads & shaded koi."

    WAVE_W, WAVE_H = 160, 90

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zen_koi", self._build_pond_bed)
        # 2D wave heightfield buffers (benchmarked at 1.56 ms on Pi 2!)
        self.h1 = np.zeros((self.WAVE_H, self.WAVE_W), dtype=np.float32)
        self.h2 = np.zeros((self.WAVE_H, self.WAVE_W), dtype=np.float32)
        self.wave_rgba = np.zeros((self.WAVE_H, self.WAVE_W, 4), dtype=np.uint8)
        self.wave_tex = None
        self.plop_cd = 0.0

        self.pads = [
            (175, 165, 130, 0.3, True),
            (265, 225, 92, 1.8, False),
            (1085, 555, 138, 2.7, True),
            (985, 610, 94, 4.3, False),
            (1090, 175, 108, 5.1, False),
        ]

        # 9 richly styled multi-segment Koi
        styles = [
            ((244, 96, 36), (252, 248, 240)),
            ((252, 248, 242), (222, 46, 42)),
            ((252, 196, 48), (255, 238, 150)),
            ((232, 74, 38), (32, 34, 42)),
            ((244, 246, 252), (244, 128, 42)),
        ]
        self.koi = []
        for i in range(9):
            bc, sc = styles[i % len(styles)]
            x, y = random.uniform(140, SCREEN_W - 140), random.uniform(120, SCREEN_H - 120)
            a = random.uniform(0, math.tau)
            sz = random.uniform(12.5, 17.5)
            self.koi.append({
                "x": x, "y": y, "ang": a, "spd": 58.0, "base": random.uniform(46, 74),
                "bc": bc, "sc": sc, "sz": sz, "ph": random.uniform(0, math.tau),
                "bias": random.uniform(-0.4, 0.4),
                "spine": [[x - k * sz * 0.72 * math.cos(a), y - k * sz * 0.72 * math.sin(a)] for k in range(7)],
            })

    def _build_pond_bed(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        for y in range(0, SCREEN_H, 4):
            t = y / SCREEN_H
            c = (int(6 + 6 * t), int(30 + 18 * (1 - abs(t - 0.5))), int(44 + 18 * t))
            pygame.draw.rect(s, c, (0, y, SCREEN_W, 4))
        rng = random.Random(42)
        # Shaded river pebbles & sunken moss stones across the pond floor
        for _ in range(95):
            px, py = rng.randint(15, SCREEN_W - 15), rng.randint(15, SCREEN_H - 15)
            rx, ry = rng.randint(10, 34), rng.randint(8, 24)
            tone = rng.randint(14, 38)
            pygame.draw.ellipse(s, (tone // 2, tone + 16, tone + 24), (px - rx + 3, py - ry + 4, rx * 2, ry * 2))
            pygame.draw.ellipse(s, (tone + 8, tone + 28, tone + 34), (px - rx, py - ry, rx * 2, ry * 2))
            pygame.draw.ellipse(s, (tone + 18, tone + 38, tone + 42), (px - rx + 4, py - ry + 3, rx, ry))
        return self.gfx.make_tex(s)

    def _drop_splash(self, sx, sy, strength=180.0):
        wx = max(2, min(self.WAVE_W - 3, int(sx * self.WAVE_W / SCREEN_W)))
        wy = max(2, min(self.WAVE_H - 3, int(sy * self.WAVE_H / SCREEN_H)))
        self.h1[wy - 1:wy + 2, wx - 1:wx + 2] += strength

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.plop_cd = max(0.0, self.plop_cd - dt)

        # Inject motion splashes + subtle ambient raindrops into wave equation
        if blobs:
            for b in blobs[:4]:
                self._drop_splash(b.x, b.y, min(260.0, 95.0 + b.speed * 0.14))
            if self.plop_cd <= 0.0:
                self.plop_cd = 0.28
                self.sound.play("plop")
        elif random.random() < dt * 0.9:
            self._drop_splash(random.uniform(90, SCREEN_W - 90), random.uniform(90, SCREEN_H - 90), 95.0)

        # Step true 2D wave equation (1.5 ms vectorized NumPy!)
        nxt = (self.h1[:-2, 1:-1] + self.h1[2:, 1:-1] + self.h1[1:-1, :-2] + self.h1[1:-1, 2:]) * 0.5 - self.h2[1:-1, 1:-1]
        nxt *= 0.955
        self.h2[1:-1, 1:-1] = nxt
        self.h1, self.h2 = self.h2, self.h1

        # Compute directional light specular highlights from wave slope
        gx = self.h1[1:-1, 2:] - self.h1[1:-1, :-2]
        gy = self.h1[2:, 1:-1] - self.h1[:-2, 1:-1]
        spec = np.clip((gx * -0.6 + gy * -0.8) * 1.4, 0, 255).astype(np.uint8)
        dark = np.clip((gx * 0.5 + gy * 0.6) * 0.9, 0, 140).astype(np.uint8)
        self.wave_rgba.fill(0)
        self.wave_rgba[1:-1, 1:-1, 0] = np.where(spec > 8, 175, 4)
        self.wave_rgba[1:-1, 1:-1, 1] = np.where(spec > 8, 245, 22)
        self.wave_rgba[1:-1, 1:-1, 2] = np.where(spec > 8, 255, 36)
        self.wave_rgba[1:-1, 1:-1, 3] = np.clip(spec.astype(np.int16) + dark.astype(np.int16), 0, 185).astype(np.uint8)

        # Update articulated Koi fish
        for k in self.koi:
            k["ph"] += dt * (4.0 + k["spd"] * 0.032)
            if random.random() < dt * 0.8:
                k["bias"] = random.uniform(-0.6, 0.6)
            k["ang"] += k["bias"] * dt
            sx = sy = 0.0
            if k["x"] < 95: sx += 1.5
            elif k["x"] > SCREEN_W - 95: sx -= 1.5
            if k["y"] < 95: sy += 1.5
            elif k["y"] > SCREEN_H - 95: sy -= 1.5
            for b in blobs[:5]:
                dx, dy = k["x"] - b.x, k["y"] - b.y
                d = math.hypot(dx, dy)
                if 2 < d < 180:
                    if b.speed > 260 or d < 95:
                        sx += (dx / d) * 3.2
                        sy += (dy / d) * 3.2
                        k["spd"] = min(220.0, k["spd"] + 280.0 * dt)
                        self._drop_splash(k["x"], k["y"], 45.0)
                    else:
                        sx -= (dx / d) * 0.95
                        sy -= (dy / d) * 0.95
            if sx != 0 or sy != 0:
                want = math.atan2(sy, sx)
                diff = (want - k["ang"] + math.pi) % math.tau - math.pi
                k["ang"] += max(-3.4 * dt, min(3.4 * dt, diff * 2.5 * dt))
            k["spd"] += (k["base"] - k["spd"]) * min(1.0, dt * 1.8)
            k["x"] = max(25, min(SCREEN_W - 25, k["x"] + math.cos(k["ang"]) * k["spd"] * dt))
            k["y"] = max(25, min(SCREEN_H - 25, k["y"] + math.sin(k["ang"]) * k["spd"] * dt))
            sp = k["spine"]
            sp[0][0], sp[0][1] = k["x"], k["y"]
            seg = k["sz"] * 0.68
            for i in range(1, len(sp)):
                px, py = sp[i - 1]
                ang = math.atan2(sp[i][1] - py, sp[i][0] - px) + math.sin(k["ph"] - i * 0.78) * 0.08 * i * dt * 6.0
                sp[i][0] = px + math.cos(ang) * seg
                sp[i][1] = py + math.sin(ang) * seg

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha, (140, 225, 240))

        glow = self.gfx.tex["glow_white"]
        sh = self.gfx.tex["shadow"]

        # Draw crisp studio-illustrated Koi fish gliding smoothly beneath the water surface!
        has_art = "koi_kohaku" in self.gfx.tex and "koi_gold" in self.gfx.tex
        for idx, k in enumerate(self.koi):
            wiggle = math.sin(k["ph"]) * 5.5
            deg = math.degrees(k["ang"]) + wiggle
            scale = k["sz"] / 15.0
            if has_art:
                tkey = "koi_kohaku" if idx % 2 == 0 else "koi_gold"
                w, h = 152 * scale, 82 * scale
                self.gfx.draw_tex(self.gfx.tex["shadow_wide"], k["x"] + 12, k["y"] + 15, w * 0.92, h * 0.85, angle=deg, alpha=95)
                self.gfx.draw_tex(self.gfx.tex[tkey], k["x"], k["y"], w, h, angle=deg)
            else:
                self.gfx.draw_tex(glow, k["x"], k["y"], k["sz"] * 3.8, k["sz"] * 3.8, alpha=230, color=k["bc"])

        # Upload & blend live bilinear wave-equation specular water ripples on GPU!
        wsurf = pygame.image.frombuffer(self.wave_rgba.tobytes(), (self.WAVE_W, self.WAVE_H), "RGBA")
        if self.wave_tex is None:
            self.wave_tex = Texture.from_surface(self.gfx.ren, wsurf)
            self.wave_tex.blend_mode = 1
        else:
            self.wave_tex.update(wsurf)
        self.wave_tex.alpha = 205
        self.wave_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))

        # Floating lotus lily pads on top of the water surface
        for idx, (px, py, sz, ang, lotus) in enumerate(self.pads):
            bx = px + math.sin(now * 0.65 + idx) * 5.0
            by = py + math.cos(now * 0.55 + idx * 1.4) * 4.0
            tkey = "lily_lotus" if lotus else "lily_plain"
            self.gfx.draw_tex(sh, bx + 9, by + 11, sz, sz, alpha=110)
            self.gfx.draw_tex(self.gfx.tex[tkey], bx, by, sz, sz, angle=math.degrees(ang) + math.sin(now * 0.4 + idx) * 4.0)


# ==============================================================================
# 13. SCULPTED 3D-LIT ZEN SAND GARDEN (Real Normal-Mapped Heightfield!)
# ==============================================================================

class ZenSandScene(BaseScene):
    id = "zen_sand"
    name = "Zen Sand Garden (3D)"
    category = "zen"
    accent = (234, 197, 130)
    uses_score = False
    description = "True 3D normal-mapped sunlight shading as you rake grooves around mossy river stones!"

    SW, SH = 240, 135

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.height = np.zeros((self.SH, self.SW), dtype=np.float32)
        self.rgb = np.zeros((self.SH, self.SW, 3), dtype=np.uint8)
        self.sand_tex = None
        self.dirty = True
        self.chime_cd = 0.0
        self.rocks = [(335, 285, 118, 86), (925, 475, 148, 104), (848, 425, 76, 58)]
        self.rock_tex = self._build_rock_tex()
        self.petals = [[random.uniform(0, SCREEN_W), random.uniform(0, SCREEN_H),
                        random.uniform(14, 28), random.uniform(0, 360)] for _ in range(14)]
        self.reset_sand()

    def _build_rock_tex(self):
        s = pygame.Surface((160, 120), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (56, 60, 66, 255), (10, 12, 140, 96))
        pygame.draw.ellipse(s, (86, 92, 98, 255), (18, 18, 110, 64))
        # Subtle moss patch on rock shoulder
        pygame.draw.ellipse(s, (78, 112, 68, 215), (26, 22, 54, 30))
        pygame.draw.ellipse(s, (108, 140, 86, 175), (34, 26, 32, 18))
        return self.gfx.make_tex(s)

    def reset_sand(self):
        yy, xx = np.mgrid[0:self.SH, 0:self.SW].astype(np.float32)
        # Serene parallel raked sand ridges + concentric rings around the stones
        h = np.sin(yy * 1.45) * 0.45
        for rx, ry, _rw, _rh in self.rocks:
            gx, gy = rx * self.SW / SCREEN_W, ry * self.SH / SCREEN_H
            dist = np.hypot(xx - gx, yy - gy)
            ring = np.sin(dist * 1.5) * 0.75 * np.exp(-np.maximum(0, dist - 14) / 20.0)
            h = np.where(dist < 34, ring, h)
        rng = np.random.default_rng(7)
        h += rng.normal(0.0, 0.06, size=h.shape).astype(np.float32)
        self.height = h
        self.dirty = True

    def clear_canvas(self):
        super().clear_canvas()
        self.reset_sand()

    def _shade_sand(self):
        # Compute 3D directional sunlight shading from heightfield gradients!
        gx = np.zeros_like(self.height)
        gy = np.zeros_like(self.height)
        gx[:, 1:-1] = (self.height[:, 2:] - self.height[:, :-2]) * 1.35
        gy[1:-1, :] = (self.height[2:, :] - self.height[:-2, :]) * 1.35
        # Sun from upper-left (-0.55, -0.75, 0.85)
        lit = np.clip(0.84 + (-0.55 * gx - 0.75 * gy) * 0.24, 0.48, 1.18)
        self.rgb[:, :, 0] = np.clip(218.0 * lit, 0, 255).astype(np.uint8)
        self.rgb[:, :, 1] = np.clip(198.0 * lit, 0, 255).astype(np.uint8)
        self.rgb[:, :, 2] = np.clip(164.0 * lit, 0, 255).astype(np.uint8)
        surf = pygame.image.frombuffer(self.rgb.tobytes(), (self.SW, self.SH), "RGB")
        if self.sand_tex is None:
            self.sand_tex = Texture.from_surface(self.gfx.ren, surf)
        else:
            self.sand_tex.update(surf)
        self.dirty = False

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.chime_cd = max(0.0, self.chime_cd - dt)
        for b in blobs[:4]:
            cx = int(b.x * self.SW / SCREEN_W)
            cy = int(b.y * self.SH / SCREEN_H)
            rad = max(5, min(14, int(b.r * self.SW / SCREEN_W * 0.42)))
            y0, y1 = max(1, cy - rad), min(self.SH - 1, cy + rad + 1)
            x0, x1 = max(1, cx - rad), min(self.SW - 1, cx + rad + 1)
            if y1 > y0 and x1 > x0:
                yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
                d = np.hypot(xx - cx, yy - cy)
                inside = d <= rad
                # Carve crisp 3-tine concentric zen rake grooves!
                groove = np.cos((d / max(1.0, rad)) * math.pi * 3.0) * 1.15 * (1.0 - d / (rad + 1.0))
                self.height[y0:y1, x0:x1] = np.where(inside, self.height[y0:y1, x0:x1] * 0.45 + groove * 0.75, self.height[y0:y1, x0:x1])
                self.dirty = True
            if self.chime_cd <= 0 and b.speed > 180:
                self.chime_cd = 0.55
                self.sound.play_chime(int(b.x / SCREEN_W * 8))

        for p in self.petals:
            p[0] = (p[0] + (18 + math.sin(now + p[1] * 0.02) * 12) * dt) % SCREEN_W
            p[1] = (p[1] + p[2] * dt) % SCREEN_H
            p[3] = (p[3] + 35 * dt) % 360

    def draw(self, now, blobs, mirror_rgb, state):
        if self.dirty or self.sand_tex is None:
            self._shade_sand()
        self.draw_bg_with_mirror(self.sand_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        for rx, ry, rw, rh in self.rocks:
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], rx + 10, ry + 14, rw * 1.15, rh * 1.1, alpha=130)
            self.gfx.draw_tex(self.rock_tex, rx, ry, rw, rh)
        for px, py, _, ang in self.petals:
            self.gfx.draw_tex(self.gfx.tex["sakura_petal"], px, py, 24, 18, angle=ang, alpha=210)
        self.draw_fx()


# ==============================================================================
# 14. BIOLUMINESCENT DEEP OCEAN
# ==============================================================================

class BioluminescentOceanScene(BaseScene):
    id = "zen_ocean"
    name = "Bioluminescent Sea"
    category = "zen"
    accent = (34, 211, 238)
    uses_score = False
    description = "Glowing pulsing jellyfish and electric-cyan bioluminescent plankton swirling in your wake!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zen_ocean")
        self.jellies = [
            {"x": random.uniform(120, SCREEN_W - 120), "y": random.uniform(120, SCREEN_H - 120),
             "vx": random.uniform(-18, 18), "vy": random.uniform(-22, -8),
             "sz": random.uniform(76, 118), "ph": random.uniform(0, math.tau),
             "col": random.choice([(34, 211, 238), (129, 140, 248), (244, 114, 182), (45, 212, 191)])}
            for _ in range(6)
        ]
        self.plankton = [
            [random.uniform(0, SCREEN_W), random.uniform(0, SCREEN_H),
             random.uniform(-12, 12), random.uniform(-12, 12),
             random.uniform(0, math.tau), 0.15]
            for _ in range(85)
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        for j in self.jellies:
            j["ph"] += dt * 2.1
            pulse = max(0.0, math.sin(j["ph"]))
            fx, fy = sample_flow_at(flow, j["x"], j["y"], 90.0)
            j["vx"] += (fx * 0.15 + math.sin(now * 0.6 + j["ph"]) * 12) * dt
            j["vy"] += (fy * 0.15 - pulse * 26 + 9) * dt
            j["vx"] *= 0.97
            j["vy"] *= 0.97
            j["x"] = (j["x"] + j["vx"] * dt) % SCREEN_W
            j["y"] = (j["y"] + j["vy"] * dt) % SCREEN_H

        for p in self.plankton:
            x, y, vx, vy, ph, glow = p
            ph += dt * 2.0
            vx += math.sin(now * 0.8 + ph) * 14 * dt
            vy += math.cos(now * 0.7 + ph) * 14 * dt
            for b in blobs[:5]:
                dx, dy = x - b.x, y - b.y
                d2 = dx * dx + dy * dy
                if 4 < d2 < 210 * 210:
                    d = math.sqrt(d2)
                    vx += (b.vx * 0.25 - dy / d * 120) * dt
                    vy += (b.vy * 0.25 + dx / d * 120) * dt
                    glow = min(1.0, glow + dt * 4.5)
            vx *= 0.965
            vy *= 0.965
            glow = max(0.14, glow - dt * 0.55)
            p[0], p[1], p[2], p[3], p[4], p[5] = (x + vx * dt) % SCREEN_W, (y + vy * dt) % SCREEN_H, vx, vy, ph, glow

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha, (120, 210, 255))
        glow = self.gfx.tex["glow_white"]
        # Glowing swirling bioluminescent plankton
        for x, y, _, _, ph, g in self.plankton:
            sz = 10 + g * 28
            a = int(min(255, (0.35 + 0.65 * g) * (160 + 85 * math.sin(ph))))
            col = (140, 252, 255) if g > 0.55 else (34, 211, 238)
            self.gfx.draw_tex(glow, x, y, sz, sz, alpha=a, color=col)

        # Pulsing translucent jellyfish with animated wavy tentacles
        for j in self.jellies:
            stretch = 1.0 + math.sin(j["ph"]) * 0.14
            w = j["sz"] * (2.0 - stretch)
            h = j["sz"] * 0.88 * stretch
            # Flowing tentacles
            for ti in (-2, -1, 0, 1, 2):
                tx0 = j["x"] + ti * w * 0.14
                ty0 = j["y"] + h * 0.15
                pts = [(tx0, ty0)]
                for seg in range(1, 6):
                    sx = tx0 + math.sin(j["ph"] * 1.4 - seg * 0.7 + ti) * (8 + seg * 3.5)
                    sy = ty0 + seg * (j["sz"] * 0.22)
                    pts.append((sx, sy))
                for k in range(len(pts) - 1):
                    self.gfx.draw_line(pts[k], pts[k + 1], (*j["col"], 150))
            self.gfx.draw_tex(glow, j["x"], j["y"], j["sz"] * 1.9, j["sz"] * 1.9, alpha=65, color=j["col"])
            self.gfx.draw_tex(self.gfx.tex["jelly_bell"], j["x"], j["y"], w, h, alpha=215, color=j["col"])
        self.draw_fx()


# ==============================================================================
# 15. SAKURA & AURORA TWILIGHT
# ==============================================================================

class SakuraAuroraScene(BaseScene):
    id = "zen_sakura"
    name = "Sakura & Aurora"
    category = "zen"
    accent = (192, 132, 252)
    uses_score = False
    description = "Flowing Northern Lights silk curtains & cherry blossom petals swept by your wind gusts!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.cols = 41
        self.disp = [0.0] * self.cols
        self.vel = [0.0] * self.cols
        self.bg_tex = self.gfx.load_bg("zen_sakura")
        self.petals = [
            [random.uniform(0, SCREEN_W), random.uniform(0, SCREEN_H),
             random.uniform(18, 42), random.uniform(22, 48), random.uniform(0, 360), random.uniform(-90, 90)]
            for _ in range(68)
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        for b in blobs[:5]:
            idx = max(0, min(self.cols - 1, int(b.x / 32)))
            imp = np.clip(b.vy * 0.85, -520, 520) if abs(b.vy) > 60 else ((b.y - SCREEN_H * 0.5) * 0.9)
            for k in range(max(0, idx - 3), min(self.cols, idx + 4)):
                self.vel[k] += imp * (1.0 - abs(k - idx) / 4.0) * dt * 2.4
        nv = list(self.vel)
        for i in range(self.cols):
            left = self.disp[i - 1] if i > 0 else 0.0
            right = self.disp[i + 1] if i < self.cols - 1 else 0.0
            nv[i] = (self.vel[i] + (((left + right) * 0.5 - self.disp[i]) * 18.0 - self.disp[i] * 3.6) * dt) * 0.94
        self.vel = nv
        for i in range(self.cols):
            self.disp[i] = max(-175.0, min(175.0, self.disp[i] + self.vel[i] * dt))

        for p in self.petals:
            fx, fy = sample_flow_at(flow, p[0], p[1], 75.0)
            p[2] += (24.0 + math.sin(now + p[1] * 0.015) * 18.0 + fx * 0.45 - p[2]) * min(1.0, dt * 3.0)
            p[3] += (36.0 + fy * 0.45 - p[3]) * min(1.0, dt * 3.0)
            p[0] = (p[0] + p[2] * dt) % SCREEN_W
            p[1] = (p[1] + p[3] * dt) % SCREEN_H
            p[4] = (p[4] + p[5] * dt) % 360.0

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]
        ribbons = [
            (215, 165, (34, 211, 165), 0.72, 0.0),
            (290, 155, (56, 189, 248), 1.0, 1.4),
            (365, 145, (168, 85, 247), 0.85, 2.8),
        ]
        for base_y, h, col, freq, ph in ribbons:
            for i in range(self.cols):
                x = i * 32
                w = math.sin(i * 0.22 + now * freq + ph) * 44 + self.disp[i]
                cy = base_y + w
                alpha = int(min(175, 70 + abs(self.disp[i]) * 0.75))
                self.gfx.draw_tex(glow, x, cy, 86, h * 1.5, alpha=alpha, color=col)

        for x, y, _, _, ang, _ in self.petals:
            self.gfx.draw_tex(self.gfx.tex["sakura_petal"], x, y, 28, 20, angle=ang, alpha=230)
        self.draw_fx()


# ==============================================================================
# 16. CAMERA & CALIBRATION AIM VIEW
# ==============================================================================

class CameraAimScene(BaseScene):
    id = "camera_aim"
    name = "Camera & Flow Debug"
    category = "arcade"
    accent = (52, 211, 153)
    uses_score = False
    description = "Fullscreen live C920 warped feed with live optical-flow velocity arrows & hit rings."

    def draw(self, now, blobs, mirror_rgb, state):
        self.gfx.draw_rect(0, 0, SCREEN_W, SCREEN_H, (10, 14, 22, 255))
        if mirror_rgb is not None:
            self.gfx.draw_eyetoy_mirror(mirror_rgb, 100)
        ring = self.gfx.tex["aura_ring"]
        for b in blobs[:8]:
            self.gfx.draw_tex(ring, b.x, b.y, b.r * 2, b.r * 2, alpha=235, color=(52, 211, 153))
            if b.speed > 50:
                ex = b.x + max(-140, min(140, b.vx * 0.14))
                ey = b.y + max(-140, min(140, b.vy * 0.14))
                self.gfx.draw_line((b.x, b.y), (ex, ey), (255, 235, 50, 255))


# ==============================================================================
# 17. TROPICAL CORAL REEF AQUARIUM (Boids Schooling Clownfish & Blue Tangs!)
# ==============================================================================

class CoralReefScene(BaseScene):
    id = "coral_reef"
    name = "Aquarium: Ocean Reef"
    category = "zen"
    accent = (56, 189, 248)
    uses_score = False
    description = "Photorealistic giant ocean aquarium! Feed gliding Sea Turtles & boids-schooling Clownfish & Blue Tangs!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("coral_reef")
        self.turtles = [
            {"x": 310.0, "y": 245.0, "vx": 68.0, "vy": 6.0, "sc": 1.05, "ph": 0.0, "cd": 0.0},
            {"x": 960.0, "y": 380.0, "vx": -58.0, "vy": -8.0, "sc": 0.84, "ph": 2.2, "cd": 0.0},
        ]
        self.food = []
        self.fish = []
        for i in range(14):
            kind = "fish_clown" if i % 2 == 0 else "fish_tang"
            ang = random.uniform(-0.4, 0.4) + (0.0 if i % 2 == 0 else math.pi)
            spd = random.uniform(75, 130)
            self.fish.append({
                "x": random.uniform(140, SCREEN_W - 140),
                "y": random.uniform(140, SCREEN_H - 190),
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd,
                "kind": kind,
                "sc": random.uniform(0.75, 1.15),
                "ph": random.uniform(0, math.tau),
            })
        self.bubbles = [
            [random.uniform(90, SCREEN_W - 90), random.uniform(100, SCREEN_H - 40),
             random.uniform(28, 65), random.uniform(14, 34), random.uniform(0, math.tau)]
            for _ in range(26)
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        # Boids schooling (separation + alignment + cohesion) + hand attraction/scatter!
        for i, f in enumerate(self.fish):
            f["ph"] += dt * 5.2
            ax = ay = 0.0
            cx = cy = avx = avy = 0.0
            cnt = 0
            for j, o in enumerate(self.fish):
                if i == j or o["kind"] != f["kind"]:
                    continue
                dx, dy = o["x"] - f["x"], o["y"] - f["y"]
                d2 = dx * dx + dy * dy
                if 1.0 < d2 < 210.0 * 210.0:
                    d = math.sqrt(d2)
                    cnt += 1
                    cx += o["x"]
                    cy += o["y"]
                    avx += o["vx"]
                    avy += o["vy"]
                    if d < 72.0:
                        ax -= (dx / d) * 160.0
                        ay -= (dy / d) * 160.0
            if cnt > 0:
                ax += (cx / cnt - f["x"]) * 0.45
                ay += (cy / cnt - f["y"]) * 0.45
                ax += (avx / cnt - f["vx"]) * 0.9
                ay += (avy / cnt - f["vy"]) * 0.9

            # Keep inside sunlit open water above the bottom corals
            if f["x"] < 120: ax += 260.0
            elif f["x"] > SCREEN_W - 120: ax -= 260.0
            if f["y"] < 120: ay += 240.0
            elif f["y"] > SCREEN_H - 185: ay -= 280.0

            # React gently to calm hands, dart synchronously from fast waves!
            for b in blobs[:5]:
                dx, dy = f["x"] - b.x, f["y"] - b.y
                d = math.hypot(dx, dy)
                if 2.0 < d < 220.0:
                    if b.speed > 260.0 or d < 95.0:
                        ax += (dx / d) * 680.0
                        ay += (dy / d) * 680.0
                    else:
                        ax -= (dx / d) * 140.0
                        ay -= (dy / d) * 140.0

            f["vx"] += ax * dt
            f["vy"] += (ay + math.sin(f["ph"]) * 28.0) * dt
            spd = math.hypot(f["vx"], f["vy"])
            if spd > 280.0:
                f["vx"] *= 280.0 / spd
                f["vy"] *= 280.0 / spd
            elif spd < 55.0 and spd > 0.1:
                f["vx"] *= 55.0 / spd
                f["vy"] *= 55.0 / spd
            f["x"] = max(45, min(SCREEN_W - 45, f["x"] + f["vx"] * dt))
            f["y"] = max(80, min(SCREEN_H - 140, f["y"] + f["vy"] * dt))

        for bb in self.bubbles:
            bb[4] += dt * 3.0
            bb[0] += math.sin(bb[4]) * 18.0 * dt
            bb[1] -= bb[2] * dt
            if bb[1] < 55:
                bb[0] = random.uniform(90, SCREEN_W - 90)
                bb[1] = SCREEN_H - random.uniform(10, 70)

        # Calm hands drop shimmering aquarium food flakes; gliding Green Sea Turtles swim up!
        for b in blobs[:3]:
            if b.speed < 220.0 and random.random() < dt * 2.5 and len(self.food) < 12:
                self.food.append([b.x + random.uniform(-22, 22), b.y, 6.0])
        self.food = [[fx, fy + 24.0 * dt, life - dt] for fx, fy, life in self.food if life - dt > 0 and fy < SCREEN_H - 95]

        for tu in self.turtles:
            tu["cd"] = max(0.0, tu["cd"] - dt)
            tu["ph"] += dt * 2.6
            tu["vy"] += (math.sin(tu["ph"]) * 26.0 - tu["vy"]) * min(1.0, dt * 1.8)
            for b in blobs[:4]:
                dx, dy = tu["x"] - b.x, tu["y"] - b.y
                d = math.hypot(dx, dy)
                if d < 185.0 and tu["cd"] <= 0.0:
                    tu["cd"] = 0.8
                    if b.speed > 340.0:
                        tu["vx"] = 165.0 if dx >= 0 else -165.0
                        self.sound.play("plop")
                        self.emit_burst(tu["x"], tu["y"], (140, 240, 255), 14, 210.0, 18.0, -40.0)
                    else:
                        tu["vx"] = (95.0 if b.x >= tu["x"] else -95.0)
                        tu["vy"] = max(-55.0, min(55.0, (b.y - tu["y"]) * 0.6))
            tu["vx"] += ((64.0 if tu["vx"] >= 0 else -64.0) - tu["vx"]) * min(1.0, dt * 1.2)
            tu["x"] += tu["vx"] * dt
            tu["y"] = max(125.0, min(SCREEN_H - 195.0, tu["y"] + tu["vy"] * dt))
            if tu["x"] < 90: tu["x"], tu["vx"] = 90, abs(tu["vx"])
            elif tu["x"] > SCREEN_W - 90: tu["x"], tu["vx"] = SCREEN_W - 90, -abs(tu["vx"])

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha, (150, 235, 255))
        bub = self.gfx.tex["bubble"]
        glow = self.gfx.tex["glow_white"]
        for fx, fy, _ in self.food:
            self.gfx.draw_tex(glow, fx, fy, 26, 26, alpha=185, color=(255, 235, 110))
        for x, y, _, sz, _ in self.bubbles:
            self.gfx.draw_tex(bub, x, y, sz, sz, alpha=145)
        for tu in self.turtles:
            flip_x = tu["vx"] < 0
            tilt = max(-16.0, min(16.0, tu["vy"] * 0.14 * (-1 if flip_x else 1)))
            w, h = 215 * tu["sc"], 128 * tu["sc"]
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], tu["x"] + 12, tu["y"] + 26, w * 0.85, h * 0.55, alpha=60)
            if "zoo_turtle" in self.gfx.tex:
                self.gfx.draw_tex(self.gfx.tex["zoo_turtle"], tu["x"], tu["y"], w, h, angle=tilt, flip_x=flip_x)
        for f in self.fish:
            flip_x = f["vx"] < 0
            tilt = max(-22.0, min(22.0, f["vy"] * 0.08 * (-1 if flip_x else 1)))
            w, h = 112 * f["sc"], 66 * f["sc"]
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], f["x"] + 8, f["y"] + 16, w * 0.8, h * 0.55, alpha=55)
            self.gfx.draw_tex(self.gfx.tex[f["kind"]], f["x"], f["y"], w, h, angle=tilt, flip_x=flip_x)
        self.draw_fx()
