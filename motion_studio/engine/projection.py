"""Tell people apart from the picture that is projected on them.

The camera sees the projected scene and the players at the same time. Hiding
every moving graphic from the tracker leaves blind spots exactly where the
game happens. This model predicts the camera image instead:

    camera = room + gain * table[color shown a moment ago]

A calibration measures ``gain`` and ``table`` (see ``Light``), and the camera
keeps its exposure from then on. The light of the room is learned per pixel
while nobody covers it, and the delay is found by matching changes in the scene
with changes in the camera. Whatever the prediction cannot explain is a player.
"""

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

W, H = 160, 90
HISTORY = 24            # scene images kept, under a second at 30 per second
DELAY_STEPS = np.arange(0.0, 0.36, 0.03)
DEFAULT_DELAY = 0.12
WARMUP = 0.7            # seconds of scene and camera data before contacts count
GAP = 0.2               # seconds without news of the display, after which nobody knows what the camera should see
FULL = 250              # gray level at which the camera is blinded. More light makes no difference there.
_FINE = 33              # colors per channel in the lookup table: enough to do without interpolation
# Square kernels are separable. On the Pi a round 9 x 9 one takes four times as long.
_OPEN, _SPREAD, _REACH = (np.ones((n, n), np.uint8) for n in (3, 5, 9))


@dataclass(eq=False)
class Light:
    """How the camera sees the light of the display. Projectors mix colors in their own way, so gray levels do not tell."""

    table: np.ndarray       # (n, n, n): light of an even grid of red, green and blue, 0 for black and 255 for white
    gain: np.ndarray        # (90, 160): gray levels in the camera for each step of the table
    doubt: np.ndarray       # (90, 160): gray levels by which this has been wrong, as at a reflection
    exposure: tuple         # the camera settings all this belongs to


def plain_table(size=5):
    """Light of colors as a textbook has it, for displays that nobody has measured."""
    red, green, blue = np.meshgrid(*[np.linspace(0, 255, size, dtype=np.float32)] * 3, indexing="ij")
    return 0.299 * red + 0.587 * green + 0.114 * blue


def _finer(table):
    """Lookup table with _FINE steps for each channel, as one row."""
    size = table.shape[0]
    place = np.linspace(0, size - 1, _FINE)
    low = np.minimum(place.astype(int), size - 2)
    for axis in range(3):
        part = (place - low).reshape([_FINE if a == axis else 1 for a in range(3)])
        table = np.take(table, low, axis) * (1 - part) + np.take(table, low + 1, axis) * part
    return table.astype(np.float32).ravel()


def _edges(image):
    image = cv2.blur(image, (3, 3))
    return cv2.magnitude(cv2.Sobel(image, cv2.CV_32F, 1, 0), cv2.Sobel(image, cv2.CV_32F, 0, 1)) / 8


def around(light):
    """The brightest and the darkest light close to each pixel."""
    return cv2.dilate(light, _SPREAD), cv2.erode(light, _SPREAD)


def beyond(seen, high, low):
    """How far a camera image is outside of the expected range."""
    return cv2.max(cv2.max(cv2.subtract(seen, high), cv2.subtract(low, seen)), 0.0)


def _extremes(near):
    high, low = near[0][2], near[0][3]
    for scene in near[1:]:
        high, low = cv2.max(high, scene[2]), cv2.min(low, scene[3])
    return high, low


