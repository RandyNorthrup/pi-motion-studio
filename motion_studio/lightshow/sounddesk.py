"""The sound at the projection itself: what the show listens to, phones, and where their music comes out.

Two columns, for a controller, a keyboard or a mouse. On the left is what comes in, on the right what goes out.
"""

from collections import namedtuple
from time import monotonic

from ..engine.render import SCREEN_H as H, SCREEN_W as W
from ..gfx import AMBER, BLACK, GREEN, KEY, SOFT, WHITE

KINDS = {"computer": "Computer", "phone": "Bluetooth", "line": "USB", "camera": "Webcam"}
LEFT, WIDE, FIRST, STEP, ROWS = 58, 566, 156, 52, (8, 11)     # of the columns. The level is below the first one.
SCAN = 3.0                  # seconds that a search is given
QUIET = 4.0                 # seconds without sound until somebody should know
NOTHING = ("Nothing that gives sound is connected.", "Plug a recorder, an audio interface or a webcam", "into the Raspberry Pi and switch it on.",
           "It appears here by itself.")
SILENT = "It is connected, but silent. Is the music on, and the level up?"

Row = namedtuple("Row", "key label hint press on", defaults=(None, False))      # without ``press`` it is a heading


class SoundDesk:
    """A part of the desk: it is asked while ``desk.open`` is "sound"."""

    def __init__(self, desk):
        self.desk, self.studio, self.gfx = desk, desk.studio, desk.gfx
        self.column, self.key = 0, ["", ""]     # which column, and which row in each
        self._scan, self._before, self._heard, self._sure = 0.0, set(), 0.0, ("", 0.0)

    @property
    def ears(self):
        return self.desk.lights.ears

    # -- what there is --------------------------------------------------------------------------
    def rows(self, column):
        return self._inputs() if column == 0 else self._outputs()

    def _inputs(self):
        studio, ears = self.studio, self.ears
        now = ears.source.input if ears.source else None
        chosen = studio.input if any(sound.id == studio.input for sound in ears.found) else ""
        yield Row("best", "Automatic", f"The best one: {now.name}" if now and not chosen else "The best one", lambda: self._listen("", ""), not chosen)
        for sound in list(ears.found):
            stranger = sound.kind == "computer" and sound.id not in studio.computers
            hint = "New" if stranger else "Not working" if ears.failed(sound.id) else KINDS[sound.kind]
            yield Row(sound.id, sound.name, hint, lambda sound=sound: self._listen(sound.id, sound.name), sound.id == chosen)
        yield Row("scan", "Scan again", "Searching..." if self._scan > monotonic() else "", self.scan)

    def _outputs(self):
        ears, bluetooth = self.ears, self.ears.bluetooth
        yield Row("", "Phones, with Bluetooth", "")
        if bluetooth and bluetooth.ready:
            left = bluetooth.visible
            yield Row("pair", "Stop waiting" if left else "Connect a phone", f"{left} s left" if left else "", lambda: self._pair(not left), bool(left))
            for address, name, on in list(bluetooth.paired):
                sure = self._sure[0] == address and self._sure[1] > monotonic()
                yield Row(address, name, "Press again to forget" if sure else "Connected" if on else "Known", lambda address=address, name=name: self._forget(address, name))
        else:
            yield Row("none", "No Bluetooth found", "", lambda: None)
        yield Row("", "The music of a phone comes out here", "")
        speaker = "off" if self.studio.speaker == "off" else ears._speaker()
        for device, name in [*ears.speakers, ("off", "Nowhere")]:
            yield Row(f"out {device}", name, "", lambda device=device: self._speak(device), device == speaker)
        if ears.speakers and speaker != "off":
            yield Row("test", "Play a test sound", "", self._test)

    # -- what can be done ----------------------------------------------------------------------
    def begin(self):
        """Somebody has opened the page."""
        self.column, self._heard = 0, monotonic()
        self.key = [self.studio.input if any(sound.id == self.studio.input for sound in self.ears.found) else "best", "pair"]
        self.ears.look()

    def _listen(self, number, name):
        self.studio.choose_input(number, name)
        self._heard = monotonic()

    def scan(self):
        """Ask all devices again, also those that have not worked."""
        if self._scan < monotonic():
            self._before, self._scan = {sound.id for sound in self.ears.found}, monotonic() + SCAN
            self.ears.look(again=True)

    def _speak(self, device):
        self.studio.choose_speaker(device)

    def _pair(self, on):
        def told(worked):
            if on:
                self.studio.set_toast("Open the Bluetooth settings of the phone and choose Motion Studio" if worked else "Bluetooth does not answer", "good" if worked else "bad", 6.0)
        self.desk.later(lambda: self.ears.bluetooth.show(on), told)

    def _forget(self, address, name):
        """Has to be asked for twice."""
        if self._sure[0] != address or self._sure[1] < monotonic():
            self._sure = address, monotonic() + 3
            return
        self._sure = "", 0.0

        def told(worked):
            self.studio.set_toast(f"{name} is forgotten" if worked else "That did not work", "info" if worked else "bad")
            self.ears.look()
        self.desk.later(lambda: self.ears.bluetooth.forget(address), told)

    def _test(self):
        self.desk.later(self.ears.test, lambda worked: None if worked else self.studio.set_toast("This output is busy, or nothing is connected to it", "bad", 4.0))

    def press(self, what):
        rows = [row for row in self.rows(self.column) if row.press]
        at = self._at(rows, self.column)
        if what in ("up", "down"):
            self.key[self.column] = rows[(at + (1 if what == "down" else -1)) % len(rows)].key
        elif what in ("left", "right"):
            self.column = 1 - self.column
        elif what == "ok":
            self.key[self.column] = rows[at].key
            rows[at].press()
        elif what == "default":     # of what this column chooses
            if self.column:
                self._speak("")
            else:
                self._listen("", "")
            self.studio.set_toast(f"Back to its default. {'Output: the first one' if self.column else 'Audio input: Automatic'}")
        elif what in ("page back", "page on"):
            self.desk.do("calmer" if what == "page back" else "wilder")

    def _at(self, rows, column):
        """Where the chosen row is now. Devices come and go."""
        return next((place for place, row in enumerate(rows) if row.key == self.key[column]), 0)

    # -- with the mouse ----------------------------------------------------------------------------
    def _seen(self, column):
        """[(row, its middle)] of what has room, with the chosen row among it."""
        rows = list(self.rows(column))
        at = next((place for place, row in enumerate(rows) if row.press and row.key == self.key[column]), 0)
        most = ROWS[column]
        first = max(0, min(at - most + 2, len(rows) - most))
        top = FIRST if column == 0 else FIRST - STEP        # the first heading of the right column stands beside the one of the left
        return [(row, top + place * STEP) for place, row in enumerate(rows[first:first + most])]

    def _place(self, column):
        """Which part of a long column can be seen, from 0 to 1, or None if that is all of it."""
        rows, seen = list(self.rows(column)), self._seen(column)
        if len(seen) == len(rows):
            return None
        first = [row.key for row in rows].index(seen[0][0].key)
        return first / len(rows), (first + len(seen)) / len(rows)

    def under(self, x, y):
        """(column, key) at a place, or None."""
        column = 0 if x < W / 2 else 1
        inside = LEFT < x - column * (W / 2 - 12) < LEFT + WIDE
        return next(((column, row.key) for row, middle in self._seen(column) if inside and row.press and abs(y - middle) < STEP / 2), None)

    def focus(self, place):
        self.column = place[0]
        self.key[place[0]] = place[1]

    # -- how it looks ---------------------------------------------------------------------------------
    def draw(self, alpha):
        ears, now = self.ears, monotonic()
        if self._scan and now > self._scan:
            fresh = [sound.name for sound in ears.found if sound.id not in self._before]
            self._scan = 0.0
            self.studio.set_toast(f"Found: {', '.join(fresh)}" if fresh else f"{len(ears.found)} found, nothing new" if ears.found else "Nothing found", "good" if fresh else "info", 3.0)
        level = ears.loudness.level if ears.source else 0.0
        if level > 0:
            self._heard = now
        source, silent = ears.source, bool(ears.source) and now - self._heard > QUIET
        columns = tuple(tuple((row.key, row.label, row.hint, row.on, bool(row.press), y) for row, y in self._seen(column)) for column in (0, 1))
        chosen = tuple([row for row in self.rows(column) if row.press][self._at([row for row in self.rows(column) if row.press], column)].key for column in (0, 1))
        pads = self.desk.inputs
        shown = 1.0, columns, tuple(self._place(column) for column in (0, 1)), self.column, chosen, source.input.name if source else "", silent, self.studio.show_sensitivity, bool(pads.pads), pads.playstation
        self.gfx.keep("sound", shown, lambda: self._paint(*shown), alpha)
        self.gfx.rect(LEFT, H - 88, (WIDE - 6) * level, 12, GREEN, alpha)      # it moves all the time, so it is no part of the page

    def _paint(self, alpha, columns, places, column, chosen, name, silent, sensitivity, pads, playstation):
        gfx = self.gfx
        gfx.screen(BLACK, 0.92 * alpha)
        gfx.text("Sound", LEFT, 56, 38, WHITE, align=0.0, alpha=alpha)
        gfx.text("The show listens to", LEFT, 110, 24, SOFT, align=0.0, alpha=alpha)
        for side, rows in enumerate(columns):
            left = LEFT + side * (W / 2 - 12)
            for key, label, hint, on, usable, y in rows:
                if not usable:
                    gfx.text(label, left, y + 6, 24, SOFT, align=0.0, alpha=alpha, fit=WIDE)
                    continue
                here = side == column and key == chosen[side]
                gfx.plate(left + WIDE / 2, y, WIDE, STEP - 6, AMBER if here else KEY, alpha, 6)
                gfx.draw(gfx.disc, left + 24, y, 14, color=(BLACK if here else GREEN) if on else (SOFT if key != "scan" else KEY), alpha=alpha if on else alpha * 0.35)
                gfx.text(label, left + 44, y, 26, BLACK if here else WHITE, align=0.0, alpha=alpha, fit=WIDE - 250 if hint else WIDE - 60)
                gfx.text(hint, left + WIDE - 14, y, 20, BLACK if here else SOFT, align=1.0, alpha=alpha, fit=196)
        for side, place in enumerate(places):
            if place:
                top, high = columns[side][0][-1] - STEP / 2 + 3, len(columns[side]) * STEP - 6
                for start, end, color in (0, 1, KEY), (*place, SOFT):
                    gfx.rect(LEFT + side * (W / 2 - 12) + WIDE + 6, top + start * high, 5, (end - start) * high, color, alpha)
        if len(columns[0]) == 2:
            for number, line in enumerate(NOTHING):
                gfx.text(line, LEFT, FIRST + 2 * STEP + 24 + number * 34, 25, AMBER if not number else SOFT, align=0.0, alpha=alpha, fit=WIDE)
        gfx.text(SILENT if silent else f"Now: {name}" if name else "Now: music of its own", LEFT, H - 112, 22, AMBER if silent else SOFT, align=0.0, alpha=alpha, fit=WIDE)
        gfx.rect(LEFT, H - 88, WIDE - 6, 12, KEY, alpha)
        less, more, back = ("L1", "R1", "Circle") if playstation else ("LB", "RB", "B")
        hint = f"{less}, {more}: sensitivity {sensitivity} %     {back}: back     Press right stick: default" if pads else f"Page up, page down: sensitivity {sensitivity} %     Esc: back     Home: default"
        gfx.text(hint, LEFT, H - 46, 22, SOFT, align=0.0, alpha=alpha)
