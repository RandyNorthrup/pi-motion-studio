"""What control surfaces show and choose from: names, times, lamps, and the lists of favorites, setlists and scenes."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from band import LINE, PHONE, WEBCAM, Band
from motion_studio.lightshow import board as board_module, ears, effects
from motion_studio.lightshow.board import FAVORITES, LAYERS, SCENES, SETLISTS, ZONES
from motion_studio.lightshow.mapping import BLENDS, Content, Entry, Layer, Mapping, Setlist, Zone


class Shelf:
    """Instead of the library: favorites only."""

    def __init__(self, count):
        self.changes, self.asked = 0, 0
        self.liked = [(100 + number, f"key{number}", f"Visual {number}", number == 2) for number in range(1, count + 1)]

    def favorites(self, most):
        self.asked += 1
        return self.liked[:most]


@pytest.fixture
def full(studio):
    """A studio in the middle of a show with four layers: the show, a setlist, one visual and a color."""
    studio.library = Shelf(3)
    studio.plans.put_setlist("warm-up", Setlist((Entry("e1", key="key1", name="Visual 1"),)))
    studio.plans.put_setlist("Friday", Setlist((Entry("e1", key="key1", name="Visual 1"), Entry("e2", "shuffle", pool="best"), Entry("e3", key="key3", name="Visual 3")), end="stop"))
    studio.plans.change(Mapping(
        (Layer("a", "Wall"), Layer("b", "Booth", Content("setlist", "Friday", "Friday"), opacity=0.5), Layer("c", "Panels", Content("visual", "key2", "Visual 2")), Layer("d", "Wash", Content("color"), on=False)),
        (Zone("x", "Left", layers=("a", "b")), Zone("y", "Right", layers=("d",)))))
    studio.plans.save_as("Main stage")
    studio.plans.switch(True)
    studio.show = {"id": 101, "name": "Visual 1", "left": 12.4, "level": 0.25, "liked": True}
    studio.stage_report = {"layers": {
        "a": {"visual": "Visual 1", "id": 101}, "b": {"visual": "Visual 3", "id": 103, "entry": "e1", "left": 75.0, "passed": 0.254, "paused": False}, "c": {"visual": "Visual 2", "id": 102},
    }}
    return studio


def test_names_and_places(full):
    seen = full.board.slow()
    assert [seen[f"/layer/{number}/name"] for number in range(1, 6)] == ["Wall", "Booth", "Panels", "Wash", ""]
    assert [seen[f"/layer/{number}/there"] for number in range(1, 6)] == [1, 1, 1, 1, 0]
    assert [seen[f"/layer/{number}/content"] for number in range(1, 6)] == ["The show", "Setlist: Friday", "One visual", "A color", ""]
    assert [seen[f"/layer/{number}/steps/there"] for number in range(1, 5)] == [1, 1, 0, 0] and [seen[f"/layer/{number}/setlist/there"] for number in range(1, 5)] == [0, 1, 0, 0]
    assert seen["/layer/2/place"] == "1 of 3" and seen["/layer/2/coming"] == "Next: Shuffle: the best"
    assert seen["/zone/2/name"] == "Right" and seen["/zone/3/there"] == 0
    assert [seen[f"/setlist/{number}/name"] for number in range(1, 4)] == ["Friday", "warm-up", ""] and seen["/mapping/load/1/name"] == "Main stage"
    assert [seen[f"/favorite/{number}/name"] for number in range(1, 5)] == ["Visual 1", "Visual 2 (strobes)", "Visual 3", ""] and seen["/favorite/4/there"] == 0
    assert seen["/mapping/hint"] == "Scene: Main stage" and not seen["/favorite/hint"] and seen["/sound/input"] == "No input: made-up music"


def test_what_follows_in_a_setlist(full):
    def coming(entry, end="stop"):
        full.plans.put_setlist("Friday", Setlist(full.plans.setlists["Friday"].entries, end))
        full.stage_report["layers"]["b"]["entry"] = entry
        return full.board.slow()["/layer/2/place"], full.board.slow()["/layer/2/coming"]

    assert coming("e2") == ("2 of 3", "Next: Visual 3")
    assert coming("e3") == ("3 of 3", "Then it ends") and coming("e3", "loop") == ("3 of 3", "Next: Visual 1")
    assert coming("") == ("", "Next: Visual 1"), "it has not begun yet"
    full.plans.put_setlist("Friday", Setlist())
    assert full.board.slow()["/layer/2/coming"] == ""


def test_what_plays(full):
    full.ears.loudness.heard = ears.NOISE * (ears.FULL / ears.NOISE) ** 0.4
    seen = full.board.quick()
    assert seen["/show/visual"] == "Visual 1" and seen["/show/left"] == "0:12" and seen["/sound/level"] == 0.4 == full.ears.meters()["picture"], "the same as the page shows, and not what the show has told a while ago"
    assert [seen[f"/layer/{number}/left"] for number in range(1, 5)] == ["0:12", "1:15", "", ""] and seen["/layer/2/passed"] == 0.25
    assert "/layer/5/visual" not in seen, "what is not there needs no words"
    full.show["left"] = None
    assert full.board.quick()["/show/left"] == "Hold"
    # Without the show, the names of what can be seen stand there.
    full.plans.change(full.plans.mapping.with_layer("a", on=False))
    seen = full.board.quick()
    assert seen["/show/visual"] == "Visual 3 + Visual 2" and seen["/show/left"] == ""
    full.plans.switch(False)
    assert full.board.quick()["/show/visual"] == "Visual 1" and full.board.slow()["/mapping/hint"] == board_module.MAPPING_OFF


def test_notes_pass_and_the_usual_line_comes_back(full, monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr("motion_studio.studio.time.monotonic", lambda: clock.now)
    full.apply({"show_order": "shuffle", "show_pool": "liked"})
    assert full.board.line() == "Shuffle from favorites  ·  Scene: Main stage"
    full.set_toast("Added to favorites", "good", 2)
    assert full.board.line() == "Added to favorites"
    clock.now += 2.5
    full.apply({"show_order": "one"})
    assert full.board.line() == "Hold  ·  Scene: Main stage"


def test_a_layer_gets_something_else_to_show(full):
    table, layers = full.parameters, lambda: full.plans.mapping.layers
    table.set("/layer/1/play", 3)
    assert layers()[0].content == Content("visual", "key3", "Visual 3")
    table.set("/layer/3/setlist", 2)
    assert layers()[2].content == Content("setlist", "warm-up", "warm-up") and table.get("/layer/3/setlist").get() == 2 and table.get("/layer/1/setlist").get() == 0
    table.set("/layer/2/show", 1)
    assert layers()[1].content.kind == "show"
    before = full.plans.mapping
    for path, value in ("/layer/1/play", 0), ("/layer/1/play", 60), ("/layer/1/setlist", 9), ("/layer/8/play", 1), ("/layer/8/show", 1):
        table.set(path, value)
    assert full.plans.mapping == before, "empty places do nothing"
    table.set("/mapping/undo", 1)
    assert layers()[1].content.kind == "setlist"


def test_lamps_tell_which_favorite_is_on(full):
    table = full.parameters
    assert table.get("/show/play").get() == 1 and [table.get(f"/layer/{number}/play").get() for number in (1, 2, 3, 4, 5)] == [1, 3, 2, 0, None]
    full.stage_report = {}
    assert table.get("/layer/3/play").get() == 2, "the name of the plan, until the stage has begun"
    table.set("/show/play", 2)
    assert full.show_wish == 102
    full.show_wish = None
    table.set("/show/play", 0)
    table.set("/show/play", 40)
    assert full.show_wish is None


def test_one_visual_too_many_is_explained_on_the_surface(full):
    full.refusal = lambda _mapping: "This is one layer too many. The visuals that are on need 98.5 % of the time. Turn off a layer."
    before = full.plans.mapping
    full.parameters.set("/layer/4/play", 1)
    assert full.plans.mapping == before and full.board.line() == "This is one layer too many."


def test_favorites_of_the_show(full):
    table = full.parameters
    assert table.get("/show/liked").get() is True
    table.set("/show/liked", 0)
    table.set("/show/liked", 1)
    assert list(full.desk_wishes) == ["not liked", "liked"]
    full.plans.change(full.plans.mapping.with_layer("a", on=False))
    full.desk_wishes.clear()
    table.set("/show/liked", 1)
    assert not full.desk_wishes and full.board.line() == board_module.NOT_ON and table.get("/show/liked").get() is False


def test_zones_and_layers_like_a_patch_bay(full):
    table = full.parameters
    assert [table.get(f"/zone/1/layer/{layer}").get() for layer in range(1, 6)] == [True, True, False, False, None] and table.get("/zone/3/layer/1").get() is None
    table.set("/zone/1/layer/3", 1)
    table.set("/zone/1/layer/1", 0)
    table.set("/zone/1/layer/2", 1)     # it is on already
    table.set("/zone/1/layer/8", 1)
    table.set("/zone/9/layer/1", 1)
    assert full.plans.mapping.zones[0].layers == ("b", "c")


def test_blends_go_round(full):
    table, seen = full.parameters, []
    for _ in BLENDS:
        table.set("/layer/1/blend/next", 1)
        seen.append(full.plans.mapping.layers[0].blend)
    assert sorted(seen) == sorted(BLENDS) and seen[-1] == "normal"
    table.set("/layer/8/blend/next", 1)


@pytest.fixture
def dressed(full):
    """The same with effects: two for everything, and one for the wall that the beat moves."""
    drive = {"source": "beat", "length": 2}
    full.plans.change(replace(full.plans.mapping, effects=effects.read_all([{"id": "e1", "kind": "hue"}, {"id": "e2", "kind": "mirror", "knobs": [0.5, 0.5], "on": False}]))
                      .with_layer("a", effects=effects.read_all([{"id": "e1", "kind": "blur", "moves": [None, drive]}]), side="a"))
    return full


def test_faders_for_effects(dressed):
    table, plans = dressed.parameters, dressed.plans
    everything, wall = lambda: plans.mapping.effects, lambda: plans.mapping.layers[0].effects
    table.set("/effect/1/amount", 0.25)
    table.set("/effect/1/knob/3", 0.75)
    table.set("/effect/2/on", 1)
    table.set("/layer/1/effect/1/knob/1", 0.9)
    assert everything()[0].amount == 0.25 and everything()[0].knobs == (0.33, 0.5, 0.75) and everything()[1].on and wall()[0].knobs == (0.9,)
    assert [table.get(f"/effect/1/knob/{number}").get() for number in range(1, 5)] == [0.33, 0.5, 0.75, None], "it has three knobs"
    assert table.get("/effect/2/on").get() is True and table.get("/effect/3/on").get() is None and table.get("/layer/8/effect/1/amount").get() is None
    before = plans.mapping
    for path in "/effect/1/knob/4", "/effect/6/amount", "/effect/3/on", "/layer/1/effect/2/knob/1", "/layer/8/effect/1/on":
        table.set(path, 1)
    assert plans.mapping is before, "empty places do nothing"


def test_a_fader_of_an_effect_is_one_step_back(dressed):
    table, plans = dressed.parameters, dressed.plans
    for much in 0.8, 0.6, 0.4, 0.2:
        table.set("/effect/1/amount", much)
    plans.undo()
    assert plans.mapping.effects[0].amount == 1


def test_the_crossfader_from_outside(dressed):
    table = dressed.parameters
    table.set("/mix/fader", 0.35)
    assert dressed.mix == 35 and table.get("/mix/fader").get() == 0.35 and table.get("/mix/to").get() is None, "it stands between the two sides"
    table.set("/mix/to", "b")
    assert dressed.mix_goal == 1 and table.get("/mix/to").get() == "b"
    table.set("/mix/to", "a")
    assert dressed.mix_goal == 0 and table.get("/mix/to").get() == "a"
    dressed.mix_goal = None
    table.set("/mix/fader", 1)
    table.set("/mix/seconds", 12)
    assert table.get("/mix/to").get() == "b" and dressed.mix_seconds == 12
    assert [table.get(f"/layer/{number}/side").get() for number in (1, 2, 8)] == ["a", "always", None]
    table.set("/layer/2/side", "b")
    table.set("/layer/1/side", "always")
    table.set("/layer/8/side", "b")
    assert [layer.side for layer in dressed.plans.mapping.layers] == ["", "b", "", ""]


def test_names_of_effects_and_of_their_knobs(dressed):
    seen = dressed.board.effects()
    assert [seen[f"/effect/{number}/there"] for number in range(1, 7)] == [1, 1, 0, 0, 0, 0] and seen["/effect/1/name"] == "Hue" and "/effect/3/name" not in seen
    assert [seen[f"/effect/1/knob/{number}/there"] for number in range(1, 5)] == [1, 1, 1, 0] and seen["/effect/1/knob/2/name"] == "Saturation"
    assert seen["/effect/1/amount/text"] == "100%" and seen["/effect/1/knob/1/text"] == "119°" and seen["/effect/2/knob/1/text"] == "Top", "steps have names"
    assert seen["/layer/1/effect/1/knob/1/text"] == "Beat" and seen["/layer/1/effect/1/amount/text"] == "100%", "what moves by itself tells what moves it"
    assert [seen[f"{path}/effect/hint"] for path in ("", "/layer/1", "/layer/2", "/layer/8")] == ["2 effects", "1 effect", board_module.NO_EFFECTS, board_module.NO_LAYER]


def test_nothing_is_made_again_while_nothing_changes(dressed):
    board = dressed.board
    seen, wall = board.effects(), board._named["/layer/1/effect/1"]
    dressed.show = {**dressed.show, "level": 0.5}
    assert board.effects() is seen
    dressed.parameters.set("/effect/1/amount", 0.5)
    assert board.effects() is not seen and board.effects()["/effect/1/amount/text"] == "50%"
    assert board._named["/layer/1/effect/1"] is wall, "the effect of another layer is still the same"


def test_buttons_of_the_show(full):
    table = full.parameters
    table.set("/show/random", 1)
    table.set("/show/fade", 1)
    table.set("/show/change", "cut")
    assert full.show_wish == "random" and full.fade and full.show_change == "cut"
    table.set("/layer/2/pause", 1)
    table.set("/layer/2/pause", 0)
    assert list(full.layer_wishes) == [("b", "pause"), ("b", "go on")]
    assert [table.get(f"/layer/{number}/pause").get() for number in (1, 2, 5)] == [None, False, None]
    full.stage_report["layers"]["b"]["paused"] = True
    assert table.get("/layer/2/pause").get() is True


def test_more_than_there_is_room_for(full):
    addresses = set(full.board.slow())
    full.library = Shelf(200)
    layers = tuple(Layer(f"l{number}", f"Layer {number}") for number in range(LAYERS + 4))
    full.plans.change(Mapping(layers, tuple(Zone(f"z{number}", f"Zone {number}") for number in range(ZONES + 10))))
    for number in range(SETLISTS + 5):
        full.plans.put_setlist(f"Setlist {number:02}", Setlist())
        full.plans.save_as(f"Scene {number:02}")
    assert set(full.board.slow()) == addresses and len(full.board.favorites) == FAVORITES and len(full.board.scenes()) == SCENES
    assert full.board.slow()[f"/layer/{LAYERS}/name"] == "Layer 7"


def test_the_library_is_only_asked_after_a_change(full):
    for _ in range(20):
        full.board.slow()
        full.parameters.changed()
    assert full.library.asked == 1
    full.library.changes += 1
    full.library.liked.pop(0)
    assert full.board.slow()["/favorite/1/name"] == "Visual 2 (strobes)" and full.library.asked == 2


def test_a_studio_that_has_just_been_switched_on(studio):
    seen = studio.board.slow() | studio.board.quick()
    assert seen["/show/visual"] == "" and seen["/favorite/1/there"] == 0 and seen["/favorite/hint"] == "" and seen["/setlist/hint"] == board_module.NO_SETLISTS
    studio.library = Shelf(0)
    assert studio.board.slow()["/favorite/hint"] == board_module.NO_FAVORITES
    ears, studio.ears = studio.ears, None
    assert studio.board.slow()["/sound/input"] == ""
    studio.ears = ears


# -- the sound mixer ---------------------------------------------------------------------------------------
@pytest.fixture
def mixing(studio, monkeypatch):
    """A studio with a recorder, a webcam and a phone at its mixer, and two outputs."""
    for name in "record", "player":
        monkeypatch.setattr(ears, name, getattr(ears, name))
    studio.band = Band(studio.ears, (LINE, WEBCAM, PHONE))
    return studio


def test_the_mixer_from_outside(mixing):
    table, sounds, board = mixing.parameters, mixing.sounds, mixing.board
    names = [board.mixer()[f"/sound/{number}/name"] for number in range(1, 5)]
    assert names == [f"{LINE.name} (asleep)", f"{WEBCAM.name} (asleep)", PHONE.name, ""], "the phone moves the picture, so nobody needs the others"
    assert board.mixer()["/sound/4/there"] == 0 == board.mixer()["/sound/out/3/there"]
    for path, value, name, after in (("level", 0.5, "level", -12), ("mute", 1, "mute", True), ("bass", 6, "bass", 6), ("side", "mixed", "side", "mixed"), ("low_cut", 5000, "low_cut", 400), ("voice", 1, "voice", True)):
        table.set(f"/sound/2/{path}", value)
        assert sounds.channel("webcam")[name] == after
    mixing.band.play(0.1)
    assert board.mixer()["/sound/1/name"] == LINE.name and board.mixer()["/sound/2/name"] == WEBCAM.name, "somebody is at the mixer, so all meters move"
    assert table.get("/sound/2/level").get() == 0.5 and board.mixer()["/sound/2/level/text"] == "-12 dB"
    table.set("/sound/8/level", 1)
    assert table.get("/sound/8/level").get() is None, "there is no such input"
    table.set("/sound/2/picture", 1)
    mixing.band.play(0.1)
    assert set(mixing.ears.heard) == {"webcam", PHONE.id} and not table.get("/sound/auto").get()
    table.set("/sound/auto", 1)
    assert sounds.auto
    table.set("/sound/auto", 0)
    assert set(sounds.chosen) == {"webcam", PHONE.id}, "what had been chosen before is back"
    mixing.band.play(0.1)
    table.set("/sound/out/1/on", 0)
    assert board.slow()["/sound/input"] == "All outputs are off", "otherwise nobody knows why nothing can be heard"


def test_one_choice_and_one_switch_from_outside(mixing):
    table, sounds, board, ears = mixing.parameters, mixing.sounds, mixing.board, mixing.ears
    follow = table.get("/sound/follow")
    assert follow.get() == "auto" and [board.mixer()[f"/sound/follow/{what}"] for what in ("there", "1/name", "3/name", "4/name", "mix/there")] == [1, LINE.name, PHONE.name, "", 0]
    table.set("/sound/follow", "2")
    assert sounds.chosen == ["webcam"] and follow.get() == "2"
    table.set("/sound/follow", "7")
    assert follow.get() == "2", "there is no such input"
    table.set("/sound/follow", "mix")
    assert sounds.mix and follow.get() == "mix" and board.mixer()["/sound/follow/mix/there"]
    table.set("/sound/follow", "auto")
    assert sounds.auto
    sounds.listen("webcam", "line")
    assert follow.get() is None, "several only have a name on the page"
    sounds.listen()

    def there(path):
        return [board.mixer()[f"{path}/{what}"] for what in ("on/name", "on/there", "level/there", "solo/there")]
    assert there("/sound/1") == ["Speakers", 1, 0, 0] and there("/sound/2") == ["On", 1, 0, 0] and there("/sound/3") == ["Speakers", 1, 1, 0] and there("/sound/4") == ["", 0, 0, 0]
    table.set("/sound/1/on", 1)
    assert sounds.plays("line") and there("/sound/1") == ["Speakers", 1, 1, 1] and board.mixer()["/sound/follow/mix/there"], "now two of them are played"
    table.set("/sound/1/on", 0)
    table.set("/sound/2/on", 0)
    assert not sounds.plays("line") and there("/sound/2") == ["Off", 1, 0, 0] and board.mixer()["/sound/2/state"] == "Hears nothing"
    assert there("/sound/out/1") == ["On", 1, 1, 0] and there("/sound/out/2") == ["Off", 1, 0, 0] and not board.mixer()["/sound/out/there"]
    table.set("/sound/out/2/on", 1)
    assert there("/sound/out/2") == ["On", 1, 1, 0] and board.mixer()["/sound/out/there"], "one fader for both"
    ears.found = [WEBCAM]
    table.set("/sound/2/on", 1)
    assert not board.mixer()["/sound/follow/there"] and board.slow()["/sound/says"].startswith("The show follows: "), "with one input there is nothing to choose"


def test_what_older_surfaces_send_does_what_it_did(mixing):
    table, sounds = mixing.parameters, mixing.sounds
    table.set("/sound/3/mute", 1)
    assert not sounds.plays(PHONE.id) and table.get("/sound/3/speaker").get() is False and table.get("/sound/3/mute").get()
    table.set("/sound/3/mute", 0)
    assert sounds.plays(PHONE.id)
    table.set("/sound/1/mute", 0)
    assert not sounds.plays("line"), "many of them send that for everything when they start"
    table.set("/sound/1/speaker", 1)
    table.set("/sound/1/solo", 1)
    table.set("/sound/1/speaker", 0)
    assert not sounds.plays("line") and not sounds.channel("line")["solo"]
    table.set("/sound/2/mute", 1)
    assert table.get("/sound/2/on").get() is False, "a webcam that is muted hears nothing"
    table.set("/sound/2/mute", 0)
    table.set("/sound/2/speaker", 1)
    assert sounds.plays("webcam") and table.get("/sound/2/voice").get()
    table.set("/sound/out/1/mute", 1)
    assert table.get("/sound/out/1/on").get() is False
    table.set("/sound/out/1/mute", 0)
    assert table.get("/sound/out/1/on").get() is True


def test_the_outputs_from_outside(mixing):
    table, sounds, board = mixing.parameters, mixing.sounds, mixing.board
    assert [table.get(f"/sound/out/{number}/on").get() for number in (1, 2, 3)] == [True, False, None]
    table.set("/sound/out/2/on", 1)
    table.set("/sound/out/2/late", 40)
    table.set("/sound/out/level", 0.75)
    assert sounds.out == ["hdmi", "jack"] and sounds.way("jack")["late"] == 40 and sounds.master == 0 and board.mixer()["/sound/out/level/text"] == "0 dB"
    mixing.band.play(0.5)
    seen = board.quick()
    assert 0.5 < seen["/sound/1/meter"] <= 1 and 0.5 < seen["/sound/out/2/meter"] <= 1 and seen["/sound/7/meter"] == 0 < seen["/sound/out/meter"]


def test_the_mixer_is_not_described_again_while_nothing_changes(mixing):
    board, (stamp, _) = mixing.board, mixing.parameters.changed()
    before = board.mixer()
    mixing.band.play(0.3)
    assert board.mixer() is before
    mixing.sounds.set("line", level=-3)
    assert board.mixer() is not before and mixing.parameters.changed(stamp)[1] == {"/sound/1/level": pytest.approx(0.6875)}
