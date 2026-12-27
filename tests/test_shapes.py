"""Ready shapes, letters and words for zones, zones with a visual of their own, and zones that travel along a path."""

from dataclasses import asdict, replace
from itertools import combinations, pairwise
import json
import math
import time

import numpy as np
import pytest

from motion_studio.engine.render import Texture
from motion_studio.lightshow import forms, masks, paths, shapes
from motion_studio.lightshow.compose import Compositor
from motion_studio.lightshow.mapping import MOST_LAYERS, MOST_ZONES, Content, Layer, Mapping, Mistake, Zone, dressed, reformed, sent, with_form

WHITE = Content("color", name="White")
EVERYTHING = Mapping((Layer("l1", "Show"),), (Zone("z1", "Everything", layers=("l1",)),))
BOX = shapes.rectangle(0.25, 0.25, 0.75, 0.75)      # 320 to 960 and 180 to 540


def text(letters, number="z1", **facts):
    return Zone.read({"id": number, "shape": "text", "text": letters, "points": BOX, **facts})


def figure(key, number="z1", **facts):
    return Zone.read({"id": number, "shape": "figure", "figure": key, "points": BOX, **facts})


def painted(gfx, *zones, seconds=0.0, beats=0.0, picture=(255, 255, 255), moved=True):
    """How bright everything is, from 0 to 1, when all outlines are there in full size."""
    ren, compositor = gfx.ren, Compositor(gfx.ren)
    ren.clear((0, 0, 0, 255))
    until = time.monotonic() + 30       # a computer with much to do needs a while for the first outline
    while not (len(places := compositor.places(zones)) == len(zones) and all(place.mask is None or place.mask.done for _, place in places)):
        assert time.monotonic() < until, "the outlines are not ready"
        time.sleep(0.001)
    for zone, place in places:
        compositor.draw(place, picture, shift=paths.shift(zone, seconds, beats) if zone.travels and moved else paths.RESTS)
    seen = ren.screenshot().astype(float)
    assert ren.gl.glGetError() == 0
    ren.present()
    return seen[..., 0] / 255 if isinstance(picture, tuple) else seen


def middle(seen):
    """The middle of what is lit."""
    rows, columns = np.nonzero(seen > 0.5)
    return columns.mean() + 0.5, rows.mean() + 0.5


# -- outlines ---------------------------------------------------------------------------------------
def test_every_shape_and_letter_fits_into_its_corners():
    for rings, proportion in [forms.figure(key) for key in forms.FIGURES] + [forms.word(letter) for letter in sorted(forms.LETTERS)]:
        every = np.concatenate(rings)
        assert np.allclose(every.min(0), 0) and np.allclose(every.max(0), 1) and 0.05 < proportion < 12
        assert all(len(ring) >= 3 for ring in rings) and sum(shapes.area(ring) for ring in rings) > 0.07, "what is lit runs clockwise"


def test_holes_run_the_other_way():
    assert [shapes.area(ring) > 0 for ring in sorted(forms.word("O")[0], key=lambda ring: -abs(shapes.area(ring)))] == [True, False]
    assert len(forms.word("8")[0]) == 3 and len(forms.word("i")[0]) == 2 and len(forms.word("I")[0]) == 1


def test_no_letter_has_strokes_that_lie_over_each_other():
    """The place where they do would be dark."""
    def side(a, b, c):
        return (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])
    for letter in sorted(forms.LETTERS):
        for one, other in combinations(forms.word(letter)[0], 2):
            a, b, c, d = one[:, None], np.roll(one, -1, 0)[:, None], other[None], np.roll(other, -1, 0)[None]
            assert not ((side(a, b, c) * side(a, b, d) < 0) & (side(c, d, a) * side(c, d, b) < 0)).any(), ascii(letter)


def test_words_are_set_like_letters_of_a_line():
    assert forms.word("AB")[1] > forms.word("A")[1] and forms.word("A B")[1] > forms.word("AB")[1] and forms.word("AV")[1] < forms.word("AA")[1]
    assert forms.missing("Hello 世界 世") == "世界" and not forms.missing("Hello, World & 100 %!")


def test_names_with_accents_have_all_their_letters():
    assert not forms.missing("Zoë Žofia Søren Łukasz Ștefan Nguyễn Đặng Ünal Ağaoğlu Quinceañera ¡Año! Jürgen’s".replace("’", "'"))
    assert forms.measured("É")[1] < forms.measured("E")[1] == -forms.CAPITAL and forms.measured("ç")[3] > forms.measured("c")[3]


