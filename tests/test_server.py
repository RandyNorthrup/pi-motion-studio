"""The controls over real HTTP: the captive portal, signing in, and what is served to whom."""

import gzip
import http.client
from io import BytesIO
import json
import re
import time
from types import SimpleNamespace
import zlib

from PIL import Image
import pytest

from motion_studio.auth import AuthManager
from motion_studio.lightshow import ears, finder, media
from motion_studio.lightshow.library import Library
from motion_studio.lightshow.drive import Drive
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Zone
from motion_studio.lightshow.native import engine
from motion_studio.lightshow.shows import CATALOG
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.web import server as web
from band import LINE, PHONE, WEBCAM, Band
from standin import table

APPLE = "/hotspot-detect.html"


class Phone:
    """A browser: keeps its cookie and its token."""

    def __init__(self, port, address="127.0.0.1"):
        self.port, self.address, self.cookie, self.token = port, address, "", ""
        self.patience = 5       # seconds that it waits for an answer

    def ask(self, method, path, data=None, host="127.0.0.1", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.patience, source_address=(self.address, 0))
        if self.cookie:
            headers["Cookie"] = self.cookie
        if self.token:
            headers.setdefault("X-CSRF-Token", self.token)
        body = None if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
        connection.request(method, path, body, {"Host": host, **headers})
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        if "Set-Cookie" in answer.headers:
            self.cookie = answer.headers["Set-Cookie"].split(";")[0]
        is_json = answer.headers["Content-Type"].startswith("application/json")
        return SimpleNamespace(code=answer.status, headers=answer.headers, content=content, json=json.loads(content) if is_json and content else None)

    def get(self, path, **options):
        return self.ask("GET", path, **options)

    def post(self, path, data=None, **options):
        return self.ask("POST", path, data if data is not None else {}, **options)

    def sign_in(self, password):
        answer = self.post("/api/login", {"password": password})
        assert answer.code == 200, answer.content
        self.token = answer.json["csrf"]
        return self


@pytest.fixture()
def auth(tmp_path):
    return AuthManager(tmp_path / "auth.json")


@pytest.fixture()
def password(auth):
    """The first one. The studio itself forgets it as soon as somebody has signed in."""
    return auth.first_password


@pytest.fixture()
def phone(studio, auth, tmp_path, monkeypatch):
    """Opens a new phone, not signed in. Another address makes it a different one."""
    monkeypatch.setattr(web, "load_wifi_info", lambda: {
        "ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.88.2:8080", "ap_enabled": True})
    studio.library, studio.show = Library(engine(), tmp_path / "lightshow.db"), {"id": 1, "name": "Aurora Tunnel"}
    running = web.start_studio_server(studio, auth, port=0, host="127.0.0.1")
    yield lambda *address: Phone(running.server_port, *address)
    running.shutdown()
    running.server_close()


@pytest.fixture()
def artist(phone, password):
    return phone().sign_in(password)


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


# -- signing in ---------------------------------------------------------------------------------
@pytest.mark.parametrize("path", sorted(path for path, (_, open_to_all) in web.Handler.POST.items() if not open_to_all))
def test_every_change_needs_a_session_and_a_token(phone, artist, path):
    assert phone().post(path).code == 401
    assert artist.post(path, **{"X-CSRF-Token": "wrong"}).code == 403


@pytest.mark.parametrize("path", [*sorted(path for path, (_, open_to_all) in web.Handler.GET.items() if not open_to_all), "/light/1.jpg"])
def test_strangers_see_nothing(phone, path):
    assert phone().get(path).code in (401, 404)


def test_who_am_i(phone, artist):
    assert phone().get("/api/me").json == {"signed_in": False, "csrf": "", "picture": ""}
    assert artist.get("/api/me").json == {"signed_in": True, "csrf": artist.token, "picture": ""}


def test_the_page_leads_to_the_picture_of_pi_home(phone, studio):
    studio.picture = ":8082/"
    assert phone().get("/api/me").json["picture"] == ":8082/", "also for somebody who is not signed in: the picture asks for a proof of its own"
    html = phone().get("/").content.decode()
    assert html.index('id="picture"') < html.index('id="gate"') < html.index('id="studio"'), "it is the first thing on the page"


def test_the_first_password_leaves_the_screen_with_the_first_sign_in(phone, auth, studio):
    studio.first_password, studio.show_qr_overlay = auth.first_password, True
    assert phone().post("/api/login", {"password": "a guess"}).code == 401 and studio.show_qr_overlay
    phone().sign_in(studio.first_password)
    assert not studio.show_qr_overlay and not studio.first_password


