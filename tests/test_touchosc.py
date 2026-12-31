"""The layouts for TouchOSC: as valid as that can be told without the app, complete, and readable on a dark stage."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ElementTree
import zlib

import pytest

from motion_studio.lightshow import board, tablets, touchosc
from motion_studio.lightshow.effects import KNOBS, MOST, Effect
from motion_studio.lightshow.mapping import MOST_POINTS, Content, Layer, Mapping
from motion_studio.lightshow.osc import ALIVE, ASK, HELLO, Osc
from motion_studio.lightshow.sync.hub import Sync

# What the app itself writes for each kind of control.
COMMON = {
    "background", "color", "cornerRadius", "frame", "grabFocus", "interactive", "locked", "name", "orientation", "outline", "outlineStyle", "pointerPriority", "script", "shape", "tag", "visible",
}
WORDS = COMMON | {"font", "textAlignH", "textAlignV", "textClip", "textColor", "textSize"}
PROPERTIES = {
    "GROUP": COMMON | {"tabColorOff", "tabColorOn", "tabLabel", "textColorOff", "textColorOn"}, "BOX": COMMON,
    "BUTTON": COMMON | {"buttonType", "press", "release", "valuePosition"}, "LABEL": WORDS | {"textLength"}, "TEXT": WORDS | {"textWrap"},
    "FADER": COMMON | {"bar", "barDisplay", "centered", "cursor", "cursorDisplay", "grid", "gridColor", "gridSteps", "response", "responseFactor"},
    "XY": COMMON | {"cursor", "cursorDisplay", "gridColor", "gridStepsX", "gridStepsY", "gridX", "gridY", "lines", "linesDisplay", "lockX", "lockY", "response", "responseFactor"},
    "PAGER": COMMON | {"tabLabels", "tabbar", "tabbarDoubleTap", "tabbarSize", "textSizeOff", "textSizeOn"},
}
VALUES = {
    "GROUP": {"touch"}, "BOX": {"touch"}, "BUTTON": {"x", "touch"}, "FADER": {"x", "touch"}, "LABEL": {"text", "touch"}, "TEXT": {"text", "touch"}, "XY": {"x", "y", "touch"}, "PAGER": {"page", "touch"},
}
KINDS = {"background": "b", "color": "c", "frame": "r", "cornerRadius": "f", "textSize": "i", "tabLabel": "s", "name": "s", "script": "s", "gridX": "b", "textColor": "c", "press": "b", "centered": "b"}
TOUCHED = "BUTTON", "FADER", "XY"

# What is not on the layout, and why.
LEFT_OUT = {
    r"/show/favorite": "a layout of an older version uses it, the new one has /show/liked, which shows its state",
    r"/show/play|/layer/\d/(play|setlist|show)": "the script sends these",
    r"/layer/\d/blend": "one button goes through the kinds with /layer/n/blend/next",
    r"/layer/\d/entry": "going to any entry needs the names of the entries, which the controls show",
    r"/zone/\d+/soft": "edges are set up before the show",
    r"/zone/\d+/moves": "paths are set up before the show, and a zone without one has nothing to stop",
    r"/show/number": "a fader through all numbers would be no use. Other programs type them",
    r"/sound/auto|/sound/\d/(picture|speaker|mute)|/sound/out/\d/mute": "layouts and surfaces for the mixer before this one use them. Now there is one choice and one switch",
    r"/sound/\d/(gain|low_cut|bass|middle|middle_at|treble|pan|side|even|gate|voice)|/sound/out/\d/(side|late)": "tone, sides and delays are set up before the show, at the mixer in the controls",
    r"/ready/(show|undo)": "a ready show is chosen by its picture. During the show, a wrong touch must not take away everything",
}


@pytest.fixture(params=["tablet", "phone"])
def size(request):
    return request.param


@pytest.fixture
def studio(studio):
    studio.sync = Sync(studio, network=False)
    yield studio
    studio.sync.close()


@pytest.fixture
def root(studio, size):
    return read(touchosc.layout(studio.parameters, phone=size == "phone"))


def read(data):
    assert data[:1] == b"\x78"      # a plain zlib stream
    raw = zlib.decompress(data)
    assert raw.startswith(b"<?xml version='1.0' encoding='UTF-8'?><lexml version='5'><node ")
    root = ElementTree.fromstring(raw)  # noqa: S314 (made here)
    assert [part.tag for part in root] == ["node"]
    return root[0]


def properties(node):
    return {part.find("key").text: part for part in node.find("properties")}


def written(node, name, usual=""):
    found = properties(node).get(name)
    return usual if found is None else found.find("value").text or ""


def start(node, name):
    return next(value.find("default").text or "" for value in node.findall("values/value") if value.find("key").text == name)


def frame(node):
    return [float(part.text) for part in properties(node)["frame"].find("value")]


def color(node, name="color"):
    return [float(part.text) for part in properties(node)[name].find("value")]


def addresses(node):
    return [(osc.find("path/partial/value").text, osc) for osc in node.findall("messages/osc")]


def inside(node):
    return node.findall("children/node")


def pages(node, trail=()):
    """[(names of the tabs, page)] of a layout, also of the pages within pages."""
    for child in inside(node):
        if child.get("type") == "PAGER":
            for page in inside(child):
                here = (*trail, written(page, "tabLabel"))
                yield here, page
                yield from pages(page, here)
        else:
            yield from pages(child, trail)


def flat(node, x=0.0, y=0.0):
    """Everything on one page, with places on the page: (node, x, y, width, height). Pages within the page are left out."""
    for child in inside(node):
        a, b, wide, high = frame(child)
        yield child, x + a, y + b, wide, high
        if child.get("type") != "PAGER":
            yield from flat(child, x + a, y + b)


def test_the_file_has_the_structure_of_those_of_the_app(root):
    numbers = [node.get("ID") for node in root.iter("node")]
    assert len(set(numbers)) == len(numbers)
    for node in root.iter("node"):
        kind, found = node.get("type"), properties(node)
        assert [part.tag for part in node] == [tag for tag in ("properties", "values", "messages", "children") if node.find(tag) is not None]
        assert set(found) <= PROPERTIES[kind], "the app would leave these out"
        assert list(found) == sorted(found)
        assert all(found[name].get("type") == kind_of for name, kind_of in KINDS.items() if name in found)
        assert {part.find("key").text for part in node.find("values")} == VALUES[kind]
        for _, osc in addresses(node):
            assert [part.tag for part in osc] == ["enabled", "send", "receive", "feedback", "noDuplicates", "connections", "triggers", "path", "arguments"]


def test_pages(root, size):
    names = ["/".join(trail) for trail, _ in pages(root)]
    if size == "tablet":
        assert [name for name in names if "/" not in name] == ["Show", "Visuals", "Layers", "Effects", "Zones", "Setlists", "Beat", "Sound"]
    else:
        assert [name for name in names if "/" not in name] == ["Show", "Hands", "Visuals", "Layers", "FX", "Zones", "Sets", "Sound"]
    assert len(set(names)) == len(names)


def test_everything_lies_inside_and_nothing_covers_anything_else(root):
    def look(node):
        _, _, wide, high = frame(node)
        for child in inside(node):
            x, y, w, h = frame(child)
            assert w > 4 and h > 4 and x >= -0.01 and y >= -0.01 and x + w <= wide + 0.01 and y + h <= high + 0.01
            look(child)
    look(root)
    for trail, page in [((), root), *pages(root)]:
        # These are only there while nothing else is.
        hidden = {id(one) for part in page.iter("node") if written(part, "name") in ("offline", "for the show", "no zone") or "/favorite/hint" in dict(addresses(part)) for one in part.iter("node")}
        things = [(node, box) for node, *box in flat(page) if id(node) not in hidden]
        for kinds in TOUCHED, ("LABEL", "TEXT"):
            places = [box for node, box in things if node.get("type") in kinds]
            for number, (x, y, w, h) in enumerate(places):
                for a, b, c, d in places[:number]:
                    assert x + w <= a + 0.01 or a + c <= x + 0.01 or y + h <= b + 0.01 or b + d <= y + 0.01, trail


def test_the_corner_with_the_menu_of_the_app_stays_free(root):
    wide = frame(root)[2]
    for node, x, y, w, _ in flat(root):
        if written(node, "name") != "offline" and node.get("type") in TOUCHED:
            assert y >= 48 or x + w <= wide - 48 + 0.01


def test_fingers_and_eyes_find_everything(root, size):
    """In the dark, at arm's length, with a drink in the other hand."""
    small = 18 if size == "tablet" else 16
    for _, page in [((), root), *pages(root)]:
        for node, _, _, wide, high in flat(page):
            kind = node.get("type")
            if kind in ("LABEL", "TEXT"):
                assert int(written(node, "textSize")) >= small and high >= int(written(node, "textSize")) * 1.2
            elif kind == "PAGER":
                assert int(written(node, "textSizeOff")) >= small and int(written(node, "tabbarSize")) >= 46
            elif kind in TOUCHED and written(node, "interactive", "1") == "1":
                assert wide >= 40 and high >= 40


