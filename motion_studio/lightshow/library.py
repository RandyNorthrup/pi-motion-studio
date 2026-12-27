"""The collection of pictures for the light show, in one file.

``scripts/import_presets.py`` makes the file from MilkDrop presets on a PC. What
people like or never want to see again is kept in a second file beside it, so
that a new collection does not forget it. Without a collection the show has the
few pictures that come with the studio.
"""

from contextlib import closing
from dataclasses import dataclass, field
import hashlib
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import sqlite3
import threading
import zlib

import numpy as np
from PIL import Image

from . import presets
from .polite import polite
from .shaders import BLURS, NOISE, VOLUMES, K, Shader

log = logging.getLogger(__name__)

PATH = Path.home() / ".local" / "share" / "motion_studio" / "lightshow.db"
OWN = Path(__file__).resolve().parent.parent / "assets" / "lightshow"
STROBE = 3.0            # flashes in a second. More can cause seizures (WCAG 2.3.1).
POOLS = ("best", "all", "liked", "hidden")
PAGE = 60
_TABLE = """
CREATE TABLE pictures (id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, name TEXT NOT NULL, score REAL NOT NULL, flashes REAL NOT NULL);
CREATE TABLE files (id INTEGER PRIMARY KEY, code BLOB NOT NULL, shaders BLOB, source BLOB NOT NULL, thumb BLOB);
CREATE TABLE images (name TEXT PRIMARY KEY, width INTEGER NOT NULL, height INTEGER NOT NULL, file BLOB NOT NULL);
CREATE TABLE engine (version TEXT NOT NULL);
CREATE INDEX by_name ON pictures (name COLLATE NOCASE, id);
CREATE INDEX by_score ON pictures (score DESC, key, id, flashes);
"""
# Opinions are few and pictures are many, so everything starts with the opinions.
_MINE = """
CREATE TABLE IF NOT EXISTS mine.opinions (key TEXT PRIMARY KEY, liked INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0);
CREATE TEMP VIEW liked AS SELECT id FROM mine.opinions CROSS JOIN pictures USING (key) WHERE liked;
CREATE TEMP VIEW hidden AS SELECT id FROM mine.opinions CROSS JOIN pictures USING (key) WHERE hidden;
"""
_NUMBER = re.compile(r"(#?)\s*(\d{1,9})", re.ASCII)
_LIKED, _HIDDEN = "id IN (SELECT id FROM liked)", "id IN (SELECT id FROM hidden)"
_POOL = {"best": f"score >= 1 AND NOT {_HIDDEN}", "all": f"NOT {_HIDDEN}", "liked": f"{_LIKED} AND NOT {_HIDDEN}", "hidden": _HIDDEN}
_ORDER = "ORDER BY score DESC, key, id"      # many share the best score, and their keys mix them


def version(engine):
    """Changes whenever translated presets have to be translated again."""
    return hashlib.sha256(" ".join((*engine.names, "/", *engine.operations, "/", *K)).encode()).hexdigest()[:16]


def key(text):
    """The same for all copies of a preset, whatever they are called and however their numbers are written."""
    found = []
    for name, value in presets.values(text).items():
        if name == "frating" or name.startswith(("[", "milkdrop_preset", "psversion")):
            continue
        number = presets.NUMBER.fullmatch(value.strip())
        found.append(f"{name}={float(number.group(1)):g}" if number else f"{name}={''.join(value.split()).lower()}")
    return hashlib.sha256("\n".join(sorted(found)).encode("latin-1", "replace")).hexdigest()[:24]


@dataclass(frozen=True)
class Entry:
    """What the importer found out about a preset."""

    name: str
    source: str
    preset: presets.Preset
    thumb: bytes | None = None
    score: float = 1.0      # 1 or more: among the best
    flashes: float = 0.0    # in the worst second
    images: dict = field(default_factory=dict)  # name that its shaders use: name of the image in the collection


@dataclass(frozen=True)
class Picture:
    id: int
    key: str
    name: str
    data: bytes
    warp: Shader | None = None
    comp: Shader | None = None
    images: dict = field(default_factory=dict)  # name: pixels, for the shaders
    thumb: np.ndarray | None = None             # how it once looked

    @property
    def cost(self):
        """How much the graphics chip has to calculate for every point of the picture."""
        return sum(shader.cost for shader in (self.warp, self.comp) if shader)


