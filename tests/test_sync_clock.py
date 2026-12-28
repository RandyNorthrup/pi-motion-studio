"""The clock: smooth in every case, and with the right source."""

import math
import random

import pytest

from motion_studio.lightshow.sync.clock import KINDS, Clock, Track

FRAME = 1 / 60


class Music:
    """Something that knows its beat exactly."""

    def __init__(self, tempo, begin=0.0):
        self.tempo, self.begin = tempo, begin

    def beat(self, now):
        return (now - self.begin) * self.tempo / 60


def play(clock, begin, seconds, each=None, *, jitter=0.0, seed=1):
    """Let the clock run and return (time, beat) of all frames. It never goes back or jumps."""
    chance, now, seen = random.Random(seed), begin, []
    while now < begin + seconds:
        if each:
            each(now)
        before = clock.beat
        clock.tick(now)
        step = clock.beat - before
        seen.append((now, clock.beat))
        assert 0 <= step < 0.5
        now += FRAME * (1 + jitter * chance.uniform(-1, 1))
    return seen


def apart(beat, other):
    """How far two places within a beat are apart."""
    return abs((beat - other + 0.5) % 1 - 0.5)


def beats_of(clock, name, music, **more):
    """A source that reports each beat like a DJ player does."""
    state = {"next": None}

    def each(now):
        if state["next"] is None:
            state["next"] = math.ceil(music.beat(now))
        while music.beat(now) >= state["next"]:
            clock.report(name, state["next"] % 4, music.tempo, now=music.begin + state["next"] * 60 / music.tempo, bar=True, **more)
            state["next"] += 1
    return each


def test_the_clock_runs_without_any_source_and_admits_that_nobody_knows_the_tempo():
    clock = Clock(now=0.0)
    play(clock, 0.0, 5.0)
    assert clock.beat == pytest.approx(10, abs=0.1)
    assert clock.tempo is None
    assert clock.source == "" and clock.sources == [] and clock.track is None


@pytest.mark.parametrize("tempo", [70, 93.5, 128, 174])
def test_it_finds_the_beat_and_the_bar(tempo):
    clock, music = Clock(now=0.0), Music(tempo, 0.123)
    play(clock, 0.0, 6.0, beats_of(clock, "prodj", music), jitter=0.4)
    for now, beat in play(clock, 6.0, 10.0, beats_of(clock, "prodj", music), jitter=0.4):
        assert apart(beat, music.beat(now)) < 0.02 * tempo / 60 + 0.02
    assert clock.tempo == pytest.approx(tempo)
    assert (clock.bar_position - music.beat(clock._now) + 2) % 4 - 2 == pytest.approx(0, abs=0.06)
    assert clock.source == "prodj"


def test_the_bar_counts_up_and_its_position_stays_inside():
    clock, music = Clock(now=0.0), Music(120)
    each, bars = beats_of(clock, "os2l", music), []

    def look(now):
        each(now)
        if now > 4.1:
            bars.append(clock.bar)
            assert 0 <= clock.bar_position < 4
    play(clock, 0.0, 20.0, look)
    assert bars == sorted(bars)
    assert bars[-1] - bars[0] == 7      # from 4 to 20 seconds


def test_another_tempo_is_reached_without_a_jump():
    clock = Clock(now=0.0)
    play(clock, 0.0, 5.0, beats_of(clock, "midi", Music(100)))
    music = Music(140, 5.21)
    play(clock, 5.0, 3.0, beats_of(clock, "midi", music))
    for now, beat in play(clock, 8.0, 5.0, beats_of(clock, "midi", music)):
        assert apart(beat, music.beat(now)) < 0.06


def test_the_best_source_wins_and_the_next_one_takes_its_place():
    clock, gear, sound = Clock(now=0.0), Music(126), Music(126, 0.02)
    hear = beats_of(clock, "audio", sound, quality=0.9)
    play(clock, 0.0, 5.0, hear)
    assert clock.source == "audio"
    deck = beats_of(clock, "prodj", gear)
    play(clock, 5.0, 1.0, lambda now: (hear(now), deck(now)))
    assert clock.source == "audio"      # not at once
    play(clock, 6.0, 3.0, lambda now: (hear(now), deck(now)))
    assert clock.source == "prodj"
    assert [source["name"] for source in clock.sources] == ["prodj", "audio"]
    play(clock, 9.0, 5.0, hear)         # the cable is out
    assert clock.source == "audio"
    assert clock.tempo == pytest.approx(126)


