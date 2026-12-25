"""Builds a layout for TouchOSC from the table of parameters, for a tablet or for a phone.

The app (https://hexler.net/touchosc) opens the file as it is: all controls have
their addresses, and faders, buttons and labels follow the studio in return.

A file is XML, compressed with zlib. The format has no official description.
This follows https://github.com/rickprice/touch-osc-utilities-rs (docs/FORMAT.md)
and https://github.com/shakfu/py2tosc, which have looked at files of the app,
and the manual of the app for what the parts mean.
"""

from dataclasses import dataclass, field
import uuid
import zlib

from .sync.clock import KINDS

BLACK, PANEL, KEY = "0d0c0b", "171614", "57524a"
BONE, SOFT, AMBER = "f2efe9", "a39d92", "ffab2e"
# Buttons are dark until they are lit, and their light text has to stay readable in both cases.
LIT, RED, GREEN = "b86c00", "cf2f20", "2c8a48"
SIZES = {"tablet": (1280, 800), "phone": (420, 860)}
TAB, GAP = 52, 10
LAYERS, ZONES, SLOTS = 8, 16, 12


# -- the file -----------------------------------------------------------------------------------
@dataclass
class Osc:
    """A message of a control: ``value`` goes to and comes from ``address``, scaled to the range between ``low`` and ``high``."""

    address: str
    value: str = "x"
    low: float = 0.0
    high: float = 1.0
    kind: str = "FLOAT"
    send: bool = True
    receive: bool = True
    when: str = "ANY"


@dataclass
class Control:
    kind: str
    frame: tuple
    more: dict = field(default_factory=dict)        # properties of only this kind
    values: dict = field(default_factory=dict)      # what the control begins with, as (default, pull)
    osc: list = field(default_factory=list)
    children: list = field(default_factory=list)


def _cdata(text):
    return f"<![CDATA[{str(text).replace(']]>', ']] >')}]]>"


def _number(value):
    return f"{value:.6g}"


def _property(name, value):
    if isinstance(value, bool):
        kind, inside = "b", str(int(value))
    elif isinstance(value, int):
        kind, inside = "i", str(value)
    elif isinstance(value, float):
        kind, inside = "f", _number(value)
    elif isinstance(value, tuple) and name == "frame":
        kind, inside = "r", "".join(f"<{side}>{_number(part)}</{side}>" for side, part in zip("xywh", value, strict=True))
    elif isinstance(value, tuple):
        kind, inside = "c", "".join(f"<{side}>{_number(part)}</{side}>" for side, part in zip("rgba", value, strict=True))
    else:
        kind, inside = "s", _cdata(value)
    return f"<property type='{kind}'><key>{_cdata(name)}</key><value>{inside}</value></property>"


def _partial(kind, conversion, value, low=0.0, high=1.0):
    return (f"<partial><type>{kind}</type><conversion>{conversion}</conversion><value>{_cdata(value)}</value>"
            f"<scaleMin>{_number(low)}</scaleMin><scaleMax>{_number(high)}</scaleMax></partial>")


def _message(osc):
    trigger = f"<triggers><trigger><var>{_cdata(osc.value)}</var><condition>{osc.when}</condition></trigger></triggers>"
    return (f"<osc><enabled>1</enabled><send>{int(osc.send)}</send><receive>{int(osc.receive)}</receive><feedback>0</feedback><noDuplicates>0</noDuplicates>"
            f"<connections>1111111111</connections>{trigger}<path>{_partial('CONSTANT', 'STRING', osc.address)}</path>"
            f"<arguments>{_partial('VALUE', osc.kind, osc.value, osc.low, osc.high)}</arguments></osc>")


def _value(name, default, pull):
    text = str(default).lower() if isinstance(default, bool) else default if isinstance(default, str) else _number(default)
    return (f"<value><key>{_cdata(name)}</key><locked>0</locked><lockedDefaultCurrent>{int(name == 'text')}</lockedDefaultCurrent>"
            f"<default>{_cdata(text)}</default><defaultPull>{pull}</defaultPull></value>")


def rgb(color, alpha=1.0):
    return *(int(color[at:at + 2], 16) / 255 for at in (0, 2, 4)), alpha


USUAL = {
    "background": True, "color": rgb(BLACK), "cornerRadius": 1.0, "grabFocus": True, "interactive": True, "locked": False, "orientation": 0, "outline": False,
    "outlineStyle": 1, "pointerPriority": 0, "shape": 1, "visible": True,
}


