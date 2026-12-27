"""What the network can find, and how the studio, the page and OSC get at the clock."""

import random
import struct
import time

import pytest

from motion_studio.lightshow.sync import hub as hub_module, mdns
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.studio import Studio
from rhythms import frames, music
from standin import table


# -- multicast DNS -----------------------------------------------------------------------------
def records(message):
    """{(name, kind): (life, data)} of an answer."""
    head = struct.unpack_from("!6H", message)
    assert head[1] == 0x8400 and head[2] == head[4] == head[5] == 0
    at, found = 12, {}
    for _ in range(head[3]):
        name, at = mdns._name(message, at)
        kind, _, life, size = struct.unpack_from("!2HIH", message, at)
        found[name, kind] = life, message[at + 10:at + 10 + size]
        at += 10 + size
    assert at == len(message)
    return found


def question(name, kind=mdns.PTR, klass=1):
    return struct.pack("!6H", 7, 0, 1, 0, 0, 0) + mdns.pack_name(name.split(".")) + struct.pack("!2H", kind, klass)


def test_a_service_is_described_completely():
    one = mdns.Announcer(None, "motion-studio-ab12", "Motion Studio (Bühne)")
    found = records(one.message({"_osc._udp": 8000}, "192.168.4.1"))
    title = "motion studio (bühne)._osc._udp.local"
    assert mdns._name(found["_osc._udp.local", mdns.PTR][1], 0)[0] == title
    life, where = found[title, mdns.SRV]
    assert life == mdns.LIFE and struct.unpack_from("!3H", where)[2] == 8000 and mdns._name(where, 6)[0] == "motion-studio-ab12.local"
    assert found["motion-studio-ab12.local", mdns.A][1] == bytes((192, 168, 4, 1))
    assert {life for life, _ in records(one.message({"_osc._udp": 8000}, "192.168.4.1", 0)).values()} == {0}


def test_questions_are_understood_and_garbage_is_not():
    assert mdns.questions(question("_OSC._udp.local", klass=0x8001)) == [("_osc._udp.local", mdns.PTR, True)]
    # With a name that ends in another one, as others pack it.
    packed = struct.pack("!6H", 0, 0, 2, 0, 0, 0) + b"\4_osc\4_udp\5local\0" + struct.pack("!2H", 12, 1) + b"\5_os2l\4_tcp\xc0\x16" + struct.pack("!2H", 12, 1)
    assert [name for name, *_ in mdns.questions(packed)] == ["_osc._udp.local", "_os2l._tcp.local"]
    endless = struct.pack("!6H", 0, 0, 1, 0, 0, 0) + b"\xc0\x0c" + struct.pack("!2H", 12, 1)
    assert mdns.questions(endless) == []
    chance = random.Random(3)
    for number in range(3000):
        raw = bytearray(packed if number % 2 else chance.randbytes(chance.randrange(80)))
        for _ in range(chance.randrange(1, 4)):
            if raw:
                raw[chance.randrange(len(raw))] = chance.randrange(256)
        mdns.questions(bytes(raw))


# -- the hub --------------------------------------------------------------------------------------
@pytest.fixture
def studio():
    """A studio with a table of parameters, and without a network."""
    made = Studio()
    made.parameters, made.values = table()
    made.sync = Sync(made, network=False)
    made.clock = made.sync.clock
    yield made
    made.sync.close()


def test_the_settings_reach_the_clock_and_tapping_reaches_the_settings(studio, monkeypatch):
    sync, now = studio.sync, time.monotonic()
    studio.apply({"sync_source": "midi", "sync_offset": 120})
    sync.tick(now)
    assert studio.clock.pin == "midi" and studio.clock.offset == 0.12
    for number in range(4):
        monkeypatch.setattr(hub_module.time, "monotonic", lambda number=number: now + 1 + number * 0.5)
        sync.tap()
    assert studio.sync_source == "tap"
    sync.tick(now + 3)
    assert studio.clock.source == "tap" and studio.clock.tempo == pytest.approx(120)
    sync.nudge(-1000)
    assert studio.sync_offset == -500
    assert "tap" in {source["name"] for source in studio.status()["sync"]["sources"]}


def test_a_tempo_by_hand_goes_on_from_the_same_place(studio):
    sync, now = studio.sync, time.monotonic()
    for number in range(120):
        sync.tick(now + number / 60)
    before = studio.clock.beat
    sync.hold(150.0)
    for number in range(120, 180):
        sync.tick(now + number / 60)
    assert studio.clock.tempo == 150
    assert studio.clock.beat - before == pytest.approx(2.5, abs=0.1)


def test_everything_is_in_the_table_for_osc(studio):
    registry, sync = studio.parameters, studio.sync
    paths = {parameter.path for parameter in registry}
    assert {"/sync/tap", "/sync/downbeat", "/sync/earlier", "/sync/later", "/sync/offset", "/sync/tempo", "/sync/source"} <= paths
    registry.set("/sync/earlier", 1)
    registry.set("/sync/source", "prodj")
    assert studio.sync_offset == 10 and studio.sync_source == "prodj"
    registry.set("/sync/tempo", 133.0)
    sync.tick(time.monotonic())
    assert studio.clock.tempo == 133
    news = sync._news()
    assert news["/sync/bpm"] == "133.0" and news["/sync/now"] == "Tapped" and news["/sync/beat"] in (1, 2, 3, 4)
    assert sum(news[f"/sync/beat/{number}"] for number in (1, 2, 3, 4)) <= 1


def test_a_device_is_let_in_only_after_it_has_asked(studio):
    sync = studio.sync
    assert not sync.pair("10.0.0.5", True)
    sync.osc.mode = "paired"
    sync.osc.read(b"", "10.0.0.5", 5000, 1.0)
    assert sync.pair("10.0.0.5", True)
    studio.save()
    assert studio.osc_paired == ["10.0.0.5"] and Studio().osc_paired == ["10.0.0.5"]
    assert sync.pair("10.0.0.5", False)
    studio.save()
    assert Studio().osc_paired == []


def test_the_beat_is_found_beside_the_show(studio):
    sound, _ = music(125, seconds=8)
    begin = time.monotonic()
    for now, piece in frames(sound, begin=begin):
        studio.sync.tracker.hear(piece, now)
    until = begin + 10
    while not studio.clock.sources and time.monotonic() < until:
        time.sleep(0.05)
    assert studio.clock.sources[0]["tempo"] == pytest.approx(125, rel=0.01)


def test_a_studio_without_a_table_still_has_a_clock():
    studio = Studio()
    studio.parameters = None
    sync = Sync(studio, network=False)
    sync.tick(time.monotonic())
    assert sync.status()["osc"] is None and sync.osc is None
    sync.close()
