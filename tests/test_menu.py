"""Choosing games on the picture itself, and the way out of them."""

import cv2
import numpy as np
import pytest

from motion_studio.app import Show
from motion_studio.engine.field import SHARED, Field
from motion_studio.navigation import Spot, WayOut, stay
from motion_studio.scenes import SCENES
from motion_studio.stage import H, Room, W

STEP = 1 / 30
HAND = 46


class Quiet:
    def __init__(self):
        self.heard = []

    def play(self, name, *_args, **_options):
        self.heard.append(name)

    def __getattr__(self, _name):
        return lambda *_args, **_options: None


def crowd(*people):
    mask = np.zeros((90, 160), np.uint8)
    for x, y, *radius in people:
        cv2.circle(mask, (int(x / 8), int(y / 8)), int((radius or [HAND])[0] / 8), 255, -1)
    return mask


@pytest.fixture()
def menu(gfx):
    """The menu, and a function that lets people stand somewhere for some seconds until something is chosen."""
    scene, room = SCENES["menu"](gfx, Quiet()), Room()

    def wait(seconds, *people):
        for passed in range(round(seconds / STEP)):
            room.field.update(crowd(*people), None, STEP)
            room.advance(STEP)
            scene.advance(STEP, room)
            if scene.chosen:
                return passed * STEP
        return None

    return scene, room, wait


def place(spot):
    return spot.x, spot.y


# -- the menu -------------------------------------------------------------------------------------
def test_staying_on_a_picture_starts_its_game(menu):
    scene, _room, wait = menu
    wait(0.5)
    game = next(cls for cls in scene.listed() if not getattr(cls, "versus", False))
    spot = scene.cards[scene.listed().index(game)]
    assert wait(0.8, place(spot)) is None and spot.fill > 0.4, "a short touch is not enough"
    wait(1)
    assert spot.fill == 0
    assert 1.0 < wait(3, place(spot)) < 2.0
    assert scene.chosen == (game.id, None)


def test_every_game_can_be_reached_and_comes_once(menu):
    scene, room, wait = menu
    wait(0.5)
    seen = []
    for _ in range(scene.pages):
        seen += [cls.id for cls in scene.listed()]
        page = scene.page
        while scene.page == page:
            wait(STEP, place(scene.arrows[1]))
        wait(0.3)
    assert scene.page == 0 and sorted(seen) == sorted(cls.id for cls in SCENES.values() if cls.category != "setup")
    room.view_mode = "floor"
    wait(0.1)
    assert all(cls.camera != "front" for cls in scene.shown) and len(scene.shown) < len(seen)


def test_whoever_already_stands_there_chooses_nothing_at_once(menu):
    scene, _room, wait = menu
    x, y = place(scene.cards[1])
    assert wait(2.5, (x, y)) is None
    wait(2.5, (x, y))
    assert scene.chosen or scene.game, "but staying for long is a choice"


def test_somebody_who_walks_by_chooses_nothing(menu):
    scene, _room, wait = menu
    wait(0.5)
    for x in range(0, W, 18):  # 540 pixels per second
        assert wait(STEP, (x, 330, 70)) is None
    assert scene.game is None and scene.page == 0


def test_with_two_people_on_two_pictures_one_wins(menu):
    scene, _room, wait = menu
    wait(0.5)
    left, right = scene.cards[0], scene.cards[3]
    wait(1.0, (*place(left), 40), (*place(right), 70))
    assert left.fill == 0 and right.fill > 0.5


def test_a_game_for_teams_asks_how_many(menu):
    scene, _room, wait = menu
    wait(0.5)
    scene.game, scene.since = SCENES["soccer"], 0.0
    scene._fresh([*scene.teams, *scene.arrows])
    wait(0.3)
    assert wait(3, place(scene.teams[1])) and scene.chosen == ("soccer", "2p")
    scene.chosen, scene.since = None, 0.0
    assert wait(12) and scene.chosen == ("soccer", None), "nobody answers, so it starts as it was"


def test_pages_turn_by_themselves_only_while_nobody_is_there(menu):
    scene, _room, wait = menu
    wait(6)
    assert scene.page == 0
    wait(3)
    assert scene.page == 1
    wait(10, (640, 650))
    assert scene.page == 1


def test_a_blind_or_switched_off_menu_chooses_nothing(menu):
    scene, room, wait = menu
    wait(0.5)
    for name, value in (("problem", "The camera has moved."), ("touch", False)):
        before = getattr(room, name)
        setattr(room, name, value)
        assert wait(4, place(scene.cards[0])) is None and scene.game is None
        setattr(room, name, before)


