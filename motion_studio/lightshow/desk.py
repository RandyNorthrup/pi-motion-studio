"""Works the show from the studio itself, with a game controller, a keyboard or a mouse.

The most common things need no menu. A bar at the lower edge has everything that
can be set, and a wall of pictures all visuals. Both close by themselves. While
the show is live, they only open after their button has been held for a while,
so that the audience never sees them by accident.
"""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
import sqlite3
from time import monotonic

import numpy as np
from PIL import Image
import pygame

from ..engine.render import SCREEN_H as H, SCREEN_W as W, Texture
from ..gfx import AMBER, BLACK, KEY, PANEL, RED, SOFT, WHITE
from ..overlays import ConnectCard
from ..settings import beside
from . import keypad
from .effectdesk import EDGE, KEYS as EFFECTS, WIDE, EffectDesk
from .glass import Glass
from .helpsheet import Button, HelpSheet, buttons_of
from .inputs import Inputs
from .mapdesk import KEYS as MAP, PATIENCE as MAP_PATIENCE, MapDesk
from .shapepicker import ShapePicker
from .showdesk import ReadyDesk
from .shows import CATALOG
from .sounddesk import KEYS as SOUND, NOTHING, SoundDesk
from .sync.clock import KINDS
from .sync.hub import STEP

log = logging.getLogger(__name__)

# What the buttons do while no menu is open, and while one is.
DIRECT = {
    "pad a": "next", "pad b": "back", "pad r2": "next", "pad l2": "back", "pad x": "splash", "pad y": "like", "pad l1": "calmer", "pad r1": "wilder",
    "pad menu": "bar", "pad view": "blackout", "pad up": "bar", "pad down": "bar", "pad left": "bar", "pad right": "bar",
    "space": "next", "n": "next", "right": "next", "backspace": "back", "left": "back", "up": "wilder", "down": "calmer",
    "b": "splash", "f": "like", "delete": "hide", "o": "order", "l": "list", "return": "bar", "tab": "bar", "h": "help", "f1": "help", "i": "card", "m": "map",
    "pad home": "help", ".": "blackout", "0": "blackout", "f3": "sound", "f4": "effects", "f5": "ready", "#": "number", **{digit: f"number {digit}" for digit in "123456789"}, "t": "tap", "[": "later", "]": "earlier",
    "mouse": "touch", "mouse middle": "next", "mouse right": "bar", "mouse back": "back", "mouse forward": "next",
}
MENU = {
    "pad a": "ok", "pad b": "close", "pad x": "pool", "pad y": "like", "pad l1": "page back", "pad r1": "page on", "pad menu": "close", "pad view": "blackout",
    "pad l2": "search", "pad r2": "forward", "pad home": "help", "pad r3": "default", "home": "default",
    **{f"{device}{way}": way for device in ("", "pad ", "stick ") for way in ("up", "down", "left", "right")},
    "return": "ok", "escape": "close", "tab": "pool", "f1": "help", "f2": "like", "page up": "page back", "page down": "page on", "backspace": "erase",
    "delete": "hide", "mouse": "touch", "mouse right": "close", "mouse back": "page back", "mouse forward": "page on",
}
BAR = {     # the shoulders and the triggers do the same with and without the bar
    **MENU, "pad l1": "calmer", "page up": "calmer", "pad r1": "wilder", "page down": "wilder",
    "pad l2": "back", "mouse back": "back", "pad r2": "next", "mouse forward": "next",
}
PLUGS = "pad new", "pad gone"       # what a controller says by itself. All others are presses
ORDERS = {"one": "Hold", "loop": "Loop", "shuffle": "Shuffle"}
ORDERS_ABOUT = {
    "one": "What comes after this visual. Hold: nothing, it stays until you change it.", "loop": "What comes after this visual. Loop: the next one in the library.",
    "shuffle": "What comes after this visual. Shuffle: any, and each comes once before any comes again.",
}
POOLS = {"all": "All", "best": "Best", "liked": "Favorites"}
MENUS = {"bar", "ready", "list", "help", "card", "map", "sound", "number", "effects"}
EDITORS = {"map", "shapes", "effects"}      # these are for setting up: they stay open for longer, and never while the show is live
LONG, LONG_FOR = ("pad menu", "return", "mouse right"), 1.0  # what opens the bar while the show is live, and after how many seconds
TIMES = 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600
REACTIONS = tuple(range(25, 401, 25))
PATIENCE = 12.0         # seconds until an open menu closes
LONG_PATIENCE = 60.0    # the same for the sound, because phones and cables take a while, and where there is much to look at or to read
SURE = 3.0              # seconds in which something has to be pressed again
REGRET = 8.0            # seconds in which the button that has hidden a visual brings it back
POINTER = 2.5           # seconds until the pointer of the mouse disappears
SWIPED = {"list", "sound", "effects"}   # pages with more than has room: a finger that moves on goes through them, and one that is lifted where it came down presses
SLACK, SWIPE, SCROLL = 16, 90, 40       # points: a finger is never quite still, how far it goes for another page, and for another row
FLICK, FLICKED = 160, 0.6              # points that a finger goes to the side for another visual, and the seconds in which it does so
LOW = H - 60            # below here the mouse opens the bar
SIDES = 0.35            # of a button in the bar: where a finger goes back or on
IDLE = 0.4              # how much can be seen of a button that does nothing now
COLUMNS, ROWS = 4, 3
CARD, STEP_X, STEP_Y, TOP = (272, 153), 296, 194, 194
BAR_Y, PLACE = 652, 97        # and the most room for one of its buttons,
LEAST = 64                    # and the least


def _seconds(value):
    return f"{value} s" if value < 60 else f"{value / 60:g} min"


def _end(values, now):
    """What an explanation has to add when a value is at one of its ends, where one of the two ways changes nothing."""
    return " This is the most." if now >= values[-1] else " This is the least." if now <= values[0] else ""


def _giver(source):
    """Who gives the beat, within a sentence."""
    return {"auto": "the best one", "audio": "the sound", "tap": "your taps"}.get(source) or KINDS[source].title


def _less(name):
    """A name, and then the same with one word less each time, for a narrow button."""
    words = name.split()
    return tuple(" ".join(words[:count]) for count in range(len(words), 0, -1)) or ("",)


