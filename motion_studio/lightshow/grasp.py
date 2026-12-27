"""Fingers on the shapes of a mapping, at the projection itself or on a tablet with a picture of it.

``gestures`` knows which finger has what in its hand and how far it went. Here that becomes a changed mapping: one change for everything
that all fingers have moved since the last look. Places are points of the projection.
"""

from dataclasses import replace
import math

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W
from . import forms, shapes
from .gestures import Hands, carried
from .mapping import FAR

REACH = 30              # points around a corner that belong to it
SLACK = 8               # points that a finger may move while it only taps
TWIST = 5               # degrees that two fingers turn without meaning it
LEAST = 24              # points: no shape becomes thinner than this between two fingers
STAYS = 0.25            # which share of a shape stays on the stage, so that nobody loses it


_TURN = np.linspace(0, 2 * np.pi, 48, endpoint=False)
ROUND = np.stack((0.5 + np.cos(_TURN) / 2, 0.5 + np.sin(_TURN) / 2), 1)     # the outline of an ellipse in the unit square


def outlines(zone):
    """The closed lines around what is lit in a zone, in points of the display."""
    points = shapes.pixels(zone.points)
    if zone.shape in ("figure", "text"):
        return forms.placed(zone)
    if zone.shape != "ellipse":
        return [points]
    return [shapes.through(shapes.perspective(points), ROUND)]


def inside(points, x, y):
    """Whether an outline surrounds a place."""
    around = False
    for (x1, y1), (x2, y2) in zip(points, np.roll(points, 1, 0), strict=True):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            around = not around
    return around


def hit(zone, x, y):
    """Whether somebody means this zone. Letters and ready shapes can be taken anywhere between their corners, because they have holes and thin parts."""
    return inside(shapes.pixels(zone.points) if zone.shape in ("figure", "text") else outlines(zone)[0], x, y)


def stands(shape, points):
    """Whether corners can stay like this: a shape that a projector can show, and not too far outside."""
    points = np.asarray(points)
    good = shapes.convex(points) if shape != "polygon" else not shapes.crossing(points) and abs(shapes.area(points)) > 1e-4
    return bool(good and points.min() >= -FAR and points.max() <= 1 + FAR)


def leaves(before, after):
    """Whether a shape goes so far beyond the edge that hardly anything of it is left. One that is there already may come back."""
    left = shapes.on_stage(after)
    return left < STAYS and left < shapes.on_stage(before)


def nearest(points, x, y, reach):
    """(how far, which) of the point that is close enough to be meant, or None."""
    if not len(points):
        return None
    far = np.hypot(*(shapes.pixels(points) - (x, y)).T)
    return (float(far.min()), int(far.argmin())) if far.min() < reach else None


def _saved(places, before):
    """Places as they are kept. What has not moved stays exactly as it was."""
    fresh = [(round(x / SCREEN_W, 5), round(y / SCREEN_H, 5)) for x, y in (places.tolist() if isinstance(places, np.ndarray) else places)]
    return tuple(old if math.dist(old, new) < 1e-5 else new for old, new in zip(before, fresh, strict=True))


class Sight:
    """Whoever changes a zone wants to see it: the first change of a gesture switches the mapping on, unless somebody has switched it off at the same place."""

    def __init__(self, plans):
        self.plans, self.stays_off, self._last = plans, False, ""

    def switch(self, on):
        """By somebody who means it."""
        self.stays_off = not on
        self.plans.switch(on)

    def changed(self, gesture=""):
        """Returns whether that has switched the mapping on."""
        goes_on, self._last = gesture and gesture == self._last, gesture
        if goes_on or self.stays_off or self.plans.on:
            return False
        self.plans.switch(True)
        return True


