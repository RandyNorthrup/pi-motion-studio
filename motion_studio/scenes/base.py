"""Base Scene class, shared GPU particle emitter, fading decals, and floating popups."""

import math
import random
from dataclasses import dataclass

from ..vision import SCREEN_W, SCREEN_H


@dataclass
class Spark:
    x: float
    y: float
    vx: float
    vy: float
    color: tuple
    size: float
    life: float
    max_life: float
    gravity: float = 0.0
    tex_key: str = "spark"
    angle: float = 0.0
    v_ang: float = 0.0


@dataclass
class Decal:
    x: float
    y: float
    size: float
    color: tuple
    angle: float
    life: float
    max_life: float
    tex_key: str = "splat"


@dataclass
class Popup:
    x: float
    y: float
    text: str
    color: tuple
    life: float
    max_life: float = 0.9


class BaseScene:
    id = "base"
    name = "Base"
    category = "arcade"  # sports | arcade | pets | zen
    accent = (34, 211, 238)
    uses_score = True
    description = ""

    def __init__(self, gfx, sound):
        self.gfx = gfx
        self.sound = sound
        self.sparks = []
        self.decals = []
        self.popups = []
        self.score = 0
        self.combo = 0
        self.best = 0
        self.last_score_ts = 0.0

    def reset(self):
        self.sparks.clear()
        self.decals.clear()
        self.popups.clear()
        self.score = 0
        self.combo = 0

    def clear_canvas(self):
        self.decals.clear()

    def add_score(self, pts: int, now: float, popup_pos=None, popup_color=None, label=None):
        if pts > 0:
            if now - self.last_score_ts < 2.2:
                self.combo += 1
            else:
                self.combo = 1
            self.last_score_ts = now
            mult = min(5, 1 + self.combo // 3)
            total = pts * mult
            self.score += total
            if self.score > self.best:
                self.best = self.score
            txt = label or f"+{total}"
        else:
            self.combo = 0
            self.score = max(0, self.score + pts)
            txt = label or str(pts)
        if popup_pos is not None:
            self.popups.append(Popup(popup_pos[0], popup_pos[1], txt, popup_color or self.accent, 0.9))

    def add_popup(self, x: float, y: float, text: str, color=None, life: float = 0.85):
        self.popups.append(Popup(x, y, text, color or self.accent, life, life))

    def emit_burst(self, x, y, color, count=14, speed=320.0, size=24.0, gravity=180.0, tex_key="spark"):
        for _ in range(count):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(speed * 0.28, speed)
            life = random.uniform(0.32, 0.72)
            self.sparks.append(Spark(
                x, y, math.cos(ang) * spd, math.sin(ang) * spd,
                color, random.uniform(size * 0.65, size * 1.25), life, life,
                gravity=gravity, tex_key=tex_key,
                angle=random.uniform(0, 360), v_ang=random.uniform(-320, 320),
            ))

    def add_decal(self, x, y, color, size=92.0, life=9.0, tex_key="splat"):
        self.decals.append(Decal(x, y, size, color, random.uniform(0, 360), life, life, tex_key))
        if len(self.decals) > 28:
            self.decals.pop(0)

    def update_fx(self, dt: float, now: float):
        if self.combo > 0 and now - self.last_score_ts > 2.4:
            self.combo = 0

        next_s = []
        for p in self.sparks:
            p.life -= dt
            if p.life <= 0:
                continue
            p.vy += p.gravity * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vx *= 0.96
            p.angle += p.v_ang * dt
            next_s.append(p)
        self.sparks = next_s[-180:]

        next_d = []
        for d in self.decals:
            d.life -= dt
            if d.life > 0:
                next_d.append(d)
        self.decals = next_d

        next_pop = []
        for pop in self.popups:
            pop.life -= dt
            if pop.life > 0:
                pop.y -= 58.0 * dt
                next_pop.append(pop)
        self.popups = next_pop

    def draw_decals(self):
        for d in self.decals:
            alpha = int(min(1.0, d.life / 2.0) * 185)
            self.gfx.draw_tex(self.gfx.tex[d.tex_key], d.x, d.y, d.size, d.size,
                              angle=d.angle, alpha=alpha, color=d.color)

    def draw_fx(self):
        for p in self.sparks:
            frac = p.life / p.max_life
            sz = max(4, p.size * (0.35 + 0.65 * frac))
            self.gfx.draw_tex(self.gfx.tex[p.tex_key], p.x, p.y, sz, sz,
                              angle=p.angle, alpha=int(frac * 255), color=p.color)
        for pop in self.popups:
            self.gfx.draw_text(pop.text, pop.x, pop.y, "md", pop.color, "center")

    def draw_bg_with_mirror(self, bg_tex, mirror_rgb, view_mode, mirror_alpha, tint=(255, 255, 255)):
        bg_tex.alpha = 255
        bg_tex.color = (255, 255, 255)
        bg_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))
        if view_mode == "mirror" and mirror_rgb is not None:
            self.gfx.draw_eyetoy_mirror(mirror_rgb, mirror_alpha, tint)

    def draw_hearts(self, x: float, y: float, lives: int, max_lives: int = 3, col=(244, 63, 94)):
        """Draw crisp glowing arcade life pips / hearts."""
        glow = self.gfx.tex["glow_white"]
        for i in range(max_lives):
            cx = x + i * 34
            alive = i < lives
            c = col if alive else (55, 65, 85)
            if alive:
                self.gfx.draw_tex(glow, cx, y, 36, 36, alpha=125, color=c)
            self.gfx.draw_rect(cx - 10, y - 10, 20, 20, (*c, 245 if alive else 130))
            self.gfx.draw_rect_outline(cx - 10, y - 10, 20, 20, (255, 255, 255, 220 if alive else 80))

    def draw_timer_bar(self, x: float, y: float, w: float, frac: float, color=(34, 211, 238), label: str = ""):
        """Draw a sleek arcade countdown / progress bar."""
        f = max(0.0, min(1.0, frac))
        self.gfx.draw_rect(x, y, w, 16, (10, 16, 30, 225))
        self.gfx.draw_rect(x, y, int(w * f), 16, (*color, 255))
        self.gfx.draw_rect(x, y, int(w * f), 5, (255, 255, 255, 110))
        self.gfx.draw_rect_outline(x, y, w, 16, (210, 225, 245, 210))
        if label:
            self.gfx.draw_text(label, x + w * 0.5, y - 22, "sm", (245, 250, 255), "center")

    def draw_match_card(
        self,
        title: str,
        subtitle: str,
        stats: list[tuple[str, str]],
        accent=(52, 211, 153),
        countdown: float | None = None,
        rank: str | None = None,
    ):
        """Draw a polished full-game Victory / Game Over / Championship summary modal."""
        cw = 680
        ch = 240 + len(stats) * 34
        cx = SCREEN_W * 0.5 - cw * 0.5
        cy = SCREEN_H * 0.5 - ch * 0.5 + 14
        # Dim backdrop softly
        self.gfx.draw_rect(0, 54, SCREEN_W, SCREEN_H - 54, (4, 8, 18, 145))
        self.gfx.draw_rect(cx, cy, cw, ch, (10, 16, 32, 242))
        self.gfx.draw_rect(cx, cy, cw, 5, (*accent, 255))
        self.gfx.draw_rect_outline(cx, cy, cw, ch, (*accent, 235))

        self.gfx.draw_text(title, SCREEN_W * 0.5, cy + 20, "xl", accent, "center")
        self.gfx.draw_text(subtitle, SCREEN_W * 0.5, cy + 78, "md", (235, 244, 255), "center")

        if rank:
            rx, ry = cx + cw - 82, cy + 72
            rcol = (255, 224, 55) if rank == "S" else ((52, 211, 153) if rank == "A" else (56, 189, 248))
            self.gfx.draw_tex(self.gfx.tex["glow_white"], rx, ry, 108, 108, alpha=145, color=rcol)
            self.gfx.draw_rect(rx - 34, ry - 34, 68, 68, (16, 24, 44, 245))
            self.gfx.draw_rect_outline(rx - 34, ry - 34, 68, 68, (*rcol, 255))
            self.gfx.draw_text(rank, rx, ry - 27, "xl", rcol, "center")

        sy = cy + 124
        for k, v in stats:
            self.gfx.draw_rect(cx + 42, sy - 4, cw - 84, 28, (22, 34, 58, 190))
            self.gfx.draw_text(k, cx + 58, sy, "sm", (170, 195, 220), "left", shadow=False)
            self.gfx.draw_text(v, cx + cw - 58, sy, "sm", (255, 255, 255), "right", shadow=False)
            sy += 34

        if countdown is not None:
            foot = f"NEW MATCH IN {max(1, int(math.ceil(countdown)))}s  •  WAVE TO REPLAY NOW!"
            self.gfx.draw_text(foot, SCREEN_W * 0.5, cy + ch - 36, "sm", (255, 228, 95), "center")

    def update(self, dt: float, now: float, blobs, flow, state):
        pass

    def draw(self, now: float, blobs, mirror_rgb, state):
        pass
