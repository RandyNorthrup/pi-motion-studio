"""Pro DJ Link: the beats of players and mixers from Pioneer DJ and AlphaTheta.

The studio only listens. Players tell the whole network about each of their
beats, and mixers which channels can be heard. More than that, such as titles,
is only for those who take part as a player themselves. There are just a few
places for players, so a show that is under way could be disturbed by that, and
the studio does not do it.

The messages are described at https://djl-analysis.deepsymmetry.org.
"""

from collections import namedtuple
import logging
import time

from .loop import Source
from .network import ear, messages

log = logging.getLogger(__name__)

MAGIC = b"Qspt1WmJOL"
BEATS = 50001                   # the port
ON_AIR, BEAT = 0x03, 0x28
MIXER = 0x21
NORMAL = 0x100000               # the speed without any change
NO_TEMPO = 0xFFFF
TWO_BEATS = 2.3                 # that many beats without news, and the player has stopped

Deck = namedtuple("Deck", "time place tempo title")


def read_beat(message):
    """(number of the player, place in the bar from 0 to 3, tempo, name) of a beat, or None."""
    if len(message) != 0x60 or message[:10] != MAGIC or message[10] != BEAT:
        return None
    speed, tempo, place = int.from_bytes(message[0x54:0x58], "big"), int.from_bytes(message[0x5A:0x5C], "big"), message[0x5C]
    if tempo == NO_TEMPO or not 1 <= place <= 4 or speed > 2 * NORMAL:
        return None
    return message[0x21], place - 1, tempo / 100 * speed / NORMAL, _title(message[0x0B:0x1F])


def read_on_air(message):
    """The numbers of the players that the audience hears, or None."""
    if len(message) < 0x2D or message[:10] != MAGIC or message[10] != ON_AIR:
        return None
    # Mixers with six channels have the last two further back.
    flags = enumerate(message[0x24:0x28], 1), enumerate(message[0x2D:0x2F], 5)
    return {number for part in flags for number, flag in part if flag == 1}


def _title(raw):
    return "".join(c for c in raw.split(b"\0")[0].decode("ascii", "ignore") if c.isprintable()).strip()[:20]


class ProDj(Source):
    name = "prodj"

    def __init__(self, clock, loop, port=BEATS):
        super().__init__(clock, loop)
        self.port, self._socket, self._tried = port, None, -60.0
        self.decks, self.on_air, self._on_air_at, self.deck = {}, set(), -60.0, None

    def tick(self, now):
        if self._socket is None and now - self._tried > 30:
            self._tried = now
            self._socket = ear(self.port)
            self.loop.listen(self._socket, self._hear)

    def _hear(self):
        for message, _ in messages(self._socket):
            self.read(message, time.monotonic())

    def read(self, message, now):
        on_air = read_on_air(message)
        if on_air is not None:
            self.on_air, self._on_air_at = on_air, now
            return
        beat = read_beat(message)
        if beat is None:
            return
        number, place, tempo, title = beat
        if tempo < 20 or len(self.decks) > 32:
            return
        self.decks[number] = Deck(now, place, tempo, title)
        self.deck = self._choose(now)
        if number == self.deck:
            what = "Mixer" if number == MIXER else f"Player {number}"
            self.clock.report(self.name, place, tempo, now=now, bar=True, detail=f"{what}, {title}" if title else what)

    def _choose(self, now):
        """The player to follow: one that is heard. It stays the same one as long as it plays, so that a mix does not make it jump."""
        self.decks = {number: deck for number, deck in self.decks.items() if now - deck.time < TWO_BEATS * 60 / deck.tempo}
        playing = [number for number in self.decks if number != MIXER]
        if now - self._on_air_at < 10:
            playing = [number for number in playing if number in self.on_air] or playing
        if self.deck in playing:
            return self.deck
        return min(playing, default=MIXER)

    def close(self):
        if self._socket is not None:
            self.loop.forget(self._socket)
            self._socket = None
