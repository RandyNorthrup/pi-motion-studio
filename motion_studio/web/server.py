"""Captive Portal, Dual-Portal RBAC API, Thumbnail & MJPEG Server for Motion Studio Pro."""

from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlparse

from ..auth import AuthManager, SESSION_COOKIE, load_wifi_info
from ..qr_util import build_wifi_qr_payload, make_qr_png
from ..vision import (
    apply_manual_quad,
    clear_mode_calibration,
    discover_cameras,
    load_studio_config,
    parse_mode_calibration,
    save_studio_config,
)

UI_HTML_PATH = Path(__file__).parent / "index.html"
ASSETS_BG_DIR = Path(__file__).resolve().parent.parent / "assets" / "bg"

CAPTIVE_PROBE_PATHS = {
    "/generate_204",
    "/gen_204",
    "/hotspot-detect.html",
    "/library/test/success.html",
    "/connecttest.txt",
    "/ncsi.txt",
    "/canonical.html",
    "/success.txt",
    "/redirect",
    "/fwlink",
}

_SAFE_THUMB_RE = re.compile(r"^[a-z0-9_]+$")
_THUMB_CACHE: dict[str, bytes] = {}


def _get_allowed_bg_files() -> dict[str, Path]:
    """Build static allowlist of known HD background files (prevents path injection)."""
    if not ASSETS_BG_DIR.exists():
        return {}
    return {p.stem: p for p in ASSETS_BG_DIR.glob("*.jpg") if _SAFE_THUMB_RE.match(p.stem)}


def _load_thumbnail_jpeg(name: str) -> bytes:
    """Serve a cached 360x202 JPEG thumbnail from Nano Banana HD arena artwork."""
    if not _SAFE_THUMB_RE.match(name):
        return b""
    if name in _THUMB_CACHE:
        return _THUMB_CACHE[name]
    src = _get_allowed_bg_files().get(name)
    if src is None:
        return b""
    try:
        from PIL import Image

        im = Image.open(src).convert("RGB").resize((360, 202), Image.Resampling.LANCZOS)
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True)
        data = buf.getvalue()
        _THUMB_CACHE[name] = data
        return data
    except Exception:
        try:
            import cv2

            img = cv2.imread(str(src))
            if img is None:
                return b""
            small = cv2.resize(img, (360, 202), interpolation=cv2.INTER_AREA)
            ok, enc = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if ok:
                data = enc.tobytes()
                _THUMB_CACHE[name] = data
                return data
        except Exception:
            pass
    return b""


def _switch_view_mode(state, mode: str):
    if mode not in ("wall", "floor", "mirror"):
        return
    cfg = load_studio_config()
    cfg["view_mode"] = mode
    save_studio_config(cfg)
    H, quad, cstat = (
        parse_mode_calibration(cfg, mode)
        if mode in ("wall", "floor")
        else (None, None, "EyeToy Mirror (player camera)")
    )
    with state.lock:
        state.view_mode = mode
        if mode in ("wall", "floor"):
            state.homography = H
            state.cam_quad = quad
            state.calib_status = cstat
            # Disable self-feedback aura ring on Wall/Floor projection by default
            state.show_aura = False
        else:
            state.calib_status = "EyeToy Mirror (player-facing camera)"
            state.show_aura = True
        labels = {
            "wall": ("WALL / SCREEN MODE", (34, 211, 238)),
            "floor": ("FLOOR PROJECTION MODE", (52, 211, 153)),
            "mirror": ("EYETOY MIRROR MODE", (244, 114, 182)),
        }
        txt, col = labels[mode]
        state.set_toast(txt, col)


