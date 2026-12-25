"""Music from computers in the network. The Motion Studio Link app sends it, see the folder ``link``.

Everything goes through UDP. Each message begins with MAGIC and one byte that
says what it is:

SEARCH  stamp (8 bytes)                                 "Is there a studio?", to everybody in the network
HELLO   id (16), stamp (8), name                        "This is my computer", about once a second
HERE    state (1), stamp (8), id of the studio (16), name of the studio, the answer to both
SOUND   id (16), number (4, big endian), samples        44100 a second, two sides, 16 bits, little endian
CLOCK   id (16), stamp (8), number (4), flags (1)       a tick of MIDI clock, 24 for each beat. The stamp is in microseconds, the number counts from the
                                                        start of the song. Flags: 1 the start is known, 2 the song has been stopped

A computer finds the studio without any settings, also if there is only a cable
between the two: it asks on every network it has, and IPv6 gives both ends an
address by themselves. It sends no sound before somebody has chosen it.
"""

import contextlib
import logging
import secrets
import selectors
import socket
import struct
import threading
import time

from .sources import Input

log = logging.getLogger(__name__)

PORT = 47800
GROUP = "ff02::4d53:544c"       # for everybody on the same cable or Wi-Fi
MAGIC = b"MSL1"
SEARCH, HELLO, HERE, SOUND, CLOCK = range(1, 6)
WAIT, LISTEN, OTHER = range(3)  # for HERE: nobody has chosen this computer yet, it is on, or something else is on
GONE = 4.0                      # seconds without a message until a computer counts as gone
MOST = 8                        # computers at the same time
KEEP = 44100                    # bytes of sound of each, a quarter of a second


class _Computer:
    def __init__(self, name):
        self.name, self.seen, self.heard = name, 0.0, 0.0
        self.number, self.sound = -1, bytearray()


def _name(raw):
    text = "".join(c for c in raw[:64].decode("utf-8", "ignore") if c.isprintable()).strip()
    return text[:40] or "Computer"


class Link(threading.Thread):
    """Listens for computers. ``chosen`` is the id of the one that is on."""

    def __init__(self, *, port=PORT, known=(), identity=None):
        super().__init__(daemon=True, name="link")
        self.port, self.known, self.chosen = port, known, ""  # ``known`` are the ids that have been chosen before
        self.identity, self.title = identity or secrets.token_bytes(16), f"Motion Studio ({socket.gethostname()})"
        self._computers, self._lock, self._running = {}, threading.Lock(), True
        self.ticks = None               # called for each tick: (id, name, stamp, number, flags, now)
        self._sockets, self._joined = [], set()
        self._open()

    @property
    def ready(self):
        return bool(self._sockets)

    def _open(self):
        for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
            try:
                ear = socket.socket(family, socket.SOCK_DGRAM)
                if family == socket.AF_INET6:
                    ear.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                ear.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
                ear.bind((address, self.port))
                ear.setblocking(False)
            except OSError as error:
                log.warning("cannot listen for computers with %s: %s", family.name, error)
            else:
                self._sockets.append(ear)
                self.port = ear.getsockname()[1]

    def _join(self):
        """Take part in every network, also in those that have come up just now."""
        with contextlib.suppress(OSError):
            here = {number for number, _ in socket.if_nameindex()}
            self._joined &= here
            for ear in self._sockets:
                for number in here - self._joined if ear.family == socket.AF_INET6 else ():
                    with contextlib.suppress(OSError):  # some have no IPv6
                        ear.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_JOIN_GROUP, socket.inet_pton(socket.AF_INET6, GROUP) + struct.pack("@I", number))
                        self._joined.add(number)

    def run(self):
        with selectors.DefaultSelector() as ready:
            for ear in self._sockets:
                ready.register(ear, selectors.EVENT_READ)
            look = 0.0
            while self._running and self._sockets:
                now = time.monotonic()
                if now >= look:
                    look = now + 3.0
                    self._join()
                for key, _ in ready.select(1.0):
                    with contextlib.suppress(OSError):  # an answer that did not arrive
                        while True:
                            message, sender = key.fileobj.recvfrom(4096)
                            self._read(key.fileobj, message, sender)
        for ear in self._sockets:
            ear.close()

    def _read(self, ear, message, sender):
        if len(message) < 13 or message[:4] != MAGIC:
            return
        kind, body, now = message[4], message[5:], time.monotonic()
        if kind == SEARCH:
            self._answer(ear, sender, WAIT, body[:8])
        elif kind == HELLO and len(body) >= 24:
            number, stamp = f"computer:{body[:16].hex()}", body[16:24]
            with self._lock:
                self._computers = {key: one for key, one in self._computers.items() if now - one.seen < GONE}
                if number not in self._computers:
                    if len(self._computers) >= MOST:
                        return
                    self._computers[number] = _Computer(_name(body[24:]))
                computer = self._computers[number]
                computer.seen, computer.name = now, _name(body[24:])
            self._answer(ear, sender, LISTEN if number == self.chosen else OTHER if number in self.known else WAIT, stamp)
        elif kind == SOUND and len(body) > 20:
            computer = self._computers.get(f"computer:{body[:16].hex()}")
            if computer is None:
                return
            number = int.from_bytes(body[16:20], "big")
            with self._lock:
                if -1000 < number - computer.number <= 0:
                    return                      # has been overtaken, and is too late now
                computer.number, computer.heard = number, now
                computer.sound += body[20:20 + (len(body) - 20) // 4 * 4]
                del computer.sound[:-KEEP]

        elif kind == CLOCK and len(body) >= 29:
            number = f"computer:{body[:16].hex()}"
            computer = self._computers.get(number)
            if computer is not None and self.ticks is not None and (number == self.chosen or number in self.known):
                self.ticks(number, computer.name, int.from_bytes(body[16:24], "big"), int.from_bytes(body[24:28], "big"), body[28], now)

    def _answer(self, ear, sender, state, stamp):
        ear.sendto(MAGIC + bytes((HERE, state)) + stamp + self.identity + self.title.encode()[:48], sender)

    def inputs(self):
        """The computers that are there now."""
        now = time.monotonic()
        with self._lock:
            return [Input(number, computer.name, "computer") for number, computer in self._computers.items() if now - computer.seen < GONE]

    def newest(self, number, much, pause):
        """The last ``much`` bytes of sound of a computer, or None if it is silent."""
        computer = self._computers.get(number)
        if computer is None or time.monotonic() - computer.heard > pause:
            return None
        with self._lock:
            return bytes(computer.sound[-much:]) if len(computer.sound) >= much else None

    def close(self):
        self._running = False