# -- the way out ----------------------------------------------------------------------------------------
def leave(way_out, room, seconds, *people, free=False):
    for _ in range(round(seconds / STEP)):
        room.field.update(crowd(*people), None, STEP)
        if way_out.update(STEP, room, free):
            return True
    return False


HOUSE = (62, H - 62)


def test_the_house_asks_during_a_round_and_leaves_at_once_between_rounds(gfx):
    way_out, room = WayOut(gfx), Room(view_mode="floor")
    leave(way_out, room, 0.2)
    assert not leave(way_out, room, 1, HOUSE) and not way_out.asking
    assert leave(way_out, room, 2, HOUSE, free=True)
    leave(way_out, room, 0.5)
    assert not leave(way_out, room, 2.2, HOUSE) and way_out.asking
    leave(way_out, room, 0.3)
    assert leave(way_out, room, 2, place(way_out.leave)) and not way_out.asking


def test_one_player_who_wants_to_go_on_outvotes_everybody(gfx):
    way_out, room = WayOut(gfx), Room(view_mode="floor")
    leave(way_out, room, 0.2)
    leave(way_out, room, 2.2, HOUSE)
    leave(way_out, room, 0.3)
    assert not leave(way_out, room, 3, place(way_out.leave), (*place(way_out.leave), 90), place(way_out.keep))
    assert not way_out.asking
    assert not leave(way_out, room, 5, HOUSE) and not way_out.asking, "and it cannot be asked again right away"


def test_without_an_answer_the_game_goes_on(gfx):
    way_out, room = WayOut(gfx), Room(view_mode="floor")
    leave(way_out, room, 0.2)
    leave(way_out, room, 2.2, HOUSE)
    assert way_out.asking and not leave(way_out, room, 8.5) and not way_out.asking


def test_somebody_who_stands_in_front_of_the_wall_does_not_press_the_house(gfx):
    way_out = WayOut(gfx)
    body = [(62, y, 60) for y in range(H - 300, H, 40)]
    for surface, pressed in (("wall", False), ("floor", True)):
        way_out.reset()
        room = Room(view_mode=surface)
        leave(way_out, room, 0.2)
        leave(way_out, room, 2.5, *body)
        assert way_out.asking is pressed


def test_a_spot_empties_again_and_repeats_only_if_it_should():
    field = Field()
    for again, times in ((False, 1), (True, 4)):
        spot, chosen = Spot(400, 300, 200, 200, 0.5, again=again), 0
        field.update(crowd(), None, 1)
        stay([spot], field, STEP)
        field.update(crowd((400, 300)), None, STEP)
        for _ in range(round(2.3 / STEP)):
            chosen += stay([spot], field, STEP) is spot
        assert chosen == times


# -- in the show -------------------------------------------------------------------------------------------
@pytest.fixture()
def show(gfx, studio):
    """The show with a camera that sees whoever ``run`` puts there."""
    studio.homography = np.eye(3, dtype=np.float32)
    studio.apply({"view_mode": "wall"})
    studio.homography = np.eye(3, dtype=np.float32)
    studio.open_scene("menu")
    show, field = Show(studio, gfx, Quiet()), Field()
    now = show._started

    def run(seconds, *people, until=None, phones=()):
        nonlocal now
        for _ in range(round(seconds / STEP)):
            now += STEP
            field.update(crowd(*people), None, STEP)
            found = np.zeros((), SHARED)
            field.share(found)
            studio.latest_field, studio.tracked_scene, studio.last_tracking_ts, studio.latest_cam_ts = found, studio.scene_id, now, now
            for phone in phones:
                studio.turns.hear(phone, now)
            show.frame(STEP, now)
            gfx.ren.present()
            if until and until():
                return True
        return False

    run.time = lambda: now
    return show, run


def test_a_child_picks_a_game_plays_and_comes_back_without_a_phone(show, studio):
    show, run = show
    run(1.5)
    menu, first = show.scene, show.scene.listed()[0]
    assert first.versus and run(4, place(menu.cards[0]), until=lambda: menu.game is first)
    run(0.5)
    assert run(4, place(menu.teams[0]), until=lambda: studio.scene_id == first.id) and studio.play_mode == "1p"
    assert studio.turns.holder == "picture"
    run(1.5)
    assert run(12, (640, 600), until=lambda: studio.phase == "play"), first.id
    # On the way out the game waits, asks, and leads back to the menu.
    assert run(4, HOUSE, until=lambda: show.way_out.asking)
    clock = show.scene.clock
    run(1)
    assert show.scene.clock == clock, "the game rests while it asks"
    assert run(4, place(show.way_out.leave), until=lambda: studio.scene_id == "menu")
    run(1)
    assert show.scene.id == "menu" and studio.turns.holder is None


