"""Mapping: geometry, the model and its file, setlists, streams on zones, and the load."""

from dataclasses import asdict, replace
from io import BytesIO
import itertools
import json
import math
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from motion_studio.app import Show
from motion_studio.engine.render import Texture
from motion_studio.lightshow import library as collection, masks, media, shapes
from motion_studio.lightshow.compose import Compositor
from motion_studio.lightshow.mapping import MOST_LAYERS, Content, Entry, Layer, Mapping, Mistake, Plans, Setlist, Zone, adjusted, edited
from motion_studio.lightshow.parameters import Parameter, Registry
from motion_studio.lightshow.setlist import Metronome, Runner, Step
from motion_studio.lightshow.stage import FRAME, SIZES, Costs, Measured, Stage


# -- geometry -----------------------------------------------------------------------------------
def test_a_picture_lies_on_a_surface_as_its_corners_say():
    corners = ((100, 50), (900, 200), (800, 650), (150, 600))
    matrix = shapes.perspective(corners)
    np.testing.assert_allclose(shapes.through(matrix, shapes.UNIT), corners, atol=1e-6)
    middle = shapes.through(matrix, [(0.5, 0.5)])[0]
    # The diagonals of a flat surface cross in its middle, from wherever somebody looks at it.
    (x1, y1), (x3, y3), (x2, y2), (x4, y4) = corners[0], corners[2], corners[1], corners[3]
    assert (x3 - x1) * (middle[1] - y1) - (y3 - y1) * (middle[0] - x1) == pytest.approx(0, abs=1e-3)
    assert (x4 - x2) * (middle[1] - y2) - (y4 - y2) * (middle[0] - x2) == pytest.approx(0, abs=1e-3)


def test_outlines():
    square = ((0, 0), (1, 0), (1, 1), (0, 1))
    assert shapes.convex(square) and shapes.convex(square[::-1]) and shapes.area(square) == 1 and shapes.area(square[::-1]) == -1
    assert not shapes.convex(((0, 0), (1, 0), (0.2, 0.2), (0, 1))) and not shapes.convex(((0, 0), (1, 1), (1, 0), (0, 1)))
    assert shapes.crossing(((0, 0), (1, 1), (1, 0), (0, 1))) and not shapes.crossing(square)
    assert shapes.proportion(((0, 0), (200, 0), (200, 100), (0, 100))) == 2


# -- the model ------------------------------------------------------------------------------------
def example():
    return Mapping(
        (Layer("l1", "Show"), Layer("l2", "Logo", Content("color", color=(255, 0, 0)), opacity=0.5, blend="add")),
        (Zone("z1", "Wall", points=((0.1, 0.1), (0.5, 0.2), (0.5, 0.8), (0.1, 0.9)), layers=("l1", "l2"), fit="stretch", turn=1),
         Zone("z2", "Star", "polygon", points=((0.6, 0.1), (0.9, 0.5), (0.7, 0.9)), layers=("l2",), soft=0.3)))


def test_a_mapping_survives_its_way_through_json():
    assert Mapping.read(json.loads(json.dumps(asdict(example())))) == example()
    assert Mapping.read({}) == Mapping((), ())


@pytest.mark.parametrize("change, says", [
    ({"layers": 5}, "list"), ({"layers": [{"id": "l1"}, {"id": "l1"}]}, "same number"), ({"layers": [{"id": "../x"}]}, "number"),
    ({"layers": [{"id": f"l{i}"} for i in range(MOST_LAYERS + 1)]}, "no more"), ({"layers": [{"id": "a", "opacity": "1"}]}, "number"),
    ({"layers": [{"id": "a", "opacity": math.nan}]}, "number"), ({"layers": [{"id": "a", "blend": "x"}]}, "blend"), ({"layers": ["a"]}, "layer"),
    ({"layers": [{"id": "a", "content": {"kind": "visual"}}]}, "choose"), ({"layers": [{"id": "a", "content": {"kind": "picture", "key": "../../etc/passwd"}}]}, "file"),
    ({"layers": [{"id": "a", "content": {"kind": "color", "color": [1, 2]}}]}, "three"), ({"layers": [{"id": "a", "on": 1}]}, "true or false"),
    ({"zones": [{"id": "a", "points": [[0, 0], [1, 0], [0.1, 0.1], [0, 1]]}]}, "flat"), ({"zones": [{"id": "a", "points": [[0, 0], [1, 0]]}]}, "corners"),
    ({"zones": [{"id": "a", "shape": "polygon", "points": [[0, 0], [1, 1], [1, 0], [0, 1]]}]}, "crosses"), ({"zones": [{"id": "a", "points": [5]}]}, "list"),
    ({"zones": [{"id": "a", "shape": "polygon", "points": [[0, 0]] * 5}]}, "crosses"), ({"zones": [{"id": "a", "points": [[0, "1"]] * 4}]}, "number"),
])
def test_what_makes_no_sense_is_refused_with_a_reason(change, says):
    with pytest.raises(Mistake, match=says):
        Mapping.read(change)


def test_numbers_are_kept_within_their_limits_and_unknown_layers_are_dropped():
    mapping = Mapping.read({"layers": [{"id": "a", "opacity": 7}], "zones": [{"id": "z", "layers": ["a", "a", "gone"], "soft": -3, "turn": 9, "points": [[-9, 0], [9, 0], [1, 1], [0, 1]]}]})
    zone = mapping.zones[0]
    assert mapping.layers[0].opacity == 1 and (zone.layers, zone.soft, zone.turn, zone.points[0][0], zone.points[1][0]) == (("a",), 0, 0, -0.5, 1.5)


@pytest.mark.parametrize("entry, says", [
    ({}, "visual"), ({"kind": "shuffle", "pool": "picks"}, "some visuals"), ({"key": "k", "length": True}, "number"), ({"key": "k", "unit": "beats"}, "unit"),
    ({"key": "k", "change": "wipe"}, "transition"), ({"kind": "shuffle", "pool": "x"}, "pool"),
])
def test_entries_are_checked(entry, says):
    with pytest.raises(Mistake, match=says):
        Setlist.read({"entries": [{"id": "e1", **entry}]})


# -- the file ---------------------------------------------------------------------------------------
def test_everything_is_there_after_a_restart(tmp_path):
    plans = Plans(tmp_path / "m.json")
    plans.change(example())
    plans.switch(True)
    plans.save_as("  Main   stage ")
    plans.put_setlist("Friday", Setlist((Entry("e1", key="abc", length=8, unit="bars"),), "stop"))
    plans.save()
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))["now"] == json.loads(json.dumps(asdict(example())))
    again = Plans(tmp_path / "m.json")
    assert (again.mapping, again.on, again.name) == (example(), True, "Main stage") and again.setlists["Friday"].entries[0].unit == "bars"
    assert [file.name for file in tmp_path.iterdir()] == ["m.json"] and not again.report()["changed"]
    again.change(replace(example(), zones=()))
    assert again.report()["changed"]
    again.load("Main stage")
    assert again.mapping == example()
    with pytest.raises(Mistake):
        again.load("gone")


def test_damaged_files_never_stop_the_show(tmp_path):
    file = tmp_path / "m.json"
    for text in "", "[]", "{", '{"now": 5, "saved": [], "setlists": 3, "name": "x"}', '{"now": {"layers": [{"id": 1}]}}', "\0\0":
        file.write_text(text, encoding="utf-8")
        plans = Plans(file)
        assert plans.mapping == Mapping() and not plans.on and not plans.saved
    good, bad = asdict(example()), {"layers": [{"id": "?"}]}
    file.write_text(json.dumps({"on": True, "now": bad, "saved": {"good": good, "bad": bad}}), encoding="utf-8")
    plans = Plans(file)
    assert list(plans.saved) == ["good"] and plans.mapping == Mapping()


