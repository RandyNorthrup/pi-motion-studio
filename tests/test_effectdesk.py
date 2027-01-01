"""Working the effects and the crossfader at the projection, by controller, keyboard and mouse."""

from dataclasses import replace

import pygame
import pytest

from motion_studio.lightshow.drive import SOURCES
from motion_studio.lightshow.effectdesk import EDGE, FIRST, KEYS, MOST_ROWS, OTHER, STEP, TRACK, WIDE, EffectDesk
from motion_studio.lightshow.effects import GROUPS, KINDS, MOST, read_all
from motion_studio.lightshow.mapdesk import LAYERS
from motion_studio.lightshow.mapping import BLENDS, Layer, Zone


@pytest.fixture()
def effects(player, stage):
    """The column of the effects, just opened, with a mapping of one layer."""
    stage.studio.plans.switch(True)
    player.type("F4")
    assert player.desk.open == "effects"
    return player.desk.effects


def chain(stage, layer=""):
    return stage.studio.plans.mapping.effects_of(layer)


def go(player, page, label):
    """Go down to a row."""
    for _ in range(20):
        if page.row.label == label:
            return
        player.press("DPAD_DOWN")
    raise AssertionError(f"no {label}")


def test_a_controller_adds_an_effect_and_turns_its_knobs(effects, player, stage):
    go(player, effects, "Add an effect")
    player.press("A")
    assert effects.page == "add" and effects._titles()[1] == GROUPS[0]
    player.press("RIGHTSHOULDER")
    first = next(kind.title for kind in KINDS.values() if kind.group == GROUPS[1])
    assert effects.row.label == first == "Blur"
    player.press("A")
    assert [effect.kind for effect in chain(stage)] == ["blur"] and effects.page == "effect" and effects._titles()[1] == "Blur"
    go(player, effects, "Size")
    player.press("DPAD_RIGHT", "DPAD_RIGHT")
    assert chain(stage)[0].knobs == (0.45,)
    player.press("DPAD_LEFT", seconds=1.5)
    assert chain(stage)[0].knobs[0] < 0.2, "holding it repeats"
    player.press("X")
    assert not chain(stage)[0].on
    player.press("B")
    assert effects.page == "chain" and effects.row.label == "Blur" and player.desk.open == "effects"
    player.press("B")
    assert not player.desk.open and len(chain(stage)) == 1


def test_a_phone_only_shows_the_buttons_that_do_something(effects, player, stage):
    around = {"lb": "Layer before", "rb": "Next layer"}
    assert effects.useful() == {"a": "OK", "b": "Close", "y": "Undo", **around}, "there is no effect yet"
    for more in {}, {"lt": "Earlier", "rt": "Later"}:
        go(player, effects, "Add an effect")
        player.press("A")
        assert effects.useful() == {"a": "OK", "b": "None of them", "lb": "Page before", "rb": "Next page"}
        player.press("A")
        assert effects.page == "effect" and effects.useful() == {"a": "OK", "b": "Back", "x": "On, off", "y": "Undo", **more, **around}
        player.press("B")
    names = {"lb": "l1", "rb": "r1", "lt": "l2", "rt": "r2"}
    assert all(f"pad {names.get(button, button)}" in KEYS and len(words) <= 14 for button, words in effects.useful().items())


def test_the_picture_already_has_the_effect_that_is_chosen(effects, player, stage):
    plans = stage.studio.plans
    before, steps = plans.mapping, plans.state()["undo"]
    player.press("A")
    assert not chain(stage), "whoever only runs past an effect does not see it"
    stage.run(0.4)
    assert [effect.kind for effect in chain(stage)] == ["hue"]
    player.press("DPAD_DOWN")
    stage.run(0.4)
    assert [effect.kind for effect in chain(stage)] == ["levels"], "the one takes the place of the other"
    player.press("B")
    assert plans.mapping == before and plans.state()["undo"] == steps and not plans.state()["redo"] and effects.page == "chain", "as if nothing had been"


def test_an_effect_that_was_only_looked_at_never_stays(effects, player, stage):
    """Not after the menu has closed by itself, not after Live, and not if somebody else changes something meanwhile."""
    player.press("A")
    stage.run(0.4)
    assert chain(stage)
    stage.studio.apply({"live": True})
    stage.run(0.1)
    assert not player.desk.open and not chain(stage)
    stage.studio.apply({"live": False})
    player.type("F4")
    player.press("A")
    stage.run(0.4)
    stage.studio.plans.change(stage.studio.plans.mapping.with_layer("l1", opacity=0.5))
    player.press("START")
    assert not player.desk.open and not chain(stage) and stage.studio.plans.mapping.layers[0].opacity == 0.5


