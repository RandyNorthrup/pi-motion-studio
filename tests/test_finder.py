"""Finding zones by itself, in a virtual room whose shapes are known."""

from io import BytesIO
import time

import numpy as np
from PIL import Image
import pytest

cv2 = pytest.importorskip("cv2")

from motion_studio.engine.render import SCREEN_H, SCREEN_W
from motion_studio.lightshow import finder
from motion_studio.lightshow.mapping import Zone

CAMERA = 960, 540
finder.load()


class Room:
    """A wall, a poster and a round plate on it, and a box that stands in front of it.

    ``column`` and ``row`` say for each point of the camera picture which point of the projector lights it.
    """

    def __init__(self, box=(225, 225, 215), blur=0.8):
        self.blur = blur
        width, height = CAMERA
        y, x = np.mgrid[0:height, 0:width].astype(np.float32)
        whole = np.float32([[0, 0], [SCREEN_W, 0], [SCREEN_W, SCREEN_H], [0, SCREEN_H]])
        self.wall = cv2.getPerspectiveTransform(whole, np.float32([[130, 60], [850, 95], [820, 500], [100, 470]]))
        # The box is nearer, so that the camera sees the light on it somewhere else.
        self.front = cv2.getPerspectiveTransform(whole, np.float32([[190, 40], [935, 70], [905, 500], [160, 465]]))
        self.box = np.float32([[820, 330], [1100, 340], [1090, 640], [815, 620]])
        self.poster = np.float32([[150, 120], [480, 100], [500, 420], [140, 400]])
        self.plate, self.plate_size = (760, 170), 95
        on_wall, on_box = (self._back(matrix, x, y) for matrix in (self.wall, self.front))
        self.in_box = self._inside(self.box, on_box)
        self.place = np.where(self.in_box[:, :, None], on_box, on_wall)
        shadow = self._inside(self.box, on_wall) & ~self.in_box     # the box takes this light away from the wall
        self.lit = (self.place >= 0).all(2) & (self.place[:, :, 0] < SCREEN_W) & (self.place[:, :, 1] < SCREEN_H) & ~shadow
        color = np.full((height, width, 3), (150, 140, 130), np.float32)
        color[self._inside(self.poster, on_wall)] = (235, 90, 60)
        color[np.hypot(on_wall[:, :, 0] - self.plate[0], on_wall[:, :, 1] - self.plate[1]) < self.plate_size] = (60, 110, 230)
        color[self.in_box] = box
        self.color, self.noise = color / 255, np.random.default_rng(3)

    @staticmethod
    def _back(matrix, x, y):
        return cv2.perspectiveTransform(np.stack((x, y), -1).reshape(-1, 1, 2), np.linalg.inv(matrix)).reshape(*x.shape, 2)

    @staticmethod
    def _inside(corners, place):
        matrix = cv2.getPerspectiveTransform(corners, np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]))
        unit = cv2.perspectiveTransform(place.reshape(-1, 1, 2), matrix).reshape(place.shape)
        return ((unit > 0) & (unit < 1)).all(2)

    def photo(self, pattern):
        """What the camera sees while the projector shows a gray picture."""
        full = cv2.resize(pattern, (SCREEN_W, SCREEN_H), interpolation=cv2.INTER_NEAREST).astype(np.float32)
        light = cv2.remap(full, self.place[:, :, 0], self.place[:, :, 1], cv2.INTER_LINEAR, borderValue=0) * self.lit
        seen = self.color * (22 + light[:, :, None] * 0.75) + self.noise.normal(0, 2.0, self.color.shape)
        return cv2.GaussianBlur(np.clip(seen, 0, 255).astype(np.uint8), (0, 0), self.blur)


@pytest.fixture(scope="module")
def room():
    return Room()


