"""The shared state of the studio, and the table of everything an operator can change."""

from dataclasses import dataclass
import re
import threading
import time

from . import calibration, config
from .engine.field import Field
from .lightshow.download import Download
from .turns import Turns
from .vision import discover_cameras


@dataclass(frozen=True)
class Choice:
    default: str
    options: tuple
    guest: bool = False
    keep: bool = True

    def read(self, value):
        if value not in self.options:
            raise ValueError(f"must be one of {', '.join(self.options)}")
        return value


@dataclass(frozen=True)
class Number:
    default: float
    low: float
    high: float
    guest: bool = False
    keep: bool = True

    def read(self, value):
        value = type(self.default)(value)
        if value != value:
            raise ValueError("is not a number")
        return max(self.low, min(self.high, value))


@dataclass(frozen=True)
class Switch:
    default: bool
    guest: bool = False
    keep: bool = True

    def read(self, value):
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value


@dataclass(frozen=True)
class Clock:
    """A time of day, "09:30"."""

    default: str
    guest: bool = False
    keep: bool = True

    def read(self, value):
        if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("must be a time such as 09:30")
        return value


@dataclass(frozen=True)
class Names:
    default: tuple = ()
    guest: bool = False
    keep: bool = True

    def read(self, value):
        if not isinstance(value, (list, tuple)) or len(value) > 100 or not all(isinstance(v, str) and len(v) < 60 for v in value):
            raise ValueError("must be a list of scenes")
        return tuple(dict.fromkeys(value))


SETTINGS = {
    # Everybody may change these.
    "play_mode": Choice("1p", ("1p", "2p"), guest=True),
    "paused": Switch(False, guest=True, keep=False),
    "game_speed": Number(1.0, 0.5, 1.6, guest=True, keep=False),
    "audio_on": Switch(True, guest=True),
    "music_on": Switch(True, guest=True),
    "volume": Number(80, 0, 100, guest=True),
    # What the studio is: a place to play, or a light show to music.
    "mode": Choice("games", ("games", "lightshow")),
    "show_order": Choice("one", ("one", "loop", "shuffle")),  # one visual stays until somebody chooses another
    "show_pool": Choice("all", ("all", "best", "liked")),
    "show_seconds": Number(30, 5, 600),
    "show_sensitivity": Number(100, 25, 400),
    "show_calm": Switch(True),
    # Picture and camera.
    "view_mode": Choice("wall", ("wall", "floor", "mirror")),
    "floor_rotate_180": Switch(False),
    "flip_h": Switch(True),
    "mirror_alpha": Number(38, 12, 100),
    "track_mode": Choice("motion", ("motion", "bright")),
    "threshold": Number(30, 8, 80),
    "bright_threshold": Number(225, 120, 252),
    "min_area": Number(44, 4, 400),
    "smoothing": Number(30, 0, 80),
    # Display.
    "minimal_hud": Switch(False),
    "show_grid": Switch(False, keep=False),
    "show_qr_overlay": Switch(False, keep=False),
    # Choosing games.
    "touch_menu": Switch(True),
    "menu_code": Switch(True),
    "phones": Choice("turns", ("turns", "everyone", "host")),
    "turn_minutes": Number(5, 1, 30),
    # Program.
    "autoplay": Switch(False),
    "autoplay_minutes": Number(5, 1, 120),
    "playlist": Names(),
    "display": Choice("on", ("on", "hours", "off")),
    "open_from": Clock("09:00"),
    "open_until": Clock("21:00"),
}
TOAST_COLORS = {"info": (120, 200, 255), "good": (92, 214, 124), "bad": (255, 150, 90)}
VIEW_NAMES = {"wall": "Wall", "floor": "Floor", "mirror": "Mirror"}