def luminance(rgb):
    return sum(part * (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4) for part, value in zip((0.2126, 0.7152, 0.0722), rgb[:3], strict=True))


def contrast(one, other):
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_text_can_be_read_on_what_lies_below_it(root):
    checked = 0
    for _, page in [((), root), *pages(root)]:
        for group in page.iter("node"):
            below = []
            for node in inside(group):
                x, y, w, h = frame(node)
                if node.get("type") in ("BUTTON", "BOX") and written(node, "background", "1") == "1" and color(node)[3] > 0.9:
                    below.append((x, y, w, h, color(node)))
                elif node.get("type") in ("LABEL", "TEXT"):
                    for a, b, c, d, ground in below:
                        if a <= x + w / 2 <= a + c and b <= y + h / 2 <= b + d:
                            checked += 1
                            assert contrast(color(node, "textColor"), ground) >= 4.5, (written(node, "name"), start(node, "text"))
    assert checked > 100


def told(studio):
    """Every address that a studio with everything in it can tell."""
    paths = list(studio.parameters)
    return {
        *(parameter.path for parameter in paths), *(f"{parameter.path}/text" for parameter in paths if parameter.kind != "bool"), *(f"{parameter.path}/label" for parameter in paths if parameter.named),
        *(f"{parameter.path}/{choice}" for parameter in paths for choice in parameter.choices),
        *studio.sync._news(), *full(studio).quick(), *full(studio).slow(), *studio.board.effects(), *studio.board.mixer(), *studio.board.points(), tablets.CHOSEN,
    }


