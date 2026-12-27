"""TouchOSC over a USB cable, with a stand-in for usbmuxd and for the tablet."""

import plistlib
import select
import socket
from types import SimpleNamespace

import pytest

from motion_studio.lightshow import wire
from motion_studio.lightshow.osc import ASK, Osc, message, unpack
from motion_studio.lightshow.wire import END, HEAD, Framing, Wire, answers, request
from standin import table
from test_osc import Announcer, Socket

IPAD, IPHONE = 0x12AB, 0x12A8


# -- packets in a stream -------------------------------------------------------------------------
@pytest.mark.parametrize("slip", [True, False])
def test_packets_come_back_whatever_the_pieces(slip):
    packets = [message("/a", 0.5), message("/b", b"\xc0\xdb\xdc\xdd\xc0"), message("/show/next")]
    there = Framing()
    there.slip = slip
    stream = b"".join(map(there.wrap, packets))
    for size in 1, 3, 7, len(stream):
        here, found = Framing(), []
        for at in range(0, len(stream), size):
            found += here.take(stream[at:at + size])
        assert found == packets and here.slip is slip, "the first byte tells which way it is"


@pytest.mark.parametrize("data", [b"\x7f\xff\xff\xff", b"\0\1\0\0abc", END + bytes(20000), b"GET / HTTP/1.1\r\n"], ids=["huge", "long", "endless", "a browser"])
def test_what_is_no_osc_is_refused(data):
    with pytest.raises(ValueError):
        Framing().take(data)


def test_what_usbmuxd_says():
    data = request("Attached", DeviceID=3) + request("Detached", DeviceID=3)
    found, rest = answers(data[:-5])
    assert [one["MessageType"] for one in found] == ["Attached"] and answers(rest + data[-5:])[0][0]["MessageType"] == "Detached"
    for wrong in HEAD.pack(4, 1, 8, 1), HEAD.pack(1 << 30, 1, 8, 1), HEAD.pack(HEAD.size + 4, 1, 8, 1) + b"what", HEAD.pack(HEAD.size, 1, 8, 1):
        with pytest.raises(ValueError):
            answers(wrong)


# -- the cable -----------------------------------------------------------------------------------------
class Loop:
    """Turns only when a test wants it to."""

    def __init__(self):
        self.acts = {}

    def listen(self, sock, act):
        sock.setblocking(False)
        self.acts[sock] = act

    def forget(self, sock):
        self.acts.pop(sock, None)
        sock.close()

    def turn(self):
        while ready := select.select(list(self.acts), [], [], 0.02)[0] if self.acts else ():
            for sock in ready:
                self.acts[sock]()


class Mux:
    """usbmuxd. ``lines`` are its ends of all sockets, the newest one last."""

    def __init__(self):
        self.lines = []

    def reach(self, _path):
        here, there = socket.socketpair()
        there.settimeout(2)
        self.lines.append(there)
        return here

    def asked(self):
        """What somebody has asked for with the newest socket."""
        (one,), _ = answers(self.lines[-1].recv(4096))
        return one

    def say(self, what, line=-1, **more):
        self.lines[line].sendall(request(what, **more))

    def plug(self, number, product=IPAD, kind="USB"):
        self.say("Attached", 0, DeviceID=number, Properties={"ConnectionType": kind, "ProductID": product})


class Stage:
    def __init__(self, monkeypatch, tmp_path, mode="paired"):
        self.mux, self.loop, self.now = Mux(), Loop(), 100.0
        monkeypatch.setattr(wire, "reach", self.mux.reach)
        monkeypatch.setattr(wire.time, "monotonic", lambda: self.now)
        (tmp_path / "mux").touch()
        self.registry, self.values = table()
        self.osc = Osc(SimpleNamespace(forget=lambda _socket: None), self.registry, Announcer(), mode=mode)
        self.osc._socket = Socket()
        monkeypatch.setattr(self.osc, "_open", lambda: None)
        self.wire = Wire(self.loop, self.osc, mux=tmp_path / "mux")

    def wait(self, seconds=0.1):
        self.loop.turn()
        end = self.now + seconds
        while self.now < end - 1e-6:
            self.now += 0.05
            self.osc.tick(self.now)
            self.wire.tick(self.now)
        self.loop.turn()

    def connect(self, number=7, **more):
        """Plug a tablet in on which the app is open. Returns its end."""
        self.wait()
        self.mux.plug(number, **more)
        self.wait()
        self.wait()
        assert self.mux.asked()["DeviceID"] == number
        self.mux.say("Result", Number=0)
        self.wait()
        return self.mux.lines[-1]


@pytest.fixture()
def stage(monkeypatch, tmp_path):
    stage = Stage(monkeypatch, tmp_path)
    yield stage
    stage.wire.close()
    for line in stage.mux.lines:
        line.close()


def hear(line, framing):
    """What the tablet has been told."""
    told = {}
    line.settimeout(0.1)
    try:
        while data := line.recv(1 << 16):
            told |= {path: values[0] for packet in framing.take(data) for path, values in unpack(packet) if values}
    except TimeoutError:
        pass
    return told


