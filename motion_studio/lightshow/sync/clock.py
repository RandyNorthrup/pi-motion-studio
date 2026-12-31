"""One steady beat for the whole show, whoever gives it.

Several sources may know the beat at the same time: the sound itself, a mixer,
a DJ program. Each of them reports now and then which beat it is at and how
fast. The clock follows the best one like a musician follows a drummer: it
hurries or drags a little until both are together, and never jumps back.
"""

from collections import namedtuple
import math
import statistics
import threading
import time

# How much a source is worth. Gear that knows its decks comes first. What anybody's phone may send comes later, and
# hearing comes last, because it can be wrong. "Tapped" only counts if somebody has chosen it, by tapping.
Kind = namedtuple("Kind", "title rank patience short")
KINDS = {
    "stagelinq": Kind("Denon StagelinQ", 60, 2.0, "StagelinQ"), "prodj": Kind("Pro DJ Link", 60, 3.0, "Pro DJ Link"), "os2l": Kind("OS2L", 50, 3.0, "OS2L"),
    "midi": Kind("MIDI clock", 40, 1.0, "MIDI"), "link": Kind("Ableton Link", 30, 3.0, "Ableton"), "audio": Kind("Audio", 10, 4.0, "Audio"),
    "tap": Kind("Tapped", 0, math.inf, "Tapped"),
}
SLOWEST, FASTEST = 20.0, 400.0  # beats in a minute that are possible at all
STANDARD = 120.0                # the clock runs on with this as long as nobody has told a tempo
TOGETHER = 0.35                 # seconds in which the clock gets most of the way to its source
HURRY, DRAG = 1.0, 0.5          # how much quicker and slower than the music it may run for that
BETTER = 1.5                    # seconds for which another source has to be better until the clock changes to it
SURE, UNSURE = 0.6, 0.25        # the quality of hearing from which it may doubt the others, and below which it does not count
ODD = 8.0                       # seconds with another tempo than the sound until a source does not count any more
RATIOS = 1 / 2, 2 / 3, 1, 3 / 2, 2  # between two tempos that fit together
FORGET = 30.0                   # seconds until a source that has ended is no longer listed, and until the last tempo is forgotten
TAP_PAUSE = 2.5                 # seconds after which tapping begins again
MOST_OFFSET = 0.5

Track = namedtuple("Track", "title artist")


class _Heard:
    """What a source has said last."""

    def __init__(self):
        self.time = self.beat = 0.0
        self.tempo, self.bar, self.playing, self.quality, self.detail = 0.0, False, True, 0.0, ""
        self.odd = 0.0                  # seconds for which its tempo has not fitted the sound

    def at(self, now):
        return self.beat + (now - self.time) * self.tempo / 60


