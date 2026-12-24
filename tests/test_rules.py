"""The rules of single games and scenes, played by scripted people."""

import math

import numpy as np
import pytest

from motion_studio.scenes import SCENES
from motion_studio.scenes.sports import score_card
from motion_studio.simulation import MASK_H, MASK_W
from motion_studio.stage import H, Room, W
from motion_studio.vision import FLOW_H, FLOW_W, MotionBlob

STEP = 1 / 30


class Quiet:
    def __getattr__(self, _name):
        return lambda *_args, **_options: None


@pytest.fixture()
def opened(gfx, monkeypatch):
    """Opens a scene that makes the same choices every time."""
    dice = np.random.default_rng
    monkeypatch.setattr(np.random, "default_rng", lambda *_seed: dice(7))

    def go(name, players=1):
        scene, room = SCENES[name](gfx, Quiet()), Room(players=players)
        if hasattr(scene, "phase"):
            step(scene, room, (W / 2, H - 60))
            room.present = 1.0
            for _ in range(200):
                if scene.playing:
                    break
                step(scene, room, (W / 2, H - 60))
            assert scene.playing
        return scene, room

    return go


def step(scene, room, *people):
    """One step with people at (x, y) or (x, y, vx, vy)."""
    mask, flow, room.blobs = np.zeros((MASK_H, MASK_W), np.uint8), np.zeros((FLOW_H, FLOW_W, 2), np.float32), []
    for x, y, *speed in people:
        vx, vy = speed or (0, 0)
        room.blobs.append(MotionBlob(x, y, 58, 240, vx, vy, math.hypot(vx, vy)))
        column, row = int(x * MASK_W / W), int(y * MASK_H / H)
        mask[max(0, row - 8):row + 9, max(0, column - 6):column + 7] = 255
        column, row = int(x * FLOW_W / W), int(y * FLOW_H / H)
        flow[max(0, row - 4):row + 5, max(0, column - 4):column + 5] = vx, vy
    room.field.update(mask, flow, STEP)
    room.advance(STEP)
    scene.advance(STEP, room)


@pytest.mark.parametrize(("rolls", "marks", "totals"), [
    ([10] * 12, ["X"] * 9 + ["XXX"], [30 * n for n in range(1, 11)]),
    ([5] * 21, ["5/"] * 9 + ["5/5"], [15 * n for n in range(1, 11)]),
    ([9, 0] * 10, ["9-"] * 10, [9 * n for n in range(1, 11)]),
    ([10, 7, 3, 9, 0, 10, 0, 8], ["X", "7/", "9-", "X", "-8"], [20, 39, 48, 66, 74]),
    ([0, 10, 3], ["-/", "3"], [13, None]),
    ([10, 10, 4], ["X", "X", "4"], [24, None, None]),
    ([0] * 18 + [10, 3, 7], ["--"] * 9 + ["X3/"], [0] * 9 + [20]),
])
def test_bowling_counts_like_the_real_game(rolls, marks, totals):
    card, score = score_card(rolls)
    assert [frame[0] for frame in card] == marks and [frame[1] for frame in card] == totals
    assert score >= max(total or 0 for total in totals)


def bowl(scene, room):
    """Throw until the round ends. Returns the teams in the order of their throws."""
    order, waited = [], 0
    for _ in range(12000):
        if not scene.playing:
            return order
        ready = scene.ball is None and scene.rest <= 0 and scene.drop <= 0
        waited = waited + 1 if ready else 0
        if waited > 8:
            order.append(scene.turn)
            step(scene, room, (W / 2 + 40 * (len(order) % 5 - 2), 420, 0, -1100))
        else:
            step(scene, room, (W / 2 + 40 * ((len(order) + 1) % 5 - 2), 560))
    raise AssertionError("the round never ends")


@pytest.mark.parametrize("players", [1, 2])
def test_bowling_ends_after_ten_frames(opened, players):
    scene, room = opened("bowling", players)
    order = bowl(scene, room)
    assert scene.clock > 0, "there was no time for ten frames"
    for team in range(players):
        card, score = score_card(scene.rolls[team])
        assert len(card) == 10 and card[-1][2] and scene.points[team] == score
    if players == 2:
        assert order[0] == 0 and 1 in order[:3], "the teams take turns"
    else:
        assert not scene.rolls[1]


def test_pins_fall_alike_at_every_frame_rate(opened):
    scene, room = opened("bowling")
    room.blobs = []

    def mean(dt):
        fallen = []
        for aim in np.linspace(-0.25, 0.25, 21):
            scene.start(room)
            scene.ball = [aim, 1.12, 0.0, 4.8, 0.0]
            while scene.ball:
                scene.play(dt, room)
            fallen.append(scene.rolls[0][0])
        return np.mean(fallen)

    fast, slow = mean(1 / 60), mean(1 / 25)
    assert fast > 6 and abs(fast - slow) < 0.8


