"""What the show listens to: inputs with a cable, phones, and computers in the network."""

import json
import socket
import sys
import textwrap
import time
from types import SimpleNamespace

import pytest

from motion_studio.lightshow import bluetooth, bus as system_bus, ears, link, sources
from motion_studio.lightshow.native import engine
from motion_studio.lightshow.sources import PIECE, SILENCE, Input


@pytest.fixture(scope="module")
def eng():
    eng = engine()
    eng.start(1)
    return eng


# -- choosing ----------------------------------------------------------------------------------------
class Fake:
    """Takes the place of every source. The ones called "silent" never give a sound."""

    def __init__(self, sound):
        self.input, self.works, self.heard, self.closed = sound, "silent" not in sound.name, "silent" not in sound.name, False

    ahead = 0.0

    def listen(self, _dt, _ago=0.0):
        return SILENCE

    def close(self):
        self.closed = True


@pytest.fixture()
def listening(studio, eng, monkeypatch):
    """The ears of a studio, a list of what is plugged in, and a clock that only moves when told to."""
    clock, hearing = [100.0], studio.ears
    monkeypatch.setattr(ears, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(hearing, "_open", Fake)
    hearing.invent, hearing.link = False, SimpleNamespace(chosen="", close=lambda: None)

    def later(*there, seconds=0.02):
        clock[0] += seconds
        if there:
            hearing.found = list(there)
        hearing.listen(eng, 1 / 60, 60)
        return hearing.source.input.name if hearing.source else ""

    return SimpleNamespace(ears=hearing, later=later, studio=studio)


WEBCAM, STEREO = Input("webcam", "Webcam", "camera"), Input("stereo", "Stereo", "line")
PHONE, LAPTOP = Input("phone:1", "Phone", "phone"), Input("computer:1", "Laptop", "computer")


def test_the_best_input_is_used_as_soon_as_it_is_there(listening):
    later, hearing = listening.later, listening.ears
    assert later() == "" and "No audio input" in hearing.problem
    assert later(WEBCAM) == "Webcam" and not hearing.problem
    webcam = hearing.source
    assert later() == "Webcam" and hearing.source is webcam, "nothing has changed, so it goes on without a gap"
    assert later(WEBCAM, STEREO) == "Stereo" and webcam.closed
    assert later(WEBCAM, STEREO, PHONE) == "Phone"
    assert later(WEBCAM) == "Webcam"


def test_what_somebody_has_chosen_comes_first(listening):
    later, studio = listening.later, listening.studio
    assert later(WEBCAM, STEREO) == "Stereo"
    studio.choose_input("webcam")
    assert later() == "Webcam" and later(STEREO) == "Stereo" and later(WEBCAM, STEREO) == "Webcam"
    studio.choose_input("")
    assert later() == "Stereo"


def test_a_computer_has_to_be_chosen_once(listening):
    later, studio = listening.later, listening.studio
    assert later(WEBCAM, LAPTOP) == "Webcam" and listening.ears.link.chosen == "webcam"
    assert [sound["known"] for sound in listening.ears.status()["inputs"]] == [True, False]
    studio.choose_input(LAPTOP.id, LAPTOP.name)
    assert later() == "Laptop" and listening.ears.link.chosen == LAPTOP.id
    studio.choose_input("")
    assert later(WEBCAM) == "Webcam" and later(WEBCAM, LAPTOP) == "Laptop"


def test_a_broken_input_does_not_keep_the_show_from_hearing_another_one(listening):
    later, broken = listening.later, Input("broken", "silent", "line")
    assert later(broken, WEBCAM) == "silent"
    assert later() == "Webcam" and later(seconds=30) == "Webcam" and later(seconds=40) == "silent"
    # One that has worked before gets its next chance soon.
    assert later(STEREO, WEBCAM) == "Stereo"
    listening.ears.source.works = False
    assert later() == "Webcam" and later(seconds=ears.REST + 0.1) == "Stereo"


def test_a_new_search_gives_a_broken_input_another_chance(listening):
    later, hearing, broken = listening.later, listening.ears, Input("broken", "silent", "line")
    later(broken, WEBCAM)
    assert later() == "Webcam" and hearing.failed("broken") and not hearing.failed("webcam")
    hearing.look()
    assert hearing.failed("broken")
    hearing.look(again=True)
    assert not hearing.failed("broken") and later() == "silent"


def test_a_test_sound_comes_out_where_the_music_of_a_phone_does(listening, monkeypatch):
    played = []
    monkeypatch.setattr(ears, "play_test", lambda device: not played.append(device))
    assert not listening.ears.test() and not played, "there is no output"
    listening.ears.speakers = [("jack", "Headphone jack")]
    assert listening.ears.test() and played == ["jack"]
    listening.studio.choose_speaker("off")
    assert not listening.ears.test()


def test_an_input_that_cannot_be_opened(listening, monkeypatch):
    def refuse(_sound):
        raise OSError("no such program")

    monkeypatch.setattr(listening.ears, "_open", refuse)
    assert listening.later(WEBCAM) == "" and listening.later() == ""


def test_music_of_a_phone_comes_out_somewhere(listening):
    hearing, studio = listening.ears, listening.studio
    assert hearing._speaker() == ""
    hearing.speakers = [("jack", "Headphone jack"), ("hdmi", "HDMI")]
    assert hearing._speaker() == "jack"
    for wanted, real in (("hdmi", "hdmi"), ("off", ""), ("unplugged", "jack")):
        studio.choose_speaker(wanted)
        assert hearing._speaker() == real


# -- inputs with a cable -------------------------------------------------------------------------------
LISTING = """\
**** List of CAPTURE Hardware Devices ****
card 1: C920 [HD Pro Webcam C920], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
card 3: Series [TASCAM DR Series], device 0: USB Audio [USB Audio]
card 4: C920_1 [HD Pro Webcam C920], device 0: USB Audio [USB Audio]
"""


def test_the_microphone_of_a_webcam_comes_last(monkeypatch):
    monkeypatch.setattr(sources.shutil, "which", lambda _: "/usr/bin/arecord")
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=LISTING))
    monkeypatch.setattr(sources, "_of_a_camera", lambda card: card in (1, 4))
    assert sources.sound_inputs() == [
        Input("plughw:CARD=Series,DEV=0", "TASCAM DR Series", "line"), Input("plughw:CARD=C920,DEV=0", "HD Pro Webcam C920", "camera"),
        Input("plughw:CARD=C920_1,DEV=0", "HD Pro Webcam C920 (2)", "camera")]


