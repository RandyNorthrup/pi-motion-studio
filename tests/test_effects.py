"""Effects: every one of them on a picture, what moves their knobs, the crossfader, and effects in a running show."""

from dataclasses import asdict, replace
import json
from types import SimpleNamespace

import numpy as np
import pytest

from motion_studio.engine.render import Texture
from motion_studio.lightshow import effects, mixer
from motion_studio.lightshow.checks import Mistake
from motion_studio.lightshow.drive import SHAPES, Drive, Mover, heard, wave
from motion_studio.lightshow.effects import KINDS, Chain, Effect
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Plans, Zone, edited, rewired
from motion_studio.lightshow.rack import Rack, Rig, passes, source
from motion_studio.lightshow.shapes import rectangle
from stagehand import begin

SIZE = 96, 54


class Bench:
    """A picture, effects, and a clock that somebody turns by hand."""

    def __init__(self, gfx):
        self.gfx, self.ren, self.rig, self.clock = gfx, gfx.ren, Rig(), SimpleNamespace(place=0.0, tempo=120.0)
        self.rack, self.time = Rack(self.ren, self.rig), 20.0

    def frame(self, picture, *chain, dt=1 / 60, beats=1 / 30, levels=(1, 1, 1), loud=0.5, calm=True):
        """What becomes of a picture, as numbers from 0 to 255 for red, green, blue and how solid it is."""
        self.time, self.clock.place = self.time + dt, self.clock.place + beats
        self.ren.clear()
        self.rig.tick(dt, self.time, self.clock, lambda: levels, loud, calm)
        chain = Chain.of((effect.id, effect) for effect in chain)
        while not self.rack.ready(picture, chain):
            pass
        done = self.rack.run(picture, chain)
        self.ren.present()
        assert self.ren.gl.glGetError() == 0
        return self.ren.read(done).astype(int) if hasattr(done, "tex") else done


@pytest.fixture()
def bench(gfx):
    return Bench(gfx)


def photo(ren, seed=1):
    """Something with soft and hard edges, many colors, and dark and bright parts."""
    width, height = SIZE
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    pixels = np.stack([(np.sin(x * 9 + seed) + 1) / 2, (np.cos(y * 7 + x * 3) + 1) / 2, x * y], 2)
    pixels[10:24, 8:30], pixels[30:44, 60:88] = (0.95, 0.05, 0.1), (0.02, 0.02, 0.02)
    return Texture.from_array(ren, (pixels * 255).astype(np.uint8))


def one(kind, number="e1", **facts):
    return Effect.read({"id": number, "kind": kind, **facts})


# -- each effect ---------------------------------------------------------------------------------
@pytest.mark.parametrize("group", effects.GROUPS)
def test_every_effect_changes_a_picture_and_mixes_with_it(bench, group):
    """With nothing of it, the picture is as before. At first, nobody has to look for the knob that makes something happen."""
    picture, other = photo(bench.ren), photo(bench.ren, 3)
    plain = bench.frame(picture, one("levels", knobs=[0.5, 0.5, 0.5]))
    kinds = [key for key, kind in KINDS.items() if kind.group == group]
    assert kinds
    for key in kinds:
        bench.rack = Rack(bench.ren, bench.rig)
        bench.clock.place = 0.0
        off = bench.frame(picture, one(key, amount=0.0001))
        assert np.abs(off[:, :, :3] - plain[:, :, :3]).max() <= 2, key
        shown = [bench.frame(picture if i % 2 else other, one(key), beats=0.21) for i in range(6)]
        assert max(np.abs(seen[:, :, :3] - plain[:, :, :3]).mean() for seen in shown) > 1.5, key


def test_a_knob_at_either_end_never_breaks_a_picture(bench):
    picture = photo(bench.ren)
    for key, kind in KINDS.items():
        for end in (0, 1):
            seen = bench.frame(picture, one(key, knobs=[end] * len(kind.knobs)))
            assert seen.shape == (SIZE[1], SIZE[0], 4) and seen.max() <= 255, key


