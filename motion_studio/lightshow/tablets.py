"""Fingers on the picture of the projection that a control surface shows: the page Shapes of the TouchOSC layout.

A control of TouchOSC sends the place of one finger at most. The script of the layout sees all of them, and sends them together:
``/map/fingers``, a number that grows with each message, the number of the zone that has handles there, how much around a corner belongs
to it as a part of the width, and then for each finger its number and its place as parts of the projection. No fingers: all are gone.
In return the device gets the corners of what it moves, at once, and the number of the zone that it has chosen that way.
"""

import math
import time

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from .grasp import Grasp, Sight

FINGERS, CHOSEN, SWITCH = "/map/fingers", "/map/chosen", "/mapping/on"
MOST_FINGERS = 10
LOST = 1.0                      # seconds without a word until all fingers of a device are taken for gone. The layout speaks four times a second
OFTEN = 0.012                   # seconds between two changes for one device. Newer screens look for fingers more often than the projection has pictures
POINT = 2.5                     # seconds that the projection marks what somebody touches


def points_of(zones, most):
    """{address: the corners one after another} for so many zones. Nothing for those that are not there."""
    return {f"/zone/{number + 1}/points": tuple(value for point in zones[number].points for value in map(float, point)) if number < len(zones) else () for number in range(most)}


class _Tablet:
    def __init__(self, plans, name):
        self.grasp, self.sight = Grasp(plans, name), Sight(plans)
        self.zone, self.said = "", 0        # what is chosen on it, and the number in its last message
        self.order, self.heard, self.moved = 0, -LOST, -OFTEN
        self.corner = None


class Tablets:
    """All devices with fingers on them. Only the thread of the network looks here."""

    def __init__(self, studio):
        self.studio, self.plans, self.known = studio, studio.plans, {}

    def hear(self, name, address, values, now):
        """A message of a device. Returns what it has to know at once, as [(address, *values)], or None if this is not about fingers."""
        if address not in (FINGERS, CHOSEN, SWITCH):
            return None
        if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in values):
            return None if address == SWITCH else []
        tablet = self.known.get(name)
        if tablet is None:
            tablet = self.known[name] = _Tablet(self.plans, f"of {name}")
        if address == SWITCH:       # the table of parameters does what it says
            tablet.sight.stays_off = tablet.sight.stays_off if not values else not values[0]
            return None
        if address == CHOSEN:
            self._choose(tablet, int(values[0]) if values else 0)
            self._mark(tablet)
            return []
        order, number, reach, *places = values if len(values) >= 3 else (0, 0, 0)
        if len(values) < 3 or len(places) % 3 or len(places) > 3 * MOST_FINGERS or order <= tablet.order and now - tablet.heard < LOST:
            return []           # half of a message, or one that was overtaken on its way
        self.tick(now)
        tablet.order, tablet.heard = order, now
        if int(number) != tablet.said:
            self._choose(tablet, int(number))
        tablet.grasp.reach = min(200.0, max(20.0, reach * W))
        tablet.grasp.slack = tablet.grasp.reach / 4
        fingers = {int(finger): (min(2.0, max(-1.0, x)) * W, min(2.0, max(-1.0, y)) * H) for finger, x, y in zip(*[iter(places)] * 3, strict=True)}
        return self._feel(tablet, fingers, now)

    def tick(self, now):
        """Devices that have gone let everything go."""
        for tablet in self.known.values():
            if tablet.grasp.busy and now - tablet.heard >= LOST:
                tablet.grasp.apply()
                tablet.grasp.clear()

    def forget(self, names):
        """Only these devices are still there."""
        self.known = {name: tablet for name, tablet in self.known.items() if name in names}

    # -- one device ----------------------------------------------------------------------------------
    def _choose(self, tablet, number):
        zones = self.plans.mapping.zones
        tablet.said, tablet.zone, tablet.corner = number, zones[number - 1].id if 0 < number <= len(zones) else "", None

    def _feel(self, tablet, fingers, now):
        """Every finger has something of its own in its hand, see ``grasp``."""
        grasp, known, before = tablet.grasp, tablet.grasp.hands.fingers, self.plans.mapping
        fresh, gone = [number for number in fingers if number not in known], [number for number in known if number not in fingers]
        for number in known:
            if number in fingers:
                grasp.move(number, *fingers[number])
        for number in gone:
            finger = known[number]
            grip, tapped = grasp.up(number)
            if tapped and grip.kind in ("zone", "ground"):
                tablet.zone, tablet.corner = grasp.top(*finger.at) or tablet.zone, None
        for number in fresh:
            grip = grasp.down(number, *fingers[number], tablet.zone, now)
            if grip.zone:
                tablet.zone, tablet.corner = grip.zone, grip.place if grip.kind == "corner" else None
        if fresh or gone or now - tablet.moved >= OFTEN:
            tablet.moved = now
            grasp.apply()
        if self.plans.mapping is not before:
            tablet.sight.changed(grasp.gesture)
        self._mark(tablet)
        return self._answer(tablet)

    def _mark(self, tablet):
        """Show on the wall what somebody means. A zone that travels waits there meanwhile."""
        if tablet.zone:
            self.studio.pointing = tablet.zone, tablet.corner, time.monotonic() + POINT

    def _answer(self, tablet):
        zones = self.plans.mapping.zones
        numbers = {zone.id: number for number, zone in enumerate(zones, 1)}
        told = points_of(zones, len(zones)) if tablet.grasp.busy else {}
        answers = [(address, *told[address]) for zone in tablet.grasp.hands.zones if (address := f"/zone/{numbers.get(zone)}/points") in told]
        number = numbers.get(tablet.zone, 0)
        return answers + ([(CHOSEN, number)] if number and number != tablet.said else [])
