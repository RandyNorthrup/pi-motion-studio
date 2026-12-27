"""The page in as few pieces as possible: itself, one file with all of its scripts, and one with all of its styles.

They used to be nineteen. In a busy Wi-Fi one of them sometimes got lost, and then the page looked right while half of its
buttons did nothing. Now there is either all of it or nothing. The names of the files change with what is in them, so a
browser keeps them, and a second visit only needs the page itself.
"""

import gzip
from hashlib import sha256
import re
import threading

KINDS = {"css": (re.compile(r'<link rel="stylesheet" href="/([\w.-]+\.css)">\n?'), '<link rel="stylesheet" href="{}">\n', "text/css; charset=utf-8"),
         "js": (re.compile(r'<script src="/([\w.-]+\.js)"></script>\n?'), '<script src="{}"></script>\n', "text/javascript; charset=utf-8")}
FOREVER = "max-age=31536000, immutable"


class Pack:
    """Packs the files of a folder. They are read again when one of them has changed, as while somebody works on them."""

    def __init__(self, folder):
        self.folder, self._lock, self._read, self._made = folder, threading.Lock(), None, {}

    def get(self, path):
        """(the bytes, the same for a browser that can unpack them, kind, how long to keep them) of "/" or one of the files, or None."""
        if path != "/" and not re.fullmatch(r"/all-[0-9a-f]{16}\.(css|js)", path):
            return None
        with self._lock:
            if path == "/" or not self._made:
                self._look()
            if path in self._made:
                return self._made[path]
            # From before an update. What is there now fits better than nothing, but nobody should keep it under this name.
            newest = next(name for name in self._made if name.endswith(path.rsplit(".", 1)[1]))
            return (*self._made[newest][:3], "no-store")

    def _look(self):
        read = tuple(sorted((path.name, path.stat().st_mtime_ns) for path in self.folder.iterdir() if path.suffix in (".html", ".css", ".js")))
        if read == self._read:
            return
        text, made = (self.folder / "index.html").read_text(encoding="utf-8"), {}
        for ending, (found, tag, kind) in KINDS.items():
            data = b"\n".join((self.folder / name).read_bytes() for name in found.findall(text))
            name = f"/all-{sha256(data).hexdigest()[:16]}.{ending}"
            made[name] = data, gzip.compress(data, 9), kind, FOREVER
            first = found.search(text).start()
            text = text[:first] + tag.format(name) + found.sub("", text[first:])
        made["/"] = text.encode(), gzip.compress(text.encode(), 9), "text/html; charset=utf-8", "no-cache"
        self._made, self._read = made, read
