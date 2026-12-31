"""The projection as somebody meets it who has never seen it, with a controller, a finger or a keyboard: nothing ends in the dark, and what a hint says is true."""

from dataclasses import replace
import time
from types import SimpleNamespace

import numpy as np
import pygame
import pytest

from layout import watched
from motion_studio import overlays
from motion_studio.lightshow import paths, shapepicker, shapes
from motion_studio.lightshow.desk import Desk
from motion_studio.lightshow.effects import GROUPS
from motion_studio.lightshow.mapdesk import LAYERS
from motion_studio.lightshow.mapping import WHOLE, Content, Layer, Mapping, Zone, sent, with_form
from motion_studio.lightshow.polite import polite
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.studio import DEFAULTS


def words(stage):
    """Everything that can be read on the projection now."""
    with watched(stage.gfx) as boxes:
        stage.run(1 / 60)
    return " | ".join(box.whole for box in boxes if box.kind == "text")


def to(buttons, *names):
    """The place of a button among others, by its caption and perhaps its value."""
    return next(at for at, button in enumerate(buttons) if (button.caption, button.value())[:len(names)] == names)


def light(stage):
    stage.run(0.5)
    return stage.gfx.ren.screenshot()[..., :3].max()


# -- never a dark wall without a reason ------------------------------------------------------------
def test_closing_the_editor_without_any_shape_left_brings_the_whole_picture_back(stage, player):
    desk, plans, studio = player.desk, stage.studio.plans, stage.studio
    player.type("m")
    desk.map.focus = to(desk.map.buttons, "This zone")
    player.press("A", "A")
    assert plans.on and not plans.mapping.zones
    said = words(stage)
    assert "Nothing to see" in said and "No zone of the mapping shows a layer that is on." in said, "the reason stands where the picture was"
    player.press("B")
    assert not desk.open and not plans.on and "it is off now" in studio.toast[0]
    assert "Nothing to see" not in words(stage) and light(stage) > 60
    plans.undo()
    plans.switch(True)
    player.type("m")
    player.press("B")
    assert plans.on, "a mapping with something to see stays on"


def test_a_layer_that_nobody_shows_counts_as_nothing(stage, player):
    desk, plans = player.desk, stage.studio.plans
    desk.do("map")
    desk.map._set_zone(layers=())
    desk.do("help")
    stage.run(0.1)
    assert plans.on, "the help is a part of the editor"
    desk.close_menu()
    stage.studio.apply({"live": True})
    stage.run(0.1)
    assert not desk.open and not plans.on, "the show begins with a picture, whatever closes the editor"


@pytest.mark.parametrize("change", [{"side": "b"}, {"blend": "multiply"}, {"content": Content("black", name="Mask")}, {"on": False}], ids=lambda change: next(iter(change)))
def test_the_projection_tells_why_a_mapping_is_dark_but_not_to_the_audience(stage, player, change):
    stage.studio.plans.change(Mapping((replace(Layer("l1", "Show"), **change),)))
    stage.studio.plans.switch(True)
    assert "Nothing to see" in words(stage)
    for hide in {"live": True}, {"blackout": True}, {"fade": True}:
        stage.studio.apply(hide)
        assert "Nothing to see" not in words(stage), hide
        stage.studio.apply(dict.fromkeys(hide, False))
    player.desk.do("effects")
    assert "Nothing to see" in words(stage)


def test_reset_brings_the_whole_picture_back(stage, player):
    desk, plans = player.desk, stage.studio.plans
    plans.save_as("Barn")
    plans.change(Mapping(zones=(Zone("z1", "Dark"),)))
    plans.switch(True)
    assert light(stage) < 256
    desk._show("bar")
    desk.focus = to(desk.buttons, "Settings")
    player.press("A", "A")
    assert not plans.on and "Barn" in plans.saved
    desk.open = ""
    assert "Nothing to see" not in words(stage) and light(stage) > 60


# -- with nothing but a finger -----------------------------------------------------------------------
def test_a_finger_goes_back_and_on_at_the_sides_of_a_button(stage, player):
    desk, studio = player.desk, stage.studio
    player.tap(640, 700)
    assert desk.open == "bar" and words(stage).split(" | ").count("<") == words(stage).split(" | ").count(">") == sum(bool(button.change) for button in desk.buttons)

    def tap(caption, side):
        middle, wide = desk._bar_places()[to(desk.buttons, caption)]
        player.tap(middle + side * wide * 0.4, 660)
    studio.apply({"show_seconds": 30, "show_order": "loop"})
    tap("Stays for", -1)
    assert studio.show_seconds == 20
    tap("Stays for", 1)
    tap("Sensitivity", -1)
    assert studio.show_seconds == 30 and studio.show_sensitivity == 75
    tap("Sequence", 0)
    assert studio.show_order == "shuffle", "in the middle it is pressed as before"
    first = stage.show.lights.picture.id
    tap("Visual", 1)
    assert desk.open == "bar" and stage.run(5, until=lambda: stage.show.lights.picture.id != first)
    tap("Visual", -1)
    assert stage.run(5, until=lambda: stage.show.lights.picture.id == first)
    tap("Visual", 0)
    assert desk.open == "keys", "and this one asks for a number"