def test_a_knob_moves_by_itself(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "blur"}])))
    player.press("A")
    go(player, effects, "Size")
    player.press("A")
    assert effects.page == "knob" and [row.label for row in effects.rows] == ["Moved by", "Stays at"]
    player.press("DPAD_RIGHT")
    move = lambda: chain(stage)[0].move(1)  # noqa: E731
    assert move().source == "beat" and [row.label for row in effects.rows] == ["Moved by", "Movement", "Once around", "From", "To", "Starts ahead by"]
    go(player, effects, "Once around")
    player.press("DPAD_RIGHT")
    assert move().length == 8
    go(player, effects, "From")
    player.press("DPAD_RIGHT")
    assert move().low == 0.05
    go(player, effects, "Moved by")
    for _ in list(SOURCES)[1:]:
        player.press("A")
    assert move().source == "volume" and [row.label for row in effects.rows] == ["Moved by", "From", "To", "Falls back slowly"] and move().low == 0.05, "what was set stays"
    player.press("RIGHTSTICK")
    assert move() is None and "Nothing" in stage.studio.toast[0]


def test_the_right_stick_turns_a_knob_or_moves_a_place(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "ripple", "amount": 0.5}])))
    axes = player.desk.inputs.pads[7].axes
    axes[pygame.CONTROLLER_AXIS_RIGHTX] = 32767
    stage.run(0.5)
    assert 0.7 < chain(stage)[0].amount < 0.9 and not stage.show.lights.steer.turn, "it does not turn the picture"
    axes.clear()
    stage.run(1)
    player.press("A")
    go(player, effects, "Down")
    axes[pygame.CONTROLLER_AXIS_RIGHTX], axes[pygame.CONTROLLER_AXIS_RIGHTY] = -32768, 32767
    stage.run(0.5)
    axes.clear()
    x, y, *rest = chain(stage)[0].knobs
    assert x < 0.3 and y > 0.7 and tuple(rest) == (0.5, 0.4)
    player.press("Y")
    assert chain(stage)[0].knobs[:2] == (0.5, 0.5), "one push of the stick is one step"


def test_the_order_and_the_end_of_an_effect(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("l1", read_all([{"id": "e1", "kind": "blur"}, {"id": "e2", "kind": "hue"}])))
    player.press("RIGHTSHOULDER")
    assert effects.layer == "l1" and effects._titles()[1] == "Show"
    player.type("SLASH")
    assert [effect.kind for effect in chain(stage, "l1")] == ["hue", "blur"] and effects.row.label == "Blur", "the chosen one stays chosen"
    player.type("SLASH")
    assert effects.row.label == "Blur", "it is the last one already"
    player.press("A")
    go(player, effects, "Remove")
    player.press("A")
    assert [effect.kind for effect in chain(stage, "l1")] == ["hue"] and effects.page == "chain" and "Undo" in stage.studio.toast[0]
    player.press("Y")
    assert len(chain(stage, "l1")) == 2
    player.press("RIGHTSHOULDER")
    assert effects.layer == "", "after the last layer comes everything again"


def test_a_full_chain_says_so(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("", read_all([{"id": f"e{number}", "kind": "hue"} for number in range(MOST)])))
    assert "Add an effect" not in [row.label for row in effects.rows]
    player.type("n")
    assert effects.page == "chain" and "room for" in stage.studio.toast[0]


def test_the_layer_and_the_crossfader(effects, player, stage):
    studio, layer = stage.studio, lambda: stage.studio.plans.mapping.layers[0]
    player.press("RIGHTSHOULDER")
    go(player, effects, "Side")
    player.press("DPAD_RIGHT")
    assert layer().side == "a"
    go(player, effects, "Opacity")
    player.press("DPAD_LEFT")
    assert layer().opacity == 0.95
    player.press("A", "DPAD_RIGHT")
    assert layer().move.source == "beat"
    player.press("B")
    assert effects.row.label == "Opacity" and effects.row.value == "Beat: 0 to 100 %"
    player.press("RIGHTSTICK")
    assert layer().move is None
    go(player, effects, "Crossfader")
    player.press("DPAD_RIGHT", "DPAD_RIGHT")
    assert studio.mix == 10
    player.press("A")
    assert studio.mix_goal == 1
    player.press("RIGHTSTICK")
    assert studio.mix == 0 and studio.mix_goal is None
    go(player, effects, "By itself in")
    player.press("DPAD_RIGHT")
    assert studio.mix_seconds == 5


