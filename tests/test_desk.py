"""Working the show at the projection: the bar, the library, numbers, the sound and the mapping, by controller, keyboard and mouse."""

from dataclasses import asdict
import json
import math
import threading
import time
from types import SimpleNamespace

import numpy as np
import pygame
import pytest

from motion_studio import overlays
from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W, Texture
from motion_studio.gfx import AMBER, BLACK, GREEN, SOFT
from motion_studio.lightshow import ears as hearing, effectdesk, finder, glass, keypad, mapdesk, shapepicker, shapes, sounddesk
from motion_studio.lightshow.desk import BAR, DIRECT, Desk, MENU
from motion_studio.lightshow.mapdesk import FOUND, LAYERS, MAPPING, MOVEMENT, ROW, STRIP, ZONES
from motion_studio.lightshow.mapping import Mapping, Zone
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.overlays import ConnectCard, Way
from band import LAPTOP, LINE, OWN, PHONE, WEBCAM, Band
from stagehand import Pad


def test_a_controller_changes_visuals_and_moves_them(stage, player):
    lights, studio, desk = stage.show.lights, stage.studio, player.desk
    assert "Menu" in studio.toast[0]
    first = lights.picture.id
    player.press("A")
    assert stage.run(5, until=lambda: lights.picture.id != first)
    player.press("B")
    assert stage.run(5, until=lambda: lights.picture.id == first)
    player.press("Y")
    assert stage.run(5, until=lambda: first in lights.library.liked)
    player.press("RIGHTSHOULDER")
    assert studio.show_sensitivity == 125 and "125" in studio.toast[0]
    assert not lights.steer._now.any(), "a stick at rest moves nothing"
    pad = desk.inputs.pads[7]
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    stage.run(0.5)
    assert lights.steer._now[0] > 0.9 and not desk.open
    # The same controller plugged in again, and unplugged.
    player.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    assert pad.open and desk.inputs.pads[7] is pad
    player.send(pygame.CONTROLLERDEVICEREMOVED, instance_id=7)
    stage.run(0.5)
    assert not pad.open, "otherwise its file stays open for good"
    assert not desk.inputs.pads and abs(lights.steer._now[0]) < 0.05 and "disconnected" in studio.toast[0]


def test_a_phone_that_shows_the_picture_learns_what_the_buttons_do(stage, player, tmp_path):
    studio, desk = stage.studio, player.desk
    desk.glass.file = tmp_path / "controls.json"

    def told():
        stage.run(0.1)
        return json.loads(desk.glass.file.read_text(encoding="utf-8"))
    show = told()
    assert show["buttons"]["a"] == "Next" and show["buttons"]["start"] == "Menu" and not show["menu"]
    player.press("START")
    assert told()["buttons"] == {"a": "OK", "b": "Close", "lb": "Calmer", "rb": "Wilder", "lt": "Before", "rt": "Next", "select": "Blackout"} and told()["menu"]
    desk.ask_number()
    assert told()["typing"] and told()["buttons"]["start"] == "Done", "the keyboard of the phone comes up"
    desk.close_menu()
    desk.open = ""
    studio.apply({"live": True})
    assert told()["buttons"]["start"] == "Hold: Menu", "nothing opens by accident then"
    studio.show_qr_overlay = True
    assert told()["buttons"] == {"a": "OK"}
    for screen, (_, buttons) in glass.SCREENS.items():
        assert all(0 < len(words) <= 14 for words in buttons.values()), screen
        table = {"bar": BAR, "map": mapdesk.KEYS, "keys": keypad.WORDS, "effects": effectdesk.KEYS, "sound": sounddesk.KEYS}.get(screen, MENU) if screen else DIRECT
        names = {"lb": "l1", "rb": "r1", "lt": "l2", "rt": "r2", "select": "view", "start": "menu"}
        assert all(f"pad {names.get(button, button)}" in table for button in buttons), screen


def test_the_bar_sets_everything_and_closes_by_itself(stage, player):
    studio, desk = stage.studio, player.desk
    player.press("START")
    assert desk.open == "bar"
    player.press("DPAD_RIGHT", "DPAD_RIGHT", "DPAD_RIGHT")
    assert desk.buttons[desk.focus].caption == "Sequence"
    player.press("A")
    assert studio.show_order == "loop"
    player.press("DPAD_RIGHT", "DPAD_UP")
    assert studio.show_seconds == 45
    player.press("DPAD_DOWN", seconds=1.5)
    assert studio.show_seconds == 5, "holding it repeats"
    # The left stick finds its way through the bar, and does not push the picture meanwhile.
    desk.inputs.pads[7].axes[pygame.CONTROLLER_AXIS_LEFTX] = 30000
    stage.run(0.1)
    desk.inputs.pads[7].axes.clear()
    stage.run(0.1)
    assert desk.buttons[desk.focus].caption == "Play from" and not stage.show.lights.steer._now[0]
    stage.run(13)
    assert not desk.open


def test_pictures_are_found_with_the_keyboard(stage, player):
    lights, desk = stage.show.lights, player.desk
    everything = lights.library.ids()
    player.type("l")
    assert desk.open == "list" and stage.run(5, until=lambda: desk.count == len(everything)) and desk.text == ""
    assert [entry["id"] for entry in desk.entries] == everything
    assert stage.run(5, until=lambda: all(isinstance(picture, Texture) for picture in desk._pictures.values()))
    last = lights.library.search(size=100)[0][-1]
    word = next(word for word in last["name"].lower().split() if word.isalpha() and lights.library.search(word)[1] < len(everything))
    player.type(*word)
    wanted = [entry["id"] for entry in lights.library.search(word)[0]]
    assert desk.text == word and stage.run(5, until=lambda: [entry["id"] for entry in desk.entries] == wanted)
    player.type("F2")
    assert stage.run(5, until=lambda: wanted[0] in lights.library.liked)
    player.type("RETURN")
    assert not desk.open and stage.run(5, until=lambda: lights.picture.id == wanted[0])
    player.type("l", "x", "x", "x", "x")
    assert stage.run(5, until=lambda: desk.count == 0 and not desk.entries)
    player.type("RETURN", "RIGHT", "DOWN", "ESCAPE")
    assert not desk.open and stage.studio.running, "it only closes the list"


def test_a_finger_draws_and_presses(stage, player):
    lights, desk = stage.show.lights, player.desk

    def finger(kind, x, y, number=7, **more):
        player.send(getattr(pygame, f"FINGER{kind}"), x=x / W, y=y / H, finger_id=number, touch_id=1, **more)
        stage.run(0.05)

    finger("DOWN", 600, 300)
    assert len(lights.steer._splashes) == 1 and not desk.inputs.arrow, "the visual feels it, and nobody needs a pointer"
    finger("DOWN", 100, 100, number=8)
    assert len(lights.steer._splashes) == 1 and round(desk.inputs.pointer[0]) == 600, "a second one waits"
    finger("UP", 100, 100, number=8)
    finger("UP", 600, 300)
    assert "mouse" not in desk.inputs._down
    finger("DOWN", 600, 710)
    finger("UP", 600, 710)
    assert desk.open == "bar", "like the mouse at the lower edge"
    captions = [button.caption for button in desk.buttons]
    finger("DOWN", desk._bar_places()[captions.index("Sequence")][0], 640)
    finger("UP", desk._bar_places()[captions.index("Sequence")][0], 640)
    assert stage.studio.show_order == "loop"
    player.send(pygame.MOUSEBUTTONDOWN, pos=(300, 100), button=1, touch=True)
    stage.run(0.05)
    assert desk.open == "bar", "with a desktop the same finger comes again as a mouse, and that counts only once"


def test_a_finger_goes_through_the_library(stage, player):
    desk, studio = player.desk, stage.studio
    desk.do("list")
    assert stage.run(5, until=lambda: desk.entries)
    desk.count = 40
    player.swipe(900, 400, -200, 5)
    assert desk.page == 1 and desk.open == "list"
    desk.count = 40
    player.swipe(400, 300, 0, 200)
    assert desk.page == 0 and studio.show_wish is None, "nothing was pressed on the way"
    player.tap(200, 56)
    assert desk.open == "keys", "the line at the top is the search"
    player.tap(600, 100)
    assert desk.open == "list", "beside the keys is the way back"
    before = desk.pool
    player.tap(1100, 56)
    assert desk.pool != before
    desk.pool = "all"
    desk._turn_to(0)
    assert stage.run(5, until=lambda: desk._coming is None and desk._wanted is None and desk.entries)
    spot, wanted = next((spot, entry["id"]) for spot, entry in enumerate(desk.entries) if entry["id"] != stage.show.lights.picture.id)
    player.tap(*desk._card_at(spot))
    assert not desk.open and stage.run(10, until=lambda: stage.show.lights.picture.id == wanted)


def test_a_finger_leads_back_from_every_page(stage, player):
    desk = player.desk
    for what, place in ("sound", (640, 700)), ("help", (300, 300)), ("bar", (640, 200)), ("number", (100, 100)), ("list", (20, 400)), ("effects", (900, 300)):
        desk.do(what)
        stage.run(0.05)
        assert desk.open, what
        player.tap(*place)
        assert not desk.open, what
    desk.do("map")
    desk.map.add()
    stage.run(0.05)
    assert desk.open == "shapes"
    player.tap(640, 50)
    assert desk.open == "map", "beside the shapes is the way back"
    done = [button.caption for button in desk.map.buttons].index("Editor")
    player.tap(desk.map._at(done), desk.map.top + ROW)
    assert not desk.open


def test_a_finger_opens_the_bar_while_the_show_is_live(stage, player):
    desk = player.desk
    stage.studio.apply({"live": True})
    player.finger(1, 600, 300)
    stage.run(1.5)
    player.finger(1)
    assert not desk.open, "somebody plays with the picture"
    player.finger(1, 600, 700)
    stage.run(0.5)
    assert not desk.open
    stage.run(0.8)
    player.finger(1)
    stage.run(0.05)
    assert desk.open == "bar"
    captions = [button.caption for button in desk.buttons]
    desk.focus = captions.index("Live")
    assert "Hold a finger" in desk.buttons[desk.focus].about()
    player.tap(desk._bar_places()[captions.index("Live")][0], 640)
    assert not stage.studio.live


def test_a_fast_finger_takes_the_corner_where_it_came_down(stage, player):
    plans, desk = stage.studio.plans, player.desk
    plans.change(Mapping(zones=(Zone("z1", "Door", points=shapes.rectangle(0.3, 0.2, 0.6, 0.6), layers=("l1",)),)))
    desk.do("map")
    stage.run(0.05)
    player.finger(1, 0.3 * W, 0.2 * H)
    player.finger(1, 0.3 * W - 60, 0.2 * H - 40)
    stage.run(0.05)
    player.finger(1)
    x, y = plans.mapping.zones[0].points[0]
    assert math.dist((x * W, y * H), (0.3 * W, 0.2 * H)) == pytest.approx(math.dist((60, 40), (0, 0)) - 8, abs=0.01), "the first points of its way are left out, so that nothing jumps"
    assert plans.mapping.zones[0].points[2] == (0.6, 0.6)