def test_effects_share_as_few_passes_as_possible():
    """Each pass costs time. Only those that look around, or back, need one of their own."""
    assert passes(("hue", "mirror", "levels", "twirl")) == [((0, 1, 2, 3), False)]
    assert passes(("hue", "blur", "mirror", "glow")) == [((0,), False), ((1, 2), False), ((3,), False)]
    assert passes(("mirror", "trails", "hue")) == [((0, 1), True), ((2,), False)] and passes(()) == []
    assert passes(("hue",) * 8) == [((0, 1, 2, 3, 4, 5), False), ((6, 7), False)], "a small graphics chip has no room for a very long one"
    assert source(("hue", "mirror"), False) is source(("hue", "mirror"), False)


def still(kind):
    return Chain.of([("e1", one(kind))]).still


def test_effects_that_only_depend_on_the_picture_are_known(bench):
    """A photo with such an effect is only drawn once. If one of them moved after all, it would stand still in the show."""
    picture = photo(bench.ren)
    kinds = [kind for kind in KINDS if still(kind)]
    assert {"levels", "mirror", "blur"} <= set(kinds) and not {"hue", "trails", "strobe", "waves"} & set(kinds)
    for kind in kinds:
        seen = [bench.frame(picture, one(kind), beats=0.37, dt=0.21, levels=(i, 1, 2), loud=i / 4) for i in range(4)]
        assert all((later == seen[0]).all() for later in seen), kind
    assert not Chain.of([("e1", one("levels", moves=[{"source": "beat"}]))]).still


def test_a_photo_is_only_drawn_again_after_a_change(bench, monkeypatch):
    drawn, picture, fullscreen = [], photo(bench.ren), bench.ren.fullscreen
    monkeypatch.setattr(bench.ren, "fullscreen", lambda *arguments, **facts: drawn.append(1) or fullscreen(*arguments, **facts))

    def frames(*chain, of=picture):
        chain = Chain.of((effect.id, effect) for effect in chain)
        while not bench.rack.ready(of, chain):
            pass
        drawn.clear()
        for _ in range(5):
            bench.rig.tick(1 / 60, 1.0, bench.clock, lambda: (1, 1, 1), 0.5, True)
            shown = bench.rack.once(of, chain)
            bench.ren.present()
        return len(drawn), shown

    assert frames(one("mirror"))[0] == 1 and frames(one("mirror", knobs=[0.9, 0.5]))[0] == 1 and frames(one("hue"))[0] == 5
    assert frames(one("mirror"))[0] == 1 and frames(one("mirror"), of=photo(bench.ren, 2))[0] == 1
    count, shown = frames()
    assert count == 0 and shown is picture


def test_new_shaders_come_one_in_a_frame(bench, monkeypatch):
    """Compiling takes a moment, and the show must not stop for several of them."""
    made, shader = [], bench.ren.shader

    def counted(text):
        if not bench.ren.compiled(text):
            made.append(text)
        return shader(text)

    monkeypatch.setattr(bench.ren, "shader", counted)
    picture, chain = photo(bench.ren), Chain.of((str(i), one(kind, f"e{i}")) for i, kind in enumerate(("blur", "swap", "glow", "slices", "echo")))
    results, counts = [], []
    for _ in range(len(passes(chain.kinds)) + 1):
        bench.rig.tick(1 / 60, 1.0, bench.clock, lambda: (1, 1, 1), 0.5, True)
        results.append(bench.rack.run(picture, chain))
        counts.append(len(made))
        bench.ren.present()
    assert counts == [1, 2, 2]
    assert results[0] is picture and results[-1] is not picture


def test_effects_in_one_pass_do_the_same_as_one_after_the_other(bench):
    picture = photo(bench.ren)
    chain = one("posterize", "a"), one("mirror", "b"), one("tint", "c", amount=0.5), one("vignette", "d")
    together, step = bench.frame(picture, *chain), picture
    for effect in chain:
        pixels = bench.frame(step, effect)[:, :, :3].astype(np.uint8)
        step = Texture.from_array(bench.ren, pixels)
    difference = np.abs(together[:, :, :3] - pixels.astype(int))
    assert np.median(difference) <= 2 and (difference > 24).mean() < 0.03, "only at edges, where a picture in between is less exact"


