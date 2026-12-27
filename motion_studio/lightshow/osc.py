"""Open Sound Control: faders and buttons of TouchOSC, of light desks and of music programs move the show.

The first part packs and unpacks messages as in the specification 1.0
(https://opensoundcontrol.stanford.edu/spec-1_0.html). The second part is a
server for the table of parameters. It also tells everybody who takes part when
something changes, so that their faders follow.

OSC has no passwords. So only devices that have been let in may change something,
unless somebody opens it for the whole network or switches it off. A device at a
cable, one that is paired by Bluetooth, and one whose browser is signed in to the
controls need no other permission.
"""

from functools import lru_cache
import logging
import math
import re
import socket
import struct
import time

from ..auth import load_wifi_info
from .sync.network import messages, networks

log = logging.getLogger(__name__)

SERVICE, PORT, BACK_PORT = "_osc._udp", 8000, 9000
DEEPEST, MOST_PARTS, LONGEST = 4, 256, 8192   # bundles in bundles, messages in a packet, bytes of a packet
NOW = 1                         # the time tag for "at once"


# -- packing ---------------------------------------------------------------------------------
def _text(value):
    raw = value.encode().split(b"\0")[0] + b"\0"
    return raw + bytes(-len(raw) % 4)


def message(address, *values):
    """One message. Whole numbers, fractions, True, False, None, text and bytes are possible."""
    types, body = ",", b""
    for value in values:
        if value is None or isinstance(value, bool):
            types += "N" if value is None else "T" if value else "F"
        elif isinstance(value, int):
            small = -2**31 <= value < 2**31
            types += "i" if small else "h"
            body += struct.pack("!i" if small else "!q", value)
        elif isinstance(value, float):
            types += "f"
            body += struct.pack("!f", value)
        elif isinstance(value, str):
            types += "s"
            body += _text(value)
        else:
            types += "b"
            body += struct.pack("!i", len(value)) + bytes(value) + bytes(-len(value) % 4)
    return _text(address) + _text(types) + body


def bundles(parts, size=1400):
    """Put messages together, so that each bundle fits into one packet of a usual network."""
    head = b"#bundle\0" + struct.pack("!Q", NOW)
    packet = head
    for part in parts:
        if len(packet) + 4 + len(part) > size and packet != head:
            yield packet
            packet = head
        packet += struct.pack("!i", len(part)) + part
    if packet != head:
        yield packet


# -- unpacking ---------------------------------------------------------------------------------
NUMBERS = {"i": "!i", "f": "!f", "h": "!q", "d": "!d", "t": "!Q", "r": "!I", "m": "!I"}
CONSTANTS = {"T": True, "F": False, "N": None, "I": 1}


def _read_text(packet, at, end):
    stop = packet.find(b"\0", at, end)
    if stop < 0:
        raise ValueError("a text without an end")
    after = stop + 4 - (stop - at) % 4
    if after > end or any(packet[stop:after]):
        raise ValueError("a text that is not padded")
    return packet[at:stop].decode("utf-8", "replace"), after


def _read_values(packet, at, end, types):
    values, lists = [], []
    for kind in types:
        if kind in NUMBERS:
            size = struct.calcsize(NUMBERS[kind])
            if at + size > end:
                raise ValueError("a number is missing")
            values.append(struct.unpack_from(NUMBERS[kind], packet, at)[0])
            at += size
        elif kind in CONSTANTS:
            values.append(CONSTANTS[kind])
        elif kind in "sS":
            value, at = _read_text(packet, at, end)
            values.append(value)
        elif kind == "c":
            values.append(chr(packet[at + 3]) if at + 4 <= end else "")
            at += 4
        elif kind == "b":
            size = struct.unpack_from("!i", packet, at)[0] if at + 4 <= end else -1
            if size < 0 or at + 4 + size > end:
                raise ValueError("bytes are missing")
            values.append(bytes(packet[at + 4:at + 4 + size]))
            at += 4 + size + -size % 4
        elif kind == "[" and len(lists) < DEEPEST:
            lists.append(values)
            values = []
        elif kind == "]" and lists:
            lists[-1].append(values)
            values = lists.pop()
        else:
            raise ValueError(f"an unknown type {kind!r}")
    if at > end or lists:
        raise ValueError("something is missing")
    return values