def test_undo_takes_back_a_whole_movement(tmp_path):
    plans, first = Plans(tmp_path / "m.json"), Mapping()
    for i in range(5):
        plans.change(first.with_layer("l1", opacity=i / 10), "fader")
    moved = plans.mapping
    plans.change(moved.with_layer("l1", on=False))
    assert plans.undo() and plans.mapping == moved
    assert plans.undo() and plans.mapping == first and not plans.undo()
    assert plans.undo(back=False) and plans.mapping == moved
    plans.change(first.with_layer("l1", name="New"))
    assert not plans.report()["redo"]


def test_a_renamed_setlist_stays_on_its_layers(tmp_path):
    plans = Plans(tmp_path / "m.json")
    plans.put_setlist("A", Setlist())
    plans.put_setlist("B", Setlist())
    plans.change(Mapping((Layer("l1", "x", Content("setlist", "A", "A")),), ()))
    plans.put_setlist("C", Setlist(end="stop"), old="A")
    assert plans.mapping.layers[0].content.key == "C" and sorted(plans.setlists) == ["B", "C"]
    with pytest.raises(Mistake, match="this name"):
        plans.put_setlist("B", Setlist(), old="C")


# -- setlists -------------------------------------------------------------------------------------------
class Drummer(Metronome):
    tempo = 90.0

    def tick(self, dt):
        self.beat += dt * self.tempo / 60


def follow(setlist, seconds, clock=None, runner=None, act=()):
    """Let time pass. Returns [(when, step)], where each step begins as soon as it is due. ``act`` are things to do at a time."""
    clock = clock or Metronome()
    runner = runner or Runner(setlist, clock)
    found, act = [], dict(act)
    for i in range(round(seconds * 64)):
        for when in [when for when in act if when <= i / 64]:
            act.pop(when)(runner)
        if runner.due:
            runner.begin(runner.wanted)
            found.append((i / 64, runner.step))
        clock.tick(1 / 64)
        runner.pass_by(1 / 64)
    return found


def visuals(*lengths, end="loop", **facts):
    return Setlist(tuple(Entry(f"e{i}", key=f"k{i}", length=length, **facts) for i, length in enumerate(lengths)), end)


def test_entries_follow_each_other_and_begin_again():
    assert follow(visuals(2, 3), 11) == [(0, Step(0)), (2, Step(1)), (5, Step(0)), (7, Step(1)), (10, Step(0))]
    assert follow(visuals(2, 3, end="stop"), 20) == [(0, Step(0)), (2, Step(1))]
    assert follow(Setlist(), 3) == []


def test_bars_end_on_the_first_beat_and_never_drift():
    clock = Drummer()
    clock.beat = 1.3        # somebody starts it in the middle of a bar
    found = follow(visuals(2, 1, unit="bars"), 60, clock)
    beats = [1.3 + when * 1.5 for when, _ in found[1:]]
    assert len(beats) > 10 and all(min(beat % 4, 4 - beat % 4) < 0.05 for beat in beats)
    assert np.diff(beats)[:4] == pytest.approx([4, 8, 4, 8], abs=0.05)


def test_hold_waits_for_somebody():
    setlist = Setlist((Entry("a", key="a", hold=True), Entry("b", key="b", length=5)))
    assert follow(setlist, 30) == [(0, Step(0))]
    assert follow(setlist, 14, act={4: lambda runner: runner.go()}) == [(0, Step(0)), (4, Step(1)), (9, Step(0))]


def test_a_shuffle_shows_several_visuals():
    setlist = Setlist((Entry("a", "shuffle", length=5, every=2), Entry("b", key="b", length=3)))
    assert follow(setlist, 9) == [(0, Step(0)), (2, Step(0, 1)), (4, Step(0, 2)), (5, Step(1)), (8, Step(0))]


def test_next_back_and_jump():
    going = {1: lambda runner: runner.go(), 2: lambda runner: runner.go(-1), 3: lambda runner: runner.jump(2), 4: lambda runner: runner.jump(9)}
    assert follow(visuals(10, 10, 10), 5, act=going) == [(0, Step(0)), (1, Step(1)), (2, Step(0)), (3, Step(2))]


def test_a_pause_stops_the_time_and_nothing_else():
    act = {1: lambda runner: runner.pause(True), 2: lambda runner: runner.pause(True), 4: lambda runner: runner.pause(False), 4.5: lambda runner: runner.pause(False)}
    assert follow(visuals(2, 3), 10, act=act) == [(0, Step(0)), (5, Step(1)), (8, Step(0))]
    # Somebody may go on during a pause. The new entry waits as well.
    act = {1: lambda runner: runner.pause(True), 3: lambda runner: runner.go(), 9: lambda runner: runner.pause(False)}
    assert follow(visuals(2, 3), 13, act=act) == [(0, Step(0)), (3, Step(1)), (12, Step(0))]


def test_changes_are_still_on_the_first_beat_after_a_pause():
    clock = Drummer()
    act = {3.1: lambda runner: runner.pause(True), 7.0: lambda runner: runner.pause(False)}     # from beat 4.65 to beat 10.5
    found = follow(visuals(4, 1, unit="bars"), 40, clock, act=act)
    beats = [when * 1.5 for when, _ in found]
    assert all(min(beat % 4, 4 - beat % 4) < 0.05 for beat in beats) and beats[1] in (pytest.approx(20, abs=0.05), pytest.approx(24, abs=0.05))
    assert np.diff(beats[1:4]) == pytest.approx([4, 16], abs=0.05), "what follows has its whole length"


def test_a_setlist_may_be_edited_while_it_plays():
    setlist = visuals(10, 10, 10)
    runner = Runner(setlist, Metronome())
    follow(setlist, 4, runner.clock, runner)
    a, b, c = setlist.entries
    runner.edit(Setlist((c, a, b)))
    assert runner.step == Step(1) and runner.left() == pytest.approx(6, abs=0.02) and runner.wanted == Step(2)
    runner.edit(Setlist((c, replace(a, length=5), b)))
    assert runner.left() == pytest.approx(1, abs=0.02) and runner.passed() == pytest.approx(0.8, abs=0.01)
    runner.edit(Setlist((c, b)))
    assert runner.due and runner.wanted == Step(1)
    runner.edit(Setlist())
    assert not runner.due and runner.wanted is None


# -- zones on the display -----------------------------------------------------------------------------------
def settled(compositor, zones):
    """The places of zones as soon as they are all there in full size."""
    for _ in range(1000):
        places = compositor.places(zones)
        if len(places) == len(zones) and all(place.holds(zone) and (place.mask is None or place.mask.done) for zone, place in places):
            return places
    raise AssertionError("some outlines are never painted")


def painted(gfx, picture, *zones, ground=(0, 0, 0), much=1.0, blend="normal"):
    ren, compositor = gfx.ren, Compositor(gfx.ren)
    ren.clear((*ground, 255))
    places = settled(compositor, zones)
    for _, place in places:
        compositor.draw(place, picture, much, blend)
    seen = ren.screenshot().astype(int)
    assert ren.gl.glGetError() == 0
    ren.present()
    return seen


