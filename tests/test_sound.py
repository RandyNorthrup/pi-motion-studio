"""What the show listens to: inputs with a cable, phones, and computers in the network."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from motion_studio.lightshow import bluetooth, bus as system_bus, ears, link, sources
from motion_studio.lightshow.native import engine
from motion_studio.lightshow.soundmix import PIECE as MIXED, RATE, Mixer
from motion_studio.lightshow.sounds import PLACES, Sounds
from motion_studio.lightshow.sources import Input, Speaker


@pytest.fixture(scope="module")
def eng():
    eng = engine()
    eng.start(1)
    return eng


# -- choosing ----------------------------------------------------------------------------------------
class Fake:
    """Takes the place of every program."""

    file = -1

    def __init__(self, what):
        self.what, self.closed, self.looks = what, False, 0

    def look(self, _now):
        self.looks += 1

    def close(self):
        self.closed = True


def ends(monkeypatch, mixer, place, *, output=False):
    """The program at a place of the mixer ends by itself. That is told until somebody closes the place."""
    real, closing = mixer.meters, "leave" if output else "close_input"
    close = getattr(mixer, closing)

    def meters():
        heard, played, total = real()
        (played if output else heard)[place].over = 1
        return heard, played, total

    def closed(number):
        monkeypatch.setattr(mixer, "meters", real)
        close(number)
    monkeypatch.setattr(mixer, "meters", meters)
    monkeypatch.setattr(mixer, closing, closed)


WEBCAM, STEREO = Input("webcam", "Webcam", "camera"), Input("stereo", "Stereo", "line")
PHONE, LAPTOP, INSIDE = Input("phone:1", "Phone", "phone"), Input("computer:1", "Laptop", "computer"), Input("inside", "Other apps", "inside")
JACK, HDMI = Speaker("jack", "Audio jack"), Speaker("hdmi", "HDMI")
NOTE = (np.sin(np.arange(RATE) * 2 * np.pi * 441 / RATE) * 9000).astype("<i2").repeat(2).tobytes()


@pytest.fixture()
def listening(studio, eng, monkeypatch):
    """The ears of a studio with everything made up: what is plugged in, whether it plays, and a clock that only moves when told to."""
    clock, hearing, opened = [100.0], studio.ears, []
    monkeypatch.setattr(ears, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    for name in "record", "player":
        monkeypatch.setattr(ears, name, lambda what: opened.append(Fake(what)) or opened[-1])
    hearing.mixer.close()
    hearing.invent, hearing.mixer, hearing.link = False, Mixer(alone=True), SimpleNamespace(chosen="", close=lambda: None)
    playing = {WEBCAM.id, STEREO.id, PHONE.id, LAPTOP.id, INSIDE.id}

    def later(*there, seconds=0.3):
        """What moves the picture a moment later."""
        if there:
            hearing.found = list(there)
            hearing.tend(clock[0])
        for _ in range(round(seconds * RATE / MIXED)):
            clock[0] += MIXED / RATE
            for line in list(hearing._lines.values()):
                if line.id in playing:
                    hearing.mixer.feed(line.place, NOTE[:MIXED * 4])
                elif not line.id.startswith(("phone", "computer", "silent")):
                    hearing.mixer.feed(line.place, bytes(MIXED * 4))
            hearing.mixer.step(now=clock[0])
            if round(clock[0] * RATE / MIXED) % 40 == 0:
                hearing.tend(clock[0])
        hearing.tend(clock[0])
        hearing.listen(eng, 1 / 60, 60)
        return hearing.source.input.name if hearing.source else ""

    return SimpleNamespace(ears=hearing, later=later, studio=studio, playing=playing, opened=opened, now=lambda: clock[0])


def test_the_best_input_is_used_as_soon_as_it_is_there(listening):
    later, hearing = listening.later, listening.ears
    assert later() == "" and "No audio input" in hearing.problem
    assert later(WEBCAM) == "Webcam" and not hearing.problem
    assert later(WEBCAM, STEREO, seconds=2) == "Stereo" and later(WEBCAM, STEREO, PHONE, seconds=2) == "Phone"
    assert later(WEBCAM) == "Webcam"
    assert [program.closed for program in listening.opened if program.what in (WEBCAM, STEREO, PHONE)] == [True, True, True, False], "the webcam has rested while there was something better"


def awake(hearing):
    """What is open of what has a cable."""
    return {number for number in hearing._lines if number in (WEBCAM.id, STEREO.id)}


def test_a_microphone_that_nobody_needs_rests(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    sounds.listen(STEREO.id)
    assert later(WEBCAM, STEREO, seconds=1) == "Stereo" and awake(hearing) == {STEREO.id}
    assert all(program.what is not WEBCAM for program in listening.opened), "it was not even switched on for a moment"
    webcam = next(one for one in hearing.channels() if one["id"] == WEBCAM.id)
    assert webcam["rests"] and not webcam["failed"], "people see it at the mixer all the same"
    listening.playing.clear()
    assert later(seconds=20) == "Stereo" and awake(hearing) == {STEREO.id}, "also when the music pauses"
    for on in True, False:
        sounds.set(WEBCAM.id, speaker=on)
        later()
        assert awake(hearing) == {STEREO.id, *[WEBCAM.id] * on}
    sounds.set(WEBCAM.id, solo=True)
    later()
    assert awake(hearing) == {STEREO.id}, "nobody hears it, so there is nothing to play alone"
    hearing.show(WEBCAM.id, True)
    assert later() == "Webcam + Stereo"
    hearing.show(WEBCAM.id, False)
    hearing.show(STEREO.id, False)
    assert later() == "" and not awake(hearing), "nothing moves the picture, so nobody has to listen"


def test_whoever_looks_at_the_meters_wakes_everything(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    sounds.listen(STEREO.id)
    later(WEBCAM, STEREO)
    assert awake(hearing) == {STEREO.id}
    hearing.loud()
    later()
    assert hearing.loud()[WEBCAM.id][0] > 0.2, "the menu at the projection asks for them in each frame"
    later(seconds=ears.LOOKED + 1)
    assert awake(hearing) == {STEREO.id}, "nobody has looked for a while"
    hearing.looked()
    later()
    assert awake(hearing) == {WEBCAM.id, STEREO.id}, "the page of a phone says so as well"


def test_what_was_chosen_and_is_gone_wakes_the_next_best(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    sounds.listen(STEREO.id)
    later(WEBCAM, STEREO)
    assert later(WEBCAM) == "Webcam" and later(WEBCAM, STEREO) == "Stereo"
    later()
    assert awake(hearing) == {STEREO.id}


def test_while_the_best_one_plays_those_after_it_rest(listening):
    later, hearing = listening.later, listening.ears
    assert later(WEBCAM, STEREO, seconds=1) == "Stereo" and awake(hearing) == {STEREO.id}
    listening.playing.discard(STEREO.id)
    assert later(seconds=ears.QUIET + 3) == "Webcam" and awake(hearing) == {WEBCAM.id, STEREO.id}, "the better one may come back"
    listening.playing.add(STEREO.id)
    assert later(seconds=2) == "Stereo" and awake(hearing) == {STEREO.id}


def test_one_that_is_silent_makes_room_for_the_next_best(listening):
    later, playing = listening.later, listening.playing
    playing.discard(STEREO.id)
    assert later(WEBCAM, STEREO) == "Stereo", "it gets a chance first"
    assert later(seconds=6) == "Stereo" and later(seconds=3) == "Webcam", "nobody has switched the recorder on"
    playing.add(STEREO.id)
    assert later(seconds=0.2) == "Webcam" and later(seconds=2) == "Stereo", "there it is, and it is better"
    playing.clear()
    assert later(seconds=20) == "Stereo", "with silence everywhere nothing changes"


def test_what_somebody_has_chosen_comes_first(listening):
    later, studio = listening.later, listening.studio
    assert later(WEBCAM, STEREO) == "Stereo"
    studio.choose_input("webcam")
    assert later() == "Webcam" and studio.input == "webcam" and later(STEREO) == "Stereo" and later(WEBCAM, STEREO) == "Webcam"
    listening.playing.clear()
    assert later(seconds=20) == "Webcam", "also when it is silent"
    studio.choose_input("")
    listening.playing.update((WEBCAM.id, STEREO.id))
    assert later(seconds=2) == "Stereo" and studio.input == ""


def test_several_can_move_the_picture_together(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    assert later(WEBCAM, STEREO) == "Stereo"
    hearing.show("webcam", True)
    assert later() == "Webcam + Stereo" and not sounds.auto, "the one that was on by itself stays"
    hearing.show("stereo", False)
    assert later() == "Webcam"
    hearing.show("webcam", False)
    assert later() == "" and not hearing.problem and not any(hearing.mixer.picture(1000, listening.now())), "somebody wants it calm, so there is no music of its own"
    sounds.listen()
    assert later(seconds=2) == "Stereo" and sounds.auto


def test_a_solo_leads_and_what_the_speakers_do_does_not(listening):
    later, sounds = listening.later, listening.studio.sounds
    assert later(PHONE, STEREO, seconds=1) == "Phone"
    sounds.set("stereo", speaker=True, solo=True)
    assert later() == "Stereo", "it is all that people hear"
    sounds.set("stereo", solo=False)
    assert later(seconds=2) == "Phone"
    sounds.set(PHONE.id, speaker=False)
    assert later(seconds=2) == "Phone", "the show goes on while the speakers have a pause"
    sounds.set(PHONE.id, level=-60)
    assert later(seconds=2) == "Phone" and why(listening.ears) is None


def test_a_microphone_that_is_off_is_never_open(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.found = [WEBCAM]
    hearing.play("webcam", False)
    hearing.looked()
    assert later(WEBCAM) == "" and not listening.opened and sounds.places == ["webcam"], "not even for its meter, but it has its place"
    [strip] = hearing.channels()
    assert (strip["button"], strip["on"], strip["state"], strip["rests"], strip["failed"]) == ("on", False, "Hears nothing", False, False)
    assert why(hearing) == ("Webcam is off", "Switch it on")
    assert later(WEBCAM, STEREO) == "Stereo" and why(hearing) is None
    hearing.follow("webcam")
    assert later() == "Webcam" and hearing.channels()[0]["on"], "whoever chooses it wants it on"
    hearing.play("webcam", False)
    assert later() == "Stereo" and hearing.moves() == ("Webcam is off. Now: Stereo", True) and all(program.closed for program in listening.opened if program.what is WEBCAM)
    later(WEBCAM)
    hearing.mend()
    assert later() == "Webcam"


# -- the one choice at the top ---------------------------------------------------------------------------
def chosen(hearing):
    return [one["name"] for one in hearing.choices() if one["on"]]


def test_the_show_follows_one_input_the_best_or_everything_that_is_played(listening):
    later, hearing, sounds, mixer = listening.later, listening.ears, listening.studio.sounds, listening.ears.mixer
    assert hearing.choices() == [] == chosen(hearing) and not hearing.hint
    later(WEBCAM)
    assert hearing.choices() == [] and hearing.moves() == ("The show follows: Webcam", False), "Automatic and the only one are the same, so there is nothing to choose"
    hearing.follow("webcam")
    later(WEBCAM)
    assert hearing.choices() == [] and not sounds.auto
    later(WEBCAM, STEREO)
    assert chosen(hearing) == ["Webcam"] and hearing.moves()[0] == "Now: Webcam", "with the second one there is a choice, and this was made before"
    hearing.follow("")
    assert [one["name"] for one in hearing.choices()] == ["Automatic", "Webcam", "Stereo"], "nothing is played, so there is no mix"
    later(WEBCAM, STEREO, PHONE)
    assert [one["name"] for one in hearing.choices()] == ["Automatic", "Webcam", "Stereo", "Phone"], "a mix of one is only that one"
    listening.studio.know(LAPTOP.id, LAPTOP.name)
    later(WEBCAM, STEREO, PHONE, LAPTOP)
    later(seconds=2)
    assert [one["name"] for one in hearing.choices()] == ["Automatic", "Webcam", "Stereo", "Phone", "Laptop", "Everything in the mix"] and hearing.heard == (LAPTOP.id,)
    hearing.follow(PHONE.id)
    sounds.set(PHONE.id, level=-60)
    assert later() == "Phone" and chosen(hearing) == ["Phone"] and mixer.strips[hearing._lines[PHONE.id].place].picture == 1
    hearing.follow("mix")
    later()
    assert chosen(hearing) == ["Everything in the mix"] and set(hearing.heard) == {PHONE.id, LAPTOP.id} and not sounds.auto
    assert [mixer.strips[hearing._lines[number].place].picture for number in (PHONE.id, LAPTOP.id, "webcam", "stereo") if number in hearing._lines] == [2, 2], "as loud as each of them is"
    sounds.set("stereo", speaker=True)
    later()
    assert set(hearing.heard) == {PHONE.id, LAPTOP.id, "stereo"}
    for number in PHONE.id, LAPTOP.id, "stereo":
        hearing.play(number, False)
    assert later(seconds=1) == "Laptop" and chosen(hearing) == ["Everything in the mix"] and mixer.strips[hearing._lines[LAPTOP.id].place].picture == 1, "with nothing in the mix it is the best one"
    hearing.follow("")
    later()
    assert chosen(hearing) == ["Automatic"] and [one["name"] for one in hearing.choices()][-1] == "Laptop"


def test_one_more_in_the_mix_does_not_make_the_show_begin_anew(listening):
    hearing, begun = listening.ears, []
    hearing.beat = SimpleNamespace(hear=lambda *_: None, forget=lambda: begun.append(1))
    listening.later(PHONE, STEREO)
    hearing.follow("mix")
    listening.later()
    begun.clear()
    loudness = hearing.loudness
    hearing.play("stereo", True)
    listening.later()
    assert set(hearing.heard) == {PHONE.id, "stereo"} and not begun and hearing.loudness is loudness
    hearing.follow("")
    hearing.play(PHONE.id, False)
    hearing.follow("webcam")
    listening.later(WEBCAM)
    assert hearing.heard == ("webcam",) and begun


def test_a_choice_that_makes_a_difference_can_be_taken_back_with_only_one_input(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    later(PHONE, STEREO)
    hearing.follow("mix")
    later(PHONE)
    assert [(one["name"], one["on"]) for one in hearing.choices()] == [("Automatic", False), ("Phone", False), ("Everything in the mix", True)], "its fader moves the show"
    sounds.listen(PHONE.id)
    sounds.set(PHONE.id, picture=False)
    later(PHONE)
    assert not chosen(hearing) and [one["name"] for one in hearing.choices()] == ["Automatic", "Phone"], "it follows nothing"
    hearing.follow("stereo")
    later()
    hearing.sounds.forget(PHONE.id)
    listening.ears.found = []
    assert [(one["name"], one["on"], one["there"]) for one in hearing.choices()] == [("Automatic", False, True), ("Stereo", True, False)]
    hearing.follow("")
    assert hearing.choices() == []


def test_what_was_chosen_and_is_gone_stays_among_the_choices(listening):
    later, hearing = listening.later, listening.ears
    later(WEBCAM, STEREO)
    hearing.follow("stereo")
    later(WEBCAM)
    assert [(one["name"], one["on"], one["there"]) for one in hearing.choices()] == [("Automatic", False, True), ("Webcam", False, True), ("Stereo", True, False)]
    assert hearing.moves() == ("Now: Webcam, until Stereo is back", True) and hearing.away() == [("stereo", "Stereo")]
    assert hearing.channels()[0]["state"] == "The show follows this for now"


def test_a_control_surface_may_still_choose_several(listening):
    """One button for each input, as it was before. What had been chosen comes back after the best one."""
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.speakers = [HDMI]
    later(WEBCAM, STEREO, PHONE)
    sounds.listen("webcam", "stereo")
    assert later() == "Webcam + Stereo" and chosen(hearing) == ["Webcam + Stereo"] and [one["fader"] for one in hearing.channels()] == [True, True, True], "how loud each of them is does something then"
    assert [hearing.mixer.strips[hearing._lines[number].place].picture for number in ("webcam", "stereo")] == [2, 2], "and moves the show"
    hearing.lead(True)
    assert later(seconds=2) == "Phone" and sounds.auto
    hearing.lead(False)
    assert later() == "Webcam + Stereo" and not sounds.auto
    hearing.follow("mix")
    hearing.lead(True)
    hearing.lead(False)
    assert sounds.mix and not sounds.auto


def test_without_a_choice_before_the_best_input_stays(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.lead(False)
    assert sounds.auto, "there is nothing to choose"
    assert later(STEREO) == "Stereo"
    hearing.lead(False)
    assert sounds.chosen == ["stereo"]
    hearing.show("stereo", False)
    assert hearing.moves() == ("The show follows nothing.", True) and not chosen(hearing)
    hearing.lead(True)
    assert later() == "Stereo"


# -- what there is to do about each of them ---------------------------------------------------------------
def test_each_input_has_what_does_something_for_it_and_nothing_else(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.others, hearing.speakers = True, [HDMI]
    hearing.looked()
    later(WEBCAM, STEREO, PHONE, INSIDE)

    def strip(number):
        one = next(one for one in hearing.channels() if one["id"] == number)
        return one["button"], one["on"], one["fader"], one["solos"], one["details"]
    assert strip("webcam") == ("on", True, False, False, ["voice", "gate"])
    assert strip("stereo") == ("speaker", False, False, False, ["gain", "gate"]), "its level does nothing before it is played"
    assert strip(PHONE.id) == ("speaker", True, True, False, ["bass", "middle", "treble", "pan"]), "there is nobody to play alone against"
    assert strip("inside") == ("", False, False, False, [])
    hearing.play("stereo", True)
    assert strip("stereo") == ("speaker", True, True, True, ["gain", "low_cut", "bass", "middle", "treble", "side", "pan", "voice", "even", "gate"]) and strip(PHONE.id)[3]
    sounds.set(PHONE.id, middle=3)
    assert "middle_at" in strip(PHONE.id)[4], "now there is a middle that can be moved"
    hearing.play(PHONE.id, False)
    assert strip(PHONE.id) == ("speaker", False, False, False, ["middle", "middle_at"]), "the meter and the show still hear that"
    assert "voice" not in strip("stereo")[4], "there are no others that could get softer"
    hearing.restore(PHONE.id)
    assert strip(PHONE.id)[4] == [], "so there is no button for details"
    hearing.play(PHONE.id, True)
    hearing.set("webcam", voice=True)
    assert strip("webcam") == ("speaker", True, True, True, ["voice", "gain", "low_cut", "bass", "middle", "treble", "pan", "even", "gate"]) and sounds.plays("webcam")
    hearing.play("webcam", False)
    assert strip("webcam")[:3] == ("speaker", False, False), "it is still a voice"
    hearing.set("webcam", voice=False)
    assert strip("webcam")[:2] == ("on", True) and not sounds.plays("webcam")
    hearing.play("webcam", False)
    assert strip("webcam") == ("on", False, False, False, [])
    hearing.play("webcam", True)
    hearing.set("webcam", voice=True)
    hearing.restore("webcam")
    assert strip("webcam")[:2] == ("on", True) and not sounds.plays("webcam"), "a microphone in the room never comes out of the speakers by itself"


def test_what_somebody_has_changed_can_be_undone_where_it_does_nothing(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    listening.later(STEREO)
    sounds.set("stereo", speaker=True, bass=6, side="mixed")
    hearing.play("stereo", False)
    [strip] = hearing.channels()
    assert strip["details"] == ["gain", "bass", "side", "gate"] and strip["changed"], "the show hears it with more bass"
    sounds.set("stereo", level=-20, pan=30)
    assert hearing.channels()[0]["details"] == strip["details"], "both only count at the speakers"
    hearing.restore("stereo")
    [strip] = hearing.channels()
    assert strip["details"] == ["gain", "gate"] and not strip["changed"] and not strip["on"]
    assert (strip["level"], strip["pan"]) == (-20, 0), "it must not get loud because somebody wants the tone back"


HISS = (np.random.default_rng(5).normal(0, 5000, (RATE, 2)) * np.where(np.arange(RATE) % 22050 < 11025, 1, 0.02)[:, None]).astype("<i2")        # it has all tones, two sides, and parts that are nearly silent
VALUES = {
    "level": (-20, 6), "gain": (-9, 12), "low_cut": (0, 200), "bass": (-9, 9), "middle": (-9, 9), "middle_at": (300, 4000), "treble": (-9, 9), "side": ("mixed", "both"), "pan": (-60, 60), "voice": (False, True),
    "even": (0, 80), "gate": (-80, -24), "solo": (False, True), "late": (0, 100),
}
STATES = {              # what is there, and what somebody has done
    "only a webcam": ((WEBCAM,), lambda ears, sounds: None),
    "a webcam that is off": ((WEBCAM,), lambda ears, sounds: ears.play("webcam", False)),
    "a webcam as a voice": ((WEBCAM,), lambda ears, sounds: ears.set("webcam", voice=True)),
    "a voice over music": ((WEBCAM, PHONE), lambda ears, sounds: ears.set("webcam", voice=True)),
    "a cable": ((STEREO,), lambda ears, sounds: None),
    "a cable that is played": ((STEREO,), lambda ears, sounds: ears.play("stereo", True)),
    "a phone": ((PHONE,), lambda ears, sounds: None),
    "a phone that is not played": ((PHONE,), lambda ears, sounds: ears.play(PHONE.id, False)),
    "a phone with bass that is not played": ((PHONE,), lambda ears, sounds: (ears.play(PHONE.id, False), sounds.set(PHONE.id, bass=6))),
    "all of them": ((WEBCAM, STEREO, PHONE), lambda ears, sounds: (ears.play("stereo", True), sounds.switch("jack", True, ears.speakers))),
    "the mix": ((WEBCAM, STEREO, PHONE), lambda ears, sounds: (ears.play("stereo", True), ears.follow("mix"))),
    "a group": ((WEBCAM, STEREO, PHONE), lambda ears, sounds: (ears.show("webcam", True), ears.show("stereo", True))),
    "no outputs": ((WEBCAM, STEREO, PHONE), lambda ears, sounds: sounds.switch("hdmi", False, ears.speakers)),
    "the clicks": ((WEBCAM,), lambda ears, sounds: ears.click(True)),
    "a delay": ((PHONE,), lambda ears, sounds: sounds.set_way("hdmi", late=40)),
    "all outputs softer": ((PHONE,), lambda ears, sounds: sounds.set_master(-6)),
}


def looks_and_sounds(hearing):
    """All that somebody can hear or see of the mixer as it is set now: the meters, the sound for the show, and what each output plays."""
    mixer, lines, players = Mixer(alone=True), list(hearing._lines.values()), list(hearing._players.values())
    mixer.strips, mixer.ways, mixer.master = hearing.mixer.strips, hearing.mixer.ways, hearing.mixer.master
    mixer.settle()
    for line in lines:
        mixer.open(line.place)
    for line in players:
        mixer.play_to(line.place)
    if hearing.clicking:
        mixer.sample(HISS[:2000].tobytes())
    made = []
    for piece in range(190):
        for number, line in enumerate(lines):
            mixer.feed(line.place, np.roll(HISS, number * 5000, 0)[piece * MIXED:(piece + 1) * MIXED].tobytes())
        mixer.step(now=100.0)
        made += [mixer.take(line.place) for line in players]
    heard, played, _ = mixer.meters()
    made += [mixer.picture(RATE // 2, 100.0), *(tuple(heard[line.place].peak) for line in lines), *(tuple(played[line.place].peak) for line in players)]
    mixer.close()
    return made


@pytest.mark.parametrize("state", STATES)
def test_all_that_there_is_to_set_does_something_just_then(listening, state):
    """Each control that people see is moved, and something has to sound or look different. What only counts at the speakers has to be hidden where it does nothing."""
    later, hearing, sounds, (there, act) = listening.later, listening.ears, listening.studio.sounds, STATES[state]
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    later(*there)
    act(hearing, sounds)
    hearing.looked()            # as the page does, so that nothing rests
    later(seconds=1)

    def acts(name, now, send):
        found = []
        for value in VALUES[name]:
            send(value)
            later(seconds=0.1)
            found.append(looks_and_sounds(hearing))
        send(now)
        later(seconds=0.1)
        return found[0] != found[1]
    does = {}
    for one in hearing.channels():
        for name in [name for name in VALUES if name != "late"]:
            shown = one["fader"] if name == "level" else one["solos"] if name == "solo" else name in one["details"]
            if shown or name in ("level", "pan", "solo"):           # the tone of what is not played moves its meter, but nobody needs that
                does[one["id"], name] = shown, acts(name, one[name], lambda value, one=one, name=name: hearing.set(one["id"], **{name: value}))
    for one in hearing.outputs():
        for name in "level", "side", "late":
            shown = one["fader"] if name == "level" else name in one["details"]
            does[one["id"], name] = shown, acts(name, one[name], lambda value, one=one, name=name: sounds.set_way(one["id"], **{name: value}))
    does["all outputs", "level"] = hearing.shows_master, acts("level", sounds.master, sounds.set_master)
    alone = sum(one["fader"] for one in hearing.outputs()) == 1         # its fader does the same as that for all of them, and its delay only makes everything later
    assert {what: shown for what, (shown, _) in does.items()} == {what: acted and not (alone and what[1] == "late" and not shown or alone and what[0] == "all outputs" and not shown) for what, (shown, acted) in does.items()}


def test_what_does_not_work_has_nothing_to_set(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    listening.later(PHONE, STEREO)
    hearing.play("stereo", True)
    sounds.switch("jack", True, hearing.speakers)
    listening.later()
    hearing._fail("stereo", ears.time.monotonic())
    hearing._fail("jack", ears.time.monotonic())
    one = next(one for one in hearing.channels() if one["id"] == "stereo")
    assert (one["state"], one["button"], one["on"], one["fader"], one["solos"], one["details"]) == ("Not working", "speaker", True, False, False, [])
    one = next(one for one in hearing.outputs() if one["id"] == "jack")
    assert (one["state"], one["on"], one["fader"], one["details"]) == ("Not working", True, False, [])


def test_a_solo_ends_with_what_it_is_about(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    listening.later(PHONE, STEREO)
    hearing.play("stereo", True)
    sounds.set("stereo", solo=True)
    listening.later()
    assert [(one["id"], one["state"]) for one in hearing.channels()] == [(PHONE.id, "Silent: Solo is on elsewhere"), ("stereo", "The show follows this")]
    hearing.play("stereo", False)
    hearing.play("stereo", True)
    assert not sounds.channel("stereo")["solo"], "nobody expects the others to fall silent"


def test_each_output_has_what_does_something_for_it(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    hearing.speakers = [HDMI._replace(usual=True), JACK]

    def ways():
        return [(one["on"], one["fader"], one["details"], one["state"]) for one in hearing.outputs()]
    sounds.set_way("jack", level=-20, late=40)
    assert ways() == [(True, False, [], "Nothing to play"), (False, False, [], "")] and not hearing.shows_master and hearing.usual == ("HDMI", True), "only the test sound does anything there"
    sounds.set_master(-3)
    assert not hearing.shows_master
    hearing.click(True)
    assert ways()[0][:3] == (True, True, ["side"]) and hearing.shows_master, "the clicks can be too loud as well"
    hearing.click(False)
    sounds.set_master(0)
    listening.later(PHONE)
    sounds.switch("jack", True, hearing.speakers)
    sounds.set_way("jack", late=40)
    listening.later()
    assert ways() == [(True, True, ["side", "late"], ""), (True, True, ["side", "late"], "40 ms later")] and hearing.shows_master and hearing.usual == ("HDMI", False)
    sounds.switch("hdmi", False, hearing.speakers)
    listening.later()
    assert ways() == [(False, False, [], ""), (True, True, ["side", "late"], "40 ms later")] and not hearing.shows_master, "a delay that somebody has set can be undone"
    sounds.set_master(-3)
    assert hearing.shows_master
    sounds.switch("hdmi", True, hearing.speakers)
    sounds.switch("jack", False, hearing.speakers)
    assert sounds.out is None and hearing.usual == ("HDMI", True), "as set in Pi Home, and it follows that again"


def test_an_output_that_was_just_switched_off_is_back_at_once(listening):
    hearing, sounds, later = listening.ears, listening.studio.sounds, listening.later
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    later(PHONE)
    for on in True, False:
        sounds.switch("jack", on, hearing.speakers)
        later(seconds=1)
        line = hearing._players["jack"]
        assert bool(hearing.mixer.ways[line.place].mute) != on and (hearing.mixer.meters()[1][line.place].peak[0] > 0.1) == on
    assert [one["on"] for one in hearing.outputs()] == [True, False] and hearing.loud()["master"][0] > 0.1
    later(seconds=ears.LINGER + 1)
    assert list(hearing._players) == ["hdmi"], "after a while somebody else may have it"


def test_what_a_control_surface_mutes_is_as_before_after_it(listening):
    """``mute 0`` for every channel, as many surfaces send it when they start, never brings anything to the speakers that was not there."""
    hearing, sounds = listening.ears, listening.studio.sounds
    listening.later(PHONE, STEREO)
    for mute in True, False:
        for number in PHONE.id, "stereo":
            sounds.set(number, mute=mute)
        assert [one["on"] for one in hearing.channels()] == [not mute, False]
    sounds.set(PHONE.id, mute=True)
    listening.later()
    assert not hearing.mixer.strips[0].speaker and hearing.source.input.name == "Phone", "the show goes on"
    hearing.play(PHONE.id, True)
    assert sounds.plays(PHONE.id) and not sounds.channel(PHONE.id)["mute"]
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    for mute in True, False:
        sounds.set_way("hdmi", mute=mute)
        sounds.set_way("jack", mute=mute)
        assert [one["on"] for one in hearing.outputs()] == [not mute, False]


def test_settings_from_before_that_choice_still_hold():
    """What they become is in the wiki, under Sound."""
    old = {"auto": False, "places": ["stereo", "phone:1", "webcam", "computer:1"], "names": {"stereo": "Stereo"}, "out": ["jack", "hdmi"], "master": -3,
           "strips": {"stereo": {"picture": True, "level": -4, "bass": 3}, "phone:1": {"mute": True, "level": -6}, "webcam": {"mute": True}}, "ways": {"jack": {"mute": True, "late": 40}}}
    sounds = Sounds(json.loads(json.dumps(old)))
    assert sounds.chosen == ["stereo"] and sounds.channel("stereo")["level"] == -4 and sounds.channel("stereo")["bass"] == 3 and sounds.master == -3
    assert not sounds.plays("phone:1") and sounds.channel("phone:1")["level"] == -6, "a mute is Speakers off"
    assert sounds.outputs([JACK, HDMI]) == ["hdmi"] and sounds.way("jack")["late"] == 40
    assert not sounds.plays("computer:1"), "it was not heard before, so nobody should be startled"
    assert Sounds(sounds.saved()).saved() == sounds.saved() and Sounds({}).plays("computer:1") and Sounds({"mix": False}).plays("computer:2")
    several = Sounds({"auto": False, "strips": {"a": {"picture": True}, "b": {"picture": True}}})
    assert several.chosen == ["a", "b"] and not several.auto and not several.mix
    assert Sounds({"auto": False}).chosen == [] and not Sounds({"auto": False}).auto, "somebody wanted it calm"
    everything = Sounds()
    everything.listen("mix")
    kept = Sounds(json.loads(json.dumps(everything.saved())))
    assert kept.mix and not kept.auto and not kept.chosen and everything.saved()["auto"], "a version from before goes on with the best"


# -- why nothing can be heard ----------------------------------------------------------------------------
def why(hearing):
    trouble = hearing.trouble()
    return trouble and (trouble.text, trouble.end)


def test_a_solo_that_silences_what_was_chosen_is_named_and_ends_in_one_press(listening):
    """Only several inputs from settings that are older can be silenced so. One alone moves the show as it comes in."""
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    later(WEBCAM, STEREO, PHONE)
    sounds.listen("stereo", "webcam")
    for number in "stereo", "webcam":
        sounds.set(number, speaker=True)
    later()
    assert why(hearing) is None
    sounds.set(PHONE.id, solo=True)
    later()
    assert why(hearing) == ("Solo is on: Phone", "End Solo") and hearing.status()["trouble"] == {"text": "Solo is on: Phone", "end": "End Solo"}
    hearing.mend()
    later()
    assert why(hearing) is None and not sounds.channel(PHONE.id)["solo"] and hearing.status()["trouble"] is None
    sounds.set(PHONE.id, solo=True)
    hearing.follow("stereo")
    assert later() == "Stereo" and why(hearing) is None and hearing.loudness.heard > 0.05, "it goes on, whatever plays at the speakers"


def test_faders_that_silence_everything_that_is_played_are_named(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    later(PHONE, STEREO)
    sounds.set(PHONE.id, level=-60)
    later()
    assert why(hearing) == ("Level is off: Phone", "Set it to 0 dB") and hearing.source.input.name == "Phone"
    hearing.mend()
    assert why(hearing) is None and sounds.channel(PHONE.id)["level"] == 0
    sounds.set("stereo", speaker=True, level=-60)
    later()
    assert why(hearing) is None, "the other one can be heard"
    sounds.set("stereo", solo=True)
    later()
    assert why(hearing) == ("Level is off: Stereo", "Set it to 0 dB")


def test_a_silent_calm_picture_is_no_trouble(listening):
    listening.later(WEBCAM, STEREO)
    listening.studio.sounds.set("webcam", mute=True)
    for number in "webcam", "stereo":
        listening.ears.show(number, False)
    assert listening.later() == "" and why(listening.ears) is None, "somebody wants it calm"


def test_speakers_that_stay_silent_say_why(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.speakers = [JACK, HDMI]
    later(PHONE, STEREO)
    sounds.play_to()
    later()
    assert why(hearing) == ("All outputs are off", "Switch one on")
    hearing.mend()
    later()
    assert why(hearing) is None and sounds.out is None
    sounds.set_way("jack", mute=True)
    assert why(hearing) == ("All outputs are off", "Switch one on"), "from a control surface, or from older settings"
    hearing.mend()
    assert why(hearing) is None and not sounds.way("jack")["mute"]
    sounds.set_way("jack", level=-60)
    assert why(hearing) == ("Level is off: Audio jack", "Set it to 0 dB")
    hearing.mend()
    sounds.set_master(-60)
    assert why(hearing) == ("Level is off: All outputs", "Set it to 0 dB")
    hearing.mend()
    assert why(hearing) is None and sounds.master == 0
    sounds.play_to()
    sounds.set(PHONE.id, speaker=False)
    assert why(hearing) is None, "nothing should come out, so nothing is missing"


def test_nothing_comes_out_while_no_output_plays(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    hearing.speakers = [JACK]
    listening.later(PHONE)
    assert hearing.loud()["master"][0] > 0.2
    sounds.set_way("jack", mute=True)
    assert hearing.loud()["master"] == (0.0, 0.0, 0) and hearing.meters()["sum"][:2] == [0.0, 0.0]
    sounds.set_way("jack", mute=False)
    sounds.play_to()
    listening.later()
    assert hearing.loud()["master"] == (0.0, 0.0, 0), "all outputs are off"


def test_a_phone_that_is_connected_but_sends_no_music_is_known(listening):
    hearing = listening.ears
    hearing.bluetooth = SimpleNamespace(ready=True, visible=0, turned_down=frozenset(), paired=[("1", "Phone", True), ("2", "Watch", True), ("3", "Tablet", False)], close=lambda: None)
    hearing.found = [PHONE]
    assert hearing.phones() == [("1", "Phone", True, True), ("2", "Watch", True, False), ("3", "Tablet", False, False)]
    assert [phone["plays"] for phone in hearing.status()["phones"]] == [True, False, False]


def test_what_the_raspberry_pi_plays_is_only_open_when_somebody_wants_it(listening):
    later, hearing = listening.later, listening.ears
    hearing.looked()
    assert later(INSIDE) == "" and not listening.opened and not hearing.channels(), "no app plays, so there is nothing to show"
    hearing.others = True
    later()
    assert [one["id"] for one in hearing.channels()] == ["inside"] and listening.opened.pop(0).what == INSIDE, "its meter moves for whoever looks"
    later(seconds=ears.LOOKED + 1)
    assert not hearing.channels() and not hearing._lines, "that takes some of the processor"
    hearing.follow("inside")
    assert later() == INSIDE.name and listening.opened[0].what == INSIDE and hearing.channels()[0]["state"] == "The show follows this"
    with pytest.raises(ValueError, match="already"):
        listening.studio.sounds.set("inside", speaker=True)
    listening.studio.choose_input("")
    assert later() == "" and listening.opened[0].closed


def test_a_computer_has_to_be_chosen_once(listening):
    later, studio = listening.later, listening.studio
    assert later(WEBCAM, LAPTOP) == "Webcam" and listening.ears.link.chosen == frozenset()
    assert listening.ears.status()["strangers"] == [{"id": LAPTOP.id, "name": LAPTOP.name}] and [one["id"] for one in listening.ears.channels()] == ["webcam"]
    studio.choose_input(LAPTOP.id, LAPTOP.name)
    assert later() == "Laptop" and listening.ears.link.chosen == {LAPTOP.id}
    studio.choose_input("")
    assert later(WEBCAM) == "Webcam" and later(WEBCAM, LAPTOP, seconds=2) == "Laptop"


def test_the_sound_of_a_computer_goes_to_its_place(listening):
    listening.studio.know(LAPTOP.id, LAPTOP.name)
    listening.playing.clear()
    listening.later(LAPTOP)
    before = listening.ears.mixer.meters()[0][0].heard
    listening.ears._fed(LAPTOP.id, NOTE[:1200])
    listening.ears._fed("computer:2", NOTE[:1200])
    assert listening.ears.mixer.meters()[0][0].heard == before + 300


def test_a_broken_input_does_not_keep_the_show_from_hearing_another_one(listening, monkeypatch):
    later, hearing, broken = listening.later, listening.ears, Input("silent", "Broken", "line")
    tries = lambda: [program.what for program in listening.opened].count(broken)       # noqa: E731
    assert later(broken, WEBCAM) == "Broken"
    assert later(seconds=1.6) == "Webcam" and hearing.failed("silent") and tries() == 1
    later(seconds=120)
    many = tries()
    assert many < 9 and later(seconds=120) == "Webcam" and tries() <= many + 2, "one that has never worked is not tried often"
    later(seconds=2)
    hearing.look(again=True)
    assert not hearing.failed("silent")
    # One that has worked before gets its next chance soon.
    assert later(STEREO, WEBCAM, seconds=2) == "Stereo"
    ends(monkeypatch, hearing.mixer, hearing._lines["stereo"].place)
    assert later() == "Webcam" and later(seconds=ears.REST + 1.5) == "Stereo"


def test_a_device_that_is_slow_to_start_is_heard_a_few_seconds_later(listening):
    """It was left alone for a minute, because it had not given any sound at once."""
    later, hearing = listening.later, listening.ears
    slow = Input("silent", "Recorder", "line")
    later(slow, seconds=3)
    listening.playing.add("silent")         # now it is ready
    later(seconds=3)
    assert "silent" in hearing._lines and hearing.heard == ("silent",) and not hearing.failed("silent")


def test_a_device_that_is_plugged_in_again_begins_anew(listening):
    broken = Input("silent", "Recorder", "line")
    listening.later(broken, seconds=30)
    assert listening.ears.failed("silent")
    listening.later(WEBCAM)
    listening.playing.add("silent")
    listening.later(broken, WEBCAM)
    assert "silent" in listening.ears._lines


def test_sound_from_the_network_never_gets_into_the_place_of_another_device(listening, monkeypatch):
    """A computer sends the last of its sound while its place goes to something else."""
    hearing, real = listening.ears, listening.ears.mixer.feed
    listening.studio.know(LAPTOP.id, LAPTOP.name)
    listening.playing.clear()
    listening.later(LAPTOP)

    def moves():
        with hearing._lock:
            hearing._close(hearing._lines[LAPTOP.id])
            hearing.mixer.open(0)

    def feed(place, sound):         # it has found its place, and now somebody else is quicker
        other = threading.Thread(target=moves)
        other.start()
        other.join(0.3)
        real(place, sound)
        waiting.append(other)
    waiting = []
    monkeypatch.setattr(hearing.mixer, "feed", feed)
    hearing._fed(LAPTOP.id, NOTE[:1200])
    waiting[0].join()
    assert hearing.mixer.meters()[0][0].heard == 0


def test_an_input_that_cannot_be_opened(listening, monkeypatch):
    def refuse(_sound):
        raise OSError("no such program")

    monkeypatch.setattr(ears, "record", refuse)
    assert listening.later(WEBCAM) == "" and listening.later() == "" and listening.ears.failed("webcam")


# -- where it comes out ----------------------------------------------------------------------------------
def test_an_output_is_only_open_while_there_is_something_to_play(listening):
    """A computer that has been let in may play nothing for days. A player for it would need a tenth of a processor all the time."""
    later, hearing = listening.later, listening.ears
    hearing.speakers = [Speaker("jack", "Audio jack")]
    listening.studio.know(LAPTOP.id, LAPTOP.name)
    listening.studio.sounds.set(LAPTOP.id, speaker=True)
    listening.playing.clear()
    later(LAPTOP, seconds=3)
    waits = hearing.lag
    [out] = hearing.outputs()
    assert not hearing._players and out["on"] and out["waits"] and not out["open"] and waits > sources.AHEAD
    listening.playing.add(LAPTOP.id)
    later(seconds=0.3)
    [out] = hearing.outputs()
    assert list(hearing._players) == ["jack"] and out["open"] and not out["waits"]
    for _ in range(20):
        hearing.mixer.take(0)
    later(seconds=0.1)
    assert hearing.lag == pytest.approx(waits, abs=0.004), "the picture does not jump"
    listening.playing.clear()
    later(seconds=ears.LINGER - 3)
    assert hearing._players, "a pause between two pieces of music"
    later(seconds=5)
    assert not hearing._players and hearing.outputs()[0]["waits"] and hearing.lag == waits
    listening.studio.sounds.set(LAPTOP.id, speaker=False)
    later()
    assert hearing.lag == 0, "what comes out somewhere else is not late"


def test_sound_from_the_network_wakes_an_output_at_once(listening):
    listening.studio.know(LAPTOP.id, LAPTOP.name)
    listening.playing.clear()
    listening.later(LAPTOP)
    listening.ears._asked.clear()
    listening.ears._fed(LAPTOP.id, NOTE[:1200])
    assert listening.ears._asked.is_set()
    listening.ears._asked.clear()
    listening.ears._fed(LAPTOP.id, NOTE[:1200])
    assert not listening.ears._asked.is_set(), "only the first of it"


def test_music_of_a_phone_comes_out_somewhere(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.speakers = [Speaker("jack", "Audio jack"), Speaker("hdmi", "HDMI", usual=True), Speaker("usb", "Player")]
    later(STEREO)
    assert not hearing._players, "the sound of a cable is heard somewhere else already"
    later(STEREO, PHONE)
    assert list(hearing._players) == ["hdmi"] and listening.ears.status()["usual"] == {"name": "HDMI", "on": True, "home": True}, "the one that Pi Home uses"
    listening.studio.choose_speaker("jack")
    sounds.switch("hdmi", True, hearing.speakers)
    later()
    assert sorted(hearing._players) == ["hdmi", "jack"] and [one["on"] for one in hearing.outputs()] == [True, True, False] and not hearing.status()["usual"]["on"]
    assert any(memoryview(hearing.mixer.take(1, 8)).cast("h")), "and there it is"
    sounds.switch("hdmi", False, hearing.speakers)
    later(seconds=ears.LINGER + 1)
    assert list(hearing._players) == ["jack"]
    for wanted, real in (("off", []), ("unplugged", ["hdmi"])):
        listening.studio.choose_speaker(wanted)
        later(seconds=ears.LINGER + 1)
        assert list(hearing._players) == real
    later(STEREO, seconds=ears.LINGER + 1)
    assert not hearing._players and all(program.closed for program in listening.opened if program.what in ("jack", "hdmi")), "others may have them now"


def test_a_speaker_that_does_not_play_is_tried_again_later(listening, monkeypatch):
    hearing, tries = listening.ears, lambda: [program.what for program in listening.opened].count("jack")
    hearing.speakers = [Speaker("jack", "Audio jack")]
    listening.later(PHONE)
    ends(monkeypatch, hearing.mixer, 0, output=True)
    listening.later()
    assert not hearing._players and hearing.outputs()[0]["failed"] and tries() == 1
    listening.later(seconds=ears.REST + 0.5)
    assert list(hearing._players) == ["jack"] and tries() == 2


def test_a_test_sound_comes_out_where_the_music_does(listening, monkeypatch):
    played = []
    monkeypatch.setattr(ears, "play_test", lambda device: not played.append(device))
    assert not listening.ears.test() and not played, "there is no output"
    listening.ears.speakers = [Speaker("jack", "Audio jack"), Speaker("hdmi", "HDMI")]
    assert listening.ears.test() and listening.ears.test("hdmi") and played == ["jack", "hdmi"]
    listening.studio.choose_speaker("off")
    assert not listening.ears.test()


# -- what somebody has set ---------------------------------------------------------------------------------
def test_what_is_set_reaches_the_mixer_at_once(listening):
    hearing, sounds = listening.ears, listening.studio.sounds
    hearing.speakers = [Speaker("jack", "Audio jack")]
    listening.later(PHONE)
    strip, way = hearing.mixer.strips[0], hearing.mixer.ways[0]
    assert (strip.gain, strip.level, strip.gate, strip.picture, strip.speaker, way.level) == (1, 1, 0, 1, 1, 1)
    sounds.set(PHONE.id, gain=20, level=-6, pan=-50, low_cut=80, bass=3, even=40, gate=-40, side="mixed", voice=True, mute=True)
    sounds.set_way("jack", level=-60, late=100, side="left")
    assert [round(number, 3) for number in (strip.gain, strip.level, strip.pan, strip.low_cut, strip.bass, strip.even, strip.gate)] == [10, 0.501, -0.5, 80, 3, 0.4, 0.01]
    assert (strip.side, strip.voice, strip.speaker, way.level, way.late, way.side) == (1, 1, 0, 0, 4410, 2)


def test_everything_is_as_before_after_a_restart(listening):
    sounds = listening.studio.sounds
    listening.later(WEBCAM, STEREO)
    sounds.set("stereo", level=-12, solo=True, bass=4)
    sounds.set("webcam", picture=True, mute=False)
    sounds.set_way("jack", late=40)
    sounds.play_to("jack", "hdmi")
    sounds.set_master(-3)
    sounds.show("webcam", True, ())
    again = Sounds(json.loads(json.dumps(sounds.saved())))
    assert again.places == ["webcam", "stereo"] and again.names["stereo"] == "Stereo" and not again.auto and again.chosen == ["webcam"] and again.master == -3
    assert again.channel("stereo") == sounds.channel("stereo") | {"solo": False}, "to hear only one is nothing for the next day"
    assert again.way("jack")["late"] == 40 and again.out == ["jack", "hdmi"] and not again.dirty


def test_what_was_chosen_before_there_was_a_mixer_still_holds():
    assert Sounds(None).auto and Sounds(None).outputs([JACK, HDMI]) == ["jack"]
    old = Sounds(None, input="webcam", speaker="hdmi")
    assert old.chosen == ["webcam"] and old.outputs([JACK, HDMI]) == ["hdmi"] and Sounds(None, speaker="off").outputs([JACK]) == []


@pytest.mark.parametrize("nonsense", ["x", {"auto": 3, "places": "a", "names": [1], "strips": {"a": 5, "b": {"level": "x", "nothing": 1, "bass": 99}}, "ways": [2], "out": "jack", "master": "loud"}])
def test_nonsense_in_the_settings_does_no_harm(nonsense):
    sounds = Sounds(nonsense)
    assert sounds.places == [] and sounds.channel("b")["bass"] in (0, 15) and sounds.channel("b")["level"] == 0 and sounds.master == 0 and sounds.outputs([JACK]) == ["jack"]


def test_wrong_values_are_refused_and_change_nothing():
    sounds = Sounds()
    for changes in ({"level": "loud"}, {"level": None}, {"mute": 1}, {"side": "up"}, {"volume": 3}, {"bass": 2, "x": 1}, {"level": float("nan")}):
        with pytest.raises(ValueError):
            sounds.set("a", **changes)
    assert sounds.channel("a") == Sounds.first("a") and not sounds.dirty


def test_a_device_keeps_its_place(listening):
    sounds, later = listening.studio.sounds, listening.later
    later(WEBCAM, STEREO)
    later(STEREO)
    channels = listening.ears.channels()
    assert [(one["place"], one["name"]) for one in channels] == [(1, "Stereo")] and listening.ears.away() == [("webcam", "Webcam")], "its fader does not move to another one"
    sounds.forget("webcam")
    assert [(one["place"], one["id"]) for one in listening.ears.channels()] == [(1, "stereo")] and not listening.ears.away()
    later(STEREO, PHONE)
    assert sounds.places == [PHONE.id, "stereo"]
    others = [Input(f"line{number}", f"Line {number}", "line") for number in range(PLACES)]
    later(*others)
    assert len(sounds.places) == PLACES and set(sounds.places) == {one.id for one in others}, "those that are not there make room"
    listening.ears.looked()
    later(*others, STEREO)
    assert "stereo" not in sounds.places and len(listening.ears._lines) == PLACES, "there is no more room"


def test_the_meters_show_what_comes_and_what_goes(listening):
    listening.ears.speakers = [Speaker("jack", "Audio jack")]
    listening.later(PHONE, STEREO)
    listening.ears.looked()
    listening.later()
    meters = listening.ears.meters()
    assert meters["in"][PHONE.id][0] == pytest.approx(9000 / 32768, abs=0.01) and meters["in"]["stereo"][3] == 0
    assert meters["out"]["jack"][0] > 0.2 and meters["sum"][0] > 0.2 and meters["picture"] > 0.3
    json.dumps(meters)


# -- inputs with a cable -------------------------------------------------------------------------------
LISTING = """\
**** List of CAPTURE Hardware Devices ****
card 1: C920 [HD Pro Webcam C920], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
card 3: Series [TASCAM DR Series], device 0: USB Audio [USB Audio]
card 4: C920_1 [HD Pro Webcam C920], device 0: USB Audio [USB Audio]
"""


def test_the_microphone_of_a_webcam_comes_last(monkeypatch):
    monkeypatch.setattr(sources.shutil, "which", lambda _: "/usr/bin/arecord")
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=LISTING))
    monkeypatch.setattr(sources, "_of_a_camera", lambda card: card in (1, 4))
    monkeypatch.setattr(sources, "MIXER", Path("nothing"))
    assert sources.sound_inputs() == [
        Input("plughw:CARD=Series,DEV=0", "TASCAM DR Series", "line"), Input("plughw:CARD=C920,DEV=0", "HD Pro Webcam C920", "camera"),
        Input("plughw:CARD=C920_1,DEV=0", "HD Pro Webcam C920 (2)", "camera")]
    monkeypatch.setattr(sources, "MIXER", Path(__file__))
    assert sources.sound_inputs()[-1] == INSIDE, "with PipeWire it can also hear what other apps play"


@pytest.fixture()
def programs(tmp_path, monkeypatch):
    """Programs in the place of arecord and aplay. The first one gives silence until the second one has begun, then a tone for a third of a second, and then it ends."""
    if sys.platform == "win32":
        pytest.skip("arecord exists on Linux")
    played, program = tmp_path / "played.raw", tmp_path / "arecord"
    program.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import math, os, struct, sys, time
        for i in range(2000):
            sys.stdout.buffer.write(bytes(1764)); sys.stdout.buffer.flush()
            time.sleep(0.01)
            if os.path.exists({str(played)!r}) and os.path.getsize({str(played)!r}) > 40000:
                break
        for i in range(30):
            sound = b"".join(struct.pack("<2h", *[int(9000 * math.sin((i * 441 + k) * 0.05))] * 2) for k in range(441))
            sys.stdout.buffer.write(sound[:-1]); sys.stdout.buffer.flush()
            sys.stdout.buffer.write(sound[-1:]); sys.stdout.buffer.flush()
            time.sleep(0.01)
        """))
    speaker = tmp_path / "aplay"
    speaker.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        with open({str(played)!r}, "wb", buffering=0) as file:       # it takes as much as can be heard, like a sound card
            begin, taken = time.monotonic(), 0
            while piece := sys.stdin.buffer.read(1764):
                file.write(piece)
                taken += 1
                time.sleep(max(0.0, begin + taken * 0.01 - time.monotonic()))
        """))
    for file in (program, speaker):
        file.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    return played


def test_a_phone_is_heard_by_the_picture_and_at_the_speaker_with_real_programs(studio, eng, programs):
    """Until its very end, although its program is gone before the last of it has been heard."""
    hearing, loudest, until = studio.ears, 0, time.monotonic() + 30
    hearing.found, hearing.speakers = [PHONE], [Speaker("jack", "Audio jack")]
    hearing.tend(time.monotonic())
    assert PHONE.id in hearing._lines
    while hearing._lines and time.monotonic() < until:
        loudest = max(loudest, *memoryview(hearing.mixer.picture(1024, time.monotonic())).cast("h"))
        time.sleep(0.01)
        hearing.tend(time.monotonic())
    assert loudest > 8000 and hearing.failed(PHONE.id), "the program has ended"
    assert list(hearing._players) == ["jack"]

    def tone():
        raw = programs.read_bytes()
        return sum(abs(one) > 50 for one in memoryview(raw[:len(raw) // 4 * 4]).cast("h")[::2])
    while tone() <= 28 * 441 and time.monotonic() < until:
        time.sleep(0.05)
        hearing.tend(time.monotonic())
    assert tone() > 28 * 441, "all of it has come out of the speaker"


@pytest.mark.skipif(sys.platform == "win32", reason="there is no such pipe")
def test_a_program_that_cannot_be_set_up_does_not_stay(monkeypatch):
    import fcntl  # noqa: PLC0415 (only on Linux)

    def refuse(*_):
        raise PermissionError("no more pipes for this user")
    monkeypatch.setattr(fcntl, "fcntl", refuse)
    started, real = [], subprocess.Popen
    monkeypatch.setattr(sources.subprocess, "Popen", lambda *args, **more: started.append(real(*args, **more)) or started[-1])
    with pytest.raises(PermissionError):
        sources.Program(["sleep", "60"], takes=True)
    assert started[0].poll() is not None


def test_a_program_that_cannot_be_ended_holds_up_nobody(monkeypatch):
    """A device that hangs keeps its program in the kernel, where not even the strongest signal reaches it."""
    waits = []

    class Stuck:
        def __init__(self, *_, **__):
            come, self._give = os.pipe()
            self.stdout, self.stdin = os.fdopen(come, "rb"), None

        def terminate(self):
            waits.append("terminate")

        def kill(self):
            waits.append("kill")

        def wait(self, timeout=None):
            waits.append(timeout)
            assert timeout is not None, "this would never end"
            raise subprocess.TimeoutExpired("arecord", timeout)
    monkeypatch.setattr(sources.subprocess, "Popen", Stuck)
    monkeypatch.setattr(sources.os, "set_blocking", lambda *_: None)
    sources.Program(["arecord"]).close()
    assert waits == ["terminate", 1, "kill", 1]


LINKS = """\
  48 hdmi:playback_FL
  65   |<-   61 output.pi_home_both_hdmi:output_FL
  79   |<-   77 motion_studio_speaker:output_FL
  75   |<-   73 Browser: a tab:output_FL
  49 hdmi:playback_FR
  80   |<-   78 motion_studio_speaker:output_FR
  76   |<-   74 Browser: a tab:output_FR
  81   |<-   90 Game:output_MONO
  53 jack:playback_FL
  88   |<-   89 Alarm:output_FL
  83 motion_studio_inside:input_FL
  91   |<-   73 Browser: a tab:output_FL
  92   |<-   89 Alarm:output_FL
  87 motion_studio_inside:input_FR
