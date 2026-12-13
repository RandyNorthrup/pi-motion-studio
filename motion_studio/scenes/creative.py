"""Creative Camera Stage, World Teleport, Music & Air-Drawing Experiences!

1. World Stage & Travel Booth (Paris, Rome, Germany, Antarctica, Japan, Mexico, Brazil, Cartoon Pop-Art!)
   - Built for the player-facing EyeToy camera: composites the live player cleanly into living
     interactive animated worlds with 1-tap Empty-Room Background Cutout (Virtual Green-Screen!)
     plus interactive balloons, snow, lanterns, confetti, and comic POW!/ZAP! punch bursts!
2. Neon Air Drawing Studio (air_draw)
   - Paint glowing calligraphic neon light ribbons & rainbow stars in mid-air (works over live
     EyeToy mirror so you can draw halos/wings around yourself, or on Wall/Floor!)
3. Virtual Air Drum Kit (drum_kit)
   - 6-piece stage percussion kit (Kick, Snare, Hi-Hat, High Tom, Low Tom, Crash Cymbal)
     with synthesized drum acoustics and bouncing shockwave pads!
"""

import math
import random
import cv2
import numpy as np
import pygame
from pygame._sdl2.video import Texture

from ..vision import GRID_H, GRID_W, SCREEN_H, SCREEN_W
from .base import BaseScene


# ==============================================================================
# 1. WORLD STAGE TELEPORT & CARTOON STUDIO (EyeToy Virtual Green-Screen!)
# ==============================================================================

WORLD_DESTINATIONS = [
    ("world_paris", "Paris: Eiffel Twilight", "world_paris", (251, 191, 36),
     "Photorealistic Seine balcony facing the twinkling Eiffel Tower — bat glowing golden lanterns!", "lantern", "PARIS, FRANCE"),
    ("world_rome", "Rome: Colosseum Sunset", "world_rome", (245, 158, 11),
     "Photorealistic Roman cobblestone piazza before the Colosseum at sunset with drifting warm embers!", "confetti", "ROME, ITALY"),
    ("world_germany", "Germany: Bavarian Alps", "world_germany", (56, 189, 248),
     "Photorealistic Neuschwanstein Castle & Bavarian alpine peaks with swirling crisp mountain snow!", "snow", "BAVARIA, GERMANY"),
    ("world_antarctica", "Antarctica: Polar Aurora", "world_antarctica", (34, 211, 238),
     "Photorealistic Antarctic icebergs beneath real emerald Aurora Australis & swirling polar snow!", "snow", "ANTARCTICA"),
    ("world_japan", "Japan: Mount Fuji Sakura", "world_japan", (244, 114, 182),
     "Photorealistic sunrise Mount Fuji & Chureito Pagoda — sweep real falling cherry blossom petals!", "sakura", "MT. FUJI, JAPAN"),
    ("world_mexico", "Mexico: San Miguel Plaza", "world_mexico", (251, 146, 60),
     "Photorealistic twilight colonial plaza in Mexico with swirling golden marigolds & festive chimes!", "fiesta", "MEXICO"),
    ("world_brazil", "Brazil: Copacabana Rio", "world_brazil", (52, 211, 153),
     "Photorealistic golden Copacabana Beach & Sugarloaf Mountain with Rio carnival sparkles!", "carnival", "RIO DE JANEIRO, BRAZIL"),
    ("world_cartoon", "Cartoon Pop-Art Hero!", "world_cartoon", (250, 204, 21),
     "Jump inside a live comic book — punch and wave to unleash giant POW!, BAM!, and ZAP! bursts!", "comic", "POP-ART COMIC STUDIO"),
]