@pytest.mark.parametrize("kinds, copied, right_there", [(("hue", "vignette"), 2, 1), (("trails", "dark"), 3, 2), (("blur", "mirror"), 2, 2), (("mirror", "trails"), 2, 2)])
def test_the_last_pass_draws_right_on_the_display_if_it_can(bench, kinds, copied, right_there):
    """That saves a copy. It looks the same, only sharper."""
    chain, seen = Chain.of((str(i), one(kind, f"e{i}", knobs=[0.5] * len(KINDS[kind].knobs))) for i, kind in enumerate(kinds)), []
    for direct, draws in (False, copied), (True, right_there):
        bench.rack, bench.time = Rack(bench.ren, bench.rig), 20.0
        while not bench.rack.ready(photo(bench.ren), chain):
            pass
        bench.ren.clear()
        bench.rig.tick(1 / 60, 20.0, SimpleNamespace(place=0.0, tempo=120.0), lambda: (1, 1, 1), 0.5, True)
        bench.rack.show(photo(bench.ren), chain, direct)
        assert bench.ren.draw_calls == draws + ("trails" in kinds), "a memory begins with a copy"
        seen.append(bench.ren.screenshot().astype(int))
        bench.ren.present()
    assert np.abs(seen[0] - seen[1]).mean() < 5


def test_what_has_been_seen_fades_away_completely(bench):
    dark = Texture.from_array(bench.ren, np.zeros((54, 96, 3), np.uint8))
    bench.frame(photo(bench.ren), one("trails"))
    later = bench.frame(dark, one("trails"))
    assert later[:, :, :3].max() > 200
    for _ in range(300):
        later = bench.frame(dark, one("trails"))
    assert later[:, :, :3].max() == 0


def test_an_effect_with_a_memory_does_not_begin_in_the_dark(bench):
    """Somebody may add it in the middle of a show."""
    picture = photo(bench.ren)
    before = bench.frame(picture, one("levels", knobs=[0.5, 0.5, 0.5]))
    assert np.abs(bench.frame(picture, one("ghosts"))[:, :, :3] - before[:, :, :3]).max() <= 3
    bench.clock.place = 0.1
    assert bench.frame(picture, one("stutter"), beats=0.01)[:, :, :3].max() > 200


def test_a_speed_does_not_make_the_picture_race(bench):
    """After an hour, a small change of the speed must not move the picture by an hour's worth of it."""
    picture, bench.time = photo(bench.ren), 3600.0
    before = bench.frame(picture, one("scroll", knobs=[0.6, 0.5]))
    after = bench.frame(picture, one("scroll", knobs=[0.7, 0.5]))
    assert np.abs(before - after).mean() < 6


@pytest.mark.parametrize("source, length", [("beat", 0.25), ("time", 0.125)])
@pytest.mark.parametrize("calm", [True, False])
def test_the_strobe_filter_also_limits_what_moves_a_knob(bench, source, length, calm):
    """A knob that goes on and off all the time would be a strobe as well."""
    picture = Texture.from_array(bench.ren, np.zeros((8, 8, 3), np.uint8))
    move = {"source": source, "shape": "square", "length": length}
    lights = [bench.frame(picture, one("invert", moves=[move]), beats=1 / 30, calm=calm)[4, 4, 0] > 100 for _ in range(120)]     # two seconds at 120 beats a minute
    flashes = sum(after and not before for before, after in zip(lights, lights[1:], strict=False)) / 2
    assert flashes <= 3 if calm else flashes > 6


@pytest.mark.parametrize("calm, most", [(True, 3), (False, 16)])
def test_the_strobe_filter_limits_flashes(bench, calm, most):
    picture = Texture.from_array(bench.ren, np.full((8, 8, 3), 200, np.uint8))
    lights = [bench.frame(picture, one("strobe", knobs=[1.0, 0.5, 0.0]), beats=1 / 30, calm=calm)[4, 4, 0] > 100 for _ in range(120)]
    flashes = sum(now and not before for before, now in zip(lights, lights[1:], strict=False)) / 2
    assert flashes <= most + 0.5 and (calm or flashes > 3.5)


def test_parts_of_a_picture_become_clear(bench):
    half = np.zeros((54, 96, 3), np.uint8)
    half[:, 48:] = (0, 255, 0)
    picture = Texture.from_array(bench.ren, half)
    dark, green = bench.frame(picture, one("dark")), bench.frame(picture, one("green"))
    assert dark[20, 10, 3] == 0 and dark[20, 80, 3] == 255 and green[20, 80, 3] == 0 and green[20, 10, 3] > 200
    again = bench.frame(picture, one("dark", "a"), one("blur", "b"), one("hue", "c"))
    assert again[20, 10, 3] == 0 and again[20, 80, 3] == 255, "effects after it leave it clear"