def test_guessing_the_password_is_slowed_down(phone):
    codes = [phone().post("/api/login", {"password": f"guess {i}"}).code for i in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_a_new_password_signs_out_everybody_else(phone, password, artist):
    other = phone().sign_in(password)
    assert artist.post("/api/password", {"password": "short"}).code == 400 and other.get("/api/status").code == 200
    answer = artist.post("/api/password", {"password": "a longer one"})
    artist.token = answer.json["csrf"]
    assert answer.code == 200 and other.get("/api/status").code == 401
    assert artist.post("/api/config", {"live": True}).code == 200, "whoever changed it stays"


def test_signing_out(artist):
    assert "Max-Age=0" in artist.post("/api/logout").headers["Set-Cookie"]


# -- content ----------------------------------------------------------------------------------------
def test_pages_and_pictures(phone):
    device = phone()
    style, script = re.findall(r'"(/all-[^"]+)"', device.get("/").content.decode())
    for path, kind in ("/", "text/html"), (style, "text/css"), (script, "text/javascript"), ("/medium.ttf", "font/ttf"), ("/semibold.ttf", "font/ttf"), ("/icon.svg", "image/svg+xml"):
        answer = device.get(path)
        assert answer.code == 200 and answer.headers["Content-Type"].startswith(kind) and len(answer.content) > 200
        assert answer.headers["X-Content-Type-Options"] == "nosniff" and answer.headers["X-Frame-Options"] == "DENY"
        assert "default-src 'self'" in answer.headers["Content-Security-Policy"]
    head, plain = device.ask("HEAD", script), device.get(script)
    assert int(head.headers["Content-Length"]) == len(plain.content) and not head.content and "Content-Encoding" not in plain.headers
    packed = device.get(script, **{"Accept-Encoding": "gzip, deflate"})
    assert packed.headers["Content-Encoding"] == "gzip" and gzip.decompress(packed.content) == plain.content and len(packed.content) < len(plain.content) / 3


def test_the_page_uses_nothing_from_outside(phone):
    """The content policy forbids inline code, and there is no internet behind the hotspot."""
    page = phone().get("/").content.decode()
    assert "http://" not in page and "https://" not in page
    assert "<script>" not in page and " onclick=" not in page and " style=" not in page


@pytest.mark.parametrize("path", ["/light/../auth.json", "/light/x.jpg", "/light/999.jpg", "/light/99999999999999999999.jpg", "/../server.py", "/server.py", "/api/nothing"])
def test_nothing_else_is_served(artist, path):
    assert artist.get(path).code == 404


@pytest.mark.parametrize("body", [b"", b"{", b"[1, 2]", b"\xff\xfe", b"null", b'{"show_seconds": Infinity}'])
@pytest.mark.parametrize("path", ["/api/config", "/api/lights", "/api/audio", "/api/mapping", "/api/ready", "/api/login", "/api/password"])
def test_broken_requests_get_an_answer(artist, path, body):
    assert artist.post(path, body).code in (200, 400, 401, 404)


# -- the show --------------------------------------------------------------------------------------
def test_settings(artist, studio):
    assert artist.post("/api/config", {"show_order": "loop", "blackout": True}).code == 200
    assert (studio.show_order, studio.blackout) == ("loop", True)
    answer = artist.post("/api/config", {"show_order": "sideways", "live": True})
    assert answer.code == 400 and answer.json["refused"].keys() == {"show_order"} and studio.live
    status = artist.get("/api/status").json
    assert status["show"]["name"] == "Aurora Tunnel" and status["blackout"] and status["audio"]["now"] is None


def test_all_settings_go_back_to_their_defaults(artist, studio):
    artist.post("/api/config", {"show_sensitivity": 250, "show_order": "loop", "osc": "open", "live": True})
    studio.choose_input("line", "TASCAM")
    studio.choose_speaker("off")
    status = artist.get("/api/status").json
    assert status["defaults"]["show_sensitivity"] == 100 and status["show_sensitivity"] == 250
    assert artist.post("/api/reset").code == 200
    status = artist.get("/api/status").json
    assert {name: status[name] for name in status["defaults"]} == {**status["defaults"], "live": True}, "the audience may be there"
    assert (studio.input, studio.speaker) == ("", "")


def test_effects_and_the_crossfader_go_back_as_well(artist, studio, files):
    act(artist, "effect", layer="", do="add", kind="hue")
    act(artist, "effect", layer="l1", do="add", kind="mirror")
    act(artist, "edit", edits=[{"part": "layers", "id": "l1", "value": {"side": "a", "move": {"source": "beat"}, "blend": "add", "name": "Left"}}])
    artist.post("/api/config", {"mix": 40})
    act(artist, "mix", to="b")
    before = studio.plans.mapping
    assert artist.post("/api/reset").code == 200
    layer, = studio.plans.mapping.layers
    assert not studio.plans.mapping.effects and (layer.effects, layer.side, layer.move) == ((), "", None) and (studio.mix, studio.mix_goal) == (0, None)
    assert (layer.name, layer.blend) == ("Left", "add"), "what somebody has made stays"
    act(artist, "undo")
    assert studio.plans.mapping == before


def test_a_ready_show_ends_with_all_settings_at_their_defaults(artist, studio):
    before = studio.plans.mapping
    studio.shows.start("birthday")
    studio.plans.change(studio.plans.mapping.with_zone(studio.plans.mapping.zones[0].id, name="Changed"))
    assert artist.post("/api/reset").code == 200
    assert not artist.get("/api/status").json["ready"]["on"] and studio.plans.mapping == before and not studio.plans.on, "nothing without colors stays on the wall"


def test_the_ways_to_connect_come_one_after_the_other(artist, phone):
    answer = artist.get("/api/ways").json
    assert [(way["line"], way["detail"], way["joins"]) for way in answer["ways"]] == [("TestNet", "Password  example-password", True), ("192.168.4.1", "", False)] and answer["bluetooth"] == ""
    for number in range(2):
        assert artist.get(f"/api/way.png?n={number}").content.startswith(b"\x89PNG")
    for number in "2", "-1", "x", "9" * 9:
        assert artist.get(f"/api/way.png?n={number}").code == 404
    assert phone().get("/api/ways").code == phone().get("/api/way.png?n=0").code == 401


def test_the_projection_shows_the_code_of_the_page(artist, studio):
    assert studio.card_page is None and artist.post("/api/way", {"n": 1}).code == 200 and studio.card_page == 1
    for number in 2, -1, "1", True, None:
        assert artist.post("/api/way", {"n": number}).code == 404 and studio.card_page == 1


def test_the_code_of_the_page_signs_a_device_in(artist, phone, auth):
    artist.get("/api/way.png?n=1")
    fresh = phone("127.0.0.2")
    assert fresh.post("/api/link", {"word": auth.invite()}).code == 200 and fresh.get("/api/status").code == 200


def test_without_a_hotspot_everything_leads_to_the_other_address(artist, phone, monkeypatch):
    network = {"ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.1.20", "addresses": ["http://192.168.1.20"], "wifi": "Home"}
    monkeypatch.setattr(web, "load_wifi_info", lambda: {**network, "ap_enabled": True})
    assert [way["line"] for way in artist.get("/api/ways").json["ways"]] == ["192.168.1.20", "TestNet", "192.168.4.1"]
    monkeypatch.setattr(web, "load_wifi_info", lambda: {**network, "ap_enabled": True, "addresses": ["http://127.0.0.1:8080"]})
    assert phone().get("/", host="studio.lan").headers["Location"] == "http://127.0.0.1:8080/?captive=1", "a phone stays in the network that it has come from"
    monkeypatch.setattr(web, "load_wifi_info", lambda: {**network, "ap_enabled": False})
    way, = artist.get("/api/ways").json["ways"]
    assert (way["line"], way["detail"]) == ("192.168.1.20", "In the Wi-Fi Home")
    assert phone().get("/", host="studio.lan").headers["Location"] == "http://192.168.1.20/?captive=1"


def test_leading_the_show(artist, studio):
    listed = artist.get("/api/lights?q=beat").json
    assert listed["count"] == 1 and listed["pictures"][0]["name"] == "Beat Rings"
    number = listed["pictures"][0]["id"]
    assert artist.get(f"/light/{number}.jpg").content[:2] == b"\xff\xd8"
    for data, wish in (({"action": "next"}, "next"), ({"action": "back"}, "back"), ({"action": "show", "id": number}, number)):
        assert artist.post("/api/lights", data).code == 200 and studio.show_wish == wish
    assert artist.post("/api/lights", {"action": "like", "id": number, "on": True}).code == 200
    assert [p["id"] for p in artist.get("/api/lights?pool=liked").json["pictures"]] == [number]
    studio.show, studio.show_wish = {"id": number}, None
    assert artist.post("/api/lights", {"action": "hide", "id": number, "on": True}).code == 200
    assert studio.show_wish == "next" and number not in studio.library.ids("all")


@pytest.mark.parametrize("data, code", [
    ({}, 404), ({"action": "show", "id": 999}, 404), ({"action": "show", "id": "1"}, 404), ({"action": "show", "id": True}, 404),
    ({"action": "show", "id": 10 ** 30}, 404), ({"action": "like", "id": 1}, 400), ({"action": "like", "id": 1, "on": "yes"}, 400),
    ({"action": "burn", "id": 1}, 400),
])
def test_wrong_wishes_are_refused(artist, studio, data, code):
    assert artist.post("/api/lights", data).code == code and studio.show_wish is None


def test_wrong_lists_are_refused_and_nothing_works_before_the_visuals_are_there(artist, studio):
    for path in ("/api/lights?pool=stolen", "/api/lights?page=-1", "/api/lights?page=99999999999"):
        assert artist.get(path).code == 400
    studio.library = None
    assert artist.get("/api/lights").code == 409 and artist.post("/api/lights", {"action": "next"}).code == 409
    assert artist.get("/light/1.jpg").code == 404


def test_fetching_the_large_collection(artist, studio, monkeypatch):
    begun = []
    monkeypatch.setattr(studio.download, "start", lambda: not begun and not begun.append(True))
    assert artist.post("/api/lights", {"action": "download"}).code == 200 and begun
    assert artist.post("/api/lights", {"action": "download"}).code == 409, "once is enough"


# -- audio inputs ------------------------------------------------------------------------------------
@pytest.fixture
def mixing(studio, monkeypatch):
    """A studio with a recorder, a webcam, a phone, a computer that nobody knows yet, and two outputs."""
    for name in "record", "player":
        monkeypatch.setattr(ears, name, getattr(ears, name))
    band = Band(studio.ears, (LINE, WEBCAM, PHONE))
    studio.ears.found.append(Input("computer:9", "Laptop", "computer"))        # somebody in the network
    band.play(0.3)
    studio.band = band
    return studio


def test_mixing_from_the_page(artist, mixing):
    def do(action, **facts):
        return artist.post("/api/audio", {"action": action, **facts}).code

    sounds = mixing.sounds
    status = artist.get("/api/status").json["audio"]
    assert [one["name"] for one in status["channels"]] == [LINE.name, WEBCAM.name, PHONE.name] and status["auto"] and status["usual"] == {"name": "TV or monitor", "on": True, "home": True} and status["strangers"] == [{"id": "computer:9", "name": "Laptop"}]
    assert do("set", id="line", set={"level": -6, "bass": 3}) == 200 and sounds.channel("line")["level"] == -6
    assert do("play", id="line", on=True) == 200 and sounds.plays("line") and do("play", id="webcam", on=False) == 200 and sounds.channel("webcam")["mute"] and not sounds.plays("webcam")
    assert do("follow", id="webcam") == 200 and sounds.chosen == ["webcam"] and not sounds.channel("webcam")["mute"], "whoever chooses it wants it on"
    assert do("follow", id="mix") == 200 and sounds.mix and [one["on"] for one in artist.get("/api/status").json["audio"]["follow"]] == [False, False, False, False, True]
    assert do("follow", id="") == 200 and sounds.auto
    assert do("default", id="line") == 200 and sounds.channel("line")["bass"] == 0 and sounds.channel("line")["level"] == -6 and sounds.plays("line")
    assert do("output", id="jack", on=True) == 200 and sounds.out == ["hdmi", "jack"] and do("usual") == 200 and sounds.out is None
    assert do("output", id="hdmi", on=False) == 200 and artist.get("/api/status").json["audio"]["trouble"] == {"text": "All outputs are off", "end": "Switch one on"}
    assert do("mend") == 200 and sounds.out is None and artist.get("/api/status").json["audio"]["trouble"] is None
    assert do("way", id="jack", set={"late": 30}) == 200 and sounds.way("jack")["late"] == 30 and do("master", level=-3) == 200 and sounds.master == -3
    assert do("use", id="computer:9") == 200 and mixing.computers["computer:9"] == "Laptop"
    assert do("remove", id="line") == 409, "it is plugged in"
    mixing.ears.found = [WEBCAM]
    assert do("remove", id="line") == 200 and "line" not in sounds.places


@pytest.mark.parametrize("wrong", [
    {"action": "set", "id": "line", "set": {"nothing": 1}}, {"action": "set", "id": "line", "set": {"level": "loud"}}, {"action": "set", "id": "line", "set": 5}, {"action": "set", "id": "gone", "set": {"level": 1}},
    {"action": "play", "id": "line", "on": "yes"}, {"action": "play", "id": "gone", "on": True}, {"action": "follow", "id": "gone"}, {"action": "output", "id": "moon", "on": True}, {"action": "way", "id": "jack", "set": {"late": None}}, {"action": "master"}, {"action": "master", "level": "x"},
    {"action": "follow", "id": ["line"]}, {"action": "input"}, {}, {"action": "auto", "on": "yes"}, {"action": "test", "id": "moon"}, {"action": "click", "on": 1},
])
def test_what_makes_no_sense_changes_nothing_at_the_mixer(artist, mixing, wrong):
    before = mixing.sounds.saved()
    answer = artist.post("/api/audio", wrong)
    assert answer.code == 400 and answer.json["error"] and mixing.sounds.saved() == before


def test_the_meters_come_as_a_stream(artist, mixing):
    mixing.ears.looked()        # as the page does. An input that nobody needs has rested until now
    mixing.band.play(0.2)
    connection = http.client.HTTPConnection("127.0.0.1", artist.port, timeout=5)
    connection.request("GET", "/api/meters", headers={"Cookie": artist.cookie, "Host": "127.0.0.1"})
    answer = connection.getresponse()
    lines = [json.loads(answer.readline()) for _ in range(3)]
    connection.close()
    assert set(lines[-1]) == {"in", "out", "sum", "picture"} and lines[-1]["in"]["line"][0] > 0.01


def test_searching_for_inputs_and_playing_a_test_sound(artist, studio, monkeypatch):
    asked = []
    monkeypatch.setattr(studio.ears, "look", lambda *, again=False: asked.append(again))
    assert artist.post("/api/audio", {"action": "scan"}).code == 200 and asked == [True]
    answer = artist.post("/api/audio", {"action": "test"})
    assert answer.code == 409 and "output" in answer.json["error"], "there is none"
    monkeypatch.setattr(studio.ears, "test", lambda _device: True)
    assert artist.post("/api/audio", {"action": "test"}).code == 200


def test_phones_connect_and_are_forgotten(artist, studio):
    assert artist.post("/api/audio", {"action": "visible", "on": True}).code == 409, "there is no Bluetooth here"
    done = []
    studio.ears.bluetooth = SimpleNamespace(show=lambda on: done.append(on) or True, forget=lambda address: address == "AA:BB", again=lambda: None, ready=True, visible=9, turned_down=frozenset(), paired=[],
                                            close=lambda: None)
    assert artist.post("/api/audio", {"action": "visible", "on": True}).code == 200 and done == [True]
    assert artist.post("/api/audio", {"action": "visible", "on": "yes"}).code == 400
    assert artist.post("/api/audio", {"action": "forget", "id": "AA:BB"}).code == 200
    assert artist.post("/api/audio", {"action": "forget", "id": "CC:DD"}).code == 400


def test_only_a_home_screen_ends_the_studio(artist, studio):
    assert artist.post("/api/home").code == 409 and studio.running and not artist.get("/api/status").json["home"]
    studio.home = True
    assert artist.get("/api/status").json["home"]
    assert artist.post("/api/home").code == 200
    until = time.monotonic() + 5
    while studio.running and time.monotonic() < until:
        time.sleep(0.01)
    assert not studio.running, "right after the answer has been sent"


# -- too much ------------------------------------------------------------------------------------------
def test_one_phone_cannot_use_up_the_studio(phone, password, artist):
    """It opens connections and keeps them. Everybody else still gets through."""
    greedy, other = [], phone("127.0.0.2").sign_in(password)
    try:
        for _ in range(web.CONNECTIONS + 10):
            connection = http.client.HTTPConnection("127.0.0.1", artist.port, timeout=5)
            connection.connect()
            greedy.append(connection)
        refused = 0
        for connection in greedy[-5:]:
            try:
                connection.request("GET", "/api/me")
                connection.getresponse().read()
            except (OSError, http.client.HTTPException):
                refused += 1
        assert refused == 5
        assert other.get("/api/status").code == 200
    finally:
        for connection in greedy:
            connection.close()


def test_a_phone_that_asks_without_end_is_slowed_down(monkeypatch, phone, password, artist):
    other, naps = phone("127.0.0.2").sign_in(password), []
    monkeypatch.setattr(web.time, "sleep", naps.append)
    monkeypatch.setattr(web, "PER_SECOND", 0.001)
    monkeypatch.setattr(web, "BURST", 20)
    for _ in range(25):
        artist.get("/api/status")
    assert naps, "after the burst every answer takes its time"
    count = len(naps)
    other.get("/api/status")
    assert len(naps) == count


# -- the mapping -----------------------------------------------------------------------------------
@pytest.fixture()
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "FOLDER", tmp_path / "media")


