"""The ready shows: each one is checked data, light enough for a small computer, calm, and readable whatever somebody types. Choosing one never loses anything."""

from dataclasses import asdict, replace
from datetime import date
from itertools import combinations
import json
import sqlite3

import numpy as np
from PIL import Image
import pytest

from motion_studio import config
from motion_studio.lightshow import forms, library
from motion_studio.lightshow.drive import wave
from motion_studio.lightshow.effects import KINDS
from motion_studio.lightshow.mapping import MOST_LAYERS, Content, Layer, Mapping, Mistake, Plans, Setlist, Zone
from motion_studio.lightshow.shows import CATALOG, GROUPS, ORDER, PICTURES, occasions, stages, visuals
from motion_studio.lightshow.shows.parts import Draft, cleaned, halves
from motion_studio.lightshow.shows.start import ReadyShows
from motion_studio.studio import Studio

LONGEST = "Maximiliana Zo\u00eb & Bartholom\u00e4us J\u00f8rgensen"
FASTEST = 180 / 60                              # beats in a second of fast music
FAMILIES = {name: family for name, family in vars(visuals).items() if name.isupper()}


def typed(show, how):
    """What somebody might type for a show: nothing, as much as there is room for, or short words with accents."""
    if how == "nothing":
        return {}
    text = LONGEST if how == "long" else "\u00c1ngel & \u00c5sa"
    return {field.key: field.options[-1][0] if field.options else "8" * field.most if field.digits else text[:field.most].strip() for field in show.fields}


@pytest.fixture(params=["nothing", "short", "long"])
def words(request):
    return request.param


@pytest.fixture(params=CATALOG)
def show(request):
    return CATALOG[request.param]


# -- what a show may cost, and how calm it is ------------------------------------------------------------------
def moves(mapping):
    """Everything that moves a fader or a knob."""
    chains = [mapping.effects, *(layer.effects for layer in mapping.layers)]
    return [move for move in (*(layer.move for layer in mapping.layers), *(move for chain in chains for effect in chain for move in effect.moves)) if move]


def lit(mapping, moment):
    """[(zone, its layers that can be seen)] after some seconds, at 120 beats in a minute."""
    def there(layer):
        move = layer.move
        if not move or move.source not in ("time", "beat"):
            return layer.opacity > 0
        place = moment * (2 if move.source == "beat" else 1) / move.length + move.lead
        return move.low + (move.high - move.low) * wave(move.shape, place) > 0.004
    seen = {layer.id: layer for layer in mapping.layers if there(layer)}
    found = [(zone, [seen[number] for number in zone.layers if number in seen]) for zone in mapping.zones]
    return [(zone, layers) for zone, layers in found if layers]


def covered(zone):
    """How much of the projection the box around a zone takes. For one that comes from outside, the least that it takes on its way."""
    x, y = np.clip(np.transpose(zone.points), 0, 1)
    return max(np.ptp(x) * np.ptp(y), 0.06 if zone.path else 0)


def test_a_show_is_light_enough_for_a_small_computer(show, words):
    mapping, _ = show.build(typed(show, words))
    assert len(mapping.layers) <= MOST_LAYERS and len(mapping.effects) <= 1
    for moment in np.arange(0, 200, 0.5):
        there = lit(mapping, moment)
        assert len({layer.id for _, layers in there for layer in layers if layer.content.kind in ("visual", "setlist")}) <= 2, "two visuals at the same time"
        assert len(there) <= (11 if words == "nothing" else 14), "about ten zones, and some more for words"
        assert sum(covered(zone) * len(layers) for zone, layers in there) < 4, "every point of the projection is painted less than four times"
    kinds = {effect.kind for chain in (mapping.effects, *(layer.effects for layer in mapping.layers)) for effect in chain}
    assert all(KINDS[kind].way in ("color", "place") for kind in kinds), "effects that need no image of their own"


