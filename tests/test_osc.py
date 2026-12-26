"""OSC: the messages as in the specification, and a server that nobody can misuse."""

import math
import random
import struct
import time
from types import SimpleNamespace

import pytest

from motion_studio.lightshow import osc
from motion_studio.lightshow.osc import Osc, bundles, message, pattern, unpack
from motion_studio.lightshow.sync.network import Network
from standin import Parameter, table


# -- messages ------------------------------------------------------------------------------
def test_examples_of_the_specification():
    first = bytes.fromhex("2f6f7363 696c6c61 746f722f 342f6672 65717565 6e637900 2c660000 43dc0000")
    second = bytes.fromhex("2f666f6f 00000000 2c696973 66660000 000003e8 ffffffff 68656c6c 6f000000 3f9df3b6 40b5b22d")
    assert message("/oscillator/4/frequency", 440.0) == first
    assert message("/foo", 1000, -1, "hello", 1.234, 5.678) == second
    (address, values), = unpack(second)
    assert address == "/foo" and values[:3] == [1000, -1, "hello"]
    assert values[3:] == pytest.approx([1.234, 5.678])


def test_a_whole_number_in_a_fader_is_told_like_any_other():
    """An opacity from a saved mapping may be the whole number 1, and the faders said "1" instead of "100%"."""
    fader = Parameter("/zone/1/opacity", "float", "Zone", lambda: 1, print)
    assert osc.spoken(fader, 1) == "100%" and osc.spoken(fader, 0.25) == "25%"
    assert osc.spoken(Parameter("/show/seconds", "int", "Change every", lambda: 30, print, 5, 600, unit=" s"), 30) == "30 s"
    assert osc.spoken(Parameter("/layer/1/blend", "choice", "Blend", lambda: "add", print, choices=("normal", "add")), "add") == "Add"


def test_all_types_come_back():
    values = [7, -2**40, 0.5, "", "abc", "Größe", True, False, None, b"", b"12345"]
    assert unpack(message("/a", *values)) == [("/a", values)]
    raw = osc._text("/x") + osc._text(",dtcrmSI[i[f]]") + struct.pack("!dQ", 0.25, 1) + b"\0\0\0A" + bytes((1, 2, 3, 4)) + bytes((0, 144, 60, 1)) + osc._text("sym")
    raw += struct.pack("!if", 5, 1.5)
    assert unpack(raw) == [("/x", [0.25, 1, "A", 0x01020304, 0x00903C01, "sym", 1, [5, [1.5]]])]
    assert unpack(b"/old\0\0\0\0") == [("/old", [])]      # programs from before the types


def test_bundles_fit_into_packets_and_may_be_nested():
    parts = [message(f"/fader/{number}", number / 100) for number in range(100)]
    packets = list(bundles(parts, 500))
    assert all(len(packet) <= 500 and len(packet) % 4 == 0 for packet in packets) and len(packets) > 3
    assert [address for packet in packets for address, _ in unpack(packet)] == [f"/fader/{number}" for number in range(100)]
    inside = packets[0]
    for _ in range(osc.DEEPEST - 1):
        inside = b"#bundle\0" + bytes(8) + struct.pack("!i", len(inside)) + inside
    assert unpack(inside)
    with pytest.raises(ValueError):
        unpack(b"#bundle\0" + bytes(8) + struct.pack("!i", len(inside)) + inside)


