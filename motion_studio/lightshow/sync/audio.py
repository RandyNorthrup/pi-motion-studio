"""Hears the beat: finds the tempo of the music and the moments of its beats.

Drums and new notes make the sound louder in some ranges of tones. How much
louder it gets, moment by moment, is a curve whose peaks come back with the
beat. The curve of the last seconds is compared with itself to find the tempo,
and then laid on top of itself, one beat over the other, to find the place of
the beat. All of this happens beside the show, a few times in a second.
"""

from collections import deque
import math

import numpy as np

from ..native import WINDOW

RATE = 44100
STEPS = 100                     # points of the curve in a second
SECONDS = 9.0                   # as much of the music is looked at
FIRST = 3.0                     # seconds of music until the first guess
EVERY = 0.5                     # seconds between two guesses
EDGES = 30, 90, 160, 320, 640, 1280, 2560, 5120, 10240  # Hz, the borders of the ranges
WEIGHTS = np.array((1.6, 1.3, 0.8, 0.7, 0.7, 0.6, 0.35, 0.15), np.float32)  # the bass drum tells most about the beat
TEMPOS = np.arange(60.0, 200.5, 0.5)
USUAL, WIDTH = 130.0, 0.8       # tempos around this one are more likely, and by how many octaves others may differ
PRESS = 10                      # the more, the less it matters how loud something is
LATE = 0.013                    # seconds from the beginning of a drum until it shows up in the curve
WEAKER, BETWEEN = 0.7, 0.15     # how much the weaker of two beats counts, and what drums between the beats take away from a tempo
STAY = 1.1                      # a tempo that was right a moment ago is this much more likely than others
BINS = 48                       # places in a beat
GUESSES = 8                     # tempos that are looked at more closely
MOST_WAITING = 600              # pieces of sound


