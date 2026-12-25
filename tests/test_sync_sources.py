"""The sources of the beat, with made-up gear and with garbage."""

import json
import random
import socket
import struct
import time

import pytest

from motion_studio.lightshow.sync import ableton, midi, os2l, prodj, stagelinq
from motion_studio.lightshow.sync.clock import Clock
from motion_studio.lightshow.sync.loop import Loop


@pytest.fixture
def loop():
    made = Loop()
    yield made
    made.stop()
    for member in made.members:
        member.close()


def turn(loop, until, seconds=3.0):
    """Let the loop work here, without its thread, until something is true."""
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "nothing has happened"
        for member in loop.members:
            member.tick(time.monotonic())
        loop.turn(0.01)


def garbage(seed, count=400, begin=b"", longest=200):
    chance = random.Random(seed)
    for _ in range(count):
        yield begin + chance.randbytes(chance.randrange(longest))


def damaged(message, seed, count=400):
    """The same message with something wrong in it."""
    chance = random.Random(seed)
    for _ in range(count):
        copy = bytearray(message)
        for _ in range(chance.randrange(1, 5)):
            copy[chance.randrange(len(copy))] = chance.randrange(256)
        yield bytes(copy[:chance.randrange(len(copy) + 1)] if chance.random() < 0.3 else copy)


def follow(clock, begin, seconds, each):
    now = begin
    while now < begin + seconds:
        each(now)
        clock.tick(now)
        now += 1 / 60
    return now


# -- the loop ------------------------------------------------------------------------------
def test_a_broken_source_does_not_stop_the_others(caplog):
    class Broken:
        def tick(self, now):
            raise ValueError("bad day")

        def close(self):
            raise ValueError("bad end")

    class Good:
        count, closed = 0, False

        def tick(self, now):
            self.count += 1

        def close(self):
            self.closed = True

    good = Good()
    loop = Loop([Broken(), good])
    loop.start()
    time.sleep(0.5)
    loop.stop()
    assert good.count >= 3 and good.closed
    assert len(caplog.records) == 1            # it does not fill the log either


# -- MIDI clock ------------------------------------------------------------------------------
def ticks(tempo, count, begin=0.0, jitter=0.003, seed=3):
    chance = random.Random(seed)
    return [begin + n * 60 / tempo / 24 + chance.uniform(0, jitter) for n in range(count)]


@pytest.mark.parametrize("tempo", [70, 127.5, 180])
def test_midi_clock_with_a_start_gives_beat_and_bar(tempo):
    clock = Clock(now=0.0)
    reader, waiting = midi.Reader(midi.Ticks(clock, "midi", "cable")), ticks(tempo, 1000, 1.0)
    reader.read(bytes((midi.START,)), 0.99)

    def each(now):
        while waiting and waiting[0] <= now:
            reader.read(b"\xf8", waiting.pop(0))
    now = follow(clock, 0.0, 12.0, each)
    assert clock.source == "midi"
    assert clock.tempo == pytest.approx(tempo, rel=0.005)
    assert (clock.bar_position - (now - 1.0) * tempo / 60 + 2) % 4 - 2 == pytest.approx(0, abs=0.06)


def test_midi_song_position_stop_and_other_messages_between():
    clock = Clock(now=0.0)
    ticker = midi.Ticks(clock, "midi", "cable")
    reader = midi.Reader(ticker)
    reader.read(bytes((0x90, 60, 100, 0xF2, 0xF8, 6, 0xFE, 1, 60, 100)), 0.0)  # position 6 + 128 sixteenths, with a tick and a sign of life in the middle
    assert ticker.number == 134 * 6 and ticker.placed
    for now in ticks(120, 24, 0.1):
        reader.read(b"\xf8", now)
    assert clock.sources[0]["playing"]
    reader.read(b"\xfc", 1.0)
    for now in ticks(120, 24, 1.1):
        reader.read(b"\xf8", now)
    assert not clock.sources[0]["playing"]


def test_midi_garbage_and_pauses():
    clock = Clock(now=0.0)
    reader, now = midi.Reader(midi.Ticks(clock, "midi", "cable")), 0.0
    for data in garbage(1):
        now += 0.01
        reader.read(data, now)
        reader.read(data, now)
        clock.tick(now)