"""


def test_other_apps_are_heard_without_what_the_mixer_plays_itself(monkeypatch):
    """The monitor of an output has everything in it, so an input that comes out there would move the picture twice."""
    asked, began = [], []

    def answer(command, **_):
        asked.append(command)
        what = """update: id:0 key:'default.audio.sink' value:'{"name":"hdmi"}' type:'Spa:String:JSON'""" if command[0] == "pw-metadata" else LINKS if "-l" in command else ""
        return SimpleNamespace(stdout=what)
    monkeypatch.setattr(sources.Program, "__init__", lambda _self, command, **_: began.append(command))
    monkeypatch.setattr(sources.subprocess, "run", answer)
    apps = sources.record(INSIDE)
    assert not any("capture.sink" in word for word in began[0])
    apps.look(100.0)
    done = [list(command[1:]) for command in asked if command[0] == "pw-link" and "-l" not in command]
    assert sorted(done) == [["-d", "89", "83"], ["61", "83"], ["74", "87"], ["90", "87"]], "one plays somewhere else now, and the others are new"
    count = len(asked)
    apps.look(101.0)
    assert len(asked) == count, "that needs programs, so not all the time"
    apps.look(100.0 + sources.APPS)
    assert len(asked) > count


def test_our_players_have_a_name_and_stay_where_the_mixer_wants_them(monkeypatch):
    began = []
    monkeypatch.setattr(sources.Program, "__init__", lambda _self, command, **more: began.append((command, more)))
    sources.player("pipewire:NODE=hdmi")
    [([name, *_], more)] = began
    assert name == "aplay" and more["takes"] and "motion_studio_speaker" in more["env"]["PIPEWIRE_ALSA"] and "node.dont-move = true" in more["env"]["PIPEWIRE_ALSA"] and more["env"]["PATH"]


def test_only_players_at_pipewire_take_long_steps(monkeypatch):
    """All of PipeWire works in the steps of whoever has the shortest ones. Measured on a Raspberry Pi: a third of a core for each output with 10 ms, and it still missed some."""
    began = []
    monkeypatch.setattr(sources.Program, "__init__", lambda _self, command, **_more: began.append(command))
    for device in "pipewire:NODE=hdmi", "sysdefault:CARD=Headphones":
        sources.player(device)
    assert [command[-2:] for command in began] == [["--buffer-time=140000", "--period-time=28000"], ["--buffer-time=140000", "--period-time=10000"]]
    sources.record(STEREO)
    sources.record(PHONE)
    assert all("--period-time=10000" in command for command in began[2:]), "the step of an input makes the picture late"


def test_the_picture_waits_longer_for_an_output_with_long_steps(listening):
    lags = []
    for device in "sysdefault:CARD=Headphones", "pipewire:NODE=hdmi":
        listening.ears.speakers = [Speaker(device, "Speakers")]
        listening.studio.sounds.set(WEBCAM.id, speaker=True)
        listening.later(WEBCAM, seconds=0.3)
        lags.append(listening.ears.lag)
    assert lags[1] - lags[0] == pytest.approx(sources.LONGER, abs=0.004) and lags[0] > sources.AHEAD


def test_another_output_in_pi_home_is_noticed(monkeypatch, tmp_path):
    """No device comes or goes then, but the usual output is another one."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    before = ears._plugged_in()
    file = tmp_path / "wireplumber" / "default-nodes"
    file.parent.mkdir()
    file.write_text("[default-nodes]\ndefault.configured.audio.sink=hdmi\n")
    after = ears._plugged_in()
    assert after != before and ears._plugged_in() == after
    os.utime(file, (1, 1))
    assert ears._plugged_in() != after