def test_without_a_mapping_only_everything_has_effects(player, stage):
    player.type("F4")
    effects = player.desk.effects
    player.press("RIGHTSHOULDER")
    assert not stage.studio.plans.on and effects.layer == "" and [row.label for row in effects.rows] == ["Add an effect", "Layers"]
    go(player, effects, "Layers")
    player.press("A")
    assert stage.studio.plans.on and effects.owners == ("", "l1")


def test_what_somebody_else_deletes_is_not_open_any_more(effects, player, stage):
    plans = stage.studio.plans
    plans.change(plans.mapping.with_effects("l1", read_all([{"id": "e1", "kind": "blur"}])))
    player.press("RIGHTSHOULDER", "A", "DPAD_DOWN", "A")
    assert effects.page == "knob"
    plans.change(plans.mapping.with_effects("l1", ()))
    stage.run(0.05)
    assert effects.page == "chain" and effects.layer == "l1"
    plans.switch(False)
    stage.run(0.05)
    assert effects.layer == ""


def test_the_mouse_pulls_a_fader(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "blur"}])))
    left = EDGE + WIDE - 6 - TRACK
    player.point(left + TRACK // 4, FIRST, click=1)
    assert chain(stage)[0].amount == pytest.approx(0.25, abs=0.01) and effects.page == "chain"
    player.point(left + TRACK // 2, FIRST + 100, rel=(40, 100), held=1)
    assert chain(stage)[0].amount == pytest.approx(0.5, abs=0.01), "it stays in the hand, wherever the pointer goes"
    player.send(pygame.MOUSEWHEEL, y=1)
    stage.run(0.05)
    player.point(EDGE + 60, FIRST, click=1)
    assert effects.page == "effect", "beside its fader, an effect opens"
    player.point(left + 60, FIRST, click=1)
    assert not chain(stage)[0].on
    player.point(900, 300, click=1)
    assert player.desk.open == "effects", "a click into the picture does nothing"
    player.point(900, 300, click=3)
    player.point(900, 300, click=3)
    assert not player.desk.open


def test_a_finger_works_the_effects(effects, player, stage):
    desk, left = player.desk, EDGE + WIDE - 6 - TRACK
    row = lambda label: next(y for row, y in effects._seen() if row.label == label)  # noqa: E731
    player.tap(EDGE + 60, row("Add an effect"))
    assert effects.page == "add"
    player.swipe(EDGE + 300, FIRST + 100, -200, 10)
    assert effects.group == 1 and effects.page == "add", "sideways are the other effects, and nothing was pressed"
    player.tap(EDGE + 60, FIRST)
    assert [effect.kind for effect in chain(stage)] == ["blur"] and effects.page == "effect"
    player.finger(1, left + TRACK / 4, row("Size"))
    stage.run(0.05)
    assert chain(stage)[0].knobs[0] == pytest.approx(0.25, abs=0.01), "a fader comes to the finger at once"
    player.finger(1, left + TRACK / 2, row("Size") + STEP)
    stage.run(0.05)
    player.finger(1, left + TRACK * 0.75, row("Size") + 2 * STEP)
    stage.run(0.05)
    assert chain(stage)[0].knobs[0] == pytest.approx(0.75, abs=0.01) and effects.row.label == "Size", "it stays in the hand on the way over other rows"
    player.finger(1)
    player.swipe(EDGE + 60, row("Size"), 0, 30)
    assert chain(stage)[0].knobs[0] == pytest.approx(0.75, abs=0.01) and effects.page == "effect", "beside the fader the finger does not pull it, and a little further it is no tap"
    player.tap(900, 300)
    assert effects.page == "chain" and desk.open == "effects", "the picture is the way back"
    player.tap(900, 300)
    assert not desk.open and len(chain(stage)) == 1


def test_a_finger_goes_through_more_rows_than_have_room(effects, player, stage):
    plans = stage.studio.plans
    plans.change(plans.mapping.with_effects("l1", read_all([{"id": f"e{number}", "kind": "hue"} for number in range(MOST)])).with_layer("l1", side="a"))
    player.swipe(EDGE + 300, FIRST + 200, -200, 0)
    assert effects.layer == "l1" and len(effects.rows) > MOST_ROWS and effects._seen()[0][0] is effects.rows[0]
    player.swipe(EDGE + 60, FIRST + 300, 0, -90)
    assert effects._seen()[0][0] is effects.rows[2] and effects.page == "chain"
    player.swipe(EDGE + 60, FIRST + 300, 20, -290, steps=5)
    assert effects._seen()[-1][0] is effects.rows[-1], "it ends with the last one"
    row = next(y for row, y in effects._seen() if row.key == "blend")
    player.tap(EDGE + WIDE - 20, row)
    assert plans.mapping.layers[0].blend == BLENDS[1]
    player.tap(EDGE + WIDE - TRACK + 20, row)
    assert plans.mapping.layers[0].blend == BLENDS[0], "at the left side of the value it goes back"
    player.point(EDGE + 60, FIRST + 3 * STEP)
    assert effects._seen()[-1][0] is effects.rows[-1] and effects.row is effects._seen()[3][0], "the rows stay where they are if the pointer chooses one"
    player.swipe(EDGE + 60, FIRST + 20, 0, 400, steps=20)
    assert effects._seen()[0][0] is effects.rows[0]


def test_the_column_fades_in_without_being_painted_again(player, stage, monkeypatch):
    painted, paint = [], EffectDesk._paint
    monkeypatch.setattr(EffectDesk, "_paint", lambda desk, *facts: (painted.append(facts), paint(desk, *facts)))
    player.type("F4")
    stage.run(0.3)
    assert player.desk.shown == 1 and len(painted) == 1


def test_the_column_gets_out_of_the_way(effects, player, stage):
    plans = stage.studio.plans
    left, right = (((x, 0.2), (x + 0.2, 0.2), (x + 0.2, 0.8), (x, 0.8)) for x in (0.05, 0.75))
    mapping = plans.mapping
    plans.change(replace(mapping, layers=(*mapping.layers, Layer("l2", "Drum")), zones=(Zone("z1", "Door", points=left, layers=("l1",)), Zone("z2", "Window", points=right, layers=("l2",)))))
    assert effects.left == EDGE
    player.press("RIGHTSHOULDER")
    assert effects.layer == "l1" and effects.left == EDGE + OTHER, "its light is on the left"
    go(player, effects, "Side")
    row = next(y for row, y in effects._seen() if row.key == "side")
    player.point(OTHER + EDGE + 60, row, click=1)
    assert plans.mapping.layers[0].side == "a"
    player.press("RIGHTSHOULDER")
    assert effects.layer == "l2" and effects.left == EDGE


def test_the_audience_never_sees_the_effects(player, stage):
    stage.studio.apply({"live": True})
    player.type("F4")
    player.desk.do("effects")
    assert not player.desk.open
    button = next(button for button in player.desk.buttons if button.caption == "Effects")
    assert button.value() == "Locked"
    stage.studio.apply({"live": False})
    player.type("F4")
    stage.studio.apply({"live": True})
    stage.run(0.05)
    assert not player.desk.open


def test_the_bar_counts_the_effects_that_work(player, stage):
    plans = stage.studio.plans
    button = next(button for button in player.desk.buttons if button.caption == "Effects")
    assert button.value() == "None"
    plans.change(plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "hue"}, {"id": "e2", "kind": "blur", "on": False}])).with_effects("l1", read_all([{"id": "e1", "kind": "blur"}])))
    assert button.value() == "1 on", "the layer has no zone while the mapping is off"
    plans.switch(True)
    assert button.value() == "2 on"


def test_the_help_leads_back_to_the_open_knob(effects, player, stage):
    stage.studio.plans.change(stage.studio.plans.mapping.with_effects("", read_all([{"id": "e1", "kind": "blur"}])))
    player.press("A", "GUIDE")
    assert player.desk.open == "help"
    player.press("A")
    assert player.desk.open == "effects" and effects.page == "effect"


def test_rows_are_only_made_again_after_a_change(effects, player, stage):
    rows = effects.rows
    stage.run(0.2)
    assert effects.rows is rows
    stage.studio.apply({"mix": 40})
    assert effects.rows is not rows


def test_every_way_to_mix_a_layer_explains_itself(player, stage):
    """The editor of the mapping knew only four of them, and ended with an error at the others."""
    player.type("m")
    editor = player.desk.map
    editor.page, editor.focus = LAYERS, [button.caption for button in editor.pages[LAYERS][1]].index("Mix")
    for _ in BLENDS:
        player.press("DPAD_UP")
        stage.run(0.05)
        name = stage.studio.plans.mapping.layers[0].blend
        assert editor.buttons[editor.focus].about().startswith(name.capitalize())
