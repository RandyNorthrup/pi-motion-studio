#!/usr/bin/env python3
"""Main entry point for Pi 2 Motion Studio Pro (GPU-accelerated SDL2 VideoCore IV)."""

import os
from pathlib import Path
import signal
import subprocess
import threading
import time

# Enable hardware bilinear texture scaling on VideoCore IV BEFORE importing pygame!
os.environ["SDL_RENDER_SCALE_QUALITY"] = "1"
if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")

import numpy as np
import pygame
from pygame._sdl2.video import Texture

from motion_studio.audio import SoundEngine
from motion_studio.auth import AuthManager, load_wifi_info
from motion_studio.gfx import GfxEngine
from motion_studio.qr_util import build_wifi_qr_payload, make_qr_matrix
from motion_studio.scenes.arcade import (
    BugSplatScene,
    FruitSliceScene,
    LaserHeistScene,
    PianoJamScene,
    SynthBeatSlashScene,
    WhackAMoleScene,
)
from motion_studio.scenes.creative import (
    AirDrawScene,
    DrumKitScene,
    make_world_scene_classes,
)
from motion_studio.scenes.pets import (
    CatAutumnLeavesScene,
    CatButterflyScene,
    CatFishScene,
    CatMouseLaserScene,
    DogBallYardScene,
    DogBubbleYardScene,
    DogDigHoleScene,
)
from motion_studio.scenes.sandbox import (
    CosmicGravityScene,
    FluidInkScene,
    WinterAuroraScene,
)
from motion_studio.scenes.sports import (
    AirHockeyScene,
    BowlingScene,
    BoxingScene,
    MarblesScene,
    NeonPinballScene,
    RockEmSockEmScene,
    SoccerScene,
)
from motion_studio.scenes.zen import (
    BioluminescentOceanScene,
    CameraAimScene,
    CoralReefScene,
    RealisticKoiScene,
    SakuraAuroraScene,
    ZenSandScene,
)
from motion_studio.scenes.zoo import (
    ZooArcticScene,
    ZooJungleScene,
    ZooSavannaScene,
)
from motion_studio.vision import (
    SCREEN_H,
    SCREEN_W,
    VisionEngine,
    discover_cameras,
    load_studio_config,
    parse_mode_calibration,
    run_9pt_calibration,
    save_studio_config,
)
from motion_studio.web.server import start_studio_server

# Map each scene ID to its Nano Banana HD arena thumbnail
SCENE_THUMBS = {
    "soccer": "soccer",
    "air_hockey": "air_hockey",
    "rock_em_sock_em": "robot_ring",
    "marbles": "marbles",
    "bowling": "bowling",
    "boxing": "boxing",
    "neon_pinball": "pinball",
    "beat_slash": "synth_tunnel",
    "laser_heist": "museum_vault",
    "fruit_slice": "fruit_dojo",
    "bug_splat": "bug_garden",
    "whack_a_mole": "whack_meadow",
    "piano_jam": "synth_tunnel",
    "camera_aim": "air_hockey",
    "pet_cat_mouse": "pet_hardwood",
    "pet_cat_leaves": "autumn_leaves",
    "pet_cat_fish": "zen_koi",
    "pet_cat_butterfly": "whack_meadow",
    "pet_dog_yard": "pet_dog_yard",
    "pet_dog_bubbles": "pet_dog_yard",
    "pet_dog_dig": "pet_dog_yard",
    "air_draw": "cosmic_nebula",
    "drum_kit": "concert_stage",
    "world_paris": "world_paris",
    "world_rome": "world_rome",
    "world_germany": "world_germany",
    "world_antarctica": "world_antarctica",
    "world_japan": "world_japan",
    "world_mexico": "world_mexico",
    "world_brazil": "world_brazil",
    "world_cartoon": "world_cartoon",
    "fluid_ink": "cosmic_nebula",
    "cosmic_gravity": "cosmic_nebula",
    "winter_aurora": "winter_aurora",
    "zoo_savanna": "zoo_savanna",
    "zoo_jungle": "zoo_jungle",
    "zoo_arctic": "zoo_arctic",
    "zen_koi": "zen_koi",
    "coral_reef": "coral_reef",
    "zen_sand": "zen_koi",
    "zen_ocean": "zen_ocean",
    "zen_sakura": "zen_sakura",
}