class BeatTracker:
    """``hear`` gets the newest sound with each frame, and ``work`` does the thinking later."""

    def __init__(self, clock, name="audio"):
        self.clock, self.name = clock, name
        self._waiting, self._heard = deque(maxlen=MOST_WAITING), -math.inf
        self._window = np.hanning(WINDOW).astype(np.float32)
        lines = np.fft.rfftfreq(WINDOW, 1 / RATE)
        self._bands = np.stack([(lines >= low) & (lines < high) for low, high in zip(EDGES, EDGES[1:], strict=False)], 1).astype(np.float32)
        self._begin()

    def lean(self, tempo, width=0.4):
        """Expect about this tempo. Nobody can hear for sure whether music has 87 beats in a minute, or 174."""
        self._likely = np.exp(-0.5 * (np.log2(TEMPOS / tempo) / width) ** 2).astype(np.float32)
        self._next = 0.0

    def forget(self):
        """Another input. This may be called from any thread."""
        self._anew = True

    def _begin(self):
        self._anew = False
        self._waiting.clear()
        self.lean(USUAL, WIDTH)
        self._times, self._rises = np.zeros(0), np.zeros(0, np.float32)
        self._before, self._level, self._next = None, 0.0, 0.0
        self.tempo, self.quality, self._at, self._count = 0.0, 0.0, 0.0, 0.0

    def hear(self, sound, now):
        """The newest piece of sound. This is called for each frame and only puts it aside."""
        if len(sound) == WINDOW * 4 and now > self._heard:
            self._heard = now
            self._waiting.append((now, sound))

    # -- the curve -----------------------------------------------------------------------
    def _listen(self):
        """How much louder each new piece of sound is than the one before."""
        waiting = [self._waiting.popleft() for _ in range(len(self._waiting))]
        if not waiting:
            return
        times = np.array([now for now, _ in waiting])
        sound = np.frombuffer(b"".join(sound for _, sound in waiting), "<i2").reshape(len(waiting), WINDOW, 2)
        tones = np.abs(np.fft.rfft((sound[:, :, 0].astype(np.float32) + sound[:, :, 1]) * self._window, axis=1)).astype(np.float32)
        ranges = tones @ self._bands
        self._level = max(self._level * 0.98 ** len(waiting), float(ranges.mean()), 1e3)
        ranges = np.log1p(ranges * (PRESS / self._level))
        if self._before is None or times[0] - self._times[-1] > 1.0:  # there was a break
            self._times, self._rises, self._before = np.zeros(0), np.zeros(0, np.float32), ranges[0]
        rises = np.maximum(0, np.diff(np.vstack([self._before[None], ranges]), axis=0)) @ WEIGHTS
        self._before = ranges[-1]
        keep = max(0, int(np.searchsorted(self._times, times[-1] - SECONDS)))
        self._times, self._rises = np.append(self._times[keep:], times), np.append(self._rises[keep:], rises)

    # -- the beat --------------------------------------------------------------------------
    def work(self, now):
        """Think about what has been heard since the last time."""
        if self._anew:
            self._begin()
        self._listen()
        if now < self._next or not len(self._times) or self._times[-1] - self._times[0] < FIRST:
            return
        self._next = now + EVERY
        end = self._times[-1]
        grid = np.arange(int((end - self._times[0]) * STEPS)) / -STEPS + end  # backwards from now
        curve = np.interp(grid, self._times, self._rises).astype(np.float32)
        smooth = np.convolve(curve, np.full(41, 1 / 41, np.float32), "same")
        curve = np.maximum(0, curve - smooth)
        if curve.sum() < 1e-3 * len(curve):  # silence
            self.quality *= 0.5
            return
        tempo, clear = self._tempo(curve)
        place, sharp = self._place(curve, tempo)
        self._tell(end - LATE, tempo, place, clear * sharp)

    @staticmethod
    def _like_itself(curve):
        """How much the curve is like itself some steps later, from 0 to 1 for each number of steps."""
        size = 1 << (2 * len(curve) - 1).bit_length()
        far = np.fft.rfft(curve - curve.mean(), size)
        alike = np.fft.irfft(far * far.conj(), size)[:len(curve)]
        return alike / (alike[0] + 1e-9) * (len(curve) / np.arange(len(curve), 0, -1))

    @staticmethod
    def _comb(alike, tempos, teeth):
        """For each tempo, how much the music is like itself after 1, 2, 3 and more beats."""
        steps = np.outer(60 * STEPS / tempos, teeth)
        weights = (steps < len(alike) * 0.75) / np.sqrt(teeth)
        return (np.interp(steps, np.arange(len(alike)), alike) * weights).sum(1) / weights.sum(1)

    def _tempo(self, curve):
        """Beats in a minute, and how clear that is."""
        alike = self._like_itself(curve)
        found = np.maximum(0, self._comb(alike, TEMPOS, np.arange(1, 9))) * self._likely
        # Music is also like itself after two beats, or after half of one. What counts is on which of them the drums are.
        # And a pattern of drums comes back with the next bar.
        broad, again = (np.maximum.reduce([np.roll(one, by) for by in (-2, -1, 0, 1, 2)]) for one in (curve, alike))
        bars = np.maximum(0.05, np.interp(4 * 60 * STEPS / TEMPOS, np.arange(len(again)), again)) ** 2
        best, score = 0, -1.0
        rest = found.copy()
        for _ in range(GUESSES):
            guess = int(rest.argmax())
            if rest[guess] <= 0:
                break
            rest[np.abs(TEMPOS / TEMPOS[guess] - 1) < 0.04] = 0
            worth = self._drums(broad, TEMPOS[guess]) * bars[guess] * self._likely[guess]
            if self.tempo and abs(TEMPOS[guess] / self.tempo - 1) < 0.03:
                worth *= STAY  # music seldom changes
            if worth > score:
                best, score = guess, worth
        near = TEMPOS[best] * np.linspace(0.985, 1.015, 61)
        exact = self._comb(alike, near, np.arange(1, 17))
        return float(near[int(exact.argmax())]), float(np.clip(found[best] / self._likely[best] * 1.6, 0, 1))

    @staticmethod
    def _drums(broad, tempo):
        """How strong the drums are on every beat of this tempo, compared with those between the beats."""
        apart = 60 * STEPS / tempo
        places = np.arange(BINS) / BINS * apart
        count = max(2, int((len(broad) - 1) / apart) - 1)
        beats = broad[(places[:, None] + np.arange(count * 2) * apart / 2).astype(int) % len(broad)]
        on, between = beats[:, ::2], beats[:, 1::2]
        # If every other beat is weaker, it may be a beat of a slower tempo, so that the weaker one counts for more.
        def steady(hits):
            return (np.minimum(hits[:, 1:], hits[:, :-1]) * WEAKER + hits[:, 1:] * (1 - WEAKER)).mean(1)

        strong = steady(on) - BETWEEN * steady(between)
        return float(strong.max())

    def _place(self, curve, tempo):
        """Beats between the last one and the end of the curve, and how clear that is."""
        beats = np.arange(len(curve)) * (tempo / 60 / STEPS)  # before the end
        weights = curve * np.exp(-beats / 12).astype(np.float32)
        folded = np.bincount((beats % 1 * BINS).astype(int) % BINS, weights, BINS)
        around = np.array((0.25, 0.75, 1, 0.75, 0.25))
        folded = np.convolve(np.concatenate([folded[-2:], folded, folded[:2]]), around, "valid")
        likely = folded
        if self.tempo:  # the beat does not move to another place without a reason
            expected = (self._count + (self._times[-1] - LATE - self._at) * self.tempo / 60) % 1
            away = (np.arange(BINS) / BINS - expected + 0.5) % 1 - 0.5
            likely = folded * (1 + 0.35 * np.exp(-(away / 0.08) ** 2))
        top = int(likely.argmax())
        left, middle, right = folded[top - 1], folded[top], folded[(top + 1) % BINS]
        bend = left - 2 * middle + right
        fine = 0.5 * (left - right) / bend if bend < 0 else 0.0
        return (top + 0.5 + float(np.clip(fine, -0.5, 0.5))) / BINS % 1, float(np.clip((middle / (folded.mean() + 1e-9) - 1) / 1.8, 0, 1))

    def _tell(self, at, tempo, place, quality):
        """Number the beats on, so that they stay the same ones from guess to guess."""
        guess = self._count + (at - self._at) * (self.tempo or tempo) / 60
        steady = self.tempo and abs(tempo / self.tempo - 1) < 0.03
        self._count, self._at = place + round(guess - place), at
        self.tempo = self.tempo * 0.7 + tempo * 0.3 if steady else tempo
        self.quality += (quality - self.quality) * 0.4
        self.clock.report(self.name, self._count, self.tempo, now=at, quality=self.quality)