def test_a_color_and_a_large_photo_have_a_sensible_size(bench):
    assert bench.frame((200, 40, 0), one("vignette")).shape[:2] == (288, 512)
    large = Texture.from_array(bench.ren, np.zeros((1200, 1600, 3), np.uint8))
    assert bench.frame(large, one("hue")).shape[:2] == (576, 768)
    assert bench.frame(large) is large, "without effects nothing is copied"


# -- what moves the knobs ----------------------------------------------------------------------------
def test_an_angle_is_told_in_degrees_and_all_else_in_percent():
    assert [KINDS["hue"].spoken(number, 0.25) for number in range(4)] == ["25%", "90°", "25%", "25%"]
    assert [KINDS["move"].spoken(4, value) for value in (0, 0.5, 1)] == ["-180°", "0°", "180°"] and KINDS["gradient"].spoken(2, 0) == "-180°"
    assert KINDS["mirror"].spoken(1, 0) == "Left"
    assert all(knob.turn and not knob.options for kind in KINDS.values() for knob in kind.knobs if knob.label in ("Hue", "Angle", "Turn"))


def test_movements_stay_within_their_ends_and_come_back():
    for shape in SHAPES:
        places = [wave(shape, place / 40) for place in range(400)]
        assert 0 <= min(places) < 0.2 and 0.8 < max(places) <= 1, shape
        if shape not in ("random", "wander"):
            assert places[:40] == pytest.approx(places[40:80], abs=1e-9)
    assert all(min(wave("stay", i / 40), wave("stay", i / 40 + 0.5)) == 0 for i in range(40)), "one has gone before the other comes"
    assert [wave("stay", place) for place in (0.1, 0.25, 0.4)] == [1, 1, 1]
    assert max(abs(wave("wander", i / 100) - wave("wander", (i + 1) / 100)) for i in range(500)) < 0.03


def test_a_knob_follows_the_beat_the_time_or_the_music():
    mover = Mover()
    mover.tick(10.0, 6.0, lambda: (0.9, 0.1, 0.0, 0.5))
    assert mover.of(None, 0.3) == 0.3
    assert mover.of(Drive("beat", "up", 4, 0.2, 0.6)) == pytest.approx(0.4) and mover.of(Drive("time", "down", 20)) == pytest.approx(0.5)
    assert mover.of(Drive("beat", "up", 4, 1.0, 0.0)) == pytest.approx(0.5), "it may go the other way"
    assert mover.of(Drive("beat", "up", 4, lead=0.25)) == pytest.approx(0.75)
    quick, slow = Drive("bass", calm=0.0), Drive("bass", calm=1.0)
    assert mover.of(quick) == mover.of(slow) == 0.9
    mover.tick(10.05, 6.1, lambda: (0.0, 0.0, 0.0, 0.0))
    assert mover.of(quick) == 0 and 0.8 < mover.of(slow) < 0.9, "it jumps up at once and falls back slowly"
    mover.tick(10.1, 6.2, lambda: (1.0, 0.0, 0.0, 0.0))
    assert mover.of(slow) == 1


def test_nobody_listens_as_long_as_no_knob_follows_the_music():
    """Whatever is not in use costs nothing."""
    mover, asked = Mover(), []
    for i in range(5):
        mover.tick(i / 60, i / 30, lambda: asked.append(1) or (1, 1, 1, 1))
        mover.of(None, 0.3), mover.of(Drive("beat")), mover.of(Drive("time"))
    assert not asked
    assert [mover.of(Drive(source)) for source in ("bass", "mid", "volume")] == [1, 1, 1] and len(asked) == 1, "and only once in a frame"


def test_silence_moves_nothing():
    """The engine calls the usual level 1, also when there is no sound at all."""
    assert max(heard((1, 1, 1), 0.0)) == 0 and heard((2.2, 1, 0.3), 0.8)[0] == 1 and heard((2.2, 1, 0.3), 0.8)[2] == 0


def test_a_drive_moves_the_picture(bench):
    picture = Texture.from_array(bench.ren, np.full((54, 96, 3), 128, np.uint8))
    chain = one("levels", knobs=[0.0, 0.5, 0.5], moves=[None, {"source": "bass", "calm": 0, "low": 0.1, "high": 0.9}])
    quiet, loud = bench.frame(picture, chain, levels=(0.2, 1, 1)), bench.frame(picture, chain, levels=(3, 1, 1), loud=1)
    assert loud[5, 5, 0] > quiet[5, 5, 0] + 150