def test_the_end_waits_for_the_search(studio, monkeypatch):
    """Or it could still open something after everything has been closed."""
    asks, goes_on = threading.Event(), threading.Event()

    def slow():
        asks.set()
        goes_on.wait(5)
        return []
    monkeypatch.setattr(ears, "sound_inputs", slow)
    monkeypatch.setattr(ears, "speakers", list)
    for name, inputs in ("Bluetooth", []), ("Link", list):
        monkeypatch.setattr(ears, name, lambda inputs=inputs, **_: SimpleNamespace(look=lambda: None, inputs=inputs, start=lambda: None, close=lambda: None))
    hearing = ears.Ears(studio)
    assert asks.wait(5)
    threading.Timer(0.2, goes_on.set).start()
    hearing.close()
    assert not hearing._worker.is_alive()


def test_clicks_come_out_of_the_speaker_and_the_picture_gets_them_as_well(listening):
    hearing = listening.ears
    hearing.speakers = [Speaker("jack", "Audio jack")]
    listening.later(STEREO)
    listening.playing.clear()
    hearing.click(True)
    assert list(hearing._players) == ["jack"] and hearing.status()["clicks"]
    heard, seen = [], []
    for piece in range(3 * RATE // MIXED):
        hearing.mixer.step(now=listening.now())
        heard.append(max(memoryview(hearing.mixer.take(0)).cast("h")) > 8000)
        seen.append(max(memoryview(hearing.mixer.picture(MIXED, listening.now())).cast("h")) > 8000)
        assert piece or not heard[0]
    starts = [[at for at in range(1, len(those)) if those[at] and not any(those[max(0, at - 9):at])] for those in (heard, seen)]
    assert len(starts[0]) == 3 and all(those[1] - those[0] == pytest.approx(RATE / MIXED, abs=2) for those in starts), "one a second"
    hearing.click(False)
    listening.later(seconds=ears.LINGER + 1)
    assert not hearing._players


# -- the picture and the sound at the same time ------------------------------------------------------------
@pytest.mark.parametrize("offset, line, phone", [(0, (0.0, 0.0), (0.145, 0.0)), (80, (0.0, 0.0), (0.065, 0.08)), (300, (0.0, 0.0), (0.0, 0.145)), (-100, (0.1, -0.1), (0.245, -0.1))])
def test_the_picture_moves_when_the_music_can_be_heard(listening, monkeypatch, offset, line, phone):
    """``line`` and ``phone``: how old the sound is that the picture gets, and when the beat in it is heard."""
    asked, beats, hearing = [], [], listening.ears
    hearing.speakers = [Speaker("jack", "Audio jack")]
    hearing.beat = SimpleNamespace(hear=lambda _sound, when: beats.append(when), forget=lambda: None)
    listening.studio.apply({"sync_offset": offset})
    for sound, (ago, shift), ours in (STEREO, line, 0), (PHONE, phone, 1):
        listening.later(sound)
        for _ in range(30):
            hearing.mixer.take(0)
        listening.later(seconds=0.1)
        real = hearing.mixer.picture
        monkeypatch.setattr(hearing.mixer, "picture", lambda frames, now, *agos, real=real: asked.append(agos) or real(frames, now, *agos))
        beats.clear()
        hearing.listen(eng_of(listening), 1 / 60, 60)
        monkeypatch.setattr(hearing.mixer, "picture", real)
        assert asked[-1][ours] == pytest.approx(ago, abs=0.006) and beats == [pytest.approx(listening.now() + shift, abs=0.006)], "the beat is not moved twice"


def eng_of(_listening):
    return engine()


SINKS = [("alsa_output.usb-Player.analog-stereo", "Player"), ("pi_home_both", ""), ("alsa_output.platform-3f00b840.mailbox.stereo-fallback", "bcm2835 Headphones"), ("alsa_output.platform-3f902000.hdmi.hdmi-stereo", "vc4-hdmi")]


@pytest.mark.parametrize(("usual", "plays"), [("alsa_output.platform-3f902000.hdmi.hdmi-stereo", [True, False, False]), ("pi_home_both", [True, True, False]), ("gone", [False] * 3), (None, [False] * 3)])
def test_the_music_goes_where_pi_home_says(monkeypatch, tmp_path, usual, plays):
    things = [{"info": {"props": {"media.class": "Audio/Sink", "node.name": name, "alsa.card_name": card}}} for name, card in SINKS]
    things += [{"metadata": [{"key": "default.audio.source", "value": {"name": "webcam"}}, {"key": "default.audio.sink", "value": {"name": usual} if usual else "nonsense"}]}, {"info": None}, {}, {"info": {"props": {"media.class": "Audio/Source", "node.name": "webcam"}}}, {"info": {"props": {"media.class": "Audio/Sink", "node.name": "no; good"}}}]
    monkeypatch.setattr(sources, "MIXER", tmp_path)
    monkeypatch.setattr(sources.shutil, "which", lambda name: name)
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=json.dumps(things)))
    found = sources.speakers()
    assert [(speaker.name, speaker.kind) for speaker in found] == [("TV or monitor", "hdmi"), ("Audio jack", "jack"), ("Player", "usb")] and [speaker.usual for speaker in found] == plays
    assert found[1].id == "pipewire:NODE=alsa_output.platform-3f00b840.mailbox.stereo-fallback"
    monkeypatch.setattr(sources, "MIXER", tmp_path / "nothing")
    monkeypatch.setattr(sources, "_listing", lambda _program: [("Headphones", "bcm2835 Headphones", 0, 0)])
    assert sources.speakers() == [Speaker("sysdefault:CARD=Headphones", "Audio jack", kind="jack")]


