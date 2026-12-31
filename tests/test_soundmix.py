"""The sound mixer: what goes in, what comes out, and that nobody hears where the clocks of two devices differ."""

import itertools
import os
import sys
import threading
import time

import numpy as np
import pytest

from motion_studio.lightshow import sources
from motion_studio.lightshow.soundmix import CHANNELS, OUTPUTS, PIECE, RATE, Mixer


@pytest.fixture()
def mixer():
    mixer = Mixer(alone=True)
    for strip in mixer.strips:
        strip.gain = strip.level = 1.0
        strip.middle_at, strip.picture, strip.speaker = 1000, 2, 1
    for way in mixer.ways:
        way.level = 1.0
    mixer.settle()
    step = mixer.step
    mixer.step = lambda *pieces, **now: (mixer.settle(), step(*pieces, **now))      # what a test sets counts from the next step on
    yield mixer
    mixer.close()


def heard(mixer, place=0):
    """What has been measured at an input."""
    return mixer.meters()[0][place]


def played(mixer, place=0):
    return mixer.meters()[1][place]


def tone(hz, seconds, loud=0.5, right=None, start=0):
    t = (np.arange(round(seconds * RATE)) + start) / RATE
    left = np.sin(2 * np.pi * hz * t) * loud
    return np.stack([left, left if right is None else np.sin(2 * np.pi * right * t) * loud], 1)


def packed(sound):
    return (sound * 32767).round().astype("<i2").tobytes()


def read(raw):
    return np.frombuffer(raw, "<i2").reshape(-1, 2) / 32767


