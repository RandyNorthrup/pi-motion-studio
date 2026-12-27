"""The gallery of ready shows at the projection: choose one, type the words for it, and make it your own."""

from io import BytesIO

import numpy as np
from PIL import Image

from ..engine.render import SCREEN_H as H, SCREEN_W as W, Texture
from ..gfx import AMBER, BLACK, KEY, PANEL, SOFT, WHITE
from . import keypad
from .checks import Mistake
from .helpsheet import buttons_of
from .shows import CATALOG, GROUPS, PICTURES

COLUMNS = 5
CARD, STEP_X, STEP_Y, TOP = (224, 126), 240, 178, 196
TABS = 58, 230                  # the left edges of the names of the groups, for the mouse
ROW, ROW_X, ROW_W, ROWS_TOP = 58, 908, 628, 178     # the lines beside the large picture
LARGE = 480, 270
STRIP_Y, PLACE = 662, 246       # the line of buttons after a show has begun
PATIENCE = 12.0                 # seconds until this line closes by itself
NUMBERS = {key: number for number, key in enumerate(CATALOG, 1)}


def _picture(key, size=None):
    """The picture of a show, or a dark one if the file is missing."""
    try:
        image = Image.open(BytesIO((PICTURES / f"{key}.jpg").read_bytes())).convert("RGB")
    except OSError:
        image = Image.new("RGB", LARGE, KEY)
    return np.asarray(image.resize(size, Image.Resampling.LANCZOS) if size else image)


