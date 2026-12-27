"""The projection as somebody meets it who has never seen it, with a controller, a finger or a keyboard: nothing ends in the dark, and what a hint says is true."""

from dataclasses import replace
import time

import numpy as np
import pygame
import pytest

from layout import watched
from motion_studio import overlays
from motion_studio.lightshow import shapes
from motion_studio.lightshow.effects import GROUPS
from motion_studio.lightshow.mapdesk import LAYERS
from motion_studio.lightshow.mapping import WHOLE, Content, Layer, Mapping, Zone, sent, with_form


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
    assert desk.open == "bar" and words(stage).count("<") == words(stage).count(">") == sum(bool(button.change) for button in desk.buttons)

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
    player.desk.do("bar")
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
