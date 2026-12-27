"""What the light show can listen to: sound inputs, a phone, a computer, and music of its own.

Every source has ``listen``, which never waits and returns a piece of sound: 16
bits, two sides, 44100 times a second. Usually that is the newest one. The music
of a phone needs a moment to the speaker, so there the picture gets an older one.
Nothing is kept longer than half a second, and nothing is sent anywhere.
"""

from collections import Counter, namedtuple
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import numpy as np

from .native import WINDOW

RATE = 44100
PIECE = WINDOW * 4              # bytes of a piece of sound: two sides with 16 bits
SILENCE = bytes(PIECE)
DEAF = 1.5                      # seconds without any sound data until an input counts as lost
PAUSE = 0.15                    # seconds without any until a phone or a computer counts as silent
RECENT = PIECE + RATE // 2 * 4  # bytes of sound that are kept
BUFFER = 0.14                   # seconds of music that the player has in stock
AHEAD = 0.13                    # seconds from when music goes to the player until it can be heard, less the time that a picture takes to the display. Measured, see docs/SYNC.md
MIXER = Path("/usr/share/alsa/alsa.conf.d/50-pipewire.conf")    # lets aplay play through PipeWire, which Pi Home sets up

RELAY = Path(__file__).with_name("relay.py")

# ``kind`` is "computer", "phone", "line" for anything with a cable, or "camera" for the simple microphone of a webcam.
Input = namedtuple("Input", "id name kind")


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
    return sorted(found, key=lambda sound: sound.kind == "camera")


def _mixed():
    """The outputs of PipeWire, as (device, name). It lets all programs play at once, and has one output for several speakers. Nothing without it."""
    if not MIXER.exists() or not shutil.which("pw-dump"):
        return []
    try:
        things = json.loads(subprocess.run(["pw-dump"], capture_output=True, timeout=5, check=True).stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    found = []
    for thing in things:
        about = (thing.get("info") or {}).get("props") or {}
        name = str(about.get("node.name", ""))
        if about.get("media.class") != "Audio/Sink" or not re.fullmatch(r"[\w.:-]+", name):
            continue
        if name == "pi_home_both":
            place, label = 3, "TV and audio jack together"
        elif "hdmi" in name:
            place, label = 1, "TV or monitor (HDMI)"
        elif "mailbox" in name or "Headphones" in str(about.get("alsa.card_name", "")):
            place, label = 2, "Audio jack"
        else:
            place, label = 4, str(about.get("alsa.card_name") or about.get("node.description") or name)
        found.append((place, f"pipewire:NODE={name}", label))
    usual = "As set in Pi Home" if os.environ.get("PI_HOME") else "The usual output"
    return [("pipewire", usual), *((device, label) for _, device, label in sorted(found))] if found else []


def speakers():
    """Where the music of a phone can come out, as (device, name). The first one is used if nobody chooses."""
    if mixed := _mixed():
        return mixed
    names = {"Headphones": "Headphone jack", "vc4hdmi": "HDMI", "vc4hdmi0": "HDMI", "vc4hdmi1": "HDMI 2"}
    return list({f"sysdefault:CARD={card}": names.get(card, name) for card, name, _, _ in _listing("aplay")}.items())


def play_test(device):
    """Two short notes for somebody who wants to know where the sound comes out. Waits until they are over. Returns whether that worked."""
    t = np.arange(int(RATE * 0.45)) / RATE
    notes = np.concatenate([np.sin(2 * np.pi * pitch * t) * np.exp(-t * 7) for pitch in (523.25, 783.99)]) * 0.35
    sound = np.repeat((notes * 32767).astype("<i2"), 2).tobytes()
    try:
        return not subprocess.run(["aplay", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE)], input=sound,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False).returncode
    except (OSError, subprocess.SubprocessError):
        return False


class Recent:
    """The last half second of sound, and when each part of it has come.

    It comes in jumps. So the place of a moment is found with a clock that follows them slowly.
    """

    def __init__(self):
        self._data, self._count, self._began = bytearray(RECENT), 0, None

    def add(self, data, now):
        self._data += data
        del self._data[:-RECENT]
        self._count += len(data) // 4
        began = now - self._count / RATE        # if it had come evenly
        jump = self._began is None or abs(began - self._began) > 0.1
        self._began = began if jump else self._began + (began - self._began) * 0.05

    def piece(self, now, ago=0.0):
        """What has come so many seconds ago. With 0 it is the newest."""
        back = 0
        if ago > 0 and self._began is not None:
            back = min(max(0, self._count - round((now - ago - self._began) * RATE)) * 4, RECENT - PIECE)
        end = len(self._data) - back
        return bytes(self._data[end - PIECE:end])


