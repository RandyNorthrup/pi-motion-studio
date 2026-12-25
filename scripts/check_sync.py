"""What does hearing the beat cost on this computer, and which gear gives a beat? Run it while the studio is stopped.

    python3 scripts/check_sync.py               # the cost
    python3 scripts/check_sync.py --listen 60   # everything that gives a beat, for 60 seconds
"""

import argparse
import logging
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from motion_studio.lightshow.sync.audio import RATE, BeatTracker
from motion_studio.lightshow.sync.clock import Clock
from motion_studio.lightshow.sync.hub import Sync

TEMPO, SECONDS = 126, 20
FRAMES, NEWEST = 60, 1024       # in a second, and moments of sound that each of them gets
WORK = 0.25                     # seconds between two looks at the sound, as in the studio


def drums():
    """A bass drum on every beat and a hi-hat between them, for both sides."""
    t = np.arange(RATE * SECONDS) / RATE
    since = t % (60 / TEMPO)
    kick = np.sin(2 * np.pi * 50 * since) * np.exp(-since * 12)
    hat = np.random.default_rng(1).normal(0, 0.2, len(t)) * np.exp(-((t + 30 / TEMPO) % (60 / TEMPO)) * 60)
    return (np.stack([kick + hat] * 2, 1) * 12000).clip(-32768, 32767).astype("<i2")


def cost():
    clock = Clock(now=0.0)
    tracker, sound, hearing, thinking, due = BeatTracker(clock), drums(), [], [], WORK
    for number in range(2, SECONDS * FRAMES):
        now = number / FRAMES
        end = int(now * RATE)
        piece = sound[end - NEWEST:end].tobytes()
        begun = time.perf_counter()
        tracker.hear(piece, now)
        hearing.append(time.perf_counter() - begun)
        if now >= due:
            begun = time.perf_counter()
            tracker.work(now)
            thinking.append(time.perf_counter() - begun)
            due += WORK
        clock.tick(now)
    print(f"Tempo: {clock.tempo:.1f} BPM heard, {TEMPO} played" if clock.tempo else "No tempo was heard")
    print(f"In each frame: {np.mean(hearing) * 1000:.3f} ms, at worst {max(hearing) * 1000:.2f} ms")
    print(f"On its own thread: {sum(thinking) / SECONDS * 100:.1f} % of one core, one look takes {np.mean(thinking) * 1000:.1f} ms, at worst {max(thinking) * 1000:.1f} ms")


def listen(seconds):
    studio = SimpleNamespace(identity=b"test", sync_source="auto", sync_offset=0)
    sync, end, told = Sync(studio), time.monotonic() + seconds, None
    print("Play something. Ctrl+C ends this.")
    try:
        while time.monotonic() < end:
            sync.tick(time.monotonic())
            found = [(source["title"], round(source["tempo"]), source["detail"], source["playing"]) for source in sync.clock.sources]
            now = found, sync.clock.source, sync.clock.track
            if now != told:
                told = now
                lines = [f"{title} {tempo} BPM {detail}{'' if playing else ' (stopped)'}" for title, tempo, detail, playing in found]
                print(time.strftime("%H:%M:%S"), "|", ", ".join(lines) or "nothing yet", "| in use:", sync.clock.source or "nothing", "|", " – ".join(sync.clock.track or ()))
            time.sleep(1 / FRAMES)
    except KeyboardInterrupt:
        pass
    finally:
        sync.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--listen", type=float, metavar="SECONDS", help="tell which gear gives a beat")
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    listen(options.listen) if options.listen else cost()
