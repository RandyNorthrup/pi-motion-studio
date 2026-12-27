"""What several fingers do with shapes: the arithmetic, and which finger has what in its hand.

``web/gestures.js`` is the same for the page. Both have to pass the examples in ``tests/gestures.json``.
Places are pairs of numbers in units that are as long across as down, such as points of the projection.
"""

from dataclasses import dataclass, field
import math

CLOSE = 12.0    # units: two fingers that are nearer than this at first tell nothing about a size or a direction
SOON = 0.5      # seconds in which a finger beside a shape and one on it belong together


def change(before, now, *, slack=0.0, least=0.0, most=math.inf, near=0.0):
    """What brings the old places of one or two fingers to the new ones: (a, b, x, y, turn), for ``carried``.

    Two fingers move, turn and size at once, around the point between them. ``slack`` are the degrees that they turn without meaning it,
    ``least`` and ``most`` the limits of the size, and ``near`` is the turn of the last time, so that it may go on after half a circle.
    """
    if len(before) < 2:
        (old, new), size, turn = (before[0], now[0]), 1.0, 0.0
    else:
        old, new = (tuple((first + second) / 2 for first, second in zip(*places, strict=True)) for places in (before, now))
        (across, down), (wide, high) = ([second - first for first, second in zip(*places, strict=True)] for places in (before, now))
        far = math.hypot(across, down)
        size = math.hypot(wide, high) / far if far >= CLOSE else 1.0
        turn = math.degrees(math.atan2(across * high - down * wide, across * wide + down * high)) if far >= CLOSE else 0.0
        turn += 360 * round((near - turn) / 360)
    size, meant = min(most, max(least, size)), math.copysign(max(0.0, abs(turn) - slack), turn)
    a, b = size * math.cos(math.radians(meant)), size * math.sin(math.radians(meant))
    return a, b, new[0] - a * old[0] + b * old[1], new[1] - b * old[0] - a * old[1], turn


def carried(how, places):
    """Where places are after a ``change``."""
    a, b, x, y, _ = how
    return [(a * across - b * down + x, b * across + a * down + y) for across, down in places]


@dataclass
class Finger:
    landed: tuple
    began: tuple            # where it was when what it has in its hand was the last time taken anew
    at: tuple
    when: float
    zones: tuple            # everything that was under it when it landed
    moved: bool = False


@dataclass
class Grip:
    """What one finger or two have in their hand. ``kind`` is corner, stop, zone, ground, or spare for a finger too many."""

    kind: str
    zone: str = ""
    place: int = -1                                 # which corner, or which point of the path
    fingers: list = field(default_factory=list)
    turn: float = 0.0                               # how far two fingers have turned until now
    alone: bool = True                              # whether there was never a second finger