def quarters(ren, width=200, height=100):
    """Red, green / blue, white."""
    pixels = np.zeros((height, width, 3), np.uint8)
    pixels[:height // 2, :width // 2], pixels[:height // 2, width // 2:] = (255, 0, 0), (0, 255, 0)
    pixels[height // 2:, :width // 2], pixels[height // 2:, width // 2:] = (0, 0, 255), (255, 255, 255)
    return Texture.from_array(ren, pixels)


RED, GREEN, BLUE, WHITE, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)


def near(pixel, color, by=3):
    return np.abs(np.asarray(pixel) - color).max() <= by


BOX = shapes.rectangle(0.25, 0.25, 0.75, 0.75)      # 320 to 960 and 180 to 540


@pytest.mark.parametrize("facts, corners", [
    ({"fit": "stretch"}, (RED, GREEN, WHITE, BLUE)), ({"fit": "stretch", "turn": 1}, (BLUE, RED, GREEN, WHITE)), ({"fit": "stretch", "turn": 2}, (WHITE, BLUE, RED, GREEN)),
    ({"fit": "stretch", "flip": True}, (GREEN, RED, BLUE, WHITE)), ({"fit": "cover"}, (RED, GREEN, WHITE, BLUE)),
    ({"fit": "contain"}, (BLACK, BLACK, BLACK, BLACK)),
])
def test_a_picture_in_a_zone(gfx, facts, corners):
    seen = painted(gfx, quarters(gfx.ren), Zone("z", points=BOX, **facts))
    for (x, y), color in zip(((325, 185), (955, 185), (955, 535), (325, 535)), corners, strict=True):
        assert near(seen[y, x], color)
    assert near(seen[170, 400], BLACK) and near(seen[300, 310], BLACK) and near(seen[300, 970], BLACK)
    if facts["fit"] == "contain":  # twice as wide as high in a zone of 640 x 360: 320 high
        assert near(seen[196, 600], BLACK) and near(seen[204, 600], RED) and near(seen[516, 700], WHITE)


def test_a_window_shows_what_is_behind_it(gfx):
    seen = painted(gfx, quarters(gfx.ren, 160, 90), Zone("z", points=shapes.rectangle(0.4, 0.4, 0.9, 0.6)))
    assert near(seen[300, 520], RED) and near(seen[300, 1140], GREEN) and near(seen[420, 520], BLUE) and near(seen[420, 1140], WHITE) and near(seen[200, 520], BLACK)


def test_perspective_brings_every_corner_to_its_place(gfx):
    corners = ((0.2, 0.1), (0.9, 0.3), (0.8, 0.9), (0.1, 0.7))
    seen = painted(gfx, quarters(gfx.ren), Zone("z", points=corners, fit="stretch"))
    matrix = shapes.perspective(shapes.pixels(corners))
    for (u, v), color in {(0.05, 0.05): RED, (0.95, 0.05): GREEN, (0.95, 0.95): WHITE, (0.05, 0.95): BLUE, (0.47, 0.47): RED, (0.53, 0.53): WHITE}.items():
        x, y = shapes.through(matrix, [(u, v)])[0]
        assert near(seen[round(y), round(x)], color)
    assert near(seen[60, 1200], BLACK) and near(seen[700, 100], BLACK)


@pytest.mark.parametrize("outside", [False, True])
def test_a_star_an_ellipse_and_what_is_around_them(gfx, outside):
    star = tuple((0.5 + 0.4 * (1 if i % 2 else 0.4) * math.sin(i * math.pi / 5), 0.5 + 0.4 * (1 if i % 2 else 0.4) * math.cos(i * math.pi / 5)) for i in range(10))
    y, x = np.mgrid[0:720, 0:1280] + 0.5
    inside = np.zeros((720, 1280), bool)
    for (ax, ay), (bx, by) in itertools.pairwise([*shapes.pixels(star), shapes.pixels(star)[0]]):
        inside ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay + 1e-12) + ax)
    seen = painted(gfx, WHITE, Zone("z", "", "polygon", points=star, outside=outside))[:, :, 0]
    assert ((seen > 127) != (inside ^ outside)).mean() < 0.001 and ((seen > 5) & (seen < 250)).any(), "with smooth edges"
    seen = painted(gfx, WHITE, Zone("z", "", "ellipse", points=BOX, outside=outside))[:, :, 0]
    round_ = ((x - 640) / 320) ** 2 + ((y - 360) / 180) ** 2 < 1
    assert ((seen > 127) != (round_ ^ outside)).mean() < 0.001


def test_a_soft_edge_fades_to_the_middle(gfx):
    row = painted(gfx, WHITE, Zone("z", points=BOX, soft=0.5))[360, :, 0]
    assert row[322] < 10 and 100 < row[365] < 156 and row[415] > 250 and (np.diff(row[320:410]) >= 0).all() and abs(row[365] - row[1279 - 365]) < 4


@pytest.mark.parametrize("blend, much, result", [
    ("normal", 1, (200, 100, 0)), ("normal", 0.5, (125, 100, 50)), ("add", 1, (250, 200, 100)), ("add", 0.5, (150, 150, 100)), ("screen", 1, (211, 161, 100)),
    ("multiply", 1, (39, 39, 0)), ("multiply", 0.5, (45, 70, 50)), ("lighten", 1, (200, 100, 100)), ("lighten", 0.4, (80, 100, 100)), ("darken", 1, (50, 100, 0)),
    ("darken", 0.8, (50, 100, 51)), ("subtract", 1, (0, 0, 100)), ("subtract", 0.2, (10, 80, 100)), ("exclusion", 1, (172, 122, 100)),
])
def test_ways_to_mix(gfx, blend, much, result):
    color = painted(gfx, (200, 100, 0), Zone("z"), ground=(50, 100, 100), much=much, blend=blend)[300, 300]
    assert near(color, result, 2)
    masked = painted(gfx, (200, 100, 0), Zone("z", points=((0.1, 0.1), (0.9, 0.2), (0.9, 0.9), (0.1, 0.9))), ground=(50, 100, 100), much=much, blend=blend)
    assert near(masked[300, 300], result, 2) and near(masked[20, 20], (50, 100, 100))


# -- masks ---------------------------------------------------------------------------------------------------------
def star(corners=32, middle=(640, 360), size=(576, 324), inner=0.6, turn=0.0):
    way = np.arange(corners) * 2 * math.pi / corners + turn
    far = np.where(np.arange(corners) % 2, inner, 1.0)
    return np.c_[middle[0] + size[0] * far * np.cos(way), middle[1] + size[1] * far * np.sin(way)]


def cover(points, box, soft, outside):
    """How much of a zone is at each place, from the distance to every side."""
    x, y = np.meshgrid(np.arange(box[0], box[2]) + 0.5, np.arange(box[1], box[3]) + 0.5)
    near, inside = np.full(x.shape, np.inf), np.zeros(x.shape, bool)
    for (ax, ay), (bx, by) in zip(points, np.roll(points, -1, 0), strict=True):
        ex, ey = bx - ax, by - ay
        along = np.clip(((x - ax) * ex + (y - ay) * ey) / (ex * ex + ey * ey), 0, 1)
        near = np.minimum(near, np.hypot(x - ax - along * ex, y - ay - along * ey))
        inside ^= ((ay > y) != (by > y)) & (x < ex * (y - ay) / (ey or 1) + ax)
    much = np.clip(near / soft, 0, 1) * inside if soft else np.clip(0.5 + np.where(inside, near, -near), 0, 1)
    much = much * much * (3 - 2 * much) if soft else much
    return 255 * (1 - much if outside else much)


def seen_through(ren, mask):
    """The image of a mask in the size of its zone."""
    ren.flush()
    pixels = Image.fromarray(ren.read(mask.image)[:, :, 3])
    return np.asarray(pixels.resize(mask.size, Image.Resampling.BILINEAR), float)


SMALL_STAR, HOOK = star(12, (200, 150), (150, 110)), np.array(((60, 40), (340, 40), (340, 260), (230, 260), (230, 120), (60, 120)), float)


@pytest.mark.parametrize("outside", [False, True])
@pytest.mark.parametrize("soft", [0, 5, 20, 60])
@pytest.mark.parametrize("points", [SMALL_STAR, SMALL_STAR[::-1], HOOK, masks.ellipse(((50, 60), (330, 30), (350, 250), (90, 230)))], ids=["star", "backward", "hook", "ellipse"])
def test_a_mask_is_what_the_distances_say(gfx, points, soft, outside):
    ren, box = gfx.ren, (0.0, 0.0, 400.0, 300.0) if outside else shapes.box(points, 1)
    wanted, mask = cover(points, box, soft, outside), masks.Mask(points, box, soft, outside)
    ren.clear()
    mask.begin(ren, math.inf)
    off = np.abs(seen_through(ren, mask) - wanted)
    assert mask.done and off.mean() < 0.6 and (off > 12).mean() < 2e-4
    mask.begin(ren, 0)      # as small as it may be
    off = np.abs(seen_through(ren, mask) - wanted)
    assert mask.image.tex.width <= 50 and off.mean() < 12 and (off > 128).mean() < 0.03, "only a strip along the edge differs"
    assert ren.gl.glGetError() == 0