class StudioState:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.paused = False

        cfg = load_studio_config()
        cams = discover_cameras()
        self.detected_cameras = cams
        self.setup_complete = bool(cfg.get("setup_complete", False))

        # Auto-assign Dual Webcams by stable USB hardware path (Cam 0 -> Projection, Cam 1 -> Player/EyeToy)
        saved_screen = cfg.get("screen_cam_id", "")
        saved_player = cfg.get("player_cam_id", "")
        cam_ids = [c["id"] for c in cams]
        if saved_screen in cam_ids:
            self.screen_cam_id = saved_screen
        else:
            self.screen_cam_id = cam_ids[0] if cam_ids else ""
        if saved_player in cam_ids:
            self.player_cam_id = saved_player
        else:
            self.player_cam_id = cam_ids[1] if len(cam_ids) >= 2 else self.screen_cam_id
        self.active_cam_id = self.screen_cam_id

        # Persist auto-discovered camera binding
        if cams and (cfg.get("screen_cam_id") != self.screen_cam_id or cfg.get("player_cam_id") != self.player_cam_id):
            cfg["screen_cam_id"] = self.screen_cam_id
            cfg["player_cam_id"] = self.player_cam_id
            save_studio_config(cfg)

        self.scene_id = "soccer"
        self.play_mode = "1p"         # 1p | 2p (1P vs CPU or 2P Versus Left vs Right)
        self.cam_exposure = "auto"    # auto | monitor (anti-glare exposure lock)
        self.view_mode = cfg.get("view_mode", "wall")  # wall | floor | mirror
        if self.view_mode not in ("wall", "floor", "mirror"):
            self.view_mode = "wall"
        self.track_mode = "motion"    # motion | bright
        self.screen_scale = "small"   # small | medium | huge
        self.threshold = 30
        self.bright_threshold = 225
        self.min_area = 44
        self.smoothing = 30
        self.game_speed = 1.0
        self.mirror_alpha = 38
        self.flip_h = True
        self.floor_rotate_180 = bool(cfg.get("floor_rotate_180", False))
        # Disable motion aura ring in Wall/Floor projection so camera never self-triggers ghosts
        self.show_aura = self.view_mode == "mirror"
        self.minimal_hud = False
        self.show_grid = False
        # QR connect overlay is toggleable on demand from Admin UI (or 'I' key) so it never blocks gameplay
        self.show_qr_overlay = False
        self.audio_on = True

        self.calibrations = {}
        for m in ("wall", "floor"):
            H, q, st = parse_mode_calibration(cfg, m)
            if H is not None:
                self.calibrations[m] = (H, q, st)

        if self.view_mode in self.calibrations:
            self.homography, self.cam_quad, self.calib_status = self.calibrations[self.view_mode]
        else:
            self.homography, self.cam_quad = None, None
            self.calib_status = (
                "EyeToy Mirror (player-facing camera)"
                if self.view_mode == "mirror"
                else "Not calibrated (using full frame)"
            )

        self.calibrating = False
        self.calib_request = False

        self.toast_text = "MOTION STUDIO PRO  •  SCAN QR TO CONNECT"
        self.toast_color = (52, 211, 153)
        self.toast_until = time.monotonic() + 3.5

        self.latest_cam_bgr = None
        self.latest_mirror_rgb = None
        self.latest_mask = None
        self.latest_flow = None
        self.latest_blobs = []
        self.latest_dyn_mask = None
        self.debug_jpeg = b""
        self.last_web_activity = time.monotonic()
        self.cam_fps = 0.0
        self.game_fps = 0.0

        self.score = 0
        self.combo = 0
        self.best = 0
        self.temp_str = "n/a"
        self.power_ok = True
        self.reset_scene_req = False
        self.clear_canvas_req = False

    def set_toast(self, text, color=(34, 211, 238), dur=2.2):
        self.toast_text = text
        self.toast_color = color
        self.toast_until = time.monotonic() + dur


