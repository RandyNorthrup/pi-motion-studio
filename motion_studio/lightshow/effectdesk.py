"""Effects at the projection itself: what a layer or everything goes through, the knobs, what moves them, and the crossfader.

It is a column at one edge, so that the picture beside it shows what a knob
does. One page leads to the next: the effects, one of them, one of its knobs. On
the way through the list of all effects, the picture already has the one that
is chosen.
"""

from collections import namedtuple
from dataclasses import asdict

import pygame

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, GREEN, KEY, PANEL, SOFT, WHITE
from .drive import LENGTHS, SHAPES, SOURCES, Drive
from .effects import GROUPS, KINDS, MOST
from .mapping import BLENDS, SIDES, Mistake, rewired

KEYS = {
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "pad a": "ok", "return": "ok", "space": "ok", "pad b": "close", "escape": "close", "mouse right": "close", "pad menu": "leave", "f4": "leave",
    "pad l1": "page back", "page up": "page back", "mouse back": "page back", "pad r1": "page on", "page down": "page on", "mouse forward": "page on", "tab": "page on",
    "pad l2": "earlier", ",": "earlier", "pad r2": "later", "/": "later", "pad x": "switch", "x": "switch", "pad y": "undo", "z": "undo", "backspace": "undo",
    "n": "add", "delete": "delete", "pad view": "blackout", ".": "blackout", "0": "blackout", "f1": "help", "h": "help", "pad home": "help", "pad r3": "default", "home": "default",
    "mouse": "touch",
}
EDGE, WIDE, FIRST, STEP, MOST_ROWS = 20, 400, 118, 40, 11   # of the rows, and how far they are from the edge of the column
OTHER = W - WIDE - 2 * EDGE     # how far it is to the column at the right edge
TRACK = 176                 # the width of the part of a row that has its value
NEXT = 0.05                 # how far a fader goes with one press
SPEED = 0.6                 # and in a second with the right stick
SOON = 0.25                 # seconds that somebody has to stay on an effect of the list until the picture has it
TIMES = 0, 1, 2, 3, 4, 5, 6, 8, 10, 15, 20, 30, 45, 60      # for the crossfader
SIDE_NAMES = {"": "Always", "a": "A", "b": "B"}
BLENDS_ABOUT = {
    "normal": "Normal: this layer lies over the ones below and covers them.", "add": "Add: the light of this layer comes on top of the ones below.",
    "screen": "Screen: like Add, but bright places do not become too bright.", "multiply": "Multiply: only what is bright here lets the layers below through.",
    "lighten": "Lighten: of both pictures, the brighter one in each place.", "darken": "Darken: of both pictures, the darker one in each place.",
    "subtract": "Subtract: this layer takes its light away from the ones below.", "exclusion": "Exclusion: white turns the colors below into their opposite.",
}
ABOUT = {
    "add": "Any of all effects. The picture goes through them from top to bottom.",
    "opacity": "How much of this layer can be seen. Press to let it move by itself.",
    "side": "The side of the crossfader that this layer is on. Always: it stays, wherever the crossfader is.",
    "mix": "Goes from the layers of side A to those of side B. Press to let it go to the other side by itself.",
    "seconds": "How long the crossfader takes to the other side if it goes by itself.",
    "mapping": "The mapping is off, and the show has the whole projection. Press to switch it on, for effects of single layers.",
    "on": "Off: the effect waits here with all of its knobs.", "amount": "How much of the effect is mixed with the picture before it. Press to let it move by itself.",
    "knob": "Press to let it move by itself, with the beat or the music.", "order": "Its place among the effects. The picture goes through them from top to bottom.",
    "remove": "Takes this effect away. Undo brings it back.", "source": "What moves this knob by itself: the beat, the time, or a part of the music.",
    "still": "Where the knob is while nothing moves it.", "shape": "The way it moves.", "length": "How long it takes once around.", "low": "Where the knob is at one end. This may be more than the other end.", "high": "Where the knob is at the other end.",
    "lead": "Starts further on. Two knobs with different numbers follow one another.", "calm": "How slowly it falls back after a loud moment.",
}

