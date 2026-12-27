"""The page as somebody meets it who has never seen it: in a real browser without a window, with taps as a touch screen sends them.

Needs ``pip install playwright`` and Microsoft Edge or Google Chrome. Without them these tests are left out.
"""

from contextlib import suppress
from io import BytesIO
import re
import time

from PIL import Image
import pytest

import band
from motion_studio.auth import AuthManager
from motion_studio.lightshow import ears as hearing
from motion_studio.lightshow.effects import read_all
from motion_studio.lightshow.library import Library
from motion_studio.lightshow.mapping import Content, Entry, Layer, Mapping, Setlist, Zone
from motion_studio.lightshow.native import engine
from motion_studio.web import server as web

playwright = pytest.importorskip("playwright.sync_api")

PHONE, WIDE_PHONE, TABLET = (390, 844), (844, 390), (1180, 820)
OWN = Mapping((Layer("mine", "Mine", Content("color", color=(1, 2, 3))),), (Zone("z", "Window", layers=("mine",)),))      # nothing in it plays the show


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


class Guest:
    """Somebody with a page in their hand."""

    def __init__(self, page, studio, password, server):
        self.page, self.studio, self.password, self.server, self.errors = page, studio, password, server, []
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    def js(self, code, *more):
        return self.page.evaluate(code, *more)

    def until(self, code, seconds=5):
        """Wait for something on the page, which does not let anybody evaluate text by itself."""
        for _ in range(round(seconds * 50)):
            if self.js(f"Boolean({code})"):
                return
            self.page.wait_for_timeout(20)
        raise AssertionError(code)

    def arrives(self, there, seconds=5):
        """Wait until the studio has what somebody did on the page, which shows it before."""
        for _ in range(round(seconds * 50)):
            if there():
                return
            self.page.wait_for_timeout(20)
        raise AssertionError("it has not arrived")

    def button(self, words, inside="body"):
        """The button with these words, among those that can be seen."""
        return self.page.locator(f"{inside} button:visible").filter(has_text=re.compile(rf"^\s*{re.escape(words)}\s*$")).first

    def tap(self, words, inside="body"):
        self.button(words, inside).tap()

    def twice(self, words, pause, inside="body"):
        """Two taps at the same place, whatever is there by then."""
        button = self.button(words, inside)
        button.scroll_into_view_if_needed()
        box = button.bounding_box()
        for wait in pause, 0:
            self.page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            self.page.wait_for_timeout(wait)

    def rest(self):
        """Longer than two taps of somebody in a hurry are apart."""
        self.page.wait_for_timeout(600)

    @property
    def said(self):
        """The note, as soon as it can be seen: it needs a moment to come in."""
        self.page.wait_for_selector("#toast", state="visible", timeout=2000)
        return self.page.inner_text("#toast")

    @property
    def asked(self):
        """The title of the dialog that is open."""
        return self.page.inner_text("#map-dialog h2") if self.page.locator("#map-dialog[open]").count() else ""


@pytest.fixture()
def guest(browser, studio, tmp_path, monkeypatch):
    """Opens the page in a size, signed in."""
    auth = AuthManager(tmp_path / "auth.json")
    password = auth.first_password
    monkeypatch.setattr(web, "load_wifi_info", lambda: {
        "ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.88.2:8080", "ap_enabled": True})
    studio.library, studio.show = Library(engine(), tmp_path / "lightshow.db"), {"id": 1, "name": "Aurora Tunnel", "left": None}
    running, contexts, guests = web.start_studio_server(studio, auth, port=0, host="127.0.0.1"), [], []

    def begin(size=TABLET, tab="show"):
        contexts.append(context := browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, is_mobile=True))
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{running.server_port}/")
        page.fill("#password", password)
        page.press("#password", "Enter")
        page.wait_for_selector("#studio:not([hidden])")
        guests.append(found := Guest(page, studio, password, running))
        if tab != "show":
            found.js("(name) => openTab(name)", tab)
        found.until("document.querySelector('.visual')")
        return found
    yield begin
    for context in contexts:
        context.close()
    running.shutdown()
    running.server_close()
    assert not [error for each in guests for error in each.errors]


