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
from motion_studio.gfx import GOLD, GfxEngine
from motion_studio.lightshow.desk import Desk
from motion_studio.lightshow.show import LightShow
from motion_studio.navigation import Callout, WayOut
from motion_studio.overlays import ConnectCard, Messages
from motion_studio.program import Program, is_open
from motion_studio.scenes import CATEGORIES, SCENES
from motion_studio.simulation import SimulatedVision
from motion_studio.stage import Room, Scene
from motion_studio.studio import Studio
from motion_studio.turns import NEXT, animal
from motion_studio.vision_worker import VisionProcess
from motion_studio.web.server import start_studio_server

log = logging.getLogger(__name__)

FADE_OUT, FADE_IN = 0.22, 0.45
SETTLE = 0.35           # seconds without contacts after a scene change
STALE = 0.18            # tracking results older than this do not count
CAMERA_LOST = 2.5
MENU = "menu"
MENU_REST = 30          # seconds without anybody until the program goes on from the menu
RESULT = 5              # seconds to look at a result before the next one takes over
# Seconds without a sign of the player until the remote is free: with its page open on a phone, and without.
PATIENCE_MENU, PATIENCE_GAME, PATIENCE_SCENE, PATIENCE_BLIND = (60, 30), (120, 60), (300, 90), (600, 300)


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
            self.studio.look_for_cameras()
            self.studio.save()
            time.sleep(4.0)


