"""Help at the projection: a picture of the controller with what each button does right now, and a table for keyboard and mouse."""

from collections import namedtuple

import numpy as np

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, KEY, SOFT, WHITE
from .paths import track

# What can be done with one entry of a menu. ``about`` says in a line what it is for, and ``default`` brings back how it was in the beginning.
Button = namedtuple("Button", "caption value press change about default idle", defaults=(None, "", None, None))     # ``idle`` returns why the button does nothing now, or ""

XBOX = {"a": "A", "b": "B", "x": "X", "y": "Y", "menu": "Menu", "view": "View", "l1": "LB", "r1": "RB", "l2": "LT", "r2": "RT"}
SONY = {"a": "Cross", "b": "Circle", "x": "Square", "y": "Triangle", "menu": "Options", "view": "Create", "l1": "L1", "r1": "R1", "l2": "L2", "r2": "R2"}
BOTH = {"cross": "Cross pad", "left": "Left stick", "l3": "Press stick", "right": "Right stick", "r3": "Press stick"}
SIDES = ("l2", "l1", "view", "cross", "left", "l3"), ("r2", "r1", "menu", "y", "x", "b", "a", "right", "r3")
_MENU = {"cross": "Choose. Up, down: change", "left": "The same", "a": "Select", "b": "Close", "menu": "Close", "view": "Blackout", "r3": "Back to its default"}
_MAP = {**_MENU, "left": "Move the zone", "right": "Turn, make larger", "l1": "Page before", "r1": "Next page", "l2": "Visual before", "r2": "Next visual", "y": "Next zone"}
SCREENS = {
    "": ("While the show runs", {
        "r2": "Next visual", "l2": "Visual before", "a": "Next visual", "b": "Visual before", "x": "Splash of light", "y": "Favorite, yes or no", "l1": "React less to the music",
        "r1": "React more", "menu": "Open the bar", "view": "Blackout", "cross": "Open the bar", "left": "Push the picture", "right": "Turn and zoom", "l3": "Swirl to the left", "r3": "Swirl to the right"}),
    "bar": ("In the bar", {**_MENU, "r2": "Next visual", "l2": "Visual before", "r1": "Next visual", "l1": "Visual before", "y": "Favorite, yes or no"}),
    "list": ("In the library", {
        "cross": "Choose", "left": "The same", "a": "Play it", "b": "Close", "menu": "Close", "x": "All, best, favorites", "y": "Favorite, yes or no", "l1": "Page before", "r1": "Next page",
        "l2": "Search name or number", "r2": "Next page", "view": "Blackout"}),
    "keys": ("While you type", {"cross": "Choose a key", "left": "The same", "a": "Type it", "b": "Cancel", "x": "Delete", "y": "Small, large letters", "menu": "Done", "view": "Blackout"}),
    "sound": ("At the sound mixer", {
        "cross": "Choose. Left, right: level", "left": "The same", "a": "Tone, sides and more", "b": "Back", "x": "It moves the picture", "y": "Mute", "l1": "React less, or the one before", "r1": "React more, or the next one",
        "l2": "Solo", "r2": "Speakers", "right": "Turn the fader", "r3": "Back to its default", "menu": "Close", "view": "Blackout"}),
    "effects": ("Effects", {
        "cross": "Choose. Left, right: change", "left": "The same", "a": "Open, or change", "b": "Back", "x": "On or off", "y": "Undo", "l1": "Layer before", "r1": "Next layer", "l2": "Work earlier",
        "r2": "Work later", "right": "Turn the knob", "r3": "Back to its default", "menu": "Close", "view": "Blackout"}),
    "ready": ("In the ready shows", {"cross": "Choose. Left, right: change", "left": "The same", "a": "Open, or start", "b": "Back", "menu": "Back", "l1": "Page before", "r1": "Next page", "view": "Blackout"}),
    "shapes": ("On the wall of shapes", {"cross": "Choose", "left": "The same", "a": "Take it", "b": "Back", "l1": "Page before", "r1": "Next page", "view": "Blackout"}),
    "map 0": ("Mapping: zones", {**_MAP, "left": "Move zone or corner", "x": "Next corner"}),
    "map 1": ("Mapping: movement", {**_MAP, "left": "Move the point", "right": "Turn, stretch the path", "x": "Next point"}),
    "map 2": ("Mapping: layers", {**_MAP, "x": "Next corner", "l2": "Visual before", "r2": "Next visual"}),
    "map 3": ("Mapping: save and load", {**_MAP, "x": "Next corner"}),
    "map 4": ("Mapping: shapes that were found", {**{key: _MAP[key] for key in ("cross", "a", "b", "view")}, "a": "Select"}),
}
KEYBOARD = (    # what, keyboard, mouse
    ("Next visual", "Space or right", "Wheel button"), ("Visual before", "Backspace or left", "Side button"), ("Visual by its number", "Type the number", "In the bar"),
    ("Bar with everything", "Enter", "Right click, or lower edge"), ("Bar while live", "Hold Enter", "Hold the right button"), ("Blackout", "Period or 0", "In the bar"),
    ("Favorite", "F", "In the bar"), ("Never show this one again", "Delete", "In the bar"), ("React more or less to the music", "Up, down", "In the bar"),
    ("Hold, loop or shuffle", "O", "In the bar"), ("Library", "L, then type", "In the bar"), ("Sound", "F3", "In the bar"), ("Effects", "F4", "In the bar"),
    ("Mapping", "M", "In the bar"), ("Move, turn and size a shape", "W A S D, Q E, + -", "Drag it, or touch it with two fingers"),
    ("Ready shows", "F5", "In the bar"),
    ("Splash of light", "B", "Click"), ("Push the picture", "W A S D", "Drag"), ("Turn and zoom, swirl", "Q E and + -, Z X", "Wheel"),
    ("Tap the tempo, move the beat", "T, and [ or ]", "In the bar"), ("Setting back to its default", "Home, in the bar", ""),
)
TOUCH = "On a touch screen, one finger moves", "a shape or a corner. Two fingers", "move, turn and size a shape."      # on the pages of the mapping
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
        self.desk, self.gfx, self.table = desk, desk.gfx, False     # whether the table for the keyboard is shown
        self._outline = np.array(track(tuple(map(tuple, ((_BODY + self.MIDDLE) / (W, H)).tolist())), True, True)[0])

    def begin(self, *, pad):
        self.table = not pad

    def draw(self, alpha, screen):
        inputs, studio = self.desk.inputs, self.desk.studio
        shown = 1.0, screen, self.table, inputs.playstation, inputs.home, studio.home, bool(inputs.pads)
        self.gfx.keep("help", shown, lambda: self._paint(*shown), alpha)

    def _paint(self, alpha, screen, table, playstation, button, home, pads):
        gfx = self.gfx
        gfx.screen(BLACK, 0.92 * alpha)
        if table:
            self._paint_table(alpha, buttons_of(playstation)["r1"] if pads else "", home)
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
        for number, line in enumerate(TOUCH if screen.startswith("map") else ()):
            gfx.text(line, W / 2, 584 + number * 28, 22, SOFT, alpha=alpha, fit=470)
        gfx.text(f"{names['r1']}: keyboard and mouse     Any other button: back", W / 2, H - 36, 22, SOFT, alpha=alpha)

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

    def _paint_table(self, alpha, button, home):
        gfx, lines = self.gfx, KEYBOARD
        if home:
            lines = (*lines, ("Back to Pi Home", "Hold the Windows key", "In the bar"))
        high = min(36, 560 / len(lines))
        for x, title in zip((40, 500, 850), ("Keyboard and mouse", "Keyboard", "Mouse"), strict=True):
            gfx.text(title, x, 56, 32, WHITE, align=0.0, alpha=alpha)
        for number, line in enumerate(lines):
            y = 104 + number * high
            gfx.rect(40, y - high / 2, W - 80, 1, SOFT, 0.25 * alpha)
            for x, words, color in zip((40, 500, 850), line, (SOFT, WHITE, WHITE), strict=True):
                gfx.text(words, x, y, 24, color, align=0.0, alpha=alpha, fit=390)
        gfx.text(f"{button}: help with the controller     Any key: back" if button else "Any key: back", W / 2, H - 30, 22, SOFT, alpha=alpha)