class TelemetryWorker(threading.Thread):
    def __init__(self, state: StudioState):
        super().__init__(daemon=True)
        self.state = state

    def run(self):
        while self.state.running:
            temp_s = "n/a"
            pwr_ok = True
            try:
                raw = Path("/sys/class/thermal/thermal_zone0/temp").read_text(encoding="utf-8").strip()
                temp_s = f"{int(raw) / 1000.0:.1f} C"
            except Exception:
                pass
            try:
                out = subprocess.check_output(["vcgencmd", "get_throttled"], timeout=1).decode().strip()
                if "=" in out:
                    pwr_ok = (int(out.split("=")[1], 16) & 0x5) == 0
            except Exception:
                pass
            with self.state.lock:
                self.state.temp_str = temp_s
                self.state.power_ok = pwr_ok
            time.sleep(3.0)


def _qr_to_gpu_tex(gfx: GfxEngine, payload: str, target_px: int = 196):
    mat = make_qr_matrix(payload)
    if mat is None:
        return None
    h, w = mat.shape
    scale = max(2, target_px // max(1, w))
    img = np.where(mat, 14, 255).astype(np.uint8)
    big = np.repeat(np.repeat(img, scale, axis=0), scale, axis=1)
    rgb = np.stack([big, big, big], axis=-1)
    surf = pygame.image.frombytes(rgb.tobytes(), (rgb.shape[1], rgb.shape[0]), "RGB")
    tex = Texture.from_surface(gfx.ren, surf)
    return tex


def draw_qr_connect_overlay(gfx: GfxEngine, qr_wifi_tex, qr_url_tex, wifi: dict, admin_hint: str | None):
    """Draw a clean floating glassmorphic Wi-Fi & Portal QR connect card on HDMI output."""
    cw, ch = 560, 315 if admin_hint else 278
    x = SCREEN_W - cw - 26
    y = SCREEN_H - ch - 26
    gfx.draw_rect(x, y, cw, ch, (8, 13, 26, 236))
    gfx.draw_rect_outline(x, y, cw, ch, (34, 211, 238, 220))
    gfx.draw_rect(x, y, cw, 3, (34, 211, 238, 255))

    gfx.draw_text("CONNECT PHONE OR TABLET", x + 18, y + 12, "md", (248, 250, 252))
    gfx.draw_text("Scan Wi-Fi QR -> Captive Portal opens automatically", x + 18, y + 38, "sm", (148, 163, 184), shadow=False)

    qsize = 166
    q1x = x + 24
    qy = y + 66
    if qr_wifi_tex is not None:
        gfx.draw_rect(q1x - 4, qy - 4, qsize + 8, qsize + 8, (255, 255, 255, 255))
        qr_wifi_tex.draw(dstrect=(q1x, qy, qsize, qsize))
        gfx.draw_text(f"1. Wi-Fi: {wifi['ssid']}", q1x + qsize * 0.5, qy + qsize + 8, "sm", (52, 211, 153), "center", shadow=False)

    q2x = x + 218
    if qr_url_tex is not None:
        gfx.draw_rect(q2x - 4, qy - 4, qsize + 8, qsize + 8, (255, 255, 255, 255))
        qr_url_tex.draw(dstrect=(q2x, qy, qsize, qsize))
        url_lbl = wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]
        gfx.draw_text(f"2. {url_lbl.replace('http://', '')}", q2x + qsize * 0.5, qy + qsize + 8, "sm", (56, 189, 248), "center", shadow=False)

    # Connection info column on right
    ix = x + 402
    gfx.draw_text("WI-FI", ix, qy + 6, "sm", (148, 163, 184), shadow=False)
    gfx.draw_text(wifi["ssid"], ix, qy + 24, "sm", (248, 250, 252))
    if wifi.get("password"):
        gfx.draw_text("PASS", ix, qy + 56, "sm", (148, 163, 184), shadow=False)
        gfx.draw_text(wifi["password"], ix, qy + 74, "sm", (52, 211, 153))
    gfx.draw_text("PORTAL", ix, qy + 108, "sm", (148, 163, 184), shadow=False)
    portal_short = (wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]).replace("http://", "")
    gfx.draw_text(portal_short, ix, qy + 126, "sm", (56, 189, 248))

    if admin_hint:
        gfx.draw_rect(x + 18, y + ch - 42, cw - 36, 30, (30, 41, 59, 240))
        gfx.draw_rect_outline(x + 18, y + ch - 42, cw - 36, 30, (251, 191, 36, 200))
        gfx.draw_text(f"FIRST-BOOT ADMIN PASSWORD:  {admin_hint}", x + cw * 0.5, y + ch - 35, "sm", (251, 191, 36), "center", shadow=False)