class Desk:
    def __init__(self, studio, gfx, lights):
        self.studio, self.gfx, self.lights = studio, gfx, lights
        self.inputs = Inputs()
        self._edited = False            # whether the editor of the mapping, or what belongs to it, was open in the last frame
        self.open = ""                  # "bar", "list", "help", "map" or nothing
        self.pick = None                # who gets the visual that is chosen in the list, if it is not for the show
        self.focus, self.idle, self.shown, self._fresh = 0, 0.0, 0.0, True
        self._behind = "", None         # what was open before the help, and who got the visual
        self._sure = "", 0.0            # what has to be pressed again, and until when
        self._hidden = None, 0.0        # the visual that was hidden last, and until when the same button brings it back
        self._zoom_wheel = 0.0
        self._finger = None             # (page, where a finger came down on it, how far it has gone since then, whether that is more than a tap)
        self._flicked = None            # (seconds, points to the right, points down) of a finger on the picture
        self._covered = False           # whether the card with the code is on top, or what has put it away is still held
        self.text, self.pool, self.page, self.spot = "", "all", 0, 0
        self._listed, self._anew = None, False      # what the show played from when the list was opened last, and whether the next letter begins a new search
        self.entries, self.count = [], 0
        self._pictures, self._wanted, self._coming = {}, None, None
        self._called = None, ""         # what could stand on the button of the sound, and what has room there
        self._worker, self._jobs = ThreadPoolExecutor(1, "desk"), []
        self._peek = None               # (what has been typed, the visual with this number, its picture)
        away = self.away
        self.buttons = [
            Button("Visual", self._number, lambda: self.do("number"), lambda by: self.do("next" if by > 0 else "back"),
                   lambda: f"Each visual has a number. Press to go to one. {'Up and down: another one, and the one before' if len(lights.past) > 1 else 'Up: another one. There was none before this one'}." if not self.away() else f"{self._whose()} has visuals of its own. Up and down: {'the next part, and the one before' if len(studio.shows.parts()) > 1 else 'another one'}. Press to play one of all visuals instead.",
                   idle=lambda: "" if self._goes_on() else self.away()),
            Button("Blackout", lambda: "On" if studio.blackout else "Off", lambda: self.do("blackout"), None, "Makes the projection dark at once. The show goes on behind it.", "blackout"),
            Button("Favorite", lambda: "Yes" if self._liked() else "No", lambda: self.do("like"), None, "Remembers this visual. The show can play only favorites, see Play from.", idle=away),
            Button("Sequence", lambda: ORDERS[studio.show_order], lambda: self._set("show_order", tuple(ORDERS), 1, around=True),
                   lambda by: self._set("show_order", tuple(ORDERS), by, around=True), lambda: ORDERS_ABOUT[studio.show_order], "show_order", away),
            Button("Stays for", lambda: _seconds(studio.show_seconds), lambda: self._set("show_seconds", TIMES, 1, around=True),
                   lambda by: self._set("show_seconds", TIMES, by),
                   lambda: f"How long each visual stays.{_end(TIMES, studio.show_seconds)}{' It only counts for Loop and Shuffle, and the sequence is Hold now.' if studio.show_order == 'one' else ''}", "show_seconds", away),
            Button("Play from", lambda: POOLS[studio.show_pool], lambda: self._set("show_pool", tuple(POOLS), 1, around=True),
                   lambda by: self._set("show_pool", tuple(POOLS), by, around=True), "Which visuals Next, Loop and Shuffle use: all of them, the best ones, or your favorites.", "show_pool", away),
            Button("Sensitivity", lambda: f"{studio.show_sensitivity} %", lambda: self._set("show_sensitivity", REACTIONS, 1, around=True),
                   lambda by: self._set("show_sensitivity", REACTIONS, by), lambda: f"How strongly the visuals react to the music. More for quiet music, less for loud music.{_end(REACTIONS, studio.show_sensitivity)}", "show_sensitivity"),
            Button("Sound", self._input, lambda: self.do("sound"), self._listen,
                   self._about_sound, lambda: studio.choose_input("") or "The best input"),
            Button("Library", lambda: "Browse", lambda: self.do("list"), None, "All visuals as pictures. Search by name or number, and choose one."),
            Button("Shows", lambda: CATALOG[on].title if (on := studio.shows.on()) else "Choose", lambda: self.do("ready"), None,
                   lambda: "Complete light shows for parties, weddings and concerts. Choose one, type a name, and make it yours." if not studio.shows.on() else "The show that is on: go to its next part, change its words, or end it. And all other shows."),
            Button("Mapping", lambda: "Locked" if studio.live else "Edit", lambda: self.do("map"), None,
                   lambda: "It can only be edited while Live is off." if studio.live else "Shapes, letters and surfaces in your room, what each of them shows, and how they move."),
            Button("Effects", lambda: "Locked" if studio.live else f"{count} on" if (count := self._effects_on()) else "None", lambda: self.do("effects"), None,
                   lambda: "They can only be changed here while Live is off. The page on a phone always can." if studio.live else "Blur, trails, mirrors and more, for everything or for one layer, and the crossfader."),
            Button("This visual", lambda: "Undo" if self._regrets else "Hide", lambda: self.do("hide"), None,
                   "It never comes again. The same button brings it back at once, and later the page on a phone: Library, Hidden.", idle=lambda: "" if self._regrets else self.away()),
            Button("Live", lambda: "On" if studio.live else "Off", self._go_live, None, self._about_live),
            Button("Settings", lambda: "Sure?" if self._asks("reset") else "Reset", self._reset, None,
                   "Puts every setting back, takes away all effects and switches the mapping off. Favorites, mappings, setlists and the password stay."),
            Button("Help", lambda: "Show", lambda: self.do("help"), None, lambda: self.inputs.say(f"What each button does. {self.inputs.home} opens it everywhere.", "What each key does. F1 opens it everywhere.", "What a finger can do.")),
        ]
        if studio.sync is not None:
            self.buttons.insert(8, Button("Tempo", lambda: f"{studio.clock.tempo:.0f}" if studio.clock.tempo else "Tap", lambda: self.do("tap"), self._follow,
                                          self._about_beat, "sync_source"))
        if studio.home:
            self.buttons.append(Button("Pi Home", lambda: "Sure?" if self._asks("home") else "Leave", self._go_home, None, "Ends the show and goes back to the home screen. Press it twice."))
        self.map, self.keys, self.sound, self.shapes, self.sheet = MapDesk(self), keypad.Keypad(gfx), SoundDesk(self), ShapePicker(self), HelpSheet(self)
        self.effects = EffectDesk(self)
        self.ready = ReadyDesk(self)
        self.glass = Glass()

    # -- what can be done -----------------------------------------------------------
    def _liked(self):
        picture = self.lights.picture
        return picture is not None and picture.id in self.lights.library.liked

    def _number(self):
        ahead = self.lights.ahead if self.lights.loading else None
        return "Its own" if self.away() else f"#{ahead[0] if ahead else self.lights.picture.id}" if self.lights.picture else ""

    def _loading(self):
        """What stands on the projection while a visual loads, or nothing."""
        coming = self.lights.loading
        return coming and f"Loading {coming[0].lower()}{coming[1:]}"

    def _whose(self):
        """Who has the projection while the visual of the show cannot be seen."""
        show = CATALOG.get(self.studio.shows.on())
        return show.title if show else "The mapping"

    def away(self):
        """Why nobody can see the visual of the show at the moment, and what to do about it. Nothing if it can be seen."""
        if self.studio.plans.show_is_on:
            return ""
        whose = self._whose()
        return f"{whose} has visuals of its own, so this does nothing now. " + ("Change them under Mapping, on the page Layers." if whose == "The mapping" else "It can be ended under Shows.")

    def _goes_on(self):
        """Whether there is another visual, or another part of what has the projection."""
        plans = self.studio.plans
        return plans.show_is_on or any(layer.on and layer.content.kind == "setlist" for layer in plans.mapping.layers)

    def _effects_on(self):
        """How many effects work now."""
        mapping, on = self.studio.plans.mapping, self.studio.plans.on
        return len(mapping.chain()) + sum(effect.works for layer in mapping.layers if on and layer.on for effect in layer.effects)

    def _input(self):
        """The input in as many words as its button has room for. If nothing can be heard of it, why, in the words of the page about the sound."""
        ears = self.lights.ears
        source, trouble = ears.source, ears.trouble()
        ways = trouble.short if trouble else ("Very quiet", "Quiet") if ears.quiet.endswith("very quiet") else ("Silent",) if ears.quiet else _less(source.input.name) if source else ("None",)
        if self._called[0] != ways:
            room = next(wide for button, (_, wide) in zip(self.buttons, self._bar_places(), strict=True) if button.caption == "Sound") - 12
            self._called = ways, next((words for words in ways if self.gfx.fitted(words, 25, room)[0] == words), ways[-1])
        return self._called[1]

    def _about_sound(self):
        """What somebody has chosen comes first, and only then what can be heard. In a quiet room, up and down would change nothing otherwise."""
        ears = self.lights.ears
        trouble, quiet, missing, name = ears.trouble(), ears.quiet, ears.missing(), ears.source.input.name if ears.source else "nothing"
        another = " Up and down: another one." if ears.choices() else " It is the only one."
        sounds = self.studio.sounds
        several = bool(ears.choices()) and (sounds.auto or sounds.mix)      # it may be the same input as when somebody chooses that alone
        called = next((one["name"] for one in ears.choices() if one["on"]), "nothing")
        if not ears.choices() and not ears.source and not trouble:
            return f"{NOTHING} Press for phones and outputs."
        if trouble:
            return f"{trouble.text}, so nothing can be heard. Press for the mixer, which ends that.{f' Up and down: what the show follows, now {called}.' if ears.choices() else another}"
        if missing:
            return f"Now {missing} gives no sound, {f'and {quiet}' if quiet else f'so the show follows {name}'}. Press for the mixer.{another}"
        if quiet:
            return f"{f'{called}: ' if several else ''}{quiet}. {ears.advice} Press for the mixer.{another}"
        return f"The show follows {f'{called}, now {name}' if several else name}.{another} Press for all inputs and outputs."

    def _listen(self, by):
        """The show follows something else."""
        if self.lights.ears.choices():
            self.studio.set_toast(f"The show follows: {self.lights.ears.turn(by)}")

    def _about_beat(self):
        """Who shall give the beat, and only then who does. In a quiet room nobody does, whoever is chosen."""
        chosen, clock = self.studio.sync_source, self.studio.clock
        silent = f"no beat {'now' if clock.tempo else 'yet'}"
        gives = f" ({silent})" if not clock.source else f", {_giver(clock.source)}" if chosen == "auto" else f" ({silent}, so {_giver(clock.source)} does)" if clock.source != chosen else ""
        return f"Press in time to set the beat. Up and down: who gives it, now {_giver(chosen)}{gives}."

    def _follow(self, by):
        """Take the beat from another source. The sound and taps can always give one, and what is chosen has its place even while it is not there."""
        there = {"audio", "tap", self.studio.sync_source, *(source["name"] for source in self.studio.clock.sources)} - {"auto"}
        self._set("sync_source", ("auto", *sorted(there, key=lambda name: KINDS[name].title)), by, around=True)
        chosen = self.studio.sync_source
        self.studio.set_toast("The best source gives the beat" if chosen == "auto" else f"Beat from: {KINDS[chosen].title}")

    def _set(self, name, values, by, *, around=False):
        self.studio.apply({name: beside(values, getattr(self.studio, name), by, around=around)})

    def _judge(self, number, **opinion):
        """The memory card may be slow, so the display does not wait for it."""
        self.later(lambda: self.lights.library.judge(number, **opinion), lambda _done: None)

    def later(self, job, then):
        """Do something slow in the background. ``then`` gets the result, in one of the next frames."""
        self._jobs.append((self._worker.submit(job), then))

    def _finish(self):
        """Tell what has been done in the background."""
        done = [job for job in self._jobs if job[0].done()]
        self._jobs = [job for job in self._jobs if job not in done]
        for job, then in done:
            try:
                result = job.result()
            except (OSError, sqlite3.Error) as error:
                log.error("that did not work: %s", error)
            else:
                then(result)

    def do(self, what):
        """Do something that needs no menu."""
        studio, lights = self.studio, self.lights
        if what in ("next", "back"):
            studio.show_wish = what
        elif what == "splash":
            lights.steer.splash()
        elif what in ("wilder", "calmer"):
            self._set("show_sensitivity", REACTIONS, 1 if what == "wilder" else -1)
            studio.set_toast(f"Sensitivity {studio.show_sensitivity} %")
        elif what in ("order", "like", "hide") and self.away() and not (what == "hide" and self._regrets):
            studio.set_toast(self.away(), seconds=5.0)
        elif what == "order":
            self._set("show_order", tuple(ORDERS), 1, around=True)
            studio.set_toast(f"Sequence: {ORDERS[studio.show_order]}")
        elif what == "blackout":
            studio.apply({"blackout": not studio.blackout})
        elif what in ("tap", "earlier", "later"):
            if studio.sync is not None and what == "tap":
                studio.sync.tap()
            elif studio.sync is not None:
                studio.sync.nudge(STEP if what == "earlier" else -STEP)
                studio.set_toast(f"Beat {studio.sync_offset:+} ms")
        elif what == "card":
            studio.show_qr_overlay = not studio.show_qr_overlay
        elif what in ("like", "liked", "not liked", "hide") and lights.picture is not None:
            if what != "hide":
                liked = not self._liked() if what == "like" else what == "liked"
                if liked == self._liked():      # to like it again would move it to the end of the favorites
                    return
                self._judge(lights.picture.id, liked=liked)
                studio.set_toast("Added to favorites" if liked else "Removed from favorites", "good" if liked else "info")
            else:
                self._hide()
        elif what == "map":
            if not studio.live:     # the audience must not see the lines of the editor
                self.map.sight.switch(True)
                self._show(what)
        elif what == "effects":
            if not studio.live:
                self._show(what)
                self.effects.begin()
        elif what in ("sound", "ready"):
            self._show(what)
            (self.sound if what == "sound" else self.ready).begin()
        elif what.startswith("number"):
            self.ask_number(what[7:])
        elif what == "help":
            if self.open != "help":
                self._behind = self.open, self.pick
            self.open, self.idle = "help", 0.0
            self.sheet.begin()
            studio.set_toast("", seconds=0)  # an old note would cover the headings
        elif what in ("bar", "list"):
            self._show(what)

    # -- typing ---------------------------------------------------------------------
    def ask(self, title, rows, done, **more):
        """Open the keys. What is open now comes back after that."""
        self.keys.ask(title, rows, done, back=self.open, **more)
        self.open, self.idle = "keys", 0.0

    def ask_number(self, text=""):
        """Jump to a visual by its number."""
        self._show("")
        self._peek = None
        self.ask("Number of a visual", keypad.NUMBER, self._jump, live=self._look_at, button="Go", text=text, most=7, preview=True)
        if text:
            self._look_at(text)

    def _look_at(self, text):
        """Get the visual with the number that has been typed until now."""
        self._peek = None
        if not text:
            return

        def look():
            entries, _, pictures = self._look_up(f"#{text}", "all", 0)
            return (entries[0], pictures.get(entries[0]["id"])) if entries else (None, None)

        def show(found):
            if self.keys.text == text:
                entry, pixels = found
                self._peek = text, entry, None if pixels is None else Texture.from_array(self.gfx.ren, pixels)
        self.later(look, show)

    def _jump(self, text):
        if not text:
            self.close_menu()
            return

        def go(found):
            if not found[0]:
                self.studio.set_toast(f"There is no visual with the number {text}", "bad")
            elif self._play(found[0][0]["id"]) and self.open == "keys":
                self.close_menu()
        if not self.away():
            self.close_menu()
        self.later(lambda: self.lights.library.search(f"#{text}", "all", 0, 1), go)

    def _play(self, number):
        """Show this visual. If something else has the projection, that has to end first, and somebody has to mean it. Returns whether it comes."""
        if self.away():
            whose = self._whose()
            if not self._certain(f"play {number}", REGRET):
                self.studio.set_toast(f"{whose} has visuals of its own. Press again to {'switch it off' if whose == 'The mapping' else 'end it'} and play #{number}.", seconds=REGRET)
                return False
            self.studio.shows.make_room()
        self.studio.show_wish = number
        return True

    def _search(self):
        """Type into the list with a controller."""
        def live(text):
            self.text, self._anew = text, False
            self._turn_to(0)

        def done(_text):
            self.open = "list"
        self.ask("Name or number", keypad.LETTERS, done, live=live, button="Done", text=self.text, small=True)

    def choose(self, pick):
        """Let somebody choose a visual for the mapping."""
        self._show("list")
        self.pick = pick

    def close_menu(self):
        """Close what is open. What was opened from the list or the editor leads back there."""
        if self.open == "keys" and self.keys.back:
            self.open = self.keys.back
        elif self.open == "shapes":
            self.open = "map"
        elif self.open == "effects" and self.effects.back() or self.open == "sound" and self.sound.back() or self.open == "ready" and self.ready.back():
            return
        elif self.open == "help":
            self.open, self.pick = self._behind
        else:
            self.open, self.pick = "map" if self.pick else "", None

    def _about_live(self):
        menu = self.inputs.say(f"Hold {buttons_of(self.inputs.playstation)['menu']}", "Hold Enter", "Hold a finger at the lower edge")
        return f"For the show in front of people: no menu and no note can appear on the projection. {menu} to open this bar then."

    def _asks(self, what):
        """Whether a button asks if somebody is sure."""
        return self._sure[0] == what and self._sure[1] > monotonic()

    def _certain(self, what, seconds=SURE):
        """Whether somebody means it. The first press only asks, and the second one counts if it comes within some ``seconds``."""
        certain = self._asks(what)
        self._sure = ("", 0.0) if certain else (what, monotonic() + seconds)
        return certain

    def _reset(self):
        """All settings as in the beginning."""
        if self._certain("reset"):
            self.studio.reset()
            self.studio.set_toast("All settings are back to their defaults", "good", 4.0)

    @property
    def _regrets(self):
        return self._hidden[1] > monotonic()

    def _hide(self):
        """Never show this visual again. For some seconds the same button brings it back."""
        studio, lights = self.studio, self.lights
        if self._regrets:
            number, self._hidden = self._hidden[0], (None, 0.0)
            self._judge(number, hidden=False)
            lights.recall(number)
            studio.set_toast(f"#{number} is back", "good")
            return
        number = lights.picture.id
        self._hidden = number, monotonic() + REGRET
        self._judge(number, hidden=True)
        studio.show_wish = "next"
        studio.set_toast(f"#{number} is hidden and never comes again. The same button brings it back.", seconds=REGRET)

    def to_default(self, button):
        """One setting as in the beginning. The note tells what that is."""
        said = False if button.default is None or not button.value() else button.default() if callable(button.default) else self.studio.reset(button.default)
        if said is False:
            self.studio.set_toast("This has no default")
            return
        self.studio.set_toast(f"Back to its default. {button.caption}: {said or button.value()}")

    def _go_live(self):
        self.studio.apply({"live": not self.studio.live})
        self.open = ""

    def _go_home(self):
        if self._certain("home"):
            self.studio.running = False

    def _show(self, what):
        self.open, self.idle, self.pick = what, 0.0, None
        if what == "list":
            self._anew = True
            if self._listed == self.studio.show_pool:       # somebody comes back
                self._turn_to(self.page, self.spot)
                return
            self._listed = self.pool = self.studio.show_pool
            self.text = ""
            self._turn_to(0)

    # -- the wall of pictures ----------------------------------------------------------
    @property
    def pages(self):
        return max(1, -(-self.count // (COLUMNS * ROWS)))

    def _turn_to(self, page, spot=0):
        self.page, self.spot = page, spot
        self._wanted = self.text, self.pool, page

    def _look_up(self, text, pool, page):
        library = self.lights.library
        entries, count = library.search(text, pool, page, COLUMNS * ROWS)
        pictures = {}
        for entry in entries:
            try:
                pictures[entry["id"]] = np.asarray(Image.open(BytesIO(library.thumb(entry["id"]) or b"")).convert("RGB"))
            except OSError:
                pass  # some have none
        return entries, count, pictures

    def _fetch(self):
        """Get the pages in the background, and send one picture per frame to the graphics chip."""
        if self._coming is None and self._wanted is not None:
            self._coming, self._wanted = self._worker.submit(self._look_up, *self._wanted), None
        elif self._coming is not None and self._coming.done():
            coming, self._coming = self._coming, None
            try:
                self.entries, self.count, self._pictures = coming.result()
            except sqlite3.Error as error:
                log.error("cannot read the collection: %s", error)
                self.entries, self.count, self._pictures = [], 0, {}
            self.spot = min(self.spot, max(0, len(self.entries) - 1))
        for number, pixels in self._pictures.items():
            if isinstance(pixels, np.ndarray):
                self._pictures[number] = Texture.from_array(self.gfx.ren, pixels)
                break

    def _in_list(self, what):
        last, entry = len(self.entries) - 1, self.entries[self.spot] if self.spot < len(self.entries) else None         # the next page may have been asked for, but not have come yet
        if what == "ok" and entry:
            if self.pick:
                self.pick(entry)
            elif not self._play(entry["id"]):
                return
            self.close_menu()
        elif what == "left" and self.spot > 0:
            self.spot -= 1
        elif what == "right" and self.spot < last:
            self.spot += 1
        elif what == "up" and self.spot >= COLUMNS:
            self.spot -= COLUMNS
        elif what == "down" and self.spot + COLUMNS <= last:
            self.spot += COLUMNS
        elif what in ("page on", "forward", "right", "down"):
            if self.page + 1 < self.pages:
                self._turn_to(self.page + 1, self.spot % COLUMNS if what == "down" else 0)
        elif what in ("page back", "left", "up"):
            if self.page:
                self._turn_to(self.page - 1, COLUMNS * (ROWS - 1) + self.spot % COLUMNS if what == "up" else COLUMNS * ROWS - 1 if what == "left" else 0)
        elif what == "search":
            self._search()
        elif what == "pool":
            self.pool = beside(POOLS, self.pool, 1, around=True)
            self._turn_to(0)
        elif what == "erase" and self.text:
            self.text = self.text[:-1]
            self._turn_to(0)
        elif what in ("like", "hide") and entry:
            opinion = "liked" if what == "like" else "hidden"
            entry[opinion] = not entry[opinion]
            self._judge(entry["id"], **{opinion: entry[opinion]})

    # -- the bar -------------------------------------------------------------------------
    def _in_bar(self, what):
        button = self.buttons[self.focus]
        if what in ("ok", "up", "down", "default") and button.idle and button.idle() and (what != "ok" or button.caption != "Visual"):
            self.studio.set_toast(button.idle(), seconds=5.0)
        elif what in ("left", "right"):
            self.focus = (self.focus + (1 if what == "right" else -1)) % len(self.buttons)
        elif what == "ok":
            button.press()
        elif what in ("up", "down"):
            if button.change:
                button.change(1 if what == "up" else -1)
        elif what == "default":
            self.to_default(button)
        elif what.split()[0] in ("number", "sound", "next", "back", "calmer", "wilder", "ready", "like", "hide"):
            self.do(what)

    # -- the mouse -----------------------------------------------------------------------
    def _under(self, x, y):
        """The number of the button or picture at a place, or None."""
        if self.open == "bar":
            return next((number for number, (middle, wide) in enumerate(self._bar_places()) if abs(x - middle) < wide / 2), None) if abs(y - BAR_Y) < 46 else None
        if self.open in ("map", "keys", "sound", "shapes", "effects", "ready"):
            return {"map": self.map, "keys": self.keys, "sound": self.sound, "shapes": self.shapes, "effects": self.effects, "ready": self.ready}[self.open].under(x, y)
        if self.open == "list":
            column, row = round((x - self._card_at(0)[0]) / STEP_X), round((y - TOP) / STEP_Y)
            at = row * COLUMNS + column
            return at if 0 <= column < COLUMNS and 0 <= row < ROWS and at < len(self.entries) else None
        return None

    def part(self, button, x, middle, wide):
        """What a finger means that is on a button: at its sides, the value before or the next one."""
        side = (x - middle) / wide + 0.5
        return "ok" if not self.inputs.touched or not button.change or SIDES < side < 1 - SIDES else "down" if side < 0.5 else "up"

    def _bar_places(self):
        """(middle, width) of every button. When it gets narrow, those with short words leave more room to those with long ones."""
        count = len(self.buttons)
        if count * PLACE <= W - 10:
            return [(W / 2 + (number - (count - 1) / 2) * PLACE, PLACE) for number in range(count)]
        captions = [button.caption for button in self.buttons]
        wides = [max(LEAST, 9 + 0.86 * self.gfx.width(caption, 18)) for caption in captions]
        more, left, places = (W - 6 - sum(wides)) / count, 3, []
        for wide in wides:
            places.append((left + (wide + more) / 2, wide + more))
            left += wide + more
        return places

    @staticmethod
    def _card_at(spot):
        return W / 2 + (spot % COLUMNS - (COLUMNS - 1) / 2) * STEP_X, TOP + spot // COLUMNS * STEP_Y

    def _touch(self):
        """The left button or a finger came down."""
        x, y = self.inputs.began
        faders = {"effects": self.effects, "sound": self.sound}.get(self.open)
        if self.inputs.touched and self.open in SWIPED and not (faders and faders.pulls(x, y)):
            self._finger = self.open, (x, y), np.zeros(2), False
            if faders:
                faders.let_go()
        else:
            self._click(x, y)

    def _beside(self, x, y):
        """Whether there is nothing to press at a place. A finger closes the page there, because it has no right button."""
        if self.open == "effects":
            return self.effects.beside(x)
        if self.open == "sound":
            return self.sound.beside(x, y)
        return y < H - self.keys.high if self.open == "keys" else self.open in ("shapes", "ready") and self._under(x, y) is None

    def _swipe(self, drags):
        """A finger on a page with more than has room: it goes through the rows, to another page, or it presses when it is lifted."""
        if self._finger is None:
            return
        page, began, way, far = self._finger
        way = way + np.sum([drag[2:] for drag in drags], 0) if drags else way
        far = far or bool(np.abs(way).max() > SLACK)
        lifted, sideways = not self.inputs.held("", "mouse"), abs(way[0]) > abs(way[1])
        if self.open != page:
            self._finger = None
            return
        while far and page != "list" and not sideways and abs(way[1]) >= SCROLL:
            by = -1 if way[1] > 0 else 1        # the page goes along with the finger
            way = np.array((0.0, way[1] + by * SCROLL))
            (self.effects if page == "effects" else self.sound).scroll(by)
        self._finger = None if lifted else (page, began, way, far)
        if lifted and not far:
            self._click(*began)
        elif lifted and np.abs(way).max() > SWIPE and page != "sound" and (sideways or page == "list"):
            what = "page on" if way[0 if sideways else 1] < 0 else "page back"
            self._in_list(what) if page == "list" else self.effects.press(what)

    def _flick(self, dt, pressed, drags):
        """A quick stroke of one finger to the side, on the picture, brings the next visual or the one before."""
        inputs = self.inputs
        if inputs.touched and not self.open and "mouse" in pressed:
            self._flicked = 0.0, np.zeros(2)
        if self._flicked is None:
            return
        seconds, way = self._flicked[0] + dt, self._flicked[1] + np.sum([drag[2:] for drag in drags], 0) if drags else self._flicked[1]
        others = sum(what == "down" for what, *_ in inputs.touches) - ("mouse" in pressed)
        self._flicked = None if self.open or others > 0 or seconds > FLICKED else (seconds, way)
        if self._flicked and not inputs.held("", "mouse"):
            self._flicked = None
            if abs(way[0]) > max(FLICK, 2 * abs(way[1])):
                self.do("next" if way[0] < 0 else "back")

    def _click(self, x, y):
        if self.inputs.touched and self._beside(x, y):
            self.close_menu()
            return
        if self.inputs.touched and self.open == "list" and y < TOP - STEP_Y / 2:
            self._in_list("search" if x < W / 2 else "pool")
            return
        if self.open in ("map", "shapes", "effects", "ready", "sound"):
            {"map": self.map, "shapes": self.shapes, "effects": self.effects, "ready": self.ready, "sound": self.sound}[self.open].touch(x, y)
            return
        under = self._under(x, y)
        if self.open == "keys":
            if under is not None:
                self._focus(under)
                self.keys.press("ok")
            return
        if under is not None:
            self._focus(under)
            (self._in_bar if self.open == "bar" else self._in_list)(self.part(self.buttons[under], x, *self._bar_places()[under]) if self.open == "bar" else "ok")
        elif self.open and not (self.open == "bar" and y > BAR_Y - 130):
            self.close_menu()
        elif not self.open:
            self.lights.steer.splash(x, y)

    def _focus(self, number):
        if self.open == "bar":
            self.focus = number
        elif self.open == "map":
            self.map.focus = number
        elif self.open == "keys":
            self.keys.row, self.keys.at = number
        elif self.open in ("sound", "effects", "ready"):
            {"sound": self.sound, "effects": self.effects, "ready": self.ready}[self.open].focus(number)
        elif self.open == "shapes":
            if not isinstance(number, str):
                self.shapes.spot = number
        else:
            self.spot = number

    def _hover(self, moved):
        """The mouse chooses what it points at, and the lower edge opens the bar."""
        if not moved or self.inputs.pointer is None:
            return
        if self._finger and self._finger[3] or self.open == "effects" and self.effects.pulling or self.open == "sound" and self.sound.pulling:
            return              # a long column would move away under the finger
        x, y = self.inputs.pointer
        if not self.open and not self.studio.live and y > LOW:
            self._show("bar")
        under = self._under(x, y)
        if under is not None:
            self._focus(under)

    def _roll(self, wheel):
        if self.open == "list":
            self._in_list("page back" if wheel > 0 else "page on")
        elif self.open == "bar" and self.buttons[self.focus].change:
            self.buttons[self.focus].change(1 if wheel > 0 else -1)
        elif self.open == "map":
            self.map.press("up" if wheel > 0 else "down")
        elif self.open in ("effects", "sound"):
            (self.effects if self.open == "effects" else self.sound).roll(wheel)
        elif self.open == "ready":
            self.ready.press("up" if wheel > 0 else "down")
        elif self.open == "shapes":
            self.shapes.press("up" if wheel > 0 else "down")
        elif not self.open:
            self._zoom_wheel = max(-1.0, min(1.0, self._zoom_wheel + wheel * 0.5))

    @property
    def _sets_up(self):
        """Whether something is open that is for setting up, or that leads back to it."""
        under = self._behind[0] if self.open == "help" else self.open
        return under in EDITORS or bool(self.pick) or under == "keys" and self.keys.back in EDITORS

    # -- each frame ----------------------------------------------------------------------
    def update(self, dt):
        """Obey the devices."""
        inputs, moved = self.inputs, self.inputs.moved == 0
        inputs.update(dt)
        pressed, typed, drags, wheel = inputs.take()
        self.idle = 0.0 if pressed or typed or wheel or moved else self.idle + dt
        self.sound.rest()
        if self.open in ("map", "effects", "sound") and (drags or inputs.touches or any(inputs.stick(axis) for axis in range(4))):
            self.idle = 0.0
        under, mapping = self._behind[0] if self.open == "help" else self.open, self._sets_up
        if self.open and self.idle > (MAP_PATIENCE if mapping else LONG_PATIENCE if self.open in ("sound", "help", "ready", "list") or under == "keys" and self.keys.back in ("ready", "list") else PATIENCE) or self.studio.live and mapping:
            self.open, self.pick = "", None
        if self.effects.tried and self.open not in ("effects", "help"):
            self.effects.forget()
        self.studio.menu = before = self.open       # the key that opens a menu is not a part of the text
        self._covered = self.studio.show_qr_overlay or self._covered and inputs.holding and not pressed
        if self._covered:
            typed, drags, wheel = "", [], 0
            self._let_go()
        for name in pressed:
            self._press(name)
        if not self._covered:
            self._swipe(drags)
            self._flick(dt, pressed, drags)
        self._hold()
        if typed and before == self.open:
            if before == "list":
                self.text, self._anew = ("" if self._anew else self.text) + typed, False
                self.text = self.text.lstrip()[:40]
                self._turn_to(0)
            elif before == "keys":
                self.keys.type(typed)
            elif before == "shapes" and typed.strip():
                self.shapes.word(typed.strip())
        self._finish()
        while self.studio.desk_wishes:
            self.do(self.studio.desk_wishes.popleft())
        self._hover(moved and not self._covered and (not inputs.touched or "mouse" in pressed or inputs.held("", "mouse") > 0))     # a finger that is lifted points at nothing
        if wheel:
            self._roll(wheel)
        self._steer(dt, drags)
        before, self._edited = self._edited, self._sets_up
        if before and not self._edited:
            self.map.leave()
        self.studio.resting = self.map.resting if self.open == "map" else ""
        if (self.open == "list" or self.open == "keys" and self.keys.back == "list") and self.lights.library is not None:
            self._fetch()
        card, says = self.studio.show_qr_overlay, {"sound": self.sound, "effects": self.effects}.get(self.open)
        self.glass.tell("card" if card else self.open, self.studio.live, says.useful if says and not card else None)

    def wait(self, dt):
        """The projection shows patterns for a camera. Any button ends that."""
        self.inputs.update(dt)
        self.open, self.idle = "map" if self.open == "map" else "", 0.0     # the editor gets what has been found
        if any(name not in PLUGS for name in self.inputs.take()[0]):
            self.studio.finder.stop()

    def give_up(self):
        """Something here has failed. What is open closes, nothing stays held, and what was asked for is forgotten, or it would fail once more."""
        was, self.open, self.pick, self._behind, self.keys.back = self.open, "", None, ("", None), ""
        self.studio.menu = self.studio.resting = ""
        self.studio.desk_wishes.clear()
        self.inputs.take()
        self.lights.steer.let_go()
        self._let_go()
        if was:
            self.studio.set_toast("Something went wrong here, so this page has closed. The show goes on.", "bad", 6.0)

    def wakes(self):
        """Whether somebody presses something while the desk rests after faults. That counts then, and everything else is forgotten."""
        self.inputs.update(0.0)
        if self.studio.desk_wishes or any(name not in PLUGS for name in self.inputs.pressed):
            return True
        self.inputs.take()
        return False

    def _let_go(self):
        """The card lies on top: whatever somebody holds has hold of nothing below it, and does nothing there before it is let go."""
        self._finger = self._flicked = None
        self.inputs.hush()
        self.map.let_go()
        self.effects.let_go()
        self.sound.let_go()

    def _hold(self):
        """While the show is live, holding a button opens the bar. It has to be let go before it counts again."""
        inputs = self.inputs
        held = any(inputs.long(name, LONG_FOR) for name in LONG) or inputs.touched and inputs.began[1] > LOW and inputs.long("mouse", LONG_FOR)
        if held and self._fresh and self.studio.live and not self.open:
            self._show("bar")
        self._fresh = not held

    def _press(self, name):
        if name in PLUGS:
            menu = "Options" if self.inputs.playstation else "Menu"
            new = name == "pad new"
            self.studio.set_toast(f"Controller connected. {menu} opens the bar, {self.inputs.home} shows help." if new else "Controller disconnected", "good" if new else "bad", 5.0, quiet=True)
            return
        if self.studio.show_qr_overlay:
            self._on_card(name)
            return
        if self.open == "keys" and self.keys.back == "shapes" and name in ("pad l1", "pad r1"):      # they have led here as well
            self.shapes.beside_word(1 if name == "pad r1" else -1)
            return
        what = {"bar": BAR, "map": MAP, "keys": keypad.WORDS, "effects": EFFECTS, "sound": SOUND}.get(self.open, MENU).get(name) if self.open else None
        if self.open in ("", "bar"):
            what = what or DIRECT.get(name)
        if self.studio.live and not self.open and what and what.split()[0] in MENUS:
            return
        if self.open == "help" and what in ("page on", "page back"):
            self.sheet.turn(1 if what == "page on" else -1)
        elif self.open == "help" and not name.startswith("stick") and what != "blackout":
            self.close_menu()
        elif self.lights.library is None or what is None:
            return
        elif what == "touch":
            self._touch()
        elif not self.open:
            self.do(what)
        elif what in ("help", "blackout"):
            self.do(what)
        elif what == "close":
            self.close_menu()
        else:
            {"bar": self._in_bar, "map": self.map.press, "list": self._in_list, "keys": self.keys.press, "sound": self.sound.press, "shapes": self.shapes.press,
             "effects": self.effects.press, "ready": self.ready.press}[self.open](what)

    def _on_card(self, name):
        """The code for phones is shown, on top of everything: left and right lead to the other ways, and everything else but the blackout puts it away."""
        way = name.split()[-1]
        if DIRECT.get(name) == "blackout":
            self.do("blackout")
        elif way in ("left", "right") and name != "mouse right" or name == "mouse" and ConnectCard.leads_on(*self.inputs.pointer):
            self.studio.card_wish = -1 if way == "left" else 1
        else:
            self.put_card_away()

    def put_card_away(self):
        studio = self.studio
        studio.show_qr_overlay = False
        if studio.first_password and not studio.live and not self.open:     # somebody begins without a phone
            studio.set_toast(self._way_in(), seconds=8.0)

    def _way_in(self):
        """How to open the bar, with what somebody has in their hand."""
        return self.inputs.say(f"{buttons_of(self.inputs.playstation)['menu']} opens the bar with everything. {self.inputs.home}: help.",
                               "Enter or a right click opens the bar with everything. F1: help.", "Tap the lower edge for the bar with everything. A quick stroke to the side: another visual.")

    def _steer(self, dt, drags):
        """Sticks, keys and the mouse move the picture, a zone of the mapping, or a knob."""
        if self.open in ("map", "effects", "sound") and not self._covered:
            {"map": self.map, "effects": self.effects, "sound": self.sound}[self.open].steer(dt, drags)
        if self.open != "map":
            self.map.grasp.clear()
        inputs, steer, free = self.inputs, self.lights.steer, not self.open and not self._covered
        keys = inputs.held if free else lambda *_: 0
        left_x, left_y = (inputs.stick(axis) if free else 0.0 for axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY))
        right_x, right_y = (inputs.stick(axis) if self.open not in ("map", "effects", "sound") and not self._covered else 0.0 for axis in (pygame.CONTROLLER_AXIS_RIGHTX, pygame.CONTROLLER_AXIS_RIGHTY))
        hand = self.studio.hand
        steer.push_x, steer.push_y = left_x + keys("a", "d") + hand["push_x"], left_y + keys("w", "s") + hand["push_y"]
        steer.turn = right_x + keys("q", "e") + hand["turn"]
        steer.zoom = -right_y + keys("-", "+") + self._zoom_wheel + hand["zoom"]
        steer.swirl = keys("pad l3", "pad r3") + keys("z", "x") + hand["swirl"]
        self._zoom_wheel *= max(0.0, 1 - dt * 4)
        if free:
            for drag in drags:
                steer.stroke(*drag)

    @property
    def tells(self):
        """Whether the open page has a place of its own for notes, so that they cover nothing."""
        return self.open == "sound" and not self.studio.show_qr_overlay

    @property
    def middle(self):
        """The middle of what the menus leave free from left to right."""
        return W / 2 if self.open != "effects" else self.effects.left / 2 - 10 if self.effects.left > EDGE else (W + WIDE + 2 * EDGE) / 2

    def draw(self, dt):
        """Draw the open menu and the pointer over the picture."""
        self.shown = min(1.0, self.shown + dt * 6) if self.open else 0.0
        if self.lights.library is not None and self.open:
            {"bar": self._draw_bar, "list": self._draw_list, "help": self._draw_help, "map": self.map.draw, "keys": self._draw_keys,
             "sound": self.sound.draw, "shapes": self.shapes.draw, "effects": self.effects.draw, "ready": self.ready.draw}[self.open](self.shown)
        said = self._loading()
        if said and not self.open and not self.studio.live:
            self.gfx.keep("loading", (said,), lambda: self._paint_loading(said))
        pointing = self.studio.pointing
        if pointing and self.studio.outlines and not self.open and not self.studio.live and self.studio.plans.on:
            left = pointing[2] - monotonic()
            if left > 0:
                self.map.mark(*pointing[:2], min(1.0, left * 3))
            else:
                self.studio.pointing = None
        if self.inputs.arrow and self.inputs.moved < POINTER and (self.open or not self.studio.live):
            x, y = self.inputs.pointer
            alpha = min(1.0, (POINTER - self.inputs.moved) * 3)
            self.gfx.draw(self.gfx.disc, x, y, 18, color=BLACK, alpha=0.8 * alpha)
            self.gfx.draw(self.gfx.disc, x, y, 10, color=WHITE, alpha=alpha)

    def _paint_loading(self, said):
        """Somebody has pressed something, and the picture takes a moment. So it says at once what comes."""
        gfx = self.gfx
        wide = min(620.0, gfx.width(said, 24)) + 36
        gfx.plate(22 + wide / 2, H - 40, wide, 44, PANEL, 0.9, 4)
        gfx.text(said, 40, H - 40, 24, WHITE, align=0.0, fit=584)

    def _draw_bar(self, alpha):
        studio, picture = self.studio, self.lights.picture
        buttons = [(button.caption, button.value(), button.caption == "Tempo", bool(button.change), bool(button.idle and button.idle())) for button in self.buttons]
        beat = int(studio.clock.bar_position) if studio.clock and studio.clock.tempo else None
        button = self.buttons[self.focus]
        about = button.idle and button.idle() or self.inputs.told(button.about() if callable(button.about) else button.about)
        name = self._whose() if self.away() else self._loading() or (f"#{picture.id}  {picture.name}" if picture else "")
        shown = 1.0, name, about, self._ways(), self.default_hint(button), studio.live, studio.blackout, self.focus, beat, self.inputs.touched, buttons
        self.gfx.keep("bar", shown, lambda: self._paint_bar(*shown), alpha, (1 - alpha) * 24)

    def _ways(self):
        """What works everywhere in the bar."""
        names = buttons_of(self.inputs.playstation)
        return self.inputs.say(f"{names['l1']}, {names['r1']}: sensitivity     {names['l2']}, {names['r2']}: visual     {self.inputs.home}: help", "F1: help     Esc: close", "Tap the picture: close")

    def default_hint(self, button):
        """How to bring back the default of a button, if it has one."""
        return self.inputs.say("Press right stick: default", "Home: default") if button.default is not None and button.value() else ""

    def explain(self, y, about, value, room, default, alpha=1.0):
        """The line above the buttons: what the chosen one is for, or its whole ``value`` if its button has no ``room`` for that."""
        gfx = self.gfx
        if default:
            gfx.text(default, W - 22, y, 20, SOFT, align=1.0, alpha=alpha)
        gfx.text(gfx.told(about, value, 25, room), 22, y, 25, WHITE, align=0.0, alpha=alpha, fit=W - 44 - (gfx.width(default, 20) + 24 if default else 0))

    def _paint_bar(self, alpha, name, about, ways, default, live, blackout, focus, now, finger, buttons):
        gfx, y, places = self.gfx, BAR_Y, self._bar_places()
        gfx.rect(0, y - 110, W, H, PANEL, 0.95 * alpha)
        right = W - (104 if live else 22)
        gfx.text(ways, right, y - 86, 20, SOFT, align=1.0, alpha=alpha)
        gfx.text(name, 22, y - 86, 24, AMBER if name.startswith("Loading ") else SOFT, align=0.0, alpha=alpha, fit=right - gfx.width(ways, 20) - 60)
        self.explain(y - 53, about, buttons[focus][1], places[focus][1] - 12, default, alpha)
        if live:
            gfx.plate(W - 52, y - 86, 64, 28, RED, alpha, 4)
            gfx.text("LIVE", W - 52, y - 86, 20, WHITE, alpha=alpha)
        for number, (caption, value, ticks, changes, idle) in enumerate(buttons):
            (x, wide), chosen = places[number], number == focus
            on = caption == "Blackout" and blackout or caption == "Live" and live
            gfx.plate(x, y + 8, wide - 4, 76, AMBER if chosen else RED if on else KEY, alpha, 6)
            ways = finger and changes
            up = 7 * ways
            seen = alpha * (IDLE if idle else 1.0)
            gfx.text(caption, x, y - 10 - up, 18, BLACK if chosen else WHITE if on else SOFT, alpha=seen, fit=wide - 7)
            gfx.text(value, x, y + 18 - up, 25, BLACK if chosen else WHITE, alpha=seen, fit=wide - 12)
            for sign, side in (("<", -1), (">", 1)) if ways else ():
                gfx.text(sign, x + side * (wide / 2 - 14), y + 34, 24, BLACK if chosen else WHITE, alpha=alpha)
            if ticks and now is not None:   # four little lights, one for each beat of the bar
                room, size = (wide - 48, 6) if ways else (wide - 16, 12)
                for beat in range(4):
                    lit = now == beat
                    gfx.rect(x + (beat - 1.5) * room / 4 - size / 2, y + 36, size, 4, (BLACK if chosen else AMBER) if lit else SOFT, alpha * (1.0 if lit else 0.35))

    def _draw_keys(self, alpha):
        if self.keys.back == "list":
            self._draw_list(1.0)
        elif self.keys.back == "ready":
            self.ready.draw(1.0)
        self.keys.draw(alpha, self.inputs)
        if self.keys.preview:
            self._draw_peek(alpha)

    def _draw_peek(self, alpha):
        """The visual with the number that has been typed until now."""
        gfx, x, y = self.gfx, W / 2 + keypad.SIDE / 2 - 90, H - self.keys.high / 2 - 20
        text, entry, picture = self._peek or ("", None, None)
        if picture is not None:
            gfx.picture(picture, x, y, 320, 180, alpha=alpha)
        elif text:
            gfx.rect(x - 160, y - 90, 320, 180, KEY, alpha)
        name = entry["name"] if entry else "No visual has this number" if text else "The picture of this visual comes here"
        gfx.text(name, x, y + 112 if text else y, 22, WHITE if entry else AMBER if text else SOFT, alpha=alpha, fit=360)
        if entry and entry["strobe"]:
            gfx.text("This one strobes", x, y - 112, 22, AMBER, alpha=alpha)

    def _draw_list(self, alpha):
        pictures = {number: picture for number, picture in self._pictures.items() if isinstance(picture, Texture)}
        cards = [(entry["id"], entry["name"], entry["liked"], entry["hidden"], pictures.get(entry["id"])) for entry in self.entries]
        waiting = self._coming is not None or self._wanted is not None
        names, say = buttons_of(self.inputs.playstation), self.inputs.say
        hint = "" if self.text else say(f"{names['l2']}: search or number", "Type a name or a number", "Tap here: search or number")
        ways = say(f"{names['x']}: all, best, favorites     {names['y']}: favorite, yes or no     {names['l1']}, {names['r1']}: page     {names['b']}: close",
                   "Tab: all, best, favorites     F2: favorite, yes or no     Page up, page down: page     Esc: close", "Tap here: all, best, favorites     Swipe: page     Tap beside the pictures: close")
        none = say(f"No favorites yet. {names['y']} makes one.", "No favorites yet. F2 makes one.", "No favorites yet. The button Favorite in the bar makes one.") if self.pool == "liked" and not self.text else "Nothing found"
        self.gfx.keep("list", (self.text, hint, ways, none, self.pool, self.count, self.page, self.pages, self.spot, waiting, cards), lambda: self._paint_list(1.0, pictures, hint, ways, none), alpha)

    def _paint_list(self, alpha, pictures, hint, ways, none):
        gfx = self.gfx
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(ways, W - 58, 92, 20, SOFT, align=1.0, alpha=alpha)
        gfx.text(self.text or hint, 58, 56, 38, WHITE if self.text else SOFT, align=0.0, alpha=alpha, fit=620)
        gfx.text(f"{POOLS[self.pool]}  {self.count:,}    Page {self.page + 1:,} of {self.pages:,}", W - 58, 56, 26, SOFT, align=1.0, alpha=alpha)
        if not self.entries and self._coming is None and self._wanted is None:
            gfx.text(none, W / 2, TOP + 50, 32, SOFT, alpha=alpha)       # above the keys of a controller
        for spot, entry in enumerate(self.entries):
            x, y = self._card_at(spot)
            chosen, picture = spot == self.spot, pictures.get(entry["id"])
            if chosen:
                gfx.plate(x, y + 11, CARD[0] + 12, CARD[1] + 34, AMBER, alpha, 6)
            if picture is not None:
                gfx.picture(picture, x, y, *CARD, alpha=alpha * (0.3 if entry["hidden"] else 1.0))
            else:
                gfx.rect(x - CARD[0] / 2, y - CARD[1] / 2, *CARD, KEY, alpha)
            if entry["liked"]:
                gfx.plate(x + CARD[0] / 2 - 46, y - CARD[1] / 2 + 16, 80, 22, BLACK, 0.85 * alpha, 4)
                gfx.text("Favorite", x + CARD[0] / 2 - 46, y - CARD[1] / 2 + 16, 18, AMBER, alpha=alpha)
            gfx.text(f"#{entry['id']}  {entry['name']}", x - CARD[0] / 2 + 2, y + CARD[1] / 2 + 13, 18, BLACK if chosen else WHITE, align=0.0, alpha=alpha, fit=CARD[0] - 4)

    def _draw_help(self, alpha):
        behind = self._behind[0]
        self.sheet.draw(alpha, f"map {self.map.page}" if behind == "map" else behind)

    def close(self):
        self.inputs.close()
        self._worker.shutdown(wait=False)