# -- the model ------------------------------------------------------------------------------------------
def test_effects_survive_their_way_through_json_and_a_restart(tmp_path):
    chain = one("tunnel", "e1", amount=0.4, moves=[{"source": "volume"}, None, {"source": "beat", "shape": "random", "length": 2}]), one("invert", "e2", on=False)
    mapping = Mapping((Layer("l1", effects=chain, side="a", move=Drive("time")),), effects=chain[:1])
    assert Mapping.read(json.loads(json.dumps(asdict(mapping)))) == mapping
    plans = Plans(tmp_path / "m.json")
    plans.change(mapping)
    plans.save()
    assert Plans(tmp_path / "m.json").mapping == mapping
    assert len(chain[0].moves) == 5 and chain[1].moves == () and one("hue").knobs == (0.33, 0.5, 0.0)


@pytest.mark.parametrize("change, says", [
    ({"kind": "explode"}, "effect"), ({"kind": "hue", "knobs": ["1"]}, "number"), ({"kind": "hue", "knobs": [1] * 5}, "no more"), ({"kind": "hue", "amount": True}, "number"),
    ({"kind": "hue", "on": 1}, "true or false"), ({"kind": "hue", "moves": [{"source": "moon"}]}, "moves"), ({"kind": "hue", "moves": [5]}, "moves"), ({"kind": "hue", "id": "../"}, "number"),
])
def test_effects_are_checked(change, says):
    with pytest.raises(Mistake, match=says):
        Effect.read({"id": "e1", **change})


def test_changing_the_effects_of_a_layer_and_of_everything():
    mapping, number = rewired(Mapping(), "l1", "add", {"kind": "mirror"})
    assert number == "e1" and mapping.layers[0].effects[0].kind == "mirror" and not mapping.effects
    mapping, second = rewired(mapping, "l1", "add", {"kind": "hue", "value": {"amount": 0.5}})
    mapping, _ = rewired(mapping, "l1", "move", {"id": second, "to": 0})
    assert [(effect.kind, effect.amount) for effect in mapping.effects_of("l1")] == [("hue", 0.5), ("mirror", 1.0)]
    mapping, _ = rewired(mapping, "l1", "set", {"id": second, "value": {"knobs": [0.9, 0.1, 0.2]}})
    assert mapping.effects_of("l1")[0].knobs == (0.9, 0.1, 0.2)
    mapping, _ = rewired(mapping, "l1", "set", {"id": second, "value": {"kind": "blur"}})
    assert mapping.effects_of("l1")[0] == one("blur", second, amount=0.5), "another effect begins with knobs of its own"
    mapping, _ = rewired(mapping, "l1", "delete", {"id": second})
    mapping, _ = rewired(mapping, "", "add", {"kind": "glow"})
    assert [len(mapping.effects_of(layer)) for layer in ("l1", "")] == [1, 1] and mapping.chain("l1").kinds == ("mirror", "glow")
    assert not rewired(mapping, "", "clear", {})[0].effects
    mapping, _ = rewired(mapping, "l1", "turn", {"id": "e1", "turns": [[2, 0.8], [0, 0.3]]})
    turned = mapping.effects_of("l1")[0]
    assert (turned.amount, turned.knobs[1], turned.value(0), turned.value(2)) == (0.3, 0.8, 0.3, 0.8)
    for drive, then in ({"source": "mid"}, Drive("mid")), ({"low": 0.4}, Drive("mid", low=0.4)), (None, None):
        mapping, _ = rewired(mapping, "l1", "drive", {"id": "e1", "knob": 1, "drive": drive})
        assert mapping.effects_of("l1")[0].move(1) == then
    assert mapping.effects_of("l1")[0].moves == ()
    for layer, do, facts in (("gone", "add", {"kind": "hue"}), ("l1", "set", {"id": "e9"}), ("l1", "burn", {}), ("l1", "add", {"kind": "x"}), ("l1", "move", {"id": "e1", "to": "1"}),
                              ("l1", "turn", {"id": "e1", "turns": [[9, 0]]}), ("l1", "turn", {"id": "e1"}), ("l1", "drive", {"id": "e1", "knob": 1, "drive": 5})):
        with pytest.raises(Mistake):
            rewired(mapping, layer, do, facts)
    for _ in range(effects.MOST - 1):
        mapping, _ = rewired(mapping, "", "add", {"kind": "hue"})
    with pytest.raises(Mistake, match="room"):
        rewired(mapping, "", "add", {"kind": "hue"})
    assert edited(mapping, [{"part": "layers", "id": "l1", "value": {"name": "A"}}]).effects == mapping.effects, "other changes leave them alone"