# -- one tap does one thing ------------------------------------------------------------------------------
def test_a_visual_from_the_library_during_a_ready_show_is_asked_about(guest):
    page = guest()
    before = page.studio.plans.mapping
    page.studio.shows.start("birthday")
    page.page.locator(".visual").nth(2).tap()
    page.until("$('map-dialog').open")
    assert page.asked == "End Birthday and play this?" and page.studio.shows.on() == "birthday" and page.studio.show_wish is None
    page.rest()
    page.tap("Leave it as it is")
    assert not page.asked and page.studio.shows.on() == "birthday"
    page.rest()
    page.page.locator(".visual").nth(2).tap()
    page.until("$('map-dialog').open")
    page.rest()
    page.tap("End Birthday, and play it")
    page.until("$('toast').textContent.startsWith('Coming up')")
    assert not page.studio.shows.on() and page.studio.plans.mapping == before and page.studio.plans.show_is_on
    assert page.studio.show_wish == page.js("Number(document.querySelectorAll('.visual')[2].dataset.visual)")


def test_a_lost_connection_is_told_and_nothing_pretends_to_work(guest):
    page = guest()
    assert page.page.locator("#lost").is_hidden()
    page.page.context.set_offline(True)
    page.tap("Blackout")
    page.until("$('toast').textContent.startsWith('No connection')")
    page.until("$('blackout').getAttribute('aria-pressed') === 'false'")
    page.until("!$('lost').hidden", 8)
    assert page.page.locator("#lost").is_visible() and "Wi-Fi" in page.page.inner_text("#lost") and not page.studio.blackout
    page.js("scrollTo(0, 400)")
    assert page.page.locator("#lost").bounding_box()["y"] == 0, "it stays in view"
    page.page.context.set_offline(False)
    page.until("$('lost').hidden")
    page.tap("Blackout")
    page.until("status.blackout && told.blackout")
    assert page.studio.blackout


def test_two_quick_taps_are_no_answer_to_a_question(guest):
    page = guest(tab="system")
    page.studio.apply({"show_seconds": 45})
    page.twice("Reset all settings", 200)
    page.page.wait_for_timeout(300)
    assert page.studio.show_seconds == 45 and page.button("Tap again to reset everything").is_visible()
    page.tap("Tap again to reset everything")
    page.until("status.show_seconds === 30")


def test_two_quick_taps_do_not_close_what_the_first_one_has_opened(guest):
    page = guest(tab="effects")
    page.until("document.querySelector('#fx-head .main')")
    for pause in 120, 300:
        page.twice("Add effect", pause)
        assert page.asked == "Add an effect" and page.studio.plans.mapping.effects == ()
        page.rest()
        page.tap("Close", "#map-dialog")
        page.rest()
    page.tap("Add effect")
    page.page.touchscreen.tap(*page.js("(() => { const { x, y } = document.querySelector('#map-dialog .head button').getBoundingClientRect(); return [x + 20, y + 20]; })()"))
    assert not page.asked, "a tap elsewhere counts at once"
    page.rest()
    page.tap("Add effect")
    page.page.keyboard.press("Tab")
    page.page.keyboard.press("Enter")
    assert page.asked == "Add an effect" and page.js("document.activeElement.textContent") == "Color", "keys count at once"


def test_a_ready_show_has_no_buttons_that_do_nothing(guest):
    page = guest()
    page.studio.apply({"show_order": "loop"})
    page.studio.show = {**page.studio.show, "left": 0}
    page.until("$('stay-help').textContent === 'The next one comes in 0 s'")
    assert page.page.locator("#order").is_visible()
    page.studio.shows.start("wedding")
    page.until("$('stay').hidden")
    assert page.page.locator("#order").is_hidden() and page.js("$('left').style.width") == "0px"
    assert "Wedding has an order of its own" in page.page.inner_text("#order-away") and page.button("Next").is_enabled() and page.button("Dinner").is_visible()
    page.studio.shows.end()
    page.until("!$('stay').hidden && !$('order').hidden && $('order-away').hidden")
    page.studio.plans.change(OWN)
    page.studio.plans.switch(True)
    page.until("$('stay').hidden && $('now-name').textContent === 'The mapping is on'")
    assert page.button("Favorite").is_disabled() and "setlist" in page.page.inner_text("#order-away")


def test_what_next_takes_can_be_seen_and_changed_while_a_visual_stays(guest):
    page = guest()
    assert page.studio.show_order == "one" and page.page.locator("#cycle").is_hidden()
    page.tap("Favorites", "#order")
    page.until("$('pool-help').textContent.includes('only take your favorites')")
    assert page.studio.show_pool == "liked"
    page.tap("Best", "#order")
    page.until("$('pool-help').textContent.includes('the best visuals')")


