"""The mapping page under several fingers: a real browser without a window, and touches as a touch screen sends them.

Needs ``pip install playwright`` and Microsoft Edge or Google Chrome. Without them these tests are left out.
"""

from contextlib import suppress
import math

import pytest

from motion_studio.auth import AuthManager
from motion_studio.lightshow import shapes
from motion_studio.lightshow.mapping import Mapping, Zone
from motion_studio.web import server as web

playwright = pytest.importorskip("playwright.sync_api")

W, H, RIM = 1280, 720, 44
PHONE, WIDE_PHONE, TABLET, LAPTOP = (390, 844), (844, 390), (1024, 1366), (1366, 1024)


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as driver:
        for channel in "msedge", "chrome":
            with suppress(playwright.Error):
                found = driver.chromium.launch(channel=channel, headless=True, args=["--mute-audio"])
                break
        else:
            pytest.skip("there is no browser")
        yield found
        found.close()


class Tablet:
    """A page with fingers on it. Places are points of the projection."""

    def __init__(self, page, studio, room=None):
        self.page, self.studio, self.room, self.fingers = page, studio, room, {}
        self.wire = page.context.new_cdp_session(page)
        self.posts, self.errors = [], []
        page.on("request", lambda request: self.posts.append(request.post_data_json) if request.method == "POST" else None)
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    @property
    def plans(self):
        return self.studio.plans

    @property
    def slack(self):
        """How many points a finger moves before that counts."""
        return self.js("SLACK * fullScale()")

    def js(self, code):
        return self.page.evaluate(code)

    def until(self, code, seconds=4):
        """Wait for something on the page, which does not let anybody evaluate text by itself."""
        for _ in range(50 * seconds):
            if self.js(f"Boolean({code})"):
                return
            self.page.wait_for_timeout(20)
        raise AssertionError(code)

    def on_page(self, x, y):
        """Where a point of the projection is on the page, as long as nobody zooms."""
        left, top, wide = self.js("(() => { const r = canvas.getBoundingClientRect(); return [r.left, r.top, r.width]; })()")
        scale = wide / (W + 2 * RIM)
        return left + (x + RIM) * scale, top + (y + RIM) * scale

    def send(self, kind="touchMove", **more):
        self.wire.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": number, "radiusX": 10, "radiusY": 10, **more} for number, (x, y) in self.fingers.items()]})

    def down(self, number, x, y, **more):
        self.fingers[number] = self.on_page(x, y)
        self.send("touchStart", **more)

    def move(self, steps=5, **places):
        """All fingers go to new places at once: ``f1=(x, y)`` and so on."""
        ways = {int(name[1:]): (self.fingers[int(name[1:])], self.on_page(*place)) for name, place in places.items()}
        for step in range(1, steps + 1):
            for number, (start, end) in ways.items():
                self.fingers[number] = tuple(a + (b - a) * step / steps for a, b in zip(start, end, strict=True))
            self.send()
            self.page.wait_for_timeout(20)

    def up(self, *numbers):
        for number in numbers or list(self.fingers):
            del self.fingers[number]
        self.send("touchMove" if self.fingers else "touchEnd")
        self.page.wait_for_timeout(30)

    def tap(self, x, y):
        self.down(1, x, y)
        self.up()

    def rest(self):
        """Wait until the studio knows everything, and make sure that both agree."""
        self.until("!busy() && !batches.length && !pump.busy")
        self.page.wait_for_timeout(50)
        for zone, shown in zip(self.plans.mapping.zones, self.js("plan.mapping.zones"), strict=True):
            assert [tuple(point) for point in shown["points"]] == [pytest.approx(point, abs=1e-6) for point in zone.points]
        assert not self.errors

    def corners(self, number):
        return shapes.pixels(self.plans.mapping.zone(number).points)

    def view(self):
        return self.js("[view.x, view.y, view.k]")


def box(left, top, right, bottom):
    return shapes.rectangle(left / W, top / H, right / W, bottom / H)


