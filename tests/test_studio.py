"""Settings, the settings file, and the rhythm of the display loop."""

import json
import math
from pathlib import Path
import threading
import time

import pytest

from motion_studio import app, auth, config
from motion_studio.lightshow import library, media, native
from motion_studio.lightshow.download import Download
from motion_studio.studio import DEFAULTS, MOST_COMPUTERS, SETTINGS, Studio


def test_values_are_checked_and_limited(studio):
    assert studio.apply({"show_seconds": 9999, "show_sensitivity": "150", "show_order": "loop", "live": True}) == {}
    assert (studio.show_seconds, studio.show_sensitivity, studio.show_order, studio.live) == (600, 150, "loop", True)


@pytest.mark.parametrize(("name", "value"), [
    ("show_order", "backwards"), ("show_order", ["loop"]), ("show_seconds", "soon"), ("show_seconds", None), ("show_seconds", math.inf),
    ("show_seconds", math.nan), ("live", 1), ("no_such_setting", 1), ("lock", 1),
])
def test_nonsense_is_refused_and_changes_nothing(studio, name, value):
    before = getattr(studio, name, None)
    assert set(studio.apply({name: value})) == {name}
    assert getattr(studio, name, None) is before


def test_settings_survive_a_restart(studio):
    studio.apply({"show_seconds": 45, "live": True, "blackout": True, "fade": True, "show_change": "cut"})
    studio.remember_visual("abc")
    studio.save()
    studio.choose_input("plughw:CARD=C920,DEV=0")
    studio.choose_speaker("off")
    studio.save()
    after = Studio()
    assert (after.show_seconds, after.live, after.show_key, after.input, after.speaker) == (45, True, "abc", "plughw:CARD=C920,DEV=0", "off")
    assert after.show_change == "cut" and not after.blackout and not after.fade, "nobody wants to look for the picture after a restart"
    assert after.identity == studio.identity and len(after.identity) == 16


def test_faders_are_switched_off_only_by_a_person(studio):
    """Off was the default once, and stands in the files of that time although nobody has chosen it."""
    studio.save()
    config.update(settings={"osc": "off", "show_seconds": 45})
    after = Studio()
    assert after.osc == "paired" and after.show_seconds == 45
    after.apply({"osc": "off"})
    after.save()
    assert Studio().osc == "off"


def test_one_setting_or_all_go_back_to_their_defaults(studio):
    studio.apply({"show_order": "loop", "show_seconds": 60, "live": True, "blackout": True})
    studio.choose_input("line", "Line in")
    studio.choose_input("computer:1", "Laptop")
    studio.sounds.set("line", level=-12, mute=True, bass=6)
    studio.sounds.set_way("jack", late=40)
    studio.sounds.set_master(-20)
    studio.plans.save_as("Barn")
    studio.reset("show_order")
    assert studio.show_order == "one" and studio.show_seconds == 60 and studio.input and studio.sounds.master == -20
    studio.reset()
    assert {name: getattr(studio, name) for name in DEFAULTS} == {**DEFAULTS, "live": True} and not studio.input
    line, sounds = studio.sounds.channel("line"), studio.sounds
    assert (line["level"], line["mute"], line["bass"], sounds.way("jack")["late"], sounds.master, sounds.auto) == (0, False, 0, 0, 0, True), "the mixer as well"
    assert "Barn" in studio.plans.saved and studio.computers == {"computer:1": "Laptop"}, "what somebody has made or allowed stays"
    studio.save()
    assert Studio().show_seconds == DEFAULTS["show_seconds"]


def test_the_codes_leave_the_projection_when_only_the_show_may_be_there(studio):
    studio.apply({"show_qr_overlay": True})
    studio.apply({"live": True})
    assert not studio.show_qr_overlay
    studio.apply({"live": False})
    studio.first_password, studio.show_qr_overlay = "abc-def", True
    studio.apply({"live": True})
    assert studio.show_qr_overlay, "without it nobody could sign in for the first time"


def test_computers_that_were_chosen_are_known_again(studio):
    for number in range(MOST_COMPUTERS + 3):
        studio.choose_input(f"computer:{number}", f"Laptop {number}")
    studio.choose_input("computer:5", "New name")
    studio.choose_input("phone:1", "Phone")
    studio.save()
    known = Studio().computers
    assert len(known) == MOST_COMPUTERS and "computer:0" not in known and known["computer:5"] == "New name" and "phone:1" not in known


def test_nobody_waits_for_the_memory_card(studio, monkeypatch):
    """Whoever chooses an input at the projection would see the picture stop."""
    real, writers = config.update, []
    monkeypatch.setattr(config, "update", lambda **entries: writers.append((threading.current_thread().name, sorted(entries))) or real(**entries))
    telemetry = app.Telemetry(studio)
    telemetry.start()
    until = time.monotonic() + 3
    studio.choose_input("computer:1", "Laptop")
    studio.choose_speaker("off")
    studio.keep_paired(["10.0.0.5"])
    while time.monotonic() < until and config.load().get("osc_paired") != ["10.0.0.5"]:
        time.sleep(0.01)
    studio.running = False
    studio.unsaved.set()
    telemetry.join(3)
    assert time.monotonic() < until, "at once, and not only after the usual four seconds"
    assert {name for name, _ in writers} == {"telemetry"}
    again = Studio()
    assert (again.input, again.computers, again.speaker, again.osc_paired) == ("computer:1", {"computer:1": "Laptop"}, "off", ["10.0.0.5"])