def test_every_page_tells_why_the_projection_is_dark(guest):
    page = guest()
    page.studio.apply({"blackout": True})
    for tab in "show", "mapping":
        page.js("(name) => openTab(name)", tab)
        page.until(f"document.querySelector('[data-page={tab}] .why').getClientRects().length")
        assert "bring the light back" in page.page.inner_text(f"[data-page={tab}] .why")
    page.studio.apply({"blackout": False, "mix": 100})
    page.studio.plans.change(Mapping((Layer("l1", "Left", side="a"),)))
    page.studio.plans.switch(True)
    page.until("document.querySelector('[data-page=mapping] .why').textContent.includes('crossfader is at B')")
    page.studio.apply({"mix": 50})
    page.until("document.querySelector('[data-page=mapping] .why').hidden")


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET], ids=lambda size: f"{size[0]}x{size[1]}")
def test_opening_a_part_of_the_system_page_moves_nothing_away(guest, size):
    page = guest(size, tab="system")
    places = "[...document.querySelectorAll('[data-page=system] .panel')].filter((each) => each.getClientRects().length).map((each) => { const { x, y } = each.getBoundingClientRect(); return [x, y + scrollY]; })"
    before, box = page.js(places), page.page.locator("summary", has_text="What each button does")
    box.tap()
    page.until("document.querySelector('#keys').getClientRects().length")
    after = page.js(places)
    own = page.js("[...document.querySelectorAll('[data-page=system] .panel')].filter((each) => each.getClientRects().length).findIndex((each) => each.querySelector('#keys'))")
    assert len(before) == len(after) and before[own] == after[own] and [x for x, _ in before] == [x for x, _ in after]
    assert page.js("document.documentElement.scrollWidth <= innerWidth")


def test_what_somebody_hides_is_gone_from_the_library_at_once(guest):
    page = guest()
    number, count = page.js("Number(document.querySelector('.visual').dataset.visual)"), page.js("list.count")
    page.studio.show = {"id": number, "name": "Aurora Tunnel", "left": None}
    page.until(f"status.show.id === {number}")
    page.tap("Hide")
    page.until("$('toast').textContent.includes('is hidden')")
    assert page.page.locator(f'.visual[data-visual="{number}"]').count() == 0 and page.js("$('found').textContent").startswith(f"{count - 1} visual")
    assert "Hidden" in page.said and page.studio.show_wish == "next"
    page.tap("Hidden", "#pool")
    page.until(f"document.querySelector('.visual[data-visual=\"{number}\"]')")


def test_a_ready_show_has_a_button_that_ends_it(guest):
    page = guest()
    before = page.studio.plans.mapping
    page.studio.shows.start("jazz")
    page.studio.plans.change(page.studio.plans.mapping.with_zone(page.studio.plans.mapping.zones[0].id, name="Changed"))
    page.until("status.ready.on === 'jazz'")
    page.tap("End this show")
    page.rest()
    assert page.studio.shows.on() == "jazz", "nobody ends a show with one wrong tap"
    page.tap("Tap again to end it")
    page.until("!status.ready.on")
    assert page.said.startswith("Jazz") and "saved as My setup 1" in page.said and page.studio.plans.mapping == before


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET], ids=lambda size: f"{size[0]}x{size[1]}")
def test_the_button_that_made_it_dark_tells_the_way_back(guest, size):
    page = guest(size)
    high = page.page.locator("#blackout").bounding_box()["height"]
    page.tap("Blackout")
    page.until("status.blackout")
    assert "Tap to bring the light back" in page.page.inner_text("#blackout") and "Tap" not in page.page.inner_text("#fade")
    assert page.page.locator("#blackout").bounding_box()["height"] == high, "nothing below it jumps"
    page.page.locator("#blackout").tap()
    page.until("!status.blackout && $('blackout').textContent === 'Blackout'")


def test_the_projection_gets_the_code_that_the_page_shows(guest):
    page = guest(tab="system")
    page.until("way.all.length === 2 && $('way-next').textContent")
    page.page.locator("#way-next").tap()
    assert page.studio.card_page is None, "the projection has no card now"
    page.page.locator("#on-the-wall").tap()
    page.until("told.show_qr_overlay")
    assert page.studio.card_page == 1
    page.page.locator("#way-next").tap()
    page.until("way.now === 0")
    page.page.wait_for_timeout(200)
    assert page.studio.card_page == 0
    page.page.locator("[data-setting=live]").tap()
    page.until("told.live && !$('on-the-wall').checked")