def test_midi_clock_from_a_computer_in_the_network():
    """The messages are late by up to 20 ms, and the two clocks have nothing in common."""
    clock, chance = Clock(now=100.0), random.Random(7)
    relay, sent = midi.Relay(clock), ticks(128, 700, 100.0, jitter=0.001)
    waiting = sorted((when + 0.002 + chance.random() ** 3 * 0.02, number, when) for number, when in enumerate(sent))

    def each(now):
        while waiting and waiting[0][0] <= now:
            arrived, number, when = waiting.pop(0)
            relay.hear(b"computer", "Laptop", int((when + 5000) * 1e6), number, 1, arrived)
    now = follow(clock, 100.0, 12.0, each)
    assert clock.tempo == pytest.approx(128, rel=0.005)
    assert (clock.bar_position - (now - 100.0) * 128 / 60 + 2) % 4 - 2 == pytest.approx(0, abs=0.06)
    assert clock.sources[0]["detail"] == "Laptop"


# -- OS2L --------------------------------------------------------------------------------------
class NoAnnouncer:
    def __init__(self):
        self.services = {}


def test_os2l_over_a_real_connection(loop):
    clock, announcer = Clock(), NoAnnouncer()
    source = os2l.Os2l(clock, loop, announcer, port=0)
    loop.members.append(source)
    turn(loop, lambda: announcer.services)
    assert announcer.services == {"_os2l._tcp": source.port}
    with socket.create_connection(("127.0.0.1", source.port)) as program:
        one = json.dumps({"evt": "beat", "change": False, "pos": 42, "bpm": 126.5, "strength": 12}).encode()
        program.sendall(b'{"evt":"btn","name":"{\\"","page":"","state":"on"}' + one[:20])
        turn(loop, lambda: source._guests)
        loop.turn(0.05)
        assert clock.sources == []
        program.sendall(one[20:])
        turn(loop, lambda: clock.sources)
        assert clock.sources[0]["name"] == "os2l" and clock.sources[0]["tempo"] == 126.5
        clock.tick()
        assert clock.source == "os2l"
    turn(loop, lambda: not source._guests)


def test_os2l_has_room_for_a_few_only(loop):
    source = os2l.Os2l(Clock(), loop, NoAnnouncer(), port=0)
    loop.members.append(source)
    turn(loop, lambda: source._door)
    guests = [socket.create_connection(("127.0.0.1", source.port)) for _ in range(os2l.MOST + 3)]
    turn(loop, lambda: len(source._guests) == os2l.MOST)
    for guest in guests:
        guest.close()
    turn(loop, lambda: not source._guests)


def test_os2l_garbage():
    messages, clock = os2l.Messages(), Clock(now=0.0)
    source = os2l.Os2l(clock, None, NoAnnouncer())
    for data in garbage(2, begin=b"{"):
        for message in messages.add(data):
            source.read(message, 0.0)
        assert len(messages._text) <= os2l.LONGEST + 300
    assert list(os2l.Messages().add(b"[" * 3000 + b'{"a":' * 3000)) == []
    for message in ({"evt": "beat"}, {"evt": "beat", "pos": "1", "bpm": None}, {"evt": "beat", "pos": True, "bpm": 120}, {"evt": ["beat"], "pos": 1, "bpm": 120}):
        source.read(message, 0.0)
    assert clock.sources == []


# -- Pro DJ Link ---------------------------------------------------------------------------------
def pro_beat(player, place, tempo, speed=1.0, name=b"CDJ-3000"):
    message = bytearray(0x60)
    message[:11] = prodj.MAGIC + bytes((prodj.BEAT,))
    message[0x0B:0x0B + len(name)] = name
    message[0x1F], message[0x21], message[0x5F], message[0x5C] = 1, player, player, place
    message[0x54:0x58] = int(prodj.NORMAL * speed).to_bytes(4, "big")
    message[0x5A:0x5C] = int(tempo * 100).to_bytes(2, "big")
    return bytes(message)


