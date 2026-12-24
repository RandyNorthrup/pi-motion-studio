"""The controls over real HTTP: the captive portal, the two roles, and what is served to whom."""

import http.client
import json
from types import SimpleNamespace

import pytest

from motion_studio.app import catalog
from motion_studio.auth import AuthManager
from motion_studio.lightshow.library import Library
from motion_studio.lightshow.native import engine
from motion_studio.web import server as web

APPLE = "/hotspot-detect.html"


class Phone:
    """A browser: keeps its cookie and its token."""

    def __init__(self, port, address="127.0.0.1"):
        self.port, self.address, self.cookie, self.token = port, address, "", ""

    def ask(self, method, path, data=None, host="127.0.0.1", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5, source_address=(self.address, 0))
        if self.cookie:
            headers["Cookie"] = self.cookie
        if self.token:
            headers.setdefault("X-CSRF-Token", self.token)
        body = None if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
        connection.request(method, path, body, {"Host": host, **headers})
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        is_json = answer.headers["Content-Type"].startswith("application/json")
        return SimpleNamespace(code=answer.status, headers=answer.headers, content=content, json=json.loads(content) if is_json and content else None)

    def get(self, path, **options):
        return self.ask("GET", path, **options)

    def post(self, path, data=None, **options):
        return self.ask("POST", path, data if data is not None else {}, **options)

    def sign_in(self, **data):
        answer = self.post("/api/auth/login", data)
        assert answer.code == 200, answer.content
        self.cookie, self.token = answer.headers["Set-Cookie"].split(";")[0], answer.json["csrf"]
        return self


@pytest.fixture()
def auth(tmp_path):
    return AuthManager(auth_path=tmp_path / "auth.json")


@pytest.fixture()
def phone(studio, auth, monkeypatch):
    """Opens a new phone, not signed in. Another address makes it a different one."""
    monkeypatch.setattr(web, "load_wifi_info", lambda: {
        "ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.88.2:8080", "ap_enabled": True})
    running = web.start_studio_server(studio, catalog(), auth, port=0, host="127.0.0.1")
    yield lambda *address: Phone(running.server_port, *address)
    running.shutdown()
    running.server_close()


@pytest.fixture()
def guest(phone):
    return phone().sign_in(role="player")


@pytest.fixture()
def admin(phone, auth):
    return phone().sign_in(role="admin", password=auth.first_boot_admin_password)


# -- captive portal ---------------------------------------------------------------------------
@pytest.mark.parametrize("probe", sorted(web.PROBES))
def test_a_phone_that_joins_the_wifi_is_led_to_the_controls(phone, probe):
    answer = phone().get(probe, host="connectivity.example.com")
    assert answer.code == 302 and answer.headers["Location"] == "http://192.168.4.1/?captive=1"


def test_any_unknown_address_leads_to_the_controls(phone):
    assert phone().get("/news/today", host="www.example.com").code == 302
    for own in ("192.168.4.1", "192.168.88.2:8080", "motionstudio.local", "localhost:8080"):
        assert phone().get("/", host=own).code == 200


def test_an_iphone_stays_connected_once_the_controls_are_open(phone):
    device = phone()
    assert device.get(APPLE, host="captive.apple.com").code == 302
    assert device.get("/?captive=1", host="192.168.4.1").code == 200
    answer = device.get(APPLE, host="captive.apple.com")
    assert answer.code == 200 and b"<TITLE>Success</TITLE>" in answer.content


# -- roles --------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", sorted(path for path, (_, roles) in web.Handler.POST.items() if roles))
def test_every_change_needs_a_session_a_role_and_a_token(phone, guest, path):
    assert phone().post(path).code == 401
    assert guest.post(path, **{"X-CSRF-Token": "wrong"}).code == 403
    if web.Handler.POST[path][1] == web.ADMIN:
        assert guest.post(path).code == 403


