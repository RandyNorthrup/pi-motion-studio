"""Made-up music with a known beat, for the tests."""

import numpy as np

RATE = 44100


def hit(kind, rng):
    t = np.arange(int(RATE * 0.35)) / RATE
    if kind == "kick":
        return np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 35)))) * np.exp(-t * 11)
    noise = rng.normal(0, 1, len(t))
    if kind == "snare":
        return (0.55 * noise * np.exp(-t * 22) + 0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 20)) * 0.8
    return np.diff(noise, prepend=0) * np.exp(-t * (14 if kind == "open" else 60)) * 0.28


# What falls on which sixteenth of a bar.
PATTERNS = {
    "house": {"kick": (0, 4, 8, 12), "snare": (4, 12), "open": (2, 6, 10, 14), "hat": range(16)},
    "rock": {"kick": (0, 8), "snare": (4, 12), "hat": range(0, 16, 2)},
    "hiphop": {"kick": (0, 7, 10), "snare": (4, 12), "hat": range(0, 16, 2)},
    "techno": {"kick": (0, 4, 8, 12), "hat": range(16)},
    "breaks": {"kick": (0, 10), "snare": (4, 12), "hat": range(0, 16, 2)},
}


def music(tempo, pattern="house", *, seconds=16, swing=0.5, start=0.13, noise=0.0, seed=1):
    """Sound for both sides, and the time of beat 0. ``swing`` is where the second of two sixteenths falls, 0.5 is straight."""
    rng, beat = np.random.default_rng(seed), 60 / tempo
    out = np.zeros(int(RATE * (seconds + 1)))
    kinds = {kind: hit(kind, rng) for kind in ("kick", "snare", "hat", "open")}
    bars = int(seconds / beat / 4) + 1
    notes = 55 * 2 ** (np.array((0, 3, 5, 7, 10, 12)) / 12)
    for bar in range(bars):
        for kind, places in PATTERNS[pattern].items():
            for place in places:
                eighth, second = divmod(place, 2)
                at = start + (bar * 4 + eighth / 2 + (swing / 2 if second else 0)) * beat
                strength = rng.uniform(0.8, 1.0)
                begin = int(at * RATE)
                piece = kinds[kind][:max(0, len(out) - begin)]
                out[begin:begin + len(piece)] += piece * strength
        for part in range(8):  # a bass line and chords
            begin, length = int((start + (bar * 4 + part / 2) * beat) * RATE), int(beat / 2 * RATE)
            t = np.arange(length) / RATE
            tone = np.sin(2 * np.pi * notes[rng.integers(6)] * t) * np.exp(-t * 3) * 0.3 + sum(np.sin(2 * np.pi * n * 4 * t) for n in notes[:3]) * 0.03
            piece = tone[:max(0, len(out) - begin)]
            out[begin:begin + len(piece)] += piece
    out = out[:int(RATE * seconds)] + rng.normal(0, noise, int(RATE * seconds))
    return (np.stack([out, out], 1) * 9000).clip(-32768, 32767).astype("<i2"), start


def frames(sound, *, rate=60, jitter=0.004, seed=2, begin=0.0):
    """(time, the newest 1024 moments) as the display loop gets them."""
    rng, t = np.random.default_rng(seed), 1024 / RATE + 0.001
    while t * RATE < len(sound):
        end = int(t * RATE)
        yield begin + t, sound[end - 1024:end].tobytes()
        t += max(0.004, 1 / rate + rng.uniform(-jitter, jitter))