class Studio:
    """Shared by the display loop, the vision bridge and the web server. Hold ``lock`` for related values."""

    def __init__(self, scenes=("planet_earth",)):
        self.lock = threading.RLock()
        self.running = True
        self.scene_ids = tuple(scenes)
        saved = config.load()
        kept = saved.get("settings", {})
        for name, setting in SETTINGS.items():
            value = kept.get(name, saved.get(name, setting.default)) if setting.keep else setting.default
            try:
                value = setting.read(value)
            except (TypeError, ValueError, OverflowError):
                value = setting.default
            setattr(self, name, value)
        self.playlist = tuple(v for v in self.playlist if v in self.scene_ids)  # an update may have dropped some
        self.scene_id = saved.get("scene_id") if saved.get("scene_id") in self.scene_ids else self.scene_ids[0]
        self.bests = {k: v for k, v in saved.get("bests", {}).items() if isinstance(v, int)}
        self.setup_complete = bool(saved.get("setup_complete", False))
        self._dirty = False

        self.detected_cameras = discover_cameras()
        self._chosen_cameras = saved.get("screen_cam_id") or "", saved.get("player_cam_id") or ""  # they may be unplugged for a while
        self._assign()
        self.active_cam_id = self.screen_cam_id
        self._load_calibration()
        self.calibrating, self.calib_request = False, ""  # asks for "all", or only for the "light"
        self.reset_scene_req = self.clear_canvas_req = False
        self.turns = Turns()

        # Written by the vision process.
        self.latest_cam_bgr = self.latest_mirror_rgb = self.latest_field = None
        self.latest_cam_ts = self.preview_ts = self.last_tracking_ts = self.last_preview_request = 0.0
        self.latest_blobs, self.tracked_scene, self.aligned, self.debug_jpeg = [], None, True, b""
        self.cam_fps = 0.0
        self.field = Field()

        # Written by the display loop.
        self.game_fps, self.score, self.best, self.phase, self.problem = 0.0, 0, 0, "", ""
        self.asleep = False
        # The light show: what is on, what the controls ask for ("next", "back" or the number of a visual), its collection.
        self.show, self.show_wish, self.library = {}, None, None
        self.download = Download()
        self.microphone = str(saved.get("microphone", ""))  # the chosen one, or "" for the best
        self.show_key = str(saved.get("show_key", ""))  # of the visual that was on last, to go on with it after a restart
        self.first_password = ""  # of the admin, on display until somebody has signed in with it
        self.temp_str, self.power_ok = "n/a", True
        self.toast = ("", (255, 255, 255), 0.0)
        # Local time minus time.monotonic(), told by a phone: the Pi has no clock of its own.
        self.clock_shift = None

    # -- changes ------------------------------------------------------------------
    def apply(self, changes, *, guest=False):
        """Check and take over settings. Returns a dictionary of what was refused, and why."""
        refused = {}
        for name, value in changes.items():
            setting = SETTINGS.get(name)
            if setting is None or guest and not setting.guest:
                refused[name] = "cannot be changed here"
                continue
            try:
                value = setting.read(value)
            except (TypeError, ValueError, OverflowError) as error:
                refused[name] = str(error)
                continue
            if name == "playlist":
                value = tuple(v for v in value if v in self.scene_ids)
            with self.lock:
                if getattr(self, name) == value:
                    continue
                setattr(self, name, value)
                self._dirty = self._dirty or setting.keep
            if name == "view_mode":
                self._view_changed()
        return refused

    def _view_changed(self):
        with self.lock:
            self._load_calibration()
        self.set_toast(f"{VIEW_NAMES[self.view_mode]} view")

    def _load_calibration(self):
        if self.view_mode == "mirror":
            self.calibrated(None, None, "The mirror view needs no calibration")
        else:
            plugged_in = [c["id"] for c in self.detected_cameras]
            self.calibrated(*calibration.saved(self.view_mode, self.screen_cam_id, plugged_in))

    def calibrated(self, transform, corners, status, light=None):
        """Use a calibration, or none, from now on."""
        with self.lock:
            self.homography, self.cam_quad, self.calib_status, self.light = transform, corners, status, light
            self.exposure = None if light is None else light.exposure

    def open_scene(self, scene_id):
        if scene_id not in self.scene_ids:
            return False
        with self.lock:
            if self.scene_id != scene_id:
                self.scene_id, self._dirty = scene_id, True
            self.paused = False
        return True

    # -- cameras ------------------------------------------------------------------
    def _assign(self):
        """Give the cameras their jobs: one sees the picture, the other the players. A single one does both."""
        ids = [c["id"] for c in self.detected_cameras]
        screen, player = self._chosen_cameras
        if screen not in ids:
            # Another one takes its place, but not the one that looks at the players: it would see no picture.
            screen = next((i for i in ids if i != player), screen or (ids + [""])[0])
        if player not in ids or player == screen:
            player = next((i for i in ids if i != screen), screen)
        self.screen_cam_id, self.player_cam_id = screen, player

    def assign_cameras(self, screen=None, player=None):
        """Remember which camera sees the picture, and which one the players."""
        known = {c["id"] for c in self.detected_cameras}
        with self.lock:
            before = self.screen_cam_id, self.player_cam_id
            screen, player = (new if new in known else old for new, old in zip((screen, player), before, strict=True))
            if screen == player:
                # Whoever takes over the job of the other camera leaves it the own one.
                screen, player = (screen, before[0]) if screen != before[0] else (before[1], player)
            self._chosen_cameras = screen, player
            self._assign()
            self._load_calibration()
            config.update(screen_cam_id=self.screen_cam_id, player_cam_id=self.player_cam_id)

    def look_for_cameras(self):
        """Notice cameras that come and go."""
        found = discover_cameras()
        with self.lock:
            old = {c["id"] for c in self.detected_cameras}
            if old == {c["id"] for c in found}:
                return
            self.detected_cameras = found
            before = self.screen_cam_id
            self._assign()
            if self.screen_cam_id != before:
                self._load_calibration()
        for camera in found:
            if camera["id"] not in old:
                self.set_toast(f"New camera: {camera['label']}", "good")

    def record_best(self, scene_id, points):
        with self.lock:
            if points > self.bests.get(scene_id, 0):
                self.bests[scene_id], self._dirty = int(points), True

    def remember_visual(self, key):
        with self.lock:
            if key != self.show_key:
                self.show_key, self._dirty = key, True

    def choose_microphone(self, device):
        with self.lock:
            self.microphone = device
        config.update(microphone=device)

    def save(self):
        """Write changed settings. Called every few seconds, to spare the memory card."""
        with self.lock:
            if not self._dirty:
                return
            self._dirty = False
            kept = {name: getattr(self, name) for name, setting in SETTINGS.items() if setting.keep}
            scene_id, bests, show_key = self.scene_id, dict(self.bests), self.show_key
        config.update(settings=kept, scene_id=scene_id, bests=bests, show_key=show_key)

    def set_toast(self, text, kind="info", seconds=2.4):
        with self.lock:
            self.toast = (text, TOAST_COLORS[kind], time.monotonic() + seconds)

    def set_clock(self, local_seconds):
        """Local time in seconds since 1970, from the browser of an operator."""
        with self.lock:
            self.clock_shift = float(local_seconds) - time.monotonic()

    def minute_of_day(self):
        return None if self.clock_shift is None else int((time.monotonic() + self.clock_shift) // 60) % 1440

    # -- reports ------------------------------------------------------------------
    def status(self, admin, phone=""):
        turn = self.turns.report(phone, self.turn_minutes * 60) | {"rule": self.phones}
        with self.lock:
            report = {
                "scene": self.scene_id, "score": self.score, "best": self.best, "phase": self.phase, "asleep": self.asleep,
                "view_mode": self.view_mode, "setup_complete": self.setup_complete, "problem": self.problem, "turn": turn,
                "mode": self.mode, "show": self.show if admin else {},
                **{name: getattr(self, name) for name, setting in SETTINGS.items() if setting.guest or admin},
            }
            if admin:
                minute = self.minute_of_day()
                report |= {
                    "calib_status": self.calib_status, "calibrated": self.homography is not None, "calibrating": self.calibrating,
                    "cam_fps": round(self.cam_fps, 1), "game_fps": round(self.game_fps, 1), "blobs": len(self.latest_blobs),
                    "temp": self.temp_str, "power_ok": self.power_ok, "screen_cam_id": self.screen_cam_id,
                    "player_cam_id": self.player_cam_id, "active_cam_id": self.active_cam_id,
                    "cameras": [{"id": c["id"], "label": c["label"]} for c in self.detected_cameras], "microphone": self.microphone,
                    "download": self.download.report(),
                    "clock": None if minute is None else f"{minute // 60:02d}:{minute % 60:02d}",
                }
        return report
