"""The gallery of ready shows at the projection, by controller, keyboard and mouse."""

import pygame
import pytest

from motion_studio.lightshow import keypad, showdesk
from motion_studio.lightshow.mapping import Mapping
from motion_studio.lightshow.showdesk import PATIENCE, STRIP_Y
from motion_studio.lightshow.shows import CATALOG, GROUPS


def texts(plans):
    return {zone.text for zone in plans.mapping.zones if zone.text}


@pytest.fixture()
def gallery(stage, player):
    """The gallery, opened from the bar as somebody with a controller does."""
    desk = player.desk
    player.press("START")
    desk.focus = [button.caption for button in desk.buttons].index("Shows")
    assert desk.buttons[desk.focus].value() == "Choose"
    player.press("A")
    assert desk.open == "ready" and desk.ready.page == "wall"
    return desk.ready


def test_a_show_is_chosen_with_a_controller(stage, player, gallery):
    desk, plans = player.desk, stage.studio.plans
    plans.change(plans.mapping.with_zone("z1", name="My window"))
    before = plans.mapping
    assert stage.run(10, until=lambda: len(gallery._pictures) == len(CATALOG)), "all pictures have been read"
    player.press("DPAD_RIGHT", "DPAD_DOWN", "DPAD_UP", "DPAD_LEFT", "A")
    assert (gallery.page, gallery.key) == ("card", "birthday") and plans.mapping == before, "looking at it changes nothing"
    assert stage.run(5, until=lambda: gallery._large is not None)
    # A name with an accent, on the keys at the projection
    player.press("DPAD_DOWN", "A")
    assert desk.open == "keys" and desk.keys.rows is keypad.NAMES
    keys = desk.keys

    def tap(letter):
        keys.row, keys.at = next((row, line.index(letter)) for row, line in enumerate(keys.rows) if letter in line)
        player.press("A")
    for letter in "Z", "O", "accents", "\u00cb":
        tap(letter)
    assert keys.text == "Zo\u00eb" and keys.rows is keypad.NAMES, "only the first letter is a large one, and after an accent the usual keys are there again"
    player.press("START")
    assert desk.open == "ready" and gallery.words["name"] == "Zo\u00eb"
    player.press("DPAD_UP", "A")
    assert gallery.page == "strip" and desk.open == "ready" and stage.studio.shows.on() == "birthday" and "Zo\u00eb" in texts(plans)
    # And what comes after it
    player.press("DPAD_RIGHT", "A")
    stage.run(0.2)
    assert plans.on and not stage.studio.show_wish
    player.press("DPAD_LEFT", "DPAD_LEFT")
    assert list(gallery._buttons())[gallery.row][0] == "end" and "My setup 1" in list(gallery._buttons())[gallery.row][2]
    player.press("A")
    assert plans.mapping == before and not desk.open and not plans.saved


def test_make_it_yours_opens_the_editor(stage, player, gallery):
    desk, plans = player.desk, stage.studio.plans
    player.press("RIGHTSHOULDER", "A", "A")
    assert stage.studio.shows.on() == "house"
    while list(gallery._buttons())[gallery.row][0] != "map":
        player.press("DPAD_RIGHT")
    player.press("A")
    assert desk.open == "map" and len(plans.mapping.zones) >= 5
    plans.change(plans.mapping.with_zone(plans.mapping.zones[0].id, name="Mine"))
    assert stage.studio.shows.on() == "house", "it is still known where it came from"
    desk.open = ""
    player.type("F5")
    assert desk.open == "ready" and gallery.group == 1 and gallery._keys()[gallery.spot] == "house", "the wall opens at the show that is on"


def test_what_can_be_chosen_and_the_way_back(stage, player, gallery):
    desk = player.desk
    gallery._open("mitzvah")
    player.press("DPAD_DOWN", "DPAD_RIGHT")
    assert gallery.words["kind"] == "bat"
    player.press("DPAD_LEFT", "DPAD_LEFT")
    assert gallery.words["kind"] == "bnai"
    player.press("RIGHTSHOULDER")
    assert gallery.key == "graduation", "the next show"
    player.press("B")
    assert desk.open == "ready" and gallery.page == "wall"
    player.press("B")
    assert not desk.open and stage.studio.plans.mapping == Mapping()


def test_a_word_that_cannot_be_shown_is_asked_again(stage, player, gallery):
    desk = player.desk
    gallery._open("wedding")
    player.press("DPAD_DOWN", "A")
    player.send(pygame.KEYDOWN, key=pygame.K_a, unicode="\u732b")
    stage.run(0.05)
    player.type("RETURN")
    assert desk.open == "keys" and desk.keys.text == "\u732b" and "leave it out" in stage.studio.toast[0]
    player.type("BACKSPACE", "RETURN")
    assert desk.open == "ready" and gallery.words["names"] == ""


def test_the_gallery_with_a_mouse(stage, player, gallery):
    desk = player.desk
    player.point(300, 96, click=1)
    assert gallery.group == 1
    x, y = gallery._card_at(6)
    player.point(int(x), int(y), click=1)
    assert gallery.page == "card" and gallery.key == [key for key, show in CATALOG.items() if show.group == list(GROUPS)[1]][6]
    player.point(900, 178, click=1)
    assert gallery.page == "strip"
    buttons = [what for what, *_ in gallery._buttons()]
    player.point(int(gallery._button_at(buttons.index("words"), len(buttons))), STRIP_Y, click=1)
    assert gallery.page == "card" and gallery.key == stage.studio.shows.on()
    player.point(900, 178, click=1)
    player.point(640, 200, click=1)
    assert not desk.open, "a click into the show closes the line"


def test_the_line_after_the_start_closes_by_itself(stage, player, gallery):
    player.press("A", "A")
    assert gallery.page == "strip"
    stage.run(PATIENCE + 1)
    assert not player.desk.open and stage.studio.shows.on() == "birthday"


def test_no_menu_and_no_editor_while_the_show_is_live(stage, player, gallery):
    studio = stage.studio
    studio.apply({"live": True})
    player.press("A", "A")
    assert studio.shows.on() == "birthday" and not player.desk.open
    player.type("F5")
    assert not player.desk.open, "a wrong key opens nothing in front of people, but the bar leads here"
    player.desk.do("ready")
    gallery._do("words")
    assert "map" in [what for what, *_ in gallery._rows()]
    gallery._do("map")
    assert player.desk.open == "ready" and "Live" in studio.toast[0]


def test_a_missing_picture_is_no_problem(stage, player, gallery, monkeypatch, tmp_path):
    monkeypatch.setattr(showdesk, "PICTURES", tmp_path)
    assert showdesk._picture("wedding", (224, 126)).shape == (126, 224, 3)
    gallery._open("wedding")
    assert stage.run(5, until=lambda: gallery._large is not None)