def test_without_all_sources_the_music_goes_on_and_is_forgotten_later():
    clock, music = Clock(now=0.0), Music(90)
    play(clock, 0.0, 6.0, beats_of(clock, "link", music))
    for now, beat in play(clock, 6.0, 10.0):
        assert apart(beat, music.beat(now)) < 0.03
    assert clock.source == "" and clock.tempo == pytest.approx(90)
    play(clock, 16.0, 40.0)
    assert clock.tempo is None


def test_two_equal_sources_do_not_take_turns():
    clock, first, second = Clock(now=0.0), Music(120), Music(120, 0.2)
    one, other, used = beats_of(clock, "prodj", first), beats_of(clock, "stagelinq", second), set()

    def each(now):
        one(now)
        other(now)
        if now > 1:
            used.add(clock.source)
    play(clock, 0.0, 20.0, each)
    assert len(used) == 1


def test_a_chosen_source_stays_and_the_best_one_helps_out_when_it_is_missing():
    clock, music = Clock(now=0.0, pin="midi"), Music(120)
    decks, cable = beats_of(clock, "prodj", music), beats_of(clock, "midi", Music(118))
    play(clock, 0.0, 4.0, lambda now: (decks(now), cable(now)))
    assert clock.source == "midi"
    play(clock, 4.0, 4.0, decks)
    assert clock.source == "prodj"
    play(clock, 8.0, 1.0, lambda now: (decks(now), cable(now)))
    assert clock.source == "midi"


def test_a_session_from_the_next_room_does_not_count():
    clock = Clock(now=0.0)
    room, sound = beats_of(clock, "link", Music(97)), beats_of(clock, "audio", Music(128), quality=0.9)
    play(clock, 0.0, 6.0, lambda now: (room(now), sound(now)))
    assert clock.source == "link"
    play(clock, 6.0, 8.0, lambda now: (room(now), sound(now)))
    assert clock.source == "audio"
    assert not next(source for source in clock.sources if source["name"] == "link")["fits"]


def test_half_the_tempo_of_the_sound_is_fine():
    clock = Clock(now=0.0)
    gear, sound = beats_of(clock, "prodj", Music(87)), beats_of(clock, "audio", Music(174), quality=0.9)
    play(clock, 0.0, 20.0, lambda now: (gear(now), sound(now)))
    assert clock.source == "prodj"


def test_unsure_hearing_is_no_source():
    clock = Clock(now=0.0)
    play(clock, 0.0, 5.0, beats_of(clock, "audio", Music(128), quality=0.1))
    assert clock.source == "" and clock.tempo is None


def test_a_stopped_player_gives_way():
    clock = Clock(now=0.0)
    gear, sound = beats_of(clock, "midi", Music(120), playing=False), beats_of(clock, "audio", Music(120), quality=0.8)
    play(clock, 0.0, 5.0, lambda now: (gear(now), sound(now)))
    assert clock.source == "audio"


@pytest.mark.parametrize("beat, tempo", [(math.nan, 120), (1, math.inf), (1, 0), (1, -120), (1, 1e9), (1e300, 120), (-math.inf, 120)])
def test_garbage_is_not_heard(beat, tempo):
    clock = Clock(now=0.0)
    clock.report("prodj", beat, tempo, now=0.0)
    clock.report("nobody", 1, 120, now=0.0)
    play(clock, 0.0, 1.0)
    assert clock.sources == []


def test_wild_reports_never_make_it_jump_back():
    clock, chance = Clock(now=0.0), random.Random(5)
    names = list(KINDS)

    def each(now):
        clock.report(chance.choice(names), chance.uniform(-1e6, 1e6), chance.uniform(1, 500), now=now + chance.uniform(-2, 2), bar=chance.random() < 0.5)
    seen = play(clock, 0.0, 30.0, each)
    assert all(before[1] <= after[1] for before, after in zip(seen, seen[1:], strict=False))


def test_time_that_goes_back_or_stands_still_does_no_harm():
    clock = Clock(now=10.0)
    clock.tick(10.0)
    clock.tick(5.0)
    assert clock.beat == 0
    clock.tick(11.0)
    assert clock.beat == pytest.approx(2)


