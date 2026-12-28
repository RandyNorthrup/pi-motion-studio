"""Up and down in the bar: somebody who does this for the first time has to see at once that something has happened, in a quiet room and in front of people as well."""

import time

import pytest

from motion_studio.lightshow import ears as hearing, inputs
from motion_studio.lightshow.mapping import Content, Layer, Mapping, Zone
from motion_studio.lightshow.sync.hub import Sync
from band import LAPTOP, LINE, PHONE, WEBCAM, Band
from stagehand import Pad, begin

CHANGES = "Visual", "Sequence", "Stays for", "Play from", "Sensitivity", "Sound", "Tempo"       # what goes up and down
REASONS = "This is the most.", "This is the least.", "It is the only one.", "There was none before", "does nothing now", "Nothing that gives sound is connected."


def _of_its_own(studio):
    layer = Layer("l1", "A", Content("picture", "gone.png", "Gone"))
    studio.plans.change(Mapping((layer,), (Zone("z1", "One", layers=("l1",)),)))
    studio.plans.switch(True)


WHERE = {       # what can be heard there, and what somebody has done before
    "a quiet room": ((LINE, WEBCAM, PHONE), lambda studio: None),
    "one input": ((WEBCAM,), lambda studio: None),
    "nothing is connected": ((), lambda studio: None),
    "what was chosen is gone": ((LINE, WEBCAM), lambda studio: studio.choose_input("line:gone")),
    "what was chosen is gone, and the name of another one has no room": ((LAPTOP, LINE), lambda studio: studio.choose_input("line:gone")),
    "only one of two chosen inputs": ((LINE, WEBCAM, PHONE), lambda studio: studio.sounds.listen(WEBCAM.id, PHONE.id)),
    "a solo elsewhere": ((LINE, WEBCAM, PHONE), lambda studio: [studio.sounds.set(LINE.id, speaker=True), studio.sounds.set(PHONE.id, solo=True)]),
    "all outputs are off": ((LINE, PHONE), lambda studio: studio.sounds.play_to()),
    "everything in the mix": ((LINE, WEBCAM, PHONE), lambda studio: [studio.sounds.set(LINE.id, speaker=True), studio.sounds.listen("mix")]),
    "the only microphone is off": ((WEBCAM,), lambda studio: studio.sounds.set(WEBCAM.id, mute=True)),
    "the beat of a program that has ended": ((LINE, WEBCAM), lambda studio: studio.apply({"sync_source": "link"})),
    "the beat of taps from last time": ((LINE, WEBCAM), lambda studio: studio.apply({"sync_source": "tap"})),
    "the mapping has visuals of its own": ((LINE, WEBCAM), _of_its_own),
}


@pytest.fixture()
def studio(studio, monkeypatch):
    for name in ("record", "player"):
        monkeypatch.setattr(hearing, name, getattr(hearing, name))      # the band exchanges them
    studio.sync = Sync(studio, network=False)
    studio.clock = studio.sync.clock
    yield studio
    studio.sync.close()


@pytest.fixture()
def room(stage, monkeypatch):
    """The bar somewhere: ``room(where, live)`` returns what stands on it after each picture."""
    studio, desk = stage.studio, stage.show.desk
    monkeypatch.setattr(inputs.controller, "Controller", Pad)
    monkeypatch.setattr(inputs, "has_mouse", lambda: True)
    begin(stage)

    def enter(where, live):
        there, before = WHERE[where]
        monkeypatch.setattr(hearing, "WORRY", -1.0)       # what is quiet has been so for long
        monkeypatch.setattr(hearing.Loudness, "level", 0.0, raising=False)
        monkeypatch.setattr(hearing.Loudness, "gain", lambda *_: 1.0)
        Band(studio.ears, there)
        before(studio)
        studio.apply({"live": live})
        return look

    def look(caption=""):
        """What stands on the projection: the line above the buttons, and the chosen button."""
        if desk.open != "bar":
            desk._show("bar")
        if caption:
            desk.focus = [button.caption for button in desk.buttons].index(caption)
        studio.ears.tend(time.monotonic())      # its own thread does that
        studio.sync.tick(0.0)
        stage.run(1 / 60)
        (_, name, about, *_, buttons), room = desk.gfx._kept["bar"][0], desk._bar_places()[desk.focus][1] - 12
        value = buttons[desk.focus][1]
        return name, desk.gfx.told(about, value, 25, room), desk.gfx.fitted(value, 25, room)[0]
    yield enter
    studio.sounds.reset()


def test_these_buttons_go_up_and_down(stage, room):
    room("a quiet room", False)
    assert tuple(button.caption for button in stage.show.desk.buttons if button.change) == tuple(sorted(CHANGES, key=[button.caption for button in stage.show.desk.buttons].index))


@pytest.mark.parametrize("live", [False, True], ids=["", "in front of people"])
@pytest.mark.parametrize("where", WHERE)
def test_up_and_down_always_show_what_they_have_done(stage, room, where, live):
    """Or they say why nothing can happen. A note is not enough: there are none in front of people."""
    look, desk, stuck = room(where, live), stage.show.desk, []
    for caption in CHANGES:
        if caption == "Visual" and desk.away() and desk._goes_on():
            continue        # the projection itself shows another one
        for way in "up", "up", "up", "up", "up", "down", "down", "down", "down", "down", "down", "down":
            before = look(caption)
            desk._in_bar(way)
            for _ in range(120 if caption == "Visual" else 1):          # a visual is read from the memory card first
                after = look()
                if after != before:
                    break
            if after == before and not any(reason in after[1] for reason in REASONS):
                stuck.append(f"{way} at {caption}: {before[1]}")
    assert not stuck
