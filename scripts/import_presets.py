#!/usr/bin/env python3
"""Make the picture collection for the light show from MilkDrop presets.

    python scripts/import_presets.py PRESETS.zip another/folder --pi motionstudio.local

Run it on a PC, because every preset is performed for a few seconds to find out
how it looks. With ``--pi`` the finished collection then goes to the Raspberry Pi.
To send a collection once more, name it instead of the presets:

    python scripts/import_presets.py lightshow.db --pi motionstudio.local

Images that presets use are looked for in the same archives and folders. Left
out are presets that need a stronger graphics chip, copies, broken ones, and
those that stay dark, white or still. Presets with strobing light are marked,
and the show skips them unless the admin wants them.

A large collection takes hours. If the program is stopped, the same command goes
on where it was.
"""

import argparse
from collections import Counter
import contextlib
import functools
import hashlib
from io import BytesIO
import multiprocessing as mp
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import traceback
import zipfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from motion_studio.engine.gl import GLError
from motion_studio.engine.render import Renderer, Texture
from motion_studio.lightshow import library, presets
from motion_studio.lightshow.canvas import MOST_AREA, Canvas, Effects
from motion_studio.lightshow.ears import Loudness, Music
from motion_studio.lightshow.eel import EelError
from motion_studio.lightshow.native import EngineError, engine
from motion_studio.lightshow.shaders import ShaderError

FPS, SECONDS, SIZE = 30, 10, (640, 360)     # of the performance
CALM_DOWN = 2                               # seconds at the beginning that do not count
THUMB = (256, 144)
MOST_WORK = 1_200_000                       # steps for a frame, about 35 ms on a Raspberry Pi 3
MOST_COST = 1600                            # of the shaders. More would run at less than 25 frames in a second even with the smallest picture.
BEST = 0.35                                 # share of the presets that are "the best"
CHUNK = 16
IMAGES = {".jpg", ".jpeg", ".png", ".bmp", ".dds", ".tga"}
IMAGE_SIDE = 512                            # longest side of an image for shaders
CHOICE = 300                                # images among which those presets choose that want any image
NOTHING = "nothing"                         # the image that stands for a missing one
LONG_RUN = re.compile(r"(\w)\1{4,}")           # many names end with dozens of zeros


# -- where presets come from ------------------------------------------------------
def sources(paths):
    """All presets and images as (path, name in the archive or folder)."""
    for path in paths:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
        elif Path(path).is_dir():
            names = [file.relative_to(path).as_posix() for file in Path(path).rglob("*") if file.is_file()]
        else:
            sys.exit(f"{path} is neither an archive nor a folder")
        yield from ((path, name) for name in names if Path(name).suffix.lower() in {".milk", *IMAGES})


