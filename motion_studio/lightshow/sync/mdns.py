"""Tells the network which services the studio has, so that programs find it without an address.

This is multicast DNS with service discovery (RFC 6762 and 6763), also known as
Bonjour or Zeroconf, as far as it is needed to be found. It works beside the
avahi of Raspberry Pi OS and needs no settings there.
"""

import logging
import socket
import struct

from .network import ear, join, messages, networks

log = logging.getLogger(__name__)

GROUP, PORT = "224.0.0.251", 5353
A, PTR, TXT, SRV, ANY = 1, 12, 16, 33, 255
IN, OURS = 1, 0x8001            # ours: this answer replaces older ones
LIFE = 120                      # seconds for which others may remember an answer
LOOK = 5.0                      # seconds between two looks for new networks
AGAIN = 60.0                    # seconds between two announcements that nobody has asked for
ALL = "_services._dns-sd._udp.local"


def pack_name(name):
    out = b""
    for part in name:
        raw = part.encode()[:63]
        out += bytes((len(raw),)) + raw
    return out + b"\0"


def _name(message, at):
    """The name at a place, and the place behind it."""
    parts, end = [], None
    for _ in range(64):  # a name may point to another one, also to itself
        size = message[at]
        if size >= 0xC0:
            end = end or at + 2
            at = (size & 0x3F) << 8 | message[at + 1]
        elif size:
            parts.append(message[at + 1:at + 1 + size].decode("utf-8", "replace").lower())
            at += 1 + size
        else:
            return ".".join(parts), end or at + 1
    raise ValueError("a name without an end")


def questions(message):
    """What somebody wants to know, as (name, kind, whether only the asker needs the answer)."""
    if len(message) < 12:
        return []
    _, flags, count = struct.unpack_from("!3H", message)
    if flags & 0x8000 or count > 32:
        return []
    at, asked = 12, []
    try:
        for _ in range(count):
            name, at = _name(message, at)
            kind, klass = struct.unpack_from("!2H", message, at)
            at += 4
            asked.append((name, kind, bool(klass & 0x8000)))
    except (IndexError, struct.error, ValueError):
        pass
    return asked


class Announcer:
    """A member of the loop. ``services`` maps a type such as "_osc._udp" to a port."""

    def __init__(self, loop, host, title):
        self.loop, self.host, self.title = loop, host, title
        self.services, self._told = {}, {}
        self._socket, self._joined, self._looked, self._due = None, {}, -LOOK, 0.0

    def tick(self, now):
        if self._socket is None:
            if not self.services or now - self._looked < LOOK:
                return
            self._looked = now
            self._socket = ear(PORT)
            self._socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
            self.loop.listen(self._socket, self._answer)
            now += LOOK
        if now - self._looked >= LOOK:
            self._looked = now
            here = {network.address: network for network in networks()}
            fresh = {address: network for address, network in here.items() if address in self._joined or join(self._socket, GROUP, network)}
            if fresh.keys() - self._joined.keys():
                self._due = 0.0
            self._joined = fresh
        gone = {kind: port for kind, port in self._told.items() if self.services.get(kind) != port}
        if gone:
            self._tell(gone, life=0)
        if gone or self.services != self._told or now >= self._due:
            # Twice in a row, because messages get lost, and then only now and then.
            self._due = now + (1.0 if self.services != self._told else AGAIN)
            self._told = dict(self.services)
            self._tell(self._told)

    def _records(self, services, address, life):
        host = (self.host, "local")
        for kind, port in services.items():
            where = *kind.split("."), "local"
            instance = self.title, *where
            yield pack_name(where), PTR, IN, pack_name(instance)
            yield pack_name(instance), SRV, OURS, struct.pack("!3H", 0, 0, port) + pack_name(host)
            yield pack_name(instance), TXT, OURS, b"\0"
        if services and life:
            yield pack_name(host), A, OURS, socket.inet_aton(address)

    def message(self, services, address, life=LIFE):
        records = [name + struct.pack("!2HIH", kind, klass, life, len(data)) + data for name, kind, klass, data in self._records(services, address, life)]
        return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)

    def _tell(self, services, life=LIFE):
        for network in self._joined.values():
            try:
                self._socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(network.address))
                self._socket.sendto(self.message(services, network.address, life), (GROUP, PORT))
            except OSError as error:
                log.debug("cannot announce at %s: %s", network.address, error)

    def _own(self, sender):
        """The own address in the network of somebody."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as asking:
            asking.connect((sender, PORT))
            return asking.getsockname()[0]

    def _answer(self):
        for message, (sender, port) in messages(self._socket):
            wanted, alone, everything = {}, port != PORT, False
            for name, kind, single in questions(message):
                alone |= single
                everything |= name == ALL and kind in (PTR, ANY) and bool(self.services)
                for service, number in self.services.items():
                    if name in (f"{service}.local", f"{self.title}.{service}.local".lower()) or name == f"{self.host}.local".lower() and kind in (A, ANY):
                        wanted[service] = number
            if everything:
                where = pack_name(ALL.split("."))
                records = [where + struct.pack("!2HIH", PTR, IN, LIFE, len(name)) + name for name in (pack_name((*kind.split("."), "local")) for kind in self.services)]
                self._send(struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records), sender, port, alone)
            if wanted:
                self._send(self.message(wanted, self._own(sender)), sender, port, alone, message[:2] if port != PORT else b"")

    def _send(self, message, sender, port, alone, number=b""):
        message = number + message[len(number):]
        try:
            self._socket.sendto(message, (sender, port) if alone else (GROUP, PORT))
        except OSError as error:
            log.debug("cannot answer %s: %s", sender, error)

    def close(self):
        if self._socket is not None:
            if self._told:
                self._tell(self._told, life=0)
            self.loop.forget(self._socket)
            self._socket = None