def test_the_pointer_is_only_there_with_a_mouse(stage, player, monkeypatch):
    inputs = player.desk.inputs
    monkeypatch.setattr("motion_studio.lightshow.inputs.has_mouse", lambda: False)
    inputs._checked = -1e9
    player.point(300, 300, click=1)
    assert inputs.pointer is None and not inputs.arrow, "the touchpad of a controller is no mouse"
    monkeypatch.setattr("motion_studio.lightshow.inputs.has_mouse", lambda: True)
    inputs._checked = -1e9
    player.point(300, 300)
    assert inputs.arrow


def test_the_mouse_draws_and_points(stage, player):
    lights, studio, desk = stage.show.lights, stage.studio, player.desk
    player.point(600, 300, rel=(20, 0), held=1)
    assert not desk.open and not lights.steer._strokes, "the visual has already taken it"
    player.point(600, 300, click=1)
    assert len(lights.steer._splashes) == 1
    assert stage.run(5, until=lambda: not lights.steer._splashes), "the ring runs out"
    player.point(600, 710)
    assert desk.open == "bar"
    captions = [button.caption for button in desk.buttons]
    player.point(round(desk._bar_places()[captions.index("Sequence")][0]), 640, click=1)
    assert studio.show_order == "loop" and desk.open == "bar"
    player.send(pygame.MOUSEWHEEL, y=1)
    stage.run(0.05)
    assert studio.show_order == "shuffle"
    player.point(round(desk._bar_places()[captions.index("Library")][0]), 640, click=1)
    assert desk.open == "list" and stage.run(5, until=lambda: desk.entries)
    player.point(*desk._card_at(1), click=1)
    assert not desk.open and stage.run(5, until=lambda: lights.picture.id == desk.entries[1]["id"])
    player.point(300, 300, click=3)
    assert desk.open == "bar"
    player.point(300, 300, click=1)
    assert not desk.open and len(lights.steer._splashes) == 0


@pytest.fixture()
def shown(stage, monkeypatch):
    """All words that have been drawn."""
    words, text = [], stage.gfx.text
    monkeypatch.setattr(stage.gfx, "text", lambda what, *place, **more: (words.append(what), text(what, *place, **more)))
    return words


def test_the_button_in_the_middle_tells_what_the_others_do(stage, player, shown, monkeypatch):
    desk = player.desk
    stage.studio.set_toast("Added to the favorites")
    player.press("GUIDE")
    assert desk.open == "help" and {"LB", "Splash of light", "Xbox button: help"} <= set(shown) and not stage.studio.toast[0]
    player.press("GUIDE")
    assert not desk.open
    player.press("GUIDE", seconds=1.0)
    assert not desk.open, "Pi Home listens to a long press"
    player.press("GUIDE", "RIGHTSHOULDER")
    assert desk.open == "help" and "Backspace or left" in shown, "the keyboard is one page further"
    player.press("A")
    assert not desk.open
    monkeypatch.setattr(Pad, "plugged", [("DualSense Wireless Controller", 9)])
    player.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    shown.clear()
    stage.studio.home = True
    player.press("GUIDE")
    assert {"Triangle", "L1", "PS button: help.  Hold it: back to Pi Home"} <= set(shown)


def test_a_controller_that_comes_or_goes_does_not_disturb_the_show(stage, player, monkeypatch):
    studio, desk = stage.studio, player.desk
    studio.show_qr_overlay = False
    monkeypatch.setattr(Pad, "plugged", [("Xbox Wireless Controller", 9)])
    studio.set_toast("")
    player.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    stage.run(0.05)
    assert studio.toast[0].startswith("Controller connected") and studio.toast[2] <= time.monotonic(), "a phone can read it, the projection stays as it is"
    desk.do("bar")
    player.send(pygame.CONTROLLERDEVICEREMOVED, instance_id=9)
    stage.run(0.05)
    assert studio.toast[0] == "Controller disconnected" and studio.toast[2] > time.monotonic() + 3, "somebody is at the bar and wants to know"


def test_the_card_for_phones_is_turned_and_put_away(stage, player, monkeypatch):
    studio, number = stage.studio, stage.show.lights.picture.id
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: {"ssid": "Studio", "portal_url": "http://192.168.4.1", "ap_enabled": True})
    stage.show.connect.ways = [Way("One", "1", "", ""), Way("Two", "2", "", "")]
    stage.show.connect.codes = [None, None]
    studio.show_qr_overlay = True
    player.press("DPAD_RIGHT")
    assert studio.show_qr_overlay and not player.desk.open and not studio.card_wish, "it has been turned, and nothing else has happened"
    player.point(640, ConnectCard.NEXT, click=1)
    assert studio.show_qr_overlay
    player.press("B")
    assert not studio.show_qr_overlay and stage.show.lights.picture.id == number and not player.desk.open
    studio.show_qr_overlay = True
    player.point(60, 60, click=1)
    assert not studio.show_qr_overlay, "beside it"


def test_the_help_belongs_to_what_is_open_and_leads_back_there(stage, player, shown):
    desk = player.desk
    for screen, title in ((lambda: desk.do("bar"), "In the bar"), (lambda: desk.do("list"), "In the library"), (lambda: desk.do("sound"), "At the sound mixer"),
                          (desk.ask_number, "While you type"), (lambda: desk.do("map"), "Mapping: zones"), (desk.map.add, "On the wall of shapes")):
        screen()
        opened = desk.open
        shown.clear()
        player.press("GUIDE")
        assert title in shown and desk.open == "help"
        player.press("B")
        assert desk.open == opened, title
    desk.open, desk.map.page = "map", MOVEMENT
    desk.pick = marker = lambda _entry: None
    desk.open = "list"
    player.press("GUIDE", "GUIDE")
    assert desk.open == "list" and desk.pick is marker, "the visual is still for the zone"


def test_the_keyboard_gets_a_table(stage, player, shown):
    player.type("h")
    assert player.desk.open == "help" and "Hold Enter" in shown and "What the buttons do" not in shown
    player.type("h")
    assert not player.desk.open
    player.type("m", "F1")
    assert player.desk.open == "help"
    player.type("ESCAPE")
    assert player.desk.open == "map"


def test_everything_in_the_bar_explains_itself(stage, player, shown):
    desk = player.desk
    desk.do("bar")
    for number, button in enumerate(desk.buttons):
        desk.focus = number
        about = button.about() if callable(button.about) else button.about
        stage.run(0.04)
        assert len(about) > 30 and about in shown, button.caption
    desk.do("map")
    for page in range(5):
        for button in desk.map.pages[page][1]:
            assert (button.about() if callable(button.about) else button.about), button.caption


# -- back to the defaults ----------------------------------------------------------------------------
def test_one_setting_goes_back_to_its_default(stage, player):
    desk, studio = player.desk, stage.studio
    studio.apply({"show_sensitivity": 250, "show_order": "loop"})
    desk.do("bar")
    desk.focus = [button.caption for button in desk.buttons].index("Sensitivity")
    player.press("RIGHTSTICK")
    assert studio.show_sensitivity == 100 and "Sensitivity: 100 %" in studio.toast[0] and studio.show_order == "loop"
    desk.focus -= 3
    player.type("HOME")
    assert studio.show_order == "one" and "Hold" in studio.toast[0]
    desk.focus = [button.caption for button in desk.buttons].index("Library")
    player.press("RIGHTSTICK")
    assert "no default" in studio.toast[0] and desk.open == "bar"
    desk.do("sound")
    studio.choose_input("line", "Line in")
    player.press("RIGHTSTICK")
    assert not studio.input and studio.toast[0] == "The show follows the best input"


def test_all_settings_go_back_if_somebody_asks_twice(stage, player):
    desk, studio = player.desk, stage.studio
    studio.apply({"show_sensitivity": 250, "show_order": "loop", "blackout": True})
    desk.do("bar")
    desk.focus = [button.caption for button in desk.buttons].index("Settings")
    player.press("A")
    assert desk.buttons[desk.focus].value() == "Sure?" and studio.show_sensitivity == 250
    player.press("A")
    assert (studio.show_sensitivity, studio.show_order, studio.blackout) == (100, "one", False) and desk.buttons[desk.focus].value() == "Reset"