@pytest.fixture()
def recorder(tmp_path, monkeypatch):
    """A program in the place of arecord that plays a tone for a third of a second, and tee and aplay to go with it."""
    if sys.platform == "win32":
        pytest.skip("arecord exists on Linux")
    program = tmp_path / "arecord"
    program.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import math, struct, sys, time
        for i in range(30):
            sound = b"".join(struct.pack("<2h", *[int(9000 * math.sin((i * 441 + k) * 0.05))] * 2) for k in range(441))
            sys.stdout.buffer.write(sound[:-1]); sys.stdout.buffer.flush()
            sys.stdout.buffer.write(sound[-1:]); sys.stdout.buffer.flush()
            time.sleep(0.01)
        """))
    played = tmp_path / "played.raw"
    speaker = tmp_path / "aplay"
    speaker.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        with open({str(played)!r}, "wb") as file:       # it takes as much as can be heard, like a sound card
            begin, taken = time.monotonic(), 0
            while piece := sys.stdin.buffer.read(1764):
                file.write(piece)
                taken += 1
                time.sleep(max(0.0, begin + taken * 0.01 - time.monotonic()))
        """))
    for file in (program, speaker):
        file.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    return played


@pytest.mark.parametrize("make", [lambda: sources.Recorder(STEREO), lambda: sources.Phone(PHONE), lambda: sources.Phone(PHONE, "jack")], ids=["cable", "phone", "phone and speaker"])
def test_sound_is_heard_and_missed_when_it_is_gone(recorder, make):
    source, loudest, until = make(), 0, time.monotonic() + 10
    while source.works and time.monotonic() < until:
        sound = source.listen(1 / 60)
        assert len(sound) == PIECE
        loudest = max(loudest, *memoryview(sound).cast("h"))
        time.sleep(0.01)
    source.close()
    assert not source.works and source.heard and loudest > 8000
    if getattr(source, "speaker", ""):
        played = recorder.read_bytes()
        begin = next(at for at in range(0, len(played), 4) if any(played[at:at + 4]))
        assert len(played) - begin > 29.5 * 441 * 4 and max(memoryview(played).cast("h")) > 8000, "all of it has come out of the speaker"


