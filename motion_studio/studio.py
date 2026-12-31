"""The shared state of the studio, and the table of everything that can be set."""

from collections import deque
import os
import secrets
import threading
import time

from . import config
from .gfx import AMBER, GREEN, SOFT
from .lightshow.board import Board
from .lightshow.download import Download
from .lightshow.finder import Finder
from .lightshow.mapping import CHANGES, Plans
from .lightshow.mixer import why_dark
from .lightshow.parameters import controls
from .lightshow.shows.start import ReadyShows
from .lightshow.sounds import Sounds
from .lightshow.sync.clock import KINDS
from .settings import Choice, Number, Switch


SETTINGS = {
    "show_order": Choice("one", ("one", "loop", "shuffle")),  # one visual stays until somebody chooses another
    "show_pool": Choice("all", ("all", "best", "liked")),
    "show_seconds": Number(30, 5, 600),
    "show_change": Choice("melt", CHANGES),     # how one visual follows another
    "show_sensitivity": Number(100, 25, 400),
    "show_calm": Switch(True),
    "live": Switch(False),                      # nothing but the show appears on the projection
    "outlines": Switch(False),                  # whether the projection marks the zone that somebody changes on a page or a tablet
    "blackout": Switch(False, keep=False),
    "fade": Switch(False, keep=False),          # to black as well, but slowly
    "brightness": Number(100, 0, 100, keep=False),  # of the whole projection, in percent
    "mix": Number(0, 0, 100, keep=False),       # the crossfader between the two sides of a mapping, from left to right
    "mix_seconds": Number(4, 0, 60),            # how long it takes to the other side by itself
    "show_qr_overlay": Switch(False, keep=False),
    "sync_source": Choice("auto", ("auto", *KINDS)),        # who gives the beat
    "sync_offset": Number(0, -500, 500),        # milliseconds by which the show is ahead of the music
    "osc": Choice("paired", ("off", "paired", "open")),     # who may move the show over OSC: nobody, devices that have been let in, or everybody
}
DEFAULTS = {name: setting.default for name, setting in SETTINGS.items()}
MOST_COMPUTERS = 20
TOAST_COLORS = {"info": SOFT, "good": GREEN, "bad": AMBER}


def _table(value):
    """What a settings file holds may have been changed by hand."""
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