def test_soft_edges_need_no_extension(gfx, monkeypatch):
    monkeypatch.setattr(gfx.ren, "compares", False)
    row = painted(gfx, WHITE, Zone("z", points=BOX, soft=0.5))[360, :, 0]
    assert row[322] < 10 and 100 < row[365] < 156 and row[415] > 250


def filled(quads, size, rows):
    """How many points of an image quads fill in some of its rows, counted row by row."""
    ring = quads[:, (0, 1, 3, 2), :2].astype(float) * (size[0] / 1280, size[1] / 720)
    y = np.arange(*(rows or (0, size[1])))[:, None, None] + 0.5
    a, b = ring[None], np.roll(ring, -1, 1)[None]
    crossed = (a[..., 1] > y) != (b[..., 1] > y)
    x = a[..., 0] + (y - a[..., 1]) / np.where(crossed, b[..., 1] - a[..., 1], 1) * (b[..., 0] - a[..., 0])
    left, right = np.where(crossed, x, np.inf).min(2), np.where(crossed, x, -np.inf).max(2)
    return np.clip(np.minimum(right, size[0]) - np.maximum(left, 0), 0, None).sum()


@pytest.fixture()
def work(gfx, monkeypatch):
    """A function that paints the masks of zones for one frame, and tells how many points that has filled."""
    ren, compositor, counted, onto = gfx.ren, Compositor(gfx.ren), [], []
    quads, draw_to = ren.quads, ren.draw_to
    monkeypatch.setattr(ren, "draw_to", lambda target, clear=None: (onto.append(target), draw_to(target, clear)))

    def counting(shader, corners, *more, blend, rows=None, **facts):
        size = onto[-1].tex.width, onto[-1].tex.height
        if shader is ren.grid_shader(masks._SMOOTH) and blend == "empty" or rows is None and blend == "invert" and len(corners) > 1:
            counted.append(size[0] * (rows[1] - rows[0] if rows else size[1]) * masks.TOUCH)    # the first one for this part of the image
        counted.append(filled(corners, size, rows))
        quads(shader, corners, *more, blend=blend, rows=rows, **facts)

    monkeypatch.setattr(ren, "quads", counting)

    def frame(zones):
        counted.clear()
        ren.clear()
        places = compositor.places(zones)
        assert all(place.mask.image is not None for _, place in places), "what is there can be shown"
        ren.present()
        return sum(counted), [place.mask for _, place in places]
    return frame


def polygon(number, points, **facts):
    return Zone(f"z{number}", "", "polygon", points=tuple(map(tuple, points / shapes.STAGE)), **facts)


def test_a_mapping_that_is_turned_on_does_not_stop_the_show(gfx, work):
    zones = [polygon(i, star(turn=i / 20), soft=(0, 0, 0.02, 0.3)[i % 4], outside=i % 5 == 4) for i in range(10)]
    frames, there, found = [], [], []
    while (len(found) < 10 or not all(mask.done for mask in found)) and len(frames) < 200:
        took, found = work(zones)
        frames.append(took)
        there.append(len(found))
    assert there[:6] == [2, 4, 6, 8, 10, 10], "some of them in each frame"
    assert max(frames[:5]) < 1.1 * masks.BUDGET and max(frames[5:]) < 1.25 * masks.SPARE and len(frames) < 110
    assert work(zones)[0] == 0, "and then there is nothing left to do"
    for zone, mask in zip(zones, found, strict=True):
        at_once = masks.Mask(shapes.pixels(zone.points), mask.box, mask.soft, zone.outside)
        at_once.begin(gfx.ren, math.inf)
        gfx.ren.flush()
        np.testing.assert_array_equal(gfx.ren.read(mask.image), gfx.ren.read(at_once.image), "nobody sees that it was painted in parts")


def test_a_zone_that_is_wider_than_the_display(gfx):
    points, box = star(24, (900, 200), (900, 200)), (0.0, 0.0, 1800.0, 400.0)
    in_parts, at_once = masks.Mask(points, box, 0, False), masks.Mask(points, box, 0, False)
    at_once.begin(gfx.ren, math.inf)
    in_parts.begin(gfx.ren, 0)
    while not in_parts.done:
        in_parts.improve(gfx.ren, masks.SPARE)
    gfx.ren.flush()
    assert in_parts.image.tex.width == 1800
    np.testing.assert_array_equal(gfx.ren.read(in_parts.image), gfx.ren.read(at_once.image), "also at the right end, which no display would show")


def test_a_corner_that_is_dragged(gfx, work):
    points = star()
    for _ in range(20):
        points[0] += (2, -3)
        took, (mask,) = work([polygon(1, points)])
        assert took < masks.BUDGET / 5 and mask.image.tex.width < 400
    assert np.abs(seen_through(gfx.ren, mask) - cover(points, mask.box, 0, False)).mean() < 6, "it follows the hand"
    small = star(32, (300, 300), (100, 100))
    assert work([polygon(2, small)])[1][0].done, "a small zone is painted in full size at once"
    frames = 0
    while not mask.done:
        took, (mask,) = work([polygon(1, points)])
        frames += 1
        assert took < 1.25 * masks.SPARE
    assert masks.REST < frames < masks.REST + 15 and mask.image.tex.width == mask.size[0]


@pytest.mark.parametrize("facts", [{"shape": "ellipse"}, {"shape": "figure", "figure": "star", "soft": 0.3}, {"shape": "text", "text": "8"},
                                   {"shape": "ellipse", "path": ((0.3, 0.3), (0.6, 0.3))}])
def test_a_shape_that_is_moved_takes_its_image_along_and_gets_a_new_one_when_it_rests(gfx, work, facts):
    def zone(step):
        return Zone("z1", "", points=shapes.rectangle(*(round(at + step * by, 5) for at, by in zip((0.2, 0.3, 0.3, 0.5), (0.00123, 0.00077) * 2, strict=True))), fit="cover", **facts)

    def look(compositor, zone):
        gfx.ren.clear()
        for _, place in compositor.places([zone]):
            compositor.draw(place, (255, 255, 255))
        seen = gfx.ren.screenshot().astype(int)[:, :, 0]
        gfx.ren.present()
        return seen

    _, (mask,) = work([zone(0)])
    for step in range(1, 40):
        assert work([zone(step)]) == (0, [mask]), "nothing is painted while it moves"
    compositor = Compositor(gfx.ren)
    settled(compositor, [zone(0)])
    for step in 7, 23, 39:
        assert np.abs(look(compositor, zone(step)) - look(Compositor(gfx.ren), zone(step))).mean() < 0.12, "it is where it belongs"
    for _ in range(masks.REST + 3):
        look(compositor, zone(39))
    np.testing.assert_array_equal(look(compositor, zone(39)), look(Compositor(gfx.ren), zone(39)), "as if it had always been there")
    assert not compositor._places["z1"].lent


@pytest.mark.parametrize("facts", [{"shape": "rectangle"}, {"shape": "ellipse"}, {"shape": "figure", "figure": "star", "soft": 0.1}, {"shape": "text", "text": "8"},
                                   {"shape": "ellipse", "path": ((0.3, 0.3), (0.6, 0.3))}])
