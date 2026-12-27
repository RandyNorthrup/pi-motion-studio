#!/usr/bin/env python3
"""Measure what the Python of the studio costs on this computer: each frame, what opens, OSC, the page, and what happens now and then.

It needs no display and may run beside the studio, but then both are slower. It
takes about a minute. The graphics chip is left out: each GL call becomes a call
of a C function that does nothing. ``bench_layers.py`` measures the other half.

Nothing real is touched. The home folder is a temporary one, and the settings,
the password and the network in it are invented. A guard stops the script if
anything outside of that folder is opened for writing. Only the engine that has
been built already is copied from the real home.

A Raspberry Pi 3 needs about twelve times as long as a fast PC. Other programs
disturb a comparison of two versions, so let them take turns, and compare the
smallest numbers.

Usage: python scripts/bench_studio.py                              this version
       python scripts/bench_studio.py /some/pi-motion-studio       another one, to compare
"""

import sys

sys.dont_write_bytecode = True

import argparse
import atexit
import asyncio  # noqa: F401  these keep the real clock, because they are loaded before it is replaced
import concurrent.futures  # noqa: F401
import contextlib
import ctypes as C
import gc
import hashlib
import http.server  # noqa: F401
import json
import logging
import os
from pathlib import Path
import platform
import queue  # noqa: F401
import selectors  # noqa: F401
import shutil
import socket
import sqlite3  # noqa: F401
import statistics
import tempfile
import threading
import time
import tracemalloc
from io import BytesIO
from types import SimpleNamespace

BEGAN, REAL_HOME = time.perf_counter(), Path.home()
LATEST = 60.0       # seconds after which no other part begins
parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("app", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent, help="the folder of a Motion Studio (default: this one)")
parser.add_argument("--seconds", type=float, default=0.55, help="for each state of the display loop (default: %(default)s)")
options = parser.parse_args()
APP = options.app.resolve()
if not (APP / "motion_studio" / "app.py").is_file():
    sys.exit(f"There is no Motion Studio in {APP}")

# -- a world of its own ----------------------------------------------------------------------------------------------------
HOME = Path(tempfile.mkdtemp(prefix="bench-studio-")).resolve()
for name in [name for name in os.environ if name.startswith(("PI_HOME", "XDG_", "MOTION"))]:
    del os.environ[name]
os.environ |= {"HOME": str(HOME), "USERPROFILE": str(HOME), "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy", "PYGAME_HIDE_SUPPORT_PROMPT": "1"}
if Path.home() != HOME:
    sys.exit("The home folder cannot be replaced here")

LEAVING = []


def leave():
    LEAVING.append(True)        # Linux deletes by bare names inside of an open folder, which the guard cannot tell from others
    shutil.rmtree(HOME, ignore_errors=True)


atexit.register(leave)          # for a start that fails. The end of a good one is at the bottom
INSIDE = str(HOME)
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _outside(path):
    if isinstance(path, int) or path is None:
        return False
    text = os.fsdecode(path)
    return text not in (":memory:", "", os.devnull, "/dev/null") and not os.path.abspath(text).startswith(INSIDE)


def guard(event, arguments):
    if LEAVING:
        return
    if event == "open":
        path, _, flags = arguments
        bad = isinstance(flags, int) and flags & WRITES and _outside(path)
    elif event == "sqlite3.connect":
        path = arguments[0]
        text = os.fsdecode(path) if not isinstance(path, int) else ""
        bad = not text.startswith("file::memory:") and _outside(text.removeprefix("file:///" if os.name == "nt" else "file://").removeprefix("file:").partition("?")[0])
    elif event in ("os.remove", "os.rename", "os.mkdir", "os.link", "os.symlink", "os.truncate", "shutil.rmtree"):
        path = arguments[0]
        bad = _outside(path)
    else:
        return
    if bad:
        raise PermissionError(f"the guard of this script does not allow {event} of {path}")


sys.addaudithook(guard)


