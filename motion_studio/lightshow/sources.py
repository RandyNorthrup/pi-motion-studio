"""What the light show can listen to: sound inputs, a phone, a computer, and music of its own.

``record`` opens one of them and ``player`` a speaker, as a program with a pipe to the
mixer. The sound has 16 bits, two sides, 44100 times a second. Nothing is kept longer
than a second and a half, and nothing is sent anywhere.
"""

from collections import Counter, namedtuple
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np

from .native import WINDOW

RATE = 44100
PIECE = WINDOW * 4              # bytes of a piece of sound: two sides with 16 bits
DEAF = 1.5                      # seconds without any sound data until an input counts as lost
STOCK = {"computer": 0.03, "phone": 0.12, "line": 0.015, "camera": 0.015, "inside": 0.07, "player": 0.015}  # seconds that the mixer keeps of each, because it comes in jumps. Bluetooth is late by up to a tenth of a second now and then
PATIENT = "computer", "phone", "inside"         # those send nothing while they are silent
BUFFER = 0.14                   # seconds of music that the player has in stock
STEP, LONG_STEP = 0.01, 0.028   # seconds of music that it takes at once, and with PipeWire. That works in the steps of whoever has the shortest ones: with 10 ms it needs twice as much of the processor, and misses some
AHEAD, LONGER = 0.13, 0.035     # seconds from when music goes to the player until it can be heard, less the time that a picture takes to the display, and what the long steps add to that. See ``ahead``
MIXER = Path("/usr/share/alsa/alsa.conf.d/50-pipewire.conf")    # lets aplay play through PipeWire, which Pi Home sets up
BOTH = "pi_home_both"           # its output for the TV and the audio jack together
WIRELESS, FAR = "bluez_output.", 0.2        # how PipeWire calls headphones and speakers with Bluetooth, and by how many seconds those are late as long as they have not said it. Many never do

INSIDE = "Other apps"
OURS = "motion_studio_"         # the names of what we connect to PipeWire begin with this
APPS = 2.0                      # seconds between two looks for other apps that have begun to play

# ``kind`` is "computer", "phone", "line" for anything with a cable, "camera" for the simple microphone of a webcam, or "inside" for what the Raspberry Pi plays itself.
Input = namedtuple("Input", "id name kind")
Speaker = namedtuple("Speaker", "id name usual late kind", defaults=(False, 0.0, ""))        # ``usual``: it plays if nobody has chosen anything. ``late``: seconds that the way to it takes, for headphones with Bluetooth. ``kind``: "hdmi", "jack", "usb", "bluetooth", or nothing
SCREEN, JACK = "TV or monitor", "Audio jack"


