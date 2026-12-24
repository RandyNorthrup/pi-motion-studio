"""Finds people in the camera picture.

One camera watches the wall or floor that shows the picture. An optional second
camera faces the players for the mirror view. Contacts come from the projection
model (engine/projection.py), which predicts how the camera sees the scene, and
their movement from dense optical flow.
"""

from dataclasses import dataclass
import glob
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time

import cv2
import numpy as np

from .engine.projection import H as MODEL_H, W as MODEL_W, ProjectionModel

SCREEN_W, SCREEN_H = 1280, 720
CAM_W, CAM_H = 320, 240
GRID_W, GRID_H = 240, 135  # 5.33 px tracking resolution on 1280x720
FLOW_W, FLOW_H = 64, 36    # ~4 ms Farneback optical flow on Pi 2
SCALE_X = SCREEN_W / GRID_W
SCALE_Y = SCREEN_H / GRID_H

MAX_CONTACTS = 24          # a floor holds a whole group, not one pair of hands
WHITE_BALANCE = 4600       # Kelvin, while the exposure is fixed. Any value will do as long as it stays the same.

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
    return None  # unplugged. Another camera must not take its place unnoticed.


def apply_camera_tuning(dev_path: str, exposure: tuple | None = None):
    """Lock C920 framerate & disable autofocus hunting via separate V4L2 calls (eliminates ghosts!).

    ``exposure`` is a pair of exposure time (in units of 0.1 ms) and gain, or None for automatic. A camera that
    adapts to each scene by itself makes everything look as if it moved.
    """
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
    if exposure is None:
        settings = "auto_exposure=3", "exposure_dynamic_framerate=0", "white_balance_automatic=1"
    else:
        settings = (
            "auto_exposure=1", f"exposure_time_absolute={int(exposure[0])}", f"gain={int(exposure[1])}",
            "white_balance_automatic=0", f"white_balance_temperature={WHITE_BALANCE}",
        )
    cmds.extend(["v4l2-ctl", "-d", safe_dev, "-c", setting] for setting in settings)
    for c in cmds:
        try:
            subprocess.run(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5, check=False)
        except Exception:
            pass


def _open_v4l_capture(cam_id: str | int | None, exposure: tuple | None = None):
    cv2.setNumThreads(1)
    target = _resolve_device_target(cam_id)
    if target is None:
        return cv2.VideoCapture()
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
    apply_camera_tuning(dev_path, exposure)
    return cap


def rectifying_maps(transform, width=GRID_W, height=GRID_H):
    """Maps for cv2.remap which cut the display out of the camera picture, as if seen from the front."""
    yy, xx = np.mgrid[:height, :width]
    grid = np.dstack((xx, yy)).astype(np.float32) * (GRID_W / width)
    return cv2.convertMaps(cv2.perspectiveTransform(grid, np.linalg.inv(transform)), None, cv2.CV_16SC2)


