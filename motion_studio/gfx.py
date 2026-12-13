"""GPU-accelerated SDL2 Renderer + 2x Supersampled Procedural Art & Sprite Atlas.
Runs on the Raspberry Pi 2's VideoCore IV OpenGL ES 2.0 GPU at 60 FPS (1280x720)
with rich shaded sprites, textured arenas, dynamic streaming textures (water
wave heightfield, 3D-lit Zen sand, EyeToy mirror), and cached HUD text.
"""

from collections import OrderedDict
import math
import os
import random
from pathlib import Path
import numpy as np

# SDL2's actual env var for hardware bilinear texture scaling on VideoCore IV!
os.environ["SDL_RENDER_SCALE_QUALITY"] = "1"
import pygame
from pygame._sdl2.video import Window, Renderer, Texture

from .vision import SCREEN_W, SCREEN_H, GRID_W, GRID_H, CALIB_SCREEN_PTS

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _aa_surf(w, h, draw_fn):
    """Render at 2x resolution then smoothscale down for crisp anti-aliased art."""
    big = pygame.Surface((w * 2, h * 2), pygame.SRCALPHA)
    draw_fn(big, w * 2, h * 2)
    return pygame.transform.smoothscale(big, (w, h))


def _shaded_sphere(diameter, base_rgb, rim_rgb=None, spec_strength=220, glow_pad=0):
    """NumPy ray-lit Phong sphere with ambient occlusion + specular highlight."""
    size = diameter + glow_pad * 2
    r = diameter * 0.5
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = size * 0.5
    nx = (xx - cx) / r
    ny = (yy - cy) / r
    d2 = nx * nx + ny * ny

    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    inside = d2 <= 1.0
    nz = np.zeros_like(d2)
    nz[inside] = np.sqrt(np.maximum(0.0, 1.0 - d2[inside]))

    # Directional light from top-left (-0.42, -0.52, 0.74)
    lx, ly, lz = -0.42, -0.52, 0.74
    diff = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    shade = 0.28 + 0.72 * diff

    # Blinn-Phong half-vector specular
    hx, hy, hz = -0.25, -0.32, 0.91
    spec = np.power(np.clip(nx * hx + ny * hy + nz * hz, 0.0, 1.0), 26.0) * spec_strength

    br, bg, bb = base_rgb
    rr = np.clip(br * shade + spec, 0, 255)
    gg = np.clip(bg * shade + spec, 0, 255)
    bb_c = np.clip(bb * shade + spec, 0, 255)

    # Anti-aliased edge alpha
    dist = np.sqrt(d2)
    edge_a = np.clip((1.0 - dist) * r * 1.4, 0.0, 1.0)
    rgba[:, :, 0] = rr.astype(np.uint8)
    rgba[:, :, 1] = gg.astype(np.uint8)
    rgba[:, :, 2] = bb_c.astype(np.uint8)
    rgba[:, :, 3] = (edge_a * 255).astype(np.uint8)

    if rim_rgb is not None and glow_pad > 0:
        ring = np.exp(-np.power(np.maximum(0.0, dist - 0.96) * 4.5, 2.0)) * (dist > 0.92)
        ga = (ring * 150).astype(np.uint8)
        out = ~inside
        rgba[:, :, 0] = np.where(out, rim_rgb[0], rgba[:, :, 0])
        rgba[:, :, 1] = np.where(out, rim_rgb[1], rgba[:, :, 1])
        rgba[:, :, 2] = np.where(out, rim_rgb[2], rgba[:, :, 2])
        rgba[:, :, 3] = np.where(out, ga, rgba[:, :, 3])

    return pygame.image.frombytes(rgba.tobytes(), (size, size), "RGBA")


def _soft_shadow(w, h, alpha=110):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w * 0.5) / (w * 0.48)
    ny = (yy - h * 0.5) / (h * 0.48)
    d2 = nx * nx + ny * ny
    a = np.clip(np.exp(-d2 * 2.4) * alpha * (d2 < 1.3), 0, 255).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 3] = a
    return pygame.image.frombytes(rgba.tobytes(), (w, h), "RGBA")