def _listing(program):
    """The sound cards that arecord or aplay knows, as (id, name, number of the card, number of its device)."""
    if not shutil.which(program):
        return []
    try:
        text = subprocess.run([program, "-l"], capture_output=True, text=True, timeout=5, check=False, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [(card, name, int(number), int(device)) for number, card, name, device in
            re.findall(r"^card (\d+): (\S+) \[(.*?)\], device (\d+):", text, re.MULTILINE)]


def _of_a_camera(number):
    """Whether a sound card belongs to a webcam."""
    return any(Path(f"/sys/class/sound/card{number}/device").resolve().parent.glob("*/video4linux"))


def sound_inputs():
    """Everything with a cable: audio interfaces, recorders, microphones, webcams. The best come first."""
    seen, found = Counter(), []
    for card, name, number, device in _listing("arecord"):
        seen[name] += 1
        found.append(Input(f"plughw:CARD={card},DEV={device}", name if seen[name] == 1 else f"{name} ({seen[name]})", "camera" if _of_a_camera(number) else "line"))
    found.sort(key=lambda sound: sound.kind == "camera")
    return [*found, *([Input("inside", INSIDE, "inside")] if MIXER.exists() and shutil.which("pw-record") else [])]


def _on_the_way(thing):
    """By how many seconds a pair of headphones is late. PipeWire knows it from the first time on that they play."""
    for one in ((thing.get("info") or {}).get("params") or {}).get("Latency") or ():
        if one.get("direction") == "Input" and one.get("minNs"):
            return round(min(1.0, one["minNs"] / 1e9), 3)
    return FAR


def displays():
    """Whether something is plugged into each HDMI port, by the number of the port. The kernel has noticed it already, so nobody has to ask the port."""
    found = {}
    for place in sorted(Path("/sys/class/drm").glob("card*-HDMI-A-*/status")):
        with contextlib.suppress(OSError, ValueError):
            found[int(place.parent.name.rpartition("-")[2]) - 1] = place.read_text(encoding="ascii").strip() != "disconnected"
    return found


def _unplugged(about, routes):
    """Whether an output of PipeWire leads to a plug with nothing in it. ``routes``: the ways out of each device. Only HDMI knows that, all others say nothing about it."""
    ways = [way.get("available") for way in routes.get(about.get("device.id"), ()) if way.get("direction") == "Output" and about.get("card.profile.device") in (way.get("devices") or ())]
    return bool(ways) and all(way == "no" for way in ways)


def _told_apart(speakers):
    """Two of the same kind get numbers."""
    seen = Counter()
    for speaker in speakers:
        seen[speaker.name] += 1
        yield speaker if seen[speaker.name] == 1 else speaker._replace(name=f"{speaker.name} ({seen[speaker.name]})")


def _mixed():
    """The outputs of PipeWire, which lets all programs play at once. Nothing without it.

    Pi Home has one more for the TV and the audio jack together. Here, both of them can be on, so that is not listed.
    """
    if not MIXER.exists() or not shutil.which("pw-dump"):
        return []
    try:
        things = json.loads(subprocess.run(["pw-dump"], capture_output=True, timeout=5, check=True).stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    found, usual = [], ""
    routes = {thing.get("id"): ((thing.get("info") or {}).get("params") or {}).get("EnumRoute") or () for thing in things}
    for thing in things:
        for fact in thing.get("metadata") or ():
            if fact.get("key") == "default.audio.sink" and isinstance(fact.get("value"), dict):
                usual = fact["value"].get("name", "")
        about = (thing.get("info") or {}).get("props") or {}
        name = str(about.get("node.name", ""))
        if about.get("media.class") != "Audio/Sink" or not re.fullmatch(r"[\w.:-]+", name):
            continue
        if name == BOTH or _unplugged(about, routes):
            continue
        if "hdmi" in name:
            place, label, kind = 1, SCREEN, "hdmi"
        elif "mailbox" in name or "Headphones" in str(about.get("alsa.card_name", "")):
            place, label, kind = 2, JACK, "jack"
        else:
            place, label, kind = 3, str(about.get("alsa.card_name") or about.get("node.description") or name), "bluetooth" if name.startswith(WIRELESS) else "usb" if ".usb-" in name else ""
        found.append((place, label, name, _on_the_way(thing) if kind == "bluetooth" else 0.0, kind))
    return [*_told_apart(Speaker(f"pipewire:NODE={name}", label, name == usual or usual == BOTH and place < 3, late, kind) for place, label, name, late, kind in sorted(found))]


def speakers():
    """Everything that sound can come out of."""
    if mixed := _mixed():
        return mixed
    known = {"Headphones": (JACK, "jack", None), "vc4hdmi": (SCREEN, "hdmi", 0), "vc4hdmi0": (SCREEN, "hdmi", 0), "vc4hdmi1": (SCREEN, "hdmi", 1)}
    plugged, found = displays(), []
    for card, name in {card: name for card, name, _, _ in _listing("aplay")}.items():
        label, kind, port = known.get(card, (name, "", None))
        if plugged.get(port, True):
            found.append(Speaker(f"sysdefault:CARD={card}", label, kind=kind))
    return [*_told_apart(found)]


def _as_ours():
    """The surroundings of a player. PipeWire gets its name, and leaves it at its output when somebody chooses another one for all apps: here, that is up to the mixer."""
    return {**os.environ, "PIPEWIRE_ALSA": f"{{ node.name = {OURS}speaker, node.dont-move = true }}"}


def play_test(device):
    """Two short notes for somebody who wants to know where the sound comes out. Waits until they are over. Returns whether that worked."""
    t = np.arange(int(RATE * 0.45)) / RATE
    notes = np.concatenate([np.sin(2 * np.pi * pitch * t) * np.exp(-t * 7) for pitch in (523.25, 783.99)]) * 0.35
    sound = np.repeat((notes * 32767).astype("<i2"), 2).tobytes()
    try:
        return not subprocess.run(["aplay", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE)], input=sound, env=_as_ours(),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False).returncode
    except (OSError, subprocess.SubprocessError):
        return False


class Music:
    """A made-up tune with drums, for demonstrations and for a studio without any input."""

    def __init__(self, seed=3):
        rng, seconds = np.random.default_rng(seed), 16
        t = np.arange(RATE * seconds) / RATE
        beat = t % 0.5
        low = np.sin(2 * np.pi * (50 * beat + 14 * (1 - np.exp(-beat * 30)))) * np.exp(-beat * 9)
        notes = np.array([110, 130.8, 164.8, 98, 110, 146.8, 174.6, 123.5])[(t // 2).astype(int) % 8]
        phase = 2 * np.pi * np.cumsum(notes) / RATE
        tune = sum(np.sin(phase * k) / k for k in (1, 2, 3, 4)) * (0.6 + 0.4 * np.sin(2 * np.pi * t / 4))
        lead = np.sin(phase * np.array([4, 5, 6, 8])[(t * 4).astype(int) % 4]) * np.exp(-(t % 0.25) * 8)
        hiss = np.diff(rng.normal(0, 1, len(t) + 1)) * np.exp(-((t + 0.25) % 0.5) * 28)
        part = 0.65 + 0.35 * np.sin(2 * np.pi * t / seconds)
        both = np.stack([low + 0.24 * tune + 0.3 * lead * part + 0.14 * hiss, low + 0.24 * tune + 0.22 * lead + 0.16 * hiss * part])
        self._sound = np.tile((both * 0.4 * 32767).clip(-32768, 32767).T.astype("<i2"), (2, 1)).tobytes()
        self._length, self._at = RATE * seconds, 0.0

    def listen(self, dt):
        self._at = (self._at + dt * RATE) % self._length
        at = int(self._at) * 4
        return self._sound[at:at + PIECE]


def _recorder(device, latency=200000):
    return ["arecord", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), f"--buffer-time={latency}", "--period-time=10000"]


class Program:
    """A program that brings sound to the mixer, or takes it from there. ``file`` is where. It ends with ``close``."""

    def __init__(self, command, *, takes=False, env=None):
        self._program = subprocess.Popen(command, env=env, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE if takes else subprocess.DEVNULL, stdout=subprocess.DEVNULL if takes else subprocess.PIPE)
        self._pipe = self._program.stdin if takes else self._program.stdout
        self.file = self._pipe.fileno()
        try:
            os.set_blocking(self.file, False)
            if takes and sys.platform == "linux":
                import fcntl  # noqa: PLC0415 (only on Linux)
                fcntl.fcntl(self.file, fcntl.F_SETPIPE_SZ, 4096)        # what waits here makes the sound late
        except OSError:
            self.close()
            raise

    def close(self):
        """The mixer must not use the file any more."""
        with contextlib.suppress(OSError):      # what the player has not taken is of no use now
            self._pipe.close()
        self._program.terminate()
        try:
            self._program.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self._program.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):        # a device that hangs keeps its program as well. Nothing else may wait for that
                self._program.wait(timeout=1)


def _told(*command):
    """What a program says, or nothing if it does not work."""
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=2, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _usual_output():
    """How PipeWire calls the output that all apps have."""
    usual = re.search(r"value:'(\{.*?\})'", _told("pw-metadata", "-n", "default", "0", "default.audio.sink"))
    try:
        return json.loads(usual[1])["name"] if usual else ""
    except (ValueError, KeyError):
        return ""


def _connections(listing, output):
    """What plays at an output, except for ourselves, and what our recorder hears: two sets of (id of what plays, id of our side for it), from the answer of pw-link. The first one is about sides, so there is also whether anything plays at all."""
    sides, plays, apps, through, hears, at = {}, [], [], False, set(), ("", "", "")         # the way from ``BOTH`` to the TV is always connected, so that only counts if something plays ``through`` there
    for line in listing.splitlines():
        found = re.match(r"\s*(\d+)\s+(?:(\|<-)\s+(\d+)\s+)?(.*):\w+?_(\w+)$", line)
        if not found:
            continue
        number, into, source, name, side = found.groups()
        if not into:
            at = number, name, side
            if name == f"{OURS}inside":
                sides[side] = number
        elif at[1] == f"{OURS}inside":
            hears.add((source, at[0]))
        elif at[1] == output and not name.startswith(OURS):
            plays.append((source, at[2]))
            apps.append(not name.startswith(f"output.{BOTH}"))
        elif at[1] == BOTH and not name.startswith(OURS):
            through = True
    return {(source, sides[side]) for source, side in plays if side in sides}, hears, any(app or through for app in apps)


def others_play():
    """Whether another app plays at the usual output now."""
    return _connections(_told("pw-link", "-i", "-l", "-I"), _usual_output())[2]


class Apps(Program):
    """What other apps play at the usual output, before its volume. An output can be recorded as a whole, but then what the mixer plays there itself would count once more. So each app is connected by itself."""

    def __init__(self):
        super().__init__(["pw-record", "-P", f"{{ node.name = {OURS}inside }}", "--target", "0", "--latency", "20ms", "--raw", "--format", "s16", "--rate", str(RATE), "--channels", "2", "-"])
        self._due = 0.0

    def look(self, now):
        """Connect those that have come, and leave those that play somewhere else now."""
        if now < self._due:
            return
        self._due = now + APPS
        wanted, there, _ = _connections(_told("pw-link", "-i", "-l", "-I"), _usual_output())
        for pair in wanted - there:
            _told("pw-link", *pair)
        for pair in there - wanted:
            _told("pw-link", "-d", *pair)


class Feed:
    """An input whose sound comes by itself, see link.py."""

    file = -1

    def close(self):
        pass


def record(sound):
    """Open an input. Raises OSError if that is not possible."""
    if sound.kind == "computer":
        return Feed()
    if sound.kind == "phone":
        return Program(_recorder(f"bluealsa:DEV={sound.id.removeprefix('phone:')},PROFILE=a2dp", latency=100000))
    if sound.kind == "inside":
        return Apps()
    return Program(_recorder(sound.id))


def _is_mixed(device):
    """Whether an output is one of PipeWire."""
    return device.startswith("pipewire:")


def player(device):
    """Open an output."""
    step = LONG_STEP if _is_mixed(device) else STEP
    return Program(["aplay", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), f"--buffer-time={BUFFER * 1e6:.0f}", f"--period-time={step * 1e6:.0f}"], takes=True, env=_as_ours())


def ahead(device):
    """By how many seconds what an output gets now has to move the picture later, so that both come together. The stock of the mixer comes on top of that."""
    return AHEAD + LONGER * _is_mixed(device)


def clicks():
    """A short tone of 2000 Hz that fades away, for somebody who wants to match the picture and the sound."""
    t = np.arange(RATE // 50) / RATE
    return np.repeat((np.sin(2 * np.pi * 2000 * t) * (1 - t * 50) ** 2 * 20000).astype("<i2"), 2).tobytes()
