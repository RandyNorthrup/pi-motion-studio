"""The layout for TouchOSC: as valid as that can be told without the app, and complete."""

import xml.etree.ElementTree as ElementTree
import zlib

import pytest

from motion_studio.lightshow import touchosc
from motion_studio.lightshow.osc import Osc
from standin import Parameter, table

# What the app itself writes for each kind of control, from the examples of github.com/rickprice/touch-osc-utilities-rs.
COMMON = {"background", "color", "cornerRadius", "frame", "grabFocus", "interactive", "locked", "orientation", "outline", "outlineStyle", "pointerPriority", "shape", "visible"}
PROPERTIES = {
    "GROUP": COMMON, "BOX": COMMON, "BUTTON": COMMON | {"buttonType", "press", "release", "valuePosition"},
    "LABEL": COMMON | {"font", "textAlignH", "textAlignV", "textClip", "textColor", "textLength", "textSize"},
    "FADER": COMMON | {"bar", "barDisplay", "cursor", "cursorDisplay", "grid", "gridColor", "gridSteps", "response", "responseFactor"},
    "XY": COMMON | {"cursor", "cursorDisplay", "gridColor", "gridStepsX", "gridStepsY", "gridX", "gridY", "lines", "linesDisplay", "lockX", "lockY", "response", "responseFactor"},
    "PAGER": COMMON | {"name", "tabLabels", "tabbar", "tabbarDoubleTap", "tabbarSize", "textSizeOff", "textSizeOn"},
}
PAGE = {"name", "tabColorOff", "tabColorOn", "tabLabel", "textColorOff", "textColorOn"}
VALUES = {"GROUP": {"touch"}, "BOX": {"touch"}, "BUTTON": {"x", "touch"}, "FADER": {"x", "touch"}, "LABEL": {"text", "touch"}, "XY": {"x", "y", "touch"}, "PAGER": {"page", "touch"}}
KINDS = {"background": "b", "color": "c", "frame": "r", "cornerRadius": "f", "textSize": "i", "tabLabel": "s", "name": "s", "gridX": "b", "textColor": "c", "press": "b"}


def read(data):
    assert data[:1] == b"\x78"      # a plain zlib stream
    raw = zlib.decompress(data)
    assert raw.startswith(b"<?xml version='1.0' encoding='UTF-8'?><lexml version='5'><node ")
    root = ElementTree.fromstring(raw)  # noqa: S314 (made here)
    assert [part.tag for part in root] == ["node"]
    return root[0]


def properties(node):
    return {part.find("key").text: part for part in node.find("properties")}


def frame(node):
    return [float(part.text) for part in properties(node)["frame"].find("value")]


def addresses(node):
    return [(osc.find("path/partial/value").text, osc) for osc in node.findall("messages/osc")]


@pytest.fixture(params=["tablet", "phone"])
def phone(request):
    return request.param == "phone"


@pytest.fixture
def registry():
    return table(layers=8)[0]


def test_the_file_has_the_structure_of_those_of_the_app(registry, phone):
    root = read(touchosc.layout(registry, phone=phone))
    numbers = [node.get("ID") for node in root.iter("node")]
    assert len(set(numbers)) == len(numbers)
    for node in root.iter("node"):
        kind, found = node.get("type"), properties(node)
        assert [part.tag for part in node] == [tag for tag in ("properties", "values", "messages", "children") if node.find(tag) is not None]
        assert set(found) - PAGE == PROPERTIES[kind] - {"name"}
        assert list(found) == sorted(found)
        assert all(found[name].get("type") == kind_of for name, kind_of in KINDS.items() if name in found)
        assert {part.find("key").text for part in node.find("values")} == VALUES[kind]
        for _, osc in addresses(node):
            assert [part.tag for part in osc] == ["enabled", "send", "receive", "feedback", "noDuplicates", "connections", "triggers", "path", "arguments"]


def test_everything_lies_inside_and_pages_have_names(registry, phone):
    root = read(touchosc.layout(registry, phone=phone))
    pager = root.find("children/node")
    pages = list(pager.find("children"))
    assert pager.get("type") == "PAGER"
    assert [properties(page)["tabLabel"].find("value").text for page in pages] == ["Show", "Layers", "Zones", "Setlist", "Sync"][:len(pages)]

    def look(node):
        _, _, wide, high = frame(node)
        for child in node.findall("children/node"):
            x, y, w, h = frame(child)
            assert w > 10 and h > 10 and x >= -0.01 and y >= -0.01 and x + w <= wide + 0.01 and y + h <= high + 0.01
            look(child)
    look(root)


def test_controls_do_not_cover_each_other(registry, phone):
    for page in read(touchosc.layout(registry, phone=phone)).find("children/node/children"):
        things = [frame(node) for node in page.find("children") if node.get("type") in ("BUTTON", "FADER", "XY")]
        for number, (x, y, w, h) in enumerate(things):
            for a, b, c, d in things[:number]:
                assert x + w <= a + 0.01 or a + c <= x + 0.01 or y + h <= b + 0.01 or b + d <= y + 0.01


def test_every_address_exists_and_every_parameter_has_a_control(registry, phone):
    """The server has to understand what the layout sends, and to send what the layout shows."""
    server = Osc(None, registry, None)
    root = read(touchosc.layout(registry, phone=phone))
    sent, heard = set(), set()
    for node in root.iter("node"):
        for address, osc in addresses(node):
            if osc.find("send").text == "1":
                sent.add(address)
                meant = [parameter.path for parameter, _ in server._meant(address, [1.0])]
                assert len(meant) == 1 and address.startswith(meant[0])
            if osc.find("receive").text == "1":
                heard.add(address)
    paths = {parameter.path for parameter in registry}
    texts = {f"{path}/{what}" for path in paths for what in ("label", "text")}
    options = {f"{parameter.path}/{choice}" for parameter in registry for choice in parameter.choices}
    assert heard <= paths | texts | options | {"/show/visual"}
    missing = {path for path in paths if path not in sent and not any(address.startswith(f"{path}/") for address in sent)}
    assert missing == {path for path in paths if path.endswith(("/entry", "/soft"))}


def test_ranges_are_those_of_the_parameters(registry):
    for node in read(touchosc.layout(registry)).iter("node"):
        for address, osc in addresses(node):
            if address == "/show/seconds":
                argument = osc.find("arguments/partial")
                assert (argument.find("scaleMin").text, argument.find("scaleMax").text, argument.find("conversion").text) == ("5", "600", "INTEGER")
                assert float(node.find("values/value/default").text) == pytest.approx(25 / 595, rel=1e-3)
                return
    pytest.fail("there is no fader for the time")


def test_a_small_table_gives_a_small_layout_and_new_parameters_appear():
    root = read(touchosc.layout([Parameter("/show/next", "trigger", "Next", lambda: None, print), Parameter("/new/<thing>]]>", "float", "A & B ]]>", lambda: 0.5, print)]))
    pages = list(root.find("children/node/children"))
    assert [properties(page)["tabLabel"].find("value").text for page in pages] == ["Show", "More"]
    assert any(address.startswith("/new/<thing>") for node in pages[1].iter("node") for address, _ in addresses(node))


def test_the_same_table_gives_the_same_file(registry):
    assert touchosc.layout(registry) == touchosc.layout(registry)