def test_a_quick_stroke_on_the_picture_brings_another_visual(stage, player):
    lights = stage.show.lights
    first = lights.picture.id
    player.swipe(800, 300, -400, 30)
    assert stage.run(5, until=lambda: lights.picture.id != first)
    second = lights.picture.id
    player.swipe(400, 300, 400, -30)
    assert stage.run(5, until=lambda: lights.picture.id == first and lights.picture.id != second)
    for x, y, dx, dy, steps in (800, 300, -400, 30, 60), (800, 200, -200, 300, 10), (800, 300, -100, 0, 10):
        player.swipe(x, y, dx, dy, steps)
        assert not lights._asked, "slowly, downward or only a little, it paints"
    player.finger(1, 400, 300)
    player.finger(2, 700, 300)
    stage.run(0.05)
    player.finger(1, 100, 300)
    player.finger(1)
    player.finger(2)
    stage.run(0.05)
    assert not lights._asked, "two fingers are no stroke"


# -- the card with the code for phones ------------------------------------------------------------------
@pytest.fixture
def card(stage, player, monkeypatch):
    """The card as it is at the first start, with two ways to the controls."""
    network = {"ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://10.0.0.2", "ap_enabled": True}
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: network)
    stage.studio.first_password, stage.studio.show_qr_overlay = "abc-def", True
    until = time.monotonic() + 5
    while not stage.show.connect.shown and time.monotonic() < until:
        stage.run(0.05)
        time.sleep(0.005)
    return stage.show.connect


def test_the_card_says_what_it_is_for_and_that_nobody_needs_a_phone(stage, player, card):
    card.shown = None
    said = words(stage)
    assert "Control it with your phone" in said and "Any button or a tap here: start without it" in said
    assert "Controller connected" not in said, "no note covers it"


@pytest.mark.parametrize("place", [(640, 300), (60, 60), (640, 715)], ids=("on it", "beside it", "at the lower edge"))
def test_a_tap_on_the_card_reaches_nothing_behind_it(stage, player, card, place):
    desk, studio = player.desk, stage.studio
    first = stage.show.lights.picture.id
    player.tap(*place)
    assert not studio.show_qr_overlay and not desk.open and not stage.show.lights.steer._splashes and stage.show.lights.picture.id == first
    assert "lower edge" in words(stage), "now one can see how it goes on"
    player.tap(640, 715)
    assert desk.open == "bar"


def test_the_card_leads_to_the_other_code_and_any_other_button_puts_it_away(stage, player, card):
    studio = stage.studio
    player.tap(640, card.NEXT)
    assert card.page == 1 and studio.show_qr_overlay
    player.press("DPAD_LEFT")
    assert card.page == 0 and studio.show_qr_overlay
    player.press("A")
    assert not studio.show_qr_overlay and "Menu opens the bar" in studio.toast[0]
    card.ways = card.ways[:1]
    studio.show_qr_overlay = True
    player.type("RIGHT")
    assert not studio.show_qr_overlay and "Enter" in studio.toast[0], "without another code, right is a button like any other"
    studio.apply({"live": True})
    studio.set_toast("", seconds=0)
    studio.show_qr_overlay = True
    player.press("B")
    assert not studio.show_qr_overlay and not studio.toast[0]


@pytest.fixture
def under(stage, player):
    """Open a menu, and have the card switched on from the page. Returns what tells whether anything has changed in the menu."""
    desk, studio = player.desk, stage.studio
    mapping, star = with_form(studio.plans.mapping, {"shape": "figure", "figure": "star"})
    studio.plans.change(sent(mapping, star, "line"))

    def _open(menu):
        desk.do("number" if menu == "keys" else menu)
        stage.run(0.3)
        if menu == "map":
            desk.map.number = star
        studio.apply({"show_qr_overlay": True})
        stage.run(0.1)
        rows = {"effects": desk.effects, "sound": desk.sound}.get(menu)
        return lambda: (desk.open, desk.focus, desk.text, desk.page, desk.spot, desk.keys.text, desk.map.focus, desk.map.number, rows and rows.row.key,
                        studio.plans.mapping, {name: getattr(studio, name) for name in DEFAULTS if name != "show_qr_overlay"}, stage.show.lights.picture.id, stage.show.lights._asked)
    return _open


@pytest.mark.parametrize("menu", ["bar", "list", "keys", "map", "effects", "sound", "ready", "help", ""])
def test_while_the_card_is_shown_nothing_reaches_the_menu_below(stage, player, card, under, menu):
    studio, pad = stage.studio, player.desk.inputs.pads[7]

    def stick(x, y):
        pad.axes[pygame.CONTROLLER_AXIS_LEFTX], pad.axes[pygame.CONTROLLER_AXIS_LEFTY] = int(x * 32767), int(y * 32767)

    def turned():
        pad.axes[pygame.CONTROLLER_AXIS_RIGHTX] = pad.axes[pygame.CONTROLLER_AXIS_RIGHTY] = 32767
        stage.run(0.5)
        pad.axes.clear()

    def pushed():
        stick(0, 1)
        stage.run(1.2)
        stick(0, 0)

    def held():
        player.press("DPAD_DOWN", seconds=1.2)

    def wheel():
        player.send(pygame.MOUSEWHEEL, y=1)
        player.send(pygame.MOUSEWHEEL, y=1)
        stage.run(0.1)

    ways = {
        "a press": lambda: player.press("A"), "a letter": lambda: player.type("e"), "a digit": lambda: player.type("7"), "a key that is held": held, "the stick": pushed, "the other stick": turned,
        "the wheel": wheel, "a tap": lambda: player.tap(640, 330), "a tap below": lambda: player.tap(500, 675), "a stroke": lambda: player.swipe(900, 330, -500, 10),
        "a stroke down": lambda: player.swipe(800, 200, 0, 300),
    }
    if menu:
        player.point(5, 5)
    facts = under(menu)
    for way, act in ways.items():
        studio.show_qr_overlay = True
        stage.run(0.05)
        before = facts()
        act()
        stage.run(0.1)
        after = facts()
        assert not menu or "with everything" not in studio.toast[0], "who has a menu open knows how to open one"
        assert after == before, (way, [(a, b) for a, b in zip(before, after, strict=True) if a != b])
        assert studio.show_qr_overlay == (way in ("the wheel", "the other stick")), way


