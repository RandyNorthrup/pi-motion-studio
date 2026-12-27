"""Fingers on a tablet with TouchOSC: what its layout sends, and what it gets back."""

import math
import random

import numpy as np
import pytest

from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W
from motion_studio.lightshow import shapes
from motion_studio.lightshow.mapping import Mapping, Zone
from motion_studio.lightshow.osc import Osc, message, unpack
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.lightshow.tablets import CHOSEN, FINGERS, LOST

REACH = 0.03


def box(left, top, right, bottom):
    return shapes.rectangle(left / W, top / H, right / W, bottom / H)


class Device:
    """A tablet at a cable, which is the shortest way. Places are points of the projection."""

    def __init__(self, studio, name="iPad"):
        self.studio, self.name, self.heard, self.zone, self.order, self.fingers = studio, name, [], 0, 0, {}
        self.server, self.now = studio.sync.osc, 100.0
        self.server.plug(name, lambda packet: self.heard.extend(unpack(packet)))
        self.send("/hello", 0)
        self.heard.clear()

    def send(self, address, *values):
        self.server.read(message(address, *values), self.name, None, self.now)

    def touch(self, after=0.02, **places):
        """Where fingers are now: ``f1=(x, y)``, or None for one that is gone."""
        for name, place in places.items():
            self.fingers.pop(int(name[1:]), None) if place is None else self.fingers.update({int(name[1:]): place})
        self.now += after
        self.order += 1
        self.send(FINGERS, self.order, self.zone, REACH, *(value for number, (x, y) in self.fingers.items() for value in (number, x / W, y / H)))
        for address, values in self.heard:
            if address == CHOSEN:
                self.zone = values[0]

    def drag(self, steps=8, **places):
        start = {name: self.fingers[int(name[1:])] for name in places}
        for step in range(1, steps + 1):
            self.touch(**{name: tuple(a + (b - a) * step / steps for a, b in zip(start[name], end, strict=True)) for name, end in places.items()})

    def told(self, address):
        """The last that it has heard of something."""
        return next((values for one, values in reversed(self.heard) if one == address), None)

    def corners(self, number):
        return np.array(self.told(f"/zone/{number}/points")).reshape(-1, 2) * (W, H)


@pytest.fixture()
def studio(studio):
    studio.sync = Sync(studio, network=False)
    studio.sync.osc.mode = "paired"
    studio.plans.change(Mapping(zones=(Zone("z1", "Everything", layers=("l1",)), Zone("z2", "Door", points=box(200, 200, 440, 440), layers=("l1",)),
                                       Zone("z3", "Lamp", points=box(800, 200, 1000, 400), layers=("l1",)))))
    yield studio
    studio.sync.close()


@pytest.fixture()
def tablet(studio):
    return Device(studio)


def corners(studio, number):
    return shapes.pixels(studio.plans.mapping.zone(number).points)


def near(points, wanted, most):
    return all(math.dist(point, want) <= most for point, want in zip(points, wanted, strict=True))


def test_two_fingers_move_turn_and_size_a_shape_and_the_tablet_sees_it_at_once(studio, tablet):
    tablet.touch(f1=(300, 320))
    assert tablet.zone == 2, "the shape under the finger is the one with handles now"
    tablet.touch(f2=(340, 320))
    tablet.drag(f1=(400, 240), f2=(400, 320))
    now = corners(studio, "z2")
    assert math.dist(*now[:2]) == pytest.approx(480, abs=1) and near([now.mean(0)], [(400, 280)], 1)
    np.testing.assert_allclose(tablet.corners(2), now, atol=0.05)
    tablet.touch(f1=None, f2=None)
    studio.plans.undo()
    assert near(corners(studio, "z2"), ((200, 200), (440, 200), (440, 440), (200, 440)), 0.01), "all of it is one step back"


def test_each_finger_has_its_own_corner(studio, tablet):
    tablet.zone = 2
    tablet.touch(f1=(205, 195), f2=(440, 200), f3=(436, 444), f4=(200, 440))
    tablet.drag(f1=(150, 150), f2=(500, 180), f3=(520, 500), f4=(140, 480))
    tablet.touch(f1=None, f2=None, f3=None, f4=None)
    assert near(corners(studio, "z2"), ((150, 150), (500, 180), (520, 500), (140, 480)), 20)
    assert studio.pointing[0] == "z2", "the wall shows what somebody means"


def test_two_hands_move_two_shapes(studio, tablet):
    tablet.touch(f1=(320, 320), f2=(900, 300))
    tablet.drag(f1=(320, 420), f2=(1000, 300))
    assert near(corners(studio, "z2")[:1], [(200, 300)], 12) and near(corners(studio, "z3")[:1], [(900, 200)], 12)
    assert tablet.told("/zone/2/points") and tablet.told("/zone/3/points")


def test_a_tap_chooses_and_the_buttons_do_too(studio, tablet):
    before = studio.plans.mapping
    tablet.touch(f1=(900, 300))
    tablet.touch(f1=None)
    assert tablet.zone == 3 and studio.plans.mapping == before
    tablet.send(CHOSEN, 2)
    tablet.zone = 2
    assert studio.pointing[:2] == ("z2", None)
    tablet.touch(f2=(600, 600), f3=(700, 600))
    tablet.drag(f2=(600, 640), f3=(700, 640))
    assert near(corners(studio, "z2")[:1], [(200, 240)], 0.1), "two fingers beside everything have the chosen shape"