def test_nothing_flashes(show, words):
    mapping, setlists = show.build(typed(show, words))
    for move in moves(mapping):
        rounds = {"beat": FASTEST / move.length, "time": 1 / move.length}.get(move.source)
        assert rounds <= 1.5 if rounds else move.calm >= 0.5, "at most every second beat, and what follows the music falls slowly"
    assert not any(effect.kind in ("strobe", "flash", "invert") for chain in (mapping.effects, *(layer.effects for layer in mapping.layers)) for effect in chain)
    # Shapes that follow each other on the same way must not come more often than three times in a second either.
    ways = {}
    for zone in mapping.zones:
        if zone.path and zone.way != "back" and zone.facing != "spin":
            ways.setdefault((zone.points, zone.lap, zone.lap_unit), []).append(zone)
    for (_, lap, unit), zones in ways.items():
        assert len(zones) / (lap * 4 / FASTEST if unit == "bars" else lap) <= 3
    for setlist in setlists.values():
        assert all(entry.every >= (8 if entry.unit == "bars" else 20) and entry.change in ("melt", "fade") for entry in setlist.entries)


def test_no_visual_of_a_show_flashes_or_is_missing():
    """Only on a device with the large collection, which is only read."""
    if not library.PATH.is_file():
        pytest.skip("the collection is not here")
    names = {key: name for family in FAMILIES.values() for key, name in family}
    collection = sqlite3.connect(f"{library.PATH.as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        there = {key: (name, flashes) for key, name, flashes in collection.execute(f"SELECT key, name, flashes FROM pictures WHERE key IN ({', '.join('?' * len(names))})", tuple(names))}  # noqa: S608
    finally:
        collection.close()
    assert {key: name for key, (name, _) in there.items()} == names
    assert max(flashes for _, flashes in there.values()) <= 2


# -- what it looks like ------------------------------------------------------------------------------------------
def frame(zone):
    """The box around a zone, on a stage that is 16 wide and 9 high."""
    x, y = np.transpose(zone.points) * np.array(((16,), (9,)))
    return x.min(), y.min(), x.max(), y.max()


def test_words_fit_and_keep_their_form(show, words):
    mapping, _ = show.build(typed(show, words))
    lines = [zone for zone in mapping.zones if zone.shape == "text"]
    for zone in lines:
        left, top, right, bottom = frame(zone)
        assert left >= 0.3 and right <= 15.7 and top >= 0.1 and bottom <= 8.9, f"{zone.text} leaves the picture"
        a, b, c, d = forms.measured(zone.text)
        assert (right - left) / (bottom - top) == pytest.approx((c - a) / (d - b), rel=0.01), f"{zone.text} is squeezed"
        assert (bottom - top) / (d - b) * forms.CAPITAL >= 0.4, f"{zone.text} is too small to read from across a room"

    def together(one, other):
        """Whether two lines are there at the same time."""
        return any({one.id, other.id} <= {zone.id for zone, _ in lit(mapping, moment)} for moment in np.arange(0, 200, 1.0))
    for one, other in combinations([zone for zone in lines if not zone.name.removesuffix(" 1").removesuffix(" 2").endswith("shadow")], 2):
        if together(one, other):
            a, b = frame(one), frame(other)
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] + 0.2 or b[3] <= a[1] + 0.2, f"{one.text} lies over {other.text}"


def test_what_somebody_types_is_on_the_stage():
    for key, given in {"birthday": {"name": "Zo\u00eb", "age": "7"}, "wedding": {"names": "\u00c5sa & \u00c1ngel", "date": "June 12, 2027"}, "anniversary": {"names": "Ruth & Carl", "years": "50"},
                       "graduation": {"name": "Mia", "year": "2031"}, "newyear": {"line": "Feliz a\u00f1o"}, "techno": {"act": "Night Owls"}}.items():
        seen = " ".join(zone.text for zone in CATALOG[key].build(given)[0].zones if zone.shape == "text")
        assert all(word in seen for text in given.values() for word in text.split()), seen


