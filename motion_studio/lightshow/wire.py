"""TouchOSC over the USB cable of an iPad or an iPhone, without any network.

In the app, a connection of the type "TCP Server" waits for somebody. ``usbmuxd``, a
part of Debian that also knows when a device is plugged in, leads programs through the
cable to a port of the device. So here the studio is the one who calls. What then goes
back and forth is OSC as over a network.

``usbmuxd`` speaks in property lists, each with its length in front. A socket to it is
for one thing: for news about devices, or for one connection to one of them.
(https://github.com/libimobiledevice/usbmuxd)

An Android phone needs none of this. It becomes a network of its own when somebody
switches on USB tethering.
"""

import errno
import logging
from pathlib import Path
import plistlib
import socket
import struct
import time

from .osc import BACK_PORT, LONGEST

log = logging.getLogger(__name__)

MUX = Path("/var/run/usbmuxd")
HEAD = struct.Struct("<4I")             # length with this head, version, type, tag
VERSION, PLIST = 1, 8
LONGEST_NEWS = 1 << 20
CALL = 3.0                              # seconds between two calls while the app is not open
LOOK = 5.0                              # seconds between two looks for usbmuxd. It starts with the first device
PATIENCE = 10.0                         # seconds until a call without an answer is over
WAITING = 1 << 16                       # bytes that may wait for a slow device. All of it comes again later
END, ESC, IS_END, IS_ESC = b"\xc0", b"\xdb", b"\xdb\xdc", b"\xdb\xdd"
IPHONES, IPAD = {*range(0x1290, 0x1298), 0x129C, 0x12A0, 0x12A8}, {0x129A, 0x129F, *range(0x12A2, 0x12A8), 0x12A9, 0x12AB}


# -- packets in a stream -------------------------------------------------------------------------
class Framing:
    """Finds the packets in a stream. The app offers two ways, and the first byte tells which one it is: the one of OSC 1.1 begins with an END, and in the one of OSC 1.0 each packet has its length in front."""

    def __init__(self):
        self.slip, self._rest = None, b""

    def take(self, data):
        """The packets that are complete. ValueError if it cannot be OSC."""
        self._rest += data
        if self.slip is None and self._rest:
            self.slip = self._rest[:1] == END
        found = self._marked() if self.slip else self._counted()
        if len(self._rest) > 2 * LONGEST:
            raise ValueError("a packet without an end")
        return found

    def _marked(self):
        *whole, self._rest = self._rest.split(END)
        return [part.replace(IS_END, END).replace(IS_ESC, ESC) for part in whole if part]

    def _counted(self):
        found, at = [], 0
        while len(self._rest) - at >= 4:
            size = int.from_bytes(self._rest[at:at + 4], "big")
            if size > LONGEST:
                raise ValueError("a packet that is too long")
            if len(self._rest) - at - 4 < size:
                break
            found.append(self._rest[at + 4:at + 4 + size])
            at += 4 + size
        self._rest = self._rest[at:]
        return found

    def wrap(self, packet):
        """As the other side sends them."""
        return b"".join((END, packet.replace(ESC, IS_ESC).replace(END, IS_END), END)) if self.slip else len(packet).to_bytes(4, "big") + packet


# -- usbmuxd ----------------------------------------------------------------------------------------
def request(what, **more):
    text = plistlib.dumps({"MessageType": what, "ClientVersionString": "motion-studio", "ProgName": "motion-studio", **more})
    return HEAD.pack(HEAD.size + len(text), VERSION, PLIST, 1) + text


def answers(data):
    """The complete property lists at the beginning, and what is left."""
    found = []
    while len(data) >= HEAD.size:
        length, _, kind, _ = HEAD.unpack_from(data)
        if not HEAD.size <= length <= LONGEST_NEWS:
            raise ValueError("this is not usbmuxd")
        if len(data) < length:
            break
        if kind == PLIST:
            try:
                found.append(plistlib.loads(data[HEAD.size:length]))
            except (plistlib.InvalidFileException, ValueError, TypeError, AttributeError) as error:
                raise ValueError(str(error)) from error
            if not isinstance(found[-1], dict):
                raise ValueError("this is not usbmuxd")
        data = data[length:]
    return found, data


def reach(mux):
    """A socket to usbmuxd. It is on this computer, and has nothing to do before it takes a call."""
    fresh = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        fresh.settimeout(0.2)
        fresh.connect(str(mux))
    except OSError:
        fresh.close()
        raise
    return fresh


def called(product):
    return "iPad" if product in IPAD else "iPhone" if product in IPHONES else "Device"


class _Call:
    """A connection to the app on one device."""

    def __init__(self, sock, name, now):
        self.sock, self.name, self.since = sock, name, now
        self.heard, self.waiting, self.framing = b"", b"", None     # there is a framing as soon as the app has answered