def act(artist, action, code=200, **data):
    answer = artist.post("/api/mapping", {"action": action, **data})
    assert answer.code == code, answer.content
    return answer.json


def test_working_on_a_mapping(artist, studio, files):
    begun = artist.get("/api/mapping").json
    assert not begun["on"] and [zone["id"] for zone in begun["mapping"]["zones"]] == ["z1"] and begun["setlists"] == {} and "cameras" in begun
    for step in 0.1, 0.2:
        after = act(artist, "edit", edits=[{"part": "zones", "id": "z1", "value": {"soft": step}}], gesture="drag 1")
    assert after["mapping"]["zones"][0]["soft"] == 0.2 and after["undo"]
    assert act(artist, "undo")["mapping"] == begun["mapping"], "a whole gesture is one step"
    assert act(artist, "redo")["mapping"]["zones"][0]["soft"] == 0.2 and act(artist, "redo", 409)["error"] == "There is nothing to do again"
    act(artist, "save", name="Club")
    act(artist, "switch", on=True)
    act(artist, "edit", edits=[{"part": "zones", "do": "delete", "id": "z1"}])
    assert studio.plans.on and act(artist, "load", name="Club")["mapping"]["zones"] and act(artist, "delete", name="Club")["saved"] == []
    act(artist, "wish", layer="l1", what="next")
    act(artist, "wish", layer="l1", what="pause")
    act(artist, "wish", layer="l1", what="go on")
    act(artist, "point", zone="z1", corner=2)
    assert list(studio.layer_wishes) == [("l1", "next"), ("l1", "pause"), ("l1", "go on")] and studio.pointing[:2] == ("z1", 2)
    status = artist.get("/api/status").json["mapping"]
    assert status["on"] and status["revision"] == studio.plans.revision


