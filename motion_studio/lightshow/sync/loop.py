"""One thread that serves all sources. Whatever goes wrong with one of them stays with it."""

import logging
import selectors
import threading
import time

log = logging.getLogger(__name__)

TICK = 0.05                     # seconds between two calls of ``tick``
COMPLAIN = 30.0                 # seconds between two complaints about the same source


class Loop(threading.Thread):
    """Members have ``tick(now)`` and ``close()``. What they listen to calls them back."""

    def __init__(self, members=()):
        super().__init__(daemon=True, name="sync")
        self.members, self._over = list(members), threading.Event()
        self._ready, self._complained = selectors.DefaultSelector(), {}

    # These three are only for the members, which live in this thread.
    def listen(self, socket, act, *, write=False):
        socket.setblocking(False)
        self._ready.register(socket, selectors.EVENT_WRITE if write else selectors.EVENT_READ, act)

    def change(self, socket, act):
        """From now on it is about reading."""
        self._ready.modify(socket, selectors.EVENT_READ, act)

    def forget(self, socket):
        try:
            self._ready.unregister(socket)
        except (KeyError, ValueError):
            pass
        socket.close()

    def _guard(self, name, act, *arguments):
        try:
            act(*arguments)
        except Exception:
            now = time.monotonic()
            if now - self._complained.get(name, -COMPLAIN) >= COMPLAIN:
                self._complained[name] = now
                log.exception("%s has a problem", name)

    def turn(self, wait=TICK):
        """Wait a moment for messages and pass them on."""
        if not self._ready.get_map():
            self._over.wait(wait)
            return
        for key, _ in self._ready.select(wait):
            self._guard(getattr(key.data, "__qualname__", "a source"), key.data)

    def run(self):
        due = 0.0
        while not self._over.is_set():
            now = time.monotonic()
            if now >= due:
                due = now + TICK
                for member in self.members:
                    self._guard(type(member).__name__, member.tick, now)
            self.turn(max(0.001, due - time.monotonic()))
        for member in self.members:
            self._guard(type(member).__name__, member.close)
        self._ready.close()

    def stop(self):
        self._over.set()
        if self.is_alive():
            self.join(2)


class Source:
    """Something that knows the beat. ``name`` is one of clock.KINDS."""

    name = ""

    def __init__(self, clock, loop):
        self.clock, self.loop = clock, loop

    def tick(self, now):
        pass

    def close(self):
        pass