class Grasp:
    """All fingers on one surface. ``name`` tells its gestures from those of the others."""

    def __init__(self, plans, name, reach=REACH, slack=SLACK):
        self.plans, self.name, self.reach, self.slack = plans, name, reach, slack
        self.hands = Hands()
        self.travels = False            # whether the paths are what is worked on, and not the shapes
        self._first = {}                # how each zone was when it was taken: {id: (how many times until then, zone)}

    @property
    def busy(self):
        return bool(self.hands.fingers)

    @property
    def gesture(self):
        """The name of all that happens from the first finger to the last."""
        return f"fingers {self.name} {self.hands.rounds}"

    # -- fingers ------------------------------------------------------------------------------
    def down(self, number, x, y, chosen, now=0.0):
        """A finger lands. Returns what it has in its hand, see ``gestures.Grip``. ``chosen`` is the zone that has handles."""
        self.apply()
        mapping, found = self.plans.mapping, self._below(x, y)
        meant = [number for number in found if number == chosen or not mapping.zone(number).covers]     # what covers everything is the ground for the others
        zone, points = chosen if chosen in meant else meant[0] if meant else "", {}
        near = [(far, each.id, place) for each in mapping.zones if each.id == chosen or each.id in self.hands.zones
                for far, place in [nearest(each.path if self.travels else each.points, x, y, self.reach) or (None, 0)] if far is not None]
        if near:
            _, zone, place = min(near)
            points = {"stop" if self.travels else "corner": place}
        grip = self.hands.down(number, (x, y), now, zone=zone, zones=found, chosen=chosen, **points)
        if grip.kind == "ground" and len(grip.fingers) > 1 and mapping.zone(chosen):
            self.hands.give(grip, chosen)       # both beside it. There is no view that they could move
        return grip

    def _below(self, x, y):
        """All zones at a place, the topmost first."""
        return [zone.id for zone in reversed(self.plans.mapping.zones) if hit(zone, x, y)]

    def top(self, x, y):
        """The zone that a tap means: the topmost, and one that covers everything only if there is nothing else. "" beside all of them."""
        found = self._below(x, y)
        return next((number for number in found if not self.plans.mapping.zone(number).covers), found[0] if found else "")

    def move(self, number, x, y):
        self.hands.move(number, (x, y), self.slack)

    def up(self, number):
        """A finger is gone. Returns what it had, and whether it only tapped that."""
        self.apply()
        return self.hands.up(number)

    def clear(self):
        """Nobody touches anything any more, whatever has become of the fingers."""
        self.hands.clear()

    # -- shapes ----------------------------------------------------------------------------------
    def apply(self):
        """Bring the mapping to where the fingers are now. From the first finger to the last it is one step for undo."""
        if not self.busy:
            return
        with self.plans.lock:       # somebody else may work on another zone at the same time
            mapping, fresh = self.plans.mapping, {}
            for number in self.hands.zones:
                zone = mapping.zone(number)
                changes = zone and self._pulled(zone)
                if changes:
                    fresh[number] = replace(zone, **changes)
            if fresh:
                self.plans.change(replace(mapping, zones=tuple(fresh.get(zone.id, zone) for zone in mapping.zones)), self.gesture)

    def _pulled(self, zone):
        """What is different about a zone now, or None if that is nothing or cannot be."""
        times, first = self.hands.taken[zone.id], self._first.get(zone.id)
        if first is None or first[0] != times or (len(first[1].points), len(first[1].path)) != (len(zone.points), len(zone.path)):
            first = self._first[zone.id] = times, zone
        first, grips = first[1], self.hands.on(zone.id)
        if not grips:
            return None
        changes = self._whole(first, grips[0]) if grips[0].kind == "zone" else self._parts(first, grips)
        points = zone.points if changes is None else changes.get("points", zone.points)
        if changes is None or not stands(zone.shape, points) or leaves(zone.points, points):
            return None
        path = changes.get("path")
        if path and self.travels and not all(-FAR <= value <= 1 + FAR for point in path for value in point):
            return None
        return changes

    def _parts(self, zone, grips):
        """Corners, or points of the path, each with a finger of its own. The first point of the path takes the zone along."""
        points, path, along = shapes.pixels(zone.points), shapes.pixels(zone.path), np.zeros(2)
        moved = False
        for grip in grips:
            places, how = points if grip.kind == "corner" else path, self.hands.change(grip)
            if how is None or grip.place >= len(places):
                continue
            places[grip.place] += how[2:4]
            along, moved = np.array(how[2:4]) if (grip.kind, grip.place) == ("stop", 0) else along, True
        if not moved:
            return None
        frame = {"frame": _saved(shapes.pixels(zone.frame) + along, zone.frame)} if zone.frame and along.any() else {}
        return {"points": _saved(points + along, zone.points), **frame, **({"path": _saved(path, zone.path)} if zone.path else {})}

    def _whole(self, zone, grip):
        """All of a zone, or all of its path. The other one of the two goes along without being turned."""
        points = shapes.pixels(zone.points)
        path = shapes.pixels(zone.path) if zone.path else None
        main = path if self.travels and path is not None else points
        thin = min(max(line) - min(line) for line in main.T.tolist())
        how = self.hands.change(grip, slack=TWIST, least=min(1.0, LEAST / max(1e-6, thin)))
        if how is None:
            return None
        if main is path:
            fresh = np.array(carried(how, path.tolist()))
            along = fresh[0] - path[0]
            return {"path": _saved(fresh, zone.path), "points": _saved(points + along, zone.points),
                    **({"frame": _saved(shapes.pixels(zone.frame) + along, zone.frame)} if zone.frame else {})}
        fresh = carried(how, points.tolist())
        changes = {"points": _saved(fresh, zone.points)}
        if zone.frame:
            changes["frame"] = _saved(carried(how, shapes.pixels(zone.frame).tolist()), zone.frame)
        if path is not None:
            changes["path"] = _saved(np.clip(path + np.mean(fresh, 0) - points.mean(0), shapes.STAGE * -FAR, shapes.STAGE * (1 + FAR)), zone.path)
        return changes
