"""What was saved, but does not exist any more: a device, a source of the beat, a setlist, a value. No button of the bar and no row of a page may stumble over it."""

import json
import random

import pygame
import pytest

from motion_studio import config
from motion_studio.lightshow import ears as hearing, inputs
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.mapping import BLENDS, Content, Layer, Mapping, Zone
from motion_studio.lightshow.sync.clock import KINDS
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.settings import Number, beside
from motion_studio.studio import DEFAULTS, SETTINGS, Studio
from band import Band
from stagehand import Pad, Player

WAYS = "up", "down", "left", "right", "default", "ok"
LAYERS = [{"id": "l1", "name": "A", "content": {"kind": "setlist", "key": "Gone", "name": "Gone"}}, {"id": "l2", "name": "B", "content": {"kind": "visual", "key": "gone", "name": "Gone"}},
          {"id": "l3", "name": "C", "content": {"kind": "picture", "key": "gone.png", "name": "Gone"}}, {"id": "l4", "name": "D", "content": {"kind": "gone"}, "blend": "gone"}]
ZONES = [{"id": "z1", "name": "One", "layers": ["l1", "l2", "l3", "l9"]}, {"id": "z2", "name": "Two", "shape": "figure", "figure": "gone"}, {"id": "z3", "name": "Three", "layers": []}]
DEVICES = {"auto": False, "places": ["line:gone", "phone:gone"], "names": {"line:gone": "Old mixer"}, "out": ["gone"], "master": "gone",
           "strips": {"line:gone": {"picture": True, "side": "gone", "low_cut": 73}, "phone:gone": {"picture": True, "gone": 1}}, "ways": {"gone": {"level": -7, "side": "gone"}}}
SAVED = {       # what the file of the settings and the one of the mappings have
    "every setting": ({"settings": dict.fromkeys(SETTINGS, "gone"), "edition": 2}, {}),
    "every number": ({"settings": {name: 37 for name, setting in SETTINGS.items() if isinstance(setting, Number)}, "edition": 2}, {}),      # between two steps of the bar
    **{f"the beat of {name}": ({"settings": {"sync_source": name}, "edition": 2}, {}) for name in KINDS},
    "the devices": ({"sound": DEVICES}, {}),
    "an input from before the mixer": ({"input": "line:gone", "speaker": "gone"}, {}),
    "the visual": ({"show_key": "gone", "settings": {"show_order": "loop", "show_pool": "liked"}, "edition": 2}, {}),
    "the words of a show": ({"show_words": {"gone": {"name": "Alex"}, "wedding": {"gone": "x", "names": 7}, "birthday": {"name": "", "age": "gone"}}}, {}),
    "what a mapping shows": ({}, {"on": True, "name": "Gone", "now": {"layers": LAYERS[:3], "zones": [ZONES[0], ZONES[2]]}, "saved": {"Old": {"layers": LAYERS[:1], "zones": ZONES[:1]}, "Odd": {"layers": LAYERS, "zones": ZONES}}}),
    "a whole mapping": ({}, {"on": True, "name": "Gone", "now": {"layers": LAYERS, "zones": ZONES}, "saved": {"Odd": 7}, "setlists": {"Odd": {"entries": [{"id": "e1", "kind": "gone"}]}}}),
    "all zones and layers": ({}, {"on": True, "now": {"layers": [], "zones": []}}),
}


@pytest.fixture()
def studio(request, monkeypatch):
    """A studio that finds these files at its start, with devices that are not those from then."""
    for name in ("record", "player"):
        monkeypatch.setattr(hearing, name, getattr(hearing, name))      # the band exchanges them
    settings, plans = SAVED[getattr(request, "param", "the devices")]
    config.CONFIG_FILE.write_text(json.dumps(settings), encoding="utf-8")
    config.CONFIG_FILE.with_name(".motion_studio_mapping.json").write_text(json.dumps(plans), encoding="utf-8")
    studio = Studio()
    studio.ears, studio.home, studio.sync = Ears(studio, invent=True), True, Sync(studio, network=False)
    studio.clock = studio.sync.clock
    Band(studio.ears)
    yield studio
    studio.sync.close()
    studio.ears.close()


@pytest.fixture()
def player(stage, monkeypatch):
    """Somebody with a controller. They do not wait for the visual of the show, which some of these mappings do not play."""
    monkeypatch.setattr(inputs.controller, "Controller", Pad)
    monkeypatch.setattr(inputs, "has_mouse", lambda: True)
    assert stage.run(60, until=lambda: stage.show.lights.library is not None)
    found = Player(stage)
    found.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    stage.run(0.5)
    return found


def look(stage):
    """One picture, with a beat for the bar."""
    stage.studio.sync.tick(0.0)
    stage.run(1 / 60)


@pytest.mark.parametrize("studio", SAVED, indirect=True)
def test_the_bar_goes_on_with_whatever_is_gone(stage, player):
    desk, studio = player.desk, stage.studio
    first = {name: getattr(studio, name) for name in SETTINGS}
    for number, button in enumerate(desk.buttons):
        for what in WAYS:
            for name, value in first.items():
                setattr(studio, name, value)        # as it was found, for each of them
            desk._show("bar")
            desk.focus = number
            look(stage)
            desk._in_bar(what)
            look(stage)
            desk.open, desk.pick = "", None
        assert button.value() is not None
        studio.running = True