@pytest.fixture()
def tablet(browser, studio, tmp_path):
    """Opens the page in a size, with two shapes on one that covers everything."""
    auth = AuthManager(tmp_path / "auth.json")
    password = auth.first_password
    studio.plans.change(Mapping(zones=(Zone("z1", "Everything", layers=("l1",)), Zone("z2", "Door", points=box(200, 200, 440, 440), layers=("l1",)),
                                       Zone("z3", "Frame", "polygon", box(760, 160, 1080, 480), layers=("l1",)))))
    studio.plans.switch(True)
    running, contexts = web.start_studio_server(studio, auth, port=0, host="127.0.0.1"), []

    def begin(size=TABLET):
        contexts.append(context := browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, is_mobile=size != LAPTOP))
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{running.server_port}/")
        page.fill("#password", password)
        page.press("#password", "Enter")
        page.wait_for_selector("#studio:not([hidden])")
        page.click('#tabs [data-tab="mapping"]')
        found = Tablet(page, studio, running.RequestHandlerClass.room)
        found.until("plan && document.querySelectorAll('[data-zone]').length === 3")
        page.locator("#map-canvas").scroll_into_view_if_needed()
        page.evaluate("$('map-snap').click()")
        found.wire.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 10})
        return found
    yield begin
    for context in contexts:
        context.close()
    running.shutdown()
    running.server_close()


def near(points, wanted, most=2.0):
    return all(math.dist(point, want) <= most for point, want in zip(points, wanted, strict=True))


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET, LAPTOP], ids=lambda size: f"{size[0]}x{size[1]}")
def test_two_fingers_move_size_and_turn_a_shape_at_once(tablet, size):
    page = tablet(size)
    steps = len(page.plans._past.before)
    page.down(1, 300, 320)
    page.down(2, 340, 320)
    page.move(f1=(400, 240), f2=(400, 320), steps=12)
    page.up()
    page.rest()
    now = page.corners("z2")
    assert math.dist(*now[:2]) == pytest.approx(480, abs=12), "twice as far apart, twice as large"
    assert math.degrees(math.atan2(*(now[1] - now[0])[::-1])) == pytest.approx(85, abs=2), "a quarter, without the first five degrees that nobody means"
    assert near([now.mean(0)], [(400, 280)], 6) and page.corners("z1").max() == W
    assert len(page.plans._past.before) == steps + 1
    page.plans.undo()
    assert near(page.corners("z2"), ((200, 200), (440, 200), (440, 440), (200, 440)))


def test_the_second_finger_may_be_beside_a_small_shape(tablet):
    page = tablet(PHONE)
    page.down(1, 320, 320)
    page.down(2, 520, 320)
    page.move(f2=(720, 320))
    page.up()
    page.rest()
    assert near(page.corners("z2"), ((80, 80), (560, 80), (560, 560), (80, 560)), 6) and page.view() == [0, 0, 1]


def test_each_finger_has_its_own_corner_and_all_of_it_goes_in_one_request(tablet):
    page = tablet(TABLET)
    page.tap(320, 320)
    for number, place in enumerate(((200, 200), (440, 200), (440, 440), (200, 440)), 1):
        page.down(number, *place)
    page.posts.clear()
    page.move(f1=(150, 150), f2=(520, 160), f3=(500, 520), f4=(120, 480), steps=20)
    page.up()
    page.rest()
    assert near(page.corners("z2"), ((150, 150), (520, 160), (500, 520), (120, 480)), page.slack + 2)
    edits = [post for post in page.posts if post["action"] == "edit"]
    assert 2 < len(edits) <= 15 and all(len(post["edits"]) == 1 for post in edits) and len({post["gesture"] for post in edits}) == 1


def test_two_people_move_two_shapes(tablet):
    page = tablet(LAPTOP)
    page.down(1, 320, 320)
    page.down(2, 920, 320)
    page.posts.clear()
    page.move(f1=(320, 420), f2=(1000, 320), steps=15)
    page.up(1)
    page.move(f2=(1000, 400))
    page.up()
    page.rest()
    assert near(page.corners("z2")[:1], [(200, 300)], page.slack + 2) and near(page.corners("z3")[:1], [(840, 240)], page.slack + 2)
    both = [post for post in page.posts if post["action"] == "edit" and len(post["edits"]) == 2]
    assert both, "both shapes of a moment are in one request"
    page.plans.undo()
    assert near(page.corners("z2")[:1], [(200, 200)]) and near(page.corners("z3")[:1], [(760, 160)]), "and one step back takes back both"