class Studio:
    """Shared by the display loop and the web server. Hold ``lock`` for related values."""

    def __init__(self):
        self.lock = threading.RLock()
        self.running = True
        self.home = bool(os.environ.get("PI_HOME"))  # whether a home screen has started the studio, and waits for its end
        self.picture = os.environ.get("PI_HOME_WATCH_PAGE", "")     # where the home screen shows this picture on a phone: what comes behind the address
        saved = config.load()
        kept = _table(saved.get("settings"))
        if saved.get("edition", 1) == 1 and kept.get("osc") == "off":      # nobody has chosen that: it was the default before edition 2
            kept = {name: value for name, value in kept.items() if name != "osc"}
        for name, setting in SETTINGS.items():
            value = kept.get(name, setting.default) if setting.keep else setting.default
            try:
                value = setting.read(value)
            except (TypeError, ValueError, OverflowError):
                value = setting.default
            setattr(self, name, value)
        self._dirty, self._entries, self.unsaved = False, {}, threading.Event()     # the settings have changed, other entries for the file, and those cannot wait

        # What is set at the sound mixer, and the computers that may send their sound.
        self.sounds = Sounds(saved.get("sound"), input=str(saved.get("input", "")), speaker=str(saved.get("speaker", "")))
        self.computers = {str(key): str(name) for key, name in _table(saved.get("computers")).items()}
        self.identity = self._identity(saved)
        self.show_key = str(saved.get("show_key", ""))  # of the visual that was on last, to go on with it after a restart
        # What is on, what the controls ask for ("next", "back" or the number of a visual), and the collection.
        self.show, self.show_wish, self.library = {}, None, None
        self.moving = self.show_order if self.show_order != "one" else "loop"  # how the visuals follow each other, once somebody wants that again
        self.ears = None
        # The mapping, what it has to say about its layers, and what somebody wants from them, see ``Stage._wishes``.
        self.plans, self.stage_report, self.layer_wishes = Plans(), {}, deque(maxlen=50)
        self.mix_goal = None                # the side that the crossfader is on its way to, 0 or 1
        self.shows = ReadyShows(self.plans, saved.get("show_words"))
        self.finder = Finder()
        self.refusal = lambda _mapping: ""  # why a mapping with one more layer does not fit. The stage knows.
        self.resting = ""                   # the zone that somebody is adjusting at the projection. It does not travel meanwhile.
        self.pointing = None                # what the projection should mark while somebody edits: (zone, corner or None, until when)
        self.hand, self.desk_wishes = dict.fromkeys(("push_x", "push_y", "turn", "zoom", "swirl"), 0.0), deque(maxlen=20)  # faders that move the picture
        self.board = Board(self)            # what control surfaces show
        self.parameters = controls(self)
        self.sync = self.clock = None       # who follows the beat, see lightshow/sync
        self.osc_paired = [str(address) for address in _list(saved.get("osc_paired"))]
        self.download = Download()
        self.card_wish, self.card_page, self.joined = 0, None, 0.0      # to the next code of the card for phones, the code that a page shows as well, and when a device has come into the hotspot
        self.first_password = ""  # on display until somebody has signed in with it
        self.fps, self.temperature, self.power_ok, self.problem = 0.0, "n/a", True, ""
        self.toast, self.told, self.notes = ("", SOFT, 0.0), ("", 0.0), 0      # the note on the projection, the same one for control surfaces, and how many there have been
        self.menu = ""          # which one is open at the projection, see desk.py

    # -- changes ------------------------------------------------------------------
    def apply(self, changes):
        """Check and take over settings. Returns a dictionary of what was refused, and why."""
        refused = {}
        for name, value in changes.items():
            setting = SETTINGS.get(name)
            if setting is None:
                refused[name] = "is unknown"
                continue
            try:
                value = setting.read(value)
            except (TypeError, ValueError, OverflowError) as error:
                refused[name] = str(error)
                continue
            with self.lock:
                if getattr(self, name) != value:
                    setattr(self, name, value)
                    if name == "show_order" and value != "one":
                        self.moving = value
                    if name == "live" and value and not self.first_password:        # nothing but the show, and that begins now
                        self.show_qr_overlay = False
                    self._dirty = self._dirty or setting.keep
        return refused

    def reset(self, *names):
        """Put these settings back to how they were in the beginning, or all of them with the audio input and output.

        What somebody has made or allowed stays: favorites, mappings, setlists, the password, phones and computers. So does
        ``live``, because the audience may be there. All of them end a ready show, which would not be itself without its effects,
        take the effects and the sides of the crossfader away as well, which Undo brings back, and switch the mapping off.
        """
        self.apply({name: DEFAULTS[name] for name in names or DEFAULTS if names or name != "live"})
        if "mix" in names or not names:
            self.mix_goal = None
        if not names:
            with self.plans.lock:
                self.shows.end()
                self.plans.change(self.plans.mapping.without_effects())
                self.plans.switch(False)
            self.sounds.reset()

    def stay(self):
        """Somebody has chosen a visual, so it stays until they choose something else."""
        if self.show_order != "one":
            self.apply({"show_order": "one"})
            self.set_toast("This visual stays until you change it", quiet=True)

    def remember_visual(self, key):
        with self.lock:
            if key != self.show_key:
                self.show_key, self._dirty = key, True

    @staticmethod
    def _identity(saved):
        """By this number the computers in the network know the studio again."""
        try:
            identity = bytes.fromhex(saved["identity"])
        except (KeyError, TypeError, ValueError):
            identity = b""
        if len(identity) != 16:
            identity = secrets.token_bytes(16)
            config.update(identity=identity.hex())
        return identity

    @property
    def input(self):
        """What somebody has chosen for the picture, or "" for the best."""
        return next(iter(self.sounds.chosen), "")

    @property
    def speaker(self):
        """Where the sound comes out: a device, "off", or "" for the usual one."""
        return "off" if self.sounds.out == [] else next(iter(self.sounds.out or ()), "")

    def choose_input(self, number, name=""):
        """Listen to this one alone, or to the best for "". While it is not there, the best takes its place."""
        self.know(number, name)
        self.sounds.listen(*filter(None, [number]))

    def know(self, number, name):
        """From now on this computer may take part without being chosen again."""
        if number.startswith("computer:"):
            with self.lock:
                self.computers.pop(number, None)
                self.computers[number] = name
                for old in list(self.computers)[:-MOST_COMPUTERS]:
                    del self.computers[old]
                self._keep(computers=dict(self.computers))

    def choose_speaker(self, device):
        """Only this one, "off", or "" for the usual one."""
        self.sounds.play_to(*[] if device == "off" else [device or None])

    def keep_paired(self, addresses):
        """The devices that may move the show over OSC."""
        self.osc_paired = addresses
        self._keep(osc_paired=addresses)

    def _keep(self, **entries):
        """Have these written at once, but by somebody else: a memory card may take a second, and neither the projection nor a phone can wait for that."""
        with self.lock:
            self._entries |= entries
        self.unsaved.set()

    def save(self):
        """Write changed settings. Called every few seconds, to spare the memory card, and as soon as ``unsaved`` is set. What could not be written, on a full card for example, is tried again the next time."""
        self.unsaved.clear()
        self.shows.save()
        self.plans.save()
        with self.lock:
            entries, self._entries = self._entries, {}
            if self._dirty:
                self._dirty = False
                entries |= {"settings": {name: getattr(self, name) for name, setting in SETTINGS.items() if setting.keep}, "show_key": self.show_key, "edition": 2}
        if self.sounds.dirty:
            entries["sound"] = self.sounds.saved()
        if entries and not config.update(**entries):
            with self.lock:
                self._entries = entries | self._entries

    def set_toast(self, text, kind="info", seconds=2.4, *, quiet=False):
        """A short note on the projection, on the phones and on control surfaces. A ``quiet`` one never covers a running show, nor the card with the code: the projection has it only while a menu is open."""
        now = time.monotonic()
        with self.lock:
            self.toast = text, TOAST_COLORS[kind], 0.0 if quiet and (not self.menu or self.show_qr_overlay) else now + seconds
            self.told = text, now + seconds
            self.notes += bool(text)

    # -- reports ------------------------------------------------------------------
    def status(self):
        ready = self.shows.state()
        with self.lock:
            return {
                **{name: getattr(self, name) for name in SETTINGS}, "defaults": DEFAULTS, "show": self.show, "audio": self.ears.status() if self.ears else {}, "download": self.download.report(),
                "moving": self.moving, "problem": self.problem, "note": [self.notes, self.toast[0]], "fps": round(self.fps, 1), "temperature": self.temperature,
                "power_ok": self.power_ok, "home": self.home, "sync": self.sync.status() if self.sync else None,
                "mapping": {"revision": self.plans.revision, "on": self.plans.on, "show": self.plans.show_is_on, "dark": why_dark(self.plans.mapping, self.mix) if self.plans.on else "", **self.stage_report}, "ready": ready,
            }