def full(studio):
    """The board of a studio that uses all places."""
    effects = tuple(Effect.read({"id": f"e{number}", "kind": "ripple"}) for number in range(MOST))      # it has as many knobs as there can be
    studio.plans.change(Mapping(tuple(Layer(f"l{number}", f"Layer {number}", effects=effects) for number in range(board.LAYERS)), studio.plans.mapping.zones, effects))
    return studio.board


def test_the_studio_understands_and_tells_every_address(studio, root):
    server = Osc(None, studio.parameters, None)
    known = told(studio)
    for node in root.iter("node"):
        for address, osc in addresses(node):
            if osc.find("send").text == "1":
                meant = [parameter.path for parameter, _ in server._meant(address, [1.0])]
                assert len(meant) == 1 and address.startswith(meant[0])
            if osc.find("receive").text == "1":
                assert address in known


def test_the_script_only_uses_addresses_that_exist(studio, root):
    script = written(root, "script")
    assert all(f"'{address}'" in script for address in (HELLO, ALIVE, ASK))
    paths = {parameter.path for parameter in studio.parameters}
    assert {"/show/play", "/layer/1/play", "/layer/1/setlist", "/layer/1/show"} <= paths
    # What the script shows and hides has to be there, once.
    names = [written(node, "name") for node in root.iter("node")]
    choices = [f"{kind} {number}" for kind, first, last in (("target", 0, board.LAYERS), ("favorite", 1, board.FAVORITES), ("setlist", 1, board.SETLISTS)) for number in range(first, last + 1)]
    wanted = ["offline", "gone", "ask", "for a layer", "for the show", "canvas", "no zone", "chosen zone", *choices]
    wanted += [f"{kind} {number}" for kind, last in (("corner", MOST_POINTS), ("dot", MOST_POINTS), ("zone", board.ZONES), ("name", board.ZONES)) for number in range(1, last + 1)]
    assert [names.count(name) for name in wanted] == [1] * len(wanted)
    kinds = re.findall(r"root:notify\('(\w+)', (-?\d+)\)", "\n".join(written(node, "script") for node in root.iter("node")))
    assert sorted(f"{kind} {number}" for kind, number in kinds if kind not in ("show", "zone")) == sorted(choices)
    assert [number for kind, number in kinds if kind == "zone"] == ["-1", "1"]