def test_fingers_that_come_and_go_make_nothing_jump(tablet):
    page = tablet(TABLET)
    page.down(1, 300, 320)
    page.down(2, 340, 320)
    page.move(f1=(280, 320), f2=(360, 320))
    page.page.wait_for_timeout(50)
    before = page.js("zone('z2').points")
    page.down(3, 700, 600)
    page.move(f3=(100, 100))
    assert page.js("zone('z2').points") == before, "a third one does nothing"
    page.up(1)
    page.down(1, 900, 650)
    page.page.wait_for_timeout(50)
    assert page.js("zone('z2').points") == before
    page.move(f2=(380, 340))
    page.up()
    page.rest()
    size = page.corners("z2").max(0) - page.corners("z2").min(0)
    assert size[0] == pytest.approx(480, abs=8)


def test_whatever_happens_to_the_page_no_shape_stays_in_a_hand(tablet):
    page = tablet(TABLET)
    for what in ("dispatchEvent(new Event('blur'))", "dispatchEvent(new Event('pagehide'))", "canvas.dispatchEvent(new PointerEvent('pointercancel', { pointerId: [...hands.fingers.keys()][0] }))"):
        page.down(1, 320, 320)
        page.move(f1=(360, 320))
        page.js(what)
        page.page.wait_for_timeout(50)
        before = page.js("[zone('z2').points, hands.fingers.size]")
        assert before[1] == 0, what
        page.move(f1=(500, 600))
        assert page.js("zone('z2').points") == before[0], what
        page.up()
        page.rest()
        page.plans.undo()
        page.until("Math.abs(zone('z2').points[0][0] - 200 / 1280) < 1e-3")
    page.down(1, 320, 320)
    page.send("touchCancel") if page.fingers.clear() else None
    page.wire.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
    page.page.wait_for_timeout(50)
    assert page.js("hands.fingers.size") == 0


def test_a_palm_is_no_finger(tablet):
    page = tablet(TABLET)
    before = page.plans.mapping
    page.down(1, 320, 320, radiusX=70, radiusY=60)
    page.move(f1=(500, 500))
    page.up()
    page.rest()
    assert page.plans.mapping == before


def test_two_fingers_beside_the_shapes_zoom_and_a_double_tap_shows_everything_again(tablet):
    page = tablet(PHONE)
    before = page.plans.mapping
    page.down(1, 560, 560)
    page.down(2, 680, 560)
    page.move(f1=(380, 560), f2=(860, 560))
    page.up()
    x, y, k = page.view()
    assert k == pytest.approx(4, abs=0.1) and page.plans.mapping == before
    assert (620 + RIM - x) * k == pytest.approx(620 + RIM, abs=12), "what was between the fingers still is"
    assert page.js("Math.min(...[...document.querySelectorAll('.reach')].map((c) => c.getBoundingClientRect().width).concat(44))") >= 44
    page.down(1, 560, 560)
    page.move(f1=(660, 600))
    page.up()
    assert page.view()[0] < x and page.view()[2] == k, "one finger moves what can be seen"
    page.down(1, 560, 560)
    page.down(2, 580, 560)
    page.move(f1=(100, 560), f2=(1200, 560))
    page.up()
    assert page.view()[2] == 6
    page.tap(640, 560)
    page.page.wait_for_timeout(60)
    page.tap(642, 562)
    page.page.wait_for_timeout(60)
    assert page.view() == [0, 0, 1] and page.js("zoneId") == "" and page.plans.mapping == before


def test_a_corner_can_be_set_exactly_while_the_view_is_zoomed(tablet):
    page = tablet(PHONE)
    page.tap(320, 320)
    assert page.js("zoneId") == "z2"
    page.js("chooseZone('z2', 0)")
    page.page.locator("#map-zoom").tap()
    x, y, k = page.view()
    assert k == 3 and page.page.locator("#map-zoom").text_content() == "Whole picture"
    at = (200 + RIM - x) * k - RIM, (200 + RIM - y) * k - RIM       # where the corner is now on the glass
    page.down(1, *at)
    page.move(f1=(at[0] - 60, at[1] - 30), steps=10)
    page.up()
    page.rest()
    far = math.dist((200, 200), page.corners("z2")[0])
    assert far == pytest.approx((math.hypot(60, 30) - page.slack) / 3, abs=1), "the same way of the finger is a third as long"
    page.page.locator("#map-zoom").tap()
    assert page.view() == [0, 0, 1]


