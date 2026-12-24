"""All art of a scene is seen from the same place. One front view on a floor seen from above breaks the illusion."""

import numpy as np
import pytest

from motion_studio.gfx import ASSETS_DIR
from motion_studio.scenes import SCENES
from motion_studio.simulation import players
from motion_studio.stage import Game, Room, STAR, HEART

STEP = 1 / 30
# Look at the picture before adding it here. "any" is for things that look the same from everywhere, and for flat maps.
SHEETS = {
    "above": {"arctic", "beach", "bugs", "butterflies", "candies", "critters", "farm", "flowers", "koi", "leaves", "picnic", "pinball", "players", "pond", "sport"},
    "front": {"animals", "bowling", "drums", "fruit", "landmarks", "moles", "party", "reef", "robots", "safari", "savanna"},
    "any": {"planets", "ui"},
}
BACKDROPS = {
    "above": {"beach", "candy", "deep", "forest", "ice", "lawn", "livingroom", "pasture", "picnic", "pinball", "pitch", "pond", "rink"},
    "front": {"carnival", "frost", "glade", "lane", "party", "reef", "ring", "savanna", "stage", "village"},
    "any": {"galaxy", "ocean_map"},
}


def test_every_picture_has_a_known_view():
    for known, folder, kind in ((SHEETS, "sheets", "png"), (BACKDROPS, "bg", "jpg")):
        files = {path.stem for path in (ASSETS_DIR / folder).glob(f"*.{kind}") if not path.stem.startswith("card_")}
        listed = [name for names in known.values() for name in names]
        assert len(listed) == len(set(listed)) and set(listed) == files, folder


@pytest.mark.parametrize("name", SCENES)
def test_scene_shares_one_view(gfx, monkeypatch, name):
    cls = SCENES[name]
    assert cls.camera in ("above", "front", "any")
    seen = {"sheet": set(), "backdrop": set()}
    for kind, names in seen.items():
        real = getattr(gfx, kind)
        monkeypatch.setattr(gfx, kind, lambda asset, *args, real=real, names=names: (names.add(asset), real(asset, *args))[1])
    scene, room = cls(gfx, Silence()), Room(view_mode="floor")
    if cls.camera == "any":
        return
    allowed = [known[cls.camera] | known["any"] for known in (SHEETS, BACKDROPS)]
    assert seen["sheet"] <= allowed[0] and seen["backdrop"] <= allowed[1]

    # Hands, feet, cups and crowns are signs. In the world itself they would be a second view.
    signs, draw = set(), scene.fx.ui.draw
    monkeypatch.setattr(scene.fx.ui, "draw", lambda cell, *args, **options: (signs.update(np.atleast_1d(cell).tolist()), draw(cell, *args, **options)))
    if isinstance(scene, Game):
        scene.seconds = 40  # late enough for what comes at the end
    for frame in range(round(26 / STEP)):
        blobs, mask, flow = players(2, scene.age)
        room.field.update(mask, flow, STEP)
        room.blobs = blobs
        room.advance(STEP)
        scene.advance(STEP, room)
        if frame % 15 == 0:
            gfx.ren.clear()
            scene.draw(room)
            gfx.ren.present()
    assert signs <= {STAR, HEART}


def test_nothing_falls_down_the_picture_when_seen_from_above(gfx):
    for name, falls in (("koi_pond", False), ("balloon_party", True)):
        fx = SCENES[name](gfx, Silence()).fx
        fx.confetti(640, 360, 200)
        fx.update(0.5)
        assert (abs(float(fx.paper.gravity.max())) > 0) == falls


def test_a_floor_gets_scenes_that_lie_flat():
    assert SCENES["soccer"].suits("floor") and SCENES["rainbow_piano"].suits("floor")
    assert not SCENES["safari"].suits("floor")
    assert all(cls.suits("wall") and cls.suits("mirror") for cls in SCENES.values())


class Silence:
    def __getattr__(self, _name):
        return lambda *_args, **_options: None
