"""Help at the projection: a picture of the controller with what each button does right now, and a table for keyboard and mouse."""

from collections import namedtuple

import numpy as np

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, SOFT, WHITE
from ..settings import beside
from .paths import track

# What can be done with one entry of a menu. ``about`` says in a line what it is for, and ``default`` brings back how it was in the beginning.
Button = namedtuple("Button", "caption value press change about default idle", defaults=(None, "", None, None))     # ``idle`` returns why the button does nothing now, or ""

XBOX = {"a": "A", "b": "B", "x": "X", "y": "Y", "menu": "Menu", "view": "View", "l1": "LB", "r1": "RB", "l2": "LT", "r2": "RT"}
SONY = {"a": "Cross", "b": "Circle", "x": "Square", "y": "Triangle", "menu": "Options", "view": "Create", "l1": "L1", "r1": "R1", "l2": "L2", "r2": "R2"}
BOTH = {"cross": "Cross pad", "left": "Left stick", "l3": "Press stick", "right": "Right stick", "r3": "Press stick"}
SIDES = ("l2", "l1", "view", "cross", "left", "l3"), ("r2", "r1", "menu", "y", "x", "b", "a", "right", "r3")
_MENU = {"cross": "Choose. Up, down: change", "left": "The same", "a": "Select", "b": "Close", "menu": "Close", "view": "Blackout", "r3": "Back to its default"}
_MAP = {**_MENU, "left": "Move the zone", "right": "Turn, make larger", "l1": "Page before", "r1": "Next page", "l2": "Visual before", "r2": "Another visual", "y": "Next zone"}
SCREENS = {
    "": ("While the show runs", {
        "r2": "Another visual", "l2": "Visual before", "a": "Another visual", "b": "Visual before", "x": "Splash of light", "y": "Favorite, yes or no", "l1": "React less to the music",
        "r1": "React more", "menu": "Open the bar", "view": "Blackout", "cross": "Open the bar", "left": "Push the picture", "right": "Turn and zoom", "l3": "Swirl to the left", "r3": "Swirl to the right"}),
    "bar": ("In the bar", {**_MENU, "r2": "Another visual", "l2": "Visual before", "l1": "React less to the music", "r1": "React more", "y": "Favorite, yes or no"}),
    "list": ("In the library", {
        "cross": "Choose", "left": "The same", "a": "Play it", "b": "Close", "menu": "Close", "x": "All, best, favorites", "y": "Favorite, yes or no", "l1": "Page before", "r1": "Next page",
        "l2": "Search name or number", "r2": "Next page", "view": "Blackout"}),
    "keys": ("While you type", {"cross": "Choose a key", "left": "The same", "a": "Type it", "b": "Cancel", "x": "Delete", "y": "Small, large letters", "menu": "Done", "view": "Blackout"}),
    "sound": ("At the sound mixer", {
        "cross": "Choose. Left, right: level", "left": "The same", "a": "Details", "b": "Back", "x": "The show follows this", "y": "Speakers, or on and off", "l1": "React less, or the one before", "r1": "React more, or the next one",
        "l2": "Solo", "r2": "Speakers, or on and off", "l3": "Sound back, if silent", "right": "Turn the fader", "r3": "Back to its default", "menu": "Close", "view": "Blackout"}),
    "effects": ("Effects", {
        "cross": "Choose. Left, right: change", "left": "The same", "a": "Open, or change", "b": "Back", "x": "On or off", "y": "Undo", "l1": "Layer before", "r1": "Next layer", "l2": "Work earlier",
        "r2": "Work later", "right": "Turn the knob", "r3": "Back to its default", "menu": "Close", "view": "Blackout"}),
    "ready": ("In the ready shows", {"cross": "Choose. Left, right: change", "left": "The same", "a": "Open, or start", "b": "Back", "menu": "Back", "l1": "Page before", "r1": "Next page", "view": "Blackout"}),
    "shapes": ("On the wall of shapes", {"cross": "Choose", "left": "The same", "a": "Take it", "b": "Back", "l1": "Page before", "r1": "Next page", "view": "Blackout"}),
    "map 0": ("Mapping: zones", {**_MAP, "left": "Move zone or corner", "x": "Next corner"}),
    "map 1": ("Mapping: movement", {**_MAP, "left": "Move the point", "right": "Turn, stretch the path", "x": "Next point"}),
    "map 2": ("Mapping: layers", {**_MAP, "x": "Next corner"}),
    "map 3": ("Mapping: save and load", {**_MAP, "x": "Next corner"}),
    "map 4": ("Mapping: shapes that were found", {**{key: _MAP[key] for key in ("cross", "a", "b", "view")}, "a": "Select"}),
}
KEYBOARD = (    # what, keyboard, mouse
    ("Another visual", "Space or right", "Wheel button"), ("Visual before", "Backspace or left", "Side button"), ("Visual by its number", "Type the number", "In the bar"),
    ("Bar with everything", "Enter", "Right click, or lower edge"), ("Bar while live", "Hold Enter", "Hold the right button"), ("Blackout", "Period or 0", "In the bar"),
    ("Favorite", "F", "In the bar"), ("Never show this one again", "Delete", "In the bar"), ("React more or less to the music", "Up, down", "In the bar"),
    ("Hold, loop or shuffle", "O", "In the bar"), ("Library", "L, then type", "In the bar"), ("Sound", "F3", "In the bar"), ("Effects", "F4", "In the bar"),
    ("Mapping", "M", "In the bar"), ("Move, turn and size a shape", "W A S D, Q E, + -", "Drag it, or touch it with two fingers"),
    ("Ready shows", "F5", "In the bar"),
    ("Splash of light", "B", "Click"), ("Push the picture", "W A S D", "Drag"), ("Turn and zoom, swirl", "Q E and + -, Z X", "Wheel"),
    ("Tap the tempo, move the beat", "T, and [ or ]", "In the bar"), ("Sound: end what silences all", "E", "Click the note"), ("Setting back to its default", "Home, in the bar", ""),
)
TOUCH = (       # what, and how a finger does it
    ("Bar with everything", "Tap the lower edge"), ("Bar while live", "Hold a finger at the lower edge"), ("Another visual", "A quick stroke to the left"),
    ("Visual before", "A quick stroke to the right"), ("Splash of light", "Tap the picture"), ("Push the picture", "Draw on it slowly"), ("Lower or higher value", "Tap < or > on a button"),
    ("More rows, another page", "Swipe"), ("Fader", "Drag it"), ("Sound: end what silences all", "Tap the note"), ("Close a page", "Tap beside what is on it"), ("Choose a shape or a corner", "Tap it, in the editor of the mapping"),
    ("Move a shape or a corner", "Drag it"), ("Turn and size a shape", "Take it with two fingers"), ("One more point on a path", "Tap beside the shapes, on the page Movement"),
)
SHEETS = {"pad": "controller", "keys": "keyboard and mouse", "finger": "touch screen"}
SIGNS = {                                                                       # what somebody sees on a page and may not understand
    "map": ("Pi load: how busy the Raspberry Pi is.", "Close to 100 %, the picture begins to stutter."),
    "sound": ("Upper bar: the fader. Lower bar: how loud it is now.", "Green: good. Orange: loud. Red: too loud.", "Gray: nobody can hear it."),
}
_HALF = ((0, -76), (58, -80), (112, -100), (166, -92), (200, -40), (222, 40), (236, 112), (212, 150), (176, 138), (128, 72), (58, 60))
# The signs of a PlayStation controller, as closed lines around the middle of a button.
_ROUND = np.linspace(0, 2 * np.pi, 20, endpoint=False)
_SIGNS = {
    "y": [((0, -7), (7, 5), (-7, 5))], "x": [((-6, -6), (6, -6), (6, 6), (-6, 6))], "b": [np.stack((np.cos(_ROUND), np.sin(_ROUND)), 1) * 7],
    "a": [((-6, -6), (6, 6)), ((-6, 6), (6, -6))],
}
_BODY = np.array((*_HALF, *((-x, y) for x, y in _HALF[:0:-1])), np.float64)


