"""OSC over TCP, with real sockets on this computer."""

import socket
from types import SimpleNamespace

import pytest

from motion_studio.lightshow import door
from motion_studio.lightshow.door import SERVICE, Door
from motion_studio.lightshow.osc import ASK, Osc, message, unpack
from motion_studio.lightshow.wire import Framing
from standin import table
from test_osc import Announcer, Socket
from test_wire import Loop

HERE = "127.0.0.1"


class Stage:
    def __init__(self, monkeypatch, mode):
        self.loop, self.now, self.lines = Loop(), 100.0, []
        monkeypatch.setattr(door.time, "monotonic", lambda: self.now)
        self.registry, self.values = table()
        self.osc = Osc(SimpleNamespace(forget=lambda _socket: None), self.registry, Announcer(), mode=mode)
        self.osc._socket = self.network = Socket()
        monkeypatch.setattr(self.osc, "_open", lambda: None)
        self.door = Door(self.loop, self.osc, lambda own: f"http://{own}:8080", port=0)
        self.wait()

    def wait(self, seconds=0.1):
        self.loop.turn()
        end = self.now + seconds
        while self.now < end - 1e-6:
            self.now += 0.05
            self.osc.tick(self.now)
            self.door.tick(self.now)
        self.loop.turn()

    def call(self):
        line = socket.create_connection((HERE, self.door.port), timeout=2)
        self.lines.append(line)
        self.wait()
        return line


@pytest.fixture()
def stage(monkeypatch, request):
    stage = Stage(monkeypatch, getattr(request, "param", "paired"))
    yield stage
    stage.door.close()
    for line in stage.lines:
        line.close()


def hear(line, framing):
    """{address: value} of everything that has come."""
    line.settimeout(0.05)
    data = b""
    try:
        while piece := line.recv(1 << 16):
            data += piece
    except TimeoutError:
        pass
    return {address: values[0] if values else None for packet in framing.take(data) for address, values in unpack(packet)}


@pytest.mark.parametrize("slip", [True, False])
def test_an_app_that_calls_moves_the_show_and_sees_it_move(stage, slip):
    assert stage.osc.announcer.services[SERVICE] == stage.door.port
    stage.osc.paired = {HERE}
    line, there = stage.call(), Framing()
    there.slip = slip
    line.sendall(there.wrap(message("/hello", 1)) + there.wrap(message("/show/blackout", 1.0)))
    stage.wait(1)
    told = hear(line, there)
    assert stage.values["/show/blackout"] is True and told["/studio/alive"] == 1 and told["/show/brightness"] is not None
    stage.registry.set("/show/brightness", 0.25)
    stage.wait()
    assert hear(line, there)["/show/brightness"] == pytest.approx(0.25)
    assert not stage.network.sent, "it is told over the way that it has chosen"


def test_a_stranger_who_calls_has_to_be_let_in(stage):
    line, there = stage.call(), Framing()
    there.slip = True
    line.sendall(there.wrap(message("/hello", 1)))
    stage.wait()
    line.sendall(there.wrap(message("/show/blackout", 1.0)))
    stage.wait()
    assert stage.values["/show/blackout"] is False and stage.osc.status()["asking"] == [HERE] and set(hear(line, there)) == {ASK}
    stage.osc.paired = {HERE}
    line.sendall(there.wrap(message("/show/blackout", 1.0)))
    stage.wait(1.5)
    assert stage.values["/show/blackout"] is True and "/show/blackout" in hear(line, there), "and it does not have to call again"


def test_a_browser_is_led_to_the_controls(stage):
    line = stage.call()
    line.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:8000\r\n\r\n")
    stage.wait()
    answer = line.recv(4096)
    assert answer.startswith(b"HTTP/1.1 302") and b"\r\nLocation: http://127.0.0.1:8080\r\n" in answer and not stage.door.callers


@pytest.mark.parametrize("stage", ["open"], indirect=True)
def test_who_goes_or_talks_nonsense_or_says_nothing_is_forgotten(stage):
    line, there = stage.call(), Framing()
    there.slip = True
    line.sendall(there.wrap(message("/hello", 1)))
    stage.wait()
    assert HERE in stage.osc.clients and HERE in stage.osc.streams
    line.close()
    stage.wait()
    assert not stage.osc.clients and not stage.osc.streams and not stage.door.callers
    stage.call().sendall(b"\x16\x03\x01\x02\0\x01\0\x01\xfc")        # a browser that insists on encryption
    stage.wait()
    assert not stage.door.callers
    stage.call()
    stage.wait(door.PATIENCE + 1)
    assert not stage.door.callers


def test_nobody_fills_the_house(stage):
    for _ in range(door.MOST_EACH + 2):
        stage.call()
    assert len(stage.door.callers) == door.MOST_EACH


def test_two_connections_of_one_device_do_not_cut_each_other_off(stage):
    stage.osc.paired = {HERE}
    there = Framing()
    there.slip = True
    first, second = stage.call(), stage.call()
    for line in first, second:
        line.sendall(there.wrap(message("/hello", 1)))
        stage.wait()
    first.close()
    stage.wait()
    second.sendall(there.wrap(message("/show/blackout", 1.0)))
    stage.wait(0.5)
    assert stage.values["/show/blackout"] is True and "/show/blackout" in hear(second, Framing())
    assert not stage.network.sent


def test_the_door_is_shut_while_osc_is_off(stage):
    line = stage.call()
    stage.osc.mode = "off"
    stage.wait()
    assert not stage.loop.acts and SERVICE not in stage.osc.announcer.services
    line.close()
    stage.osc.mode = "paired"
    stage.wait(door.AGAIN + 1)
    assert stage.osc.announcer.services[SERVICE] == stage.door.port