def test_a_magnifier_beside_the_finger_shows_the_corner_that_it_covers(tablet):
    page = tablet(PHONE)
    page.tap(320, 320)
    page.down(1, 200, 200)
    assert page.js("document.querySelectorAll('.map-loupe').length") == 0
    page.move(f1=(40, 40), steps=10)
    page.page.wait_for_timeout(40)
    found = page.js("""(() => { const l = document.querySelector('.map-loupe').getBoundingClientRect(), s = document.querySelector('.map-stage').getBoundingClientRect();
        return { inside: l.left >= s.left && l.top >= s.top && l.right <= s.right && l.bottom <= s.bottom, x: l.left + l.width / 2, y: l.top + l.height / 2, half: l.width / 2 }; })()""")
    assert found["inside"] and math.dist((found["x"], found["y"]), page.fingers[1]) > found["half"] + 20
    page.down(2, 440, 440)
    page.move(f2=(480, 480))
    assert page.js("document.querySelectorAll('.map-loupe').length") == 2
    page.up()
    assert page.js("document.querySelectorAll('.map-loupe').length") == 0


def test_a_tap_chooses_what_is_on_top_and_a_drag_takes_the_chosen_one(tablet):
    page = tablet(TABLET)
    page.plans.change(page.plans.mapping.with_zone("z3", points=box(300, 100, 900, 600)))
    page.until("zone('z3').points[0][0] < 0.3")
    page.tap(260, 320)
    assert page.js("zoneId") == "z2"
    page.down(1, 370, 320)
    page.move(f1=(370, 240))
    page.up()
    page.rest()
    assert page.js("zoneId") == "z2" and page.corners("z2")[0][1] < 150 and page.corners("z3")[0][1] == pytest.approx(100, abs=0.1)
    page.tap(370, 250)
    assert page.js("zoneId") == "z3"
    page.tap(1100, 650)
    assert page.js("zoneId") == "z1", "the one that covers everything is below"
    page.tap(1100, 650)
    page.plans.change(Mapping(zones=page.plans.mapping.zones[1:]))
    page.until("plan.mapping.zones.length === 2")
    page.tap(700, 300)
    page.page.wait_for_timeout(400)
    page.tap(1100, 650)
    assert page.js("zoneId") == ""


def test_a_dot_on_an_edge_becomes_a_corner_and_undo_takes_back_all_of_it(tablet):
    page = tablet(TABLET)
    page.tap(920, 320)
    page.down(1, 920, 160)
    page.move(f1=(920, 60), steps=8)
    page.up()
    page.rest()
    now = page.corners("z3")
    assert len(now) == 5 and now[1][0] == pytest.approx(920, abs=2) and now[1][1] == pytest.approx(60 + page.slack, abs=2)
    page.plans.undo()
    assert len(page.corners("z3")) == 4


def test_the_points_of_a_path_have_a_finger_each(tablet):
    page = tablet(TABLET)
    page.plans.change(page.plans.mapping.with_zone("z2", path=((320 / W, 320 / H), (600 / W, 320 / H), (600 / W, 560 / H))))
    page.until("zone('z2').path.length === 3")
    page.tap(260, 400)
    page.down(1, 600, 320)
    page.down(2, 600, 560)
    page.move(f1=(700, 320), f2=(500, 560), steps=10)
    page.up()
    page.rest()
    path = shapes.pixels(page.plans.mapping.zone("z2").path)
    assert near(path, ((320, 320), (700, 320), (500, 560)), page.slack + 2) and near(page.corners("z2")[:1], [(200, 200)], 0.1)


def test_the_page_itself_neither_zooms_nor_scrolls(tablet):
    page = tablet(PHONE)
    before = page.js("[visualViewport.scale, scrollY]")
    page.down(1, 560, 560)
    page.down(2, 680, 560)
    page.move(f1=(300, 200), f2=(1000, 700))
    page.up()
    assert page.js("[visualViewport.scale, scrollY]") == before


