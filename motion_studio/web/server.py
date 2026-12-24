"""The controls: a captive portal, a small API with two roles, and the camera preview."""

from collections import Counter
from functools import cache
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from PIL import Image

from .. import calibration, config
from ..auth import SESSION_COOKIE, SESSION_TTL_SEC, load_wifi_info
from ..lightshow.library import POOLS
from ..overlays import portal_address
from ..qr_util import build_wifi_qr_payload, make_qr_png
from ..scenes import SCENES
from ..studio import SETTINGS
from ..turns import ANIMALS

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent
ASSETS_DIR = WEB_DIR.parent / "assets"
PAGES = {
    "/": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/portal.css": (WEB_DIR / "portal.css", "text/css; charset=utf-8"),
    "/portal.js": (WEB_DIR / "portal.js", "text/javascript; charset=utf-8"),
    "/font.ttf": (ASSETS_DIR / "fonts" / "LilitaOne-Regular.ttf", "font/ttf"),
}
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
)
# Addresses phones and computers open to find out whether a network has a portal.
PROBES = {
    "/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html", "/connecttest.txt", "/ncsi.txt",
    "/canonical.html", "/success.txt", "/redirect", "/fwlink",
}
APPLE_PROBES = {"/hotspot-detect.html", "/library/test/success.html"}
APPLE_SUCCESS = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
PORTAL_IN_USE = 20.0    # seconds since the last request of an open portal page
OWN_HOSTS = re.compile(r"localhost|motionstudio(\.local)?|pi\d?(\.local)?|raspberrypi(\.local)?|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+"
                       r"|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+")
LARGEST_BODY = 65536
# What one phone may ask for, so that nobody can slow down the studio for the others. A page needs far less.
CONNECTIONS = 24        # at the same time
BURST, PER_SECOND = 200, 20
GUEST, ADMIN = ("player", "admin"), ("admin",)


@cache
def faces():
    """The animals that stand for the phones, small enough for a phone."""
    picture = BytesIO()
    with Image.open(ASSETS_DIR / "sheets" / "animals.png") as sheet:
        sheet.resize((512, 384), Image.Resampling.LANCZOS).save(picture, "PNG")
    return picture.getvalue()


def next_preview(studio, after, timeout=0.65):
    """The first camera preview newer than ``after``. Never an old picture when the camera stalls."""
    deadline = time.monotonic() + timeout
    while studio.running and time.monotonic() < deadline:
        with studio.lock:
            studio.last_preview_request = time.monotonic()
            stamp = studio.preview_ts
            if stamp > after and time.monotonic() - stamp < 0.4 and studio.debug_jpeg:
                return studio.debug_jpeg, stamp
        time.sleep(0.02)
    return b"", after