class Hands:
    """All fingers on one surface. A shape is taken anew whenever a finger comes or goes, so that nothing jumps.

    ``rounds`` counts from the first finger to the last: that is one step for undo.
    """

    def __init__(self):
        self.fingers, self.grips, self.rounds, self.taken = {}, [], 0, {}       # taken: {zone: how many times it was taken anew}

    # -- fingers ---------------------------------------------------------------------------
    def down(self, number, at, now=0.0, *, zone="", zones=(), corner=None, stop=None, chosen=""):
        """A finger lands on a ``zone``, on one of its corners or on a point of its path, or on the empty ground. ``zones`` are all that lie there."""
        self.up(number)     # its end got lost
        if not self.fingers:
            self.rounds += 1
        kind, place = ("corner", corner) if corner is not None else ("stop", stop) if stop is not None else ("zone" if zone else "ground", -1)
        finger = Finger(tuple(at), tuple(at), tuple(at), now, tuple(zones))
        grip = self._joins(finger, kind, zone, place, chosen)
        if grip is None:
            grip = Grip(kind, zone, place)
            self.grips.append(grip)
        self.fingers[number] = finger
        grip.fingers.append(number)
        grip.alone = len(grip.fingers) == 1
        self._take(grip.zone)
        return grip

    def move(self, number, at, slack=0.0, *, whole=False):
        """A finger is somewhere else. It only moves something once it is further away than ``slack``, and that much is left out so that nothing jumps.

        ``whole``: it counts afterwards, as with a mouse, which means the place that it points at.
        """
        finger = self.fingers.get(number)
        if finger is None:
            return
        finger.at, far = tuple(at), math.dist(at, finger.landed)
        if not finger.moved and far > slack:
            finger.moved = True
            if not whole and finger.began == finger.landed and len(self.of(number).fingers) == 1:
                finger.began = tuple(start + (end - start) * slack / far for start, end in zip(finger.landed, finger.at, strict=True))

    def up(self, number):
        """A finger is gone. Returns what it had, and whether it only tapped that."""
        finger, grip = self.fingers.pop(number, None), self.of(number)
        if grip is None:
            return None, False
        grip.fingers.remove(number)
        if not grip.fingers:
            self.grips.remove(grip)
        self._take(grip.zone)
        return grip, grip.alone and not finger.moved

    def give(self, grip, zone):
        """Fingers that had something else have all of this zone now."""
        self._whole(grip, zone)
        self._take(zone)

    def clear(self):
        self.fingers, self.grips = {}, []

    # -- what they have ------------------------------------------------------------------------
    def of(self, number):
        return next((grip for grip in self.grips if number in grip.fingers), None)

    def on(self, zone):
        """Everything that is in a hand of this zone, or of the ground."""
        return [grip for grip in self.grips if grip.zone == zone and grip.kind != "spare"]

    @property
    def zones(self):
        return list(dict.fromkeys(grip.zone for grip in self.grips if grip.zone))

    def change(self, grip, **limits):
        """What its fingers have done since it was taken, or None as long as that is nothing."""
        fingers = [self.fingers[number] for number in grip.fingers]
        if len(fingers) < 2 and not fingers[0].moved:
            return None
        how = change([finger.began for finger in fingers], [finger.at for finger in fingers], near=grip.turn, **limits)
        grip.turn = how[-1]
        return how

    # -- who gets what -----------------------------------------------------------------------------
    def _take(self, zone):
        """From here on it is moved from where it is now."""
        self.taken[zone] = self.taken.get(zone, 0) + 1
        for grip in self.on(zone):
            grip.turn = 0.0
            for number in grip.fingers:
                self.fingers[number].began = self.fingers[number].at

    def _whole(self, grip, zone):
        """Now it is all of the shape that is in the hand."""
        grip.kind, grip.zone, grip.place = "zone", zone, -1
        return grip

    def _joins(self, finger, kind, zone, place, chosen):
        """What the finger takes together with another one. None: something of its own."""
        spare = Grip("spare")
        single = [grip for grip in self.grips if len(grip.fingers) == 1 and grip.kind in ("zone", "corner", "stop")]
        steady = [grip for grip in single if grip.kind == "zone" or not self.fingers[grip.fingers[0]].moved]    # whoever pulls a corner is not disturbed
        mine = self.on(zone) if zone else []
        whole = next((grip for grip in mine if grip.kind == "zone"), None)
        if whole:
            return whole if whole in single else self._add(spare)
        if mine and (kind == "zone" or any((grip.kind, grip.place) == (kind, place) for grip in mine)):
            return self._whole(mine[0], zone) if len(mine) == 1 and mine[0] in steady else self._add(spare)
        if kind in ("zone", "ground"):
            for grip in steady:
                other = self.fingers[grip.fingers[0]]
                if not zone or zone in other.zones:         # beside the shape, or on something larger below it
                    return self._whole(grip, grip.zone)
                if zone == chosen and grip.zone in finger.zones and not other.moved:
                    return self._whole(grip, zone)
        ground = self.on("")
        if kind == "ground":
            return self._add(spare) if self.zones or ground and len(ground[0].fingers) > 1 else ground[0] if ground else None
        if ground and len(ground[0].fingers) > 1:
            return self._add(spare)
        if ground and zone == chosen and not (other := self.fingers[ground[0].fingers[0]]).moved and finger.when - other.when < SOON:
            return self._whole(ground[0], zone)
        return None

    def _add(self, grip):
        self.grips.append(grip)
        return grip
