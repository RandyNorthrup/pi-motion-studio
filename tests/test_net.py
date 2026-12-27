"""A fault in a menu, in a note or in a device must never end a light show in front of people."""

import logging
import time
from types import SimpleNamespace

import numpy as np
import pygame
import pytest

from motion_studio import app
from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W
from motion_studio.lightshow import desk as desks
from motion_studio.net import Net


class Fault(Exception):
    """Something that nobody has thought of."""


def fail(*_given, **_more):
    raise Fault("what nobody has thought of")


@pytest.fixture()
def stage(stage):
    """With the net that all other tests do without."""
    stage.show.net = Net()
    return stage


def told(caplog):
    """What the log has about faults."""
    return [entry for entry in caplog.records if entry.exc_info and entry.exc_info[0] is Fault]


def goes_on(stage, seconds=1.0):
    """Whether the visuals move on."""
    before = stage.show.lights.house.time
    stage.run(seconds)
    return stage.show.lights.house.time > before + seconds / 2


def test_a_fault_is_told_once_and_again_after_a_long_rest(caplog, monkeypatch):
    now, net = [100.0], Net()
    monkeypatch.setattr("motion_studio.net.monotonic", lambda: now[0])
    for _ in range(600):
        now[0] += 1 / 60
        assert net.part("The menu", fail, instead=7) == 7
    assert len(told(caplog)) == 1 and "The menu has failed" in caplog.text
    net.part("The note", fail)
    assert len(told(caplog)) == 2, "that is another one"
    now[0] += 61
    net.part("The menu", fail)
    assert len(told(caplog)) == 3 and net.part("The menu", int, "7") == 7


@pytest.mark.parametrize(("part", "prepare"), [
    ("messages.draw", lambda studio: studio.set_toast("A note", seconds=1e6)),
    ("messages.why", lambda studio: studio.plans.switch(True)),
    ("connect.draw", lambda studio: studio.apply({"show_qr_overlay": True})),
    ("connect.turn", lambda studio: (studio.apply({"show_qr_overlay": True}), setattr(studio, "card_wish", 1))),
    ("studio.finder.screen", lambda studio: None),
    ("desk.update", lambda studio: None), ("desk.draw", lambda studio: None),
    ("desk.inputs.update", lambda studio: None), ("desk.sound.rest", lambda studio: None),
])
def test_the_visuals_go_on_whatever_else_fails(stage, player, monkeypatch, caplog, part, prepare):
    *way, name = part.split(".")
    owner = stage.show
    for each in way:
        owner = getattr(owner, each)
    monkeypatch.setattr(owner, name, fail)
    prepare(stage.studio)
    assert goes_on(stage) and len(told(caplog)) == 1


def test_a_note_about_loading_that_fails_does_not_keep_the_visuals_away(stage, monkeypatch, caplog):
    monkeypatch.setattr(stage.show.messages, "loading", fail)
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None) and len(told(caplog)) == 1


@pytest.mark.parametrize("page", ["bar", "list", "help", "map", "sound", "effects", "ready", "number"])
def test_a_page_that_fails_closes(stage, player, monkeypatch, caplog, page):
    desk, studio = player.desk, stage.studio
    desk.do(page)
    assert desk.open
    stage.run(0.1)
    monkeypatch.setattr(desk, "_draw_bar" if page == "bar" else "_draw_list" if page == "list" else "_draw_help" if page == "help" else "_draw_keys", fail)
    for each in (desk.map, desk.sound, desk.effects, desk.ready):
        monkeypatch.setattr(each, "draw", fail)
    stage.run(1 / 60)
    assert not desk.open and not studio.menu and "The show goes on" in studio.toast[0]
    assert goes_on(stage) and len(told(caplog)) == 1
    player.press("Y")
    assert stage.run(5, until=lambda: desk._liked()), "the buttons without a menu still work"


def test_a_button_that_fails_closes_the_bar(stage, player, monkeypatch, caplog):
    desk = player.desk
    desk.buttons[3] = desk.buttons[3]._replace(press=fail)
    desk.do("bar")
    desk.focus = 3
    player.press("A")
    assert not desk.open and len(told(caplog)) == 1
    player.press("START", "DPAD_RIGHT")
    assert desk.open == "bar" and desk.focus == 4, "it is there again at once"


def test_after_many_faults_the_desk_rests_until_somebody_presses_something(stage, player, monkeypatch, caplog):
    desk, asked = player.desk, []

    def faulty(_dt):
        asked.append(1)
        desk.lights.steer.push_x = 1.0
        fail()
    with monkeypatch.context() as broken:
        broken.setattr(desk, "update", faulty)
        assert goes_on(stage, 2.0) and len(asked) == app.FAULTS and len(told(caplog)) == 1
        assert desk.lights.steer.push_x == 0, "the picture does not drift away for ever"
        player.point(300, 300)
        player.send(pygame.CONTROLLERDEVICEREMOVED, instance_id=7)
        stage.run(0.5)
        assert len(asked) == app.FAULTS, "that is not a press"
        player.type("n")
        stage.run(1.0)
        assert len(asked) == 2 * app.FAULTS and len(told(caplog)) == 1, "it tries again, and rests again"
    stage.run(0.5)
    assert not desk.open
    player.type("TAB")
    assert desk.open == "bar", "the press that wakes it counts"