def test_whoever_changes_the_password_stays_signed_in(guest):
    """A question that was on its way meanwhile comes back with a refusal, because it carries the key of before."""
    page, waiting = guest(tab="system"), []
    page.page.route("**/api/status", lambda route: waiting.append(route))
    for _ in range(100):
        if waiting:
            break
        page.page.wait_for_timeout(20)
    page.page.fill("#new-password", "another-word")
    page.tap("Change password")
    page.until("$('toast').textContent === 'Password changed'")
    late = len(waiting)
    for route in waiting:
        route.fulfill(status=401, json={"error": "Please sign in"})
    waiting.clear()
    page.page.wait_for_timeout(300)
    page.page.unroute("**/api/status")
    assert late and page.page.locator("#studio").is_visible() and page.page.locator("#gate").is_hidden()
    page.tap("Show")
    page.tap("Blackout")
    page.until("told.blackout")


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET], ids=lambda size: f"{size[0]}x{size[1]}")
def test_a_note_does_not_cover_what_it_is_about(guest, size):
    page = guest(size, tab="effects")
    page.until("document.querySelector('#fx-head .main')")
    page.tap("Add effect")
    page.rest()
    page.page.locator(".kinds button", has_text="Levels").first.tap()
    page.until("$('toast').classList.contains('show') && document.querySelector('.effect')")
    page.page.wait_for_timeout(250)
    note, effect = (page.page.locator(what).bounding_box() for what in ("#toast", ".effect"))
    assert note["y"] >= 0 and note["y"] + note["height"] <= effect["y"]


def test_a_note_can_be_read_in_front_of_a_dialog(guest):
    page = guest(tab="ready")
    page.page.locator(".ready-card", has_text="Wedding").tap()
    page.until("$('map-dialog').open")
    page.page.locator("#map-dialog input").first.fill("\U0001f382")
    page.rest()
    page.tap("Start", "#map-dialog")
    page.until("$('toast').classList.contains('show')")
    page.page.wait_for_timeout(250)
    assert "leave it out" in page.said and page.asked == "Wedding"
    note = page.page.locator("#toast").bounding_box()
    seen = Image.open(BytesIO(page.page.screenshot(clip={"x": note["x"] + note["width"] / 2, "y": note["y"] + 4, "width": 1, "height": 1}))).convert("RGB").getpixel((0, 0))
    assert min(seen) > 220, "nothing dims it"


def test_redo_says_that_it_would_begin_a_whole_show(guest):
    page = guest(tab="effects")
    page.studio.shows.start("birthday")
    page.studio.shows.end()
    page.until("[...document.querySelectorAll('#fx-head button')].some((each) => each.textContent === 'Redo: Birthday')")
    page.tap("Redo: Birthday")
    page.until("$('toast').textContent === 'Birthday is on again'")
    page.tap("Undo", "#fx-head")
    page.until("[...document.querySelectorAll('#fx-head button')].some((each) => each.textContent === 'Redo: Birthday')")


@pytest.mark.parametrize("size", [PHONE, WIDE_PHONE, TABLET], ids=lambda size: f"{size[0]}x{size[1]}")
def test_how_long_a_visual_stays_is_one_tap(guest, size):
    page = guest(size)
    page.studio.apply({"show_order": "loop"})
    page.until("$('every').getClientRects().length")
    small = page.js("[...document.querySelectorAll('.every button')].filter((each) => { const { width, height } = each.getBoundingClientRect(); return width < 44 || height < 44 || each.scrollWidth > each.clientWidth; }).map((each) => each.textContent)")
    assert not small, "each of them is large enough for a finger, and its words fit"
    page.tap("1 min", ".every")
    page.until("told.show_seconds === 60 && $('every').textContent === '1 min'")
    for sign, seconds in ("+", 120), ("−", 60):
        for _ in range(2):
            page.tap(sign, ".every")
        page.until(f"told.show_seconds === {seconds}")
        assert page.studio.show_seconds == seconds
    page.studio.apply({"show_seconds": 600})
    page.until("document.querySelector('[data-every=\"1\"]').disabled")
    page.tap("Back to default: 30 s")
    page.until("told.show_seconds === 30")


def test_the_beat_says_where_its_tempo_comes_from_and_which_way_it_was_moved(guest):
    page = guest()
    state = {"tempo": 197.6, "place": 0, "bar_beats": 4, "source": "", "title": "", "track": None, "sources": [], "kinds": [], "osc": None}
    say = "(state) => { showSync(state); return [$('tempo').textContent, $('beat-from').textContent, $('offset').textContent]; }"
    assert page.js(say, state) == ["197.6", "Goes on with the last tempo", "On time"]
    assert page.js(say, {**state, "tempo": None})[:2] == ["", "Nobody gives a beat. Tap along."]
    for offset, words in (40, "40 ms earlier"), (-20, "20 ms later"):
        page.js("(offset) => { status.sync_offset = offset; }", offset)
        assert page.js(say, state)[2] == words


