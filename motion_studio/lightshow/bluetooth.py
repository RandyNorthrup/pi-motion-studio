"""Bluetooth for the light show. A phone sees the studio as a speaker, and its music makes the picture.

BlueZ does the pairing and BlueALSA receives the sound. Both are asked over the
system bus with ``busctl``, which is a part of every Raspberry Pi OS.
"""

import logging
from pathlib import Path
import shutil
import subprocess
import threading
import time

from .bus import ask, objects
from .sources import Input

log = logging.getLogger(__name__)

NAME = "Motion Studio"
ADAPTER, DEVICE, PCM = "org.bluez.Adapter1", "org.bluez.Device1", "org.bluealsa.PCM1"
SENDS, PLAYS = "0000110a", "0000110b"           # how the numbers begin with which a device says that it can send music, and that it can play some
VISIBLE = 120           # seconds in which new phones can connect
RADIOS = Path("/sys/class/bluetooth")
SETTLES = 10.0          # seconds after a change in which each look asks: the name of a phone and its music come a moment later than its connection
UNSURE, CALM = 10.0, 60.0       # seconds between two questions while a phone is connected or the radio does not work, and otherwise


def _is_down(volume):
    """Whether a phone plays, but has turned itself down to nothing. There is a byte for each channel: its highest bit is a mute, and the others are the volume. Older versions of BlueALSA put two of them into one number."""
    channels = divmod(volume, 256) if isinstance(volume, int) else volume or ()
    return bool(channels) and all(one & 128 or not one & 127 for one in channels)


def _is_phone(about):
    """Whether a device may send music to the studio. A controller and a keyboard have none, and headphones want to get some: Pi Home looks after those, and here they are an output."""
    icon, can = about.get("Icon", ""), {str(one)[:8].lower() for one in about.get("UUIDs") or ()}
    return SENDS in can or not (icon.startswith("input-") or icon in ("audio-headphones", "audio-headset") or PLAYS in can)


def _change(path, interface, name, kind, value):
    return ask("set-property", "org.bluez", path, interface, name, kind, value) is not None


def _built_in(adapter):
    """Whether a radio is part of the Raspberry Pi. It then shares its antenna with the Wi-Fi, and any other one works better."""
    return "/usb" not in str(Path(f"/sys/class/bluetooth/{adapter.rsplit('/', 1)[-1]}/device").resolve())


def connections():
    """The radios, and what is connected to them. Each connection is a folder of its own, so the kernel tells this without any program."""
    try:
        return sorted((place.name, place.stat().st_ino) for place in RADIOS.iterdir())
    except OSError:
        return []


