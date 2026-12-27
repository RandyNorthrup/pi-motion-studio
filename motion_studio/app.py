#!/usr/bin/env python3
"""Motion Studio: the display loop and the start of everything else."""

import argparse
import contextlib
import gc
import logging
import os
from pathlib import Path
import signal
import socket
import sys
import threading
import time

# Raspberry Pi OS Lite has no desktop. SDL then draws straight to the display.
if sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")

import pygame

from motion_studio.auth import AuthManager
from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import media
from motion_studio.lightshow.desk import Desk
from motion_studio.lightshow.ears import Ears
from motion_studio.lightshow.mixer import why_dark
from motion_studio.lightshow.show import LightShow
from motion_studio.lightshow.stage import Stage
from motion_studio.lightshow.sync.hub import Sync
from motion_studio.net import Net
from motion_studio.overlays import ConnectCard, Messages
from motion_studio.studio import Studio
from motion_studio.web.server import start_studio_server

log = logging.getLogger(__name__)

FADE, SLOW_FADE = 0.4, 5.0  # seconds to black and back, for a blackout and for a fade
FAULTS, AT_ONCE = 3, 2.0    # so many faults of the menus in so many seconds, and they rest until somebody presses something
FAILED = object()


class Pace:
    """Even time steps. Frames are finished at irregular times, but the display shows them at regular ones."""

    def __init__(self):
        self.usual, self.behind = 1 / 60, 0.0

    def step(self, passed):
        passed = min(0.05, passed)
        self.usual += (passed - self.usual) * 0.05
        step = min(0.05, max(0.0, self.usual + self.behind * 0.1))
        self.behind += passed - step
        return step


class Telemetry(threading.Thread):
    """Reads temperature and power state, and saves changed settings, away from the display loop."""

    LASTS, NEWS = 3.0, 600.0        # seconds: how long the power has to be short until somebody should know, and for how long that is news

    def __init__(self, studio):
        super().__init__(daemon=True, name="telemetry")
        self.studio, self.net = studio, Net()
        self.power = next((p.parent / "in0_lcrit_alarm" for p in Path("/sys/class/hwmon").glob("*/name")
                           if p.read_text(encoding="utf-8").strip() == "rpi_volt"), Path("missing"))
        self.short = []         # when the voltage was too low

    def look(self, now):
        """The voltage falls for a moment when something is plugged in. That is no reason to worry anybody, but more than that is."""
        if self.power.read_text(encoding="utf-8").strip() == "1":
            self.short.append(now)
        self.short = [then for then in self.short if now - then < self.NEWS]
        self.studio.power_ok = not self.short or self.short[-1] - self.short[0] < self.LASTS

    def run(self):
        while self.studio.running:
            try:
                self.studio.temperature = f"{int(Path('/sys/class/thermal/thermal_zone0/temp').read_text(encoding='utf-8')) / 1000:.0f} °C"
                self.look(time.monotonic())
            except (OSError, ValueError):
                pass  # not a Raspberry Pi
            self.net.part("Saving the settings", self.studio.save)
            self.studio.unsaved.wait(4.0)