def test_a_shape_that_is_dragged_gets_short_answers(artist, studio, files):
    begun = artist.get("/api/mapping").json["revision"]
    edits = [{"part": "zones", "id": "z1", "value": {"soft": 0.3}}]
    short = act(artist, "edit", edits=edits, gesture="drag 1", brief=True)
    assert "mapping" not in short and (short["before"], short["revision"], short["undo"], short["redo"]) == (begun, begun + 1, True, False)
    assert studio.plans.mapping.zones[0].soft == 0.3
    assert act(artist, "edit", edits=edits, gesture="drag 1", brief=True)["revision"] == begun + 1, "nothing has changed"
    studio.plans.switch(True)
    assert act(artist, "edit", edits=[{"part": "zones", "id": "z1", "value": {"soft": 0.4}}], brief=True)["before"] == begun + 2, "so the page knows that somebody else has changed something"
    assert act(artist, "edit", 409, edits=[{"part": "zones", "id": "z7", "value": {"soft": 0.4}}], brief=True)["error"]
    assert act(artist, "edit", edits=[{"part": "zones", "id": "z1", "value": {"soft": 0.5}}])["mapping"]["zones"][0]["soft"] == 0.5, "a page from before an update knows only this answer"


def test_shapes_and_letters_over_the_network(artist, studio, files):
    forms = artist.get("/api/forms").json
    assert {"star", "heart"} <= set(forms["figures"]) and {"A", "z", "7"} <= set(forms["letters"]) and forms["figures"]["star"]["lines"][0]
    word = artist.get("/api/word?text=DJ%20Bo").json
    assert word["wide"] > 1.5 and len(word["lines"]) > 4
    assert artist.get("/api/word?text=").code == 404 and artist.get("/api/word?text=" + "A" * 99).code == 404 and artist.get("/api/word?text=%E6%97%A5").code == 404
    made = act(artist, "form", shape="text", text="D")
    zone = next(zone for zone in made["mapping"]["zones"] if zone["id"] == made["made"])
    assert (zone["shape"], zone["text"], zone["fit"], zone["name"]) == ("text", "D", "cover", "D")
    after = act(artist, "form", shape="text", text="J", beside=zone["id"])["mapping"]["zones"]
    assert min(x for x, _ in after[-1]["points"]) > max(x for x, _ in zone["points"]), "the next letter stands beside it"
    changed = act(artist, "reform", zone=zone["id"], shape="figure", figure="star")["mapping"]["zones"][0]
    assert (changed["figure"], changed["text"]) == ("star", "")
    content = {"kind": "color", "key": "", "name": "", "color": [255, 0, 0]}
    dressed = act(artist, "dress", zone=zone["id"], content=content)["mapping"]
    assert dressed["zones"][0]["layers"] != dressed["zones"][1]["layers"] and dressed["layers"][-1]["content"]["color"] == [255, 0, 0]
    assert len(act(artist, "travel", zone=zone["id"], kind="circle")["mapping"]["zones"][0]["path"]) > 3
    assert act(artist, "travel", zone=zone["id"], kind="")["mapping"]["zones"][0]["path"] == []
    for action, facts in (("form", {"shape": "figure", "figure": "sofa"}), ("form", {"shape": "text", "text": ""}), ("reform", {"zone": "z99", "shape": "ellipse"}),
                          ("dress", {"zone": "z99", "content": content}), ("travel", {"zone": zone["id"], "kind": "sofa"})):
        act(artist, action, 409, **facts)
    act(artist, "start over")
    assert studio.plans.mapping == Mapping() and len(act(artist, "undo")["mapping"]["zones"]) == 2