def test_a_long_name_takes_two_lines_that_are_about_as_long():
    assert halves("Maximiliana & Bartholomew") == ("Maximiliana &", "Bartholomew") and halves("Alexandria") is None
    draft = Draft("Test")
    draft.words(LONGEST, draft.color("White", "ffffff"), 8, 4.5, 14, 3)
    assert [zone["text"] for zone in draft.zones] == ["Maximiliana Zo\u00eb &", "Bartholom\u00e4us J\u00f8rgensen"]
    with pytest.raises(Mistake, match="too long"):
        draft.words("A" * 25, "l1", 8, 4.5, 14, 3)


def test_words_from_a_phone_become_letters_that_there_are():
    assert cleaned("  Zoe\u0308 \u2019n\u2019 \u201cFriends\u201d\u00a0\u2013 O\u2019Neil ") == "Zo\u00eb 'n' \"Friends\" - O'Neil"
    assert cleaned("No\u200da") == "Noa", "letters that nobody can see are left out"
    assert cleaned("\u1e00sa") == "Asa", "an accent that there is no outline for is left out"
    with pytest.raises(Mistake, match="leave it out"):
        cleaned("Emma \U0001f382")


def test_the_hebrew_words_are_right():
    """The letters by their names, so that nobody has to trust the direction in which an editor shows them."""
    letters = {"mem": "\u05de", "zayin": "\u05d6", "lamed": "\u05dc", "tet": "\u05d8", "vav": "\u05d5", "bet": "\u05d1", "het": "\u05d7", "nun": "\u05e0", "kaf": "\u05db", "he": "\u05d4", "shin": "\u05e9", "final mem": "\u05dd"}
    def spelled(*names):
        return "".join(letters.get(name, name) for name in names)
    mazel_tov = spelled("mem", "zayin", "lamed", " ", "tet", "vav", "bet")
    assert mazel_tov == occasions.MAZEL_TOV
    assert occasions.HAPPY_HANUKKAH.split()[0] == spelled("het", "nun", "vav", "kaf", "he") and occasions.HAPPY_HANUKKAH.split()[1][0] == letters["shin"]
    # The first letter is at the right: seen from the left, the word begins with its last one.
    rings, _ = forms.word(mazel_tov)
    first, last = (forms.word(letters[name])[0][0] for name in ("mem", "bet"))
    outlines = sorted(rings, key=lambda ring: ring[:, 0].min())
    assert len(outlines[0]) == len(last) and any(len(ring) == len(first) and ring[:, 0].max() > 0.99 for ring in rings)
    for hebrew in "yes", "no":
        texts = [zone.text for zone in CATALOG["mitzvah"].build({"hebrew": hebrew})[0].zones if zone.shape == "text"]
        assert (mazel_tov in texts) == (hebrew == "yes") and "Mazel Tov" in texts


def test_the_candles_of_every_night_of_hanukkah():
    """The helper in the middle always burns. The first candle is the one farthest right, and each night brings one more to the left of it."""
    for night in range(1, 9):
        mapping, _ = CATALOG["hanukkah"].build({"night": str(night)})
        left, _, right, _ = frame(next(zone for zone in mapping.zones if zone.figure == "flames"))
        dark = [frame(zone) for zone in mapping.zones if zone.name == "Not lit yet"]
        places = np.linspace(left, right, 9) + np.linspace(0.1, -0.1, 9)
        burning = [place - 4 for place, x in enumerate(places) if not any(a < x < b for a, _, b, _ in dark)]
        assert burning == sorted([0, *(4, 3, 2, 1, -1, -2, -3, -4)[:night]]), night


def test_the_years_that_are_usual(monkeypatch):
    class Day(date):
        now = date(2030, 12, 31)

        @classmethod
        def today(cls):
            return cls.now
    monkeypatch.setattr(occasions, "date", Day)
    year = CATALOG["newyear"].fields[0]
    assert year.usual() == "2031"
    Day.now = date(2031, 1, 1)
    assert year.usual() == "2031" and CATALOG["graduation"].words()["year"] == "2031"


