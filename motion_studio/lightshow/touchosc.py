"""Builds a layout for TouchOSC from the table of parameters, for a tablet or for a phone.

The app (https://hexler.net/touchosc) opens the file as it is: all controls have
their addresses, and faders, buttons and labels follow the studio in return. The
file is the same for every studio, because names and places come from the studio
once there is a connection.

A file is XML, compressed with zlib. The format has no official description.
This follows https://github.com/rickprice/touch-osc-utilities-rs (docs/FORMAT.md)
and https://github.com/shakfu/py2tosc, which have looked at files of the app,
and the manual of the app for what the parts mean. The app itself has opened the
result, see docs/SYNC.md.

Colors have a meaning. Amber: a level, or the choice that is on. Green: it runs.
Red: the projection goes dark, or there is no connection. Blue: what a list is
for. Gray: something that happens once.
"""

from dataclasses import dataclass, field
from functools import lru_cache
import threading
import uuid
import zlib

from ..pace import easy
from .board import FAVORITES, INPUTS, LAYERS, OUTPUTS, SCENES, SETLISTS, ZONES
from .effects import KNOBS, MOST
from .mapping import MOST_POINTS, MOST_ZONES
from .osc import ALIVE, ASK, HELLO
from .sync.clock import KINDS
from .tablets import CHOSEN, FINGERS, MOST_FINGERS

BLACK, PANEL, KEY = "0d0c0b", "1b1a18", "57524a"
BONE, SOFT, AMBER = "f2efe9", "b3ada2", "ffab2e"
# Buttons are dark until they are lit, and their light text has to stay readable in both cases.
LIT, RED, GREEN, BLUE = "9c5a00", "b5281b", "24763c", "2b679c"
SIZES = {"tablet": (1280, 800), "phone": (420, 860)}
PICTURE, RIM = (1368, 808), 44  # the projection with a little around it, and how much that is: as on the page of the controls
CORNERS, SHOWN = MOST_POINTS, ZONES     # with a handle, and zones with a name and a frame on that picture
HANDLE, DOT, TOUCHED = 26, 8, 24    # how wide a handle and a dot of a line are, and how far around a corner a finger may be
ALL_OUTPUTS = "All outputs"
CORNER = 48                     # the button of the app for its menu lies in the upper right corner


# -- the file -----------------------------------------------------------------------------------
@dataclass
class Osc:
    """A message of a control: ``value`` goes to and comes from ``address``, scaled to the range between ``low`` and ``high``.

    ``of`` is VALUE, or PROPERTY if the studio changes a property of the control.
    """

    address: str
    value: str = "x"
    low: float = 0.0
    high: float = 1.0
    kind: str = "FLOAT"
    send: bool = True
    receive: bool = True
    of: str = "VALUE"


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
    trigger = f"<trigger><var>{_cdata(osc.value)}</var><condition>ANY</condition></trigger>" if osc.of == "VALUE" else ""
    return (f"<osc><enabled>1</enabled><send>{int(osc.send)}</send><receive>{int(osc.receive)}</receive><feedback>0</feedback><noDuplicates>0</noDuplicates>"
            f"<connections>1111111111</connections><triggers>{trigger}</triggers><path>{_partial('CONSTANT', 'STRING', osc.address)}</path>"
            f"<arguments>{_partial(osc.of, osc.kind, osc.value, osc.low, osc.high)}</arguments></osc>")


def _value(name, default, pull):
    text = str(default).lower() if isinstance(default, bool) else default if isinstance(default, str) else _number(default)
    return (f"<value><key>{_cdata(name)}</key><locked>0</locked><lockedDefaultCurrent>0</lockedDefaultCurrent>"
            f"<default>{_cdata(text)}</default><defaultPull>{pull}</defaultPull></value>")


def rgb(color, alpha=1.0):
    return *(int(color[at:at + 2], 16) / 255 for at in (0, 2, 4)), alpha


USUAL = {
    "background": True, "color": rgb(BLACK), "cornerRadius": 1.0, "grabFocus": True, "interactive": True, "locked": False, "orientation": 0, "outline": False,
    "outlineStyle": 1, "pointerPriority": 0, "shape": 1, "visible": True,
}
STILL = {"grabFocus": False, "interactive": False}      # a touch goes to what lies below


@lru_cache(maxsize=512, typed=True)
def _look(names, *values):
    """The properties before the frame and those behind it, as the app sorts them. Hundreds of controls look the same."""
    properties = USUAL | dict(zip(names, values, strict=True))
    return tuple("".join(_property(name, properties[name]) for name in sorted(properties) if (name < "frame") == before) for before in (True, False))


def _pieces(control, place=""):
    """The text of a control and of all that is inside of it, one after another."""
    before, behind = _look(tuple(control.more), *control.more.values())
    # The number of a control only depends on its place, so that the same table gives the same file.
    parts = [f"<node ID='{uuid.uuid5(uuid.NAMESPACE_OID, 'motionstudio' + place)}' type='{control.kind}'><properties>",
             before, _property("frame", tuple(map(float, control.frame))), behind]
    values = control.values | {"touch": (False, 0)}
    parts += ["</properties><values>", *(_value(name, *value) for name, value in values.items()), "</values>"]
    if control.osc:
        parts += ["<messages>", *map(_message, control.osc), "</messages>"]
    yield "".join(parts) + "<children>" * bool(control.children)
    for number, child in enumerate(control.children):
        yield from _pieces(child, f"{place}/{number}")
    yield "</children>" * bool(control.children) + "</node>"


def pack(root, rest=lambda: None):
    """The file. ``rest`` is called after each control."""
    zipped = zlib.compressobj(9)
    parts = [zipped.compress(b"<?xml version='1.0' encoding='UTF-8'?><lexml version='5'>")]
    for piece in _pieces(root):
        parts.append(zipped.compress(piece.encode()))
        rest()
    return b"".join((*parts, zipped.compress(b"</lexml>"), zipped.flush()))


# -- controls --------------------------------------------------------------------------------------
def label(frame, text="", address="", *, size, color=SOFT, align=2, lines=False, name=""):
    """Text. With an address the studio can change it, and with ``lines`` it may need more than one."""
    more = STILL | {
        "background": False, "font": 0, "textAlignH": align, "textAlignV": 2, "textClip": True, "textColor": rgb(color), "textSize": size,
        **({"textWrap": True} if lines else {"textLength": 0}), **({"name": name} if name else {}),
    }
    osc = [Osc(address, "text", kind="STRING", send=False)] if address else []
    return Control("TEXT" if lines else "LABEL", frame, more, {"text": (text, 0)}, osc)


def box(frame, color=PANEL, alpha=1.0, *, name="", visible=True):
    return Control("BOX", frame, STILL | {"color": rgb(color, alpha), "visible": visible, **({"name": name} if name else {})})


def button(frame, osc, *, toggle=False, color=LIT, script=""):
    # A switch changes when it is touched, not when it is let go: on a stage every moment counts.
    more = {"buttonType": 2 if toggle else 0, "color": rgb(color), "press": True, "release": True, "valuePosition": False, "outline": True}
    return Control("BUTTON", frame, more | ({"script": script} if script else {}), {"x": (0.0, 0)}, osc)


def fader(frame, osc, *, color=AMBER, start=0.0, pull=0, centered=False):
    x, y, wide, high = frame
    more = {
        "bar": True, "barDisplay": 0, "color": rgb(color), "cursor": True, "cursorDisplay": 0, "grid": True, "gridColor": rgb(BLACK, 0.35), "gridSteps": 11,
        "orientation": 0 if high > wide else 1, "response": 1, "responseFactor": 100,  # a touch beside the place of the fader does not make it jump
        "outline": True, "centered": centered,
    }
    return Control("FADER", frame, more, {"x": (start, pull)}, osc)