class ReadyDesk:
    """Three pages: the ``wall`` of pictures, the ``card`` of one show, and the ``strip`` with what to do next while the show runs."""

    def __init__(self, desk):
        self.desk, self.gfx, self.shows = desk, desk.gfx, desk.studio.shows
        self.page, self.group, self.spot, self.row = "wall", 0, 0, 0
        self.key, self.words = "", {}           # of the card, and what its fields hold
        self._pictures, self._large, self._asked = {}, None, False

    def begin(self):
        """Open the line of the show that is on, or else the wall."""
        on = self.shows.on()
        self.page, self.row = "strip" if on else "wall", 0
        if on:
            self.group = tuple(GROUPS).index(CATALOG[on].group)
            self.spot = self._keys().index(on)
        if not self._asked:
            self._asked = True
            self.desk.later(lambda: {key: _picture(key, CARD) for key in CATALOG}, self._pictures.update)

    def _keys(self):
        """The shows on this page of the wall."""
        group = tuple(GROUPS)[self.group]
        return [key for key, show in CATALOG.items() if show.group == group]

    def back(self):
        """From a card back to the wall. The line closes. Returns whether there was a way back."""
        if self.page != "card":
            return False
        self.page = "wall"
        return True

    # -- the card -------------------------------------------------------------------------------
    def _open(self, key):
        self.page, self.key, self.row, self.words, self._large = "card", key, 0, self.shows.words(key), None

        def show(pixels):
            if self.key == key:
                self._large = Texture.from_array(self.gfx.ren, pixels)
        self.desk.later(lambda: _picture(key), show)

    def _rows(self):
        """What can be done on a card: (what, caption, value, explanation)."""
        on = self.shows.on() == self.key
        fields = CATALOG[self.key].fields
        yield "start", "Start" if not on else "Use these words" if fields else "Start again", "", "The show begins at once. What you have now is not lost: it comes back when the show ends."
        for field in fields:
            value = self.words[field.key]
            if field.options:
                yield field.key, field.label, dict(field.options)[value], "Left and right change it."
            else:
                yield field.key, field.label, value or "Empty", "Press to type. Empty is fine too." if not field.usual() else "Press to type something else."
        if on:
            yield "map", "Make it yours", "", "Opens the editor. Move, change or delete everything, and save it under a name."
        if on:
            yield "end", "End this show", "", "What was there before comes back."

    def _change(self, field, by):
        """Another one of the things that a field offers."""
        values = [value for value, _ in field.options]
        self.words[field.key] = values[(values.index(self.words[field.key]) + by) % len(values)]

    def _type(self, field, text=None):
        """Type the words of a field."""
        desk = self.desk

        def done(typed):
            desk.open = "ready"
            try:
                self.words[field.key] = field.read(typed)
            except Mistake as mistake:
                desk.studio.set_toast(str(mistake), "bad", 5.0)
                self._type(field, typed)
        text = self.words[field.key] if text is None else text
        desk.ask(field.label, keypad.NUMBER if field.digits else keypad.NAMES, done, text=text, most=field.most, small=bool(text))

    def _do(self, what, by=0):
        desk, studio = self.desk, self.desk.studio
        field = next((field for field in CATALOG[self.key].fields if field.key == what), None) if self.key else None
        if field and field.options:
            self._change(field, by or 1)
        elif by:
            return
        elif field:
            self._type(field)
        elif what == "start":
            self._start()
        elif what == "words":
            self._open(self.shows.on())
            self.row = 1        # the first of the words
        elif what == "wall":
            self.page = "wall"
        elif what == "next":
            studio.show_wish = "next"
        elif what == "map":
            if studio.live:
                studio.set_toast("The editor is locked while Live is on")
            desk.do("map")
        elif what == "end":
            title = CATALOG[self.shows.on()].title if self.shows.on() else ""
            if self.shows.end():
                studio.set_toast(f"{title} has ended. {f'Your changes are saved as {self.shows.kept}.' if self.shows.kept else 'It is as it was before.'}", "good")
            desk.open = ""
        elif what == "done":
            desk.open = ""

    def _start(self):
        desk, title = self.desk, CATALOG[self.key].title
        try:
            self.shows.start(self.key, self.words)
        except Mistake as mistake:
            desk.studio.set_toast(str(mistake), "bad", 5.0)
            return
        self.page, self.row, desk.idle = "strip", 0, 0.0
        if desk.studio.live:        # no menu in front of people
            desk.open = ""
        else:
            desk.studio.set_toast(f"{title} begins", "good")

    # -- the line after the start -------------------------------------------------------------------
    def _buttons(self):
        """(what, caption, explanation) of the line."""
        parts, show = self.shows.parts(), CATALOG.get(self.shows.on())
        yield "done", "Done", "Closes this line. The show goes on. The button Shows in the bar opens the line again."
        key = self.desk.inputs.say(buttons_of(self.desk.inputs.playstation)["r2"], "Space", "A quick stroke to the left")
        yield "next", "Next part" if len(parts) > 1 else "Another visual", f"{'Goes on through ' + ', '.join(parts) if len(parts) > 1 else 'Brings another visual'}. {key} does that too while no menu is open."
        if show and show.fields:
            yield "words", "Words", "Change the name and the other words of this show."
        yield "map", "Make it yours", "Opens the editor. Move, change or delete everything, and save it under a name."
        yield "wall", "All shows", "The wall with all shows, to start another one."
        yield "end", "End this show", f"What was there before comes back. It is also saved as {self.shows.kept}." if self.shows.kept and self.shows.can_go_back else "What was there before comes back."

    # -- what people do -----------------------------------------------------------------------------
    def press(self, what):
        {"wall": self._on_wall, "card": self._on_card, "strip": self._on_strip}[self.page](what)

    def _on_wall(self, what):
        keys = self._keys()
        last = len(keys) - 1
        if what in ("page on", "page back", "forward", "search", "pool"):
            self.group, self.spot = (self.group + (-1 if what in ("page back", "search") else 1)) % len(GROUPS), 0
        elif what == "ok":
            self._open(keys[self.spot])
        elif what in ("left", "right"):
            spot = self.spot + (1 if what == "right" else -1)
            if 0 <= spot <= last:
                self.spot = spot
            else:           # over the edge to the other group
                self.group = (self.group + 1) % len(GROUPS)
                self.spot = 0 if what == "right" else len(self._keys()) - 1
        elif what == "up" and self.spot >= COLUMNS:
            self.spot -= COLUMNS
        elif what == "down" and self.spot // COLUMNS < last // COLUMNS:
            self.spot = min(last, self.spot + COLUMNS)

    def _on_card(self, what):
        rows = list(self._rows())
        self.row = min(self.row, len(rows) - 1)
        if what in ("up", "down"):
            self.row = (self.row + (1 if what == "down" else -1)) % len(rows)
        elif what == "ok":
            self._do(rows[self.row][0])
        elif what in ("left", "right"):
            self._do(rows[self.row][0], 1 if what == "right" else -1)
        elif what in ("page on", "page back"):      # the next show without a way back over the wall
            keys = self._keys()
            self.spot = (keys.index(self.key) + (1 if what == "page on" else -1)) % len(keys)
            self._open(keys[self.spot])

    def _on_strip(self, what):
        buttons = list(self._buttons())
        self.row = min(self.row, len(buttons) - 1)
        if what in ("left", "right"):
            self.row = (self.row + (1 if what == "right" else -1)) % len(buttons)
        elif what == "ok":
            self._do(buttons[self.row][0])
        elif what in ("page on", "forward"):
            self._do("next")

    # -- the mouse -----------------------------------------------------------------------------------
    def _card_at(self, spot):
        return W / 2 + (spot % COLUMNS - (COLUMNS - 1) / 2) * STEP_X, TOP + spot // COLUMNS * STEP_Y

    @staticmethod
    def _place(count):
        """How much room each of so many buttons has."""
        return min(PLACE, (W - 20) / count)

    def _button_at(self, number, count):
        return W / 2 + (number - (count - 1) / 2) * self._place(count)

    def under(self, x, y):
        """What is at a place: a number, "tab 0" or "tab 1", or None."""
        if self.page == "strip":
            count = len(list(self._buttons()))
            at = round((x - self._button_at(0, count)) / self._place(count))
            return at if abs(y - STRIP_Y) < 30 and 0 <= at < count else None
        if self.page == "card":
            at = round((y - ROWS_TOP) / ROW)
            return at if abs(x - ROW_X) < ROW_W / 2 and 0 <= at < len(list(self._rows())) else None
        if 74 < y < 118:
            return f"tab {int(x > TABS[1] - 12)}"
        column, row = round((x - self._card_at(0)[0]) / STEP_X), round((y - TOP) / STEP_Y)
        spot = row * COLUMNS + column
        return spot if 0 <= column < COLUMNS and row >= 0 and spot < len(self._keys()) else None

    def focus(self, under):
        if isinstance(under, str):
            return
        if self.page == "wall":
            self.spot = under
        else:
            self.row = under

    def touch(self, x, y):
        under = self.under(x, y)
        if isinstance(under, str):
            self.group, self.spot = int(under[-1]), 0
        elif under is not None:
            self.focus(under)
            self.press("ok")
        elif self.page == "strip" and y < STRIP_Y - 110:
            self.desk.open = ""

    # -- how it looks -------------------------------------------------------------------------------
    def draw(self, alpha):
        for key, pixels in self._pictures.items():
            if isinstance(pixels, np.ndarray):      # one in each frame
                self._pictures[key] = Texture.from_array(self.gfx.ren, pixels)
                break
        if self.page == "strip" and self.desk.idle > PATIENCE:
            self.desk.open = ""
            return
        {"wall": self._draw_wall, "card": self._draw_card, "strip": self._draw_strip}[self.page](alpha)

    def _draw_wall(self, alpha):
        keys = self._keys()
        pictures = {key: picture for key in keys if isinstance(picture := self._pictures.get(key), Texture)}
        names = buttons_of(self.desk.inputs.playstation)
        ways = self.desk.inputs.say(f"{names['l1']}, {names['r1']}: the other page     {names['b']}: close", "Page up, page down: the other page     Esc: close", "Tap beside the shows: close")
        shown = alpha, self.group, self.spot, self.shows.on(), ways, tuple(pictures.values())
        self.gfx.keep("ready", ("wall", *shown), lambda: self._paint_wall(alpha, keys, pictures, ways))

    def _paint_wall(self, alpha, keys, pictures, ways):
        gfx, on = self.gfx, self.shows.on()
        gfx.screen(BLACK, 0.93 * alpha)
        gfx.text("Ready shows", 58, 48, 40, WHITE, align=0.0, alpha=alpha)
        gfx.text("Nothing is lost: when a show ends, what you have now comes back.", W - 58, 48, 22, SOFT, align=1.0, alpha=alpha)
        for number, name in enumerate(GROUPS.values()):
            gfx.text(name, TABS[number], 96, 28, AMBER if number == self.group else SOFT, align=0.0, alpha=alpha)
        gfx.text(ways, W - 58, 96, 20, SOFT, align=1.0, alpha=alpha)
        for spot, key in enumerate(keys):
            x, y = self._card_at(spot)
            chosen = spot == self.spot
            if chosen:
                gfx.plate(x, y + 12, CARD[0] + 12, CARD[1] + 36, AMBER, alpha, 6)
            if key in pictures:
                gfx.picture(pictures[key], x, y, *CARD, alpha=alpha)
            else:
                gfx.rect(x - CARD[0] / 2, y - CARD[1] / 2, *CARD, KEY, alpha)
            if key == on:
                gfx.plate(x + CARD[0] / 2 - 34, y - CARD[1] / 2 + 16, 56, 22, BLACK, 0.85 * alpha, 4)
                gfx.text("On", x + CARD[0] / 2 - 34, y - CARD[1] / 2 + 16, 18, AMBER, alpha=alpha)
            gfx.text(f"{NUMBERS[key]}  {CATALOG[key].title}", x - CARD[0] / 2 + 2, y + CARD[1] / 2 + 15, 21, BLACK if chosen else WHITE, align=0.0, alpha=alpha, fit=CARD[0] - 4)

    def _wrapped(self, text, size, wide):
        """A text in lines that are not longer than ``wide``."""
        lines = [""]
        for word in text.split():
            longer = f"{lines[-1]} {word}".strip()
            if self.gfx.width(longer, size) > wide and lines[-1]:
                lines.append(word)
            else:
                lines[-1] = longer
        return lines

    def _draw_card(self, alpha):
        rows, names = list(self._rows()), buttons_of(self.desk.inputs.playstation)
        self.row = min(self.row, len(rows) - 1)
        ways = self.desk.inputs.say(f"{names['b']}: all shows     {names['l1']}, {names['r1']}: the next one", "Esc: all shows     Page up, page down: the next one", "Tap beside the rows: all shows")
        about, typing = self.desk.inputs.told(rows[self.row][3]), self.desk.open == "keys"
        shown = alpha, self.key, self.row, tuple(rows), about, ways, self._large, typing
        self.gfx.keep("ready", ("card", *shown), lambda: self._paint_card(alpha, rows, about, ways, typing))

    def _paint_card(self, alpha, rows, about, ways, typing):
        gfx, show, left = self.gfx, CATALOG[self.key], 58
        gfx.screen(BLACK, 0.93 * alpha)
        gfx.text(show.title, left, 72, 46, WHITE, align=0.0, alpha=alpha, fit=1000)
        if self._large is not None:
            gfx.picture(self._large, left + LARGE[0] / 2, 149 + LARGE[1] / 2, *LARGE, alpha=alpha)
        else:
            gfx.rect(left, 149, *LARGE, KEY, alpha)
        for number, (_, caption, value, _about) in enumerate(rows[:3] if typing else rows):     # the keys cover the rest
            y, chosen = ROWS_TOP + number * ROW, number == self.row
            gfx.plate(ROW_X, y, ROW_W, ROW - 6, AMBER if chosen else KEY, alpha, 6)
            gfx.text(caption, ROW_X - ROW_W / 2 + 20, y, 26, BLACK if chosen else WHITE if not value else SOFT, align=0.0, alpha=alpha, fit=210 if value else 560)
            if value:
                gfx.text(value, ROW_X + ROW_W / 2 - 20, y, 26, BLACK if chosen else WHITE, align=1.0, alpha=alpha, fit=360)
        if typing:
            return
        examples = " The words in the picture are examples." if any(field.key.startswith("name") for field in show.fields) else ""
        for number, line in enumerate(self._wrapped(show.about + examples, 23, LARGE[0])):
            gfx.text(line, left, 446 + number * 30, 23, SOFT, align=0.0, alpha=alpha)
        gfx.text(about, ROW_X - ROW_W / 2, ROWS_TOP + len(rows) * ROW + 4, 22, WHITE, align=0.0, alpha=alpha, fit=ROW_W)
        gfx.text(ways, W - 58, H - 36, 22, SOFT, align=1.0, alpha=alpha)

    def _draw_strip(self, alpha):
        buttons = list(self._buttons())
        self.row = min(self.row, len(buttons) - 1)
        show = CATALOG.get(self.shows.on())
        shown = alpha, show.title if show else "", self.row, tuple(buttons)
        self.gfx.keep("ready", ("strip", *shown), lambda: self._paint_strip(*shown))

    def _paint_strip(self, alpha, title, chosen, buttons):
        gfx = self.gfx
        gfx.rect(0, STRIP_Y - 112, W, H, PANEL, 0.95 * alpha)
        gfx.text(f"{title} is on" if title else "Ready shows", 28, STRIP_Y - 86, 26, AMBER, align=0.0, alpha=alpha, fit=700)
        gfx.text(buttons[chosen][2], 28, STRIP_Y - 52, 24, WHITE, align=0.0, alpha=alpha, fit=W - 56)
        for number, (_, caption, _about) in enumerate(buttons):
            x = self._button_at(number, len(buttons))
            gfx.plate(x, STRIP_Y + 4, self._place(len(buttons)) - 10, 52, AMBER if number == chosen else KEY, alpha, 6)
            gfx.text(caption, x, STRIP_Y + 4, 26, BLACK if number == chosen else WHITE, alpha=alpha, fit=self._place(len(buttons)) - 30)