def test_tapping_gives_tempo_and_bar():
    clock, chance = Clock(now=0.0), random.Random(2)
    apart_by = 60 / 104
    play(clock, 0.0, 1.0)
    for number in range(9):
        now = 1.0 + number * apart_by
        clock.tap(now + chance.uniform(-0.015, 0.015))
        play(clock, now, apart_by - FRAME)
    assert clock.source == clock.pin == "tap"
    assert clock.tempo == pytest.approx(104, abs=1)
    seen = play(clock, clock._now + FRAME, 60)   # it goes on without anybody
    assert clock.source == "tap"
    assert apart(seen[0][1], (seen[0][0] - 1.0) / apart_by) < 0.06
    assert abs((clock.bar_position - (clock._now - 1.0) * clock.tempo / 60 + 2) % 4 - 2) < 0.25


def test_a_slow_way_to_the_studio_is_no_other_tempo():
    """A message from a phone needs 5 to 180 ms, more so while the Raspberry Pi is busy. The clock of the phone has another time of day."""
    clock, chance, beat = Clock(now=0.0), random.Random(3), 60 / 128
    for number in range(8):
        tapped = 1.0 + number * beat
        clock.tap(tapped + chance.uniform(0.005, 0.18), at=tapped + 9e8, by="phone")
        if number:
            clock.tick(tapped + 0.2)
            assert clock.tempo == pytest.approx(128, abs=0.01)
    place = (clock.beat - (clock._now - 1.0) / beat + 0.5) % 1 - 0.5
    assert abs(place) * beat < 0.05, "the quickest message tells how far the clocks are apart"


def test_each_phone_taps_on_its_own_clock():
    clock = Clock(now=0.0)
    for now, at, by in ((1.0, 50.0, "one"), (1.5, 50.5, "one"), (2.0, 7000.0, "two"), (2.75, 7000.75, "two"), (3.5, 7001.5, "two")):
        clock.tap(now, at=at, by=by)
    clock.tick(3.6)
    assert clock.tempo == pytest.approx(80)
    for now in (4.0, 4.5, 5.0):
        clock.tap(now)
    clock.tick(5.1)
    assert clock.tempo == pytest.approx(120), "the T of a keyboard is on the clock of the studio"


def test_one_tap_and_double_taps_mean_nothing():
    clock = Clock(now=0.0)
    clock.tap(1.0)
    clock.tap(1.05)
    clock.tick(1.1)
    assert clock.pin == "" and clock.tempo is None


def test_tapping_another_tempo_begins_anew():
    clock = Clock(now=0.0)
    for number in range(6):
        clock.tap(1.0 + number * 0.5)
    for number in range(1, 5):
        clock.tap(3.5 + number * 0.75)
    clock.tick(6.6)
    assert clock.tempo == pytest.approx(80, abs=1)


def test_nudging_moves_the_show_and_has_an_end():
    clock, music = Clock(now=0.0), Music(120)
    each = beats_of(clock, "prodj", music)
    play(clock, 0.0, 4.0, each)
    clock.nudge(0.1)
    seen = play(clock, 4.0, 4.0, each)
    assert (seen[-1][1] - music.beat(seen[-1][0]) + 0.5) % 1 - 0.5 == pytest.approx(0.2, abs=0.02)
    for _ in range(100):
        clock.nudge(0.1)
    assert clock.offset == 0.5


@pytest.mark.parametrize("name", ["prodj", "audio"])
def test_somebody_can_say_where_the_bar_begins(name):
    clock, music = Clock(now=0.0), Music(120)

    def each(now):
        clock.report(name, music.beat(now), 120, now=now, bar=name == "prodj")
    play(clock, 0.0, 5.0, each)     # beat 10 of the music
    clock.downbeat()
    play(clock, 5.0, 8.0, each)     # beat 26, four bars later
    assert min(clock.bar_position, 4 - clock.bar_position) < 0.1
    assert clock.place == pytest.approx(clock.bar * 4 + clock.bar_position), "0, 4, 8 and so on begin a bar"


def test_titles_come_from_the_source_in_use():
    clock = Clock(now=0.0)
    clock.titled("stagelinq", Track("Song", "Band"))
    assert clock.track == ("Song", "Band")
    clock.titled("stagelinq", None)
    assert clock.track is None
    clock.titled("stagelinq", Track("Song", "Band"))
    clock.gone("stagelinq")
    assert clock.track is None
