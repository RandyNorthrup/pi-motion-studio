"""The room behind the shapes of the Mapping page, with cameras that only exist here."""

from io import BytesIO
import http.client
import threading
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from motion_studio import config
from motion_studio.auth import AuthManager
from motion_studio.lightshow import finder
from motion_studio.lightshow.mapping import Mistake
from motion_studio.web import camera, server as web
from test_server import Phone

CAMERAS = [{"id": "0", "name": "Desk Camera"}, {"id": "2", "name": "Wall Camera"}]
SQUARE = [[0.1, 0.1], [0.9, 0.12], [0.88, 0.9], [0.12, 0.88]]


def jpeg(shade=0, size=(64, 36), **more):
    file = BytesIO()
    Image.new("RGB", size, (shade, 90, 160)).save(file, "JPEG", **more)
    return file.getvalue()


class Fake:
    """A camera whose pictures get brighter one after the other. ``log`` tells what has happened to all of them."""

    log, gone, pause = [], False, 0.01

    def __init__(self, number):
        if Fake.gone:
            raise OSError("The camera cannot be opened. Perhaps another program uses it.")
        self.number, self.count = number, 0
        Fake.log.append(("open", number))

    def read(self):
        time.sleep(Fake.pause)
        if Fake.gone:
            raise OSError("The camera gives no picture any more. Is it still connected?")
        self.count += 1
        return jpeg(self.count * 20 % 250)

    def close(self):
        Fake.log.append(("close", self.number))


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(Fake, "log", [])
    monkeypatch.setattr(Fake, "gone", False)
    monkeypatch.setattr(finder, "cameras", lambda: CAMERAS)
    monkeypatch.setattr(camera.Room.__init__, "__defaults__", (Fake, None))


@pytest.fixture()
def room(studio):
    made = camera.Room(studio)
    yield made
    made.video.leave()


@pytest.fixture()
def display(studio):
    """Somebody who draws what the finder wants to see on the projection. ``seen`` is all of that, in its order."""
    seen, over = [], threading.Event()

    def draw():
        while not over.is_set():
            looking = studio.finder
            pattern = looking._screen if looking._screen is not None else looking._put if time.monotonic() < looking._until else None
            looking._of = pattern
            if pattern is not None and not any(pattern is each for each in seen):
                seen.append(pattern)
            looking.shown()
            time.sleep(0.002)
    thread = threading.Thread(target=draw, daemon=True)
    thread.start()
    yield seen
    over.set()
    thread.join()


def soon(what, seconds=5.0):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if what():
            return True
        time.sleep(0.01)
    return False


# -- one reader --------------------------------------------------------------------------------------------------------------------
def test_everybody_looks_through_one_reader_that_stops_after_the_last_one():
    video = camera.Video(Fake, rest=0.1)
    with video.look("0") as one, video.look("0") as other:
        first, second = one(), other()
        assert first and second and one() != first and video.on == "0"
    assert Fake.log == [("open", "0")], "somebody may come back at once"
    with video.look("0") as again:
        assert again()
    assert soon(lambda: not video.on) and Fake.log == [("open", "0"), ("close", "0")]
    with video.look("0") as later:
        assert later() and Fake.log[-1] == ("open", "0")
    video.leave()


def test_another_camera_takes_the_place_of_the_first():
    video = camera.Video(Fake)
    with video.look("0") as one:
        assert one()
        with video.look("2") as other:
            assert other() and video.on == "2" and Fake.log == [("open", "0"), ("close", "0"), ("open", "2")]
            for _ in range(3):
                assert one() is None, "it does not get the pictures of the other one"
    video.leave()
    assert not video.on


def test_a_slow_device_gets_the_newest_picture_and_not_all_of_them():
    video = camera.Video(Fake)
    with video.look("0") as following:
        following()
        before = video._number
        time.sleep(0.2)
        following()
        assert video._number > before + 4
        before = time.monotonic()
        following(0.15)
        assert time.monotonic() - before >= 0.15, "a picture that is young enough"
    video.leave()


def test_a_camera_that_is_unplugged_says_so_and_can_come_back():
    video = camera.Video(Fake)
    with video.look("0") as following:
        assert following()
        Fake.gone = True
        with pytest.raises(OSError, match="still connected"):
            while following():
                pass
    assert Fake.log[-1] == ("close", "0") and not video.on
    with video.look("0") as following, pytest.raises(OSError, match="cannot be opened"):
        following()
    Fake.gone = False
    with video.look("0") as following:
        assert following()
    video.leave()


