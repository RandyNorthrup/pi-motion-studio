"""Moves the knobs by themselves: to the beat, in time, or with the music.

A ``Drive`` belongs to one knob and says what moves it, and between which two
ends. It never changes the knob that somebody has set, so a knob without its
drive is back where it was.
"""

from dataclasses import dataclass
import math

from . import checks

SOURCES = {"beat": "Beat", "time": "Time", "bass": "Bass", "mid": "Mids", "treble": "Treble", "volume": "Volume"}
SHAPES = {"sine": "Smooth", "triangle": "Even", "up": "Rise", "down": "Fall", "square": "On and off", "random": "Jump", "wander": "Wander"}
LENGTHS = 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64      # beats or seconds that a round takes, for the controls
SLOW = 1.6              # seconds in which a knob falls back after a loud moment, at the calmest


@dataclass(frozen=True)
class Drive:
    source: str = "beat"
    shape: str = "sine"         # of a movement in time
    length: float = 4.0         # beats or seconds for once around
    low: float = 0.0            # where the knob is at the lower end. This may be more than at the upper one
    high: float = 1.0
    lead: float = 0.0           # which part of a round it is ahead
    calm: float = 0.3           # how slowly it falls back, with the music

    @classmethod
    def read(cls, data):
        data = checks.table(data, "what moves a knob")
        return cls(checks.one(data.get("source", "beat"), tuple(SOURCES), "what moves a knob"), checks.one(data.get("shape", "sine"), tuple(SHAPES), "the movement"),
                   checks.number(data.get("length", 4.0), 0.0625, 600, "the length"), checks.number(data.get("low", 0.0), 0, 1, "the lower end"),
                   checks.number(data.get("high", 1.0), 0, 1, "the upper end"), checks.number(data.get("lead", 0.0), 0, 1, "the start"),
                   checks.number(data.get("calm", 0.3), 0, 1, "the calmness"))


def chance(number):
    """A number between 0 and 1 that looks like chance and is always the same for the same ``number``."""
    value = math.sin(number * 127.1 + 11.7) * 43758.5453
    return value - math.floor(value)


def wave(shape, place):
    """Where a movement is, from 0 to 1, after ``place`` rounds."""
    part, round_ = place % 1.0, math.floor(place)
    if shape == "sine":
        return 0.5 - 0.5 * math.cos(2 * math.pi * part)
    if shape == "triangle":
        return 1 - abs(2 * part - 1)
    if shape in ("up", "down"):
        return part if shape == "up" else 1 - part
    if shape == "square":
        return float(part < 0.5)
    if shape == "random":
        return chance(round_)
    smooth = part * part * (3 - 2 * part)
    return chance(round_) + (chance(round_ + 1) - chance(round_)) * smooth


class Mover:
    """Knows the time, the beat and the music of this frame. ``of`` tells where a knob is."""

    def __init__(self):
        self.time = self.beats = 0.0
        self._levels, self._held, self._dt = {}, {}, 0.0

    def tick(self, dt, time, beats, levels):
        """Begin a frame. ``levels`` are those of the bass, the mids and the treble, and how loud it is, each from 0 to 1."""
        self.time, self.beats, self._dt = time, beats, dt
        self._levels = dict(zip(("bass", "mid", "treble", "volume"), levels, strict=True))
        self._held = {key: max(self._levels[key[0]], held - dt / (0.05 + SLOW * key[1])) for key, held in self._held.items()}

    def of(self, drive, still=0.0):
        """Where a knob is. Without a drive it is where somebody has set it."""
        if drive is None:
            return still
        if drive.source in ("beat", "time"):
            much = wave(drive.shape, (self.beats if drive.source == "beat" else self.time) / drive.length + drive.lead)
        else:
            much = self._held.setdefault((drive.source, drive.calm), self._levels.get(drive.source, 0.0))
        return drive.low + (drive.high - drive.low) * much


def heard(levels, loud):
    """What the engine says about the music, as numbers from 0 to 1.

    Its levels are about 1 on average, however loud the music is, and also without any sound. ``loud`` is how loud it really is.
    """
    there = min(1.0, loud * 2.5)
    return (*(min(1.0, max(0.0, (level - 0.45) / 1.5)) * there for level in levels), loud)