@pytest.mark.parametrize("size", [PHONE, TABLET], ids=lambda size: f"{size[0]}x{size[1]}")
def test_a_slider_follows_the_music(guest, size):
    page = guest(size, tab="effects")
    page.studio.plans.change(page.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "hue"}, {"id": "e2", "kind": "bulge"}])))
    page.until("document.querySelectorAll('.effect').length === 2")
    tight = page.js("[...document.querySelectorAll('.moves')].filter((each) => each.scrollWidth > each.clientWidth || each.getBoundingClientRect().height < 44).length")
    assert tight == 0
    page.tap("Follow the music", ".knob")
    page.tap("Bass", ".mover")
    page.until("document.querySelector('.moves').textContent === 'Bass'")
    page.page.wait_for_timeout(300)
    assert page.studio.plans.mapping.effects[0].moves[0].source == "bass"


def test_the_projection_can_be_made_darker_from_the_page(guest):
    page = guest()
    slider = page.page.locator("[data-setting=brightness]")
    assert slider.input_value() == "100"
    slider.fill("40")
    page.arrives(lambda: page.studio.brightness == 40)
    assert page.page.locator("label:has([data-setting=brightness]) output").inner_text() == "40 %"
    slider.fill("0")
    page.until("!document.querySelector('.screen .why').hidden")
    assert "Brightness is at 0 %" in page.page.inner_text("[data-page=show] .why")
    page.tap("Back to default: 100 %")
    page.arrives(lambda: page.studio.brightness == 100)
    page.until("document.querySelector('.screen .why').hidden")


@pytest.mark.parametrize("tab", ["show", "library", "ready", "effects", "sound", "system"])
def test_the_help_can_show_every_part_that_it_names(guest, tab, mixing):
    page = guest(tab=tab)
    if tab == "sound":
        page.until("$('mixer-out').childElementCount")
    page.studio.plans.change(page.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "hue"}])))
    page.studio.show_order = "shuffle"
    page.until("status.show_order === 'shuffle' && $('ready-wall').childElementCount" if tab == "ready" else "status.show_order === 'shuffle'")
    if tab == "effects":
        page.until("document.querySelector('.moves')")
    parts = page.js("(tab) => HELP[tab].parts", tab)
    assert parts
    for name, where, _says in parts:
        seen = page.js("(where) => all(where).filter((part) => part.getClientRects().length).length", where)
        assert seen or where in ("#sync", "#osc-box"), name       # only a whole studio has a beat and TouchOSC
    page.tap("Help")
    page.rest()
    name, where, _says = parts[-1]
    page.page.locator(".help-parts button").nth(len(parts) - 1).tap()
    assert not page.asked and "here" in page.js("(where) => all(where).find((part) => part.getClientRects().length).className", where)


# -- the sound mixer ---------------------------------------------------------------------------------------
@pytest.fixture()
def mixing(studio, monkeypatch):
    """Invented inputs and outputs at the mixer. Nobody hears them."""
    for name in "record", "player":
        monkeypatch.setattr(hearing, name, getattr(hearing, name))
    return band.Band(studio.ears, (band.LINE, band.WEBCAM, band.PHONE))


def strip(each):
    return f'.desk-strip[data-id="{each.id}"]'


@pytest.mark.parametrize("size", [PHONE, TABLET])
def test_a_solo_that_silences_the_picture_says_so_and_ends_with_one_tap(guest, mixing, size):
    page = guest(size, tab="sound")
    sounds = page.studio.sounds
    sounds.listen(band.LINE.id)
    mixing.play(0.3)
    page.until("$('mixer-now').textContent === 'Chosen for the picture: USB sound card'")
    place = f"document.querySelector('{strip(band.WEBCAM)}').getBoundingClientRect().top + scrollY"
    before = page.js(place)
    page.tap("Solo", strip(band.WEBCAM))
    page.arrives(lambda: sounds.channel(band.WEBCAM.id)["solo"])
    page.until("!$('mixer-trouble').hidden")
    assert page.page.inner_text("#mixer-trouble b") == "Solo is on: HD Webcam" and page.js(place) == before, "nothing jumps away under the finger"
    assert page.page.inner_text(f"{strip(band.LINE)} .state") == "Silent: Solo is on elsewhere"
    box = page.page.locator("#mixer-trouble").bounding_box()
    assert 0 <= box["x"] and box["x"] + box["width"] <= size[0] and box["y"] + box["height"] <= size[1], "it can be seen without scrolling"
    page.tap("End Solo")
    page.until("$('mixer-trouble').hidden")
    assert not sounds.channel(band.WEBCAM.id)["solo"]


