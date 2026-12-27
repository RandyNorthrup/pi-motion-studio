"""What several fingers do. The projection and the page have code of their own for it, and both get the same examples."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from motion_studio.lightshow.gestures import Hands, carried, change

HERE = Path(__file__).parent
EXAMPLES = json.loads((HERE / "gestures.json").read_text(encoding="utf-8"))


def name(grip):
    return " ".join((grip.kind + (str(grip.place) if grip.place >= 0 else ""), grip.zone or "-", *map(str, grip.fingers)))


def play(example):
    """Go through the steps with the code of the projection."""
    hands, found = Hands(), []
    for step in example["steps"]:
        tapped = grip = None
        if "down" in step:
            hands.down(step["down"], step["at"], step.get("now", 0), **{key: step[key] for key in ("zone", "zones", "corner", "stop", "chosen") if key in step})
        elif "move" in step:
            hands.move(step["move"], step["at"], example.get("slack", 0))
        else:
            _, tapped = hands.up(step["up"])
        if "places" in step:
            grip = hands.grips[0]
        how = grip and hands.change(grip)
        found.append({"grips": [name(each) for each in hands.grips], "tapped": tapped, "places": grip and (carried(how, step["places"]) if how else step["places"])})
    return found


@pytest.fixture(scope="module")
def page():
    """The same with the code of the page."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("there is no Node.js")
    return json.loads(subprocess.run([node, str(HERE / "gestures.cjs")], capture_output=True, text=True, check=True, timeout=60).stdout)  # noqa: S603


def near(places, wanted):
    return len(places) == len(wanted) and all(place == pytest.approx(want, abs=1e-5) for place, want in zip(places, wanted, strict=True))


def check_change(example, places, turn):
    assert near(places, example["then"]), example["name"]
    assert turn == pytest.approx(example.get("turn", turn), abs=1e-5), example["name"]


def check_steps(example, found):
    for number, (step, one) in enumerate(zip(example["steps"], found, strict=True)):
        where = f"{example['name']}, step {number + 1}"
        assert one["grips"] == step.get("grips", one["grips"]), where
        assert one["tapped"] == step.get("tapped", one["tapped"]), where
        assert "then" not in step or near(one["places"], step["then"]), where


@pytest.mark.parametrize("example", EXAMPLES["changes"], ids=lambda example: example["name"])
def test_fingers_move_turn_and_size(example):
    how = change(example["before"], example["now"], **example.get("limits", {}))
    check_change(example, carried(how, example["places"]), how[-1])


@pytest.mark.parametrize("example", EXAMPLES["hands"], ids=lambda example: example["name"])
def test_each_finger_gets_what_it_means(example):
    check_steps(example, play(example))


def test_the_page_calculates_the_same(page):
    for example, found in zip(EXAMPLES["changes"], page["changes"], strict=True):
        check_change(example, found["places"], found["turn"])


def test_the_page_gives_the_same_to_each_finger(page):
    for example, found in zip(EXAMPLES["hands"], page["hands"], strict=True):
        check_steps(example, found)
        assert [one["grips"] for one in found] == [one["grips"] for one in play(example)], example["name"]


def test_from_the_first_finger_to_the_last_is_one_step_for_undo():
    hands = Hands()
    hands.down(1, (0, 0), zone="z1", zones=("z1",))
    hands.down(2, (50, 0), zone="z1", zones=("z1",))
    hands.up(1)
    hands.down(3, (90, 0), zone="z1", zones=("z1",))
    assert hands.rounds == 1
    hands.up(2)
    hands.up(3)
    hands.down(1, (0, 0), zone="z1", zones=("z1",))
    assert hands.rounds == 2