def on_air(*players, six=False):
    message = bytearray(0x35 if six else 0x2D)
    message[:11] = prodj.MAGIC + bytes((prodj.ON_AIR,))
    message[0x1F], message[0x20], message[0x21] = 1, 3 if six else 0, prodj.MIXER
    for player in players:
        message[0x23 + player if player < 5 else 0x28 + player] = 1
    return bytes(message)


def test_pro_dj_link_beats_with_pitch():
    clock = Clock(now=0.0)
    source = prodj.ProDj(clock, None)
    tempo, begin, state = 128 * 1.03, 0.2, {"beat": 0}

    def each(now):
        while begin + state["beat"] * 60 / tempo <= now:
            source.read(pro_beat(2, state["beat"] % 4 + 1, 128, 1.03), begin + state["beat"] * 60 / tempo)
            state["beat"] += 1
    now = follow(clock, 0.0, 10.0, each)
    assert clock.source == "prodj" and clock.tempo == pytest.approx(tempo, rel=0.001)
    assert (clock.bar_position - (now - begin) * tempo / 60 + 2) % 4 - 2 == pytest.approx(0, abs=0.04)
    assert clock.sources[0]["detail"] == "Player 2, CDJ-3000"


def test_pro_dj_link_follows_who_is_heard_and_does_not_change_in_the_middle_of_a_mix():
    source, now = prodj.ProDj(Clock(now=0.0), None), 0.0

    def second(*playing):
        nonlocal now
        for step in range(8):
            now += 0.125
            if step % 4 == 0:
                for player in playing:
                    source.read(pro_beat(player, 1, 120), now)
        return source.deck
    assert second(prodj.MIXER) == prodj.MIXER
    assert second(prodj.MIXER, 3) == 3
    source.read(on_air(1), now)
    assert second(1, 3) == 1            # number 3 plays only in the headphones
    source.read(on_air(1, 3), now)
    assert second(1, 3) == 1            # both, during the mix
    source.read(on_air(3), now)
    assert second(1, 3) == 3
    assert second(3) == 3
    second(prodj.MIXER)
    assert second(prodj.MIXER) == prodj.MIXER
    source.read(on_air(5, six=True), now)
    assert source.on_air == {5}
    assert second(1, 5) == 5


def test_pro_dj_link_garbage():
    clock = Clock(now=0.0)
    source = prodj.ProDj(clock, None)
    for message in (*garbage(3), *garbage(4, begin=prodj.MAGIC), *damaged(pro_beat(1, 1, 120), 5), *damaged(on_air(1), 6), pro_beat(1, 1, 655.35), pro_beat(1, 1, 0)):
        source.read(message, 0.0)
        clock.tick(0.0)


# -- Ableton Link ----------------------------------------------------------------------------------
# These two are the examples of the description that this is written from.
ALIVE = bytes.fromhex("""
    5f 61 73 64 70 5f 76 01 01 05 00 00 01 02 03 04 05 06 07 08 74 6d 6c 6e 00 00 00 18 00 00 00 00 00 07 a1 20 00 00 00 00 00 00 00 00 00 00 00 00
    00 00 00 00 73 65 73 73 00 00 00 08 08 07 06 05 04 03 02 01 73 74 73 74 00 00 00 11 01 00 00 00 00 00 0f 42 40 00 00 00 00 00 1e 84 80 6d 65 70
    34 00 00 00 06 c0 a8 01 05 51 48 61 65 70 34 00 00 00 06 c0 a8 01 05 51 49""")
PONG = bytes.fromhex("""
    5f 6c 69 6e 6b 5f 76 01 02 73 65 73 73 00 00 00 08 08 07 06 05 04 03 02 01 5f 5f 67 74 00 00 00 08 00 00 00 00 00 0f 42 40 5f 5f 68 74 00 00 00
    08 00 00 00 00 00 0f 42 40 5f 70 67 74 00 00 00 08 00 00 00 00 00 07 a1 20""")
PING = bytes.fromhex("5f 6c 69 6e 6b 5f 76 01 01 5f 5f 68 74 00 00 00 08 00 00 00 00 00 0f 42 40 5f 70 67 74 00 00 00 08 00 00 00 00 00 07 a1 20")


