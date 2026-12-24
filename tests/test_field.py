"""The interaction field that scenes ask where people are."""

import numpy as np
import pytest

from motion_studio.engine.field import SHARED, Field
from motion_studio.simulation import players
from motion_studio.stage import Room


def at(*points):
    x, y = np.array(points, np.float32).T
    return x, y


def test_people_are_felt_where_they_stand(person):
    field = Field()
    field.update(person(400, 300), None, 1 / 30)
    x, y = at((400, 300), (1000, 600))
    assert field.at(x, y).tolist() == [1.0, 0.0]
    assert field.hit(x, y, 40).tolist() == [1.0, 0.0]
    near = field.near(*at((400, 300), (490, 300), (1000, 600)))
    assert near[0] > near[1] > 0.05 and near[2] == 0
    assert field.covers(400, 300, 30) > 0.9 and field.covers(1000, 600, 30) == 0
    assert field.coverage == pytest.approx(np.pi * 60**2 / (1280 * 720), rel=0.1)


def test_push_points_away_from_a_person(person):
    field = Field()
    field.update(person(640, 360), None, 1 / 30)
    vx, vy = field.push(*at((560, 360), (720, 360), (640, 280), (640, 440)))
    assert vx[0] < -0.05 and vx[1] > 0.05 and abs(vy[:2]).max() < 0.02
    assert vy[2] < -0.05 and vy[3] > 0.05


@pytest.mark.parametrize("kind", [np.float32, np.float64, np.int64])
def test_a_small_touch_counts_all_around_the_middle_of_a_target(kind):
    target = np.array([640], kind), np.array([360], kind)
    for dx, dy, inside in ((0, 0, True), (56, 0, True), (-56, 0, True), (0, 56, True), (0, -56, True), (110, 110, False), (-110, -110, False)):
        field, mask = Field(), np.zeros((90, 160), np.uint8)
        column, row = (640 + dx) // 8, (360 + dy) // 8
        mask[row - 1:row + 2, column - 1:column + 2] = 255
        field.update(mask, None, 1 / 30)
        assert (field.hit(*target, 90)[0] > 0.5) == inside, (dx, dy)


def test_only_a_new_touch_is_a_hit(person):
    field, spot = Field(), at((400, 300))
    mask = person(400, 300)
    for _ in range(90):
        field.update(mask, None, 1 / 30)
    assert field.at(*spot)[0] == 1 and field.hit(*spot, 20)[0] < 0.05, "standing still must not count as stomping"
    for _ in range(60):
        field.update(np.zeros_like(mask), None, 1 / 30)
    field.update(mask, None, 1 / 30)
    assert field.hit(*spot, 20)[0] > 0.8


def test_people_disappear_soon_after_they_leave(person):
    field = Field()
    field.update(person(400, 300), None, 1 / 30)
    for _ in range(6):
        field.update(None, None, 1 / 30)
    assert field.occupied.max() < 0.05 < field.heat.max()
    assert field.coverage == 0


def test_flow_is_sampled_in_pixels_per_second():
    field, flow = Field(), np.zeros((36, 64, 2), np.float32)
    flow[:] = 420, -180
    field.update(np.full((90, 160), 255, np.uint8), flow, 1 / 30)
    vx, vy = field.velocity(*at((640, 360), (-500, 1e9)))
    assert vx == pytest.approx([420, 420]) and vy == pytest.approx([-180, -180])


def test_far_away_and_single_points_are_safe(person):
    field = Field()
    field.update(person(0, 0), None, 1 / 30)
    with np.errstate(all="raise"):
        assert field.at(np.float32(-1e12), np.float32(-1e12)) == 1
        assert field.hit(np.array([1e12], np.float32), np.array([1e12], np.float32), 30) == 0
    assert field.covers(-400, -400, 10) == 0


def test_a_field_travels_between_processes_unchanged(person):
    sender, receiver, record = Field(), Field(), np.zeros((), SHARED)
    _, _, flow = players(2, 3.0)
    sender.update(person(500, 200), flow, 1 / 30)
    sender.share(record)
    receiver.adopt(record)
    x, y = np.random.default_rng(1).uniform(0, 1280, (2, 300)).astype(np.float32)
    for question in ("at", "near"):
        assert np.array_equal(getattr(sender, question)(x, y), getattr(receiver, question)(x, y))
    assert np.array_equal(sender.push(x, y), receiver.push(x, y)) and np.array_equal(sender.hit(x, y, 30), receiver.hit(x, y, 30))
    assert (sender.coverage, sender.activity) == (receiver.coverage, receiver.activity)

    # Tracking stops. The shared record belongs to the other process and stays as it is.
    before = record.copy()
    for _ in range(60):
        receiver.fade(1 / 30)
    assert record == before
    assert receiver.at(x, y).max() < 1e-6 and not receiver.hit(x, y, 30).any() and receiver.coverage == 0


def test_room_knows_when_somebody_is_present(person):
    room = Room()
    room.field.update(person(400, 300), None, 0.1)
    for _ in range(10):
        room.advance(0.1)
    assert room.present == pytest.approx(1) and room.absent == 0
    room.field.update(None, None, 0.1)
    room.advance(1.0)
    assert room.present > 0, "a short gap in tracking is not a departure"
    room.advance(1.0)
    assert room.present == 0 and room.absent == pytest.approx(2)