def overlap(zone, corners):
    """How well a proposal covers four corners, from 0 to 1."""
    found, meant = (np.zeros((SCREEN_H, SCREEN_W), np.uint8) for _ in range(2))
    cv2.fillPoly(meant, [np.int32(corners)], 1)
    cv2.fillPoly(found, [np.int32(np.asarray(zone["points"]) * (SCREEN_W, SCREEN_H))], 1)
    return (found & meant).sum() / max(1, (found | meant).sum())


def test_every_point_learns_its_number(room):
    photos = [cv2.cvtColor(room.photo(pattern), cv2.COLOR_RGB2GRAY) for pattern in finder.patterns()]
    column, row, known = finder.decode(photos)
    wrong = np.hypot(column * 4 + 2 - room.place[:, :, 0], row * 4 + 2 - room.place[:, :, 1]) > 8
    assert (known & room.lit).sum() > 0.8 * room.lit.sum() and (wrong & known).mean() < 0.002 and (known & ~room.lit).sum() < 0.01 * known.sum()


def test_the_room_as_the_projector_sees_it(room):
    photos = [room.photo(pattern) for pattern in finder.patterns()]
    column, row, known = finder.decode([cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY) for photo in photos])
    picture, mask, _ = finder.rectify(photos[1], column, row, known)
    assert mask.mean() > 0.85
    red, blue, box = picture[250, 300].astype(int), picture[170, 760].astype(int), picture[480, 950].astype(int)
    assert red[0] > red[1] + 60 and blue[2] > blue[0] + 60 and box.min() > 120


def wait(finding, room, screen):
    """Play the display loop until the finder is done."""
    until = time.monotonic() + 90
    while finding.state in ("camera", "working") and time.monotonic() < until:
        pattern = finding._screen
        if pattern is not None:
            screen["now"] = pattern
            finding._of = pattern
        finding.shown()
        time.sleep(0.001)
    assert time.monotonic() < until


def look(room):
    """Let a finder look at a room with a camera. Returns it when it is done."""
    screen, closed = {"now": np.zeros((180, 320), np.uint8)}, []

    class Eye:
        def __init__(self, number):
            assert number == "0"

        def fix(self):
            pass

        def take(self, _wait):
            return room.photo(screen["now"])

        def close(self):
            closed.append(True)

    finding = finder.Finder(Eye, settle=0)
    assert finding.start("0") and not finding.start("0")
    wait(finding, room, screen)
    assert not finding.problem and closed and finding._screen is None and finding.revision == 1
    return finding


def test_the_camera_finds_poster_plate_and_box(room):
    finding = look(room)
    assert Image.open(BytesIO(finding.picture)).size == (SCREEN_W, SCREEN_H)
    found = finding.proposals
    for number, proposal in enumerate(found):
        Zone.read({"id": f"z{number}", **proposal})     # each of them can be used as it is
    assert max(overlap(zone, room.poster) for zone in found if zone["shape"] == "rectangle") > 0.93
    assert max(overlap(zone, room.box) for zone in found) > 0.85
    x, y, r = *room.plate, room.plate_size
    assert max(overlap(zone, [(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)]) for zone in found if zone["shape"] == "ellipse") > 0.85
    assert len(found) <= 8


@pytest.mark.parametrize("blur", [0.8, 2.2], ids=["sharp", "blurred"])
def test_a_box_of_the_same_color_as_the_wall_stands_out(blur):
    """Only its distance tells that it is there. A blurred camera does not see the finest stripes."""
    room = Room(box=(150, 140, 130), blur=blur)
    found = look(room).proposals
    assert max(overlap(zone, room.box) for zone in found if zone["shape"] == "rectangle") > 0.9
    assert max(overlap(zone, room.poster) for zone in found) > 0.9 and len(found) <= 5


