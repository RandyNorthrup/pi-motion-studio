"""OS2L: beats from VirtualDJ and other programs that support Open Sound to Light.

The studio is a service that the program finds by itself. It connects and sends
a short JSON message with each beat. See http://os2l.org.
"""

import json
import logging
import socket
import time

from .loop import Source

log = logging.getLogger(__name__)

SERVICE, PORT = "_os2l._tcp", 9996
MOST, LONGEST = 4, 4096         # connections, and bytes without a whole message


class Messages:
    """Cuts a stream into JSON objects. There is nothing between them."""

    def __init__(self):
        self._text, self._decoder = "", json.JSONDecoder()

    def add(self, data):
        self._text += data.decode("utf-8", "replace")
        while True:
            start = self._text.find("{")
            if start < 0:
                self._text = ""
                return
            try:
                message, end = self._decoder.raw_decode(self._text, start)
            except (ValueError, RecursionError):
                # Either it is not complete yet, or it never will be.
                self._text = self._text[start:] if len(self._text) - start < LONGEST else ""
                return
            self._text = self._text[end:]
            if isinstance(message, dict):
                yield message


class Os2l(Source):
    name = "os2l"

    def __init__(self, clock, loop, announcer, port=PORT):
        super().__init__(clock, loop)
        self.port, self._announcer = port, announcer
        self._door, self._tried, self._guests = None, -60.0, {}

    def tick(self, now):
        if self._door is None and now - self._tried > 30:
            self._tried = now
            for port in (self.port, 0):  # the usual one, or else any
                door = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    door.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    door.bind(("0.0.0.0", port))
                    door.listen()
                except OSError:
                    door.close()
                    continue
                self._door, self.port = door, door.getsockname()[1]
                self.loop.listen(door, self._welcome)
                self._announcer.services[SERVICE] = self.port
                break

    def _welcome(self):
        guest, address = self._door.accept()
        if len(self._guests) >= MOST:
            self._leave(next(iter(self._guests)))
        guest.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        self._guests[guest] = Messages()
        self.loop.listen(guest, lambda: self._hear(guest))
        log.info("OS2L from %s", address[0])

    def _hear(self, guest):
        try:
            data = guest.recv(8192)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._leave(guest)
            return
        now = time.monotonic()
        for message in self._guests[guest].add(data):
            self.read(message, now)

    def read(self, message, now):
        """A message that has just arrived."""
        beat, tempo = message.get("pos"), message.get("bpm")
        if message.get("evt") == "beat" and all(isinstance(number, (int, float)) and not isinstance(number, bool) for number in (beat, tempo)):
            self.clock.report(self.name, float(beat), float(tempo), now=now, bar=True)

    def _leave(self, guest):
        self._guests.pop(guest, None)
        self.loop.forget(guest)

    def close(self):
        for guest in list(self._guests):
            self._leave(guest)
        if self._door is not None:
            self.loop.forget(self._door)
            self._door = None