def test_the_mouse_and_the_keyboard_do_what_they_did(tablet):
    page = tablet(LAPTOP)
    mouse = page.page.mouse
    mouse.move(*page.on_page(320, 320))
    mouse.down()
    assert page.js("zoneId") == "z2"
    mouse.move(*page.on_page(323, 320))
    page.page.wait_for_timeout(40)
    assert page.js("zone('z2').points[0][0] * 1280") == pytest.approx(200, abs=0.1), "a click that is not quite still moves nothing"
    mouse.move(*page.on_page(360, 340), steps=4)
    mouse.up()
    page.rest()
    assert near(page.corners("z2")[:1], [(240, 220)], 1.5), "the whole way of the mouse counts"
    mouse.move(*page.on_page(240, 220))
    mouse.down()
    mouse.move(*page.on_page(200, 180), steps=4)
    mouse.up()
    page.rest()
    assert near(page.corners("z2")[:2], [(200, 180), (480, 220)], 2) and page.js("corner") == 0
    page.page.keyboard.press("Shift+ArrowRight")
    page.rest()
    assert near(page.corners("z2")[:1], [(210, 180)], 2)
    mouse.click(*page.on_page(640, 650))
    assert page.js("zoneId") == "z1", "a click means what is on top, also the one that covers everything"
    page.page.keyboard.press("Escape")
    assert page.js("zoneId") == ""


def off(tablet):
    """Somebody else has switched the mapping off, and the page knows it."""
    tablet.plans.switch(False)
    tablet.until("!plan.on && !$('map-off').hidden")
    tablet.js("$('toast').textContent = ''")


