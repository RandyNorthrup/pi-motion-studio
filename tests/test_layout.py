"""Nothing at the projection overlaps, is cut off or too small to read, whatever the names are and whichever controller is there."""

from types import SimpleNamespace

import pytest

from layout import faults, watched
from motion_studio.lightshow.helpsheet import SCREENS
from motion_studio.lightshow.mapdesk import FOUND, LAYERS, MAPPING, MOVEMENT, ZONES
from motion_studio.lightshow.mapping import Content, sent, with_form
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.sync.hub import Sync

LONG = "Geiss + Flexi + Martin - Bipolar Disorder Remix (Astral Projection Dub) nz+ textured shifter 3"
ZONE, LAYER, PLACE, PHONE = "The big window above the bar on the left", "A layer with quite a long name", "Warehouse on the river, upper floor", "The telephone of somebody with a long name"
CARD = "Focusrite Scarlett 18i20 3rd Generation USB Audio"
NAMES = LONG[:12], ZONE[:12], LAYER[:12], PLACE[:12], PHONE[:12], CARD[:12]
CONTROLLERS = {"xbox": "Xbox Series X Controller", "playstation": "DualSense Wireless Controller", "steam": "Steam Deck Controller", "keyboard": ""}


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
    desk.inputs.pads = {1: SimpleNamespace(name=CONTROLLERS[request.param], get_axis=lambda _axis: 0)} if request.param != "keyboard" else {}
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


def test_the_help_for_every_screen(screen, monkeypatch):
    screen.desk.open = "help"
    for name in SCREENS:
        monkeypatch.setattr(screen.desk, "_draw_help", lambda alpha, name=name: screen.desk.sheet.draw(alpha, name))
        for screen.desk.sheet.table in False, True:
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


def test_the_sound(screen):
    desk, ears = screen.desk, screen.studio.ears
    ears.speakers = [("jack", "Headphones"), ("hdmi", "HDMI")]
    many = [Input(str(i), CARD if i % 2 else "Webcam", "line") for i in range(14)]
    for phones, inputs in ((0, []), (1, many[:2]), (12, many)):
        ears.bluetooth = SimpleNamespace(ready=phones > 0, visible=90, paired=[(str(i), PHONE, i == 0) for i in range(phones)], again=lambda: None, close=lambda: None)
        ears.found = inputs
        desk.open = "sound"
        for desk.sound.column in 0, 1:
            for _ in range(3):
                screen.check(f"{phones} phones, {len(inputs)} inputs")
                desk.sound.press("up")      # from the first one to the last
    ears.bluetooth = None


def test_shapes_and_letters(screen):
    screen.desk.open = "map"
    screen.desk.map.add()
    for page in range(2):
        screen.desk.shapes.page = page
        screen.check(f"page {page}")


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

