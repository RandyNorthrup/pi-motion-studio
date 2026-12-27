"""The room behind the shapes, as the mapping page shows it: a real browser without a window, and cameras that only exist here."""

import math
import time

import numpy as np
import pytest

from motion_studio.lightshow import finder
from motion_studio.web import camera
from test_camera import SQUARE, Fake, Watching, display, fakes, soon  # noqa: F401
from test_fingers_page import H, LAPTOP, PHONE, RIM, TABLET, W, WIDE_PHONE, browser, tablet  # noqa: F401

CORNERS = ((0, 0), (W, 0), (W, H), (0, H))
SEES = "seesRoom() && !behind.busy && roomPicture.canvas.width > 0"
# Where the page draws a point of the camera picture, as a point of the projection.
DRAWN = """(([x, y]) => { const node = roomPicture.canvas, scale = canvas.clientWidth * view.k / 1368, at = new DOMMatrix(node.style.transform).transformPoint(new DOMPoint(x * node.width, y * node.height));
    return [at.x / at.w / scale + view.x - 44, at.y / at.w / scale + view.y - 44]; })"""


def choose(page, name):
    page.page.locator("#map-camera").tap()
    page.page.locator("#map-dialog").get_by_role("button", name=name).tap()


def fits(page, corners):
    return all(math.dist(page.js(f"{DRAWN}({list(corner)})"), place) < 1 for corner, place in zip(corners, CORNERS, strict=True))


@pytest.fixture()
def seeing(studio, display, monkeypatch):  # noqa: F811
    """A camera that sees what is on the projection, in a room with a poster, a plate and a box."""
    pytest.importorskip("cv2")
    from test_finder import Room as Walls

    monkeypatch.setattr(Watching, "studio", studio)
    monkeypatch.setattr(Watching, "room", Walls())
    monkeypatch.setattr(camera.Room.__init__, "__defaults__", (Watching, None))
    return display


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET, LAPTOP], ids=lambda size: f"{size[0]}x{size[1]}")
def test_the_live_picture_lies_exactly_below_the_shapes(seeing, tablet, size):  # noqa: F811
    page = tablet(size)
    assert page.js("document.querySelector('.map-stage').className") == "map-stage behind-nothing"
    choose(page, "Live video from Desk Camera")
    page.until(SEES, 15)
    found = page.js("behind.corners")
    assert np.abs(np.array(found) * (960, 540) - [[130, 60], [850, 95], [820, 500], [100, 470]]).max() < 4 and fits(page, found)
    page.js("(() => { look({ x: 300, y: 200, k: 3 }); drawMapping(); })()")
    assert fits(page, found), "also while somebody looks closer"
    page.js("(() => { look({ x: 0, y: 0, k: 1 }); drawMapping(); })()")
    assert page.js("document.querySelector('.map-stage').className") == "map-stage behind-camera" and not page.js("document.querySelector('.map-stage').hasAttribute('data-eye')")
    for button in page.page.locator("#map-room-tools button").all():
        button.scroll_into_view_if_needed()
        assert button.bounding_box()["height"] >= 44
    assert page.js("document.documentElement.scrollWidth <= innerWidth")
    page.down(1, 320, 320)
    page.move(f1=(420, 320), steps=8)
    page.up()
    page.rest()
    assert page.corners("z2")[0][0] == pytest.approx(300, abs=page.slack + 2), "the shapes are as they were, and can be moved"


def test_a_magnifier_shows_the_room_too(seeing, tablet):  # noqa: F811
    page = tablet(TABLET)
    choose(page, "Live video from Desk Camera")
    page.until(SEES, 15)
    page.tap(320, 320)
    page.down(1, 200, 200)
    page.move(f1=(240, 240), steps=10)
    page.page.wait_for_timeout(200)
    middle = page.js("""(() => { const node = document.querySelector('.map-loupe canvas'), glass = node.parentNode, [x, y] = [node.width, node.height];
        const back = new DOMMatrix(node.style.transform), corner = zone('z2').points[0], [a, b] = corner, wide = glass.clientWidth;
        const m = perspective(behind.corners)([a, b]), at = back.transformPoint(new DOMPoint(m[0] * x, m[1] * y));
        return [at.x / at.w - wide / 2, at.y / at.w - wide / 2, node.hidden]; })()""")
    assert middle == [pytest.approx(0, abs=0.5), pytest.approx(0, abs=0.5), False], "the corner is in the middle of the glass"
    page.up()


def test_the_camera_rests_as_soon_as_nobody_sees_its_picture(seeing, tablet, studio):  # noqa: F811
    page = tablet(TABLET)
    room = page.room
    choose(page, "Live video from Desk Camera")
    page.until(SEES, 15)
    assert soon(lambda: room.video._viewers == 1)
    page.page.click('#tabs [data-tab="effects"]')
    assert soon(lambda: room.video._viewers == 0)
    page.page.click('#tabs [data-tab="mapping"]')
    assert soon(lambda: room.video._viewers == 1)
    page.page.locator("#map-camera").tap()
    page.page.locator("#map-dialog").get_by_role("button", name="Nothing").tap()
    assert soon(lambda: room.video._viewers == 0) and page.js("document.getElementById('map-room').hidden && document.getElementById('map-room-tools').hidden")
    page.page.locator("#map-camera").tap()
    page.page.locator("#map-dialog").get_by_role("button", name="Camera", exact=True).tap()
    page.until(SEES, 15)
    assert not page.errors