def test_an_output_with_nothing_plugged_in_is_not_there(monkeypatch, tmp_path):
    """Nobody can hear anything there, so it is only one more thing that does not work."""
    def device(number, *routes):
        return {"id": number, "info": {"params": {"EnumRoute": [{"direction": way, "devices": [plug], "available": there} for way, plug, there in routes]}}}

    def sink(number, plug, name, card=""):
        return {"id": number + 50, "info": {"props": {"media.class": "Audio/Sink", "node.name": name, "alsa.card_name": card, "device.id": number, "card.profile.device": plug}}}
    things = [device(1, ("Output", 3, "no"), ("Input", 3, "yes")), sink(1, 3, "alsa_output.platform-1.hdmi.hdmi-stereo"), device(2, ("Output", 0, "yes")), sink(2, 0, "alsa_output.platform-2.hdmi.hdmi-stereo"),
              device(3, ("Output", 0, "unknown")), sink(3, 0, "alsa_output.usb-One", "Player"), sink(4, 0, "alsa_output.usb-Two", "Player")]
    monkeypatch.setattr(sources, "MIXER", tmp_path)
    monkeypatch.setattr(sources.shutil, "which", lambda name: name)
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=json.dumps(things)))
    assert [(speaker.name, speaker.id[14:]) for speaker in sources.speakers()] == [("TV or monitor", "alsa_output.platform-2.hdmi.hdmi-stereo"), ("Player", "alsa_output.usb-One"), ("Player (2)", "alsa_output.usb-Two")]
    monkeypatch.setattr(sources, "MIXER", tmp_path / "nothing")
    monkeypatch.setattr(sources, "_listing", lambda _program: [("vc4hdmi0", "vc4-hdmi-0", 0, 0), ("vc4hdmi1", "vc4-hdmi-1", 1, 0), ("Headphones", "bcm2835 Headphones", 2, 0)])
    for plugged, names in ({}, ["TV or monitor", "TV or monitor (2)", "Audio jack"]), ({0: False, 1: True}, ["TV or monitor", "Audio jack"]), ({0: False, 1: False}, ["Audio jack"]):
        monkeypatch.setattr(sources, "displays", lambda plugged=plugged: plugged)
        assert [speaker.name for speaker in sources.speakers()] == names


