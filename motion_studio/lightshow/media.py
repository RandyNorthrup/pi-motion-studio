"""Pictures and films of the user, for layers of a mapping. They stay in a folder of this computer."""

import importlib.util
from io import BytesIO
import logging
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time

import numpy as np
from PIL import Image, ImageOps

from ..engine.render import SCREEN_H, SCREEN_W, Texture

log = logging.getLogger(__name__)

FOLDER = Path.home() / ".local" / "share" / "motion_studio" / "media"
PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
FILMS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
LARGEST = {"picture": 30_000_000, "video": 1_000_000_000}
ROOM = 500_000_000      # bytes that stay free on the memory card
FILM = 640, 360         # the most that a film has on the graphics chip. Every frame has to get there.
THUMB = 320, 180
MOST_PIXELS = 60_000_000
HALF = re.compile(r"\.\d+\.part")     # what ``add`` calls a file that is still on its way
_mark = threading.Lock()


def films_work():
    """Whether this computer can play films. OpenCV brings what it takes."""
    return importlib.util.find_spec("cv2") is not None


def kind_of(name):
    suffix = Path(name).suffix.lower()
    return "picture" if suffix in PICTURES else "video" if suffix in FILMS else ""


def _clean(name):
    stem, suffix = Path(name.replace("\\", "/").rsplit("/", 1)[-1]).stem, Path(name).suffix.lower()
    return (" ".join(re.sub(r"[^\w\-]+", " ", stem).split())[:50].strip() or "File") + suffix


def files():
    """All files as a list of {"key", "name", "kind"}, the newest first."""
    try:
        found = [(file.stat().st_mtime, file.name) for file in FOLDER.iterdir() if file.is_file() and not file.name.startswith(".") and kind_of(file.name)]
    except OSError:
        return []
    return [{"key": name, "name": Path(name).stem, "kind": kind_of(name)} for _, name in sorted(found, reverse=True)]


def path(key):
    """The file with this key, or None."""
    file = FOLDER / Path(key).name
    return file if key and not key.startswith(".") and file.name == key and file.is_file() else None


def tidy():
    """Throw away what was left when the power went, or the studio ended, in the middle of a transfer. Such a film can have 1 GB, and nobody sees it. Only for the start, before anybody can send something."""
    try:
        with os.scandir(FOLDER) as entries:
            left = [entry.path for entry in entries if HALF.fullmatch(entry.name) and entry.is_file(follow_symlinks=False)]
        for file in left:
            os.unlink(file)
    except FileNotFoundError:
        pass
    except OSError as error:
        log.warning("cannot tidy up the pictures and films: %s", error)


def add(name, source, length):
    """Save a file that somebody sends. ``source`` is read up to ``length`` bytes. Returns its key, or raises ValueError with the reason."""
    name = _clean(name)
    kind = kind_of(name)
    if not kind:
        raise ValueError("Only pictures and films can be used")
    if kind == "video" and not films_work():
        raise ValueError("Films need OpenCV on the Raspberry Pi: sudo apt install python3-opencv")
    if not 0 < length <= LARGEST[kind]:
        raise ValueError(f"The file is too large. A {'picture' if kind == 'picture' else 'film'} may have {LARGEST[kind] // 1_000_000} MB")
    FOLDER.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(FOLDER).free < length + ROOM:
        raise ValueError("The memory card is full")
    fresh = FOLDER / f".{threading.get_ident()}.part"
    try:
        with fresh.open("wb") as file:
            left = length
            while left:
                data = source.read(min(left, 1 << 18))
                if not data:
                    raise ValueError("The transfer was interrupted")
                file.write(data)
                left -= len(data)
        if kind == "picture":
            _shrink(fresh)
            name = Path(name).stem + (".png" if _alpha(fresh) else ".jpg")
        elif _first(fresh) is None:
            raise ValueError("This film cannot be played")
        with _mark:
            target, number = FOLDER / name, 2
            while target.exists():
                target, number = FOLDER / f"{Path(name).stem} {number}{Path(name).suffix}", number + 1
            fresh.replace(target)
        return target.name
    finally:
        fresh.unlink(missing_ok=True)


def _alpha(file):
    with Image.open(file) as image:
        return image.format == "PNG"


