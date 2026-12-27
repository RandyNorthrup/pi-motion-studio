"""Ready shows: complete light shows for occasions and for styles of music, to start with one choice.

A show is a function that draws on a ``Draft`` (see ``parts.py``) with the words
that somebody has typed. ``start.py`` puts one on the stage.
"""

from pathlib import Path

from .occasions import OCCASIONS
from .stages import STAGES
from .show import GROUPS, Field, Show

# People also start a show by its number, from a phone or a mixer. So the numbers stay, and a new show comes last, whatever group it is in.
ORDER = (
    "birthday", "kids", "sweet", "wedding", "anniversary", "mitzvah", "graduation", "baby", "newyear", "halloween", "winter", "hanukkah",
    "house", "techno", "trance", "dnb", "dubstep", "hiphop", "rock", "metal", "pop", "disco", "reggae", "latin", "jazz", "ambient",
)
_SHOWS = {show.key: show for show in (*OCCASIONS, *STAGES)}
CATALOG = {key: _SHOWS[key] for key in ORDER}
PICTURES = Path(__file__).resolve().parents[2] / "assets" / "shows"         # one for each show, made by scripts/capture_shows.py

__all__ = "CATALOG", "GROUPS", "PICTURES", "Field", "Show"
