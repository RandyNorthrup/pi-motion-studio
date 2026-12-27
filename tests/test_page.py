"""The scripts of the page. They share one space for names, so none may take a name of another."""

from collections import defaultdict
import gzip
from pathlib import Path
import re

from motion_studio.web.pack import Pack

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
    pack = Pack(WEB)
    page = pack.get("/")[0].decode()
    (style,), (script,) = re.findall(r'href="(/all-\w+\.css)"', page), re.findall(r'src="(/all-\w+\.js)"', page)
    assert page.count("<script") == page.count('rel="stylesheet"') == 1, "one file each, so that nobody ever gets a part of the page"
    for path in [*WEB.glob("*.js"), *WEB.glob("*.css")]:
        data, packed, _kind, _cache = pack.get(style if path.suffix == ".css" else script)
        assert path.read_bytes() in data and gzip.decompress(packed) == data, path.name


def test_a_browser_keeps_the_files_until_one_of_them_changes(tmp_path):
    for name, text in ("index.html", '<link rel="stylesheet" href="/a.css">\n<b></b>\n<script src="/a.js"></script>\n<script src="/b.js"></script>\n'), ("a.css", "b {}"), ("a.js", "1;"), ("b.js", "2;"):
        (tmp_path / name).write_text(text, encoding="utf-8")
    pack = Pack(tmp_path)
    script, style = re.findall(r'"(/all-[^"]+)"', pack.get("/")[0].decode())[::-1]
    assert pack.get(script)[0] == b"1;\n2;" and "immutable" in pack.get(script)[3] and pack.get("/")[3] == "no-cache"
    (tmp_path / "b.js").write_text("three;", encoding="utf-8")
    fresh, same = re.findall(r'"(/all-[^"]+)"', pack.get("/")[0].decode())[::-1]
    assert fresh != script and same == style
    assert pack.get(script)[0] == b"1;\nthree;" and pack.get(script)[3] == "no-store", "a page from before an update gets what is there now"
    assert pack.get("/a.js") is None and pack.get("/all-../a.js") is None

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