def _unpack(packet, at, end, found, depth):
    if len(found) >= MOST_PARTS or (end - at) % 4 or at >= end:
        raise ValueError("too many messages, or half of one")
    if packet[at:at + 8] == b"#bundle\0":
        if depth >= DEEPEST or at + 16 > end:
            raise ValueError("bundles in bundles in bundles, or half of one")
        at += 16  # the time does not matter: whoever plays wants to see it at once
        while at < end:
            size, = struct.unpack_from("!i", packet, at)
            at += 4
            if not 0 < size <= end - at:
                raise ValueError("a message that is longer than its bundle")
            _unpack(packet, at, at + size, found, depth + 1)
            at += size
        return
    address, at = _read_text(packet, at, end)
    if not address.startswith("/"):
        raise ValueError("not an address")
    types, at = _read_text(packet, at, end) if at < end else (",", at)  # very old programs leave out the types
    if not types.startswith(","):
        raise ValueError("no types")
    found.append((address, _read_values(packet, at, end, types[1:])))


def unpack(packet):
    """[(address, [values])] of a packet. Raises ValueError for anything that does not follow the rules."""
    if len(packet) > LONGEST:
        raise ValueError("too long")
    found = []
    try:
        _unpack(packet, 0, len(packet), found, 0)
    except struct.error as error:
        raise ValueError("too short") from error
    return found


SPECIAL = re.compile(r"[?*\[\]{}]")


@lru_cache(256)
def pattern(address):
    """A regular expression for an address with ``?``, ``*``, ``[a-c]``, ``[!a-c]`` or ``{one,two}``."""
    if len(address) > 200:
        raise ValueError("too long")
    out, at = "", 0
    for part in address.split("/"):
        if re.sub(r"\*+", "*", part).count("*") > 3:  # more of them would only cost time
            raise ValueError("too many stars")
    address = re.sub(r"\*+", "*", address)
    while at < len(address):
        sign, end = address[at], at + 1
        if sign in "[{":
            end = address.find("]" if sign == "[" else "}", at) + 1
            inside = address[at + 1:end - 1]
            if not inside or SPECIAL.search(inside) or "/" in inside:
                raise ValueError("a bracket without an end")
            if sign == "{":
                out += f"(?:{'|'.join(map(re.escape, inside.split(',')))})"
            else:
                no, inside = ("^/", inside[1:]) if inside[0] == "!" else ("", inside)
                out += f"[{no}{re.sub(r'([^-])', lambda one: re.escape(one[0]), inside)}]"
        elif sign in "]}":
            raise ValueError("a bracket without a beginning")
        else:
            out += "[^/]" if sign == "?" else "[^/]*" if sign == "*" else re.escape(sign)
        at = end
    try:
        return re.compile(out)
    except re.error as error:
        raise ValueError(str(error)) from error


# -- the server ----------------------------------------------------------------------------------
FORGET = 300.0                  # seconds without a word until a device gets no more news
QUIET = 0.3                     # seconds after a touch in which the device does not hear its own fader
OFTEN, SLOWLY = 0.1, 1.0        # seconds between two looks for changed values, and for changed names
AGAIN = 6                       # values that are sent once more each time, because messages get lost
AT_ONCE = 8000                  # bytes for one device in one go. A phone drops what does not fit into its line.
MOST_CLIENTS, MOST_ASKING, ASKING = 16, 8, 60.0
TRUST = 3600.0                  # seconds after its last look at the controls in which a device may begin with OSC
PER_SECOND, BURST = 400, 800    # messages of one device
# A layout that says hello every two seconds knows whether the studio is there. With 1 it is new and wants to know everything.
HELLO, ALIVE, ASK = "/hello", "/studio/alive", "/studio/ask"
BEAT = 1.0                      # seconds between two signs of life
PLACES = 2.0                    # seconds between two looks for the addresses of this computer