def main():
    state = StudioState()
    auth = AuthManager()

    def on_sig(signum, frame):
        state.running = False

    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGTERM, on_sig)

    gfx = GfxEngine()
    sound = SoundEngine(enabled=state.audio_on)

    scene_classes = [
        # Sports (7)
        SoccerScene, AirHockeyScene, RockEmSockEmScene, MarblesScene, BowlingScene, BoxingScene, NeonPinballScene,
        # Arcade & Rhythm (6)
        SynthBeatSlashScene, LaserHeistScene, FruitSliceScene, BugSplatScene, WhackAMoleScene, CameraAimScene,
        # Music, Drawing & Sandboxes (6)
        DrumKitScene, PianoJamScene, AirDrawScene, FluidInkScene, CosmicGravityScene, WinterAuroraScene,
        # World Stage & Cartoon Teleport (8)
        *make_world_scene_classes(),
        # Pets — Cats & Dogs (7)
        CatMouseLaserScene, CatAutumnLeavesScene, CatFishScene, CatButterflyScene,
        DogBallYardScene, DogBubbleYardScene, DogDigHoleScene,
        # Interactive Zoo Habitats, Aquarium & Soothing Zen (8)
        CoralReefScene, ZooSavannaScene, ZooJungleScene, ZooArcticScene,
        RealisticKoiScene, ZenSandScene, BioluminescentOceanScene, SakuraAuroraScene,
    ]
    scenes = {cls.id: cls(gfx, sound) for cls in scene_classes}
    catalog = [
        {
            "id": sc.id,
            "name": sc.name,
            "category": sc.category,
            "accent": list(sc.accent),
            "uses_score": sc.uses_score,
            "description": sc.description,
            "thumb": f"/thumb/{SCENE_THUMBS.get(sc.id, 'soccer')}.jpg",
        }
        for sc in scenes.values()
    ]

    vision = VisionEngine(state)
    vision.start()
    TelemetryWorker(state).start()
    srv = start_studio_server(state, catalog, auth, vision=vision, port=8080)

    # Pre-render on-screen Wi-Fi + Portal QR textures
    wifi_info = load_wifi_info()
    qr_wifi_tex = _qr_to_gpu_tex(gfx, build_wifi_qr_payload(wifi_info["ssid"], wifi_info.get("password", "")), 166)
    qr_url = wifi_info["portal_url"] if wifi_info.get("ap_enabled") else wifi_info["eth_url"]
    qr_url_tex = _qr_to_gpu_tex(gfx, qr_url, 166)

    clock = pygame.time.Clock()
    fps_frames = 0
    fps_t0 = time.monotonic()

    while state.running:
        dt_raw = min(0.05, clock.tick(60) / 1000.0)
        now = time.monotonic()
        gfx.pump_events(state)

        with state.lock:
            do_calib = state.calib_request
            state.calib_request = False
            do_reset = state.reset_scene_req
            state.reset_scene_req = False
            do_clear = state.clear_canvas_req
            state.clear_canvas_req = False

            scene_id = state.scene_id
            paused = state.paused
            speed_mult = state.game_speed
            minimal_hud = state.minimal_hud
            show_grid = state.show_grid
            show_qr = state.show_qr_overlay
            sound.enabled = state.audio_on
            blobs = list(state.latest_blobs)
            flow = state.latest_flow
            mirror_rgb = state.latest_mirror_rgb
            toast_text = state.toast_text
            toast_color = state.toast_color
            toast_until = state.toast_until
            cfps = int(state.cam_fps)
            gfps = int(state.game_fps)

        if do_calib:
            run_9pt_calibration(gfx, state)
            continue

        sc = scenes[scene_id]
        if do_reset:
            sc.reset()
        if do_clear:
            sc.clear_canvas()

        dt = 0.0 if paused else dt_raw * speed_mult
        sc.update(dt, now, blobs, flow, state)

        with state.lock:
            state.score = sc.score
            state.combo = sc.combo
            state.best = sc.best

        gfx.ren.draw_color = (6, 9, 18, 255)
        gfx.ren.clear()
        gfx.begin_scene_draw()
        sc.draw(now, blobs, mirror_rgb, state)
        dyn_mask = gfx.end_scene_draw()
        with state.lock:
            state.latest_dyn_mask = dyn_mask

        if show_grid:
            gfx.draw_alignment_grid(blobs)

        if not minimal_hud:
            mode_colors = {"mirror": (244, 114, 182), "floor": (52, 211, 153), "wall": sc.accent}
            border_c = mode_colors.get(state.view_mode, sc.accent)
            gfx.draw_rect(0, 0, SCREEN_W, 54, (8, 12, 24, 215))
            gfx.draw_rect(0, 53, SCREEN_W, 2, (*border_c, 255))

            left_txt = f"SCORE {sc.score}" if sc.uses_score else sc.name.upper()
            lw, _ = gfx.draw_text(left_txt, 18, 9, "lg", (248, 250, 252))

            mode_lbl = {"mirror": "EYETOY MIRROR", "floor": "FLOOR MODE", "wall": "WALL / SCREEN"}.get(
                state.view_mode, "WALL MODE"
            )
            bx = max(230, lw + 36)
            gfx.draw_rect(bx, 12, 162, 28, (20, 30, 50, 235))
            gfx.draw_rect_outline(bx, 12, 162, 28, (*border_c, 255))
            gfx.draw_text(mode_lbl, bx + 81, 17, "sm", border_c, "center", shadow=False)

            if sc.uses_score and sc.combo >= 2:
                mult = min(5, 1 + sc.combo // 3)
                gfx.draw_text(f"x{mult} COMBO", bx + 180, 14, "md", (251, 191, 36))

            url_hint = wifi_info["portal_url"] if wifi_info.get("ap_enabled") else wifi_info["eth_url"]
            right_txt = f"{sc.name.upper()}  |  {gfps}/{cfps} FPS  |  Wi-Fi: {wifi_info['ssid']} ({url_hint.replace('http://', '')})"
            gfx.draw_text(right_txt, SCREEN_W - 18, 17, "sm", (170, 195, 222), "right")

        if show_qr:
            draw_qr_connect_overlay(gfx, qr_wifi_tex, qr_url_tex, wifi_info, auth.first_boot_admin_password)

        if now < toast_until and toast_text and not show_qr:
            tw = max(320, len(toast_text) * 14 + 54)
            bx = SCREEN_W * 0.5 - tw * 0.5
            by = SCREEN_H - 72
            gfx.draw_rect(bx, by, tw, 44, (10, 16, 30, 230))
            gfx.draw_rect_outline(bx, by, tw, 44, (*toast_color, 255))
            gfx.draw_text(toast_text, SCREEN_W * 0.5, by + 10, "md", (255, 255, 255), "center")

        if paused:
            gfx.draw_rect(SCREEN_W * 0.5 - 120, SCREEN_H * 0.5 - 38, 240, 76, (10, 16, 30, 235))
            gfx.draw_rect_outline(SCREEN_W * 0.5 - 120, SCREEN_H * 0.5 - 38, 240, 76, (251, 191, 36, 255))
            gfx.draw_text("PAUSED", SCREEN_W * 0.5, SCREEN_H * 0.5 - 18, "lg", (251, 191, 36), "center")

        gfx.ren.present()

        fps_frames += 1
        if now - fps_t0 >= 1.0:
            with state.lock:
                state.game_fps = fps_frames / (now - fps_t0)
            fps_frames = 0
            fps_t0 = now

    srv.shutdown()
    pygame.quit()


if __name__ == "__main__":
    main()