@pytest.mark.parametrize("packet", [
    b"", b"/", b"/a\0", b"abc\0", b"/abc", b"/a\0x,\0\0\0", b"/a\0\0i\0\0\0\0\0\0\1", b"/a\0\0,i\0\0", b"/a\0\0,i\0\0\0\0", b"/a\0\0,s\0\0abcd", b"/a\0\0,b\0\0\xff\xff\xff\xff",
    b"/a\0\0,b\0\0\x7f\xff\xff\xff\0\0\0\0", b"/a\0\0,[\0\0", b"/a\0\0,]\0\0", b"/a\0\0,x\0\0", b"/a\0\0,c\0\0", b"#bundle\0", b"#bundle\0" + bytes(8) + b"\0\0\0\0",
    b"#bundle\0" + bytes(8) + b"\0\0\0\x10/a\0\0", b"/a\0\0," + b"[" * 11 + b"]" * 11 + b"\0",
])
def test_what_breaks_the_rules_is_refused(packet):
    with pytest.raises(ValueError):
        unpack(packet)


def test_too_much_is_refused():
    with pytest.raises(ValueError):
        unpack(message("/a", bytes(osc.LONGEST)))
    with pytest.raises(ValueError):
        unpack(next(bundles([message("/a")] * (osc.MOST_PARTS + 1), 10**6)))


def test_garbage_only_ever_gives_a_value_error():
    chance = random.Random(4)
    good = [message("/layer/1/opacity", 0.5, "text", b"abc", True, 7), *bundles([message("/a", 1), message("/b", "x")])]
    for number in range(4000):
        packet = bytearray(chance.choice(good) if number % 2 else chance.randbytes(chance.randrange(0, 80, 4)))
        for _ in range(chance.randrange(4)):
            if packet:
                packet[chance.randrange(len(packet))] = chance.randrange(256)
        try:
            unpack(bytes(packet))
        except ValueError:
            pass


@pytest.mark.parametrize("address, yes, no", [
    ("/layer/*/opacity", "/layer/12/opacity", "/layer/1/2/opacity"), ("/layer/?/on", "/layer/3/on", "/layer/12/on"), ("/layer/[1-3]/on", "/layer/2/on", "/layer/4/on"),
    ("/layer/[!1-3]/on", "/layer/4/on", "/layer/2/on"), ("/show/{next,back}", "/show/back", "/show/live"), ("/a.c", "/a.c", "/abc"), ("/x[a^\\]", "/x^", "/xb"),
])
def test_patterns(address, yes, no):
    assert pattern(address).fullmatch(yes)
    assert not pattern(address).fullmatch(no)


@pytest.mark.parametrize("address", ["/[", "/]", "/{a", "/a}", "/[]", "/{}", "/[z-a]", "/{a,{b}}", "/[a/b]", "/" + "a*" * 5, "/" + "?" * 300])
def test_strange_patterns(address):
    with pytest.raises(ValueError):
        pattern(address)


# -- the server --------------------------------------------------------------------------------
class Announcer:
    def __init__(self):
        self.services = {}


class Socket:
    """Instead of the network."""

    def __init__(self):
        self.sent = []

    def sendto(self, packet, address):
        self.sent.append((packet, address))

    def take(self, address=None):
        found = [(place, *part) for packet, place in self.sent for part in unpack(packet)]
        self.sent.clear()
        return {path: values[0] for place, path, values in found if address is None or place == address}


class Stage:
    def __init__(self, mode="open", paired=()):
        self.registry, self.values = table()
        self.news, self.now = {"/sync/bpm": "–"}, 100.0
        self.server = Osc(None, self.registry, Announcer(), mode=mode, paired=paired, news=[(lambda: dict(self.news), 0.0)])
        self.server._socket = self.socket = Socket()

    def send(self, *parts, sender="10.0.0.5", port=5000):
        for part in parts:
            self.server.read(part, sender, port, self.now)

    def wait(self, seconds=0.1):
        end = self.now + seconds
        while self.now < end - 1e-6:
            self.now += 0.05
            self.server.tick(self.now)

    def settle(self):
        """Until everything has been told."""
        self.send(message("/hello"))
        self.wait(1.5)
        self.socket.sent.clear()


