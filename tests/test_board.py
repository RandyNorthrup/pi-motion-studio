"""What control surfaces show and choose from: names, times, lamps, and the lists of favorites, setlists and scenes."""

from types import SimpleNamespace

import pytest

from motion_studio.lightshow import board as board_module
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
    seen = full.board.quick()
    assert seen["/show/visual"] == "Visual 1" and seen["/show/left"] == "0:12" and seen["/sound/level"] == 0.25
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