# ``change`` gets 1 or -1, ``to`` a place from 0 to 1 for a row with a fader, whose place is ``share``. Without a ``key`` it is a heading.
Row = namedtuple("Row", "key label value about press change to share lit default", defaults=("", "", None, None, None, None, None, None))


def percent(value):
    return f"{value * 100:.0f} %"


def beside(values, now, by, *, around=False):
    """The value ``by`` places after the one that is there now."""
    values = tuple(values)
    at = min(range(len(values)), key=lambda place: abs(values[place] - now)) if isinstance(now, (int, float)) else values.index(now)
    return values[(at + by) % len(values) if around else min(len(values) - 1, max(0, at + by))]


class EffectDesk:
    """A part of the desk: it is asked while ``desk.open`` is "effects"."""

    def __init__(self, desk):
        self.desk, self.studio, self.gfx = desk, desk.studio, desk.gfx
        self.layer, self.effect = "", ""        # whose effects: a layer or everything, and which of them is open
        self.knob, self.group = None, None      # the open knob, 0 for the amount or the opacity, and the open part of the list of all effects
        self.chosen = {}                        # the row on each page
        self.left = EDGE                        # where the rows begin
        self._first = 0                         # the first one that is seen
        self._rows = None, ()                   # the rows, and what they were made of
        self._gesture, self._still, self._pulled = 0, 0.0, ""       # what one undo takes back, for how long nothing was turned, and the fader in the mouse
        self.tried, self._shown, self._stays = "", "", 0.0          # an effect that is only there to be looked at, its kind, and since when that kind is chosen

    # -- what is open ----------------------------------------------------------------------------
    @property
    def plans(self):
        return self.studio.plans

    @property
    def owners(self):
        """Everything, and all layers while there are some to be seen."""
        return ("", *(layer.id for layer in self.plans.mapping.layers)) if self.plans.on else ("",)

    @property
    def page(self):
        """What is open now. What somebody else has deleted meanwhile is not."""
        if self.layer not in self.owners:
            self.layer, self.effect, self.knob = "", "", None
        if self.effect and self._now() is None:
            self.effect, self.knob = "", None
        return "add" if self.group is not None else "knob" if self.knob is not None else "effect" if self.effect else "chain"

    def _now(self):
        """The effect that is open, or None."""
        return next((effect for effect in self.plans.mapping.effects_of(self.layer) if effect.id == self.effect), None)

    def _place(self):
        """The name under which the chosen row of this page is remembered."""
        return self.page, self.layer, self.effect, self.knob, self.group

    def begin(self):
        """Somebody has opened the page."""
        self.effect, self.knob, self.group, self.chosen, self._first = "", None, None, {}, 0
        self._dodge()

    def _dodge(self):
        """Go to the edge where the column does not cover what somebody works on: the light of the layer, or that of all of them."""
        zones = [zone for zone in self.plans.mapping.zones if zone.on and (not self.layer or self.layer in zone.layers)] if self.plans.on else []
        places = [x for zone in zones for x, _ in zone.points]
        self.left = EDGE + (OTHER if places and (min(places) + max(places)) / 2 < 0.4 else 0)

    def back(self):
        """One page back. False if there is none, and the menu closes."""
        page = self.page
        if page == "add":
            self.forget()
        elif page == "knob":
            self.knob = None
        elif page == "effect":
            self.effect = ""
        return page != "chain"

    # -- changes ---------------------------------------------------------------------------------
    def _stroke(self):
        """The name of what one undo takes back: everything until a short rest."""
        if self._still > 0.8:
            self._gesture += 1
        self._still = 0.0
        return f"effects {self._gesture}"

    def _rewire(self, do, gesture="", **facts):
        """Change the effects of what is open. Returns the number of the effect, or None if that did not work."""
        plans = self.plans
        try:
            with plans.lock:
                mapping, made = rewired(plans.mapping, self.layer, do, {"id": self.effect, **facts})
                plans.change(mapping, gesture)
        except Mistake as error:
            said = str(error)
            self.studio.set_toast(said[:1].upper() + said[1:], "bad", 4.0)
            return None
        return made

    def _set_layer(self, gesture="", **changes):
        with self.plans.lock:
            self.plans.change(self.plans.mapping.with_layer(self.layer, **changes), gesture)

    def _drive(self, changes, gesture=""):
        """Let something else move the open knob. None: nothing does."""
        if self.effect:
            self._rewire("drive", gesture, knob=self.knob, drive=changes)
        else:
            move = self.plans.mapping.layer(self.layer).move
            self._set_layer(gesture, move=None if changes is None else Drive.read({**(asdict(move) if move else {}), **changes}))

    def _switch(self, effect):
        self._rewire("set", id=effect.id, value={"on": not effect.on})

    def _turn(self, effect, number, to):
        """Set the amount (0) or a knob (from 1). What moves by itself stays as it is, because nobody would see it."""
        if effect.move(number) is None:
            self._rewire("turn", self._stroke(), id=effect.id, turns=[[number, round(min(1.0, max(0.0, to)), 4)]])

    def _shift(self, by):
        """The chosen effect works earlier or later."""
        chain, number = [effect.id for effect in self.plans.mapping.effects_of(self.layer)], self.effect or self.row.key
        if number in chain and 0 <= chain.index(number) + by < len(chain):
            if self.page == "chain":
                self.focus(number)      # also if it was only chosen because it was the first one
            self._rewire("move", id=number, to=chain.index(number) + by)

    def _remove(self, number):
        self.effect, self.knob = "", None
        if self._rewire("delete", id=number) is not None:
            self.studio.set_toast("The effect is gone. Undo brings it back.")

    def _over(self):
        """The crossfader goes to its other side by itself."""
        studio = self.studio
        studio.mix_goal = int((studio.mix / 100 if studio.mix_goal is None else studio.mix_goal) < 0.5)

    # -- the list of all effects -----------------------------------------------------------------
    def add(self):
        """Open the list. It begins where somebody was the last time."""
        if len(self.plans.mapping.effects_of(self.layer)) >= MOST:
            self.studio.set_toast(f"There is room for {MOST} effects. Remove one that you do not need.", "bad", 4.0)
            return
        self.effect, self.knob, self.group = "", None, 0
        self.tried, self._shown, self._stays = "", "", 0.0
        self._gesture += 1

    def _look_at(self, kind):
        """Let the picture have an effect of the list, until somebody goes on."""
        gesture = f"look at {self._gesture}"
        made = self._rewire("set", gesture, id=self.tried, value={"kind": kind}) if self.tried else self._rewire("add", gesture, kind=kind)
        self.tried, self._shown = made or "", kind

    def _keep(self, kind):
        """The effect stays, and its knobs come next."""
        if self._shown != kind:
            self._look_at(kind)
        self.group, self.effect, self.tried = None, self.tried, ""
        self._gesture += 1

    def forget(self):
        """Close the list, and take away what was only there to be looked at."""
        tried, self.tried, self.group = self.tried, "", None
        if tried and not self.plans.take_back(f"look at {self._gesture}"):      # somebody else has changed something meanwhile
            self._rewire("delete", id=tried)

    # -- the rows of each page -------------------------------------------------------------------------
    @property
    def rows(self):
        """All rows of the open page. They are only made again after a change."""
        studio, place = self.studio, self._place()
        made_of, rows = self._rows
        now = place, self.plans.mapping, self.plans.on, studio.mix, studio.mix_goal, studio.mix_seconds
        if made_of is None or made_of[1] is not now[1] or made_of != now:
            rows = tuple({"chain": self._chain, "effect": self._effect, "knob": self._knob, "add": self._list}[self.page]())
            self._rows = now, rows
        return rows

    @property
    def row(self):
        """The row that is chosen."""
        rows, key = [row for row in self.rows if row.key], self.chosen.get(self._place())
        return next((row for row in rows if row.key == key), rows[0])

    def _fader(self, effect, number, key, label, about, press):
        """A row for the amount (0) or a knob (from 1) of an effect."""
        kind, value, move = KINDS[effect.kind], effect.value(number), effect.move(number)
        options = kind.knobs[number - 1].options if number else ()
        start = kind.knobs[number - 1].start if number else 1.0
        if move:
            angle = number and kind.knobs[number - 1].turn
            way = f"{kind.spoken(number, move.low)} to {kind.spoken(number, move.high)}" if angle else f"{move.low * 100:.0f} to {move.high * 100:.0f} %"
            return Row(key, label, f"{SOURCES[move.source]}: {way}", about, press, default=lambda: self._rewire("drive", id=effect.id, knob=number, drive=None))
        by = (lambda way: self._turn(effect, number, (min(len(options) - 1, max(0, kind.knobs[number - 1].option(value) + way)) + 0.5) / len(options))) if options else (
            lambda way: self._turn(effect, number, value + way * NEXT))
        return Row(key, label, kind.spoken(number, value).replace("%", " %"), about, press, by, None if options else lambda to: self._turn(effect, number, to), None if options else value,
                   default=lambda: self._turn(effect, number, start))

    def _chain(self):
        """The effects in their order, and how the layer is mixed."""
        studio, plans, effects = self.studio, self.plans, self.plans.mapping.effects_of(self.layer)
        for effect in effects:
            yield self._fader(effect, 0, effect.id, KINDS[effect.kind].title, KINDS[effect.kind].about, lambda effect=effect: setattr(self, "effect", effect.id))._replace(lit=effect.on)
        if len(effects) < MOST:
            yield Row("add", "Add an effect", f"{len(effects)} of {MOST}", ABOUT["add"], self.add)
        if not plans.on:
            yield Row("mapping", "Layers", "Mapping is off", ABOUT["mapping"], lambda: plans.switch(True))
            return
        layer = plans.mapping.layer(self.layer)
        if layer:
            yield Row("", "This layer")
            yield self._opacity(layer)
            yield Row("blend", "Mix", layer.blend.capitalize(), BLENDS_ABOUT[layer.blend], lambda: self._set_layer(blend=beside(BLENDS, layer.blend, 1, around=True)),
                      lambda by: self._set_layer(blend=beside(BLENDS, layer.blend, by, around=True)), default=lambda: self._set_layer(blend="normal"))
            yield Row("side", "Side", SIDE_NAMES[layer.side], ABOUT["side"], lambda: self._set_layer(side=beside(SIDES, layer.side, 1, around=True)),
                      lambda by: self._set_layer(side=beside(SIDES, layer.side, by, around=True)), default=lambda: self._set_layer(side=""))
        yield Row("", "Between A and B")
        yield Row("mix", "Crossfader", {0: "A", 100: "B"}.get(studio.mix, f"{studio.mix} %"), ABOUT["mix"], self._over, lambda by: studio.apply({"mix": min(100, max(0, studio.mix + by * 5))}),
                  lambda to: studio.apply({"mix": round(to * 100)}), studio.mix / 100, default=lambda: studio.reset("mix"))
        yield Row("seconds", "By itself in", f"{studio.mix_seconds} s", ABOUT["seconds"], lambda: studio.apply({"mix_seconds": beside(TIMES, studio.mix_seconds, 1, around=True)}),
                  lambda by: studio.apply({"mix_seconds": beside(TIMES, studio.mix_seconds, by)}), default=lambda: studio.reset("mix_seconds"))

    def _opacity(self, layer):
        def to(value):
            self._set_layer(self._stroke(), opacity=round(min(1.0, max(0.0, value)), 4))

        def press():
            self.knob = 0
        if layer.move:
            return Row("opacity", "Opacity", f"{SOURCES[layer.move.source]}: {layer.move.low * 100:.0f} to {layer.move.high * 100:.0f} %", ABOUT["opacity"], press, default=lambda: self._set_layer(move=None))
        return Row("opacity", "Opacity", percent(layer.opacity), ABOUT["opacity"], press, lambda by: to(layer.opacity + by * NEXT), to, layer.opacity, default=lambda: to(1.0))

    def _effect(self):
        """One effect: on, how much, its knobs, its place, and the end of it."""
        effect, chain = self._now(), self.plans.mapping.effects_of(self.layer)
        yield Row("on", "On", "Yes" if effect.on else "No", ABOUT["on"], lambda: self._switch(effect), lambda _by: self._switch(effect), lit=effect.on)
        for number, label in enumerate(("Amount", *(knob.label for knob in KINDS[effect.kind].knobs))):
            yield self._fader(effect, number, f"knob {number}", label, ABOUT["knob" if number else "amount"], lambda number=number: setattr(self, "knob", number))
        if len(chain) > 1:
            yield Row("order", "Order", f"{chain.index(effect) + 1} of {len(chain)}", ABOUT["order"], None, self._shift)
        yield Row("remove", "Remove", "", ABOUT["remove"], lambda: self._remove(effect.id))

    def _knob(self):
        """What moves a knob, or the opacity of a layer."""
        effect = self._now()
        move = effect.move(self.knob) if effect else self.plans.mapping.layer(self.layer).move
        names = {None: "Nothing", **SOURCES}

        def source(by):
            name = beside(names, move.source if move else None, by, around=True)
            self._drive(None if name is None else {"source": name})

        def slide(name, label):
            value = getattr(move, name)
            said = KINDS[effect.kind].spoken(self.knob, value).replace("%", " %") if effect and name in ("low", "high") else percent(value)
            to = lambda value: self._drive({name: round(min(1.0, max(0.0, value)), 4)}, self._stroke())  # noqa: E731
            return Row(name, label, said, ABOUT[name], None, lambda by: to(value + by * NEXT), to, value, default=lambda: to(getattr(Drive(), name)))
        yield Row("source", "Moved by", names[move.source if move else None], ABOUT["source"], lambda: source(1), source, default=lambda: self._drive(None))
        if move is None:
            still = self._fader(effect, self.knob, "", "", ABOUT["still"], None) if effect else self._opacity(self.plans.mapping.layer(self.layer))
            yield still._replace(key="still", label="Stays at", about=ABOUT["still"], press=None)
            return
        if move.source in ("beat", "time"):
            unit = "s" if move.source == "time" else "beats" if move.length > 1 else "beat"
            yield Row("shape", "Movement", SHAPES[move.shape], ABOUT["shape"], lambda: self._drive({"shape": beside(SHAPES, move.shape, 1, around=True)}),
                      lambda by: self._drive({"shape": beside(SHAPES, move.shape, by, around=True)}), default=lambda: self._drive({"shape": Drive().shape}))
            yield Row("length", "Once around", f"{move.length:g} {unit}", ABOUT["length"], lambda: self._drive({"length": beside(LENGTHS, move.length, 1, around=True)}),
                      lambda by: self._drive({"length": beside(LENGTHS, move.length, by)}), default=lambda: self._drive({"length": Drive().length}))
        yield slide("low", "From")
        yield slide("high", "To")
        yield slide("lead", "Starts ahead by") if move.source in ("beat", "time") else slide("calm", "Falls back slowly")

    def _list(self):
        for name, kind in KINDS.items():
            if kind.group == GROUPS[self.group]:
                yield Row(name, kind.title, "", kind.about, lambda name=name: self._keep(name))

    # -- pressing ----------------------------------------------------------------------------------------
    def press(self, what):
        row, page = self.row, self.page
        if what in ("up", "down"):
            keys = [one.key for one in self.rows if one.key]
            self.focus(keys[(keys.index(row.key) + (1 if what == "down" else -1)) % len(keys)])
            at = self._at(self.row.key)
            self._first = min(max(self._first, at - MOST_ROWS + 2), at - 1)     # one can see what comes next
        elif what in ("left", "right", "page back", "page on", "earlier", "later") and page == "add":
            self._other_group(1 if what in ("right", "page on", "later") else -1)
        elif what in ("left", "right") and row.change:
            row.change(1 if what == "right" else -1)
        elif what == "ok" and row.press:
            row.press()
        elif what == "default":
            self._default(row)
        elif what in ("page back", "page on"):
            self._other_owner(1 if what == "page on" else -1)
        elif what in ("earlier", "later"):
            self._shift(1 if what == "later" else -1)
        elif what == "undo":
            self.forget()       # what was only there to be looked at is no step of its own
            self.plans.undo()
        elif what == "leave":
            self.forget()
            self.desk.open = ""
        elif what == "add" and page != "add":
            self.add()
        elif what in ("switch", "delete"):
            number = self.effect or row.key
            effect = next((effect for effect in self.plans.mapping.effects_of(self.layer) if effect.id == number), None)
            if effect and page != "add":
                self._switch(effect) if what == "switch" else self._remove(number)

    def _default(self, row):
        """One row as in the beginning. The note tells what that is."""
        if row.default is None:
            self.studio.set_toast("This has no default")
            return
        row.default()
        fresh = next((one for one in self.rows if one.key == row.key), row)
        self.studio.set_toast(f"Back to its default. {row.label}: {fresh.value}")

    def _other_group(self, by):
        self.group, self._stays = (self.group + by) % len(GROUPS), 0.0

    def _other_owner(self, by):
        """The effects of another layer, or of everything."""
        owners = self.owners
        self.layer, self.effect, self.knob = owners[(owners.index(self.layer) + by) % len(owners)], "", None
        self._dodge()

    def focus(self, key):
        place = self._place()
        if self.chosen.get(place) != key:
            self.chosen[place], self._stays = key, 0.0

    # -- the mouse and the sticks ----------------------------------------------------------------------------
    def _at(self, key):
        return next(place for place, row in enumerate(self.rows) if row.key == key)

    def _seen(self):
        """[(row, its middle)] of what has room, with the chosen row among it. The rows only move if they have to, never away under a finger."""
        rows, at = self.rows, self._at(self.row.key)
        first = self._first = max(0, min(max(self._first, at - MOST_ROWS + 1), at, len(rows) - MOST_ROWS))
        return [(row, FIRST + place * STEP) for place, row in enumerate(rows[first:first + MOST_ROWS])]

    def under(self, x, y):
        """The key of the row at a place, or None."""
        return next((row.key for row, middle in self._seen() if row.key and self.left < x < self.left + WIDE and abs(y - middle) < STEP / 2), None)

    def _along(self, x):
        """Where a place is on a fader."""
        return (x - (self.left + WIDE - 6 - TRACK)) / TRACK

    def touch(self, x, y):
        """A click: a fader goes there, and stays in the hand. Beside its fader, a row is pressed."""
        key, self._pulled = self.under(x, y), ""
        if key is None:
            return
        self.focus(key)
        row = self.row
        if row.to and self._along(x) >= 0:
            self._pulled = key
            row.to(self._along(x))
        elif row.change and self._along(x) >= 0:
            row.change(-1 if self.desk.inputs.touched and self._along(x) < 0.5 else 1)
        elif row.press:
            row.press()

    def pulls(self, x, y):
        """Whether there is a fader at a place."""
        row = next((row for row, middle in self._seen() if row.key and abs(y - middle) < STEP / 2), None)
        return bool(row and row.to) and 0 <= self._along(x) and x < self.left + WIDE

    @property
    def pulling(self):
        """Whether a fader is in the hand. Then nothing else is chosen on the way."""
        return bool(self._pulled) and self.desk.inputs.held("", "mouse") > 0

    def let_go(self):
        self._pulled = ""

    def beside(self, x):
        return not self.left - EDGE < x < self.left + WIDE + EDGE

    def scroll(self, by):
        """Go through the rows with a finger. The chosen one stays, as long as it can be seen."""
        rows, first = self.rows, self._first + by
        if 0 <= first <= len(rows) - MOST_ROWS:
            at = min(max(self._at(self.row.key), first), first + MOST_ROWS - 1)
            self._first = first
            self.focus(rows[at].key or rows[at + by].key)

    def roll(self, wheel):
        if self.row.change:
            self.row.change(1 if wheel > 0 else -1)
        elif self.page == "add":
            self.press("up" if wheel > 0 else "down")

    def steer(self, dt, drags):
        """In each frame: the right stick turns the knob, the mouse holds a fader, and an effect of the list comes into the picture."""
        self._still += dt
        self._stays += dt
        inputs, row = self.desk.inputs, self.row
        if drags and row.to and row.key == self._pulled:
            row.to(self._along(drags[-1][0]))
        if not inputs.held("", "mouse"):
            self.let_go()
        x, y = inputs.stick(pygame.CONTROLLER_AXIS_RIGHTX), inputs.stick(pygame.CONTROLLER_AXIS_RIGHTY)
        effect = self._now() if self.effect else None
        if (x or y) and self.page == "effect" and KINDS[effect.kind].pad and row.key in ("knob 1", "knob 2"):
            for number, way in (1, x), (2, y):      # a place in the picture
                if way:
                    self._turn(self._now(), number, self._now().value(number) + way * SPEED * dt)
        elif x and row.to:
            row.to(row.share + x * SPEED * dt)
        if self.page == "add" and self._stays > SOON and self._shown != row.key:
            self._look_at(row.key)

    # -- how it looks -----------------------------------------------------------------------------------------
    def _titles(self):
        """(above it, the title of the page)"""
        layer, effect = self.plans.mapping.layer(self.layer), self._now() if self.effect else None
        whose = f"Effects of {layer.name}" if layer else "Effects of everything"
        page = self.page
        if page == "add":
            return f"Add an effect: {self.group + 1} of {len(GROUPS)}", GROUPS[self.group]
        if page == "chain":
            return "Effects", layer.name if layer else "Everything"
        if page == "effect":
            return whose, KINDS[effect.kind].title
        if effect is None:
            return layer.name, "Opacity"
        return KINDS[effect.kind].title, KINDS[effect.kind].knobs[self.knob - 1].label if self.knob else "Amount"

    def _hints(self):
        """What else the buttons do, in short lines."""
        inputs, page = self.desk.inputs, self.page
        sony, more = inputs.playstation, len(self.owners) > 1
        if inputs.touched:
            if page == "add":
                return "Swipe sideways: more effects", "Tap the picture: none of them"
            lines = ["Swipe up, down: more"] if len(self.rows) > MOST_ROWS else []
            return (*lines, *(["Swipe sideways: another layer"] if more else []), f"Tap the picture: {'close' if page == 'chain' else 'back'}")
        if inputs.pads:
            names = ("L1, R1", "L2, R2", "Square", "Triangle", "Circle") if sony else ("LB, RB", "LT, RT", "X", "Y", "B")
        else:
            names = "Page up, down", "Comma, slash", "X", "Z", "Esc"
        pages, order, switch, undo, back = names
        if page == "add":
            return f"{pages}: more effects", f"{back}: none of them"
        lines = [f"{switch}: on, off     {undo}: undo     {back}: {'close' if page == 'chain' else 'back'}"] if page != "knob" else [f"{undo}: undo     {back}: back"]
        lines += [f"{pages}: another layer"] if more else []
        lines += [f"{order}: order     {'Right stick: turn' if inputs.pads else 'Home: default'}"]
        return tuple(lines)

    def draw(self, alpha):
        rows, seen, inputs = self.rows, self._seen(), self.desk.inputs
        first = rows.index(seen[0][0])
        place = None if len(seen) == len(rows) else (first / len(rows), (first + len(seen)) / len(rows))
        shown = tuple((row.key, row.label, row.value, row.share, row.lit, bool(row.change), y) for row, y in seen)
        shown = 1.0, self.left, *self._titles(), shown, self.row.key, self.row.about, place, self._hints(), inputs.touched
        self.gfx.keep("effects", shown, lambda: self._paint(*shown), alpha)
        report = self.studio.stage_report
        if report:      # it changes all the time, so it is no part of the page
            self.gfx.text(f"Pi load {report['load'] * 100:.0f} %", self.left + WIDE, 34, 20, AMBER if report["crowded"] else SOFT, align=1.0, alpha=alpha)

    def _lines(self, words, size):
        """The text in lines that fit into the column."""
        lines = [""]
        for word in words.split():
            longer = f"{lines[-1]} {word}".strip()
            if self.gfx.width(longer, size) > WIDE and lines[-1]:
                lines.append(word)
            else:
                lines[-1] = longer
        return lines

    def _paint(self, alpha, begin, above, title, rows, chosen, about, place, hints, finger):
        gfx, edge = self.gfx, begin + WIDE
        gfx.rect(begin - EDGE, 0, WIDE + 2 * EDGE, H, PANEL, 0.95 * alpha)
        gfx.text(above, begin, 34, 20, SOFT, align=0.0, alpha=alpha, fit=WIDE - 110)
        gfx.text(title, begin, 70, 34, WHITE, align=0.0, alpha=alpha, fit=WIDE)
        for key, label, value, share, lit, changes, y in rows:
            if not key:
                gfx.text(label, begin, y + 6, 20, SOFT, align=0.0, alpha=alpha, fit=WIDE)
                continue
            here = key == chosen
            ink, off = BLACK if here else WHITE, lit is False
            gfx.plate(begin + WIDE / 2, y, WIDE, STEP - 4, AMBER if here else KEY, alpha, 6)
            left = begin + 14
            if lit is not None:
                gfx.draw(gfx.disc, left + 5, y, 14, color=(BLACK if here else GREEN) if lit else SOFT, alpha=alpha * (1.0 if lit else 0.35))
                left += 22
            wide = TRACK if share is not None or changes else gfx.width(value, 20) if value else 0
            gfx.text(label, left, y, 23, SOFT if off and not here else ink, align=0.0, alpha=alpha, fit=edge - 14 - wide - left)
            if share is not None:
                gfx.rect(edge - 6 - TRACK, y - 13, TRACK, 26, BLACK, (0.1 if here else 0.4) * alpha)
                gfx.rect(edge - 6 - TRACK, y - 13, TRACK * share, 26, BLACK if here else AMBER, (0.22 if here else 0.3 if off else 0.45) * alpha)
            if value and wide == TRACK:
                ways = finger and share is None     # where a finger goes back and on
                gfx.text(value, edge - 6 - TRACK / 2, y, 20, ink, alpha=alpha, fit=TRACK - (44 if ways else 8))
                for sign, x in (("<", edge + 4 - TRACK), (">", edge - 16)) if ways else ():
                    gfx.text(sign, x, y, 20, BLACK if here else SOFT, alpha=alpha)
            elif value:
                gfx.text(value, edge - 12, y, 20, BLACK if here else SOFT, align=1.0, alpha=alpha)
        if place:
            top, high = rows[0][-1] - STEP / 2 + 2, len(rows) * STEP - 4
            for start, end, color in (0, 1, KEY), (*place, SOFT):
                gfx.rect(edge + 6, top + start * high, 5, (end - start) * high, color, alpha)
        for number, line in enumerate(self._lines(about, 21)[:3]):
            gfx.text(line, begin, FIRST + MOST_ROWS * STEP + number * 26, 21, WHITE, align=0.0, alpha=alpha)
        for number, line in enumerate(hints):
            gfx.text(line, begin, H - 28 - (len(hints) - 1 - number) * 24, 18, SOFT, align=0.0, alpha=alpha, fit=WIDE)