def test_ableton_link_examples_of_the_description():
    kind, life, number, told = ableton.read_here(ALIVE)
    assert (kind, life, number, told[b"sess"]) == (ableton.ALIVE, 5, bytes(range(1, 9)), bytes(range(8, 0, -1)))
    assert ableton.Timeline(told[b"tmln"]).at(2_000_000) == 4
    assert ableton.ping(1_000_000, 500_000) == PING
    assert ableton.read_pong(PONG) == (bytes(range(8, 0, -1)), 1_000_000, 1_000_000)


class Program:
    """A music program in the network, whose time has nothing to do with ours."""

    def __init__(self, number, session, tempo, *, ahead, beat=0):
        self.number, self.session, self.tempo, self.ahead, self.beat = bytes((number,)) * 8, session, tempo, ahead, beat

    def alive(self, kind=ableton.ALIVE):
        body = struct.pack("!4sI3q", b"tmln", 24, round(60e6 / self.tempo), self.beat * 1_000_000, 0)
        body += struct.pack("!4sI", b"sess", 8) + self.session + struct.pack("!4sI4sH", b"mep4", 6, socket.inet_aton("10.0.0.7"), 4242)
        return ableton.HERE + bytes((kind, 5, 0, 0)) + self.number + body

    def answer(self, question, now):
        return ableton.TIME + bytes((ableton.PONG,)) + struct.pack("!4sI", b"sess", 8) + self.session + struct.pack("!4sIq", b"__gt", 8, round((now + self.ahead) * 1e6)) + question[9:]


class Mouth:
    """Instead of a socket."""

    def __init__(self):
        self.sent = []

    def sendto(self, message, address):
        self.sent.append((message, address))


def test_ableton_link_follows_a_session():
    clock = Clock(now=50.0)
    source, chance = ableton.AbletonLink(clock, None), random.Random(9)
    source._mouth = Mouth()
    program, last = Program(1, b"session1", 122.0, ahead=-31.4, beat=8), {"told": 0.0}

    def each(now):
        if now - last["told"] >= 0.25:
            last["told"] = now
            source.meet(program.alive(), "10.0.0.7", now)
        source.think(now)
        for question, address in source._mouth.sent:
            assert address == ("10.0.0.7", 4242)
            there, back = chance.uniform(0.0005, 0.004), chance.uniform(0.0005, 0.004)
            source.learn(program.answer(question, now + there), now + there + back)
        source._mouth.sent.clear()
    now = follow(clock, 50.0, 10.0, each)
    assert clock.source == "link" and clock.tempo == pytest.approx(122, rel=0.001)
    real = 8 + (now - 31.4) * 122 / 60
    assert (clock.bar_position - real + 2) % 4 - 2 == pytest.approx(0, abs=0.05)
    program.tempo = 124.0
    program.beat += 1000
    now = follow(clock, now, 5.0, each)
    assert clock.tempo == pytest.approx(124, rel=0.001)
    source.meet(program.alive(ableton.GOODBYE), "10.0.0.7", now)
    source.think(now)
    assert clock.sources == []


def test_ableton_link_never_talks_to_somebody_who_has_not_spoken():
    source = ableton.AbletonLink(Clock(now=0.0), None)
    source._mouth = Mouth()
    source.meet(Program(1, b"session1", 120, ahead=0).alive(), "10.0.0.66", 0.0)
    source.think(1.0)
    assert not source.peers and not source._mouth.sent


def test_ableton_link_garbage():
    clock = Clock(now=0.0)
    source = ableton.AbletonLink(clock, None)
    source._mouth = Mouth()
    good = Program(1, b"session1", 120, ahead=0).alive()
    now = 0.0
    for message in (*garbage(5), *garbage(6, begin=ableton.HERE), *garbage(7, begin=ableton.TIME), *damaged(good, 8), *damaged(PONG, 9)):
        now += 0.05
        source.meet(message, "10.0.0.7", now)
        source.learn(message, now)
        source.think(now)
        clock.tick(now)
    for number in range(500):
        source.meet(ableton.HERE + bytes((1, 5, 0, 0)) + number.to_bytes(8, "big") + good[20:], "10.0.0.7", now)
    assert len(source.peers) <= ableton.MOST_PEERS