def test_parts_of_the_mapping_go_back_to_their_defaults(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    editor = desk.map

    def back(page, caption):
        editor.page = page
        editor.focus = [button.caption for button in editor.buttons].index(caption)
        player.press("RIGHTSTICK")
        return plans.mapping.zones[0], plans.mapping.layers[0]

    plain = plans.mapping
    editor._set_zone(turn=2, soft=0.5, fit="stretch", opacity=0.3, outside=True)
    assert back(ZONES, "Soft edge")[0].soft == 0 and plans.mapping.zones[0].turn == 2
    assert back(ZONES, "Zone")[0] == plain.zones[0]
    editor._set_zone(points=((0.2, 0.3), (0.7, 0.2), (0.8, 0.7), (0.3, 0.8)))
    (left, top), (right, above), *_ = back(ZONES, "Corner")[0].points
    assert top == above and right - left == pytest.approx(0.503, abs=0.01)
    editor._set_layer(opacity=0.2, blend="add")
    assert back(LAYERS, "Mix")[1].blend == "normal" and plans.mapping.layers[0].opacity == 0.2
    assert back(LAYERS, "Layer")[1] == plain.layers[0]
    editor._other_path(1)
    editor._set_zone(lap=30.0, facing="spin")
    assert back(MOVEMENT, "Once around")[0].lap == 8 and plans.mapping.zones[0].facing == "spin"
    assert not back(MOVEMENT, "Path")[0].path
    editor._form({"shape": "text", "text": "R"})
    editor._set_zone(fit="window")
    assert back(ZONES, "Picture")[0].fit == "cover", "a letter is full of its picture"
    editor._form({"shape": "polygon"})
    before = plans.mapping
    back(ZONES, "Corner")
    assert plans.mapping == before and "no default" in stage.studio.toast[0]


def test_the_mapping_starts_over(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m", "n")
    plans.save_as("Barn")
    before = plans.mapping
    desk.map.page, desk.map.focus = MAPPING, [button.caption for button in desk.map.pages[MAPPING][1]].index("Everything")
    player.press("A")
    assert plans.mapping == before
    player.press("A")
    assert plans.mapping == Mapping() and "Barn" in plans.saved and not plans.name
    player.type("z")
    assert plans.mapping == before


def test_the_audience_never_sees_a_menu_by_accident(stage, player):
    studio, desk = stage.studio, player.desk
    studio.apply({"live": True})
    player.press("START", "DPAD_UP")
    player.type("l", "h", "i", "RETURN")
    player.point(600, 710)
    assert not desk.open and not studio.show_qr_overlay
    player.send(pygame.MOUSEBUTTONDOWN, pos=(600, 710), button=3)
    stage.run(0.1)
    player.send(pygame.MOUSEBUTTONUP, pos=(600, 710), button=3)
    stage.run(1.3)
    assert not desk.open, "a short click is not a long one"
    player.press("START", seconds=1.1)
    assert desk.open == "bar"
    desk.focus = next(number for number, button in enumerate(desk.buttons) if button.caption == "Live")
    player.press("A")
    assert not studio.live and not desk.open


def test_blackout_works_from_everywhere(stage, player):
    for menu in ("", "bar", "list", "help", "map"):
        player.desk.open = menu
        player.press("BACK")
        assert stage.studio.blackout and player.desk.open == menu
        player.press("BACK")
        assert not stage.studio.blackout
    player.desk.open = ""
    player.type("PERIOD")
    assert stage.studio.blackout


# -- the mapping at the projection -------------------------------------------------------------------
def corners(stage, number=0):
    return np.array(stage.studio.plans.mapping.zones[number].points)


def test_a_controller_moves_zones_and_corners(stage, player):
    plans, desk = stage.studio.plans, player.desk
    player.type("m")
    assert desk.open == "map" and plans.on
    pad, before = desk.inputs.pads[7], corners(stage)
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    stage.run(0.5)
    pad.axes.clear()
    moved = corners(stage) - before
    assert 0.1 < moved[0, 0] < 0.15 and np.ptp(moved, 0).max() < 1e-6 and abs(moved[0, 1]) < 1e-6 and not stage.show.lights.steer._now[0]
    player.press("X")
    assert desk.map.corner == 0
    pad.axes[pygame.CONTROLLER_AXIS_LEFTY] = 32767
    time.sleep(0.9)     # a rest ends what one undo takes back
    stage.run(0.3)
    pad.axes.clear()
    assert corners(stage)[0, 1] > 0.1 and (corners(stage)[1:, 1] == before[1:, 1]).all()
    player.type("z")
    assert corners(stage)[0, 1] == 0 and corners(stage)[0, 0] > 0.1
    player.type("z")
    np.testing.assert_allclose(corners(stage), before)
    desk.map.corner = None
    pad.axes[pygame.CONTROLLER_AXIS_RIGHTY] = 32767
    stage.run(0.5)
    pad.axes.clear()
    size = np.ptp(corners(stage), 0)
    assert 0.5 < size[0] < 0.8 and size[0] == pytest.approx(size[1])
    pad.axes[pygame.CONTROLLER_AXIS_RIGHTX] = 32767
    stage.run(0.5)
    pad.axes.clear()
    assert corners(stage)[0, 0] != pytest.approx(corners(stage)[3, 0], abs=0.02)
    player.press("B")
    assert not desk.open


def test_keys_begin_slowly_and_no_shape_breaks(stage, player):
    player.type("m", "c")
    player.type("d")
    assert 0 < corners(stage)[0, 0] < 0.004, "a short press is a small step"
    player.send(pygame.KEYDOWN, key=pygame.K_d, unicode="d")
    stage.run(9)
    player.send(pygame.KEYUP, key=pygame.K_d)
    assert 0.5 < corners(stage)[0, 0] < 1 and shapes.convex(corners(stage)), "it stops before the outline folds over"


def keep_everything(stage):
    """Somebody has changed the zone that is there at first, so it stays when another one comes."""
    stage.studio.plans.change(stage.studio.plans.mapping.with_zone("z1", name="Wall"))


def test_the_first_shape_takes_the_place_of_the_whole_picture(stage, player):
    desk, studio = player.desk, stage.studio
    plans, whole = studio.plans, studio.plans.mapping
    player.type("m", "n")
    assert [(zone.id, zone.shape) for zone in plans.mapping.zones] == [("z1", "rectangle")] and plans.mapping.zones[0].points != shapes.UNIT
    assert "only falls on your shapes" in studio.toast[0]
    player.type("n")
    assert len(plans.mapping.zones) == 2
    player.type("z", "z")
    assert plans.mapping == whole, "undo brings the whole picture back"
    desk.map.add()
    desk.shapes.done({"shape": "text", "text": "A"})
    desk.open = "map"
    assert [zone.text for zone in plans.mapping.zones] == ["A"] and desk.map.zone.text == "A"
    plans.change(whole.with_zone("z1", soft=0.2))
    player.type("n")
    assert len(plans.mapping.zones) == 2, "somebody has made something of it"


def test_the_mouse_takes_hold_of_corners(stage, player):
    desk, plans = player.desk, stage.studio.plans
    keep_everything(stage)
    player.type("m", "n")
    assert len(plans.mapping.zones) == 2 and desk.map.number == "z2"
    x, y = (corners(stage, 1)[0] * (1280, 720)).tolist()
    player.point(round(x) + 6, round(y) + 4, click=1)
    assert desk.map.corner == 0
    player.point(round(x) - 34, round(y) + 34, rel=(-40, 30), held=1)
    np.testing.assert_allclose(corners(stage, 1)[0] * (1280, 720), (x - 40, y + 30), atol=0.01)
    player.point(640, 320, click=1)
    player.point(660, 320, rel=(20, 0), held=1)
    assert desk.map.corner is None and corners(stage, 1)[2, 0] * 1280 == pytest.approx(0.65 * 1280 + 20)
    player.point(20, 20, click=1)
    assert desk.map.zone.id == "z1"
    player.point(360, 720 - STRIP + 24, click=1)
    assert desk.map.page == LAYERS
    player.point(20, 20, click=3)
    assert not desk.open


def test_every_button_of_the_editor_works(stage, player, monkeypatch):
    desk, studio = player.desk, stage.studio
    monkeypatch.setattr(finder, "cameras", list)
    player.type("m")
    for page in ZONES, MOVEMENT, LAYERS, MAPPING, MOVEMENT:
        for button in desk.map.pages[page][1]:
            for what in "ok", "up", "down":
                desk.map.page = page
                if button not in desk.map.buttons:
                    continue
                desk.map.focus = desk.map.buttons.index(button)
                desk.map.press(what)
                stage.run(0.04)
                assert Mapping.read(asdict(studio.plans.mapping)) == studio.plans.mapping, button.caption
                desk.open = "map"
            assert isinstance(button.value(), str)
    desk.map.page = ZONES
    for _ in range(2):
        for _zone in studio.plans.mapping.zones:
            desk.map.press("delete")
            desk.map.press("delete")
    assert not studio.plans.mapping.zones
    for page in ZONES, MOVEMENT:
        desk.map.page = page
        assert {button.caption for button in desk.map.buttons} <= {"Zone", "Path", "New shape", "Step back", "Editor"}, "without a zone, the others do nothing"
        for number, button in enumerate(desk.map.buttons):
            desk.map.focus = number
            desk.map.press("up")
            if button.caption not in ("New shape", "Editor", "Step back"):
                desk.map.press("ok")
            assert desk.open == "map"
    stage.run(0.1)


def test_a_visual_for_a_layer_comes_from_the_library(stage, player):
    desk, studio = player.desk, stage.studio
    player.type("m")
    desk.map.page = LAYERS
    desk.map._choose_visual()
    assert desk.open == "list" and stage.run(5, until=lambda: desk.entries)
    entry = desk.entries[2]
    desk.spot = 2
    player.press("A")
    content = studio.plans.mapping.layers[0].content
    assert desk.open == "map" and (content.kind, content.key) == ("visual", entry["key"]) and studio.show_wish is None
    desk.map._choose_visual()
    player.press("B")
    assert desk.open == "map" and not desk.pick


def test_the_audience_never_sees_the_editor(stage, player):
    desk, studio = player.desk, stage.studio
    player.type("m")
    studio.apply({"live": True})
    stage.run(0.1)
    assert not desk.open
    player.type("m")
    desk.do("map")
    assert not desk.open
    studio.apply({"outlines": True})
    studio.pointing = ("z1", 0, time.monotonic() + 5)
    drawn = []
    desk.map.mark = lambda *what: drawn.append(what)
    stage.run(0.1)
    assert not drawn
    studio.apply({"live": False})
    stage.run(0.1)
    assert drawn[0][:2] == ("z1", 0)
    studio.reset("outlines")
    drawn.clear()
    stage.run(0.1)
    assert not drawn, "outlines only appear on the wall if somebody wants them there"


@pytest.fixture()
def drawn(stage, monkeypatch):
    """The outlines that had to be worked out, and the zones and strips that were painted."""
    seen, lines, strip = [], mapdesk.outlines, mapdesk.MapDesk._draw_strip
    monkeypatch.setattr(mapdesk, "outlines", lambda zone: (seen.append(zone.text or zone.figure or zone.shape), lines(zone))[1])
    monkeypatch.setattr(mapdesk.MapDesk, "_draw_strip", lambda *facts: (seen.append("strip"), strip(*facts)))
    mapdesk.strokes.cache_clear()
    return seen


def test_only_the_outline_that_changes_is_worked_out_again(stage, player, drawn):
    plans, editor = stage.studio.plans, player.desk.map
    plans.change(Mapping(zones=tuple(Zone(f"z{number}", letter, "text", shapes.rectangle(0.1 * number, 0.2, 0.1 * number + 0.08, 0.4), layers=("l1",), text=letter) for number, letter in enumerate("ABCDEF", 1))))
    plans.switch(True)
    player.desk.do("map")
    stage.run(0.3)
    assert sorted(word for word in drawn if word != "strip") == list("ABCDEF") and drawn.count("strip") <= 2, "not again for each step of the way in"
    drawn.clear()
    for step in range(1, 10):
        plans.change(plans.mapping.with_zone("z1", points=tuple((x + 0.004 * step, y + 0.01) for x, y in plans.mapping.zone("z1").points)))
        stage.run(1 / 60)
    assert set(drawn) <= {"strip"}, "one that only moves keeps its lines, and the strip tells the load once a second"
    drawn.clear()
    (x, y), *others = plans.mapping.zone("z1").points
    plans.change(plans.mapping.with_zone("z1", points=((x - 0.02, y), *others)))
    stage.run(1 / 60)
    assert editor.zone.id == "z1" and [word for word in drawn if word != "strip"] == ["A"], "a corner alone changes the lines of its own zone"


def test_the_strip_gets_out_of_the_way(stage, player):
    editor = player.desk.map
    keep_everything(stage)
    player.type("m", "n")
    assert editor.top == 720 - STRIP
    stage.studio.plans.change(stage.studio.plans.mapping.with_zone("z2", points=((0.3, 0.85), (0.6, 0.85), (0.6, 0.98), (0.3, 0.98))))
    stage.run(0.05)
    assert editor.top == 0 and editor.under(editor._at(3), ROW) == 3


def test_shapes_that_were_found_become_zones(stage, player, monkeypatch):
    desk, studio = player.desk, stage.studio
    looking = studio.finder
    monkeypatch.setattr(finder, "cameras", lambda: [{"id": "0", "name": "Test"}])
    monkeypatch.setattr(finder, "works", lambda: True)

    def start(_camera):
        looking.state, looking._screen = "camera", np.zeros((180, 320), np.uint8)
        return True

    monkeypatch.setattr(looking, "start", start)
    player.type("m")
    desk.map._find()
    stage.run(0.1)
    assert not stage.gfx.ren.screenshot().any(), "nothing but the pattern"
    looking.state, looking._screen, looking.revision = "", None, 1
    looking.proposals = [{"shape": "rectangle", "points": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.5], [0.1, 0.5]]}, {"shape": "ellipse", "points": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.4], [0.5, 0.4]]}]
    stage.run(0.1)
    assert desk.open == "map" and desk.map.page == FOUND and desk.map.taken == {0, 1}
    player.point(770, 180, click=1)
    assert desk.map.taken == {0}
    desk.map._take()
    zones = studio.plans.mapping.zones
    assert [(zone.id, zone.name, zone.layers) for zone in zones] == [("z1", "Rectangle 1", ("l1",))] and desk.map.page == ZONES


