"""A net under everything that is not the picture itself: a fault in a menu must never end a light show in front of people."""

import logging
from time import monotonic

log = logging.getLogger(__name__)

QUIET = 60.0            # seconds without a fault until the log tells it again


def _place(error):
    """The file and the line in which it has happened."""
    trace = error.__traceback__
    while trace.tb_next:
        trace = trace.tb_next
    return trace.tb_frame.f_code.co_filename, trace.tb_lineno


class Net:
    """Does parts of the work. When one of them fails, the log tells it once and everything else goes on."""

    def __init__(self):
        self._told = {}         # what has failed: when it did so last

    def part(self, name, act, *given, instead=None):
        """What ``act`` returns, or ``instead`` if it fails. Such a fault may come again with every picture, so the log only has the first one."""
        try:
            return act(*given)
        except Exception as error:
            fault, now = (name, type(error), _place(error)), monotonic()
            if now - self._told.get(fault, -QUIET) >= QUIET:
                log.exception("%s has failed. The show goes on without it", name)
            self._told[fault] = now
            return instead