def test_a_shape_that_is_turned_and_sized_takes_its_image_along_too(gfx, work, facts):
    corners = shapes.pixels(shapes.rectangle(0.4, 0.4, 0.55, 0.65))

    def zone(step, stretched=0.0):
        turned, size, middle = 0.2 + step * 0.031, 1 + 0.6 * math.sin(step / 25), corners.mean(0)
        way = np.array(((math.cos(turned), -math.sin(turned)), (math.sin(turned), math.cos(turned)))) * size
        places = (corners - middle) @ way.T + middle + (step * 1.7, step * 0.9)
        places[0, 0] += stretched
        return Zone("z1", "", points=tuple((round(x / 1280, 5), round(y / 720, 5)) for x, y in places.tolist()), fit="cover", **facts)

    def look(compositor, zone):
        places = compositor.places([zone])
        gfx.ren.clear()
        for zone, place in places:
            compositor.draw(place, (255, 255, 255), shift=(math.cos(0.2), math.sin(0.2), 40.0, -90.0) if zone.path else (1.0, 0.0, 0.0, 0.0))
        seen = gfx.ren.screenshot().astype(int)[:, :, 0]
        gfx.ren.present()
        return seen

    _, (mask,) = work([zone(0)])
    for step in range(1, 45):
        assert work([zone(step)]) == (0, [mask]), "nothing is painted meanwhile"
    compositor = Compositor(gfx.ren)
    settled(compositor, [zone(0)])
    for step in 7, 23, 44, 60:
        settled(fresh := Compositor(gfx.ren), [zone(step)])
        far = np.abs(look(compositor, zone(step)) - look(fresh, zone(step)))
        assert far.mean() < 0.5 and compositor._places["z1"].mask is not fresh._places["z1"].mask, "it is where it belongs"
    for _ in range(masks.REST + 3):
        look(compositor, zone(60))
    np.testing.assert_array_equal(look(compositor, zone(60)), look(Compositor(gfx.ren), zone(60)), "as if it had always been there")
    painted, (other,) = work([zone(44, stretched=4)])
    assert painted > 0 and other is not mask, "one corner alone makes another outline"


def test_a_shape_that_comes_from_outside_of_the_display_gets_the_rest_of_its_outline(work):
    def zone(left, **facts):
        return Zone("z1", "", "ellipse", shapes.rectangle(left, 0.3, left + 0.1, 0.5), **facts)
    _, (mask,) = work([zone(-0.05)])
    assert work([zone(0.05)])[1] != [mask], "half of it was missing"
    _, (mask,) = work([zone(0.05, outside=True)])
    assert work([zone(0.06, outside=True)])[1] != [mask], "all around it is lit, up to the edges"
    _, (mask,) = work([zone(0.06)])
    turned = replace(zone(0.06), points=((0.06, 0.3), (0.16, 0.31), (0.16, 0.5), (0.06, 0.5)))
    assert work([turned])[1] != [mask], "one corner alone is another outline"


def test_a_fader_does_not_paint_the_outline_again(work):
    zone = polygon(1, star(size=(100, 100)))
    _, (mask,) = work([zone])
    for change in {"opacity": 0.4}, {"layers": ("l1", "l2")}, {"fit": "stretch"}, {"name": "Wall"}:
        zone = replace(zone, **change)
        assert work([zone]) == (0, [mask])
    assert work([replace(zone, soft=0.5)])[1] != [mask]


def test_zones_that_wait_for_a_new_outline_stay_as_they_were(gfx):
    compositor, zones = Compositor(gfx.ren), [polygon(i, star(8, (200, 200), (90, 90))) for i in range(5)]
    before = {zone.id: place for zone, place in settled(compositor, zones)}
    seen = []
    for i in range(1, 6):       # all of them move all the time
        zones = [polygon(number, star(8, (200 + 9 * i, 200), (90, 90)), opacity=0.5) for number in range(5)]
        places = compositor.places(zones)
        assert [zone for zone, _ in places] == zones and all(place.mask.image is not None for _, place in places)
        new = {zone.id for zone, place in places if place is not before[zone.id]}
        assert len(new) == Compositor.NEW
        seen += new
        before = {zone.id: place for zone, place in places}
    assert set(seen[:6]) == {"z0", "z1", "z2", "z3", "z4"}, "each has its turn"
    compositor.forget(zones[:1])
    assert [zone.id for zone, _ in compositor.places(zones[:1])] == ["z0"] and len(compositor._places) == 1


# -- the stage ---------------------------------------------------------------------------------------------------
@pytest.fixture()
def play(gfx, studio, tmp_path, monkeypatch):
    """A studio with a mapping, and a function that lets time pass."""
    monkeypatch.setattr(collection, "PATH", tmp_path / "lightshow.db")
    monkeypatch.setattr(media, "FOLDER", tmp_path / "media")
    show, now = Show(studio, gfx, studio.ears), time.monotonic()
    monkeypatch.setattr(show.stage, "_tune", lambda _now: None)  # a slow computer must not change what the tests expect

    def run(seconds, until=None):
        nonlocal now
        for _ in range(round(seconds * 60)):
            now += 1 / 60
            show.frame(1 / 60, now)
            gfx.ren.present()
            if until and until():
                return True
            if show.lights.picture is None or any(stream.player._coming for stream in show.stage.streams.values() if stream.moving):
                time.sleep(0.005)
        return False

    def seen():
        show.frame(1 / 60, now)
        pixels = gfx.ren.screenshot().astype(int)
        gfx.ren.present()
        return pixels

    assert run(60, until=lambda: show.lights.ready)
    studio.plans.switch(True)
    yield SimpleNamespace(run=run, seen=seen, show=show, stage=show.stage, studio=studio, plans=studio.plans, library=show.lights.library, gfx=gfx)
    show.close()


def keys(play):
    return [play.library.picture(number).key for number in play.library.ids()]


LEFT, RIGHT = shapes.rectangle(0, 0, 0.5, 1), shapes.rectangle(0.5, 0, 1, 1)


def test_several_visuals_at_once(play):
    a, b, *_ = keys(play)
    play.plans.change(Mapping(
        (Layer("a", content=Content("visual", a)), Layer("b", content=Content("visual", b)), Layer("c", content=Content("color", color=(0, 0, 200)))),
        (Zone("l", points=LEFT, layers=("a",)), Zone("r", points=RIGHT, layers=("b",)), Zone("m", points=shapes.rectangle(0.4, 0.4, 0.6, 0.6), layers=("c",)))))
    assert play.run(20, until=lambda: len(play.stage.running) == 2)
    play.run(1.5)
    first, second = play.stage.streams["a"].player, play.stage.streams["b"].player
    assert (first.picture.key, second.picture.key) == (a, b) and first.now.frames > 60 and second.now.frames > 60
    seen = play.seen()
    assert near(seen[360, 640], (0, 0, 200)) and seen[:, :500].max() > 60 and seen[:, 800:].max() > 60
    assert play.show.lights.now is None, "the show rests while no zone shows it"
    # A fader that is down stops a layer, and nothing else.
    play.plans.change(play.plans.mapping.with_layer("a", opacity=0.0))
    play.run(0.1)
    frames = first.now.frames, second.now.frames
    play.run(0.5)
    assert first.now.frames == frames[0] and second.now.frames > frames[1] + 20 and play.seen()[:, :500].max() == 0


def test_a_layer_that_is_off_tells_what_it_will_show(play):
    a, b, *_ = keys(play)
    play.plans.change(Mapping((Layer("a", content=Content("visual", a, "First")),), (Zone("l", points=LEFT, layers=("a",)),)))
    told, board = lambda: play.studio.stage_report["layers"], play.studio.board
    assert play.run(20, until=lambda: told().get("a", {}).get("id")) and board.plays(board.layer(0)) == told()["a"]["id"]
    # Somebody prepares the next visual while nobody can see it: the names and the lamps show it at once.
    play.plans.change(play.plans.mapping.with_layer("a", on=False))
    play.plans.change(play.plans.mapping.with_layer("a", content=Content("visual", b, "Second")))
    assert play.run(20, until=lambda: "a" not in told())
    assert board.plays(board.layer(0)) == b and board._name(board.layer(0)) == "Second" and "a" in play.stage.streams
    play.plans.change(play.plans.mapping.with_layer("a", on=True))
    # On a slow computer the old visual is there for another moment, until the new one is ready.
    assert play.run(30, until=lambda: play.stage.streams["a"].player.picture.key == b)
    assert play.run(30, until=lambda: told().get("a", {}).get("id") == play.library.find(b))
    # A layer that is only off keeps telling what it has.
    play.plans.change(play.plans.mapping.with_layer("a", on=False))
    play.run(1)
    time.sleep(0.3)
    play.run(0.1)
    assert told()["a"]["id"]