def test_what_somebody_holds_when_the_card_comes_is_let_go(stage, player, card, under):
    desk, studio = player.desk, stage.studio
    studio.show_qr_overlay = False
    facts = under("map")
    studio.show_qr_overlay = False
    stage.run(0.1)
    x, y = np.mean(shapes.pixels(desk.map.zone.points), 0)
    player.finger(1, x, y)
    player.finger(1, x + 60, y)
    stage.run(0.05)
    moved = studio.plans.mapping
    assert desk.map.grasp.busy
    studio.show_qr_overlay = True
    stage.run(0.05)
    player.finger(1, x + 200, y + 90)
    stage.run(0.05)
    assert studio.plans.mapping == moved and not desk.map.grasp.busy and studio.show_qr_overlay
    player.finger(1)
    stage.run(0.05)
    before = facts()
    player.press("BACK")
    assert studio.blackout and studio.show_qr_overlay and facts()[:10] == before[:10], "the blackout works in any case"
    player.press("BACK", "A")
    assert not studio.show_qr_overlay and not studio.blackout and desk.open == "map"
    player.swipe(x + 60, y, 80, 0)
    assert studio.plans.mapping != moved, "without the card a finger has the shape again"


# -- a shape stays where somebody can see it ---------------------------------------------------------------
@pytest.mark.parametrize("shape", [{"shape": "figure", "figure": "star"}, {"shape": "text", "text": "DJ"}, {"shape": "ellipse"}], ids=lambda facts: facts["shape"])
def test_a_shape_cannot_be_pushed_off_the_wall_and_its_default_brings_it_to_the_middle(stage, player, shape):
    desk, plans = player.desk, stage.studio.plans
    mapping, star = with_form(plans.mapping, shape)
    plans.change(sent(mapping.with_zone(star, soft=0.5), star, "line"))
    player.type("m")
    desk.map.number = star
    pad = desk.inputs.pads[7]
    for x, y in (-1, -1), (1, 0), (0, 1), (1, -1):
        pad.axes[pygame.CONTROLLER_AXIS_LEFTX], pad.axes[pygame.CONTROLLER_AXIS_LEFTY] = x * 32767, y * 32767
        stage.run(6)
        left = shapes.on_stage(plans.mapping.zone(star).points)
        assert 0.25 <= left < 1, (x, y, left)
    pad.axes.clear()
    desk.map.focus = to(desk.map.buttons, "Zone")
    player.press("RIGHTSTICK")
    zone = plans.mapping.zone(star)
    assert np.allclose((np.min(zone.points, 0) + np.max(zone.points, 0)) / 2, 0.5, atol=1e-4) and not zone.soft
    assert "in the middle" in stage.studio.toast[0]


def test_fingers_leave_a_quarter_of_a_shape_on_the_wall_too(stage, player):
    plans = stage.studio.plans
    plans.change(Mapping(zones=(Zone("z1", "Box", points=shapes.rectangle(0.4, 0.4, 0.6, 0.6), layers=("l1",)),)))
    player.type("m")
    player.swipe(640, 360, -640, 0, steps=60)
    assert shapes.on_stage(plans.mapping.zones[0].points) == pytest.approx(0.5, abs=0.04), "its middle is at the edge"
    player.swipe(60, 360, -59, 0, steps=20)
    assert 0.25 <= shapes.on_stage(plans.mapping.zones[0].points) < 0.35


def test_a_shape_that_is_lost_already_can_come_back(stage, player):
    desk, plans = player.desk, stage.studio.plans
    plans.change(Mapping(zones=(Zone("z1", "Far", points=shapes.rectangle(1.2, 0.4, 1.4, 0.6), layers=("l1",)),)))
    player.type("m")
    desk.map._move(20, 0)
    assert plans.mapping.zones[0].points[0][0] == pytest.approx(1.2 + 20 / 1280, abs=1e-4), "there it is as good as here"
    for _ in range(40):
        desk.map._move(-20, 0)
    assert shapes.on_stage(plans.mapping.zones[0].points) == 1


# -- what cannot be taken back asks first, and the rest can be taken back ------------------------------------
def test_leaving_for_the_home_screen_asks_first(studio, stage, player):
    studio.home = True
    desk = stage.show.desk = player.desk = type(player.desk)(studio, stage.gfx, stage.show.lights)
    desk.do("bar")
    desk.focus = to(desk.buttons, "Pi Home")
    player.press("A")
    assert studio.running and desk.buttons[desk.focus].value() == "Sure?"
    stage.run(0.1)
    desk._sure = "home", time.monotonic() - 1
    assert desk.buttons[desk.focus].value() == "Leave", "after some seconds it asks again"
    player.press("A")
    desk.focus = to(desk.buttons, "Settings")
    player.press("A")
    assert studio.running and desk.buttons[desk.focus].value() == "Sure?" and to(desk.buttons, "Pi Home", "Leave"), "another button asks for itself"
    desk.focus = to(desk.buttons, "Pi Home")
    player.press("A", "A")
    assert not studio.running