class Show:
    """The visuals, the blackout over them, and what the studio itself has to say on top. If anything of the latter fails, the visuals go on."""

    def __init__(self, studio, gfx, ears, invite=None):
        self.studio, self.gfx, self.ears, self.net = studio, gfx, ears, Net()
        self.connect, self.messages, self.dark, self.faded = ConnectCard(gfx, invite), Messages(gfx), 0.0, 0.0
        self.lights = self.stage = self.desk = None
        self._begin()

    def _begin(self):
        self.lights = LightShow(self.studio, self.gfx.ren, self.ears)
        self.stage = Stage(self.studio, self.gfx.ren, self.lights, clock=getattr(self.studio, "clock", None))
        self.desk = Desk(self.studio, self.gfx, self.lights)
        self._faults, self._rests = [], False           # when the desk has failed of late, and whether it rests because of that
        # Everything that exists now stays for long. Later collections skip it.
        gc.unfreeze()
        gc.collect()
        self.gfx.ren.collect()
        gc.freeze()

    def close(self):
        self.stage.close()
        self.desk.close()
        self.studio.show, self.studio.library = {}, None

    def frame(self, dt, now):
        studio, gfx = self.studio, self.gfx
        if studio.download.taken():  # begin again with the new visuals
            self.close()
            self._begin()
        lights = self.lights
        studio.library, studio.problem = lights.library, lights.problem
        gfx.ren.clear()
        if self._rests and self.net.part("The desk", self.desk.wakes):
            self._rests = False
        pattern = self.net.part("The picture for a camera", studio.finder.screen, gfx.ren)
        if pattern is not None:     # nothing may cover what the camera looks for
            self._work("The desk", self.desk.wait, dt, now)
            gfx.picture(pattern, W / 2, H / 2, W, H)
            studio.finder.shown()
            return
        self._work("The desk", self.desk.update, dt, now)
        if not self.stage.frame(dt):
            self._over("The note about loading", self.messages.loading)
        if studio.brightness < 100:
            gfx.screen((0, 0, 0), 1 - studio.brightness / 100)
        self.dark = min(1.0, max(0.0, self.dark + (dt if studio.blackout else -dt) / FADE))
        self.faded = min(1.0, max(0.0, self.faded + (dt if studio.fade else -dt) / SLOW_FADE))
        light = (1 - self.dark) * (1 - self.faded)
        if light < 1:
            gfx.screen((0, 0, 0), 1 - light)
        if studio.plans.on and not studio.live and not studio.blackout and not studio.fade:
            self._over("The reason for the dark", lambda: self.messages.why(why_dark(studio.plans.mapping, studio.mix), self.desk.middle))
        self._work("The menu", self.desk.draw, dt, now)
        if studio.show_qr_overlay:
            self._over("The card for phones", self._card)
        if not studio.live and not studio.blackout and not studio.fade and not self.desk.tells:
            self._over("The note", self.messages.draw, now, studio.toast, "" if lights.now else studio.problem)

    def _card(self):
        """The code that brings a phone here."""
        studio = self.studio
        if studio.card_page is not None:
            self.connect.wanted, studio.card_page = studio.card_page, None
        if studio.card_wish:
            wish, studio.card_wish = studio.card_wish, 0
            if not self.connect.turn(wish):
                self.desk.put_card_away()
        self.connect.draw(studio.first_password, studio.joined)

    # -- what may fail ----------------------------------------------------------------------------
    def _over(self, name, draw, *given):
        """Something that lies over the picture. Returns whether that worked. If it did not, nothing of it is there: half of a menu would be worse."""
        mark = self.gfx.ren.mark()
        worked = self.net.part(name, draw, *given, instead=FAILED) is not FAILED
        if not worked:
            self.gfx.ren.undo(mark)
        return worked

    def _work(self, name, act, dt, now):
        """The part of the desk in this frame. A fault closes what is open. After some of them at once the desk rests, until somebody presses something."""
        if self._rests or self._over(name, act, dt):
            return
        self.net.part("Closing the desk", self.desk.give_up)
        self._faults = [*(fault for fault in self._faults if now - fault < AT_ONCE), now]
        if len(self._faults) >= FAULTS:
            self._faults, self._rests = [], True
            log.error("the desk rests until somebody presses something")


def take_display():
    """Pi Home shows a picture of its own while this program loads. Ask it for the display, and wait until that is free."""
    number = os.environ.pop("PI_HOME_DISPLAY", "")
    if number.isdecimal():
        with contextlib.suppress(OSError), socket.socket(fileno=int(number)) as line:
            line.settimeout(5)
            line.send(b".")
            line.recv(1)


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Visuals for projectors that react to music")
    parser.add_argument("--demo", action="store_true", help="play to made-up music instead of an audio input")
    parser.add_argument("--port", type=int, default=8080, help="port of the controls (default: %(default)s)")
    parser.add_argument("--hidden", action="store_true", help="draw without a window")
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    studio = Studio()

    def stop(_signal, _frame):
        studio.running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    auth = AuthManager()
    if auth.first_password:
        # Until the first sign-in this card is the only way to learn the password.
        studio.first_password, studio.show_qr_overlay = auth.first_password, True
    take_display()
    gfx = GfxEngine(hidden=options.hidden)
    log.info("renderer: %s", gfx.ren.description)
    Telemetry(studio).start()
    studio.ears = ears = Ears(studio, invent=options.demo)
    studio.sync = sync = Sync(studio)
    studio.clock, ears.beat = sync.clock, sync.tracker
    if ears.link:
        ears.link.ticks = sync.relay.hear
    media.tidy()
    server = start_studio_server(studio, auth, port=options.port)
    show = Show(studio, gfx, ears, auth.invite)

    clock, pace = pygame.time.Clock(), Pace()
    # The display sets the pace. Waiting here as well would use up the time that a slow frame needs to catch up.
    limit = 60 if options.hidden else 90
    frames, counted_from = 0, time.monotonic()
    while studio.running:
        dt = pace.step(clock.tick(limit) / 1000)
        now = time.monotonic()
        for event in pygame.event.get():
            if event.type == pygame.QUIT or event.type == pygame.KEYDOWN and event.key == pygame.K_q and event.mod & pygame.KMOD_CTRL:
                studio.running = False
            else:
                show.net.part("A device", show.desk.inputs.handle, event)
        show.net.part("The beat", sync.tick, now)
        show.frame(dt, now)
        gfx.ren.present()
        frames += 1
        if now - counted_from >= 1.0:
            studio.fps = frames / (now - counted_from)
            frames, counted_from = 0, now

    server.shutdown()
    studio.save()
    show.close()
    sync.close()
    ears.close()
    pygame.quit()


if __name__ == "__main__":
    main()
