"""Nothing at the projection overlaps, is cut off or too small to read, whatever the names are and whichever controller is there."""

from dataclasses import asdict, replace
from time import monotonic
from types import SimpleNamespace

import pytest

from band import SPEAKERS, Band
from layout import faults, watched
from motion_studio.lightshow.drive import Drive
from motion_studio.lightshow.effectdesk import OTHER
from motion_studio.lightshow.effects import GROUPS, KINDS, read_all
from motion_studio.lightshow import ears as hearing, keypad, shapepicker
from motion_studio.lightshow.helpsheet import SCREENS, SHEETS
from motion_studio.lightshow.mapdesk import FOUND, LAYERS, MAPPING, MOVEMENT, ZONES
from motion_studio.lightshow.mapping import Content, sent, with_form
from motion_studio.lightshow.shows import CATALOG
from motion_studio.lightshow.sources import Input, Speaker
from motion_studio.lightshow.sync.clock import KINDS as BEATS
from motion_studio.lightshow.sync.hub import Sync

LONG = "Geiss + Flexi + Martin - Bipolar Disorder Remix (Astral Projection Dub) nz+ textured shifter 3"
ZONE, LAYER, PLACE, PHONE = "The big window above the bar on the left", "A layer with quite a long name", "Warehouse on the river, upper floor", "The telephone of somebody with a long name"
COUPLE = "Maximiliana Zoë & Bartholomäus Jørgensen"
CARD = "Focusrite Scarlett 18i20 3rd Generation USB Audio"
NAMES = LONG[:12], ZONE[:12], LAYER[:12], PLACE[:12], PHONE[:12], CARD[:12]
CONTROLLERS = {"xbox": "Xbox Series X Controller", "playstation": "DualSense Wireless Controller", "steam": "Steam Deck Controller", "keyboard": "", "finger": ""}


class Longest:
    """The show, with a visual that has a long name and a long number."""

    picture = SimpleNamespace(id=83029, name=LONG)

    def __init__(self, lights):
        self._lights = lights

    def __getattr__(self, name):
        return getattr(self._lights, name)


@pytest.fixture
def studio(studio):
    """With everything that puts one more button into the bar."""
    studio.home, studio.sync = True, Sync(studio, network=False)
    studio.clock = studio.sync.clock
    yield studio
    studio.sync.close()


@pytest.fixture(params=CONTROLLERS)
def screen(request, stage, player, monkeypatch):
    """A function that checks what is open now."""
    desk = player.desk
    desk.inputs.pads = {1: SimpleNamespace(name=CONTROLLERS[request.param], get_axis=lambda _axis: 0)} if CONTROLLERS[request.param] else {}
    desk.inputs.used = "pad" if desk.inputs.pads else "finger" if request.param == "finger" else "keys"
    monkeypatch.setattr(desk, "lights", Longest(desk.lights))

    def check(what):
        stage.gfx.ren.clear()
        with watched(stage.gfx) as boxes:
            desk.draw(1)
        stage.gfx.ren.present()
        assert boxes and not sorted(set(faults(boxes, NAMES))), what

    return SimpleNamespace(check=check, desk=desk, studio=stage.studio, stage=stage)


def test_the_checker_finds_faults(gfx):
    with watched(gfx) as boxes:
        gfx.plate(300, 300, 100, 40)
        gfx.text("Wider than its button", 300, 300, 30)
        gfx.text("Over it", 310, 305, 30)
        gfx.text("Outside", 1270, 700, 30)
        gfx.text("Far too long for this place", 640, 500, 20, fit=60)
        gfx.plate(340, 300, 100, 40)
    said = " ".join(faults(boxes))
    assert all(words in said for words in ("wider than its button", "overlap by", "leaves the picture", "is cut off", "two buttons overlap"))


def test_the_bar_and_its_explanations(screen):
    screen.desk.open = "bar"
    for live in False, True:
        screen.studio.apply({"live": live})
        for number, button in enumerate(screen.desk.buttons):
            screen.desk.focus = number
            screen.check(button.caption)
    screen.studio.apply({"live": False})


def test_the_bar_at_its_ends_and_whoever_gives_the_beat(screen):
    desk, studio = screen.desk, screen.studio
    desk.open, captions = "bar", [button.caption for button in desk.buttons]
    for caption, settings in ("Sensitivity", {"show_sensitivity": 400}), ("Sensitivity", {"show_sensitivity": 25}), ("Stays for", {"show_seconds": 600, "show_order": "one"}), ("Stays for", {"show_seconds": 5, "show_order": "one"}):
        studio.apply(settings)
        desk.focus = captions.index(caption)
        screen.check(settings)
    desk.focus = captions.index("Tempo")
    for gives in "", "stagelinq":
        for chosen in "auto", *BEATS:
            studio.apply({"sync_source": chosen})
            if gives:
                studio.clock.report(gives, 1.0, 128.0)
            studio.sync.tick(monotonic())
            screen.check(f"{chosen} is chosen, and {gives or 'nobody'} gives the beat")