def test_the_show_as_a_layer_and_alone_again(play):
    play.run(5, until=lambda: play.show.lights.picture)
    play.run(1)
    lights, number = play.show.lights, play.show.lights.picture.id
    play.plans.change(Mapping((Layer("l1"),), (Zone("z", points=LEFT, layers=("l1",)), Zone("y", points=RIGHT, layers=("l1",), fit="stretch"))))
    frames = lights.now.frames
    play.run(0.5)
    assert 25 <= lights.now.frames - frames <= 31, "two zones show the same stream, which moves once"
    # The report comes four times a second of real time, and a fast computer draws all of the above before the second one.
    assert play.run(30, until=lambda: play.studio.stage_report["layers"]["l1"]["id"] == number == play.studio.show["id"])
    play.studio.show_wish = "next"
    assert play.run(5, until=lambda: lights.picture.id != number)
    play.plans.switch(False)
    play.run(0.1)
    assert not play.stage.streams and lights.now.canvas.size == SIZES[lights.now.level] and play.seen().max() > 30


def test_a_setlist_on_a_layer(play):
    a, b, c, *_ = keys(play)
    play.plans.put_setlist("Set", Setlist((Entry("e1", key=a, length=3, change="cut"), Entry("gone", key="unknown", length=3), Entry("e2", key=b, length=4, change="black", change_seconds=1),
                                           Entry("e3", "shuffle", pool="picks", picks=((a, "a"), (c, "c")), length=30, every=2))))
    play.plans.change(Mapping((Layer("s", content=Content("setlist", "Set")),), (Zone("z", layers=("s",)),)))
    assert play.run(20, until=lambda: play.stage.running)
    player = play.stage.streams["s"].player
    seen = []
    until = player.runner.time + 16
    while player.runner.time < until:
        play.run(1 / 60)
        if not seen or seen[-1][1] != (player.runner.entry.id, player.picture.key):
            seen.append((round(player.runner.time, 1), (player.runner.entry.id, player.picture.key)))
    names = [entry for _, entry in seen]
    assert names[:2] == [("e1", a), ("e2", b)] and {names[2], names[3]} == {("e3", a), ("e3", c)} and len(names) >= 5, "the one that is not there is left out"
    assert [when for when, _ in seen][:4] == pytest.approx([seen[0][0], seen[0][0] + 3, seen[0][0] + 7, seen[0][0] + 9], abs=0.4)
    play.studio.layer_wishes += [("s", 0), ("gone", "next")]
    assert play.run(5, until=lambda: player.runner.entry.id == "e1") and play.seen().max() > 20
    play.studio.layer_wishes.append(("s", "back"))
    assert play.run(5, until=lambda: player.runner.entry.id == "e3")
    play.studio.parameters.set("/layer/1/back", 1)
    assert play.run(5, until=lambda: player.runner.entry.id == "e2")
    play.studio.parameters.set("/layer/1/pause", 1)
    play.run(6)
    assert player.runner.entry.id == "e2" and play.studio.parameters.get("/layer/1/pause").get() is True and play.studio.stage_report["layers"]["s"]["paused"]
    play.studio.parameters.set("/layer/1/pause", 0)
    assert play.run(6, until=lambda: player.runner.entry.id == "e3") and play.studio.parameters.get("/layer/1/pause").get() is False


def test_what_somebody_chose_is_missing_on_this_device(play):
    play.plans.put_setlist("Set", Setlist((Entry("e1", "shuffle", pool="picks", picks=(("gone", "gone"), ("also gone", "gone")), hold=True),)))
    play.plans.change(Mapping((Layer("s", content=Content("setlist", "Set")),), (Zone("z", layers=("s",)),)))
    assert play.run(20, until=lambda: "s" in play.stage.streams and play.stage.streams["s"].player.picture), "one of the best visuals comes instead"


def test_two_setlists_do_not_share_what_they_shuffle(play):
    a, b, c, *_ = keys(play)
    play.plans.put_setlist("One", Setlist((Entry("e1", "shuffle", pool="picks", picks=((a, "a"), (b, "b")), hold=True),)))
    play.plans.put_setlist("Two", Setlist((Entry("e1", "shuffle", pool="picks", picks=((c, "c"),), hold=True),)))
    zones = (Zone("z", layers=("s",)),)
    play.plans.change(Mapping((Layer("s", content=Content("setlist", "One")),), zones))
    assert play.run(20, until=lambda: "s" in play.stage.streams and play.stage.streams["s"].player.picture)
    play.plans.change(Mapping((Layer("s", content=Content("setlist", "Two")),), zones))
    assert play.run(20, until=lambda: play.stage.streams["s"].player.picture.key == c), "the entries of both have the same number"


def test_changes_of_a_setlist_look_as_they_are_called(play):
    a, b, *_ = keys(play)
    for way in "cut", "fade", "black":
        play.plans.put_setlist("Set", Setlist((Entry("e1", key=a, hold=True), Entry("e2", key=b, hold=True, change=way, change_seconds=2))))
        play.plans.change(Mapping((Layer("s" + way, content=Content("setlist", "Set")),), (Zone("z", layers=("s" + way,)),)))
        assert play.run(20, until=lambda: play.stage.running)
        player = play.stage.streams["s" + way].player
        assert play.run(5, until=lambda player=player: player.change >= 1)
        play.run(1)
        play.studio.layer_wishes.append(("s" + way, "next"))
        assert play.run(5, until=lambda player=player: player.runner.entry.id == "e2")
        play.run(1)
        middle = play.seen()
        assert (player.change == 1) == (way == "cut") and (middle.max() < 25) == (way == "black")


def test_pictures_and_what_is_missing(play):
    media.FOLDER.mkdir()
    logo = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    logo.paste((0, 255, 0, 255), (0, 0, 64, 32))
    logo.save(media.FOLDER / "logo.png")
    play.plans.change(Mapping((Layer("g", content=Content("color", color=(100, 0, 0))), Layer("p", content=Content("picture", "logo.png")), Layer("x", content=Content("picture", "gone.png")),
                               Layer("s", content=Content("setlist", "gone")), Layer("v", content=Content("visual", "gone")), Layer("m", content=Content("black"))),
                              (Zone("a", layers=("g",)), Zone("b", points=BOX, layers=("p", "x", "s", "v"), fit="stretch"), Zone("c", points=shapes.rectangle(0, 0, 0.1, 0.1), layers=("m",)))))
    play.run(1.5)
    seen = play.seen()
    assert near(seen[250, 640], (0, 255, 0)) and near(seen[470, 640], (100, 0, 0)) and near(seen[30, 60], BLACK) and near(seen[30, 200], (100, 0, 0))
    layers = play.studio.stage_report["layers"]
    assert "gone" in layers["x"]["problem"] and "gone" in layers["s"]["problem"] and "not in the collection" in layers["v"]["problem"]


# -- the load ------------------------------------------------------------------------------------------------------
class Fake:
    """A stream with known costs."""

    moving = calm = True

    def __init__(self, cpu, gpu, level=1, kind=0, other=0):
        self.real, self.level, self.turns, self.phase, self.costs = (cpu, gpu, other), level, 1, 0, Costs()
        self.player = SimpleNamespace(now=SimpleNamespace(level=kind))

    def cost(self, level=None, turns=None):
        level, turns = self.level if level is None else level, turns or self.turns
        share = SIZES[level][0] * SIZES[level][1] / (SIZES[0][0] * SIZES[0][1])
        return self.real[0] / turns, self.real[1] * share / turns, self.real[2] / turns


