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
from motion_studio.lightshow.effects import KINDS, Effect
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Plans, Zone, edited, rewired
from motion_studio.lightshow.rack import Rack, Rig, kinds_of, passes, source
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
        self.rig.tick(dt, self.time, self.clock, levels, loud, calm)
        done = self.rack.run(picture, [(effect.id, effect) for effect in chain])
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
    assert source(("hue", "mirror"), False) is source(("hue", "mirror"), False)


def test_effects_in_one_pass_do_the_same_as_one_after_the_other(bench):
    picture = photo(bench.ren)
    chain = one("posterize", "a"), one("mirror", "b"), one("tint", "c", amount=0.5), one("vignette", "d")
    together, step = bench.frame(picture, *chain), picture
    for effect in chain:
        pixels = bench.frame(step, effect)[:, :, :3].astype(np.uint8)
        step = Texture.from_array(bench.ren, pixels)
    difference = np.abs(together[:, :, :3] - pixels.astype(int))
    assert np.median(difference) <= 2 and (difference > 24).mean() < 0.03, "only at edges, where a picture in between is less exact"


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
def test_movements_stay_within_their_ends_and_come_back():
    for shape in SHAPES:
        places = [wave(shape, place / 40) for place in range(400)]
        assert 0 <= min(places) < 0.2 and 0.8 < max(places) <= 1, shape
        if shape not in ("random", "wander"):
            assert places[:40] == pytest.approx(places[40:80], abs=1e-9)
    assert max(abs(wave("wander", i / 100) - wave("wander", (i + 1) / 100)) for i in range(500)) < 0.03


def test_a_knob_follows_the_beat_the_time_or_the_music():
    mover = Mover()
    mover.tick(1 / 60, 10.0, 6.0, (0.9, 0.1, 0.0, 0.5))
    assert mover.of(None, 0.3) == 0.3
    assert mover.of(Drive("beat", "up", 4, 0.2, 0.6)) == pytest.approx(0.4) and mover.of(Drive("time", "down", 20)) == pytest.approx(0.5)
    assert mover.of(Drive("beat", "up", 4, 1.0, 0.0)) == pytest.approx(0.5), "it may go the other way"
    assert mover.of(Drive("beat", "up", 4, lead=0.25)) == pytest.approx(0.75)
    quick, slow = Drive("bass", calm=0.0), Drive("bass", calm=1.0)
    assert mover.of(quick) == mover.of(slow) == 0.9
    mover.tick(0.05, 10.05, 6.1, (0.0, 0.0, 0.0, 0.0))
    assert mover.of(quick) == 0 and 0.8 < mover.of(slow) < 0.9, "it jumps up at once and falls back slowly"
    mover.tick(0.05, 10.1, 6.2, (1.0, 0.0, 0.0, 0.0))
    assert mover.of(slow) == 1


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
    assert [len(mapping.effects_of(layer)) for layer in ("l1", "")] == [1, 1] and kinds_of(mapping.chain(mapping.layers[0])) == ("mirror", "glow")
    assert not rewired(mapping, "", "clear", {})[0].effects
    for layer, do, facts in (("gone", "add", {"kind": "hue"}), ("l1", "set", {"id": "e9"}), ("l1", "burn", {}), ("l1", "add", {"kind": "x"}), ("l1", "move", {"id": "e1", "to": "1"})):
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
    assert not lights._kinds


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
