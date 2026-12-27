"""The page Shapes of the layout for TouchOSC, with its real scripts and many fingers. The app itself is played by a few lines of Lua."""

import math

import numpy as np
import pytest

from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W
from motion_studio.lightshow import shapes, touchosc
from motion_studio.lightshow.mapping import Mapping, Zone
from motion_studio.lightshow.osc import message, unpack
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.lightshow.tablets import FINGERS
from test_touchosc import frame, inside, read, start, written

lua = pytest.importorskip("lupa.lua51", reason="the scripts of the layout need lupa, see requirements-dev.txt")

# What the manual of the app says about these: https://hexler.net/touchosc/manual/script-objects-control and script-functions-global.
APP = """
PointerState = {BEGIN = 0, ACTIVE = 1, MOVE = 2, END = 3}
getMillis = app_time
controls = {}
function control(name, x, y, w, h, visible, text)
  controls[name] = {name = name, visible = visible, frame = {x = x, y = y, w = w, h = h}, values = {text = text, x = 0.5, y = 0.5}, pointers = {}}
  controls[name].notify = function(_, what, value) app_notify(name, what, value) end
end
root = {findByName = function(_, name) return controls[name] end, notify = function(_, what, value) app_notify('root', what, value) end}
function sendOSC(first, ...)
  local values = {...}
  if type(first) == 'table' then
    values = {}
    for i, part in ipairs(first[2]) do
      assert((part.tag == 'i' or part.tag == 'f') and type(part.value) == 'number')
      values[i] = part.tag == 'i' and app_whole(part.value) or part.value + 0.0
    end
    first = first[1]
  end
  app_send(first, unpack(values))
end
function point(list)
  self.pointers = {}
  for i = 1, #list, 5 do
    self.pointers[#self.pointers + 1] = {ID = list[i], x = list[i + 1], y = list[i + 2], state = list[i + 3], created = list[i + 4], modified = getMillis()}
  end
end
function hear(path, ...)
  local values = {}
  for i, value in ipairs({...}) do values[i] = {tag = type(value) == 'string' and 's' or 'f', value = value} end
  return onReceiveOSC({path, values})
end
"""
UNITS = {"from the corner of the control": 0, "from the corner of the layout": 1, "as parts of the control": 2}