def _pack(preset, images):
    """The shaders of a preset as bytes, or None."""
    if not preset.warp and not preset.comp:
        return None
    parts = {name: [shader.code, shader.textures, shader.turns, shader.cost] for name, shader in (("warp", preset.warp), ("comp", preset.comp)) if shader}
    return zlib.compress(json.dumps({**parts, "images": images}).encode(), 9)


def unpack(packed):
    """The shaders and the names of the images from what ``_pack`` has made: ({"warp": ..., "comp": ...}, images)."""
    parts = json.loads(zlib.decompress(packed)) if packed else {}
    images = parts.pop("images", {})
    return {kind: Shader(code, tuple(textures), tuple(turns), cost) for kind, (code, textures, turns, cost) in parts.items()}, images


def create(path, engine):
    """An empty collection. Returns its database."""
    base = sqlite3.connect(path, uri=True, check_same_thread=False)
    base.executescript(_TABLE)
    base.execute("INSERT INTO engine VALUES (?)", (version(engine),))
    return base


def add_image(base, name, width, height, file):
    """Put an image for shaders into a collection. ``width`` and ``height`` are what the shaders believe."""
    base.execute("INSERT OR IGNORE INTO images VALUES (?, ?, ?, ?)", (name, width, height, file))


def add(base, entry):
    """Put a preset into a collection, unless it already has the same one. Returns whether it is new."""
    done = base.execute("INSERT OR IGNORE INTO pictures (key, name, score, flashes) VALUES (?, ?, ?, ?)",
                        (key(entry.source), entry.name, entry.score, entry.flashes))
    if done.rowcount != 1:
        return False
    base.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?)", (
        done.lastrowid, zlib.compress(entry.preset.data, 9), _pack(entry.preset, entry.images),
        zlib.compress(entry.source.encode("latin-1", "replace"), 9), entry.thumb))
    return True


def _opened(file):
    """The pixels of an image file, or None if there is none or if it is damaged."""
    try:
        return np.asarray(Image.open(BytesIO(file or b"")).convert("RGB"))
    except OSError:
        return None