def test_another_app_that_begins_to_play_is_noticed_by_whoever_looks(monkeypatch):
    says = {"pw-metadata": """update: id:0 key:'default.audio.sink' value:'{"name":"hdmi"}' type:'Spa:String:JSON'""", "pw-link": LINKS}
    monkeypatch.setattr(sources.subprocess, "run", lambda command, **_: SimpleNamespace(stdout=says[command[0]]))
    assert sources.others_play()
    says["pw-link"] = "\n".join(line for line in LINKS.splitlines() if "Browser" not in line and "Game" not in line)
    assert not sources.others_play(), "only we play there, and an alarm somewhere else. The output of Pi Home for the TV and the jack is always connected"
    says["pw-link"] += "\n  45 pi_home_both:playback_FL\n  93   |<-   94 Film:output_FL"
    assert sources.others_play(), "that comes out of the TV as well"


# -- headphones with Bluetooth ----------------------------------------------------------------------------
PHONES = Speaker("pipewire:NODE=bluez_output.AA_00_00_00_00_11.1", "My Headphones", True, 0.3)


@pytest.mark.parametrize(("says", "late"), [([{"direction": "Input", "minNs": 320187499}, {"direction": "Output", "minNs": 0}], 0.32), ([{"direction": "Input", "minNs": 0}], sources.FAR), ([], sources.FAR), (None, sources.FAR), ([{"direction": "Input", "minNs": 9e12}], 1.0)])
def test_headphones_are_one_more_output_and_say_how_late_they_are(monkeypatch, tmp_path, says, late):
    """They do so from the first time on that they play. Before that, what is usual counts."""
    things = [{"info": {"props": {"media.class": "Audio/Sink", "node.name": name, "alsa.card_name": card}, "params": {"Latency": [{"direction": "Input", "minNs": 5000000}]}}} for name, card in SINKS]
    things.append({"info": {"props": {"media.class": "Audio/Sink", "node.name": "bluez_output.AA_00_00_00_00_11.1", "node.description": "My Headphones"}, "params": {} if says is None else {"Latency": says}}})
    things.append({"metadata": [{"key": "default.audio.sink", "value": {"name": "bluez_output.AA_00_00_00_00_11.1"}}]})
    monkeypatch.setattr(sources, "MIXER", tmp_path)
    monkeypatch.setattr(sources.shutil, "which", lambda name: name)
    monkeypatch.setattr(sources.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=json.dumps(things)))
    assert {speaker.name: (speaker.usual, speaker.late) for speaker in sources.speakers()} == {"TV or monitor": (False, 0), "Audio jack": (False, 0), "Player": (False, 0), "My Headphones": (True, pytest.approx(late))}