def through(mixer, *sounds, output=0, stock=0):
    """What an output plays while each sound goes into a place of its own."""
    for place, _ in enumerate(sounds):
        mixer.open(place, stock=stock)
    mixer.play_to(output)
    out = []
    for piece in range(min(map(len, sounds)) // PIECE):
        for place, sound in enumerate(sounds):
            mixer.feed(place, packed(sound[piece * PIECE:(piece + 1) * PIECE]))
        mixer.step(now=1.0 + piece * PIECE / RATE)
        out.append(mixer.take(output))
    return read(b"".join(out))


def loud(sound, hz=None):
    """How loud it is in its middle, or how loud one tone in it is."""
    middle = sound[len(sound) // 3:-len(sound) // 6]
    if hz is None:
        return np.sqrt((middle ** 2).mean(0) * 2)
    t = np.arange(len(middle)) / RATE
    return np.abs((middle * np.exp(-2j * np.pi * hz * t)[:, None]).mean(0)) * 2


def test_what_goes_in_comes_out_the_same(mixer):
    sound = tone(441, 1.0, 0.5, right=882) * np.linspace(0.5, 1, RATE)[:, None]
    out = through(mixer, sound)
    begin = next(at for at in range(len(out)) if abs(out[at]).max() > 0.01)
    assert begin < 0.04 * RATE, "it is not late"
    lag = min(range(100, 3000), key=lambda by: np.abs(out[20000:21000] - sound[20000 - by:21000 - by]).sum())
    assert np.abs(out[20000:21000] - sound[20000 - lag:21000 - lag]).max() < 0.002, "without a change"
    assert lag < 0.03 * RATE


def test_several_are_heard_at_once_and_each_has_its_own_fader(mixer):
    mixer.strips[1].level, mixer.strips[2].speaker = 0.5, 0
    out = through(mixer, tone(300, 0.6, 0.3), tone(1000, 0.6, 0.3), tone(3000, 0.6, 0.3))
    assert loud(out, 300) == pytest.approx([0.3, 0.3], abs=0.01) and loud(out, 1000) == pytest.approx([0.15, 0.15], abs=0.01) and loud(out, 3000).max() < 0.002
    mixer.strips[2].speaker = mixer.strips[2].solo = 1
    out = through(mixer, tone(300, 0.6, 0.3), tone(1000, 0.6, 0.3), tone(3000, 0.6, 0.3))
    assert loud(out, 3000) == pytest.approx([0.3, 0.3], abs=0.01) and loud(out, 300).max() < 0.002, "only this one"


@pytest.mark.parametrize("side, left, right", [(0, 300, 1000), (2, 300, 300), (3, 1000, 1000), (4, 1000, 300)])
def test_which_side_goes_where(mixer, side, left, right):
    mixer.strips[0].side = side
    out = through(mixer, tone(300, 0.5, 0.4, right=1000))
    assert loud(out, left)[0] == pytest.approx(0.4, abs=0.01) and loud(out, right)[1] == pytest.approx(0.4, abs=0.01)


def test_mixed_sides_and_the_balance(mixer):
    mixer.strips[0].side = 1
    out = through(mixer, tone(300, 0.5, 0.4, right=1000))
    assert loud(out, 300) == pytest.approx([0.2, 0.2], abs=0.01) and loud(out, 1000) == pytest.approx([0.2, 0.2], abs=0.01)
    mixer.strips[0].side, mixer.strips[0].pan = 0, 0.5
    assert loud(through(mixer, tone(300, 0.5, 0.4)), 300) == pytest.approx([0.2, 0.4], abs=0.01)


@pytest.mark.parametrize("setting, value, changed, much, same", [
    ("low_cut", 200, 50, 0.07, 2000), ("bass", 12, 40, 3.98, 4000), ("bass", -12, 40, 0.25, 4000), ("treble", 12, 15000, 3.98, 300), ("middle", -12, 1000, 0.25, 60), ("gain", 2.0, 500, 2.0, None),
])
def test_the_tone_controls(mixer, setting, value, changed, much, same):
    setattr(mixer.strips[0], setting, value)
    out = through(mixer, tone(changed, 0.6, 0.1))
    assert loud(out, changed)[0] == pytest.approx(0.1 * much, rel=0.12)
    if same:
        assert loud(through(mixer, tone(same, 0.6, 0.1)), same)[0] == pytest.approx(0.1, rel=0.08), "the rest stays"


def test_nothing_gets_too_loud_and_it_stays_clean(mixer):
    out = through(mixer, *[tone(hz, 1.0, 0.8) for hz in (200, 330, 510)])
    assert np.abs(out).max() <= 0.892 and mixer.meters()[2][2] < 0.6, "the limiter works"
    held = loud(out, 200)[0]
    assert held == pytest.approx(loud(out, 330)[0], rel=0.1) and loud(out, 200 + 330)[0] < held * 0.1, "it makes everything softer, and does not cut the tops off"
    assert heard(mixer).clips == 0
    through(mixer, tone(200, 0.3, 1.0))
    assert heard(mixer).clips > 0, "that one was too loud before it came here"


def test_a_voice_makes_the_others_softer(mixer):
    mixer.strips[1].voice = 1
    speech = np.concatenate([tone(700, 0.8, 0.0), tone(700, 0.8, 0.3), tone(700, 2.4, 0.0)])
    out = through(mixer, tone(300, 4.0, 0.4), speech)

    def at(second):
        return loud(out[int(second * RATE):int((second + 0.3) * RATE)], 300)[0]

    assert at(0.4) == pytest.approx(0.4, abs=0.02) and at(1.3) == pytest.approx(0.1, abs=0.02) and at(3.6) == pytest.approx(0.4, abs=0.02)


def test_a_gate_and_a_compressor(mixer):
    mixer.strips[0].gate = 0.05
    out = through(mixer, np.concatenate([tone(500, 1.0, 0.01), tone(500, 0.6, 0.4), tone(500, 2.0, 0.01)]))
    assert loud(out[:int(0.9 * RATE)])[0] < 0.002 and loud(out[int(1.2 * RATE):int(1.6 * RATE)])[0] == pytest.approx(0.4, abs=0.02) and loud(out[int(3.0 * RATE):])[0] < 0.002
    mixer.strips[0].gate, mixer.strips[0].even = 0, 1.0
    soft, strong = (loud(through(mixer, tone(500, 1.0, much)))[0] for much in (0.05, 0.6))
    assert strong / soft < 5, "12 times as loud before"
    assert heard(mixer).held < 0.7


def test_the_picture_gets_what_it_should_and_when(mixer):
    """What comes out of our own speakers is late, and what comes by another way is not."""
    mixer.strips[0].speaker, mixer.strips[1].speaker, mixer.strips[2].picture = 0, 1, 0
    for place in range(3):
        mixer.open(place)
    for piece in range(200):
        now = 10.0 + piece * PIECE / RATE
        for place in range(3):
            sound = np.zeros((PIECE, 2))
            sound[:, 0] = (piece == 150) * 0.2 * (place + 1)       # one piece later it is mixed, because two of them are in stock
            mixer.feed(place, packed(sound))
        mixer.step(now=now)
        if piece in (152, 180):
            newest, late = (read(mixer.picture(1024, now, ago, ago_ours))[:, 0] for ago, ago_ours in ((0, 0), (0, 27 * PIECE / RATE)))
            if piece == 152:
                assert newest.max() == pytest.approx(0.6, abs=0.01) and late.max() == pytest.approx(0.2, abs=0.01)
            else:
                assert newest.max() < 0.001 and late.max() == pytest.approx(0.4, abs=0.01)


def seen(mixer, *sounds):
    """What the show gets while each sound goes into a place of its own."""
    through(mixer, *sounds)
    return read(mixer.picture(8192, 1.0 + (min(map(len, sounds)) // PIECE - 1) * PIECE / RATE))


def test_the_show_follows_an_input_whatever_its_fader_does(mixer):
    """Somebody has chosen that one. How loud it is at the speakers, and which one plays alone there, is another matter."""
    here, other = mixer.strips[0], mixer.strips[1]
    here.picture, other.picture, other.solo, here.level, here.pan = 1, 0, 1, 0.0, 1.0
    for plays in 0, 1:
        here.speaker = plays
        assert loud(seen(mixer, tone(300, 0.6, 0.3), tone(1000, 0.6, 0.3)), 300) == pytest.approx([0.3, 0.3], abs=0.01)
    assert loud(seen(mixer, tone(300, 0.6, 0.3), tone(1000, 0.6, 0.3)), 1000).max() < 0.002


def test_the_show_follows_the_mix_as_loud_as_each_is_there(mixer):
    mixer.strips[0].level = 0.5
    sounds = tone(300, 0.6, 0.3), tone(1000, 0.6, 0.3)
    out = seen(mixer, *sounds)
    assert loud(out, 300) == pytest.approx([0.15, 0.15], abs=0.01) and loud(out, 1000) == pytest.approx([0.3, 0.3], abs=0.01)
    mixer.strips[0].solo = 1
    assert loud(seen(mixer, *sounds), 1000).max() < 0.002, "one that plays alone is all there is in the mix"


def test_what_is_not_played_silences_nobody(mixer):
    """Neither its Solo nor its voice counts while nobody can hear it."""
    mixer.strips[1].speaker, mixer.strips[1].solo, mixer.strips[1].voice = 0, 1, 1
    out = through(mixer, tone(300, 0.9, 0.3), tone(1000, 0.9, 0.3))
    assert loud(out, 300) == pytest.approx([0.3, 0.3], abs=0.01) and loud(out, 1000).max() < 0.002


def test_between_two_pieces_the_picture_moves_on_evenly(mixer):
    mixer.open(0)
    count = np.arange(200 * PIECE) % 20000
    for piece in range(200):
        mixer.feed(0, np.repeat(count[piece * PIECE:(piece + 1) * PIECE].astype("<i2"), 2).tobytes())
        mixer.step(now=5.0 + piece * PIECE / RATE)
    end = 5.0 + 199 * PIECE / RATE
    last = [read(mixer.picture(1024, end + part * 0.001, 0.05, 0.05))[-1, 0] * 32767 for part in range(5)]
    assert np.diff(last) == pytest.approx([44.1] * 4, abs=1.5)


@pytest.mark.parametrize("parts", [-300, -60, 60, 300])
def test_clocks_that_run_differently_are_never_heard(mixer, parts):
    """An input that is faster or slower by so many millionths, for a minute, in pieces of 10 ms that come a little early or late."""
    rng, sent, done, pieces = np.random.default_rng(1), 0.0, 0, []
    mixer.open(0, stock=660)
    mixer.play_to(0)
    mixer.strips[0].picture = 0
    wave = packed(tone(441, 1.0, 0.5))       # a whole number of times in a second, so it can go round
    for step in range(60 * RATE // PIECE):
        now = step * PIECE / RATE
        sent = now * RATE * (1 + parts / 1e6)
        while done + 441 <= sent - rng.uniform(0, 60):
            at = done % RATE * 4
            mixer.feed(0, (wave + wave)[at:at + 441 * 4])
            done += 441
        mixer.step(now=now)
        pieces.append(mixer.take(0))
    out = read(b"".join(pieces))[RATE * 3:, 0]
    assert heard(mixer).gaps == 0 and played(mixer).gaps == 0
    assert 200 < heard(mixer).stock < 1500, "it is as late at the end as in the beginning"
    assert np.abs(np.diff(out, 2)).max() < 0.5 * (2 * np.pi * 441 / RATE) ** 2 * 1.6, "no jump anywhere"
    ups = np.flatnonzero((out[:-1] < 0) & (out[1:] >= 0))
    assert np.diff(ups).min() > 98 and np.diff(ups).max() < 102, "and the same pitch: 100 frames for each wave"


def test_after_a_gap_it_keeps_more_in_stock_but_not_after_a_pause(mixer):
    mixer.open(0, stock=440)
    piece = packed(tone(441, PIECE / RATE, 0.3))

    def play(pieces, fed=True):
        for _ in range(pieces):
            if fed:
                mixer.feed(0, piece)
            mixer.step()
        return heard(mixer).stock

    assert play(200) == 440
    play(10, fed=False)
    assert play(300) == 660 and heard(mixer).gaps == 1
    play(400, fed=False)
    assert play(300) == 660 and heard(mixer).gaps == 2, "somebody has only pressed pause"
    mixer.feed(0, piece * 200)      # a second at once
    assert play(100) < 0.1 * RATE, "it does not stay behind"


def test_an_output_can_be_later_than_the_others(mixer):
    mixer.ways[1].late, mixer.ways[2].level, mixer.ways[3].mute = 4410, 0.5, 1
    mixer.open(0)
    for number in range(4):
        mixer.play_to(number)
    outs = [[] for _ in range(4)]
    for piece in range(200):
        sound = np.zeros((PIECE, 2))
        sound[:, :] = (piece == 100) * 0.5
        mixer.feed(0, packed(sound))
        mixer.step()
        for number, out in enumerate(outs):
            out.append(mixer.take(number))
    first, late, soft, mute = (np.abs(read(b"".join(out)))[:, 0] for out in outs)
    begin = [int(np.argmax(sound > 0.1)) for sound in (first, late, soft)]
    assert begin[1] - begin[0] == pytest.approx(4410, abs=PIECE) and begin[2] == pytest.approx(begin[0], abs=5)
    assert soft.max() == pytest.approx(first.max() / 2, abs=0.01) and mute.max() == 0


@pytest.mark.parametrize("late", [44100, 22050, 220])
def test_another_delay_makes_no_silence(mixer, late):
    """The last of the music comes once more, or some of it is left out. While somebody moves the slider, nobody wants to hear half a second of nothing."""
    mixer.open(0)
    mixer.play_to(0)
    sound, out = tone(2000, 0.1, 0.5), []
    for piece in range(700):
        mixer.ways[0].late = late if 210 <= piece < 500 else 0
        at = piece % 20 * PIECE
        mixer.feed(0, packed(sound[at:at + PIECE]))
        mixer.step()
        out.append(mixer.take(0))
        if piece in (199, 499, 699):
            assert played(mixer).stock == pytest.approx(440 + (late if piece == 499 else 0), abs=60), "it is as late as somebody wants"
    out = np.abs(read(b"".join(out))[50 * PIECE:, 0])
    assert out[:len(out) // 44 * 44].reshape(-1, 44).max(1).min() > 0.05 and played(mixer).gaps == 0, "there is something in each millisecond"
    assert np.abs(np.diff(out)).max() < 0.2, "and nothing cracks"


def test_the_whole_sound_has_one_fader(mixer):
    mixer.master = 0.25
    through(mixer, tone(300, 0.3, 0.4))
    assert loud(through(mixer, tone(300, 0.6, 0.4)), 300) == pytest.approx([0.1, 0.1], abs=0.01)


def test_a_sample_is_heard_at_one_output_or_everywhere_and_again_and_again(mixer):
    mixer.play_to(0)
    mixer.play_to(1)
    click = packed(np.full((100, 2), 0.5))

    def count(pieces=250):
        outs, seen = ([], []), 0.0
        for _ in range(pieces):
            mixer.step(now=1.0)
            seen = max(seen, read(mixer.picture(PIECE, 1.0)).max())
            for number, out in enumerate(outs):
                out.append(mixer.take(number))
        sounds = [read(b"".join(out))[:, 0] > 0.1 for out in outs]
        return [int((np.diff(sound.astype(int)) == 1).sum()) for sound in sounds], seen > 0.4

    mixer.sample(click, 1)
    assert count() == ([0, 1], False)
    mixer.sample(click)
    assert count() == ([1, 1], True)
    mixer.sample(click, every=RATE // 5)
    assert count() in (([6, 6], True), ([7, 7], True))
    mixer.sample(b"")
    count(20)
    assert count() == ([0, 0], False)


def test_half_a_frame_does_no_harm(mixer):
    sound, out = packed(tone(441, 0.5, 0.5)), []
    mixer.open(0)
    mixer.play_to(0)
    for at in range(0, len(sound), PIECE * 4):
        for part in (sound[at:at + 1], sound[at + 1:at + 7], sound[at + 7:at + PIECE * 4]):
            mixer.feed(0, part)
        mixer.step()
        out.append(mixer.take(0))
    assert loud(read(b"".join(out)), 441) == pytest.approx([0.5, 0.5], abs=0.01)


def test_moving_a_fader_does_not_click(mixer):
    mixer.open(0)
    mixer.play_to(0)
    sound, out = tone(100, 2.0, 0.5), []
    for piece in range(len(sound) // PIECE):
        mixer.strips[0].level = 1.0 if piece // 40 % 2 else 0.0
        mixer.feed(0, packed(sound[piece * PIECE:(piece + 1) * PIECE]))
        mixer.step()
        out.append(mixer.take(0))
    assert np.abs(np.diff(read(b"".join(out))[:, 0])).max() < 0.03, "a jump of half of the volume would be 0.5"


def test_every_place_can_be_used_at_once_and_needs_little_time(mixer):
    for strip in mixer.strips:
        strip.low_cut, strip.bass, strip.middle, strip.treble, strip.even, strip.gate = 80, 3, -3, 3, 0.5, 0.01
    sound = tone(300, 1.0, 0.05)
    for number in range(1, OUTPUTS):
        mixer.play_to(number)
    begin = time.perf_counter()
    out = through(mixer, *[sound] * CHANNELS)
    assert loud(out)[0] > 0.3 and time.perf_counter() - begin < 1.0


def test_a_place_that_there_is_not_is_refused(mixer):
    """It would be somewhere in the memory of the mixer."""
    for wrong in (lambda: mixer.open(CHANNELS), lambda: mixer.feed(-1, b"1234"), lambda: mixer.close_input(CHANNELS), lambda: mixer.play_to(OUTPUTS), lambda: mixer.leave(-1), lambda: mixer.take(OUTPUTS)):
        with pytest.raises(IndexError):
            wrong()


def test_after_the_end_nobody_reaches_what_is_not_there_any_more(mixer):
    """Pages, control surfaces and the network go on asking for a moment while the studio ends."""
    through(mixer, tone(300, 0.2))
    mixer.close()
    mixer.close()
    mixer.sample(packed(tone(300, 0.1)))
    for ask in (mixer.settle, mixer.step, lambda: mixer.open(0), lambda: mixer.feed(0, b"1234"), lambda: mixer.close_input(0), lambda: mixer.play_to(0), lambda: mixer.leave(0)):
        ask()
    assert not any(mixer.picture(100, 1.0)) and not any(mixer.take(0)) and mixer.meters()[2] == (0, 0, 0, 0) and heard(mixer).heard == 0


def test_the_structures_are_as_large_as_in_c(mixer):
    """If one of them had another size here, every place after the first would get wrong numbers."""
    for number, strip in enumerate(mixer.strips):
        strip.level, strip.voice = 0.0, 0
        mixer.open(number)
    for number, way in enumerate(mixer.ways):
        way.level, way.mute = 1 - number * 0.1, 0
        mixer.play_to(number)
    mixer.strips[CHANNELS - 1].level = 1.0
    sound = packed(np.full((PIECE, 2), 0.5))
    for _ in range(60):
        mixer.feed(CHANNELS - 1, sound)
        mixer.step()
        for number in range(OUTPUTS):
            mixer.take(number)
    channels, outputs, total = mixer.meters()
    assert [meter.heard for meter in channels] == [0] * (CHANNELS - 1) + [60 * PIECE] and [meter.heard for meter in outputs] == [60 * PIECE] * OUTPUTS
    assert [meter.peak[0] for meter in outputs] == pytest.approx([(1 - number * 0.1) * 0.5 for number in range(OUTPUTS)], abs=0.01) and total == pytest.approx((0.5, 0.5, 1, 1), abs=0.01)


class Player:
    """Takes sound like aplay does: it needs a moment to begin, then it fills a stock of its own, and at times it is late because the computer has something else to do."""

    ROOM = round(0.14 * RATE)

    def __init__(self, file, step):
        """``step``: how many frames it takes at once, as soon as there is room for all of them."""
        self.file, self.step, self.sound, self._begun, self._end = file, step, bytearray(), None, threading.Event()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def _work(self):
        looks = itertools.count()
        self._end.wait(0.6)
        while not self._end.wait(0.08 if next(looks) % 60 == 59 else 0.003):
            now = time.monotonic()
            gone = (now - self._begun) * RATE if self._begun else 0
            while len(self.sound) // 4 // self.step * self.step - gone <= self.ROOM - self.step:       # also if it has only got a part of a step so far
                try:
                    piece = os.read(self.file, self.step * 4 - len(self.sound) % (self.step * 4))
                except BlockingIOError:
                    break
                self.sound += piece
            if self._begun is None and len(self.sound) / 4 > self.ROOM - self.step:
                self._begun = now

    def close(self):
        self._end.set()
        self._thread.join()


@pytest.mark.skipif(sys.platform == "win32", reason="there it works by itself only on Linux")
@pytest.mark.parametrize("step", [round(sources.STEP * RATE), round(sources.LONG_STEP * RATE)])
def test_it_works_by_itself_with_programs_at_both_ends(step):
    mixer = Mixer()
    mixer.strips[0].gain = mixer.strips[0].level = mixer.ways[0].level = 1.0
    mixer.strips[0].speaker = mixer.strips[0].picture = 1
    mixer.settle()
    (come, give), (take, go) = os.pipe(), os.pipe()
    for file in (come, take, go):
        os.set_blocking(file, False)
    fcntl = pytest.importorskip("fcntl")
    fcntl.fcntl(go, fcntl.F_SETPIPE_SZ, 4096)
    mixer.open(0, come, RATE // 4)      # so much that a busy computer may be late here as well
    mixer.play_to(0, go, 660)
    assert mixer.works
    player, sound, seen, begin, sent = Player(take, step), packed(tone(441, 4.0, 0.5)), 0.0, time.monotonic(), 0
    while (now := time.monotonic() - begin) < 3.0:
        while sent < now * RATE:        # as fast as it can be heard
            os.write(give, sound[sent * 4:(sent + 441) * 4])
            sent += 441
        seen = max(seen, read(mixer.picture(1024, time.monotonic())).max())
        time.sleep(0.004)
    player.close()
    out = read(player.sound[:len(player.sound) // 4 * 4])[:, 0]
    out = out[np.argmax(np.abs(out) > 0.4):]
    assert len(out) > 1.5 * RATE and seen == pytest.approx(0.5, abs=0.02)
    tops = np.abs(out[:len(out) // 100 * 100]).reshape(-1, 100).max(1)
    assert tops[3:].min() > 0.4, f"no silence anywhere, although the player was late: {tops.round(1)}"
    assert not heard(mixer).over
    os.close(give)
    os.close(take)
    until = time.monotonic() + 10
    while not (heard(mixer).over and played(mixer).over) and time.monotonic() < until:
        time.sleep(0.01)
    assert heard(mixer).over and played(mixer).over, "both programs have ended"
    mixer.close()
    for file in (come, go):
        os.close(file)