def test_clicks_come_out_of_the_speaker_and_are_heard_once_a_second(recorder):
    source, heard, begin = sources.Clicks("jack"), [], time.monotonic()
    while time.monotonic() < begin + 2.6:
        now = time.monotonic() - begin
        if max(memoryview(source.listen(1 / 60)).cast("h")) > 8000 and (not heard or now - heard[-1] > 0.5):
            heard.append(now)
        time.sleep(0.005)
    source.close()
    assert len(heard) == 2 and heard[1] - heard[0] == pytest.approx(1.0, abs=0.08)
    assert max(memoryview(recorder.read_bytes()).cast("h")) > 15000


# -- the picture and the sound at the same time ------------------------------------------------------------
def test_an_older_piece_is_found_although_the_sound_comes_in_jumps():
    recent, now, at = sources.Recent(), 50.0, 0
    for step in range(200):             # each sound has its own number. They come in pieces of 40 ms, a little early or late
        now = 50.0 + step * 0.04
        recent.add(b"".join((number % 30000).to_bytes(2, "little") * 2 for number in range(at, at + 1764)), now + (step % 3) * 0.004)
        at += 1764
    found = []
    for part in range(8):               # what a picture gets every 5 ms
        piece = memoryview(recent.piece(now + part * 0.005, 0.15)).cast("h")
        assert list(piece[::2]) == [(piece[0] + number) % 30000 for number in range(len(piece) // 2)], "without a seam"
        found.append(piece[-1])
    steps = [(after - before) % 30000 for before, after in zip(found, found[1:], strict=False)]
    assert all(200 < step < 240 for step in steps), "evenly, although nothing new has come"
    assert (at - 1 - found[0]) % 30000 / sources.RATE == pytest.approx(0.15, abs=0.02)
    assert memoryview(recent.piece(now)).cast("h")[-1] == (at - 1) % 30000, "the newest one"


@pytest.mark.parametrize("ahead, offset, ago, shift", [(0.13, 0, 0.13, 0), (0.13, 80, 0.05, 0.08), (0.13, 300, 0.0, 0.13), (0.13, -100, 0.23, -0.1), (0.0, 0, 0, 0), (0.0, 50, 0, 0), (0.0, -100, 0.1, -0.1), (None, -100, 0, 0)])
def test_the_picture_moves_when_the_music_can_be_heard(listening, ahead, offset, ago, shift):
    asked, beats = [], []
    listening.later(PHONE)
    source = listening.ears.source
    source.ahead, source.listen = ahead, lambda _dt, ago: asked.append(ago) or SILENCE
    listening.ears.beat = SimpleNamespace(hear=lambda _sound, when: beats.append(when), forget=lambda: None)
    listening.studio.apply({"sync_offset": offset})
    listening.later()
    now = ears.time.monotonic()
    assert asked == [pytest.approx(ago)] and beats == [pytest.approx(now + shift)], "the beat is not moved twice"


SINKS = [("alsa_output.usb-Player.analog-stereo", "Player"), ("pi_home_both", ""), ("alsa_output.platform-3f00b840.mailbox.stereo-fallback", "bcm2835 Headphones"), ("alsa_output.platform-3f902000.hdmi.hdmi-stereo", "vc4-hdmi")]


def test_with_a_mixer_the_music_goes_where_pi_home_says(monkeypatch, tmp_path):
    things = [{"info": {"props": {"media.class": "Audio/Sink", "node.name": name, "alsa.card_name": card}}} for name, card in SINKS]
    things += [{"info": None}, {}, {"info": {"props": {"media.class": "Audio/Source", "node.name": "webcam"}}}, {"info": {"props": {"media.class": "Audio/Sink", "node.name": "no; good"}}}]
    monkeypatch.setattr(sources, "MIXER", tmp_path)
    monkeypatch.setattr(sources.shutil, "which", lambda name: name)
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=json.dumps(things)))
    monkeypatch.setenv("PI_HOME", "1")
    found = sources.speakers()
    assert [name for _, name in found] == ["As set in Pi Home", "TV or monitor (HDMI)", "Audio jack", "TV and audio jack together", "Player"]
    assert found[0][0] == "pipewire" and found[2][0] == "pipewire:NODE=alsa_output.platform-3f00b840.mailbox.stereo-fallback"
    monkeypatch.setattr(sources, "MIXER", tmp_path / "nothing")
    monkeypatch.setattr(sources, "_listing", lambda _program: [("Headphones", "bcm2835 Headphones", 0, 0)])
    assert sources.speakers() == [("sysdefault:CARD=Headphones", "Headphone jack")]


