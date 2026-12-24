"""Every scene has what it needs, and what is shipped is complete."""

from fnmatch import fnmatch
import json
from pathlib import Path
import re
import tomllib

import cv2
import numpy as np
from PIL import Image
import pytest

from motion_studio.app import catalog
from motion_studio.gfx import ASSETS_DIR
from motion_studio.letters import plain
from motion_studio.scenes import CATEGORIES, SCENES

PACKAGE = ASSETS_DIR.parent
SOURCES = "\n".join(path.read_text(encoding="utf-8") for path in PACKAGE.rglob("*.py"))
LETTERS = json.loads((ASSETS_DIR / "fonts" / "letters.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("cls", SCENES.values(), ids=SCENES)
def test_scene_describes_itself(cls):
    assert re.fullmatch(r"[a-z_]+", cls.id)
    assert cls.name and 20 < len(cls.description) < 220 and cls.category in CATEGORIES
    assert len(cls.accent) == 3 and all(0 <= c <= 255 for c in cls.accent)
    assert not cls.music or (ASSETS_DIR / "audio" / f"music_{cls.music}.ogg").exists()
    with Image.open(ASSETS_DIR / "cards" / f"{cls.id}.jpg") as card:
        assert card.size == (480, 270)


def test_catalog_is_complete_and_unique():
    entries = catalog()
    assert len({entry["name"] for entry in entries}) == len(entries) == len(SCENES)
    assert {entry["category"] for entry in entries} == set(CATEGORIES)
    assert {path.stem for path in (ASSETS_DIR / "cards").glob("*.jpg")} == set(SCENES), "cards without a scene"
    json.dumps(entries)


def test_backdrops_match_the_screen_and_none_is_left_over():
    for path in (ASSETS_DIR / "bg").glob("*.jpg"):
        with Image.open(path) as picture:
            assert picture.width / picture.height == pytest.approx(16 / 9, rel=0.01) or path.stem.startswith("card_"), path.name
        assert f'"{path.stem}"' in SOURCES or path.stem.startswith("card_"), f"{path.name} is not used"


@pytest.mark.parametrize("name", [path.stem for path in sorted((ASSETS_DIR / "sheets").glob("*.png"))])
def test_sheet_cells_are_separate(name):
    """A cell that touches its border would show a cut edge, or a piece of its neighbor."""
    layout = json.loads((ASSETS_DIR / "sheets.json").read_text(encoding="utf-8"))[name]
    alpha = cv2.imread(str(ASSETS_DIR / "sheets" / f"{name}.png"), cv2.IMREAD_UNCHANGED)[:, :, 3]
    columns, rows = layout["columns"], layout["rows"]
    assert alpha.shape[1] % columns == 0 and alpha.shape[0] % rows == 0 and len(layout["fill"]) == columns * rows
    cells = alpha.reshape(rows, alpha.shape[0] // rows, columns, alpha.shape[1] // columns).transpose(0, 2, 1, 3).reshape(columns * rows, -1, alpha.shape[1] // columns)
    for number, (cell, fill) in enumerate(zip(cells, layout["fill"], strict=True)):
        border = np.concatenate((cell[0], cell[-1], cell[:, 0], cell[:, -1]))
        assert border.max() <= 24, f"cell {number}"
        yy, xx = np.nonzero(cell > 10)
        half_h, half_w = cell.shape[0] / 2, cell.shape[1] / 2
        assert np.abs(xx + 0.5 - half_w).max() / half_w <= fill[0] + 0.03 and np.abs(yy + 0.5 - half_h).max() / half_h <= fill[1] + 0.03, f"cell {number}"


def test_sounds_that_are_named_exist():
    names = set(re.findall(r'sound\.play\("(\w+)"', SOURCES)) | {f"chime_{i}" for i in range(8)} | {f"note_{i}" for i in range(10)}
    assert len(names) > 40
    assert not {name for name in names if not (ASSETS_DIR / "audio" / f"{name}.ogg").exists()}


def test_letters_cover_everything_that_scenes_say():
    said = "".join(cls.name + cls.hint for cls in SCENES.values()) + "0123456789:+-×°'!?%"
    for size, entry in LETTERS["sizes"].items():
        missing = {c for c in said if c not in entry["letters"]}
        assert not missing, (size, missing)
    letters = next(iter(LETTERS["sizes"].values()))["letters"]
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
