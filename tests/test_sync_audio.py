"""Finding the beat by ear, in made-up music with a known one."""

import numpy as np
import pytest

from motion_studio.lightshow.sync.audio import BeatTracker
from motion_studio.lightshow.sync.clock import Clock
from rhythms import RATE, frames, music
from scripts import check_sync


def listen(sound, *, clock=None, tracker=None, rate=60, begin=0.0):
    """Let a clock hear something, as in the show."""
    clock = clock or Clock(now=begin)
    tracker, due = tracker or BeatTracker(clock), begin
    for now, piece in frames(sound, rate=rate, begin=begin):
        tracker.hear(piece, now)
        if now >= due:
            due = now + 0.25
            tracker.work(now)
        clock.tick(now)
    return clock, tracker, now


def off(clock, now, tempo, start):
    """Seconds between the beat of the clock and the real one."""
    beat = (now - start) * clock.tempo / 60
    return abs((clock.beat - beat + 0.5) % 1 - 0.5) * 60 / clock.tempo


@pytest.mark.parametrize("pattern, tempo, swing", [
    ("house", 120, 0.5), ("house", 128, 0.5), ("house", 126, 0.62), ("rock", 100, 0.5), ("rock", 140, 0.5), ("hiphop", 92, 0.62), ("techno", 150, 0.5),
    ("breaks", 110, 0.5),
])
def test_tempo_and_beat_of_usual_music(pattern, tempo, swing):
    sound, start = music(tempo, pattern, swing=swing, seconds=14)
    clock, _, now = listen(sound)
    assert clock.source == "audio"
    assert clock.tempo == pytest.approx(tempo, rel=0.01)
    assert off(clock, now, tempo, start) < 0.03


@pytest.mark.parametrize("pattern, tempo", [("hiphop", 70), ("house", 180), ("breaks", 174)])
def test_very_slow_and_very_fast_music_may_be_heard_as_double_or_half(pattern, tempo):
    sound, start = music(tempo, pattern, seconds=14)
    clock, _, now = listen(sound)
    assert min(abs(clock.tempo / tempo / ratio - 1) for ratio in (0.5, 1, 2)) < 0.01
    if clock.tempo > tempo * 0.9:
        assert off(clock, now, tempo, start) < 0.03


def test_room_noise_and_a_slow_display_do_not_matter():
    sound, start = music(124, noise=0.08, seconds=14)
    clock, _, now = listen(sound, rate=30)
    assert clock.tempo == pytest.approx(124, rel=0.01)
    assert off(clock, now, 124, start) < 0.035


def test_somebody_can_correct_half_or_double():
    sound, _ = music(174, "breaks", seconds=24)
    clock = Clock(now=0.0)
    tracker = BeatTracker(clock)
    for wanted in (174, 87):
        tracker.lean(wanted)
        clock, _, _ = listen(sound, clock=clock, tracker=tracker, begin=clock._now + 0.01)
        assert clock.tempo == pytest.approx(wanted, rel=0.01)


@pytest.mark.parametrize("kind", ["silence", "noise", "tone", "loudest"])
def test_what_has_no_beat_is_no_source(kind):
    count = RATE * 10
    mono = {
        "silence": np.zeros(count), "noise": np.random.default_rng(1).normal(0, 3000, count), "tone": np.sin(np.arange(count) * 0.06) * 9000,
        "loudest": np.full(count, 32767.0),
    }[kind]
    clock, _, _ = listen(np.stack([mono, mono], 1).clip(-32768, 32767).astype("<i2"))
    assert clock.source == "" and clock.tempo is None


def test_it_stops_when_the_music_stops():
    sound, _ = music(128, seconds=10)
    clock, tracker, now = listen(sound)
    assert clock.source == "audio"
    clock, _, _ = listen(np.zeros((RATE * 14, 2), "<i2"), clock=clock, tracker=tracker, begin=now)
    assert clock.source == ""


def test_odd_pieces_and_times_do_no_harm():
    clock = Clock(now=0.0)
    tracker = BeatTracker(clock)
    for now, piece in ((0.0, b""), (0.1, b"\1"), (0.2, bytes(4096)), (0.1, bytes(4096)), (50.0, bytes(4096)), (50.0, bytes(1000))):
        tracker.hear(piece, now)
        tracker.work(now)
    tracker.forget()
    tracker.work(60.0)
    assert clock.sources == [] or clock.sources[0]["quality"] < 0.25


def test_the_check_for_the_raspberry_pi_hears_its_own_drums(capsys):
    check_sync.cost()
    assert "126.0 BPM heard" in capsys.readouterr().out
