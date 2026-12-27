"""The controls: a captive portal and a small API behind one password."""

from collections import Counter
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from ..auth import SESSION_COOKIE, SESSION_TTL_SEC, load_wifi_info, portal_address
from ..lightshow.library import POOLS
from ..lightshow.shows import CATALOG
from ..lightshow.touchosc import kept
from ..overlays import ways
from ..qr_util import make_qr_png
from ..studio import SETTINGS
from . import eye, mapping, shows

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent
ASSETS_DIR = WEB_DIR.parent / "assets"
PAGES = {
    "/": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/portal.css": (WEB_DIR / "portal.css", "text/css; charset=utf-8"),
    "/portal.js": (WEB_DIR / "portal.js", "text/javascript; charset=utf-8"),
    "/mapping.css": (WEB_DIR / "mapping.css", "text/css; charset=utf-8"),
    "/gestures.js": (WEB_DIR / "gestures.js", "text/javascript; charset=utf-8"),
    "/fingers.js": (WEB_DIR / "fingers.js", "text/javascript; charset=utf-8"),
    "/mapping.js": (WEB_DIR / "mapping.js", "text/javascript; charset=utf-8"),
    "/effects.css": (WEB_DIR / "effects.css", "text/css; charset=utf-8"),
    "/effects.js": (WEB_DIR / "effects.js", "text/javascript; charset=utf-8"),
    "/setlist.js": (WEB_DIR / "setlist.js", "text/javascript; charset=utf-8"),
    "/eye.js": (WEB_DIR / "eye.js", "text/javascript; charset=utf-8"),
    "/sync.js": (WEB_DIR / "sync.js", "text/javascript; charset=utf-8"),
    "/sync.css": (WEB_DIR / "sync.css", "text/css; charset=utf-8"),
    "/help.js": (WEB_DIR / "help.js", "text/javascript; charset=utf-8"),
    "/help.css": (WEB_DIR / "help.css", "text/css; charset=utf-8"),
    "/shows.js": (WEB_DIR / "shows.js", "text/javascript; charset=utf-8"),
    "/shows.css": (WEB_DIR / "shows.css", "text/css; charset=utf-8"),
    "/medium.ttf": (ASSETS_DIR / "fonts" / "BarlowSemiCondensed-Medium.ttf", "font/ttf"),
    "/semibold.ttf": (ASSETS_DIR / "fonts" / "BarlowSemiCondensed-SemiBold.ttf", "font/ttf"),
    "/icon.svg": (WEB_DIR / "icon.svg", "image/svg+xml"),
}
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", "default-src 'self'; img-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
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
LARGEST_BODY = 262144
# What one phone may ask for, so that nobody can slow down the studio for the others. A page needs far less.
CONNECTIONS = 24        # at the same time
BURST, PER_SECOND = 200, 20


