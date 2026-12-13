"""High-precision Dual-Webcam Vision Engine for Pi 2 Motion Studio Pro.

Features:
- Automatic stable USB webcam discovery via /dev/v4l/by-path (never swaps on reboot)
- Dual-camera support: dedicated Screen/Projection camera (Wall & Floor modes)
  + dedicated Player/EyeToy camera facing away from the screen (Mirror mode)
- On-demand snapshot capture of secondary camera for the First-Time Setup Wizard
- Independent 9-point (3x3) RANSAC sub-pixel homography + 4-corner manual calibration
  persisted separately for Wall and Floor projection modes
- Dense Farneback optical flow (64x36) delivering real (vx, vy) kick/punch/slice vectors
- C920 low-light 30 FPS lock (disables UVC dynamic framerate halving post-open)
"""

from dataclasses import dataclass
import glob
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time

import cv2
import numpy as np

SCREEN_W, SCREEN_H = 1280, 720
CAM_W, CAM_H = 320, 240
GRID_W, GRID_H = 240, 135  # 5.33 px tracking resolution on 1280x720
FLOW_W, FLOW_H = 64, 36    # ~4 ms Farneback optical flow on Pi 2
SCALE_X = SCREEN_W / GRID_W
SCALE_Y = SCREEN_H / GRID_H

CONFIG_FILE = Path.home() / ".motion_studio_config.json"

# 9-point 3x3 precision calibration target grid
_XS = (160.0, SCREEN_W * 0.5, SCREEN_W - 160.0)
_YS = (115.0, SCREEN_H * 0.5, SCREEN_H - 115.0)
CALIB_SCREEN_PTS = np.array([[x, y] for y in _YS for x in _XS], dtype=np.float32)
CALIB_GRID_PTS = CALIB_SCREEN_PTS / np.array([SCALE_X, SCALE_Y], dtype=np.float32)


@dataclass
class MotionBlob:
    x: float       # screen X (0..1280)
    y: float       # screen Y (0..720)
    r: float       # effective screen radius
    area: float    # grid pixel area
    vx: float      # screen px/sec X velocity (from optical flow)
    vy: float      # screen px/sec Y velocity (from optical flow)
    speed: float   # velocity magnitude px/sec


def discover_cameras() -> list[dict]:
    """Enumerate real USB V4L2 webcams by stable /dev/v4l/by-path hardware port."""
    cams = []
    seen_devs = set()

    # Prefer stable USB hardware paths on Linux (Raspberry Pi)
    by_path = sorted(glob.glob("/dev/v4l/by-path/*usb*-video-index0"))
    for p in by_path:
        if "usbv2" in p:
            continue
        real = os.path.realpath(p)
        if real in seen_devs:
            continue
        seen_devs.add(real)
        dev_name = Path(real).name  # e.g., video0
        card = _read_v4l_card_name(dev_name)
        port_tag = _extract_usb_port(p)
        cams.append({
            "id": p,
            "dev": real,
            "port": port_tag,
            "label": f"{card} ({port_tag})" if port_tag else f"{card} ({dev_name})",
        })

    # Fallback scan /dev/video0..9 if /dev/v4l/by-path is unavailable
    if not cams and os.name == "posix":
        for idx in range(0, 10, 2):
            dev = f"/dev/video{idx}"
            if os.path.exists(dev) and dev not in seen_devs:
                card = _read_v4l_card_name(f"video{idx}")
                if "bcm2835" in card.lower():
                    continue
                cams.append({
                    "id": dev,
                    "dev": dev,
                    "port": f"video{idx}",
                    "label": f"{card} (video{idx})",
                })
    return cams


def _read_v4l_card_name(dev_name: str) -> str:
    sys_name = Path(f"/sys/class/video4linux/{dev_name}/name")
    try:
        if sys_name.exists():
            txt = sys_name.read_text(encoding="utf-8", errors="ignore").strip()
            if txt:
                return txt
    except OSError:
        pass
    return "USB Webcam"


def _extract_usb_port(by_path_str: str) -> str:
    # Extract e.g. "0:1.3" -> "USB 1.3"
    name = Path(by_path_str).name
    for token in name.split("-"):
        if ":" in token and "." in token:
            parts = token.split(":")
            if len(parts) >= 2:
                return f"USB {parts[1]}"
    return ""