def test_the_others_and_the_picture_wait_for_the_headphones(listening):
    """Or the TV would be heard first, and the picture would move before anybody with the headphones hears why."""
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.speakers = [HDMI]
    later(PHONE)
    alone = hearing.lag
    hearing.speakers = [HDMI, PHONES]
    later()
    assert [one["id"] for one in hearing.outputs() if one["on"]] == [PHONES.id] and hearing.mixer.ways[hearing._players[HDMI.id].place].mute, "where all sound is now"
    assert hearing.lag == pytest.approx(alone + PHONES.late + sources.LONGER, abs=0.02)
    for first in HDMI, PHONES:
        sounds.play_to(HDMI.id, PHONES.id)
        sounds.set_way(HDMI.id, late=40)
        hearing.speakers = [first, PHONES if first is HDMI else HDMI]
        later()
        assert {line.id: hearing.mixer.ways[line.place].late for line in hearing._players.values()} == {HDMI.id: round(0.34 * RATE), PHONES.id: 0}
        assert [out["late"] for out in hearing.outputs() if out["id"] == HDMI.id] == [40], "what somebody has set stays as it is"
        sounds.set_way(HDMI.id, late=0)
    hearing.speakers = [HDMI]
    later()
    assert list(hearing._players) == [HDMI.id] and [hearing.mixer.ways[line.place].late for line in hearing._players.values()] == [0], "nobody has to wait any more"