class _Client:
    """A device that takes part."""

    def __init__(self, address, now):
        self.address, self.ports, self.seen = address, {BACK_PORT}, now
        self.left, self.refilled = BURST, now
        self.pending, self.touched, self.turn, self.alive = set(), {}, 0, -BEAT
        self.tell = None                # how to reach it, if that is not a port in the network

    def may(self, now):
        """Whether one more message is fine."""
        self.left = min(BURST, self.left + (now - self.refilled) * PER_SECOND)
        self.refilled = now
        if self.left < 1:
            return False
        self.left -= 1
        return True


def spoken(parameter, value):
    """A value for people."""
    if parameter.kind == "float":
        return f"{value * 100:.0f}%" if (parameter.low, parameter.high) in ((0, 1), (-1, 1)) else f"{value:.1f}{parameter.unit}"
    return f"{value}{parameter.unit}" if parameter.kind != "choice" else value.capitalize()


class Osc:
    """A member of the loop. ``registry`` is the table of parameters.

    ``news`` has (function, seconds) for what can only be seen: a function gives {address: value}, and is asked again after so many seconds.
    If it gives the very same thing again, nothing has changed. ``tablets`` hears about the fingers on a picture of the projection first, see tablets.py.
    """

    def __init__(self, loop, registry, announcer, *, mode="off", paired=(), port=PORT, news=(), tablets=None):
        self.loop, self.registry, self.announcer, self.news = loop, registry, announcer, [[look, every, 0.0, None] for look, every in news]
        self.mode, self.paired, self.port, self.tablets = mode, set(paired), port, tablets
        self.clients, self.asking, self.wired = {}, {}, {}      # wired: {name: how to tell it something} of what is at a cable
        self.streams = {}                                       # {address: how to tell it something} of devices that have called, see door.py
        self.welcome, self.vouched, self.near = lambda _address: None, {}, ""      # welcome: called with a new device that needs no question. vouched: {address: until when}. near: how addresses over Bluetooth begin
        self._socket, self._usual_port, self._tried, self._problem = None, port, -60.0, ""
        self._stamp, self._due, self._names_due = 0, 0.0, 0.0
        self._values, self._names, self._told, self._answered = {}, {}, {}, {}
        self._said = {}                 # {address: (its value, the messages that tell it)}
        self._places = -PLACES, [], ""  # see _where, and when that was
        self._again = [], -1            # everything that there is to tell, and how many news it was made of

    # -- on and off ------------------------------------------------------------------------
    def tick(self, now):
        if self.mode == "off":
            self.close()
            return
        if self._socket is None:
            if now - self._tried < 5:
                return
            self._tried = now
            self._open()
        for address in [address for address, client in self.clients.items() if client.tell is None and now - client.seen > FORGET or not self._allowed(address)]:
            del self.clients[address]
        self.asking = {address: when for address, when in self.asking.items() if now - when < ASKING and address not in self.paired and self.mode == "paired"}
        if self.tablets is not None:
            self.tablets.forget(self.clients)
            self.tablets.tick(now)
        self._feed_back(now)

    def _open(self):
        for port in (self._usual_port, 0):
            fresh = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                fresh.bind(("0.0.0.0", port))
            except OSError as error:
                self._problem = str(error)
                fresh.close()
                continue
            self._socket, self.port, self._problem = fresh, fresh.getsockname()[1], ""
            self.loop.listen(fresh, self._hear)
            self.announcer.services[SERVICE] = self.port
            log.info("OSC on port %d", self.port)
            return

    def close(self):
        if self._socket is not None:
            self.announcer.services.pop(SERVICE, None)
            self.loop.forget(self._socket)
            self._socket, self._tried = None, -60.0
            self.clients, self.asking = {}, {}

    def _allowed(self, address):
        return self.mode == "open" or self.mode == "paired" and (address in self.paired or address in self.wired)

    def vouch(self, address, now):
        """Somebody uses the controls from there, with the password."""
        self.vouched[address] = now + TRUST

    def _is_known(self, address, now):
        return self.vouched.get(address, 0.0) > now or bool(self.near) and address.startswith(self.near)

    # -- over TCP ------------------------------------------------------------------------------
    def join(self, address, tell):
        """A device in the network has called, and is told everything that way. It has to be let in like any other."""
        self.streams[address] = tell
        if address in self.clients:
            self.clients[address].tell = tell

    def part(self, address, tell):
        if self.streams.get(address) == tell:
            del self.streams[address]
            self.clients.pop(address, None)

    # -- at a cable ----------------------------------------------------------------------------
    def plug(self, name, tell):
        """A device at a cable. Whoever plugs it in is in the room, so nobody has to let it in."""
        self.wired[name] = tell

    def unplug(self, name):
        self.wired.pop(name, None)
        self.clients.pop(name, None)

    # -- hearing -------------------------------------------------------------------------------
    def _hear(self):
        for packet, (sender, port) in messages(self._socket, size=LONGEST + 1):
            self.read(packet, sender, port, time.monotonic())

    def read(self, packet, sender, port, now):
        """A packet from somewhere."""
        if not self._allowed(sender) and self.mode == "paired" and self._is_known(sender, now):
            log.info("OSC: %s may take part", sender)
            self.paired.add(sender)
            self.welcome(sender)
        if not self._allowed(sender):
            if self.mode == "paired" and (sender in self.asking or len(self.asking) < MOST_ASKING):
                self.asking[sender] = now
                self._answer(packet, sender, port, now)
            return
        client = self.clients.get(sender)
        if client is None:
            if len(self.clients) >= MOST_CLIENTS:
                return
            client = self.clients[sender] = _Client(sender, now)
            client.tell = self.wired.get(sender) or self.streams.get(sender)
            self._everything(client)
        client.seen = now
        try:
            found = unpack(packet)
        except ValueError as error:
            log.debug("OSC from %s: %s", sender, error)
            return
        if client.tell is None and port not in client.ports:
            if len(client.ports) >= 4:
                client.ports = {BACK_PORT}
            client.ports.add(port)
        for address, values in found:
            if client.may(now):
                self._do(client, address, values, now)

    def _answer(self, packet, sender, port, now):
        """Tell a layout that somebody has to let it in. Never more than it has sent, so that nobody can misuse this."""
        self._answered = {address: when for address, when in self._answered.items() if now - when < BEAT}
        if packet.startswith(_text(HELLO)) and sender not in self._answered:
            self._answered[sender] = now
            if sender in self.streams:
                self.streams[sender](message(ASK, 1))
            else:
                self._send(message(ASK, 1), sender, {port, BACK_PORT})

    def _send(self, packet, address, ports):
        for port in ports:
            try:
                self._socket.sendto(packet, (address, port))
            except OSError:
                pass  # the network is full or gone. All of it comes again later.

    def _do(self, client, address, values, now):
        if address == HELLO:
            client.alive = -BEAT
            if values and values[0]:
                self._everything(client)
            return
        if address == "/feedback/port":
            if values and type(values[0]) is int and 1024 <= values[0] < 65536:
                client.ports.add(values[0])
                self._everything(client)
            return
        answers = self.tablets.hear(client.address, address, values, now) if self.tablets is not None else None
        if answers is not None:
            self._tell(client, [message(*answer) for answer in answers])
            return
        for parameter, value in self._meant(address, values):
            path = parameter.path
            if value is None and parameter.kind != "trigger":   # a question
                client.touched.pop(path, None)
                client.pending.add(path)
                continue
            try:
                self.registry.set(path, 1 if value is None else value)
            except (KeyError, TypeError, ValueError) as error:
                log.debug("OSC from %s: %s", client.address, error)
                continue
            if parameter.kind != "trigger":
                client.touched[path] = now
                client.pending.add(path)

    def _meant(self, address, values):
        """The parameters of an address, each with its new value."""
        value = next((value for value in values if isinstance(value, (bool, int, float, str))), None)
        if isinstance(value, float) and not math.isfinite(value):
            return
        found = [self.registry.get(address)]
        if SPECIAL.search(address):
            try:
                wanted = pattern(address)
            except ValueError:
                return
            found = [parameter for parameter in self.registry if wanted.fullmatch(parameter.path)]
        elif found[0] is None:  # one button for each choice
            path, _, option = address.rpartition("/")
            found = [self.registry.get(path)]
            if found[0] is None or found[0].kind != "choice" or option not in found[0].choices or isinstance(value, str):
                return
            value = option if value else None   # a button that is let go goes dark, and has to learn whether it should be lit
        for parameter in found:
            yield parameter, value

    # -- telling ---------------------------------------------------------------------------------
    def _everything(self, client):
        client.pending = {parameter.path for parameter in self.registry if parameter.kind != "trigger"} | set(self._names) | set(self._told)

    def _feed_back(self, now):
        if not self.clients:
            return
        fresh = set()
        for one in self.news:
            look, every, due, before = one
            if now >= due:
                one[2], one[3] = now + every, (seen := look())
                if seen is before:
                    continue
                fresh |= {address for address, value in seen.items() if self._told.get(address) != value}
                self._told.update(seen)
        if now >= self._due:
            self._due = now + OFTEN
            self._stamp, changed = self.registry.changed(self._stamp)
            fresh |= changed.keys()
            if changed:
                self._values.update(changed)
                self._again = [], -1
        if now >= self._names_due:
            self._names_due = now + SLOWLY
            names = {f"{parameter.path}/label": parameter.label for parameter in self.registry if parameter.named}
            fresh |= {address for address, name in names.items() if self._names.get(address) != name}
            self._names = names
        everything, made_of = self._again
        if made_of != len(self._told):
            everything = [*(path for path, value in self._values.items() if value is not None), *self._names, *self._told]
            self._again = everything, len(self._told)
        for client in self.clients.values():
            client.pending |= fresh
            if everything and client.pending <= fresh:      # nothing else to do
                client.pending.update(everything[(client.turn + number) % len(everything)] for number in range(AGAIN))
                client.turn += AGAIN
            parts, room = [], AT_ONCE
            for path in sorted(client.pending, key=lambda path: (path not in fresh, path)):     # what has changed now comes first
                if room > 0 and now - client.touched.get(path, -1e9) >= QUIET:
                    client.pending.discard(path)
                    parts += (told := self._messages(path))
                    room -= sum(map(len, told))
            if now - client.alive >= BEAT:
                client.alive = now
                parts.append(message(ALIVE, 1))
            self._tell(client, parts)

    def _tell(self, client, parts):
        for packet in bundles(parts):
            if client.tell is not None:
                client.tell(packet)
            else:
                self._send(packet, client.address, client.ports)

    def _messages(self, path):
        """The same as a list, and made only once for a value: everything is sent again and again, because messages get lost."""
        value = self._told.get(path, self._names.get(path, self._values.get(path)))
        before, parts = self._said.get(path, (None, None))
        if parts is None or type(value) is not type(before) or value != before:
            parts = list(self._parts(path))
            self._said[path] = value, parts
        return parts

    def _parts(self, path):
        """The messages that tell about one address."""
        if path in self._told or path in self._names:
            value = self._told.get(path, self._names.get(path))
            yield message(path, *(value if isinstance(value, tuple) else (value,)))
            return
        parameter, value = self.registry.get(path), self._values.get(path)
        if parameter is None or value is None:
            return
        yield message(path, float(value) if parameter.kind in ("float", "bool") else value)
        if parameter.kind == "choice":
            for option in parameter.choices:
                yield message(f"{path}/{option}", float(option == value))
        if parameter.kind != "bool" and parameter.text:
            yield message(f"{path}/text", spoken(parameter, value))

    def _where(self):
        """The addresses of this computer, and the one over Bluetooth if there is one. Every page asks several times a second, and they hardly ever change."""
        if self._socket is None:
            return [], ""
        if time.monotonic() - self._places[0] >= PLACES:
            addresses, bluetooth = [network.address for network in networks()], str(load_wifi_info()["bluetooth"]).removeprefix("http://")
            self._places = time.monotonic(), [address for address in addresses if address != bluetooth], bluetooth if bluetooth in addresses else ""
        return self._places[1:]

    def status(self):
        """For the controls."""
        addresses, bluetooth = self._where()
        return {
            "mode": self.mode, "port": self.port, "addresses": addresses, "bluetooth": bluetooth,
            "devices": sorted(self.clients), "wired": sorted(self.wired), "asking": sorted(set(self.asking) - set(self.paired)), "paired": sorted(self.paired), "problem": self._problem,
        }