def test_hebrew_is_set_from_right_to_left():
    luck, aleph, bet = "\u05de\u05d6\u05dc \u05d8\u05d5\u05d1", "\u05d0", "\u05d1"
    assert not forms.missing(luck) and forms.shown(luck) == luck[::-1]
    assert forms.shown(f"{aleph}{bet} 13") == f"13 {bet}{aleph}" and forms.shown(f"13 {aleph}{bet}") == f"{bet}{aleph} 13", "numbers keep their order"
    assert forms.shown(f"Mazel {aleph}{bet} 13!") == f"Mazel {bet}{aleph} 13!" and forms.shown("Mazel Tov") == "Mazel Tov"
    assert forms.beside("A", BOX, "B") is None is forms.beside(aleph, BOX, bet)
    assert forms.beside("A", shapes.rectangle(0.1, 0.2, 0.2, 0.4), "B") and forms.beside(aleph, shapes.rectangle(0.1, 0.2, 0.2, 0.4), bet) is None


def test_letters_and_shapes_are_read_and_come_back():
    mapping = Mapping((), (text(" LET'S  GO "), figure("star", "z2")))
    assert mapping.zones[0].text == "LET'S GO" and Mapping.read(json.loads(json.dumps(asdict(mapping)))) == mapping
    assert Zone.read({"id": "z", "shape": "rectangle", "text": "A", "figure": "nothing"}) == Zone("z")


@pytest.mark.parametrize("facts, says", [
    ({"shape": "text"}, "type some letters"), ({"shape": "text", "text": "   "}, "type some letters"), ({"shape": "text", "text": "世"}, "no outline for 世"),
    ({"shape": "figure"}, "ready shape"), ({"shape": "figure", "figure": ["star"]}, "ready shape"), ({"shape": "text", "text": 5}, "text"),
    ({"shape": "text", "text": "A", "points": [[0, 0], [1, 0], [0.2, 0.2], [0, 1]]}, "surface"),
    ({"path": [[0, 0]]}, "at least 2"), ({"path": [[0, 0]] * (paths.MOST_STOPS + 1)}, "no more"), ({"path": 5}, "list"), ({"way": "up"}, "way"),
    ({"facing": 1}, "facing"), ({"lap": "8"}, "time"), ({"lap_unit": "years"}, "unit"), ({"moves": 1}, "moves"),
])
def test_what_makes_no_sense_is_refused(facts, says):
    with pytest.raises(Mistake, match=says):
        Zone.read({"id": "z", **facts})


# -- on the display -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("zone", [text("O"), text("A8"), text("%"), figure("ring"), figure("frame"), figure("burst"), figure("note")], ids=lambda zone: zone.text or zone.figure)
def test_a_letter_is_lit_and_its_hole_is_dark(gfx, zone):
    seen, rings = painted(gfx, zone), forms.placed(zone)
    x, y = np.meshgrid(np.arange(1280) + 0.5, np.arange(720) + 0.5)
    lit, edge = np.zeros(x.shape, bool), np.full(x.shape, np.inf)
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring, np.roll(ring, -1, 0), strict=True):
            if y0 != y1:
                lit ^= ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
            way = np.array((x1 - x0, y1 - y0))
            along = np.clip(((x - x0) * way[0] + (y - y0) * way[1]) / max(1e-9, way @ way), 0, 1)
            edge = np.minimum(edge, np.hypot(x - x0 - along * way[0], y - y0 - along * way[1]))
    clear = edge > 1.5
    assert np.abs(seen - lit)[clear].max() < 0.02 and lit.any() and np.abs(seen - lit).mean() < 0.005


def test_a_soft_letter_and_everything_around_one(gfx):
    plain, soft = painted(gfx, text("O")), painted(gfx, text("O", soft=0.2))
    assert soft.sum() < plain.sum() * 0.95 and soft[plain < 0.01].max() < 0.02, "it gets softer to the inside"
    np.testing.assert_allclose(painted(gfx, text("O", outside=True)), 1 - plain, atol=0.03)


def test_a_mask_is_never_larger_than_the_graphics_chip_can_hold():
    mask = masks.Mask(shapes.pixels(shapes.rectangle(-0.5, -0.5, 1.5, 1.5)), (-652.0, -372.0, 1932.0, 1092.0), 0, False)
    assert max(mask.size) / mask.fine <= masks.LARGEST and mask.fine == 2