def test_every_parameter_is_there_or_left_out_for_a_reason(studio, root):
    sent = {address for node in root.iter("node") for address, osc in addresses(node) if osc.find("send").text == "1"}
    missing = {parameter.path for parameter in studio.parameters if parameter.path not in sent and not any(f"{parameter.path}/{choice}" in sent for choice in parameter.choices)}
    assert missing == {parameter.path for parameter in studio.parameters if any(re.fullmatch(pattern, parameter.path) for pattern in LEFT_OUT)}
    assert all(any(re.fullmatch(pattern, path) for path in missing) for pattern in LEFT_OUT)


def test_faders_have_the_range_of_their_parameters_and_show_the_state(studio, root):
    faders = 0
    for node in root.iter("node"):
        if node.get("type") != "FADER" or written(node, "interactive", "1") == "0":
            continue
        (address, osc), = addresses(node)
        parameter, argument = studio.parameters.get(address), osc.find("arguments/partial")
        assert (float(argument.find("scaleMin").text), float(argument.find("scaleMax").text)) == (parameter.low, parameter.high)
        assert argument.find("conversion").text == ("INTEGER" if parameter.kind == "int" else "FLOAT")
        # Hands go back to the middle by themselves. Everything else follows the studio.
        assert (osc.find("receive").text == "0") == address.startswith("/hand/")
        assert written(node, "response") == "1", "a touch must not make the light jump"
        faders += 1
    assert faders == 5 + 3 + board.LAYERS + board.ZONES + 2 + (board.LAYERS + 1) * MOST * (1 + KNOBS) + board.INPUTS + board.OUTPUTS + 1, "also the crossfader and its time, the effects, and the sound mixer"


def test_what_somebody_calls_things_never_gets_into_the_file(studio, size):
    """So one file fits every studio, and nobody passes on the names of their shows."""
    before = touchosc.layout(studio.parameters, phone=size == "phone")
    studio.plans.change(studio.plans.mapping.with_layer("l1", name="Secret", content=Content("color")))
    studio.apply({"show_seconds": 77, "show_order": "shuffle"})
    assert touchosc.layout(studio.parameters, phone=size == "phone") == before
    assert b"Secret" not in zlib.decompress(before)


def test_the_file_is_made_in_small_steps_and_only_once(studio, size, monkeypatch):
    monkeypatch.setattr(touchosc, "_made", {})
    steps, phone = [], size == "phone"
    whole = touchosc.layout(studio.parameters, phone=phone, rest=lambda: steps.append(time.perf_counter()))
    controls = zlib.decompress(whole).count(b"<node ")
    assert len(steps) > 2 * controls, "or else the picture would have to wait"
    made, real = [], touchosc.layout
    monkeypatch.setattr(touchosc, "layout", lambda *words, **more: made.append(more["phone"]) or real(*words, **more))
    with ThreadPoolExecutor(3) as phones:
        files = list(phones.map(lambda _: touchosc.kept(studio.parameters, phone=phone), range(3)))
    assert made == [phone] and files == [whole] * 3
    studio.parameters.get("/show/seconds").high = 400.0
    assert b"<scaleMax>400</scaleMax>" in zlib.decompress(touchosc.kept(studio.parameters, phone=phone)) and len(made) == 2, "the table has changed"
    assert touchosc.kept(studio.parameters, phone=not phone) != whole and len(made) == 3


def test_the_finished_files_are_up_to_date(studio, size):
    file = Path(__file__).parent.parent / "docs" / "touchosc" / f"Motion-Studio-{size}.tosc"
    # Compared without the compression, which differs between versions of Python.
    assert zlib.decompress(file.read_bytes()) == zlib.decompress(touchosc.layout(studio.parameters, phone=size == "phone")), "run python scripts/build_touchosc.py"