# -- pictures of cameras --------------------------------------------------------------------------------------------------------------
def test_a_picture_without_tables_gets_them():
    """Many cameras leave out what is the same in every JPEG. Some browsers and systems then show nothing."""
    full = jpeg(40, (320, 180))
    bare, at = full[:2], 2
    while full[at + 1] != 0xDA:
        size = 2 + int.from_bytes(full[at + 2:at + 4], "big")
        bare += full[at:at + size] if full[at + 1] != 0xC4 else b""
        at += size
    bare += full[at:]
    mended = camera.whole(bare + bytes(500))        # and a camera may leave rubbish after it
    assert b"\xff\xc4" not in bare and len(mended) == len(full) and camera.whole(full + bytes(9)) == full
    assert np.array_equal(np.asarray(Image.open(BytesIO(mended))), np.asarray(Image.open(BytesIO(full))))
    assert [camera.whole(wrong) for wrong in (b"", b"no picture", full[:200], b"\xff\xd8\xff\xe0\x00\x04ab\xff\xd9")] == [None] * 4


class Reader:
    """A camera as OpenCV shows it. ``raw`` is what it gives while nobody asks OpenCV to translate."""

    def __init__(self, raw):
        self.raw, self.asked, self.translates = raw, {}, True

    def set(self, key, value):
        self.asked[key] = value
        return True

    def grab(self):
        time.sleep(0.01)
        return self.raw is not None

    def retrieve(self):
        return True, np.zeros((480, 640, 3), np.uint8) if self.asked.get(finder.cv2.CAP_PROP_CONVERT_RGB) else self.raw


@pytest.mark.parametrize("kind", ["jpeg", "other"])
def test_the_camera_packs_its_pictures_and_only_others_are_packed_here(monkeypatch, kind):
    pytest.importorskip("cv2")
    finder.load()
    raw = np.frombuffer(jpeg(9), np.uint8)[None] if kind == "jpeg" else np.zeros((720, 1280, 2), np.uint8)
    reader, closed = Reader(raw), []
    monkeypatch.setattr(finder, "Camera", lambda _number: SimpleNamespace(reader=reader, close=lambda: closed.append(True)))
    webcam = camera.Webcam("0")
    began = time.monotonic()
    pictures = [webcam.read() for _ in range(3)]
    assert 0.15 < time.monotonic() - began < 0.6, "about ten in a second, however many the camera gives"
    assert (pictures[0] == jpeg(9)) == (kind == "jpeg") and Image.open(BytesIO(pictures[-1])).size == ((64, 36) if kind == "jpeg" else (640, 480))
    reader.raw = None
    with pytest.raises(OSError, match="still connected"):
        webcam.read()
    webcam.close()
    assert closed


# -- lining up ----------------------------------------------------------------------------------------------------------------------------
class Watching(Fake):
    """A camera that sees a room of the tests of the finder, with what is on the projection."""

    studio = room = None

    def read(self):
        time.sleep(0.01)
        pattern = self.studio.finder._of
        file = BytesIO()
        Image.fromarray(self.room.photo(np.zeros((180, 320), np.uint8) if pattern is None else pattern)).save(file, "JPEG", quality=88)
        return file.getvalue()


@pytest.fixture()
def watched(studio, monkeypatch):
    """A room that is lined up with a camera that really looks at it."""
    pytest.importorskip("cv2")
    from test_finder import Room as Walls

    monkeypatch.setattr(Watching, "studio", studio)
    monkeypatch.setattr(Watching, "room", Walls())
    made = camera.Room(studio, Watching)
    yield made
    made.video.leave()


def test_the_camera_finds_the_corners_of_the_projection(watched, display, studio):
    watched.line_up("0")
    found = watched.report()["cameras"][0]["corners"]
    assert np.abs(np.array(found) * (960, 540) - [[130, 60], [850, 95], [820, 500], [100, 470]]).max() < 4
    assert studio.finder._put is None and len(display) == 1, "the show goes on"
    assert config.load()["camera_corners"] == {"Desk Camera": found} and camera.Room(studio, Watching).corners == {"Desk Camera": found}
    watched.take("0")
    report = watched.report()
    assert report["still"] == 1 and report["corners"] == found and len(display) == 2
    assert np.asarray(Image.open(BytesIO(watched.still)))[250:300, 400:450].mean() > 60, "with light in the room"