def meter(frame, address, *, color=GREEN):
    """A bar that only shows something."""
    shown = fader(frame, [Osc(address, send=False)], color=color)
    shown.more |= STILL | {"cursor": False, "grid": False, "outline": False}
    return shown


def pad(frame, across, up, *, color=AMBER):
    """For two hands in the picture. It goes back to the middle when it is let go."""
    more = {
        "color": rgb(color), "cursor": True, "cursorDisplay": 0, "gridColor": rgb(BLACK, 0.35), "gridStepsX": 9, "gridStepsY": 9, "gridX": True, "gridY": True,
        "lines": True, "linesDisplay": 0, "lockX": False, "lockY": False, "response": 0, "responseFactor": 100, "outline": True,
    }
    return Control("XY", frame, more, {"x": (0.5, 100), "y": (0.5, 100)}, [Osc(across, "x", -1, 1, receive=False), Osc(up, "y", -1, 1, receive=False)])


def group(frame, children, *, there="", name="", visible=True, script=""):
    """Controls that belong together, with places inside of it. ``there`` is an address by which the studio shows or hides them."""
    more = STILL | {"background": False, "visible": visible, **({"name": name} if name else {}), **({"script": script} if script else {})}
    return Control("GROUP", frame, more, {}, [Osc(there, "visible", kind="BOOLEAN", send=False, of="PROPERTY")] if there else [], children)


def grid(area, columns, rows=1, gap=8):
    """Even parts of an area, line by line."""
    x, y, wide, high = area
    w, h = (wide - gap * (columns - 1)) / columns, (high - gap * (rows - 1)) / rows
    return [(x + column * (w + gap), y + row * (h + gap), w, h) for row in range(rows) for column in range(columns)]


def split(area, *shares, across=True, gap=8):
    """Parts of an area. A share is a number of points, or up to 1 a part of what is left."""
    x, y, wide, high = area
    size = (wide if across else high) - gap * (len(shares) - 1)
    left, parts = size - sum(share for share in shares if share > 1), []
    for share in shares:
        length = share if share > 1 else left * share
        parts.append((x, y, length, high) if across else (x, y, wide, length))
        x, y = (x + length + gap, y) if across else (x, y + length + gap)
    return parts


def inset(area, much):
    x, y, wide, high = area
    return x + much, y + much, wide - 2 * much, high - 2 * much


def canvas(frame):
    """A place for many fingers. It is a control for one, and its script looks for the others, see FINGERS_SCRIPT."""
    square = pad(frame, "", "")
    square.osc, square.values = [], {"x": (0.5, 0), "y": (0.5, 0)}
    square.more |= {"name": "canvas", "background": False, "cursor": False, "gridX": False, "gridY": False, "lines": False, "outline": False}
    return square


# A control sends the place of one finger at most, but its script finds all of them in ``self.pointers``. They go to the studio together,
# whenever one has moved, and four times a second while they rest. A number of the app may be used again for the next finger, so here each
# finger gets one of its own. The manual does not say what the places are counted from. The control tells where its first finger is as a
# part of its size, so that is compared: from its own corner, from the corner of the layout, or in parts of its size.
FINGERS_SCRIPT = f"""
local WIDE, HIGH, LEFT, TOP, EDGE_X, EDGE_Y, REACH = @
local chosen, order, last, sent, ends = 0, 0, 0, 0, 0
local known, said, miss, way = {{}}, '', {{0, 0, 0, 0, 0, 0}}, 1

local function place(pointer, how)
  if how == 1 then return pointer.x / WIDE, pointer.y / HIGH end
  if how == 2 then return (pointer.x - LEFT) / WIDE, (pointer.y - TOP) / HIGH end
  return pointer.x, pointer.y
end

local function compare(pointer)
  local x, y = self.values.x, self.values.y
  if x < 0.05 or x > 0.95 or y < 0.05 or y > 0.95 then return end
  for how = 1, 3 do
    local a, b = place(pointer, how)
    miss[how] = miss[how] * 0.9 + math.abs(a - x) + math.abs(b - y)
    miss[how + 3] = miss[how + 3] * 0.9 + math.abs(a - x) + math.abs(b - 1 + y)
  end
  local best = {{math.min(miss[1], miss[4]), math.min(miss[2], miss[5]), math.min(miss[3], miss[6])}}
  for how = 1, 3 do
    if best[how] < best[way] - 0.05 then way = how end
  end
end

function update()
  local fingers, now = {{}}, getMillis()
  for i = 1, #self.pointers do
    local pointer = self.pointers[i]
    if pointer.state ~= PointerState.END and #fingers < {MOST_FINGERS} then
      local one = known[pointer.ID]
      if not one or one.created ~= pointer.created then
        last = last + 1
        one = {{created = pointer.created, number = last}}
        known[pointer.ID] = one
      end
      fingers[#fingers + 1] = {{number = one.number, pointer = pointer}}
    end
  end
  if #fingers == 0 and ends == 0 then return end
  if #fingers == 1 then compare(fingers[1].pointer) end
  local values = {{}}
  for i = 1, #fingers do
    local x, y = place(fingers[i].pointer, way)
    values[#values + 1] = {{tag = 'i', value = fingers[i].number}}
    values[#values + 1] = {{tag = 'f', value = (x - EDGE_X) / (1 - 2 * EDGE_X)}}
    values[#values + 1] = {{tag = 'f', value = (y - EDGE_Y) / (1 - 2 * EDGE_Y)}}
  end
  local saying = ''
  for i = 1, #values do saying = saying .. string.format('%.4f ', values[i].value) end
  if saying == said and now - sent < (#fingers == 0 and 60 or 250) then return end
  ends = #fingers > 0 and 3 or ends - 1
  said, sent, order = saying, now, order + 1
  local message = {{{{tag = 'i', value = order}}, {{tag = 'i', value = chosen}}, {{tag = 'f', value = REACH}}}}
  for i = 1, #values do message[#message + 1] = values[i] end
  sendOSC({{'{FINGERS}', message}})
end

function onReceiveNotify(what, number)
  if what == 'chosen' then chosen = number end
end
"""