@pytest.mark.parametrize("path", ["/api/admin/cameras", "/api/admin/camera_snap.jpg", "/api/admin/wifi", "/api/qr/wifi.png", "/preview.jpg", "/stream.mjpg"])
def test_the_camera_and_the_wifi_password_are_only_for_the_admin(phone, guest, path):
    assert phone().get(path).code == 401
    assert guest.get(path).code == 403


def test_a_guest_can_play(guest, studio):
    assert guest.post("/api/play", {"scene": "soccer", "play_mode": "2p", "volume": 40}).code == 200
    assert (studio.scene_id, studio.play_mode, studio.volume) == ("soccer", "2p", 40)
    answer = guest.post("/api/play", {"scene": "nowhere", "volume": "loud"})
    assert answer.code == 400 and answer.json["refused"].keys() == {"scene", "volume"}
    assert guest.post("/api/play", {"display": "off"}).code == 400 and studio.display == "on"
    assert guest.post("/api/play", {"reset_scene": True, "clear_canvas": True}).code == 200
    assert studio.reset_scene_req and studio.clear_canvas_req


def test_the_admin_can_set_everything_up(admin, studio, auth):
    assert admin.post("/api/config", {"view_mode": "floor", "threshold": 32, "playlist": ["soccer"]}).code == 200
    assert (studio.view_mode, studio.threshold, studio.playlist) == ("floor", 32, ("soccer",))
    assert admin.post("/api/calibrate").code == 200 and studio.calib_request == "all"
    assert admin.post("/api/manual_quad", {"points": "nothing"}).code == 400
    assert admin.post("/api/manual_quad", {"points": [[20, 20], [300, 20], [300, 220], [20, 220]]}).code == 200
    assert studio.homography is not None
    assert admin.post("/api/clear_calib").code == 200 and studio.homography is None
    assert admin.post("/api/admin/clock", {"local_seconds": 1_800_000_000}).code == 200 and studio.minute_of_day() is not None
    assert admin.post("/api/admin/clock", {"local_seconds": "noon"}).code == 400
    assert admin.post("/api/admin/wizard_complete").code == 200 and studio.setup_complete
    assert admin.get("/api/admin/wifi").json["password"] == "example-password"
    assert admin.get("/api/qr/wifi.png").content.startswith(b"\x89PNG")
    assert admin.post("/api/admin/auth_settings", {"admin_password": "short"}).code == 400
    assert admin.post("/api/admin/auth_settings", {"player_pin": "4821"}).code == 200 and auth.player_pin_required


def test_the_first_password_leaves_the_screen_with_the_first_sign_in(phone, auth, studio):
    studio.first_password, studio.show_qr_overlay = auth.first_boot_admin_password, True
    phone().sign_in(role="player")
    assert studio.show_qr_overlay
    phone().sign_in(role="admin", password=studio.first_password)
    assert not studio.show_qr_overlay and not studio.first_password


def test_guests_need_the_pin_once_there_is_one(phone, auth):
    auth.update_player_pin("4821")
    assert phone().post("/api/auth/login", {"role": "player"}).code == 401
    assert phone().post("/api/auth/login", {"role": "player", "pin": "4821"}).code == 200


