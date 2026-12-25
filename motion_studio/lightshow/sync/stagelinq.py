"""StagelinQ: beats and titles from players and controllers with Engine DJ, such as those of Denon DJ and Numark.

The studio waits until it hears one of them. Only then it announces itself as
the lighting and video programs do, connects, and asks for the beats and a few
facts about the decks. It never sends a command.

The messages are described at https://github.com/chrisle/StageLinq and
https://github.com/icedream/go-stagelinq (both MIT).
"""

import json
import logging
import math
import re
import secrets
import socket
import struct
import time

from .clock import Track
from .loop import Source
from .network import ear, messages, networks

log = logging.getLogger(__name__)

PORT = 51337
MAGIC, HELLO, GOODBYE = b"airD", "DISCOVERER_HOWDY_", "DISCOVERER_EXIT_"
OTHERS = {"SoundSwitch", "Resolume", "OfflineAnalyzer", "JM08", "SSS0"}  # they have nothing to tell
SERVICE, STAMP, SERVICES = 0, 1, 2
VALUE, SUBSCRIBE = 0, 0x7D2
WANTED = "Play", "ExternalMixerVolume", "Track/SongName", "Track/ArtistName"
DECKS = 4
ANNOUNCE, REPEAT = 1.0, 0.25    # seconds between two messages that we are there, to all and to those we are connected with
AWAY, AGAIN = 10.0, 5.0         # seconds without a message until a device has gone, and until the next try to connect
MOST, LONGEST = 8, 65536        # devices, and bytes of a message
LOUDER = 0.25                   # so much louder must another deck be until the clock follows that one


def text(value):
    raw = value.encode("utf-16-be")
    return struct.pack("!I", len(raw)) + raw


def read_text(data, at):
    """The text at a place, and the place behind it."""
    size, = struct.unpack_from("!I", data, at)
    at += 4
    if size > len(data) - at or size > 8192:
        raise ValueError("a text that is longer than its message")
    return bytes(data[at:at + size]).decode("utf-16-be", "replace"), at + size


def hello(token, action, port=0):
    return MAGIC + token + text("motionstudio") + text(action) + text("MotionStudio") + text("1.0.0") + struct.pack("!H", port)


def read_hello(message):
    """(token, action, name of the software, port) of somebody in the network, or None."""
    if len(message) < 38 or message[:4] != MAGIC:
        return None
    try:
        at, parts = 20, []
        for _ in range(4):
            part, at = read_text(message, at)
            parts.append(part)
        port, = struct.unpack_from("!H", message, at)
    except (ValueError, struct.error):
        return None
    return message[4:20], parts[1], parts[2], port


class Line:
    """A connection to a device. ``take`` gets everything that is not used yet and removes what it uses."""

    def __init__(self, loop, address, greeting, take):
        self.loop, self.address, self._greeting, self._take = loop, address, greeting, take
        self.open, self.ready, self._data = True, False, bytearray()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setblocking(False)
        self._socket.connect_ex(address)
        loop.listen(self._socket, self._connected, write=True)

    def _connected(self):
        if self._socket.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
            self.close()
            return
        self.ready = True
        self.loop.change(self._socket, self._hear)
        self.send(self._greeting(self._socket.getsockname()[1]))

    def send(self, data):
        if self.ready and self.open:
            try:
                if self._socket.send(data) < len(data):
                    self.close()  # it has stopped reading
            except OSError:
                self.close()

    def _hear(self):
        try:
            data = self._socket.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        self._data += data
        try:
            self._take(self._data)
        except (ValueError, struct.error) as error:
            log.info("%s sends something strange: %s", self.address[0], error)
            data = b""
        if not data or len(self._data) > 4 * LONGEST:
            self.close()

    def close(self):
        if self.open:
            self.open = False
            self.loop.forget(self._socket)


def frames(data):
    """Cut messages that begin with their length."""
    while len(data) >= 4:
        size, = struct.unpack_from("!I", data)
        if size > LONGEST:
            raise ValueError("a message that is too long")
        if len(data) < 4 + size:
            return
        frame = bytes(data[4:4 + size])
        del data[:4 + size]
        yield frame


def read_beats(frame):
    """[(beat, tempo)] for all decks."""
    count, = struct.unpack_from("!I", frame, 12)
    if count > 16:
        raise ValueError("too many decks")
    return [struct.unpack_from("!d8xd", frame, 16 + 24 * number) for number in range(count)]


def subscription(path):
    message = b"smaa" + struct.pack("!I", SUBSCRIBE) + text(path) + struct.pack("!I", 0)
    return struct.pack("!I", len(message)) + message


def read_value(frame):
    """(path, value) of something that has changed, or None for messages of another kind."""
    if frame[:4] != b"smaa":
        raise ValueError("not a value")
    if struct.unpack_from("!I", frame, 4)[0] != VALUE:
        return None
    path, at = read_text(frame, 8)
    raw, _ = read_text(frame, at)
    try:
        told = json.loads(raw)
    except RecursionError:
        return None
    if not isinstance(told, dict):
        return None
    return path, next((told[key] for key in ("string", "state", "value") if key in told), None)