def test_nobody_gets_stuck_with_shapes_that_were_found(stage, player):
    desk, plans = player.desk, stage.studio.plans
    keep_everything(stage)
    player.type("m")
    desk.map.offers, desk.map.taken, desk.map.page = [Zone("offer", points=shapes.rectangle(0.1, 0.1, 0.4, 0.5)), Zone("offer", points=shapes.rectangle(0.6, 0.1, 0.8, 0.5))], {0, 1}, FOUND
    pages = []
    for _ in range(6):
        player.press("RIGHTSHOULDER")
        pages.append(desk.map.page)
    assert pages == [ZONES, MOVEMENT, LAYERS, MAPPING, FOUND, ZONES]
    player.type("n", "TAB", "TAB", "TAB", "TAB")
    assert desk.map.page == FOUND and len(plans.mapping.zones) == 2
    player.point(90, desk.map.top + 24, click=1)
    assert desk.map.page == ZONES
    player.point(14 + 4 * 130 + 60, desk.map.top + 24, click=1)
    assert desk.map.page == FOUND
    stage.gfx.ren.clear()
    desk.draw(1)
    desk.map._take()
    assert [zone.name for zone in plans.mapping.zones] == ["Wall", "Zone 2", "Rectangle 3", "Rectangle 4"] and not desk.map.offers and desk.map.count == FOUND


def test_any_button_ends_the_patterns(stage, player):
    pytest.importorskip("cv2")
    looking = stage.studio.finder
    assert looking.show_markers()
    stage.run(0.1)
    shown = stage.gfx.ren.screenshot()
    assert shown[360, 640].min() > 240 and shown[22:32, 40:90].max() < 20, "the border of the first marker"
    player.press("A")
    assert not looking.state and looking._screen is None


def fits(desk):
    """Whether the buttons of the bar lie side by side on the display."""
    edges = [(middle - wide / 2, middle + wide / 2) for middle, wide in desk._bar_places()]
    return 0 < edges[0][0] and edges[-1][1] < 1280 and all(abs(end - begin) < 0.01 for (_, end), (begin, _) in zip(edges, edges[1:], strict=False))


def test_the_bar_leads_to_the_home_screen_if_there_is_one(stage, player):
    assert player.desk.buttons[-1].caption == "Help"
    stage.studio.home = True
    desk = Desk(stage.studio, stage.gfx, stage.show.lights)
    desk._show("bar")
    assert desk.buttons[-1].caption == "Pi Home" and fits(desk)
    stage.gfx.ren.clear()
    desk.draw(1)
    last = len(desk.buttons) - 1
    assert desk._under(desk._bar_places()[last][0], 652) == last
    desk.focus = last
    desk._in_bar("ok")
    assert stage.studio.running and desk.buttons[last].value() == "Sure?"
    desk._in_bar("ok")
    assert not stage.studio.running
    desk._worker.shutdown()


def test_the_bar_and_the_keys_tap_and_move_the_beat(stage, player):
    studio = stage.studio
    assert "Tempo" not in [button.caption for button in player.desk.buttons], "there is no clock"
    player.type("t", "LEFTBRACKET")
    assert studio.sync_offset == 0
    studio.sync = Sync(studio, network=False)
    studio.clock = studio.sync.clock
    desk = Desk(studio, stage.gfx, stage.show.lights)
    try:
        button = desk.buttons[8]
        assert (button.caption, button.value()) == ("Tempo", "Tap")
        assert fits(desk)
        for beat in range(4):
            studio.clock.tick(100 + beat / 2)
            studio.clock.tap(100 + beat / 2)
        studio.clock.tick(101.6)
        assert (button.caption, button.value()) == ("Tempo", "120") and button.about().endswith("the best one, your taps.")
        desk._show("bar")
        for focus in (0, 8):
            desk.focus = focus
            stage.gfx.ren.clear()
            desk.draw(1)
        for key, offset in (("earlier", 10), ("earlier", 20), ("later", 10)):
            desk.do(key)
            assert studio.sync_offset == offset and f"+{offset} ms" in studio.toast[0]
        # Up and down go through the sources that are there, and to "whatever is best".
        studio.clock.report("link", 1.0, 128.0, now=101.6)
        seen = []
        for _ in range(5):
            button.change(1)
            seen.append(studio.sync_source)
        assert seen == ["link", "audio", "tap", "auto", "link"] and "beat" in studio.toast[0].lower()
        desk.do("tap")
        assert studio.clock._taps
    finally:
        desk._worker.shutdown()
        studio.sync.close()
        studio.sync = studio.clock = None


@pytest.mark.parametrize(("chosen", "gives", "says"), [
    ("auto", "", "the best one (no beat yet)"), ("auto", "audio", "the best one, the sound"), ("audio", "", "the sound (no beat yet)"), ("audio", "audio", "the sound"), ("tap", "", "your taps (no beat yet)"),
    ("link", "", "Ableton Link (no beat yet)"), ("link", "audio", "Ableton Link (no beat now, so the sound does)"), ("link", "link", "Ableton Link")])
def test_the_bar_says_who_shall_give_the_beat_before_who_does(stage, chosen, gives, says):
    """In a quiet room nobody gives any, and then up and down seemed to change nothing."""
    studio = stage.studio
    studio.sync = Sync(studio, network=False)
    studio.clock = studio.sync.clock
    desk = Desk(studio, stage.gfx, stage.show.lights)
    try:
        studio.apply({"sync_source": chosen})
        now = time.monotonic()
        if gives:
            studio.clock.report(gives, 1.0, 128.0, now=now)
        studio.sync.tick(now + 0.1)
        button = next(button for button in desk.buttons if button.caption == "Tempo")
        assert button.about() == f"Press in time to set the beat. Up and down: who gives it, now {says}."
    finally:
        desk._worker.shutdown()
        studio.sync.close()
        studio.sync = studio.clock = None


def test_the_bar_goes_through_the_audio_inputs(stage, player):
    ears, desk, sounds = stage.studio.ears, player.desk, stage.studio.sounds
    button = next(button for button in desk.buttons if button.caption == "Sound")
    desk._listen(1)
    assert sounds.auto and "Up and down" not in button.about(), "there is nothing to choose from"
    for one in (LINE, WEBCAM):
        sounds.place(one.id, one.name)
        ears.found = [*ears.found, one]
        desk._listen(1)
        assert sounds.auto == (one is LINE) and ("Up and down: another one." in button.about()) != (one is LINE), "one alone is no choice"
    assert sounds.chosen == [LINE.id] and stage.studio.toast[0] == f"The show follows: {LINE.name}"
    desk._listen(1)
    assert sounds.chosen == [WEBCAM.id]
    desk._listen(1)
    assert sounds.auto and stage.studio.toast[0] == "The show follows: Automatic"
    desk._listen(-1)
    assert sounds.chosen == [WEBCAM.id]
    ears.found = []
    sounds.reset()
    for one in LINE, WEBCAM:
        sounds.forget(one.id)


# -- triggers, history and numbers -----------------------------------------------------------------------
def pull(stage, player, side, seconds=0.05):
    """Pull a trigger and let it go."""
    pad, axis = player.desk.inputs.pads[7], getattr(pygame, f"CONTROLLER_AXIS_TRIGGER{side}")
    pad.axes[axis] = 32767
    stage.run(seconds)
    pad.axes[axis] = 0
    stage.run(0.05)


def lean(player, axis, *places, pad=7):
    """A stick or a trigger moves through these places before the next picture. Afterwards it is where it was."""
    for place in places:
        player.send(pygame.CONTROLLERAXISMOTION, instance_id=pad, axis=getattr(pygame, f"CONTROLLER_AXIS_{axis}"), value=place)


def test_a_press_that_is_over_before_the_next_picture_counts(stage, player):
    """A slow picture takes a tenth of a second, and so does a quick finger on a trigger."""
    inputs = player.desk.inputs
    lean(player, "TRIGGERLEFT", 9000, 30000, 12000, 0)
    lean(player, "TRIGGERRIGHT", 32767, 0, 32767, 0)
    lean(player, "LEFTX", 20000, 32767, 3000, 0, -32767, 0)
    lean(player, "LEFTY", 32767, 0)
    lean(player, "RIGHTX", 32767, 0)
    inputs.update(1 / 60)
    assert inputs.take()[0] == ["pad l2", "pad r2", "pad r2", "stick right", "stick left", "stick down"] and not inputs.holding
    lean(player, "TRIGGERLEFT", 3000, 0)
    lean(player, "LEFTX", 14000, 0)
    lean(player, "TRIGGERLEFT", 32767, 0, pad=99)
    inputs.update(1 / 60)
    assert not inputs.take()[0], "too little, and one that is not there"
    # What the event and the look at the controller both tell is one press.
    inputs.pads[7].axes[pygame.CONTROLLER_AXIS_TRIGGERLEFT] = 32767
    lean(player, "TRIGGERLEFT", 20000, 32767)
    for _ in range(3):
        inputs.update(1 / 60)
    assert inputs.take()[0] == ["pad l2"] and inputs.holding
    # Another controller does not let go of it.
    inputs.pads[8] = Pad(0)
    lean(player, "TRIGGERLEFT", 20000, 0, pad=8)
    inputs.update(1 / 60)
    assert not inputs.take()[0] and inputs.holding
    del inputs.pads[8]
    inputs.pads[7].axes.clear()


def test_the_triggers_go_forward_and_back_through_the_history(stage, player):
    lights, studio = stage.show.lights, stage.studio
    studio.apply({"show_order": "shuffle"})
    seen = [lights.picture.id]
    for _ in range(4):
        pull(stage, player, "RIGHT")
        assert stage.run(5, until=lambda: lights.picture.id != seen[-1])
        seen.append(lights.picture.id)
    assert len(set(seen)) == 5, "each comes once before any comes twice"
    pull(stage, player, "LEFT")
    assert stage.run(5, until=lambda: lights.picture.id == seen[3])
    pull(stage, player, "LEFT")
    pull(stage, player, "LEFT")     # without waiting for the first
    assert stage.run(5, until=lambda: lights.picture.id == seen[1])
    pull(stage, player, "LEFT")
    assert stage.run(5, until=lambda: lights.picture.id == seen[0])
    pull(stage, player, "LEFT")
    stage.run(1)
    assert lights.picture.id == seen[0], "there is nothing before the first"


def test_a_trigger_that_is_held_changes_only_once(stage, player):
    lights, wishes = stage.show.lights, []
    do = player.desk.do
    player.desk.do = lambda what: (wishes.append(what), do(what))
    pull(stage, player, "RIGHT", seconds=2)
    assert wishes == ["next"] and lights.picture


def test_pressing_a_stick_makes_a_swirl(stage, player):
    steer = stage.show.lights.steer
    player.send(pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_LEFTSTICK)
    stage.run(0.3)
    assert steer.swirl < 0 and not player.desk.open
    player.send(pygame.CONTROLLERBUTTONUP, button=pygame.CONTROLLER_BUTTON_LEFTSTICK)
    player.send(pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_RIGHTSTICK)
    stage.run(0.3)
    assert steer.swirl > 0
    player.send(pygame.CONTROLLERBUTTONUP, button=pygame.CONTROLLER_BUTTON_RIGHTSTICK)
    stage.run(0.1)
    assert steer.swirl == 0


