"""The buttons on a phone that shows this picture with Pi Home. They say what they do right now, as the hints on the projection do.

Pi Home draws them. This only writes what they are into the file that ``PI_HOME_CONTROLS`` names, whenever something
else is open. Buttons that would do nothing are not there, and fingers on the picture do everything else.
"""

import json
import logging
import os
from pathlib import Path
from time import monotonic

log = logging.getLogger(__name__)

AGAIN = 0.1         # seconds until a screen is asked again which of its buttons are useful
_PAGES = {"lb": "Page before", "rb": "Next page"}
SCREENS = {     # see DIRECT and MENU in desk.py, and the KEYS of the others
    "": ("stick", {"a": "Next", "b": "Before", "x": "Splash", "y": "Favorite", "lb": "Calmer", "rb": "Wilder", "select": "Blackout", "start": "Menu"}),
    "card": ("cross", {"a": "OK"}),
    "bar": ("cross", {"a": "OK", "b": "Close", "lb": "Calmer", "rb": "Wilder", "lt": "Before", "rt": "Next", "select": "Blackout"}),
    "list": ("cross", {"a": "Play it", "b": "Close", "x": "All, best", "y": "Favorite", "lt": "Search", **_PAGES}),
    "keys": ("cross", {"a": "Type it", "b": "Cancel", "x": "Delete", "y": "Capitals", "start": "Done"}),
    "sound": ("cross", {}),         # what these two do depends on the row, so they say it themselves
    "effects": ("cross", {}),
    "ready": ("cross", {"a": "OK", "b": "Back", **_PAGES}),
    "shapes": ("cross", {"a": "Take it", "b": "Back", **_PAGES}),
    "map": ("both", {"a": "OK", "b": "Close", "x": "Next corner", "y": "Next zone", **_PAGES}),
    "help": ("", {"b": "Back", **_PAGES}),
}


class Glass:
    def __init__(self):
        place = os.environ.get("PI_HOME_CONTROLS")
        self.file, self._told, self._next = Path(place) if place else None, None, 0.0

    def tell(self, screen, live=False, useful=None):
        """``live``: nothing opens by accident then, so the menu wants to be held. ``useful``: gives the buttons, for a screen that says so itself."""
        now = monotonic()
        if self.file is None or self._told is not None and (screen, live) == self._told[:2] and (useful is None or now < self._next):
            return
        self._next = now + AGAIN
        way, buttons = SCREENS.get(screen, SCREENS["bar"])
        buttons = useful() if useful else buttons
        if (screen, live, buttons) == self._told:
            return
        self._told = screen, live, buttons
        if live and "start" in buttons and not screen:
            buttons = {**buttons, "start": "Hold: Menu"}
        half = self.file.with_name(f".{self.file.name}.new")
        try:
            half.write_text(json.dumps({"way": way, "look": way == "both", "menu": bool(screen), "typing": screen == "keys", "buttons": buttons}), encoding="utf-8")
            half.replace(self.file)
        except OSError as error:
            log.warning("cannot tell Pi Home about the buttons: %s", error)
