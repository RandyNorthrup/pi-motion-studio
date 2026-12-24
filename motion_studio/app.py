#!/usr/bin/env python3
"""Motion Studio: the display loop and the start of everything else."""

import argparse
from collections import deque
import gc
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time

# Raspberry Pi OS Lite has no desktop. SDL then draws straight to the display.
if sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")

import pygame

from motion_studio import calibration
from motion_studio.audio import SoundEngine
from motion_studio.auth import AuthManager
from motion_studio.gfx import GfxEngine
from motion_studio.overlays import ConnectCard, Messages
from motion_studio.program import Program, is_open
from motion_studio.scenes import CATEGORIES, SCENES
from motion_studio.simulation import SimulatedVision
from motion_studio.stage import Room, Scene
from motion_studio.studio import Studio
from motion_studio.vision_worker import VisionProcess
from motion_studio.web.server import start_studio_server

log = logging.getLogger(__name__)

FADE_OUT, FADE_IN = 0.22, 0.45
SETTLE = 0.35           # seconds without contacts after a scene change
STALE = 0.18            # tracking results older than this do not count
CAMERA_LOST = 2.5


def catalog():
    """What the controls need to know about every scene."""
    return [
        {
            "id": cls.id, "name": cls.name, "category": cls.category, "accent": list(cls.accent), "description": cls.description,
            "camera": cls.camera, "floor": cls.suits("floor"),
            "game": hasattr(cls, "seconds"), "versus": getattr(cls, "versus", False), "computer": getattr(cls, "computer", False),
            "clears": cls.clear is not Scene.clear, "thumb": f"/thumb/{cls.id}.jpg",
        }
        for cls in SCENES.values()
    ]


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

    def __init__(self, studio):
        super().__init__(daemon=True, name="telemetry")
        self.studio = studio
        self.power = next((p.parent / "in0_lcrit_alarm" for p in Path("/sys/class/hwmon").glob("*/name")
                           if p.read_text(encoding="utf-8").strip() == "rpi_volt"), Path("missing"))

    def run(self):
        while self.studio.running:
            try:
                self.studio.temp_str = f"{int(Path('/sys/class/thermal/thermal_zone0/temp').read_text(encoding='utf-8')) / 1000:.0f} °C"
                self.studio.power_ok = int(self.power.read_text(encoding="utf-8")) == 0
            except (OSError, ValueError):
                pass  # not a Raspberry Pi
            self.studio.save()
            time.sleep(4.0)