def start_studio_server(
    state,
    catalog: list,
    auth: AuthManager,
    vision=None,
    port: int = 8080,
    host: str = "0.0.0.0",
):
    """Launch multi-threaded Captive Portal & Dual-Portal Studio Web Server."""
    import threading

    scene_ids = {s["id"] for s in catalog}

    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _client_ip(self) -> str:
            return self.client_address[0] if self.client_address else "unknown"

        def _get_session(self) -> dict | None:
            raw_cookie = self.headers.get("Cookie", "")
            if not raw_cookie:
                return None
            jar = SimpleCookie()
            try:
                jar.load(raw_cookie)
            except Exception:
                return None
            morsel = jar.get(SESSION_COOKIE)
            if morsel is None:
                return None
            return auth.verify_session(morsel.value)

        def _send_security_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline';",
            )

        def _send_json(self, obj, code=200, extra_headers=None):
            data = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            if extra_headers:
                for k, v in extra_headers:
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_bytes(self, data: bytes, ctype: str, cache="no-store", code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0 or length > 65536:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

        def _require_role(self, allowed_roles: tuple[str, ...], require_csrf=False) -> dict | None:
            sess = self._get_session()
            if not sess:
                self._send_json({"error": "Authentication required"}, 401)
                return None
            if sess["role"] not in allowed_roles:
                self._send_json({"error": "Admin privileges required"}, 403)
                return None
            if require_csrf:
                hdr = self.headers.get("X-CSRF-Token", "")
                if not auth.verify_csrf(sess, hdr):
                    self._send_json({"error": "Invalid CSRF token"}, 403)
                    return None
            return sess

        def _is_captive_redirect_needed(self, path: str) -> bool:
            if path in CAPTIVE_PROBE_PATHS:
                return True
            host_hdr = (self.headers.get("Host") or "").split(":")[0].lower()
            if host_hdr and not (
                host_hdr in ("localhost", "127.0.0.1", "pi2", "pi2.local", "motionstudio.local")
                or host_hdr.startswith("192.168.")
                or host_hdr.startswith("10.")
                or host_hdr.startswith("172.")
            ):
                return True
            return False

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path

            # Captive portal interception for iOS, Android, Windows & macOS
            if self._is_captive_redirect_needed(path):
                wifi = load_wifi_info()
                target = wifi.get("portal_url", "http://192.168.4.1").rstrip("/") + "/?captive=1"
                body = (
                    f'<!doctype html><html><head><meta http-equiv="refresh" content="0;url={target}">'
                    f'<title>Motion Studio Portal</title></head><body>'
                    f'<a href="{target}">Open Motion Studio</a></body></html>'
                ).encode()
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

            with state.lock:
                state.last_web_activity = time.monotonic()

            if path in ("/", "/index.html", "/login"):
                html = UI_HTML_PATH.read_bytes()
                self._send_bytes(html, "text/html; charset=utf-8")
                return

            if path.startswith("/thumb/") and path.endswith(".jpg"):
                name = path[len("/thumb/"):-4]
                data = _load_thumbnail_jpeg(name)
                if data:
                    self._send_bytes(data, "image/jpeg", cache="public, max-age=86400")
                else:
                    self.send_error(404)
                return

            if path == "/api/auth/me":
                sess = self._get_session()
                wifi = load_wifi_info()
                self._send_json({
                    "authenticated": sess is not None,
                    "role": sess["role"] if sess else None,
                    "csrf": sess["csrf"] if sess else "",
                    "player_pin_required": auth.player_pin_required,
                    "wifi_ssid": wifi["ssid"],
                    "portal_url": wifi["portal_url"],
                    "setup_complete": state.setup_complete,
                })
                return

            if path == "/api/catalog":
                self._send_json(catalog)
                return

            if path == "/api/qr/wifi.png":
                wifi = load_wifi_info()
                payload = build_wifi_qr_payload(wifi["ssid"], wifi.get("password", ""))
                png = make_qr_png(payload, 280)
                if png:
                    self._send_bytes(png, "image/png", cache="no-store")
                else:
                    self.send_error(503, "QR library not available")
                return

            if path == "/api/qr/url.png":
                wifi = load_wifi_info()
                url = wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]
                png = make_qr_png(url, 280)
                if png:
                    self._send_bytes(png, "image/png", cache="no-store")
                else:
                    self.send_error(503, "QR library not available")
                return

            if path == "/api/status":
                sess = self._get_session()
                is_admin = bool(sess and sess["role"] == "admin")
                with state.lock:
                    base = {
                        "scene": state.scene_id,
                        "view_mode": state.view_mode,
                        "play_mode": getattr(state, "play_mode", "1p"),
                        "game_speed": state.game_speed,
                        "audio_on": state.audio_on,
                        "paused": state.paused,
                        "score": state.score,
                        "combo": state.combo,
                        "best": state.best,
                        "setup_complete": state.setup_complete,
                    }
                    if is_admin:
                        base.update({
                            "track_mode": state.track_mode,
                            "cam_exposure": getattr(state, "cam_exposure", "auto"),
                            "screen_scale": state.screen_scale,
                            "threshold": state.threshold,
                            "bright_threshold": state.bright_threshold,
                            "min_area": state.min_area,
                            "smoothing": state.smoothing,
                            "mirror_alpha": state.mirror_alpha,
                            "flip_h": state.flip_h,
                            "floor_rotate_180": state.floor_rotate_180,
                            "show_aura": state.show_aura,
                            "minimal_hud": state.minimal_hud,
                            "show_grid": state.show_grid,
                            "show_qr_overlay": state.show_qr_overlay,
                            "calib_status": state.calib_status,
                            "cam_fps": state.cam_fps,
                            "game_fps": state.game_fps,
                            "blobs": len(state.latest_blobs),
                            "temp": state.temp_str,
                            "power_ok": state.power_ok,
                            "screen_cam_id": state.screen_cam_id,
                            "player_cam_id": state.player_cam_id,
                            "active_cam_id": state.active_cam_id,
                            "dual_cam_available": len(state.detected_cameras) >= 2,
                        })
                self._send_json(base)
                return

            if path == "/api/admin/cameras":
                if not self._require_role(("admin",)):
                    return
                cams = discover_cameras()
                with state.lock:
                    state.detected_cameras = cams
                    resp = {
                        "cameras": cams,
                        "screen_cam_id": state.screen_cam_id,
                        "player_cam_id": state.player_cam_id,
                        "active_cam_id": state.active_cam_id,
                    }
                self._send_json(resp)
                return

            if path == "/api/admin/camera_snap.jpg":
                if not self._require_role(("admin",)):
                    return
                qs = parse_qs(parsed.query)
                cam_id = (qs.get("cam_id") or [""])[0]
                data = vision.capture_camera_jpeg(cam_id) if vision is not None else b""
                if data:
                    self._send_bytes(data, "image/jpeg")
                else:
                    self.send_error(404)
                return

            if path == "/api/admin/wifi":
                if not self._require_role(("admin",)):
                    return
                wifi = load_wifi_info()
                wifi["player_pin_required"] = auth.player_pin_required
                self._send_json(wifi)
                return

            if path == "/preview.jpg":
                if not self._require_role(("admin",)):
                    return
                with state.lock:
                    jpg = state.debug_jpeg
                if jpg:
                    self._send_bytes(jpg, "image/jpeg")
                else:
                    self.send_error(503)
                return

            if path == "/stream.mjpg":
                if not self._require_role(("admin",)):
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                try:
                    while state.running:
                        with state.lock:
                            state.last_web_activity = time.monotonic()
                            jpg = state.debug_jpeg
                        if jpg:
                            hdr = (
                                b"--frame\r\nContent-Type: image/jpeg\r\n"
                                b"Content-Length: " + str(len(jpg)).encode() + b"\r\n\r\n"
                            )
                            self.wfile.write(hdr + jpg + b"\r\n")
                            self.wfile.flush()
                        time.sleep(0.14)
                except Exception:
                    pass
                return

            self.send_error(404)

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path

            with state.lock:
                state.last_web_activity = time.monotonic()

            if path == "/api/auth/login":
                data = self._read_json_body()
                role = str(data.get("role", "player"))
                ip = self._client_ip()
                if role == "admin":
                    ok, msg = auth.authenticate_admin(str(data.get("password", "")), ip)
                elif role == "player":
                    ok, msg = auth.authenticate_player(str(data.get("pin", "")), ip)
                else:
                    self._send_json({"error": "Invalid role"}, 400)
                    return

                if not ok:
                    code = 429 if "wait" in msg.lower() else 401
                    self._send_json({"error": msg}, code)
                    return

                token, csrf = auth.issue_session(role)
                cookie = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200"
                self._send_json(
                    {"ok": True, "role": role, "csrf": csrf, "setup_complete": state.setup_complete},
                    200,
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return

            if path == "/api/auth/logout":
                cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                self._send_json({"ok": True}, 200, extra_headers=[("Set-Cookie", cookie)])
                return

            # Player-accessible playback controls (strictly allow-listed!)
            if path == "/api/play":
                if not self._require_role(("player", "admin"), require_csrf=True):
                    return
                data = self._read_json_body()
                with state.lock:
                    if "scene" in data and data["scene"] in scene_ids:
                        state.scene_id = data["scene"]
                        sc_meta = next((s for s in catalog if s["id"] == data["scene"]), None)
                        if sc_meta:
                            state.set_toast(sc_meta["name"].upper(), tuple(sc_meta["accent"]))
                    if "audio_on" in data:
                        state.audio_on = bool(data["audio_on"])
                    if "paused" in data:
                        state.paused = bool(data["paused"])
                    if "play_mode" in data and data["play_mode"] in ("1p", "2p"):
                        state.play_mode = data["play_mode"]
                        state.set_toast(
                            "2-PLAYER VERSUS MODE" if data["play_mode"] == "2p" else "1-PLAYER VS CPU MODE",
                            (244, 114, 182) if data["play_mode"] == "2p" else (52, 211, 153),
                        )
                    if "game_speed" in data:
                        state.game_speed = max(0.4, min(2.0, float(data["game_speed"])))
                    if data.get("reset_scene"):
                        state.reset_scene_req = True
                    if data.get("clear_canvas"):
                        state.clear_canvas_req = True
                self._send_json({"ok": True})
                return

            # Admin-only configuration & calibration endpoints
            if path == "/api/config":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                data = self._read_json_body()
                if "view_mode" in data and data["view_mode"] in ("wall", "floor", "mirror"):
                    _switch_view_mode(state, data["view_mode"])
                with state.lock:
                    if "scene" in data and data["scene"] in scene_ids:
                        state.scene_id = data["scene"]
                        sc_meta = next((s for s in catalog if s["id"] == data["scene"]), None)
                        if sc_meta:
                            state.set_toast(sc_meta["name"].upper(), tuple(sc_meta["accent"]))
                    if "track_mode" in data and data["track_mode"] in ("motion", "bright"):
                        state.track_mode = data["track_mode"]
                    if "play_mode" in data and data["play_mode"] in ("1p", "2p"):
                        state.play_mode = data["play_mode"]
                    if "cam_exposure" in data and data["cam_exposure"] in ("auto", "monitor"):
                        state.cam_exposure = data["cam_exposure"]
                    if "screen_scale" in data and data["screen_scale"] in ("small", "medium", "huge"):
                        state.screen_scale = data["screen_scale"]
                    if "threshold" in data:
                        state.threshold = max(8, min(80, int(data["threshold"])))
                    if "bright_threshold" in data:
                        state.bright_threshold = max(120, min(252, int(data["bright_threshold"])))
                    if "min_area" in data:
                        state.min_area = max(4, min(400, int(data["min_area"])))
                    if "smoothing" in data:
                        state.smoothing = max(0, min(80, int(data["smoothing"])))
                    if "game_speed" in data:
                        state.game_speed = max(0.4, min(2.0, float(data["game_speed"])))
                    if "mirror_alpha" in data:
                        state.mirror_alpha = max(12, min(100, int(data["mirror_alpha"])))
                    if "flip_h" in data:
                        state.flip_h = bool(data["flip_h"])
                    if "floor_rotate_180" in data:
                        state.floor_rotate_180 = bool(data["floor_rotate_180"])
                        cfg = load_studio_config()
                        cfg["floor_rotate_180"] = state.floor_rotate_180
                        save_studio_config(cfg)
                    if "show_aura" in data:
                        state.show_aura = bool(data["show_aura"])
                    if "minimal_hud" in data:
                        state.minimal_hud = bool(data["minimal_hud"])
                    if "show_grid" in data:
                        state.show_grid = bool(data["show_grid"])
                    if "show_qr_overlay" in data:
                        state.show_qr_overlay = bool(data["show_qr_overlay"])
                    if "audio_on" in data:
                        state.audio_on = bool(data["audio_on"])
                    if "paused" in data:
                        state.paused = bool(data["paused"])
                    if data.get("reset_scene"):
                        state.reset_scene_req = True
                    if data.get("clear_canvas"):
                        state.clear_canvas_req = True
                self._send_json({"ok": True})
                return

            if path == "/api/calibrate":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                with state.lock:
                    state.calib_request = True
                self._send_json({"ok": True})
                return

            if path == "/api/manual_quad":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                data = self._read_json_body()
                pts = data.get("points")
                if isinstance(pts, list) and len(pts) == 4:
                    apply_manual_quad(state, pts)
                    self._send_json({"ok": True})
                else:
                    self._send_json({"error": "Need 4 corner points"}, 400)
                return

            if path == "/api/clear_calib":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                with state.lock:
                    mode = state.view_mode if state.view_mode in ("wall", "floor") else "wall"
                clear_mode_calibration(state, mode)
                with state.lock:
                    state.set_toast("CALIBRATION CLEARED", (251, 191, 36))
                self._send_json({"ok": True})
                return

            if path == "/api/admin/cameras":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                data = self._read_json_body()
                cfg = load_studio_config()
                with state.lock:
                    if data.get("swap"):
                        state.screen_cam_id, state.player_cam_id = (
                            state.player_cam_id,
                            state.screen_cam_id,
                        )
                    else:
                        if "screen_cam_id" in data:
                            state.screen_cam_id = str(data["screen_cam_id"])
                        if "player_cam_id" in data:
                            state.player_cam_id = str(data["player_cam_id"])
                    cfg["screen_cam_id"] = state.screen_cam_id
                    cfg["player_cam_id"] = state.player_cam_id
                    state.set_toast("CAMERA ASSIGNMENT UPDATED", (52, 211, 153))
                save_studio_config(cfg)
                self._send_json({"ok": True})
                return

            if path == "/api/admin/wizard_complete":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                cfg = load_studio_config()
                cfg["setup_complete"] = True
                save_studio_config(cfg)
                with state.lock:
                    state.setup_complete = True
                    state.show_grid = False
                    state.show_qr_overlay = False
                    state.set_toast("SETUP COMPLETE — READY TO PLAY!", (52, 211, 153), 3.0)
                self._send_json({"ok": True})
                return

            if path == "/api/admin/auth_settings":
                if not self._require_role(("admin",), require_csrf=True):
                    return
                data = self._read_json_body()
                msgs = []
                if "admin_password" in data and data["admin_password"]:
                    ok, msg = auth.update_admin_password(str(data["admin_password"]))
                    if not ok:
                        self._send_json({"error": msg}, 400)
                        return
                    msgs.append(msg)
                if "player_pin" in data:
                    ok, msg = auth.update_player_pin(data["player_pin"])
                    if not ok:
                        self._send_json({"error": msg}, 400)
                        return
                    msgs.append(msg)
                self._send_json({"ok": True, "message": "; ".join(msgs) or "Saved"})
                return

            self.send_error(404)

    class ReusableThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True

    srv = ReusableThreadingHTTPServer((host, port), StudioHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