def test_guessing_the_password_is_slowed_down(phone):
    codes = [phone().post("/api/auth/login", {"role": "admin", "password": f"guess {i}"}).code for i in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_signing_out(guest):
    assert guest.get("/api/auth/me").json["role"] == "player"
    answer = guest.post("/api/auth/logout")
    assert "Max-Age=0" in answer.headers["Set-Cookie"]


def test_status_tells_guests_only_what_they_need(phone, guest, admin):
    for device in (phone(), guest):
        assert not {"calib_status", "screen_cam_id", "temp"} & device.get("/api/status").json.keys()
    assert "calib_status" in admin.get("/api/status").json


# -- content ----------------------------------------------------------------------------------------
def test_pages_and_pictures(phone):
    device = phone()
    for path, kind in (("/", "text/html"), ("/portal.css", "text/css"), ("/portal.js", "text/javascript"), ("/font.ttf", "font/ttf")):
        answer = device.get(path)
        assert answer.code == 200 and answer.headers["Content-Type"].startswith(kind) and len(answer.content) > 1000
        assert answer.headers["X-Content-Type-Options"] == "nosniff" and answer.headers["X-Frame-Options"] == "DENY"
        assert "default-src 'self'" in answer.headers["Content-Security-Policy"]
    listed = device.get("/api/catalog").json
    assert listed["scenes"] == json.loads(json.dumps(catalog()))
    for scene in listed["scenes"]:
        assert device.get(scene["thumb"]).content.startswith(b"\xff\xd8"), scene["id"]
    head = device.ask("HEAD", "/portal.js")
    assert int(head.headers["Content-Length"]) > 1000 and not head.content


def test_the_page_uses_nothing_from_outside(phone):
    """The content policy forbids inline code, and there is no internet behind the hotspot."""
    page = phone().get("/").content.decode()
    assert "http://" not in page.replace("http://www.w3.org", "") and "https://" not in page
    assert "<script>" not in page and " onclick=" not in page and " style=" not in page


@pytest.mark.parametrize("path", ["/thumb/..%2F..%2Fauth.py", "/thumb/../../auth.py", "/thumb/", "/../server.py", "/server.py", "/api/nothing"])
def test_nothing_else_is_served(phone, path):
    assert phone().get(path).code == 404


@pytest.mark.parametrize("body", [b"", b"{", b"[1, 2]", b"\xff\xfe", b"null", b'{"volume": Infinity}'])
def test_broken_requests_get_an_answer(guest, body):
    assert guest.post("/api/play", body).code in (200, 400)


# -- taking turns -------------------------------------------------------------------------------
@pytest.fixture()
def other(phone):
    return phone("127.0.0.2").sign_in(role="player")


def test_nobody_else_can_touch_a_running_game(guest, other, studio):
    assert guest.post("/api/play", {"scene": "soccer"}).code == 200
    for meddling in ({"scene": "bowling"}, {"reset_scene": True}, {"clear_canvas": True}, {"paused": True}, {"volume": 0}, {"game_speed": 0.5}):
        assert other.post("/api/play", meddling).code == 409
    assert other.post("/api/turn", {"action": "stop"}).code == 409
    assert studio.scene_id == "soccer" and not studio.reset_scene_req and not studio.clear_canvas_req and not studio.paused and studio.volume == 80
    assert guest.post("/api/play", {"paused": True}).code == 200 and studio.paused


def test_signing_in_again_gives_no_second_place_and_no_other_identity(phone, guest, other, studio):
    guest.post("/api/play", {"scene": "soccer"})
    assert other.get("/api/status").json["turn"]["place"] is None
    for _ in range(3):
        other.sign_in(role="player")
        assert other.post("/api/turn", {"action": "ask"}).code == 200
    assert other.get("/api/status").json["turn"] | {"place": 0, "waiting": 1} == other.get("/api/status").json["turn"]
    # The window after joining and the browser of the same phone have different cookies.
    assert phone().sign_in(role="player").post("/api/play", {"scene": "bowling"}).code == 200 and studio.scene_id == "bowling"
    assert other.post("/api/turn", {"action": "leave"}).code == 200 and studio.turns.line == []


def test_stop_leads_to_the_menu_and_frees_the_remote(guest, other, studio):
    guest.post("/api/play", {"scene": "soccer"})
    assert guest.post("/api/turn", {"action": "stop"}).code == 200 and studio.scene_id == "menu"
    assert other.get("/api/status").json["turn"]["free"]
    assert other.post("/api/play", {"scene": "bowling"}).code == 200
    assert guest.post("/api/play", {"scene": "soccer"}).code == 409


def test_the_admin_can_always_step_in(guest, other, admin, studio):
    other.post("/api/play", {"scene": "soccer"})
    assert admin.post("/api/config", {"volume": 30}).code == 200
    assert other.get("/api/status").json["turn"]["yours"], "settings do not take the remote away"
    assert admin.post("/api/config", {"scene": "bowling"}).code == 200 and studio.scene_id == "bowling"
    turn = other.get("/api/status").json["turn"]
    assert not turn["yours"] and turn["by"] == "host" and other.post("/api/play", {"scene": "soccer"}).code == 409
    assert admin.post("/api/turn", {"action": "stop"}).code == 200 and studio.scene_id == "menu"


def test_the_admin_decides_who_may_use_a_phone(guest, other, admin, studio):
    guest.post("/api/play", {"scene": "soccer"})
    admin.post("/api/config", {"phones": "everyone"})
    assert other.post("/api/play", {"scene": "bowling"}).code == 200
    admin.post("/api/config", {"phones": "host"})
    assert other.post("/api/play", {"scene": "soccer"}).code == 403 and other.post("/api/turn", {"action": "stop"}).code == 403
    other.post("/api/turn", {"action": "ask"})
    assert studio.scene_id == "bowling" and studio.turns.line == []
    assert guest.post("/api/play", {"phones": "everyone"}).code in (400, 403) and studio.phones == "host"


def test_guests_open_no_setup_pictures(guest, admin, studio):
    assert guest.post("/api/play", {"scene": "camera_check"}).code == 403 and studio.scene_id != "camera_check"
    assert guest.post("/api/play", {"scene": "menu"}).code == 200
    assert guest.post("/api/turn", {"action": "dance"}).code == 400 and guest.post("/api/turn").code == 400
    assert admin.post("/api/config", {"scene": "camera_check"}).code == 200 and studio.scene_id == "camera_check"


def test_one_phone_cannot_use_up_the_studio(phone, guest, other):
    """It opens connections and keeps them. Everybody else still gets through."""
    greedy = []
    try:
        for _ in range(web.CONNECTIONS + 10):
            connection = http.client.HTTPConnection("127.0.0.1", guest.port, timeout=5)
            connection.connect()
            greedy.append(connection)
        refused = 0
        for connection in greedy[-5:]:
            try:
                connection.request("GET", "/api/auth/me")
                connection.getresponse().read()
            except (OSError, http.client.HTTPException):
                refused += 1
        assert refused == 5
        assert other.get("/api/status").code == 200
    finally:
        for connection in greedy:
            connection.close()


def test_a_phone_that_asks_without_end_is_slowed_down(monkeypatch, guest, other):
    naps = []
    monkeypatch.setattr(web.time, "sleep", naps.append)
    monkeypatch.setattr(web, "PER_SECOND", 0.001)
    monkeypatch.setattr(web, "BURST", 20)
    for _ in range(25):
        guest.get("/api/status")
    assert naps, "after the burst every answer takes its time"
    count = len(naps)
    other.get("/api/status")
    assert len(naps) == count


# -- light show ----------------------------------------------------------------------------------
@pytest.fixture()
def lights(studio, tmp_path):
    """The studio while a light show is on, without a display."""
    studio.apply({"mode": "lightshow"})
    studio.library = Library(engine(), tmp_path / "lightshow.db")
    studio.show = {"id": 1, "name": "Aurora Tunnel"}
    return studio


def test_only_the_admin_changes_between_games_and_light_show(guest, admin, studio):
    assert guest.post("/api/play", {"mode": "lightshow"}).code == 400 and studio.mode == "games"
    assert admin.post("/api/config", {"mode": "lightshow"}).code == 200 and studio.mode == "lightshow"
    assert admin.post("/api/config", {"mode": "party"}).code == 400
    assert guest.get("/api/status").json["mode"] == "lightshow" and guest.get("/api/status").json["show"] == {}


def test_nobody_chooses_games_during_a_light_show(guest, admin, lights):
    before = lights.scene_id
    for phone, path in ((guest, "/api/play"), (admin, "/api/config")):
        answer = phone.post(path, {"scene": "koi_pond"})
        assert answer.code == 409 and "light show" in answer.json["error"]
    assert guest.post("/api/turn", {"action": "ask"}).code == 409
    assert lights.scene_id == before and lights.turns.report("127.0.0.1", 300)["waiting"] == 0


def test_the_admin_leads_the_light_show(admin, lights):
    listed = admin.get("/api/lights?q=beat").json
    assert listed["count"] == 1 and listed["pictures"][0]["name"] == "Beat Rings"
    number = listed["pictures"][0]["id"]
    assert admin.get(f"/light/{number}.jpg").content[:2] == b"\xff\xd8"
    for data, wish in (({"action": "next"}, "next"), ({"action": "back"}, "back"), ({"action": "show", "id": number}, number)):
        assert admin.post("/api/lights", data).code == 200 and lights.show_wish == wish
    assert admin.post("/api/lights", {"action": "like", "id": number, "on": True}).code == 200
    assert [p["id"] for p in admin.get("/api/lights?pool=liked").json["pictures"]] == [number]
    lights.show, lights.show_wish = {"id": number}, None
    assert admin.post("/api/lights", {"action": "hide", "id": number, "on": True}).code == 200
    assert lights.show_wish == "next" and number not in lights.library.ids("all")


def test_the_admin_chooses_the_microphone(guest, admin, lights):
    lights.show["microphones"] = [{"id": "plughw:CARD=Series,DEV=0", "name": "Stereo"}]
    for device, code, after in (("plughw:CARD=Series,DEV=0", 200, "plughw:CARD=Series,DEV=0"), ("plughw:CARD=Gone,DEV=0", 404, "plughw:CARD=Series,DEV=0"),
                                (None, 404, "plughw:CARD=Series,DEV=0"), ("", 200, "")):
        assert admin.post("/api/lights", {"action": "microphone", "id": device}).code == code and lights.microphone == after
    assert guest.post("/api/lights", {"action": "microphone", "id": ""}).code == 403


def test_the_admin_fetches_the_large_collection(guest, admin, lights, monkeypatch):
    begun = []
    monkeypatch.setattr(lights.download, "start", lambda: not begun and not begun.append(True))
    assert guest.post("/api/lights", {"action": "download"}).code == 403 and not begun
    assert admin.post("/api/lights", {"action": "download"}).code == 200 and begun
    assert admin.post("/api/lights", {"action": "download"}).code == 409, "once is enough"
    assert "download" in admin.get("/api/status").json and "download" not in guest.get("/api/status").json


@pytest.mark.parametrize("data, code", [
    ({}, 404), ({"action": "show", "id": 999}, 404), ({"action": "show", "id": "1"}, 404), ({"action": "show", "id": True}, 404),
    ({"action": "show", "id": 10 ** 30}, 404), ({"action": "like", "id": 1}, 400), ({"action": "like", "id": 1, "on": "yes"}, 400),
    ({"action": "burn", "id": 1}, 400),
])
def test_wrong_wishes_for_the_light_show_are_refused(admin, lights, data, code):
    assert admin.post("/api/lights", data).code == code and lights.show_wish is None


def test_the_light_show_is_closed_to_guests_and_quiet_while_it_is_off(guest, admin, studio, lights):
    assert guest.get("/api/lights").code == 403 and guest.post("/api/lights", {"action": "next"}).code == 403
    for path in ("/api/lights?pool=stolen", "/api/lights?page=-1", "/api/lights?page=99999999999"):
        assert admin.get(path).code == 400
    for path in ("/light/../auth.json", "/light/x.jpg", "/light/999.jpg", "/light/99999999999999999999.jpg"):
        assert admin.get(path).code == 404
    studio.library = None
    assert admin.get("/api/lights").code == 409 and admin.post("/api/lights", {"action": "next"}).code == 409
    assert admin.get("/light/1.jpg").code == 404