class Device:
    """One player with its decks."""

    def __init__(self, source, token, address, title):
        self.source, self.token, self.address, self.title = source, token, address, title
        self.heard = self.repeated = time.monotonic()
        self.decks = [{} for _ in range(DECKS)]
        self.lines = {"": Line(source.loop, address, self._greeting, self._services)}

    def _greeting(self, _port):
        return struct.pack("!I", SERVICES) + self.source.token

    def _services(self, data):
        """The list of what the device offers."""
        while len(data) >= 20:
            kind, = struct.unpack_from("!I", data)
            end = 20
            if kind == SERVICE:
                if len(data) < 24:
                    return
                size, = struct.unpack_from("!I", data, 20)
                if size > 512:
                    raise ValueError("the name of a service is too long")
                end = 24 + size + 2
                if len(data) < end:
                    return
                name, at = read_text(data, 20)
                self._offer(name, struct.unpack_from("!H", data, at)[0])
            elif kind == STAMP:
                end = 44
                if len(data) < end:
                    return
            elif kind != SERVICES:
                raise ValueError(f"message {kind}")
            del data[:end]

    def _offer(self, name, port):
        if name not in ("BeatInfo", "StateMap") or not port or name in self.lines and self.lines[name].open:
            return

        def greeting(own_port):
            first = struct.pack("!I", SERVICE) + self.source.token + text(name) + struct.pack("!H", own_port)
            if name == "BeatInfo":
                return first + bytes((0, 0, 0, 4, 0, 0, 0, 0))
            return first + b"".join(subscription(f"/Engine/Deck{number}/{what}") for number in range(1, DECKS + 1) for what in WANTED)

        self.lines[name] = Line(self.source.loop, (self.address[0], port), greeting, self._beats if name == "BeatInfo" else self._values)

    def _beats(self, data):
        last = None
        for frame in frames(data):  # there may be many of them at once, and only the last one is of interest
            last = frame if len(frame) >= 16 else last
        if last is not None:
            now = time.monotonic()
            for deck, (beat, tempo) in zip(self.decks, read_beats(last), strict=False):
                if math.isfinite(beat) and math.isfinite(tempo):
                    deck.update(moving=beat != deck.get("beat", beat), beat=beat, tempo=tempo, time=now)
            self.source.think(now)

    def _values(self, data):
        for frame in frames(data):
            try:
                told = read_value(frame)
            except ValueError as error:  # only this one is broken
                log.debug("%s", error)
                continue
            place = told and re.fullmatch(r"/Engine/Deck([1-4])/(.+)", told[0])
            if place and place[2] in WANTED:
                self.decks[int(place[1]) - 1][place[2]] = told[1]
        self.source.think(time.monotonic())

    def tick(self, now):
        """Returns whether it is still there."""
        if now - self.repeated >= REPEAT:
            self.repeated = now
            self.lines[""].send(struct.pack("!I", STAMP) + self.source.token + self.token + bytes(8))
        return self.lines[""].open and now - self.heard < AWAY

    def close(self):
        for line in self.lines.values():
            line.close()


class StagelinQ(Source):
    name = "stagelinq"

    def __init__(self, clock, loop, port=PORT):
        super().__init__(clock, loop)
        self.port, self.token = port, secrets.token_bytes(16)
        self.devices, self.deck = {}, None
        self._socket, self._tried, self._told, self._failed, self._track = None, -60.0, 0.0, {}, None

    def tick(self, now):
        if self._socket is None:
            if now - self._tried < 30:
                return
            self._tried = now
            self._socket = ear(self.port)
            self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.loop.listen(self._socket, self._hear)
        for token, device in list(self.devices.items()):
            if not device.tick(now):
                device.close()
                del self.devices[token]
                self._failed[token] = now
                self.think(now)
        self._failed = {token: then for token, then in self._failed.items() if now - then < AGAIN}
        if self.devices and now - self._told >= ANNOUNCE:
            self._told = now
            self._announce(HELLO)

    def _announce(self, action):
        for network in networks():
            try:
                self._socket.sendto(hello(self.token, action), (network.everybody, self.port))
            except OSError as error:
                log.debug("cannot announce at %s: %s", network.address, error)

    def _hear(self):
        for message, (sender, _) in messages(self._socket):
            self.meet(message, sender, time.monotonic())

    def meet(self, message, sender, now):
        found = read_hello(message)
        if found is None:
            return
        token, action, software, port = found
        if token == self.token or software in OTHERS:
            return
        device = self.devices.get(token)
        if action == GOODBYE:
            if device is not None:
                device.heard = -AWAY
        elif device is not None:
            device.heard = now
        elif action == HELLO and port and token not in self._failed and len(self.devices) < MOST:
            if not self.devices:
                self._announce(HELLO)
            title = "".join(c for c in software if c.isprintable())[:20]
            self.devices[token] = Device(self, token, (sender, port), title)
            log.info("StagelinQ: %s at %s", title, sender)

    def think(self, now):
        """Follow the deck that is heard best."""
        volumes = {}
        for token, device in self.devices.items():
            for number, deck in enumerate(device.decks):
                volume = deck.get("ExternalMixerVolume", 1.0)
                if deck.get("Play", deck.get("moving") and now - deck["time"] < 1) is True:
                    volumes[token, number] = volume if isinstance(volume, (int, float)) else 1.0
        best = max(volumes, key=volumes.get, default=None)
        if self.deck not in volumes or volumes[best] > volumes[self.deck] + LOUDER:
            self.deck = best
        track = None
        if self.deck is not None:
            token, number = self.deck
            device = self.devices[token]
            deck = device.decks[number]
            if now - deck.get("time", -60) < 1:
                self.clock.report(self.name, deck["beat"], deck["tempo"], now=deck["time"], bar=True, detail=f"{device.title}, deck {number + 1}")
            title, artist = (str(deck.get(f"Track/{what}") or "")[:200] for what in ("SongName", "ArtistName"))
            track = Track(title, artist) if title else None
        if track != self._track:
            self._track = track
            self.clock.titled(self.name, track)

    def close(self):
        for device in self.devices.values():
            device.close()
        if self._socket is not None:
            if self.devices:
                self._announce(GOODBYE)
            self.loop.forget(self._socket)
            self._socket = None
        self.devices.clear()