# -- working with them ----------------------------------------------------------------------------------------
def test_a_new_shape_takes_the_place_of_the_whole_projection():
    mapping, number = with_form(EVERYTHING, {"shape": "figure", "figure": "star"}, "z1")
    zone = mapping.zone(number)
    assert mapping.zones == (zone,) and (zone.name, zone.figure, zone.layers) == ("Star", "star", ("l1",))
    assert shapes.proportion(shapes.pixels(zone.points)) == pytest.approx(forms.figure("star")[1], rel=0.01), "it keeps its proportion"
    more, other = with_form(mapping, {"shape": "ellipse"}, number)
    assert len(more.zones) == 2 and more.zone(other).shape == "ellipse" and more.zone(other).name.startswith("Ellipse") and more.zones[0] == zone


def test_letters_line_up_to_a_word():
    mapping, number = EVERYTHING, None
    for letter in "HEY":
        mapping, number = with_form(mapping, {"shape": "text", "text": letter}, number)
    places = [np.array(zone.points) for zone in mapping.zones]
    assert "".join(zone.text for zone in mapping.zones) == "HEY" and [zone.name for zone in mapping.zones] == ["H", "E", "Y"]
    for left, right in pairwise(places):
        assert 0 < right[0][0] - left[1][0] < 0.03 or right[0][0] - left[1][0] == pytest.approx(0, abs=0.01)
        assert np.ptp(left[:, 1]) == pytest.approx(np.ptp(right[:, 1]), rel=0.05) and left[2][1] == pytest.approx(right[2][1], abs=0.01)


def test_there_is_room_for_so_many():
    full = Mapping((), tuple(Zone(f"z{i}") for i in range(MOST_ZONES)))
    with pytest.raises(Mistake, match="room for"):
        with_form(full, {"shape": "text", "text": "A"})
    with pytest.raises(Mistake, match="no outline"):
        with_form(EVERYTHING, {"shape": "text", "text": "世"})


def test_another_shape_stays_at_the_place_of_the_last():
    mapping, number = with_form(EVERYTHING, {"shape": "text", "text": "I"})
    before = mapping.zone(number)
    wide = reformed(mapping, number, {"shape": "text", "text": "WIDE"}).zone(number)
    assert wide.name == "WIDE" and np.allclose(np.mean(wide.points, 0), np.mean(before.points, 0), atol=1e-3)
    assert np.ptp(np.array(wide.points)[:, 0]) > 3 * np.ptp(np.array(before.points)[:, 0])
    heart = reformed(mapping.with_zone(number, name="Mine"), number, {"shape": "figure", "figure": "heart"}).zone(number)
    assert (heart.name, heart.figure, heart.text) == ("Mine", "heart", ""), "a name that somebody has given stays"
    plain = reformed(Mapping((), (heart,)), number, {"shape": "polygon"}).zone(number)
    assert plain.points == heart.points and plain.figure == ""
    bent = Zone("p", shape="polygon", points=((0.2, 0.2), (0.8, 0.2), (0.5, 0.4), (0.8, 0.8), (0.2, 0.8)))
    assert reformed(Mapping((), (bent,)), "p", {"shape": "rectangle"}).zone("p").points == shapes.rectangle(0.2, 0.2, 0.8, 0.8)
    with pytest.raises(Mistake, match="deleted"):
        reformed(mapping, "gone", {"shape": "ellipse"})


def test_each_zone_can_show_something_of_its_own():
    a, b = Content("visual", "a", "A"), Content("visual", "b", "B")
    mapping = Mapping((Layer("l1", "Show"),), (text("A", "z1", layers=["l1"]), text("B", "z2", layers=["l1"])))
    one = dressed(mapping, "z1", a)
    assert one.zone("z1").layers == ("l2",) and one.layer("l2").content == a and one.zone("z2").layers == ("l1",) and one.layer("l1").content.kind == "show"
    both = dressed(one, "z2", a)
    assert both.zone("z2").layers == ("l2",) and len(both.layers) == 2, "the same visual needs no second stream"
    apart = dressed(both, "z2", b)
    assert apart.zone("z1").layers == ("l2",) and apart.layer("l2").content == a and apart.layer(apart.zone("z2").layers[0]).content == b
    again = dressed(one, "z1", b)
    assert len(again.layers) == 2 and again.layer("l2").content == b, "a layer that nobody else shows is changed"
    full = Mapping(tuple(Layer(f"l{i}") for i in range(MOST_LAYERS)), (Zone("z1", layers=("l0",)), Zone("z2", layers=("l0",))))
    with pytest.raises(Mistake, match="room for"):
        dressed(full, "z1", a)