def copy_engine():
    """The engine as it has been built for the real app. Its name depends on its source."""
    source = (APP / "motion_studio" / "lightshow" / "engine.c").read_bytes()
    name = f"lightshow-{hashlib.sha256(source + platform.machine().encode()).hexdigest()[:16]}{'.dll' if sys.platform == 'win32' else '.so'}"
    built, place = REAL_HOME / ".cache" / "motion_studio" / name, HOME / ".cache" / "motion_studio"
    if built.is_file() and sys.platform == "win32":
        return built.parent     # Windows cannot delete a library that is in use. A library that is there is only loaded, and nothing is written
    if built.is_file():
        place.mkdir(parents=True)
        (place / name).write_bytes(built.read_bytes())
        return place
    return None


class Clock:
    """Time that only passes when this script says so."""

    now = time.monotonic()


time.monotonic = lambda: Clock.now
sys.path.insert(0, str(APP))
logging.basicConfig(level=logging.ERROR)

import numpy as np
import pygame

copied = copy_engine()

from motion_studio import auth, config
from motion_studio.engine import gl as G
from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W


# -- a graphics chip that does nothing ----------------------------------------------------------------------------------------
class NoGL:
    """Each call goes through ctypes as usual, and gives the interpreter away meanwhile as usual, but ends in ``abs``."""

    def __init__(self):
        self.names = 0
        nothing = C.cast((C.CDLL("ucrtbase") if sys.platform == "win32" else C.CDLL(None)).abs, C.c_void_p).value
        for name, (result, *arguments) in G._SIGNATURES.items():
            setattr(self, name, C.CFUNCTYPE(result, *arguments)(nothing))
        self.plain = {name: getattr(self, name) for name in G._SIGNATURES}
        self.glGetString = lambda _what: b"nothing"
        self.glGetError = lambda: 0
        self.glCheckFramebufferStatus = lambda _what: G.FRAMEBUFFER_COMPLETE
        self.glCreateShader = self.glCreateProgram = lambda *_: self._name()
        self.glGetUniformLocation = lambda *_: 1
        self.glGetShaderiv = self.glGetProgramiv = self._fine

    def _name(self):
        self.names += 1
        return self.names

    @staticmethod
    def _fine(_number, _what, answer):
        answer._obj.value = 1

    def one(self, _generator):
        return self._name()

    @contextlib.contextmanager
    def counted(self):
        """Counts the calls that are made inside."""
        seen, before = [0], {name: getattr(self, name) for name in self.plain}

        def count(function):
            def call(*arguments):
                seen[0] += 1
                return function(*arguments)
            return call
        for name, function in before.items():
            setattr(self, name, count(function))
        try:
            yield seen
        finally:
            for name, function in before.items():
                setattr(self, name, function)


def no_window(width, height, **_):
    pygame.display.init()
    pygame.display.set_mode((width, height))
    return NoGL()


G.open_context, pygame.display.flip = no_window, lambda: None

from motion_studio import overlays
from motion_studio.app import Show
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import library, media, native, touchosc
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.mapdesk import MOVEMENT
from motion_studio.lightshow.osc import message
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.studio import Studio
from motion_studio.web import mapping as actions, server as web

native.CACHE = copied or native.CACHE
for place in config.CONFIG_FILE, auth.AUTH_FILE, auth.LOCAL_WIFI_META_FILE, library.PATH, media.FOLDER, *(() if copied else (native.CACHE,)):
    if not Path(place).is_relative_to(HOME):
        sys.exit(f"{place} is not in the temporary folder")
auth.WIFI_META_FILE = HOME / "wifi.json"
auth.WIFI_META_FILE.write_text(json.dumps({"ssid": "Invented", "password": "not-a-real-one", "portal_url": "http://192.168.4.1", "ap_enabled": True}), encoding="utf-8")

ROWS = []


def ms(value):
    return f"{value:8.3f}"


def row(what, *facts):
    ROWS.append((what, facts))


class Canned:
    """An audio input that repeats two seconds of drums."""

    works, heard, ahead = True, True, None

    def __init__(self):
        self.input, self.at = Input("line", "Invented", "line"), 0
        t = np.arange(88200 + native.WINDOW) / 44100
        drum = np.sin(2 * np.pi * 60 * t) * np.exp(-(t % 0.46875) * 14) + 0.15 * np.random.default_rng(1).normal(size=len(t)) * np.exp(-(t % 0.234375) * 40)
        self.sound = np.repeat((drum * 9000).astype("<i2")[:, None], 2, 1).tobytes()

    def listen(self, dt, _ago=0.0):
        self.at = (self.at + round(dt * 44100)) % 88200
        return self.sound[self.at * 4:(self.at + native.WINDOW) * 4]

    def close(self):
        pass