def _node(control, place):
    properties = USUAL | control.more | {"frame": tuple(map(float, control.frame))}
    # The number of a control only depends on its place, so that the same table gives the same file.
    parts = [f"<node ID='{uuid.uuid5(uuid.NAMESPACE_OID, 'motionstudio' + place)}' type='{control.kind}'><properties>"]
    parts += [_property(name, properties[name]) for name in sorted(properties)]
    values = control.values | {"touch": (False, 0)}
    parts += ["</properties><values>", *(_value(name, *value) for name, value in values.items()), "</values>"]
    if control.osc:
        parts += ["<messages>", *map(_message, control.osc), "</messages>"]
    if control.children:
        parts += ["<children>", *(_node(child, f"{place}/{number}") for number, child in enumerate(control.children)), "</children>"]
    return "".join(parts) + "</node>"


def pack(root):
    return zlib.compress(f"<?xml version='1.0' encoding='UTF-8'?><lexml version='5'>{_node(root, '')}</lexml>".encode())


# -- controls --------------------------------------------------------------------------------------
def label(frame, text="", address="", *, size=16, color=SOFT, align=2, back=None):
    """Text. With an address the studio can change it."""
    more = {
        "background": back is not None, "color": rgb(back or BLACK), "font": 0, "interactive": False, "grabFocus": False, "textAlignH": align, "textAlignV": 2,
        "textClip": True, "textColor": rgb(color), "textLength": 0, "textSize": size,
    }
    osc = [Osc(address, "text", kind="STRING", send=False)] if address else []
    return Control("LABEL", frame, more, {"text": (text, 0)}, osc)


def button(frame, osc, *, toggle=False, color=LIT, start=0.0):
    more = {"buttonType": 1 if toggle else 0, "color": rgb(color), "press": True, "release": True, "valuePosition": False, "outline": True}
    return Control("BUTTON", frame, more, {"x": (start, 0)}, osc)


def fader(frame, osc, *, color=AMBER, start=0.0, pull=0):
    x, y, wide, high = frame
    more = {
        "bar": True, "barDisplay": 0, "color": rgb(color), "cursor": True, "cursorDisplay": 0, "grid": True, "gridColor": rgb(BLACK, 0.35), "gridSteps": 11,
        "orientation": 0 if high > wide else 1, "response": 1, "responseFactor": 100,  # a touch beside the place of the fader does not make it jump
        "outline": True,
    }
    return Control("FADER", frame, more, {"x": (start, pull)}, osc)


def pad(frame, across, up, *, color=AMBER):
    """For two hands in the picture. It goes back to the middle when it is let go."""
    more = {
        "color": rgb(color), "cursor": True, "cursorDisplay": 0, "gridColor": rgb(BLACK, 0.35), "gridStepsX": 9, "gridStepsY": 9, "gridX": True, "gridY": True,
        "lines": True, "linesDisplay": 0, "lockX": False, "lockY": False, "response": 0, "responseFactor": 100, "outline": True,
    }
    return Control("XY", frame, more, {"x": (0.5, 100), "y": (0.5, 100)}, [Osc(across, "x", -1, 1, receive=False), Osc(up, "y", -1, 1, receive=False)])


def grid(area, columns, rows=1, gap=GAP):
    """Even parts of an area, line by line."""
    x, y, wide, high = area
    w, h = (wide - gap * (columns - 1)) / columns, (high - gap * (rows - 1)) / rows
    return [(x + column * (w + gap), y + row * (h + gap), w, h) for row in range(rows) for column in range(columns)]


def split(area, *shares, across=True, gap=GAP):
    """Parts of an area. A share is a number of points, or below 1 a part of what is left."""
    x, y, wide, high = area
    size = (wide if across else high) - gap * (len(shares) - 1)
    left, parts = size - sum(share for share in shares if share > 1), []
    for share in shares:
        length = share if share > 1 else left * share
        parts.append((x, y, length, high) if across else (x, y, wide, length))
        x, y = (x + length + gap, y) if across else (x, y + length + gap)
    return parts


