"""What is shipped is complete."""

import ast
from fnmatch import fnmatch
import json
from pathlib import Path
import tomllib

from motion_studio.gfx import ASSETS_DIR
from motion_studio.letters import plain

PACKAGE = ASSETS_DIR.parent
LETTERS = json.loads((ASSETS_DIR / "fonts" / "letters.json").read_text(encoding="utf-8"))


def test_letters_cover_everything_that_the_studio_says():
    said = {c for path in (PACKAGE / "lightshow" / "desk.py", PACKAGE / "lightshow" / "ears.py", PACKAGE / "lightshow" / "show.py", PACKAGE / "overlays.py")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.Constant) and isinstance(node.value, str)
            for c in node.value if c.isprintable()}
    for size, letters in LETTERS["sizes"].items():
        assert not said - letters.keys(), size
    letters = next(iter(LETTERS["sizes"].values()))
    assert plain("ế", letters) in "eê" and plain("漢", letters) == "?"


def test_everything_needed_at_run_time_is_packaged():
    patterns = tomllib.loads((PACKAGE.parent / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["motion_studio"]
    files = [path.relative_to(PACKAGE).as_posix() for folder in ("assets", "web", "lightshow") for path in (PACKAGE / folder).rglob("*")
             if path.is_file() and path.suffix not in (".py", ".pyc")]
    assert not [file for file in files if not any(fnmatch(file, pattern) for pattern in patterns)]
    assert not [pattern for pattern in patterns if not any(fnmatch(file, pattern) for file in files)], "patterns without a file"


def test_scripts_are_in_unix_format():
    for path in (Path(PACKAGE).parent / "scripts").glob("*"):
        if path.suffix in (".sh", ".service"):
            assert b"\r" not in path.read_bytes(), path.name
