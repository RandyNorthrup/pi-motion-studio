"""Asset completeness, scene catalog integrity, and headless gameplay physics tests."""

from pathlib import Path

from motion_studio.app import SCENE_THUMBS
from motion_studio.scenes.base import BaseScene
from motion_studio.scenes.creative import WORLD_DESTINATIONS


def test_all_scene_thumbnail_assets_exist():
    bg_dir = Path(__file__).resolve().parent.parent / "motion_studio" / "assets" / "bg"
    assert bg_dir.exists()
    missing = [
        f"{sid} -> {bg_key}.jpg"
        for sid, bg_key in SCENE_THUMBS.items()
        if not (bg_dir / f"{bg_key}.jpg").exists()
    ]
    assert not missing, f"Missing HD Nano Banana background assets: {missing}"


def test_all_world_destinations_registered_with_assets():
    ids = {w[0] for w in WORLD_DESTINATIONS}
    expected = {
        "world_paris", "world_rome", "world_germany", "world_antarctica",
        "world_japan", "world_mexico", "world_brazil", "world_cartoon",
    }
    assert expected.issubset(ids)
    for wid in expected:
        assert wid in SCENE_THUMBS


def test_base_scene_scoring_combo_and_particle_caps():
    sc = BaseScene(gfx=None, sound=None)
    t = 10.0
    # Rapid hits build combo multiplier cleanly
    for i in range(6):
        sc.add_score(10, t + i * 0.4, (300, 300))
    assert sc.score > 60
    assert sc.combo == 6
    assert sc.best == sc.score

    # Particle burst emitter respects Pi 2 GPU cap (<= 180 active sparks)
    for _ in range(15):
        sc.emit_burst(640, 360, (34, 211, 238), count=25)
    sc.update_fx(0.016, t + 5.0)
    assert len(sc.sparks) <= 180


def test_foosball_and_robot_sprite_assets_present():
    sp_dir = Path(__file__).resolve().parent.parent / "motion_studio" / "assets" / "sprites"
    required = [
        "foosball_blue.png",
        "foosball_red.png",
        "soccer_ball_art.png",
        "foosball_bumper.png",
        "robot_red_torso.png",
        "robot_red_head.png",
        "robot_red_fist.png",
        "robot_blue_torso.png",
        "robot_blue_head.png",
        "robot_blue_fist.png",
        "zoo_giraffe.png",
        "zoo_elephant.png",
        "zoo_zebra.png",
        "zoo_lioness.png",
        "zoo_macaw.png",
        "zoo_toucan.png",
        "zoo_turtle.png",
        "zoo_penguin.png",
    ]
    missing = [f for f in required if not (sp_dir / f).exists()]
    assert not missing, f"Missing Studio RGBA sprites: {missing}"
    assert SCENE_THUMBS["rock_em_sock_em"] == "robot_ring"
    for z_id in ("zoo_savanna", "zoo_jungle", "zoo_arctic", "coral_reef"):
        assert z_id in SCENE_THUMBS


def test_official_10_frame_bowling_scoring():
    from motion_studio.scenes.sports import BowlingScene

    # Perfect 300 game (12 consecutive strikes)
    totals, final = BowlingScene._compute_bowling_frames([10] * 12)
    assert final == 300
    assert totals[9] == 300

    # All spares (5, 5 x 10 + 5 bonus = 150)
    totals2, final2 = BowlingScene._compute_bowling_frames([5] * 21)
    assert final2 == 150
    assert totals2[0] == 15