class Layout:
    """Puts controls on pages. Whatever the table does not have is left out."""

    def __init__(self, table, *, phone=False):
        self.table, self.phone, self.used = {parameter.path: parameter for parameter in table}, phone, set()
        self.wide, self.high = SIZES["phone" if phone else "tablet"]
        self.controls = []

    def has(self, path):
        return path in self.table

    def _parameter(self, path):
        self.used.add(path)
        return self.table[path]

    def text(self, frame, *arguments, **more):
        self.controls.append(label(frame, *arguments, **more))

    def panel(self, frame):
        self.controls.append(Control("BOX", frame, {"color": rgb(PANEL), "interactive": False, "grabFocus": False}))

    def title(self, area, text):
        """A line of small text over a group. Returns what is left."""
        head, rest = split(area, 20, 1, across=False, gap=4) if area[3] > 60 else (None, area)
        if head:
            self.text(head, text, size=14, align=1)
        return rest

    def press(self, frame, path, text=None, *, color=KEY, size=18, dynamic=False):
        if self.has(path):
            parameter = self._parameter(path)
            self.controls.append(button(frame, [Osc(path, receive=False)], color=color))
            self.text(frame, text or parameter.label, f"{path}/label" if dynamic else "", size=size, color=BONE)

    def switch(self, frame, path, text=None, *, color=LIT, size=18):
        if self.has(path):
            parameter = self._parameter(path)
            self.controls.append(button(frame, [Osc(path)], toggle=True, color=color, start=float(bool(parameter.get()))))
            self.text(frame, text or parameter.label, size=size, color=BONE)

    def options(self, area, path, names, columns, *, size=15):
        """One button for each choice. The studio lights up the one that is on."""
        if not self.has(path):
            return
        parameter = self._parameter(path)
        choices = [choice for choice in parameter.choices if choice in names]
        now = parameter.get()
        for frame, choice in zip(grid(area, columns, -(-len(choices) // columns), 6), choices, strict=False):
            self.controls.append(button(frame, [Osc(f"{path}/{choice}")], start=float(now == choice)))
            self.text(frame, names[choice], size=size, color=BONE)

    def slide(self, area, path, text=None, *, color=AMBER, dynamic=False, pull=0):
        """A fader with its name and its value: above and below if it stands, beside each other above it if it lies."""
        if not self.has(path):
            return
        parameter = self._parameter(path)
        low, high, value = parameter.low, parameter.high, parameter.get()
        start = min(1.0, max(0.0, ((low + high) / 2 if pull else low if value is None else value) - low) / (high - low))
        lying = area[2] > area[3]
        head, body = split(area, 22, 1, across=False, gap=4)
        name, number = split(head, 0.6, 0.4, gap=0) if lying else (head, None)
        self.text(name, text or parameter.label, f"{path}/label" if dynamic else "", size=15, align=1 if lying else 2, color=BONE)
        if lying:
            if not pull:
                self.text(number, "", f"{path}/text", size=15, align=3)
        else:
            body, foot = split(body, 1, 22, across=False, gap=4)
            self.text(foot, "", f"{path}/text", size=15)
        osc = Osc(path, "x", low, high, "INTEGER" if parameter.kind == "int" else "FLOAT", receive=not pull)
        self.controls.append(fader(body, [osc], color=color, start=start, pull=pull))

    # -- pages ------------------------------------------------------------------------------------------
    def area(self):
        return GAP, GAP, self.wide - 2 * GAP, self.high - TAB - 2 * GAP

    def show(self):
        name, rest = split(self.area(), 64, 1, across=False)
        self.panel(name)
        self.text(split(name, 14, 1, 14, gap=0)[1], "Motion Studio", "/show/visual", size=20 if self.phone else 28, color=BONE, align=1)
        if self.phone:
            keys, extra, levels, hands, choices = split(rest, 84, 56, 170, 1, 130, across=False)
            faders = split(levels, *[1 / 3] * 3, across=False)
            pads = hands
        else:
            left, right = split(rest, 0.56, 0.44)
            keys, extra, levels, choices = split(left, 150, 84, 1, 150, across=False)
            faders, pads = split(levels, *[1 / 3] * 3, across=False), right
        for frame, path, color in zip(grid(keys, 2), ("/show/back", "/show/next"), (KEY, LIT), strict=True):
            self.press(frame, path, color=color, size=28 if not self.phone else 24)
        four = grid(extra, 4)
        self.press(four[0], "/show/favorite", size=16)
        self.press(four[1], "/show/splash", size=16)
        self.switch(four[2], "/show/live", color=GREEN, size=16)
        self.switch(four[3], "/show/blackout", color=RED, size=16)
        for frame, path in zip(faders, ("/show/brightness", "/show/sensitivity", "/show/seconds"), strict=True):
            self.slide(frame, path)
        first, second = split(choices, 0.5, 0.5, across=self.phone is False)
        self.options(self.title(first, "Sequence"), "/show/sequence", {"one": "Stay", "loop": "Loop", "shuffle": "Shuffle"}, 3)
        self.options(self.title(second, "Play from"), "/show/pool", {"all": "All", "best": "Best", "liked": "Favorites"}, 3)
        if self.has("/hand/push_x") and self.has("/hand/push_y"):
            self.used |= {"/hand/push_x", "/hand/push_y"}
            if self.phone:
                square, turns = split(pads, 0.55, 0.45)
            else:
                square, turns = split(self.title(pads, "Push the picture"), 1, 200, across=False)
            self.controls.append(pad(square, "/hand/push_x", "/hand/push_y"))
            for frame, path in zip(split(turns, *[1 / 3] * 3, across=False), ("/hand/turn", "/hand/zoom", "/hand/swirl"), strict=True):
                self.slide(frame, path, pull=100)

    def layers(self):
        numbers = [number for number in range(1, LAYERS + 1) if self.has(f"/layer/{number}/opacity")]
        columns = 4 if self.phone else 8
        for frame, number in zip(grid(self.area(), columns, 2 if self.phone else 1), numbers, strict=False):
            self.panel(frame)
            inside = frame[0] + 6, frame[1] + 6, frame[2] - 12, frame[3] - 12
            level, on, blends, steps = split(inside, 1, 44 if self.phone else 56, 96 if self.phone else 150, 40 if self.phone else 56, across=False, gap=8)
            self.slide(level, f"/layer/{number}/opacity", dynamic=True)
            self.switch(on, f"/layer/{number}/on", "On", size=16)
            self.options(blends, f"/layer/{number}/blend", {"normal": "Normal", "add": "Add", "screen": "Screen", "multiply": "Multiply"}, 1, size=12 if self.phone else 14)
            back, following = grid(steps, 2, gap=6)
            self.press(back, f"/layer/{number}/back", "‹", size=24)
            self.press(following, f"/layer/{number}/next", "›", size=24)

    def zones(self):
        numbers = [number for number in range(1, ZONES + 1) if self.has(f"/zone/{number}/opacity")]
        for frame, number in zip(grid(self.area(), 4 if self.phone else 8, 4 if self.phone else 2), numbers, strict=False):
            self.panel(frame)
            inside = frame[0] + 6, frame[1] + 6, frame[2] - 12, frame[3] - 12
            level, on = split(inside, 1, 34 if self.phone else 50, across=False, gap=6)
            self.slide(level, f"/zone/{number}/opacity", dynamic=True)
            self.switch(on, f"/zone/{number}/on", "On", size=14 if self.phone else 16)
            self.used |= {f"/zone/{number}/soft"} & self.table.keys()  # nobody needs that during a show

    def setlist(self):
        plans, lists = split(self.area(), *((330, 1) if self.phone else (250, 1)), across=False)
        head, slots = split(plans, 48, 1, across=False)
        three = grid(head, 3)
        self.switch(three[0], "/mapping/on", "Mapping on", size=16)
        self.press(three[1], "/mapping/undo", size=16)
        self.press(three[2], "/mapping/redo", size=16)
        columns = 3 if self.phone else 6
        for number, frame in enumerate(grid(slots, columns, SLOTS // columns, 8), 1):
            self.press(frame, f"/mapping/load/{number}", dynamic=True, size=15 if self.phone else 18)
        numbers = [number for number in range(1, LAYERS + 1) if self.has(f"/layer/{number}/entry")]
        rows = grid(lists, 1 if self.phone else 2, 8 if self.phone else 4, 8)
        for frame, number in zip(rows, numbers, strict=False):
            self.panel(frame)
            path = f"/layer/{number}"
            back, name, entry, following = split((frame[0] + 6, frame[1] + 6, frame[2] - 12, frame[3] - 12), 0.22, 0.42, 0.14, 0.22, gap=8)
            self.used.add(f"{path}/entry")
            self.controls += [button(back, [Osc(f"{path}/back", receive=False)], color=KEY), button(following, [Osc(f"{path}/next", receive=False)])]
            self.text(back, "Back", size=16, color=BONE)
            self.text(following, "Next", size=16, color=BONE)
            self.text(name, self.table[f"{path}/opacity"].label if self.has(f"{path}/opacity") else f"Layer {number}", f"{path}/opacity/label", size=17, color=BONE, align=1)
            self.text(entry, "", f"{path}/entry/text", size=20, color=AMBER)

    def sync(self):
        head, lights, keys, fine, sources, foot = split(self.area(), *((130, 70, 1, 60, 190, 54) if self.phone else (170, 90, 1, 70, 120, 50)), across=False)
        self.panel(head)
        number, about = split(head, 0.42, 0.58, gap=0)
        self.text(number, "–", "/sync/bpm", size=54 if self.phone else 92, color=BONE)
        source, track = split(about, 0.5, 0.5, across=False, gap=0)
        self.text(source, "Beat", "/sync/now", size=18 if self.phone else 26, color=AMBER, align=1)
        self.text(track, "", "/sync/track", size=14 if self.phone else 20, align=1)
        for beat, frame in enumerate(grid(lights, 4), 1):
            light = button(frame, [Osc(f"/sync/beat/{beat}", send=False)], color=AMBER if beat == 1 else BONE)
            light.more |= {"interactive": False, "grabFocus": False}
            self.controls.append(light)
        tap, one = split(keys, 0.7, 0.3)
        self.press(tap, "/sync/tap", color=LIT, size=44)
        self.press(one, "/sync/downbeat", "Bar" if self.phone else "Bar begins now", size=22)
        for frame, (path, text) in zip(grid(fine, 4), (("later", "Later"), ("earlier", "Earlier"), ("half", "½"), ("double", "× 2")), strict=True):
            self.press(frame, f"/sync/{path}", text, size=18)
        names = {"auto": "Best"} | {name: kind.short for name, kind in KINDS.items()}
        self.options(self.title(sources, "Beat from"), "/sync/source", names, 3 if self.phone else 8, size=15)
        two = split(foot, 0.5, 0.5)
        self.slide(two[0], "/sync/offset")
        self.slide(two[1], "/sync/tempo")

    def rest(self):
        """Everything that no other page has, so that new parameters are never missing."""
        left = [parameter for path, parameter in self.table.items() if path not in self.used and not path.startswith(("/mapping/load/", "/layer/", "/zone/"))]
        columns, rows = (2, 9) if self.phone else (4, 8)
        for frame, parameter in zip(grid(self.area(), columns, rows), left, strict=False):
            if parameter.kind == "trigger":
                self.press(frame, parameter.path, size=16)
            elif parameter.kind == "bool":
                self.switch(frame, parameter.path, size=16)
            elif parameter.kind == "choice":
                self.options(self.title(frame, parameter.label), parameter.path, {choice: choice.title() for choice in parameter.choices}, len(parameter.choices))
            else:
                self.slide(frame, parameter.path)

    def build(self):
        pages = []
        for name, fill in ("Show", self.show), ("Layers", self.layers), ("Zones", self.zones), ("Setlist", self.setlist), ("Sync", self.sync), ("More", self.rest):
            self.controls = []
            if name == "Show" or any(path.startswith({"Layers": "/layer/", "Zones": "/zone/", "Setlist": "/mapping/", "Sync": "/sync/"}.get(name, "/")) for path in self.table):
                fill()
            if not any(control.osc for control in self.controls):
                continue
            more = {
                "color": rgb(BLACK), "grabFocus": False, "interactive": False, "tabColorOff": rgb(PANEL), "tabColorOn": rgb(AMBER), "tabLabel": name,
                "textColorOff": rgb(SOFT), "textColorOn": rgb(BLACK), "name": name.lower(),
            }
            pages.append(Control("GROUP", (0, TAB, self.wide, self.high - TAB), more, children=self.controls))
        more = {
            "color": rgb(BLACK), "grabFocus": False, "name": "pages", "tabLabels": True, "tabbar": True, "tabbarDoubleTap": False, "tabbarSize": TAB,
            "textSizeOff": 16 if self.phone else 20, "textSizeOn": 16 if self.phone else 20,
        }
        pager = Control("PAGER", (0, 0, self.wide, self.high), more, {"page": (0, 0)}, children=pages)
        return Control("GROUP", (0, 0, self.wide, self.high), {"grabFocus": False, "interactive": False}, children=[pager])


def layout(table, *, phone=False):
    """The file for a table of parameters."""
    return pack(Layout(table, phone=phone).build())