# -- Bluetooth -------------------------------------------------------------------------------------------
class Bus:
    """The system bus with a Raspberry Pi on it."""

    def __init__(self):
        self.radios, self.phones, self.playing, self.said = {"hci0": True}, {}, [], []

    def phone(self, radio, address, name, **facts):
        self.phones[f"/org/bluez/{radio}/dev_{address.replace(':', '_')}"] = {"Address": address, "Alias": name, "Paired": True, "Trusted": False, "Connected": True, **facts}

    def __call__(self, *words):
        self.said.append(words)
        return []

    def objects(self, service, _root):
        if service == "org.bluez":
            return {"/org/bluez": {"org.bluez.AgentManager1": {}}, **{f"/org/bluez/{name}": {bluetooth.ADAPTER: {"Powered": on}} for name, on in self.radios.items()},
                     **{path: {bluetooth.DEVICE: facts} for path, facts in self.phones.items()}}
        return {f"{path}/a2dpsnk/source": {bluetooth.PCM: {"Device": path, "Transport": "A2DP-sink", "Mode": "source"}} for path in self.playing}


@pytest.fixture()
def bus(monkeypatch):
    bus = Bus()
    monkeypatch.setattr(bluetooth, "ask", bus)
    monkeypatch.setattr(bluetooth, "objects", bus.objects)
    monkeypatch.setattr(bluetooth.shutil, "which", lambda name: name)
    monkeypatch.setattr(bluetooth, "_built_in", lambda path: path.endswith("hci0"))
    return bus