class Bluetooth:
    """``look`` is called every few seconds by the thread that searches for inputs."""

    def __init__(self):
        system, player = shutil.which("busctl"), shutil.which("bluealsa-cli")
        self.present = bool(system and player)
        self.why = "No Bluetooth found" if self.present or not system else "Phones need the package bluez-alsa-utils, which is missing here"       # what to tell while it is not ready
        self.adapter, self.inputs = "", []      # the radio in use, and the phones that can play now
        self.paired = []                        # all phones that know the studio, as (address, name, whether it is connected)
        self.turned_down = frozenset()          # the ids of those inputs whose own volume is 0: they are connected, and silent
        self._helper, self._until, self._lock = None, 0.0, threading.Lock()
        self._loud = set()                      # phones whose volume buttons have been connected
        self._links, self._powered = None, False        # what was connected at the last look, and whether the radio was on
        self._asked, self._settled = -CALM, 0.0         # when BlueZ was asked, and until when each look asks

    @property
    def ready(self):
        return bool(self.adapter)

    @property
    def visible(self):
        """For how many more seconds new phones can connect."""
        return max(0, round(self._until - time.monotonic())) if self._helper else 0

    def again(self):
        """Something may have changed that the kernel does not tell."""
        self._settled = time.monotonic() + SETTLES

    def _is_due(self, now):
        """Whether there may be something new. Two programs start for each question, and that takes a Raspberry Pi longer than a frame."""
        links = connections()
        if links != self._links:
            self._links = links
            self.again()
        unsure = bool(links) and not self._powered or any(on for _, _, on in self.paired)
        return self._helper is not None or now < self._settled or now - self._asked >= (UNSURE if unsure else CALM)

    def look(self):
        """Find out which radios and phones there are, if that can have changed."""
        now = time.monotonic()
        if not self.present or not self._is_due(now):
            return
        self._asked, known = now, objects("org.bluez", "/")
        adapters = sorted((path for path, its in known.items() if ADAPTER in its), key=lambda path: (_built_in(path), path))
        best = adapters[0] if adapters else ""
        if best and (best != self.adapter or not known[best][ADAPTER].get("Powered")):
            self._use(best, adapters[1:])
        self.adapter, self._powered = best, bool(best and known[best][ADAPTER].get("Powered"))
        phones = {path: its[DEVICE] for path, its in known.items() if path.startswith(f"{best}/") and DEVICE in its and its[DEVICE].get("Paired") and _is_phone(its[DEVICE])}
        for path, phone in phones.items():
            if not phone.get("Trusted"):  # or else it may not send any music
                _change(path, DEVICE, "Trusted", "b", "true")
        self.paired = [(phone["Address"], phone.get("Alias", phone["Address"]), bool(phone.get("Connected"))) for phone in phones.values()]
        names, inputs, down = {path: phone.get("Alias", "Phone") for path, phone in phones.items()}, [], []
        for path, its in (objects("org.bluealsa", "/org/bluealsa") if any(on for _, _, on in self.paired) else {}).items():
            sound = its.get(PCM, {})
            if sound.get("Transport") == "A2DP-sink" and sound.get("Mode") == "source" and sound.get("Device") in names:
                address = phones[sound["Device"]]["Address"]
                inputs.append(Input(f"phone:{address}", names[sound["Device"]], "phone"))
                if _is_down(sound.get("Volume")):
                    down.append(inputs[-1].id)
                if address not in self._loud and ask("set-property", "org.bluealsa", path, PCM, "SoftVolume", "b", "true") is not None:
                    self._loud.add(address)     # the buttons of the phone change how loud it is
        self._loud &= {sound.id.removeprefix("phone:") for sound in inputs}
        self.inputs, self.turned_down = inputs, frozenset(down)
        if self._helper and (time.monotonic() > self._until or self._helper.poll() is not None):
            self.show(False)

    def _use(self, adapter, others):
        log.info("using the Bluetooth radio %s", adapter)
        for other in others:
            _change(other, ADAPTER, "Powered", "b", "false")
        _change(adapter, ADAPTER, "Powered", "b", "true")
        _change(adapter, ADAPTER, "Alias", "s", NAME)

    def show(self, on):
        """Let new phones connect for a while, or stop that. Returns whether it worked."""
        with self._lock:
            if self._helper:
                self._helper.kill()
                self._helper.wait()
                self._helper.stdin.close()
                self._helper = None
            self.again()
            if not self.adapter:
                return False
            for name in ("Pairable", "Discoverable"):
                if on and name == "Discoverable":
                    _change(self.adapter, ADAPTER, "DiscoverableTimeout", "u", str(VISIBLE))
                if not _change(self.adapter, ADAPTER, name, "b", "true" if on else "false") and on:
                    return False
            if on:
                # It answers the questions of new phones. The studio has no keys for a code, like any speaker.
                self._helper = subprocess.Popen(["bluetoothctl", "--agent", "NoInputNoOutput"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
                self._until = time.monotonic() + VISIBLE
                threading.Thread(target=self._answer, args=(self._helper,), daemon=True, name="pairing").start()
            return True

    @staticmethod
    def _answer(helper):
        try:
            helper.stdin.write("default-agent\n")
            text = ""
            while piece := helper.stdout.read(1):
                text = (text + piece)[-80:]
                if text.endswith("(yes/no): "):
                    helper.stdin.write("yes\n")
                    text = ""
        except (OSError, ValueError):
            pass  # it has been closed
        finally:
            helper.stdout.close()

    def forget(self, address):
        """Remove a phone."""
        if address not in (known for known, _, _ in self.paired):
            return False
        self.again()
        return ask("call", "org.bluez", self.adapter, ADAPTER, "RemoveDevice", "o", f"{self.adapter}/dev_{address.replace(':', '_')}") is not None

    def close(self):
        if self._helper:
            self.show(False)