def balance(studio, streams, seconds=60, frame=None):
    """Let the stage look after some streams. ``frame`` says how long frames really take."""
    stage = Stage(studio, SimpleNamespace(), SimpleNamespace(library=None))
    for stream in streams:
        stream.costs.count = lambda _level: 3
    stage.active = stage.running = streams
    for i in range(round(seconds * 4)):
        stage._usual = frame(stage) if frame else FRAME
        stage._tune(1000 + i / 4)
    return stage


def test_layers_get_smaller_before_they_take_turns(studio):
    streams = [Fake(2, 20), Fake(2, 20)]
    stage = balance(studio, streams)
    assert stage.load <= 0.97 and all(stream.turns == 1 for stream in streams) and any(stream.level > 1 for stream in streams) and not stage.crowded


def test_a_smaller_picture_does_not_help_the_processor(studio):
    streams = [Fake(10, 3), Fake(9, 3)]
    stage = balance(studio, streams)
    assert stage.load <= 0.97 and {stream.level for stream in streams} <= {0, 1} and any(stream.turns == 2 for stream in streams)
    streams = [Fake(2, 3, other=11), Fake(3, 3, other=9)]
    stage = balance(studio, streams)
    assert stage.load <= 0.97 and streams[0].turns == 2 and streams[1].turns == 1, "nor another core"


def test_with_too_much_to_do_one_layer_moves_in_each_frame(studio):
    streams = [Fake(3, 100, level=4), Fake(3, 120, level=4), Fake(3, 100, level=4)]
    stage = balance(studio, streams)
    assert [stream.turns for stream in streams] == [3, 3, 3] and sorted(stream.phase for stream in streams) == [0, 1, 2] and stage.load <= 0.97
    streams = [Fake(3, 130, level=4), Fake(3, 130, level=4)]
    stage = balance(studio, streams)
    assert [stream.turns for stream in streams] == [2, 2] and stage.crowded, "with two layers a third frame would be empty"


def test_layers_grow_when_there_is_room(studio):
    stream = Fake(2, 9, level=4)
    assert balance(studio, [stream]).load < 0.9 and stream.level == 0
    heavy = Fake(2, 9, level=4, kind=2)
    balance(studio, [heavy])
    assert heavy.level == 2, "a heavy visual never gets larger than it would be alone"


def test_the_load_settles(studio):
    streams = [Fake(3, 18), Fake(4, 25), Fake(3, 14)]
    stage = balance(studio, streams, 30)
    settled = [(stream.level, stream.turns) for stream in streams]
    for i in range(400):
        stage._tune(1100 + i / 4)
        assert [(stream.level, stream.turns) for stream in streams] == settled
    assert stage.load <= 0.97


def test_a_slow_display_is_no_load(studio):
    stream = Fake(2, 9, level=1)
    stage = balance(studio, [stream], frame=lambda _stage: 20.0)
    assert stage.pace == 20 and stream.level == 0 and stage.load < 0.7


def test_one_layer_too_many_is_refused_with_a_reason(studio):
    streams = [Fake(13, 8, level=4), Fake(13, 8, level=4), Fake(13, 8, level=4)]
    stage = balance(studio, streams)
    mapping = Mapping(tuple(Layer(f"l{i}", content=Content("visual", "k")) for i in range(3)), (Zone("z", layers=("l0", "l1", "l2")),))
    studio.plans.change(mapping)
    studio.plans.switch(True)
    more = Mapping((*mapping.layers, Layer("new", content=Content("visual", "k"))), (Zone("z", layers=("l0", "l1", "l2", "new")),))
    assert stage.refusal(more) == "", "nobody has measured anything yet, so nobody can know"
    stage.measured.typical.append((13, 6, 0))
    assert "one layer too many" in stage.refusal(more) and " 78 %" in stage.refusal(more)
    assert stage.refusal(mapping) == "" and stage.refusal(more.with_layer("new", content=Content("color"))) == ""
    assert stage.refusal(more.with_layer("new", on=False)) == ""


def test_costs_of_other_sizes_follow_from_one():
    costs = Costs((3.0, 4.0, 1.0))
    assert costs.at(len(SIZES) - 1) == pytest.approx((3.0, 4.0, 1.0)) and 12 < costs.at(0)[1] < 18
    for gpu in 10, 12, 50:
        costs.note(1, 2.0, gpu, 5.0)
    assert costs.at(1) == pytest.approx((2.0, 12, 5.0)) and costs.at(2)[1] < 11 < 13 < costs.at(0)[1]
    measured = Measured()
    assert measured.usual() is None and measured.of(5) is measured.of(5)


def test_layers_are_measured_while_they_play(play):
    a, b, *_ = keys(play)
    play.plans.change(Mapping((Layer("a", content=Content("visual", a)), Layer("b", content=Content("visual", b))), (Zone("z", layers=("a", "b")),)))
    assert play.run(30, until=lambda: play.stage.measured.usual())
    report = play.studio.stage_report["layers"]["a"]
    assert play.run(10, until=lambda: play.studio.stage_report["layers"]["a"]["gpu"] > 0) and report["size"] in SIZES and play.stage.output.count(0)


# -- parameters ----------------------------------------------------------------------------------------------------------
def test_every_kind_of_parameter_checks_its_value():
    moved, table = [], Registry()
    for path, kind, more in (("/f", "float", {}), ("/i", "int", {"low": 5, "high": 600}), ("/b", "bool", {}), ("/c", "choice", {"choices": ("x", "y")}), ("/t", "trigger", {})):
        table.add(Parameter(path, kind, path, lambda: None, lambda value, path=path: moved.append((path, value)), **more))
    for path, value in ("/f", 7), ("/i", 5.6), ("/i", -3), ("/b", 1.0), ("/b", 0), ("/c", "y"), ("/c", 0.0), ("/t", 1), ("/t", 0):
        table.set(path, value)
    assert moved == [("/f", 1.0), ("/i", 6), ("/i", 5), ("/b", True), ("/b", False), ("/c", "y"), ("/c", "x"), ("/t", True)]
    for path, value in ("/f", "x"), ("/f", math.nan), ("/f", None), ("/c", "z"), ("/c", 2), ("/b", []):
        with pytest.raises(ValueError):
            table.set(path, value)
    with pytest.raises(KeyError):
        table.set("/gone", 1)
    with pytest.raises(ValueError):
        table.add(Parameter("/f", "float", "", None, None))


def test_nobody_is_asked_again_while_the_whole_is_the_same():
    whole, asked, table = [{"a": 1}], [], Registry()
    table.add(Parameter("/a", "int", "A", lambda: asked.append("a") or whole[0]["a"], None, of=lambda: whole[0]))
    table.add(Parameter("/b", "int", "B", lambda: asked.append("b") or 7, None))
    stamp, seen = table.changed()
    assert seen == {"/a": 1, "/b": 7} and asked == ["a", "b"]
    assert table.changed(stamp) == (stamp, {}) and asked == ["a", "b", "b"], "/a cannot have changed"
    whole[0] = {"a": 2}
    fresh, seen = table.changed(stamp)
    assert seen == {"/a": 2} and fresh > stamp and table.changed()[1] == {"/a": 2, "/b": 7}, "somebody new still learns everything"


def test_the_controls_of_a_studio(studio):
    table, plans = studio.parameters, studio.plans
    stamp, everything = table.changed()
    assert everything["/layer/1/opacity"] == 1 and everything["/layer/2/opacity"] is None and everything["/show/brightness"] == 1 and "/show/next" not in everything
    plans.change(example())
    table.set("/layer/2/opacity", 0.25)
    table.set("/zone/1/soft", 0.4)
    table.set("/show/brightness", 0.3)
    table.set("/layer/8/opacity", 0.5)       # there is no such layer
    assert plans.mapping.layers[1].opacity == 0.25 and plans.mapping.zones[0].soft == 0.4 and studio.brightness == 30
    fresh, news = table.changed(stamp)
    assert fresh > stamp and news["/layer/2/opacity"] == 0.25 and news["/show/brightness"] == 0.3 and table.changed(fresh) == (fresh, {})
    assert table.get("/layer/2/opacity").label == "Logo" and table.get("/layer/2/blend").label == "Logo blend"
    plans.save_as("One")
    table.set("/layer/2/opacity", 0.9)
    assert table.get("/mapping/load/1").label == "One" and table.get("/mapping/load/2").label == "Empty"
    table.set("/mapping/load/1", 1)
    assert plans.mapping.layers[1].opacity == 0.25
    table.set("/mapping/undo", 1)
    assert plans.mapping.layers[1].opacity == 0.9
    table.set("/layer/1/next", 1)
    table.set("/layer/2/entry", 4)
    table.set("/hand/zoom", -0.5)
    table.set("/show/splash", 1)
    assert list(studio.layer_wishes) == [("l1", "next"), ("l2", 3)] and studio.hand["zoom"] == -0.5 and list(studio.desk_wishes) == ["splash"]