def test_a_phone_becomes_an_input_and_is_trusted(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    radio.look()
    assert radio.ready and radio.inputs == [] and radio.paired == [("AA:BB:CC:DD:EE:FF", "Pixel", True)]
    assert any(words[-3:] == ("Trusted", "b", "true") for words in bus.said), "or else BlueZ refuses its music"
    bus.playing = list(bus.phones)
    radio.look()
    radio.look()
    assert radio.inputs == [Input("phone:AA:BB:CC:DD:EE:FF", "Pixel", "phone")]
    assert sum("SoftVolume" in words for words in bus.said) == 1
    assert radio.forget("AA:BB:CC:DD:EE:FF") and "RemoveDevice" in bus.said[-1] and not radio.forget("11:22:33:44:55:66")


def test_bluez_is_only_asked_when_something_can_have_changed(bus, monkeypatch, tmp_path):
    clock, real = [1000.0], bus.objects
    monkeypatch.setattr(bluetooth, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(bluetooth, "RADIOS", tmp_path)
    monkeypatch.setattr(bluetooth, "objects", lambda service, root: asked.append(service) or real(service, root))
    radio, asked = bluetooth.Bluetooth(), []

    def questions(seconds):
        asked.clear()
        for _ in range(seconds // 2):
            clock[0] += 2
            radio.look()
        return asked.count("org.bluez")

    (tmp_path / "hci0").mkdir()
    assert questions(10) == 5 and radio.ready
    questions(20)
    assert questions(600) == 10, "nobody is there"
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    (tmp_path / "hci0-12").mkdir()
    assert questions(2) == 1 and radio.paired, "a phone has come"
    bus.playing = list(bus.phones)
    assert questions(2) == 1 and radio.inputs, "and its music a moment later"
    questions(20)
    assert questions(600) == 60, "the kernel does not tell when it stops to offer its music"
    (tmp_path / "hci0-12").rmdir()
    next(iter(bus.phones.values()))["Connected"] = False
    assert questions(2) == 1 and not radio.inputs and not radio.paired[0][2]
    questions(20)
    assert radio.forget("AA:BB:CC:DD:EE:FF") and questions(4) == 2
    questions(20)
    radio.again()
    assert questions(4) == 2, "somebody looks at the list"
    bus.radios["hci0"] = False
    questions(120)
    assert questions(60) == 6, "a radio that does not go on gets another chance"


def test_a_controller_is_no_phone(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Xbox Wireless Controller", Icon="input-gaming")
    bus.phone("hci0", "AA:BB:CC:DD:EE:00", "Pixel", Icon="phone")
    radio.look()
    assert radio.paired == [("AA:BB:CC:DD:EE:00", "Pixel", True)] and not radio.forget("AA:BB:CC:DD:EE:FF")


def test_a_dongle_is_better_than_the_radio_beside_the_wifi(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    radio.look()
    assert radio.adapter == "/org/bluez/hci0"
    bus.radios["hci1"] = False
    radio.look()
    assert radio.adapter == "/org/bluez/hci1" and radio.paired == []
    changes = [(words[2], *words[4:]) for words in bus.said if words[0] == "set-property"]
    assert ("/org/bluez/hci0", "Powered", "b", "false") in changes and ("/org/bluez/hci1", "Powered", "b", "true") in changes
    bus.radios.clear()
    radio.look()
    assert not radio.ready and not radio.show(True)


def test_without_bluetooth_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(bluetooth.shutil, "which", lambda _name: None)
    monkeypatch.setattr(bluetooth, "objects", lambda *_: pytest.fail("there is nobody to ask"))
    bluetooth.Bluetooth().look()


@pytest.mark.skipif(sys.platform == "win32", reason="the helper is a shell script")
def test_new_phones_get_their_questions_answered(bus, tmp_path, monkeypatch):
    helper, answers = tmp_path / "bluetoothctl", tmp_path / "answers"
    helper.write_text(f'#!/bin/sh\nread a; printf "Authorize service 0000110d (yes/no): "; read b; echo "$a $b" > {answers}; sleep 9\n')
    helper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    radio = bluetooth.Bluetooth()
    radio.look()
    assert radio.show(True) and 100 < radio.visible <= bluetooth.VISIBLE
    until = time.monotonic() + 5
    while not (answers.exists() and answers.read_text()) and time.monotonic() < until:
        time.sleep(0.02)
    assert answers.read_text().split() == ["default-agent", "yes"]
    radio.close()
    assert not radio.visible and bus.said[-1][-3:] == ("Discoverable", "b", "false")


def test_nonsense_from_the_bus_is_no_answer(monkeypatch):
    for answer in (SimpleNamespace(returncode=1, stdout="", stderr="no"), SimpleNamespace(returncode=0, stdout="a{oa", stderr=""), SimpleNamespace(returncode=0, stdout="a{sv} 2 \"a\"", stderr="")):
        monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, answer=answer, **__: answer)
        assert system_bus.objects("org.bluez", "/") == {}


def test_the_same_answer_of_the_bus_is_not_read_again(monkeypatch):
    said, reads, real = ['a{oa{sa{sv}}} 1 "/a" 1 "b" 1 "On" b true\n'], [], system_bus.read
    monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0, stdout=said[0], stderr=""))
    monkeypatch.setattr(system_bus, "read", lambda text: reads.append(text) or real(text))
    assert all(system_bus.objects("org.test", "/") == {"/a": {"b": {"On": True}}} for _ in range(3)) and len(reads) == 1
    said[0] = said[0].replace("true", "false")
    assert system_bus.objects("org.test", "/") == {"/a": {"b": {"On": False}}} and len(reads) == 2


def test_what_devices_tell_about_themselves_is_understood(monkeypatch):
    """busctl cannot put this into JSON, and then there was no Bluetooth at all."""
    said = ('a{oa{sa{sv}}} 1 "/org/bluez/hci0/dev_1" 1 "org.bluez.Device1" 5 "Name" s "Caf\\xc3\\xa9 \\"pad\\"" "RSSI" n -61 '
            '"ManufacturerData" a{qv} 2 76 ay 2 16 5 6 ay 0 "ServiceData" a{sv} 0 "Connected" b false\n')
    monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0, stdout=said, stderr=""))
    assert system_bus.objects("org.bluez", "/") == {"/org/bluez/hci0/dev_1": {"org.bluez.Device1": {
        "Name": 'Caf\u00e9 "pad"', "RSSI": -61, "ManufacturerData": {76: [16, 5], 6: []}, "ServiceData": {}, "Connected": False}}}
    assert system_bus.read("") == [] and system_bus.read('s(sb)d "a" "b" true 1.5\n') == ["a", ("b", True), 1.5]