class Reader:
    """Reads presets and images. ``images`` are the places of images by their short names."""

    def __init__(self, images):
        self.archives, self.images = {}, images
        self.any = sorted(images)[::max(1, len(images) // CHOICE)]
        self.image = functools.lru_cache(200)(self._image)

    def text(self, path, name):
        return self.data(path, name).decode("latin-1")

    def data(self, path, name):
        if Path(path).is_dir():
            data = (Path(path) / name).read_bytes()
        else:
            if path not in self.archives:
                self.archives[path] = zipfile.ZipFile(path)
            data = self.archives[path].read(name)
        return data

    def _image(self, name):
        """An image of the collection as (width, height, pixels). Width and height are those of the file."""
        if name != NOTHING:
            try:
                with Image.open(BytesIO(self.data(*self.images[name]))) as image:
                    width, height = image.size
                    # The Raspberry Pi wants powers of two.
                    small = [min(IMAGE_SIDE, 2 ** max(0, round(np.log2(side)))) for side in (width, height)]
                    return width, height, np.asarray(image.convert("RGB").resize(small, Image.Resampling.LANCZOS))
            except (OSError, ValueError, NotImplementedError, SyntaxError, Image.DecompressionBombError):
                pass  # a damaged file, or of a kind that nobody knows
        return 1, 1, np.zeros((1, 1, 3), np.uint8)

    def choose(self, wanted, key):
        """Which image a preset gets for the name of a texture. Names like rand03_sky mean any image that begins with sky."""
        name = wanted.lower()
        if name in self.images:
            return name
        if name[:4] == "rand" and name[4:6].isdigit() and name[6:7] in ("", "_"):
            fitting = [image for image in self.images if image.startswith(name[7:])] if name[7:] else self.any
            if fitting:
                return sorted(fitting)[int(hashlib.sha256((key + name[:6]).encode()).hexdigest(), 16) % len(fitting)]
        return NOTHING

    def translate(self, text):
        """The preset, and which image it gets for each name."""
        known, key, chosen = engine(), library.key(text), {}

        def picture(wanted):
            chosen[wanted] = name = self.choose(wanted, key)
            return name, *self.image(name)[:2]

        return presets.translate(text, known.names, known.operations, picture), chosen


def jpeg(pixels, quality):
    file = BytesIO()
    Image.fromarray(pixels).save(file, "JPEG", quality=quality, optimize=True)
    return file.getvalue()


def title(name):
    """The name of a preset without its folder, endless zeros and characters that no font has."""
    stem = name.replace("\\", "/").rsplit("/", 1)[-1][:-5]
    return tidy("".join(c if c.isprintable() else " " for c in stem))


def tidy(name):
    name = LONG_RUN.sub(r"\1\1\1", name)
    return " ".join(name.split()).lstrip("!.,;:-_+&=~ ")[:120].rstrip() or "Nameless"


# -- what a preset looks like -------------------------------------------------------
def flashes(light, fps):
    """The most flashes within a second that at least a quarter of the picture shows.

    ``light`` is the relative luminance of (frames, areas), from 0 to 1. A flash is a rise and
    a fall by a tenth of the range or more, where the darker side is below 0.8 (WCAG 2.3.1).
    """
    low, high = light[0].copy(), light[0].copy()
    direction = np.zeros(light.shape[1], np.int8)
    turns = np.zeros(light.shape, np.float32)
    for i, now in enumerate(light):
        up = (now - low >= 0.1) & (low < 0.8) & (direction <= 0)
        down = (high - now >= 0.1) & (now < 0.8) & (direction >= 0)
        turns[i] = up | down
        direction = np.where(up, 1, np.where(down, -1, direction))
        low, high = np.where(up | down, now, np.minimum(low, now)), np.where(up | down, now, np.maximum(high, now))
    total = np.concatenate([np.zeros((1, light.shape[1]), np.float32), np.cumsum(turns, axis=0)])
    window = min(fps, len(light))
    return float(np.quantile(total[window:] - total[:-window], 0.75, axis=1).max() / 2)


def looks(frames):
    """Measures of (n, 90, 160, 3) pictures that are half a second apart."""
    values = frames.astype(np.float32) / 255
    top, bottom = values.max(-1), values.min(-1)
    detail = np.abs(np.diff(top, axis=1)).mean((1, 2)) + np.abs(np.diff(top, axis=2)).mean((1, 2))
    motion = np.abs(np.diff(values, axis=0)).mean((1, 2, 3))
    return {
        "light": top.mean((1, 2)), "cover": (top > 0.16).mean((1, 2)), "color": (top - bottom).mean((1, 2)), "detail": detail,
        "white": (bottom > 0.9).mean((1, 2)), "motion": np.concatenate([motion[:1], motion]),
    }


def grade(look):
    """How much there is to see, from 0 to 1, for each picture."""
    def part(name, enough):
        return np.minimum(1, look[name] / enough)

    # Fine lines on black move few points of the picture. What counts is how much of the light moves.
    motion = np.minimum(1, look["motion"] / (look["light"] + 0.02) / 0.25)
    return (0.25 + 0.75 * part("cover", 0.4)) * (0.35 + 0.65 * part("color", 0.25)) * part("detail", 0.04) * motion * (1 - np.maximum(0, look["white"] - 0.15))


def fault(look):
    """Why nobody would want to see this, or ""."""
    usual = {name: float(np.median(values)) for name, values in look.items()}
    if usual["light"] < 0.012 or usual["cover"] < 0.008:
        return "dark"
    if usual["white"] > 0.7:
        return "white"
    if usual["detail"] < 0.0015:
        return "empty"
    if usual["motion"] < 0.0015:
        return "still"
    return ""


class Stage:
    """Performs presets out of sight."""

    def __init__(self, thumb=THUMB):
        self.thumb = thumb
        self.ren, self.engine = Renderer(hidden=True, vsync=False), engine()
        self.music, self.stock = Music(), {}
        self.seeds = [Texture.from_array(self.ren, np.asarray(Image.open(file).convert("RGB"))) for file in sorted(library.OWN.glob("*.jpg"))]

    def perform(self, picture):
        """Returns (90 x 160 pictures of all frames, large pictures by frame, most work for a frame)."""
        eng, ren, loudness, dt = self.engine, self.ren, Loudness(), 1 / FPS
        eng.start(7)
        running, effects = eng.open(picture.data), Effects(ren, picture, self.stock) if picture.warp or picture.comp else None
        while effects and not effects.finish():
            pass
        ren.clear()
        canvas = Canvas(ren, SIZE, effects)
        # In the show there is always a visual before it, and some only play with what that one has left behind.
        if self.seeds:
            canvas.feed(self.seeds[sum(picture.data) % len(self.seeds)])
        count, small, large, work = FPS * SECONDS, [], {}, 0
        for i in range(count + 2):  # the small copies arrive two frames late, so the first ones may still show another preset
            sound = self.music.listen(dt)
            eng.hear(sound, loudness.gain(eng.loudness(sound), dt), FPS)
            address, room = canvas.lend()
            look = eng.frame(running, 20 + i * dt, FPS, i / count, address, room, MOST_AREA)
            canvas.draw(eng, 20 + i * dt, age=i * dt, fps=FPS, frame=i, progress=i / count)
            canvas.show()
            work = max(work, look.work)
            copy = ren.sample_scene()
            if copy is not None:
                small.append(copy[1][:, :, :3].copy())
            if i >= CALM_DOWN * FPS and i % (FPS * 3 // 2) == 0:
                large[i] = ren.screenshot()
            ren.clear()
        return np.stack(small[-count:]), large, work

    def works(self):
        """Whether the graphics driver still draws what it should."""
        for color in (200, 40, 90), (30, 160, 220):
            self.ren.clear((*color, 255))
            if np.abs(self.ren.screenshot()[::90, ::160].astype(int) - color).max() > 2:
                return False
        return True

    def judge(self, name, text, read):
        """An entry for the collection, or why the preset does not get in."""
        preset, chosen = read.translate(text)
        images = {name: read.image(name)[2] for name in chosen.values()}
        frames, large, work = self.perform(library.Picture(0, "", name, preset.data, preset.warp, preset.comp, images))
        if work > MOST_WORK:
            return "too slow"
        look = looks(frames[CALM_DOWN * FPS::FPS // 2])
        why = fault(look)
        if why:
            return why
        grades = grade(look)
        light = (frames.astype(np.float32) / 255) ** 2.2 @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        areas = light.reshape(len(light), 9, 10, 16, 10).mean((2, 4)).reshape(len(light), -1)
        shown = max(large, key=lambda i: grades[min(len(grades) - 1, (i - CALM_DOWN * FPS) // (FPS // 2))])
        thumb = jpeg(np.asarray(Image.fromarray(large[shown]).resize(self.thumb, Image.Resampling.LANCZOS)), 72)
        return library.Entry(name, text, preset, thumb, float(np.median(grades)), flashes(areas, FPS), chosen)


# -- many at once -------------------------------------------------------------------
_read = _stage = None


def _begin(images):
    """Every program gets the places of all images."""
    global _read
    _read = Reader(images)


def _sort(chunk):
    """First look: (path, name, key of the preset, why it does not get in or "")."""
    result = []
    for path, name in chunk:
        text, why = _read.text(path, name), ""
        try:
            preset, _ = _read.translate(text)
            if preset.mistakes:
                why = "has mistakes"
            elif sum(shader.cost for shader in (preset.warp, preset.comp) if shader) > MOST_COST:
                why = "needs a stronger graphics chip"
        except ShaderError:
            why = "has shaders with mistakes"
        except EelError as error:
            why = str(error)
        except Exception:  # one strange preset must not stop the work of hours
            traceback.print_exc()
            why = "cannot be read"
        result.append((path, name, library.key(text), why))
    return result


def _perform(chunk):
    """Second look: (key, entry or why the preset does not get in)."""
    global _stage
    while True:
        _stage = _stage or Stage()
        result = []
        for key, path, name in chunk:
            try:
                result.append((key, _stage.judge(title(name), _read.text(path, name), _read)))
            except GLError:
                result.append((key, "has shaders that do not work"))
            except (EelError, EngineError) as error:
                result.append((key, str(error)))
        if _stage.works():
            return result
        _stage = None           # the driver has given up, so nothing of this chunk counts


def _chunks(items):
    return [items[i:i + CHUNK] for i in range(0, len(items), CHUNK)]


class Progress:
    def __init__(self, what, total):
        self.what, self.total, self.done, self.began, self.told = what, total, 0, time.monotonic(), time.monotonic()

    def step(self, count):
        self.done += count
        now = time.monotonic()
        if now - self.told > 10 or self.done == self.total:
            self.told, passed = now, now - self.began
            print(f"{self.what}: {self.done} of {self.total}, {passed / self.done * (self.total - self.done) / 60:.1f} minutes left", flush=True)


def unfinished(path):
    """The collection in the making. It goes on where the last run has stopped, unless the engine is a new one."""
    if path.is_file():
        base = sqlite3.connect(path)
        with contextlib.suppress(sqlite3.Error):
            if base.execute("SELECT version FROM engine, (SELECT count(*) FROM tried)").fetchone() == (library.version(engine()),):
                return base
        base.close()
        path.unlink()
    base = library.create(path, engine())
    base.execute("CREATE TABLE tried (key TEXT PRIMARY KEY, why TEXT NOT NULL)")
    base.commit()
    return base


def collect(paths, out, jobs, limit=0):
    """Make the collection ``out``. Returns how many presets went where."""
    everything = sorted(sources(paths))
    images = {Path(name).stem.lower(): (path, name) for path, name in everything if Path(name).suffix.lower() in IMAGES}
    found = [(path, name) for path, name in everything if name.lower().endswith(".milk")]
    if limit:
        found = found[::max(1, len(found) // limit)]
    part = Path(out).with_suffix(".part")
    base = unfinished(part)
    tried = {key for key, in base.execute("SELECT key FROM tried")}
    counts, unique = Counter(), {}
    context = mp.get_context("spawn")
    with context.Pool(jobs, _begin, (images,)) as pool:
        progress = Progress("reading", len(found))
        for result in pool.imap_unordered(_sort, _chunks(found)):
            for path, name, key, why in result:
                if why:
                    counts[why] += 1
                elif key not in unique:
                    unique[key] = path, name
                else:
                    counts["copy"] += 1
                    unique[key] = min(unique[key], (path, name), key=lambda item: (len(title(item[1])), item[1]))
            progress.step(len(result))
    waiting = [(key, *place) for key, place in sorted(unique.items()) if key not in tried]
    # New programs from time to time, because a driver may forget to clean up.
    with context.Pool(jobs, _begin, (images,), maxtasksperchild=40) as pool:
        progress = Progress("performing", len(waiting))
        for result in pool.imap_unordered(_perform, _chunks(waiting)):
            for key, entry in result:
                if not isinstance(entry, str):
                    library.add(base, entry)
                base.execute("INSERT OR REPLACE INTO tried VALUES (?, ?)", (key, entry if isinstance(entry, str) else ""))
            base.commit()
            progress.step(len(result))
    for why, count in base.execute("SELECT why, count(*) FROM tried WHERE why != '' GROUP BY why"):
        counts[why] += count
    finish(base, Path(out), Reader(images))
    counts["in the collection"], counts["of them with strobing light"] = base.execute(
        "SELECT count(*), sum(flashes > ?) FROM pictures", (library.STROBE,)).fetchone()
    base.close()
    part.unlink()
    return counts


def finish(part, out, read):
    """Write what is in ``part`` to the finished collection ``out``, with comparable scores and with the images."""
    fresh = out.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    part.execute("VACUUM INTO ?", (str(fresh),))
    with contextlib.closing(sqlite3.connect(fresh)) as base:
        scores = [score for score, in base.execute("SELECT score FROM pictures")]
        if not scores:
            sys.exit("no usable presets")
        base.execute("UPDATE pictures SET score = score / ?", (max(1e-6, float(np.quantile(scores, 1 - BEST))),))
        wanted = set()
        for packed, in base.execute("SELECT shaders FROM files WHERE shaders IS NOT NULL"):
            wanted.update(library.unpack(packed)[1].values())
        for name in sorted(wanted):
            width, height, pixels = read.image(name)
            library.add_image(base, name, width, height, jpeg(pixels, 82))
        base.execute("DROP TABLE tried")
        base.commit()
    fresh.replace(out)


def send(collection, pi):
    """Copy a finished collection to the Raspberry Pi and show it there. Returns whether that has worked."""
    size, folder = collection.stat().st_size, ".local/share/motion_studio"
    # The studio may be reading the old collection, so the new one gets its name only when it is complete.
    steps = (f"mkdir -p {folder}", f"cd {folder}", "cat > new.db", f"test $(stat -c %s new.db) -eq {size}", "sync new.db", "mv new.db lightshow.db",
             "(sudo -n systemctl try-restart motion-studio || echo 'Restart the studio to see the visuals.')")
    pi = pi if "@" in pi else f"pi@{pi}"
    print(f"Copying {size / 1e6:.0f} MB to {pi}. It may ask for the password of the Raspberry Pi.", flush=True)
    with collection.open("rb") as file:
        return subprocess.run(["ssh", "--", pi, " && ".join(steps)], stdin=file, check=False).returncode == 0  # noqa: S603, S607


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", nargs="+", help="a ZIP archive or a folder with .milk files, or one finished collection to send")
    parser.add_argument("--pi", metavar="NAME", help="send the collection to this Raspberry Pi, as motionstudio.local or user@192.168.1.20")
    parser.add_argument("--out", default="lightshow.db", help="the collection (default: %(default)s)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) * 2 // 3), help="programs at the same time (default: %(default)s)")
    parser.add_argument("--limit", type=int, default=0, help="take only about so many presets, for a try")
    options = parser.parse_args()
    out = Path(options.out)
    if [Path(source).suffix for source in options.source] == [".db"]:
        out = Path(options.source[0])
        if not options.pi:
            parser.error("--pi is missing: where shall the collection go?")
    else:
        for why, count in collect(options.source, out, options.jobs, options.limit).most_common():
            print(f"{count:7d}  {why}")
    if options.pi and not send(out, options.pi):
        sys.exit(f"The collection is ready, but it could not be copied. Try again with:\n    python scripts/import_presets.py {out} --pi {options.pi}")


if __name__ == "__main__":
    main()