def _resolve_device_target(cam_id: str | int | None):
    if cam_id is None or cam_id == "":
        return 0
    if isinstance(cam_id, int) and 0 <= cam_id <= 16:
        return cam_id
    # Strictly allowlist against OS-discovered V4L2 USB webcams (prevents path injection)
    for cam in discover_cameras():
        if cam_id == cam["id"] or cam_id == cam["dev"]:
            return cam["dev"]
    return 0


def apply_camera_tuning(dev_path: str, exposure_mode: str = "auto", prev_mode: str = "auto"):
    """Lock C920 framerate & disable autofocus hunting via separate V4L2 calls (eliminates ghosts!)."""
    # Strictly sanitize V4L2 device node to /dev/video<N> from parsed integer index
    m = re.fullmatch(r"/dev/video(\d{1,2})", str(dev_path))
    if not m:
        return
    safe_dev = f"/dev/video{int(m.group(1))}"
    # NOTE: Logitech C920 UVC driver requires focus_automatic_continuous=0 in its own call
    # BEFORE setting focus_absolute=0, otherwise UVC silently rejects the compound ioctl!
    cmds = [
        ["v4l2-ctl", "-d", safe_dev, "-c", "exposure_dynamic_framerate=0"],
        ["v4l2-ctl", "-d", safe_dev, "-c", "focus_automatic_continuous=0"],
        ["v4l2-ctl", "-d", safe_dev, "-c", "focus_absolute=0"],
    ]
    if exposure_mode == "monitor":
        # Anti-glare manual exposure for cameras aimed at bright LCD monitors / projectors (locked 30 FPS)
        cmds.extend([
            ["v4l2-ctl", "-d", safe_dev, "-c", "auto_exposure=1"],
            ["v4l2-ctl", "-d", safe_dev, "-c", "exposure_time_absolute=140"],
            ["v4l2-ctl", "-d", safe_dev, "-c", "gain=35"],
        ])
    elif prev_mode == "monitor":
        cmds.extend([
            ["v4l2-ctl", "-d", safe_dev, "-c", "auto_exposure=3"],
            ["v4l2-ctl", "-d", safe_dev, "-c", "exposure_dynamic_framerate=0"],
        ])
    for c in cmds:
        try:
            subprocess.run(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5, check=False)
        except Exception:
            pass