def test_moving_things():
    stage = Stage()
    stage.send(message("/layer/1/opacity", 0.25), message("/show/blackout", 1.0), message("/show/seconds", 45.4), message("/show/next", 1.0), message("/show/next", 0.0))
    stage.send(message("/show/next"), message("/show/sequence", "loop"), message("/show/pool/best", 1.0), message("/layer/2/opacity", 9.0), message("/show/live", True))
    values = stage.values
    assert values["/layer/1/opacity"] == 0.25 and values["/layer/2/opacity"] == 1.0
    assert values["/show/blackout"] is True and values["/show/live"] is True and values["/show/seconds"] == 45
    assert values["/show/next"] == 2 and values["/show/sequence"] == "loop" and values["/show/pool"] == "best"
    stage.send(message("/layer/*/opacity", 0.0), message("/show/pool/all", 0.0), message("/show/{next,back}", 1.0))
    assert values["/layer/1/opacity"] == values["/layer/2/opacity"] == 0.0
    assert values["/show/pool"] == "best"       # letting go of a button for a choice is nothing
    assert values["/show/next"] == 3 and values["/show/back"] == 1


def test_buttons_for_a_choice_stay_lit_after_they_are_let_go():
    stage = Stage()
    stage.settle()
    stage.send(message("/show/sequence/one", 1.0))      # it was on before
    stage.wait(1)
    stage.socket.sent.clear()
    stage.send(message("/show/sequence/one", 0.0))
    stage.wait(0.1)
    assert stage.values["/show/sequence"] == "one"
    assert stage.socket.take(("10.0.0.5", 5000))["/show/sequence/one"] == 1.0


@pytest.mark.parametrize("part", [
    message("/nothing", 1.0), message("/show/pool/worst", 1.0), message("/show/pool", "worst"), message("/layer/1/opacity", "loud"), message("/layer/1/opacity", math.nan),
    message("/layer/1/opacity", math.inf), message("/layer/1/opacity", b"\1"), message("/[", 1.0), message("/show/blackout/on", 1.0), message("/show/blackout"), b"\0\0\0\0",
])
def test_what_makes_no_sense_changes_nothing(part):
    stage = Stage()
    before = dict(stage.values)
    stage.send(part)
    assert stage.values == before


def test_nobody_is_heard_while_it_is_off(monkeypatch):
    stage = Stage(mode="off")
    stage.send(message("/show/blackout", 1.0))
    assert stage.values["/show/blackout"] is False and not stage.server.clients
    monkeypatch.setattr(stage.server, "_open", lambda: pytest.fail("it is off"))
    stage.server._socket = None
    stage.server.tick(1.0)
    assert not stage.server.announcer.services


def test_strangers_have_to_be_let_in():
    stage = Stage(mode="paired", paired=["10.0.0.9"])
    stage.send(message("/show/blackout", 1.0))
    assert stage.values["/show/blackout"] is False and not stage.server.clients
    assert stage.server.status()["asking"] == ["10.0.0.5"]
    stage.wait()
    assert not stage.socket.sent                # they do not learn anything either
    stage.send(message("/show/live", 1.0), sender="10.0.0.9")
    assert stage.values["/show/live"] is True
    stage.server.paired = {"10.0.0.5"}
    stage.send(message("/show/blackout", 1.0))
    stage.wait()
    assert stage.values["/show/blackout"] is True
    assert stage.server.status()["asking"] == [] and stage.server.status()["devices"] == ["10.0.0.5"]


def test_known_devices_need_no_question():
    """Paired by Bluetooth, or signed in to the controls a moment ago."""
    stage, welcomed = Stage(mode="paired"), []
    stage.server.welcome, stage.server.near = welcomed.append, "10.42.7."
    stage.server.vouch("10.0.0.5", stage.now)
    stage.send(message("/show/blackout", 1.0))
    stage.send(message("/show/live", 1.0), sender="10.42.7.20")
    stage.send(message("/show/live", 0.0), sender="10.42.70.20")
    assert stage.values["/show/blackout"] is True and stage.values["/show/live"] is True
    assert welcomed == ["10.0.0.5", "10.42.7.20"] and stage.server.status()["asking"] == ["10.42.70.20"]


