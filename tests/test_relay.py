"""The program between a phone and a speaker."""

import os
import random
import subprocess
import sys
import threading
import time

import pytest

from motion_studio.lightshow import relay
from motion_studio.lightshow.relay import CLICK, FRAME, PIECE, SILENCE, STOCK, Clicks, Relay, stretched


def numbered(begin, count):
    """Sounds that can be told apart."""
    return b"".join((number % 20000 + 1).to_bytes(2, "little") * 2 for number in range(begin, begin + count))


def pieces(sound):
    return [sound[at:at + PIECE] for at in range(0, len(sound), PIECE)]


def test_it_begins_when_there_is_enough_in_stock_and_nothing_is_lost():
    here, sent = Relay(), numbered(0, STOCK // FRAME)
    here.take(sent[:-FRAME])
    assert here.give() == SILENCE
    here.take(sent[-FRAME:])
    assert here.give() == sent[:PIECE] and here.give() == sent[PIECE:2 * PIECE]


@pytest.mark.parametrize("parts", [-300, 0, 300])
def test_the_music_stays_equally_late_however_fast_the_clocks_run(parts):
    """``parts`` of a million by which the phone is faster. Ten minutes in which packets are late, too."""
    here, chance, due, stock, gaps = Relay(), random.Random(3), 0.0, [], 0
    for step in range(60000):
        due += PIECE / FRAME * (1 + parts / 1e6)
        if step % 3 == 0 and chance.random() < 0.97:
            here.take(bytes(int(due) * FRAME))
            due -= int(due)
        flowing = here.flowing
        assert len(here.give()) == PIECE
        gaps += flowing and not here.flowing
        stock.append(len(here.waiting) / PIECE / 100)
    late = [sum(stock[at:at + 1000]) / 1000 for at in range(3000, 60000, 1000)]
    assert not gaps and max(late) - min(late) < 0.03 and abs(sum(late) / len(late) - 0.12) < 0.025


def test_a_pause_is_silent_and_everything_is_as_late_as_before():
    here = Relay()
    here.take(numbered(0, STOCK // FRAME + 50))
    heard = [here.give() for _ in range(20)]
    assert heard[-1] == SILENCE and not here.flowing
    assert b"".join(heard).rstrip(b"\0") == numbered(0, STOCK // FRAME + 50).rstrip(b"\0"), "also the end of a song comes out"
    here.take(numbered(0, 100))
    assert here.give() == SILENCE
    here.take(numbered(100, STOCK // FRAME))
    assert here.give() == numbered(0, PIECE // FRAME)


def test_after_a_disturbance_it_does_not_stay_behind():
    here = Relay()
    here.take(bytes(STOCK))
    here.give()
    here.take(numbered(0, relay.RATE + 1) + b"\1\2\3")
    assert STOCK <= len(here.waiting) < STOCK + FRAME and bytes(here.waiting[:-3]).endswith(numbered(relay.RATE, 1)), "the newest is still there"
    assert here.give() == numbered(relay.RATE + 1 - STOCK // FRAME, PIECE // FRAME)


@pytest.mark.parametrize("frames", [440, 442])
def test_longer_and_shorter_sounds_the_same(frames):
    before = b"".join((number * 60).to_bytes(2, "little", signed=True) + (-number * 60).to_bytes(2, "little", signed=True) for number in range(frames))
    after = memoryview(stretched(before, 441)).cast("h")
    assert len(after) == 882 and after[0] == 0 and after[880] == (frames - 1) * 60 and after[881] == -after[880]
    steps = [after[at + 2] - after[at] for at in range(0, 880, 2)]
    assert max(steps) - min(steps) <= 1


def test_clicks():
    clicks = Clicks()
    given = [clicks.give() for _ in range(3 * CLICK)]
    loud = [number for number, piece in enumerate(given) if piece != SILENCE]
    assert loud == [99, 199, 299] and all(len(piece) == PIECE for piece in given)


@pytest.mark.skipif(sys.platform == "win32", reason="phones play on Linux")
def test_the_whole_program():
    """The speaker sets the pace, and the picture gets the same at the same moment."""
    ours, theirs = os.pipe()
    program = subprocess.Popen([sys.executable, "-I", "-S", relay.__file__, str(theirs)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, pass_fds=(theirs,))
    os.close(theirs)
    sent = numbered(0, relay.RATE // 2)

    def phone():
        for at in range(0, len(sent), PIECE):
            program.stdin.write(sent[at:at + PIECE])
            program.stdin.flush()
            time.sleep(0.01)
        program.stdin.close()

    seen = []

    def studio():                   # it does not wait for the speaker, and the speaker not for it
        while piece := os.read(ours, 1 << 16):
            seen.append(piece)

    looking = threading.Thread(target=studio, daemon=True)
    for thread in threading.Thread(target=phone, daemon=True), looking:
        thread.start()
    heard, begin = b"", time.monotonic()
    while piece := program.stdout.read(PIECE):
        heard += piece
        time.sleep(max(0.0, begin + len(heard) / PIECE * 0.01 - time.monotonic()))
    looking.join(5)
    os.close(ours)
    assert program.wait(timeout=5) == 0
    copy, rest = pieces(b"".join(seen)), iter(pieces(heard))
    assert all(piece in rest for piece in copy) and len(copy) > 0.8 * len(heard) / PIECE, "the same in the same order. A busy studio may miss some of it"
    music = heard.lstrip(b"\0")
    assert len(music) >= len(sent) - PIECE and len(heard) > len(music), "silence first, and then all of it"