class Music:
    """A made-up tune with drums, for demonstrations and for a studio without any input."""

    input, works = None, False
    ahead = None                    # seconds from when sound is here until it can be heard, or None if the picture always gets the newest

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

    def listen(self, dt, _ago=0.0):
        self._at = (self._at + dt * RATE) % self._length
        at = int(self._at) * 4
        return self._sound[at:at + PIECE]

    def close(self):
        pass


def _recorder(device, latency=200000):
    return ["arecord", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), f"--buffer-time={latency}", "--period-time=10000"]


class Recorder:
    """Reads a sound input through arecord."""

    patient = False                 # whether silence is normal, and not a sign of a broken input
    ahead = 0.0

    def __init__(self, sound):
        self.input, self.works, self.heard = sound, True, False
        self._rest, self._last, self._recent = b"", time.monotonic(), Recent()
        self._programs, self._pipe = [], -1
        self._start()
        os.set_blocking(self._pipe, False)

    def _start(self):
        self._run(_recorder(self.input.id), stdout=subprocess.PIPE)
        self._pipe = os.dup(self._programs[0].stdout.fileno())

    def _run(self, command, **pipes):
        self._programs.append(subprocess.Popen(command, **{"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **pipes}))
        return self._programs[-1]

    def listen(self, _dt, ago=0.0):
        """``ago``: how old the sound should be, in seconds."""
        now, data = time.monotonic(), self._rest
        while True:
            try:
                fresh = os.read(self._pipe, 1 << 16)
            except BlockingIOError:
                break
            if not fresh:
                self.works = False  # the program has ended
                break
            data += fresh
        whole = len(data) // 4 * 4
        if whole:
            self._last, self.heard = now, True
            self._recent.add(data[:whole], now)
        elif now - self._last > DEAF and not self.patient:
            self.works = False
        self._rest = data[whole:]
        return SILENCE if self.patient and now - self._last > PAUSE + ago else self._recent.piece(now, ago)

    def close(self):
        os.close(self._pipe)
        for program in self._programs:
            program.terminate()
        for program in self._programs:
            try:
                program.wait(timeout=1)
            except subprocess.TimeoutExpired:
                program.kill()
                program.wait()
            for stream in (program.stdin, program.stdout):
                if stream is not None:
                    stream.close()


class Phone(Recorder):
    """The music of a phone, which comes over Bluetooth. A copy of it goes to a speaker, because the phone itself is silent now."""

    patient = True

    def __init__(self, sound, speaker=""):
        self.speaker = speaker
        self.ahead = AHEAD if speaker else 0.0
        super().__init__(sound)

    def _recorder(self):
        return _recorder(f"bluealsa:DEV={self.input.id.removeprefix('phone:')},PROFILE=a2dp", latency=100000)

    def _start(self, *how):
        if not self.speaker:
            self._run(self._recorder(), stdout=subprocess.PIPE)
            self._pipe = os.dup(self._programs[0].stdout.fileno())
            return
        import fcntl  # noqa: PLC0415 (only on Linux)
        ours, theirs = os.pipe()
        source = self._run(self._recorder(), stdout=subprocess.PIPE)
        relay = self._run([sys.executable, "-I", "-S", str(RELAY), str(theirs), *how], stdin=source.stdout, stdout=subprocess.PIPE, pass_fds=(theirs,))
        fcntl.fcntl(relay.stdout.fileno(), fcntl.F_SETPIPE_SZ, 4096)        # what waits here would make the music late
        self._run(["aplay", "-q", "-D", self.speaker, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), f"--buffer-time={BUFFER * 1e6:.0f}", "--period-time=20000"],
                  stdin=relay.stdout)
        os.close(theirs)
        for program in (source, relay):  # only the next program shall hold the other end, so that all of them end together
            program.stdout.close()
        self._pipe = ours


class Clicks(Phone):
    """One click each second instead of music, for somebody who wants to match the picture and the sound."""

    def __init__(self, speaker):
        super().__init__(Input("clicks", "Clicks", "phone"), speaker)

    def _recorder(self):
        return ["sleep", "infinity"]

    def _start(self):
        super()._start("clicks")


class Computer:
    """The sound of a computer in the network, see link.py."""

    works, ahead = True, None

    def __init__(self, sound, link):
        self.input, self.heard = sound, True
        self._link = link

    def listen(self, _dt, _ago=0.0):
        return self._link.newest(self.input.id, PIECE, PAUSE) or SILENCE

    def close(self):
        pass