def test_effects_over_the_network(artist, studio, files):
    offer = artist.get("/api/effects").json
    assert offer["most"] == 6 and {"hue", "trails"} <= {kind["kind"] for kind in offer["kinds"]} and {kind["group"] for kind in offer["kinds"]} == set(offer["groups"])
    assert offer["sources"]["bass"] == "Bass" and offer["shapes"]["sine"] == "Smooth" and 4 in offer["lengths"]
    plans, begun = studio.plans, studio.plans.revision
    made = act(artist, "effect", layer="", do="add", kind="hue")
    assert (made["made"], made["before"], made["revision"], made["undo"]) == ("e1", begun, begun + 1, True) and "mapping" not in made
    act(artist, "effect", layer="l1", do="add", kind="mirror")
    for place in 0.2, 0.4:
        act(artist, "effect", layer="", do="turn", id="e1", turns=[[1, place]], gesture="slide 1")
    act(artist, "effect", layer="", do="drive", id="e1", knob=0, drive={"source": "bass"})
    act(artist, "effect", layer="", do="drive", id="e1", knob=0, drive={"calm": 0.8})
    effect = plans.mapping.effects[0]
    assert effect.knobs[0] == 0.4 and effect.moves[0] == Drive("bass", calm=0.8) and plans.mapping.layers[0].effects[0].kind == "mirror"
    act(artist, "undo"), act(artist, "undo"), act(artist, "undo")
    assert plans.mapping.effects[0].knobs[0] == 0.33 and not plans.mapping.effects[0].moves, "sliding a knob is one step"
    for facts in ({"do": "burn"}, {"do": "add", "kind": "sofa"}, {"do": "turn", "id": "e1", "turns": [[9, 1]]}, {"do": "turn", "id": "e1", "turns": [[1, "1"]]}, {"do": "turn", "id": "e1", "turns": [1]},
                  {"do": "drive", "id": "e1", "knob": 1, "drive": {"source": "moon"}}, {"do": "delete", "id": "e7"}, {"do": "clear", "layer": "l9"}):
        act(artist, "effect", 409, **{"layer": "", **facts})
    act(artist, "mix", to="b")
    assert studio.mix_goal == 1 and act(artist, "mix", 409, to="c")["error"]


def test_setlists_over_the_network(artist, studio, files):
    entry = {"id": "e1", "kind": "shuffle", "pool": "liked", "length": 8, "unit": "bars"}
    assert act(artist, "setlist", name="Opening", setlist={"entries": [entry]})["setlists"]["Opening"]["entries"][0]["unit"] == "bars"
    act(artist, "edit", edits=[{"part": "layers", "id": "l1", "value": {"content": {"kind": "setlist", "key": "Opening", "name": "Opening"}}}])
    after = act(artist, "setlist", name="Warm-up", old="Opening", setlist={"entries": [entry], "end": "stop"})
    assert list(after["setlists"]) == ["Warm-up"] and after["mapping"]["layers"][0]["content"]["key"] == "Warm-up"
    act(artist, "setlist", 409, name="Broken", setlist={"entries": [{}]})
    assert act(artist, "delete setlist", name="Warm-up")["setlists"] == {}


@pytest.mark.parametrize("data, code", [
    ({}, 400), ({"action": "burn"}, 400), ({"action": "edit"}, 409), ({"action": "switch", "on": "yes"}, 409), ({"action": "undo"}, 409), ({"action": "load", "name": "x"}, 409),
    ({"action": "wish", "layer": "l1", "what": "next"}, 409), ({"action": "save", "name": " "}, 409), ({"action": "save"}, 409), ({"action": "forget", "key": "../auth.json"}, 409),
    ({"action": "setlist", "name": "x", "setlist": 5}, 409), ({"action": "find", "how": "camera", "camera": "99"}, 409), ({"action": "find", "how": "magic"}, 409),
])
def test_what_makes_no_sense_changes_nothing(artist, studio, files, data, code):
    before = studio.plans.report()
    answer = artist.post("/api/mapping", data)
    assert answer.code == code and answer.json["error"][0].isupper() and studio.plans.report() == before