CHANGES = {
    "a drag": lambda tablet: (tablet.down(1, 320, 320), tablet.move(f1=(380, 320)), tablet.up()),
    "a pinch": lambda tablet: (tablet.down(1, 280, 320), tablet.down(2, 360, 320), tablet.move(f1=(260, 300), f2=(420, 340)), tablet.up()),
    "a new zone": lambda tablet: tablet.page.click("[data-add-zone=ellipse]"),
    "a new letter": lambda tablet: tablet.js("void addForm({ shape: 'text', text: 'A' })"),
    "a layer": lambda tablet: tablet.js("setLayer('l1', { opacity: 0.5 })"),
    "an effect of a layer": lambda tablet: tablet.js("void act('effect', { layer: 'l1', do: 'add', kind: 'hue' })"),
    "a setlist": lambda tablet: tablet.js("void newSetlist()"),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_change_switches_the_mapping_on_because_nobody_could_see_it_otherwise(tablet, change):
    tablet = tablet()
    off(tablet)
    revision = tablet.plans.revision
    change(tablet)
    tablet.until("plan.on && $('map-off').hidden && $('toast').textContent === 'Mapping is on'")
    tablet.rest()
    assert tablet.plans.on and tablet.plans.revision > revision + 1
    assert tablet.js("$('map-on').querySelector('[aria-pressed=true]').textContent") == "Mapping on"
    assert sum(post.get("action") == "switch" for post in tablet.posts) == 1


def test_who_switches_the_mapping_off_on_this_page_keeps_it_off(tablet):
    tablet = tablet()
    tablet.page.click("text=Mapping off")
    tablet.until("!plan.on && !$('map-off').hidden")
    before = tablet.corners("z2")
    CHANGES["a drag"](tablet)
    tablet.page.click("[data-add-zone=ellipse]")
    tablet.rest()
    assert not tablet.plans.on and not near(tablet.corners("z2"), before) and len(tablet.plans.mapping.zones) == 4
    assert tablet.js("!$('map-off').hidden && $('toast').textContent !== 'Mapping is on'")
    tablet.page.click("text='Mapping on'")
    tablet.until("plan.on")
    off(tablet)
    CHANGES["a drag"](tablet)
    tablet.until("plan.on")
    tablet.rest()
    assert tablet.plans.on, "that was somebody else"


def test_who_only_looks_or_changes_the_effects_of_everything_leaves_the_mapping_off(tablet):
    tablet = tablet()
    off(tablet)
    tablet.tap(320, 320)
    tablet.js("void act('effect', { layer: '', do: 'add', kind: 'hue' })")
    tablet.page.wait_for_timeout(300)
    tablet.rest()
    assert not tablet.plans.on and tablet.plans.mapping.effects


def test_a_drag_does_not_argue_with_somebody_who_switches_the_mapping_off_meanwhile(tablet):
    tablet = tablet()
    tablet.down(1, 320, 320)
    tablet.move(f1=(360, 320))
    tablet.plans.switch(False)
    tablet.move(f1=(420, 320), steps=15)
    tablet.up()
    tablet.rest()
    assert not tablet.plans.on
    CHANGES["a drag"](tablet)
    tablet.rest()
    assert tablet.plans.on, "the next one is another matter"


def test_the_page_of_effects_says_mapping_too(tablet):
    tablet = tablet()
    off(tablet)
    tablet.page.click('#tabs [data-tab="effects"]')
    tablet.until("catalog && !$('fx-off').hidden")
    assert "The mapping is off" in tablet.js("$('fx-off').textContent")
    before = tablet.js("$('fx-mix').getBoundingClientRect().top")
    tablet.page.click("#fx-zones")
    tablet.until("plan.on && $('fx-told').textContent.startsWith('The mapping is on')")
    assert tablet.plans.on and tablet.js("$('fx-mix').getBoundingClientRect().top") == before, "a finger on the crossfader would be on something else"
    tablet.page.click('#tabs [data-tab="show"]')
    tablet.page.click('#tabs [data-tab="effects"]')
    tablet.until("$('fx-off').hidden")


# -- nothing jumps, and nobody gets stuck -------------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, (820, 1180), (1180, 820), LAPTOP])
def test_a_corner_lands_where_the_finger_is_also_if_that_switches_the_mapping_on(tablet, size):
    tablet = tablet(size)
    off(tablet)
    tablet.tap(320, 320)
    start, before = tablet.corners("z2")[0], tablet.on_page(0, 0)
    tablet.down(1, *start)
    tablet.move(f1=(start[0] - 30, start[1] - 30))
    tablet.until("plan.on && $('map-off').hidden")
    tablet.page.wait_for_timeout(150)
    assert tablet.on_page(0, 0) == before, "the canvas stays under the finger"
    tablet.move(f1=(120, 100))
    tablet.up()
    tablet.rest()
    assert near([tablet.corners("z2")[0]], [(120, 100)], tablet.slack + 2)


@pytest.mark.parametrize("size", [PHONE, (820, 1180)])
def test_a_panel_that_gets_short_does_not_pull_the_canvas_away(tablet, size):
    tablet = tablet(size)
    tablet.tap(320, 320)
    tablet.page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    tablet.page.wait_for_timeout(100)
    before = tablet.on_page(0, 0)
    tablet.tap(600, 60)
    tablet.until("zoneId !== 'z2'")
    tablet.js("(zoneId = '', drawMapping())")
    tablet.page.wait_for_timeout(100)
    assert tablet.on_page(0, 0) == pytest.approx(before, abs=1)
    assert tablet.js("$('map-zones').getBoundingClientRect().top >= canvas.parentNode.getBoundingClientRect().bottom"), "and the panel begins below it"


def find(tablet, *shapes_there):
    """The camera has found something."""
    looking = tablet.studio.finder
    looking.proposals = [{"shape": shape, "points": [list(point) for point in box(*place)]} for shape, *place in shapes_there]
    looking.revision += 1
    tablet.js("loadMapping()")
    tablet.until(f"offers.revision === {looking.revision}")


def test_found_shapes_lie_on_top_and_everything_else_goes_on(tablet):
    tablet = tablet()
    find(tablet, ("rectangle", 240, 240, 400, 400), ("ellipse", 500, 500, 700, 680), ("rectangle", 1000, 560, 1200, 700))
    said = tablet.js("$('map-zones').textContent")
    assert "3 shapes found in your room" in said and "Your own shapes stay as they are." in said and "Add 3 shapes" in said and "Frame" in said
    assert tablet.js("[$('toast').textContent, canvas.querySelectorAll('[data-zone]').length]") == ["3 shapes found", 3]
    tablet.tap(320, 320)
    assert tablet.js("[[...offers.taken], zoneId]") == [[1, 2], ""], "a tap says whether somebody wants it"
    before = tablet.corners("z2")
    tablet.js("chooseZone('z2')")
    tablet.down(1, 320, 320)
    tablet.move(f1=(420, 320))
    tablet.up()
    tablet.rest()
    assert near(tablet.corners("z2"), before + (100, 0), tablet.slack + 2) and tablet.js("[[...offers.taken], zoneId]") == [[1, 2], "z2"], "but a drag moves the own shape below"
    tablet.tap(1100, 640)
    assert tablet.js("[[...offers.taken], zoneId, part]") == [[1], "", "zones"], "the panel with the found shapes is back"
    tablet.page.mouse.click(*tablet.on_page(1100, 640))
    assert tablet.js("[...offers.taken]") == [1, 2]
    tablet.page.click("[data-add-zone=rectangle]")
    tablet.rest()
    assert len(tablet.plans.mapping.zones) == 4 and tablet.js("zoneId") == "z4"
    tablet.page.click("text='All zones'")
    tablet.page.click("text='Add 2 shapes'")
    tablet.rest()
    assert [zone.name for zone in tablet.plans.mapping.zones][4:] == ["Ellipse 5", "Rectangle 6"] and not tablet.js("offers.zones.length")
    find(tablet, ("rectangle", 240, 240, 400, 400))
    assert tablet.js("$('toast').textContent") == "1 shape found" and "Add 1 shape" in tablet.js("$('map-zones').textContent")
    tablet.page.click("text='Leave them out'")
    assert not tablet.js("canvas.querySelectorAll('[data-offer]').length") and len(tablet.plans.mapping.zones) == 6


ADDED = {
    "a rectangle": lambda tablet: tablet.page.click("[data-add-zone=rectangle]"),
    "a letter": lambda tablet: tablet.js("void addForm({ shape: 'text', text: 'A' })"),
    "found shapes": lambda tablet: (find(tablet, ("rectangle", 240, 240, 400, 400), ("ellipse", 500, 500, 700, 680)), tablet.page.click("text='Add 2 shapes'")),
}


@pytest.mark.parametrize("added", ADDED.values(), ids=ADDED)
def test_the_first_shape_takes_the_place_of_the_whole_picture(tablet, added):
    tablet = tablet()
    tablet.js("void act('start over')")
    tablet.until("plan.mapping.zones.length === 1")
    added(tablet)
    tablet.until("$('toast').textContent.startsWith('Light only falls on your shapes now.')")
    tablet.rest()
    assert not any(zone.covers for zone in tablet.plans.mapping.zones) and tablet.plans.mapping.zones[0].id == "z1"
    tablet.page.click("#map-undo")
    tablet.until("plan.mapping.zones.length === 1 && plan.mapping.zones[0].name === 'Everything'")
    tablet.js("setZone('z1', { soft: 0.2 })")
    added(tablet)
    tablet.until("plan.mapping.zones.length > 1")
    tablet.rest()
    assert tablet.plans.mapping.zones[0].covers, "somebody has made something of it"


def test_the_panel_of_a_shape_says_first_what_it_shows(tablet):
    tablet = tablet()
    tablet.tap(320, 320)
    assert tablet.js("$('map-zones').querySelector('h3').textContent") == "This shape shows"
    assert tablet.js("$('map-zones').querySelector('.shows b').textContent").startswith("The show") and "Also show here" not in tablet.js("$('map-zones').textContent")
    tablet.page.click("text='Give it a visual of its own'")
    tablet.page.click("text='Black mask'")
    tablet.until("zone('z2').layers[0] === 'l2'")
    tablet.rest()
    assert tablet.js("$('map-zones').querySelector('.panel .main').textContent") == "Change it" and "Also show here" in tablet.js("$('map-zones').textContent")
    tablet.page.click("#map-zones .chips >> text='Show'")
    tablet.rest()
    assert tablet.plans.mapping.zone("z2").layers == ("l2", "l1") and tablet.js("$('map-zones').querySelector('.shows').dataset.layer") == "l2"


@pytest.mark.parametrize("zoomed", [False, True])
def test_something_behind_the_canvas_can_lie_exactly_below_the_projection(tablet, zoomed):
    tablet = tablet()
    if zoomed:
        tablet.tap(320, 320)
        tablet.page.click("#map-zoom")
    behind, ground = tablet.js("""(() => {
        const node = document.createElement("div");
        node.style.cssText = `position: absolute; top: 0; aspect-ratio: 16 / 9; width: calc(100% * 1280 / 1368 * var(--view-k));
            left: calc(100% * var(--view-k) * (44 / 1368 - var(--view-x))); margin-top: calc(100% * var(--view-k) * (44 - 808 * var(--view-y)) / 1368)`;
        canvas.parentNode.prepend(node);
        return [node, canvas.querySelector(".ground")].map((each) => { const r = each.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
    })()""")
    assert behind == pytest.approx(ground, abs=1.5) and (ground[2] > 900) == zoomed
