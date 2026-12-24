"""Settings, the settings file, the program that runs unattended, and calibration."""

import json
import math

import cv2
import numpy as np
import pytest

from motion_studio import app, calibration, config
from motion_studio.program import Program, is_open
from motion_studio.scenes import SCENES
from motion_studio.studio import SETTINGS, Studio


# -- settings ----------------------------------------------------------------------------
def test_values_are_checked_and_limited(studio):
    assert studio.apply({"volume": 250, "threshold": "41", "play_mode": "2p", "open_from": "07:45"}) == {}
    assert (studio.volume, studio.threshold, studio.play_mode, studio.open_from) == (100, 41, "2p", "07:45")


@pytest.mark.parametrize(("name", "value"), [
    ("play_mode", "9p"), ("volume", "loud"), ("volume", None), ("volume", math.inf), ("game_speed", math.nan), ("paused", 1),
    ("open_from", "24:00"), ("open_from", "9:30"), ("playlist", "soccer"), ("playlist", [1]), ("no_such_setting", 1), ("lock", 1),
])
def test_nonsense_is_refused_and_changes_nothing(studio, name, value):
    before = getattr(studio, name, None)
    assert set(studio.apply({name: value})) == {name}
    assert getattr(studio, name, None) is before


def test_guests_may_only_change_the_harmless_settings(studio):
    assert studio.apply({"volume": 20, "threshold": 70, "display": "off"}, guest=True).keys() == {"threshold", "display"}
    assert studio.volume == 20 and studio.display == "on" and studio.threshold == SETTINGS["threshold"].default
    assert not {"calib_status", "threshold", "cameras"} & studio.status(admin=False).keys()
    assert {"calib_status", "threshold", "volume"} <= studio.status(admin=True).keys()


def test_settings_scene_and_records_survive_a_restart(studio):
    studio.apply({"volume": 35, "game_speed": 1.4, "playlist": ["pinball", "gone", "pinball", "koi_pond"]})
    assert studio.open_scene("koi_pond") and not studio.open_scene("gone")
    studio.record_best("pinball", 900)
    studio.record_best("pinball", 300)
    studio.save()
    after = Studio(SCENES)
    assert (after.volume, after.scene_id, after.playlist, after.bests) == (35, "koi_pond", ("pinball", "koi_pond"), {"pinball": 900})
    assert after.game_speed == 1.0, "the speed belongs to one session"
    fewer = Studio(["pinball"])
    assert fewer.scene_id == "pinball" and fewer.playlist == ("pinball",)


def test_nothing_is_written_without_a_change(studio):
    studio.save()
    assert not config.CONFIG_FILE.exists()


def test_a_damaged_file_does_not_stop_the_studio():
    config.CONFIG_FILE.write_text('{"settings": {"volume": 1', encoding="utf-8")
    assert Studio(SCENES).volume == SETTINGS["volume"].default
    assert config.update(scene_id="soccer")
    assert json.loads(config.CONFIG_FILE.read_text(encoding="utf-8")) == {"scene_id": "soccer"}


def test_a_failed_write_keeps_the_old_file(monkeypatch):
    config.update(scene_id="soccer")

    def full(*_args, **_options):
        raise OSError("no space left on device")

    monkeypatch.setattr(config.os, "fsync", full)
    assert not config.update(scene_id="pinball")
    assert config.load() == {"scene_id": "soccer"}


# -- program ------------------------------------------------------------------------------
@pytest.mark.parametrize(("opens", "closes", "now", "expected"), [
    ("09:00", "21:00", 8 * 60 + 59, False), ("09:00", "21:00", 9 * 60, True), ("09:00", "21:00", 21 * 60, False),
    ("18:00", "02:00", 23 * 60, True), ("18:00", "02:00", 60, True), ("18:00", "02:00", 12 * 60, False),
    ("09:00", "21:00", None, True),
])
def test_opening_hours(opens, closes, now, expected):
    assert is_open("hours", opens, closes, now) is expected
    assert is_open("on", opens, closes, now) and not is_open("off", opens, closes, now)