class ProjectionModel:
    def __init__(self, light=None):
        self.scenes = deque(maxlen=HISTORY)     # (stamp, light, brightest and darkest light nearby, colors)
        self.delay = DEFAULT_DELAY
        self._score = np.zeros(len(DELAY_STEPS), np.float32)
        self._previous = None
        self._look = 0
        self.measured(light)

    def measured(self, light):
        """Take over a calibration, or None."""
        self.light = light
        self._table = _finer(plain_table() if light is None else light.table)
        self.scenes.clear()
        self.reset()

    def reset(self):
        """Forget the room, for a new camera pose or other lamps."""
        self.started = None
        self._room = self._colors = None        # the room without the display, and the colors shown while it was learned
        self._noise = np.full((H, W), 4.0, np.float32)
        self._crowded = self._pending = 0.0
        self.fit = None         # agreement of camera and scene, -1..1, None while unknown
        self.blinded = 0.0      # share of the picture that is too bright for the camera, over a few seconds

    @property
    def aligned(self):
        """False once scene changes clearly do not show up where they should, or hardly show up at all."""
        return (self.fit is None or self.fit > 0.10) and self.blinded < 0.3

    # -- scene side ------------------------------------------------------------
    def add_scene(self, stamp, rgb):
        """Record a displayed image: uint8 (90, 160, 3), and when it was shown."""
        rgb = cv2.blur(rgb, (3, 3))
        step = (rgb.astype(np.int32) + 4) >> 3
        light = self._table[(step[..., 0] * _FINE + step[..., 1]) * _FINE + step[..., 2]]
        self.scenes.append((stamp, light, *around(light), rgb))

    def _shown(self, stamp):
        """Index of the scene visible at a time, or None before the first one."""
        for index in range(len(self.scenes) - 1, -1, -1):
            if self.scenes[index][0] <= stamp:
                return index
        return None

    def moving(self, seconds=0.35):
        """Mask of pixels which changed lately, for a surface that is not calibrated."""
        recent = [s for s in self.scenes if self.scenes[-1][0] - s[0] <= seconds]
        if len(recent) < 2:
            return None
        high, low = _extremes(recent)
        still = cv2.subtract(recent[0][2], recent[0][3])
        return cv2.compare(cv2.subtract(cv2.subtract(high, low), still), 9, cv2.CMP_GT)

    # -- camera side -----------------------------------------------------------
    def update(self, stamp, image, dt, sensitivity=30):
        """Return a uint8 mask of players for one rectified gray camera image."""
        empty = np.zeros((H, W), np.uint8)
        observed = image.astype(np.float32)
        self._find_delay(stamp, observed, dt)
        glare = image >= FULL
        self.blinded += (np.count_nonzero(glare) / glare.size - self.blinded) * min(1.0, dt / 3)
        index = self._shown(stamp - self.delay)
        if index is None:
            return empty
        until = self.scenes[index + 1][0] if index + 1 < len(self.scenes) else stamp - self.delay
        if until - self.scenes[index][0] > GAP:
            return empty
        scene, colors = self.scenes[index][1], self.scenes[index][4].astype(np.float32)
        gain = self.light.gain
        lit = cv2.multiply(gain, scene)
        room = cv2.subtract(observed, lit)
        if self._room is None:
            self._room, self._colors, self.started = room, colors, stamp
            return empty

        high, low = _extremes([self.scenes[i] for i in range(max(0, index - 1), min(len(self.scenes), index + 2))])
        upper, lower = cv2.multiply(gain, high), cv2.multiply(gain, low)
        # Lamps and daylight change the whole frame at once. Remove the shift of
        # the pixels which nobody covers before judging the others.
        error = cv2.subtract(observed, self._room)
        shift = self._common_shift(cv2.subtract(error, lit))
        error -= shift
        lower[glare] = 0
        outside = beyond(error, upper, lower)

        # Two levels: a clear difference starts a player, and a fainter one
        # next to it still belongs to that player. Colors far from those that were
        # shown while the room was learned are predicted less exactly.
        far = cv2.absdiff(colors, self._colors)
        far = cv2.blur(cv2.max(cv2.max(far[..., 0], far[..., 1]), far[..., 2]), (3, 3))
        limit = cv2.addWeighted(self._noise, 2.2, cv2.subtract(upper, lower), 0.15, sensitivity * 0.16)
        limit = cv2.add(cv2.add(limit, self.light.doubt), cv2.multiply(far, gain, scale=0.15))
        strong = cv2.morphologyEx(cv2.compare(outside, limit, cv2.CMP_GT), cv2.MORPH_OPEN, _OPEN)
        faint = cv2.compare(outside, cv2.multiply(limit, 0.5), cv2.CMP_GT)
        mask = cv2.bitwise_and(cv2.dilate(strong, _REACH), faint)
        mask = cv2.morphologyEx(cv2.bitwise_or(mask, strong), cv2.MORPH_CLOSE, _SPREAD)
        covered = cv2.countNonZero(mask) / mask.size
        self._crowded = self._crowded + dt if covered > 0.6 else 0.0
        warming = stamp - self.started < WARMUP
        if self._crowded > 1.2:
            # Lights switched, or the camera moved. Start over.
            self.reset()
            return empty
        # Learning is slow by design, so every second camera frame will do.
        self._pending += dt
        if warming or self._look % 2:
            room -= shift
            self._learn(room, colors, outside, lit, empty if warming else mask, self._pending, warming)
            self._pending = 0.0
        return empty if warming or not self.aligned else mask

    @staticmethod
    def _common_shift(rest):
        """Mean of the central residuals. It ignores the minority that is covered."""
        sample = rest[::4, ::4].ravel()
        cut = len(sample) // 4
        return float(np.partition(sample, (cut, len(sample) - cut))[cut:-cut].mean())

    def _learn(self, room, colors, outside, lit, mask, dt, warming):
        free = cv2.bitwise_not(cv2.dilate(mask, _SPREAD))
        ghosts = self._ghosts(mask, room, lit)
        # Something left on the floor becomes part of the floor in half a minute.
        for rate, where in ((0.35 if warming else min(0.2, dt * 0.9), free), (dt / 30, mask), (min(0.5, dt * 6), ghosts)):
            if where is not None:
                cv2.accumulateWeighted(room, self._room, rate, where)
                cv2.accumulateWeighted(colors, self._colors, rate, where)
        cv2.accumulateWeighted(cv2.min(outside, 12.0), self._noise, min(0.12, dt * 0.5), free)
        cv2.max(self._noise, 1.2, dst=self._noise)

    def _ghosts(self, mask, room, lit):
        """The part of the mask where somebody has left since the room was learned, or None.

        A person has an outline in the camera picture. Where the outline is in the memory instead, the memory is wrong.
        """
        count, labels = cv2.connectedComponents(mask)
        if count < 2:
            return None
        rim = cv2.subtract(cv2.dilate(mask, _OPEN), cv2.erode(mask, _OPEN)) > 0
        rim[[0, -1]] = rim[:, [0, -1]] = False
        owner = cv2.dilate(labels.astype(np.float32), _OPEN)[rim].astype(np.int32)
        # Part of the outlines in the live picture may be those of the scene.
        live = np.bincount(owner, np.maximum(0, _edges(room)[rim] - 0.5 * _edges(lit)[rim]), count)
        remembered = np.bincount(owner, _edges(self._room)[rim], count)
        gone = remembered > live
        gone[0] = False
        return gone[labels].astype(np.uint8) * 255 if gone.any() else None

    def _find_delay(self, stamp, observed, dt):
        # The delay belongs to the hardware, so a few looks per second are enough.
        self._look += 1
        if self._look % 3:
            self._previous = (stamp, observed[::2, ::2]) if self._look % 3 == 2 else None
            return
        previous, self._previous = self._previous, None
        if previous is None or len(self.scenes) < 6:
            return
        size = observed.size // 4
        change = observed[::2, ::2] - previous[1]
        change -= change.mean()
        energy = float((change * change).sum())
        if energy < size * 1.5:
            return
        steps = {}
        for k, delay in enumerate(DELAY_STEPS):
            pair = self._shown(stamp - delay), self._shown(previous[0] - delay)
            if None in pair or pair[0] == pair[1]:
                continue
            if pair not in steps:
                step = self.scenes[pair[0]][1][::2, ::2] - self.scenes[pair[1]][1][::2, ::2]
                step -= step.mean()
                power = float((step * step).sum())
                steps[pair] = float((step * change).sum()) / (energy * power) ** 0.5 if power > size * 1.5 else None
            if steps[pair] is not None:
                self._score[k] += (steps[pair] - self._score[k]) * 0.15
        best = int(np.argmax(self._score))
        found = [value for value in steps.values() if value is not None]
        if found:
            self.fit = max(found) if self.fit is None else self.fit + (max(found) - self.fit) * 0.12
        if self._score[best] > 0.12:
            self.delay += (float(DELAY_STEPS[best]) - self.delay) * min(1.0, dt * 6)