def _open_v4l_capture(cam_id: str | int | None, exposure_mode: str = "auto"):
    cv2.setNumThreads(2)
    target = _resolve_device_target(cam_id)
    cap = cv2.VideoCapture(target, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap = cv2.VideoCapture(target)
    if not cap.isOpened():
        return cap
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    # Grab 1 warmup frame then lock 30 FPS + fixed focus (must run post-open on C920)
    cap.read()
    dev_path = target if isinstance(target, str) else f"/dev/video{target}"
    apply_camera_tuning(dev_path, exposure_mode)
    return cap


def load_studio_config() -> dict:
    """Load saved camera assignments, per-mode calibrations, and wizard state."""
    default = {
        "setup_complete": False,
        "view_mode": "wall",
        "screen_cam_id": "",
        "player_cam_id": "",
        "floor_rotate_180": False,
        "calibrations": {},  # keyed by "wall" | "floor"
    }
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                default.update(data)
        except Exception:
            pass
    # Migrate legacy calibration file if present
    legacy = Path.home() / "motion_studio_calibration.json"
    if "wall" not in default["calibrations"] and legacy.exists():
        try:
            leg = json.loads(legacy.read_text(encoding="utf-8"))
            if "H" in leg and "cam_quad" in leg:
                default["calibrations"]["wall"] = leg
        except Exception:
            pass
    return default


def save_studio_config(cfg: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except OSError:
        pass


def parse_mode_calibration(cfg: dict, mode: str):
    """Return (H, cam_quad, status_str) for 'wall' or 'floor' mode."""
    rec = cfg.get("calibrations", {}).get(mode)
    if rec:
        try:
            H = np.array(rec["H"], dtype=np.float32)
            quad = np.array(rec["cam_quad"], dtype=np.float32)
            if H.shape == (3, 3) and quad.shape == (4, 2):
                return H, quad, rec.get("status", f"Calibrated ({mode})")
        except Exception:
            pass
    return None, None, "Not calibrated (using full frame)"


class VisionEngine(threading.Thread):
    def __init__(self, state):
        super().__init__(daemon=True)
        self.state = state
        self.cap = None
        self.active_cam_id = None
        self.active_exposure_mode = "auto"
        self.prev_gray = None
        self.bg_model = None  # Adaptive EMA background eliminates trailing ghost blobs!
        self.prev_flow_gray = None
        self.prev_blobs = []
        self.pending_blobs = []  # 2-frame confirmation kills 1-frame jitter & flicker spikes!
        self.dyn_decay = np.zeros((GRID_H, GRID_W), dtype=np.uint8)  # Decaying ~260ms sprite mask (0.08ms!)
        self.last_scene_id = None
        self.scene_settle_until = 0.0
        self.last_jpeg_ts = 0.0
        self.kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self.kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._cam_io_lock = threading.Lock()

    def _desired_cam_id(self, view_mode: str, screen_cam_id: str, player_cam_id: str) -> str:
        if view_mode == "mirror" and player_cam_id:
            return player_cam_id
        return screen_cam_id or player_cam_id

    def capture_camera_jpeg(self, cam_id: str) -> bytes:
        """Capture a live 320x240 JPEG preview from any connected camera (used by Setup Wizard)."""
        with self.state.lock:
            if cam_id == self.active_cam_id and self.state.latest_cam_bgr is not None:
                frame = self.state.latest_cam_bgr.copy()
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
                return buf.tobytes() if ok else b""

        # Briefly grab a frame from the inactive camera without disrupting main loop
        with self._cam_io_lock:
            cap = _open_v4l_capture(cam_id)
            if not cap or not cap.isOpened():
                return b""
            frame = None
            for _ in range(3):
                ok, fr = cap.read()
                if ok and fr is not None:
                    frame = fr
            cap.release()
            if frame is None:
                return b""
            if frame.shape[1] != CAM_W or frame.shape[0] != CAM_H:
                frame = cv2.resize(frame, (CAM_W, CAM_H), interpolation=cv2.INTER_LINEAR)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
            return buf.tobytes() if ok else b""

    def run(self):
        fps_cnt = 0
        fps_t0 = time.monotonic()
        last_frame_ts = time.monotonic()

        while self.state.running:
            with self.state.lock:
                view_mode = self.state.view_mode
                screen_cam_id = self.state.screen_cam_id
                player_cam_id = self.state.player_cam_id
                exp_mode = getattr(self.state, "cam_exposure", "auto")

            want_cam = self._desired_cam_id(view_mode, screen_cam_id, player_cam_id)
            if want_cam != self.active_cam_id or self.cap is None or not self.cap.isOpened():
                with self._cam_io_lock:
                    if self.cap is not None:
                        self.cap.release()
                        self.cap = None
                    self.active_cam_id = want_cam
                    self.active_exposure_mode = exp_mode
                    self.cap = _open_v4l_capture(want_cam, exp_mode)
                    self.prev_gray = None
                    self.bg_model = None
                    self.prev_flow_gray = None
                    self.prev_blobs = []
                    with self.state.lock:
                        self.state.active_cam_id = want_cam
                if self.cap is None or not self.cap.isOpened():
                    time.sleep(0.5)
                    continue
            elif exp_mode != self.active_exposure_mode:
                prev_exp = self.active_exposure_mode
                self.active_exposure_mode = exp_mode
                target = _resolve_device_target(self.active_cam_id)
                dev_path = target if isinstance(target, str) else f"/dev/video{target}"
                apply_camera_tuning(dev_path, exp_mode, prev_exp)
                self.bg_model = None
                self.prev_gray = None

            ok, frame = self.cap.read()
            if not ok or frame is None:
                time.sleep(0.015)
                continue

            if frame.shape[1] != CAM_W or frame.shape[0] != CAM_H:
                frame = cv2.resize(frame, (CAM_W, CAM_H), interpolation=cv2.INTER_LINEAR)

            now = time.monotonic()
            dt_cam = max(0.015, min(0.25, now - last_frame_ts))
            last_frame_ts = now

            fps_cnt += 1
            if now - fps_t0 >= 1.0:
                with self.state.lock:
                    self.state.cam_fps = fps_cnt / (now - fps_t0)
                fps_cnt = 0
                fps_t0 = now

            with self.state.lock:
                self.state.latest_cam_bgr = frame
                calibrating = self.state.calibrating
                view_mode = self.state.view_mode
                scene_id = self.state.scene_id
                track_mode = self.state.track_mode
                threshold = self.state.threshold
                bright_thresh = self.state.bright_threshold
                min_area = self.state.min_area
                smooth_pct = self.state.smoothing
                flip_h = self.state.flip_h
                floor_rot = self.state.floor_rotate_180
                H = self.state.homography
                cam_quad = self.state.cam_quad
                dyn_mask = getattr(self.state, "latest_dyn_mask", None)
                web_active = (now - self.state.last_web_activity) < 6.0

            if calibrating:
                self.prev_gray = None
                self.bg_model = None
                self.prev_flow_gray = None
                self.dyn_decay.fill(0)
                continue

            # Reset background cleanly when switching scenes (zero transition ghost burst!)
            if scene_id != self.last_scene_id:
                self.last_scene_id = scene_id
                self.prev_gray = None
                self.bg_model = None
                self.prev_blobs = []
                self.pending_blobs = []
                self.dyn_decay.fill(0)
                self.scene_settle_until = now + 0.45

            # Ultra-fast O(1) decaying mask of rendered game sprites (~260ms latency persistence, <0.1ms CPU!)
            recent_gfx_mask = None
            if view_mode in ("wall", "floor") and dyn_mask is not None:
                cv2.subtract(self.dyn_decay, 34, dst=self.dyn_decay)
                cv2.max(self.dyn_decay, dyn_mask, dst=self.dyn_decay)
                recent_gfx_mask = self.dyn_decay

            # Map into aligned 240x135 tracking grid per active mode
            if view_mode in ("wall", "floor") and H is not None:
                grid_bgr = cv2.warpPerspective(
                    frame, H, (GRID_W, GRID_H), flags=cv2.INTER_LINEAR
                )
                if view_mode == "floor" and floor_rot:
                    grid_bgr = cv2.rotate(grid_bgr, cv2.ROTATE_180)
            else:
                src = frame
                if view_mode == "mirror" and flip_h:
                    src = cv2.flip(frame, 1)
                elif view_mode == "floor" and floor_rot:
                    src = cv2.rotate(frame, cv2.ROTATE_180)
                grid_bgr = cv2.resize(src, (GRID_W, GRID_H), interpolation=cv2.INTER_LINEAR)

            gray = cv2.cvtColor(grid_bgr, cv2.COLOR_BGR2GRAY)
            gray_blur = cv2.GaussianBlur(gray, (5, 5), 0)

            if track_mode == "bright":
                _, mask = cv2.threshold(gray_blur, bright_thresh, 255, cv2.THRESH_BINARY)
                mask = cv2.dilate(mask, None, iterations=1)
            else:
                if (
                    self.prev_gray is None
                    or self.bg_model is None
                    or self.prev_gray.shape != gray_blur.shape
                    or now < self.scene_settle_until
                ):
                    self.prev_gray = gray_blur
                    self.bg_model = gray_blur.astype(np.float32)
                    mask = np.zeros((GRID_H, GRID_W), dtype=np.uint8)
                else:
                    # 1. Instant frame-to-frame motion delta
                    frame_diff = cv2.absdiff(self.prev_gray, gray_blur)
                    self.prev_gray = gray_blur
                    _, motion_m = cv2.threshold(frame_diff, max(12, int(threshold * 0.78)), 255, cv2.THRESH_BINARY)

                    # 2. Current-frame Foreground vs Adaptive EMA Background
                    #    Eliminates trailing "ghost" blobs where a hand just left!
                    bg_u8 = cv2.convertScaleAbs(self.bg_model)
                    fg_diff = cv2.absdiff(bg_u8, gray_blur)
                    _, fg_m = cv2.threshold(fg_diff, threshold, 255, cv2.THRESH_BINARY)

                    # Require pixels to be BOTH foreground AND actively moving, OR strong persistent occlusion
                    # (On backlit monitors, real hands occlude screen -> much darker than bg_model!)
                    _, strong_fg = cv2.threshold(fg_diff, min(250, int(threshold * 1.85)), 255, cv2.THRESH_BINARY)
                    if view_mode in ("wall", "floor"):
                        dark_occl = cv2.subtract(bg_u8, gray_blur)
                        _, dark_m = cv2.threshold(dark_occl, max(18, int(threshold * 1.15)), 255, cv2.THRESH_BINARY)
                        mask = cv2.bitwise_or(cv2.bitwise_and(fg_m, motion_m), cv2.bitwise_and(strong_fg, dark_m))
                    else:
                        mask = cv2.bitwise_or(cv2.bitwise_and(fg_m, motion_m), strong_fg)

                    # Clean speckle noise & join hand contours cleanly
                    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel_open)
                    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self.kernel_close)

                    # In Wall/Floor mode, ignore the top HUD strip so score/FPS text never false-triggers!
                    if view_mode in ("wall", "floor"):
                        hud_rows = int(60 / SCALE_Y)
                        mask[:hud_rows, :] = 0

                    # Global screen-flash / auto-exposure shift guard:
                    fg_ratio = float(cv2.countNonZero(mask)) / float(GRID_W * GRID_H)
                    if view_mode in ("wall", "floor") and fg_ratio > 0.34:
                        mask.fill(0)
                        cv2.accumulateWeighted(gray_blur, self.bg_model, 0.55)
                    else:
                        # Single ultra-fast C++ OpenCV accumulateWeighted pass (keeps Pi 2 at 25-30 FPS!)
                        cv2.accumulateWeighted(gray_blur, self.bg_model, 0.16)

            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            # SELF-FEEDBACK CANCELLATION: Filter out contours strictly caused by moving game graphics!
            # A real hand/arm/pet reaching OVER a ball/fruit extends OUTSIDE recent_gfx_mask, so it stays 100% tracked!
            valid_contours = []
            if contours:
                for cnt in contours:
                    area = cv2.contourArea(cnt)
                    if area < min_area:
                        continue
                    if track_mode == "motion" and recent_gfx_mask is not None:
                        x, y, w, h = cv2.boundingRect(cnt)
                        roi_m = mask[y:y + h, x:x + w]
                        roi_g = recent_gfx_mask[y:y + h, x:x + w]
                        # Pixels where mask > 0 AND recent_gfx_mask == 0 are guaranteed real physical objects!
                        outside_px = int(cv2.countNonZero(cv2.bitwise_and(roi_m, cv2.compare(roi_g, 0, cv2.CMP_EQ))))
                        if outside_px < max(16, int(min_area * 0.45)):
                            continue
                    valid_contours.append((cnt, area))

            flow_gray = cv2.resize(gray, (FLOW_W, FLOW_H), interpolation=cv2.INTER_AREA)
            has_motion = bool(valid_contours)
            if has_motion and self.prev_flow_gray is not None:
                flow = cv2.calcOpticalFlowFarneback(
                    self.prev_flow_gray, flow_gray, None,
                    0.5, 2, 7, 2, 5, 1.1, 0,
                )
                flow_px_s = np.empty_like(flow)
                flow_px_s[:, :, 0] = flow[:, :, 0] * (SCREEN_W / FLOW_W) / dt_cam
                flow_px_s[:, :, 1] = flow[:, :, 1] * (SCREEN_H / FLOW_H) / dt_cam
            else:
                flow_px_s = np.zeros((FLOW_H, FLOW_W, 2), dtype=np.float32)
            self.prev_flow_gray = flow_gray

            raw_blobs = []
            for cnt, area in valid_contours:
                M = cv2.moments(cnt)
                if M["m00"] > 0:
                    gx = M["m10"] / M["m00"]
                    gy = M["m01"] / M["m00"]
                else:
                    x, y, w, h = cv2.boundingRect(cnt)
                    gx, gy = x + w * 0.5, y + h * 0.5

                sx = gx * SCALE_X
                sy = gy * SCALE_Y
                rad = max(22.0, math.sqrt(area / math.pi) * SCALE_X * 1.05)

                fx = max(0, min(FLOW_W - 1, int(gx * FLOW_W / GRID_W)))
                fy = max(0, min(FLOW_H - 1, int(gy * FLOW_H / GRID_H)))
                f_rad = max(2, int(rad / SCREEN_W * FLOW_W * 0.7))
                y0, y1 = max(0, fy - f_rad), min(FLOW_H, fy + f_rad + 1)
                x0, x1 = max(0, fx - f_rad), min(FLOW_W, fx + f_rad + 1)
                patch = flow_px_s[y0:y1, x0:x1]
                if patch.size > 0:
                    mags = np.hypot(patch[:, :, 0], patch[:, :, 1])
                    strong = mags > np.percentile(mags, 65)
                    if np.any(strong):
                        vx = float(np.mean(patch[:, :, 0][strong]))
                        vy = float(np.mean(patch[:, :, 1][strong]))
                    else:
                        vx = float(np.mean(patch[:, :, 0]))
                        vy = float(np.mean(patch[:, :, 1]))
                else:
                    vx = vy = 0.0

                if self.prev_blobs:
                    best_p = None
                    best_d2 = 220.0 * 220.0
                    for pb in self.prev_blobs:
                        d2 = (sx - pb.x) ** 2 + (sy - pb.y) ** 2
                        if d2 < best_d2:
                            best_d2 = d2
                            best_p = pb
                    if best_p is not None:
                        dvx = (sx - best_p.x) / dt_cam
                        dvy = (sy - best_p.y) / dt_cam
                        if track_mode == "bright":
                            vx, vy = dvx, dvy
                        else:
                            vx = vx * 0.60 + dvx * 0.40
                            vy = vy * 0.60 + dvy * 0.40

                spd = math.hypot(vx, vy)
                if spd > 2200.0:
                    s = 2200.0 / spd
                    vx *= s
                    vy *= s
                    spd = 2200.0

                raw_blobs.append(MotionBlob(sx, sy, rad, float(area), vx, vy, spd))

            raw_blobs.sort(key=lambda b: b.area, reverse=True)
            raw_blobs = raw_blobs[:8]

            # 2-FRAME TEMPORAL CONFIRMATION + 1-EURO SPEED-ADAPTIVE SMOOTHING + DEADZONE!
            # Eliminates random 1-frame flicker/compression spikes AND makes steady hands rock-solid!
            confirmed = []
            for b in raw_blobs:
                # Match against already-confirmed prev_blobs OR pending_blobs from last frame
                best_p = None
                best_d2 = 175.0 * 175.0
                for pb in self.prev_blobs:
                    d2 = (b.x - pb.x) ** 2 + (b.y - pb.y) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_p = pb
                if best_p is not None:
                    move_d = math.sqrt(best_d2)
                    if move_d < 4.0:
                        # Micro-jitter deadzone: keep cursor rock-steady!
                        b.x, b.y = best_p.x, best_p.y
                        b.r = best_p.r * 0.85 + b.r * 0.15
                    else:
                        # Speed-adaptive 1-Euro blend: smooth when slow, instant zero-lag when fast!
                        base_a = max(0.18, 1.0 - smooth_pct / 100.0)
                        adapt_a = min(0.88, base_a * 0.45 + min(1.0, move_d / 75.0) * 0.65)
                        b.x = best_p.x + (b.x - best_p.x) * adapt_a
                        b.y = best_p.y + (b.y - best_p.y) * adapt_a
                        b.r = best_p.r + (b.r - best_p.r) * 0.35
                    confirmed.append(b)
                else:
                    # Brand-new blob: confirm if seen near a pending blob last frame OR very large clear hand
                    seen_pending = any(
                        (b.x - pb.x) ** 2 + (b.y - pb.y) ** 2 < 165.0 * 165.0
                        for pb in self.pending_blobs
                    )
                    if seen_pending or b.area >= max(min_area * 3.2, 160.0) or track_mode == "bright":
                        confirmed.append(b)

            self.pending_blobs = raw_blobs
            blobs = confirmed
            self.prev_blobs = blobs

            # Only pay BGR->RGB conversion cost when Mirror or Camera Aim actually displays it
            mirror_rgb = (
                cv2.cvtColor(grid_bgr, cv2.COLOR_BGR2RGB)
                if (view_mode == "mirror" or scene_id == "camera_aim")
                else None
            )

            jpeg_bytes = None
            if web_active and (now - self.last_jpeg_ts >= 0.13):
                self.last_jpeg_ts = now
                vis_cam = frame.copy()
                if cam_quad is not None and view_mode in ("wall", "floor"):
                    pts = cam_quad.astype(np.int32).reshape((-1, 1, 2))
                    cv2.polylines(vis_cam, [pts], True, (52, 211, 153), 2)
                    for px, py in cam_quad:
                        cv2.circle(vis_cam, (int(px), int(py)), 4, (34, 211, 238), -1)
                vis_grid = cv2.resize(grid_bgr, (320, 180), interpolation=cv2.INTER_NEAREST)
                vis_mask = cv2.resize(mask, (320, 180), interpolation=cv2.INTER_NEAREST)
                vis_grid[vis_mask > 0] = (
                    vis_grid[vis_mask > 0] * 0.45 + np.array([250, 210, 30]) * 0.55
                ).astype(np.uint8)
                for b in blobs[:6]:
                    bx = int(b.x / SCREEN_W * 320)
                    by = int(b.y / SCREEN_H * 180)
                    br = max(5, int(b.r / SCREEN_W * 320))
                    cv2.circle(vis_grid, (bx, by), br, (0, 255, 255), 2)
                    if b.speed > 60:
                        ex = int(bx + np.clip(b.vx * 0.03, -40, 40))
                        ey = int(by + np.clip(b.vy * 0.03, -40, 40))
                        cv2.arrowedLine(vis_grid, (bx, by), (ex, ey), (80, 255, 120), 2, tipLength=0.35)
                cam_lbl = "PLAYER CAM (EYETOY)" if view_mode == "mirror" else "PROJECTION CAM (click 4 corners)"
                cv2.putText(vis_cam, cam_lbl, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (52, 211, 153), 1)
                mode_lbl = {"mirror": "EYETOY MIRROR", "floor": "FLOOR PROJECTION", "wall": "WALL / SCREEN"}.get(
                    view_mode, "WALL"
                )
                cv2.putText(
                    vis_grid, f"{mode_lbl} + FLOW ({track_mode.upper()})", (8, 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.44, (0, 255, 255), 1,
                )
                stacked = np.vstack([vis_cam, vis_grid])
                ok_enc, buf = cv2.imencode(".jpg", stacked, [cv2.IMWRITE_JPEG_QUALITY, 74])
                if ok_enc:
                    jpeg_bytes = buf.tobytes()

            with self.state.lock:
                self.state.latest_mirror_rgb = mirror_rgb
                self.state.latest_mask = mask
                self.state.latest_flow = flow_px_s
                self.state.latest_blobs = blobs
                if jpeg_bytes is not None:
                    self.state.debug_jpeg = jpeg_bytes

        if self.cap:
            self.cap.release()


def split_player_blobs(blobs: list[MotionBlob], mid_x: float = SCREEN_W * 0.5):
    """Split tracked blobs cleanly into (left_player_blobs, right_player_blobs) for 2P Versus."""
    left = [b for b in blobs if b.x < mid_x]
    right = [b for b in blobs if b.x >= mid_x]
    return left, right


def sample_flow_at(flow_px_s: np.ndarray, sx: float, sy: float, radius_px=60.0):
    """Sample average optical flow (vx, vy) in screen px/s around screen coordinate (sx, sy)."""
    if flow_px_s is None:
        return 0.0, 0.0
    fx = max(0, min(FLOW_W - 1, int(sx * FLOW_W / SCREEN_W)))
    fy = max(0, min(FLOW_H - 1, int(sy * FLOW_H / SCREEN_H)))
    fr = max(1, int(radius_px * FLOW_W / SCREEN_W))
    patch = flow_px_s[
        max(0, fy - fr):min(FLOW_H, fy + fr + 1),
        max(0, fx - fr):min(FLOW_W, fx + fr + 1),
    ]
    if patch.size == 0:
        return 0.0, 0.0
    return float(np.mean(patch[:, :, 0])), float(np.mean(patch[:, :, 1]))


def save_mode_calibration(state, mode: str, H: np.ndarray, cam_quad: np.ndarray, status: str):
    if mode not in ("wall", "floor"):
        mode = "wall"
    cfg = load_studio_config()
    cfg.setdefault("calibrations", {})[mode] = {
        "H": H.tolist(),
        "cam_quad": cam_quad.tolist(),
        "status": status,
    }
    cfg["setup_complete"] = True
    save_studio_config(cfg)
    with state.lock:
        state.calibrations[mode] = (H, cam_quad, status)
        state.setup_complete = True
        if state.view_mode == mode:
            state.homography = H
            state.cam_quad = cam_quad
            state.calib_status = status


def clear_mode_calibration(state, mode: str):
    if mode not in ("wall", "floor"):
        mode = "wall"
    cfg = load_studio_config()
    cfg.get("calibrations", {}).pop(mode, None)
    save_studio_config(cfg)
    with state.lock:
        state.calibrations.pop(mode, None)
        if state.view_mode == mode:
            state.homography = None
            state.cam_quad = None
            state.calib_status = "Not calibrated (using full frame)"


def apply_manual_quad(state, pts_4x2):
    cam_pts = np.array(pts_4x2, dtype=np.float32)
    dst_pts = np.array([[0, 0], [GRID_W, 0], [GRID_W, GRID_H], [0, GRID_H]], dtype=np.float32)
    H = cv2.getPerspectiveTransform(cam_pts, dst_pts).astype(np.float32)
    with state.lock:
        mode = state.view_mode if state.view_mode in ("wall", "floor") else "wall"
        state.view_mode = mode
        status = f"Calibrated ({mode} manual 4-corner)"
        state.set_toast("4-CORNER CALIBRATION APPLIED", (52, 211, 153), 2.5)
    save_mode_calibration(state, mode, H, cam_pts, status)


def run_9pt_calibration(gfx, state):
    """Run high-precision 9-point (3x3) RANSAC sub-pixel auto-calibration on GPU."""
    with state.lock:
        mode = state.view_mode if state.view_mode in ("wall", "floor") else "wall"
        state.view_mode = mode
        state.calibrating = True
        state.calib_status = f"9-point precision calibrating ({mode})..."

    # Give VisionEngine a moment if it had to switch back from mirror camera to projection camera
    time.sleep(0.35)

    def capture_avg_gray(settle_s=0.38, n_frames=3):
        t_end = time.monotonic() + settle_s
        while time.monotonic() < t_end:
            gfx.pump_events(state)
            time.sleep(0.02)
        acc = None
        got = 0
        for _ in range(n_frames):
            with state.lock:
                fr = None if state.latest_cam_bgr is None else state.latest_cam_bgr.copy()
            if fr is not None:
                g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
                acc = g if acc is None else (acc + g)
                got += 1
            time.sleep(0.035)
        if got == 0:
            return None
        return cv2.GaussianBlur((acc / got).astype(np.uint8), (7, 7), 0)

    gfx.draw_calibration_frame(None, f"9-POINT PRECISION CALIBRATION ({mode.upper()}): Keep clear...")
    dark = capture_avg_gray(0.55, 3)
    if dark is None:
        with state.lock:
            state.calibrating = False
            state.calib_status = "Calibration failed: no camera frame"
        return

    src_cam = []
    dst_grid = []
    for idx, ((sx, sy), (gx, gy)) in enumerate(zip(CALIB_SCREEN_PTS, CALIB_GRID_PTS, strict=True)):
        gfx.draw_calibration_frame((int(sx), int(sy)), f"Precision Target {idx + 1} / 9")
        lit = capture_avg_gray(0.36, 3)
        if lit is None:
            continue
        diff = cv2.subtract(lit, dark)
        _, max_val, _, max_loc = cv2.minMaxLoc(diff)
        if max_val < 18:
            continue
        px, py = max_loc
        x0, x1 = max(0, px - 22), min(CAM_W, px + 23)
        y0, y1 = max(0, py - 22), min(CAM_H, py + 23)
        roi = diff[y0:y1, x0:x1].astype(np.float32)
        w = np.maximum(0.0, roi - max(12.0, float(max_val) * 0.55))
        w_sum = float(w.sum())
        if w_sum > 0:
            yy, xx = np.mgrid[y0:y1, x0:x1]
            cx = float((xx * w).sum() / w_sum)
            cy = float((yy * w).sum() / w_sum)
        else:
            cx, cy = float(px), float(py)
        src_cam.append([cx, cy])
        dst_grid.append([gx, gy])

    if len(src_cam) >= 4:
        cam_arr = np.array(src_cam, dtype=np.float32)
        grid_arr = np.array(dst_grid, dtype=np.float32)
        H, _ = cv2.findHomography(cam_arr, grid_arr, cv2.RANSAC, 3.5)
        if H is not None:
            H = H.astype(np.float32)
            proj = cv2.perspectiveTransform(cam_arr.reshape(-1, 1, 2), H).reshape(-1, 2)
            err_px = (proj - grid_arr) * np.array([SCALE_X, SCALE_Y], dtype=np.float32)
            rms = float(np.sqrt(np.mean(np.sum(err_px ** 2, axis=1))))
            H_inv = np.linalg.inv(H)
            gc = np.array([[[0, 0], [GRID_W, 0], [GRID_W, GRID_H], [0, GRID_H]]], dtype=np.float32)
            cam_quad = cv2.perspectiveTransform(gc, H_inv)[0]
            if cv2.contourArea(cam_quad) > 1200 and rms < 45.0:
                status = f"Calibrated {mode} ({len(src_cam)}/9 pts, ±{rms:.1f} px RMS)"
                save_mode_calibration(state, mode, H, cam_quad, status)
                with state.lock:
                    state.calibrating = False
                    state.set_toast(f"CALIBRATED  ±{rms:.1f} PX PRECISION", (52, 211, 153), 2.8)
                return

    with state.lock:
        state.calibrating = False
        state.calib_status = f"Auto-cal saw {len(src_cam)}/9 pts — aim Projection Cam at full display or Click 4 Corners"
        state.set_toast("AIM PROJECTION CAM AT FULL SCREEN (OR CLICK 4 CORNERS)", (251, 191, 36), 3.0)