def test_jubilees_have_their_color():
    def number(years):
        mapping, _ = CATALOG["anniversary"].build({"years": years})
        zone = next(zone for zone in mapping.zones if zone.name == "Years")
        return next(layer.content.color for layer in mapping.layers if layer.id == zone.layers[0])
    red, green, blue = number("50")
    assert red > green > 2 * blue, "gold"
    red, green, blue = number("40")
    assert red > 3 * green and red > 2 * blue, "ruby"


# -- the list -------------------------------------------------------------------------------------------------------
def test_numbers_stay_what_they_are():
    assert ORDER[:26] == ("birthday", "kids", "sweet", "wedding", "anniversary", "mitzvah", "graduation", "baby", "newyear", "halloween", "winter", "hanukkah", "house", "techno", "trance", "dnb",
                          "dubstep", "hiphop", "rock", "metal", "pop", "disco", "reggae", "latin", "jazz", "ambient"), "a new show comes last"
    every = [*occasions.OCCASIONS, *stages.STAGES]
    assert set(ORDER) == {show.key for show in every} and len(ORDER) == len(every), "each show has a number"
    assert len({show.title for show in every}) == len(every) and {show.group for show in every} == set(GROUPS)


def test_every_show_is_its_own():
    """Not the same picture in other colors."""
    looks = {}
    for key, show in CATALOG.items():
        mapping, setlists = show.build()
        looks[key] = frozenset((zone.figure or zone.shape, tuple(zone.points)) for zone in mapping.zones if zone.points and zone.shape != "text" and (zone.figure or zone.shape != "rectangle"))
        assert looks[key] and setlists and all(": " in name and name.startswith(show.title) for name in setlists)
        assert 30 < len(show.about) < 230 and show.about.endswith(".")
    for one, other in combinations(looks, 2):
        assert not looks[one] & looks[other], f"{one} and {other} share shapes"


def test_every_show_has_its_picture():
    assert {path.name for path in PICTURES.iterdir()} == {f"{key}.jpg" for key in CATALOG}
    for path in PICTURES.iterdir():
        with Image.open(path) as picture:
            assert picture.size == (480, 270) and np.asarray(picture).std() > 20 and path.stat().st_size < 60_000


def test_a_show_is_data_that_a_phone_could_have_sent(show):
    mapping, setlists = show.build()
    assert Mapping.read(json.loads(json.dumps(asdict(mapping)))) == mapping
    assert all(Setlist.read(json.loads(json.dumps(asdict(setlist)))) == setlist for setlist in setlists.values())


def test_wrong_words_are_told():
    for given, about in (({"names": 5}, "text"), ({"names": "x" * 41}, "room for 40")):
        with pytest.raises(Mistake, match=about):
            CATALOG["wedding"].build(given)
    with pytest.raises(Mistake, match="one of"):
        CATALOG["mitzvah"].build({"kind": "other"})
    assert CATALOG["wedding"].build({"names": " ", "nothing": 1}) == CATALOG["wedding"].build("what?") == CATALOG["wedding"].build()


# -- on the stage, and back ------------------------------------------------------------------------------------------
OWN = Mapping((Layer("mine", "Mine", Content("color", color=(1, 2, 3))),), (Zone("z", "Window", layers=("mine",)),))


@pytest.fixture()
def shows():
    plans = Plans()
    return ReadyShows(plans)


def test_one_step_brings_back_what_was_there(shows):
    plans = shows.plans
    plans.change(OWN)
    plans.save_as("Stage left")
    plans.switch(False)
    for key in "wedding", "techno", "disco":
        shows.start(key)
        assert shows.on() == key and plans.on and plans.name == "" and shows.can_go_back
    assert shows.kept == "" and set(plans.saved) == {"Stage left"}, "it was saved already"
    assert shows.back()
    assert plans.mapping == OWN and plans.name == "Stage left" and not plans.on and not shows.on()
    assert not shows.back() and plans.mapping == OWN, "only once"
    assert plans.undo(back=False) and shows.on() == "disco" and plans.on, "and forth again"