def test_one_layer_too_many_is_explained(artist, studio, files):
    studio.refusal = lambda mapping: "This is one layer too many." if len(mapping.layers) > 1 else ""
    answer = act(artist, "edit", 409, edits=[{"part": "layers", "do": "add", "value": {}}])
    assert answer["error"] == "This is one layer too many." and len(studio.plans.mapping.layers) == 1


def test_files_go_to_the_studio(phone, artist, files):
    data = BytesIO()
    Image.new("RGB", (300, 200), (250, 0, 0)).save(data, "PNG")
    assert phone().post("/api/file?name=red.png", data.getvalue()).code == 401
    assert artist.post("/api/file?name=red.png", data.getvalue(), **{"X-CSRF-Token": "wrong"}).code == 403
    answer = artist.post("/api/file?name=red.png", data.getvalue())
    assert answer.code == 200 and answer.json["key"] == "red.jpg" and answer.json["media"][0]["name"] == "red"
    assert artist.get("/media/red.jpg").content[:2] == b"\xff\xd8" and phone().get("/media/red.jpg").code == 404
    for path in "/media/..%2Fauth.json", "/media/%2E%2E/auth.json", "/media/", "/media/.red.jpg.thumb":
        assert artist.get(path).code == 404
    assert artist.post("/api/file?name=red.exe", b"MZ").json["error"].startswith("Only pictures")
    assert act(artist, "forget", key="red.jpg")["media"] == [] and artist.get("/media/red.jpg").code == 404


def test_finding_zones_over_the_network(artist, studio, files, monkeypatch):
    pytest.importorskip("cv2")
    assert artist.get("/api/found.jpg").code == 404 and artist.post("/api/photo", b"early").code == 409
    studio.live = True
    assert "In front of people" in act(artist, "find", 409, how="phone")["error"]
    studio.live = False
    assert act(artist, "find", how="phone")["finder"]["state"] == "photo" and act(artist, "find", 409, how="phone")
    assert artist.post("/api/photo", b"this is no photo").code == 200
    until = time.monotonic() + 10
    while studio.finder.state != "photo" and time.monotonic() < until:
        time.sleep(0.01)
    assert "cannot be read" in artist.get("/api/mapping").json["finder"]["problem"]
    assert act(artist, "find", how="stop")["finder"]["state"] == ""
    studio.finder.picture = b"\xff\xd8 a room"
    assert artist.get("/api/found.jpg").content == b"\xff\xd8 a room"
    monkeypatch.setattr(finder, "works", lambda: False)
    assert "python3-opencv" in act(artist, "find", 409, how="phone")["error"]


def test_a_visual_has_a_picture_under_its_key(artist):
    first = artist.get("/api/lights").json["pictures"][0]
    assert artist.get(f"/light/key/{first['key']}.jpg").content == artist.get(f"/light/{first['id']}.jpg").content
    assert artist.get("/light/key/nothing.jpg").code == 404


def test_the_code_on_the_projection_signs_in_one_device(studio, auth, phone):
    studio.first_password, studio.show_qr_overlay = "ABCD-EFGHJ", True
    word, tablet = auth.invite(), phone()
    assert word == auth.invite() and len(word) >= 12, "it stays the same while nobody has used it"
    assert tablet.post("/api/link", {"word": "something"}).code == 401 and studio.show_qr_overlay
    answer = tablet.post("/api/link", {"word": word})
    assert answer.code == 200 and answer.json["signed_in"] and not studio.show_qr_overlay and not studio.first_password
    tablet.token = answer.json["csrf"]
    assert tablet.get("/api/status").code == 200 and tablet.post("/api/config", {"blackout": True}).code == 200 and studio.blackout
    assert phone().post("/api/link", {"word": word}).code == 401, "it is good for one device"
    assert auth.invite() != word


def test_a_code_is_good_only_while_it_is_shown_and_cannot_be_guessed(auth, phone, monkeypatch):
    word = auth.invite()
    assert not auth.accept("", "10.0.0.7")[0]
    monkeypatch.setattr(auth, "_invited", time.monotonic() - 1)
    assert not auth.accept(word, "10.0.0.8")[0] and auth.invite() != word
    codes = [phone().post("/api/link", {"word": f"guess {number}"}).code for number in range(8)]
    assert codes[0] == 401 and codes[-1] == 429
    assert phone().post("/api/link", {"word": auth.invite()}).code == 429


# -- the beat, and OSC ----------------------------------------------------------------------------
@pytest.fixture()
def synced(studio):
    """A studio with a clock and with something to move, but without the network."""
    studio.parameters = table()[0]
    studio.sync = Sync(studio, network=False)
    studio.clock = studio.sync.clock
    yield studio
    studio.sync.close()


def test_nobody_has_to_follow_the_beat(studio, artist):
    studio.parameters = None
    assert artist.get("/api/status").json["sync"] is None
    assert artist.post("/api/sync", {"action": "tap"}).code == 409 and artist.get("/api/touchosc").code == 404


def test_the_beat_is_tapped_and_moved(synced, artist):
    for at in (5000, 5500, 6000.5):         # on the clock of the phone: how long the messages need does not count
        assert artist.post("/api/sync", {"action": "tap", "at": at}).code == 200
    synced.sync.tick(time.monotonic())
    state = artist.get("/api/status").json["sync"]
    assert state["source"] == "tap" and state["tempo"] == pytest.approx(120, abs=0.1) and 0 <= state["place"] < 4
    for at in ("now", None, True, [1], 1e300):
        assert artist.post("/api/sync", {"action": "tap", "at": at}).code == 200, "whoever has no clock can tap as well"
    assert artist.post("/api/sync", {"action": "nudge", "by": 10}).code == 200 and synced.sync_offset == 10
    assert artist.post("/api/sync", {"action": "nudge", "by": -30}).code == 200 and synced.sync_offset == -20
    assert artist.post("/api/sync", {"action": "downbeat"}).code == 200
    position = synced.clock.bar_position
    assert min(position, 4 - position) <= 0.5
    synced.sync.tracker.tempo, leaned = 100.0, []
    synced.sync.tracker.lean = leaned.append
    assert artist.post("/api/sync", {"action": "double"}).code == artist.post("/api/sync", {"action": "half"}).code == 200 and leaned == [200, 50]
    assert artist.post("/api/config", {"sync_source": "link", "sync_offset": 40}).code == 200 and synced.sync_source == "link"


