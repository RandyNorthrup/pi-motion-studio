"""The crossfader: some layers are on its left side, some on its right one, and all others are always there."""

from .effects import KINDS


class Crossfader:
    """Follows ``studio.mix``, from 0 (left) to 100 (right), without steps, and goes to the other side by itself if somebody wants that."""

    QUICK = 14.0        # how fast it follows a hand

    def __init__(self, studio):
        self.studio, self.place, self._told = studio, studio.mix / 100, studio.mix
        self._shares = None, None, None         # the last ones, and for which mapping and place

    def tick(self, dt):
        studio, goal = self.studio, self.studio.mix_goal
        if goal is not None and studio.mix != self._told:       # somebody has taken the fader
            goal = studio.mix_goal = None
        if goal is None:
            self._told, wanted = studio.mix, studio.mix / 100
            self.place += (wanted - self.place) * min(1.0, dt * self.QUICK)
            if abs(wanted - self.place) < 0.002:
                self.place = wanted
            return
        way = dt / max(0.05, studio.mix_seconds)
        self.place = min(goal, self.place + way) if goal > self.place else max(goal, self.place - way)
        studio.mix = self._told = round(self.place * 100)
        if self.place == goal:
            studio.mix_goal = None


    def shares(self, mapping, mover):
        """How much of each layer a zone shows, see ``shares``. That stays the same until somebody or something moves a fader."""
        before, place, found = self._shares
        if before is not mapping or place != self.place or any(layer.move for layer in mapping.layers):
            found = shares(mapping, mover, self.place)
            self._shares = mapping, self.place, found
        return found


DARKENING = {"multiply": "Multiply", "darken": "Darken", "subtract": "Subtract"}        # blends that take light away from what is below


def empty(mapping):
    """Whether no zone that is on has a layer that is on, because somebody has deleted or switched off the last one."""
    on = {layer.id for layer in mapping.layers if layer.on}
    return not any(zone.on and on.intersection(zone.layers) for zone in mapping.zones)


def why_dark(mapping, mix):
    """Why nobody can see anything of a mapping, for people. Nothing if there is something to see, as far as the mapping tells. ``mix`` is the place of the crossfader, from 0 to 100."""
    shown = {number for zone in mapping.zones if zone.on and zone.opacity > 0 for number in zone.layers}
    layers = [layer for layer in mapping.layers if layer.on and layer.id in shown and (layer.opacity > 0 or layer.move)]
    seen = [layer for layer in layers if layer.side != ("b" if mix <= 0 else "a" if mix >= 100 else None)]
    if not layers:
        return "No zone of the mapping shows a layer that is on."
    if not seen:
        return f"The crossfader is at {'A' if mix <= 0 else 'B'}, and no layer is on that side. Move it on the Effects page."
    if all(layer.content.kind == "black" for layer in seen):
        return f"The layer {seen[0].name} is a mask, which makes dark. Choose something else for it to play."
    if all(layer.blend in DARKENING for layer in seen):
        return f"The layer {seen[0].name} is set to {DARKENING[seen[0].blend]}. That only takes light away from the layers below, and nothing is below."
    return ""


def covers(layer, zone):
    """Whether nothing of what is below a layer can be seen in a zone."""
    return (layer.blend == "normal" and layer.opacity >= 1 and layer.move is None and layer.content.kind != "picture" and zone.fit != "contain"
            and not any(effect.works and KINDS[effect.kind].clear for effect in layer.effects))


def shares(mapping, mover, mix):
    """How much of each layer a zone shows, as {(zone, layer): from 0 to 1}, for all zones and layers that are on.

    If the upper side covers the lower one, that one stays until the end. Both would let the ground shine through in the middle otherwise.
    """
    found, side = {}, {"": 1.0, "a": 1.0 - mix, "b": mix}
    for zone in mapping.zones:
        if not zone.on or zone.opacity <= 0:
            continue
        shown = [layer for layer in mapping.layers if layer.on and layer.id in zone.layers]
        sided = [layer for layer in shown if layer.side]
        much = dict(side)
        if sided and sided[0].side != sided[-1].side:
            upper = sided[-1].side
            first = next(place for place, layer in enumerate(sided) if layer.side == upper)
            if all(layer.side == upper for layer in sided[first:]) and covers(sided[first], zone):
                much[sided[0].side] = 1.0 if side[upper] < 1 else 0.0
        for layer in shown:
            found[zone.id, layer.id] = min(1.0, mover.of(layer.move, layer.opacity) * much[layer.side] * zone.opacity)
    return found
