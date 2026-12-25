"""Ableton Link: the common beat of the music programs in a network.

The studio only listens. It hears what the others tell about their session and
asks one of them for the time, because all of them share one clock. It never
announces itself, so nobody sees another participant, and it cannot change the
tempo of anybody.

This is written from the description of the messages in
https://github.com/baylesj/tempo-sync (docs/PROTOCOL.md, Apache 2.0). The
library of Ableton is not used, because its license does not fit this project.
"""

from collections import deque
import logging
import socket
import statistics
import struct
import time

from .loop import Source
from .network import ear, join, messages, networks

log = logging.getLogger(__name__)

GROUP, PORT = "224.76.78.75", 20808
HERE, TIME = b"_asdp_v\x01", b"_link_v\x01"  # how the two sorts of messages begin
ALIVE, RESPONSE, GOODBYE, PING, PONG = 1, 2, 3, 1, 2
LOOK = 5.0                      # seconds between two looks for new networks
QUICK, SLOW = 0.1, 2.0          # seconds between two questions for the time, first and later on
ENOUGH, LATEST = 5, 16          # answers that are needed at least, and that are looked at
SLOWEST_ANSWER = 0.25           # seconds
MOST_PEERS = 64


def entries(data):
    """What follows the head of a message, as {name: value}. Raises ValueError for garbage."""
    found, at = {}, 0
    while at < len(data):
        if len(data) - at < 8:
            raise ValueError("half an entry")
        name, size = struct.unpack_from("!4sI", data, at)
        at += 8
        if size > len(data) - at:
            raise ValueError("an entry that is longer than its message")
        found.setdefault(name, data[at:at + size])
        at += size
    return found


def read_here(message):
    """(type, seconds to live, number of the peer, entries) of a message that somebody is there, or None."""
    if len(message) < 20 or message[:8] != HERE or message[10:12] != b"\0\0":
        return None
    try:
        return message[8], message[9], message[12:20], entries(message[20:])
    except ValueError:
        return None


def ping(now, before):
    """The question for the time. ``now`` is the own time and ``before`` the last time of the other one, both in microseconds."""
    return TIME + bytes((PING,)) + struct.pack("!4sIq", b"__ht", 8, now) + (struct.pack("!4sIq", b"_pgt", 8, before) if before else b"")


def read_pong(message):
    """(session, time of the session, own time at the question) or None."""
    if message[:9] != TIME + bytes((PONG,)):
        return None
    try:
        found = entries(message[9:])
        return found[b"sess"], struct.unpack("!q", found[b"__gt"])[0], struct.unpack("!q", found[b"__ht"])[0]
    except (KeyError, ValueError, struct.error):
        return None


class Timeline:
    """At ``time`` in microseconds the session was at ``beat`` in millionths, and a beat takes ``pace`` microseconds."""

    def __init__(self, raw):
        self.pace, self.beat, self.time = struct.unpack("!3q", raw)
        if not 60e6 / 1000 <= self.pace <= 60e6 / 10:
            raise ValueError("not a tempo")

    def at(self, now):
        return self.beat / 1e6 + (now - self.time) / self.pace


class _Peer:
    def __init__(self):
        self.session, self.timeline, self.address, self.until = b"", None, None, 0.0


class AbletonLink(Source):
    name = "link"

    def __init__(self, clock, loop):
        super().__init__(clock, loop)
        self.peers, self.session = {}, b""
        self._ear = self._mouth = None
        self._looked, self._joined = -60.0, set()
        self._answers, self._asked, self._before = deque(maxlen=LATEST), 0.0, 0

    def tick(self, now):
        if now - self._looked >= LOOK:
            self._looked = now
            if self._ear is None:
                self._mouth = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._mouth.bind(("0.0.0.0", 0))
                self.loop.listen(self._mouth, self._hear_time)
                self._ear = ear(PORT)
                self.loop.listen(self._ear, self._hear_peers)
            here = {network.address: network for network in networks()}
            self._joined = {address for address, network in here.items() if address in self._joined or join(self._ear, GROUP, network)}
        self.think(now)

    def _hear_peers(self):
        for message, (sender, _) in messages(self._ear):
            self.meet(message, sender, time.monotonic())

    def _hear_time(self):
        for message, _ in messages(self._mouth):
            self.learn(message, time.monotonic())

    def meet(self, message, sender, now):
        """Somebody tells that they are there, or that they leave."""
        found = read_here(message)
        if found is None:
            return
        kind, life, number, told = found
        if kind == GOODBYE:
            self.peers.pop(number, None)
        elif kind in (ALIVE, RESPONSE) and (number in self.peers or len(self.peers) < MOST_PEERS):
            try:
                timeline, session = Timeline(told[b"tmln"]), told[b"sess"]
                address, port = struct.unpack("!4sH", told[b"mep4"])
            except (KeyError, ValueError, struct.error):
                return
            if socket.inet_ntoa(address) != sender or len(session) != 8 or not port:
                return  # nobody can make the studio send something to somebody else
            peer = self.peers.setdefault(number, _Peer())
            peer.session, peer.timeline, peer.address, peer.until = session, timeline, (sender, port), now + min(30, max(1, life))

    def think(self, now):
        for number in [number for number, peer in self.peers.items() if peer.until < now]:
            del self.peers[number]
        sessions = [peer.session for peer in self.peers.values()]
        if self.session not in sessions:
            self.session = max(sessions, key=sessions.count, default=b"")
            self._answers.clear()
            self._before = 0
            if not self.session:
                self.clock.gone(self.name)
        if not self.session:
            return
        members = [peer for peer in self.peers.values() if peer.session == self.session]
        if now - self._asked >= (QUICK if len(self._answers) < ENOUGH else SLOW):
            self._asked = now
            try:
                # Each time somebody else, in case one of them does not answer.
                self._mouth.sendto(ping(int(now * 1e6), self._before), members[int(now * 10) % len(members)].address)
            except (OSError, AttributeError) as error:
                log.debug("cannot ask for the time: %s", error)
        if len(self._answers) >= ENOUGH:
            # Whoever has changed the tempo last is further on in the counting.
            timeline = max((peer.timeline for peer in members), key=lambda timeline: timeline.beat)
            apart = statistics.median(answer for answer, _ in sorted(self._answers, key=lambda answer: answer[1])[:ENOUGH])
            count = len(members)
            self.clock.report(self.name, timeline.at(now * 1e6 + apart), 60e6 / timeline.pace, now=now, bar=True, detail=f"{count} program{'s' * (count > 1)}")

    def learn(self, message, now):
        """An answer to the question for the time."""
        found = read_pong(message)
        if found is None:
            return
        session, there, asked = found
        took = now * 1e6 - asked
        if session == self.session and 0 <= took <= SLOWEST_ANSWER * 1e6:
            self._answers.append((there - (asked + took / 2), took))
            self._before = there

    def close(self):
        for sock in (self._ear, self._mouth):
            if sock is not None:
                self.loop.forget(sock)
        self._ear = self._mouth = None