class BrightWall(Room):
    """A plain bright wall as a webcam sees it: the lens bends straight lines, and something keeps the light away from a strip near the right edge."""

    def __init__(self, bend=0.05, dark=0.0, poster=False):
        super().__init__()
        width, height = CAMERA
        y, x = np.mgrid[0:height, 0:width].astype(np.float32)
        across, down = (x - width / 2) / (width / 2), (y - height / 2) / (width / 2)
        more = 1 + bend * (across ** 2 + down ** 2)
        self.place = self._back(self.wall, width / 2 + across * more * width / 2, height / 2 + down * more * width / 2)
        light = ((self.place >= 0).all(2) & (self.place[:, :, 0] < SCREEN_W) & (self.place[:, :, 1] < SCREEN_H)).astype(np.float32)
        edge = 1060 + 6 * np.sin(self.place[:, :, 1] / 37)
        self.lit = np.where((self.place[:, :, 0] > edge - 50) & (self.place[:, :, 0] < edge), light * dark, light)
        self.color = np.full((height, width, 3), (225, 220, 210), np.float32) / 255
        if poster:
            self.color[self._inside(self.poster, self.place)] = np.float32((235, 90, 60)) / 255


@pytest.mark.parametrize("bend", [0.0, 0.03, 0.12], ids=["straight", "bent a little", "bent a lot"])
@pytest.mark.parametrize("dark", [0.0, 0.3, 0.6], ids=["black shadow", "shadow", "faint shadow"])
def test_the_rest_of_the_wall_beside_a_shadow_is_no_shape(bend, dark):
    assert look(BrightWall(bend, dark)).proposals == []


def test_a_poster_on_such_a_wall_is_still_found():
    room = BrightWall(poster=True)
    found = look(room).proposals
    assert len(found) == 1 and overlap(found[0], room.poster) > 0.93


def test_an_outline_gets_as_few_corners_as_a_person_would_draw():
    ragged, turn = np.random.default_rng(4), np.linspace(0, 1, 60, endpoint=False)[:, None]
    corners = np.float32([[300, 100], [700, 130], [680, 330], [900, 340], [880, 600], [320, 590]])      # like an L
    outline = np.concatenate([a + (b - a) * turn for a, b in zip(corners, np.roll(corners, -1, 0), strict=True)]) + ragged.normal(0, 5, (360, 2))
    found = finder._simplest(np.int32(outline)[:, None])
    assert found["shape"] == "polygon" and len(found["points"]) <= 7
    assert overlap({"points": found["points"] / (SCREEN_W, SCREEN_H)}, corners) > 0.95


def test_an_empty_wall_has_no_things(room):
    cells = np.stack(np.meshgrid(np.arange(finder.GRID[0]), np.arange(finder.GRID[1])), -1).reshape(-1, 1, 2).astype(np.float32) * finder.CELL
    seen = cv2.perspectiveTransform(cells, room.wall).reshape(finder.GRID[1], finder.GRID[0], 2)
    seen += np.random.default_rng(2).normal(0, 0.5, seen.shape).astype(np.float32)
    whole = np.ones((SCREEN_H, SCREEN_W), bool)
    assert finder.things([seen[:, :, 0], seen[:, :, 1]], whole) == []
    assert finder.things([seen[:, :, 0], seen[:, :, 1]], ~whole) == []


class Reader:
    """A camera as OpenCV shows it. Its picture is half as bright as its exposure, and ``right`` is the exposure that suits the room."""

    modes, right, stale = (1, 3), 150, True

    def __init__(self, *_):
        self.automatic, self.exposure, self.told, self.white, self.log = 1, 332.0, 332.0, 0, []
        Reader.last = self

    def set(self, key, value):
        if key == cv2.CAP_PROP_AUTO_EXPOSURE:
            if value not in self.modes:
                return False
            self.automatic = value
        elif key == cv2.CAP_PROP_EXPOSURE:
            if self.automatic != 1:
                return False
            self.exposure = self.told = value
        elif key == cv2.CAP_PROP_AUTO_WB:
            if not self.modes:
                return False
            self.white = value
        return True

    def get(self, key):
        return -1.0 if not self.modes else self.told if key == cv2.CAP_PROP_EXPOSURE else self.automatic

    def isOpened(self):
        return True

    def read(self):
        if self.automatic == 3:
            self.exposure += (self.right - self.exposure) / 2
            self.told = self.told if self.stale else self.exposure
        self.log.append((self.automatic, self.white))
        return True, np.full((4, 4, 3), min(255, self.exposure / 2), np.uint8)

    def release(self):
        self.log.append("released")