# -- StagelinQ ---------------------------------------------------------------------------------------
class Player:
    """A made-up player with four decks, on this computer."""

    def __init__(self):
        self.token = b"P" * 16
        self.doors = {name: socket.create_server(("127.0.0.1", 0)) for name in ("main", "BeatInfo", "StateMap", "FileTransfer")}
        self.lines, self.asked = {}, {}

    def port(self, name):
        return self.doors[name].getsockname()[1]

    def hello(self, action=stagelinq.HELLO):
        return stagelinq.MAGIC + self.token + b"".join(map(stagelinq.text, ("prime", action, "SC6000", "3.0"))) + struct.pack("!H", self.port("main"))

    def welcome(self, name):
        self.doors[name].settimeout(3)
        self.lines[name], _ = self.doors[name].accept()
        self.lines[name].settimeout(0.2)
        self.asked[name] = b""

    def hear(self, name):
        try:
            self.asked[name] += self.lines[name].recv(65536)
        except TimeoutError:
            pass
        return self.asked[name]

    def beats(self, *decks):
        frame = struct.pack("!IQI", 0, 1, len(decks)) + b"".join(struct.pack("!3d", beat, 500, tempo) for beat, tempo in decks) + bytes(8 * len(decks))
        self.lines["BeatInfo"].sendall(struct.pack("!I", len(frame)) + frame)

    def tell(self, path, value):
        frame = b"smaa" + bytes(4) + stagelinq.text(path) + stagelinq.text(json.dumps(value))
        self.lines["StateMap"].sendall(struct.pack("!I", len(frame)) + frame)

    def close(self):
        for sock in (*self.doors.values(), *self.lines.values()):
            sock.close()


@pytest.fixture
def player():
    made = Player()
    yield made
    made.close()


@pytest.fixture
def denon(loop, monkeypatch):
    """The source without its broadcasts, which would reach the real network."""
    monkeypatch.setattr(stagelinq, "networks", list)
    source = stagelinq.StagelinQ(Clock(), loop, port=0)
    loop.members.append(source)
    return source


def connect(loop, denon, player):
    denon.meet(player.hello(), "127.0.0.1", time.monotonic())
    player.welcome("main")
    turn(loop, lambda: player.hear("main"))
    assert player.asked["main"][:20] == struct.pack("!I", stagelinq.SERVICES) + denon.token
    offers = b"".join(struct.pack("!I", stagelinq.SERVICE) + player.token + stagelinq.text(name) + struct.pack("!H", player.port(name)) for name in list(player.doors)[1:])
    everything = struct.pack("!I", stagelinq.SERVICES) + player.token + offers + struct.pack("!I", stagelinq.STAMP) + bytes(40)
    player.lines["main"].sendall(everything[:33])
    turn(loop, lambda: denon.devices[player.token].lines[""]._data)
    player.lines["main"].sendall(everything[33:])
    turn(loop, lambda: len(denon.devices[player.token].lines) == 3)
    for name in ("BeatInfo", "StateMap"):
        player.welcome(name)
        turn(loop, lambda name=name: player.hear(name))