def test_outputs_that_are_all_off_are_named_and_the_way_back_stays_in_its_place(guest, mixing):
    page = guest(tab="sound")
    page.until("$('mixer-out').childElementCount")
    assert page.page.locator("#out-usual").is_visible() and page.page.locator("#out-usual").is_disabled(), "there is nothing to undo"
    page.tap("On", strip(band.SPEAKERS[0]))
    page.until("!$('mixer-trouble').hidden && !$('out-usual').disabled")
    assert page.page.inner_text("#mixer-trouble b") == "All outputs are off"
    page.tap("Switch one on")
    page.until("$('mixer-trouble').hidden && $('out-usual').disabled")
    assert page.studio.sounds.out is None


def test_choose_by_itself_tells_what_it_drops_and_brings_it_back(guest, mixing):
    page = guest(tab="sound")
    page.until("$('mixer-auto').getAttribute('aria-pressed') === 'true'")
    page.tap("Picture", strip(band.WEBCAM))
    assert page.said == "Chosen for the picture: HD Webcam + Living room phone", "what has moved it until now stays"
    page.until("$('mixer-auto').getAttribute('aria-pressed') === 'false'")
    page.tap("Choose by itself")
    page.until("$('toast').textContent.startsWith('The best input moves the picture now, instead of HD Webcam + Living room phone')")
    page.until("$('mixer-auto').getAttribute('aria-pressed') === 'true'")
    page.tap("Choose by itself")
    page.arrives(lambda: set(page.studio.sounds.chosen) == {band.WEBCAM.id, band.PHONE.id})


def test_sliders_like_the_places_that_matter(guest, mixing):
    page = guest(tab="sound")
    react = page.page.locator("[data-page=sound] [data-setting=show_sensitivity]")
    page.until("document.querySelector('[data-page=sound] [data-setting=show_sensitivity]').value === '50'")
    react.press("ArrowRight")
    page.arrives(lambda: page.studio.show_sensitivity == 125)
    react.fill("100")
    page.arrives(lambda: page.studio.show_sensitivity == 400)
    page.tap("More", strip(band.LINE))
    low = page.page.locator("#map-dialog label", has_text="Low cut").locator("input")
    low.press("ArrowRight")
    page.arrives(lambda: page.studio.sounds.channel(band.LINE.id)["low_cut"] == 40)
    words = page.page.inner_text("#map-dialog")
    assert "40 Hz" in words and "Middle frequency" in words and "Center" in words


def test_the_clicks_end_when_somebody_goes_to_another_page(guest, mixing):
    page = guest(tab="sound")
    page.until("$('mixer-out').childElementCount")
    page.tap("Play one click a second")
    page.arrives(lambda: page.studio.ears.clicking)
    page.tap("Show", "#tabs")
    page.arrives(lambda: not page.studio.ears.clicking)


def test_what_can_be_heard_but_is_silent_is_said(guest, mixing):
    """In the words of the projection, and with its name, because another one may be loud at the same moment."""
    page = guest(tab="sound")
    page.until("$('mixer-now').textContent.includes('Now: ')")
    for says in "very quiet", "silent":
        page.studio.ears.quiet = f"Living room phone is {says}"
        page.until(f"$('mixer-now').textContent === \"Living room phone is {says}. Is the music on, and the level up?\"")
    page.studio.ears.bluetooth = band.two_phones()
    page.studio.ears.bluetooth.turned_down = frozenset({band.PHONE.id})
    page.until("$('mixer-now').textContent === \"Living room phone is silent. Its own volume is 0: turn it up there.\"")
    page.until(f"document.querySelector('[data-id=\"{band.PHONE.id}\"] .state').textContent === 'Its own volume is\\u00a00'")
    page.until("$('phones').textContent.includes(\"Living room phone, connected. Its own volume is 0: turn it up there\")")
    page.tap("Show", "#tabs")
    page.until("$('ear').textContent === \"Living room phone is silent\"")
    page.studio.ears.quiet = ""
    page.until("$('ear').textContent === \"Living room phone\"")


def dialog(page, label):
    """The slider with this name in the dialog that is open."""
    return page.page.locator("#map-dialog label", has_text=label).locator("input").first