def test_messages_that_are_late_or_lost_do_no_harm(studio, tablet):
    tablet.touch(f1=(320, 320))
    tablet.drag(f1=(420, 320))
    before = studio.plans.mapping
    tablet.now += 0.02
    tablet.send(FINGERS, tablet.order - 3, 2, REACH, 1, 0.1, 0.1)
    assert studio.plans.mapping == before, "one that was overtaken"
    for broken in ((), (1,), (tablet.order + 1, 2, REACH, 1, 0.5), (tablet.order + 1, 2, REACH, "x", 0.5, 0.5), (tablet.order + 1, 2, math.nan), (tablet.order + 1, 2, REACH, *[1, 0.5, 0.5] * 11)):
        tablet.send(FINGERS, *broken)
    assert studio.plans.mapping == before
    tablet.fingers = {}
    tablet.touch(f2=(420, 320))         # the message about the end of the first finger got lost, and there is another one
    tablet.drag(f2=(420, 360))
    assert near(corners(studio, "z2")[:1], [(200 + 100 - 9.6, 240 - 9.6)], 0.5), "it begins where it is, and nothing jumps"


def test_a_device_that_goes_away_holds_nothing(studio, tablet):
    tablet.touch(f1=(320, 320))
    tablet.drag(f1=(420, 320))
    server = studio.sync.osc
    server.tablets.tick(tablet.now + LOST + 0.1)
    assert not server.tablets.known["iPad"].grasp.busy
    before = studio.plans.mapping
    tablet.now += 3
    tablet.order = 0                    # the layout was opened again and counts from the beginning
    tablet.touch(f1=(600, 600))
    assert studio.plans.mapping == before
    server.unplug("iPad")
    server.tablets.forget(server.clients)
    assert not server.tablets.known


def test_two_tablets_do_not_disturb_each_other(studio, tablet):
    other = Device(studio, "iPhone")
    tablet.touch(f1=(320, 320))
    other.touch(f1=(900, 300))
    assert (tablet.zone, other.zone) == (2, 3)
    for step in range(1, 9):
        tablet.touch(f1=(320, 320 + step * 10))
        other.touch(f1=(900, 300 + step * 10))
    assert near(corners(studio, "z2")[:1], [(200, 280)], 12) and near(corners(studio, "z3")[:1], [(800, 280)], 12)


def test_corners_follow_when_something_is_moved_elsewhere(studio, tablet):
    server, board = studio.sync.osc, studio.board
    assert board.points() is board.points(), "or else everybody would look through all of it all the time"
    tablet.send("/hello", 1)
    for _ in range(40):
        tablet.now += 0.1
        server._feed_back(tablet.now)
    assert tablet.corners(2).tolist() == pytest.approx(corners(studio, "z2")) and tablet.told("/zone/4/points") == []
    tablet.heard.clear()
    studio.plans.change(studio.plans.mapping.with_zone("z3", points=box(700, 100, 900, 300)))
    tablet.now += 0.1
    server._feed_back(tablet.now)
    np.testing.assert_allclose(tablet.corners(3)[0], (700, 100), atol=0.01)
    studio.plans.change(Mapping(zones=studio.plans.mapping.zones[:2]))
    tablet.now += 0.1
    server._feed_back(tablet.now)
    assert tablet.told("/zone/3/points") == []


def test_a_finger_switches_the_mapping_on_unless_this_tablet_has_switched_it_off(studio, tablet):
    plans, other = studio.plans, Device(studio, "iPhone")
    other.send("/mapping/on", 0)
    tablet.touch(f1=(320, 320))
    assert not plans.on, "nothing has moved yet"
    tablet.drag(f1=(420, 320))
    assert plans.on
    tablet.send("/mapping/on", 0)
    tablet.drag(f1=(460, 320))
    tablet.touch(f1=None)
    tablet.touch(f2=(900, 300))
    before = plans.mapping
    tablet.drag(f2=(900, 360))
    assert not plans.on and plans.mapping != before
    other.touch(f1=(900, 360))
    other.drag(f1=(900, 300))
    assert not plans.on, "both have switched it off"
    other.send("/mapping/on", 1)
    plans.switch(False)
    other.touch(f1=None)
    other.touch(f1=(900, 300))
    other.drag(f1=(900, 360))
    assert plans.on


def test_without_a_mapping_nobody_listens_to_fingers(studio):
    server = Osc(None, studio.parameters, None, mode="open")
    server.read(message(FINGERS, 1, 1, REACH, 1, 0.5, 0.5), "10.0.0.5", 9000, 1.0)


def test_whatever_fingers_do_the_mapping_stays_one_that_can_be_saved(studio, tablet):
    rng = random.Random(5)
    for _ in range(600):
        number = rng.randint(1, 4)
        place = None if number in tablet.fingers and rng.random() < 0.15 else (rng.uniform(-100, W + 100), rng.uniform(-100, H + 100))
        tablet.touch(**{f"f{number}": place})
    for zone in studio.plans.mapping.zones:
        assert Zone.read({**vars(zone)}) == zone