class Show:
    """One scene at a time, a curtain between them, and the studio's own messages on top."""

    def __init__(self, studio, gfx, sound, *, demo=False):
        self.studio, self.gfx, self.sound, self.demo = studio, gfx, sound, demo
        self.lights = self.desk = None
        self.room, self.program, self.messages = Room(studio.field), Program(), Messages(gfx)
        self.connect, self.way_out, self.callout = ConnectCard(gfx), WayOut(gfx), Callout(gfx, sound)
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
        self.way_out.reset()

    def _change_mode(self):
        """Put away the games for the light show, or the other way round."""
        studio = self.studio
        self.scene, self.curtain = None, 1.0
        if self.lights is not None:
            self.lights.close()
            self.desk.close()
            self.lights = self.desk = None
            studio.show, studio.library = {}, None
            self._started = time.monotonic()  # the camera begins to work again
            if studio.touch_menu and not studio.autoplay:
                studio.open_scene(MENU)
        else:
            self.sound.music("")
            studio.turns.stop()
            studio.paused = studio.show_grid = False
            studio.score, studio.phase = 0, ""
            self.lights = LightShow(studio, self.gfx.ren, invent=self.demo)
            self.desk = Desk(studio, self.gfx, self.lights)
        gc.unfreeze()
        gc.collect()
        self.gfx.ren.collect()
        gc.freeze()

    def _light_show(self, dt, now):
        studio, lights = self.studio, self.lights
        studio.library, studio.problem = lights.library, lights.problem
        self.gfx.ren.clear()
        self.desk.update(dt)
        if not lights.frame(dt):
            self.messages.curtain("The light show is getting ready", GOLD, 1.0)
        self.desk.draw(dt)
        if studio.show_qr_overlay:
            self.connect.draw(studio.first_password)
        self.messages.draw(now, studio.toast, "" if lights.now else lights.problem)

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
        resting = self.scene is not None and self.scene.id == MENU and room.absent > MENU_REST
        if not studio.autoplay or studio.paused or self.scene is None or studio.turns.holder is not None or self.scene.id == MENU and not resting:
            self.program.stay = 0.0  # nobody interrupts what somebody has chosen
            return
        playlist = studio.playlist or tuple(i for i, cls in SCENES.items() if cls.category != "setup" and cls.suits(studio.view_mode))
        following = self.program.next_scene(dt, studio.scene_id, playlist, 0 if resting else studio.autoplay_minutes * 60,
                                            phase=getattr(self.scene, "phase", ""), occupied=room.present > 0)
        if following:
            studio.open_scene(following)

    # -- choosing games, and whose turn it is ---------------------------------------
    def _choose(self, dt, now):
        """Obey the menu and the way out on the picture."""
        studio, scene, way_out = self.studio, self.scene, self.way_out
        if scene.id != studio.scene_id:
            return
        if scene.id == MENU and scene.chosen is not None:
            (name, mode), scene.chosen = scene.chosen, None
            studio.turns.chosen(now)
            if mode:
                studio.apply({"play_mode": mode})
            studio.open_scene(name)
        elif self._has_way_out():
            if way_out.update(dt, self.room, getattr(scene, "phase", "") in ("wait", "over")):
                self.sound.play("flip")
                studio.turns.left()
                studio.open_scene(MENU)
        else:
            way_out.reset()
        if not way_out.asking and self.callout.update(dt, self.room, studio.turns.called(now), studio.touch_menu and not self.room.problem):
            studio.turns.answer(now)

    def _has_way_out(self):
        studio = self.studio
        return studio.touch_menu and not studio.minimal_hud and not studio.paused and self.scene.category != "setup" and not self.room.problem

    def _turns(self, now):
        studio, scene, room = self.studio, self.scene, self.room
        if scene.id != studio.scene_id:
            return  # it is on its way out and says nothing about the next turn
        if not room.news:
            return
        phase, menu, limit = getattr(scene, "phase", None), scene.id == MENU, studio.turn_minutes * 60
        seen = room.present > 0 and room.absent < 1.5 and not studio.paused and not menu
        if seen and phase == "play":
            studio.turns.playing(now)
        patience = PATIENCE_BLIND if room.problem and not menu else PATIENCE_MENU if menu else PATIENCE_SCENE if phase is None else PATIENCE_GAME
        pause = studio.paused or phase in (None, "wait") or phase == "over" and scene.phase_age > RESULT
        news = studio.turns.update(now, seen=seen, pause=pause, limit=limit, patience=patience)
        if news:
            studio.open_scene(MENU)
        if news == NEXT:
            self.sound.play("chime_4")
        left = None if menu else studio.turns.ending(now, limit)
        if left is not None and left < 15 and phase is None:
            called = studio.turns.called(now)
            if called:
                studio.set_toast(f"{animal(called[0])} plays in {max(1, round(left))}", seconds=0.5)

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
            room.touch, room.code = studio.touch_menu, studio.menu_code and studio.phones != "host"
            room.invited = studio.turns.invited
            if now - studio.latest_cam_ts > CAMERA_LOST:
                problem = "No picture from the camera. Check its cable."
            elif mirror:
                problem = ""
            elif studio.homography is None:
                problem = "The camera is not calibrated yet. Start the calibration in the controls."
            elif not studio.aligned:
                problem = "The camera has moved, or the light has changed a lot. Calibrate again."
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
        show = studio.mode == "lightshow" and not studio.asleep  # with the picture off, nobody listens either
        if show != (self.lights is not None):
            self._change_mode()
        self.sound.enabled, self.sound.music_on, self.sound.volume = studio.audio_on and not studio.asleep, studio.music_on, studio.volume / 100
        self.sound.update()
        if studio.asleep:
            gfx.ren.clear()
            return False
        if show:
            if studio.download.taken():  # begin again with the new visuals
                self._change_mode()
                self._change_mode()
            self._light_show(dt, now)
            return True
        self._autoplay(dt)
        self._change(dt)
        self._look(dt, now)
        scene, room = self.scene, self.room
        if studio.clear_canvas_req:
            studio.clear_canvas_req = False
            scene.clear()
        self._choose(dt, now)
        self._turns(now)
        step = 0.0 if studio.paused or self.way_out.asking else dt * studio.game_speed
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
        elif self._has_way_out():
            self.way_out.draw()
        if not self.way_out.asking:
            self.callout.draw()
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
    if studio.touch_menu and not studio.autoplay:
        studio.open_scene(MENU)
    show = Show(studio, gfx, sound, demo=options.demo is not None)

    clock, pace = pygame.time.Clock(), Pace()
    # The display sets the pace. Waiting here as well would use up the time that a slow frame needs to catch up.
    limit = 60 if options.hidden else 90
    frames, counted_from = 0, time.monotonic()
    since_sample = 0
    shown_at = deque(maxlen=3)  # when the scene copies that are still in flight were on display
    while studio.running:
        dt = pace.step(clock.tick(limit) / 1000)
        now = time.monotonic()
        gfx.pump_events(studio, show.desk.inputs if show.desk else None)
        if studio.calib_request and studio.mode == "games":
            wanted, studio.calib_request = studio.calib_request, ""
            calibration.run(gfx, studio, light_only=wanted == "light")
            show.quiet_until = time.monotonic() + SETTLE
            continue
        awake = show.frame(dt, now)
        # Vision compares the camera with what was really shown. Every second
        # frame is enough, if possible one that had no tracking results to digest.
        since_sample += 1
        if awake and studio.mode == "games" and since_sample > show.room.news + 1 and studio.view_mode != "mirror":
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
    if show.lights is not None:
        show.lights.close()
        show.desk.close()
    vision.join(timeout=4.0)
    pygame.quit()


if __name__ == "__main__":
    main()