def _glow_disc(diameter, rgb, peak_alpha=240):
    yy, xx = np.mgrid[0:diameter, 0:diameter].astype(np.float32)
    r = diameter * 0.5
    d2 = ((xx - r) / r) ** 2 + ((yy - r) / r) ** 2
    fall = np.exp(-d2 * 4.2) * (d2 <= 1.0)
    rgba = np.zeros((diameter, diameter, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = np.clip(fall * peak_alpha, 0, 255).astype(np.uint8)
    return pygame.image.frombytes(rgba.tobytes(), (diameter, diameter), "RGBA")


def _ring_tex_surf(diameter, rgb, width=4):
    def draw(s, w, h):
        c = w // 2
        pygame.draw.circle(s, (*rgb, 65), (c, c), c - 4, width * 3)
        pygame.draw.circle(s, (*rgb, 235), (c, c), c - 6, width * 2)
    return _aa_surf(diameter, diameter, draw)


class GfxEngine:
    """Manages SDL2 GPU Window, Renderer, sprite textures, and dynamic textures."""

    def __init__(self):
        pygame.init()
        self.win = Window("Pi 2 Motion Studio", size=(SCREEN_W, SCREEN_H))
        # vsync=False avoids SDL_RenderPresent holding the Python GIL during KMSDRM VSync wait,
        # which otherwise starves the 30 FPS C920 camera thread; Clock.tick(60) paces smoothly while releasing GIL.
        self.ren = Renderer(self.win, accelerated=1, vsync=False)
        self.ren.draw_blend_mode = 1  # SDL_BLENDMODE_BLEND
        pygame.mouse.set_visible(False)

        self.font_xl = pygame.font.SysFont("dejavusans", 48, bold=True)
        self.font_lg = pygame.font.SysFont("dejavusans", 30, bold=True)
        self.font_md = pygame.font.SysFont("dejavusans", 21, bold=True)
        self.font_sm = pygame.font.SysFont("dejavusans", 15, bold=True)

        self.tex = {}
        self._bg_cache = OrderedDict()
        self._text_cache = {}
        self._mirror_tex = None
        self.dyn_mask = np.zeros((GRID_H, GRID_W), dtype=np.uint8)
        self._track_dyn = False
        self._build_core_sprites()
        self._load_studio_sprites()

    def begin_scene_draw(self):
        """Reset per-frame dynamic sprite mask (used by VisionEngine to cancel monitor self-feedback)."""
        self.dyn_mask.fill(0)
        self._track_dyn = True

    def end_scene_draw(self) -> np.ndarray:
        """Stop recording scene sprites and return a snapshot of dynamic screen regions."""
        self._track_dyn = False
        return self.dyn_mask.copy()

    def _mark_dyn_rect(self, x: float, y: float, w: float, h: float):
        if not self._track_dyn:
            return
        # Ignore full-screen washes/overlays so we only mask actual moving game sprites & HUD
        if w >= SCREEN_W * 0.78 and h >= SCREEN_H * 0.78:
            return
        # Pre-pad by 8 grid px (~42 screen px) to cover display blur & homography margin with zero cv2.dilate cost!
        pad = 8
        gx0 = max(0, int(x * GRID_W / SCREEN_W) - pad)
        gy0 = max(0, int(y * GRID_H / SCREEN_H) - pad)
        gx1 = min(GRID_W, int((x + w) * GRID_W / SCREEN_W) + 1 + pad)
        gy1 = min(GRID_H, int((y + h) * GRID_H / SCREEN_H) + 1 + pad)
        if gx1 > gx0 and gy1 > gy0:
            self.dyn_mask[gy0:gy1, gx0:gx1] = 255

    def _resolve_bg(self, name: str, fallback_fn=None) -> Texture:
        """LRU-cached (4 slots, ~15 MB max VRAM) 1280x720 HD background loader."""
        if name in self._bg_cache:
            self._bg_cache.move_to_end(name)
            return self._bg_cache[name]
        # Evict oldest background texture from VideoCore IV VRAM when > 4 cached
        while len(self._bg_cache) >= 4:
            self._bg_cache.popitem(last=False)
        p = ASSETS_DIR / "bg" / f"{name}.jpg"
        if not p.exists():
            p = ASSETS_DIR / "bg" / f"{name}.png"
        if p.exists():
            surf = pygame.image.load(str(p))
            if surf.get_size() != (SCREEN_W, SCREEN_H):
                surf = pygame.transform.smoothscale(surf, (SCREEN_W, SCREEN_H))
            tex = self.make_tex(surf)
        elif fallback_fn is not None:
            tex = fallback_fn()
        else:
            s = pygame.Surface((SCREEN_W, SCREEN_H))
            s.fill((10, 14, 24))
            tex = self.make_tex(s)
        self._bg_cache[name] = tex
        return tex

    def load_bg(self, name: str, fallback_fn=None):
        """Return a lazy VRAM-friendly handle for a 1280x720 Nano Banana HD background."""
        gfx = self
        class _LazyBg:
            alpha = 255
            color = (255, 255, 255)
            def draw(self, dstrect=None, **kw):
                t = gfx._resolve_bg(name, fallback_fn)
                t.alpha = self.alpha
                t.color = self.color
                t.draw(dstrect=dstrect, **kw)
        return _LazyBg()

    def make_tex(self, surf: pygame.Surface) -> Texture:
        t = Texture.from_surface(self.ren, surf)
        t.blend_mode = 1
        return t

    def draw_tex(self, tex: Texture, cx: float, cy: float, w=None, h=None,
                 angle=0.0, alpha=255, color=None, flip_x=False, flip_y=False):
        tw = w if w is not None else tex.width
        th = h if h is not None else tex.height
        tex.alpha = max(0, min(255, int(alpha)))
        if color is not None:
            tex.color = color
        else:
            tex.color = (255, 255, 255)
        dx, dy = int(cx - tw * 0.5), int(cy - th * 0.5)
        self._mark_dyn_rect(dx, dy, tw, th)
        tex.draw(
            dstrect=(dx, dy, int(tw), int(th)),
            angle=angle,
            flip_x=flip_x,
            flip_y=flip_y,
        )

    def draw_rect(self, x, y, w, h, rgba):
        self._mark_dyn_rect(x, y, w, h)
        self.ren.draw_color = rgba if len(rgba) == 4 else (*rgba, 255)
        self.ren.fill_rect((int(x), int(y), int(w), int(h)))

    def draw_rect_outline(self, x, y, w, h, rgba):
        self._mark_dyn_rect(x, y, w, h)
        self.ren.draw_color = rgba if len(rgba) == 4 else (*rgba, 255)
        self.ren.draw_rect((int(x), int(y), int(w), int(h)))

    def draw_line(self, p1, p2, rgba):
        if self._track_dyn:
            x0, x1 = min(p1[0], p2[0]) - 6, max(p1[0], p2[0]) + 6
            y0, y1 = min(p1[1], p2[1]) - 6, max(p1[1], p2[1]) + 6
            if (x1 - x0) < SCREEN_W * 0.7 and (y1 - y0) < SCREEN_H * 0.7:
                self._mark_dyn_rect(x0, y0, x1 - x0, y1 - y0)
        self.ren.draw_color = rgba if len(rgba) == 4 else (*rgba, 255)
        self.ren.draw_line((int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])))

    def draw_text(self, text: str, x: float, y: float, font_key="md",
                  color=(248, 250, 252), align="left", shadow=True):
        key = (text, font_key, color, shadow)
        tex = self._text_cache.get(key)
        if tex is None:
            if len(self._text_cache) > 160:
                self._text_cache.clear()
            font = getattr(self, f"font_{font_key}")
            fg = font.render(text, True, color)
            if shadow:
                sh = font.render(text, True, (4, 8, 16))
                s = pygame.Surface((fg.get_width() + 4, fg.get_height() + 4), pygame.SRCALPHA)
                s.blit(sh, (2, 2))
                s.blit(fg, (0, 0))
            else:
                s = fg
            tex = self.make_tex(s)
            self._text_cache[key] = tex
        dx = x
        if align == "center":
            dx = x - tex.width * 0.5
        elif align == "right":
            dx = x - tex.width
        tex.alpha = 255
        tex.color = (255, 255, 255)
        self._mark_dyn_rect(dx, y, tex.width, tex.height)
        tex.draw(dstrect=(int(dx), int(y), tex.width, tex.height))
        return tex.width, tex.height

    def draw_eyetoy_mirror(self, mirror_rgb: np.ndarray, alpha_pct: int, tint=(255, 255, 255)):
        if mirror_rgb is None:
            return
        surf = pygame.image.frombuffer(mirror_rgb.tobytes(), (GRID_W, GRID_H), "RGB")
        if self._mirror_tex is None:
            self._mirror_tex = Texture.from_surface(self.ren, surf)
            self._mirror_tex.blend_mode = 1
        else:
            self._mirror_tex.update(surf)
        self._mirror_tex.alpha = max(18, min(255, int(alpha_pct * 2.55)))
        self._mirror_tex.color = tint
        self._mirror_tex.draw(dstrect=(0, 0, SCREEN_W, SCREEN_H))

    def draw_motion_aura(self, blobs, color=(34, 211, 238)):
        ring = self.tex["aura_ring"]
        glow = self.tex["glow_white"]
        for b in blobs[:6]:
            sz = int(max(44, b.r * 1.9))
            self.draw_tex(glow, b.x, b.y, sz, sz, alpha=45, color=color)
            self.draw_tex(ring, b.x, b.y, sz, sz, alpha=145, color=color)

    def draw_alignment_grid(self, blobs):
        for gx in (0, SCREEN_W // 4, SCREEN_W // 2, 3 * SCREEN_W // 4, SCREEN_W - 1):
            self.draw_line((gx, 0), (gx, SCREEN_H), (45, 180, 145, 95))
        for gy in (0, SCREEN_H // 4, SCREEN_H // 2, 3 * SCREEN_H // 4, SCREEN_H - 1):
            self.draw_line((0, gy), (SCREEN_W, gy), (45, 180, 145, 95))
        ring = self.tex["aura_ring"]
        for sx, sy in CALIB_SCREEN_PTS:
            self.draw_tex(ring, sx, sy, 36, 36, alpha=230, color=(52, 211, 153))
            self.draw_line((sx - 24, sy), (sx + 24, sy), (52, 211, 153, 230))
            self.draw_line((sx, sy - 24), (sx, sy + 24), (52, 211, 153, 230))
        for b in blobs[:4]:
            self.draw_tex(ring, b.x, b.y, 26, 26, alpha=255, color=(255, 235, 50))
            self.draw_line((b.x - 18, b.y), (b.x + 18, b.y), (255, 235, 50, 255))
            self.draw_line((b.x, b.y - 18), (b.x, b.y + 18), (255, 235, 50, 255))

    def draw_calibration_frame(self, dot_pos, subtitle: str):
        self.ren.draw_color = (16, 20, 28, 255)
        self.ren.clear()
        if dot_pos is not None:
            dx, dy = dot_pos
            self.draw_tex(self.tex["calib_dot"], dx, dy, 116, 116)
        self.draw_text(subtitle, SCREEN_W * 0.5, SCREEN_H - 68, "md", (130, 165, 200), "center")
        self.ren.present()

    def pump_events(self, state):
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                state.running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key in (pygame.K_ESCAPE, pygame.K_q):
                    state.running = False
                elif ev.key == pygame.K_c:
                    state.calib_request = True
                elif ev.key == pygame.K_SPACE:
                    state.paused = not state.paused
                elif ev.key == pygame.K_h:
                    state.minimal_hud = not state.minimal_hud
                elif ev.key == pygame.K_i:
                    state.show_qr_overlay = not state.show_qr_overlay
                elif ev.key == pygame.K_2:
                    state.play_mode = "2p" if getattr(state, "play_mode", "1p") == "1p" else "1p"
                    state.set_toast(
                        "2-PLAYER VERSUS MODE" if state.play_mode == "2p" else "1P VS CPU MODE",
                        (244, 114, 182) if state.play_mode == "2p" else (52, 211, 153),
                    )
                elif ev.key == pygame.K_m:
                    state.view_mode = "mirror" if state.view_mode == "wall" else "wall"
                    state.show_aura = state.view_mode == "mirror"
                    state.set_toast(
                        "EYETOY MIRROR MODE" if state.view_mode == "mirror" else "NORMAL WALL MODE",
                        (244, 114, 182) if state.view_mode == "mirror" else (34, 211, 238),
                    )

    # ------------------------------------------------------------------
    # CORE SHARED & BESPOKE SPRITES (2x supersampled, uploaded to GPU)
    # ------------------------------------------------------------------
    def _build_core_sprites(self):
        self.tex["shadow"] = self.make_tex(_soft_shadow(96, 96, 125))
        self.tex["shadow_wide"] = self.make_tex(_soft_shadow(120, 60, 120))
        self.tex["glow_white"] = self.make_tex(_glow_disc(96, (255, 255, 255), 255))
        self.tex["spark"] = self.make_tex(_glow_disc(32, (255, 255, 255), 255))
        self.tex["aura_ring"] = self.make_tex(_ring_tex_surf(128, (255, 255, 255), 3))
        self.tex["ripple_ring"] = self.make_tex(_ring_tex_surf(160, (220, 250, 255), 2))
        self.tex["calib_dot"] = self.make_tex(_aa_surf(116, 116, lambda s, w, h: (
            pygame.draw.circle(s, (215, 255, 255, 255), (w // 2, h // 2), w // 2 - 4),
            pygame.draw.circle(s, (255, 255, 255, 255), (w // 2, h // 2), w // 4),
        )))

        # Glossy star for bonks / combos
        def draw_star(s, w, h):
            cx, cy = w * 0.5, h * 0.5
            pts = []
            for i in range(10):
                ang = i * math.pi / 5 - math.pi / 2
                rr = (w * 0.44) if i % 2 == 0 else (w * 0.2)
                pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
            pygame.draw.polygon(s, (255, 220, 45, 255), pts)
            pygame.draw.polygon(s, (255, 252, 210, 255), pts, 4)
        self.tex["star"] = self.make_tex(_aa_surf(48, 48, draw_star))

        # Splat / juice decal (organic multi-droplet splatter)
        def draw_splat(s, w, h):
            cx, cy = w // 2, h // 2
            rng = random.Random(101)
            pygame.draw.circle(s, (255, 255, 255, 220), (cx, cy), int(w * 0.24))
            for i in range(14):
                ang = i * (math.tau / 14) + rng.uniform(-0.2, 0.2)
                dist = rng.uniform(w * 0.16, w * 0.42)
                rad = int(rng.uniform(w * 0.04, w * 0.12))
                px = int(cx + math.cos(ang) * dist)
                py = int(cy + math.sin(ang) * dist)
                pygame.draw.line(s, (255, 255, 255, 195), (cx, cy), (px, py), max(3, rad))
                pygame.draw.circle(s, (255, 255, 255, 225), (px, py), rad)
        self.tex["splat"] = self.make_tex(_aa_surf(110, 110, draw_splat))

        # Soccer ball (classic shaded panels)
        ball_base = _shaded_sphere(78, (242, 245, 250), spec_strength=175)
        def draw_pent(s, w, h):
            cx, cy = w // 2, h // 2
            def poly(px, py, r, rot=0.0):
                pts = [(px + math.cos(rot + i * math.tau / 5) * r,
                        py + math.sin(rot + i * math.tau / 5) * r) for i in range(5)]
                pygame.draw.polygon(s, (26, 30, 38, 225), pts)
            poly(cx, cy, w * 0.17, -math.pi / 2)
            for i in range(5):
                ang = -math.pi / 2 + i * math.tau / 5
                px = cx + math.cos(ang) * w * 0.37
                py = cy + math.sin(ang) * w * 0.37
                poly(px, py, w * 0.14, ang + math.pi)
                pygame.draw.line(s, (55, 62, 74, 170),
                                 (cx + math.cos(ang) * w * 0.15, cy + math.sin(ang) * w * 0.15),
                                 (px, py), 4)
        pent_s = _aa_surf(78, 78, draw_pent)
        # Mask pentagons to sphere alpha
        ball_surf = ball_base.copy()
        ball_surf.blit(pent_s, (0, 0))
        self.tex["soccer_ball"] = self.make_tex(ball_surf)

        # Air hockey puck & mallets
        self.tex["puck"] = self.make_tex(_shaded_sphere(56, (250, 60, 110), (255, 120, 170), 210, 10))
        self.tex["mallet_p"] = self.make_tex(_shaded_sphere(84, (20, 210, 245), (80, 240, 255), 220, 12))
        self.tex["mallet_ai"] = self.make_tex(_shaded_sphere(84, (245, 70, 130), (255, 130, 180), 220, 12))

        # Glass cat's-eye marbles (6 rich jewel colors + opal shooter)
        marble_pal = [
            ("blue", (35, 130, 250), (140, 235, 255)),
            ("emerald", (25, 195, 120), (170, 255, 190)),
            ("ruby", (230, 45, 75), (255, 185, 140)),
            ("amber", (245, 155, 25), (255, 245, 150)),
            ("violet", (155, 65, 245), (235, 170, 255)),
            ("teal", (20, 185, 200), (190, 255, 245)),
        ]
        for name, base_c, swirl_c in marble_pal:
            ms = _shaded_sphere(50, base_c, spec_strength=250)
            def draw_swirl(s, w, h, sc=swirl_c):
                pygame.draw.arc(s, (*sc, 210), (w * 0.16, h * 0.16, w * 0.68, h * 0.68), 0.3, 2.7, 10)
                pygame.draw.arc(s, (255, 255, 255, 185), (w * 0.25, h * 0.25, w * 0.5, h * 0.5), 3.4, 5.5, 6)
            ms.blit(_aa_surf(50, 50, draw_swirl), (0, 0))
            self.tex[f"marble_{name}"] = self.make_tex(ms)
        self.tex["marble_shooter"] = self.make_tex(_shaded_sphere(62, (235, 242, 252), (160, 225, 255), 255, 8))

        # Tennis ball for Dog Yard (vivid canine yellow + curved white seam!)
        tb = _shaded_sphere(84, (226, 242, 34), (255, 255, 120), 110, 8)
        def draw_seam(s, w, h):
            pygame.draw.arc(s, (250, 252, 240, 235), (-w * 0.34, h * 0.18, w * 0.68, h * 0.64), -1.1, 1.1, 8)
            pygame.draw.arc(s, (250, 252, 240, 235), (w * 0.66, h * 0.18, w * 0.68, h * 0.64), 2.04, 4.24, 8)
        tb.blit(_aa_surf(84, 84, draw_seam), (8, 8))
        self.tex["tennis_ball"] = self.make_tex(tb)

        # Glossy Bowling Ball (royal purple pearl + 3 finger holes)
        bb = _shaded_sphere(84, (98, 42, 198), (185, 135, 255), 255, 8)
        def draw_holes(s, w, h):
            cx, cy = w // 2, h // 2
            for hx, hy, hr in ((-14, -22, 9), (14, -22, 9), (0, 6, 11)):
                pygame.draw.circle(s, (16, 10, 26, 235), (cx + hx, cy + hy), hr)
        bb.blit(_aa_surf(84, 84, draw_holes), (8, 8))
        self.tex["bowling_ball"] = self.make_tex(bb)

        # Shaded 3D Bowling Pin (white lacquered wood + twin red neck stripes)
        def pin_fn(s, w, h):
            cx = w // 2
            pygame.draw.ellipse(s, (236, 238, 244), (cx - 28, h - 98, 56, 86))
            pygame.draw.ellipse(s, (246, 248, 252), (cx - 18, h - 134, 36, 54))
            pygame.draw.circle(s, (248, 250, 255), (cx, h - 140), 19)
            # Twin crimson stripes around the neck
            pygame.draw.rect(s, (220, 38, 58), (cx - 16, h - 120, 32, 8))
            pygame.draw.rect(s, (220, 38, 58), (cx - 17, h - 108, 34, 8))
            # Soft shadow on right edge
            pygame.draw.arc(s, (165, 175, 192, 160), (cx - 28, h - 98, 56, 86), -0.9, 0.9, 8)
        self.tex["bowling_pin"] = self.make_tex(_aa_surf(44, 92, pin_fn))

        # Boxing Leather Focus Mitt / Target Pad
        def make_pad(rim_c, center_c):
            def fn(s, w, h):
                cx, cy, r = w // 2, h // 2, w // 2 - 14
                pygame.draw.circle(s, (24, 24, 32), (cx, cy), r + 8)
                pygame.draw.circle(s, rim_c, (cx, cy), r)
                pygame.draw.circle(s, (34, 36, 46), (cx, cy), int(r * 0.74))
                pygame.draw.circle(s, center_c, (cx, cy), int(r * 0.42))
                pygame.draw.circle(s, (255, 255, 255, 160), (cx, cy), int(r * 0.18))
            return self.make_tex(_aa_surf(126, 126, fn))
        self.tex["box_pad_cyan"] = make_pad((22, 178, 212), (56, 232, 255))
        self.tex["box_pad_red"] = make_pad((215, 36, 68), (255, 96, 118))
        self.tex["box_pad_gold"] = make_pad((225, 168, 22), (255, 228, 76))

        # Illustrated Fruits + Split Halves (Watermelon, Orange, Kiwi, Strawberry, Pineapple, Bomb)
        self._build_fruit_sprites()
        # Illustrated Bugs (Ladybug, Beetle, Wasp, Spider)
        self._build_bug_sprites()
        # Illustrated Moles (Normal, Golden Crown, Helmet/Bomb)
        self._build_mole_sprites()
        # Pet & Zen sprites (Mouse, Butterfly, Squirrel, Sakura petal, Jellyfish, Lotus)
        self._build_pet_and_zen_sprites()

    def _build_fruit_sprites(self):
        # Watermelon
        def wm(s, w, h, half=0):
            cx, cy, r = w // 2, h // 2, int(w * 0.44)
            pygame.draw.circle(s, (24, 128, 56), (cx, cy), r)
            pygame.draw.circle(s, (185, 235, 150), (cx, cy), int(r * 0.88))
            pygame.draw.circle(s, (238, 52, 74), (cx, cy), int(r * 0.80))
            for i in range(10):
                a = i * math.tau / 10
                sx, sy = int(cx + math.cos(a) * r * 0.48), int(cy + math.sin(a) * r * 0.48)
                pygame.draw.ellipse(s, (28, 20, 22), (sx - 5, sy - 8, 10, 16))
            pygame.draw.circle(s, (255, 255, 255, 85), (int(cx - r * 0.28), int(cy - r * 0.28)), int(r * 0.2))
            if half == 1:
                pygame.draw.rect(s, (0, 0, 0, 0), (cx, 0, w - cx, h))
            elif half == 2:
                pygame.draw.rect(s, (0, 0, 0, 0), (0, 0, cx, h))

        # Orange
        def org(s, w, h, half=0):
            cx, cy, r = w // 2, h // 2, int(w * 0.42)
            pygame.draw.circle(s, (245, 130, 18), (cx, cy), r)
            pygame.draw.circle(s, (255, 215, 135), (cx, cy), int(r * 0.87))
            pygame.draw.circle(s, (255, 168, 34), (cx, cy), int(r * 0.80))
            for i in range(8):
                a = i * math.tau / 8
                pygame.draw.line(s, (255, 232, 175), (cx, cy),
                                 (int(cx + math.cos(a) * r * 0.8), int(cy + math.sin(a) * r * 0.8)), 5)
            pygame.draw.circle(s, (255, 240, 195), (cx, cy), int(r * 0.14))
            if half == 1:
                pygame.draw.rect(s, (0, 0, 0, 0), (cx, 0, w - cx, h))
            elif half == 2:
                pygame.draw.rect(s, (0, 0, 0, 0), (0, 0, cx, h))

        # Kiwi
        def kw(s, w, h, half=0):
            cx, cy, r = w // 2, h // 2, int(w * 0.41)
            pygame.draw.circle(s, (124, 88, 52), (cx, cy), r)
            pygame.draw.circle(s, (112, 204, 52), (cx, cy), int(r * 0.86))
            pygame.draw.circle(s, (215, 242, 165), (cx, cy), int(r * 0.34))
            for i in range(12):
                a = i * math.tau / 12
                sx, sy = int(cx + math.cos(a) * r * 0.48), int(cy + math.sin(a) * r * 0.48)
                pygame.draw.circle(s, (24, 28, 20), (sx, sy), 5)
            if half == 1:
                pygame.draw.rect(s, (0, 0, 0, 0), (cx, 0, w - cx, h))
            elif half == 2:
                pygame.draw.rect(s, (0, 0, 0, 0), (0, 0, cx, h))

        # Strawberry
        def sb(s, w, h, half=0):
            cx = w // 2
            pts = [
                (cx, int(h * 0.90)),
                (int(w * 0.16), int(h * 0.44)),
                (int(w * 0.28), int(h * 0.22)),
                (cx, int(h * 0.28)),
                (int(w * 0.72), int(h * 0.22)),
                (int(w * 0.84), int(h * 0.44)),
            ]
            pygame.draw.polygon(s, (226, 32, 62), pts)
            pygame.draw.circle(s, (226, 32, 62), (int(w * 0.36), int(h * 0.42)), int(w * 0.22))
            pygame.draw.circle(s, (226, 32, 62), (int(w * 0.64), int(h * 0.42)), int(w * 0.22))
            # Leaf crown
            for dx in (-26, -10, 10, 26):
                pygame.draw.polygon(s, (56, 178, 72), [(cx, int(h * 0.26)), (cx + dx, int(h * 0.10)), (cx + dx // 2, int(h * 0.28))])
            for sx, sy in ((0.35, 0.42), (0.5, 0.48), (0.65, 0.42), (0.42, 0.62), (0.58, 0.62), (0.5, 0.76)):
                pygame.draw.circle(s, (255, 224, 110), (int(w * sx), int(h * sy)), 4)
            if half == 1:
                pygame.draw.rect(s, (0, 0, 0, 0), (cx, 0, w - cx, h))
            elif half == 2:
                pygame.draw.rect(s, (0, 0, 0, 0), (0, 0, cx, h))

        for name, fn, sz in (("watermelon", wm, 94), ("orange", org, 82), ("kiwi", kw, 76), ("strawberry", sb, 78)):
            self.tex[f"fruit_{name}"] = self.make_tex(_aa_surf(sz, sz, lambda s, w, h, f=fn: f(s, w, h, 0)))
            self.tex[f"fruit_{name}_L"] = self.make_tex(_aa_surf(sz, sz, lambda s, w, h, f=fn: f(s, w, h, 1)))
            self.tex[f"fruit_{name}_R"] = self.make_tex(_aa_surf(sz, sz, lambda s, w, h, f=fn: f(s, w, h, 2)))

        # Cartoon bomb with fuse spark
        def bomb_fn(s, w, h):
            cx, cy = w // 2, int(h * 0.58)
            r = int(w * 0.36)
            pygame.draw.circle(s, (34, 38, 48), (cx, cy), r)
            pygame.draw.circle(s, (72, 80, 98), (int(cx - r * 0.28), int(cy - r * 0.28)), int(r * 0.24))
            pygame.draw.rect(s, (65, 70, 82), (cx - 16, cy - r - 10, 32, 18), border_radius=6)
            pygame.draw.arc(s, (195, 165, 115), (cx - 6, cy - r - 48, 50, 48), 0.2, 2.7, 7)
            pygame.draw.circle(s, (255, 110, 30), (cx + 38, cy - r - 30), 16)
            pygame.draw.circle(s, (255, 240, 120), (cx + 38, cy - r - 30), 9)
            # Red warning skull/X
            pygame.draw.line(s, (244, 63, 94), (cx - 18, cy - 18), (cx + 18, cy + 18), 9)
            pygame.draw.line(s, (244, 63, 94), (cx + 18, cy - 18), (cx - 18, cy + 18), 9)
        self.tex["bomb"] = self.make_tex(_aa_surf(90, 90, bomb_fn))

    def _build_bug_sprites(self):
        # 1. Ladybug
        def ladybug(s, w, h):
            cx, cy = w // 2, h // 2
            for dy in (-22, 0, 22):
                pygame.draw.line(s, (25, 25, 30), (cx - 46, cy + dy), (cx + 46, cy + dy), 5)
            pygame.draw.ellipse(s, (220, 32, 46), (cx - 34, cy - 38, 68, 78))
            pygame.draw.circle(s, (24, 24, 30), (cx, cy - 36), 20)
            pygame.draw.line(s, (22, 22, 28), (cx, cy - 22), (cx, cy + 40), 4)
            for sx, sy in ((-16, -12), (16, -12), (-18, 12), (18, 12), (-10, 26), (10, 26)):
                pygame.draw.circle(s, (22, 22, 28), (cx + sx, cy + sy), 7)
            pygame.draw.ellipse(s, (255, 180, 180, 100), (cx - 24, cy - 22, 18, 34))
            pygame.draw.line(s, (24, 24, 30), (cx - 8, cy - 50), (cx - 22, cy - 66), 4)
            pygame.draw.line(s, (24, 24, 30), (cx + 8, cy - 50), (cx + 22, cy - 66), 4)

        # 2. Emerald Scarab Beetle
        def beetle(s, w, h):
            cx, cy = w // 2, h // 2
            for dy in (-24, 0, 24):
                pygame.draw.line(s, (20, 45, 35), (cx - 48, cy + dy), (cx + 48, cy + dy), 6)
            pygame.draw.ellipse(s, (18, 162, 118), (cx - 32, cy - 36, 64, 78))
            pygame.draw.ellipse(s, (72, 245, 185, 140), (cx - 22, cy - 24, 22, 46))
            pygame.draw.circle(s, (16, 98, 72), (cx, cy - 36), 20)
            # Mandibles
            pygame.draw.arc(s, (22, 55, 42), (cx - 26, cy - 72, 26, 36), 1.4, 3.6, 6)
            pygame.draw.arc(s, (22, 55, 42), (cx, cy - 72, 26, 36), -0.5, 1.7, 6)

        # 3. Spider (8 legs!)
        def spider(s, w, h):
            cx, cy = w // 2, h // 2
            for side in (-1, 1):
                for a in (-0.85, -0.35, 0.2, 0.75):
                    mx = int(cx + side * math.cos(a) * 42)
                    my = int(cy + math.sin(a) * 32)
                    ex = int(cx + side * math.cos(a * 1.1) * 66)
                    ey = int(cy + math.sin(a * 1.3) * 58)
                    pygame.draw.line(s, (30, 26, 34), (cx, cy), (mx, my), 5)
                    pygame.draw.line(s, (30, 26, 34), (mx, my), (ex, ey), 4)
            pygame.draw.ellipse(s, (42, 34, 48), (cx - 26, cy - 4, 52, 50))
            pygame.draw.circle(s, (32, 28, 38), (cx, cy - 18), 18)
            pygame.draw.polygon(s, (230, 42, 60), [(cx, cy + 12), (cx - 9, cy + 24), (cx, cy + 36), (cx + 9, cy + 24)])
            pygame.draw.circle(s, (255, 90, 90), (cx - 6, cy - 28), 4)
            pygame.draw.circle(s, (255, 90, 90), (cx + 6, cy - 28), 4)

        # 4. Golden Wasp / Bee
        def wasp(s, w, h):
            cx, cy = w // 2, h // 2
            # Translucent wings
            pygame.draw.ellipse(s, (220, 245, 255, 165), (cx - 62, cy - 24, 56, 28))
            pygame.draw.ellipse(s, (220, 245, 255, 165), (cx + 6, cy - 24, 56, 28))
            pygame.draw.ellipse(s, (250, 200, 30), (cx - 22, cy - 26, 44, 68))
            for yoff in (-6, 10, 24):
                pygame.draw.rect(s, (28, 24, 20), (cx - 21, cy + yoff, 42, 8))
            pygame.draw.circle(s, (34, 30, 26), (cx, cy - 30), 17)
            pygame.draw.circle(s, (255, 240, 120), (cx - 7, cy - 34), 4)
            pygame.draw.circle(s, (255, 240, 120), (cx + 7, cy - 34), 4)

        for name, fn, sz in (("ladybug", ladybug, 76), ("beetle", beetle, 78), ("spider", spider, 88), ("wasp", wasp, 80)):
            self.tex[f"bug_{name}"] = self.make_tex(_aa_surf(sz, sz, fn))

    def _build_mole_sprites(self):
        def make_mole(body_c, nose_c, crown=False, helmet=False):
            def fn(s, w, h):
                cx = w // 2
                # Rounded mole body
                pygame.draw.ellipse(s, body_c, (cx - 56, 36, 112, 136))
                # Belly highlight
                belly = tuple(min(255, c + 48) for c in body_c)
                pygame.draw.ellipse(s, belly, (cx - 36, 98, 72, 62))
                # Ears
                pygame.draw.circle(s, body_c, (cx - 46, 56), 16)
                pygame.draw.circle(s, body_c, (cx + 46, 56), 16)
                # Eyes
                pygame.draw.circle(s, (255, 255, 255), (cx - 22, 74), 12)
                pygame.draw.circle(s, (255, 255, 255), (cx + 22, 74), 12)
                pygame.draw.circle(s, (18, 20, 28), (cx - 20, 75), 6)
                pygame.draw.circle(s, (18, 20, 28), (cx + 20, 75), 6)
                # Snout + pink nose + whiskers
                pygame.draw.ellipse(s, (238, 206, 178), (cx - 28, 86, 56, 36))
                pygame.draw.ellipse(s, nose_c, (cx - 14, 88, 28, 18))
                for side in (-1, 1):
                    pygame.draw.line(s, (40, 32, 28), (cx + side * 24, 98), (cx + side * 56, 92), 3)
                    pygame.draw.line(s, (40, 32, 28), (cx + side * 24, 106), (cx + side * 54, 110), 3)
                # Little paws
                pygame.draw.ellipse(s, (226, 184, 152), (cx - 58, 120, 28, 20))
                pygame.draw.ellipse(s, (226, 184, 152), (cx + 30, 120, 28, 20))
                if crown:
                    pts = [(cx - 32, 42), (cx - 26, 12), (cx - 10, 28), (cx, 6), (cx + 10, 28), (cx + 26, 12), (cx + 32, 42)]
                    pygame.draw.polygon(s, (255, 212, 40), pts)
                    pygame.draw.polygon(s, (255, 248, 180), pts, 3)
                if helmet:
                    pygame.draw.arc(s, (240, 56, 78), (cx - 56, 18, 112, 82), 0, math.pi, 26)
                    pygame.draw.polygon(s, (255, 215, 45), [(cx, 4), (cx - 12, 34), (cx + 12, 34)])
            return self.make_tex(_aa_surf(110, 110, fn))

        self.tex["mole_normal"] = make_mole((138, 92, 62), (242, 120, 140))
        self.tex["mole_gold"] = make_mole((218, 162, 48), (255, 130, 145), crown=True)
        self.tex["mole_spiky"] = make_mole((78, 72, 86), (244, 63, 94), helmet=True)

        # Burrow hole + textured earthen mound lip (blends organically into Nano Banana meadow!)
        def burrow_back(s, w, h):
            pygame.draw.ellipse(s, (42, 28, 16, 190), (6, 20, w - 12, h - 22))
            pygame.draw.ellipse(s, (78, 54, 34, 245), (14, 24, w - 28, h - 30))
            pygame.draw.ellipse(s, (18, 12, 8, 255), (28, 32, w - 56, h - 50))
        def burrow_lip(s, w, h):
            # Soft shadow + layered sculpted dirt clumps (no flat green patch!)
            pygame.draw.ellipse(s, (26, 22, 12, 95), (6, 16, w - 12, h - 18))
            pygame.draw.ellipse(s, (92, 62, 36, 250), (14, 4, w - 28, h - 16))
            pygame.draw.ellipse(s, (124, 88, 54, 235), (26, 6, w - 52, h - 28))
            for cx_o, cy_o, rr in ((42, 18, 16), (w - 44, 20, 15), (w // 2 - 22, 24, 18), (w // 2 + 26, 22, 16)):
                pygame.draw.circle(s, (108, 74, 44, 240), (cx_o, cy_o), rr)
                pygame.draw.circle(s, (136, 98, 62, 195), (cx_o - 3, cy_o - 3), max(5, rr - 7))
        self.tex["burrow_back"] = self.make_tex(_aa_surf(164, 76, burrow_back))
        self.tex["burrow_lip"] = self.make_tex(_aa_surf(174, 48, burrow_lip))

    def _build_pet_and_zen_sprites(self):
        # Furry cat-chase mouse (pointing right, angle=0)
        def mouse_fn(s, w, h):
            cy = h // 2
            # Body
            pygame.draw.ellipse(s, (162, 156, 168), (44, cy - 30, 96, 60))
            pygame.draw.ellipse(s, (198, 194, 206), (58, cy - 22, 62, 34))
            # Ears
            pygame.draw.circle(s, (148, 142, 156), (112, cy - 26), 18)
            pygame.draw.circle(s, (248, 168, 188), (114, cy - 26), 11)
            pygame.draw.circle(s, (148, 142, 156), (112, cy + 26), 18)
            pygame.draw.circle(s, (248, 168, 188), (114, cy + 26), 11)
            # Eyes + pink nose + whiskers
            pygame.draw.circle(s, (16, 16, 20), (132, cy - 10), 5)
            pygame.draw.circle(s, (16, 16, 20), (132, cy + 10), 5)
            pygame.draw.circle(s, (255, 132, 162), (146, cy), 8)
            for dy in (-18, -6, 6, 18):
                pygame.draw.line(s, (235, 235, 240), (142, cy + dy // 3), (168, cy + dy), 2)
        self.tex["pet_mouse"] = self.make_tex(_aa_surf(96, 62, mouse_fn))

        # Flapping Butterfly (2 frames: open wings & half-closed)
        def make_bfly(c1, c2, wing_scale=1.0):
            def fn(s, w, h):
                cx, cy = w // 2, h // 2
                ww = int(58 * wing_scale)
                pygame.draw.ellipse(s, c1, (cx - ww - 4, cy - 50, ww, 52))
                pygame.draw.ellipse(s, c1, (cx + 4, cy - 50, ww, 52))
                pygame.draw.ellipse(s, c2, (cx - int(ww * 0.8) - 4, cy - 4, int(ww * 0.8), 44))
                pygame.draw.ellipse(s, c2, (cx + 4, cy - 4, int(ww * 0.8), 44))
                if wing_scale > 0.6:
                    pygame.draw.circle(s, (255, 250, 220), (cx - ww // 2 - 4, cy - 24), 9)
                    pygame.draw.circle(s, (255, 250, 220), (cx + ww // 2 + 4, cy - 24), 9)
                pygame.draw.ellipse(s, (28, 24, 34), (cx - 7, cy - 34, 14, 66))
                pygame.draw.line(s, (28, 24, 34), (cx - 3, cy - 34), (cx - 18, cy - 56), 3)
                pygame.draw.line(s, (28, 24, 34), (cx + 3, cy - 34), (cx + 18, cy - 56), 3)
            return self.make_tex(_aa_surf(84, 72, fn))

        self.tex["bfly_orange_0"] = make_bfly((255, 132, 24), (255, 185, 40), 1.0)
        self.tex["bfly_orange_1"] = make_bfly((255, 132, 24), (255, 185, 40), 0.42)
        self.tex["bfly_blue_0"] = make_bfly((38, 175, 255), (120, 232, 255), 1.0)
        self.tex["bfly_blue_1"] = make_bfly((38, 175, 255), (120, 232, 255), 0.42)

        # High-contrast Dog Squirrel (vivid blue/yellow canine palette!)
        def sq_fn(s, w, h):
            cy = h // 2
            # Fluffy curled tail
            pygame.draw.ellipse(s, (245, 212, 48), (6, cy - 42, 66, 70))
            pygame.draw.ellipse(s, (255, 242, 140), (16, cy - 32, 42, 44))
            # Body + head
            pygame.draw.ellipse(s, (52, 136, 255), (56, cy - 24, 72, 52))
            pygame.draw.circle(s, (72, 158, 255), (132, cy - 6), 24)
            pygame.draw.circle(s, (245, 212, 48), (124, cy - 28), 11)
            pygame.draw.circle(s, (255, 255, 255), (142, cy - 12), 7)
            pygame.draw.circle(s, (15, 20, 35), (144, cy - 12), 4)
        self.tex["dog_squirrel"] = self.make_tex(_aa_surf(96, 68, sq_fn))

        # Sakura cherry blossom petal
        def petal_fn(s, w, h):
            pygame.draw.ellipse(s, (255, 186, 214, 235), (8, 14, w - 16, h - 28))
            pygame.draw.ellipse(s, (255, 224, 238, 220), (16, 20, w - 34, h - 42))
        self.tex["sakura_petal"] = self.make_tex(_aa_surf(30, 22, petal_fn))

        # Bioluminescent Jellyfish bell
        def jelly_fn(s, w, h):
            pygame.draw.ellipse(s, (34, 211, 238, 135), (10, 12, w - 20, int(h * 0.78)))
            pygame.draw.ellipse(s, (165, 243, 252, 195), (22, 22, w - 44, int(h * 0.45)))
            pygame.draw.rect(s, (0, 0, 0, 0), (0, int(h * 0.56), w, h))
            pygame.draw.ellipse(s, (186, 230, 253, 220), (14, int(h * 0.48), w - 28, 16))
        self.tex["jelly_bell"] = self.make_tex(_aa_surf(96, 84, jelly_fn))

        # Sculpted Lotus Lily Pad
        def lily_fn(s, w, h, lotus=True):
            cx, cy, r = w // 2, h // 2, w // 2 - 12
            pygame.draw.circle(s, (24, 108, 62), (cx, cy), r)
            pygame.draw.circle(s, (42, 146, 84), (cx, cy), r - 8, 6)
            for i in range(8):
                a = i * math.tau / 8
                pygame.draw.line(s, (62, 168, 102, 130), (cx, cy), (int(cx + math.cos(a) * (r - 10)), int(cy + math.sin(a) * (r - 10))), 3)
            # Clean pie notch
            pygame.draw.polygon(s, (0, 0, 0, 0), [(cx, cy), (cx + r + 8, cy - 16), (cx + r + 8, cy + 20)])
            if lotus:
                for p in range(8):
                    a = p * math.tau / 8
                    px, py = int(cx + math.cos(a) * 20), int(cy + math.sin(a) * 20)
                    pygame.draw.circle(s, (252, 152, 196), (px, py), 16)
                for p in range(6):
                    a = p * math.tau / 6 + 0.3
                    px, py = int(cx + math.cos(a) * 11), int(cy + math.sin(a) * 11)
                    pygame.draw.circle(s, (255, 206, 228), (px, py), 11)
                pygame.draw.circle(s, (255, 224, 92), (cx, cy), 10)
        self.tex["lily_lotus"] = self.make_tex(_aa_surf(130, 130, lambda s, w, h: lily_fn(s, w, h, True)))
        self.tex["lily_plain"] = self.make_tex(_aa_surf(100, 100, lambda s, w, h: lily_fn(s, w, h, False)))

        # Iridescent soap bubble for Dog Bubble Pop & Reef bubbles
        def bubble_fn(s, w, h):
            cx, cy, r = w // 2, h // 2, w // 2 - 6
            pygame.draw.circle(s, (110, 215, 255, 58), (cx, cy), r)
            pygame.draw.circle(s, (170, 238, 255, 195), (cx, cy), r, 6)
            pygame.draw.arc(s, (255, 240, 130, 225), (14, 14, w - 28, h - 28), 0.3, 1.5, 6)
            pygame.draw.arc(s, (140, 225, 255, 210), (16, 16, w - 32, h - 32), 3.3, 4.7, 5)
            pygame.draw.ellipse(s, (255, 255, 255, 235), (int(w * 0.23), int(h * 0.19), int(w * 0.22), int(h * 0.14)))
        self.tex["bubble"] = self.make_tex(_aa_surf(128, 128, bubble_fn))

        # Chrome pinball, neon pop-bumpers & sleek tapered metallic-neon flippers
        self.tex["pinball"] = self.make_tex(_shaded_sphere(44, (226, 236, 248), (120, 225, 255), 255, 6))
        self.tex["bumper_cyan"] = self.make_tex(_shaded_sphere(84, (20, 200, 240), (100, 245, 255), 220, 14))
        self.tex["bumper_gold"] = self.make_tex(_shaded_sphere(84, (250, 185, 35), (255, 235, 110), 220, 14))
        self.tex["bumper_pink"] = self.make_tex(_shaded_sphere(84, (240, 55, 145), (255, 130, 195), 220, 14))

        def make_flipper(neon_rgb):
            def fn(s, w, h):
                cy = h // 2
                # Outer soft neon halo
                pygame.draw.polygon(s, (*neon_rgb, 115), [(32, cy - 30), (w - 22, cy - 16), (w - 18, cy + 16), (32, cy + 30)])
                pygame.draw.circle(s, (*neon_rgb, 130), (34, cy), 30)
                pygame.draw.circle(s, (*neon_rgb, 130), (w - 22, cy), 16)
                # Sleek tapered brushed-chrome body
                pygame.draw.polygon(s, (225, 238, 252, 255), [(34, cy - 22), (w - 22, cy - 11), (w - 22, cy + 11), (34, cy + 22)])
                pygame.draw.circle(s, (225, 238, 252, 255), (34, cy), 22)
                pygame.draw.circle(s, (225, 238, 252, 255), (w - 22, cy), 11)
                # Glowing neon core strip & metallic pivot bolt
                pygame.draw.line(s, (*neon_rgb, 255), (42, cy), (w - 28, cy), 10)
                pygame.draw.circle(s, (42, 54, 78, 255), (34, cy), 12)
                pygame.draw.circle(s, (*neon_rgb, 255), (34, cy), 7)
            return self.make_tex(_aa_surf(176, 48, fn))
        self.tex["flipper_cyan"] = make_flipper((34, 211, 238))
        self.tex["flipper_pink"] = make_flipper((244, 63, 140))

    def _load_studio_sprites(self):
        """Overlay crisp Nano Banana studio RGBA sprites onto the GPU texture atlas."""
        sp_dir = ASSETS_DIR / "sprites"
        if not sp_dir.exists():
            return

        def load_sp(fname, size=None):
            p = sp_dir / fname
            if not p.exists():
                return None
            surf = pygame.image.load(str(p))
            if size is not None:
                surf = pygame.transform.smoothscale(surf, size)
            return surf

        def tint_surf(surf, rgb, mult=0.42):
            out = surf.copy()
            overlay = pygame.Surface(out.get_size(), pygame.SRCALPHA)
            overlay.fill((*rgb, int(255 * mult)))
            out.blit(overlay, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            out.blit(surf, (0, 0), special_flags=pygame.BLEND_RGBA_ADD)
            return out

        # Direct studio sprite mappings
        direct = {
            "koi_kohaku": ("koi_kohaku.png", (170, 92)),
            "koi_gold": ("koi_gold.png", (170, 90)),
            "lily_lotus": ("lotus_flower.png", (156, 152)),
            "pet_mouse": ("pet_mouse.png", (128, 86)),
            "bug_beetle": ("bug_emerald.png", (86, 80)),
            "bug_cricket": ("bug_cricket.png", (96, 58)),
            "fish_clown": ("fish_clown.png", (112, 66)),
            "fish_tang": ("fish_tang.png", (118, 69)),
            "leaf_maple": ("leaf_maple.png", (120, 132)),
            "leaf_oak": ("leaf_oak.png", (114, 124)),
            "dog_squirrel": ("dog_squirrel.png", (134, 88)),
            "bowling_pin": ("bowling_pin_art.png", (52, 134)),
            "tennis_ball": ("tennis_ball_art.png", (88, 88)),
            "soccer_ball": ("soccer_ball_art.png", (96, 96)),
            "foosball_blue": ("foosball_blue.png", (102, 146)),
            "foosball_red": ("foosball_red.png", (102, 146)),
            "foosball_bumper": ("foosball_bumper.png", (36, 58)),
            "robot_red_torso": ("robot_red_torso.png", (194, 224)),
            "robot_red_head": ("robot_red_head.png", (152, 176)),
            "robot_red_fist": ("robot_red_fist.png", (224, 104)),
            "robot_blue_torso": ("robot_blue_torso.png", (194, 224)),
            "robot_blue_head": ("robot_blue_head.png", (152, 176)),
            "robot_blue_fist": ("robot_blue_fist.png", (224, 104)),
            "zoo_giraffe": ("zoo_giraffe.png", (210, 280)),
            "zoo_elephant": ("zoo_elephant.png", (265, 188)),
            "zoo_zebra": ("zoo_zebra.png", (200, 162)),
            "zoo_lioness": ("zoo_lioness.png", (225, 126)),
            "zoo_macaw": ("zoo_macaw.png", (186, 200)),
            "zoo_toucan": ("zoo_toucan.png", (162, 142)),
            "zoo_turtle": ("zoo_turtle.png", (215, 128)),
            "zoo_penguin": ("zoo_penguin.png", (120, 200)),
        }
        for key, (fname, sz) in direct.items():
            s = load_sp(fname, sz)
            if s is not None:
                self.tex[key] = self.make_tex(s)

        # Butterfly animated open/half-closed wings from real monarch illustration
        bf = load_sp("butterfly_monarch.png", (104, 72))
        if bf is not None:
            self.tex["bfly_orange_0"] = self.make_tex(bf)
            bf_flap = pygame.transform.smoothscale(bf, (104, 34))
            pad = pygame.Surface((104, 72), pygame.SRCALPHA)
            pad.blit(bf_flap, (0, 19))
            self.tex["bfly_orange_1"] = self.make_tex(pad)
            # Blue morpho variant by swapping R and B channels cleanly!
            arr = pygame.surfarray.array3d(bf).copy()
            alp = pygame.surfarray.array_alpha(bf).copy()
            blue_arr = arr[:, :, [2, 1, 0]]
            bf_blue = pygame.Surface(bf.get_size(), pygame.SRCALPHA)
            pygame.surfarray.blit_array(bf_blue, blue_arr)
            pygame.surfarray.pixels_alpha(bf_blue)[:, :] = alp
            self.tex["bfly_blue_0"] = self.make_tex(bf_blue)
            bf_bflap = pygame.transform.smoothscale(bf_blue, (104, 34))
            pad_b = pygame.Surface((104, 72), pygame.SRCALPHA)
            pad_b.blit(bf_bflap, (0, 19))
            self.tex["bfly_blue_1"] = self.make_tex(pad_b)

        # Studio mole variants (normal, golden royal crown, spiked dark helmet)
        mole = load_sp("mole_art.png", (134, 136))
        if mole is not None:
            self.tex["mole_normal"] = self.make_tex(mole)
            # Golden mole with crisp crown
            gold = mole.copy()
            gold_tint = pygame.Surface(gold.get_size(), pygame.SRCALPHA)
            gold_tint.fill((255, 215, 70, 255))
            gold.blit(gold_tint, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            gold_s = pygame.Surface((134, 152), pygame.SRCALPHA)
            gold_s.blit(gold, (0, 16))
            pygame.draw.polygon(gold_s, (255, 224, 52), [(44, 28), (50, 6), (62, 20), (67, 2), (72, 20), (84, 6), (90, 28)])
            pygame.draw.polygon(gold_s, (255, 250, 185), [(44, 28), (50, 6), (62, 20), (67, 2), (72, 20), (84, 6), (90, 28)], 2)
            self.tex["mole_gold"] = self.make_tex(gold_s)
            # Spiky hazard helmet mole
            spiky_s = pygame.Surface((134, 152), pygame.SRCALPHA)
            spiky_s.blit(mole, (0, 16))
            pygame.draw.ellipse(spiky_s, (45, 52, 68), (22, 12, 90, 46))
            pygame.draw.ellipse(spiky_s, (244, 63, 94), (26, 16, 82, 36), 3)
            for sx in (36, 56, 78, 98):
                pygame.draw.polygon(spiky_s, (244, 63, 94), [(sx - 7, 22), (sx, 2), (sx + 7, 22)])
            self.tex["mole_spiky"] = self.make_tex(spiky_s)

        # Leather boxing focus mitt (red original + cyan JAB & gold HOOK color-shifted editions)
        mitt = load_sp("box_mitt_art.png", (112, 144))
        if mitt is not None:
            self.tex["box_pad_red"] = self.make_tex(mitt)
            arr = pygame.surfarray.array3d(mitt).copy()
            alp = pygame.surfarray.array_alpha(mitt).copy()
            # Cyan edition (shift red leather -> electric cyan)
            cy = arr.copy()
            r_dom = (arr[:, :, 0].astype(np.int16) - arr[:, :, 2].astype(np.int16)) > 35
            cy[:, :, 0] = np.where(r_dom, np.clip(arr[:, :, 2] * 0.7, 0, 255), arr[:, :, 0])
            cy[:, :, 1] = np.where(r_dom, np.clip(arr[:, :, 0] * 0.92, 0, 255), arr[:, :, 1])
            cy[:, :, 2] = np.where(r_dom, np.clip(arr[:, :, 0] * 1.05, 0, 255), arr[:, :, 2])
            s_cy = pygame.Surface(mitt.get_size(), pygame.SRCALPHA)
            pygame.surfarray.blit_array(s_cy, cy.astype(np.uint8))
            pygame.surfarray.pixels_alpha(s_cy)[:, :] = alp
            self.tex["box_pad_cyan"] = self.make_tex(s_cy)
            # Gold edition (shift red leather -> championship gold)
            gd = arr.copy()
            gd[:, :, 0] = np.where(r_dom, np.clip(arr[:, :, 0] * 1.1, 0, 255), arr[:, :, 0])
            gd[:, :, 1] = np.where(r_dom, np.clip(arr[:, :, 0] * 0.84, 0, 255), arr[:, :, 1])
            gd[:, :, 2] = np.where(r_dom, np.clip(arr[:, :, 2] * 0.45, 0, 255), arr[:, :, 2])
            s_gd = pygame.Surface(mitt.get_size(), pygame.SRCALPHA)
            pygame.surfarray.blit_array(s_gd, gd.astype(np.uint8))
            pygame.surfarray.pixels_alpha(s_gd)[:, :] = alp
            self.tex["box_pad_gold"] = self.make_tex(s_gd)

        # Studio illustrated fruits (whole + juicy fresh-cut split L/R halves!)
        for fkey, fname, sz, inner_col in (
            ("watermelon", "fruit_melon_art.png", (98, 104), (242, 48, 76)),
            ("orange", "fruit_orange_art.png", (86, 98), (255, 188, 38)),
        ):
            fs = load_sp(fname, sz)
            if fs is not None:
                self.tex[f"fruit_{fkey}"] = self.make_tex(fs)
                w, h = fs.get_size()
                lh = pygame.Surface((w, h), pygame.SRCALPHA)
                lh.blit(fs, (0, 0), (0, 0, w // 2, h))
                pygame.draw.ellipse(lh, (*inner_col, 245), (w // 2 - 7, int(h * 0.14), 10, int(h * 0.72)))
                rh = pygame.Surface((w, h), pygame.SRCALPHA)
                rh.blit(fs, (w // 2, 0), (w // 2, 0, w - w // 2, h))
                pygame.draw.ellipse(rh, (*inner_col, 245), (w // 2 - 3, int(h * 0.14), 10, int(h * 0.72)))
                self.tex[f"fruit_{fkey}_L"] = self.make_tex(lh)
                self.tex[f"fruit_{fkey}_R"] = self.make_tex(rh)