class WorldDestinationScene(BaseScene):
    """Interactive Virtual-Background World Teleport & Cartoon Stage scene."""

    category = "world"
    uses_score = False

    def __init__(self, gfx, sound, scene_id, name, bg_key, accent, description, fx_style, stamp_text):
        super().__init__(gfx, sound)
        self.id = scene_id
        self.name = name
        self.accent = accent
        self.description = description
        self.fx_style = fx_style
        self.stamp_text = stamp_text
        self.bg_tex = self.gfx.load_bg(bg_key)

        # Optional virtual green-screen room reference (captured via 'Snap Room' / Clear Canvas!)
        self.room_ref_rgb = None
        self.fg_tex = None
        self.fg_rgba = np.zeros((GRID_H, GRID_W, 4), dtype=np.uint8)
        self.snap_requested = False

        # Ambient interactive world props
        self.props = []
        self._init_props()
        self.comic_cd = 0.0

    def _init_props(self):
        self.props = []
        cnt = 26 if self.fx_style in ("snow", "sakura", "confetti", "fiesta", "carnival") else 14
        colors = {
            "lantern": [(255, 215, 95), (255, 175, 70), (255, 240, 170)],
            "confetti": [(255, 210, 60), (244, 63, 94), (56, 189, 248), (255, 245, 210)],
            "snow": [(235, 248, 255), (185, 238, 255), (255, 255, 255)],
            "sakura": [(255, 186, 214), (255, 224, 238), (255, 160, 195)],
            "fiesta": [(255, 185, 35), (244, 63, 94), (52, 211, 153), (168, 85, 247)],
            "carnival": [(52, 211, 153), (250, 204, 21), (34, 211, 238), (244, 63, 140)],
            "comic": [(255, 230, 50), (34, 211, 238), (244, 63, 94)],
        }.get(self.fx_style, [(255, 230, 120)])
        for _ in range(cnt):
            vy = -random.uniform(22, 55) if self.fx_style == "lantern" else random.uniform(28, 75)
            self.props.append([
                random.uniform(40, SCREEN_W - 40),
                random.uniform(70, SCREEN_H - 40),
                random.uniform(-24, 24),
                vy,
                random.uniform(14, 34),
                random.choice(colors),
                random.uniform(0, 360),
            ])

    def clear_canvas(self):
        # Clear / Re-Rake triggers 1-tap Empty-Room Background Snapshot for crisp Virtual Green-Screen!
        super().clear_canvas()
        self.snap_requested = True

    def reset(self):
        super().reset()
        self.room_ref_rgb = None

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.comic_cd = max(0.0, self.comic_cd - dt)

        # Interactive prop physics (hands bat lanterns, snow, marigolds, confetti!)
        for p in self.props:
            x, y, vx, vy, sz, col, ang = p
            for b in blobs[:5]:
                dx, dy = x - b.x, y - b.y
                d2 = dx * dx + dy * dy
                if 4 < d2 < 165 * 165:
                    d = math.sqrt(d2)
                    vx += (dx / d * 320.0 + b.vx * 0.45) * dt * 3.0
                    vy += (dy / d * 320.0 + b.vy * 0.45) * dt * 3.0
            vx *= math.exp(-1.2 * dt)
            base_vy = -34.0 if self.fx_style == "lantern" else 52.0
            vy += (base_vy - vy) * min(1.0, dt * 1.4)
            x = (x + vx * dt) % SCREEN_W
            y = (y + vy * dt) % SCREEN_H
            ang = (ang + 48.0 * dt) % 360.0
            p[0], p[1], p[2], p[3], p[6] = x, y, vx, vy, ang

        # Comic Pop-Art bursts OR musical sparkles on fast poses/punches!
        if blobs and self.comic_cd <= 0.0:
            lead = blobs[0]
            if lead.speed > 320.0:
                self.comic_cd = 0.34
                if self.fx_style == "comic":
                    word = random.choice(("POW!", "ZAP!", "BAM!", "WHAM!", "BOOM!", "SUPER!"))
                    col = random.choice(((255, 224, 48), (34, 211, 238), (244, 63, 94), (52, 211, 153)))
                    self.sound.play("bonk")
                    self.add_score(0, now, (lead.x, lead.y - 24), col, word)
                    self.emit_burst(lead.x, lead.y, col, 22, 420.0, 28.0, 60.0, "star")
                elif self.fx_style in ("fiesta", "carnival"):
                    self.sound.play_chime(int(lead.x / SCREEN_W * 8))
                    self.emit_burst(lead.x, lead.y, self.accent, 18, 360.0, 24.0, 120.0, "star")

    def draw(self, now, blobs, mirror_rgb, state):
        # 1. Draw the breathtaking Nano Banana World Destination backdrop at full brightness!
        self.bg_tex.alpha = 255
        self.bg_tex.color = (255, 255, 255)
        self.bg_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))

        # 2. Composite the LIVE PLAYER from camera into the destination!
        if mirror_rgb is not None:
            if self.snap_requested:
                self.room_ref_rgb = mirror_rgb.astype(np.int16)
                self.snap_requested = False
                state.set_toast("VIRTUAL GREEN-SCREEN CAPTURED!", (52, 211, 153), 2.2)

            if self.room_ref_rgb is not None and self.room_ref_rgb.shape == mirror_rgb.shape:
                # Virtual Green-Screen silhouette cutout (only person stands in front of Paris/Rome/etc.!)
                diff = np.abs(mirror_rgb.astype(np.int16) - self.room_ref_rgb).max(axis=2).astype(np.uint8)
                _, mask = cv2.threshold(diff, 26, 255, cv2.THRESH_BINARY)
                mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
                mask = cv2.GaussianBlur(mask, (7, 7), 0)
                if self.fx_style == "comic":
                    # Stylized comic posterize tint on player silhouette!
                    poster = (mirror_rgb // 48) * 48 + 24
                    self.fg_rgba[:, :, :3] = np.clip(poster, 0, 255).astype(np.uint8)
                else:
                    self.fg_rgba[:, :, :3] = mirror_rgb
                self.fg_rgba[:, :, 3] = mask
                surf = pygame.image.frombuffer(self.fg_rgba.tobytes(), (GRID_W, GRID_H), "RGBA")
                if self.fg_tex is None:
                    self.fg_tex = Texture.from_surface(self.gfx.ren, surf)
                    self.fg_tex.blend_mode = 1
                else:
                    self.fg_tex.update(surf)
                self.fg_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))
            else:
                # Smooth translucent EyeToy overlay (always visible even before snapping room ref)
                alpha_pct = max(46, state.mirror_alpha)
                self.gfx.draw_eyetoy_mirror(mirror_rgb, alpha_pct)

        # 3. Draw living interactive world effects in the foreground!
        glow = self.gfx.tex["glow_white"]
        for x, y, _, _, sz, col, ang in self.props:
            if self.fx_style == "sakura":
                self.gfx.draw_tex(self.gfx.tex["sakura_petal"], x, y, sz * 1.1, sz * 0.85, angle=ang, alpha=230)
            elif self.fx_style == "lantern":
                self.gfx.draw_tex(glow, x, y, sz * 2.4, sz * 2.8, alpha=145, color=col)
                self.gfx.draw_tex(glow, x, y, sz * 0.9, sz * 1.1, alpha=240, color=(255, 252, 220))
            else:
                self.gfx.draw_tex(glow, x, y, sz, sz, alpha=210, color=col)

        # Clean travel postcard location stamp in lower-left corner
        gs_tag = "GREEN-SCREEN ACTIVE" if self.room_ref_rgb is not None else "EYETOY LIVE"
        self.gfx.draw_rect(22, SCREEN_H - 64, 315, 42, (8, 12, 24, 185))
        self.gfx.draw_rect(22, SCREEN_H - 64, 4, 42, (*self.accent, 255))
        self.gfx.draw_text(self.stamp_text, 36, SCREEN_H - 60, "sm", (255, 255, 255), shadow=False)
        self.gfx.draw_text(gs_tag, 36, SCREEN_H - 41, "sm", self.accent, shadow=False)
        self.draw_fx()