def test_the_button_that_has_hidden_a_visual_brings_it_back(stage, player):
    desk, lights, studio = player.desk, stage.show.lights, stage.studio
    studio.apply({"show_order": "loop"})
    first = lights.picture.id
    desk.do("bar")
    desk.focus = to(desk.buttons, "This visual")
    player.press("A")
    assert f"#{first} is hidden" in studio.toast[0] and "same button brings it back" in studio.toast[0]
    assert stage.run(5, until=lambda: lights.picture.id != first and lights.library.opinion(first)[1])
    assert desk.buttons[desk.focus].value() == "Undo"
    player.press("A")
    assert stage.run(5, until=lambda: lights.picture.id == first and not lights.library.opinion(first)[1])
    assert f"#{first} is back" in studio.toast[0] and desk.buttons[desk.focus].value() == "Hide" and studio.show_order == "loop"
    player.press("A", "A")
    stage.run(1)
    assert lights.picture.id == first and not lights.library.opinion(first)[1], "so quickly that the next one has not come yet"
    player.press("A")
    desk._hidden = first, time.monotonic() - 1
    assert desk.buttons[desk.focus].value() == "Hide", "later it hides the visual that is on then"


# -- what cannot work says so, or is not there ---------------------------------------------------------------
@pytest.fixture
def away(stage):
    """A mapping that shows something else than the show: covered by a white layer."""
    plans = stage.studio.plans
    plans.change(Mapping((Layer("l1", "Show"), Layer("l2", "White", Content("color", name="White"))), (replace(WHOLE, layers=("l1", "l2")),)))
    plans.switch(True)
    return plans


def test_the_bar_does_not_speak_of_a_visual_that_nobody_sees(stage, player, away):
    desk, lights, studio = player.desk, stage.show.lights, stage.studio
    first, before = lights.picture.id, studio.show_order
    assert not away.show_is_on
    desk.do("bar")
    for name in "Visual", "Favorite", "Sequence", "Stays for", "Play from", "This visual":
        desk.focus = to(desk.buttons, name)
        said = words(stage)
        assert "this does nothing now" in said and "page Layers" in said and f"#{first}" not in said, name
        player.press("DPAD_UP", *["A"] * (name != "Visual"))
        assert "this does nothing now" in studio.toast[0]
    desk.close_menu()
    for key in "f", "DELETE", "o":
        studio.set_toast("")
        player.type(key)
        assert "this does nothing now" in studio.toast[0], key
    stage.run(1)
    assert lights.picture.id == first and studio.show_order == before and lights.library.opinion(first) == (False, False)
    away.change(replace(away.mapping, layers=(away.mapping.layers[0], replace(away.mapping.layers[1], blend="add"))))
    desk.do("bar")
    assert away.show_is_on and f"#{first}" in words(stage), "light on top of it covers nothing"


def test_a_ready_show_has_its_name_in_the_bar_and_goes_on(stage, player):
    desk, studio, lights = player.desk, stage.studio, stage.show.lights
    studio.shows.start("wedding", {})
    desk.do("bar")
    desk.focus = to(desk.buttons, "Visual", "Its own")
    said, first = words(stage), lights.picture.id
    assert "Wedding" in said and "the next part" in said and f"#{first}" not in said
    player.press("DPAD_UP")
    assert "this does nothing" not in studio.toast[0]
    player.type("2", "RETURN")
    assert stage.run(5, until=lambda: "Press again to end it" in studio.toast[0])
    assert desk.open == "keys" and studio.shows.on() == "wedding"
    player.type("RETURN")
    assert stage.run(5, until=lambda: lights.picture.id == 2)
    assert not studio.shows.on() and not desk.open


def test_a_visual_from_the_library_asks_before_it_ends_what_is_on(stage, player, away):
    desk, lights = player.desk, stage.show.lights
    desk.do("list")
    assert stage.run(5, until=lambda: len(desk.entries) > 1)
    desk.spot = next(spot for spot, entry in enumerate(desk.entries) if entry["id"] != lights.picture.id)
    player.press("A")
    assert away.on and desk.open == "list" and "Press again to switch it off" in stage.studio.toast[0]
    player.press("A")
    assert stage.run(5, until=lambda: lights.picture.id == desk.entries[desk.spot]["id"]) and not away.on and not desk.open


def test_a_new_layer_gets_another_visual_and_the_show_stays(stage, player):
    desk, plans, lights = player.desk, stage.studio.plans, stage.show.lights
    player.type("m")
    desk.map.page = LAYERS
    first = lights.picture.id
    desk.map.focus = to(desk.map.buttons, "New layer")
    player.press("A")
    assert plans.mapping.layers[1].content.kind == "color"
    desk.map.focus = to(desk.map.buttons, "Visual", "Next")
    player.press("A")
    assert stage.run(5, until=lambda: plans.mapping.layers[1].content.kind == "visual")
    desk.map._other_layer(1)        # the show
    assert desk.map.level.content.kind == "show"
    player.press("A")
    assert stage.run(5, until=lambda: plans.mapping.layers[0].content.kind == "visual"), "this layer only"
    desk.map.focus = to(desk.map.buttons, "Visual", "Back")
    player.press("A")
    assert plans.mapping.layers[0].content.kind == "show" and lights.picture.id == first and plans.mapping.layers[1].content.kind == "visual"
    desk.map._other_layer(1)
    player.press("A")
    assert plans.mapping.layers[1].content == Content("color", name="White"), "back leads to what it has played before"


def test_another_visual_for_a_zone_leaves_the_other_zones_alone(stage, player):
    desk, plans = player.desk, stage.studio.plans
    two = tuple(Zone(f"z{number}", f"Zone {number}", points=shapes.rectangle(0.1 + number * 0.2, 0.4, 0.2 + number * 0.2, 0.6), layers=("l1",)) for number in (1, 2))
    plans.change(Mapping(zones=two))
    player.type("m")
    desk.map.focus = to(desk.map.buttons, "Visual")
    for round_ in range(3):
        player.press("DPAD_UP")
        assert stage.run(5, until=lambda: len(plans.mapping.layers) == 2)
        shown = plans.mapping.layer(plans.mapping.zone("z1").layers[0]).content
        assert shown.kind == "visual" and plans.mapping.zone("z2") == two[1] and plans.mapping.layers[0].content.kind == "show", round_
        player.press("DPAD_UP")
        assert stage.run(5, until=lambda shown=shown: plans.mapping.layers[1].content != shown)
        player.press("DPAD_DOWN")
        assert plans.mapping.layers[1].content == shown
        player.press("DPAD_DOWN")
        assert plans.mapping == Mapping(zones=two), "no layer is left over"