class Clock:
    """Sources call ``report``, the show calls ``tick`` once for each frame and then reads ``beat`` and all the others."""

    def __init__(self, *, now=None, pin="", offset=0.0):
        self.bar_beats = 4
        self.beat = 0.0                 # beats since the start, with a fraction. It never goes back
        self.source = ""                # the name of the source in use, or nothing
        self.offset = offset            # seconds by which the show is ahead, because projectors are slow
        self.pin = pin                  # the source that somebody has chosen, or nothing for the best
        self._lock = threading.RLock()
        self._now = time.monotonic() if now is None else now
        self._heard, self._tracks, self._rate, self._known = {}, {}, STANDARD / 60, False
        self._last = self._now - FORGET  # when there was a source
        self._one = self._shift = 0     # the number of a beat that begins a bar, and what somebody has changed about that
        self._rival, self._rival_since = "", 0.0
        self._taps, self._tapper, self._behind = [], "", 0.0        # when somebody has tapped, on which clock, and how far that one is behind this one

    # -- for the sources -----------------------------------------------------------
    def report(self, name, beat, tempo, *, now=None, bar=False, playing=True, quality=1.0, detail=""):
        """At the time ``now`` the music is at ``beat`` and has ``tempo`` beats in a minute.

        A whole number is the moment of a beat. With ``bar`` the beats 0, 4, 8 and so on begin a bar.
        """
        if name not in KINDS or not (math.isfinite(beat) and math.isfinite(tempo)) or not SLOWEST <= tempo <= FASTEST or abs(beat) > 1e9:
            return
        with self._lock:
            heard = self._heard.setdefault(name, _Heard())
            heard.time, heard.beat, heard.tempo = time.monotonic() if now is None else now, beat, tempo
            heard.bar, heard.playing, heard.quality, heard.detail = bar, playing, min(1.0, max(0.0, quality)), detail

    def gone(self, name):
        """A source has ended. Without this it takes a moment until that is clear."""
        with self._lock:
            self._heard.pop(name, None)
            self._tracks.pop(name, None)

    def titled(self, name, track):
        """A source tells which track is on, or None. This may be known without a beat."""
        with self._lock:
            self._tracks.pop(name, None)
            if track is not None:
                self._tracks[name] = track

    # -- for people ------------------------------------------------------------------
    def tap(self, now=None, at=None, by=""):
        """Somebody taps with the music. From the second time on this is the tempo, and the first tap begins a bar.

        A phone tells when that was: ``at``, in the seconds of its own clock, and ``by`` is its name. Its messages take a different time each time, more so
        while the studio is busy, and that is no other tempo. How far the two clocks are apart, the quickest message tells best.
        """
        with self._lock:
            now = time.monotonic() if now is None else now
            behind, now = (0.0, now) if at is None else (now - at, at)
            taps = self._taps
            if taps and (by != self._tapper or not 0 <= now - taps[-1] <= TAP_PAUSE):
                taps.clear()
            self._tapper, self._behind = by, min(behind, self._behind) if taps else behind
            if len(taps) > 1:
                usual = statistics.median(b - a for a, b in zip(taps, taps[1:], strict=False))
                if abs(now - taps[-1] - usual) > usual * 0.35:  # another tempo from here on
                    del taps[:-1]
            if taps and now - taps[-1] < 60 / FASTEST:
                return
            taps.append(now)
            del taps[:-32]
            if len(taps) < 2:
                return
            # The straight line that fits all taps best.
            count, middle = len(taps), sum(taps) / len(taps)
            apart = sum((n - (count - 1) / 2) * (t - middle) for n, t in enumerate(taps)) / (count * (count * count - 1) / 12)
            began = middle - apart * (count - 1) / 2
            if count == 2 or self.source != "tap":
                self._shift = 0
            self.report("tap", (now - began) / apart, 60 / apart, now=now + self._behind, bar=True)
            self.pin = "tap"

    def hold(self, tempo):
        """Go on from here with a tempo that somebody has set."""
        with self._lock:
            if self.source != "tap":
                self._shift = 0
            self.report("tap", self.bar_position - self.offset * tempo / 60, tempo, now=self._now, bar=True)
            self.pin = "tap"

    def nudge(self, seconds):
        """Move the show against the music. More than nothing makes it earlier."""
        with self._lock:
            self.offset = min(MOST_OFFSET, max(-MOST_OFFSET, self.offset + seconds))

    def downbeat(self):
        """A bar begins now."""
        with self._lock:
            now, heard = round(self.beat), self._heard.get(self.source)
            if heard is not None and heard.bar:
                self._shift = now - round(self.beat - heard.at(self._now + self.offset))
            self._one = now

    # -- choosing ----------------------------------------------------------------------
    def _fits(self, tempo, other):
        return any(abs(tempo / other / ratio - 1) < 0.04 for ratio in RATIOS)

    def _doubt(self, passed):
        """The sound has the last word: a session of somebody in the next room does not fit the music here."""
        sound = self._heard.get("audio")
        for name, heard in self._heard.items():
            if sound is None or sound.quality < SURE or self._now - sound.time > KINDS["audio"].patience or name in ("audio", "tap"):
                continue
            heard.odd = 0.0 if self._fits(heard.tempo, sound.tempo) else heard.odd + passed

    def _worth(self, name):
        heard = self._heard[name]
        return KINDS[name].rank + heard.quality - (0 if heard.playing else 50) - (50 if heard.odd > ODD else 0)

    def _choose(self):
        """The source to follow now."""
        now, heard = self._now, self._heard
        for name in [name for name in heard if now - heard[name].time > min(FORGET, KINDS[name].patience * 8)]:
            if name != "tap":
                del heard[name]
        there = [name for name in heard if now - heard[name].time < KINDS[name].patience and (name != "audio" or heard[name].quality > UNSURE)]
        if self.pin in there:
            return self.pin
        there = [name for name in there if name != "tap"]
        best = max(there, key=self._worth, default="")
        if self.source not in there or best == self.source:
            self._rival = ""
            return best
        if best != self._rival:
            self._rival, self._rival_since = best, now
        return best if self._worth(best) > self._worth(self.source) and now - self._rival_since > BETTER else self.source

    # -- running -------------------------------------------------------------------------
    def tick(self, now=None):
        """Go on to this moment."""
        with self._lock:
            now = time.monotonic() if now is None else now
            passed = max(0.0, now - self._now)
            self._now += passed
            self._doubt(passed)
            source = self._choose()
            if source != self.source:
                self.source, self._shift = source, 0
            heard = self._heard.get(source)
            if heard is None:
                self.beat += self._rate * passed
                if self._now - self._last > FORGET:
                    self._known = False
                return
            self._rate, self._known, self._last = heard.tempo / 60, True, self._now
            target, step = heard.at(self._now + self.offset), self._rate * passed
            # Which way is shorter? If both are about the same, it is forward.
            apart = (target - self.beat - step + 0.4) % 1 - 0.4
            self.beat += step + min(step * HURRY, max(-step * DRAG, apart * (1 - math.exp(-passed / TOGETHER))))
            if heard.bar and abs(apart) < 0.25:
                # Sources may count from 0 to 3 again and again, but the bars here go on.
                one = round(self.beat - target) + self._shift
                self._one += (one - self._one + self.bar_beats // 2) % self.bar_beats - self.bar_beats // 2

    # -- for the show ----------------------------------------------------------------------
    @property
    def tempo(self):
        """Beats in a minute, or None if nobody knows. ``beat`` goes on in any case."""
        return self._rate * 60 if self._known else None

    @property
    def place(self):
        """Beats, counted so that 0, 4, 8 and so on begin a bar. Unlike ``beat`` this may go back a little, when it turns out where the bars are."""
        return self.beat - self._one

    @property
    def bar(self):
        """The number of the bar, a whole number that changes with each one."""
        return math.floor(self.place / self.bar_beats)

    @property
    def bar_position(self):
        """Beats since the bar has begun, from 0 to ``bar_beats``."""
        return self.place % self.bar_beats

    @property
    def track(self):
        """The title that is on, if a source knows it. The one in use is asked first."""
        with self._lock:
            return self._tracks.get(self.source) or next(iter(self._tracks.values()), None)

    @property
    def sources(self):
        """Everything that is there, the best one first."""
        with self._lock:
            return [{
                "name": name, "title": KINDS[name].title, "tempo": round(heard.tempo, 1), "quality": round(heard.quality, 2), "playing": heard.playing,
                "age": round(max(0.0, self._now - heard.time), 1), "detail": heard.detail, "fits": heard.odd <= ODD,
            } for name, heard in sorted(self._heard.items(), key=lambda item: -self._worth(item[0]))]