# -- computers -------------------------------------------------------------------------------------------
STUDIO, LAPTOP_ID = bytes(range(16)), bytes(range(16, 32))


class Laptop:
    """Speaks the language of the app in the folder ``link``."""

    def __init__(self, studio, name="Laptop", identity=LAPTOP_ID):
        self.to, self.name, self.id = ("127.0.0.1", studio.port), name, identity
        self.ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ear.settimeout(2)

    def say(self, message):
        self.ear.sendto(message, self.to)

    def ask(self, message):
        self.say(message)
        return self.ear.recv(100)

    def hello(self):
        """The state that the studio answers with."""
        answer = self.ask(link.MAGIC + b"\x02" + self.id + b"12345678" + self.name.encode())
        assert answer[:5] == link.MAGIC + b"\x03" and answer[6:14] == b"12345678" and answer[14:30] == STUDIO and b"Motion Studio" in answer[30:]
        return answer[5]

    def sound(self, number, sample=1000, frames=300):
        self.say(link.MAGIC + b"\x04" + self.id + number.to_bytes(4, "big") + sample.to_bytes(2, "little") * 2 * frames)


@pytest.fixture()
def network():
    known = {}
    studio = link.Link(port=0, known=known, identity=STUDIO)
    studio.start()
    yield studio
    studio.close()
    studio.join(3)


def soon(true):
    until = time.monotonic() + 3
    while not true() and time.monotonic() < until:
        time.sleep(0.01)
    return true()