# -- paths ----------------------------------------------------------------------------------------------------------
PATH = ((0.25, 0.5), (0.75, 0.5))       # 320 to 960 at a height of 360


def traveler(**facts):
    return replace(Zone("z", points=shapes.rectangle(0.2, 0.4, 0.3, 0.6), path=PATH, lap=8.0), **facts)     # 256 to 384 and 288 to 432, its middle is 320, 360


@pytest.mark.parametrize("facts, places", [
    ({"way": "again"}, {0: 320, 2: 480, 4: 640, 7.99: 959, 8: 320, 12: 640}), ({"way": "back"}, {0: 320, 2: 640, 4: 960, 6: 640, 8: 320}),
    ({"way": "loop"}, {0: 320, 2: 640, 4: 960, 6: 640}), ({"way": "again", "lead": 0.5}, {0: 640, 2: 800, 4: 320}), ({"way": "again", "lap": 2.0}, {1: 640, 3: 640}),
])
def test_a_zone_travels_along_its_path(facts, places):
    zone = traveler(**facts)
    for seconds, x in places.items():
        shift = paths.shift(zone, seconds, 0)
        assert (320 + shift.x, 360 + shift.y) == (pytest.approx(x, abs=1), pytest.approx(360)) and shift.cos == 1


def test_a_path_can_follow_the_bars():
    zone = traveler(way="again", lap=2.0, lap_unit="bars")
    assert [round(320 + paths.shift(zone, 99, beats).x) for beats in (0, 2, 4, 8)] == [320, 480, 640, 320]


def test_a_zone_keeps_its_speed_on_a_curve():
    points, way, curved = paths.ready("circle", (0.5, 0.25))
    zone = Zone("z", path=points, way=way, curved=curved, lap=10)
    line, lengths = paths.track(zone.path, True, True)
    assert lengths[-1] == pytest.approx(2 * math.pi * 180, rel=0.01), "it is round"
    np.testing.assert_allclose(np.hypot(*(np.array(line) - (640, 360)).T), 180, atol=2)
    places = np.array([paths.shift(zone, second / 10, 0)[2:] for second in range(100)])
    steps = np.hypot(*(np.roll(places, -1, 0) - places).T)
    assert steps.max() / steps.min() < 1.02, "also where the circle closes"


def test_a_zone_can_look_where_it_goes():
    corner = Zone("z", path=((0.25, 0.25), (0.75, 0.25), (0.75, 0.75)), way="again", curved=False, facing="along", lap=10.0)
    first, last = paths.shift(corner, 1, 0), paths.shift(corner, 9, 0)
    assert (first.cos, first.sin) == (pytest.approx(1), pytest.approx(0)) and (last.cos, last.sin) == (pytest.approx(0, abs=1e-6), pytest.approx(1))
    turns = [math.degrees(math.atan2(shift.sin, shift.cos)) for shift in (paths.shift(corner, 6.4 + i / 60, 0) for i in range(-60, 60))]
    assert 0 < max(np.diff(turns)) < 15, "it does not jump around a corner"
    spin = replace(corner, facing="spin")
    assert paths.shift(spin, 2.5, 0).sin == pytest.approx(1) and paths.shift(spin, 5, 0).cos == pytest.approx(-1)


def test_a_path_without_length_leads_nowhere():
    assert paths.shift(traveler(path=((0.5, 0.5),) * 3, way="loop"), 3, 0) == paths.RESTS
    assert paths.shift(traveler(path=((0.5, 0.5),) * 2, facing="along"), 3, 0) == paths.RESTS


@pytest.mark.parametrize("kind", paths.READY)
@pytest.mark.parametrize("place", [(0.1, 0.1), (0.5, 0.5), (0.9, 0.85)])
def test_ready_paths_begin_where_the_zone_is(kind, place):
    x, y = place
    mapping = Mapping((), (Zone.read({"id": "z1", "points": shapes.rectangle(x - 0.05, y - 0.05, x + 0.05, y + 0.05), "moves": False}),))
    zone = sent(mapping, "z1", kind).zone("z1")
    assert zone.travels and zone.path[0] == pytest.approx(place) and Zone.read(asdict(zone)) == zone
    np.testing.assert_allclose(paths.shift(zone, 0, 0), paths.RESTS, atol=1e-6)
    if kind != "eight":
        assert np.min(zone.path) > -0.05 and np.max(zone.path) < 1.05, "it leads to where there is room"
    assert sent(Mapping((), (zone,)), "z1", "").zone("z1").path == ()