def test_a_camera_that_does_not_find_the_projection_is_lined_up_with_two_fingers(tablet, studio, display):  # noqa: F811
    pytest.importorskip("cv2")
    page = tablet(TABLET)
    choose(page, "Live video from Desk Camera")
    page.page.wait_for_selector(".room-corners", timeout=15000)
    said = page.js("document.getElementById('map-dialog').textContent")
    assert "does not see enough of the markers" in said and "Drag the four corners to the corners of the light on the wall." in said
    assert studio.finder._put is not None and (studio.finder._put == finder.frame()).all(), "the light on the wall has a bright border"
    left, top, wide, high = page.js("(() => { const r = document.querySelector('.room-corners').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
    before = page.js("[...document.querySelectorAll('.room-corners button')].map((b) => [b.offsetLeft + 24, b.offsetTop + 24])")
    page.fingers = {1: (left + before[0][0] + 15, top + before[0][1] + 10), 2: (left + before[2][0] - 12, top + before[2][1] - 8)}
    page.send("touchStart")
    page.fingers = {1: (page.fingers[1][0] - 0.05 * wide, page.fingers[1][1]), 2: (page.fingers[2][0], page.fingers[2][1] + 0.05 * high)}
    page.send()
    page.up()
    page.page.keyboard.press("ArrowLeft")
    page.page.get_by_role("button", name="Use it like this").tap()
    page.until("seesRoom()")
    corners = page.js("behind.corners")
    assert corners[0] == [pytest.approx(0.1, abs=0.003), pytest.approx(0.15, abs=0.001)] and corners[2] == [pytest.approx(0.849, abs=0.003), pytest.approx(0.9, abs=0.003)]
    assert soon(lambda: studio.finder._put is None) and list(page.room.corners.values()) == [corners] and not page.errors


def test_light_for_a_dark_room_goes_off_when_the_page_shows_something_else(seeing, tablet, studio):  # noqa: F811
    page = tablet(TABLET)
    choose(page, "Take a picture with Desk Camera")
    page.until(SEES, 15)
    assert page.js("behind.kind") == "still" and page.room.number == 1
    light = page.page.get_by_role("button", name="Light up the room")
    light.tap()
    assert soon(lambda: page.room.lit() > 50)
    page.until("document.querySelector('#map-room-tools [aria-pressed=true][data-key=\"Light up the room\"]')")
    light.tap()
    assert soon(lambda: page.room.lit() == 0)
    light.tap()
    assert soon(lambda: page.room.lit() > 50)
    page.page.click('#tabs [data-tab="effects"]')
    assert soon(lambda: page.room.lit() == 0) and studio.finder._put is None


def test_in_front_of_people_the_corners_are_set_without_the_projection(tablet, studio, display):  # noqa: F811
    page = tablet(TABLET)
    studio.live = True
    choose(page, "Live video from Desk Camera")
    page.page.wait_for_selector(".room-corners")
    said = page.js("document.getElementById('map-dialog').textContent")
    assert "System, In front of people" in said and "bright border" not in said and not display
    page.page.locator("#map-dialog").get_by_role("button", name="Close").tap()
    page.until("document.getElementById('map-room-note').textContent.includes('Tap Line up again')")
    assert soon(lambda: page.room.video._viewers == 0), "nobody sees that picture"
    page.page.get_by_role("button", name="Line up again").tap()
    page.page.wait_for_selector(".room-corners")
    page.page.get_by_role("button", name="Use it like this").tap()
    page.until(SEES, 15)
    assert soon(lambda: page.room.video._viewers == 1) and not page.errors


def test_a_photo_of_the_markers_needs_no_corners(seeing, tablet, studio):  # noqa: F811
    page = tablet(PHONE)
    choose(page, "Photo with this phone or tablet")
    page.page.wait_for_selector("#map-dialog input[type=file]", state="attached")
    assert soon(lambda: studio.finder._put is not None)
    assert page.page.locator("#map-dialog input[type=file]").first.get_attribute("capture") == "environment"
    page.page.locator("#map-dialog input[type=file]").first.set_input_files({"name": "room.jpg", "mimeType": "image/jpeg", "buffer": Watching("0").read()})
    page.until(SEES, 15)
    assert page.js("behind.corners") == camera.FLAT and fits(page, camera.FLAT) and soon(lambda: studio.finder._put is None)
    assert not page.js("document.getElementById('map-dialog').open") and not page.errors


def test_a_camera_that_is_pulled_out_says_so_and_goes_on_later(tablet, monkeypatch):  # noqa: F811
    page = tablet(TABLET)
    page.room.corners["Desk Camera"] = SQUARE
    choose(page, "Live video from Desk Camera")
    page.until(SEES, 15)
    monkeypatch.setattr(Fake, "gone", True)
    page.until("!document.getElementById('map-room-note').hidden")
    page.until("document.getElementById('map-room-note').textContent.includes('cannot be opened')")
    assert page.js("seesRoom() && !document.getElementById('map-room').hidden"), "the last picture stays"
    monkeypatch.setattr(Fake, "gone", False)
    began = time.monotonic()
    page.until("document.getElementById('map-room-note').hidden")
    assert time.monotonic() - began < 5