def test_a_computer_finds_the_studio_and_sends_when_it_is_chosen(network):
    laptop = Laptop(network)
    assert laptop.ask(link.MAGIC + b"\x01" + b"abcdefgh")[5:14] == b"\x00abcdefgh" and network.inputs() == [], "a question leaves no trace"
    assert laptop.hello() == link.WAIT
    sound = network.inputs()[0]
    assert sound == Input(f"computer:{LAPTOP_ID.hex()}", "Laptop", "computer")
    network.known[sound.id] = "Laptop"
    assert laptop.hello() == link.OTHER
    network.chosen = sound.id
    assert laptop.hello() == link.LISTEN
    source = sources.Computer(sound, network)
    assert source.listen(0) == SILENCE
    for number in range(1, 6):
        laptop.sound(number)
    assert soon(lambda: source.listen(0) == (1000).to_bytes(2, "little") * (PIECE // 2))
    time.sleep(sources.PAUSE + 0.05)
    assert source.listen(0) == SILENCE, "the music has been stopped"


def test_sound_that_comes_late_is_left_out(network):
    laptop = Laptop(network)
    laptop.hello()
    computer = network._computers[f"computer:{LAPTOP_ID.hex()}"]
    laptop.sound(100, 1)
    laptop.sound(102, 2)
    laptop.sound(101, 3)
    laptop.sound(102, 4)
    laptop.sound(103, 5)
    assert soon(lambda: computer.number == 103) and set(memoryview(bytes(computer.sound)).cast("h")) == {1, 2, 5}
    laptop.sound(5_000_000, 6)     # the app has been started again
    assert soon(lambda: computer.number == 5_000_000)
    for number in range(200):
        laptop.sound(5_000_001 + number)
    assert soon(lambda: computer.number == 5_000_200) and len(computer.sound) == link.KEEP


@pytest.mark.parametrize("message", [b"", b"MSL1", b"MSL1\x02", b"MSL1\x02" + b"x" * 20, b"MSL1\x04" + b"x" * 40, b"MSL1\x09" + b"x" * 40, b"GET / HTTP/1.1\r\n\r\n", bytes(3000)])
def test_other_messages_change_nothing(network, message):
    laptop = Laptop(network)
    laptop.say(message)
    assert laptop.hello() == link.WAIT and len(network.inputs()) == 1


def test_ticks_of_midi_clock_are_passed_on_if_the_computer_is_known(network):
    laptop, ticks = Laptop(network), []
    network.ticks = lambda *tick: ticks.append(tick[:5])
    # The same bytes are in link/src/wire.rs.
    tick = b"MSL1\x05" + LAPTOP_ID + bytes((0, 0, 0, 0, 0, 0x16, 0xE3, 0x60, 0, 0, 0, 97, 3))
    laptop.say(tick)
    laptop.hello()
    laptop.say(tick)
    laptop.hello()
    assert ticks == []
    number = f"computer:{LAPTOP_ID.hex()}"
    network.known[number] = "Laptop"
    laptop.say(tick[:-1])
    laptop.say(tick)
    assert soon(lambda: ticks) == [(number, "Laptop", 1_500_000, 97, 3)]


def test_names_are_harmless_and_there_is_a_limit(network):
    for number in range(link.MOST + 4):
        laptop = Laptop(network, "Evil\n\x1b[31m" + "x" * 90 if number else "", bytes([number]) * 16)
        laptop.ear.settimeout(0.3)
        if number < link.MOST:
            laptop.hello()
        else:
            with pytest.raises(TimeoutError):
                laptop.hello()
    names = {sound.name for sound in network.inputs()}
    assert len(network.inputs()) == link.MOST and names == {"Computer", "Evil[31m" + "x" * 32}


def test_a_computer_that_has_left_disappears(network, monkeypatch):
    laptop = Laptop(network)
    laptop.hello()
    monkeypatch.setattr(link, "GONE", 0.05)
    time.sleep(0.1)
    assert network.inputs() == []


def test_the_studio_tells_that_a_computer_is_there(studio, monkeypatch):
    monkeypatch.setattr(ears, "sound_inputs", lambda: [STEREO])
    monkeypatch.setattr(ears, "speakers", lambda: [])
    asked = []
    monkeypatch.setattr(ears, "Bluetooth", lambda: SimpleNamespace(look=lambda: None, again=lambda: asked.append(1), inputs=[PHONE], paired=[], ready=False, visible=0, close=lambda: None))
    monkeypatch.setattr(ears, "Link", lambda **_: SimpleNamespace(start=lambda: None, inputs=lambda: [LAPTOP], chosen="", close=lambda: None))
    hearing = ears.Ears(studio)
    assert soon(lambda: studio.notes == 1) and "Laptop" in studio.toast[0] and hearing.found == [LAPTOP, PHONE, STEREO]
    hearing.look()
    time.sleep(0.1)
    assert studio.notes == 1, "once is enough"
    assert asked, "whoever opens the page for sound wants to see the phones that are there now"
    hearing.close()