def test_the_soccer_robot_only_plays_against_a_single_team(opened):
    scene, room = opened("soccer")
    for _ in range(round(100 / STEP)):
        step(scene, room, (640, 690))
    assert scene.points[1] > 0, "the robot has to be able to score"
    scene, room = opened("soccer", 2)
    before = scene.robot.copy()
    for _ in range(90):
        step(scene, room, (300, 690), (900, 690))
    assert (scene.robot == before).all()


def test_raised_hands_block_and_three_hits_make_a_mega_punch(opened):
    scene, room = opened("robot_boxing", 2)
    step(scene, room, (300, 150), (900, 150))
    assert min(scene.guard) > 0
    scene._land(1, 0, True)
    assert scene.health[0] == 100
    scene.guard[:] = [0, 0]
    losses = []
    for _ in range(3):
        before = scene.health[0]
        scene._land(1, 0, True)
        losses.append(before - scene.health[0])
    assert losses[2] > 1.4 * max(losses[:2])
    scene._land(0, 1, True)
    assert scene.combo == [1, 0], "a hit ends the streak of the other side"


def test_the_computer_shows_its_punch_beforehand(opened):
    scene, room = opened("robot_boxing")
    warned = 0.0
    for _ in range(300):
        before = scene.punch[1][scene.hand[1]]
        planned = scene.plan > 0
        step(scene, room, (640, 690))
        warned = warned + STEP if planned else warned
        if scene.punch[1][scene.hand[1]] < before:
            assert warned > 0.3
            return
    raise AssertionError("the computer never punches")


@pytest.mark.parametrize("fight", [True, False])
def test_the_beetle_queen_visits_every_picnic(opened, fight):
    scene, room = opened("picnic_patrol")
    scene.clock = scene.FINALE + 0.1
    scene.points[0] = 50
    for k in range(round(24 / STEP)):
        there = scene.queen and not scene.queen["gone"]
        step(scene, room, *([(scene.queen["x"], scene.queen["y"], 300, 0)] if fight and there and k // 5 % 2 else [(60, 60)]))
        scene.away[scene.x > -500] = np.maximum(scene.away[scene.x > -500], 0)  # nobody else gets to the cake
    assert scene.queen["gone"] and (scene.queen["left"] <= 0) == fight
    assert (scene.points[0] > 70) == fight


def test_moles_turn_golden_at_the_end(opened):
    scene, _ = opened("whack_a_mole")

    def golden():
        found = []
        for _ in range(400):
            scene.stay[:], scene.up[:] = 0, 0
            scene._pop()
            found.append((scene.kind[scene.stay > 0] == 3).any())
        return np.mean(found)

    scene.clock = 40.0
    assert golden() < 0.2
    scene.clock = 8.0
    assert golden() > 0.45


def test_safari_animals_come_for_treats_and_run_from_waves(opened):
    scene, room = opened("safari")
    for _ in range(round(25 / STEP)):
        step(scene, room, (640, 420))
    assert scene.score >= 1, "somebody ate"
    assert not (scene.fear > 0).any()
    i = int(np.argmin(np.abs(scene.x - W / 2)))
    size = scene.wide[i] * scene._size(scene.y[i])
    for _ in range(3):
        step(scene, room, (scene.x[i] - 30, scene.y[i] - size * scene.feet[i], 900, 0))
    kin = [k for k, kind in enumerate(scene.HERD) if kind == scene.HERD[i]]
    assert scene.fear[i] > 0 and scene.goal[i, 0] != scene.x[i] and len(kin) >= 1
    for _ in range(300):
        step(scene, room)
        assert ((scene.x >= 0) & (scene.x <= W) & (scene.y >= 280) & (scene.y <= 660)).all()


def test_safari_animals_walk_on_when_their_meal_is_cleared(opened):
    scene, room = opened("safari")
    for _ in range(round(40 / STEP)):
        step(scene, room, (640, 420))
        if (scene.meal > 0).any():
            break
    assert (scene.meal > 0).any(), "nobody is eating"
    scene.clear()
    assert not scene.treats and not (scene.meal > 0).any()


def test_the_soccer_robot_gets_the_ball_out_of_every_corner(opened):
    scene, room = opened("soccer")
    for x, y in ((99, 92), (99, 625), (125, 540), (640, 625), (1180, 92), (1180, 625)):
        ball = scene.balls[0]
        ball.update(x=float(x), y=float(y), vx=0.0, vy=0.0, wait=0.0)
        for _ in range(round(8 / STEP)):
            step(scene, room)
            if math.hypot(ball["vx"], ball["vy"]) > 300:
                break
        else:
            raise AssertionError(f"the ball rests at {x}, {y}")


def test_the_star_leads_through_a_drum_beat(opened):
    scene, room = opened("drum_stage")
    first = scene.BEATS[0]
    for k in range(400):
        if scene.beat:
            break
        _, _, x, y, _, _ = scene.KIT[scene.BEATS[scene.beat][scene.step]]
        step(scene, room, *([(x, y)] if k % 12 < 3 else []))
    assert scene.beat == 1 and scene.score == 1 and len(first) == 8