def test_a_controller_jumps_to_a_number(stage, player):
    lights, desk = stage.show.lights, player.desk
    player.press("START")
    assert desk.buttons[0].caption == "Visual" and desk.buttons[0].value() == f"#{lights.picture.id}"
    desk.focus = 0
    player.press("A")
    assert desk.open == "keys"
    wanted = next(number for number in lights.library.ids() if number != lights.picture.id and number < 10)
    row, at = next((row, keys.index(str(wanted))) for row, keys in enumerate(desk.keys.rows) if str(wanted) in keys)
    player.press(*["DPAD_DOWN"] * row, *["DPAD_RIGHT"] * at, "A")
    assert desk.keys.text == str(wanted) and stage.run(5, until=lambda: desk._peek and desk._peek[1])
    assert desk._peek[1]["id"] == wanted and isinstance(desk._peek[2], Texture), "it shows what will come"
    player.press("START")
    assert not desk.open and stage.run(5, until=lambda: lights.picture.id == wanted)


def test_digits_on_the_keyboard_open_the_numbers(stage, player):
    lights, desk = stage.show.lights, player.desk
    before = lights.picture.id
    player.type("9", "9", "9", "9", "x")
    assert desk.open == "keys" and desk.keys.text == "9999"
    assert stage.run(5, until=lambda: desk._peek and desk._peek[1] is None), "no visual has it"
    player.type("RETURN")
    assert not desk.open and stage.run(5, until=lambda: "9999" in stage.studio.toast[0]) and lights.picture.id == before
    player.type("4", "BACKSPACE", "RETURN")
    assert not desk.open, "an empty number only closes"
    stage.studio.apply({"live": True})
    player.type("5")
    assert not desk.open, "the audience never sees it"


def test_the_library_is_searched_with_a_controller(stage, player):
    library, desk = stage.show.lights.library, player.desk
    player.type("l")
    assert stage.run(5, until=lambda: desk.entries)
    pull(stage, player, "LEFT")
    assert desk.open == "keys" and desk.keys.back == "list"
    player.press("A", "DPAD_RIGHT", "A")
    assert desk.text == "12" and stage.run(5, until=lambda: desk._coming is None and desk._wanted is None)
    player.press("X")
    assert desk.text == "1" and stage.run(5, until=lambda: desk._coming is None and desk._wanted is None)
    assert desk.entries[0]["id"] == 1 == library.search("1")[0][0]["id"], "the visual with this number comes first"
    player.press("START")
    assert desk.open == "list" and desk.text == "1"
    player.press("A")
    assert not desk.open and stage.run(5, until=lambda: stage.show.lights.picture.id == 1)


def test_the_keys_go_round_and_take_clicks(stage, player):
    desk, got = player.desk, []
    desk.ask("A word", keypad.LETTERS, got.append, most=5)
    player.press("DPAD_UP")
    assert desk.keys.rows[desk.keys.row][desk.keys.at] == "shift"
    player.press("A", "DPAD_LEFT")
    assert desk.keys.small and desk.keys.rows[desk.keys.row][desk.keys.at] == "done"
    row = next(row for row, keys in enumerate(desk.keys.rows) if "G" in keys)
    x = desk.keys._keys(row)[desk.keys.rows[row].index("G")][1]
    player.point(round(x), round(desk.keys._y(row)), click=1)
    player.point(5, 5, click=1)
    assert desk.keys.text == "g" and desk.open == "keys", "a click beside the keys does nothing"
    player.type("SPACE", "h", "i", "j", "k")
    assert desk.keys.text == "g hij"
    player.type("RETURN")
    assert got == ["g hij"]


# -- the sound ---------------------------------------------------------------------------------------------
@pytest.fixture()
def sound(stage, player, monkeypatch):
    """The mixer, with a recorder, a webcam, a phone and two outputs that play invented music."""
    ears = stage.studio.ears
    monkeypatch.setattr(hearing, "record", hearing.record)
    monkeypatch.setattr(hearing, "player", hearing.player)
    band, done = Band(ears, (LINE, WEBCAM, PHONE, OWN)), []
    ears.bluetooth = SimpleNamespace(ready=True, visible=0, turned_down=frozenset(), paired=[("AA", "Living room phone", True)], again=lambda: None, close=lambda: None,
                                     show=lambda on: done.append(("show", on)) or True, forget=lambda address: done.append(("forget", address)) or True)
    monkeypatch.setattr(ears, "look", lambda *, again=False: done.append(("look", again)))
    monkeypatch.setattr(ears, "test", lambda device: done.append(("test", device)) or False)
    player.press("START")
    player.desk.focus = [button.caption for button in player.desk.buttons].index("Sound")
    player.press("A")
    assert player.desk.open == "sound" and done == [("look", False)]
    done.clear()
    yield SimpleNamespace(desk=player.desk.sound, ears=ears, done=done, player=player, stage=stage, band=band, own=stage.studio.sounds)
    ears.bluetooth, ears.source, ears.found, ears.speakers, ears.invent = None, None, [], [], True
    stage.studio.sounds.reset()


def go(sound, label, *buttons):
    """Go to a row with the arrows, and press something there."""
    for _ in range(40):
        if sound.desk.row.label == label:
            sound.player.press(*buttons or ("A",))
            return
        sound.player.press("DPAD_DOWN")
    raise AssertionError(f"no {label} among {[row.label for row in sound.desk.rows]}")


def spoken(sound, monkeypatch):
    """All words that the page shows now."""
    text = sound.stage.gfx.text

    def words():
        shown = set()
        monkeypatch.setattr(sound.stage.gfx, "text", lambda said, *place, **more: (shown.add(said), text(said, *place, **more)))
        sound.stage.gfx._kept.pop("sound", None)
        sound.stage.run(0.05)
        monkeypatch.setattr(sound.stage.gfx, "text", text)
        return shown
    return words


def switches(sound, key):
    """The switches in the row of an input or an output, as {name: whether it is on}."""
    return {name: on for name, on, _ in next(row for row in sound.desk.rows if row.key == key).switches}


def test_a_controller_mixes_several_inputs(sound):
    own, ears = sound.own, sound.ears
    assert sound.desk.row.label == LINE.name and ears.heard == (PHONE.id,), "a phone comes first while nobody has chosen"
    go(sound, WEBCAM.name, "X")
    sound.band.play(0.1)
    assert own.chosen == ["webcam"] == list(ears.heard) and not own.auto
    go(sound, WEBCAM.name, "X")
    assert own.auto, "once more takes that back"
    go(sound, LINE.name, "Y")
    assert own.plays(LINE.id) and switches(sound, LINE.id) == {"speaker": True, "solo": False} == switches(sound, PHONE.id)
    go(sound, LINE.name, "DPAD_LEFT", "DPAD_LEFT", "DPAD_RIGHT")
    assert own.channel(LINE.id)["level"] == -1
    sound.player.pull("TRIGGERLEFT")
    assert own.channel(LINE.id)["solo"]
    sound.player.press("RIGHTSTICK")
    assert own.channel(LINE.id)["level"] == 0 and "0 dB" in sound.stage.studio.toast[0]
    sound.player.pull("TRIGGERRIGHT")
    assert not own.plays(LINE.id) and switches(sound, LINE.id) == {"speaker": False} == switches(sound, PHONE.id) | {"speaker": False}, "Solo has gone with it"
    go(sound, WEBCAM.name, "Y")
    assert own.channel("webcam")["mute"] and switches(sound, "webcam") == {"on": False}
    go(sound, WEBCAM.name)
    assert not own.channel("webcam")["mute"] and not sound.desk.open, "there is no page about it while it is off, so a press switches it on"


def test_the_first_row_says_what_the_show_follows(sound):
    own, player, desk = sound.own, sound.player, sound.desk
    go(sound, "The show follows", "DPAD_RIGHT")
    assert own.chosen == [LINE.id] and desk.row.value == LINE.name
    player.press("DPAD_LEFT")
    assert own.auto and desk.row.value == "Automatic"
    player.press("A")
    assert desk.open == "follow" and [row.label for row in desk.rows] == ["Automatic", LINE.name, WEBCAM.name, PHONE.name, OWN.name]
    go(sound, PHONE.name)
    assert own.chosen == [PHONE.id] and [row.label for row in desk.rows if row.lit] == [PHONE.name]
    player.press("B", "RIGHTSTICK")
    assert own.auto and sound.stage.studio.toast[0] == "The show follows the best input"
    sound.ears.play(LINE.id, True)
    player.press("A")
    go(sound, "Everything in the mix")
    assert own.mix
    player.press("B")
    sound.ears.follow("")
    sound.ears.found, sound.ears.others = [WEBCAM], False
    sound.band.play(0.3)
    assert "follow" not in [row.key for row in desk.rows] and "leads" not in [row.key for row in desk.rows], "with one input there is nothing to choose"
    go(sound, WEBCAM.name, "X")
    assert own.auto
    sound.player.press("A")
    assert desk.open == "webcam" and [row.key for row in desk.rows] == ["on", "voice", "gate"]


def test_what_silences_everything_is_named_and_ends_in_one_press(sound, monkeypatch):
    own, player, words = sound.own, sound.player, spoken(sound, monkeypatch)
    sound.ears.play(LINE.id, True)
    sound.ears.set(WEBCAM.id, voice=True)
    own.listen(LINE.id, PHONE.id)           # as a control surface can, and older settings
    sound.band.play(0.2)
    assert not sound.desk.trouble
    go(sound, WEBCAM.name)
    player.press("B")
    player.pull("TRIGGERLEFT")
    assert {f"Solo is on: {WEBCAM.name}", "Press left stick: End Solo", "Silent: Solo is on elsewhere"} <= words() and "Now: " not in " ".join(words())
    player.press("B")
    player.desk.do("bar")
    button = player.desk.buttons[player.desk.focus]
    assert button.caption == "Sound" and button.value() == "Solo on" and button.about().startswith(f"Solo is on: {WEBCAM.name}, so nothing can be heard. ")
    player.press("A")
    player.press("LEFTSTICK")
    assert not own.channel("webcam")["solo"] and not sound.desk.trouble and f"Now: {LINE.name} + {PHONE.name}" in words()
    player.type("DOWN")

    def silent():
        for number in LINE.id, PHONE.id:
            own.set(number, level=-60)
    silent()
    assert {f"Level is off: {LINE.name} + {PHONE.name}", "E, or a click here: Set it to 0 dB", "Level is off"} <= words()
    player.type("e")
    assert own.channel(LINE.id)["level"] == 0 == own.channel(PHONE.id)["level"]
    silent()
    x, y = round(sound.desk.left + sound.desk.fader + 100), 50
    player.tap(x, y)
    assert own.channel(LINE.id)["level"] == 0 and player.desk.open == "sound", "a finger ends it at the note itself"
    player.tap(x, y)
    assert player.desk.open == "sound", "the title is no place to close the page"