@pytest.mark.parametrize("facts", [{}, {"stale": False}, {"modes": ()}, {"modes": (0.25, 0.75)}, {"modes": (3,)}], ids=["does not tell", "tells", "no controls", "other numbers", "always automatic"])
def test_a_camera_adapts_before_it_is_fixed(monkeypatch, facts):
    monkeypatch.setattr(cv2, "VideoCapture", type("Reader", (Reader,), facts))
    camera = finder.Camera("0")
    reader = Reader.last
    for _ in range(12):
        camera.take(0)
    assert {entry[0] for entry in reader.log} == ({3} if 3 in reader.modes else {0.75} if reader.modes else {1}), "not what the last program has left"
    monkeypatch.setattr(finder.Camera.take, "__defaults__", (0,))
    camera.fix()
    if 1 in reader.modes:
        assert (reader.automatic, reader.white) == (1, 0) and abs(reader.exposure - reader.right) < 0.2 * reader.right, "as bright as it has been"
    assert camera.take(0).shape == (4, 4, 3)
    camera.close()
    assert reader.log[-1] == "released" and (not reader.modes or (reader.automatic in (3, 0.75) and reader.white == 1))


def test_a_camera_that_looks_elsewhere(room):
    class Blind:
        def __init__(self, _number):
            pass

        def fix(self):
            pass

        def take(self, _wait):
            return np.random.default_rng(1).integers(20, 30, (*CAMERA[::-1], 3), np.uint8)

        def close(self):
            pass

    finding = finder.Finder(Blind, settle=0)
    finding.start("0")
    wait(finding, room, {})
    assert "does not see" in finding.problem and not finding.state

    def gone(_number):
        raise OSError("The camera cannot be opened.")

    finding = finder.Finder(gone)
    finding.start("0")
    wait(finding, room, {})
    assert "cannot be opened" in finding.problem


@pytest.mark.parametrize("seed", range(4))
def test_one_photo_of_a_phone_is_enough_for_a_flat_wall(room, seed):
    room.noise = np.random.default_rng(seed)
    finding = finder.Finder()
    assert not finding.photo(b"") and finding.show_markers()
    file = BytesIO()
    Image.fromarray(room.photo(finding._screen)).save(file, "JPEG", quality=90)
    assert finding.photo(file.getvalue())
    wait(finding, room, {})
    assert not finding.problem and not finding.state and finding._screen is None
    assert max(overlap(zone, room.poster) for zone in finding.proposals) > 0.9


@pytest.mark.parametrize("data, says", [(b"no photo", "cannot be read"), (None, "too few")])
def test_a_bad_photo_can_be_taken_again(data, says):
    if data is None:
        file = BytesIO()
        Image.new("RGB", (640, 480), (90, 90, 90)).save(file, "JPEG")
        data = file.getvalue()
    finding = finder.Finder()
    finding.show_markers()
    finding.photo(data)
    wait(finding, None, {})
    assert says in finding.problem and finding.state == "photo" and finding._screen is not None
    finding.stop()
    assert not finding.state and finding._screen is None


def test_corners_come_in_order():
    for turn in range(4):
        for way in 1, -1:
            corners = np.roll([(10, 10), (90, 20), (95, 80), (5, 70)], turn, 0)[::way]
            np.testing.assert_array_equal(finder.in_order(corners), [(10, 10), (90, 20), (95, 80), (5, 70)])