def test_a_wish_from_a_phone_wakes_the_desk(stage, player, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(player.desk, "update", fail)
        stage.run(0.2)
    stage.studio.desk_wishes.append("bar")
    stage.run(0.1)
    assert player.desk.open == "bar"


def test_faults_now_and_then_do_not_stop_the_desk(stage, player, monkeypatch):
    desk = player.desk
    monkeypatch.setitem(desks.DIRECT, "k", "splash")
    monkeypatch.setattr(desk.lights.steer, "splash", fail)
    for _ in range(5):
        player.type("k")
        stage.run(1.0)
    player.type("TAB")
    assert desk.open == "bar"


def test_nothing_is_left_of_a_menu_that_fails_halfway(gfx):
    ren, center = gfx.ren, (H // 2, W // 2)
    show = SimpleNamespace(gfx=gfx, net=Net())

    def half():
        gfx.rect(0, 0, W, H, (255, 0, 0))
        target = ren.target(32, 32)
        ren.draw_to(target, (0, 0, 0, 255))
        gfx.rect(0, 0, W, H, (255, 255, 0))
        fail()
    ren.clear()
    gfx.rect(0, 0, W / 2, H, (0, 0, 200))
    assert not app.Show._over(show, "The menu", half)
    gfx.rect(W / 2, 0, W / 2, H, (0, 200, 0))
    picture = ren.screenshot()
    ren.present()
    assert np.abs(picture[center[0], center[1] - 40].astype(int) - (0, 0, 200)).max() < 8 and np.abs(picture[center[0], center[1] + 40].astype(int) - (0, 200, 0)).max() < 8


def test_what_is_at_the_graphics_chip_already_is_left_alone(gfx):
    ren = gfx.ren
    ren.clear()
    mark = ren.mark()
    gfx.rect(0, 0, W, H, (200, 0, 0))
    ren.flush()
    gfx.rect(0, 0, W / 2, H, (0, 0, 200))
    ren.undo(mark)
    picture = ren.screenshot()
    ren.present()
    assert picture[H // 2, W - 40, 0] > 190 and picture[H // 2, 40, 2] > 190


def test_settings_that_cannot_be_written_do_not_end_the_thread_that_writes(studio, monkeypatch, caplog):
    calls = []
    monkeypatch.setattr(studio, "save", lambda: calls.append(1) or fail())
    telemetry = app.Telemetry(studio)
    telemetry.start()
    until = time.monotonic() + 5
    while len(calls) < 3 and time.monotonic() < until:
        studio.unsaved.set()
        time.sleep(0.01)
    studio.unsaved.clear()
    studio.running = False
    studio.unsaved.set()
    telemetry.join(5)
    assert len(calls) >= 3 and len(told(caplog)) == 1


def test_the_whole_program_goes_on_when_a_device_or_the_beat_fails(monkeypatch, caplog, gfx):
    """The loop of the display itself, with everything around it taken away."""
    frames, handled = [], []
    studio = SimpleNamespace(running=True, save=lambda: None, first_password="", show_qr_overlay=False)

    def frame(_dt, _now):
        frames.append(1)
        studio.running = len(frames) < 20
    show = SimpleNamespace(net=Net(), desk=SimpleNamespace(inputs=SimpleNamespace(handle=lambda event: handled.append(event) or fail())), frame=frame, close=lambda: None)
    nothing = SimpleNamespace(start=lambda: None, close=lambda: None, shutdown=lambda: None, tick=fail, clock=None, tracker=None, link=None, first_password="", invite=None)
    for name, value in {"Studio": lambda: studio, "AuthManager": lambda: nothing, "GfxEngine": lambda **_: gfx, "Telemetry": lambda _: nothing, "Ears": lambda *_, **__: nothing, "Sync": lambda _: nothing,
                        "start_studio_server": lambda *_, **__: nothing, "Show": lambda *_: show}.items():
        monkeypatch.setattr(app, name, value)
    monkeypatch.setattr(app.media, "tidy", lambda: None)
    monkeypatch.setattr(app.signal, "signal", lambda *_: None)
    monkeypatch.setattr(pygame, "quit", lambda: None)
    monkeypatch.setattr(pygame.event, "get", lambda: [SimpleNamespace(type=pygame.KEYDOWN, key=pygame.K_a, mod=0)])
    monkeypatch.setattr(logging, "basicConfig", lambda **_: None)
    app.main(["--hidden"])
    assert len(frames) == 20 and len(handled) == 20 and len(told(caplog)) == 2