def test_the_chosen_row_keeps_the_colors_of_what_is_on(sound, monkeypatch):
    gfx, plate, rect, seen = sound.stage.gfx, sound.stage.gfx.plate, sound.stage.gfx.rect, []
    monkeypatch.setattr(gfx, "plate", lambda x, y, w, h, color, *more: (seen.append((round(x), round(y), round(w), color)), plate(x, y, w, h, color, *more)))
    monkeypatch.setattr(gfx, "rect", lambda x, y, w, h, color, *more: (seen.append((round(x), round(y), "bar", color)), rect(x, y, w, h, color, *more)))

    def drawn(label):
        go(sound, label, "DPAD_DOWN", "DPAD_UP")
        seen.clear()
        gfx._kept.pop("sound", None)
        sound.band.play(0.05)
        sound.stage.run(0.02)
        return list(seen)
    sound.ears.play(LINE.id, True)
    row = next(y for one, y in sound.desk._seen() if one.key == LINE.id)
    here, there = ({one for one in drawn(label) if one[1] == row and one[2] == 86} for label in (LINE.name, WEBCAM.name))
    assert here == there and [color for *_, color in sorted(here)] == [AMBER, BLACK], "a switch looks the same, whether its row is chosen or not"

    def bars():
        return {color for x, y, kind, color in drawn(LINE.name) if kind == "bar" and y in (row + 8, row + 14)} - {BLACK}
    mic = next(y for one, y in sound.desk._seen() if one.key == WEBCAM.id)
    assert {(y, color) for x, y, kind, color in drawn(WEBCAM.name) if kind == "bar" and abs(y - mic) < 20 and x > 700} >= {(mic - 5, BLACK), (mic - 5, GREEN), (mic + 1, GREEN)}, "without a fader, the meter is in the middle of its row"
    assert bars() in ({GREEN}, {AMBER}, {GREEN, AMBER})
    sound.own.set(PHONE.id, solo=True)
    assert bars() == {SOFT}, "nobody can hear it, so its meter is gray"
    assert (640, row, 1164, AMBER) in seen, "a line around it tells which one is chosen"


def test_what_does_nothing_is_not_in_a_row(sound):
    """The same as on the page, because one place decides that for both."""
    own, ears, desk = sound.own, sound.ears, sound.desk

    def row(key):
        one = next(one for one in desk.rows if one.key == key)
        return bool(one.to), one.meter, list(switches(sound, key)), one.about
    assert row(LINE.id) == (False, True, ["speaker"], "Switch on Speakers to hear it there. Press for details.") and row("webcam") == (False, True, ["on"], "It listens to the room for the show. Press for details.")
    assert row(PHONE.id)[:3] == (True, True, ["speaker"]) and row(OWN.id)[:3] == (False, True, [])
    assert row("hdmi")[:3] == (True, True, ["on"]) and row("jack") == (False, False, ["on"], "Switch it on to hear something there. Press to test it.")
    assert not {"master", "usual"} & {one.key for one in desk.rows}
    ears.play(PHONE.id, False)
    assert row(PHONE.id) == (False, True, ["speaker"], "Press to hear it at the speakers.") and row("hdmi") == (False, False, ["on"], "Nothing is played now. Press to test it.")
    go(sound, PHONE.name)
    assert own.plays(PHONE.id) and not desk.open
    own.switch("hdmi", False, ears.speakers)
    assert row(PHONE.id) == (False, True, ["speaker"], "All outputs are off, so nobody hears it.") and "usual" in {one.key for one in desk.rows}
    for number in LINE.id, WEBCAM.id, PHONE.id:
        desk._enter(number)
        assert [one.key for one in desk.rows][0] in ("speaker", "on") and "level" not in [one.key for one in desk.rows]
    desk._enter("jack")
    assert [one.key for one in desk.rows] == ["on", "test"]


def test_outputs_that_are_all_off_are_no_silent_fault(sound, monkeypatch):
    words = spoken(sound, monkeypatch)
    go(sound, "TV or monitor", "Y")
    sound.band.play(0.3)
    assert "All outputs are off" in words() and sound.ears.loud()["master"] == (0.0, 0.0, 0)
    sound.player.press("LEFTSTICK")
    assert sound.own.out is None and "All outputs are off" not in words() and "Where it comes out, as set in Pi Home" in words()
    sound.own.set(PHONE.id, speaker=False)
    assert "Where it comes out, as set in Pi Home. Nothing is played. Switch on Speakers at an input to hear it." in words()


def test_the_way_back_to_the_usual_output(sound):
    assert "usual" not in [row.key for row in sound.desk.rows] and "Where it comes out, as set in Pi Home" in [row.label for row in sound.desk.rows]
    go(sound, "Audio jack", "X")
    assert "usual" not in [row.key for row in sound.desk.rows], "that key is about inputs"
    go(sound, "Audio jack", "Y")
    assert sound.own.outputs(sound.ears.speakers) == ["hdmi", "jack"]
    go(sound, "Back to TV or monitor")
    assert sound.own.out is None and "usual" not in [row.key for row in sound.desk.rows] and sound.desk.row.label == "TV or monitor"


def test_the_hints_follow_what_somebody_works_with(sound, monkeypatch):
    player, words = sound.player, spoken(sound, monkeypatch)

    def hints():
        return next(said for said in words() if ": close" in said or ": back" in said)
    go(sound, PHONE.name, "DPAD_LEFT")
    assert hints().split("     ") == ["X: the show follows this", "RT: speakers", "Right stick: level, press it: 0 dB", "LB, RB: sensitivity", "B: close"]
    assert sound.desk.useful() == {"a": "OK", "b": "Close", "x": "Follow this", "rt": "Speakers", "lb": "Calmer", "rb": "Wilder"}, "a phone says the same"
    sound.ears.play(LINE.id, True)
    assert "LT: solo" in hints().split("     ")
    go(sound, "Search again", "DPAD_LEFT")
    assert hints().split("     ") == ["LB, RB: sensitivity", "B: close"], "only what works in this row"
    assert sound.desk.useful() == {"a": "OK", "b": "Close", "lb": "Calmer", "rb": "Wilder"}
    player.type("DOWN")
    player.type("DOWN")
    assert hints().split("     ") == ["Home: default", "Page up, down: sensitivity", "Esc: close"], "the controller lies there, but somebody uses the keys"
    middle = {row.key: y for row, y in sound.desk._seen()}
    player.tap(200, middle[LINE.id])
    assert sound.desk.open == LINE.id and hints() == "Swipe up, down: more rows     Tap this line: back"
    assert player.desk.inputs.told("Espresso phone. Press for details.") == "Espresso phone. Tap for details.", "a name stays as it is"
    player.tap(200, 694)
    assert not sound.desk.open and hints() == "Swipe up, down: more rows     Tap this line: close"
    player.tap(200, middle[LINE.id] - 50)
    assert player.desk.open == "sound", "a heading does nothing"
    player.tap(200, 694)
    assert not player.desk.open


def test_the_help_names_the_two_bars_of_a_row_and_their_colors(sound, monkeypatch):
    shown, text = set(), sound.stage.gfx.text
    monkeypatch.setattr(sound.stage.gfx, "text", lambda said, *place, **more: (shown.add(said), text(said, *place, **more)))
    sound.player.type("DOWN")
    sound.player.press("GUIDE")
    assert {"What the buttons do", "Sound back, if silent", "Upper bar: the fader. Lower bar: how loud it is now.", "Gray: nobody can hear it.", "The show follows this", "Speakers, or on and off"} <= shown, "whoever presses a button of the controller sees the page about it"
    sound.player.press("RIGHTSHOULDER")
    assert any(said.startswith("Upper bar") and said.endswith("nobody can hear it.") for said in shown)
    sound.player.press("B")


def test_a_note_on_the_sound_page_covers_nothing(sound, monkeypatch):
    drawn, messages = [], sound.stage.show.messages
    monkeypatch.setattr(messages, "draw", lambda *_: drawn.append(1))
    words = spoken(sound, monkeypatch)
    sound.player.press("RIGHTSHOULDER")
    assert {"Sensitivity 125 %", f"Now: {PHONE.name}"} <= words() and not drawn, "the page has a place of its own for it"
    sound.stage.studio.apply({"live": True})
    sound.player.press("LEFTSHOULDER")
    assert "Sensitivity 100 %" in words(), "whoever has opened the page while live sees it as well"
    sound.stage.studio.apply({"live": False})
    sound.player.press("B")
    assert drawn


def test_faders_like_the_places_that_matter(sound):
    desk, own, studio = sound.desk, sound.own, sound.stage.studio
    sound.ears.play(LINE.id, True)
    rows = {row.key: row for row in desk.rows}
    assert rows["sensitivity"].share == rows["sensitivity"].mark == pytest.approx(0.5), "100 % is in the middle"
    rows["sensitivity"].to(0.75)
    assert studio.show_sensitivity == 200
    rows["sensitivity"].to(1)
    assert studio.show_sensitivity == 400
    rows["sensitivity"].default()
    rows[LINE.id].to(0.75 - 1.4 / 12 * 0.25)
    assert own.channel(LINE.id)["level"] == 0
    rows[LINE.id].to(0.75 - 2 / 12 * 0.25)
    assert own.channel(LINE.id)["level"] == -2
    go(sound, LINE.name)
    go(sound, "Low cut", "DPAD_RIGHT")
    assert own.channel(LINE.id)["low_cut"] == 40, "below that nobody hears a difference"
    sound.player.press("DPAD_RIGHT", "DPAD_LEFT", "DPAD_LEFT", "DPAD_LEFT")
    assert own.channel(LINE.id)["low_cut"] == 0
    own.set(LINE.id, low_cut=95)            # from a control surface
    sound.player.press("DPAD_RIGHT")
    assert own.channel(LINE.id)["low_cut"] == 100


def test_the_list_of_phones_and_the_inputs_say_the_same(sound):
    def said():
        return next(row.value for row in sound.desk.rows if row.key == "phones")
    assert said() == PHONE.name
    sound.ears.found = [LINE]
    assert said() == f"{PHONE.name} (no music)"
    go(sound, "Phones, with Bluetooth")
    assert next(row.value for row in sound.desk.rows if row.label == PHONE.name) == "Connected, but it sends no music"
    sound.player.press("B")
    sound.ears.bluetooth.paired = [("AA", PHONE.name, False)]
    assert said() == "None connected"
    sound.ears.bluetooth.paired = []
    assert said() == "None"


def test_everything_about_an_input_is_on_a_page_of_its_own(sound):
    own, player = sound.own, sound.player
    sound.ears.play(LINE.id, True)
    go(sound, LINE.name)
    assert sound.desk.open == LINE.id
    for label, name, value in ("Level", "level", 1), ("Gain", "gain", 1), ("Low cut", "low_cut", 40), ("Bass", "bass", 1), ("Middle", "middle", 1), ("Middle frequency", "middle_at", 1100), ("Sides", "side", "mixed"), ("Balance", "pan", 5), ("A voice", "voice", True), ("Gate", "gate", -78):
        go(sound, label, "DPAD_RIGHT")
        assert own.channel(LINE.id)[name] == value
    go(sound, "The show follows this")
    assert own.chosen == [LINE.id]
    player.press("RIGHTSHOULDER")
    assert sound.desk.open == WEBCAM.id, "the shoulders lead to the next one"
    player.press("LEFTSHOULDER")
    go(sound, "Back to defaults")
    assert own.channel(LINE.id) == own.first(LINE.id) | {"picture": True, "speaker": True, "level": 1}, "it does not get louder or softer by that"
    player.press("B")
    assert not sound.desk.open and player.desk.open == "sound"
    player.press("B")
    assert not player.desk.open


def test_a_device_that_is_gone_can_be_removed(sound):
    sound.ears.found = [LINE]
    sound.band.play(0.3)
    assert WEBCAM.name not in [row.label for row in sound.desk.rows]
    go(sound, "Not connected now")
    assert sound.desk.open == "away" and [row.label for row in sound.desk.rows] == [WEBCAM.name], "the phone is among the phones"
    go(sound, WEBCAM.name)
    assert WEBCAM.id in sound.own.places and sound.desk.row.value == "Press again to forget"
    go(sound, WEBCAM.name)
    assert WEBCAM.id not in sound.own.places and not sound.desk.open, "there is nothing left to show"


