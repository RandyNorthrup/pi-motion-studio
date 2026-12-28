"""Brings together everything that keeps the show with the music, and OSC."""

import logging
import socket
import threading
import time

from ...auth import load_wifi_info, portal_address
from ..door import Door
from ..osc import Osc
from ..tablets import Tablets
from ..wire import Wire
from .ableton import AbletonLink
from .audio import BeatTracker
from .clock import KINDS, Clock
from .loop import Loop
from .mdns import Announcer
from .midi import Cable, Relay
from .os2l import Os2l
from .prodj import ProDj
from .stagelinq import StagelinQ

log = logging.getLogger(__name__)

THINK = 0.25                    # seconds between two looks at what has been heard
MOST_PAIRED = 20
STEP = 10                       # milliseconds of one nudge


class Sync:
    """``studio`` says what somebody has chosen: ``sync_source``, ``sync_offset``, ``osc`` and ``osc_paired``."""

    def __init__(self, studio, *, network=True):
        self.studio, self.clock = studio, Clock()
        self.tracker = BeatTracker(self.clock)
        self.relay = Relay(self.clock)      # for link.py
        self._over = threading.Event()
        self.loop = Loop()
        name = f"motion-studio-{studio.identity.hex()[:4]}"
        self.announcer = Announcer(self.loop, name, f"Motion Studio ({socket.gethostname()[:30]})")
        self.osc = None
        registry = getattr(studio, "parameters", None)
        if registry is not None:
            make = type(next(iter(registry)))
            for parts in self._parameters():
                registry.add(make(*parts))
            board = studio.board
            self.osc = Osc(self.loop, registry, self.announcer, paired=studio.osc_paired, news=[(self._news, 0.0), (board.quick, 0.1), (board.effects, 0.1), (board.mixer, 0.1), (board.points, 0.05), (board.slow, 1.0)],
                           tablets=Tablets(studio))
            self.osc.welcome = lambda address: self.pair(address, True)
            own = str(load_wifi_info()["bluetooth"]).removeprefix("http://")
            self.osc.near = own.rpartition(".")[0] + "." if own else ""
            self._sent_away = set()         # nobody but a person can let these in again
        if network:
            self.loop.members += [
                self.announcer, Os2l(self.clock, self.loop, self.announcer), ProDj(self.clock, self.loop), AbletonLink(self.clock, self.loop),
                StagelinQ(self.clock, self.loop), Cable(self.clock, self.loop), *([self.osc, Wire(self.loop, self.osc), Door(self.loop, self.osc, lambda own: portal_address(load_wifi_info(), own))] if self.osc else []),
            ]
            self.loop.start()
        threading.Thread(target=self._think, daemon=True, name="beat").start()

    def _think(self):
        while not self._over.wait(THINK):
            try:
                self.tracker.work(time.monotonic())
            except Exception:  # the show goes on without this
                log.exception("cannot find the beat")
                self._over.wait(10)

    def tick(self, now):
        """Called for each frame."""
        studio, clock = self.studio, self.clock
        clock.pin = "" if studio.sync_source == "auto" else studio.sync_source
        clock.offset = studio.sync_offset / 1000
        if self.osc is not None:
            self.osc.mode = studio.osc
        clock.tick(now)

    # -- for people -----------------------------------------------------------------------
    def tap(self, at=None, by=""):
        """``at`` and ``by``: when that was on the clock of a phone, and which one."""
        self.clock.tap(at=at, by=by)
        if self.clock.pin == "tap":
            self.studio.apply({"sync_source": "tap"})

    def hold(self, tempo):
        """Go on with a tempo that somebody has set."""
        self.clock.hold(tempo)
        self.studio.apply({"sync_source": "tap"})

    def nudge(self, milliseconds):
        self.studio.apply({"sync_offset": self.studio.sync_offset + milliseconds})

    def double(self, factor):
        """What is heard is twice as fast, or half as fast."""
        if self.tracker.tempo:
            self.tracker.lean(self.tracker.tempo * factor)

    def pair(self, address, on):
        """Let a device change the show over OSC, or not any more."""
        if self.osc is None or on and address not in {*self.osc.asking, *self.osc.paired}:
            return False
        (self._sent_away.discard if on else self._sent_away.add)(address)
        self.osc.vouched.pop(address, None)
        paired = self.osc.paired - {address} | ({address} if on else set())
        self.osc.paired = set(sorted(paired)[:MOST_PAIRED])
        self.studio.keep_paired(sorted(self.osc.paired))
        return True

    def vouch(self, address):
        """Somebody at this address is signed in to the controls. So its faders are welcome as well."""
        if self.osc is not None and address not in self._sent_away:
            self.osc.vouch(address, time.monotonic())

    # -- for OSC ----------------------------------------------------------------------------
    def _parameters(self):
        """What there is to move: (path, kind, label, get, set, low, high, choices, unit)."""
        studio, clock = self.studio, self.clock

        def press(path, label, act):
            return path, "trigger", label, lambda: None, lambda _value: act()

        yield press("/sync/tap", "Tap", self.tap)
        yield press("/sync/downbeat", "Bar begins", clock.downbeat)
        yield press("/sync/earlier", "Earlier", lambda: self.nudge(STEP))
        yield press("/sync/later", "Later", lambda: self.nudge(-STEP))
        yield press("/sync/half", "Half", lambda: self.double(0.5))
        yield press("/sync/double", "Double", lambda: self.double(2))
        yield "/sync/offset", "int", "Offset", lambda: studio.sync_offset, lambda value: studio.apply({"sync_offset": value}), -500, 500, (), " ms"
        yield "/sync/tempo", "float", "Tempo", lambda: clock.tempo and round(clock.tempo, 1), self.hold, 40.0, 240.0, (), " BPM"
        yield "/sync/source", "choice", "Beat from", lambda: studio.sync_source, lambda value: studio.apply({"sync_source": value}), 0, 1, ("auto", *KINDS)

    def _news(self):
        """What there is to see of the beat: {address: value}."""
        clock, track = self.clock, self.clock.track
        beat, part = divmod(clock.bar_position, 1)
        known = clock.tempo is not None
        lights = {f"/sync/beat/{number + 1}": float(known and beat == number and part < 0.5) for number in range(clock.bar_beats)}
        return {
            **lights, "/sync/beat": int(beat) + 1 if known else 0, "/sync/bpm": f"{clock.tempo:.1f}" if known else "–",
            "/sync/now": KINDS[clock.source].title if clock.source else "No beat", "/sync/track": " – ".join(filter(None, reversed(track))) if track else "",
        }

    def status(self):
        """For the page. With the place of the beat and the tempo it can count on by itself."""
        clock, track = self.clock, self.clock.track
        return {
            "tempo": clock.tempo and round(clock.tempo, 2), "place": round(clock.bar_position, 3), "bar_beats": clock.bar_beats, "source": clock.source,
            "title": KINDS[clock.source].title if clock.source else "", "track": track._asdict() if track else None, "sources": clock.sources,
            "kinds": [{"name": name, "title": kind.title} for name, kind in KINDS.items()], "osc": self.osc.status() if self.osc else None,
        }

    def close(self):
        self._over.set()
        self.loop.stop()
