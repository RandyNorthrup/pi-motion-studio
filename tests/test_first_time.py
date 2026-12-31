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
from motion_studio.lightshow.soundmix import PIECE, RATE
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
    if tab == "sound":          # with everything that there can be
        mixing.ears.play(band.LINE.id, True)
        page.studio.sounds.switch("jack", True, mixing.ears.speakers)
        page.until("$('mixer-out').childElementCount && !document.querySelector('[data-id=master]').hidden")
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
    monkeypatch.setattr(hearing, "WORRY", 1e9)       # they only play when a test asks for that, and a busy computer needs its time until the page is there
    return band.Band(studio.ears, (band.LINE, band.WEBCAM, band.PHONE))


def strip(each):
    return f'.desk-strip[data-id="{each.id}"]'


def buttons(page, where):
    """What somebody can tap there."""
    return page.js("(where) => [...document.querySelector(where).querySelectorAll('button')].filter((each) => each.checkVisibility()).map((each) => each.textContent)", where)


def test_each_strip_only_has_what_does_something_there(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    page.until("$('mixer-out').childElementCount && $('mixer-now').textContent === 'Now: Living room phone'")
    assert buttons(page, "#follow") == ["Automatic", band.LINE.name, band.WEBCAM.name, band.PHONE.name]
    shown = {each.id: (buttons(page, strip(each)), page.page.locator(f"{strip(each)} .ride").is_visible()) for each in (band.LINE, band.WEBCAM, band.PHONE, *band.SPEAKERS)}
    assert shown == {"line": (["Speakers", "Details"], False), "webcam": (["On", "Details"], False), band.PHONE.id: (["Speakers", "Details"], True), "hdmi": (["On", "Details"], True), "jack": (["Off", "Test"], False)}
    assert not page.page.locator("[data-id=master]").is_visible() and not page.page.locator("#out-usual").is_visible() and page.page.locator("#out-home").is_visible()
    page.tap("Speakers", strip(band.LINE))
    page.until(f"!document.querySelector('{strip(band.LINE)} .solo').hidden")
    assert ears.sounds.plays("line") and "Solo" in buttons(page, strip(band.PHONE)) and buttons(page, "#follow")[-1] == "Everything in the mix"
    page.tap("Off", strip(band.SPEAKERS[1]))
    page.until("!document.querySelector('[data-id=master]').hidden")
    assert buttons(page, strip(band.SPEAKERS[1])) == ["On", "Details"] and page.page.inner_text("#out-usual") == "Back to TV or monitor"
    page.tap("Back to TV or monitor")
    page.until("$('out-usual').hidden && document.querySelector('[data-id=master]').hidden")
    assert ears.sounds.out is None


def test_with_one_input_there_is_nothing_to_choose(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    page.until("$('mixer-in').childElementCount === 3")
    page.tap(band.LINE.name, "#follow")
    page.arrives(lambda: ears.sounds.chosen == ["line"])
    ears.found = [band.WEBCAM]
    mixing.play(0.6)
    page.until("""$('mixer-now').textContent === "Now: HD Webcam, until USB sound card is back" """)
    assert buttons(page, "#follow") == ["Automatic", band.WEBCAM.name, f"{band.LINE.name}, not connected"] and page.page.inner_text("#follow-hint") == "It takes over again as soon as it is back."
    assert page.page.inner_text(f"{strip(band.WEBCAM)} .state") == "The show follows this for now"
    page.tap("Automatic", "#follow")
    page.until("""$('mixer-now').textContent === "The show follows: HD Webcam" """)
    assert not page.page.locator(".follow h3").is_visible() and not page.page.locator("#follow-hint").is_visible()
    page.tap("On", strip(band.WEBCAM))
    page.arrives(lambda: ears.sounds.channel(band.WEBCAM.id)["mute"])
    mixing.play(0.3)
    page.until(f"""document.querySelector('{strip(band.WEBCAM)} .power').textContent === "Off" && !$('mixer-trouble').hidden""")
    assert buttons(page, strip(band.WEBCAM)) == ["Off"] and page.page.inner_text("#mixer-trouble b") == "HD Webcam is off"


@pytest.mark.parametrize("size", [PHONE, TABLET])
def test_a_solo_that_silences_the_mix_says_so_and_ends_with_one_tap(guest, mixing, size):
    page, ears = guest(size, tab="sound"), mixing.ears
    sounds = ears.sounds
    ears.play("line", True)
    ears.follow("mix")
    sounds.set(band.PHONE.id, level=-60)
    mixing.play(0.3)
    page.until(f"!document.querySelector('{strip(band.PHONE)} .solo').hidden")
    place = f"document.querySelector('{strip(band.PHONE)}').getBoundingClientRect().top + scrollY"
    before = page.js(place)
    page.tap("Solo", strip(band.PHONE))
    page.arrives(lambda: sounds.channel(band.PHONE.id)["solo"])
    page.until("!$('mixer-trouble').hidden")
    assert page.page.inner_text("#mixer-trouble b") == "Level is off: Living room phone" and page.js(place) == before, "nothing jumps away under the finger"
    assert page.page.inner_text(f"{strip(band.LINE)} .state") == "Silent: Solo is on elsewhere"
    box = page.page.locator("#mixer-trouble").bounding_box()
    assert 0 <= box["x"] and box["x"] + box["width"] <= size[0] and box["y"] + box["height"] <= size[1], "it can be seen without scrolling"
    page.tap("Set it to 0 dB")
    page.until("$('mixer-trouble').hidden")
    assert sounds.channel(band.PHONE.id)["level"] == 0


def test_outputs_that_are_all_off_are_named(guest, mixing):
    page = guest(tab="sound")
    page.until("$('mixer-out').childElementCount")
    page.tap("On", strip(band.SPEAKERS[0]))
    page.until("!$('mixer-trouble').hidden && !$('out-usual').hidden")
    assert page.page.inner_text("#mixer-trouble b") == "All outputs are off" and not page.page.locator(f"{strip(band.PHONE)} .ride").is_visible(), "no fader without anything to hear"
    page.tap("Switch one on")
    page.until("$('mixer-trouble').hidden && $('out-usual').hidden")
    assert page.studio.sounds.out is None


def test_sliders_like_the_places_that_matter(guest, mixing):
    page = guest(tab="sound")
    react = page.page.locator("[data-page=sound] [data-setting=show_sensitivity]")
    page.until("document.querySelector('[data-page=sound] [data-setting=show_sensitivity]').value === '50'")
    react.press("ArrowRight")
    page.arrives(lambda: page.studio.show_sensitivity == 125)
    react.fill("100")
    page.arrives(lambda: page.studio.show_sensitivity == 400)
    mixing.ears.play(band.LINE.id, True)
    page.until(f"!document.querySelector('{strip(band.LINE)} .ride').hidden")
    page.tap("Details", strip(band.LINE))
    low = page.page.locator("#map-dialog label", has_text="Low cut").locator("input")
    low.press("ArrowRight")
    page.arrives(lambda: page.studio.sounds.channel(band.LINE.id)["low_cut"] == 40)
    words = page.page.inner_text("#map-dialog")
    assert "40 Hz" in words and "Middle frequency" not in words and "Center" in words and "Level" not in words, "that is on the strip"
    page.page.locator("#map-dialog label", has_text="Middle").locator("input").first.press("ArrowRight")
    page.until("$('map-dialog').innerText.includes('Middle frequency')")


def test_no_word_is_cut_in_the_narrowest_strip(guest, mixing):
    page, words = guest(PHONE, "sound"), sorted(filter(None, hearing.WORDS.values()))
    page.until("$('mixer-in').childElementCount === 3")
    cut = page.js("""([where, words]) => { const kind = document.querySelector(`${where} .kind`), cut = []; for (const word of words) { kind.textContent = word; if (kind.scrollWidth > kind.clientWidth) cut.push(word); } return cut; }""", [strip(band.PHONE), words])
    assert not cut and len(words) > 5


def test_the_only_one_in_a_row_lies_down(guest, mixing):
    """Otherwise it takes half of the width, the other half is empty, and what comes below is out of sight."""
    page, ears = guest(PHONE, "sound"), mixing.ears
    page.until("$('mixer-in').childElementCount === 3 && $('mixer-out').childElementCount")
    assert page.js("document.querySelectorAll('.lies').length") == 0
    ears.found = [band.WEBCAM]
    webcam, jack = strip(band.WEBCAM), strip(band.SPEAKERS[1])
    page.until(f"document.querySelector('{webcam}.lies') && $('mixer-in').childElementCount === 1")
    box = page.js("""(where) => { const at = (what) => { const { x, y, right, bottom } = document.querySelector(what).getBoundingClientRect(); return { x, y, right, bottom }; };
        return { row: at('#mixer-in'), all: at(where), power: at(`${where} .power`), meter: at(`${where} .bars`), more: at(`${where} .details`), out: at('#mixer-out'), wide: innerHeight - document.querySelector('#tabs').offsetHeight }; }""", webcam)
    assert box["all"]["x"] == box["row"]["x"] and box["all"]["right"] == pytest.approx(box["row"]["right"], abs=1), "the whole width"
    assert box["power"]["right"] < box["meter"]["x"] < box["meter"]["right"] < box["more"]["x"] and box["power"]["y"] < box["meter"]["y"] < box["meter"]["bottom"] < box["power"]["bottom"], "the meter is beside the button"
    assert box["out"]["bottom"] < box["wide"], "all outputs can be seen without scrolling"
    assert not page.page.locator(f"{jack}.lies").count(), "two outputs stand beside each other"


def test_a_fader_that_lies_goes_to_the_right(guest, mixing):
    mixing.ears.found, sounds = [band.PHONE], mixing.ears.sounds
    page, phone = guest(PHONE, "sound"), f"{strip(band.PHONE)}.lies .ride"
    page.until(f"document.querySelector('{phone}') && !document.querySelector('{phone}').hidden")
    assert page.page.get_attribute(phone, "aria-orientation") == "horizontal"
    fingers = Fingers(page)
    fingers.go((fingers.on(f"{phone} i"), (-80, 0)))
    assert -20 < sounds.channel(band.PHONE.id)["level"] < -8
    knob, track = (page.page.locator(what).bounding_box() for what in (f"{phone} i", phone))
    fingers.go((fingers.on(phone, 0.9, 0.4), (0, -120)))
    assert -20 < sounds.channel(band.PHONE.id)["level"] < -8, "a thumb that scrolls moves nothing here either"
    assert knob["x"] + knob["width"] / 2 == pytest.approx(track["x"] + track["width"] * page.js("(value) => faderAt(value)", sounds.channel(band.PHONE.id)["level"]), abs=2)


def test_a_message_only_answers_a_press(guest, mixing, monkeypatch):
    """There is nothing here that could play, as at an output that another app has."""
    monkeypatch.setattr(mixing.ears, "test", lambda _speaker: False)
    page, jack = guest(PHONE, "sound"), strip(band.SPEAKERS[1])
    page.until("$('mixer-out').childElementCount")
    page.page.wait_for_timeout(2500)
    assert page.page.inner_text("#toast") == ""
    page.tap("Test", jack)
    page.until("$('toast').textContent === 'This output is busy, or nothing is connected to it'")


class Fingers:
    """What a touch screen sends while fingers go over the page."""

    def __init__(self, page):
        self.page, self.wire = page.page, page.page.context.new_cdp_session(page.page)

    def go(self, *ways, steps=12):
        """All fingers at once: where each begins, and how far it goes."""
        for step in range(steps + 1):
            places = [{"x": x + right * step / steps, "y": y + down * step / steps, "id": number} for number, ((x, y), (right, down)) in enumerate(ways)]
            self.wire.send("Input.dispatchTouchEvent", {"type": "touchMove" if step else "touchStart", "touchPoints": places})
            self.page.wait_for_timeout(16)
        self.wire.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.page.wait_for_timeout(400)

    def on(self, what, right=0.5, down=0.5):
        """A place in a part of the page."""
        box = self.page.locator(what).bounding_box()
        return box["x"] + box["width"] * right, box["y"] + box["height"] * down


def test_a_thumb_that_scrolls_moves_no_fader(guest, mixing):
    """The page of a phone is longer than its screen, and most of it is faders."""
    page, sounds = guest(PHONE, "sound"), mixing.ears.sounds
    sounds.set(band.PHONE.id, level=-20)
    mixing.ears.play(band.LINE.id, True)
    phone, line = (f"{strip(each)} .ride" for each in (band.PHONE, band.LINE))
    page.until(f"document.querySelector('{phone}')?.ariaValueNow === '-20' && !document.querySelector('{line}').hidden")
    fingers = Fingers(page)

    def middle(what):
        page.js("(what) => document.querySelector(what).scrollIntoView({ block: 'center', inline: 'center' })", what)
        page.page.wait_for_timeout(200)
        return page.js("scrollY")
    before = middle(phone)
    fingers.go((fingers.on(phone, 0.9, 0.95), (0, -160)))
    assert page.js("scrollY") > before + 50 and sounds.channel(band.PHONE.id)["level"] == -20, "it goes on over the fader"
    before = middle(phone)
    fingers.go((fingers.on(f"{phone} i"), (0, -60)))
    assert page.js("scrollY") == before and sounds.channel(band.PHONE.id)["level"] > -15, "the knob is what a finger takes"
    for _ in range(2):
        page.page.locator(f"{phone} i").tap()
    page.arrives(lambda: sounds.channel(band.PHONE.id)["level"] == 0)
    before = middle(f"{strip(band.PHONE)} .power")
    fingers.go((fingers.on(f"{strip(band.PHONE)} .power"), (0, -120)))
    assert page.js("scrollY") > before + 50 and sounds.plays(band.PHONE.id), "nothing is pressed on the way"
    react = "[data-page=sound] [data-setting=show_sensitivity]"
    page.js("scrollTo(0, 0)")
    page.page.wait_for_timeout(200)
    fingers.go((fingers.on(react, 0.8), (0, -120)))
    assert page.studio.show_sensitivity == 100


def test_two_fingers_move_two_faders(guest, mixing):
    page, sounds = guest(tab="sound"), mixing.ears.sounds
    sounds.set(band.PHONE.id, level=-20)
    sounds.set(band.LINE.id, level=-10, speaker=True)
    phone, line = (f"{strip(each)} .ride i" for each in (band.PHONE, band.LINE))
    page.until(f"document.querySelector('{phone}')?.parentElement.ariaValueNow === '-20' && document.querySelector('{line}').parentElement.ariaValueNow === '-10'")
    page.js("(what) => document.querySelector(what).scrollIntoView({ block: 'center' })", phone)
    fingers = Fingers(page)
    fingers.go((fingers.on(phone), (0, -50)), (fingers.on(line), (0, 50)))
    page.arrives(lambda: sounds.channel(band.PHONE.id)["level"] > -15 and sounds.channel(band.LINE.id)["level"] < -15)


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


def test_details_show_what_counts_now(guest, mixing):
    """Somebody else at the projection or with TouchOSC changes the same input."""
    page, sounds = guest(tab="sound"), mixing.ears.sounds
    mixing.ears.play(band.LINE.id, True)
    page.until(f"$('mixer-in').childElementCount && !document.querySelector('{strip(band.LINE)} .ride').hidden")
    page.tap("Details", strip(band.LINE))
    page.until("$('map-dialog').open")
    sounds.set(band.LINE.id, bass=6, low_cut=100, side="mixed", voice=True)
    page.until("[...document.querySelectorAll('#map-dialog output')].some((each) => each.textContent === '+6 dB')")
    assert dialog(page, "Bass").input_value() == "6" and "100 Hz" in page.page.inner_text("#map-dialog") and dialog(page, "A voice").is_checked()
    assert page.button("Mono", "#map-dialog").get_attribute("aria-pressed") == "true" and page.button("Back to 0 dB", "#map-dialog").is_visible()
    sounds.restore(band.LINE.id)
    page.until("document.querySelector('#map-dialog [aria-pressed=true]').textContent === 'Stereo'")
    assert dialog(page, "Bass").input_value() == "0" and not dialog(page, "A voice").is_checked()
    mixing.ears.found = [band.WEBCAM]
    page.until("!$('map-dialog').open && !$('away').hidden")
    assert page.page.inner_text("#away-list").split("\n")[0] == band.LINE.name
    page.tap("Forget", "#away-list .line:first-child")
    page.arrives(lambda: band.LINE.id not in sounds.places)
    assert not page.asked


def test_back_to_defaults_is_not_undone_by_what_was_on_its_way(guest, mixing):
    page, sounds = guest(tab="sound"), mixing.ears.sounds
    mixing.ears.play(band.LINE.id, True)
    page.until(f"$('mixer-in').childElementCount && !document.querySelector('{strip(band.LINE)} .ride').hidden")
    page.tap("Details", strip(band.LINE))
    page.rest()
    slowly(page, 0.3)
    for value in "3", "5", "7":
        dialog(page, "Bass").fill(value)
        dialog(page, "Treble").fill(value)
    page.tap("Back to defaults", "#map-dialog")
    page.until("$('toast').textContent === 'As in the beginning, and as loud as before' && !sending", 8)
    assert sounds.channel(band.LINE.id)["bass"] == sounds.channel(band.LINE.id)["treble"] == 0
    assert dialog(page, "Bass").input_value() == dialog(page, "Treble").input_value() == "0"
    page.tap("Close", "#map-dialog")


def test_what_was_chosen_and_is_gone_with_all_the_others(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    ears.follow(band.WEBCAM.id)
    ears.found = []
    mixing.play(0.6)
    page.until("$('mixer-now').textContent === 'Until HD Webcam is back, the visuals move to music of their own.'")
    assert buttons(page, "#follow") == ["Automatic", f"{band.WEBCAM.name}, not connected"] and page.page.locator("#mixer-none").is_visible()


def test_an_output_says_whether_it_has_something_to_play(guest, mixing):
    page, ears = guest(tab="sound"), mixing.ears
    ears.play(band.PHONE.id, False)
    page.until(f"""document.querySelector('{strip(band.SPEAKERS[0])} .state').textContent === 'Nothing to play'""")
    assert page.page.inner_text("#mixer-silent") == "Nothing is played. Switch on Speakers at an input to hear it."
    ears.play(band.PHONE.id, True)
    ears.mixer.step(round((hearing.DEAF + 1) * RATE / PIECE), time.monotonic())           # the phone pauses
    ears._used = 0.0
    ears.tend(time.monotonic())
    page.until(f"""document.querySelector('{strip(band.SPEAKERS[0])} .state').textContent === 'Waiting for sound'""")
    assert page.button("On", strip(band.SPEAKERS[0])).get_attribute("aria-pressed") == "true" and not page.page.locator("#mixer-silent").is_visible()


def test_other_apps_have_nothing_to_set(guest, studio, mixing):
    """What they play comes out of the speakers already."""
    mixing.ears.found, mixing.ears.others = [band.LINE, band.OWN], True
    page = guest(tab="sound")
    page.until(f"document.querySelector('{strip(band.OWN)}')")
    assert buttons(page, strip(band.OWN)) == [] and page.page.locator(f"{strip(band.OWN)} .bars").is_visible() and band.OWN.name in buttons(page, "#follow")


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