def test_a_shape_that_is_added_can_be_seen(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    desk.map.sight.switch(False)
    player.type("n")
    assert plans.on, "somebody who adds a shape wants to see it"
    desk.map._set_zone(layers=())
    player.type("n")
    assert plans.mapping.zones[-1].layers == ("l1",)
    desk.map._set_zone(layers=())
    assert with_form(plans.mapping, {"shape": "figure", "figure": "star"}, desk.map.zone.id)[0].zones[-1].layers == ("l1",)


def test_the_editor_has_no_buttons_without_a_use(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m")
    player.press("RIGHTSHOULDER")
    assert [button.caption for button in desk.map.buttons][:2] == ["Zone", "Path"] and len(desk.map.buttons) < 5
    desk.map.focus = to(desk.map.buttons, "Path")
    player.press("DPAD_UP")
    assert plans.mapping.zones[0].path and all(button.value() for button in desk.map.buttons)
    assert "This point" not in [button.caption for button in desk.map.buttons]
    desk.map.focus = to(desk.map.buttons, "Facing")
    player.press("X")
    assert "This point" in [button.caption for button in desk.map.buttons] and desk.map.buttons[desk.map.focus].caption == "Facing", "the chosen button stays the same"
    desk.map.page = 0
    plans.change(replace(plans.mapping, zones=()))
    assert [button.caption for button in desk.map.buttons][:2] == ["Zone", "New shape"]
    words(stage)


def test_the_crossfader_is_there_once_a_layer_has_a_side(stage, player):
    desk, plans = player.desk, stage.studio.plans
    plans.switch(True)
    desk.do("effects")
    keys = lambda: [row.key for row in desk.effects.rows]  # noqa: E731
    assert "mix" not in keys() and "seconds" not in keys()
    player.press("RIGHTSHOULDER")
    desk.effects.focus("side")
    player.press("DPAD_RIGHT")
    assert plans.mapping.layers[0].side == "a" and "mix" in keys() and "seconds" in keys()


def test_what_needs_a_layer_below_is_only_offered_to_layers(stage, player):
    desk, plans = player.desk, stage.studio.plans
    plans.switch(True)
    desk.do("effects")
    for layer, there in ("", False), ("l1", True):
        desk.effects.layer = layer
        desk.effects.add()
        desk.effects.group = GROUPS.index("Cut out")
        assert ("dark" in [row.key for row in desk.effects.rows]) is there
        desk.effects.forget()


# -- one visual after the other --------------------------------------------------------------------
def slowly(lights, monkeypatch):
    """A Raspberry Pi takes a moment for a visual: none begins before the list that comes back is emptied."""
    held = [True]
    monkeypatch.setattr(lights, "_may_begin", lambda: not held)
    return held


def test_quick_presses_count_and_each_says_at_once_what_comes(stage, player, monkeypatch):
    lights, studio = stage.show.lights, stage.studio
    studio.apply({"show_order": "loop"})
    stage.run(0.1)
    order, held = lights.library.ids("all"), slowly(lights, monkeypatch)
    at = order.index(lights.picture.id)
    for step in 1, 2, 3:
        studio.show_wish = "next"
        coming = order[(at + step) % len(order)]
        assert stage.run(5, until=lambda coming=coming: lights.ahead and lights.ahead[0] == coming)
        assert lights.loading == f"#{coming}  {lights.library.name(coming)}" and lights.picture.id == order[at]
    assert f"Loading #{coming}" in words(stage)
    time.sleep(0.25)
    stage.run(0.05)
    assert studio.show["loading"] == lights.loading, "phones show it too"
    player.press("START")
    stage.run(0.5)
    assert f"Loading #{coming}" in words(stage) and player.desk._number() == f"#{coming}"
    player.press("B")
    with monkeypatch.context() as early:
        early.setattr(lights, "ahead", None)
        assert "Loading another visual" in words(stage), "before it has a number"
    studio.apply({"live": True})
    assert "Loading" not in words(stage), "the audience does not see it"
    held.clear()
    assert stage.run(5, until=lambda: lights.picture.id == coming) and not lights.loading
    studio.show_wish = "back"
    assert stage.run(5, until=lambda: lights.picture.id == order[at]), "only what was on is in the history"


def test_back_takes_back_what_is_still_loading(stage, player, monkeypatch):
    lights, studio = stage.show.lights, stage.studio
    studio.apply({"show_order": "shuffle"})
    on, held = lights.picture.id, slowly(lights, monkeypatch)
    studio.show_wish = "next"
    assert stage.run(5, until=lambda: lights._getting_ready and lights.loading)
    studio.show_wish = "back"
    stage.run(0.2)
    held.clear()
    stage.run(1)
    assert lights.picture.id == on and not lights.loading and not lights.ahead


def test_a_number_that_does_not_exist_does_not_change_what_follows(stage, player):
    lights, studio = stage.show.lights, stage.studio
    studio.apply({"show_order": "loop"})
    order = lights.library.ids("all")
    studio.show_wish = order[2]
    assert stage.run(5, until=lambda: lights.picture.id == order[2])
    studio.apply({"show_order": "loop"})
    studio.show_wish = 999999
    stage.run(0.5)
    studio.apply({"show_order": "loop"})
    assert not lights.loading and not lights.ahead
    studio.show_wish = "next"
    assert stage.run(5, until=lambda: lights.picture.id != order[2]) and lights.picture.id == order[3 % len(order)]


# -- hints that are true --------------------------------------------------------------------------
KEYS_ONLY = "Page up", "Esc", "F1", "Home:", "Press right stick", "LB, RB", "Xbox button", "Tab:", "Press "
FINGER_ONLY = "Tap here", "Tap:", "Tap the picture", "Tap to", "Tap beside", "Swipe", "< and >"


@pytest.mark.parametrize("page", ["bar", "list", "map", "effects", "ready", "help", "number"])
def test_hints_speak_of_what_somebody_has_in_their_hand(stage, player, page):
    desk = player.desk
    desk.do(page)
    player.tap(640, 5)      # a finger did something last, wherever that leads
    desk.do(page)
    stage.run(0.5)
    said = words(stage)
    assert not [hint for hint in KEYS_ONLY if hint in said] and ("Tap" in said or "finger" in said), said
    player.send(pygame.KEYDOWN, key=pygame.K_F15, unicode="")
    stage.run(0.05)
    desk.do(page)
    said = words(stage)
    assert "LB" not in said and "Xbox" not in said and not [hint for hint in FINGER_ONLY if hint in said] and ("Esc" in said or "F1" in said or "Page down" in said), said
    player.press("LEFTSTICK")
    desk.do(page)
    said = words(stage)
    assert "Esc" not in said and "F1" not in said and not [hint for hint in FINGER_ONLY if hint in said]


def test_the_help_has_a_page_for_a_finger(stage, player):
    desk = player.desk
    player.tap(640, 700)
    desk.do("help")
    assert "What a finger does" in words(stage) and "A quick stroke to the left" in words(stage)
    desk.close_menu()
    desk.close_menu()
    player.press("Y")
    desk.do("help")
    seen = []
    for _ in range(3):
        seen.append("What the buttons do" in words(stage) and "pad" or "What a finger does" in words(stage) and "finger" or "Keyboard and mouse" in words(stage) and "keys")
        player.press("RIGHTSHOULDER")
    assert seen == ["pad", "keys", "finger"] and "What the buttons do" in words(stage)


def test_the_hint_for_the_default_is_only_there_where_it_works(stage, player):
    desk, studio = player.desk, stage.studio
    desk.do("bar")
    hinted = []
    for at, button in enumerate(desk.buttons):
        desk.focus = at
        studio.set_toast("")
        hint = "Press right stick: default" in words(stage)
        desk.to_default(button)
        assert hint is ("no default" not in studio.toast[0]), button.caption
        hinted += [button.caption] if hint else []
    assert "Sensitivity" in hinted and "Library" not in hinted


def test_up_does_nothing_where_there_is_no_other_value(stage, player):
    desk = player.desk
    desk.do("bar")
    for at, button in enumerate(desk.buttons):
        desk.focus = at
        if not button.change:
            player.press("DPAD_UP", "DPAD_DOWN")
            assert desk.open == "bar", button.caption


def test_the_shoulders_and_the_triggers_mean_the_same_with_and_without_the_bar(stage, player):
    desk, studio, lights = player.desk, stage.studio, stage.show.lights
    studio.apply({"show_order": "loop", "show_sensitivity": 100})
    for page in "", "bar":
        desk.open = page
        player.press("RIGHTSHOULDER")
        assert studio.show_sensitivity == 125
        player.press("LEFTSHOULDER")
        assert studio.show_sensitivity == 100
        first = lights.picture.id
        player.pull("TRIGGERRIGHT")
        assert stage.run(5, until=lambda first=first: lights.picture.id != first)
        player.pull("TRIGGERLEFT")
        assert stage.run(5, until=lambda first=first: lights.picture.id == first)
    said = words(stage)
    assert desk.open == "bar" and "LB, RB: sensitivity" in said and "LT, RT: visual" in said


def test_the_library_waits_and_remembers_the_place(stage, player):
    desk = player.desk
    desk.do("list")
    stage.run(0.3)
    assert "X: all, best, favorites" in words(stage)
    player.type("t")
    player.press("DPAD_RIGHT")
    stage.run(30)
    assert desk.open == "list" and desk.text == "t" and desk.spot == 1, "somebody who looks at pictures needs time"
    stage.run(31)
    assert not desk.open
    desk.do("list")
    stage.run(0.3)
    assert (desk.text, desk.spot) == ("t", 1)
    player.type("a", "u")
    assert desk.text == "au", "whoever types begins a new search"
    desk.close_menu()
    stage.studio.apply({"show_pool": "best"})
    desk.do("list")
    assert (desk.text, desk.pool) == ("", "best")


def test_the_button_for_the_beat_keeps_its_name(stage, player):
    studio = stage.studio
    studio.sync = sync = Sync(studio, network=False)
    studio.clock = sync.clock
    desk = stage.show.desk = player.desk = Desk(studio, stage.gfx, stage.show.lights)
    desk.do("bar")
    desk.focus = to(desk.buttons, "Tempo")
    assert "now the best one (no beat yet)" in words(stage)
    for beat in range(4):
        studio.clock.tick(100 + beat / 2)
        studio.clock.tap(100 + beat / 2)
    said = words(stage)
    sync.close()
    assert "| Tempo |" in said and "now the best one, your taps" in said


def test_the_editor_says_what_the_sticks_move_and_how_to_turn_the_page(stage, player):
    desk = player.desk
    player.press("START")
    desk.do("map")
    said = words(stage)
    assert "LB | RB" in said and "Left stick: move the zone" in said and "Right stick: turn, size" in said
    player.press("X")
    assert "Left stick: move the corner" in words(stage)
    player.press("RIGHTSHOULDER")
    assert "Left stick: move the zone" in words(stage), "there is no path yet"
    desk.map.focus = to(desk.map.buttons, "Path")
    player.press("DPAD_UP")
    assert "Left stick: move the path" in words(stage)
    player.press("X")
    assert "Left stick: move the point" in words(stage)
    player.press("RIGHTSHOULDER")
    said = words(stage)
    assert "Left stick" not in said and "LT, RT: another visual" in said
    player.press("RIGHTSHOULDER")
    said = words(stage)
    assert "Left stick" not in said and "Step back | Undo" in said and "Step on | Redo" in said
    player.press("BACK")
    assert stage.studio.blackout and desk.open == "map"


def test_a_path_is_called_by_its_name(stage, player):
    desk, plans = player.desk, stage.studio.plans
    desk.do("map")
    desk.map.page = 1
    desk.map.focus = to(desk.map.buttons, "Path", "None")
    for name in "Line", "Circle", "Square", "Figure 8", "Wave":
        player.press("DPAD_UP")
        assert desk.map.buttons[desk.map.focus].value() == name
        zone = plans.mapping.zones[0]
        assert paths.name_of(tuple((x + 0.1, y - 0.05) for x, y in zone.path)) == name, "wherever it is"
    desk.map.add_stop()
    assert desk.map.buttons[desk.map.focus].value() == "6 points"


def test_an_effect_that_was_added_is_the_chosen_one(stage, player):
    desk = player.desk
    desk.do("effects")
    stage.run(0.1)
    said = words(stage)
    assert "X: on, off" not in said and "order" not in said and "Right stick: turn" not in said, "there is no effect yet"
    player.press("A", "A", "B")
    effect = stage.studio.plans.mapping.effects_of("")[0]
    assert desk.effects.row.key == effect.id and "X: on, off" in words(stage) and "Right stick: turn" in words(stage)
    player.press("X")
    assert "| Off" in words(stage) and not stage.studio.plans.mapping.effects_of("")[0].on


def test_the_keys_say_how_to_get_out_and_what_was_not_found(stage, player):
    desk = player.desk
    player.press("START")
    desk.do("list")
    player.pull("TRIGGERLEFT")
    said = words(stage)
    assert desk.open == "keys" and "Y: large letters" in said and "B: cancel" in said
    player.press("Y")
    assert "Y: small letters" in words(stage)
    for letter in "qxq":
        desk.keys.type(letter)
    stage.run(0.5)
    with watched(stage.gfx) as boxes:
        stage.run(1 / 60)
    assert next(box for box in boxes if box.whole == "Nothing found").bottom < 720 - desk.keys.high, "above the keys"
    desk.open = ""
    desk.do("number")
    said = words(stage)
    assert "X: delete" in said and "B: cancel" in said and "comes here" in said


def test_the_shoulders_lead_on_from_the_keys_for_a_word(stage, player):
    desk = player.desk
    player.press("START")
    desk.do("map")
    desk.map.focus = to(desk.map.buttons, "New shape")
    player.press("A", "LEFTSHOULDER")
    assert desk.open == "keys" and desk.keys.title == "Type a word"
    player.press("LEFTSHOULDER")
    assert desk.open == "shapes" and desk.shapes.page == 2
    player.press("RIGHTSHOULDER", "RIGHTSHOULDER")
    assert desk.open == "shapes" and desk.shapes.page == 0


def test_the_line_of_a_ready_show_comes_back_and_its_words_begin_with_the_name(stage, player):
    desk, studio = player.desk, stage.studio
    player.press("START")
    studio.shows.start("wedding", {})
    desk.do("ready")
    said = words(stage)
    assert desk.ready.page == "strip" and "opens the line again" in said and "All shows" in said
    player.press("DPAD_RIGHT")
    assert "RT does that too while no menu is open" in words(stage)
    desk.ready.row = [what for what, *_ in desk.ready._buttons()].index("words")
    player.press("A")
    assert desk.ready.page == "card" and desk.ready.row == 1 and list(desk.ready._rows())[1][2] == "Empty"
    player.press("B")
    assert desk.ready.page == "wall"
    player.press("B")
    assert not desk.open


# -- looks ----------------------------------------------------------------------------------------
def test_rude_names_have_stars_wherever_they_are_shown(stage, player):
    lights, library = stage.show.lights, stage.show.lights.library
    number = lights.picture.id
    with library._lock:
        library._base.execute("UPDATE pictures SET name = 'Bowel pr Whore 2 - grapes' WHERE id = ?", (number,))
    clean = "Bowel pr *** 2 - grapes"
    library.judge(number, liked=True)
    assert library.name(number) == library.picture(number).name == clean
    assert library.search("whore")[0][0]["name"] == clean, "it can still be found"
    assert library.favorites(5)[0][2] == clean
    for name in "Peacock Analyzer", "Class Assassin", "Shitake", "Grapes of Scunthorpe Drapes":
        assert (polite(name) == name) is (name not in ("Shitake", "Grapes of Scunthorpe Drapes")), "rather one too many"


def test_the_strip_of_the_editor_covers_the_shapes_as_little_as_it_can(stage, player):
    desk, plans = player.desk, stage.studio.plans

    def at(*heights):
        plans.change(replace(plans.mapping, zones=tuple(Zone(f"z{number}", "Zone", points=((0.3, y - 0.1), (0.5, y - 0.1), (0.5, y + 0.1), (0.3, y + 0.1)), layers=("l1",)) for number, y in enumerate(heights))))
        desk.map.number = "z0"
        stage.run(0.05)
        return desk.map.top
    desk.do("map")
    assert at(0.85) == 0 and at(0.15) > 500
    assert at(0.5, 0.85, 0.85) == 0, "the others count as well"
    desk.map.page = 1
    plans.change(sent(plans.mapping, "z0", "circle"))
    stage.run(0.05)
    plans.change(replace(plans.mapping, zones=(replace(plans.mapping.zones[0], path=((0.4, 0.9), (0.6, 0.9))), Zone("z1", "Zone", points=((0.1, 0.05), (0.3, 0.05), (0.3, 0.2), (0.1, 0.2)), layers=("l1",)))))
    stage.run(0.05)
    assert desk.map.top == 0, "the path is what somebody works on"
    desk.map.page = 0
    desk.map._other_zone(1)
    stage.run(0.05)
    assert desk.map.top > 500, "another page or another shape decides again"


def test_the_name_of_an_input_is_not_cut(stage, player, monkeypatch):
    desk = player.desk
    sound = Input("x", "USB Audio Interface Analog Stereo", "line")
    monkeypatch.setattr(stage.show.lights.ears, "found", [sound])
    monkeypatch.setattr(stage.show.lights.ears, "source", SimpleNamespace(input=sound))
    assert desk._input() in ("USB", "USB Audio")
    desk.focus = to(desk.buttons, "Sound")
    assert "The show follows USB Audio Interface Analog Stereo." in desk.buttons[desk.focus].about()


# -- small things ---------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", list(paths.READY))
def test_a_ready_path_keeps_the_shape_on_the_wall(kind):
    for x, y in (0.5, 0.5), (0.3, 0.7), (0.6, 0.4):
        mapping = sent(Mapping((Layer("l1", "Show"),), (Zone("z1", "Zone", points=((x - 0.1, y - 0.15), (x + 0.1, y - 0.15), (x + 0.1, y + 0.15), (x - 0.1, y + 0.15)), layers=("l1",)),)), "z1", kind)
        way = np.array(paths.track(mapping.zones[0].path, mapping.zones[0].way == "loop", mapping.zones[0].curved)[0]) / (1280, 720)
        assert way[:, 0].min() > 0.05 and way[:, 0].max() < 0.95 and way[:, 1].min() > 0.1 and way[:, 1].max() < 0.9, (kind, x, y)
        assert np.ptp(way, 0).max() > 0.12, "it is still a way to go"


def test_a_second_shape_stands_beside_the_first(stage, player):
    mapping = with_form(Mapping((Layer("l1", "Show"),), ()), {"shape": "figure", "figure": "star"})[0]
    for number in range(3):
        mapping = with_form(mapping, {"shape": "figure", "figure": "heart"} if number else {"shape": "rectangle"}, "z1")[0]
    boxes = [(np.min(zone.points, 0), np.max(zone.points, 0)) for zone in mapping.zones]
    for at, (low, high) in enumerate(boxes):
        assert low.min() >= 0 and high.max() <= 1
        for other_low, other_high in boxes[:at]:
            shared = np.prod(np.maximum(0, np.minimum(high, other_high) - np.maximum(low, other_low)))
            assert shared < 0.35 * np.prod(high - low)
    desk = player.desk
    player.type("m")
    desk.map.focus = to(desk.map.buttons, "New shape")
    assert "takes the place of the whole picture" in words(stage)
    player.type("n")
    desk.map.focus = to(desk.map.buttons, "New shape")
    assert "takes the place of the whole picture" not in words(stage)


def test_the_wall_of_shapes_opens_at_the_present_one(stage, player):
    desk = player.desk
    player.type("m")
    desk.map.sight.switch(True)
    for facts, page in ({"shape": "ellipse"}, 0), ({"shape": "figure", "figure": "cake"}, 1), ({"shape": "text", "text": "G"}, 2), ({"shape": "text", "text": "HEY"}, 2):
        desk.map._form(facts)
        desk.map._pick_shape()
        assert desk.shapes.page == page and (shapepicker.PAGES[page][1][desk.shapes.spot] == facts or facts.get("text") == "HEY")
        desk.close_menu()


def test_up_means_longer_everywhere(stage, player):
    desk, plans = player.desk, stage.studio.plans
    desk.do("map")
    desk.map.page = 1
    desk.map._other_path(1)
    desk.map.focus = to(desk.map.buttons, "Once around")
    before = plans.mapping.zones[0].lap
    player.press("DPAD_UP")
    assert plans.mapping.zones[0].lap > before


def test_a_visual_stays_for_its_whole_time_after_hold(stage, player):
    lights, studio = stage.show.lights, stage.studio
    studio.apply({"show_order": "one", "show_seconds": 5})
    stage.run(12)
    first = lights.picture.id
    studio.apply({"show_order": "loop"})
    stage.run(4)
    assert lights.picture.id == first
    assert stage.run(6, until=lambda: lights.picture.id != first)


def test_a_ready_show_can_be_ended_after_a_change(stage, player):
    desk, studio = player.desk, stage.studio
    before = studio.plans.mapping
    for end in "line", "reset":
        studio.shows.start("wedding", {})
        desk.do("map")
        desk.map._set_zone(soft=0.5)
        desk.open = ""
        assert studio.shows.on() == "wedding", "it is still that show"
        if end == "line":
            desk.do("ready")
            desk.ready.row = [what for what, *_ in desk.ready._buttons()].index("end")
            player.press("A")
        else:
            studio.reset()
        assert not studio.shows.on() and studio.plans.mapping == before, end