def test_a_camera_that_does_not_see_the_projection_is_lined_up_by_hand(room, display, studio, monkeypatch):
    pytest.importorskip("cv2")
    monkeypatch.setattr(camera, "TRIES", 0.2)
    with pytest.raises(Mistake, match="does not see enough"):
        room.line_up("0")
    assert studio.finder._put is None and not room.corners
    camera._by_hand(room, {"camera": "2", "corners": SQUARE})
    assert room.report()["cameras"][1]["corners"] == SQUARE and room.report()["cameras"][0]["corners"] is None


def test_somebody_who_presses_a_button_at_the_projection_ends_it(room, studio, monkeypatch):
    pytest.importorskip("cv2")
    timer = threading.Timer(0.3, studio.finder.stop)
    timer.start()
    with pytest.raises(Mistake, match="pressed a button"):
        room.line_up("0")
    assert studio.finder._put is None


def test_the_projection_stays_as_it_is_in_front_of_people(room, display, studio):
    pytest.importorskip("cv2")
    studio.live = True
    for action, facts in ("line up", {"camera": "0"}), ("markers", {}), ("frame", {}), ("light", {"on": True}):
        with pytest.raises(Mistake, match="In front of people"):
            camera.ACTIONS[action](room, facts)
    room.take("0")
    assert room.still and not display, "a picture needs nothing from the projection"


def test_the_finder_gets_the_camera(room, studio):
    with room.video.look("0") as following:
        assert following()
        studio.finder.free()
        assert Fake.log[-1] == ("close", "0") and following() is None
    studio.finder.state = "camera"
    with pytest.raises(Mistake, match="looking for shapes"):
        room.light(True)