def test_the_help_for_every_screen(screen, monkeypatch):
    screen.desk.open = "help"
    for name in SCREENS:
        monkeypatch.setattr(screen.desk, "_draw_help", lambda alpha, name=name: screen.desk.sheet.draw(alpha, name))
        for screen.desk.sheet.sheet in SHEETS:
            screen.check(name)


def test_the_library_and_the_keys(screen):
    desk = screen.desk
    desk.open, desk.count, desk.page = "list", 83029, 6918
    desk.entries = [{"id": 83000 + i, "name": LONG, "liked": True, "hidden": False, "strobe": True, "key": str(i)} for i in range(12)]
    screen.check("library")
    desk.text = "a search for something"
    screen.check("search")
    desk._search()
    screen.check("search with keys")
    desk.keys.back = ""
    desk.ask_number("83029")
    for peek in (None, ("83029", desk.entries[0], None), ("83029", None, None)):
        desk._peek = peek
        screen.check("number")
    desk._jobs.clear()


def test_the_sound(screen, monkeypatch):
    desk, ears, sounds = screen.desk, screen.studio.ears, screen.studio.sounds
    monkeypatch.setattr(hearing, "record", hearing.record)
    monkeypatch.setattr(hearing, "player", hearing.player)
    many = [Input(f"computer:{i}" if i % 3 == 2 else str(i), CARD if i % 2 else "Webcam", "computer" if i % 3 == 2 else "line") for i in range(14)]
    for phones, inputs in ((0, []), (1, many[:2]), (12, many)):
        ears.bluetooth = SimpleNamespace(ready=phones > 0, visible=90, turned_down={"phone:0", "1"}, paired=[(str(i), PHONE, i < 3) for i in range(phones)], again=lambda: None, close=lambda: None, inputs=[], why="Phones need the package bluez-alsa-utils, which is missing here")
        Band(ears, inputs, [*SPEAKERS, Speaker("usb", CARD)])
        for number in sounds.places[:3]:
            sounds.set(number, picture=True, speaker=number != "0", level=-59.5, middle=3, middle_at=5900, pan=-95, solo=number == "1")
        desk.do("sound")
        for page in "", *sounds.places[:2], "usb", "phones", "together", "follow", "away":
            desk.sound._enter(page)
            for key in [row.key for row in desk.sound.rows if row.key]:
                desk.sound.focus(key)
                screen.check(f"{phones} phones, {len(inputs)} inputs, {page} {key}")
        desk.sound._enter("")
        for number in sounds.places:
            sounds.set(number, speaker=False, solo=False)
        screen.check(f"{len(inputs)} inputs that are not played")
        for number in sounds.places:
            sounds.set(number, speaker=True)
        sounds.play_to()
        assert bool(inputs) == bool(desk.sound.rows and desk.sound.trouble)
        screen.check(f"{len(inputs)} inputs, and all outputs are off")
        sounds.play_to("usb", "jack")
        desk.sound.scroll(len(desk.sound.rows) - desk.sound.most)
        screen.check(f"{len(inputs)} inputs, the end of the page")
        if inputs:
            sounds.listen("gone")
            sounds.names["gone"], sounds.places[-1] = CARD, "gone"
            ears.tend(monotonic())
            desk.sound.focus(ears.heard[0])
            assert ears.missing() == CARD
            screen.check(f"{len(inputs)} inputs, and what somebody has chosen is gone")
            for says in "very quiet", "silent":
                ears.quiet = f"{CARD} is {says}"
                desk.do("sound")
                screen.check(f"{len(inputs)} inputs, {says}")
                desk.do("bar")
                desk.focus = [button.caption for button in desk.buttons].index("Sound")
                screen.check(f"the bar, {says}")
            ears.quiet = ""
    ears.bluetooth, ears.found, ears.speakers = None, [], []
    sounds.reset()


def test_shapes_and_letters(screen):
    screen.desk.open = "map"
    screen.desk.map.add()
    for page in range(shapepicker.WORD_PAGE):
        screen.desk.shapes.page = page
        screen.check(f"page {page}")


