"""Fetches the large collection of visuals from the releases of this project, when the admin asks for it.

The file is too large for the repository. Its size and its checksum are known here,
so whatever else arrives is thrown away. An interrupted download goes on where it was.
"""

import hashlib
import logging
import os
import shutil
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .library import PATH

log = logging.getLogger(__name__)

URL = "https://github.com/RandyNorthrup/pi-motion-studio/releases/download/visuals-1/lightshow.db"
VISUALS, SIZE = 83029, 1121132544     # how many visuals the file has, and how many bytes. Nothing is offered if the size is 0.
CHECKSUM = "cfe89e2be21e2855d7ae7291883ab6a13544eaaab11998259fbf5d9a757eeb90"  # SHA-256
PIECE, SPARE = 1 << 20, 300 << 20  # bytes that are read at once, and that must stay free on the memory card


class Failure(Exception):
    """Something the admin should know."""


class Download:
    """``start`` works in the background. ``report`` tells the controls how far it is."""

    def __init__(self, path=PATH, url=URL, visuals=VISUALS, size=SIZE, checksum=CHECKSUM):
        self.path, self.part = path, path.with_suffix(".download")
        self.url, self.visuals, self.size, self.checksum = url, visuals, size, checksum
        self.state, self.done, self.problem = "", 0, ""     # state: "", "loading", "checking" or "ready"
        self._lock = threading.Lock()

    def start(self):
        """Returns False if there is nothing to fetch, or if it is on its way already."""
        with self._lock:
            if not self.size or self.state:
                return False
            self.state, self.done, self.problem = "loading", 0, ""
        threading.Thread(target=self._run, daemon=True, name="download").start()
        return True

    def report(self):
        return {"visuals": self.visuals, "size": self.size, "state": self.state, "done": self.done / max(1, self.size), "problem": self.problem}

    def taken(self):
        """True once after a new collection has arrived."""
        with self._lock:
            if self.state != "ready":
                return False
            self.state = ""
            return True

    def _run(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._load()
            self.state = "checking"
            self._check()
            self.part.replace(self.path)
            self.state = "ready"
        except Failure as failure:
            self.problem, self.state = str(failure), ""
        except OSError as error:  # the network and the memory card
            log.warning("cannot fetch the visuals: %s", error)
            self.problem, self.state = "The download has stopped. Make sure that the Raspberry Pi is connected to the internet, then try again.", ""

    def _load(self):
        have = self.part.stat().st_size if self.part.is_file() else 0
        if have > self.size:
            self.part.unlink()
            have = 0
        if shutil.disk_usage(self.path.parent).free < self.size - have + SPARE:
            raise Failure("There is not enough room on the memory card.")
        self.done = have
        if have == self.size:
            return
        request = Request(self.url, headers={"Range": f"bytes={have}-", "User-Agent": "motion-studio"})  # noqa: S310 - always the address above
        try:
            answer = urlopen(request, timeout=30)  # noqa: S310  # nosec B310
        except HTTPError as error:
            raise Failure(f"GitHub does not have the file right now (error {error.code}). Try again later.") from error
        with answer, self.part.open("ab" if answer.status == 206 else "wb") as file:
            self.done = file.tell()
            while piece := answer.read(PIECE):
                file.write(piece)
                self.done += len(piece)
                if self.done > self.size:
                    break
            file.flush()
            os.fsync(file.fileno())
        if self.done != self.size:
            raise OSError(f"{self.done} of {self.size} bytes")

    def _check(self):
        with self.part.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() == self.checksum:
                return
        self.part.unlink()
        raise Failure("The file was damaged on its way. Please try again.")