def test_work_that_nobody_has_saved_is_saved(shows):
    plans = shows.plans
    plans.change(OWN)
    plans.saved = {"My setup 1": Mapping()}
    shows.start("rock")
    assert shows.kept == "My setup 2" and plans.saved["My setup 2"] == OWN
    shows.start("jazz")
    assert shows.kept == "My setup 2" and set(plans.saved) == {"My setup 1", "My setup 2"}, "a ready show itself is nobody's work"
    assert shows.back() and plans.mapping == OWN and set(plans.saved) == {"My setup 1"}, "it is there again, so nobody needs the copy"
    shows.start("rock")
    plans.change(plans.mapping.with_zone(plans.mapping.zones[0].id, name="Changed"))
    assert not shows.can_go_back and shows.on() == "rock", "one more step was taken, and it is still this show"
    changed = plans.mapping
    shows.start("jazz")
    assert shows.kept and plans.saved[shows.kept] == changed, "a show that somebody has changed is their work"


def test_a_show_ends_also_after_somebody_has_changed_it(shows):
    plans = shows.plans
    assert not shows.end(), "there is none"
    plans.change(OWN)
    plans.save_as("Stage left")
    shows.start("rock")
    assert shows.end() and (plans.mapping, plans.on, plans.name) == (OWN, False, "Stage left") and set(plans.saved) == {"Stage left"}
    shows.start("rock")
    plans.change(plans.mapping.with_zone(plans.mapping.zones[0].id, name="Changed"))
    changed = plans.mapping
    assert not shows.can_go_back and shows.end()
    assert (plans.mapping, plans.on, plans.name) == (OWN, False, "Stage left") and plans.saved[shows.kept] == changed, "what somebody has changed is their work"
    assert plans.undo() and plans.mapping == changed and plans.on and shows.on() == "rock", "and one step back it is there again"


def test_the_end_of_the_second_show_is_not_the_first_one_again(shows):
    plans = shows.plans
    plans.change(OWN)
    shows.start("rock")
    plans.change(plans.mapping.with_zone(plans.mapping.zones[0].id, name="Changed"))
    shows.start("jazz")
    assert shows.can_go_back and shows.end() and plans.mapping == OWN and not shows.on()


def test_a_show_that_was_on_before_the_studio_began_ends_as_well(shows):
    shows.start("house")
    again = ReadyShows(Plans())
    again.plans.mapping, again.plans.setlists, again.plans.on = shows.plans.mapping, shows.plans.setlists, True
    assert again.on() == "house" and not again.can_go_back and again.end()
    assert again.plans.mapping == Mapping() and not again.plans.on and not again.kept


def test_an_empty_studio_has_nothing_to_save(shows):
    shows.start("house")
    assert not shows.kept and not shows.plans.saved
    assert shows.back() and shows.plans.mapping == Mapping() and not shows.plans.on


def test_a_mistake_changes_nothing(shows):
    shows.plans.change(OWN)
    for key, given in ("wedding", {"names": "x" * 99}), ("nothing", None):
        with pytest.raises(Mistake):
            shows.start(key, given)
    assert shows.plans.mapping == OWN and not shows.plans.setlists and not shows.plans.saved


def test_setlists_come_and_go_with_their_shows(shows):
    plans = shows.plans
    plans.setlists = {"Mine": Setlist()}
    for key in CATALOG:
        shows.start(key)
        assert all(layer.content.key in plans.setlists for layer in plans.mapping.layers if layer.content.kind == "setlist")
    assert "Mine" in plans.setlists and len(plans.setlists) < 5, "those of shows that nobody can go back to are gone"
    # A list that somebody has changed stays as it is, and the show brings its own one again.
    shows.start("techno")
    name = next(name for name in plans.setlists if name.startswith("Techno"))
    mine = replace(plans.setlists[name], end="stop") if plans.setlists[name].end != "stop" else replace(plans.setlists[name], end="loop")
    plans.setlists = {**plans.setlists, name: mine}
    shows.start("house")
    shows.start("techno")
    assert plans.setlists[name] == mine and f"{name} 2" in plans.setlists
    assert {layer.content.key for layer in plans.mapping.layers if layer.content.kind == "setlist"} == {f"{name} 2"} and shows.on() == "techno"


