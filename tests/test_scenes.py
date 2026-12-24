"""Every scene runs, with nobody, with players, and through whole rounds."""

import gc

import numpy as np
import pytest

from motion_studio import letters
from motion_studio.app import Show
from motion_studio.gfx import ASSETS_DIR
from motion_studio.scenes import SCENES
from motion_studio.simulation import players
from motion_studio.stage import Game, Room

STEP = 1 / 30
ROUNDS = [name for name, cls in SCENES.items() if issubclass(cls, Game)]


class Ear:
    """Stands in for the sound engine and remembers what was asked for."""

    enabled = music_on = True
    volume = 1.0

    def __init__(self):
        self.heard, self.loop = set(), ""

    def play(self, name, volume=1.0):
        assert 0 <= volume <= 2
        self.heard.add(name)

    def play_chime(self, index):
        self.heard.add(f"chime_{int(index) % 8}")

    def play_note(self, index):
        self.heard.add(f"note_{int(index) % 10}")

    def music(self, name):
        self.loop = name

    def update(self):
        pass


@pytest.fixture()
def play(gfx, monkeypatch):
    """Runs a scene for some seconds and returns the last picture."""
    unknown = []
    monkeypatch.setattr(letters, "plain", lambda char, known, real=letters.plain: unknown.append(char) or real(char, known))

    def run(scene, room, seconds, count, *, every=6):
        picture = None
        for frame in range(round(seconds / STEP)):
            blobs, mask, flow = players(count, scene.age)
            room.field.update(mask if count else None, flow if count else None, STEP)
            room.blobs = blobs
            room.advance(STEP)
            scene.advance(STEP, room)
            if frame % every == 0:
                gfx.ren.clear()
                scene.render(room)
                picture = gfx.ren.screenshot()
                gfx.ren.present()
        assert gfx.ren.gl.glGetError() == 0
        assert not unknown, f"the font lacks {set(unknown)}"
        return picture

    return run


@pytest.mark.parametrize("name", SCENES)
def test_scene_runs_empty_and_with_players(gfx, play, name):
    held = set(gfx._images)
    ear = Ear()
    scene, room = SCENES[name](gfx, ear), Room(players=2)
    with np.errstate(invalid="raise", divide="raise"):
        assert play(scene, room, 1.5, 0).std() > 4, "an empty picture"
        assert play(scene, room, 9, 2).std() > 4
        play(scene, room, 1.5, 0)
    room.players, room.view_mode, room.mirror = 1, "floor", np.full((135, 240, 3), 90, np.uint8)
    play(scene, room, 1, 1)
    scene.clear()
    play(scene, room, 0.5, 0)
    assert not {sound for sound in ear.heard if not (ASSETS_DIR / "audio" / f"{sound}.ogg").exists()}
    assert scene.score == int(scene.score)

    del scene
    gc.collect()
    gfx.ren.collect()
    assert set(gfx._images) <= held, "images of a closed scene stay in graphics memory"


@pytest.mark.parametrize("name", ROUNDS)
@pytest.mark.parametrize("teams", [1, 2])
def test_rounds_start_end_and_repeat(gfx, play, name, teams):
    ear = Ear()
    scene, room = SCENES[name](gfx, ear), Room(players=teams)
    assert scene.phase == "wait"
    play(scene, room, 5, 0, every=30)
    assert scene.phase == "wait", "a round needs a player"
    play(scene, room, 4.5, 2, every=30)
    assert scene.phase in ("play", "over") and "go" in ear.heard
    assert scene.teams == (scene.computer or teams == 2 and scene.versus)
    if scene.phase == "play":
        scene.clock = min(scene.clock, 0.3)
        play(scene, room, 0.6, 2, every=5)
    assert scene.phase == "over" and scene.best >= max(scene.points) and 0 <= scene.stars() <= 3
    play(scene, room, 9.5, 2, every=30)
    assert scene.phase in ("wait", "count")


def test_the_show_changes_scenes_and_tells_the_controls(gfx, studio):
    ear = Ear()
    show = Show(studio, gfx, ear)
    now = show._started
    studio.open_scene("koi_pond")

    def run(seconds):
        nonlocal now
        for _ in range(round(seconds / STEP)):
            now += STEP
            awake = show.frame(STEP, now)
            gfx.ren.present()
        return awake

    assert run(1) and show.scene.id == "koi_pond" and ear.loop == SCENES["koi_pond"].music
    studio.open_scene("soccer")
    assert run(1.5) and show.scene.id == "soccer" and studio.phase == "wait"
    studio.apply({"paused": True})
    age = show.scene.age
    run(0.5)
    assert show.scene.age == age
    studio.apply({"paused": False, "show_grid": True, "show_qr_overlay": True})
    run(0.3)
    run(9)
    assert "camera" in studio.problem, "there is no camera in this test"
    studio.apply({"display": "off"})
    assert not run(0.2) and studio.asleep and not ear.enabled
    studio.apply({"display": "on", "autoplay": True, "autoplay_minutes": 1, "playlist": ["pinball", "camera_check"]})
    show.program.scene, show.program.stay = "soccer", 100.0
    run(1.5)
    assert studio.scene_id == "pinball" == show.scene.id
    # Without a playlist, a floor gets no scenes that stand upright.
    ids = list(SCENES)
    before = next(i for i, name in enumerate(ids) if SCENES[name].camera != "front" and SCENES[ids[i + 1]].camera == "front")
    studio.apply({"playlist": [], "view_mode": "floor"})
    studio.open_scene(ids[before])
    run(1.5)
    show.program.scene, show.program.stay = ids[before], 100.0
    run(1.5)
    assert studio.scene_id not in ids[before:before + 2] and SCENES[studio.scene_id].camera != "front"