# -- the crossfader ------------------------------------------------------------------------------------------
def sided(blend="normal", **facts):
    layers = Layer("a", content=Content("color", color=(200, 0, 0)), side="a"), Layer("b", content=Content("color", color=(0, 0, 200)), side="b", blend=blend, **facts), Layer("c", opacity=0.5)
    return Mapping(layers, (Zone("z", layers=("a", "b", "c")), Zone("y", layers=("a",), opacity=0.5)))


def test_the_crossfader_leads_from_one_side_to_the_other():
    mover = Mover()
    parts = [mixer.shares(sided(), mover, mix) for mix in (0.0, 0.5, 1.0)]
    assert [(part["z", "a"], part["z", "b"]) for part in parts] == [(1, 0), (1, 0.5), (0, 1)], "the ground never shines through"
    assert [part["y", "a"] for part in parts] == [0.5, 0.25, 0] and all(part["z", "c"] == 0.5 for part in parts)
    assert [mixer.shares(sided("add"), mover, 0.5)["z", layer] for layer in "ab"] == [0.5, 0.5]
    assert mixer.shares(sided(effects=(one("dark"),)), mover, 0.5)["z", "a"] == 0.5


def test_faders_that_nobody_moves_are_not_counted_again(studio):
    fader, mover, mapping = mixer.Crossfader(studio), Mover(), sided()
    first = fader.shares(mapping, mover)
    assert fader.shares(mapping, mover) is first
    studio.apply({"mix": 100})
    fader.tick(1)
    assert fader.shares(mapping, mover)["z", "b"] == 1
    moving = mapping.with_layer("c", move=Drive("beat", "up", 1))
    mover.tick(0.0, 0.25, None)
    assert fader.shares(moving, mover)["z", "c"] == 0.25
    mover.tick(0.0, 0.75, None)
    assert fader.shares(moving, mover)["z", "c"] == 0.75


def test_a_dark_projection_has_a_reason(stage):
    """What the page says about a black picture, and what the renderer shows."""
    begin(stage)
    studio, white = stage.studio, Content("color", color=(255, 255, 255))
    studio.apply({"live": True})        # the reason itself is not on the projection then
    lower, upper = Layer("a", "Sky", white), Layer("b", "Front", white)
    for layers, mix, words in (((lower, upper), 0, ""), ((replace(lower, side="a"),), 0, ""), ((replace(lower, side="a"),), 60, ""), ((replace(lower, side="a"),), 100, "crossfader is at B"),
                               ((replace(lower, side="b"), replace(upper, side="b")), 0, "crossfader is at A"), ((replace(lower, blend="multiply"),), 0, "Sky is set to Multiply"),
                               ((replace(lower, blend="darken"), replace(upper, blend="subtract")), 0, "Sky is set to Darken"), ((lower, replace(upper, blend="multiply")), 0, ""),
                               ((replace(lower, side="b"), replace(upper, blend="multiply")), 0, "Front is set to Multiply"), ((replace(lower, on=False),), 0, "No zone"), ((replace(lower, opacity=0),), 0, "No zone"), ((), 0, "No zone")):
        studio.apply({"mix": mix})
        studio.plans.change(Mapping(layers, (Zone("z", "Wall", layers=tuple(layer.id for layer in layers)),)))
        studio.plans.switch(True)
        stage.run(1)
        why = studio.status()["mapping"]["dark"]
        assert words in why and bool(words) == bool(why) == (stage.gfx.ren.screenshot().max() < 8), (words, why)
    studio.plans.switch(False)
    assert studio.status()["mapping"]["dark"] == ""