@pytest.mark.parametrize("data", [
    {}, {"action": "nudge"}, {"action": "nudge", "by": "10"}, {"action": "nudge", "by": True}, {"action": "nudge", "by": 1e9}, {"action": "fly"}, {"action": ["tap"]},
    {"action": "pair", "id": "10.0.0.5", "on": True}, {"action": "pair", "id": "10.0.0.5"}, {"action": "pair", "on": "yes"},
])
def test_nonsense_moves_no_beat(synced, artist, data):
    assert artist.post("/api/sync", data).code == 400 and synced.sync_offset == 0 and not synced.osc_paired


def test_a_device_is_let_in_and_sent_away(synced, artist):
    assert artist.get("/api/status").json["sync"]["osc"]["mode"] == "off"        # until the loop turns
    synced.sync.tick(time.monotonic())
    assert artist.get("/api/status").json["sync"]["osc"]["mode"] == "paired"
    synced.sync.osc.read(b"/show/next\0\0,f\0\0?\x80\0\0", "10.0.0.5", 9000, time.monotonic())
    osc = artist.get("/api/status").json["sync"]["osc"]
    assert osc["asking"] == ["10.0.0.5"] and not osc["paired"]
    assert artist.post("/api/sync", {"action": "pair", "id": "10.0.0.5", "on": True}).code == 200 and list(synced.osc_paired) == ["10.0.0.5"]
    osc = artist.get("/api/status").json["sync"]["osc"]
    assert osc["paired"] == ["10.0.0.5"] and not osc["asking"]
    assert artist.post("/api/sync", {"action": "pair", "id": "10.0.0.5", "on": False}).code == 200 and not synced.osc_paired


def test_whoever_is_signed_in_may_move_the_faders(synced, artist):
    """The tablet that has fetched its layout here does not have to be let in as well."""
    synced.sync.tick(time.monotonic())
    assert artist.get("/api/status").code == 200
    fader = b"/show/blackout\0\0,f\0\0?\x80\0\0"
    synced.sync.osc.read(fader, "127.0.0.1", 9000, time.monotonic())
    osc = artist.get("/api/status").json["sync"]["osc"]
    assert osc["paired"] == ["127.0.0.1"] and not osc["asking"] and list(synced.osc_paired) == ["127.0.0.1"]
    assert artist.post("/api/sync", {"action": "pair", "id": "127.0.0.1", "on": False}).code == 200
    artist.get("/api/status")
    synced.sync.osc.read(fader, "127.0.0.1", 9000, time.monotonic())
    assert artist.get("/api/status").json["sync"]["osc"]["paired"] == []        # sent away is sent away


def test_a_stranger_at_the_door_vouches_for_nobody(synced, phone):
    synced.sync.tick(time.monotonic())
    assert phone().get("/api/status").code == 401
    synced.sync.osc.read(b"/show/next\0\0,f\0\0?\x80\0\0", "127.0.0.1", 9000, time.monotonic())
    assert synced.sync.osc.status()["asking"] == ["127.0.0.1"]


def test_the_layout_for_touchosc_is_a_download(studio, artist):
    studio.sync, sizes, artist.patience = Sync(studio, network=False), {}, 30       # the file is made for each one who asks. This is about what is in it, and not about how long that takes on a busy computer
    for size in ("tablet", "phone"):
        answer = artist.get(f"/api/touchosc?for={size}")
        assert answer.code == 200 and f"Motion-Studio-{size}.tosc" in answer.headers["Content-Disposition"]
        sizes[size] = zlib.decompress(answer.content)
        assert sizes[size].startswith(b"<?xml")
    assert sizes["tablet"] != sizes["phone"] and artist.get("/api/touchosc?for=watch").code == 404
    studio.sync.close()


# -- the ready shows ---------------------------------------------------------------------------------
def test_choosing_a_ready_show(artist, studio):
    found = artist.get("/api/ready").json
    assert list(found["groups"].values()) == ["Occasions", "Festival and concert"] and [show["number"] for show in found["shows"]] == list(range(1, len(CATALOG) + 1))
    wedding = next(show for show in found["shows"] if show["key"] == "wedding")
    assert (wedding["title"], [field["key"] for field in wedding["fields"]]) == ("Wedding", ["names", "date"]) and wedding["about"]
    assert artist.get("/api/status").json["ready"] == {"on": "", "parts": [], "redo": ""}

    before = studio.plans.mapping
    answer = artist.post("/api/ready", {"action": "start", "show": "wedding", "words": {"names": "Zo\u00eb & \u00c1ngel", "nothing": 1}})
    assert answer.code == 200 and answer.json["on"] == "wedding"
    state = artist.get("/api/status").json["ready"]
    assert state["title"] == "Wedding" and [name for _, name in state["parts"]] == ["Welcome", "Dinner", "First dance", "Party"] and state["undo"] and state["words"]
    assert state["layer"] in {layer.id for layer in studio.plans.mapping.layers} and "Zo\u00eb & \u00c1ngel" in {zone.text for zone in studio.plans.mapping.zones}
    fields = next(show for show in artist.get("/api/ready").json["shows"] if show["key"] == "wedding")["fields"]
    assert [field["value"] for field in fields] == ["Zo\u00eb & \u00c1ngel", ""], "the words are there again"

    assert artist.post("/api/ready", {"action": "end"}).json["kept"] == "" and studio.plans.mapping == before and not studio.plans.on
    assert artist.post("/api/ready", {"action": "end"}).code == 409, "there is none"
    artist.post("/api/ready", {"action": "start", "show": "techno"})
    studio.plans.change(studio.plans.mapping.with_zone(studio.plans.mapping.zones[0].id, name="Changed"))
    assert artist.post("/api/ready", {"action": "end"}).json["kept"] in studio.plans.saved and studio.plans.mapping == before, "also after somebody has changed it"