def slowly(page, seconds):
    """A Wi-Fi in which each message to the mixer takes its time."""
    page.page.route("**/api/audio", lambda route: (page.page.wait_for_timeout(seconds * 1000), route.continue_()))


def test_more_shows_what_counts_now(guest, mixing):
    """Somebody else at the projection or with TouchOSC changes the same input."""
    page, sounds = guest(tab="sound"), mixing.ears.sounds
    page.until("$('mixer-in').childElementCount")
    page.tap("More", strip(band.LINE))
    page.until("$('map-dialog').open")
    assert not page.button("Remove from the mixer", "#map-dialog").count()
    sounds.set(band.LINE.id, bass=6, low_cut=100, side="mixed", voice=True)
    page.until("[...document.querySelectorAll('#map-dialog output')].some((each) => each.textContent === '+6 dB')")
    assert dialog(page, "Bass").input_value() == "6" and "100 Hz" in page.page.inner_text("#map-dialog") and dialog(page, "A voice").is_checked()
    assert page.button("Mono", "#map-dialog").get_attribute("aria-pressed") == "true" and page.button("Back to 0 dB", "#map-dialog").is_visible()
    sounds.restore(band.LINE.id)
    page.until("document.querySelector('#map-dialog [aria-pressed=true]').textContent === 'Stereo'")
    assert dialog(page, "Bass").input_value() == "0" and not dialog(page, "A voice").is_checked()
    mixing.ears.found = [band.WEBCAM]
    page.until("[...document.querySelectorAll('#map-dialog button')].some((each) => each.textContent.startsWith('Remove') && !each.hidden)")
    page.tap("Remove from the mixer", "#map-dialog")
    page.arrives(lambda: band.LINE.id not in sounds.places)
    assert not page.asked


def test_back_to_defaults_is_not_undone_by_what_was_on_its_way(guest, mixing):
    page, sounds = guest(tab="sound"), mixing.ears.sounds
    page.until("$('mixer-in').childElementCount")
    page.tap("More", strip(band.LINE))
    page.rest()
    slowly(page, 0.3)
    for value in "3", "5", "7":
        dialog(page, "Bass").fill(value)
        dialog(page, "Treble").fill(value)
    page.tap("Back to defaults", "#map-dialog")
    page.until("$('toast').textContent === 'As in the beginning' && !sending", 8)
    assert sounds.channel(band.LINE.id)["bass"] == sounds.channel(band.LINE.id)["treble"] == 0
    assert dialog(page, "Bass").input_value() == dialog(page, "Treble").input_value() == "0"
    page.tap("Close", "#map-dialog")


