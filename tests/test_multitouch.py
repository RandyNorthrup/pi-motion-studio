"""Several fingers on the shapes at the projection itself."""

from dataclasses import asdict

import numpy as np
import pygame
import pytest

from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W
from motion_studio.lightshow import grasp, shapes
from motion_studio.lightshow.mapdesk import FOUND, MOVEMENT, ROW, ZONES
from motion_studio.lightshow.mapping import Mapping, Zone


def box(left, top, right, bottom):
    """A shape by the points of its edges."""
    return shapes.rectangle(left / W, top / H, right / W, bottom / H)


@pytest.fixture()
def plans(stage, player):
    """Two shapes on one that covers everything, and the editor is open."""
    plans = stage.studio.plans
    plans.change(Mapping(zones=(Zone("z1", "Everything", layers=("l1",)), Zone("z2", "Door", points=box(200, 200, 400, 400), layers=("l1",)),
                                Zone("z3", "Star", "figure", box(800, 200, 1000, 400), figure="star", layers=("l1",)))))
    plans.switch(True)
    player.desk.map.number = "z2"
    player.desk.do("map")
    stage.run(0.05)
    return plans


def corners(plans, number):
    return shapes.pixels(plans.mapping.zone(number).points)


def fingers(stage, player, *places, steps=6):
    """Fingers 1, 2 and so on go to places all at once, over some frames. None: that one stays as it is."""
    begin = {number: player.fingers.get(number) for number, _ in enumerate(places, 1)}
    for step in range(1, steps + 1):
        for number, place in enumerate(places, 1):
            if place is None:
                continue
            old = begin[number] or place
            player.finger(number, *(a + (b - a) * step / steps for a, b in zip(old, place, strict=True)))
        stage.run(1 / 60)


def lift(stage, player, *numbers):
    for number in numbers or list(player.fingers):
        player.finger(number)
    stage.run(1 / 60)


def test_two_fingers_move_size_and_turn_a_shape_at_once(stage, player, plans):
    fingers(stage, player, (250, 300), (350, 300))
    fingers(stage, player, (500, 200), (500, 400))
    lift(stage, player)
    now = corners(plans, "z2")
    turn = np.degrees(np.arctan2(*(now[1] - now[0])[::-1]))
    assert np.hypot(*(now[1] - now[0])) == pytest.approx(400, abs=0.5), "twice as far apart, twice as large"
    assert turn == pytest.approx(90 - grasp.TWIST, abs=0.1)
    np.testing.assert_allclose(now.mean(0), (500, 300), atol=0.5)
    assert corners(plans, "z1").max() == W and len(plans._past.before) == 2, "one step for undo, after the one that made the shapes"
    plans.undo()
    np.testing.assert_allclose(corners(plans, "z2")[0], (200, 200))


def test_the_second_finger_may_be_beside_a_small_shape(stage, player, plans):
    fingers(stage, player, (300, 300))
    fingers(stage, player, None, (500, 300))
    fingers(stage, player, None, (700, 300))
    lift(stage, player)
    assert np.ptp(corners(plans, "z2"), 0) == pytest.approx((400, 400), abs=0.5)
    np.testing.assert_allclose(corners(plans, "z2").mean(0), (300, 300), atol=0.5, err_msg="it stays below the first finger")


def test_two_fingers_beside_everything_have_the_chosen_shape(stage, player, plans):
    fingers(stage, player, (500, 460), (600, 460))
    fingers(stage, player, (500, 500), (600, 500))
    lift(stage, player)
    np.testing.assert_allclose(corners(plans, "z2")[0], (200, 240), atol=0.02)
    assert corners(plans, "z1").tolist()[0] == [0, 0]


def test_each_finger_has_its_own_corner(stage, player, plans):
    fingers(stage, player, (200, 200), (400, 200), (400, 400), (200, 400))
    assert [grip.kind for grip in player.desk.map.grasp.hands.grips] == ["corner"] * 4
    fingers(stage, player, (150, 180), (460, 190), (440, 420), (170, 450))
    lift(stage, player)
    now = corners(plans, "z2")
    for corner, (start, end) in enumerate(zip(box(200, 200, 400, 400), ((150, 180), (460, 190), (440, 420), (170, 450)), strict=True)):
        far = np.hypot(*(np.array(end) - np.multiply(start, (W, H))))
        assert np.hypot(*(now[corner] - np.multiply(start, (W, H)))) == pytest.approx(far - grasp.SLACK, abs=0.05)
    assert len(plans._past.before) == 2