def buttons_of(playstation):
    """What is written on the buttons of the controller."""
    return {**(SONY if playstation else XBOX), **BOTH}


class HelpSheet:
    MIDDLE = W / 2, 400

    def __init__(self, desk):
        self.desk, self.gfx, self.sheet = desk, desk.gfx, "pad"     # which of ``SHEETS`` is shown
        self._outline = np.array(track(tuple(map(tuple, ((_BODY + self.MIDDLE) / (W, H)).tolist())), True, True)[0])

    def begin(self):
        """Open the page for what somebody has in their hand."""
        self.sheet = self.desk.inputs.say("pad", "keys", "finger")

    def _after(self, by=1):
        """Another page. The one for a controller is only there with a controller."""
        sheets = [sheet for sheet in SHEETS if sheet != "pad" or self.desk.inputs.pads]
        return beside(sheets, self.sheet, by, around=True) if self.sheet in sheets else sheets[0]

    def turn(self, by):
        self.sheet = self._after(by)

    def draw(self, alpha, screen):
        inputs, studio = self.desk.inputs, self.desk.studio
        after = SHEETS[self._after()]
        ways = inputs.say(f"{buttons_of(inputs.playstation)['r1']}: {after}     Any other button: back", f"Page down: {after}     Any other key: back", "Tap: back")
        shown = 1.0, screen, self.sheet, inputs.playstation, inputs.home, studio.home, ways
        self.gfx.keep("help", shown, lambda: self._paint(*shown), alpha)

    def _paint(self, alpha, screen, sheet, playstation, button, home, ways):
        gfx, signs = self.gfx, SIGNS.get(screen.partition(" ")[0], ())
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text(ways, W / 2, H - 32, 22, SOFT, alpha=alpha)
        if sheet != "pad" and signs:
            gfx.text(" ".join(signs), 40, H - 66, 22, SOFT, align=0.0, alpha=alpha, fit=W - 80)
        if sheet == "keys":
            self._paint_table(alpha, ("Keyboard and mouse", "Keyboard", "Mouse"), (*KEYBOARD, ("Back to Pi Home", "Hold the Windows key", "In the bar")) if home else KEYBOARD, bool(signs))
            return
        if sheet == "finger":
            self._paint_table(alpha, ("Touch screen", "What a finger does"), (*TOUCH, ("Back to Pi Home", "Tap Pi Home in the bar")) if home else TOUCH, bool(signs))
            return
        title, does = SCREENS.get(screen, SCREENS[""])
        names = buttons_of(playstation)
        gfx.text("What the buttons do", 40, 52, 38, WHITE, align=0.0, alpha=alpha)
        gfx.text(title, 40, 92, 26, AMBER, align=0.0, alpha=alpha)
        gfx.text(f"{button}: help{'.  Hold it: back to Pi Home' if home else ''}", W - 40, 52, 26, WHITE, align=1.0, alpha=alpha)
        self._paint_controller(alpha, playstation)
        for left, keys in zip((40, 884), SIDES, strict=True):
            keys = [key for key in keys if does.get(key)]
            step = min(62, 520 / len(keys))
            for number, key in enumerate(keys):
                y = 408 + (number - (len(keys) - 1) / 2) * step
                gfx.plate(left + 52, y, 104, 40, KEY, alpha, 6)
                gfx.text(names[key], left + 52, y, 22, AMBER, alpha=alpha, fit=94)
                gfx.text(does[key], left + 118, y, 25, WHITE, align=0.0, alpha=alpha, fit=236)
        for number, line in enumerate(signs):
            gfx.text(line, W / 2, 598 + number * 28, 22, SOFT, alpha=alpha, fit=470)

    def _paint_controller(self, alpha, playstation):
        gfx, (x, y) = self.gfx, self.MIDDLE
        for side in -1, 1:
            gfx.plate(x + side * 136, y - 152, 84, 30, KEY, alpha, 10)
            gfx.text(("L2", "R2")[side > 0] if playstation else ("LT", "RT")[side > 0], x + side * 136, y - 152, 18, SOFT, alpha=alpha)
            gfx.plate(x + side * 136, y - 118, 104, 24, KEY, alpha, 8)
            gfx.text(("L1", "R1")[side > 0] if playstation else ("LB", "RB")[side > 0], x + side * 136, y - 118, 16, SOFT, alpha=alpha)
            gfx.plate(x + side * 40, y - 38, 26, 16, KEY, alpha, 6)
        self.desk.map.line(self._outline, SOFT, alpha, 3, under=False, open_end=True)
        gfx.draw(gfx.disc, x, y - 52, 34, color=AMBER, alpha=alpha)
        stick, cross = ((-62, 26), (-128, -30)) if playstation else ((-128, -30), (-62, 26))
        for (dx, dy), letter in (stick, "L"), ((62, 26), "R"):
            gfx.draw(gfx.disc, x + dx, y + dy, 58, color=SOFT, alpha=0.5 * alpha)
            gfx.draw(gfx.disc, x + dx, y + dy, 46, color=KEY, alpha=alpha)
            gfx.text(letter, x + dx, y + dy, 20, WHITE, alpha=alpha)
        for wide, high in (52, 18), (18, 52):
            gfx.plate(x + cross[0], y + cross[1], wide, high, SOFT, alpha, 4)
        for (dx, dy), letter in zip(((128, -62), (96, -30), (160, -30), (128, 2)), "YXBA", strict=True):
            gfx.draw(gfx.disc, x + dx, y + dy, 30, color=KEY, alpha=alpha)
            if not playstation:
                gfx.text(letter, x + dx, y + dy, 20, WHITE, alpha=alpha)
                continue
            for sign in _SIGNS[letter.lower()]:
                self.desk.map.line(np.asarray(sign, np.float64) + (x + dx, y + dy), WHITE, alpha, 2, under=False)

    def _paint_table(self, alpha, titles, lines, short):
        """``short``: there is one more line below the table."""
        gfx, high, places = self.gfx, min(36, (530 if short else 560) / len(lines)), (40, 500, 850)[:len(titles)]
        for x, title in zip(places, titles, strict=True):
            gfx.text(title, x, 56, 32, WHITE, align=0.0, alpha=alpha)
        for number, line in enumerate(lines):
            y = 104 + number * high
            gfx.rect(40, y - high / 2, W - 80, 1, SOFT, 0.25 * alpha)
            for x, end, words in zip(places, (*places[1:], W - 30), line, strict=True):
                gfx.text(words, x, y, 24, SOFT if x == places[0] else WHITE, align=0.0, alpha=alpha, fit=end - x - 10)