class App:
    """TouchOSC with the layout open, at a cable of the studio. Each script lives in a world of its own there, and so it does here."""

    def __init__(self, studio, phone=False, units=0):
        self.server, self.now, self.units = studio.sync.osc, 100.0, units
        self.fingers, self.ended, self.sent, self.packets, self.notes = {}, [], [], [], []
        layout = read(touchosc.layout(studio.parameters, phone=phone))
        self.root, self.canvas = lua.LuaRuntime(), lua.LuaRuntime()
        self.place, where = None, []

        def walk(node, x, y):
            a, b, wide, high = frame(node)
            name = written(node, "name")
            if name == "canvas":
                self.place, self.script = (x + a, y + b, wide, high), written(node, "script")
            if name:
                where.append((name, a, b, wide, high, written(node, "visible", "1") == "1", start(node, "text") if node.get("type") in ("LABEL", "TEXT") else None))
            for child in inside(node):
                walk(child, x + a, y + b)
        walk(layout, 0, 0)
        for one, script in (self.root, written(layout, "script")), (self.canvas, self.script):
            world = one.globals()
            world.app_time, world.app_notify, world.app_whole, world.app_send = lambda: self.now * 1000, lambda *note: self.notes.append(note), int, self.send
            one.execute(APP)
            for part in where:
                world.control(*part)
            one.execute("self = controls.canvas or root")
            one.execute(script)
        self.world, self.fingers_world = self.root.globals(), self.canvas.globals()
        self.server.plug("iPad", self.packets.append)
        self.world.init()
        self.run(2.5)

    def send(self, path, *values):
        self.sent.append((path, *values))
        self.server.read(message(path, *values), "iPad", None, self.now)

    def notify(self, what, value):
        self.notes.append(("root", what, value))

    # -- time ------------------------------------------------------------------------------------------
    def step(self, seconds=1 / 60):
        """A picture of the app: messages, then notes, then the scripts, as the manual says."""
        self.now += seconds
        self.server._feed_back(self.now)
        packets, self.packets[:] = list(self.packets), []
        for packet in packets:
            for path, values in unpack(packet):
                self.world.hear(path, *values)
        while self.notes:
            name, what, value = self.notes.pop(0)
            (self.world if name == "root" else self.fingers_world).onReceiveNotify(what, value)
        self._point()
        self.world.update()
        self.fingers_world.update()

    def run(self, seconds):
        for _ in range(round(seconds * 60)):
            self.step()

    # -- fingers. Places are points of the projection -------------------------------------------------------
    def on_canvas(self, at):
        """Where that is on the control, in points from its corner."""
        _, _, wide, high = self.place
        return (at[0] + touchosc.RIM) / touchosc.PICTURE[0] * wide, (at[1] + touchosc.RIM) / touchosc.PICTURE[1] * high

    def _point(self):
        left, top, wide, high = self.place
        told = []
        for number, (at, state, created) in [*self.fingers.items(), *self.ended]:
            x, y = self.on_canvas(at)
            told += number, *((x, y), (x + left, y + top), (x / wide, y / high))[self.units], state, created
        self.ended = []
        if len(self.fingers) == 1:
            (at, _, _), = self.fingers.values()
            x, y = self.on_canvas(at)
            values = self.canvas.eval("self.values")
            values.x, values.y = min(1, max(0, x / wide)), 1 - min(1, max(0, y / high))
        self.fingers_world.point(self.canvas.table_from(told))

    def touch(self, **places):
        """``f1=(x, y)``, or None for one that is lifted. The app uses the number of a finger that has gone for the next one."""
        for name, at in places.items():
            number = int(name[1:])
            if at is None:
                old = self.fingers.pop(number)
                self.ended.append((number, (old[0], 3, old[2])))
            else:
                old = self.fingers.get(number)
                self.fingers[number] = (at, 2 if old else 0, old[2] if old else self.now * 1000)
        self.step()

    def drag(self, steps=12, **places):
        begin = {name: self.fingers[int(name[1:])][0] for name in places}
        for step in range(1, steps + 1):
            self.touch(**{name: tuple(a + (b - a) * step / steps for a, b in zip(begin[name], end, strict=True)) for name, end in places.items()})

    def lift(self):
        self.touch(**{f"f{number}": None for number in self.fingers})

    # -- what somebody sees there ------------------------------------------------------------------------------
    def seen(self, name):
        """The middle of a part of the picture as a point of the projection, or None if it is not there."""
        part = self.world.controls[name]
        if not part.visible:
            return None
        _, _, wide, high = self.place
        x, y = part.frame.x + part.frame.w / 2, part.frame.y + part.frame.h / 2
        return x / wide * touchosc.PICTURE[0] - touchosc.RIM, y / high * touchosc.PICTURE[1] - touchosc.RIM

    def handles(self):
        return np.array([at for number in range(1, touchosc.CORNERS + 1) if (at := self.seen(f"corner {number}"))])

    @property
    def title(self):
        return self.world.controls["chosen zone"]["values"].text


@pytest.fixture()
def studio(studio):
    studio.sync = Sync(studio, network=False)
    studio.sync.osc.mode = "paired"
    square = shapes.rectangle(200 / W, 200 / H, 440 / W, 440 / H)
    studio.plans.change(Mapping(zones=(Zone("z1", "Everything", layers=("l1",)), Zone("z2", "Door", points=square, layers=("l1",)),
                                       Zone("z3", "Lamp", points=((0.7, 0.3), (0.8, 0.3), (0.75, 0.6)), layers=("l1",), shape="polygon"))))
    yield studio
    studio.sync.close()


@pytest.fixture(params=["tablet", "phone"])
def app(request, studio):
    return App(studio, phone=request.param == "phone")


def corners(studio, number):
    return shapes.pixels(studio.plans.mapping.zone(number).points)


def choose(app, name):
    """With the arrows beside the picture."""
    for _ in range(4):
        if app.title == name:
            return
        app.notify("zone", 1)
        app.run(0.1)
    raise AssertionError(app.title)


@pytest.mark.parametrize("units", UNITS.values(), ids=UNITS)
def test_two_fingers_move_turn_and_size_a_shape_whatever_the_places_are_counted_from(studio, units):
    app = App(studio, units=units)
    app.touch(f1=(280, 320))
    app.touch(f2=(360, 320))
    app.drag(f1=(400, 240), f2=(400, 400))
    app.lift()
    app.run(0.3)
    now = corners(studio, "z2")
    assert math.dist(*now[:2]) == pytest.approx(480, abs=2) and np.allclose(now.mean(0), (400, 320), atol=2)
    across, down = now[1] - now[0]
    assert 84 < math.degrees(math.atan2(down, across)) < 91, "turned by a quarter, without the little bit that a hand always turns"
    assert app.title == "Door"
    np.testing.assert_allclose(app.handles(), now, atol=0.6)