# -- files -----------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "FOLDER", tmp_path / "media")
    return tmp_path / "media"


def picture(width, height, mode="RGB", kind="PNG", color=(200, 60, 20, 128)):
    file = BytesIO()
    Image.new(mode, (width, height), color[:len(mode)]).save(file, kind)
    return file.getvalue()


def test_pictures_of_the_user(folder):
    data = picture(3000, 2000, kind="JPEG")
    key = media.add("C:\\holiday\\../My <logo>.JPG", BytesIO(data), len(data))
    assert key == "My logo.jpg" and media.pixels(key).shape == (720, 1080, 3), "no picture is larger than the projection"
    assert media.add("My logo.jpg", BytesIO(data), len(data)) == "My logo 2.jpg", "nothing is overwritten"
    clear = picture(64, 32, "RGBA")
    see_through = media.add("clear.webp", BytesIO(clear), len(clear))
    np.testing.assert_array_equal(media.pixels(see_through)[0, 0], (100, 30, 10, 128))
    assert Image.open(BytesIO(media.thumb(key))).size == (270, 180) and media.thumb("nothing.jpg") is None
    assert {file["key"] for file in media.files()} == {"My logo.jpg", "My logo 2.jpg", "clear.png"} and media.files()[0]["kind"] == "picture"
    assert media.delete(key) and not media.delete(key) and media.path(key) is None
    assert not [file for file in folder.iterdir() if file.suffix in (".part", ".thumb") and key in file.name]


@pytest.mark.parametrize("name, data, length, says", [
    ("tool.exe", b"MZ", 2, "Only pictures"), ("a.jpg", b"no picture", 10, "cannot be read"), ("a.jpg", b"", 0, "too large"), ("a.jpg", b"half", 1000, "interrupted"),
    ("a.jpg", b"", 10 ** 9, "30 MB"),
])
def test_files_that_nobody_can_use(folder, name, data, length, says):
    with pytest.raises(ValueError, match=says):
        media.add(name, BytesIO(data), length)
    assert not folder.exists() or not list(folder.iterdir())


def test_a_transfer_that_was_interrupted_by_a_power_cut_is_gone_after_the_next_start(folder):
    media.tidy()
    assert not folder.exists(), "there is nothing to tidy up before somebody has sent something"
    folder.mkdir()
    for name in ".1234.part", ".1234.part.jpg", "1234.part", "My film.mp4", ".My film.mp4.thumb":
        (folder / name).write_bytes(b"x")
    (folder / ".99.part").mkdir()
    media.tidy()
    assert {file.name for file in folder.iterdir()} == {".1234.part.jpg", "1234.part", "My film.mp4", ".My film.mp4.thumb", ".99.part"}


@pytest.mark.parametrize("key", ["", "../studio.json", "..\\studio.json", ".hidden.jpg", "/etc/passwd", "a/b.jpg"])
def test_files_stay_in_their_folder(folder, key):
    folder.mkdir()
    (folder.parent / "studio.json").write_text("{}", encoding="utf-8")
    assert media.path(key) is None and media.thumb(key) is None and media.pixels(key) is None and not media.delete(key)


def test_a_film_repeats(folder, gfx, tmp_path):
    cv2 = pytest.importorskip("cv2")
    source = tmp_path / "film.avi"
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"MJPG"), 25, (320, 180))
    if not writer.isOpened():
        pytest.skip("this OpenCV cannot write films")
    for number in range(5):
        writer.write(np.full((180, 320, 3), 40 * number + 40, np.uint8))
    writer.release()
    with source.open("rb") as file:
        key = media.add("Intro.avi", file, source.stat().st_size)
    assert media.thumb(key)[:2] == b"\xff\xd8" and media.files()[0]["kind"] == "video"
    film, seen, until = media.Film(gfx.ren, key), set(), time.monotonic() + 10
    while len(seen) < 4 and time.monotonic() < until:
        if film.image() is not None:
            seen.add(int(film._shown[0, 0, 0]) // 40)
        time.sleep(0.005)
    film.close()
    assert len(seen) >= 4 and not film.problem
    data = b"RIFF nothing"
    with pytest.raises(ValueError, match="cannot be played"):
        media.add("broken.mp4", BytesIO(data), len(data))


# -- editing by several people ---------------------------------------------------------------------------------------------
def test_a_change_touches_only_what_it_names():
    plan = example()
    after = edited(plan, [{"part": "layers", "id": "l2", "value": {"blend": "multiply"}}, {"part": "zones", "id": "z1", "value": {"soft": 0.2}}])
    assert after == plan.with_layer("l2", blend="multiply").with_zone("z1", soft=0.2)
    after = edited(plan, [{"part": "layers", "do": "add", "id": "l7", "value": {"name": "New", "content": {"kind": "black"}}},
                          {"part": "zones", "do": "add", "value": {"name": "Window", "layers": ["l7", "gone"]}}, {"part": "layers", "do": "move", "id": "l7", "to": 0}])
    assert [layer.id for layer in after.layers] == ["l7", "l1", "l2"] and after.zones[-1].layers == ("l7",) and after.zones[-1].id == "z3"
    after = edited(plan, [{"part": "layers", "do": "delete", "id": "l2"}])
    assert [zone.layers for zone in after.zones] == [("l1",), ()], "the zones forget it as well"
    assert edited(plan, [{"part": "layers", "do": "add", "id": "l1", "value": {}}]).layers[-1].id == "l3", "two people have added one at the same time"


def test_dragging_a_shape_reads_only_that_shape_again():
    plan = example()
    edits = [{"part": "layers", "id": "l2", "value": {"opacity": 0.4, "id": "l1"}}, {"part": "zones", "id": "z1", "value": {"soft": 0.2, "layers": ["l2", "gone"]}}, {"part": "zones", "id": "z1", "value": {"turn": 1}}]
    after = adjusted(plan, edits)
    assert after == edited(plan, edits) == plan.with_layer("l2", opacity=0.4).with_zone("z1", soft=0.2, layers=("l2",), turn=1)
    assert after.zones[1] is plan.zones[1] and after.layers[0] is plan.layers[0]
    with pytest.raises(Mistake, match="deleted"):
        adjusted(plan, [{"part": "zones", "id": "z9", "value": {"soft": 0.2}}])
    with pytest.raises(Mistake):
        adjusted(plan, [{"part": "zones", "id": "z1", "value": {"points": 4}}])
    for more in ([{"part": "zones", "do": "delete", "id": "z1"}], [*edits, {"part": "layers", "do": "add", "value": {}}], [], None, [5], [{"part": "zones", "id": "z1", "value": 5}]):
        assert adjusted(plan, more) is None


@pytest.mark.parametrize("edits", [None, [5], [{}], [{"part": "layers", "id": "l9"}], [{"part": "zones", "id": "z1", "value": {"points": 4}}], [{"part": "layers", "id": "l1", "do": "burn"}],
                                   [{"part": "layers", "id": "l1", "do": "move", "to": "x"}], [{"part": "layers", "id": "l1", "value": 5}]])
def test_wrong_changes_change_nothing(edits):
    with pytest.raises(Mistake):
        edited(example(), edits)