def test_an_output_that_somebody_has_chosen_stays_when_headphones_come(listening):
    later, hearing, sounds = listening.later, listening.ears, listening.studio.sounds
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    sounds.play_to("jack")
    later(PHONE)
    hearing.speakers = [HDMI, JACK, PHONES]
    later()
    assert list(hearing._players) == ["jack"]
    sounds.switch(PHONES.id, True, hearing.speakers)
    later()
    assert set(hearing._players) == {"jack", PHONES.id}
    hearing.speakers = [HDMI._replace(usual=True), JACK]
    later()
    assert list(hearing._players) == ["jack"], "they are off"
    hearing.speakers = [HDMI, JACK, PHONES]
    later()
    assert set(hearing._players) == {"jack", PHONES.id}, "and back"


def test_headphones_that_come_are_noticed_and_asked_again_when_they_play(listening, monkeypatch, tmp_path):
    monkeypatch.setattr(bluetooth, "RADIOS", tmp_path)
    before = ears._plugged_in()
    (tmp_path / "hci0-12").mkdir()
    assert ears._plugged_in() != before
    hearing = listening.ears
    for speaker, again in (HDMI, False), (PHONES, True):
        hearing._cards, hearing.speakers = before, [speaker]
        listening.later(PHONE)
        assert list(hearing._players) == [speaker.id] and (hearing._cards is None) == again


# -- Bluetooth -------------------------------------------------------------------------------------------
class Bus:
    """The system bus with a Raspberry Pi on it."""

    def __init__(self):
        self.radios, self.phones, self.playing, self.said, self.more = {"hci0": True}, {}, [], [], {}      # ``more``: what BlueALSA tells about the music of each phone

    def phone(self, radio, address, name, **facts):
        self.phones[f"/org/bluez/{radio}/dev_{address.replace(':', '_')}"] = {"Address": address, "Alias": name, "Paired": True, "Trusted": False, "Connected": True, **facts}

    def __call__(self, *words):
        self.said.append(words)
        return []

    def objects(self, service, _root):
        if service == "org.bluez":
            return {"/org/bluez": {"org.bluez.AgentManager1": {}}, **{f"/org/bluez/{name}": {bluetooth.ADAPTER: {"Powered": on}} for name, on in self.radios.items()},
                     **{path: {bluetooth.DEVICE: facts} for path, facts in self.phones.items()}}
        return {f"{path}/a2dpsnk/source": {bluetooth.PCM: {"Device": path, "Transport": "A2DP-sink", "Mode": "source", **self.more}} for path in self.playing}


@pytest.fixture()
def bus(monkeypatch):
    bus = Bus()
    monkeypatch.setattr(bluetooth, "ask", bus)
    monkeypatch.setattr(bluetooth, "objects", bus.objects)
    monkeypatch.setattr(bluetooth.shutil, "which", lambda name: name)
    monkeypatch.setattr(bluetooth, "_built_in", lambda path: path.endswith("hci0"))
    return bus


def test_a_phone_becomes_an_input_and_is_trusted(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    radio.look()
    assert radio.ready and radio.inputs == [] and radio.paired == [("AA:BB:CC:DD:EE:FF", "Pixel", True)]
    assert any(words[-3:] == ("Trusted", "b", "true") for words in bus.said), "or else BlueZ refuses its music"
    bus.playing = list(bus.phones)
    radio.look()
    radio.look()
    assert radio.inputs == [Input("phone:AA:BB:CC:DD:EE:FF", "Pixel", "phone")]
    assert sum("SoftVolume" in words for words in bus.said) == 1
    assert radio.forget("AA:BB:CC:DD:EE:FF") and "RemoveDevice" in bus.said[-1] and not radio.forget("11:22:33:44:55:66")


@pytest.mark.parametrize(("volume", "down"), [
    (0x0000, True), (0x8080, True), (0xFFFF, True), (0x80FF, True), (0x7F7F, False), (0x0100, False), (0x8001, False), (None, False),       # up to BlueALSA 4: a number for both channels
    ([0, 0], True), ([128, 128], True), ([255, 0], True), ([0], True), ([127, 127], False), ([1, 0], False), ([128, 1], False), ([], False)])       # and since then, a list
def test_a_phone_tells_when_its_own_volume_is_0(bus, volume, down):
    """Some do that with every connection. It comes with the rest of what BlueALSA says, so nobody has to ask for it."""
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    bus.playing, bus.more = list(bus.phones), {} if volume is None else {"Volume": volume}
    radio.look()
    assert radio.turned_down == ({"phone:AA:BB:CC:DD:EE:FF"} if down else set())
    bus.more = {"Volume": 0x7F7F}
    radio.again()
    radio.look()
    assert not radio.turned_down


def test_bluez_is_only_asked_when_something_can_have_changed(bus, monkeypatch, tmp_path):
    clock, real = [1000.0], bus.objects
    monkeypatch.setattr(bluetooth, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(bluetooth, "RADIOS", tmp_path)
    monkeypatch.setattr(bluetooth, "objects", lambda service, root: asked.append(service) or real(service, root))
    radio, asked = bluetooth.Bluetooth(), []

    def questions(seconds):
        asked.clear()
        for _ in range(seconds // 2):
            clock[0] += 2
            radio.look()
        return asked.count("org.bluez")

    (tmp_path / "hci0").mkdir()
    assert questions(10) == 5 and radio.ready
    questions(20)
    assert questions(600) == 10, "nobody is there"
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    (tmp_path / "hci0-12").mkdir()
    assert questions(2) == 1 and radio.paired, "a phone has come"
    bus.playing = list(bus.phones)
    assert questions(2) == 1 and radio.inputs, "and its music a moment later"
    questions(20)
    assert questions(600) == 60, "the kernel does not tell when it stops to offer its music"
    (tmp_path / "hci0-12").rmdir()
    next(iter(bus.phones.values()))["Connected"] = False
    assert questions(2) == 1 and not radio.inputs and not radio.paired[0][2]
    questions(20)
    assert radio.forget("AA:BB:CC:DD:EE:FF") and questions(4) == 2
    questions(20)
    radio.again()
    assert questions(4) == 2, "somebody looks at the list"
    bus.radios["hci0"] = False
    questions(120)
    assert questions(60) == 6, "a radio that does not go on gets another chance"


def test_a_controller_is_no_phone(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Xbox Wireless Controller", Icon="input-gaming")
    bus.phone("hci0", "AA:BB:CC:DD:EE:00", "Pixel", Icon="phone")
    radio.look()
    assert radio.paired == [("AA:BB:CC:DD:EE:00", "Pixel", True)] and not radio.forget("AA:BB:CC:DD:EE:FF")


@pytest.mark.parametrize(("facts", "phone"), [
    ({"Icon": "audio-headphones"}, False), ({"Icon": "audio-headset", "UUIDs": ["0000110b-0000-1000-8000-00805f9b34fb", "0000111e-0000-1000-8000-00805f9b34fb"]}, False), ({"UUIDs": ["0000110B-0000-1000-8000-00805F9B34FB"]}, False),
    ({"Icon": "audio-card", "UUIDs": ["0000110a-0000-1000-8000-00805f9b34fb"]}, True), ({"Icon": "computer", "UUIDs": ["0000110a-0000-1000-8000-00805f9b34fb", "0000110b-0000-1000-8000-00805f9b34fb"]}, True), ({"Icon": "phone"}, True), ({}, True)])
def test_headphones_are_no_phone(bus, facts, phone):
    """They want to get music and send none. A record player with Bluetooth sends some, and a computer can do both."""
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "It", **facts)
    radio.look()
    assert bool(radio.paired) == phone and any("Trusted" in words for words in bus.said) == phone


def test_a_dongle_is_better_than_the_radio_beside_the_wifi(bus):
    radio = bluetooth.Bluetooth()
    bus.phone("hci0", "AA:BB:CC:DD:EE:FF", "Pixel")
    radio.look()
    assert radio.adapter == "/org/bluez/hci0"
    bus.radios["hci1"] = False
    radio.look()
    assert radio.adapter == "/org/bluez/hci1" and radio.paired == []
    changes = [(words[2], *words[4:]) for words in bus.said if words[0] == "set-property"]
    assert ("/org/bluez/hci0", "Powered", "b", "false") in changes and ("/org/bluez/hci1", "Powered", "b", "true") in changes
    bus.radios.clear()
    radio.look()
    assert not radio.ready and not radio.show(True)


def test_without_bluetooth_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(bluetooth.shutil, "which", lambda _name: None)
    monkeypatch.setattr(bluetooth, "objects", lambda *_: pytest.fail("there is nobody to ask"))
    bluetooth.Bluetooth().look()


@pytest.mark.parametrize(("there", "says"), [((), "No Bluetooth found"), (("busctl", "bluealsa-cli"), "No Bluetooth found"), (("busctl",), "Phones need the package bluez-alsa-utils, which is missing here")])
def test_what_is_missing_for_phones_is_said(monkeypatch, listening, there, says):
    """Without BlueALSA no phone can play here, however good the radio is."""
    monkeypatch.setattr(bluetooth.shutil, "which", lambda name: name if name in there else None)
    hearing = listening.ears
    hearing.bluetooth = bluetooth.Bluetooth()
    assert hearing.status()["no_phones"] == says
    hearing.bluetooth.adapter = "/org/bluez/hci0"
    assert not hearing.status()["no_phones"]


@pytest.mark.skipif(sys.platform == "win32", reason="the helper is a shell script")
def test_new_phones_get_their_questions_answered(bus, tmp_path, monkeypatch):
    helper, answers = tmp_path / "bluetoothctl", tmp_path / "answers"
    helper.write_text(f'#!/bin/sh\nread a; printf "Authorize service 0000110d (yes/no): "; read b; echo "$a $b" > {answers}; sleep 9\n')
    helper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    radio = bluetooth.Bluetooth()
    radio.look()
    assert radio.show(True) and 100 < radio.visible <= bluetooth.VISIBLE
    until = time.monotonic() + 5
    while not (answers.exists() and answers.read_text()) and time.monotonic() < until:
        time.sleep(0.02)
    assert answers.read_text().split() == ["default-agent", "yes"]
    radio.close()
    assert not radio.visible and bus.said[-1][-3:] == ("Discoverable", "b", "false")


def test_nonsense_from_the_bus_is_no_answer(monkeypatch):
    for answer in (SimpleNamespace(returncode=1, stdout="", stderr="no"), SimpleNamespace(returncode=0, stdout="a{oa", stderr=""), SimpleNamespace(returncode=0, stdout="a{sv} 2 \"a\"", stderr="")):
        monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, answer=answer, **__: answer)
        assert system_bus.objects("org.bluez", "/") == {}


def test_the_same_answer_of_the_bus_is_not_read_again(monkeypatch):
    said, reads, real = ['a{oa{sa{sv}}} 1 "/a" 1 "b" 1 "On" b true\n'], [], system_bus.read
    monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0, stdout=said[0], stderr=""))
    monkeypatch.setattr(system_bus, "read", lambda text: reads.append(text) or real(text))
    assert all(system_bus.objects("org.test", "/") == {"/a": {"b": {"On": True}}} for _ in range(3)) and len(reads) == 1
    said[0] = said[0].replace("true", "false")
    assert system_bus.objects("org.test", "/") == {"/a": {"b": {"On": False}}} and len(reads) == 2