def test_program_moves_on_but_never_during_a_round():
    program, playlist = Program(), ("a", "b", "c")

    def after(seconds, scene="a", phase="wait", occupied=False, scenes=playlist):
        return program.next_scene(seconds, scene, scenes, 60, phase=phase, occupied=occupied)

    assert after(30) is None
    assert after(31) == "b"
    assert after(61, "b", "play", True) is None, "a round is running"
    assert after(1, "b", "over", True) == "c"
    assert after(61, "c", "", True) is None, "people enjoy a scene without rounds"
    assert after(36, "c", "", True) == "a", "but not for ever"
    assert after(500, "x") == "a", "a scene outside of the playlist leads to its start"
    assert after(500, "a", scenes=("a",)) is None


def test_the_clock_is_told_by_a_phone(studio):
    assert studio.minute_of_day() is None and studio.status(admin=True)["clock"] is None
    studio.set_clock(1_800_000_000 // 86400 * 86400 + 14 * 3600 + 5 * 60 + 20)
    assert studio.minute_of_day() == 14 * 60 + 5
    assert studio.status(admin=True)["clock"] == "14:05"


# -- calibration ----------------------------------------------------------------------------
CORNERS = np.array([[38, 30], [285, 42], [270, 205], [52, 214]], np.float32)


def camera_view(points):
    """Where a camera sees points of the tracking grid."""
    transform = cv2.getPerspectiveTransform(calibration.GRID_CORNERS, CORNERS)
    return cv2.perspectiveTransform(points.reshape(1, -1, 2), transform)[0]


def test_dots_lead_to_the_corners_even_with_one_wrong_dot():
    seen = camera_view(calibration.GRID_POINTS) + np.random.default_rng(3).normal(0, 0.25, (9, 2)).astype(np.float32)
    seen[4] += 40
    transform, corners, error = calibration.solve(seen, calibration.GRID_POINTS)
    assert np.abs(corners - CORNERS).max() < 3
    assert transform.dtype == np.float32
    assert error < 5


def test_a_bad_view_is_not_accepted():
    seen = camera_view(calibration.GRID_POINTS)
    assert calibration.solve(seen[:6], calibration.GRID_POINTS[:6]) is None, "too few dots"
    assert calibration.solve(np.random.default_rng(1).uniform(0, 240, (9, 2)), calibration.GRID_POINTS) is None, "dots that do not fit"
    assert calibration.solve(seen + 90, calibration.GRID_POINTS) is None, "part of the picture is out of view"


def test_corners_marked_by_hand_are_kept_for_each_surface(studio):
    assert calibration.apply_corners(studio, CORNERS.tolist())
    assert studio.setup_complete and studio.homography.shape == (3, 3)
    studio.apply({"view_mode": "floor"})
    assert studio.homography is None and studio.calib_status == calibration.MISSING
    studio.apply({"view_mode": "wall"})
    assert np.allclose(studio.cam_quad, CORNERS)
    again = Studio(SCENES)
    assert np.allclose(again.homography, studio.homography)
    assert studio.calib_request == "light", "the colors have to be measured as well"
    calibration.clear(studio, "wall")
    assert studio.homography is None and Studio(SCENES).homography is None


@pytest.mark.parametrize("points", [
    None, [], [[0, 0]] * 4, [[0, 0], [10, 0], [10, 10], [0, 10]], [[0, 0], [300, 200], [300, 0], [0, 200]], [[0, 0], [math.nan, 0], [300, 200], [0, 200]],
])
def test_impossible_corners_are_refused(studio, points):
    assert not calibration.apply_corners(studio, points)
    assert studio.homography is None


def test_a_dot_is_located_below_pixel_accuracy():
    dark = np.full((240, 320), 40, np.uint8)
    lit = dark.astype(np.float32)
    yy, xx = np.mgrid[:240, :320]
    lit += 150 * np.exp(-((xx - 120.4) ** 2 + (yy - 80.7) ** 2) / 18)
    x, y = calibration._dot_position(lit.astype(np.uint8), dark)
    assert abs(x - 120.4) < 0.15 and abs(y - 80.7) < 0.15
    assert calibration._dot_position(dark + 9, dark) is None


class Wall:
    """A display with odd colors on an uneven wall, and a camera that sees it at an angle. Stands in for renderer and vision."""

    def __init__(self, studio, adapts=False, person=False):
        self.studio, self.adapts, self.person, self.noise = studio, adapts, person, np.random.default_rng(5)
        self.transform = cv2.getPerspectiveTransform(CORNERS, calibration.GRID_CORNERS)
        self.shown, self.lens = np.zeros((720, 1280, 3), np.float32), 1.0
        studio.latest_cam_ts, studio.active_cam_id = 1e9, studio.screen_cam_id

    def draw_chart(self, colors):
        self.shown = cv2.resize(colors, (1280, 720), interpolation=cv2.INTER_NEAREST).astype(np.float32)

    def draw_calibration_frame(self, dot, _subtitle):
        self.shown[:] = 20
        if dot is not None:
            cv2.circle(self.shown, dot, 52, (255, 255, 255), -1)

    def pump_events(self, _studio):
        pass

    def view(self, _gfx, _studio, _settle, count=3):
        light = (0.2 * self.shown[..., 0] + 0.5 * self.shown[..., 1] + 0.3 * self.shown[..., 2]) ** 2 / 255
        grid_to_camera = np.linalg.inv(self.transform) @ np.diag([240 / 1280, 135 / 720, 1])
        seen = cv2.warpPerspective(cv2.GaussianBlur(light, (9, 9), 0), grid_to_camera, (320, 240), flags=cv2.INTER_AREA)
        seen *= 0.8 - 0.2 * np.sin(np.arange(320, dtype=np.float32) / 40)
        time_, gain = self.studio.exposure
        view = (30 + seen) * time_ / 333 * (1 + gain / 60)
        if self.person:
            view[80:200, 120:180] = 25 + 60 * self.noise.random()
        if self.adapts:
            view *= 110 / view.mean()
        return np.clip(view + self.noise.normal(0, 0.8, view.shape), 0, 255).astype(np.float32)


@pytest.fixture()
def wall(studio, monkeypatch):
    def build(**how):
        made = Wall(studio, **how)
        monkeypatch.setattr(calibration, "_view", made.view)
        monkeypatch.setattr(calibration.time, "sleep", lambda _: None)
        return made

    return build


def test_a_calibration_measures_place_and_colors(studio, wall):
    assert calibration.run(wall(), studio)
    assert np.abs(studio.cam_quad - CORNERS).max() < 2
    assert studio.exposure == studio.light.exposure and studio.exposure in calibration.EXPOSURES
    assert 0.5 * calibration.BRIGHTEST < 255 * studio.light.gain.max() < calibration.BRIGHTEST
    red, gray = studio.light.table[4, 0, 0], studio.light.table[2, 2, 2]
    assert red == pytest.approx(255 * 0.2 ** 2, abs=6) and gray == pytest.approx(255 * 0.25, abs=6), "as this display mixes them"
    assert np.median(studio.light.doubt) < 2
    # It is there again after a restart, and gone in the mirror, where a fixed exposure would only disturb.
    again = Studio(SCENES)
    assert np.allclose(again.light.gain, studio.light.gain, atol=1e-3) and again.exposure == studio.exposure
    studio.apply({"view_mode": "mirror"})
    assert studio.light is None and studio.exposure is None


@pytest.mark.parametrize("trouble", ["adapts", "person"])
def test_charts_that_contradict_each_other_are_not_used(studio, wall, trouble):
    studio.homography, studio.cam_quad = cv2.getPerspectiveTransform(CORNERS, calibration.GRID_CORNERS).astype(np.float32), CORNERS
    assert calibration.run(wall(**{trouble: True}), studio, light_only=True)
    assert studio.homography is not None and studio.light is None and studio.exposure is None and "less exact" in studio.toast[0]


def test_a_damaged_or_old_calibration_counts_as_none(studio):
    calibration.apply_corners(studio, CORNERS.tolist())
    records = config.load()["calibrations"]
    for light in ("nonsense", "AAAA", None):
        config.update(calibrations={"wall": records["wall"] | {"light": light}} if light else {"wall": {k: v for k, v in records["wall"].items() if k != "light"}})
        assert Studio(SCENES).homography is None


def test_time_steps_are_even_and_add_up():
    pace = app.Pace()
    passed = [0.0167, 0.0167, 0.021, 0.0125] * 60
    steps = [pace.step(one) for one in passed]
    assert max(steps) - min(steps) < 0.002
    assert sum(steps) == pytest.approx(sum(passed), abs=0.01)
    assert pace.step(3.0) <= 0.05


# -- several cameras ---------------------------------------------------------------------
def plug(monkeypatch, *names):
    """These cameras are plugged in from now on."""
    from motion_studio import studio as module
    monkeypatch.setattr(module, "discover_cameras", lambda: [{"id": name, "dev": f"/dev/{name}", "port": "", "label": name.title()} for name in names])


def jobs(studio):
    return studio.screen_cam_id, studio.player_cam_id


def test_cameras_get_their_jobs_and_come_and_go(studio, monkeypatch):
    assert jobs(studio) == ("", "")
    plug(monkeypatch, "wide")
    studio.look_for_cameras()
    assert jobs(studio) == ("wide", "wide") and studio.toast[0] == "New camera: Wide"
    plug(monkeypatch, "small", "wide")
    studio.look_for_cameras()
    assert set(jobs(studio)) == {"small", "wide"}
    studio.assign_cameras(screen="wide")
    assert jobs(studio) == ("wide", "small") == jobs(Studio(SCENES))
    studio.assign_cameras(player="wide")
    assert jobs(studio) == ("small", "wide"), "they swap"
    studio.assign_cameras(screen="unknown")
    assert jobs(studio) == ("small", "wide")
    # The one that looks at the players does not see the picture, so it is no substitute.
    plug(monkeypatch, "wide")
    studio.look_for_cameras()
    assert jobs(studio) == ("small", "wide")
    plug(monkeypatch, "small", "wide")
    studio.look_for_cameras()
    assert jobs(studio) == ("small", "wide")


def test_a_calibration_belongs_to_its_camera(studio, monkeypatch):
    plug(monkeypatch, "wide", "small")
    studio.look_for_cameras()
    studio.assign_cameras(screen="wide")
    assert calibration.apply_corners(studio, CORNERS.tolist())
    studio.assign_cameras(screen="small")
    assert studio.homography is None and studio.calib_status == calibration.MISSING
    studio.assign_cameras(screen="wide")
    assert studio.homography is not None
    # The same camera in another socket has a new address, but it still sees the same.
    plug(monkeypatch, "wide-elsewhere")
    studio.look_for_cameras()
    assert studio.screen_cam_id == "wide-elsewhere" and studio.homography is not None


def test_calibration_finds_the_camera_that_sees_the_picture(studio, monkeypatch):
    plug(monkeypatch, "players", "picture", "door")
    studio.look_for_cameras()
    studio.assign_cameras(screen="players")
    asked = []

    def measure(_gfx, state, others):
        asked.append(state.screen_cam_id)
        result = calibration.solve(camera_view(calibration.GRID_POINTS), calibration.GRID_POINTS) if state.screen_cam_id == "picture" else None
        return result, f"{state.screen_cam_id} sees nothing", {"players": 0, "door": 4}.get(state.screen_cam_id, 9)

    monkeypatch.setattr(calibration, "_measure", measure)
    monkeypatch.setattr(calibration, "_measure_light", lambda *_: None)
    monkeypatch.setattr(calibration.time, "sleep", lambda _: None)
    assert calibration.run(None, studio)
    assert asked == ["players", "picture"] and jobs(studio) == ("picture", "players") and studio.homography is not None
    calibration.clear(studio, "wall")
    plug(monkeypatch, "players", "door")
    studio.look_for_cameras()
    studio.assign_cameras(screen="players")
    assert not calibration.run(None, studio) and studio.calib_status == "door sees nothing", "the best view is what helps to aim"
    assert studio.screen_cam_id == "players" and not studio.calibrating
