"""The projection as somebody meets it who has never seen it, with a controller, a finger or a keyboard: nothing ends in the dark, and what a hint says is true."""

from dataclasses import replace

import pytest

from layout import watched
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Zone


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