class Handler(BaseHTTPRequestHandler):
    """One request. ``studio``, ``auth``, ``vision`` and the catalog are set by start_studio_server."""

    studio = auth = vision = None
    catalog, categories, thumbs = (), {}, {}
    seen = {}  # address of a phone -> when its portal page last asked for something
    role = None  # of whoever asks, once ``allowed`` has checked it
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *_):
        pass

    # -- answers ------------------------------------------------------------------
    def send(self, data, kind, code=200, cache="no-store", headers=()):
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Cache-Control", cache), *SECURITY_HEADERS, *headers):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json(self, value, code=200, headers=()):
        self.send(json.dumps(value).encode(), "application/json; charset=utf-8", code, headers=headers)

    def refuse(self, code, message):
        self.json({"error": message}, code)

    # -- questions ----------------------------------------------------------------
    @property
    def client(self):
        return self.client_address[0]

    def session(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(SESSION_COOKIE)
        except CookieError:
            return None
        return self.auth.verify_session(cookie.value) if cookie else None

    def allowed(self, roles, change=False):
        """The session if it may do this. Otherwise the refusal has been sent."""
        session = self.session()
        if session is None:
            self.refuse(401, "Please sign in")
        elif session["role"] not in roles:
            self.refuse(403, "Only the admin may do this")
        elif change and not self.auth.verify_csrf(session, self.headers.get("X-CSRF-Token", "")):
            self.refuse(403, "This page is out of date. Please reload it.")
        else:
            self.role = session["role"]
            return session
        return None

    def body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= LARGEST_BODY:
            self.close_connection = self.close_connection or length > 0
            return {}
        try:
            value = json.loads(self.rfile.read(length))
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    # -- captive portal -------------------------------------------------------------
    def captive(self, path):
        """Lead a phone that has just joined the Wi-Fi to the controls."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        if path not in PROBES and (not host or OWN_HOSTS.fullmatch(host)):
            return False
        if path in APPLE_PROBES and time.monotonic() - self.seen.get(self.client, -1e9) < PORTAL_IN_USE:
            # The controls are open. An iPhone then offers "Done" and stays on this Wi-Fi.
            self.send(APPLE_SUCCESS, "text/html")
            return True
        target = load_wifi_info()["portal_url"].rstrip("/") + "/?captive=1"
        self.send(f'<a href="{target}">Open Motion Studio</a>'.encode(), "text/html; charset=utf-8", 302, headers=[("Location", target)])
        return True

    # -- methods ----------------------------------------------------------------------
    def do_GET(self):
        self.server.brake(self.client)
        url = urlparse(self.path)
        if self.captive(url.path):
            return
        page = PAGES.get("/" if url.path in ("/index.html", "/login") else url.path)
        if page:
            if url.path != "/font.ttf":
                self.seen[self.client] = time.monotonic()
            self.send(page[0].read_bytes(), page[1], cache="max-age=604800" if url.path == "/font.ttf" else "no-cache")
        elif url.path == "/animals.png":
            self.send(faces(), "image/png", cache="max-age=86400")
        elif url.path.startswith("/thumb/"):
            card = self.thumbs.get(url.path[7:])
            if card is None:
                self.refuse(404, "No such picture")
            else:
                self.send(card.read_bytes(), "image/jpeg", cache="max-age=86400")
        elif url.path.startswith("/light/"):
            library, number = self.studio.library, url.path[7:].removesuffix(".jpg")
            picture = library.thumb(int(number)) if library is not None and number.isdecimal() and len(number) < 10 else None
            if picture is None:
                self.refuse(404, "No such picture")
            else:
                self.send(picture, "image/jpeg", cache="max-age=3600")
        elif url.path in self.GET:
            self.GET[url.path](self, parse_qs(url.query))
        else:
            self.refuse(404, "Not found")

    do_HEAD = do_GET

    def do_POST(self):
        self.server.brake(self.client)
        path = urlparse(self.path).path
        data = self.body()
        if path not in self.POST:
            self.refuse(404, "Not found")
            return
        answer, roles = self.POST[path]
        if roles is None or self.allowed(roles, change=True):
            answer(self, data)

    # -- GET ----------------------------------------------------------------------------
    def get_me(self, _query):
        session, wifi = self.session(), load_wifi_info()
        self.json({
            "authenticated": session is not None, "role": session["role"] if session else None, "csrf": session["csrf"] if session else "",
            "player_pin_required": self.auth.player_pin_required, "wifi_ssid": wifi["ssid"], "setup_complete": self.studio.setup_complete,
        })

    def get_catalog(self, _query):
        self.json({"categories": self.categories, "scenes": self.catalog, "animals": ANIMALS})

    def get_status(self, _query):
        session = self.session()
        self.seen[self.client] = time.monotonic()
        if session:
            self.studio.turns.hear(self.client)
        self.json(self.studio.status(admin=bool(session) and session["role"] == "admin", phone=self.client))

    def get_cameras(self, _query):
        if self.allowed(ADMIN):
            self.studio.look_for_cameras()
            self.json({"cameras": self.studio.detected_cameras, "screen_cam_id": self.studio.screen_cam_id, "player_cam_id": self.studio.player_cam_id})

    def get_snapshot(self, query):
        if self.allowed(ADMIN):
            picture = self.vision.capture_camera_jpeg(query.get("cam_id", [""])[0]) if self.vision else b""
            if picture:
                self.send(picture, "image/jpeg")
            else:
                self.refuse(503, "No picture from this camera")

    def get_wifi(self, _query):
        if self.allowed(ADMIN):
            wifi = load_wifi_info()
            self.json({"ssid": wifi["ssid"], "password": wifi.get("password", ""), "address": portal_address(wifi),
                       "player_pin_required": self.auth.player_pin_required})

    def _code(self, text):
        picture = make_qr_png(text, 280)
        if picture:
            self.send(picture, "image/png")
        else:
            self.refuse(503, "The qrcode package is not installed")

    def get_wifi_code(self, _query):
        if self.allowed(ADMIN):
            wifi = load_wifi_info()
            self._code(build_wifi_qr_payload(wifi["ssid"], wifi.get("password", "")))

    def get_address_code(self, _query):
        self._code(portal_address(load_wifi_info()))

    def get_lights(self, query):
        """One page of the pictures for the light show."""
        if not self.allowed(ADMIN):
            return
        library, page, pool = self.studio.library, query.get("page", ["0"])[0], query.get("pool", ["all"])[0]
        if library is None:
            self.refuse(409, "The light show is not on")
        elif pool not in POOLS or not page.isdecimal() or len(page) > 6:
            self.refuse(400, "Unknown list")
        else:
            pictures, count = library.search(query.get("q", [""])[0][:80], pool, int(page))
            self.json({"pictures": pictures, "count": count})

    def get_preview(self, _query):
        if self.allowed(ADMIN):
            picture, _ = next_preview(self.studio, time.monotonic())
            if picture:
                self.send(picture, "image/jpeg")
            else:
                self.refuse(503, "The camera sends no picture")

    def get_stream(self, _query):
        if not self.allowed(ADMIN):
            return
        self.close_connection = True
        self.send_response(200)
        for name, value in (("Content-Type", "multipart/x-mixed-replace; boundary=frame"), ("Cache-Control", "no-store"), *SECURITY_HEADERS):
            self.send_header(name, value)
        self.end_headers()
        stamp = time.monotonic()
        try:
            while self.studio.running:
                picture, stamp = next_preview(self.studio, stamp)
                if picture:
                    head = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(picture)}\r\n\r\n"
                    self.wfile.write(head.encode() + picture + b"\r\n")
                time.sleep(0.12)
        except OSError:
            pass  # the page was closed

    # -- POST ---------------------------------------------------------------------------
    def post_login(self, data):
        role = data.get("role", "player")
        if role == "admin":
            good, message = self.auth.authenticate_admin(str(data.get("password", "")), self.client)
        elif role == "player":
            good, message = self.auth.authenticate_player(str(data.get("pin", "")), self.client)
        else:
            self.refuse(400, "Unknown role")
            return
        if not good:
            self.refuse(429 if "wait" in message.lower() else 401, message)
            return
        if role == "admin" and self.studio.first_password:
            self.studio.first_password, self.studio.show_qr_overlay = "", False
        token, csrf = self.auth.issue_session(role)
        cookie = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL_SEC}"
        self.json({"ok": True, "role": role, "csrf": csrf, "setup_complete": self.studio.setup_complete}, headers=[("Set-Cookie", cookie)])

    def post_logout(self, _data):
        self.json({"ok": True}, headers=[("Set-Cookie", f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")])

    def _may_play(self):
        """Take the turn if this phone may have it. Otherwise the refusal has been sent."""
        rule, host = self.studio.phones, self.role == "admin"
        if self.studio.mode != "games":
            self.refuse(409, "A light show is on right now")
            return False
        if rule == "host" and not host:
            self.refuse(403, "Games are chosen on the picture here")
        elif self.studio.turns.take(self.client, host=host, shared=rule == "everyone"):
            return True
        else:
            self.refuse(409, "Somebody else is playing. You can be next!")
        return False

    def _change(self, data, guest):
        studio = self.studio
        scene = SCENES.get(data.get("scene")) if isinstance(data.get("scene"), str) else None
        if guest and scene is not None and scene.category == "setup" and scene.id != "menu":
            self.refuse(403, "Only the admin may do this")
            return
        if (self.role != "admin" or scene is not None or data.get("reset_scene") is True) and not self._may_play():
            return
        refused = studio.apply({k: v for k, v in data.items() if k in SETTINGS}, guest=guest)
        if "scene" in data and not studio.open_scene(data["scene"]):
            refused["scene"] = "is unknown"
        if data.get("reset_scene") is True:
            studio.reset_scene_req = True
        if data.get("clear_canvas") is True:
            studio.clear_canvas_req = True
        if refused:
            self.json({"ok": False, "error": "; ".join(f"{name} {why}" for name, why in refused.items()), "refused": refused}, 400)
        else:
            self.json({"ok": True})

    def post_play(self, data):
        self._change(data, guest=True)

    def post_turn(self, data):
        """Get in line for the remote, keep it, or hand it on."""
        studio, turns, action = self.studio, self.studio.turns, data.get("action")
        if action not in ("ask", "leave", "stay", "stop"):
            self.refuse(400, "Unknown action")
            return
        if action == "ask" and studio.mode != "games":
            self.refuse(409, "A light show is on right now")
            return
        if action == "stop":
            if not self._may_play():
                return
            studio.open_scene("menu")
            turns.stop()
        elif action == "ask" and studio.phones == "turns":
            turns.ask(self.client)
        elif action != "ask":
            (turns.leave if action == "leave" else turns.stay)(self.client)
        self.json({"ok": True})

    def post_lights(self, data):
        """What the admin wants from the light show, and thinks of its pictures."""
        studio, library, action, number = self.studio, self.studio.library, data.get("action"), data.get("id")
        if library is None:
            self.refuse(409, "The light show is not on")
            return
        if action in ("next", "back"):
            studio.show_wish = action
        elif action == "microphone":
            if data.get("id") not in ("", *(sound["id"] for sound in studio.show.get("microphones", ()))):
                self.refuse(404, "No such microphone")
                return
            studio.choose_microphone(data["id"])
        elif action == "download":
            if not studio.download.start():
                self.refuse(409, "The visuals are already on their way")
                return
        elif type(number) is not int or not 0 < number < 1e9 or library.opinion(number) is None:
            self.refuse(404, "No such picture")
            return
        elif action == "show":
            studio.show_wish = number
        elif action in ("like", "hide") and isinstance(data.get("on"), bool):
            library.judge(number, **{"liked" if action == "like" else "hidden": data["on"]})
            if action == "hide" and data["on"] and studio.show.get("id") == number:
                studio.show_wish = "next"
        else:
            self.refuse(400, "Unknown action")
            return
        self.json({"ok": True})

    def post_config(self, data):
        self._change(data, guest=False)

    def post_clock(self, data):
        seconds = data.get("local_seconds")
        if isinstance(seconds, (int, float)) and 1.7e9 < seconds < 1e11:
            self.studio.set_clock(seconds)
            self.json({"ok": True})
        else:
            self.refuse(400, "Not a time")

    def post_calibrate(self, _data):
        self.studio.calib_request = "all"
        self.json({"ok": True})

    def post_corners(self, data):
        try:
            good = calibration.apply_corners(self.studio, data.get("points"))
        except (TypeError, ValueError):
            good = False
        if good:
            self.studio.set_toast("Calibration saved", "good")
            self.json({"ok": True})
        else:
            self.refuse(400, "Mark the four corners of the picture, clockwise from the top left")

    def post_clear_calibration(self, _data):
        calibration.clear(self.studio, self.studio.view_mode if self.studio.view_mode in calibration.SURFACES else "wall")
        self.studio.set_toast("Calibration removed")
        self.json({"ok": True})

    def post_cameras(self, data):
        self.studio.assign_cameras(data.get("screen_cam_id"), data.get("player_cam_id"))
        self.studio.set_toast("Cameras changed")
        self.json({"ok": True})

    def post_setup_done(self, _data):
        config.update(setup_complete=True)
        self.studio.setup_complete = True
        self.studio.apply({"show_grid": False, "show_qr_overlay": False})
        self.studio.set_toast("Ready to play!", "good")
        self.json({"ok": True})

    def post_access(self, data):
        done = []
        for key, change in (("admin_password", self.auth.update_admin_password), ("player_pin", self.auth.update_player_pin)):
            if key in data and (data[key] or key == "player_pin"):
                good, message = change(str(data[key] or ""))
                if not good:
                    self.refuse(400, message)
                    return
                done.append(message)
        self.json({"ok": True, "message": ". ".join(done) or "Nothing changed"})

    GET = {
        "/api/auth/me": get_me, "/api/catalog": get_catalog, "/api/status": get_status, "/api/admin/cameras": get_cameras,
        "/api/admin/camera_snap.jpg": get_snapshot, "/api/admin/wifi": get_wifi, "/api/qr/wifi.png": get_wifi_code,
        "/api/qr/url.png": get_address_code, "/preview.jpg": get_preview, "/stream.mjpg": get_stream,
        "/api/lights": get_lights,
    }
    # Who may post what. None: before signing in.
    POST = {
        "/api/auth/login": (post_login, None), "/api/auth/logout": (post_logout, None), "/api/play": (post_play, GUEST),
        "/api/turn": (post_turn, GUEST), "/api/lights": (post_lights, ADMIN),
        "/api/config": (post_config, ADMIN), "/api/admin/clock": (post_clock, ADMIN), "/api/calibrate": (post_calibrate, ADMIN),
        "/api/manual_quad": (post_corners, ADMIN), "/api/clear_calib": (post_clear_calibration, ADMIN),
        "/api/admin/cameras": (post_cameras, ADMIN), "/api/admin/wizard_complete": (post_setup_done, ADMIN),
        "/api/admin/auth_settings": (post_access, ADMIN),
    }


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, *arguments):
        super().__init__(*arguments)
        self._open, self._asked, self._counting = Counter(), {}, threading.Lock()

    def verify_request(self, _request, client_address):
        with self._counting:
            free = self._open[client_address[0]] < CONNECTIONS
            self._open[client_address[0]] += free
        return free

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._counting:
                self._open[client_address[0]] -= 1
                self._open += Counter()  # drops the zeros

    def brake(self, client):
        """Answer a phone that asks without end only once a second on each of its connections."""
        with self._counting:
            now = time.monotonic()
            left, last = self._asked.get(client, (BURST, now))
            left = min(BURST, left + (now - last) * PER_SECOND) - 1
            self._asked[client] = max(0, left), now
        if left < 0:
            time.sleep(1.0)

    def handle_error(self, _request, client_address):
        log.debug("request from %s ended early", client_address, exc_info=True)


def start_studio_server(studio, catalog, auth, vision=None, *, categories=None, port=8080, host="0.0.0.0"):
    """Serve the controls from background threads."""
    handler = type("StudioHandler", (Handler,), {
        "studio": studio, "auth": auth, "vision": vision, "catalog": catalog, "categories": categories or {}, "seen": {},
        "thumbs": {path.name: path for path in (ASSETS_DIR / "cards").glob("*.jpg")},
    })
    server = Server((host, port), handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="web").start()
    return server