def test_words_are_remembered():
    studio = Studio()
    studio.shows.start("wedding", {"names": "Emma & Noah"})
    studio.shows.start("house")
    studio.shows.start("wedding")
    assert "Emma & Noah" in {zone.text for zone in studio.plans.mapping.zones}, "a mixer sends no words, so those of the last time count"
    studio.save()
    assert config.load()["show_words"] == {"wedding": {"names": "Emma & Noah"}}
    again = Studio()
    assert again.shows.words("wedding") == {"names": "Emma & Noah", "date": ""} and again.shows.on() == "wedding"
    again.shows.start("wedding", {})
    assert again.shows.words("wedding")["names"] == ""
    # Somebody has changed the file by hand.
    config.update(show_words={"wedding": {"names": "x" * 99, "date": 7}, "gone": {}, "rock": "loud"})
    assert Studio().shows.words("wedding") == {"names": "", "date": ""}


def test_a_mixer_starts_a_show_by_number_and_by_name():
    studio = Studio()
    controls = studio.parameters
    controls.set("/ready/show", 4)
    assert studio.shows.on() == "wedding" == controls.get("/ready/show").get()
    controls.set("/ready/show", "techno")
    assert studio.shows.on() == "techno"
    controls.set("/ready/show", 0)
    assert studio.shows.on() == "techno", "no show is no wish"
    controls.set("/ready/undo", 1)
    assert controls.get("/ready/show").get() == "none" and not studio.plans.on


def test_a_show_begins_at_its_beginning(shows):
    """Whatever the time and the beat are when somebody starts it."""
    shows.moment = lambda: (1234.5, 77.3)
    shows.start("wedding")
    assert min(len(lit(shows.plans.mapping, moment)) for moment in (1234.5, 1240)) > 5
    names, rings = (next(layer for layer in shows.plans.mapping.layers if layer.name == name) for name in ("Names", "Rings"))

    def there(layer, time):
        return wave(layer.move.shape, time / layer.move.length + layer.move.lead)
    assert there(names, 1234.5) == there(names, 1260) == 1 and there(rings, 1234.5) == there(rings, 1260) == 0


def test_a_wish_that_no_layer_can_fulfill_is_no_note_for_the_audience(stage):
    """A phone and a control surface tell it. The projection only has the show."""
    studio, shown = stage.studio, []
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None)
    stage.show.messages._note = lambda text, *_: shown.append(text)
    studio.shows.start("birthday")
    assert stage.run(20, until=lambda: any(stream.moving and stream.player.picture for stream in stage.show.stage.streams.values()))
    notes, studio.show_wish = studio.notes, stage.show.lights.picture.id
    stage.run(0.2)
    assert studio.notes == notes + 1 and "visuals of its own" in studio.toast[0] and not shown
    assert studio.board.line() == studio.toast[0]


# -- with the few visuals of the app itself, as on a device without the collection ----------------------------------
def test_every_show_runs_without_the_collection(stage):
    studio = stage.studio
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None)
    for key, show in CATALOG.items():
        studio.shows.start(key, typed(show, "short"))
        assert stage.run(20, until=lambda: any(stream.moving and stream.player.picture for stream in stage.show.stage.streams.values())), key
        for _ in range(3):
            stage.run(0.2)
            streams = [stream for stream in stage.show.stage.streams.values() if stream.moving]
        assert len(streams) <= 2 and not [about for about in studio.stage_report["layers"].values() if about.get("problem")], key
        stage.show.frame(1 / 60, 1e6)
        seen = stage.gfx.ren.screenshot()
        stage.gfx.ren.present()
        assert seen.max() > 150 and seen.std() > 12, f"{key} is dark"
