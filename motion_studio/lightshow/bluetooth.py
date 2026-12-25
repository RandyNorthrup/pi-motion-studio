"""Bluetooth for the light show. A phone sees the studio as a speaker, and its music makes the picture.

BlueZ does the pairing and BlueALSA receives the sound. Both are asked over the
system bus with ``busctl``, which is a part of every Raspberry Pi OS.
"""

import json
import logging
from pathlib import Path
import shutil
import subprocess
import threading
import time

from .sources import Input

log = logging.getLogger(__name__)

NAME = "Motion Studio"
ADAPTER, DEVICE, PCM = "org.bluez.Adapter1", "org.bluez.Device1", "org.bluealsa.PCM1"
VISIBLE = 120           # seconds in which new phones can connect


def _bus(*arguments):
    """The answer of a service on the system bus, or None."""
    try:
        answer = subprocess.run(["busctl", "--json=short", "--timeout=3", *arguments], capture_output=True, text=True, timeout=6, check=False)
        if answer.returncode:
            log.debug("busctl %s: %s", arguments, answer.stderr.strip())
            return None
        return json.loads(answer.stdout)["data"] if answer.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def _objects(service, root):
    """What a service knows, as {path: {interface: {property: value}}}."""
    data = _bus("call", service, root, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
    return {path: {name: {key: value["data"] for key, value in properties.items()} for name, properties in interfaces.items()}
            for path, interfaces in data[0].items()} if data else {}


def _change(path, interface, name, kind, value):
    return _bus("set-property", "org.bluez", path, interface, name, kind, value) is not None


def _built_in(adapter):
    """Whether a radio is part of the Raspberry Pi. It then shares its antenna with the Wi-Fi, and any other one works better."""
    return "/usb" not in str(Path(f"/sys/class/bluetooth/{adapter.rsplit('/', 1)[-1]}/device").resolve())


class Bluetooth:
    """``look`` is called every few seconds by the thread that searches for inputs."""

    def __init__(self):
        self.present = bool(shutil.which("busctl") and shutil.which("bluealsa-cli"))
        self.adapter, self.inputs = "", []      # the radio in use, and the phones that can play now
        self.paired = []                        # all phones that know the studio, as (address, name, whether it is connected)
        self._helper, self._until, self._lock = None, 0.0, threading.Lock()
        self._loud = set()                      # phones whose volume buttons have been connected

    @property
    def ready(self):
        return bool(self.adapter)

    @property
    def visible(self):
        """For how many more seconds new phones can connect."""
        return max(0, round(self._until - time.monotonic())) if self._helper else 0

    def look(self):
        """Find out which radios and phones there are."""
        if not self.present:
            return
        known = _objects("org.bluez", "/")
        adapters = sorted((path for path, its in known.items() if ADAPTER in its), key=lambda path: (_built_in(path), path))
        best = adapters[0] if adapters else ""
        if best and (best != self.adapter or not known[best][ADAPTER].get("Powered")):
            self._use(best, adapters[1:])
        self.adapter = best
        phones = {path: its[DEVICE] for path, its in known.items() if path.startswith(f"{best}/") and DEVICE in its and its[DEVICE].get("Paired")}
        for path, phone in phones.items():
            if not phone.get("Trusted"):  # or else it may not send any music
                _change(path, DEVICE, "Trusted", "b", "true")
        self.paired = [(phone["Address"], phone.get("Alias", phone["Address"]), bool(phone.get("Connected"))) for phone in phones.values()]
        names, inputs = {path: phone.get("Alias", "Phone") for path, phone in phones.items()}, []
        for path, its in (_objects("org.bluealsa", "/org/bluealsa") if any(on for _, _, on in self.paired) else {}).items():
            sound = its.get(PCM, {})
            if sound.get("Transport") == "A2DP-sink" and sound.get("Mode") == "source" and sound.get("Device") in names:
                address = phones[sound["Device"]]["Address"]
                inputs.append(Input(f"phone:{address}", names[sound["Device"]], "phone"))
                if address not in self._loud and _bus("set-property", "org.bluealsa", path, PCM, "SoftVolume", "b", "true") is not None:
                    self._loud.add(address)     # the buttons of the phone change how loud it is
        self._loud &= {sound.id.removeprefix("phone:") for sound in inputs}
        self.inputs = inputs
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
        return _bus("call", "org.bluez", self.adapter, ADAPTER, "RemoveDevice", "o", f"{self.adapter}/dev_{address.replace(':', '_')}") is not None

    def close(self):
        if self._helper:
            self.show(False)