class Show:
    """One scene at a time, a curtain between them, and the studio's own messages on top."""

    def __init__(self, studio, gfx, sound):
        self.studio, self.gfx, self.sound = studio, gfx, sound
        self.room, self.program, self.messages = Room(studio.field), Program(), Messages(gfx)
        self.connect = ConnectCard(gfx)
        self.scene, self.curtain, self.quiet_until = None, 1.0, 0.0
        self._started = self._field_ts = time.monotonic()

    # -- scenes -------------------------------------------------------------------
    def open(self, scene_id):
        """Replace the scene. The old one is freed first: both may not fit into memory."""
        cls = SCENES[scene_id]
        self.gfx.ren.clear()
        self.messages.curtain(cls.name, cls.accent, 1.0)
        self.gfx.ren.present()
        self.scene = None
        gc.unfreeze()
        gc.collect()
        self.gfx.ren.collect()
        started = time.monotonic()
        self.scene = cls(self.gfx, self.sound)
        self.scene.best = self.studio.bests.get(scene_id, 0)
        # Everything that exists now stays for long. Later collections skip it.
        gc.freeze()
        log.info("%s ready after %.2f s", scene_id, time.monotonic() - started)
        self.sound.music(cls.music)
        self.quiet_until = time.monotonic() + SETTLE

    def _change(self, dt):
        """Work the curtain. Returns True while the old scene still has to leave."""
        studio = self.studio
        if studio.reset_scene_req:
            studio.reset_scene_req = False
            self.open(studio.scene_id)
        if self.scene is not None and self.scene.id == studio.scene_id:
            self.curtain = max(0.0, self.curtain - dt / FADE_IN)
            return
        self.curtain = min(1.0, self.curtain + dt / FADE_OUT) if self.scene is not None else 1.0
        if self.curtain >= 1.0:
            self.open(studio.scene_id)

    def _autoplay(self, dt):
        studio, room = self.studio, self.room
        if not studio.autoplay or studio.paused or self.scene is None:
            self.program.stay = 0.0
            return
        playlist = studio.playlist or tuple(i for i, cls in SCENES.items() if cls.category != "setup" and cls.suits(studio.view_mode))
        following = self.program.next_scene(dt, studio.scene_id, playlist, studio.autoplay_minutes * 60,
                                            phase=getattr(self.scene, "phase", ""), occupied=room.present > 0)
        if following:
            studio.open_scene(following)

    # -- people -------------------------------------------------------------------
    def _look(self, dt, now):
        """Take over the newest tracking results."""
        studio, room = self.studio, self.room
        with studio.lock:
            fresh = now - studio.last_tracking_ts < STALE and studio.tracked_scene == studio.scene_id and now > self.quiet_until
            mirror = studio.view_mode == "mirror"
            room.blobs = list(studio.latest_blobs) if fresh else []
            found = studio.latest_field if fresh else None
            room.mirror = studio.latest_mirror_rgb if mirror else None
            stamp = studio.last_tracking_ts
            room.view_mode, room.players = studio.view_mode, 2 if studio.play_mode == "2p" else 1
            room.mirror_alpha = studio.mirror_alpha / 100
            if now - studio.latest_cam_ts > CAMERA_LOST:
                problem = "No picture from the camera. Check its cable."
            elif mirror:
                problem = ""
            elif studio.homography is None:
                problem = "The camera is not calibrated yet. Start the calibration in the controls."
            elif not studio.aligned:
                problem = "The camera has moved. Aim it at the whole picture and calibrate again."
            else:
                problem = ""
            # The camera needs a moment after the start.
            room.problem = studio.problem = problem if now - self._started > 8 else ""
        # The field follows the camera, not the display.
        room.news = stamp != self._field_ts or found is None
        self._field_ts = stamp
        if found is None:
            room.field.fade(min(0.1, dt))
        elif room.news:
            room.field.adopt(found)

    # -- frames -------------------------------------------------------------------
    def frame(self, dt, now):
        """Advance and draw. Returns False while the picture is off."""
        studio, gfx = self.studio, self.gfx
        studio.asleep = not is_open(studio.display, studio.open_from, studio.open_until, studio.minute_of_day())
        self.sound.enabled, self.sound.music_on, self.sound.volume = studio.audio_on and not studio.asleep, studio.music_on, studio.volume / 100
        self.sound.update()
        if studio.asleep:
            gfx.ren.clear()
            return False
        self._autoplay(dt)
        self._change(dt)
        self._look(dt, now)
        scene, room = self.scene, self.room
        if studio.clear_canvas_req:
            studio.clear_canvas_req = False
            scene.clear()
        step = 0.0 if studio.paused else dt * studio.game_speed
        room.advance(step)
        scene.advance(step, room)
        studio.score, studio.best, studio.phase = scene.score, scene.best, getattr(scene, "phase", "")
        studio.record_best(scene.id, scene.best)

        gfx.ren.clear()
        scene.render(room, hud=not studio.minimal_hud)
        if studio.show_grid:
            gfx.draw_alignment_grid(room.blobs)
        if studio.paused:
            self.messages.paused()
        if self.curtain > 0:
            self.messages.curtain("", scene.accent, self.curtain)
        if studio.show_qr_overlay:
            self.connect.draw(studio.first_password)
        self.messages.draw(now, studio.toast, "" if scene.category == "setup" else room.problem)
        return True


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Interactive projections for walls and floors")
    parser.add_argument("--demo", type=int, metavar="PLAYERS", help="simulate players instead of using a camera")
    parser.add_argument("--port", type=int, default=8080, help="port of the controls (default: %(default)s)")
    parser.add_argument("--hidden", action="store_true", help="draw without a window")
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    studio = Studio(SCENES)

    def stop(_signal, _frame):
        studio.running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    auth = AuthManager()
    if auth.first_boot_admin_password:
        # Until the first sign-in this card is the only way to learn the password.
        studio.first_password, studio.show_qr_overlay = auth.first_boot_admin_password, True
    gfx = GfxEngine(hidden=options.hidden)
    log.info("renderer: %s", gfx.ren.description)
    sound = SoundEngine()
    vision = VisionProcess(studio) if options.demo is None else SimulatedVision(studio, options.demo)
    vision.start()
    Telemetry(studio).start()
    server = start_studio_server(studio, catalog(), auth, vision=vision, categories=CATEGORIES, port=options.port)
    show = Show(studio, gfx, sound)

    clock, pace = pygame.time.Clock(), Pace()
    # The display sets the pace. Waiting here as well would use up the time that a slow frame needs to catch up.
    limit = 60 if options.hidden else 90
    frames, counted_from = 0, time.monotonic()
    since_sample = 0
    shown_at = deque(maxlen=3)  # when the scene copies that are still in flight were on display
    while studio.running:
        dt = pace.step(clock.tick(limit) / 1000)
        now = time.monotonic()
        gfx.pump_events(studio)
        if studio.calib_request:
            studio.calib_request = False
            calibration.run(gfx, studio)
            show.quiet_until = time.monotonic() + SETTLE
            continue
        awake = show.frame(dt, now)
        # Vision compares the camera with what was really shown. Every second
        # frame is enough, if possible one that had no tracking results to digest.
        since_sample += 1
        if awake and since_sample > show.room.news + 1 and studio.view_mode != "mirror":
            since_sample = 0
            shown_at.append(now)
            sample = gfx.ren.sample_scene()
            if sample is not None:
                vision.show_scene(shown_at[0], sample[1])
        gfx.ren.present()
        if not awake:
            time.sleep(0.2)

        frames += 1
        if now - counted_from >= 1.0:
            studio.game_fps = frames / (now - counted_from)
            frames, counted_from = 0, now

    server.shutdown()
    studio.save()
    vision.join(timeout=4.0)
    pygame.quit()


if __name__ == "__main__":
    main()