def test_undo_and_redo_tell_when_a_whole_show_goes_or_comes(artist, studio, files):
    act(artist, "effect", layer="", do="add", kind="hue")
    act(artist, "undo")
    assert not studio.toast[0] and artist.get("/api/status").json["ready"]["redo"] == "", "a usual step needs no words"
    studio.shows.start("birthday")
    artist.post("/api/ready", {"action": "end"})
    assert artist.get("/api/status").json["ready"]["redo"] == "Birthday"
    act(artist, "redo")
    assert artist.get("/api/status").json["note"][1] == "Birthday is on again" and studio.shows.on() == "birthday"
    act(artist, "undo")
    assert "Birthday has ended. Redo" in artist.get("/api/status").json["note"][1] and studio.toast[2] == 0, "the audience does not have to read it"


def test_what_a_ready_show_refuses(artist, studio):
    before = studio.plans.mapping
    for data, code, about in (({"action": "start", "show": "wedding", "words": {"names": "x" * 41}}, 409, "room for 40"), ({"action": "start", "show": "wedding", "words": {"names": "\U0001f382"}}, 409, "leave it out"),
                              ({"action": "start", "show": "nothing"}, 409, "no such show"), ({"action": "start", "show": ["wedding"]}, 409, "no such show"), ({"action": "dance"}, 400, "Unknown")):
        answer = artist.post("/api/ready", data)
        assert answer.code == code and about in answer.json["error"], data
    assert studio.plans.mapping == before


def test_a_visual_that_nobody_would_see_is_asked_about(artist, studio):
    number = studio.library.ids("all")[0]
    wish = {"action": "show", "id": number}
    studio.shows.start("wedding")
    question = artist.post("/api/lights", wish).json["ask"]
    assert question["title"] == "End Wedding and play this?" and "Wedding" in question["yes"] and studio.show_wish is None and studio.shows.on() == "wedding"
    assert artist.post("/api/lights", {**wish, "sure": True}).json == {"ok": True} and studio.show_wish == number and not studio.shows.on() and not studio.plans.on
    # A mapping of somebody, with nothing but a color
    studio.show_wish = None
    studio.plans.change(Mapping((Layer("mine", "Mine", Content("color", color=(1, 2, 3))),), (Zone("z", "Window", layers=("mine",)),)))
    studio.plans.switch(True)
    mine = studio.plans.mapping
    assert "mapping off" in artist.post("/api/lights", wish).json["ask"]["title"] and studio.show_wish is None
    assert artist.post("/api/lights", {**wish, "sure": True}).code == 200 and studio.show_wish == number and studio.plans.mapping == mine and not studio.plans.on, "it stays as it is"
    assert "ask" not in artist.post("/api/lights", wish).json


def test_a_visual_that_strobes_is_asked_about_while_the_filter_is_on(artist, studio, monkeypatch):
    number = studio.library.ids("all")[0]
    monkeypatch.setattr(studio.library, "strobes", lambda _number: True)
    question = artist.post("/api/lights", {"action": "show", "id": number}).json["ask"]
    assert "seizures" in question["text"] and studio.show_wish is None
    studio.shows.start("jazz")
    question = artist.post("/api/lights", {"action": "show", "id": number}).json["ask"]
    assert question["title"].startswith("End Jazz") and "seizures" in question["text"], "both in one question"
    studio.shows.end()
    studio.apply({"show_calm": False})
    assert artist.post("/api/lights", {"action": "show", "id": number}).json == {"ok": True} and studio.show_wish == number


def test_the_pictures_of_the_ready_shows(artist, phone):
    for key in CATALOG:
        answer = artist.get(f"/ready/{key}.jpg")
        assert answer.code == 200 and answer.headers["Content-Type"] == "image/jpeg" and answer.content[:2] == b"\xff\xd8"
    assert artist.get("/ready/../forms.json").code == artist.get("/ready/nothing.jpg").code == 404
    stranger = phone("127.0.0.3")
    assert stranger.get("/ready/wedding.jpg").code == 404 and stranger.get("/api/ready").code == 401 and stranger.post("/api/ready", {"action": "end"}).code == 401


# -- the projection as a video ---------------------------------------------------------------------
class Line:
    """What Pi Home sends: a line about the video, and then the video in pieces."""

    def __init__(self, *pieces, slow=0.0):
        self.pieces, self.closed, self.slow = list(pieces), 0, slow

    def recv(self, _most):
        if not self.pieces:
            return b""
        piece = self.pieces.pop(0)
        if isinstance(piece, Exception):
            raise piece
        return piece

    def __enter__(self):
        return self

    def __exit__(self, *_):
        time.sleep(self.slow)
        self.closed += 1


@pytest.mark.parametrize("pieces", [
    [b'{"codecs": "avc1.42C028"}\n', b"moov", b"moof"], [b'{"codecs": "avc1', b'.42C028"}\nmoo', b"vmoof"], [b'{"codecs": "avc1.42C028"}\nmoovmoof'],
], ids=["the line alone", "in the middle of a word", "all at once"])
def test_the_video_of_the_projection_is_handed_on(artist, monkeypatch, pieces):
    line = Line(*pieces)
    monkeypatch.setattr(web.eye, "look", lambda: line)
    answer = artist.get("/live.mp4")
    assert answer.code == 200 and answer.content == b"moovmoof" and answer.headers["Content-Type"] == 'video/mp4; codecs="avc1.42C028"'
    assert answer.headers["Connection"] == "close" and line.closed == 1


@pytest.mark.parametrize("line", [Line(slow=0.2), Line(b"no facts\n"), Line(b"{}\n"), Line(TimeoutError("too late"))], ids=["nothing", "nonsense", "no format", "too late"])
def test_without_a_video_the_page_is_told_so(artist, monkeypatch, line):
    monkeypatch.setattr(web.eye, "look", lambda: line)
    answer = artist.get("/live.mp4")
    assert answer.code == 503 and "no video" in answer.json["error"] and line.closed == 1


def test_only_who_has_signed_in_sees_the_projection(phone, artist, monkeypatch, tmp_path):
    monkeypatch.setattr(web.eye, "look", lambda: pytest.fail("nobody may look"))
    assert phone().get("/live.mp4").code == 401 and artist.ask("HEAD", "/live.mp4").code == 405
    monkeypatch.setattr(web.eye, "EYES", (tmp_path / "small.sock", tmp_path / "eye.sock"))
    assert artist.get("/api/status").json["eye"] is False
    (tmp_path / "eye.sock").touch()
    assert artist.get("/api/status").json["eye"] is True


def test_no_video_without_the_service(artist):
    assert artist.get("/live.mp4").code == 503