# The layout says hello every two seconds. The studio answers, and tells a new one everything. The rest is about
# the lists of visuals and setlists: which layer they are for is known only here, so that two devices do not disturb each other. It is
# the same with the zone that has handles on the picture of the projection, which is drawn here from the corners that the studio tells.
SCRIPT = f"""
local PATIENCE = 3500
local heard, asked, greeted = nil, nil, -10000
local state, target = '', 0
local plays, lists, lit, found = {{}}, {{}}, {{}}, {{}}
local EDGE_LEFT, EDGE_TOP, WIDE, HIGH = @
local zones, names, chosen, stale, seen, canvas = {{}}, {{}}, 0, false, {{}}, nil

local function show(name, yes)
  if found[name] == nil then found[name] = root:findByName(name, true) or false end
  if found[name] then found[name].visible = yes end
end

local function light(kind, number)
  if lit[kind] == number then return end
  if lit[kind] then show(kind .. ' ' .. lit[kind], false) end
  if number then show(kind .. ' ' .. number, true) end
  lit[kind] = number
end

local function choose(number)
  target = number
  light('target', number)
  light('favorite', plays[number])
  light('setlist', lists[number])
  show('for a layer', number > 0)
  show('for the show', number == 0)
end

local function clamp(value, low, high)
  return math.max(low, math.min(high, value))
end

-- Puts a part of the picture around a place, or takes it away.
local function put(name, x, y, wide, high)
  if x == nil then
    if seen[name] ~= false then show(name, false) end
    seen[name] = false
    return
  end
  if seen[name] ~= true then show(name, true) end
  seen[name] = true
  local frame = found[name] and found[name].frame
  if frame then
    frame.x, frame.y, frame.w, frame.h = x - wide / 2, y - high / 2, wide, high
  end
end

local function across(x) return EDGE_LEFT + clamp(x, -{RIM / 1280:.4f}, {1 + RIM / 1280:.4f}) * WIDE end
local function down(y) return EDGE_TOP + clamp(y, -{RIM / 720:.4f}, {1 + RIM / 720:.4f}) * HIGH end

local function draw()
  stale = false
  local points = zones[chosen] or {{}}
  local count = math.floor(#points / 2)
  local each = count > 0 and math.floor({CORNERS} / count) or 0
  for i = 1, {CORNERS} do
    if i <= count then put('corner ' .. i, across(points[2 * i - 1]), down(points[2 * i]), {HANDLE}, {HANDLE}) else put('corner ' .. i) end
    local corner, part = 0, 0
    if each > 1 then corner, part = math.floor((i - 1) / each), (i - 1) % each / each end
    if part > 0 and corner < count then
      local a, b = 2 * corner + 1, 2 * ((corner + 1) % count) + 1
      put('dot ' .. i, across(points[a] + (points[b] - points[a]) * part), down(points[a + 1] + (points[b + 1] - points[a + 1]) * part), {DOT}, {DOT})
    else
      put('dot ' .. i)
    end
  end
  local some = count > 0
  for number = 1, {SHOWN} do
    local corners = zones[number] or {{}}
    some = some or #corners > 0
    if #corners > 0 then
      local left, right, top, bottom = 9, -9, 9, -9
      for i = 1, #corners, 2 do
        left, right = math.min(left, corners[i]), math.max(right, corners[i])
        top, bottom = math.min(top, corners[i + 1]), math.max(bottom, corners[i + 1])
      end
      left, right, top, bottom = across(left), across(right), down(top), down(bottom)
      local x, y = (left + right) / 2, (top + bottom) / 2
      if number == chosen then put('zone ' .. number) else put('zone ' .. number, x, y, math.max(4, right - left), math.max(4, bottom - top)) end
      -- What covers everything has its name at the upper edge, where it is not in the way of the others.
      if right - left > WIDE * 0.98 and bottom - top > HIGH * 0.98 then y = EDGE_TOP + 16 end
      put('name ' .. number, x, y, 130, 24)
    else
      put('zone ' .. number)
      put('name ' .. number)
    end
  end
  show('no zone', not some)
  local title = root:findByName('chosen zone', true)
  if title then title.values.text = count > 0 and (names[chosen] or 'Zone ' .. chosen) or some and 'Tap a zone' or 'No zone' end
end

local function take(number)
  chosen, stale = number, true
  canvas = canvas or root:findByName('canvas', true)
  if canvas then canvas:notify('chosen', number) end
end

-- The zone before or after, among those that are there.
local function other(by)
  local number = chosen
  for _ = 1, {MOST_ZONES} do
    number = (number - 1 + by) % {MOST_ZONES} + 1
    if zones[number] and #zones[number] > 0 then
      take(number)
      sendOSC({{'{CHOSEN}', {{{{tag = 'i', value = number}}}}}})
      return
    end
  end
end

local function become(new)
  if state == new then return end
  state = new
  show('offline', new ~= 'there')
  show('gone', new == 'gone')
  show('ask', new == 'ask')
end

function init()
  heard, asked, greeted = nil, nil, -10000
  become('gone')
  choose(target)
end

function update()
  local now = getMillis()
  if heard and now - heard > PATIENCE then heard = nil end
  if asked and now - asked > PATIENCE then asked = nil end
  become(heard and 'there' or asked and 'ask' or 'gone')
  if stale then draw() end
  if now - greeted > 2000 then
    greeted = now
    sendOSC('{HELLO}', heard and 0 or 1)
  end
end

function onReceiveOSC(message)
  local path, first = message[1], message[2][1]
  local value = first and first.value
  if path == '{ASK}' then
    asked = getMillis()
    return true
  end
  heard = getMillis()
  if path == '{ALIVE}' then return true end
  if path == '{CHOSEN}' then
    take(value)
    return true
  end
  local place, about = string.match(path, '^/zone/(%d+)/(%a+)$')
  if about == 'points' then
    place = tonumber(place)
    local points, known = {{}}, zones[place] or {{}}
    local same = #known == #message[2]      -- everything is told again and again, and most of it is nothing new
    for i = 1, #message[2] do
      points[i] = message[2][i].value
      same = same and points[i] == known[i]
    end
    if same then return true end
    zones[place], stale = points, true
    if #points == 0 and place == chosen then take(0) end
    return true
  elseif about == 'name' then
    place = tonumber(place)
    if names[place] ~= value then names[place], stale = value, true end
  end
  local number, what = 0, 'play'
  if path ~= '/show/play' then
    number, what = string.match(path, '^/layer/(%d)/(%a+)$')
    number = tonumber(number)
  end
  if what == 'play' or what == 'setlist' then
    local list = what == 'play' and plays or lists
    list[number] = value ~= 0 and value or nil
    if number == target then choose(target) end
  elseif what == 'there' and number == target and value == 0 then
    choose(0)
  end
end

function onReceiveNotify(kind, number)
  if kind == 'target' then
    choose(number)
  elseif kind == 'zone' then
    other(number)
  elseif kind == 'show' then
    sendOSC('/layer/' .. target .. '/show', 1)
  else
    local path = target == 0 and '/show' or '/layer/' .. target
    sendOSC({{path .. (kind == 'favorite' and '/play' or '/setlist'), {{{{tag = 'i', value = number}}}}}})
  end
end
"""
GONE = """No connection to the studio

1.  This device and the studio have to be in the same network.
2.  In the controls of the studio, open System, TouchOSC, and choose who may take part.
3.  Here, open Connections, OSC, and tap Browse, or enter the address that the controls show. Send port 8000, receive port 9000."""
WAITING = """The studio does not know this device yet

In the controls of the studio, open System, TouchOSC, and tap Let in."""


def tell(kind, number=0):
    """The script of a button that passes its number on to that of the layout."""
    return f"function onValueChanged(what)\n  if what == 'x' and self.values.x == 1 then root:notify('{kind}', {number}) end\nend"


