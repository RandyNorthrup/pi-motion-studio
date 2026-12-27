"""The scripts of the page. They share one space for names, so none may take a name of another."""

from collections import defaultdict
from pathlib import Path
import re

WEB = Path(__file__).resolve().parent.parent / "motion_studio" / "web"
MADE = re.compile(r"^(?:async )?(?:function\*?|class|const|let|var) ([^\n]*)", re.MULTILINE)


def names(text):
    """What a script makes at its outermost level."""
    for line in MADE.findall(text):
        if line[0] in "{[":     # taken apart
            yield from re.findall(r"[\w$]+", re.split(r"[}\]]", line)[0])
        else:
            depth, parts = 0, [""]
            for c in line:      # several in one line are divided by commas that are in no brackets
                depth += (c in "([{") - (c in ")]}")
                if c == "," and depth == 0:
                    parts.append("")
                else:
                    parts[-1] += c
            yield from (found[1] for part in parts if (found := re.match(r"\s*([\w$]+)\s*(?:[=(;{]|extends|$)", part)))


def test_no_script_takes_a_name_of_another():
    made = defaultdict(set)
    for path in WEB.glob("*.js"):
        for name in names(path.read_text(encoding="utf-8")):
            made[name].add(path.name)
    assert {"change", "choose", "Hands", "canvas", "gestures", "status"} <= made.keys()
    assert {name: where for name, where in made.items() if len(where) > 1} == {}


def test_no_style_sheet_dresses_what_belongs_to_another():
    """All of them are on the page at the same time, so the mixer once stood the timeline of the setlists on its end."""
    made = defaultdict(set)
    for path in WEB.glob("*.css"):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
        for chosen in re.findall(r"([^{}]+)\{", text):
            for name in re.findall(r"(?:^|,)\s*\.([\w-]+)\s*(?=,|$)", chosen.strip()):
                made[name].add(path.name)
    assert {"strip", "desk-strip", "panel"} <= made.keys()
    assert {name: where for name, where in made.items() if len(where) > 1} == {}


def test_every_script_and_style_is_served_and_used():
    from motion_studio.web.server import PAGES

    page = (WEB / "index.html").read_text(encoding="utf-8")
    for path in [*WEB.glob("*.js"), *WEB.glob("*.css")]:
        assert f"/{path.name}" in PAGES and f'"/{path.name}"' in page, path.name


def test_the_help_names_nothing_that_is_not_in_the_page():
    page, help_ = ((WEB / name).read_text(encoding="utf-8") for name in ("index.html", "help.js"))
    ids, settings = set(re.findall(r'\bid="([\w-]+)"', page)), set(re.findall(r'\bdata-setting="([\w-]+)"', page))
    parts = re.findall(r'\["[^"]+", "([^"]+)", "', help_)
    assert len(parts) > 40
    for part in parts:
        assert set(re.findall(r"#([\w-]+)", part)) <= ids and set(re.findall(r"data-setting=([\w-]+)", part)) <= settings, part


def test_every_part_that_the_scripts_ask_for_is_in_the_page():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    there = set(re.findall(r'\bid="([\w-]+)"', page))
    for path in WEB.glob("*.js"):
        asked = set(re.findall(r'\$\("([\w-]+)"\)', path.read_text(encoding="utf-8")))
        assert asked <= there | {"map-scene"}, path.name