def test_every_finger_has_a_corner_of_its_own(app, studio):
    choose(app, "Door")
    app.touch(f1=(202, 202), f2=(438, 202), f3=(438, 438), f4=(202, 438))
    app.drag(f1=(140, 140), f2=(520, 180), f3=(560, 520), f4=(120, 500))
    app.lift()
    app.run(0.3)
    assert np.abs(corners(studio, "z2") - ((140, 140), (520, 180), (560, 520), (120, 500))).max() < 24
    np.testing.assert_allclose(app.handles(), corners(studio, "z2"), atol=0.6)
    studio.plans.undo()
    np.testing.assert_allclose(corners(studio, "z2")[0], (200, 200), atol=0.1)


def test_a_number_that_the_app_uses_again_is_another_finger(app, studio):
    app.touch(f1=(320, 320))
    app.drag(f1=(340, 400))
    before = corners(studio, "z2")
    app.touch(f1=None)
    app.touch(f1=(960, 330))
    np.testing.assert_array_equal(corners(studio, "z2"), before)
    app.drag(f1=(960, 400))
    np.testing.assert_array_equal(corners(studio, "z2"), before)
    assert app.title == "Lamp" and len(app.handles()) == 3


def test_a_finger_that_rests_is_not_forgotten_and_one_that_goes_is(app, studio):
    app.touch(f1=(320, 320))
    app.sent.clear()
    app.run(2)
    known = studio.sync.osc.tablets.known["iPad"]
    assert known.grasp.busy and 6 <= sum(path == FINGERS for path, *_ in app.sent) <= 10, "a few times a second is enough while nothing moves"
    app.sent.clear()
    app.lift()
    app.run(1)
    fingers = [values for path, *values in app.sent if path == FINGERS]
    assert not known.grasp.busy and len(fingers) == 3 and all(len(values) == 3 for values in fingers), "said three times, because messages get lost"


def test_the_picture_follows_what_is_changed_elsewhere(app, studio):
    assert app.title == "Tap a zone" and app.seen("no zone") is None and not len(app.handles())
    choose(app, "Door")
    assert app.seen("zone 2") is None and app.seen("zone 3") and app.seen("name 2") == pytest.approx((320, 320), abs=0.5)
    assert app.seen("name 1")[1] < 60, "what covers everything has its name at the edge"
    studio.plans.change(studio.plans.mapping.with_zone("z2", points=shapes.rectangle(0.5, 0.5, 0.7, 0.9)))
    app.run(0.2)
    np.testing.assert_allclose(app.handles(), corners(studio, "z2"), atol=0.6)
    studio.plans.change(Mapping(zones=studio.plans.mapping.zones[:1]))
    app.run(0.2)
    assert app.title == "Tap a zone" and not len(app.handles())
    choose(app, "Everything")
    studio.plans.change(Mapping(zones=()))
    app.run(0.2)
    assert app.title == "No zone" and app.seen("no zone") and app.seen("zone 1") is None and not len(app.handles())


def test_arrows_go_through_the_zones_and_the_wall_shows_the_chosen_one(app, studio):
    seen = []
    for by in 1, 1, 1, 1, -1:
        app.notify("zone", by)
        app.run(0.1)
        seen.append(app.title)
    assert seen == ["Everything", "Door", "Lamp", "Everything", "Lamp"]
    assert studio.pointing[0] == "z3"


def test_lines_go_from_corner_to_corner_and_nothing_leaves_the_picture(app, studio):
    studio.plans.change(studio.plans.mapping.with_zone("z2", points=((-0.4, 0.2), (1.4, 0.2), (1.4, 0.8), (-0.4, 0.8))))
    choose(app, "Door")
    dots = [app.seen(f"dot {number}") for number in range(1, touchosc.CORNERS + 1)]
    assert sum(dot is not None for dot in dots) == touchosc.CORNERS - 4
    _, _, wide, high = app.place
    for name, part in app.world.controls.items():
        if part.visible and name.split()[0] in ("corner", "dot", "zone"):
            assert part.frame.x >= -touchosc.HANDLE and part.frame.x + part.frame.w <= wide + touchosc.HANDLE and part.frame.y >= -touchosc.HANDLE and part.frame.y + part.frame.h <= high + touchosc.HANDLE