def test_the_effects(screen):
    desk, plans = screen.desk, screen.studio.plans
    page = desk.effects
    desk.do("effects")
    screen.check("mapping is off")
    move = {"source": "treble", "low": 0.0, "high": 1.0}
    chain = [{"id": f"e{number}", "kind": kind, "on": number != 2, "moves": [move if number == 3 else None, *[move if number == 4 else None] * 4]} for number, kind in enumerate(("film", "ripple", "strobe", "dark", "twirl"))]
    plans.switch(True)
    plans.change(replace(plans.mapping, effects=read_all([{"id": f"e{number}", "kind": "hue"} for number in range(6)])).with_layer("l1", name=LAYER, effects=read_all(chain), blend="exclusion", move=Drive("treble")))
    screen.studio.stage_report = {"load": 1.23, "crowded": True, "layers": {}}
    for page.layer in "", "l1":
        for key in [row.key for row in page.rows if row.key]:
            page.focus(key)
            screen.check(f"{page.layer} {key}")
    page.left += OTHER
    screen.check("at the right edge")
    page.left -= OTHER
    page.knob = 0
    screen.check("the opacity of a layer")
    for effect in ("e1", "e3", "e4"):
        page.effect, page.knob = effect, None
        for key in [row.key for row in page.rows]:
            page.focus(key)
            screen.check(f"{effect} {key}")
        for page.knob in 0, 1:
            for key in [row.key for row in page.rows]:
                page.focus(key)
                screen.check(f"{effect} {page.knob} {key}")
    page.press("add")
    for page.group in range(len(GROUPS)):
        for key in [row.key for row in page.rows]:
            page.focus(key)
            screen.check(f"list {key}")
    page.group = None
    screen.studio.stage_report = {}


def test_the_longest_words_of_all_effects_have_room(screen):
    """Every effect with every step of its knobs, and with every knob in motion."""
    desk, plans = screen.desk, screen.studio.plans
    desk.do("effects")
    page = desk.effects
    for kind, about in KINDS.items():
        steps = max((len(knob.options) for knob in about.knobs), default=0) or 1
        for step in range(steps + 1):
            moves = [asdict(Drive("treble"))] * (len(about.knobs) + 1) if step == steps else []
            plans.change(replace(plans.mapping, effects=read_all([{"id": "e1", "kind": kind, "knobs": [min(1.0, (step + 0.5) / max(1, len(knob.options))) for knob in about.knobs], "moves": moves}])))
            page.effect = "e1"
            screen.check(f"{kind} {step}")
            if step == 0:
                page.effect = ""
                screen.check(kind)


def test_the_editor_of_the_mapping(screen):
    desk, plans = screen.desk, screen.studio.plans
    mapping, star = with_form(plans.mapping, {"shape": "figure", "figure": "star"})
    mapping = sent(mapping.with_zone(star, name=ZONE, layers=("l1",)), star, "eight").with_layer("l1", name=LAYER, content=Content("visual", "x", LONG))
    desk.map.number, desk.map.stop = star, 3
    screen.studio.stage_report = {"load": 1.23, "crowded": True, "layers": {}}
    for wide in False, True:
        if wide:
            plans.change(mapping)
            plans.save_as(PLACE)
        desk.open, desk.map.offers, desk.map.taken = "map", list(plans.mapping.zones), {0}
        for desk.map.page in ZONES, MOVEMENT, LAYERS, MAPPING, FOUND:
            for number, button in enumerate(desk.map.buttons):
                desk.map.focus = number
                screen.check(f"page {desk.map.page}, {button.caption}")


def test_the_gallery_of_ready_shows(screen):
    desk, page = screen.desk, screen.desk.ready
    desk.do("ready")
    for page.group in 0, 1:
        for spot in range(len(page._keys())):
            page.spot = spot
            screen.check(f"wall {spot}")
    for key, show in CATALOG.items():
        for on in False, True:
            if on:
                screen.studio.shows.start(key)
            page._open(key)
            for field in show.fields:
                page.words[field.key] = max(field.options, key=lambda option: len(option[1]))[0] if field.options else "8" * field.most if field.digits else COUPLE[:field.most]
            for row in range(len(list(page._rows()))):
                page.row = row
                screen.check(f"{key} {row}")
        page.page = "strip"
        for button in range(len(list(page._buttons()))):
            page.row = button
            screen.check(f"{key} is on, {button}")


def test_the_keys_for_a_name(screen):
    desk = screen.desk
    for key, row in ("birthday", 1), ("graduation", 2), ("rock", 1):
        desk.do("ready")
        desk.ready._open(key)
        desk.ready.row = row
        desk.ready.press("ok")
        assert desk.open == "keys" and desk.keys.back == "ready"
        for desk.keys.small in False, True:
            screen.check(f"{key} {desk.keys.title}")
        if desk.keys.rows is keypad.NAMES:
            desk.keys.press("ok")
            desk.keys._use("accents")
            screen.check("letters with accents")
        desk.close_menu()