def test_a_visit_of_yesterday_does_not_count():
    stage = Stage(mode="paired")
    stage.server.vouch("10.0.0.5", stage.now - osc.TRUST - 1)
    stage.send(message("/show/blackout", 1.0))
    assert stage.values["/show/blackout"] is False and stage.server.status()["asking"] == ["10.0.0.5"]


def test_the_address_over_bluetooth_is_told_apart(monkeypatch):
    """A tablet that is not paired would try it in vain."""
    stage, clock, looks = Stage(mode="open"), [100.0], []
    monkeypatch.setattr(osc, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(osc, "networks", lambda: looks.append(1) or [Network(1, "192.168.4.1", ""), Network(1, "192.168.5.1", "")])
    monkeypatch.setattr(osc, "load_wifi_info", lambda: {"bluetooth": "http://192.168.5.1"})
    status = stage.server.status()
    assert status["addresses"] == ["192.168.4.1"] and status["bluetooth"] == "192.168.5.1"
    assert stage.server.status() == status and len(looks) == 1, "every page asks several times a second"
    monkeypatch.setattr(osc, "networks", lambda: [Network(1, "192.168.4.1", "")])
    clock[0] += osc.PLACES
    assert stage.server.status()["bluetooth"] == "", "the network over Bluetooth is not up"


def test_what_is_sent_once_more_is_not_put_together_again(monkeypatch):
    stage, made, real = Stage(), [], osc.message
    stage.settle()
    monkeypatch.setattr(osc, "message", lambda path, *values: made.append(path) or real(path, *values))
    stage.wait(3.0)
    told = stage.socket.take(("10.0.0.5", 9000))
    assert len(told) > 40 and set(made) <= {osc.ALIVE}, "messages get lost, so all of them come again and again"
    stage.values["/layer/1/opacity"] = 0.5
    stage.wait(0.2)
    assert stage.socket.take(("10.0.0.5", 9000))["/layer/1/opacity"] == 0.5 and "/layer/1/opacity" in made


def test_a_layout_learns_that_somebody_has_to_let_it_in():
    stage = Stage(mode="paired")
    for _ in range(5):
        stage.send(message("/hello", 1))
        stage.send(message("/show/next", 1.0), message("/show/live"))
    assert [(place, unpack(packet)) for packet, place in stage.socket.sent if place[1] == 9000] == [(("10.0.0.5", 9000), [(osc.ASK, [1])])]
    assert max(len(packet) for packet, _ in stage.socket.sent) <= 24, "nobody can use the studio to send much to somebody else"
    stage.socket.sent.clear()
    stage.wait(1.1)
    stage.send(message("/hello", 1), sender="10.0.0.6")
    stage.send(message("/hello", 1))
    assert {place[0] for _, place in stage.socket.sent} == {"10.0.0.5", "10.0.0.6"}
    # The one that is let in learns everything with its next hello.
    stage.server.paired = {"10.0.0.5"}
    stage.socket.sent.clear()
    stage.send(message("/hello", 1))
    stage.wait(0.5)
    told = stage.socket.take(("10.0.0.5", 9000))
    assert told["/show/brightness"] == 1.0 and told[osc.ALIVE] == 1 and osc.ASK not in told


def test_a_layout_can_tell_whether_the_studio_is_there():
    stage = Stage()
    stage.settle()
    alive = 0
    for _ in range(100):
        stage.wait(0.1)
        alive += osc.ALIVE in stage.socket.take(("10.0.0.5", 9000))
    assert alive in (9, 10), "a sign of life each second, also if nothing changes"
    stage.send(message("/hello", 0))
    stage.wait(0.05)
    told = stage.socket.take(("10.0.0.5", 9000))
    assert told[osc.ALIVE] == 1 and len(told) < 20, "a layout that knows everything gets no more than an answer"
    stage.send(message("/hello", 1))
    stage.wait(0.5)
    assert len(stage.socket.take(("10.0.0.5", 9000))) > 50


def test_news_come_as_often_as_they_change():
    calls = []
    server = Osc(None, table()[0], Announcer(), mode="open", news=[(lambda: calls.append("quick") or {}, 0.1), (lambda: calls.append("slow") or {}, 1.0)])
    server._socket = Socket()
    server.tick(0.0)
    assert not calls, "nobody listens"
    server.read(message("/hello"), "10.0.0.5", 5000, 0.0)
    for step in range(100):
        server.tick(step * 0.05)
    assert 45 <= calls.count("quick") <= 51 and calls.count("slow") == 5


def test_the_same_thing_again_is_no_news():
    stage = Stage()
    seen = {"/effect/1/name": "Hue"}
    stage.server.news.append([lambda: seen, 0.0, 0.0, None])
    stage.settle()
    assert stage.server._told["/effect/1/name"] == "Hue"
    seen["/effect/1/name"] = "Blur"     # nobody does this: whoever gives the same thing again promises that it is still the same
    stage.wait()
    assert stage.server._told["/effect/1/name"] == "Hue"
    seen = {"/effect/1/name": "Blur"}
    stage.wait()
    assert stage.socket.take()["/effect/1/name"] == "Blur"


def test_a_text_that_the_board_tells_is_not_told_twice():
    stage = Stage()
    stage.registry.add(type(stage.registry.get("/show/brightness"))("/effect/1/amount", "float", "", lambda: 0.5, None, text=False))
    stage.send(message("/hello"))
    stage.wait(1.5)
    told = stage.socket.take()
    assert told["/effect/1/amount"] == 0.5 and "/effect/1/amount/text" not in told and told["/show/brightness/text"] == "100%"


def test_many_strangers_do_not_fill_the_list():
    stage = Stage(mode="paired")
    for number in range(200):
        stage.send(b"x", sender=f"10.0.1.{number}")
    assert len(stage.server.asking) == osc.MOST_ASKING
    stage.wait(osc.ASKING + 1)
    assert not stage.server.asking
    stage = Stage()
    for number in range(200):
        stage.send(b"x", sender=f"10.0.1.{number}")
    assert len(stage.server.clients) == osc.MOST_CLIENTS


def test_a_new_device_learns_everything():
    stage = Stage()
    stage.send(message("/hello"))
    stage.wait()
    told = stage.socket.take(("10.0.0.5", 5000))
    assert told["/layer/1/opacity"] == 1.0 and told["/layer/1/opacity/label"] == "Layer 1" and told["/layer/1/opacity/text"] == "100%"
    assert told["/show/sequence"] == "one" and told["/show/sequence/one"] == 1.0 and told["/show/sequence/loop"] == 0.0
    assert told["/show/seconds"] == 30 and told["/show/seconds/text"] == "30" and told["/show/blackout"] == 0.0 and told["/sync/bpm"] == "–"
    assert "/layer/4/opacity" not in told       # there is no such layer
    assert "/show/next" not in told


def test_changes_reach_everybody_but_not_the_finger_that_made_them():
    stage = Stage()
    stage.settle()
    stage.send(message("/hello"), sender="10.0.0.6")
    stage.wait(1.5)
    stage.socket.sent.clear()
    stage.send(message("/layer/1/opacity", 0.5))
    stage.wait(0.2)
    packets = list(stage.socket.sent)
    assert {place[0] for packet, place in packets if "/layer/1/opacity" in dict(unpack(packet))} == {"10.0.0.6"}
    assert stage.socket.take(("10.0.0.6", 9000))["/layer/1/opacity"] == 0.5
    stage.wait(0.3)     # a moment later it hears the truth as well
    assert stage.socket.take(("10.0.0.5", 5000))["/layer/1/opacity"] == 0.5
    stage.values["/show/live"] = True
    stage.news["/sync/bpm"] = "128.0"
    stage.wait(0.15)
    told = stage.socket.take(("10.0.0.5", 9000))
    assert told["/show/live"] == 1.0 and told["/sync/bpm"] == "128.0"


def test_lost_messages_come_again():
    stage = Stage()
    stage.settle()
    told = {}
    for _ in range(600):
        stage.wait(0.05)
        told |= stage.socket.take(("10.0.0.5", 5000))
    assert told["/show/brightness"] == 1.0 and told["/layer/1/opacity/label"] == "Layer 1"
    assert told["/sync/bpm"] == "–"             # the names of favorites, zones and scenes come this way as well


def test_much_news_is_spread_because_a_phone_cannot_take_it_all_at_once():
    stage = Stage()
    stage.news |= {f"/favorite/{number}/name": "A name of a usual length" for number in range(2000)}
    stage.send(message("/hello", 1))
    told, most = {}, 0
    for step in range(60):
        if step == 3:
            stage.values["/show/live"] = True
        stage.wait(0.05)
        most = max(most, sum(len(packet) for packet, place in stage.socket.sent if place[1] == 9000))
        now = stage.socket.take(("10.0.0.5", 9000))
        told |= now
        if step == 5:
            assert told["/show/live"] == 1.0 and len(told) < 1500, "what somebody has just changed does not wait in the line"
    assert most <= 9000 and told.keys() >= stage.news.keys()


def test_questions_get_answers():
    stage = Stage()
    stage.settle()
    stage.send(message("/layer/*/opacity"))
    stage.wait(0.05)
    told = stage.socket.take(("10.0.0.5", 5000))
    assert told["/layer/1/opacity"] == told["/layer/2/opacity"] == 1.0


def test_a_device_can_name_its_port():
    stage = Stage()
    stage.send(message("/feedback/port", 9123), message("/feedback/port", 22), message("/feedback/port", "x"))
    stage.wait()
    assert {port for _, (_, port) in stage.socket.sent} == {5000, 9000, 9123}


def test_a_flood_of_messages_has_an_end():
    stage = Stage()
    stage.send(*[message("/show/next", 1.0)] * 5000)
    assert stage.values["/show/next"] <= osc.BURST
    stage.now += 1
    stage.send(*[message("/show/next", 1.0)] * 5000)
    assert stage.values["/show/next"] <= osc.BURST + osc.PER_SECOND


def test_silent_devices_are_forgotten():
    stage = Stage()
    stage.settle()
    stage.now += osc.FORGET
    stage.wait(0.1)
    assert not stage.server.clients


def test_over_the_real_network():
    """On, move something, get an answer, off."""
    import socket  # noqa: PLC0415

    from motion_studio.lightshow.sync.loop import Loop  # noqa: PLC0415
    registry, values = table()
    announcer, loop = Announcer(), Loop()
    server = Osc(loop, registry, announcer, mode="open", port=0)
    loop.members.append(server)
    loop.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as fader:
            fader.bind(("127.0.0.1", 0))
            fader.settimeout(3)
            until = time.monotonic() + 3
            while not announcer.services and time.monotonic() < until:
                time.sleep(0.01)
            assert announcer.services == {"_osc._udp": server.port}
            fader.sendto(message("/layer/1/opacity", 0.125), ("127.0.0.1", server.port))
            told = {}
            while "/layer/1/opacity" not in told:
                told |= dict(unpack(fader.recv(4096)))
            assert values["/layer/1/opacity"] == 0.125 and told["/layer/1/opacity"] == [0.125]
        server.mode = "off"
        until = time.monotonic() + 3
        while announcer.services and time.monotonic() < until:
            time.sleep(0.01)
        assert not announcer.services
    finally:
        loop.stop()