class Wire:
    """A member of the loop. ``osc`` is the server that gets the messages."""

    def __init__(self, loop, osc, *, mux=MUX, port=BACK_PORT):
        self.loop, self.osc, self.mux, self.port = loop, osc, Path(mux), port
        self.devices, self.calls = {}, {}           # {number: name} of what is plugged in, and {number: _Call}
        self._news, self._heard, self._looked, self._due = None, b"", -LOOK, {}

    def tick(self, now):
        if self.osc.mode == "off":
            self.close()
            return
        if self._news is None:
            if now - self._looked < LOOK:
                return
            self._looked = now
            self._listen()
        for number, call in list(self.calls.items()):
            if call.framing is None and now - call.since > PATIENCE:
                self._hang_up(number)
            elif call.waiting:
                self._flush(number)
        for number in self.devices.keys() - self.calls.keys():
            if now >= self._due.get(number, 0.0):
                self._due[number] = now + CALL
                self._call(number, now)

    def close(self):
        for number in list(self.calls):
            self._hang_up(number)
        if self._news is not None:
            self.loop.forget(self._news)
            self._news = None
        self.devices, self._due, self._looked = {}, {}, -LOOK

    # -- which devices there are ------------------------------------------------------------------------
    def _open(self, wanted, act):
        """A socket to usbmuxd that has asked for something, or None."""
        try:
            fresh = reach(self.mux)
            fresh.sendall(wanted)
        except OSError as error:
            log.debug("usbmuxd: %s", error)
            return None
        self.loop.listen(fresh, act)
        return fresh

    def _listen(self):
        if self.mux.exists():
            self._heard, self._news = b"", self._open(request("Listen"), self._told)

    def _told(self):
        """Something has been plugged in or pulled out."""
        try:
            data = self._news.recv(1 << 16)
            found, self._heard = answers(self._heard + data) if data else (None, b"")
        except BlockingIOError:
            return
        except (OSError, ValueError) as error:
            log.debug("usbmuxd: %s", error)
            found = None
        if found is None:           # it ends with the last device
            self.close()
            self._looked = time.monotonic()
            return
        for one in found:
            number, about = one.get("DeviceID"), one.get("Properties") or {}
            if one.get("MessageType") == "Attached" and about.get("ConnectionType", "USB") == "USB":
                self.devices[number] = self._name(number, called(about.get("ProductID")))
                self._due.pop(number, None)
            elif one.get("MessageType") == "Detached" and self.devices.pop(number, None):
                self._hang_up(number)

    def _name(self, number, kind):
        others, name, count = {name for other, name in self.devices.items() if other != number}, f"{kind} on the cable", 1
        while name in others:
            count += 1
            name = f"{kind} {count} on the cable"
        return name

    # -- one connection --------------------------------------------------------------------------------
    def _call(self, number, now):
        sock = self._open(request("Connect", DeviceID=number, PortNumber=socket.htons(self.port)), lambda: self._hear(number))
        if sock is not None:
            self.calls[number] = _Call(sock, self.devices[number], now)

    def _hang_up(self, number):
        call = self.calls.pop(number, None)
        if call is not None:
            self.loop.forget(call.sock)
            self.osc.unplug(call.name)

    def _hear(self, number):
        call = self.calls[number]
        try:
            data = call.sock.recv(1 << 16)
            if not data:
                raise ConnectionError("the app has been closed")
            if call.framing is None:
                data = self._answered(call, data)
            packets = call.framing.take(data) if call.framing else ()
        except BlockingIOError:
            return
        except (OSError, ValueError) as error:
            log.debug("%s: %s", call.name, error)
            self._hang_up(number)
            return
        now = time.monotonic()
        for packet in packets:
            self.osc.read(packet, call.name, None, now)

    def _answered(self, call, data):
        """Whether the app takes the call. Returns what it has said already."""
        found, call.heard = answers(call.heard + data)
        if not found:
            return b""
        if found[0].get("Number") != 0:
            raise ConnectionRefusedError("nobody waits for a call there")
        log.info("%s: connected", call.name)
        call.framing, rest, call.heard = Framing(), call.heard, b""
        self.osc.plug(call.name, lambda packet: self._tell(call, packet))
        return rest

    @staticmethod
    def _tell(call, packet):
        """Nothing is told before the app has said something, because until then nobody knows its way to do that."""
        if call.framing.slip is None or len(call.waiting) > WAITING:
            return
        call.waiting += call.framing.wrap(packet)

    def _flush(self, number):
        call = self.calls[number]
        try:
            call.waiting = call.waiting[call.sock.send(call.waiting):]
        except OSError as error:
            if error.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                self._hang_up(number)