def make_world_scene_classes():
    """Dynamically construct concrete BaseScene subclasses for all 8 World Destinations."""
    classes = []
    for sid, name, bg_key, acc, desc, fx, stamp in WORLD_DESTINATIONS:
        def _make_init(s_id, s_name, s_bg, s_acc, s_desc, s_fx, s_stamp):
            def __init__(self, gfx, sound):
                WorldDestinationScene.__init__(self, gfx, sound, s_id, s_name, s_bg, s_acc, s_desc, s_fx, s_stamp)
            return __init__
        cls = type(
            f"World_{sid}",
            (WorldDestinationScene,),
            {
                "id": sid,
                "name": name,
                "category": "world",
                "accent": acc,
                "uses_score": False,
                "description": desc,
                "__init__": _make_init(sid, name, bg_key, acc, desc, fx, stamp),
            },
        )
        classes.append(cls)
    return classes


# ==============================================================================
# 2. NEON AIR-DRAWING STUDIO (Paint Glowing Light Trails in Mid-Air!)
# ==============================================================================

class AirDrawScene(BaseScene):
    id = "air_draw"
    name = "Neon Air Drawing"
    category = "music_art"
    accent = (236, 72, 153)
    uses_score = False
    description = "Paint glowing rainbow neon ribbons & starry sparkles in mid-air — awesome in EyeToy or Wall mode!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("cosmic_nebula")
        self.strokes = []  # list of (x, y, size, rgb, born_ts)
        self.max_strokes = 900
        self.chime_cd = 0.0

    def clear_canvas(self):
        super().clear_canvas()
        self.strokes.clear()

    def reset(self):
        super().reset()
        self.strokes.clear()

    def _rainbow(self, t: float) -> tuple[int, int, int]:
        r = int(128 + 127 * math.sin(t))
        g = int(128 + 127 * math.sin(t + 2.094))
        b = int(128 + 127 * math.sin(t + 4.188))
        return (r, g, b)

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.chime_cd = max(0.0, self.chime_cd - dt)
        for idx, b in enumerate(blobs[:4]):
            if b.speed > 55.0 or b.area > 45:
                col = self._rainbow(now * 1.8 + idx * 1.4)
                sz = max(22.0, min(68.0, 26.0 + b.speed * 0.03))
                self.strokes.append((b.x, b.y, sz, col, now))
                if random.random() < 0.35:
                    self.emit_burst(b.x, b.y, col, 2, 110.0, 14.0, 0.0, "star")
        if len(self.strokes) > self.max_strokes:
            self.strokes = self.strokes[-self.max_strokes:]
        if blobs and self.chime_cd <= 0 and blobs[0].speed > 340:
            self.chime_cd = 0.32
            self.sound.play_chime(int(blobs[0].x / SCREEN_W * 8))

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, max(45, state.mirror_alpha))
        glow = self.gfx.tex["glow_white"]
        # Render luminous neon calligraphy ribbons
        for x, y, sz, col, _ in self.strokes:
            self.gfx.draw_tex(glow, x, y, sz * 1.6, sz * 1.6, alpha=115, color=col)
            self.gfx.draw_tex(glow, x, y, sz * 0.52, sz * 0.52, alpha=235, color=(255, 255, 255))
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (236, 72, 153))
        self.draw_fx()