def test_two_people_move_two_shapes(stage, player, plans):
    fingers(stage, player, (300, 300), (900, 300))
    fingers(stage, player, (300, 400), (900, 250))
    lift(stage, player, 1)
    fingers(stage, player, None, (900, 200))
    lift(stage, player)
    assert corners(plans, "z2")[0].tolist() == pytest.approx([200, 300 - grasp.SLACK], abs=0.02)
    assert corners(plans, "z3")[0].tolist() == pytest.approx([800, 100 + grasp.SLACK], abs=0.02)
    assert player.desk.map.number == "z3"


def test_a_third_finger_and_a_change_of_fingers_make_nothing_jump(stage, player, plans):
    fingers(stage, player, (250, 300), (350, 300))
    fingers(stage, player, (240, 300), (360, 300))
    before = corners(plans, "z2")
    player.finger(3, 300, 380)
    stage.run(1 / 60)
    player.finger(3, 700, 100)
    stage.run(1 / 60)
    np.testing.assert_allclose(corners(plans, "z2"), before)
    lift(stage, player, 1)
    np.testing.assert_allclose(corners(plans, "z2"), before)
    player.finger(1, 900, 600)
    stage.run(1 / 60)
    np.testing.assert_allclose(corners(plans, "z2"), before)


def test_a_finger_that_got_lost_holds_nothing(stage, player, plans):
    player.finger(1, 300, 300)
    stage.run(1 / 60)
    player.fingers.clear()          # nobody tells that it is gone
    stage.run(9)
    player.finger(2, 300, 300)
    stage.run(1 / 60)
    player.finger(2, 340, 300)
    stage.run(1 / 60)
    lift(stage, player)
    assert corners(plans, "z2")[:, 0] == pytest.approx([232, 432, 432, 232], abs=0.02) and np.ptp(corners(plans, "z2")[:, 1]) == pytest.approx(200, abs=0.02)
    player.finger(1, 300, 300)
    stage.run(1 / 60)
    player.desk.close_menu()
    stage.run(1 / 60)
    assert not player.desk.map.grasp.busy
    player.finger(1, 600, 300)
    stage.run(1 / 60)
    assert corners(plans, "z2")[0][0] == pytest.approx(232, abs=0.02)


def test_a_shape_stops_before_it_breaks(stage, player, plans):
    fingers(stage, player, (200, 200))
    fingers(stage, player, (700, 700), steps=40)
    lift(stage, player)
    now = plans.mapping.zone("z2")
    assert shapes.convex(now.points) and shapes.pixels(now.points)[0].max() > 280, "a corner does not go through the opposite one"
    fingers(stage, player, (100, 300), (500, 300))
    fingers(stage, player, (299, 300), (301, 300))
    lift(stage, player)
    assert np.ptp(corners(plans, "z2"), 0).min() >= grasp.LEAST - 0.1
    fingers(stage, player, (250, 300), (260, 300))
    lift(stage, player)
    now = plans.mapping.zone("z2")
    assert Zone.read(asdict(now)) == now, "it can be saved and read again"


def test_a_tap_chooses_and_a_drag_beside_the_shapes_moves_nothing(stage, player, plans):
    desk = player.desk
    before = plans.mapping
    fingers(stage, player, (600, 500))
    fingers(stage, player, (700, 300))
    lift(stage, player)
    assert plans.mapping == before and desk.map.number == "z2", "the one that covers everything is only the ground for the others"
    player.tap(900, 300)
    assert desk.map.number == "z3" and plans.mapping == before
    player.tap(600, 100)
    assert desk.map.number == "z1", "but it can be chosen"
    player.tap(801, 203)
    assert desk.map.number == "z1" or desk.map.corner is None
    player.desk.map.number = "z2"
    player.tap(203, 203)
    assert desk.map.corner == 0
    player.tap(600, 100)
    assert desk.map.corner is None