def test_stagelinq_from_the_first_message_to_the_title(loop, denon, player):
    connect(loop, denon, player)
    assert player.asked["BeatInfo"].endswith(bytes((0, 0, 0, 4, 0, 0, 0, 0)))
    turn(loop, lambda: player.hear("StateMap").count(b"smaa") == 16)
    clock = denon.clock
    player.tell("/Engine/Deck1/Play", {"type": 1, "state": True})
    player.tell("/Engine/Deck1/Track/SongName", {"type": 8, "string": "Öl"})
    player.tell("/Engine/Deck1/Track/ArtistName", {"type": 8, "string": "Band"})
    player.beats((17.25, 126.0), (0, 0), (0, 0), (0, 0))
    turn(loop, lambda: clock.sources and clock.track)
    clock.tick()
    assert clock.source == "stagelinq" and clock.track == ("Öl", "Band") and clock.tempo == 126.0
    assert clock.sources[0]["detail"] == "SC6000, deck 1"

    # Deck 2 begins with its fader down, and then the DJ goes over to it.
    player.tell("/Engine/Deck1/ExternalMixerVolume", {"type": 0, "value": 1.0})
    player.tell("/Engine/Deck2/ExternalMixerVolume", {"type": 0, "value": 0})
    player.tell("/Engine/Deck2/Track/SongName", {"type": 8, "string": "Next"})
    player.tell("/Engine/Deck2/Play", {"type": 1, "state": True})
    player.beats((20.0, 126.0), (1.0, 127.0))
    turn(loop, lambda: denon.devices[player.token].decks[1].get("Play"))
    assert clock.track.title == "Öl"
    player.tell("/Engine/Deck2/ExternalMixerVolume", {"type": 0, "value": 0.9})
    player.tell("/Engine/Deck1/ExternalMixerVolume", {"type": 0, "value": 0.1})
    turn(loop, lambda: clock.track.title == "Next")
    player.beats((21.0, 126.0), (2.0, 127.0))
    turn(loop, lambda: clock.sources[0]["tempo"] == 127.0)

    # It says that it is still connected, and notices when the player has gone.
    turn(loop, lambda: player.hear("main").count(struct.pack("!I", stagelinq.STAMP) + denon.token) >= 2)
    player.lines["main"].close()
    turn(loop, lambda: not denon.devices)
    assert clock.track is None


def test_stagelinq_is_quiet_until_there_is_a_player(loop, denon, monkeypatch, player):
    said = []
    monkeypatch.setattr(denon, "_announce", said.append)
    for _ in range(3):
        denon.tick(time.monotonic())
    for software in ("SoundSwitch", "Resolume"):
        denon.meet(stagelinq.MAGIC + b"x" * 16 + b"".join(map(stagelinq.text, ("a", stagelinq.HELLO, software, "1"))) + b"\1\1", "127.0.0.1", 0.0)
    denon.meet(stagelinq.hello(denon.token, stagelinq.HELLO, 5), "127.0.0.1", 0.0)
    assert not said and not denon.devices
    denon.meet(player.hello(), "127.0.0.1", time.monotonic())
    assert said == [stagelinq.HELLO]
    denon.meet(player.hello(stagelinq.GOODBYE), "127.0.0.1", time.monotonic())
    denon.tick(time.monotonic())
    assert not denon.devices


def test_stagelinq_garbage(loop, denon, player):
    for message in (*garbage(10), *garbage(11, begin=stagelinq.MAGIC), *damaged(player.hello(), 12, 200)):
        found = stagelinq.read_hello(message)
        assert found is None or len(found) == 4
    device = stagelinq.Device(denon, b"t" * 16, ("127.0.0.1", player.port("main")), "x")
    denon.devices[device.token] = device
    beats = struct.pack("!IIQI", 40, 0, 1, 1) + struct.pack("!3d", float("nan"), 1, float("inf"))
    value = b"smaa" + bytes(4) + stagelinq.text("/Engine/Deck1/Play") + stagelinq.text('{"state": [1]}')
    value = struct.pack("!I", len(value)) + value
    for take, example in ((device._beats, beats), (device._values, value), (device._services, struct.pack("!I", 0) + b"t" * 16 + stagelinq.text("Other") + b"\0\1")):
        take(bytearray(example))
        for message in (*garbage(13), *garbage(14, begin=example[:8]), *damaged(example, 15)):
            data = bytearray(message)
            try:
                take(data)
            except (ValueError, struct.error):
                pass        # this closes the connection, see Line
    device.close()


def test_stagelinq_nobody_answers(loop, denon):
    with socket.create_server(("127.0.0.1", 0)) as door:
        port = door.getsockname()[1]
    message = stagelinq.MAGIC + b"y" * 16 + b"".join(map(stagelinq.text, ("a", stagelinq.HELLO, "SC5000", "1"))) + struct.pack("!H", port)
    denon.meet(message, "127.0.0.1", time.monotonic())
    turn(loop, lambda: not denon.devices, 8)
    denon.meet(message, "127.0.0.1", time.monotonic())
    assert not denon.devices            # not again at once