class Layout:
    """Puts controls on pages. ``table`` has the parameters by their path."""

    def __init__(self, table, *, phone=False, rest=lambda: None):
        self.table, self.phone, self.rest = {parameter.path: parameter for parameter in table}, phone, rest
        self.wide, self.high = SIZES["phone" if phone else "tablet"]
        self.bar, self.tabs, self.inner = (108, 60, 46) if phone else (76, 60, 48)     # how high the bar and the rows of tabs are
        self.small, self.usual, self.large = (16, 18, 22) if phone else (18, 20, 26)
        self.controls = []

    # -- one control with what is written on it -------------------------------------------------------------
    def add(self, *controls):
        self.controls += controls
        self.rest()

    def within(self, frame, fill, **more):
        """A group whose controls ``fill`` puts at places inside of it."""
        outside, self.controls = self.controls, []
        fill((0, 0, frame[2], frame[3]))
        inside, self.controls = self.controls, outside
        self.add(group(frame, inside, **more))

    def text(self, frame, text="", address="", **more):
        self.add(label(frame, text, address, **{"size": self.small} | more))

    def title(self, area, text):
        """A line of text over a group. Returns what is left."""
        head, rest = split(area, 24, 1, across=False, gap=2)
        self.text(head, text, align=1)
        return rest

    def press(self, frame, path, text=None, address="", *, color=KEY, size=None, lines=False):
        self.add(button(frame, [Osc(path, receive=False)], color=color))
        self.text(inset(frame, 4), text or self.table[path].label, address, size=size or self.usual, color=BONE, lines=lines)

    def switch(self, frame, path, text=None, *, color=GREEN, size=None):
        self.add(button(frame, [Osc(path)], toggle=True, color=color))
        self.text(frame, text or self.table[path].label, size=size or self.usual, color=BONE)

    def options(self, area, path, names, columns, gap=6):
        """One button for each choice. The studio lights up the one that is on."""
        for frame, choice in zip(grid(area, columns, -(-len(names) // columns), gap), names, strict=False):
            self.add(button(frame, [Osc(f"{path}/{choice}")]))
            self.text(frame, names[choice], color=BONE)

    def slide(self, area, path, text=None, *, pull=0):
        """A lying fader below its name and its value."""
        head, body = split(area, 24, 1, across=False, gap=2)
        name, number = split(head, 0.6, 0.4, gap=0)
        self.text(name, text or self.table[path].label, align=1, color=BONE)
        if not pull:
            self.text(number, "", f"{path}/text", align=3)
        self.level(body, path, pull=pull)

    def level(self, frame, path, *, pull=0):
        parameter = self.table[path]
        osc = Osc(path, "x", parameter.low, parameter.high, "INTEGER" if parameter.kind == "int" else "FLOAT", receive=not pull)
        self.add(fader(frame, [osc], start=0.5 if pull else 0.0, pull=pull, centered=parameter.low < 0))

    def pick(self, frame, kind, number, text="", address="", *, size=None):
        """A button for the script, with a lamp that the script lights."""
        frame = inset(frame, 1)     # a group cuts off what is drawn beside a button
        self.add(button(frame, [], color=BLUE if kind == "target" else KEY, script=tell(kind, number)))
        self.add(box(frame, BLUE if kind == "target" else GREEN, name=f"{kind} {number}", visible=False))
        self.text(inset(frame, 5), text, address, size=size or self.small, color=BONE, lines=True)

    def pager(self, frame, pages, *, size, bottom=False, name="pages"):
        """Pages with tabs. ``pages`` has (name on the tab, function that fills it)."""
        _, _, wide, high = frame
        made = []
        for title, fill in pages:
            outside, self.controls = self.controls, []
            fill((0, 0, wide, high - size))
            more = STILL | {
                "color": rgb(BLACK), "name": title.lower(), "tabColorOff": rgb(PANEL), "tabColorOn": rgb(AMBER), "tabLabel": title,
                "textColorOff": rgb(BONE), "textColorOn": rgb(BLACK),
            }
            made.append(Control("GROUP", (0, 0 if bottom else size, wide, high - size), more, children=self.controls))
            self.controls = outside
        more = {
            "color": rgb(BLACK), "grabFocus": False, "name": name, "orientation": 2 if bottom else 0, "tabLabels": True, "tabbar": True, "tabbarDoubleTap": False,
            "tabbarSize": size, "textSizeOff": self.small, "textSizeOn": self.small,
        }
        self.add(Control("PAGER", frame, more, {"page": (0, 0)}, children=made))

    # -- on every page ------------------------------------------------------------------------------------------
    def top(self):
        """What is on, the beat, and the ways to a dark projection."""
        self.add(box((0, 0, self.wide, self.bar)))
        if self.phone:
            first, second = split((10, 3, self.wide - 20, self.bar - 8), 52, 1, across=False, gap=4)
            names, left = split((first[0], first[1], first[2] - CORNER + 10, first[3]), 1, 52)
            tempo, lights, fade, dark = split(second, 88, 100, 0.45, 0.55)
        else:
            names, left, tempo, lights, fade, dark = split((14, 6, self.wide - 14 - CORNER, self.bar - 12), 1, 80, 110, 156, 116, 140, gap=12)
        name, note = split(names, 0.55, 0.45, across=False, gap=0)
        self.text(name, "", "/show/visual", size=self.usual if self.phone else 26, color=BONE, align=1)
        self.text(note, "", "/studio/line", color=AMBER, align=1)
        self.text(left, "", "/show/left", size=self.usual if self.phone else 26, color=BONE, align=3)
        number, unit = split(tempo, 0.6, 0.4, across=self.phone, gap=0)
        self.text(number, "–", "/sync/bpm", size=self.usual if self.phone else 32, color=BONE)
        self.text(unit, "BPM")
        for frame, beat in zip(grid(inset(lights, 0 if self.phone else 10), 4, gap=6), range(1, 5), strict=True):
            self.add(self.light(frame, beat))
        self.switch(fade, "/show/fade", "Fade" if self.phone else "Fade out", color=RED, size=self.small)
        self.switch(dark, "/show/blackout", color=RED, size=self.usual)

    @staticmethod
    def light(frame, beat):
        lamp = button(frame, [Osc(f"/sync/beat/{beat}", send=False)], color=AMBER if beat == 1 else BONE)
        lamp.more |= STILL | {"background": False}
        return lamp

    def offline(self):
        """Lies over everything while there is no connection. Pages can still be looked at."""
        frame = (0, 0, self.wide, self.high)
        middle = 14, self.bar + (30 if self.phone else self.tabs + 30), self.wide - 28, 400 if self.phone else 290
        words = 24 if not self.phone else 18
        inside = [box(frame, BLACK, 0.62), box(middle, RED, 0.94)]
        inside += [label(inset(middle, 18), text, size=words, color=BONE, lines=True, align=1, name=name) for name, text in (("gone", GONE), ("ask", WAITING))]
        inside[-1].more["visible"] = False
        self.add(group(frame, inside, name="offline"))

    # -- the pages --------------------------------------------------------------------------------------------------
    def show(self, area):
        area = inset(area, 10 if self.phone else 12)
        options = (
            ("Sequence", "/show/sequence", {"one": "Hold", "loop": "Loop", "shuffle": "Shuffle"}),
            ("Play from", "/show/pool", {"all": "All", "best": "Best", "liked": "Favorites"}),
            ("Transition", "/show/change", {"melt": "Melt", "fade": "Fade", "cut": "Cut", "black": "Black"}),
        )
        if self.phone:
            keys, extra, *levels, first, second, third = split(area, 0.29, 0.17, 0.18, 26, 0.18, 0.18, 68, 68, 68, across=False)
            choices = first, second, third
            back, following = grid(keys, 2)
            chance, liked, splash, live = grid(extra, 4, gap=6)
        else:
            above, below = split(area, 1, 96, across=False, gap=12)
            left, right = split(above, 0.57, 0.43, gap=16)
            choices = split(below, 0.3, 0.3, 0.4, gap=16)
            keys, extra, *levels = split(left, 0.3, 0.16, 0.18, 28, 0.18, 0.18, across=False, gap=10)
            back, following, chance = split(keys, 0.27, 0.46, 0.27)
            liked, splash, live = grid(extra, 3)
            self.hands(right)
        self.press(back, "/show/back", size=self.large)
        self.press(following, "/show/next", color=LIT, size=32)
        self.press(chance, "/show/random", size=self.small if self.phone else self.large)
        self.switch(liked, "/show/liked", color=LIT, size=self.small if self.phone else None)
        self.press(splash, "/show/splash", size=self.small if self.phone else None)
        self.switch(live, "/show/live", size=self.small if self.phone else None)
        bright, sound, react, every = levels
        self.slide(bright, "/show/brightness")
        source, level = split(sound, 0.5, 0.5)
        self.text(source, "", "/sound/input", align=1)
        self.add(meter(inset(level, 4), "/sound/level"))
        self.slide(react, "/show/sensitivity")
        self.slide(every, "/show/seconds")
        for frame, (name, path, names) in zip(choices, options, strict=True):
            self.options(self.title(frame, name), path, names, len(names))

    def hands(self, area):
        """Four ways to bend the picture with the fingers."""
        if self.phone:
            area = inset(area, 10)
        rest = self.title(area, "Push the picture")
        square, *turns = split(rest, 1, *[84 if self.phone else 72] * 3, across=False)
        self.add(pad(square, "/hand/push_x", "/hand/push_y"))
        for frame, path in zip(turns, ("/hand/turn", "/hand/zoom", "/hand/swirl"), strict=True):
            self.slide(frame, path, pull=100)

    def visuals(self, area):
        area = inset(area, 10 if self.phone else 12)
        above, lists = split(area, 172 if self.phone else 92, 1, across=False, gap=10)
        above = self.title(above, "Choose where it plays, then what")
        frames = grid(above, 3, 3, 6) if self.phone else grid(above, 9)
        self.pick(frames[0], "target", 0, "The show", size=self.usual)
        for number, frame in enumerate(frames[1:], 1):
            self.within(frame, lambda inside, number=number: self.pick(inside, "target", number, "", f"/layer/{number}/name", size=self.usual), there=f"/layer/{number}/there")
        columns, rows = (2, 6) if self.phone else (6, 4)
        size = columns * rows

        def favorites(first):
            def fill(inside):
                _, _, wide, high = inside
                if first == 1:
                    self.text((20, 60, wide - 40, 160), "", "/favorite/hint", lines=True, size=self.usual)
                for number, frame in enumerate(grid((0, 8, wide, high - 8), columns, rows), first):
                    self.within(frame, lambda pad, number=number: self.pick(pad, "favorite", number, "", f"/favorite/{number}/name"), there=f"/favorite/{number}/there")
            return fill

        pages = [(f"{first}–{first + size - 1}" if self.phone or first > 1 else f"Favorites 1–{size}", favorites(first)) for first in range(1, FAVORITES + 1, size)]
        self.pager(lists, [*pages, ("Sets" if self.phone else "Setlists", self.lists)], size=self.inner, name="lists")

    def lists(self, area):
        """The setlists that a layer can play."""
        _, _, wide, high = area
        self.add(label((20, 60, wide - 40, 120), "Choose a layer above. Then you can put a setlist on it.", size=self.usual, lines=True, name="for the show"))

        def fill(_):
            columns, rows = (2, 7) if self.phone else (4, 4)
            frames = grid((0, 8, wide, high - 8), columns, rows)
            for number, frame in enumerate(frames[:SETLISTS], 1):
                self.within(frame, lambda pad, number=number: self.pick(pad, "setlist", number, "", f"/setlist/{number}/name", size=self.usual), there=f"/setlist/{number}/there")
            last = frames[SETLISTS]
            self.add(button(last, [], color=KEY, script=tell("show")))
            self.text(last, "Back to the show", size=self.small, color=BONE)
        self.within(area, fill, name="for a layer", visible=False)

    def mapping(self, area, outlines=False):
        """The switch of the mapping, and what it means that it is off. Returns the area below."""
        head, rest = split(area, 48 if self.phone else 56, 1, across=False)
        if outlines:
            on, lines, words = split(head, *((110, 110) if self.phone else (170, 220)), 1)
            self.switch(lines, "/mapping/outlines", "Outlines" if self.phone else "Outlines on the wall")
        else:
            on, words = split(head, 110 if self.phone else 170, 1)
        self.switch(on, "/mapping/on", "Mapping")
        self.text(words, "", "/mapping/hint", align=1, lines=True)
        return rest

    def layers(self, area):
        rest = self.mapping(inset(area, 10 if self.phone else 12))
        if self.phone:
            self.pager(rest, [(f"Layers {first}–{first + 3}", self.rows(self.layer_row, "/layer", first, 4)) for first in range(1, LAYERS + 1, 4)], size=self.inner, name="layers")
            return
        for number, frame in enumerate(grid(rest, LAYERS), 1):
            self.within(frame, lambda inside, number=number: self.strip(inside, number), there=f"/layer/{number}/there")

    def rows(self, fill, path, first, count):
        def put(area):
            _, _, wide, high = area
            for number, frame in enumerate(grid((0, 6, wide, high - 6), 1, count, 6), first):
                self.within(frame, lambda inside, number=number: fill(inside, number), there=f"{path}/{number}/there")
        return put

    def steps(self, frame, path):
        """Back and next, if what the layer shows has a next one."""
        def fill(inside):
            for place, what, sign in zip(grid(inset(inside, 1), 2), ("back", "next"), "‹›", strict=True):
                self.press(place, f"{path}/{what}", sign, size=28)
        self.within(frame, fill, there=f"{path}/steps/there")

    def strip(self, frame, number):
        """A layer as in a mixer: its fader stands."""
        path = f"/layer/{number}"
        self.add(box(frame))
        name, now, percent, level, on, blend, steps = split(inset(frame, 6), 26, 68, 24, 1, 54, 48, 54, across=False, gap=6)
        self.text(name, f"Layer {number}", f"{path}/name", size=self.usual, color=BONE)
        self.text(now, "", f"{path}/visual", lines=True)
        self.text(percent, "", f"{path}/opacity/text", color=BONE)
        self.level(inset(level, 2), f"{path}/opacity")
        self.switch(on, f"{path}/on", "On")
        self.press(blend, f"{path}/blend/next", "Normal", f"{path}/blend/text", size=self.small)
        self.steps(steps, path)

    def layer_row(self, frame, number):
        """The same for a phone: the fader lies."""
        path = f"/layer/{number}"
        self.add(box(frame))
        head, level, keys = split(inset(frame, 5), 24, 0.52, 0.48, across=False, gap=5)
        name, now = split(head, 0.38, 0.62)
        self.text(name, f"Layer {number}", f"{path}/name", size=self.usual, color=BONE, align=1)
        self.text(now, "", f"{path}/visual", align=3)
        self.level(level, f"{path}/opacity")
        on, blend, steps = split(keys, 0.24, 0.32, 0.44)
        self.switch(on, f"{path}/on", "On")
        self.press(blend, f"{path}/blend/next", "Normal", f"{path}/blend/text", size=self.small)
        self.steps(steps, path)

    def effects(self, area):
        """The effects of everything and of each layer, and the crossfader."""
        area = inset(area, 10 if self.phone else 12)
        owners = [("All" if self.phone else "Everything", self.chain("/effect"))]
        owners += [(str(number) if self.phone else f"Layer {number}", self.chain(f"/layer/{number}/effect", number)) for number in range(1, LAYERS + 1)]
        if self.phone:
            self.pager(area, [*owners, ("Mix", self.crossfader)], size=self.inner, name="effects")
            return
        rest, below = split(area, 1, 72, across=False, gap=10)
        self.pager(rest, owners, size=self.inner, name="effects")
        way, seconds = split(below, 0.75, 0.25, gap=16)
        self.fade_over(way)
        self.slide(seconds, "/mix/seconds")

    def fade_over(self, area):
        """The crossfader between its two sides, which it goes to by itself if somebody touches them."""
        first, middle, second = split(area, *([64, 1, 64] if self.phone else [110, 1, 110]))
        for frame, side in (first, "a"), (second, "b"):
            self.add(button(frame, [Osc(f"/mix/to/{side}")]))
            self.text(frame, side.upper(), size=self.large, color=BONE)
        self.slide(middle, "/mix/fader")

    def crossfader(self, area):
        """A page of its own for a phone."""
        _, _, wide, high = area
        way, seconds, sides = split((0, 8, wide, high - 8), 84, 76, 1, across=False, gap=10)
        self.fade_over(way)
        self.slide(seconds, "/mix/seconds")
        for number, frame in enumerate(grid(self.title(sides, "The side of each layer"), 1, LAYERS, 6), 1):
            self.within(frame, lambda inside, number=number: self.side(inside, number), there=f"/layer/{number}/there")

    def side(self, frame, number):
        """The name of a layer, and its side of the crossfader."""
        name, sides = split(frame, 0.45, 0.55, gap=12)
        self.text(name, f"Layer {number}", f"/layer/{number}/name", size=self.usual, color=BONE, align=1)
        self.sides(sides, number)

    def sides(self, area, number):
        self.options(area, f"/layer/{number}/side", {"always": "Always", "a": "A", "b": "B"}, 3)

    def chain(self, path, number=0):
        """The page with the effects of a layer, or without a number with those of everything."""
        def fill(area):
            _, _, wide, high = area
            head, rest = split((0, 8, wide, high - 8), 60 if self.phone else 44, 1, across=False, gap=6)
            words, sides = split(head, *((0.5, 0.5) if self.phone else (0.75, 0.25)), gap=12)
            name, hint = split(words, 22, 1, across=False, gap=0) if self.phone else split(words, 0.33, 0.67)
            self.text(name, f"Layer {number}" if number else "All that is on", f"/layer/{number}/name" if number else "", size=self.usual, color=BONE, align=1)
            self.text(hint, "", f"{path}/hint", align=1, lines=True)
            if number:
                self.within(inset(sides, 8) if self.phone else sides, lambda inside: self.sides(inside, number), there=f"/layer/{number}/there")
            if self.phone:
                self.pager(rest, [(f"{first} and {first + 1}", self.pair(path, first)) for first in range(1, MOST, 2)], size=self.inner, name=f"effects {number}")
                return
            for place, frame in enumerate(grid(rest, MOST), 1):
                self.within(frame, lambda inside, place=place: self.effect(inside, f"{path}/{place}"), there=f"{path}/{place}/there")
        return fill

    def pair(self, path, first):
        def fill(area):
            _, _, wide, high = area
            for place, frame in enumerate(grid((0, 6, wide, high - 6), 1, 2, 6), first):
                self.within(frame, lambda inside, place=place: self.effect(inside, f"{path}/{place}"), there=f"{path}/{place}/there")
        return fill

    def effect(self, frame, path):
        """An effect: its name, on, how much of it, and its knobs. What moves by itself says so in place of its value."""
        self.add(box(frame))
        inside = inset(frame, 6)
        if self.phone:
            head, first, second, third = split(inside, 22, *[1 / 3] * 3, across=False, gap=3)
            (on, amount), knobs = split(first, 84, 1), (*grid(second, 2), *grid(third, 2))
            on = on[0], on[1] + 26, on[2], on[3] - 26        # beside the fader, not beside its name
        else:
            head, on, amount, *knobs = split(inside, 26, 46, *[0.2] * (KNOBS + 1), across=False, gap=6)
        self.text(head, "Effect", f"{path}/name", size=self.usual, color=BONE, align=1 if self.phone else 2)
        self.switch(on, f"{path}/on", "On")
        self.knob(amount, f"{path}/amount", "Amount")
        for number, place in enumerate(knobs, 1):
            knob = f"{path}/knob/{number}"
            self.within(place, lambda area, knob=knob: self.knob(area, knob), there=f"{knob}/there")

    def knob(self, area, path, text=""):
        head, body = split(area, 24, 1, across=False, gap=2)
        name, value = split(head, 0.55, 0.45, gap=0)
        self.text(name, text, "" if text else f"{path}/name", align=1, color=BONE)
        self.text(value, "", f"{path}/text", align=3)
        self.level(body, path)

    def zones(self, area):
        rest = self.mapping(inset(area, 10 if self.phone else 12), outlines=True)
        count = 4 if self.phone else 8

        def page(first):
            def fill(inside):
                _, _, wide, high = inside
                head, below = split((0, 4, wide, high - 4), 24 if self.phone else 46, 1, across=False, gap=0)
                if self.phone:
                    self.text(head, "Numbers: the layers that a zone shows")
                else:
                    self.text(self.columns(head)[0], "Zone", align=1)
                    self.text(self.columns(head)[2], "Opacity")
                    for number, frame in enumerate(self.columns(head)[4:], 1):
                        self.within(frame, lambda inside, number=number: self.text(inside, "", f"/layer/{number}/name", lines=True), there=f"/layer/{number}/there")
                self.controls.append(group(below, self.collect(self.rows(self.zone_row, "/zone", first, count), below)))
            return fill

        names = "{}–{}" if self.phone else "Zones {}–{}"
        self.pager(rest, [*((names.format(first, first + count - 1), page(first)) for first in range(1, ZONES + 1, count)), ("Shapes", self.shapes)], size=self.inner, name="zones")

    def shapes(self, area):
        """A picture of the projection for many fingers, and which of the zones has handles. The script puts the lines and the names where they belong."""
        _, _, wide, high = area
        if self.phone:
            picture, title, keys, step, words = split((0, 8, wide, high - 8), wide * PICTURE[1] / PICTURE[0], 34, 64, 64, 1, across=False, gap=10)
        else:
            side = (high - 8) * PICTURE[0] / PICTURE[1]
            picture, right = split((0, 8, wide, high - 8), side, 1, gap=16)
            title, keys, step, words = split(right, 34, 64, 64, 1, across=False, gap=10)
        self.within(picture, self.picture)
        self.add(label(title, "No zone", size=self.large, color=BONE, name="chosen zone"))
        for places, kinds in (keys, (("‹", -1), ("›", 1))), (step, ("undo", "redo")):
            for frame, kind in zip(grid(places, 2), kinds, strict=True):
                if isinstance(kind, str):
                    self.press(frame, f"/mapping/{kind}")
                else:
                    self.add(button(frame, [], color=BLUE, script=tell("zone", kind[1])))
                    self.text(frame, kind[0], size=28, color=BONE)
        self.text((words[0], words[1], words[2], min(words[3], 210)), "Tap a shape to choose it. One finger moves it, or one of its corners. Two fingers move, turn and size it.", lines=True, align=1)

    def picture(self, area):
        """All parts lie side by side in the file, and the script moves them. The rim is as wide as on the page of the controls."""
        _, _, wide, high = area
        self.add(box(area, BLACK), box((wide * RIM / PICTURE[0], high * RIM / PICTURE[1], wide * (1 - 2 * RIM / PICTURE[0]), high * (1 - 2 * RIM / PICTURE[1])), PANEL), canvas(area))
        spots = grid(inset(area, 4), 4, SHOWN // 4, 2)
        for number, spot in enumerate(spots, 1):
            frame = box(spot, SOFT, 0.16, name=f"zone {number}", visible=False)
            frame.more["outline"] = True
            self.add(frame)
        for number in range(1, CORNERS + 1):
            self.add(box((number * DOT, 4, DOT, DOT), AMBER, name=f"dot {number}", visible=False))
        for number in range(1, CORNERS + 1):
            handle = box((number * 6, 20, HANDLE, HANDLE), BONE, name=f"corner {number}", visible=False)
            handle.more["shape"] = 2        # a circle
            self.add(handle)
        for number, (x, y, w, _) in enumerate(spots, 1):
            name = label((x, y, w, 24), "", f"/zone/{number}/name", size=self.small, color=BONE, name=f"name {number}")
            name.more["visible"] = False
            self.add(name)
        self.text((20, high / 2 - 30, wide - 40, 60), "There is no zone yet. Add one in the controls.", lines=True, name="no zone")

    def collect(self, fill, area):
        outside, self.controls = self.controls, []
        fill((0, 0, area[2], area[3]))
        inside, self.controls = self.controls, outside
        return inside

    @staticmethod
    def columns(frame):
        """Of a zone on a tablet: name, on, fader, percent, and one for each layer."""
        name, on, level, percent, matrix = split(frame, 190, 80, 1, 66, 8 * 68 + 7 * 6)
        return name, on, level, percent, *grid(matrix, LAYERS, gap=6)

    def zone_row(self, frame, number):
        path = f"/zone/{number}"
        self.add(box(frame))
        if self.phone:
            head, middle, keys = split(inset(frame, 5), 24, 0.5, 0.5, across=False, gap=5)
            name, percent = split(head, 0.75, 0.25)
            on, level = split(middle, 72, 1)
            places = grid(keys, LAYERS, gap=4)
        else:
            name, on, level, percent, *places = (inset(place, 3) for place in self.columns(frame))
        self.text(name, f"Zone {number}", f"{path}/name", size=self.usual, color=BONE, align=1)
        self.text(percent, "", f"{path}/opacity/text", align=3, color=BONE)
        self.switch(on, f"{path}/on", "On")
        self.level(level, f"{path}/opacity")
        for layer, place in enumerate(places, 1):
            self.within(place, lambda inside, layer=layer: self.switch(inset(inside, 1), f"{path}/layer/{layer}", str(layer), color=LIT), there=f"/layer/{layer}/there")

    def setlists(self, area):
        area = inset(area, 10 if self.phone else 12)
        if self.phone:
            pages = [(f"Layers {first}–{first + 3}", self.sets(first, 4)) for first in range(1, LAYERS + 1, 4)]
            self.pager(area, [*pages, ("Scenes", self.scenes)], size=self.inner, name="setlists")
            return
        left, right = split(area, 0.68, 0.32, gap=16)
        head, rows = split(left, 48, 1, across=False)
        self.text(head, "", "/setlist/hint", align=1)
        self.within(rows, self.sets(1, LAYERS))
        self.within(right, self.scenes)

    def sets(self, first, count):
        def fill(area):
            rows = split(area, 30, 1, across=False, gap=4)[1] if self.phone else area
            if self.phone:
                self.text((0, 2, area[2], 30), "", "/setlist/hint")
            for number, frame in enumerate(grid(rows, 1, count, 6), first):
                self.within(frame, lambda inside, number=number: self.setlist(inside, number), there=f"/layer/{number}/there")
        return fill

    def setlist(self, frame, number):
        """What a layer plays, what follows, and the buttons for it."""
        path = f"/layer/{number}"
        self.add(box(frame))
        inside = inset(frame, 6)
        if self.phone:
            head, first, second, bar, keys = split(inside, 24, 24, 22, 6, 1, across=False, gap=2)
            (name, content), (now, left), (coming, place) = split(head, 0.38, 0.62), split(first, 1, 60), split(second, 1, 60)
        else:
            names, texts, times, keys = split(inside, 190, 1, 86, 292, gap=10)
            name, content = split(names, 0.5, 0.5, across=False, gap=0)
            now, bar, coming = split(texts, 0.5, 5, 0.5, across=False, gap=0)
            left, place = split(times, 0.5, 0.5, across=False, gap=0)
        self.text(name, f"Layer {number}", f"{path}/name", size=self.usual, color=BONE, align=1)
        self.text(content, "", f"{path}/content", align=3 if self.phone else 1)
        self.text(now, "", f"{path}/visual", color=BONE, align=1)
        self.within(bar, lambda inside: self.add(meter(inside, f"{path}/passed", color=AMBER)), there=f"{path}/setlist/there")
        self.text(coming, "", f"{path}/coming", align=1)
        self.text(left, "", f"{path}/left", size=self.usual, color=BONE, align=3)
        self.text(place, "", f"{path}/place", align=3)

        def fill(inside):
            back, pause, go = split(inset(inside, 1), 0.28, 0.32, 0.4)
            self.press(back, f"{path}/back", "Back")
            self.within(pause, lambda area: self.switch(inset(area, 1), f"{path}/pause", "Pause", color=LIT), there=f"{path}/setlist/there")
            self.press(go, f"{path}/next", "Go", color=GREEN, size=self.large)
        self.within(keys, fill, there=f"{path}/steps/there")

    def scenes(self, area):
        """Mappings that were saved with a name."""
        _, _, wide, high = area
        head, rest = split((0, 6 if self.phone else 0, wide, high - (6 if self.phone else 0)), 48, 1, across=False)
        words, undo = split(head, 1, 110)
        self.text(words, "Scenes: saved mappings", align=1)
        self.press(undo, "/mapping/undo")
        for number, frame in enumerate(grid(rest, 2, SCENES // 2), 1):
            self.within(frame, lambda inside, number=number: self.press(inset(inside, 1), f"/mapping/load/{number}", "", f"/mapping/load/{number}/label", lines=True),
                        there=f"/mapping/load/{number}/there")

    def mixer(self, area):
        """The sound: what the show follows, and a strip for each input and each output. What does nothing now is hidden by the studio."""
        head, line, rest = split(inset(area, 12), 56, 36, 1, across=False)
        self.follows(head)
        self.follow_line(line)
        columns = grid(rest, INPUTS + OUTPUTS + 1)
        for path, name, frame in self.strips(columns):
            self.within(frame, lambda inside, path=path, name=name: self.channel(inside, path, name), there=f"{path}/there")

    @staticmethod
    def strips(frames):
        """(address, name, place) of all inputs, outputs, and all outputs together."""
        names = [(f"/sound/{number}", f"Input {number}") for number in range(1, INPUTS + 1)] + [(f"/sound/out/{number}", f"Output {number}") for number in range(1, OUTPUTS + 1)] + [("/sound/out", ALL_OUTPUTS)]
        return [(path, name, frame) for (path, name), frame in zip(names, frames, strict=True)]

    def follows(self, area):
        """One choice: what the show follows. It is only there while there is something to choose."""
        def fill(inside):
            frames = grid(inside, *(2, 5) if self.phone else (INPUTS + 2, 1))
            self.choice(frames[0], "/sound/follow", "auto", "Automatic")
            for number, frame in enumerate(frames[1:-1], 1):
                self.within(frame, lambda pad, number=number: self.choice(pad, "/sound/follow", str(number), "", f"/sound/follow/{number}/name"), there=f"/sound/{number}/there")
            self.within(frames[-1], lambda pad: self.choice(pad, "/sound/follow", "mix", "Everything in the mix"), there="/sound/follow/mix/there")
        self.within(area, fill, there="/sound/follow/there")

    def choice(self, frame, path, name, text, address=""):
        self.add(button(frame, [Osc(f"{path}/{name}")]))
        self.text(inset(frame, 3), text, address, size=self.small, color=BONE, lines=True)

    def follow_line(self, frame):
        """What the show follows now, and how loud that is."""
        now, level = split(frame, 0.5, 0.5)
        self.text(now, "", "/sound/says", align=1, size=self.small if self.phone else self.usual, lines=self.phone)
        self.add(meter(inset(level, 8), "/sound/level"))

    def channel(self, frame, path, name):
        """An input or an output with a standing fader."""
        self.add(box(frame))
        head, state, level, said, *keys = split(inset(frame, 6), 64, 66, 1, 24, 50, 50, across=False, gap=6)
        self.names(head, state, path, name)
        way, loud = split(level, 1, 14, gap=8)
        self.fader_of(way, path, name)
        self.meter_of(loud, path)
        self.text(said, "", f"{path}/level/text", color=BONE)
        self.keys_of(keys, path, name)

    def names(self, head, state, path, name):
        everything = name == ALL_OUTPUTS
        self.text(head, name, "" if everything else f"{path}/name", size=self.usual if self.phone else self.small, color=BONE, lines=not self.phone, align=1 if self.phone else 2)
        if not everything:
            self.text(state, "", f"{path}/state", size=self.small, lines=True, align=1 if self.phone else 2)

    def fader_of(self, frame, path, name):
        if name == ALL_OUTPUTS:         # its strip is only there while the fader does something
            self.level(frame, f"{path}/level")
        else:
            self.within(frame, lambda inside: self.level(inside, f"{path}/level"), there=f"{path}/level/there")

    def meter_of(self, frame, path):
        """An input always has one, and an output while it plays."""
        def fill(inside):
            self.add(meter(inside, f"{path}/meter"))
        if path.startswith("/sound/out/"):
            self.within(frame, fill, there=f"{path}/level/there")
        else:
            self.add(meter(frame, f"{path}/meter"))

    def keys_of(self, frames, path, name):
        """The one switch that each of them has, and Solo."""
        def main(inside):
            self.add(button(inside, [Osc(f"{path}/on")], toggle=True, color=LIT))
            self.text(inside, "", f"{path}/on/name", size=self.small, color=BONE)
        if name != ALL_OUTPUTS:
            self.within(frames[0], main, there=f"{path}/on/there")
        if not path.startswith("/sound/out"):
            self.within(frames[1], lambda inside: self.switch(inside, f"{path}/solo", color=BLUE, size=self.small), there=f"{path}/solo/there")

    def channel_row(self, frame, path, name):
        """The same for a phone: the fader lies, and the switches are beside it."""
        self.add(box(frame))
        head, level, loud = split(inset(frame, 5), 42, 1, 10, across=False, gap=5)
        words, said = split(head, 0.74, 0.26)
        self.names(*split(words, 22, 20, across=False, gap=0), path, name)
        self.text(said, "", f"{path}/level/text", align=3)
        if name == ALL_OUTPUTS:
            self.fader_of(level, path, name)
        else:
            way, *keys = split(level, 0.6, 0.4) if path.startswith("/sound/out") else split(level, 0.46, 0.3, 0.24)
            self.fader_of(way, path, name)
            self.keys_of(keys, path, name)
        self.meter_of(loud, path)

    def sound(self, area):
        """On a phone, the beat and the mixer have one page together."""
        def some(first, last, rows):
            def fill(inside):
                head, rest = split(inset(inside, 6), 36, 1, across=False)
                self.follow_line(head)
                for (path, name, _), frame in zip(self.strips([None] * (INPUTS + OUTPUTS + 1))[first:last], grid(rest, 1, rows, 6), strict=False):
                    self.within(frame, lambda one, path=path, name=name: self.channel_row(one, path, name), there=f"{path}/there")
            return fill

        def follow(inside):
            head, rest = split(inset(inside, 6), 36, 1, across=False)
            self.follow_line(head)
            self.follows(rest)
        half = INPUTS // 2
        self.pager(area, [("Beat", self.beat), ("Follow", follow), ("In 1–4", some(0, half, half)), ("In 5–8", some(half, INPUTS, half)), ("Out", some(INPUTS, None, OUTPUTS + 1))], size=self.inner, name="sounds")

    def beat(self, area):
        area = inset(area, 10 if self.phone else 12)
        head, lights, keys, fine, sources, *foot = split(area, *((0.2, 44, 0.3, 0.14, 0.36, 66, 66) if self.phone else (0.28, 64, 0.32, 0.16, 0.24, 78)), across=False)
        self.add(box(head))
        number, about = split(inset(head, 8), 0.44, 0.56)
        self.text(number, "–", "/sync/bpm", size=42 if self.phone else 88, color=BONE)
        source, track = split(about, 0.4, 0.6, across=False, gap=0)
        self.text(source, "", "/sync/now", size=self.usual if self.phone else self.large, color=AMBER, align=1)
        self.text(track, "", "/sync/track", align=1, lines=True)
        self.add(*(self.light(frame, beat) for beat, frame in enumerate(grid(lights, 4), 1)))
        tap, one = split(keys, 0.7, 0.3)
        self.press(tap, "/sync/tap", color=LIT, size=44)
        self.press(one, "/sync/downbeat", "Bar begins now", size=self.usual if self.phone else self.large, lines=True)
        for frame, (path, text) in zip(grid(fine, 4), (("later", "Later"), ("earlier", "Earlier"), ("half", "½"), ("double", "× 2")), strict=True):
            self.press(frame, f"/sync/{path}", text)
        names = {"auto": "Best"} | {name: kind.short for name, kind in KINDS.items()}
        self.options(self.title(sources, "Beat from"), "/sync/source", names, 4 if self.phone else 8)
        two = foot if self.phone else grid(foot[0], 2, gap=16)
        self.slide(two[0], "/sync/offset", "Show ahead of the music")
        self.slide(two[1], "/sync/tempo", "Tempo by hand")

    def build(self):
        pages = [("Show", self.show), ("Visuals", self.visuals), ("Layers", self.layers), ("Effects", self.effects), ("Zones", self.zones), ("Setlists", self.setlists), ("Beat", self.beat), ("Sound", self.mixer)]
        if self.phone:
            pages[1:1] = [("Hands", self.hands)]
            pages[4], pages[6:] = ("FX", self.effects), [("Sets", self.setlists), ("Sound", self.sound)]
        self.top()
        self.pager((0, self.bar, self.wide, self.high - self.bar), pages, size=self.tabs, bottom=self.phone)
        self.offline()
        whole = Control("GROUP", (0, 0, self.wide, self.high), STILL | {"name": "Motion Studio"}, children=self.controls)
        square, left, top = _find(whole, "canvas")
        _, _, wide, high = square.frame
        edge = wide * RIM / PICTURE[0], high * RIM / PICTURE[1]
        square.more["script"] = FINGERS_SCRIPT.replace("@", _numbers(wide, high, left, top, RIM / PICTURE[0], RIM / PICTURE[1], TOUCHED / (wide - 2 * edge[0])), 1)
        whole.more["script"] = SCRIPT.replace("@", _numbers(*edge, wide - 2 * edge[0], high - 2 * edge[1]), 1)
        return whole


def _numbers(*values):
    return ", ".join(map(_number, values))


def _find(control, name, left=0.0, top=0.0):
    """A control by its name, and where it is on the layout."""
    left, top = left + control.frame[0], top + control.frame[1]
    if control.more.get("name") == name:
        return control, left, top
    return next(filter(None, (_find(child, name, left, top) for child in control.children)), None)


def layout(table, *, phone=False, rest=lambda: None):
    """The file for a table of parameters. ``rest`` is called after each step."""
    return pack(Layout(table, phone=phone, rest=rest).build(), rest)


_made, _making = {}, threading.Lock()       # {for a phone: (what the table was like, the file)}


def kept(table, *, phone=False):
    """The same for a running show: made slowly enough for the picture, and only again when the table has changed."""
    like = [(parameter.path, parameter.kind, parameter.label, parameter.low, parameter.high, parameter.choices, parameter.unit) for parameter in table]
    with _making:       # several phones may want it at the same time
        if _made.get(phone, (None,))[0] != like:
            _made[phone] = like, layout(table, phone=phone, rest=easy())
        return _made[phone][1]