def test_an_abandoned_game_leads_back_to_the_menu_and_frees_the_remote(show, studio):
    show, run = show
    studio.turns.take("anna", run.time())
    studio.open_scene("whack_a_mole")
    assert run(12, (640, 600), until=lambda: studio.phase == "play")
    assert not studio.turns.take("ben", run.time())
    assert run(70, until=lambda: studio.scene_id == "menu"), "Anna has left and nobody is there"
    assert studio.turns.take("ben", run.time())


def test_stopping_by_phone_frees_the_remote_although_people_still_stand_there(show, studio):
    show, run = show
    studio.turns.take("anna", run.time())
    studio.open_scene("whack_a_mole")
    run(12, (640, 600), until=lambda: studio.phase == "play")
    studio.open_scene("menu")
    studio.turns.stop()
    run(1.5, (640, 700))
    assert show.scene.id == "menu" and studio.turns.holder is None and studio.turns.take("ben", run.time())


def test_a_scene_of_the_host_stays_without_visitors(show, studio):
    show, run = show
    studio.turns.take("host", run.time(), host=True)
    studio.open_scene("koi_pond")
    run(100)
    assert studio.scene_id == "koi_pond" and studio.turns.holder is None


def test_the_next_phone_gets_its_turn_when_the_round_is_over(show, studio):
    show, run = show
    studio.apply({"turn_minutes": 1})
    studio.turns.take("anna", run.time())
    studio.open_scene("whack_a_mole")
    run(12, (640, 600), until=lambda: studio.phase == "play", phones=("anna", "ben"))
    studio.turns.ask("ben", run.time())
    show.scene.clock = 70.0
    assert run(69, (640, 600), until=lambda: studio.phase != "play", phones=("anna", "ben")) is False, "the round is played to its end"
    assert run(12, (640, 600), until=lambda: studio.scene_id == "menu", phones=("anna", "ben"))
    run(0.5, phones=("ben",))
    assert show.room.invited is not None and studio.turns.holder == "ben"


def test_the_picture_calls_the_next_one_who_answers_there(show, studio):
    show, run = show
    studio.apply({"turn_minutes": 1})
    studio.turns.take("anna", run.time())
    studio.open_scene("koi_pond")
    run(1, (640, 400))
    studio.turns.ask("ben", run.time() - 100)
    studio.turns.ask("cleo", run.time() - 100)
    assert run(5, (640, 400), until=lambda: show.callout.shown is not None)
    first = show.callout.shown[0]
    assert run(35, (640, 400), until=lambda: show.callout.shown[0] != first), "nobody answers, so the next one is called"
    assert studio.scene_id == "koi_pond" and studio.turns.holder == "anna"
    run(0.5, (640, 400))
    assert run(3, (640, 400), place(show.callout.spot), until=lambda: show.callout.shown and show.callout.shown[1])
    assert run(60, (640, 400), until=lambda: studio.scene_id == "menu") and studio.turns.holder == "cleo"
    run(1.5)
    choice = next(i for i, cls in enumerate(show.scene.listed()) if not getattr(cls, "versus", False))
    game = show.scene.listed()[choice].id
    assert run(4, place(show.scene.cards[choice]), until=lambda: studio.scene_id == game) and studio.turns.holder == "cleo"


def test_the_program_waits_for_players_and_goes_on_from_the_menu(show, studio):
    show, run = show
    studio.apply({"autoplay": True, "autoplay_minutes": 1, "playlist": ["koi_pond", "safari"]})
    assert run(33, until=lambda: studio.scene_id == "koi_pond")
    run(1)
    studio.turns.take("anna", run.time())
    studio.open_scene("light_trails")
    run(80, (640, 400), phones=("anna",))
    assert studio.scene_id == "light_trails", "the program does not take away what somebody has chosen"


def test_the_way_out_can_be_switched_off(show, studio):
    show, run = show
    studio.open_scene("koi_pond")
    run(1.5)
    assert show._has_way_out()
    for change in ({"touch_menu": False}, {"minimal_hud": True}, {"paused": True}):
        before = {name: getattr(studio, name) for name in change}
        studio.apply(change)
        assert not show._has_way_out() and not run(3, HOUSE, until=lambda: studio.scene_id == "menu" or show.way_out.asking)
        studio.apply(before)
        run(0.5)