class Scene:
    """A studio like the real one, driven by hand."""

    def __init__(self):
        self.gfx = GfxEngine(hidden=True)
        self.gl = self.gfx.ren.gl
        self.studio = studio = Studio()
        studio.home = True
        studio.ears = ears = Ears(studio, invent=True)
        ears.source, ears.link = Canned(), SimpleNamespace(chosen="", close=lambda: None)
        ears.found = [ears.source.input, Input("webcam", "HD Webcam", "camera")]
        ears.speakers = [("jack", "Headphones"), ("hdmi", "HDMI")]
        studio.sync = sync = Sync(studio, network=False)
        sync._over.set()                                    # the beat is looked for by hand
        studio.clock, ears.beat = sync.clock, sync.tracker
        self.sync, self.show = sync, Show(studio, self.gfx, ears)
        self.until(lambda: self.show.lights.picture is not None)
        studio.set_toast("", seconds=0)
        self.engine = self._watch_engine()

    def _watch_engine(self):
        """Counts the time in engine.c."""
        engine, spent, frame = self.show.lights.house.engine, [0.0], native.Engine._frame

        def timed(*arguments):
            began = time.perf_counter()
            try:
                return frame(*arguments)
            finally:
                spent[0] += time.perf_counter() - began
        engine._frame = lambda *arguments: timed(engine, *arguments)
        return spent

    def frame(self, dt=1 / 60):
        Clock.now += dt
        self.sync.tick(Clock.now)
        self.show.frame(dt, Clock.now)
        self.gfx.ren.present()

    def run(self, seconds):
        for _ in range(round(seconds * 60)):
            self.frame()

    def until(self, what, patience=40.0):
        end = time.perf_counter() + patience
        while not what():
            self.frame()
            time.sleep(0.002)
            if time.perf_counter() > end:
                sys.exit("nothing came on")

    def settle(self):
        """Wait for what comes from other threads."""
        for _ in range(200):
            self.frame(0.05)
            lights, desk = self.show.lights, self.show.desk
            waits = [stream.player for stream in self.show.stage.streams.values() if stream.moving] + [lights]
            if all(player._coming is None and player._getting_ready is None and player.change >= 1 for player in waits) and not desk._jobs and desk._coming is None:
                return
            time.sleep(0.001)

    def act(self, action, **data):
        return actions.ACTIONS[action](self.studio, {"action": action, **data})

    def visual(self, number):
        shelf = self.show.lights.library
        ids = shelf.ids()
        picture = shelf.picture(ids[number % len(ids)])
        return {"kind": "visual", "key": picture.key, "name": picture.name}

    def zones(self, count, *, visuals=1, travel=False):
        """So many letters and shapes, on layers with their own visuals."""
        self.act("switch", on=True)
        self.act("start over")
        made = []
        for number in range(count):
            facts = {"shape": "text", "text": "MOTIONSTUDIO"[number % 12]} if number % 2 else {"shape": "figure", "figure": ("star", "heart")[number // 2 % 2]}
            zone = self.act("form", **facts)["made"]
            x, y = 0.02 + number % 6 * 0.16, 0.05 + number // 6 * 0.32
            self.act("edit", edits=[{"part": "zones", "id": zone, "value": {"points": [[x, y], [x + 0.13, y], [x + 0.13, y + 0.28], [x, y + 0.28]]}}])
            if number < visuals and visuals > 1:
                self.act("dress", zone=zone, content=self.visual(number))
            if travel:
                self.act("travel", zone=zone, kind="wave" if number % 2 else "circle")
            made.append(zone)
        rest = [zone.id for zone in self.studio.plans.mapping.zones if zone.id not in made]
        self.act("edit", edits=[{"part": "zones", "do": "delete", "id": zone} for zone in rest])
        self.settle()
        self.run(0.5)
        return made


def frames(scene, what, each=None):
    """Measure the display loop as it is now. ``each`` is called before every frame, and is not measured."""
    took, engine, end = [], [], time.perf_counter() + options.seconds
    while len(took) < 30 or time.perf_counter() < end and len(took) < 900:
        if each:
            each()
        scene.engine[0] = 0.0
        began = time.perf_counter()
        scene.frame()
        took.append((time.perf_counter() - began) * 1000)
        engine.append(scene.engine[0] * 1000)
    with scene.gl.counted() as calls:
        for _ in range(10):
            if each:
                each()
            scene.frame()
    took.sort()
    python = [whole - part for whole, part in zip(sorted(took), sorted(engine), strict=True)]
    row(what, ms(statistics.median(took)), ms(took[int(len(took) * 0.95)]), ms(statistics.median(engine)), ms(statistics.median(python)), f"{calls[0] / 10:6.0f}")
    return statistics.median(took)


def opening(scene, what, act, close=None, count=14):
    """The frames in which something opens, one by one: the worst, and all of them together compared with quiet ones."""
    quiet = []
    for _ in range(20):
        began = time.perf_counter()
        scene.frame()
        quiet.append((time.perf_counter() - began) * 1000)
    act()
    took = []
    for _ in range(count):
        began = time.perf_counter()
        scene.frame()
        took.append((time.perf_counter() - began) * 1000)
    row(what, ms(max(took)), ms(statistics.median(took)), ms(statistics.median(quiet)), f"{sum(one > 2 * statistics.median(quiet) for one in took):4d} of {count}")
    if close:
        close()
        scene.run(0.5)


def once(what, act, times=20, often="", each=None):
    """Something that happens beside the display loop. ``often``: how often in a second, to say how much of a core that is."""
    took = []
    for _ in range(times):
        if each:
            each()
        began = time.perf_counter()
        act()
        took.append((time.perf_counter() - began) * 1000)
    middle = statistics.median(took)
    row(what, ms(middle), ms(max(took)), f"{often:g}/s" if often else "", f"{middle * often / 10:6.1f} %" if often else "")
    return middle


# -- what is measured -------------------------------------------------------------------------------------------------------------
def display(scene):
    desk, studio = scene.show.desk, scene.studio
    row("#THE DISPLAY LOOP, for each frame (16.7 ms), without the graphics driver", "median", "95 %", "engine.c", "Python", "GL calls")
    scene.settle()
    frames(scene, "the show, nothing open")
    desk.do("bar")
    scene.run(1)
    frames(scene, "  with the bar", lambda: setattr(desk, "idle", 0.0))
    desk.open = ""
    desk.do("sound")
    scene.run(1)
    frames(scene, "  with the sound page", lambda: setattr(desk, "idle", 0.0))
    desk.open = ""
    desk.do("help")
    scene.run(1)
    frames(scene, "  with the help", lambda: setattr(desk, "idle", 0.0))
    desk.open = ""
    scene.zones(1)
    frames(scene, "mapping: 1 shape")
    scene.zones(6)
    frames(scene, "mapping: 6 shapes, 1 visual, still")
    six = scene.zones(6, travel=True)
    frames(scene, "mapping: 6 shapes, 1 visual, all travel")
    scene.zones(4, visuals=4)
    frames(scene, "mapping: 4 shapes, 4 visuals, still")
    scene.zones(12, travel=True)
    frames(scene, "mapping: 12 shapes, 1 visual, all travel")
    six = scene.zones(6, travel=True)
    desk.do("map")
    scene.run(0.5)
    desk.map.number = six[0]
    frames(scene, "  6 travel, with the editor (zones)", lambda: setattr(desk, "idle", 0.0))
    desk.map.page = MOVEMENT
    scene.run(0.3)
    frames(scene, "  6 travel, with the editor (movement)", lambda: setattr(desk, "idle", 0.0))

    places = [0.0]

    def drag():
        desk.idle, places[0] = 0.0, (places[0] + 0.001) % 0.1
        x = 0.3 + places[0]
        scene.act("edit", gesture="drag", edits=[{"part": "zones", "id": six[0], "value": {"points": [[x, 0.3], [x + 0.13, 0.3], [x + 0.13, 0.6], [x, 0.6]]}}])
    frames(scene, "  the same while a shape is dragged", drag)

    def fingers(what, *places):
        """Fingers on a touch screen that go to and fro around their places, and around each other. The first frames, in which they land, do not count."""
        middle, turn = np.mean(places, 0), [0.0]

        def touch(kind):
            desk.idle, turn[0] = 0.0, turn[0] + 0.04
            much, angle = np.sin(turn[0]), 0.4 * np.sin(turn[0] * 0.7)
            for number, place in enumerate(places):
                x, y = (place - middle) * (W, H) * (1 + 0.2 * much)
                x, y = (x * np.cos(angle) - y * np.sin(angle)) / W + middle[0] + 0.03 * much, (x * np.sin(angle) + y * np.cos(angle)) / H + middle[1] + 0.03 * much
                desk.inputs.handle(SimpleNamespace(type=kind, finger_id=number, x=x, y=y, dx=0.001, dy=0.001))
        touch(pygame.FINGERDOWN)
        for _ in range(20):
            scene.frame()
            touch(pygame.FINGERMOTION)
        took = frames(scene, what, lambda: touch(pygame.FINGERMOTION))
        touch(pygame.FINGERUP)
        scene.run(0.2)
        return took
    desk.map.page = 0
    scene.run(0.3)
    x, y = np.mean(studio.plans.mapping.zone(six[0]).points, 0)
    fingers("  a shape with one finger", (x, y))
    x, y = np.mean(studio.plans.mapping.zone(six[0]).points, 0)
    fingers("  a shape with two, moved, turned and sized", (x - 0.03, y - 0.03), (x + 0.03, y + 0.03))
    fingers("  two shapes, a finger for each", *(np.mean(studio.plans.mapping.zone(zone).points, 0) for zone in (six[0], six[4])))
    desk.map.page = MOVEMENT
    desk.map.add()
    scene.run(1)
    frames(scene, "  the wall of shapes", lambda: setattr(desk, "idle", 0.0))
    desk.open = ""
    scene.run(0.5)

    row("#WHEN SOMETHING OPENS, 14 frames from there on", "worst", "median", "before", "slow ones")

    def close():
        desk.open = ""
    studio.plans.switch(False)
    scene.run(1)
    opening(scene, "the bar", lambda: desk.do("bar"), close)
    opening(scene, "the sound page", lambda: desk.do("sound"), close)
    opening(scene, "the help", lambda: desk.do("help"), close)
    scene.zones(6)
    opening(scene, "the editor", lambda: desk.do("map"), close)
    desk.do("map")
    scene.run(0.5)
    opening(scene, "the wall of shapes", desk.map.add, close)
    opening(scene, "6 other shapes at once (another scene)", lambda: scene.act("edit", edits=[
        {"part": "zones", "id": zone.id, "value": {"points": [[x + 0.01, y] for x, y in zone.points]}} for zone in studio.plans.mapping.zones]))
    studio.show_qr_overlay = True
    scene.run(0.1)
    studio.show_qr_overlay = False
    wifi = auth.load_wifi_info()

    def moved():
        overlays.load_wifi_info = lambda: {**wifi, "ap_enabled": False, "wifi": "Another", "portal_url": "http://192.168.1.50:8080"}
        studio.show_qr_overlay = True
        Clock.now += 3
    opening(scene, "the start card, new codes", moved)
    studio.show_qr_overlay, overlays.load_wifi_info = False, auth.load_wifi_info


class Wire:
    """Sends for real, but only to a socket of this process that nobody reads."""

    def __init__(self):
        self.end, self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.end.bind(("127.0.0.1", 0))
        self.to, self.packets, self.bytes = self.end.getsockname(), 0, 0

    def sendto(self, packet, _address):
        self.packets += 1
        self.bytes += len(packet)
        with contextlib.suppress(OSError):
            self.out.sendto(packet, self.to)


def osc(scene):
    row("#OSC, one tick each 50 ms, in the thread of the network", "median", "worst", "of a core", "packets/s", "kB/s")
    server, studio = scene.sync.osc, scene.studio
    server._socket, server.mode, studio.osc, wire = (wire := Wire()), "open", "open", wire
    scene.zones(6, travel=True)
    scene.sync.hold(128.0)

    def go(what, devices, fader, seconds=3, fingers=0):
        server.clients.clear()
        names = [f"10.0.0.{number + 1}" for number in range(devices)]
        for name in names:
            server.read(message("/hello", 1), name, 50000, Clock.now)
        began = wire.bytes
        for _ in range(30):     # at first everything is told
            scene.frame()
            Clock.now += 0.05 - 1 / 60
            server.tick(Clock.now)
        first, before, took = wire.bytes - began, (wire.packets, wire.bytes), []
        for number in range(seconds * 20):
            scene.frame()
            Clock.now += 0.05 - 1 / 60
            if number % 40 == 0:
                for name in names:
                    server.read(message("/hello", 0), name, 50000, Clock.now)
            start = time.perf_counter()
            if fader:
                for part in 0, 1:
                    server.read(message("/layer/1/opacity", 0.5 + ((number * 2 + part) % 50) / 100), names[0], 50000, Clock.now)
            for part in range(3 if fingers else 0):     # sixty times a second
                turn = (number * 3 + part) / 25
                places = [(finger, 0.085 + 0.03 * np.sin(turn) + side * 0.03 * np.cos(turn / 3), 0.19 + side * 0.05) for finger, side in zip(range(1, fingers + 1), (-1, 1), strict=False)]
                server.read(message("/map/fingers", number * 3 + part + 1, 1, 0.03, *(float(value) if place else value for finger in places for place, value in enumerate(finger))), names[0], 50000, Clock.now - 0.05 + (part + 1) / 60)
            server.tick(Clock.now)
            took.append((time.perf_counter() - start) * 1000)
        row(what, ms(statistics.median(took)), ms(max(took)), f"{sum(took) / seconds / 10:6.1f} %", f"{(wire.packets - before[0]) / seconds:6.0f}", f"{(wire.bytes - before[1]) / seconds / 1000:6.1f}")
        return first
    go("on, but nobody is there", 0, False, 2)
    first = go("1 device, idle", 1, False)
    go("1 device, a fader moves (40/s)", 1, True)
    go("1 device, one finger on a shape (60/s)", 1, False, fingers=1)
    go("1 device, two fingers on a shape (60/s)", 1, False, fingers=2)
    go("8 devices, idle", 8, False)
    go("8 devices, a fader of one moves", 8, True)
    row("what a device gets when it says hello, kB", f"{first / 1000:8.1f}")
    server.clients.clear()
    row("#PARTS OF AN OSC TICK", "median", "worst", "how often", "of a core")
    once("to send one packet of 250 bytes", lambda: wire.sendto(bytes(250), None), 60)
    once("registry.changed, all values", lambda: server.registry.changed(0), 30, 10)
    once("board.quick", studio.board.quick, 30, 10)
    once("board.slow", studio.board.slow, 20, 1)
    once("all labels", lambda: {f"{one.path}/label": one.label for one in server.registry if one.named}, 20, 1)
    server.mode = studio.osc = "off"
    row("parameters in the table", f"{len(server.registry):8d}")


class Line:
    """The connection of a browser that has sent everything already."""

    def __init__(self, data):
        self.data, self.answer = data, bytearray()

    def makefile(self, *_):
        return BytesIO(self.data)

    def sendall(self, data):
        self.answer += data

    def settimeout(self, _):
        pass

    def setsockopt(self, *_):
        pass

    def getsockname(self):
        return "127.0.0.1", 8080


def page(scene):
    row("#THE PAGE, for each request, in a thread of its own", "median", "answer", "requests/s", "of a core", "kB/min")
    studio = scene.studio
    guardian = auth.AuthManager()
    token, csrf = guardian.issue_session()
    handler = type("Handler", (web.Handler,), {"studio": studio, "auth": guardian, "seen": {}})
    server = SimpleNamespace(brake=lambda _client: None)
    common = (f"Host: 192.168.4.1:8080\r\nConnection: keep-alive\r\nUser-Agent: Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1\r\n"
              f"Accept: */*\r\nAccept-Language: en-US,en;q=0.9\r\nAccept-Encoding: gzip, deflate\r\nReferer: http://192.168.4.1:8080/\r\nSec-Fetch-Site: same-origin\r\nSec-Fetch-Mode: cors\r\nSec-Fetch-Dest: empty\r\n"
              f"X-CSRF-Token: {csrf}\r\nCookie: {auth.SESSION_COOKIE}={token}\r\n")

    def ask(what, path, often, body=None, count=15):
        data = b"" if body is None else json.dumps(body).encode()
        head = f"{'GET' if body is None else 'POST'} {path} HTTP/1.1\r\n{common}" + (f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n" if data else "") + "\r\n"
        handler(Line(head.encode() + data), ("127.0.0.1", 1), server)       # the first one is slower
        took = []
        for _ in range(3):
            line = Line((head.encode() + data) * (count // 3))
            began = time.perf_counter()
            handler(line, ("127.0.0.1", 1), server)
            took.append((time.perf_counter() - began) * 1000 / (count // 3))
        answers = bytes(line.answer).split(b"HTTP/1.1 ")[1:]
        if not answers[-1].startswith(b"200"):
            row(what, "refused: " + answers[-1][:60].decode(errors="replace"))
            return
        size = len(line.answer) / len(answers)
        row(what, ms(statistics.median(took)), f"{size / 1000:6.1f} kB", f"{often:4.1f}", f"{statistics.median(took) * often / 10:6.1f} %", f"{size * often * 60 / 1000:7.0f}")
    zones = scene.zones(6, travel=True)
    wire, scene.sync.osc._socket = scene.sync.osc._socket, None
    ask("status, 6 shapes", "/api/status", 3)
    scene.sync.osc._socket = wire
    ask("status, OSC is on", "/api/status", 3)
    edit = {"action": "edit", "gesture": "drag", "brief": True, "edits": [{"part": "zones", "id": zones[0], "value": {"points": [[0.31, 0.3], [0.44, 0.3], [0.44, 0.6], [0.31, 0.6]]}}]}
    ask("a shape is dragged, 6 shapes", "/api/mapping", 16, edit)
    ask("two shapes at once, a finger on each", "/api/mapping", 16, {**edit, "edits": [{**edit["edits"][0], "id": zone} for zone in (zones[0], zones[4])]})
    ask("a fader of a setting", "/api/config", 16, {"brightness": 88})
    big = scene.zones(12, visuals=6, travel=True)
    for number in range(4):
        scene.act("save", name=f"Scene {number}")
    for number in range(3):
        scene.act("setlist", name=f"List {number}", setlist={"entries": [{"id": f"e{place}", **scene.visual(place), "length": 30} for place in range(20)]})
    edit["edits"][0]["id"] = big[0]
    ask("the same with 12 shapes and 3 setlists", "/api/mapping", 16, edit)
    ask("the mapping page, once", "/api/mapping", 0)


def rest(scene):
    row("#NOW AND THEN", "median", "worst", "how often", "of a core")
    studio, tracker = scene.studio, scene.sync.tracker
    zone = studio.plans.mapping.zones[0].id
    turn = [0]

    def dirty():
        turn[0] += 1
        scene.act("edit", edits=[{"part": "zones", "id": zone, "value": {"opacity": 0.5 + turn[0] % 40 / 100}}])
    once("plans.save after a change (12 shapes, 4 scenes)", studio.plans.save, 6, 0.25, dirty)
    row("  size of that file, kB", f"{max(path.stat().st_size for path in HOME.rglob('*.json')) / 1000:8.1f}")
    once("choose an input, on the display loop", lambda: studio.choose_input("line", "Invented"), 8)
    once("load_wifi_info", auth.load_wifi_info, 20)
    once("the code of an address, in another thread", lambda: web.make_qr_png(f"http://192.168.4.{turn[0]}", 280), 4, each=lambda: turn.__setitem__(0, turn[0] + 1))
    once("the layout for TouchOSC, without pauses", lambda: touchosc.layout(studio.parameters), 3)
    studio.plans.switch(False)
    scene.run(4)

    def heard():
        for _ in range(15):
            scene.frame()
    once("the beat: hear 0.25 s of music", lambda: tracker._listen(), 8, 4, heard)

    def think():
        heard()
        tracker._next = 0.0
    once("the beat: hear, and guess it", lambda: tracker.work(Clock.now), 8, 2, think)


def memory(scene):
    row("#MEMORY AND THE COLLECTOR", "kB for a moment", "blocks left", "after")

    def look(what, count=30):
        scene.run(0.5)
        gc.collect()
        tracemalloc.start()
        peaks, blocks = [], sys.getallocatedblocks()
        for _ in range(count):
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            scene.frame()
            peaks.append(tracemalloc.get_traced_memory()[1] - before)
        tracemalloc.stop()
        gc.collect()
        row(what, f"{statistics.median(peaks) / 1000:8.1f}", f"{sys.getallocatedblocks() - blocks:6d}", f"{count} frames")
    look("the show")
    scene.zones(6, travel=True)
    look("6 shapes travel")
    pauses, began = [], [0.0]

    def pause(phase, facts):
        if phase == "start":
            began[0] = time.perf_counter()
        else:
            pauses.append((facts["generation"], (time.perf_counter() - began[0]) * 1000))
    gc.unfreeze()
    gc.collect()
    gc.freeze()
    gc.callbacks.append(pause)
    count = 0
    end = time.perf_counter() + options.seconds * 3
    while time.perf_counter() < end and count < 1500:
        scene.frame()
        count += 1
    gc.callbacks.remove(pause)
    for generation in sorted({which for which, _ in pauses}):
        mine = [took for which, took in pauses if which == generation]
        row(f"  the collector, generation {generation}", f"{max(mine):8.3f} ms", f"{len(mine) * 3600 / count:6.0f}/min")


def company(scene):
    """How long the display loop waits for the interpreter, at a real pace, while another thread works. The layout for TouchOSC is the longest calculation there is."""
    row("#BESIDE A BUSY THREAD, for each frame at a real 60 per second", "median", "95 %", "worst", "over 16.7 ms")
    scene.zones(6, travel=True)
    over = threading.Event()

    def paced(what, count=60):
        took, due = [], time.perf_counter()
        for _ in range(count):
            due += 1 / 60
            time.sleep(max(0.0, due - time.perf_counter()))
            began = time.perf_counter()
            due = max(due, began - 1 / 60)
            scene.frame()
            took.append((time.perf_counter() - began) * 1000)
        took.sort()
        row(what, ms(statistics.median(took)), ms(took[int(len(took) * 0.95)]), ms(took[-1]), f"{sum(one > 16.7 for one in took) * 100 / len(took):5.0f} %")

    def work(make):
        while not over.is_set():
            getattr(touchosc, "_made", {}).clear()
            make(scene.studio.parameters)
    paced("alone")
    for what, make in ("while a layout for TouchOSC is made", getattr(touchosc, "kept", touchosc.layout)), ("the same without pauses", touchosc.layout):
        over.clear()
        thread = threading.Thread(target=work, args=(make,), daemon=True)
        thread.start()
        paced(what)
        over.set()
        thread.join()


def table():
    wide = max(len(what) for what, _ in ROWS if not what.startswith("#")) + 1
    for what, facts in ROWS:
        if what.startswith("#"):
            print(f"\n{what[1:]}" + (f"\n{'':{wide}}" + "".join(f"{fact:>15}" for fact in facts) if facts else ""))
        else:
            print(f"{what:{wide}}" + "".join(f"{str(fact).strip():>15}" for fact in facts))


def main():
    print(f"Motion Studio in {APP}\nPython {platform.python_version()} on {platform.machine()}, {os.cpu_count()} cores, engine {'copied' if copied else 'had to be built, which takes a while'}. All times in milliseconds.", flush=True)
    scene = Scene()
    took = [("start", time.perf_counter() - BEGAN)]
    for part in display, osc, page, rest, memory, company:
        began = time.perf_counter()
        if began - BEGAN > LATEST:
            row(f"#{part.__name__} has been left out, because this takes too long already")
            continue
        try:
            part(scene)
        except Exception as error:  # the others are still worth it
            logging.exception("%s", part.__name__)
            row(f"{part.__name__} did not work: {error!r}"[:100])
        scene.show.desk.open = ""
        took.append((part.__name__, time.perf_counter() - began))
    table()
    print("\n" + ", ".join(f"{name} {seconds:.1f} s" for name, seconds in took) + f". Together {time.perf_counter() - BEGAN:.0f} s.")
    shelf = scene.show.lights.library
    scene.show.close()
    shelf.close()


if __name__ == "__main__":
    code = 1
    try:
        main()
        code = 0
    except Exception:
        logging.exception("This did not work")
    finally:
        logging.shutdown()
        leave()
        sys.stdout.flush()
        os._exit(code)  # the engine is still loaded, and threads of it may wait