def test_too_little_power_is_said_and_one_moment_of_it_is_not(studio, tmp_path):
    telemetry = app.Telemetry(studio)
    telemetry.power = tmp_path / "in0_lcrit_alarm"

    def after(seconds, low):
        telemetry.power.write_text(f"{int(low)}\n")
        telemetry.look(seconds)
        return studio.status()["power_ok"]

    assert after(0, False) and after(4, True) and after(8, False), "somebody has plugged something in"
    assert after(100, True) is False and after(104, False) is False, "again, so it is worth a word"
    assert after(104 + telemetry.NEWS, False), "later it is no news any more"
    assert after(1000, True) and not after(1004, True)


def test_nothing_is_written_without_a_change(studio):
    config.CONFIG_FILE.unlink()
    studio.save()
    assert not config.CONFIG_FILE.exists()


def test_what_could_not_be_written_is_tried_again(studio, caplog):
    """A full memory card, or one that is slow to answer: what somebody has set must not be gone after the next restart."""
    in_the_way = [path.with_suffix(".new") for path in (config.CONFIG_FILE, studio.plans.path)]
    for path in in_the_way:
        path.mkdir()
    studio.apply({"show_seconds": 45})
    studio.choose_input("line", "Line in")
    studio.sounds.set("line", level=-12)
    studio.keep_paired(["10.0.0.5"])
    studio.shows.start("wedding", {"names": "Emma & Noah"})
    studio.save()
    studio.apply({"show_seconds": 50})
    studio.keep_paired(["10.0.0.6"])
    for _ in range(3):
        studio.save()
    for path in in_the_way:
        path.rmdir()
    studio.save()
    again = Studio()
    assert (again.show_seconds, again.input, again.sounds.channel("line")["level"], again.osc_paired) == (50, "line", -12, ["10.0.0.6"]), "the newest of each"
    assert again.shows.words("wedding")["names"] == "Emma & Noah" and again.plans.setlists.keys() == studio.plans.setlists.keys() != set()
    before = config.CONFIG_FILE.stat().st_mtime_ns
    studio.save()
    assert config.CONFIG_FILE.stat().st_mtime_ns == before, "and then no more"
    assert len([one for one in caplog.records if "cannot save" in one.getMessage()]) == 2, "once for each file, and not every four seconds"


def test_an_input_from_before_the_mixer_counts_only_once():
    """It stays in the file, so it came back after each restart in which somebody had gone back to the best one."""
    config.update(input="plughw:CARD=C920,DEV=0", speaker="off")
    studio = Studio()
    assert (studio.input, studio.speaker, studio.sounds.auto) == ("plughw:CARD=C920,DEV=0", "off", False)
    studio.choose_input("line", "Line in")
    studio.choose_speaker("jack")
    studio.save()
    again = Studio()
    assert (again.input, again.speaker, again.sounds.chosen) == ("line", "jack", ["line"])
    again.reset()
    again.save()
    assert (Studio().input, Studio().sounds.auto, Studio().sounds.out) == ("", True, None)


@pytest.mark.parametrize("text", ['{"settings": {"show_seconds": 1', '[1]', '{"settings": {"show_seconds": "x"}, "identity": "xyz", "input": 3, "computers": null}'])
def test_a_damaged_file_does_not_stop_the_studio(text):
    config.CONFIG_FILE.write_text(text, encoding="utf-8")
    studio = Studio()
    assert studio.show_seconds == SETTINGS["show_seconds"].default and len(studio.identity) == 16
    assert config.update(show_key="abc") and json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))["show_key"] == "abc"


def test_a_failed_write_keeps_the_old_file(monkeypatch):
    config.update(show_key="abc")

    def full(*_args, **_options):
        raise OSError("no space left on device")

    monkeypatch.setattr(config.os, "fsync", full)
    assert not config.update(show_key="def")
    assert config.load() == {"show_key": "abc"}


def test_time_steps_are_even_and_add_up():
    pace = app.Pace()
    passed = [0.0167, 0.0167, 0.021, 0.0125] * 60
    steps = [pace.step(one) for one in passed]
    assert max(steps) - min(steps) < 0.002
    assert sum(steps) == pytest.approx(sum(passed), abs=0.01)
    assert pace.step(3.0) <= 0.05


def test_uninstalling_takes_nothing_that_motion_games_needs():
    manifest = json.loads((Path(app.__file__).parents[1] / "pi-home.json").read_text(encoding="utf-8"))
    own = {Path.home() / path for path in manifest["data"]}
    assert {auth.AUTH_FILE, library.PATH.parent, native.CACHE} < own
    assert auth.LOCAL_WIFI_META_FILE not in own, "the hotspot belongs to both"
    assert all("motion_studio" in path for path in manifest["data"]), "Pi Home refuses names of others"


def test_pi_home_may_only_clear_what_nobody_misses():
    """The engine, which the next start builds again without the internet, and a download that is not complete."""
    manifest = json.loads((Path(app.__file__).parents[1] / "pi-home.json").read_text(encoding="utf-8"))
    cleared = [Path.home() / path for path in manifest["cache"]]
    assert cleared == [native.CACHE, Download().part]
    assert not any(place.is_relative_to(path) for place in (library.PATH, media.FOLDER, auth.AUTH_FILE) for path in cleared), "the collection, the pictures and films of people, and who may come in"


def test_a_chosen_visual_stays_and_the_way_back_is_known(studio):
    assert studio.moving == "loop" and studio.status()["moving"] == "loop"
    studio.stay()
    assert studio.show_order == "one" and not studio.notes, "it stayed already, so there is nothing to tell"
    studio.apply({"show_order": "shuffle"})
    studio.stay()
    assert (studio.show_order, studio.moving, studio.notes) == ("one", "shuffle", 1)