def test_the_crossfader_goes_to_the_other_side_by_itself(studio):
    fader = mixer.Crossfader(studio)
    studio.apply({"mix_seconds": 2})
    studio.mix_goal = 1
    for _ in range(60):
        fader.tick(1 / 60)
    assert fader.place == pytest.approx(0.5, abs=0.02) and studio.mix == 50
    for _ in range(61):
        fader.tick(1 / 60)
    assert fader.place == 1 and studio.mix == 100 and studio.mix_goal is None
    studio.mix_goal = 0
    fader.tick(0.1)
    studio.apply({"mix": 80})       # a hand takes it
    for _ in range(60):
        fader.tick(1 / 60)
    assert fader.place == 0.8 and studio.mix_goal is None


# -- in a show ----------------------------------------------------------------------------------------------------
def looks(stage):
    stage.show.frame(1 / 60, 0)
    pixels = stage.gfx.ren.screenshot().astype(int)
    stage.gfx.ren.present()
    return pixels


def test_effects_work_with_and_without_a_mapping(stage):
    lights, plans = begin(stage), stage.studio.plans
    stage.studio.apply({"live": True})
    stage.run(3)
    plans.change(rewired(plans.mapping, "", "add", {"kind": "tint", "value": {"knobs": [0.0, 1.0, 0.6]}})[0])
    stage.run(0.1)
    seen = looks(stage)
    assert seen[:, :, 0].max() > 60 and seen[:, :, 2].max() < 0.6 * seen[:, :, 0].max(), "all of it is red"
    plans.switch(True)
    assert stage.run(20, until=lambda: stage.show.stage.running)
    stage.run(0.2)
    seen = looks(stage)
    assert seen[:, :, 0].max() > 60 and seen[:, :, 2].max() < 0.6 * seen[:, :, 0].max()
    plans.change(replace(plans.mapping, effects=()))
    stage.run(0.2)
    plans.switch(False)
    stage.run(0.2)
    assert not lights._chain


@pytest.mark.parametrize("copied, direct", [(6.0, 4.0), (5.0, 9.0)])
def test_the_show_measures_which_way_to_the_display_is_quicker(stage, monkeypatch, copied, direct):
    lights, plans, measured = begin(stage), stage.studio.plans, []
    monkeypatch.setattr(lights, "_watch", lambda now: None)

    def measure(work, *arguments):
        work(*arguments)
        if work != lights.show:
            return 1.0
        measured.append(arguments[0])
        return direct if arguments[0] else copied

    monkeypatch.setattr(lights, "_measure", measure)
    stage.run(4)
    measured.clear()
    plans.change(Mapping(effects=(one("hue"),)))
    stage.run(4)
    assert measured == [False] * 3 + [True] * 3 and lights._quicker == (direct < copied)
    plans.change(Mapping())
    stage.run(4)
    assert measured[6:] == [False] * 3, "without effects there is only one way"


def test_two_layers_show_the_same_visual_with_different_effects(stage):
    """The visual is computed once."""
    begin(stage)
    plans = stage.studio.plans
    left, right = (Zone(name, points=rectangle(x, 0, x + 0.5, 1), layers=(name,), fit="stretch") for name, x in (("a", 0), ("b", 0.5)))
    plans.change(Mapping((Layer("a", effects=(one("tint", knobs=[0.0, 1, 0.6]),)), Layer("b", effects=(one("tint", knobs=[0.6667, 1, 0.6]),))), (left, right)))
    plans.switch(True)
    stage.studio.apply({"live": True})
    assert stage.run(20, until=lambda: stage.show.stage.running)
    stage.run(0.5)
    seen = looks(stage)
    assert len(stage.show.stage.running) == 1
    assert seen[:, :600, 0].max() > 60 and seen[:, 680:, 2].max() > 60 and seen[:, :600, 2].max() < 0.6 * seen[:, :600, 0].max() and seen[:, 680:, 0].max() < 0.6 * seen[:, 680:, 2].max()


def test_a_layer_on_the_far_side_of_the_crossfader_rests(stage):
    begin(stage)
    plans = stage.studio.plans
    plans.change(Mapping((Layer("a", side="a", content=Content("color", color=(200, 0, 0))), Layer("b", side="b")), (Zone("z", layers=("a", "b")),)))
    plans.switch(True)
    stage.studio.apply({"live": True})
    stage.run(0.5)
    assert not stage.show.stage.running and (looks(stage)[300, 300] == (200, 0, 0)).all()
    stage.studio.apply({"mix": 100})
    stage.run(1)
    assert len(stage.show.stage.running) == 1 and abs(looks(stage)[300, 300] - (200, 0, 0)).max() > 40