class Handler(BaseHTTPRequestHandler):
    """One request. ``studio`` and ``auth`` are set by start_studio_server."""

    studio = auth = None
    seen = {}  # address of a phone -> when its portal page last asked for something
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

    def allowed(self, change=False):
        """Whether the asker has signed in. Otherwise the refusal has been sent."""
        session = self.session()
        if session is None:
            self.refuse(401, "Please sign in")
        elif change and not self.auth.verify_csrf(session, self.headers.get("X-CSRF-Token", "")):
            self.refuse(403, "This page is out of date. Please reload it.")
        else:
            if self.studio.sync is not None:
                self.studio.sync.vouch(self.client)
            return True
        return False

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
        self.studio.joined = time.monotonic()
        target = portal_address(load_wifi_info(), self.connection.getsockname()[0]).rstrip("/") + "/?captive=1"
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
            font = url.path.endswith(".ttf")
            if not font:
                self.seen[self.client] = time.monotonic()
            self.send(page[0].read_bytes(), page[1], cache="max-age=604800" if font else "no-cache")
        elif url.path.startswith("/light/") and self.session():
            library, number = self.studio.library, url.path[7:].removesuffix(".jpg")
            if library is not None and number.startswith("key/"):
                number = str(library.find(number[4:]) or "")
            picture = library.thumb(int(number)) if library is not None and number.isdecimal() and len(number) < 10 else None
            if picture is None:
                self.refuse(404, "No such picture")
            else:
                self.send(picture, "image/jpeg", cache="max-age=3600")
        elif url.path.startswith("/media/") and self.session():
            mapping.get_media(self, url.path[7:])
        elif url.path.startswith("/ready/") and self.session():
            shows.get_picture(self, url.path)
        elif url.path in self.GET:
            answer, open_to_all = self.GET[url.path]
            if open_to_all or self.allowed():
                answer(self, parse_qs(url.query))
        else:
            self.refuse(404, "Not found")

    do_HEAD = do_GET

    def do_POST(self):
        self.server.brake(self.client)
        path = urlparse(self.path).path
        if path in mapping.UPLOADS:
            if self.allowed(change=True):
                mapping.UPLOADS[path](self)
            else:
                self.close_connection = True
            return
        data = self.body()
        if path not in self.POST:
            self.refuse(404, "Not found")
            return
        answer, open_to_all = self.POST[path]
        if open_to_all or self.allowed(change=True):
            answer(self, data)

    # -- GET ----------------------------------------------------------------------------
    def get_me(self, _query):
        session = self.session()
        self.json({"signed_in": session is not None, "csrf": session["csrf"] if session else ""})

    def get_status(self, _query):
        self.seen[self.client] = time.monotonic()
        self.json(self.studio.status() | {"eye": eye.there()})

    def _ways(self):
        """How another device gets here. Its code signs it in as well."""
        return ways(load_wifi_info(), self.auth.invite())

    def get_ways(self, _query):
        """What stands beside each code. They come one after the other, so that nobody has to choose."""
        self.json({"ways": [{"title": way.title, "line": way.line, "detail": way.detail, "joins": way.joins} for way in self._ways()], "bluetooth": load_wifi_info().get("bluetooth", "")})

    def get_way_code(self, query):
        found, number = self._ways(), query.get("n", ["0"])[0]
        if not (number.isdecimal() and int(number[:3]) < len(found)):
            self.refuse(404, "There is no such code")
        elif picture := make_qr_png(found[int(number)].code, 420):
            self.send(picture, "image/png")
        else:
            self.refuse(503, "The qrcode package is not installed")

    def get_touchosc(self, query):
        """The layout for TouchOSC, with everything that can be moved now."""
        table, size = getattr(self.studio, "parameters", None), query.get("for", ["tablet"])[0]
        if table is None or size not in ("tablet", "phone"):
            self.refuse(404, "There is no such layout")
            return
        self.send(kept(table, phone=size == "phone"), "application/octet-stream", headers=[("Content-Disposition", f'attachment; filename="Motion-Studio-{size}.tosc"')])

    def get_lights(self, query):
        """One page of the library."""
        library, page, pool = self.studio.library, query.get("page", ["0"])[0], query.get("pool", ["all"])[0]
        if library is None:
            self.refuse(409, "The visuals are still loading")
        elif pool not in POOLS or not page.isdecimal() or len(page) > 6:
            self.refuse(400, "Unknown list")
        else:
            pictures, count = library.search(query.get("q", [""])[0][:80], pool, int(page))
            self.json({"pictures": pictures, "count": count})

    # -- POST ---------------------------------------------------------------------------
    def _signed_in(self):
        """Send a new session. The cookie is out of reach for scripts."""
        token, csrf = self.auth.issue_session()
        cookie = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL_SEC}"
        self.json({"signed_in": True, "csrf": csrf}, headers=[("Set-Cookie", cookie)])

    def post_login(self, data):
        good, message = self.auth.sign_in(str(data.get("password", "")), self.client)
        if not good:
            self.refuse(429 if "wait" in message else 401, message)
            return
        if self.studio.first_password:
            self.studio.first_password, self.studio.show_qr_overlay = "", False
        self._signed_in()

    def post_link(self, data):
        """Somebody has read the code on the projection. That is as good as the password."""
        good, message = self.auth.accept(str(data.get("word", "")), self.client)
        if not good:
            self.refuse(429 if "wait" in message else 401, message)
            return
        self.studio.first_password, self.studio.show_qr_overlay = "", False
        self.studio.set_toast("Connected. The device can control the show now.", "good", 4.0, quiet=True)
        self._signed_in()

    def post_logout(self, _data):
        self.json({"ok": True}, headers=[("Set-Cookie", f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")])

    def post_password(self, data):
        good, message = self.auth.change_password(str(data.get("password") or ""))
        if good:
            self._signed_in()
        else:
            self.refuse(400, message)

    def post_config(self, data):
        refused = self.studio.apply({name: value for name, value in data.items() if name in SETTINGS})
        if refused:
            self.json({"error": "; ".join(f"{name} {why}" for name, why in refused.items()), "refused": refused}, 400)
        else:
            self.json({"ok": True})

    def post_way(self, data):
        """The code that somebody has on their page. While the projection has the card with the codes, it shows the same one."""
        number = data.get("n")
        if type(number) is not int or not 0 <= number < len(self._ways()):
            self.refuse(404, "There is no such code")
            return
        self.studio.card_page = number
        self.json({"ok": True})

    def post_reset(self, _data):
        """All settings as in the beginning, without any effect. What somebody has made stays."""
        self.studio.reset()
        self.json({"ok": True})

    def post_lights(self, data):
        """What somebody wants to see, and thinks of a visual."""
        studio, library, action, number = self.studio, self.studio.library, data.get("action"), data.get("id")
        if library is None:
            self.refuse(409, "The visuals are still loading")
            return
        if action in ("next", "back"):
            studio.show_wish = action
        elif action == "download":
            if not studio.download.start():
                self.refuse(409, "The visuals are already on their way")
                return
        elif type(number) is not int or not 0 < number < 1e9 or library.opinion(number) is None:
            self.refuse(404, "There is no visual with this number")
            return
        elif action == "show":
            question = None if data.get("sure") is True else self._question(number)
            if question:
                self.json({"ask": question})
                return
            if not studio.plans.show_is_on:
                studio.shows.make_room()
            studio.show_wish = number
        elif action in ("like", "hide") and isinstance(data.get("on"), bool):
            library.judge(number, **{"liked" if action == "like" else "hidden": data["on"]})
            if action == "hide" and data["on"] and studio.show.get("id") == number:
                studio.show_wish = "next"
        else:
            self.refuse(400, "Unknown action")
            return
        self.json({"ok": True})

    def _question(self, number):
        """What the page has to ask before this visual can come. None if nothing is in its way."""
        studio, title, texts, yes = self.studio, "", [], ""
        if not studio.plans.show_is_on:
            show = CATALOG.get(studio.shows.on())
            if show:
                title, yes = f"End {show.title} and play this?", f"End {show.title}, and play it"
                texts.append(f"{show.title} has visuals of its own, so nobody would see this one. What was there before {show.title} comes back.")
            else:
                title, yes = "Switch the mapping off and play this?", "Mapping off, and play it"
                texts.append("The mapping has visuals of its own, so nobody would see this one. The mapping stays as it is, and you can switch it on again.")
        if studio.show_calm and studio.library.strobes(number):
            title, yes = title or "This visual strobes. Play it?", yes or "Play it anyway"
            texts.append("The strobe filter leaves this visual out, because its fast flashes can trigger seizures. If you play it, warn your audience first.")
        return {"title": title, "text": " ".join(texts), "yes": yes} if texts else None

    def post_audio(self, data):
        """Choose an input or a speaker, and let phones connect."""
        ears, action, number = self.studio.ears, data.get("action"), data.get("id")
        names = {"": ""} | {sound.id: sound.name for sound in ears.found}
        if action == "input" and isinstance(number, str) and number in names:
            self.studio.choose_input(number, names[number])
        elif action == "speaker" and number in ("", "off", *(device for device, _ in ears.speakers)):
            self.studio.choose_speaker(number)
        elif action == "visible" and isinstance(data.get("on"), bool):
            if not (ears.bluetooth and ears.bluetooth.show(data["on"])):
                self.refuse(409, "Bluetooth is not available")
                return
        elif action == "forget" and isinstance(number, str) and ears.bluetooth and ears.bluetooth.forget(number):
            ears.look()
        elif action == "scan":
            ears.look(again=True)
        elif action == "test":
            if not ears.test():
                self.refuse(409, "This output is busy, or nothing is connected to it")
                return
        else:
            self.refuse(400, "This is not there any more")
            return
        self.json({"ok": True})

    def post_sync(self, data):
        """Tap, move and correct the beat, and let devices in that want to use OSC."""
        sync, action, by = self.studio.sync, data.get("action"), data.get("by")
        if sync is None:
            self.refuse(409, "Nobody follows the beat")
        elif action == "tap":
            sync.tap()
            self.json({"ok": True})
        elif action == "downbeat":
            sync.clock.downbeat()
            self.json({"ok": True})
        elif action == "nudge" and type(by) is int and abs(by) <= 1000:
            sync.nudge(by)
            self.json({"ok": True})
        elif action in ("half", "double"):
            sync.double(0.5 if action == "half" else 2)
            self.json({"ok": True})
        elif action == "pair" and isinstance(data.get("on"), bool) and sync.pair(str(data.get("id")), data["on"]):
            self.json({"ok": True})
        else:
            self.refuse(400, "This is not possible now")

    def post_home(self, _data):
        """End the studio, if there is a home screen that takes over."""
        if not self.studio.home:
            self.refuse(409, "There is no home screen")
            return
        self.json({"ok": True})
        self.studio.running = False

    GET = {  # path: (answer, whether it is open before signing in)
        "/api/me": (get_me, True), "/api/status": (get_status, False), "/api/lights": (get_lights, False),
        "/api/ways": (get_ways, False), "/api/way.png": (get_way_code, False),
        "/api/mapping": (mapping.get_mapping, False), "/api/found.jpg": (mapping.get_found, False),
        "/api/effects": (mapping.get_effects, False), "/api/forms": (mapping.get_forms, False), "/api/word": (mapping.get_word, False),
        "/live.mp4": (eye.get_eye, False), "/api/touchosc": (get_touchosc, False), "/api/ready": (shows.get_ready, False),
    }
    POST = {
        "/api/login": (post_login, True), "/api/link": (post_link, True), "/api/logout": (post_logout, True), "/api/password": (post_password, False),
        "/api/config": (post_config, False), "/api/reset": (post_reset, False), "/api/lights": (post_lights, False), "/api/audio": (post_audio, False), "/api/home": (post_home, False),
        "/api/mapping": (mapping.post_mapping, False), "/api/ready": (shows.post_ready, False),
        "/api/sync": (post_sync, False), "/api/way": (post_way, False),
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


def start_studio_server(studio, auth, *, port=8080, host="0.0.0.0"):
    """Serve the controls from background threads."""
    handler = type("StudioHandler", (Handler,), {"studio": studio, "auth": auth, "seen": {}})
    server = Server((host, port), handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="web").start()
    return server