class VisionEngine(threading.Thread):
    def __init__(self, state):
        super().__init__(daemon=True)
        self.state = state
        self.cap = None
        self.active_cam_id = None
        self.active_exposure = None
        self.prev_gray = None
        self.bg_model = None  # Adaptive EMA background eliminates trailing ghost blobs!
        self.prev_flow_gray = None
        self.prev_blobs = []
        self.pending_blobs = []  # 2-frame confirmation kills 1-frame jitter & flicker spikes!
        self.dyn_decay = np.zeros((GRID_H, GRID_W), dtype=np.uint8)
        self.tracking_context = None
        self.warp_key = None
        self.warp_maps = None
        self.scene_settle_until = 0.0
        self.last_jpeg_ts = 0.0
        self.kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self.kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._cam_io_lock = threading.Lock()
        self.model = ProjectionModel()
        self.model_context = None

    def _desired_cam_id(self, view_mode: str, screen_cam_id: str, player_cam_id: str) -> str:
        if view_mode == "mirror" and player_cam_id:
            return player_cam_id
        return screen_cam_id or player_cam_id

    def capture_camera_jpeg(self, cam_id: str) -> bytes:
        """Capture a live 320x240 JPEG preview from any connected camera (used by Setup Wizard)."""
        with self.state.lock:
            if cam_id == self.active_cam_id:
                if self.state.latest_cam_bgr is None or time.monotonic() - self.state.latest_cam_ts > 0.4:
                    return b""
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

    def _warp(self, frame, transform, width=GRID_W, height=GRID_H):
        """Cache inverse perspective coordinates for the fixed camera and calibration."""
        key = (transform.tobytes(), width, height)
        if key != self.warp_key:
            self.warp_maps = rectifying_maps(transform, width, height)
            self.warp_key = key
        return cv2.remap(frame, *self.warp_maps, cv2.INTER_LINEAR)

    def _motion_mask(self, image, threshold, projection, dt, graphics=None):
        """Prefer present occlusion over trailing edges. Hold a stationary hand briefly."""
        bg = cv2.convertScaleAbs(self.bg_model)
        delta = cv2.absdiff(bg, image)
        moved = cv2.absdiff(self.prev_gray, image)
        fg = cv2.compare(delta, threshold, cv2.CMP_GT)
        active = cv2.compare(moved, max(6, int(threshold * 0.53)), cv2.CMP_GT)
        held = cv2.compare(delta, int(threshold * 1.55), cv2.CMP_GT)
        # Lifting a held hand brings the background back. That must not count as a second object.
        active[cv2.compare(delta, cv2.absdiff(bg, self.prev_gray), cv2.CMP_LT) != 0] = 0
        mask = cv2.bitwise_or(held, cv2.bitwise_and(fg, active))

        if projection:
            mask[:round(72 * image.shape[0] / SCREEN_H)] = 0
        pixels = cv2.countNonZero(mask)
        if pixels > mask.size * 0.34:
            # A cut, flash or large exposure step must not launch a gesture.
            self.bg_model = image.astype(np.float32)
            mask.fill(0)
        else:
            # Learn exposed pixels quickly but integrate a held hand slowly.
            if pixels < 6:
                cv2.accumulateWeighted(image, self.bg_model, min(0.65, dt * 7))
                self.prev_gray = image
                return mask
            if graphics is not None:
                # Learn the newly revealed background before a sprite's
                # exclusion window expires. Otherwise it becomes a ghost.
                cv2.accumulateWeighted(image, self.bg_model, 0.55, mask=graphics)
            cv2.accumulateWeighted(image, self.bg_model, min(0.1, dt * 0.7))
            cv2.accumulateWeighted(image, self.bg_model, min(0.65, dt * 7), mask=cv2.bitwise_not(mask))
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel_open)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self.kernel_close)
        self.prev_gray = image
        return mask

    def _candidates(self, mask, graphics, min_area):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        # Only the pixels in THIS contour count. Bounding rectangles can
        # contain another hand, or include a large hollow region.
        outside = cv2.compare(graphics, 0, cv2.CMP_EQ) if graphics is not None and contours else None
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue
            if outside is not None:
                x, y, w, h = cv2.boundingRect(cnt)
                region = outside[y:y+h, x:x+w]
                if cv2.countNonZero(region) < max(10, min_area // 3):
                    continue
                shape = np.zeros((h, w), np.uint8)
                cv2.drawContours(shape, [cnt], 0, 255, -1, offset=(-x, -y))
                cv2.bitwise_and(shape, region, dst=shape)
                if cv2.countNonZero(shape) < max(10, min_area // 3, area * 0.10):
                    continue
            candidates.append((cnt, area))
        candidates.sort(key=lambda item: item[1], reverse=True)
        return candidates[:MAX_CONTACTS]

    def _confirm(self, candidates, dt, smooth_pct, min_area, bright):
        """Assign each previous position at most once, including pending contacts."""
        available = list(self.prev_blobs)
        pending = list(self.pending_blobs)
        self.pending_blobs = []
        confirmed = []
        for b in candidates:
            # Suppress the much smaller crescent left as an occluder departs.
            if not bright and any(
                b.area < c.area * 0.48 and math.hypot(b.x - c.x, b.y - c.y) < c.r + b.r + 26
                for c in confirmed
            ):
                continue
            old = None
            distance = min(195.0, 52.0 + 2200 * dt)
            for pool in (available, pending):
                for pb in pool:
                    d = math.hypot(b.x - pb.x, b.y - pb.y)
                    if d < distance:
                        old = pb
                        distance = d
                if old is not None:
                    pool.remove(old)
                    break
            if old is None:
                if not bright and b.area < max(min_area * 3.2, 160):
                    self.pending_blobs.append(b)
                    continue
                # No position history yet, so no reliable strike velocity.
                b.vx = b.vy = 0.0
            else:
                dx, dy = b.x - old.x, b.y - old.y
                if distance < 3:
                    b.x, b.y = old.x, old.y
                    b.vx = b.vy = 0.0
                else:
                    a = 1.0 - smooth_pct / 100 * max(0, 1 - distance / 65)
                    b.x, b.y = old.x + dx * a, old.y + dy * a
                    mix = 1.0 if bright else 0.68
                    b.vx = (1 - mix) * b.vx + mix * dx * a / dt
                    b.vy = (1 - mix) * b.vy + mix * dy * a / dt
                b.r = 0.6 * old.r + 0.4 * b.r
            b.speed = math.hypot(b.vx, b.vy)
            if b.speed > 2200:
                b.vx *= 2200 / b.speed
                b.vy *= 2200 / b.speed
                b.speed = 2200
            confirmed.append(b)
        self.prev_blobs = confirmed
        return confirmed

    def _clear_input(self):
        with self.state.lock:
            self.state.latest_blobs = []
            self.state.latest_flow = None
            self.state.latest_mirror_rgb = None
            self.state.latest_cam_bgr = None
            self.state.latest_cam_ts = 0.0
            self.state.preview_ts = 0.0
            self.state.debug_jpeg = b""
            self.state.cam_fps = 0.0

    def run(self):
        fps_cnt = 0
        fps_t0 = time.monotonic()
        last_frame_ts = time.monotonic()

        while self.state.running:
            with self.state.lock:
                view_mode = self.state.view_mode
                screen_cam_id = self.state.screen_cam_id
                player_cam_id = self.state.player_cam_id
                exposure = self.state.exposure

            want_cam = self._desired_cam_id(view_mode, screen_cam_id, player_cam_id)
            if want_cam != self.active_cam_id or self.cap is None or not self.cap.isOpened():
                with self._cam_io_lock:
                    if self.cap is not None:
                        self.cap.release()
                        self.cap = None
                    self._clear_input()
                    self.active_cam_id = want_cam
                    self.active_exposure = exposure
                    self.cap = _open_v4l_capture(want_cam, exposure)
                    self.tracking_context = None
                    self.prev_gray = None
                    self.bg_model = None
                    self.prev_flow_gray = None
                    self.prev_blobs = []
                    with self.state.lock:
                        self.state.active_cam_id = want_cam
                if self.cap is None or not self.cap.isOpened():
                    time.sleep(0.5)
                    continue
            elif exposure != self.active_exposure:
                self.active_exposure = exposure
                target = _resolve_device_target(self.active_cam_id)
                dev_path = target if isinstance(target, str) else f"/dev/video{target}"
                apply_camera_tuning(dev_path, exposure)
                self.bg_model = None
                self.prev_gray = None

            ok, frame = self.cap.read()
            if not ok or frame is None:
                self.cap.release()
                self.tracking_context = None
                self._clear_input()
                time.sleep(0.25)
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
                self.state.latest_cam_ts = now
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
                H, light = self.state.homography, self.state.light
                cam_quad = self.state.cam_quad
                web_active = now - getattr(self.state, "last_preview_request", 0) < 2.0

            if calibrating:
                self.tracking_context = None
                self.prev_gray = None
                self.bg_model = None
                self.prev_flow_gray = None
                self.dyn_decay.fill(0)
                continue

            projection = view_mode in ("wall", "floor")
            context = (scene_id, view_mode, want_cam, exposure, track_mode, flip_h, floor_rot, id(H))
            if context != self.tracking_context:
                self.tracking_context = context
                self.prev_gray = self.bg_model = self.prev_flow_gray = None
                self.prev_blobs = []
                self.pending_blobs = []
                self.dyn_decay.fill(0)
                self.scene_settle_until = now + 0.68

            # Keep saved homographies and area controls in the original grid
            # units. Only the live detector runs on a smaller grid on the Pi.
            reduced = projection and H is not None
            gw, gh = (MODEL_W, MODEL_H) if reduced else (GRID_W, GRID_H)
            scale = SCREEN_W / gw
            area_scale = (GRID_W / gw) ** 2
            recent_gfx_mask = None
            # With a measured display the scene itself predicts the camera
            # image. Hiding moving graphics is only needed without that.
            feed = getattr(self.state, "take_scenes", None)
            modeled = reduced and light is not None and feed is not None and track_mode == "motion"
            if light is not self.model.light:
                self.model.measured(light)
            if feed is not None:
                for stamp, rgb in feed():
                    self.model.add_scene(stamp, rgb)
            model_context = (want_cam, exposure, id(H))
            if modeled and model_context != self.model_context:
                self.model_context = model_context
                self.model.reset()
            dyn_mask = self.model.moving() if projection and not modeled and self.model.scenes else None
            if dyn_mask is not None and track_mode == "motion":
                dyn_mask = cv2.resize(dyn_mask, (GRID_W, GRID_H), interpolation=cv2.INTER_NEAREST)
                # Use elapsed time so dropouts do not extend blind spots.
                cv2.subtract(self.dyn_decay, max(1, int(255 * dt_cam / 0.30)), dst=self.dyn_decay)
                cv2.max(self.dyn_decay, cv2.compare(dyn_mask, 0, cv2.CMP_GT), dst=self.dyn_decay)
                recent_gfx_mask = cv2.resize(self.dyn_decay, (gw, gh), interpolation=cv2.INTER_NEAREST) if reduced else self.dyn_decay

            if projection and H is not None:
                grid_bgr = self._warp(frame, H, gw, gh)
            else:
                grid_bgr = cv2.resize(frame, (GRID_W, GRID_H))
                if view_mode == "mirror" and flip_h:
                    grid_bgr = cv2.flip(grid_bgr, 1)
                elif view_mode == "floor" and floor_rot:
                    grid_bgr = cv2.flip(grid_bgr, -1)

            gray = cv2.cvtColor(grid_bgr, cv2.COLOR_BGR2GRAY)
            gray_blur = cv2.blur(gray, (3, 3))
            if track_mode == "bright":
                mask = cv2.dilate(cv2.compare(gray_blur, bright_thresh, cv2.CMP_GT), None)
            elif modeled:
                mask = self.model.update(now, gray_blur, dt_cam, threshold)
            elif self.prev_gray is None or self.bg_model is None or now < self.scene_settle_until:
                self.prev_gray = gray_blur
                self.bg_model = gray_blur.astype(np.float32)
                mask = np.zeros_like(gray)
            else:
                mask = self._motion_mask(gray_blur, threshold, projection, dt_cam, recent_gfx_mask)
            valid_contours = self._candidates(mask, recent_gfx_mask, min_area / area_scale)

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

                sx = gx * scale
                sy = gy * scale
                area *= area_scale
                rad = max(22.0, math.sqrt(area / math.pi) * SCALE_X * 1.05)

                fx = max(0, min(FLOW_W - 1, int(gx * FLOW_W / gw)))
                fy = max(0, min(FLOW_H - 1, int(gy * FLOW_H / gh)))
                f_rad = max(2, int(rad / SCREEN_W * FLOW_W * 0.7))
                y0, y1 = max(0, fy - f_rad), min(FLOW_H, fy + f_rad + 1)
                x0, x1 = max(0, fx - f_rad), min(FLOW_W, fx + f_rad + 1)
                patch = flow_px_s[y0:y1, x0:x1]
                vx, vy = cv2.mean(patch)[:2]
                raw_blobs.append(MotionBlob(sx, sy, rad, float(area), vx, vy, 0.0))

            blobs = self._confirm(raw_blobs, dt_cam, smooth_pct, min_area, track_mode == "bright")
            if not blobs:
                flow_px_s.fill(0)
            elif projection:
                # Keep unrelated animation elsewhere in the frame out of the flow field.
                support = np.zeros((FLOW_H, FLOW_W), np.uint8)
                for b in blobs:
                    center = (round(b.x * FLOW_W / SCREEN_W), round(b.y * FLOW_H / SCREEN_H))
                    cv2.circle(support, center, int(b.r * FLOW_W / SCREEN_W) + 3, 255, -1)
                flow_px_s[support == 0] = 0

            # Only the mirror view composites live camera pixels.
            mirror_rgb = (
                cv2.cvtColor(grid_bgr, cv2.COLOR_BGR2RGB)
                if view_mode == "mirror"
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
                self.state.latest_mask = cv2.resize(mask, (GRID_W, GRID_H), interpolation=cv2.INTER_NEAREST) if reduced else mask
                self.state.latest_flow = flow_px_s
                self.state.latest_blobs = blobs
                self.state.last_tracking_ts = now
                self.state.tracked_scene = scene_id
                self.state.aligned = not modeled or self.model.aligned
                if jpeg_bytes is not None:
                    self.state.debug_jpeg = jpeg_bytes
                    self.state.preview_ts = now

        if self.cap:
            self.cap.release()