@pytest.mark.parametrize("studio", ["the devices", "an input from before the mixer", "the words of a show", "what a mapping shows", "a whole mapping", "all zones and layers", "the beat of link"], indirect=True)
def test_every_row_of_every_page_goes_on_with_whatever_is_gone(stage, player):
    desk, studio = player.desk, stage.studio

    def everything(open_it, rows, choose, press):
        """Each way on each row, always from the same page."""
        open_it()
        look(stage)
        for key in rows():
            for what in WAYS:
                open_it()
                choose(key)
                press(what)
                look(stage)
                if desk.open == "keys":
                    desk.keys.press("ok")
                    look(stage)
                desk.open, desk.pick = "", None
    for page in range(desk.map.count):
        def editor(page=page):
            desk.do("map")
            desk.map.page = page
        everything(editor, lambda: range(len(desk.map.buttons)), lambda at: setattr(desk.map, "focus", min(at, len(desk.map.buttons) - 1)), desk.map.press)
    for view in ("", "phones", "together", "line:gone", "line", "hdmi", "gone"):
        def mixer(view=view):
            desk.do("sound")
            desk.sound._enter(view)
        everything(mixer, lambda: [row.key for row in desk.sound.rows if row.key], desk.sound.focus, desk.sound.press)
    for layer in ("", "l1", "l2", "gone"):
        def effects(layer=layer):
            desk.do("effects")
            desk.effects.layer = layer
        everything(effects, lambda: [row.key for row in desk.effects.rows if row.key], desk.effects.focus, desk.effects.press)
    assert studio.running or studio.home


@pytest.mark.parametrize("studio", ["the devices", "what a mapping shows", "all zones and layers", "the words of a show"], indirect=True)
def test_somebody_who_presses_anything_finds_no_fault(stage, player):
    desk, studio, dice = player.desk, stage.studio, random.Random(7)
    words = "ok", "ok", "ok", "up", "down", "left", "right", "page on", "page back", "default", "close", "pool", "like", "search", "forward", "help", "undo", "switch", "add", "delete", "erase", "hide", "earlier", "later"
    pages = {"bar": desk._in_bar, "map": desk.map.press, "list": desk._in_list, "keys": desk.keys.press, "sound": desk.sound.press, "shapes": desk.shapes.press, "effects": desk.effects.press, "ready": desk.ready.press}
    for step in range(1500):
        if not desk.open or step % 60 == 0:
            desk.do(dice.choice(("bar", "map", "list", "sound", "effects", "ready", "number", "number 7", "help")))
        what = dice.choice(words)
        if what in ("close", "help") or desk.open == "help":
            desk.close_menu()
        elif desk.open:
            pages[desk.open](what)
        look(stage)
        studio.running, studio.live = True, False


def test_what_is_gone_while_a_page_is_open_does_no_harm(stage, player):
    desk, studio = player.desk, stage.studio
    studio.plans.change(Mapping((Layer("l1", "A"), Layer("l2", "B", Content("color", name="White"))), (Zone("z1", "One", layers=("l1",)), Zone("z2", "Two", layers=("l2",)))))
    studio.plans.switch(True)
    desk.do("map")
    desk.map.number, desk.map.layer, desk.map.corner = "z2", "l2", 3
    look(stage)
    studio.plans.change(Mapping((Layer("l1", "A"),), ()))
    look(stage)
    for page in range(desk.map.count):
        desk.map.page = page
        for at in range(len(desk.map.buttons)):
            desk.map.focus = min(at, max(0, len(desk.map.buttons) - 1))
            desk.map.press("right")
            desk.map.press("up")
            look(stage)


def test_a_press_while_the_next_page_of_the_library_comes_does_nothing(stage, player):
    desk = player.desk
    desk.do("list")
    assert stage.run(5, until=lambda: desk.entries)
    desk.entries, desk.count, desk.page = desk.entries[:1], 13, 1
    desk._in_list("left")       # to the last picture of the page before, which is not here yet
    assert desk.spot == 11
    for what in ("ok", "like", "hide"):
        desk._in_list(what)
    assert desk.open == "list" and stage.studio.show_wish is None


@pytest.mark.parametrize(("values", "now", "by", "around", "then"), [
    (("auto", "link"), "midi", 1, True, "link"), (("auto", "link"), "midi", -1, True, "link"), (("auto",), "midi", 1, True, "auto"), (BLENDS, None, 0, False, BLENDS[0]),
    ((5, 10, 15), 11, 1, False, 15), ((5, 10, 15), 900, 1, False, 15), ((5, 10, 15), -3, -1, False, 5), ({"a": 1, "b": 2}, "b", 1, True, "a"),
])
def test_what_is_not_in_the_list_counts_as_the_first_one(values, now, by, around, then):
    assert beside(values, now, by, around=around) == then


@pytest.mark.parametrize("name", SETTINGS)
@pytest.mark.parametrize("value", ["gone", None, [], {}, -1e99])
def test_a_setting_that_makes_no_sense_begins_with_its_default(name, value):
    config.CONFIG_FILE.write_text(json.dumps({"settings": {name: value}, "edition": 2}), encoding="utf-8")
    setting, found = SETTINGS[name], getattr(Studio(), name)
    assert found == DEFAULTS[name] or isinstance(setting, Number) and found == setting.low