@pytest.mark.parametrize("slip", [True, False])
def test_a_tablet_at_the_cable_moves_the_show_and_follows_it(stage, slip):
    line, there = stage.connect(), Framing()
    there.slip = slip
    assert stage.osc.status()["wired"] == ["iPad on the cable"] and not stage.osc.status()["devices"]
    line.sendall(there.wrap(message("/hello", 1)) + there.wrap(message("/layer/1/opacity", 0.125)))
    stage.wait(1.5)
    assert stage.values["/layer/1/opacity"] == 0.125, "nobody has to let it in"
    told = hear(line, there)
    assert told["/layer/1/opacity"] == 0.125 and told["/show/brightness"] == 1.0 and ASK not in told
    stage.registry.set("/show/brightness", 0.5)
    stage.wait(0.3)
    assert hear(line, there)["/show/brightness"] == 0.5
    assert not stage.osc._socket.sent, "none of this goes to the network"
    stage.now += 1000
    stage.wait()
    assert stage.osc.status()["devices"] == ["iPad on the cable"], "it is there as long as the cable is"


def test_the_right_port_is_called_and_again_until_the_app_is_open(stage):
    stage.wait()
    assert stage.mux.asked()["MessageType"] == "Listen"
    stage.mux.say("Result", Number=0)
    stage.mux.plug(7)
    stage.wait()
    for _ in range(3):
        stage.wait(wire.CALL)
        asked = stage.mux.asked()
        assert (asked["MessageType"], asked["PortNumber"]) == ("Connect", socket.htons(9000))
        stage.mux.say("Result", Number=3)
        stage.loop.turn()
        assert not stage.wire.calls and not stage.osc.status()["wired"]
    assert len(stage.mux.lines) == 4, "one call every few seconds, and not more"


def test_a_call_without_an_answer_ends(stage):
    stage.wait()
    stage.mux.plug(7)
    stage.wait()
    stage.wait()
    assert len(stage.wire.calls) == 1
    stage.wait(wire.PATIENCE - 1)
    assert len(stage.mux.lines) == 2
    stage.wait(2)
    assert len(stage.mux.lines) == 3


def test_pulling_the_cable_and_closing_the_app(stage):
    stage.connect(7)
    line = stage.connect(8)
    assert stage.osc.status()["wired"] == ["iPad 2 on the cable", "iPad on the cable"]
    stage.mux.say("Detached", 0, DeviceID=7)
    stage.wait()
    assert stage.osc.status()["wired"] == ["iPad 2 on the cable"]
    line.close()
    stage.loop.turn()
    assert not stage.osc.status()["wired"]
    count = len(stage.mux.lines)
    stage.wait(wire.CALL)
    assert len(stage.mux.lines) == count + 1, "the app may be opened again"


def test_usbmuxd_ends_with_the_last_device_and_starts_with_the_next(stage):
    stage.connect()
    stage.mux.lines[0].close()
    stage.loop.turn()
    assert not stage.wire.devices and not stage.osc.wired and not stage.loop.acts
    count = len(stage.mux.lines)
    stage.wait(1)
    assert len(stage.mux.lines) == count
    stage.wait(wire.LOOK)
    assert len(stage.mux.lines) == count + 1 and stage.mux.asked()["MessageType"] == "Listen"


def test_nothing_happens_while_osc_is_off_or_without_usbmuxd(stage):
    stage.connect()
    stage.osc.mode = "off"
    stage.wait()
    count = len(stage.mux.lines)
    assert not stage.loop.acts and not stage.osc.wired
    stage.wait(20)
    stage.osc.mode = "paired"
    stage.wire.mux.unlink()
    stage.wait(20)
    assert len(stage.mux.lines) == count and not stage.loop.acts


def test_a_device_over_wifi_is_not_at_the_cable(stage):
    stage.wait()
    stage.mux.plug(7, kind="Network")
    stage.wait(5)
    assert not stage.wire.devices and len(stage.mux.lines) == 1


def test_garbage_ends_the_connection_and_not_the_show(stage):
    line = stage.connect(product=IPHONE)
    assert stage.osc.status()["wired"] == ["iPhone on the cable"]
    line.sendall(b"GET / HTTP/1.1\r\n")
    stage.loop.turn()
    assert not stage.osc.wired
    stage.mux.lines[0].sendall(HEAD.pack(HEAD.size + 3, 1, 8, 1) + b"???")
    stage.loop.turn()
    assert not stage.loop.acts


def test_a_slow_tablet_does_not_fill_the_memory(stage):
    line, there = stage.connect(), Framing()
    there.slip = True
    line.sendall(there.wrap(message("/hello", 1)))
    stage.wait()
    call, = stage.wire.calls.values()
    for _ in range(10000):
        stage.osc.wired[call.name](message("/show/brightness", 0.5))
    assert len(call.waiting) < wire.WAITING + 100
    for number in range(30):
        stage.registry.set("/show/brightness", number / 30)
        stage.osc.tick(stage.now + number)
    assert len(call.waiting) < wire.WAITING + 10000 and stage.wire.calls


def test_the_names():
    assert [wire.called(product) for product in (IPAD, IPHONE, None, 1)] == ["iPad", "iPhone", "Device", "Device"]
    assert plistlib.loads(request("Listen")[HEAD.size:])["MessageType"] == "Listen"