def test_the_light_goes_off_by_itself(room, studio, monkeypatch):
    now = time.monotonic()
    monkeypatch.setattr(camera, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(finder, "time", SimpleNamespace(monotonic=lambda: now))
    room.light(True)
    white = studio.finder._put
    assert studio.finder._until == now + camera.AGAIN and room.report()["light"] == 60 and 0.5 < white.mean() / 255 < 0.65
    now += 10
    room.light(True)
    assert studio.finder._put is white and studio.finder._until == now + camera.AGAIN and room.report()["light"] == 50
    now += 45
    room.light(True)
    assert studio.finder._until == pytest.approx(now + 5), "a minute, however often the page asks"
    room.light(False)
    assert studio.finder._put is None and room.report()["light"] == 0


def test_a_photo_of_the_markers_is_bent_to_what_the_projector_sees(room, studio):
    pytest.importorskip("cv2")
    from test_finder import Room as Walls

    camera.ACTIONS["markers"](room, {})
    file = BytesIO()
    Image.fromarray(Walls().photo(studio.finder._put)).save(file, "JPEG", quality=90)
    room.photo(file.getvalue())
    report, picture = room.report(), np.asarray(Image.open(BytesIO(room.still))).astype(int)
    assert report["still"] == 1 and report["corners"] == camera.FLAT and studio.finder._put is None
    assert picture.shape == (720, 1280, 3) and picture[250, 300, 0] > picture[250, 300, 1] + 60, "the poster, where it is on the projection"
    room.photo(jpeg(5, (3000, 2000)))
    report = room.report()
    assert report["still"] == 2 and report["corners"] is None and Image.open(BytesIO(room.still)).size == (1600, 1067)
    camera._by_hand(room, {"corners": SQUARE})
    assert room.report()["corners"] == SQUARE


# -- requests -------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def running(studio, tmp_path):
    auth = AuthManager(tmp_path / "auth.json")
    password, server = auth.first_password, web.start_studio_server(studio, auth, port=0, host="127.0.0.1")
    room = server.RequestHandlerClass.room
    yield SimpleNamespace(port=server.server_port, password=password, room=room)
    server.shutdown()
    server.server_close()
    room.video.leave()


@pytest.fixture()
def artist(running):
    return Phone(running.port).sign_in(running.password)


def watch(artist, number="0"):
    line = http.client.HTTPConnection("127.0.0.1", artist.port, timeout=5)
    line.request("GET", f"/api/camera.mjpg?id={number}", headers={"Cookie": artist.cookie})
    return line, line.getresponse()


def part(answer):
    """The next picture of the video."""
    size = 0
    while (row := answer.readline().strip()) or not size:
        if row.startswith(b"Content-Length:"):
            size = int(row[15:])
    return answer.read(size)


def test_the_video_is_a_row_of_jpegs_for_several_devices(artist, running):
    lines = [watch(artist) for _ in range(3)]
    for _, answer in lines:
        assert answer.status == 200 and answer.headers["Content-Type"].startswith("multipart/x-mixed-replace; boundary=")
        pictures = [part(answer) for _ in range(3)]
        assert all(Image.open(BytesIO(picture)).size == (64, 36) for picture in pictures) and len(set(pictures)) == 3
    assert Fake.log == [("open", "0")] and artist.get("/api/camera").json["camera"] == "0"
    for line, answer in lines:
        answer.close()
        line.close()
    assert soon(lambda: running.room.video._viewers == 0), "whoever closes the page is gone"


def test_the_page_is_told_when_the_camera_is_gone(artist):
    line, answer = watch(artist)
    part(answer)
    Fake.gone = True
    answer.read()       # it ends
    line.close()
    again = artist.get("/api/camera.mjpg?id=0")
    assert again.code == 503 and "cannot be opened" in again.json["error"]
    assert artist.get("/api/camera.mjpg?id=7").code == 503 and artist.ask("HEAD", "/api/camera.mjpg?id=0").code == 405


def test_only_who_has_signed_in_sees_the_room(running, artist):
    stranger = Phone(running.port)
    for path in "/api/camera", "/api/camera.mjpg?id=0", "/api/room.jpg":
        assert stranger.get(path).code == 401
    assert stranger.post("/api/camera", {"do": "light", "on": True}).code == 401 and stranger.post("/api/room", jpeg()).code == 401
    artist.token = "wrong"
    assert artist.post("/api/camera", {"do": "light", "on": True}).code == 403 and artist.post("/api/room", jpeg()).code == 403
    assert not Fake.log


def test_what_the_page_can_ask_for(artist, studio):
    assert artist.get("/api/camera").json["cameras"] == [{**each, "corners": None} for each in CAMERAS]
    assert artist.get("/api/room.jpg").code == 404
    assert artist.post("/api/camera", {"do": "corners", "camera": "0", "corners": SQUARE}).json["cameras"][0]["corners"] == SQUARE
    for wrong in (None, [], [[0, 0]] * 4, [[0, 0], [1, 1], [1, 0], [0, 1]], [[0, 0], [1, 0], [9, 9], [0, 1]], [["a", 0], [1, 0], [1, 1], [0, 1]], [[0, 0], [1, 0], [1, float("nan")], [0, 1]]):
        assert artist.post("/api/camera", {"do": "corners", "camera": "0", "corners": wrong}).code == 409
    assert artist.post("/api/camera", {"do": "corners", "corners": SQUARE}).code == 409, "there is no picture yet"
    assert artist.post("/api/camera", {"do": "corners", "camera": "5", "corners": SQUARE}).code == 409
    assert artist.post("/api/camera", {"do": "light", "on": True}).json["light"] == 60 and studio.finder._put is not None
    assert artist.post("/api/camera", {"do": "dark"}).json["light"] == 0 and studio.finder._put is None
    assert artist.post("/api/camera", {"do": "dance"}).code == 400
    studio.live = True
    refused = artist.post("/api/camera", {"do": "light", "on": True})
    assert refused.code == 409 and "In front of people" in refused.json["error"]


def test_a_photo_of_a_phone_is_kept_until_the_next_one(artist, monkeypatch):
    answer = artist.post("/api/room", jpeg(7, (800, 600)))
    assert answer.code == 200 and answer.json["still"] == 1 and answer.json["corners"] is None
    picture = artist.get("/api/room.jpg")
    assert picture.headers["Content-Type"] == "image/jpeg" and Image.open(BytesIO(picture.content)).size == (800, 600)
    assert artist.post("/api/room", b"no photo").code == 409
    monkeypatch.setattr(camera, "LARGEST_PHOTO", 1000)
    assert artist.post("/api/room", jpeg(7, (800, 600))).code == 413