def test_what_takes_the_place_of_a_chosen_input_says_so(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    ears.sounds.listen(band.WEBCAM.id)
    ears.found = [band.LINE, band.PHONE]
    mixing.play(0.6)
    page.until("""$('mixer-now').textContent === "Until HD Webcam is back, Living room phone moves the picture." """)
    assert page.page.inner_text(f"{strip(band.PHONE)} .state") == "Moves the picture for now" and page.button("Picture", strip(band.PHONE)).get_attribute("aria-pressed") == "false"
    page.tap("Picture", strip(band.PHONE))
    page.arrives(lambda: ears.sounds.chosen == [band.WEBCAM.id, band.PHONE.id])
    page.until("""$('mixer-now').textContent === "Chosen for the picture: HD Webcam + Living room phone" """)
    ears.sounds.listen(band.WEBCAM.id)
    ears.found = []
    mixing.play(0.6)
    page.until("$('mixer-now').textContent === 'Until HD Webcam is back, the visuals move to music of their own.'")


def test_an_output_that_waits_is_on(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    ears.sounds.set(band.PHONE.id, speaker=False)
    ears._used = 0.0
    ears.tend(time.monotonic())
    page.until(f"""document.querySelector('{strip(band.SPEAKERS[0])} .state').textContent === 'Waiting for sound'""")
    assert page.button("On", strip(band.SPEAKERS[0])).get_attribute("aria-pressed") == "true"


def test_other_apps_say_why_they_have_no_speakers(guest, studio, mixing):
    mixing.ears.found = [band.LINE, band.OWN]
    page = guest(tab="sound")
    page.until(f"document.querySelector('{strip(band.OWN)}')")
    page.button("Speakers", strip(band.OWN)).tap(force=True)        # it looks as if it could not be pressed
    assert page.said == "What other apps play comes out of the speakers already. Here it only moves the picture."
    assert not studio.sounds.channel(band.OWN.id)["speaker"]


def test_a_phone_that_sends_no_music_is_no_riddle(guest, mixing):
    page = guest(tab="sound")
    page.studio.ears.bluetooth = band.two_phones()
    page.until("$('phones').childElementCount === 2")
    assert "Living room phone, connected" in page.page.inner_text("#phones") and "Tablet, not connected" in page.page.inner_text("#phones")
    page.studio.ears.found = [band.LINE]
    page.until("$('phones').textContent.includes('connected, but it sends no music')")


def test_a_phone_on_its_side_has_next_and_start_in_view(guest):
    page = guest(WIDE_PHONE)
    for words in "Back", "Next", "Stay on this one", "Staying on this one":
        found = page.page.locator("[data-page=show] .transport button").filter(has_text=words)
        if found.count():
            box = found.first.bounding_box()
            assert box["y"] + box["height"] <= WIDE_PHONE[1], words
    page.js("openTab('ready')")
    page.until("document.querySelectorAll('.ready-card').length > 20")
    for card in "Birthday", "Wedding":
        page.page.locator(".ready-card").filter(has_text=card).first.tap()
        page.until("$('map-dialog').open")
        page.rest()
        box = page.button("Start", "#map-dialog").bounding_box()
        last = page.page.locator("#map-dialog input").last.bounding_box()
        assert last["y"] + last["height"] <= box["y"] and box["y"] + box["height"] <= WIDE_PHONE[1], card
        page.tap("Close", "#map-dialog")
        page.rest()


def test_an_angle_is_written_in_degrees(guest):
    page = guest(tab="effects")
    page.studio.plans.change(page.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "hue", "knobs": [0.25, 0.5, 0]}])))
    page.until("document.querySelectorAll('.knob').length === 4")
    seen = [each.replace("\n", " ") for each in page.page.locator(".knob label").all_inner_texts()]
    assert [each.split()[0] for each in seen] == ["Amount", "Hue", "Saturation", "Drift"] and seen[1].endswith("90°") and seen[2].endswith("50 %")
    page.page.locator(".moves").nth(1).tap()
    page.tap("Beat", ".mover")
    page.until("document.querySelector('.driven')")
    assert page.page.inner_text(".driven output") == "0° to 360°"


def test_new_words_for_a_show_that_is_on(guest):
    page = guest(tab="ready")
    page.studio.shows.start("birthday")
    page.until("status.ready?.on === 'birthday'")
    page.tap("Words")
    page.until("$('map-dialog').open")
    page.rest()
    name = page.page.locator("#map-dialog input").first
    assert name.get_attribute("placeholder") == "Optional"
    name.fill("Zoe")
    page.tap("Use these words", "#map-dialog")
    page.until("$('toast').textContent === 'Birthday begins again, with your words'")
    assert page.studio.shows.on() == "birthday" and page.studio.shows.words("birthday")["name"] == "Zoe"


def test_a_second_tap_on_start_chooses_nothing_behind_the_dialog(guest):
    page = guest()
    page.tap("Choose a show")
    page.page.locator(".ready-card").first.tap()
    page.until("$('map-dialog').open")
    page.rest()
    page.twice("Start", 250, "#map-dialog")
    page.until("status.ready.on === 'birthday'")
    page.rest()
    assert page.studio.shows.on() == "birthday" and page.studio.show_wish is None and not page.asked


def test_the_timeline_of_a_setlist_lies_down_and_shows_what_plays(guest):
    page = guest(tab="mapping")
    plans = page.studio.plans
    plans.put_setlist("Friday", Setlist(tuple(Entry(f"e{number}", key="key1", name=f"Visual {number}") for number in range(3))))
    plans.change(Mapping((Layer("mine", "Mine", Content("setlist", "Friday", "Friday")),), OWN.zones))
    page.until("plan?.setlists.Friday")
    page.tap("Setlists", ".map-side")
    lit = "[...document.querySelectorAll('#map-setlists .block')].findIndex((block) => block.classList.contains('now'))"
    for open_editor in False, True:
        if open_editor:
            page.tap("Edit", "#map-setlists")
            page.until("document.querySelector('#map-setlists .strip.tall')")
        for number in 0, 2, 1:
            page.studio.stage_report = {"layers": {"mine": {"entry": f"e{number}", "passed": 0.5}}}
            page.until(f"{lit} === {number}")
        tops = page.js("[...document.querySelectorAll('#map-setlists .block')].map((block) => Math.round(block.getBoundingClientRect().top))")
        assert len(tops) == 3 and len(set(tops)) == 1, "one after the other, from left to right"