def test_a_ready_path_has_to_be_known():
    with pytest.raises(Mistake, match="the path"):
        sent(EVERYTHING, "z1", "spiral")
    with pytest.raises(Mistake, match="deleted"):
        sent(EVERYTHING, "gone", "line")


@pytest.mark.parametrize("shape", [{}, {"shape": "ellipse"}, {"shape": "text", "text": "A"}, {"shape": "figure", "figure": "star"}])
def test_the_picture_of_a_traveling_zone(gfx, shape):
    """It looks as if the zone itself were at the other place."""
    zone = replace(traveler(way="again"), **shape)
    begun, later = painted(gfx, zone), painted(gfx, zone, seconds=4)
    np.testing.assert_allclose(begun, painted(gfx, replace(zone, path=())), atol=0.03)
    np.testing.assert_allclose(later[:, 320:], begun[:, :-320], atol=0.02)
    assert not later[:, :300].any()


def test_a_traveling_zone_turns(gfx):
    zone = Zone.read({"id": "z", "shape": "figure", "figure": "arrow", "points": shapes.rectangle(0.2, 0.4, 0.3, 0.6),
                      "path": ((0.25, 0.5), (0.25, 0.9)), "way": "again", "facing": "along", "lap": 10})
    level, upright = painted(gfx, replace(zone, path=())), painted(gfx, zone, seconds=2.5)
    x, y = 320, 360
    turned = np.rot90(level[y - 80:y + 80, x - 80:x + 80], -1)      # clockwise, because it goes down
    seen = upright[y + 72 - 80:y + 72 + 80, x - 80:x + 80]
    assert np.abs(seen - turned).mean() < 0.02 and seen.sum() == pytest.approx(level.sum(), rel=0.02)


def test_a_zone_can_leave_the_stage_and_come_back(gfx):
    zone = traveler(path=((0.25, 0.5), (1.5, 0.5)), way="again")
    whole = painted(gfx, zone).sum()
    assert painted(gfx, zone, seconds=4.8).sum() == pytest.approx(whole / 2, rel=0.03), "a half is still there"
    assert not painted(gfx, zone, seconds=7.9).any()
    outside = replace(zone, points=shapes.rectangle(-0.05, 0.4, 0.05, 0.6), path=((0, 0.5), (0.5, 0.5)))
    assert painted(gfx, outside).sum() == pytest.approx(whole / 2, rel=0.03) and painted(gfx, outside, seconds=4).sum() == pytest.approx(whole, rel=0.01)


def test_a_hole_travels_through_the_light(gfx):
    zone = traveler(way="again", outside=True)
    inside = painted(gfx, replace(zone, outside=False), seconds=4)
    np.testing.assert_allclose(painted(gfx, zone, seconds=4), 1 - inside, atol=0.02)


def test_the_picture_goes_along_unless_the_zone_is_a_window(gfx):
    slope = np.zeros((72, 128, 3), np.uint8)
    slope[..., 0], slope[..., 1] = np.arange(128) * 2, 255
    picture = Texture.from_array(gfx.ren, slope)
    for fit, along in (("stretch", True), ("cover", True), ("contain", True), ("window", False)):
        zone = traveler(way="again", fit=fit)
        begun, later = painted(gfx, zone, picture=picture), painted(gfx, zone, seconds=4, picture=picture)
        assert abs(later[360, 640, 0] - begun[360, 320, 0]) < 4 if along else later[360, 640, 0] - begun[360, 320, 0] == pytest.approx(64, abs=4)
        assert middle(later[..., 1] / 255)[0] - middle(begun[..., 1] / 255)[0] == pytest.approx(320, abs=0.6)


def test_a_traveling_zone_does_not_paint_its_outline_again(gfx):
    compositor, zone = Compositor(gfx.ren), traveler(shape="ellipse")
    mask = compositor.places([zone])[0][1].mask
    for change in ({"lap": 3.0}, {"path": (*PATH, (0.5, 0.9))}, {"facing": "spin"}, {"lead": 0.3}):
        zone = replace(zone, **change)
        assert compositor.places([zone])[0][1].mask is mask
    assert compositor.places([replace(zone, moves=False)])[0][1].mask is not mask, "at rest only the stage counts"