def test_fingers_bend_the_path_of_a_shape(stage, player, plans):
    path = tuple((x / W, y / H) for x, y in ((300, 300), (600, 300), (600, 500)))
    plans.change(plans.mapping.with_zone("z2", path=path))
    player.desk.map.page = MOVEMENT
    stage.run(1 / 60)
    fingers(stage, player, (600, 300), (600, 500))
    fingers(stage, player, (700, 300), (500, 500))
    lift(stage, player)
    now = shapes.pixels(plans.mapping.zone("z2").path)
    np.testing.assert_allclose(now, ((300, 300), (700 - grasp.SLACK, 300), (500 + grasp.SLACK, 500)), atol=0.01)
    np.testing.assert_allclose(corners(plans, "z2")[0], (200, 200))
    fingers(stage, player, (300, 300))
    fingers(stage, player, (300, 200))
    lift(stage, player)
    np.testing.assert_allclose(corners(plans, "z2")[0], (200, 100 + grasp.SLACK), atol=0.02, err_msg="the first point takes the shape along")
    size = np.ptp(corners(plans, "z2"), 0)
    fingers(stage, player, (250, 350), (850, 450))
    fingers(stage, player, (250, 350), (550, 400))
    lift(stage, player)
    np.testing.assert_allclose(np.ptp(corners(plans, "z2"), 0), size, atol=0.02, err_msg="two fingers size the path, and the shape stays as it is")
    assert np.ptp(shapes.pixels(plans.mapping.zone("z2").path), 0)[0] == pytest.approx((400 - grasp.SLACK) / 2, abs=0.5)


def test_a_tap_beside_everything_adds_a_point_to_the_path(stage, player, plans):
    plans.change(Mapping(zones=(Zone("z2", "Door", points=box(200, 200, 400, 400), layers=("l1",), path=((0.3, 0.3), (0.6, 0.3))),)))
    player.desk.map.page = MOVEMENT
    stage.run(1 / 60)
    player.tap(700, 450)
    assert plans.mapping.zone("z2").path[2] == pytest.approx((700 / W, 450 / H), abs=1e-4) and player.desk.map.stop == 2


def test_fingers_on_the_strip_and_on_what_a_camera_found_press_as_before(stage, player, plans):
    desk = player.desk
    captions = [button.caption for button in desk.map.buttons]
    before = plans.mapping
    player.finger(1, desk.map._at(captions.index("Turn")), desk.map.top + ROW)
    player.finger(2, 300, desk.map.top + ROW)
    stage.run(0.05)
    lift(stage, player)
    assert plans.mapping.zone("z2").turn == 1 and plans.mapping.with_zone("z2", turn=0) == before
    desk.map.offers, desk.map.page = [Zone("offer", points=box(500, 200, 700, 400))], FOUND
    player.tap(600, 300)
    assert desk.map.taken == {0} and not desk.map.grasp.busy
    desk.map._discard()
    assert desk.map.page == ZONES


def test_the_mouse_of_a_desktop_that_repeats_a_finger_does_not_count(stage, player, plans):
    player.finger(1, 300, 300)
    player.send(pygame.MOUSEBUTTONDOWN, pos=(300, 300), button=1, touch=True)
    player.finger(1, 340, 300)
    player.send(pygame.MOUSEMOTION, pos=(340, 300), rel=(40, 0), buttons=(1, 0, 0), touch=True)
    stage.run(1 / 60)
    lift(stage, player)
    assert corners(plans, "z2")[0][0] == pytest.approx(240 - grasp.SLACK, abs=0.02)


def test_everything_in_a_hand_shows_its_handles(stage, player, plans, monkeypatch):
    drawn = []
    monkeypatch.setattr(player.desk.map, "_handle", lambda x, y, color, alpha, size=22: drawn.append((round(x), round(y), size)))
    fingers(stage, player, (200, 200), (400, 400), (900, 300))
    drawn.clear()
    fingers(stage, player, (180, 180), (420, 420), (920, 300), steps=1)
    held = {place for *place, size in map(list, drawn) if size == 30 for place in [tuple(place)]}
    assert len(held) == 2 and len({(x, y) for x, y, _ in drawn if x > 700}) >= 4, "two corners in hands, and the handles of the other shape"


def test_a_change_in_the_editor_switches_the_mapping_on_unless_somebody_has_switched_it_off_there(stage, player, plans):
    editor = player.desk.map
    changes = (lambda: (fingers(stage, player, (250, 300)), fingers(stage, player, (300, 330)), lift(stage, player)),
               lambda: player.type("d", "d"), lambda: editor.new())
    for change in changes:
        plans.switch(False)     # with the page on a phone
        stage.studio.set_toast("")
        before = plans.mapping
        change()
        assert plans.on and plans.mapping != before and stage.studio.toast[0] == "Mapping is on"
    button = next(button for _, buttons in editor.pages for button in buttons if button.caption == "Mapping")
    button.press()
    assert not plans.on and button.value() == "Off"
    for change in changes[:2]:
        before = plans.mapping
        change()
        assert not plans.on and plans.mapping != before
    changes[2]()
    assert plans.on and stage.studio.toast[0] == "Mapping is on", "but whoever adds a shape wants to see it"
    button.press()
    player.desk.close_menu()
    player.desk.do("map")
    assert plans.on and button.value() == "On" and not editor.sight.stays_off
