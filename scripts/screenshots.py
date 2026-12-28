#!/usr/bin/env python3
"""Take the pictures of the wiki and the README again: every screen at the projection, and every page of the controls.

    pip install playwright          # drives the browser that is already there
    python scripts/screenshots.py projection ../pi-motion-studio.wiki/images
    python scripts/screenshots.py page ../pi-motion-studio.wiki/images
    python scripts/screenshots.py art docs                  # the banner, and the picture that other sites show for a link
    python scripts/screenshots.py readme ../pi-motion-studio.wiki/images      # the README, from the pictures above

It runs a studio of its own with invented devices, an invented room and settings that are thrown away. The large collection
of visuals is used if this computer has it (see "Visuals of your own" in the wiki), and is only read. The parts may
run at the same time.
"""

import argparse
import base64
from contextlib import suppress
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import numpy as np
from PIL import Image
import pygame

from motion_studio import config, overlays
from motion_studio.app import Show
from motion_studio.auth import AuthManager
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import finder, inputs, library, media, shows
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.mapdesk import LAYERS, MAPPING, MOVEMENT, ZONES
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.studio import Studio
from motion_studio.web import mapping as actions, server as web
import band
from stagehand import Pad, Player
from test_finder import Room

# Visuals of the collection that look good behind a menu, and three that this page should not begin with.
CALM, STAR, WAVES, SCALES, BLOOM, GOLD, NEON, SWIRL, RINGS = 1900, 5852, 985, 3946, 9334, 5980, 16320, 14968, 4122
LEFT_OUT = 39, 766, 868, 1300
WIFI = {"ssid": "MotionStudio", "password": "sunny-stage-42", "portal_url": "http://192.168.4.1", "ap_enabled": True, "wifi": "Club Wi-Fi", "addresses": ["http://192.168.1.50:8080"]}
SHAPES = ("figure", "star", WAVES), ("text", "D", SCALES), ("text", "J", GOLD), ("figure", "heart", SWIRL)
EDITOR = (0.4, 0.14, 0.2, 0.36), (0.05, 0.12, 0.12, 0.4), (0.19, 0.12, 0.1, 0.4), (0.76, 0.14, 0.18, 0.32)     # where they stand: above the strip of the editor,
PARADE = (0.24, 0.1, 0.16, 0.28), (0.06, 0.44, 0.2, 0.48), (0.29, 0.44, 0.16, 0.48), (0.71, 0.1, 0.16, 0.28)    # and all over the projection
PASSWORD = "blue-lamp-7"        # noqa: S105  # an invented one, for the picture of the first start
class Scene:
    """A running studio with invented things around it."""

    def __init__(self, folder, out):
        self.out = out
        config.CONFIG_FILE = folder / "studio.json"
        real, library.PATH, media.FOLDER = library.PATH, folder / "lightshow.db", folder / "media"
        if real.is_file():
            try:
                os.link(real, library.PATH)     # favorites are written beside it, so into the folder that is thrown away
            except OSError:
                shutil.copyfile(real, library.PATH)
        web.load_wifi_info = overlays.load_wifi_info = lambda: dict(WIFI)
        self.gfx = GfxEngine(hidden=True, vsync=False)
        self.studio = Studio()
        self.studio.home, self.studio.temperature, self.studio.power_ok = True, "52.1 °C", True
        self.studio.ears = Ears(self.studio, invent=True)
        self.studio.choose_input(band.LINE.id)
        self.band = band.Band(self.studio.ears)
        self.studio.sounds.play_to(*(speaker.id for speaker in band.SPEAKERS))         # a TV and some loudspeakers, as on a small stage
        self.studio.sync = Sync(self.studio, network=False)
        self.studio.clock = self.studio.sync.clock
        self.show, self.now = Show(self.studio, self.gfx, self.studio.ears), time.monotonic()
        self.wait(lambda: self.show.lights.picture is not None, "no visual came")
        for number in LEFT_OUT:
            self.show.lights.library.judge(number, hidden=True)
        for number in WAVES, STAR, GOLD, SCALES, BLOOM, NEON:
            self.show.lights.library.judge(number, liked=True)
        self.studio.set_toast("", seconds=0)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * 60)):
            self.now += 1 / 60
            self.band.play(1 / 60)
            self.show.frame(1 / 60, self.now)
            self.gfx.ren.present()
            if until and until():
                return True
            desk = self.show.desk
            if self.show.lights.picture is None or self.show.lights._coming is not None or desk._jobs or desk._coming is not None:
                time.sleep(0.004)       # something is being read from the disk
        return until is None

    def wait(self, until, problem):
        if not self.run(600, until=until):
            sys.exit(problem)

    def play(self, number, seconds=4.0):
        """Show this visual, and let it grow for a while. Without the collection, one of the six."""
        ids = self.show.lights.library.ids()
        number = number if self.show.lights.library.opinion(number) else ids[number % len(ids)]
        self.studio.show_wish = number
        self.wait(lambda: self.show.lights.picture.id == number, f"visual {number} did not come")
        self.run(seconds)

    def snap(self, name, seconds=0.5):
        """Keep the projection as a picture."""
        self.studio.set_toast("", seconds=0)
        self.run(seconds)
        self.show.frame(1 / 60, self.now)
        self.picture().save(self.out / f"{name}.jpg", quality=86, optimize=True, progressive=True)
        self.gfx.ren.present()
        print("  ", name)

    def picture(self):
        return Image.fromarray(self.gfx.ren.screenshot()[..., :3])

    def film(self, name, seconds, every=4, width=640):
        """Keep some seconds of the projection as a moving picture."""
        frames = []
        for number in range(round(seconds * 60)):
            self.now += 1 / 60
            self.band.play(1 / 60)
            self.show.frame(1 / 60, self.now)
            if number % every == 0:
                whole = self.picture()
                frames.append(whole.resize((width, whole.height * width // whole.width), Image.Resampling.LANCZOS))
            self.gfx.ren.present()
        frames[0].save(self.out / f"{name}.webp", save_all=True, append_images=frames[1:], duration=every * 1000 // 60, loop=0, quality=62, method=4)
        print("  ", name)

    def act(self, action, **data):
        return actions.ACTIONS[action](self.studio, {"action": action, **data})

    def turn_down(self, phone):
        """Let the show follow this phone, and turn it down to nothing."""
        ears = self.studio.ears
        self.studio.choose_input(phone.id)
        self.band.soft[phone.id] = 0
        self.wait(lambda: "silent" in ears.quiet, "nobody has noticed that it is silent")
        ears.bluetooth.turned_down = frozenset({phone.id})

    def turn_up(self, phone):
        self.band.soft.pop(phone.id)
        self.studio.ears.bluetooth.turned_down = frozenset()
        self.studio.choose_input(band.LINE.id)

    def look_at_the_room(self):
        """Let the finder look at an invented room, as it does with a camera."""
        looking, room = self.studio.finder, Room()

        class Eye:
            def __init__(self, _number):
                pass

            fix = close = lambda _self: None

            def take(self, _wait):
                return room.photo(np.zeros((180, 320), np.uint8) if looking._of is None else looking._of)

        looking.camera, looking.settle = Eye, 0
        looking.start("0")
        self.wait(lambda: not looking.state, "the finder did not end")

    def furnish(self):
        """A mapping as somebody makes it for a small stage: a poster, a drum and the front of a desk."""
        visual = self.visual
        self.act("switch", on=True)
        self.act("setlist", name="Opening", setlist={"entries": [
            {"id": "a", **visual(WAVES), "length": 30}, {"id": "b", **visual(GOLD), "length": 45},
            {"id": "c", "kind": "shuffle", "key": "", "name": "", "pool": "liked", "length": 180}, {"id": "d", **visual(BLOOM), "length": 16, "unit": "bars"},
            {"id": "e", **visual(SCALES), "hold": True}]})
        found = sorted(self.studio.finder.proposals, key=lambda zone: min(x for x, _ in zone["points"]))
        poster, *others = found
        plate = next(zone for zone in others if zone["shape"] == "ellipse")
        desk = max((zone for zone in others if zone is not plate), key=lambda zone: max(y for _, y in zone["points"]))
        layers = [("l2", "Drum", {"kind": "setlist", "key": "Opening", "name": "Opening"}), ("l3", "Desk front", {"kind": "color", "name": "Orange", "color": [255, 116, 24]})]
        zones = [("z5", "Poster", poster, ["l1"]), ("z6", "Drum", plate, ["l2"]), ("z7", "Desk", desk, ["l3"])]
        self.act("edit", edits=[{"part": "layers", "do": "add", "id": number, "value": {"name": name, "content": content}} for number, name, content in layers]
                 + [{"part": "zones", "do": "add", "id": number, "value": {"name": name, "shape": zone["shape"], "points": zone["points"], "layers": shown}} for number, name, zone, shown in zones]
                 + [{"part": "zones", "do": "delete", "id": "z1"}])
        for name in "Warehouse", "Blue Room":
            self.act("save", name=name)

    def dress(self):
        """Effects for a layer and for everything, some knobs that move by themselves, and two sides of the crossfader."""
        for layer, kind, value in (
            ("l1", "kaleido", {"knobs": [0.3, 0.2, 0.45], "moves": [None, None, None, {"source": "time", "shape": "wander", "length": 16, "low": 0.3, "high": 0.7}]}), ("l1", "trails", {"amount": 0.8}),
            ("", "hue", {"moves": [None, {"source": "beat", "shape": "sine", "length": 8, "low": 0.0, "high": 0.5}]}), ("", "bulge", {"knobs": [0.35, 0.4, 0.8, 0.7], "moves": [None, None, None, {"source": "bass", "low": 0.5, "high": 0.9}]}),
            ("", "vignette", {}),
        ):
            self.act("effect", layer=layer, do="add", kind=kind, value=value)
        self.act("edit", edits=[{"part": "layers", "id": number, "value": {"side": side}} for number, side in (("l1", "a"), ("l2", "b"))])
        self.studio.apply({"mix": 35})

    def visual(self, number):
        picture = self.show.lights.library.picture(number) or self.show.lights.library.picture(self.show.lights.library.ids()[number % 6])
        return {"kind": "visual", "key": picture.key, "name": picture.name}

    def shapes(self, places=EDITOR):
        """Ready shapes and letters, each with a visual of its own, and one that travels."""
        self.act("switch", on=True)
        self.act("start over")
        made = []
        for (shape, what, number), (x, y, wide, high) in zip(SHAPES, places, strict=True):
            zone = self.act("form", shape=shape, **{shape: what})["made"]
            self.act("edit", edits=[{"part": "zones", "id": zone, "value": {"points": [[x, y], [x + wide, y], [x + wide, y + high], [x, y + high]]}}])
            self.act("dress", zone=zone, content=self.visual(number))
            made.append(zone)
        rest = [zone.id for zone in self.studio.plans.mapping.zones if zone.id not in made]
        if rest:
            self.act("edit", edits=[{"part": "zones", "do": "delete", "id": zone} for zone in rest])
        return made

    def close(self):
        self.studio.sync.close()
        self.show.close()
        self.studio.ears.bluetooth = None
        self.studio.ears.close()


def pads(scene, *names):
    """Plug controllers with these names in, and nothing else."""
    desk, Pad.plugged = scene.show.desk, [(name, number + 7) for number, name in enumerate(names)]
    desk.inputs.pads.clear()
    for number in range(len(names)):
        desk.inputs.handle(SimpleNamespace(type=pygame.CONTROLLERDEVICEADDED, device_index=number))


def sound_at_the_projection(scene):
    """The mixer, the pages behind it, and what it says when nothing can be heard."""
    ears, own, desk, snap = scene.studio.ears, scene.studio.sounds, scene.show.desk, scene.snap
    press = Player(scene).press
    ears.bluetooth = band.two_phones()
    desk.do("sound")
    snap("sound", 2)
    press("GUIDE")
    snap("help-sound")
    press("GUIDE")
    own.set(band.LINE.id, speaker=True)         # everything that a cable can have is there while it is played
    desk.sound.focus(band.LINE.id)
    press("A")
    snap("sound-input", 1)
    press("B")
    own.set(band.LINE.id, speaker=False)
    for key, name in (band.SPEAKERS[0].id, "output"), ("phones", "phones"), ("together", "together"):
        desk.sound.focus(key)
        press("A")
        snap(f"sound-{name}")
        press("B")
    snap("sound-more")
    desk.open = ""
    desk.do("sound")
    out = own.out
    own.play_to()
    ears.look()
    snap("sound-outputs-off", 12)       # until what was heard before has gone from the meters
    own.play_to(*out)
    desk.sound.focus(band.PHONE.id)
    scene.turn_down(band.PHONE)
    snap("sound-own-volume")
    scene.turn_up(band.PHONE)
    desk.open = ""


def effects_at_the_projection(scene):
    """The column of the effects: those of a layer, one of them, what moves a knob, the list of all, and the help for it."""
    desk, press, snap = scene.show.desk, Player(scene).press, scene.snap
    before = scene.studio.plans.mapping
    scene.act("start over")
    scene.act("edit", edits=[{"part": "layers", "do": "add", "id": "l2", "value": {"name": "Logo", "content": scene.visual(GOLD)}}])
    scene.dress()
    scene.studio.apply({"mix": 0})
    desk.do("effects")
    snap("effects-everything", 2)
    press("DPAD_DOWN", "A", "DPAD_DOWN", "DPAD_DOWN", "DPAD_DOWN")
    snap("effects-knobs")
    press("DPAD_DOWN", "A", "DPAD_DOWN")
    snap("effects-moves")
    press("B", "B", "RIGHTSHOULDER")
    snap("effects-layer")
    desk.effects.add()
    desk.effects.group = 3
    press("DPAD_DOWN", "DPAD_DOWN", "DPAD_DOWN")
    snap("effects-choose", 2)
    press("GUIDE")
    snap("help-effects")
    press("GUIDE", "B", "START")
    scene.studio.plans.change(before)


def ready_at_the_projection(scene):
    """The ready shows: both walls of pictures, the words of one show, typing a name, and the strip below a show that runs."""
    desk, player = scene.show.desk, Player(scene)
    press, snap, before = player.press, scene.snap, scene.studio.plans.mapping
    desk.do("ready")
    snap("ready-wall", 1.5)
    press("RIGHTSHOULDER")
    snap("ready-wall-stages")
    desk.ready._open("wedding")
    snap("ready-card", 1)
    press("DPAD_DOWN", "A")
    snap("ready-keys")
    desk.close_menu()
    desk.ready.row = 0
    press("A")
    snap("ready-strip", 3)
    press("GUIDE")
    snap("help-ready")
    press("GUIDE")
    desk.open = ""
    scene.studio.plans.change(before)


def projection(scene):
    """Every screen at the projection."""
    inputs.controller.Controller = Pad
    studio, desk, player = scene.studio, scene.show.desk, Player(scene)
    pads(scene, "Xbox Series X Controller")
    press, snap = player.press, scene.snap

    scene.play(CALM)
    studio.show_qr_overlay, studio.first_password = True, PASSWORD
    snap("start-card")
    studio.show_qr_overlay, studio.first_password = False, ""

    scene.play(WAVES, 6)
    snap("show")
    press("START")
    snap("bar")
    press("DPAD_RIGHT", "DPAD_RIGHT", "DPAD_RIGHT")
    snap("bar-sequence")
    desk.close_menu()
    desk.ask_number()
    player.type(*"5852")
    scene.run(1)
    snap("number")
    desk.close_menu()
    desk.open = ""
    player.type("l")
    scene.run(3)
    snap("library", 1)
    desk._search()
    scene.run(1)
    snap("library-search")
    desk.open = ""

    for name, plugged in ("xbox", "Xbox Series X Controller"), ("playstation", "DualSense Wireless Controller"):
        pads(scene, plugged)
        press("GUIDE")
        snap(f"help-{name}")
        press("B")
    pads(scene, "Xbox Series X Controller")
    press("START", "GUIDE")
    snap("help-bar")
    press("GUIDE")
    desk.open = ""
    player.type("h")
    snap("help-keyboard")
    desk.open = ""
    press("START", "B")   # the hints name the buttons of what was used last

    sound_at_the_projection(scene)

    desk.do("map")
    scene.run(0.3)
    desk.map._found = studio.finder.revision
    scene.look_at_the_room()
    snap("map-found", 1)
    desk.map._discard()
    desk.open = ""
    scene.furnish()
    scene.play(STAR)
    desk.do("map")
    scene.run(0.3)
    desk.map.number = "z6"
    for page, name in (ZONES, "zones"), (LAYERS, "layers"), (MAPPING, "mapping"):
        desk.map.page, desk.map.focus = page, 0
        snap(f"map-{name}")
    desk.map.page = ZONES
    press("GUIDE")
    snap("help-map")
    press("GUIDE")
    desk.map.add()
    snap("pick-shape")
    for name in "party", "letter", "word":
        press("RIGHTSHOULDER")
        snap(f"pick-{name}")
    desk.open = ""

    effects_at_the_projection(scene)
    ready_at_the_projection(scene)

    star, *_, heart = scene.shapes()
    desk.do("map")
    scene.run(3)
    desk.map.number, desk.map.page = star, ZONES
    snap("map-letters", 4)
    scene.act("travel", zone=star, kind="eight")
    scene.act("travel", zone=heart, kind="wave")
    desk.map.page, desk.map.stop = MOVEMENT, 3
    snap("map-movement", 1.5)
    desk.open = ""
    scene.run(1)
    snap("shapes")
    scene.shapes(PARADE)
    star, *_, heart = (zone.id for zone in studio.plans.mapping.zones)
    scene.act("travel", zone=star, kind="eight")
    scene.act("travel", zone=heart, kind="circle")
    scene.run(3)
    scene.film("shapes-moving", 8)      # once around


# -- the page ----------------------------------------------------------------------------------------------------------------
README = ROOT / "docs" / "screenshots"
PHONE, TABLET, DESKTOP = {"width": 390, "height": 844}, {"width": 1180, "height": 820}, {"width": 1440, "height": 900}
TALL = 3200          # a window for whole panels


def facts(answer):
    """What the page learns from a studio on a real Raspberry Pi with everything plugged in."""
    kinds = [("audio", "The music"), ("tap", "Tapping"), ("prodj", "Pro DJ Link"), ("stagelinq", "StagelinQ"), ("os2l", "OS2L, such as VirtualDJ"), ("link", "Ableton Link"), ("midi", "MIDI clock")]
    beat = {"tempo": 126.0, "source": "prodj", "title": "Pro DJ Link", "place": 1.2, "bar_beats": 4, "track": {"artist": "Night Bus", "title": "Harbor Lights"},
            "sources": [{"name": "prodj", "tempo": 126.0, "detail": "CDJ-3000, deck 2", "fits": True, "playing": True, "title": "Pro DJ Link"},
                        {"name": "audio", "tempo": 125.9, "detail": "sure", "fits": True, "playing": True, "title": "The music"}],
            "kinds": [{"name": name, "title": title} for name, title in kinds],
            "osc": {"mode": "paired", "port": 8000, "addresses": ["192.168.4.1"], "bluetooth": "192.168.5.1", "devices": ["192.168.4.23", "iPad on the cable"], "wired": ["iPad on the cable"], "asking": ["192.168.4.31"], "paired": ["192.168.4.23"], "problem": ""}}
    return {**answer, "sync": {**(answer.get("sync") or {}), **beat}, "problem": "", "osc": "paired", "fps": 60.0, "download": {**answer["download"], "state": "", "newer": False}}


SEND = "([action, data]) => post('/api/mapping', { action, ...data })"
LOOKS = "* { animation: none !important; transition: none !important; } .toast { display: none !important; }"


class Page:
    """The controls in a browser, one size at a time."""

    def __init__(self, browser, address, out, password):
        self.browser, self.address, self.out, self.password, self.state = browser, address, out, password, None

    def open(self, size, scale=2.0):
        context = self.browser.new_context(viewport=size, device_scale_factor=scale, storage_state=self.state, bypass_csp=True, has_touch=size["width"] < 1000, is_mobile=size["width"] < 1000)
        page = self.page = context.new_page()
        page.set_default_timeout(15_000)
        page.route("**/api/status", self._status)
        page.goto(self.address)
        page.add_style_tag(content=LOOKS + (" #tabs { visibility: hidden; }" if size["height"] == TALL else ""))
        if self.state is None:
            page.wait_for_selector("#password")
            self.snap("page-sign-in")
            page.fill("#password", self.password)
            page.press("#password", "Enter")
        page.wait_for_selector("#studio:not([hidden])")
        page.wait_for_function("() => status.show?.id && status.sync")
        self.state = context.storage_state()

    @staticmethod
    def _status(route):
        with suppress(Exception):       # the page may be gone by now
            answer = route.fetch()
            route.fulfill(response=answer, body=json.dumps(facts(answer.json())))

    def snap(self, name, of=None, around=0):
        """Keep the visible page, or only one part of it."""
        self.page.wait_for_timeout(400)
        path = str(self.out / f"{name}.jpg")
        if of is None:
            self.page.screenshot(path=path, type="jpeg", quality=86)
        else:
            part = self.page.locator(of).first
            part.wait_for()
            part.scroll_into_view_if_needed()
            self.page.wait_for_timeout(200)
            box = part.bounding_box()
            clip = {"x": max(0, box["x"] - around), "y": max(0, box["y"] - around), "width": box["width"] + 2 * around, "height": box["height"] + 2 * around}
            self.page.screenshot(path=path, type="jpeg", quality=86, clip=clip)
        print("  ", name)

    def tab(self, name):
        self.page.evaluate("() => { closeDialog(); scrollTo(0, 0); }")
        self.page.evaluate("(name) => openTab(name)", name)
        self.page.wait_for_timeout(500)

    def map(self, script):
        """Open something of the mapping."""
        self.tab("mapping")
        self.page.wait_for_function("() => plan")
        self.page.evaluate(script)
        self.page.wait_for_timeout(700)

    def effects(self, layer, more=""):
        """The effects of a layer, or of everything."""
        self.tab("effects")
        self.page.wait_for_function("() => plan && catalog")
        self.page.evaluate(f"() => {{ whose = '{layer}'; openEffect = openKnob = ''; {more}; drawMapping(); }}")
        self.page.wait_for_timeout(300)

    def panel(self, title):
        """The panel with this heading."""
        return f'.panel:visible:has(h3:text-is("{title}"))'


def zone(number):
    return f"() => {{ part = 'zones'; zoneId = '{number}'; drawMapping(); }}"


def on_a_phone(page, scene):
    page.open(PHONE)
    page.snap("page-show")
    page.tab("library")
    page.page.wait_for_function("() => [...document.querySelectorAll('.visual img')].slice(0, 6).every((e) => e.complete && e.naturalWidth)")
    page.snap("page-library")
    page.page.fill("#search", "#5852")
    page.page.wait_for_timeout(900)
    page.snap("page-library-number")
    page.page.fill("#search", "")
    page.tab("system")
    page.snap("page-system")
    page.map(zone("z6"))
    page.snap("page-map-phone")
    page.map("() => $('map-figure').click()")
    page.snap("page-shapes-phone")
    computer = scene.studio.computers.pop(band.LAPTOP.id)
    page.tab("show")
    page.page.wait_for_selector("#stranger:not([hidden])")
    page.snap("page-computer", "#stranger", 10)
    scene.studio.computers[band.LAPTOP.id] = computer


def panels_on_a_phone(page):
    """Each panel for itself."""
    page.open({**PHONE, "height": TALL})
    page.snap("page-beat", "#sync", 10)
    page.snap("page-sequence-hold", page.panel("Sequence"), 10)
    page.page.evaluate("() => change({ show_order: 'shuffle', show_seconds: 45, show_pool: 'liked' })")
    page.page.wait_for_timeout(700)
    page.snap("page-sequence", page.panel("Sequence"), 10)
    page.tab("system")
    for name, title in (("live", "In front of people"), ("beat-from", "Beat from"), ("osc", "TouchOSC and other OSC"), ("strobe", "Strobe filter"),
                        ("hand", "Playing by hand"), ("connect", "Connect another device"), ("defaults", "Defaults"), ("pi", "Raspberry Pi")):
        page.snap(f"page-{name}", page.panel(title), 10)
    page.tab("sound")
    page.snap("page-bluetooth", page.panel("Phones, with Bluetooth"), 10)
    page.snap("page-together", page.panel("Show and sound together"), 10)
    page.map(zone("z5"))
    page.snap("panel-zone", "#map-zones", 10)
    page.map("() => { part = 'layers'; openLayer = 'l2'; drawMapping(); }")
    page.snap("panel-layers", "#map-layers", 10)
    page.map("() => { part = 'setlists'; drawMapping(); openSetlist('Opening'); }")
    page.snap("panel-setlist", "#map-setlists", 10)


def sound_in_the_browser(page, scene):
    """The mixer on a phone, what is behind its buttons, and on a tablet with everything in view."""
    page.open(PHONE)
    page.tab("sound")
    page.page.wait_for_timeout(1500)        # until the meters are up
    page.page.evaluate("() => $('mixer-in').scrollIntoView()")
    page.snap("page-sound")
    scene.studio.sounds.set(band.LINE.id, speaker=True)
    page.page.wait_for_function("() => status.audio.channels.find((each) => each.id === 'line').speaker")
    page.page.evaluate("() => detailsOf('line')")
    page.snap("page-sound-more")
    page.page.evaluate("() => { closeDialog(); detailsOf('jack'); }")
    page.snap("page-sound-output", "#map-dialog")
    scene.studio.sounds.set(band.LINE.id, speaker=False)
    page.open(TABLET)
    page.tab("sound")
    page.page.wait_for_timeout(1500)
    page.snap("page-sound-tablet")


def on_a_computer(page):
    page.open(DESKTOP, 1.0)
    page.snap("page-desktop")
    page.map("() => { offers.zones = plan.finder.proposals; part = 'zones'; foundRoom(); }")
    page.snap("map-page-found")
    page.page.evaluate("() => { offers.zones = []; }")
    page.map(zone(""))
    page.snap("map-page")
    page.map(zone("z5"))
    page.snap("map-page-zone")
    page.map("() => { part = 'layers'; openLayer = ''; drawMapping(); }")
    page.snap("map-page-layers")
    page.map("() => { part = 'setlists'; drawMapping(); }")
    page.snap("map-page-setlists")
    for name, script in (("content", "() => chooseContent(plan.mapping.layers[0])"), ("saved", "() => savedMappings()"), ("find", "() => $('map-find').click()"),
                         ("shapes", "() => $('map-figure').click()"), ("text", "() => $('map-text').click()")):
        page.map(script)
        if name == "text":
            page.page.fill("#map-dialog input", "DJ")
            page.page.wait_for_timeout(700)
        page.snap(f"dialog-{name}", "#map-dialog")
        page.page.evaluate("() => closeDialog()")


def effects_in_the_browser(page):
    page.open(PHONE)
    page.effects("")
    page.snap("page-effects")
    page.page.click("#fx-head .main")
    page.snap("page-effects-choose")
    page.open({**PHONE, "height": TALL})
    page.effects("", "openKnob = 'all e1 1'; openEffect = 'e1'")
    page.snap("panel-effect", ".effect", 10)
    page.effects("l1")
    page.snap("panel-effects-layer", "#fx-layer", 10)
    page.snap("panel-crossfader", ".fx-setup", 10)
    page.open(DESKTOP, 1.0)
    page.effects("")
    page.snap("page-effects-desktop")
    page.page.click("#fx-head .main")
    page.snap("dialog-effects", "#map-dialog")


def ready_in_the_browser(page):
    page.open(PHONE)
    page.tab("ready")
    page.page.wait_for_function("() => [...document.querySelectorAll('.ready-card img')].slice(0, 8).every((e) => e.complete && e.naturalWidth)")
    page.snap("page-ready")
    page.page.evaluate("() => openReady('wedding')")
    page.page.wait_for_selector(".ready-words")
    page.snap("page-ready-words")
    page.page.evaluate("() => closeDialog()")


def shapes_in_the_browser(page, made):
    star, heart = made[0], made[-1]
    page.open(DESKTOP, 1.0)
    page.map(f"() => {{ ({zone(star)})(); }}")
    page.snap("map-page-shapes")
    for number, kind in (star, "eight"), (heart, "wave"):
        page.page.evaluate(SEND, ["travel", {"zone": number, "kind": kind}])
    page.page.evaluate("() => loadMapping()")
    page.map(zone(star))
    page.snap("map-page-movement", ".map-stage")
    page.open({**PHONE, "height": TALL})
    page.map(zone(star))
    page.snap("panel-movement", page.panel("Movement"), 10)


def page(scene):
    """Every page of the controls. The browser has a thread of its own, because the show needs this one."""
    from playwright.sync_api import sync_playwright

    scene.look_at_the_room()
    scene.furnish()
    scene.studio.ears.bluetooth = band.two_phones()
    scene.play(WAVES)
    auth = AuthManager(Path(config.CONFIG_FILE).with_name("auth.json"))
    web.CONNECTIONS, web.BURST, web.PER_SECOND = 200, 5000, 2000
    server = web.start_studio_server(scene.studio, auth, port=0, host="127.0.0.1")
    address, wishes, failed, done = f"http://127.0.0.1:{server.server_address[1]}", [], [], threading.Event()

    def browse():
        try:
            with sync_playwright() as driver:
                browser = driver.chromium.launch(channel=browser_channel())
                controls = Page(browser, address, scene.out, auth.first_password)
                on_a_phone(controls, scene)
                panels_on_a_phone(controls)
                sound_in_the_browser(controls, scene)
                on_a_computer(controls)
                ready_in_the_browser(controls)
                dressed = threading.Event()
                wishes.append(lambda: (scene.dress(), dressed.set()))
                dressed.wait(30)
                effects_in_the_browser(controls)
                made, ready = [], threading.Event()
                wishes.append(lambda: (made.extend(scene.shapes()), ready.set()))
                ready.wait(30)
                shapes_in_the_browser(controls, made)
                browser.close()
        except Exception as error:
            failed.append(error)
        finally:
            done.set()

    threading.Thread(target=browse, name="browser").start()
    while not done.is_set():
        while wishes:
            wishes.pop()()
        before = time.monotonic()
        scene.run(1 / 60)
        time.sleep(max(0.0, 1 / 30 - (time.monotonic() - before)))
    server.shutdown()
    if failed:
        raise failed[0]


# -- the art of the repository -----------------------------------------------------------------------------------------------
def art(scene):
    """The banner, the picture that other sites show for a link, and some visuals side by side."""
    from playwright.sync_api import sync_playwright

    grid, wide, high = Image.new("RGB", (3 * 426 + 4, 3 * 240 + 4)), 426, 240
    pictures = {}
    for place, number in enumerate((WAVES, STAR, BLOOM, GOLD, SCALES, RINGS, NEON, SWIRL, CALM)):
        scene.play(number, 5)
        picture, kept = scene.picture(), BytesIO()
        picture.save(kept, "JPEG", quality=90)
        pictures[number] = base64.b64encode(kept.getvalue()).decode()
        grid.paste(picture.resize((wide, high), Image.Resampling.LANCZOS), (place % 3 * (wide + 2), place // 3 * (high + 2)))
    grid.save(README / "visuals.jpg", quality=84, optimize=True, progressive=True)
    fonts = ROOT / "motion_studio" / "assets" / "fonts"
    letters = {name: base64.b64encode((fonts / file).read_bytes()).decode() for name, file in (("big", "Barlow-ExtraBold.ttf"), ("small", "BarlowSemiCondensed-Medium.ttf"))}
    sheet = (Path(__file__).with_name("banner.html")).read_text(encoding="utf-8")
    for name, data in {**{f"visual-{number}": data for number, data in pictures.items()}, **{f"font-{name}": data for name, data in letters.items()}}.items():
        sheet = sheet.replace("{{" + name + "}}", data)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=browser_channel())
        for name, width, height, scale in ("banner", 1280, 400, 2), ("social", 1280, 640, 1):
            page = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale).new_page()
            page.set_content(sheet.replace("{{kind}}", name))
            page.evaluate("() => Promise.all([...document.fonts].map((font) => font.load()))")
            page.wait_for_timeout(500)
            page.screenshot(path=str(scene.out / f"{name}.jpg"), type="jpeg", quality=88)
        browser.close()


def readme(folder):
    """Put pictures of the wiki side by side for the README, and some of the ready shows."""
    def side_by_side(name, names, columns, width, gap=16, folder=folder):
        pictures = [Image.open(folder / f"{each}.jpg") for each in names]
        pictures = [picture.resize((width, picture.height * width // picture.width), Image.Resampling.LANCZOS) for picture in pictures]
        high = pictures[0].height
        sheet = Image.new("RGB", (columns * (width + gap) + gap, -(-len(pictures) // columns) * (high + gap) + gap), (46, 42, 38))
        for place, picture in enumerate(pictures):
            sheet.paste(picture, (gap + place % columns * (width + gap), gap + place // columns * (high + gap)))
        sheet.save(README / f"{name}.jpg", quality=84, optimize=True, progressive=True)

    side_by_side("controls", ("page-show", "page-library", "page-map-phone", "page-system"), 4, 390)
    side_by_side("projection", ("bar", "map-movement", "sound", "help-xbox"), 2, 800)
    side_by_side("shows", ("wedding", "birthday", "newyear", "sweet", "techno", "disco", "halloween", "rock", "jazz"), 3, 480, folder=shows.PICTURES)

    def with_phone(name, projected, page):
        column, phone = Image.open(folder / f"{projected}.jpg"), Image.open(folder / f"{page}.jpg")
        phone = phone.resize((phone.width * column.height // phone.height, column.height), Image.Resampling.LANCZOS)
        sheet = Image.new("RGB", (column.width + phone.width + 48, column.height + 32), (46, 42, 38))
        sheet.paste(column, (16, 16))
        sheet.paste(phone, (column.width + 32, 16))
        sheet.save(README / f"{name}.jpg", quality=84, optimize=True, progressive=True)

    with_phone("effects", "effects-knobs", "page-effects")
    with_phone("ready", "ready-wall", "page-ready")
    with_phone("sound", "sound", "page-sound")
    shutil.copyfile(folder / "map-page-zone.jpg", README / "mapping.jpg")
    shutil.copyfile(folder / "shapes-moving.webp", README / "shapes-moving.webp")


def browser_channel():
    """The browser that this computer has, or None for the one of playwright."""
    known = ("msedge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"), ("chrome", "/usr/bin/google-chrome")
    return next((name for name, file in known if Path(file).exists()), None)


def main():
    parser = argparse.ArgumentParser(description="Take the pictures of the wiki again")
    parser.add_argument("part", choices=("projection", "page", "art", "readme"))
    parser.add_argument("out", type=Path, help="folder of the pictures")
    options = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    options.out.mkdir(parents=True, exist_ok=True)
    if options.part == "readme":
        readme(options.out)
        return
    finder.load()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        scene = Scene(Path(folder), options.out)
        try:
            {"projection": projection, "page": page, "art": art}[options.part](scene)
        finally:
            scene.close()


if __name__ == "__main__":
    main()