def test_a_controller_sets_the_outputs(sound, monkeypatch):
    own, studio, over = sound.own, sound.stage.studio, threading.Event()
    monkeypatch.setattr(sound.ears, "test", lambda device: over.wait(5) and sound.done.append(("test", device)))
    go(sound, "Audio jack", "Y")
    assert own.outputs(sound.ears.speakers) == ["hdmi", "jack"]
    go(sound, "Audio jack")
    go(sound, "Later", "DPAD_RIGHT", "DPAD_RIGHT")
    assert own.way("jack")["late"] == 10
    go(sound, "Play a test sound")
    assert studio.toast[0] == "Two notes play at Audio jack", "whoever hears nothing knows where to listen"
    over.set()
    assert sound.stage.run(3, until=lambda: "busy" in studio.toast[0]) and ("test", "jack") in sound.done
    sound.player.press("B")
    go(sound, "All outputs", "DPAD_LEFT")
    assert own.master == -1
    go(sound, "Audio jack")
    go(sound, "On")
    assert own.outputs(sound.ears.speakers) == ["hdmi"]
    sound.player.press("B")
    go(sound, "All outputs", "DPAD_RIGHT")
    assert own.master == 0 and own.out is None
    go(sound, "Show and sound together")
    go(sound, "One click a second")
    assert sound.ears.clicking
    go(sound, "One click a second")
    go(sound, "Show ahead of the sound", "DPAD_RIGHT")
    assert studio.sync_offset == 10 and not sound.ears.clicking
    studio.reset("sync_offset")
    for leave in "B", "START":
        go(sound, "One click a second")
        assert sound.ears.clicking and sound.desk.open == "together"
        sound.player.press(leave)
        assert not sound.ears.clicking, "they end with the page about them"
        if leave == "B":
            go(sound, "Show and sound together")


def test_the_shoulders_set_how_much_the_picture_reacts(sound):
    sound.player.press("RIGHTSHOULDER")
    assert sound.stage.studio.show_sensitivity == 125 and sound.player.desk.open == "sound"
    go(sound, "Sensitivity", "DPAD_LEFT")
    assert sound.stage.studio.show_sensitivity == 100


def test_somebody_can_search_for_inputs_again(sound):
    go(sound, "Search again")
    assert sound.done == [("look", True)]
    sound.ears.found = [*sound.ears.found, Input("new", "Audio interface", "line")]
    time.sleep(0.1)
    sound.desk._scan = time.monotonic() - 0.01
    sound.stage.run(0.1)
    assert sound.stage.studio.toast[0] == "Found: Audio interface"
    sound.desk._scan = 0
    go(sound, "Search again")
    sound.desk._scan = time.monotonic() - 0.01
    sound.stage.run(0.1)
    assert "nothing new" in sound.stage.studio.toast[0]


def test_a_computer_has_to_be_let_in(sound):
    sound.ears.found = [LINE, LAPTOP]
    go(sound, LAPTOP.name)
    assert LAPTOP.id in sound.stage.studio.computers
    sound.stage.studio.computers.pop(LAPTOP.id)


def test_phones_connect_and_are_forgotten(sound):
    go(sound, "Phones, with Bluetooth")
    go(sound, "Connect a phone")
    assert sound.stage.run(3, until=lambda: "Bluetooth settings" in sound.stage.studio.toast[0]) and sound.done == [("show", True)]
    sound.done.clear()
    go(sound, "Living room phone")
    assert not sound.done, "it has to be pressed twice"
    go(sound, "Living room phone")
    assert sound.stage.run(3, until=lambda: "forgotten" in sound.stage.studio.toast[0]) and sound.done == [("forget", "AA"), ("look", False)]
    assert PHONE.id not in sound.own.places, "it leaves the mixer as well, as it does when the page forgets it"
    sound.ears.bluetooth.ready, sound.ears.bluetooth.why = False, "No Bluetooth found"
    assert [row.label for row in sound.desk.rows] == ["No Bluetooth found"]


def test_silent_is_only_what_shows_nothing_at_the_meter(sound, monkeypatch):
    """The noise of a room fills a quarter of the meter. Nobody understands why that should be silent."""
    words, ears, now, desk = spoken(sound, monkeypatch), sound.ears, time.monotonic(), sound.player.desk
    button = next(button for button in desk.buttons if button.caption == "Sound")
    sound.own.listen(WEBCAM.id)
    ears.tend(now)
    monkeypatch.setattr(type(ears.loudness), "level", 0.0)
    for peak, says, short in (0.006, "very quiet", "Quiet"), (0.0011, "very quiet", "Quiet"), (0.0009, "silent", "Silent"), (0.0, "silent", "Silent"):
        shown = {ears._lines["webcam"].place: peak, sound.own.place(LINE.id): 0.5}
        monkeypatch.setattr(ears.mixer, "meters", lambda shown=shown: ([SimpleNamespace(peak=(shown.get(place, 0.0), 0.0), held=1.0, clips=0, over=0, deaf=0.0, heard=1, stock=0, quiet=0.0, lively=1.0) for place in range(12)],
                                                                      [SimpleNamespace(peak=(0.5, 0.5), clips=0, over=0, stock=0, heard=1) for _ in range(6)], (0.5, 0.5, 1.0, 1.0)))
        for _ in range(30):
            now += 0.2
            ears.tend(now)
        said = f"{WEBCAM.name} is {says}"
        assert {f"{said}.", "Is the music on, and the level up?"} <= words(), "it says which one, and what another one shows does not count"
        assert button.value() == short and button.about().startswith(f"{said}. Is the music on") and ears.status()["quiet"] == said, "everywhere in the same words"
        assert sound.stage.studio.board.slow()["/sound/input"] == said
    sound.own.listen(WEBCAM.id, LINE.id)
    for _ in range(10):
        now += 0.2
        ears.tend(now)
    assert not ears.quiet and f"Now: {LINE.name} + {WEBCAM.name}" in words(), "another choice has a few seconds"
    for _ in range(20):
        now += 0.2
        ears.tend(now)
    assert ears.quiet == f"{LINE.name} + {WEBCAM.name} are very quiet"
    sound.own.switch("hdmi", False, ears.speakers)
    ears.tend(now + 0.2)
    assert not ears.quiet and button.value() in ("Outputs off", "All off"), "that is another reason, and it can be ended here"
    sound.own.switch("hdmi", True, ears.speakers)
    ears.tend(now + 0.4)
    assert not ears.quiet, "the music has just come back"


def test_a_phone_that_has_turned_itself_down_says_so(sound, monkeypatch):
    """It looks connected and dead, and only somebody at the phone can change that."""
    words, own, ears, desk = spoken(sound, monkeypatch), sound.own, sound.ears, sound.player.desk
    down = "Its own volume is 0: turn it up there"
    own.listen(LINE.id)
    ears.bluetooth.turned_down, peak = frozenset({PHONE.id}), [0.0]
    monkeypatch.setattr(type(ears.loudness), "level", 0.0)
    monkeypatch.setattr(ears.mixer, "meters", lambda: ([SimpleNamespace(peak=(peak[0] * (place == ears._lines[PHONE.id].place), 0.0), held=1.0, clips=0, over=0, deaf=0.0, heard=1, stock=0, quiet=0.0, lively=1.0) for place in range(12)],
                                                       [SimpleNamespace(peak=(0.0, 0.0), clips=0, over=0, stock=0, heard=1) for _ in range(6)], (0.0, 0.0, 1.0, 1.0)))
    now = time.monotonic()
    for seconds in 0, 5:
        ears.tend(now + seconds)
    assert next(row for row in sound.desk.rows if row.key == PHONE.id).value == "Its own volume is\u00a00", "also while the show follows another one"
    assert {f"{LINE.name} is silent.", "Is the music on, and the level up?", "Its own volume is\u00a00"} <= words()
    own.listen(PHONE.id)
    for seconds in 6, 11:
        ears.tend(now + seconds)
    assert {f"{PHONE.name} is silent.", f"{down}."} <= words() and "Is the music on, and the level up?" not in words()
    assert next(button for button in desk.buttons if button.caption == "Sound").about().startswith(f"{PHONE.name} is silent. {down}. ")
    sound.desk._enter("phones")
    assert f"Connected. {down}" in words()
    sound.desk._enter("")
    peak[0] = 0.3
    ears.tend(now + 12)
    assert not {down, "Its own volume is\u00a00"} & words() and not ears.turned_down, "it is heard, and that is newer than what Bluetooth has said last"


def test_what_takes_the_place_of_a_chosen_one_is_not_chosen(sound, monkeypatch):
    words, own, ears = spoken(sound, monkeypatch), sound.own, sound.ears

    def row(key):
        return next(row for row in sound.desk.rows if row.key == key)
    own.listen(WEBCAM.id)
    ears.found = [LINE, PHONE]
    ears.tend(time.monotonic())
    assert ears.heard == (PHONE.id,) and f"Now: {PHONE.name}, until {WEBCAM.name} is back" in words()
    assert row(PHONE.id).value == "The show follows this for now" and row("follow").value == f"{WEBCAM.name}, not connected" and row("follow").mood == "bad"
    ears.found = []
    ears.tend(time.monotonic())
    assert f"Until {WEBCAM.name} is back, the visuals move to music of their own." in words()
    ears.found = [LINE, WEBCAM, PHONE]
    ears.tend(time.monotonic())
    assert ears.heard == (WEBCAM.id,) and f"Now: {WEBCAM.name}" in words() and row(PHONE.id).value == "Bluetooth"
    ears.found = [LINE, PHONE]
    ears.tend(time.monotonic())
    go(sound, PHONE.name, "X")
    assert own.chosen == [PHONE.id] and f"Now: {PHONE.name}" in words(), "now somebody wants it"


def test_an_output_that_is_on_says_that_it_waits(sound):
    def said():
        return next(row for row in sound.desk.rows if row.key == "hdmi").value
    assert said() == "HDMI" and "hdmi" in sound.ears._players
    sound.ears.play(PHONE.id, False)
    sound.ears.tend(time.monotonic() + 40)
    assert said() == "HDMI. Nothing to play" and not sound.ears._players and dict(one[:2] for one in next(row for row in sound.desk.rows if row.key == "hdmi").switches)["on"]


def test_the_right_stick_turns_a_fader_and_not_the_picture(sound):
    sound.ears.play(LINE.id, True)
    go(sound, LINE.name, "DPAD_LEFT")
    axes, steer = sound.player.desk.inputs.pads[7].axes, sound.stage.show.lights.steer
    axes[pygame.CONTROLLER_AXIS_RIGHTX], axes[pygame.CONTROLLER_AXIS_RIGHTY] = 32767, 32767
    sound.stage.run(0.5)
    assert sound.own.channel(LINE.id)["level"] > 0 and not steer.turn and not steer.zoom
    axes.clear()


def test_a_quick_solo_right_after_going_through_the_rows(sound):
    """It was lost when both came between two pictures."""
    sound.ears.play(LINE.id, True)
    sound.ears.set(WEBCAM.id, voice=True)
    go(sound, LINE.name, "DPAD_LEFT")
    lean(sound.player, "LEFTY", 32767, 0)
    lean(sound.player, "TRIGGERLEFT", 32767, 0)
    sound.stage.run(1 / 60)
    assert sound.desk.row.label == WEBCAM.name and sound.own.channel(WEBCAM.id)["solo"]