class Library:
    """May be used by several threads."""

    def __init__(self, engine, path=None):
        self._engine, self._lock = engine, threading.Lock()
        path = Path(path or PATH).resolve()
        self.own = not path.is_file()
        if self.own:
            self._base = create(":memory:", engine)
            for file in sorted(OWN.glob("*.milk")):
                source, picture = file.read_text(encoding="latin-1"), file.with_suffix(".jpg")
                preset = presets.translate(source, engine.names, engine.operations)
                add(self._base, Entry(file.stem, source, preset, picture.read_bytes() if picture.is_file() else None))
        else:
            self._base = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        self._fresh = self._base.execute("SELECT version FROM engine").fetchone()[0] == version(engine)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._base.execute("ATTACH ? AS mine", (f"{path.with_name(path.stem + '-mine.db').as_uri()}?mode=rwc",))
        self._base.executescript(_MINE)
        self.liked = self._all_liked()
        self.changes = 0        # goes up with every opinion

    def _all_liked(self):
        """The numbers of the liked pictures. The display loop looks here, because it must not wait for the lock."""
        return frozenset(number for number, in self._rows("id", _LIKED))

    def _rows(self, what, where="1", values=(), more="", files=False):
        joined = "JOIN files USING (id)" if files else ""
        query = f"SELECT {what} FROM pictures {joined} WHERE {where} {more}"  # noqa: S608  # nosec B608
        with self._lock, closing(self._base.execute(query, values)) as rows:
            return rows.fetchall()

    def ids(self, pool="best", calm=True):
        """The numbers of all pictures that may be shown, in the order of the list."""
        return [row[0] for row in self._rows("id", _POOL[pool] + (" AND flashes <= ?" if calm else " AND ?"), (STROBE,), _ORDER)]

    def find(self, key):
        """The number of the picture with this key, or None."""
        rows = self._rows("id", "key = ?", (key,))
        return rows[0][0] if rows else None

    def name(self, number):
        """The name of a picture, without the rest of it. "" if there is none."""
        rows = self._rows("name", "id = ?", (number,))
        return polite(rows[0][0]) if rows else ""

    def search(self, text="", pool="all", page=0, size=PAGE):
        """One page of a list for the controls, and how many pictures the whole list has. Without a text, the best come first.

        A number finds the picture with this number first, and then those that have it in their name. After a "#" it only finds the picture.
        """
        words, asked = text.split()[:8], _NUMBER.fullmatch(text.strip())
        where = " AND ".join([_POOL[pool], *["name LIKE ? ESCAPE '\\'"] * len(words)])
        values = ["%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for word in words]
        order, number = "ORDER BY name COLLATE NOCASE, id" if words else _ORDER, int(asked[2]) if asked else 0
        if asked and asked[1]:
            where, values = f"{_POOL[pool]} AND id = ?", [number]
        elif asked:
            where, values, order = f"{_POOL[pool]} AND (id = ? OR name LIKE ?)", [number, f"%{asked[2]}%"], f"ORDER BY id <> {number}, name COLLATE NOCASE, id"
        count = self._rows("count(*)", where, values)[0][0]
        rows = self._rows(f"id, key, name, {_LIKED}, {_HIDDEN}, flashes", where, (*values, size, page * size),
                          order + " LIMIT ? OFFSET ?")
        return [{"id": i, "key": own, "name": polite(name), "liked": bool(liked), "hidden": bool(hidden), "strobe": flashes > STROBE}
                for i, own, name, liked, hidden, flashes in rows], count

    def favorites(self, most):
        """The first liked pictures, in the order in which somebody has chosen them, so that a new one moves none: [(number, key, name, whether it strobes)]."""
        query = f"SELECT id, key, name, flashes FROM mine.opinions CROSS JOIN pictures USING (key) WHERE {_POOL['liked']} ORDER BY opinions.rowid LIMIT ?"  # noqa: S608  # nosec B608
        with self._lock, closing(self._base.execute(query, (most,))) as rows:
            return [(number, key, polite(name), flashes > STROBE) for number, key, name, flashes in rows]

    def opinion(self, number):
        """Whether a picture is liked, and whether it is hidden. None if there is no such picture."""
        rows = self._rows(f"{_LIKED}, {_HIDDEN}", "id = ?", (number,))
        return tuple(map(bool, rows[0])) if rows else None

    def strobes(self, number):
        """Whether a picture flashes so often that it can cause seizures."""
        rows = self._rows("flashes", "id = ?", (number,))
        return bool(rows) and rows[0][0] > STROBE

    def judge(self, number, *, liked=None, hidden=None):
        """Remember what somebody thinks of a picture. Returns False if there is no such picture."""
        with self._lock:    # in one step, because somebody else may judge it at the same time
            done = self._base.execute(
                f"INSERT OR REPLACE INTO mine.opinions SELECT key, coalesce(?, {_LIKED}), coalesce(?, {_HIDDEN}) FROM pictures WHERE id = ?",  # noqa: S608  # nosec B608
                (liked, hidden, number))
            self._base.commit()
            if done.rowcount != 1:
                return False
            self.changes += 1
        self.liked = self._all_liked()
        return True

    def thumb(self, number):
        rows = self._rows("thumb", "id = ?", (number,), files=True)
        return rows[0][0] if rows else None

    def picture(self, number):
        """A picture, ready for the engine. None if there is no such picture."""
        rows = self._rows("key, name, code, shaders, source, thumb", "id = ?", (number,), files=True)
        if not rows:
            return None
        own, name, code, packed, source, thumb = rows[0]
        shaders, chosen = unpack(packed)
        if self._fresh:
            data, warp, comp = zlib.decompress(code), shaders.get("warp"), shaders.get("comp")
        else:
            # The collection is older than the engine.
            preset = presets.translate(zlib.decompress(source).decode("latin-1"), self._engine.names, self._engine.operations,
                                       lambda wanted: self._image(chosen.get(wanted, "")))
            data, warp, comp = preset.data, preset.warp, preset.comp
        wanted = {texture for shader in (warp, comp) if shader for texture in shader.textures} - {"main", *BLURS, *NOISE, *VOLUMES}
        return Picture(number, own, polite(name), data, warp, comp, {texture: self._pixels(texture) for texture in wanted}, _opened(thumb))

    def _image(self, name):
        """(name, width, height) of an image for shaders, or None."""
        with self._lock:
            return self._base.execute("SELECT name, width, height FROM images WHERE name = ?", (name,)).fetchone()

    def _pixels(self, name):
        with self._lock:
            row = self._base.execute("SELECT file FROM images WHERE name = ?", (name,)).fetchone()
        pixels = _opened(row[0]) if row else None
        return np.zeros((1, 1, 3), np.uint8) if pixels is None else pixels

    def close(self):
        with self._lock:
            self._base.close()