# ==============================================================================
# 3. VIRTUAL STAGE DRUM KIT (6-Piece Interactive Air Drums!)
# ==============================================================================

class DrumKitScene(BaseScene):
    id = "drum_kit"
    name = "Virtual Stage Drums"
    category = "music_art"
    accent = (251, 146, 60)
    uses_score = False
    description = "Air-drum on a glowing 6-piece concert drum kit — Crash, Hi-Hat, Toms, Snare & Bass Kick!"

    GROOVE = [5, 1, 4, 1, 5, 2, 4, 0]  # Classic rock beat: Kick -> Hat -> Snare -> Hat -> Kick -> Tom -> Snare -> Crash

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("concert_stage")
        self.groove_step = 0
        self.groove_streak = 0
        self.pads = [
            {"label": "CRASH",  "x": 225.0,  "y": 215.0, "r": 92.0,  "col": (251, 191, 36), "snd": "drum_crash",  "e": 0.0, "cd": 0.0},
            {"label": "HI-HAT", "x": 1055.0, "y": 215.0, "r": 86.0,  "col": (34, 211, 238), "snd": "drum_hihat",  "e": 0.0, "cd": 0.0},
            {"label": "HI TOM", "x": 465.0,  "y": 295.0, "r": 82.0,  "col": (168, 85, 247), "snd": "drum_tom_hi", "e": 0.0, "cd": 0.0},
            {"label": "LO TOM", "x": 815.0,  "y": 295.0, "r": 86.0,  "col": (59, 130, 246), "snd": "drum_tom_lo", "e": 0.0, "cd": 0.0},
            {"label": "SNARE",  "x": 310.0,  "y": 510.0, "r": 96.0,  "col": (244, 63, 94),  "snd": "drum_snare",  "e": 0.0, "cd": 0.0},
            {"label": "KICK",   "x": 640.0,  "y": 555.0, "r": 112.0, "col": (52, 211, 153), "snd": "drum_kick",   "e": 0.0, "cd": 0.0},
            {"label": "RIDE",   "x": 970.0,  "y": 510.0, "r": 94.0,  "col": (251, 146, 60), "snd": "drum_crash",  "e": 0.0, "cd": 0.0},
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        want = self.GROOVE[self.groove_step % len(self.GROOVE)]
        for idx, p in enumerate(self.pads):
            p["e"] = max(0.0, p["e"] - dt * 3.8)
            p["cd"] = max(0.0, p["cd"] - dt)
            if p["cd"] <= 0.0:
                for b in blobs[:6]:
                    if (p["x"] - b.x) ** 2 + (p["y"] - b.y) ** 2 <= (p["r"] * 0.95 + b.r * 0.55) ** 2:
                        p["e"] = 1.0
                        p["cd"] = 0.16
                        self.sound.play(p["snd"])
                        self.emit_burst(p["x"], p["y"], p["col"], 16, 360.0, 24.0, 40.0, "star")
                        if idx == want:
                            self.groove_step += 1
                            self.groove_streak += 1
                        break

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, max(42, state.mirror_alpha))
        glow = self.gfx.tex["glow_white"]
        ring = self.gfx.tex["aura_ring"]
        want = self.GROOVE[self.groove_step % len(self.GROOVE)]

        for idx, p in enumerate(self.pads):
            scale = 1.0 + p["e"] * 0.14
            d = p["r"] * 2.0 * scale
            col = p["col"]
            if idx == want:
                pulse = 1.15 + 0.15 * math.sin(now * 8.0)
                self.gfx.draw_tex(ring, p["x"], p["y"], d * pulse, d * pulse, alpha=210, color=(255, 232, 75))
            if p["e"] > 0.02:
                self.gfx.draw_tex(ring, p["x"], p["y"], d * (1.1 + (1.0 - p["e"]) * 0.65),
                                  d * (1.1 + (1.0 - p["e"]) * 0.65), alpha=int(p["e"] * 220), color=col)
            self.gfx.draw_tex(glow, p["x"], p["y"], d * 1.4, d * 1.4, alpha=int(85 + p["e"] * 135), color=col)
            self.gfx.draw_tex(self.gfx.tex["shadow"], p["x"], p["y"], d * 0.94, d * 0.94, alpha=165)
            self.gfx.draw_tex(ring, p["x"], p["y"], d, d, alpha=235, color=col)
            self.gfx.draw_tex(ring, p["x"], p["y"], d * 0.84, d * 0.84, alpha=145, color=(255, 255, 255))
            self.gfx.draw_text(p["label"], p["x"], p["y"] - 12, "md", (255, 255, 255), "center")

        self.gfx.draw_text(f"FREE DRUM OR FOLLOW THE GOLD ROCK BEAT RING  •  GROOVE STREAK: {self.groove_streak}",
                           SCREEN_W * 0.5, 74, "sm", (255, 235, 165), "center")
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (251, 146, 60))
        self.draw_fx()
