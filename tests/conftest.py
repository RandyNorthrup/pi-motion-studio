"""Shared fixtures. Tests never touch the settings of the person who runs them, and need no sound."""

import os
import time
from types import SimpleNamespace

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from motion_studio import config
from motion_studio.app import Show
from motion_studio.engine.gl import GLError
from motion_studio.gfx import GfxEngine
from motion_studio.lightshow import inputs, library
from motion_studio.lightshow.ears import Ears
from motion_studio.studio import Studio
from stagehand import Pad, Player, begin


@pytest.fixture(autouse=True)
def own_settings_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "studio.json")


@pytest.fixture()
def studio():
    """A studio that plays to made-up music."""
    studio = Studio()
    studio.ears = Ears(studio, invent=True)
    yield studio
    studio.ears.close()


@pytest.fixture(scope="session")
def gfx():
    """The real renderer in a hidden window. CI sets MOTION_STUDIO_NEEDS_GL, so that a lack of OpenGL ES is an error."""
    try:
        engine = GfxEngine(hidden=True, vsync=False)
    except (pygame.error, GLError, OSError) as error:
        if os.environ.get("MOTION_STUDIO_NEEDS_GL"):
            raise
        pytest.skip(f"no OpenGL ES 2: {error}")
    yield engine
    pygame.quit()


@pytest.fixture()
def stage(gfx, studio, tmp_path, monkeypatch):
    """A studio with visuals of its own, and a function that lets time pass."""
    monkeypatch.setattr(library, "PATH", tmp_path / "lightshow.db")
    gfx._kept.clear()       # what a test before this one has painted
    show, now = Show(studio, gfx, studio.ears), time.monotonic()
    show.net = SimpleNamespace(part=lambda _name, act, *given, **_instead: act(*given))        # a test has to see each fault. How the show goes on after one is in test_net.py

    def run(seconds, until=None):
        nonlocal now
        for _ in range(round(seconds * 60)):
            now += 1 / 60
            show.frame(1 / 60, now)
            gfx.ren.present()
            if until and until():
                return True
            if show.lights.picture is None or show.lights._coming is not None or show.desk._jobs or show.desk._coming is not None:
                time.sleep(1 / 60)  # these come from other threads, which do not get faster with the clock of the test
        return False

    yield SimpleNamespace(show=show, studio=studio, run=run, gfx=gfx)
    show.close()


@pytest.fixture()
def player(stage, monkeypatch):
    monkeypatch.setattr(inputs.controller, "Controller", Pad)
    monkeypatch.setattr(inputs, "has_mouse", lambda: True)
    begin(stage)
    found = Player(stage)
    found.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    stage.run(0.05)
    return found