def test_what_devices_tell_about_themselves_is_understood(monkeypatch):
    """busctl cannot put this into JSON, and then there was no Bluetooth at all."""
    said = ('a{oa{sa{sv}}} 1 "/org/bluez/hci0/dev_1" 1 "org.bluez.Device1" 5 "Name" s "Caf\\xc3\\xa9 \\"pad\\"" "RSSI" n -61 '
            '"ManufacturerData" a{qv} 2 76 ay 2 16 5 6 ay 0 "ServiceData" a{sv} 0 "Connected" b false\n')
    monkeypatch.setattr(system_bus.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0, stdout=said, stderr=""))
    assert system_bus.objects("org.bluez", "/") == {"/org/bluez/hci0/dev_1": {"org.bluez.Device1": {
        "Name": 'Caf\u00e9 "pad"', "RSSI": -61, "ManufacturerData": {76: [16, 5], 6: []}, "ServiceData": {}, "Connected": False}}}
    assert system_bus.read("") == [] and system_bus.read('s(sb)d "a" "b" true 1.5\n') == ["a", ("b", True), 1.5]


# -- computers -------------------------------------------------------------------------------------------
STUDIO, LAPTOP_ID = bytes(range(16)), bytes(range(16, 32))


class Laptop:
    """Speaks the language of the app in the folder ``link``."""

    def __init__(self, studio, name="Laptop", identity=LAPTOP_ID):
        self.to, self.name, self.id = ("127.0.0.1", studio.port), name, identity
        self.ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ear.settimeout(2)

    def say(self, message):
        self.ear.sendto(message, self.to)

    def ask(self, message):
        self.say(message)
        return self.ear.recv(100)

    def hello(self):
        """The state that the studio answers with."""
        answer = self.ask(link.MAGIC + b"\x02" + self.id + b"12345678" + self.name.encode())
        assert answer[:5] == link.MAGIC + b"\x03" and answer[6:14] == b"12345678" and answer[14:30] == STUDIO and b"Motion Studio" in answer[30:]
        return answer[5]

    def sound(self, number, sample=1000, frames=300):
        self.say(link.MAGIC + b"\x04" + self.id + number.to_bytes(4, "big") + sample.to_bytes(2, "little") * 2 * frames)


@pytest.fixture()
def network():
    known = {}
    studio = link.Link(port=0, known=known, identity=STUDIO)
    studio.start()
    yield studio
    studio.close()
    studio.join(3)


def soon(true):
    until = time.monotonic() + 3
    while not true() and time.monotonic() < until:
        time.sleep(0.01)
    return true()


def test_a_computer_finds_the_studio_and_sends_when_it_is_chosen(network):
    laptop = Laptop(network)
    assert laptop.ask(link.MAGIC + b"\x01" + b"abcdefgh")[5:14] == b"\x00abcdefgh" and network.inputs() == [], "a question leaves no trace"
    assert laptop.hello() == link.WAIT
    sound = network.inputs()[0]
    assert sound == Input(f"computer:{LAPTOP_ID.hex()}", "Laptop", "computer")
    network.known[sound.id] = "Laptop"
    assert laptop.hello() == link.OTHER
    heard = []
    network.heard = lambda *what: heard.append(what)
    laptop.sound(1)
    laptop.hello()
    network.chosen = {sound.id}
    assert laptop.hello() == link.LISTEN and not heard, "nobody wanted that one"
    laptop.sound(2)
    assert soon(lambda: heard) == [(sound.id, (1000).to_bytes(2, "little") * 600)]


def test_sound_that_comes_late_is_left_out(network):
    laptop = Laptop(network)
    laptop.hello()
    computer, heard = network._computers[f"computer:{LAPTOP_ID.hex()}"], []
    network.chosen, network.heard = {computer.id}, lambda _number, sound: heard.append(memoryview(sound).cast("h")[0])
    laptop.sound(100, 1)
    laptop.sound(102, 2)
    laptop.sound(101, 3)
    laptop.sound(102, 4)
    laptop.sound(103, 5)
    assert soon(lambda: computer.number == 103) and soon(lambda: len(heard) == 3) and heard == [1, 2, 5]
    laptop.sound(5_000_000, 6)     # the app has been started again
    assert soon(lambda: heard[-1] == 6)


@pytest.mark.parametrize("message", [b"", b"MSL1", b"MSL1\x02", b"MSL1\x02" + b"x" * 20, b"MSL1\x04" + b"x" * 40, b"MSL1\x09" + b"x" * 40, b"GET / HTTP/1.1\r\n\r\n", bytes(3000)])
def test_other_messages_change_nothing(network, message):
    laptop = Laptop(network)
    laptop.say(message)
    assert laptop.hello() == link.WAIT and len(network.inputs()) == 1


def test_ticks_of_midi_clock_are_passed_on_if_the_computer_is_known(network):
    laptop, ticks = Laptop(network), []
    network.ticks = lambda *tick: ticks.append(tick[:5])
    # The same bytes are in link/src/wire.rs.
    tick = b"MSL1\x05" + LAPTOP_ID + bytes((0, 0, 0, 0, 0, 0x16, 0xE3, 0x60, 0, 0, 0, 97, 3))
    laptop.say(tick)
    laptop.hello()
    laptop.say(tick)
    laptop.hello()
    assert ticks == []
    number = f"computer:{LAPTOP_ID.hex()}"
    network.known[number] = "Laptop"
    laptop.say(tick[:-1])
    laptop.say(tick)
    assert soon(lambda: ticks) == [(number, "Laptop", 1_500_000, 97, 3)]


def test_names_are_harmless_and_there_is_a_limit(network):
    for number in range(link.MOST + 4):
        laptop = Laptop(network, "Evil\n\x1b[31m" + "x" * 90 if number else "", bytes([number]) * 16)
        laptop.ear.settimeout(0.3)
        if number < link.MOST:
            laptop.hello()
        else:
            with pytest.raises(TimeoutError):
                laptop.hello()
    names = {sound.name for sound in network.inputs()}
    assert len(network.inputs()) == link.MOST and names == {"Computer", "Evil[31m" + "x" * 32}


def test_a_computer_that_has_left_disappears(network, monkeypatch):
    laptop = Laptop(network)
    laptop.hello()
    monkeypatch.setattr(link, "GONE", 0.05)
    time.sleep(0.1)
    assert network.inputs() == []


def test_the_studio_tells_that_a_computer_is_there(studio, monkeypatch):
    monkeypatch.setattr(ears, "sound_inputs", lambda: [STEREO])
    monkeypatch.setattr(ears, "speakers", lambda: [])
    asked = []
    monkeypatch.setattr(ears, "Bluetooth", lambda: SimpleNamespace(look=lambda: None, again=lambda: asked.append(1), inputs=[PHONE], paired=[], turned_down=frozenset(), ready=False, visible=0, close=lambda: None))
    monkeypatch.setattr(ears, "Link", lambda **_: SimpleNamespace(start=lambda: None, inputs=lambda: [LAPTOP], chosen="", heard=None, close=lambda: None))
    monkeypatch.setattr(ears, "record", lambda what: Fake(what))
    hearing = ears.Ears(studio)
    assert soon(lambda: studio.notes == 1) and "Laptop" in studio.toast[0] and hearing.found == [LAPTOP, PHONE, STEREO]
    hearing.look()
    time.sleep(0.1)
    assert studio.notes == 1, "once is enough"
    assert asked, "whoever opens the page for sound wants to see the phones that are there now"
    hearing.close()