def test_the_same_once_more_is_no_change(sound):
    """A fader of TouchOSC that is held at its end says so thirty times a second. All rows were made anew, and the file was written, each time."""
    own = sound.own
    own.set(LINE.id, level=-3)
    own.set_way("jack", late=40)
    own.set_master(-5)
    own.listen(LINE.id)
    own.play_to("jack")
    own.saved()
    rows, changes = sound.desk.rows, own.changes
    own.set(LINE.id, level=-3)
    own.set_way("jack", late=40)
    own.set_master(-5)
    own.listen(LINE.id)
    own.play_to("jack")
    own.set(WEBCAM.id, level=0)
    assert own.changes == changes and not own.dirty and sound.desk.rows is rows
    own.set(LINE.id, level=0)
    assert own.changes == changes + 1 and own.dirty and sound.desk.rows is not rows


def test_the_page_says_when_nothing_can_be_heard(sound, monkeypatch):
    shown, text = [], sound.stage.gfx.text
    monkeypatch.setattr(sound.stage.gfx, "text", lambda words, *place, **more: (shown.append(words), text(words, *place, **more)))
    sound.ears.quiet = f"{LINE.name} is very quiet"
    sound.desk.draw(1)
    assert f"{LINE.name} is very quiet." in shown
    sound.ears.quiet = ""
    sound.ears.found = []
    for number in LINE.id, WEBCAM.id, PHONE.id:
        sound.own.forget(number)
    sound.desk.draw(1)
    assert any("Nothing that gives sound is connected." in words for words in shown)


def test_the_mouse_and_a_finger_work_the_mixer(sound):
    desk, own, player = sound.desk, sound.own, sound.player
    sound.ears.play(LINE.id, True)
    middle = {row.label: y for row, y in desk._seen()}
    x = desk.left + desk.fader
    player.point(round(x + desk.track * 0.5), middle[PHONE.name], click=1)
    assert own.channel(PHONE.id)["level"] == -12
    player.point(round(desk.left + 330 + 92 + 40), middle[PHONE.name], click=1)
    assert own.channel(PHONE.id)["solo"], "the second switch in its row"
    player.point(round(desk.left + 60), middle[PHONE.name], click=1)
    assert desk.open == PHONE.id
    player.press("B")
    player.tap(round(x + desk.track * 0.9), middle[PHONE.name])
    assert own.channel(PHONE.id)["level"] == -12 and not desk.open, "a finger beside the knob does not make it loud"
    player.press("B")
    sound.stage.studio.apply({"live": True})
    player.press("B")
    player.type("F3")
    assert not player.desk.open, "the audience never sees it"


# -- shapes, letters and paths at the projection -----------------------------------------------------------------
def test_a_controller_adds_a_star_and_a_letter(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    desk.map.add()
    assert desk.open == "shapes"
    star = next(place for place, facts in enumerate(shapepicker.SHAPES) if facts.get("figure") == "star")
    player.press(*["DPAD_DOWN"] * (star // 9), *["DPAD_RIGHT"] * (star % 9), "A")
    assert desk.open == "map" and [zone.name for zone in plans.mapping.zones] == ["Star"] and desk.map.zone.figure == "star"
    desk.map.add()
    player.press("RIGHTSHOULDER", "RIGHTSHOULDER", "DPAD_RIGHT", "A")
    assert [zone.name for zone in plans.mapping.zones] == ["Star", "B"] and desk.map.zone.text == "B"
    desk.map.focus = [button.caption for button in desk.map.buttons].index("Shape")
    player.press("DPAD_UP")
    assert desk.map.zone.text == "C"
    player.press("A")
    assert desk.open == "shapes" and desk.shapes.page == shapepicker.LETTER_PAGE
    player.press("B")
    assert desk.open == "map"


def test_a_controller_finds_the_shapes_for_a_party(stage, player):
    player.type("m")
    player.desk.map.add()
    player.press("RIGHTSHOULDER", "DPAD_DOWN", "A")
    assert player.desk.open == "map" and player.desk.map.zone.figure == shapepicker.PARTY[10]["figure"]
    assert {facts["figure"] for facts in shapepicker.SHAPES[3:] + shapepicker.PARTY} == set(shapepicker.forms.FIGURES), "every figure is on the wall"


def test_a_word_is_typed(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    desk.map.add()
    player.type("h")
    assert desk.open == "keys" and desk.keys.text == "h"
    player.type("i", "RETURN")
    assert desk.open == "map" and plans.mapping.zones[-1].text == "hi"
    desk.map.add()
    player.press(*["LEFTSHOULDER"] * shapepicker.WORD_PAGE)
    assert desk.open == "keys"
    player.press("B")
    assert desk.open == "shapes"
    player.press("LEFTSHOULDER", "START")
    assert desk.open == "shapes", "an empty word is none"
    player.point(90, 110, click=1)
    player.point(*map(round, desk.shapes._cell(1)[:2]), click=1)
    assert desk.open == "map" and plans.mapping.zones[-1].shape == "ellipse"
    stage.studio.apply({"live": True})
    desk.open = "shapes"
    stage.run(0.05)
    assert not desk.open


def test_a_zone_gets_a_visual_of_its_own(stage, player):
    desk, plans = player.desk, stage.studio.plans
    keep_everything(stage)
    player.type("m", "n")
    desk.map._dress()
    assert desk.open == "list" and stage.run(5, until=lambda: desk.entries)
    entry = desk.entries[0]
    player.press("A")
    zones, layers = plans.mapping.zones, plans.mapping.layers
    assert desk.open == "map" and len(layers) == 2 and zones[1].layers == (layers[1].id,) and zones[0].layers == (layers[0].id,)
    assert layers[1].content.key == entry["key"]
    pull(stage, player, "RIGHT")
    assert stage.run(5, until=lambda: plans.mapping.layers[1].content.key != entry["key"] or desk.map._tried)
    pull(stage, player, "LEFT")
    assert plans.mapping.layers[1].content.key == entry["key"], "back goes to the one before"


def test_a_controller_makes_a_path(stage, player):
    desk, plans, pad = player.desk, stage.studio.plans, player.desk.inputs.pads[7]
    keep_everything(stage)
    player.type("m", "n")
    player.press("RIGHTSHOULDER")
    assert desk.map.page == MOVEMENT and not desk.map.resting
    desk.map.focus = [button.caption for button in desk.map.buttons].index("Path")
    player.press("DPAD_UP", "DPAD_UP")
    captions = lambda: [button.caption for button in desk.map.buttons]  # noqa: E731
    zone = plans.mapping.zone("z2")
    assert len(zone.path) == 8 and zone.way == "loop" and zone.curved and zone.travels and "Circle" in stage.studio.toast[0]
    before, begun = np.array(zone.path), np.array(zone.points)
    player.press("X", "X")
    assert desk.map.stop == 1
    pad.axes[pygame.CONTROLLER_AXIS_LEFTY] = 32767
    stage.run(0.3)
    pad.axes.clear()
    moved = np.array(plans.mapping.zone("z2").path) - before
    assert moved[1, 1] > 0.1 and np.abs(np.delete(moved, 1, 0)).max() < 1e-9 and np.array_equal(plans.mapping.zone("z2").points, begun)
    # The first point takes the zone along.
    desk.map.stop, before = 0, np.array(plans.mapping.zone("z2").path)
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    stage.run(0.2)
    pad.axes.clear()
    zone = plans.mapping.zone("z2")
    by = zone.path[0][0] - before[0, 0]
    assert by > 0.05 and np.allclose(np.array(zone.points)[:, 0] - begun[:, 0], by) and np.allclose(np.array(zone.path)[1:], before[1:])
    desk.map.focus = captions().index("New point")
    player.press("A")
    assert len(plans.mapping.zone("z2").path) == 9 and desk.map.stop == 1
    desk.map.focus = captions().index("This point")
    player.press("A")
    assert len(plans.mapping.zone("z2").path) == 8 and desk.map.stop is None
    # Without a chosen point the right stick turns and scales all of it around the start.
    before = np.array(plans.mapping.zone("z2").path) * (1280, 720)
    pad.axes[pygame.CONTROLLER_AXIS_RIGHTY] = -32767
    stage.run(0.3)
    pad.axes.clear()
    after = np.array(plans.mapping.zone("z2").path) * (1280, 720)
    np.testing.assert_allclose(after[0], before[0], atol=0.01)
    assert 1.1 < np.hypot(*(after[4] - after[0])) / np.hypot(*(before[4] - before[0])) < 1.6


def test_the_buttons_of_the_movement(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    desk.map.page = MOVEMENT
    assert [button.caption for button in desk.map.buttons] == ["Zone", "Path", "Step back", "Editor"]
    desk.map.add_stop()     # adding a point begins a path

    def press(caption, *ways):
        desk.map.focus = [button.caption for button in desk.map.buttons].index(caption)
        for way in ways:
            desk.map.press(way)
        return plans.mapping.zones[0], desk.map.buttons[desk.map.focus].value()
    assert plans.mapping.zones[0].way == "back" and len(plans.mapping.zones[0].path) == 2
    assert press("Once around", "down")[0].lap == 6 and press("Once around", "up", "up")[1] == "10 s"
    zone, says = press("Once around", "ok")
    assert (zone.lap, zone.lap_unit, says) == (4, "bars", "4 bars") and press("Once around", "ok")[1] == "8 s", "120 beats per minute if nobody tells"
    assert press("At the end", "up")[1] == "One way" and press("Facing", "up")[1] == "Along path" and press("Begins at", "down")[1] == "95 %" and press("Lines", "ok")[1] == "Curves"
    assert press("State", "ok")[1] == "Rests" and not plans.mapping.zones[0].travels
    for _ in range(30):
        desk.map.add_stop()
    assert len(plans.mapping.zones[0].path) == 24 and "room for" in stage.studio.toast[0]
    assert Mapping.read(asdict(plans.mapping)) == plans.mapping


def test_the_mouse_draws_a_path(stage, player):
    desk, plans = player.desk, stage.studio.plans
    keep_everything(stage)
    player.type("m", "n", "TAB")
    plans.change(plans.mapping.with_zone("z1", points=shapes.rectangle(0.0, 0.0, 0.1, 0.1)))
    desk.map.add_stop()
    before = plans.mapping.zone("z2").path
    player.point(1100, 200, click=1)
    zone = plans.mapping.zone("z2")
    assert zone.path[:2] == before and zone.path[2] == pytest.approx((1100 / 1280, 200 / 720), abs=1e-4) and desk.map.stop == 2
    player.point(1100, 260, rel=(0, 60), held=1)
    assert plans.mapping.zone("z2").path[2][1] == pytest.approx(260 / 720, abs=1e-4)
    player.type("DELETE")
    assert plans.mapping.zone("z2").path == before
    stage.gfx.ren.clear()
    desk.draw(1)


def test_a_zone_rests_while_somebody_adjusts_it(stage, player):
    desk, studio = player.desk, stage.studio
    keep_everything(stage)
    player.type("m", "n")
    desk.map._other_path(1)
    stage.run(0.05)
    assert studio.resting == "z2" and studio.plans.mapping.zone("z2").travels
    desk.map.page = MOVEMENT
    stage.run(0.05)
    assert not studio.resting
    desk.map.page = ZONES
    stage.run(0.05)
    player.press("B")
    stage.run(0.05)
    assert not studio.resting, "it goes on when the editor closes"
