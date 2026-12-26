"""What the light show can listen to: sound inputs, a phone, a computer, and music of its own.

Every source has ``listen``, which never waits and returns the newest piece of
sound: 16 bits, two sides, 44100 times a second. Nothing of it is kept or sent
anywhere. The last fortieth of a second is all there ever is.
"""

from collections import Counter, namedtuple
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import numpy as np

from .native import WINDOW

RATE = 44100
PIECE = WINDOW * 4              # bytes of a piece of sound: two sides with 16 bits
SILENCE = bytes(PIECE)
DEAF = 1.5                      # seconds without any sound data until an input counts as lost
PAUSE = 0.15                    # seconds without any until a phone or a computer counts as silent
ROOM = 1 << 20                  # bytes for the music of a phone, so that it plays on while a visual takes long to begin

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


def speakers():
    """Where the music of a phone can come out, as (device, name)."""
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


class Music:
    """A made-up tune with drums, for demonstrations and for a studio without any input."""

    input, works = None, False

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

    def close(self):
        pass


def _recorder(device, latency=200000):
    return ["arecord", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), f"--buffer-time={latency}", "--period-time=10000"]


class Recorder:
    """Reads a sound input through arecord."""

    patient = False                 # whether silence is normal, and not a sign of a broken input

    def __init__(self, sound):
        self.input, self.works, self.heard = sound, True, False
        self._rest, self._last, self._sound = b"", time.monotonic(), SILENCE
        self._programs, self._pipe = [], -1
        self._start()
        os.set_blocking(self._pipe, False)

    def _start(self):
        self._run(_recorder(self.input.id), stdout=subprocess.PIPE)
        self._pipe = os.dup(self._programs[0].stdout.fileno())

    def _run(self, command, **pipes):
        self._programs.append(subprocess.Popen(command, **{"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **pipes}))
        return self._programs[-1]

    def listen(self, _dt):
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
            self._sound = (self._sound + data[:whole])[-PIECE:]
        elif self.patient:
            if now - self._last > PAUSE:
                self._sound = SILENCE
        elif now - self._last > DEAF:
            self.works = False
        self._rest = data[whole:]
        return self._sound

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
        super().__init__(sound)

    def _start(self):
        address = self.input.id.removeprefix("phone:")
        command = _recorder(f"bluealsa:DEV={address},PROFILE=a2dp", latency=100000)
        if not self.speaker:
            self._run(command, stdout=subprocess.PIPE)
            self._pipe = os.dup(self._programs[0].stdout.fileno())
            return
        # The copying is done by tee, so that the music never waits for the picture.
        import fcntl  # noqa: PLC0415 (only on Linux)
        ours, theirs = os.pipe()
        fcntl.fcntl(ours, fcntl.F_SETPIPE_SZ, ROOM)
        source = self._run(command, stdout=subprocess.PIPE)
        copy = self._run(["tee", f"/dev/fd/{theirs}"], stdin=source.stdout, stdout=subprocess.PIPE, pass_fds=(theirs,))
        self._run(["aplay", "-q", "-D", self.speaker, "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(RATE), "--buffer-time=100000", "--period-time=20000"],
                  stdin=copy.stdout)
        os.close(theirs)
        for program in (source, copy):  # only the next program shall hold the other end, so that all of them end together
            program.stdout.close()
        self._pipe = ours


class Computer:
    """The sound of a computer in the network, see link.py."""

    works = True

    def __init__(self, sound, link):
        self.input, self.heard = sound, True
        self._link = link

    def listen(self, _dt):
        return self._link.newest(self.input.id, PIECE, PAUSE) or SILENCE

    def close(self):
        pass
