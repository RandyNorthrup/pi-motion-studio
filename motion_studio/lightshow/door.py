"""OSC over TCP, for apps that call the studio.

TouchOSC offers UDP, "TCP Client" and "TCP Server", and nobody should have to know
which of them is right. This is the other end of "TCP Client", on the same port as
UDP. Who may take part is the same for both, see osc.py. A browser that knocks here
is led to the controls.
"""

from collections import Counter
import logging
import socket
import time

from .osc import PORT
from .wire import WAITING, Framing

log = logging.getLogger(__name__)

SERVICE = "_osc._tcp"
MOST, MOST_EACH = 16, 3                 # connections in all, and of one device
PATIENCE = 20.0                         # seconds until a connection that says nothing at all is over
AGAIN = 5.0                             # seconds between two attempts to open the port
BROWSER = b"GET ", b"HEAD", b"POST"


class _Caller:
    """A connection of a device."""

    def __init__(self, sock, address, now):
        self.sock, self.address, self.since = sock, address, now
        self.framing, self.waiting = Framing(), b""

    def tell(self, packet):
        if self.framing.slip is not None and len(self.waiting) < WAITING:
            self.waiting += self.framing.wrap(packet)


class Door:
    """A member of the loop. ``osc`` is the server that gets the messages. ``page`` gives the address of the controls for a device that has used this one."""

    def __init__(self, loop, osc, page, *, port=PORT):
        self.loop, self.osc, self.page, self.port = loop, osc, page, port
        self.callers = []
        self._socket, self._tried = None, -AGAIN

    def tick(self, now):
        if self.osc.mode == "off":
            self.close()
            return
        if self._socket is None and now - self._tried >= AGAIN:
            self._tried = now
            self._open()
        for caller in list(self.callers):
            if caller.framing.slip is None and now - caller.since > PATIENCE:
                self._leave(caller)
            elif caller.waiting:
                self._flush(caller)

    def close(self):
        for caller in list(self.callers):
            self._leave(caller)
        if self._socket is not None:
            self.osc.announcer.services.pop(SERVICE, None)
            self.loop.forget(self._socket)
            self._socket, self._tried = None, -AGAIN

    def _open(self):
        fresh = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            fresh.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # so that it opens again at once after a restart
            fresh.bind(("0.0.0.0", self.port))
            fresh.listen(8)
        except OSError as error:
            log.warning("no OSC over TCP: %s", error)
            fresh.close()
            return
        self._socket, self.port = fresh, fresh.getsockname()[1]
        self.loop.listen(fresh, self._answer)
        self.osc.announcer.services[SERVICE] = self.port

    def _answer(self):
        try:
            sock, (address, _) = self._socket.accept()
        except OSError:
            return      # it has gone already
        if len(self.callers) >= MOST or Counter(caller.address for caller in self.callers)[address] >= MOST_EACH:
            sock.close()
            return
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)      # a fader should not wait for the next one
        caller = _Caller(sock, address, time.monotonic())
        self.callers.append(caller)
        self.loop.listen(sock, lambda: self._hear(caller))

    def _hear(self, caller):
        try:
            data = caller.sock.recv(1 << 16)
            if not data:
                raise ConnectionError("it has been closed")
            if caller.framing.slip is None and data.startswith(BROWSER):
                self._lead(caller)
                return
            packets = caller.framing.take(data)
        except BlockingIOError:
            return
        except (OSError, ValueError) as error:
            log.debug("OSC from %s: %s", caller.address, error)
            self._leave(caller)
            return
        if caller.address not in self.osc.streams:
            self.osc.join(caller.address, caller.tell)
        now = time.monotonic()
        for packet in packets:
            self.osc.read(packet, caller.address, None, now)

    def _lead(self, caller):
        """Somebody has entered this port in a browser."""
        target = self.page(caller.sock.getsockname()[0])
        try:
            caller.sock.send(f"HTTP/1.1 302 Found\r\nLocation: {target}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        except OSError:
            pass
        self._leave(caller)

    def _leave(self, caller):
        self.callers.remove(caller)
        self.loop.forget(caller.sock)
        self.osc.part(caller.address, caller.tell)

    def _flush(self, caller):
        try:
            caller.waiting = caller.waiting[caller.sock.send(caller.waiting):]
        except BlockingIOError:
            pass
        except OSError:
            self._leave(caller)