def _shrink(file):
    """No picture needs more points than the projection has."""
    try:
        with Image.open(file) as image:
            if image.width * image.height > MOST_PIXELS:
                raise ValueError("The picture has too many points")
            image = ImageOps.exif_transpose(image)
            clear = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            image = image.convert("RGBA" if clear else "RGB")
            image.thumbnail((SCREEN_W, SCREEN_H), Image.Resampling.LANCZOS)
            data = BytesIO()
            image.save(data, "PNG" if clear else "JPEG", **({} if clear else {"quality": 92}))
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("This picture cannot be read") from error
    file.write_bytes(data.getvalue())


def _first(file):
    """The first frame of a film as RGB, or None."""
    try:
        import cv2
    except ImportError:
        return None
    reader = cv2.VideoCapture(str(file))
    try:
        good, frame = reader.read()
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if good else None
    finally:
        reader.release()


def thumb(key):
    """A small JPEG of a file, or None."""
    file = path(key)
    if file is None:
        return None
    small = FOLDER / f".{key}.thumb"
    if not small.is_file():
        try:
            if kind_of(key) == "video":
                pixels = _first(file)
                image = None if pixels is None else Image.fromarray(pixels)
            else:
                image = Image.open(file)
            if image is None:
                return None
            image = image.convert("RGBA")
            ground = Image.new("RGBA", image.size, (0, 0, 0, 255))
            image = Image.alpha_composite(ground, image).convert("RGB")
            image.thumbnail(THUMB)
            image.save(small, "JPEG", quality=80)
        except OSError:
            return None
    return small.read_bytes()


def delete(key):
    file = path(key)
    if file is None:
        return False
    file.unlink()
    (FOLDER / f".{key}.thumb").unlink(missing_ok=True)
    return True


def pixels(key):
    """A picture as premultiplied pixels, or None."""
    file = path(key)
    try:
        with Image.open(file or os.devnull) as image:
            image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            values = np.asarray(image)
    except OSError:
        return None
    if values.shape[2] == 4:
        values = np.concatenate((values[:, :, :3].astype(np.uint16) * values[:, :, 3:] // 255, values[:, :, 3:]), 2).astype(np.uint8)
    return values


class Film(threading.Thread):
    """Decodes a film in the background and repeats it without end. ``image`` has its newest frame."""

    def __init__(self, ren, key):
        super().__init__(daemon=True, name="film")
        self.ren, self.key = ren, key
        self._frame, self._shown, self._over = None, None, threading.Event()
        self._texture, self.problem = None, ""
        self.start()

    def run(self):
        file = path(self.key)
        try:
            import cv2
            if file is None:
                self.problem = "The film is gone"
                return
            cv2.setNumThreads(1)
            while not self._over.is_set():
                reader = cv2.VideoCapture(str(file))
                try:
                    if not self._play(reader, cv2):
                        self.problem = "This film cannot be played"
                        return
                finally:
                    reader.release()
        except ImportError:
            self.problem = "Films need OpenCV on the Raspberry Pi"
        except Exception:  # a damaged film must not stop the show
            log.exception("cannot play %s", self.key)
            self.problem = "This film cannot be played"

    def _play(self, reader, cv2):
        """Play it once. Returns whether there was a frame."""
        rate = reader.get(cv2.CAP_PROP_FPS)
        rate = rate if math.isfinite(rate) and 1 <= rate <= 120 else 25.0
        begun, count, some = time.monotonic(), 0, False
        while not self._over.is_set():
            late = time.monotonic() - begun - count / rate
            if late > 2 / rate and some:  # leave some out, so that it keeps its speed
                if not reader.grab():
                    return some
                count += 1
                continue
            good, frame = reader.read()
            if not good:
                return some
            count, some = count + 1, True
            height, width = frame.shape[:2]
            scale = min(1.0, FILM[0] / width, FILM[1] / height)
            if scale < 1:
                frame = cv2.resize(frame, (max(2, round(width * scale / 2) * 2), max(2, round(height * scale / 2) * 2)), interpolation=cv2.INTER_LINEAR)
            self._frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            self._over.wait(max(0.0, begun + count / rate - time.monotonic()))
        return some

    def image(self):
        """Its newest frame on the graphics chip, or None. Only the display loop may ask."""
        frame = self._frame
        if frame is not None and frame is not self._shown:
            self._shown = frame
            if self._texture is None or (self._texture.height, self._texture.width) != frame.shape[:2]:
                self._texture = Texture.from_array(self.ren, frame)
            else:
                self._texture.update(frame)
        return self._texture

    def close(self):
        self._over.set()
