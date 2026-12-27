"""Game controllers, keyboard, mouse and touch screen at the studio, for the light show.

SDL knows the buttons of Xbox, PlayStation and many other controllers and gives
all of them the same names. Here they become words such as "pad a" or "space";
what they do is decided in ``desk``.
"""

import logging
import math
from pathlib import Path
import re
import sys
import time

import pygame
from pygame._sdl2 import controller

from ..engine.render import SCREEN_H, SCREEN_W

log = logging.getLogger(__name__)

BUTTONS = {
    pygame.CONTROLLER_BUTTON_A: "pad a", pygame.CONTROLLER_BUTTON_B: "pad b", pygame.CONTROLLER_BUTTON_X: "pad x", pygame.CONTROLLER_BUTTON_Y: "pad y",
    pygame.CONTROLLER_BUTTON_LEFTSHOULDER: "pad l1", pygame.CONTROLLER_BUTTON_RIGHTSHOULDER: "pad r1",
    pygame.CONTROLLER_BUTTON_LEFTSTICK: "pad l3", pygame.CONTROLLER_BUTTON_RIGHTSTICK: "pad r3",
    pygame.CONTROLLER_BUTTON_START: "pad menu", pygame.CONTROLLER_BUTTON_BACK: "pad view",
    pygame.CONTROLLER_BUTTON_DPAD_UP: "pad up", pygame.CONTROLLER_BUTTON_DPAD_DOWN: "pad down",
    pygame.CONTROLLER_BUTTON_DPAD_LEFT: "pad left", pygame.CONTROLLER_BUTTON_DPAD_RIGHT: "pad right",
}
PULLED, LOOSE = 0.2, 0.06   # from where a trigger counts as pressed, and below which as let go. That is half and a third of its way
PUSHED, BACK = 0.5, 0.25    # the same for the left stick
LEANS = {                   # what they press: its name, which way that is, and the two places
    pygame.CONTROLLER_AXIS_TRIGGERLEFT: (("pad l2", 1, PULLED, LOOSE),), pygame.CONTROLLER_AXIS_TRIGGERRIGHT: (("pad r2", 1, PULLED, LOOSE),),
    pygame.CONTROLLER_AXIS_LEFTX: (("stick left", -1, PUSHED, BACK), ("stick right", 1, PUSHED, BACK)),
    pygame.CONTROLLER_AXIS_LEFTY: (("stick up", -1, PUSHED, BACK), ("stick down", 1, PUSHED, BACK)),
}
KEYS = {
    pygame.K_KP_ENTER: "return", pygame.K_KP_PLUS: "+", pygame.K_EQUALS: "+", pygame.K_PLUS: "+", pygame.K_KP_MINUS: "-", pygame.K_MINUS: "-",
}
MOUSE = {1: "mouse", 2: "mouse middle", 3: "mouse right", 6: "mouse back", 7: "mouse forward"}  # SDL counts the wheel as 4 and 5
HOLDS = {"up", "down", "left", "right", "pad up", "pad down", "pad left", "pad right", "stick up", "stick down", "stick left", "stick right", "backspace"}
LOST = 8.0              # seconds without a word of a finger. When another one comes down after that, the first is taken for gone
FIRST, AGAIN = 0.4, 0.11  # seconds until a held button counts again
TAP = 0.8               # seconds until the button in the middle counts as held. That belongs to Pi Home, and a short press to the help
DEVICES = Path("/proc/bus/input/devices")
NOT_MICE = re.compile(r"controller|gamepad|joystick|dualsense|dualshock|playstation|xbox|valve|steam|nintendo|joy-?con", re.IGNORECASE)
# An explanation is written for buttons. A finger does the same things in other words.
FINGER = {"Up and down:": "< and >:", "Left, right:": "On the fader:", "Left and right change": "A tap changes", "Press": "Tap", "press": "tap"}
FOR_BUTTONS = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, FINGER))})(?!\w)")        # whole words only: a name may have some of these letters
REST = 0.16             # how far a stick may be off its middle at rest
FULL = 32767


def has_mouse():
    """Whether there is a real mouse. Some controllers have a touchpad, or say that they are a mouse as well."""
    if sys.platform != "linux":
        return True
    try:
        blocks = DEVICES.read_text(encoding="utf-8", errors="replace").split("\n\n")
    except OSError:
        return True
    for block in blocks:
        name, kinds = re.search(r'Name="(.*)"', block), re.search(r"EV=([0-9a-f]+)", block)
        if re.search(r"Handlers=.*\bmouse\d", block) and kinds and int(kinds[1], 16) & 4 and not (name and NOT_MICE.search(name[1])):     # 4: it tells how far it has moved
            return True
    return False


def _place(value):
    """Where a stick or trigger is, from -1 to 1, with a calm middle and fine control around it."""
    value = max(-1.0, min(1.0, value / FULL))
    much = max(0.0, abs(value) - REST) / (1 - REST)
    return much ** 1.6 * (1 if value > 0 else -1)


class Inputs:
    def __init__(self):
        self.pads = {}                  # instance id: controller
        self.pressed = []               # what was pressed since ``take``
        self.typed = ""                 # the text since then
        self.pointer = None             # place of the mouse, once it has moved
        self.moved = 0.0                # seconds since then
        self.arrow = False              # whether that was a mouse. A finger needs no pointer
        self.began = 0, 0               # where its button went down, or the finger
        self.used = "keys"              # what somebody has worked with last: "pad", "keys" (or the mouse) or "finger". The hints on the projection follow that
        self._finger = None             # the one that counts as the mouse
        self._fingers = {}              # all of them: seconds since each did something, and where
        self.touches, self._touches = [], []            # "down", "move" or "up", number, x, y of every finger before the last ``take``, and since then
        self._mouse, self._checked = False, -1e9
        self.drags = []                 # x, y, dx, dy of the mouse while its button was held
        self.wheel = 0
        self._held, self._down = {}, {}         # names and seconds: until they count again, and since they were pressed
        controller.init()

    # -- events ---------------------------------------------------------------------
    def handle(self, event):
        kind = event.type
        if kind == pygame.CONTROLLERBUTTONDOWN:
            if event.button == pygame.CONTROLLER_BUTTON_GUIDE:
                self._down["pad home"], self.used = 0.0, "pad"
            else:
                self._press(BUTTONS.get(event.button))
        elif kind == pygame.CONTROLLERBUTTONUP and event.button == pygame.CONTROLLER_BUTTON_GUIDE:
            if self._down.pop("pad home", TAP) < TAP:
                self.pressed.append("pad home")
        elif kind == pygame.CONTROLLERBUTTONUP:
            self._release(BUTTONS.get(event.button))
        elif kind == pygame.CONTROLLERAXISMOTION:
            self._move(event)
        elif kind == pygame.KEYDOWN:
            self.typed += event.unicode if event.unicode.isprintable() else ""
            self._press(KEYS.get(event.key) or pygame.key.name(event.key))
        elif kind == pygame.KEYUP:
            self._release(KEYS.get(event.key) or pygame.key.name(event.key))
        elif kind in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
            self._touch(event)
        elif kind in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP) and (getattr(event, "touch", False) or not self._has_mouse()):
            return                      # with a desktop, a finger comes a second time as a mouse
        elif kind == pygame.MOUSEMOTION:
            self._point(event.pos)
            if event.buttons[0]:
                self.drags.append((*event.pos, *event.rel))
        elif kind == pygame.MOUSEBUTTONDOWN:
            self._point(event.pos)
            self._press(MOUSE.get(event.button))
        elif kind == pygame.MOUSEBUTTONUP:
            self._release(MOUSE.get(event.button))
        elif kind == pygame.MOUSEWHEEL:
            self.wheel += event.y
            self.moved = 0.0
        elif kind == pygame.CONTROLLERDEVICEADDED:
            self._plug(event.device_index)
        elif kind == pygame.CONTROLLERDEVICEREMOVED:
            pad = self.pads.pop(event.instance_id, None)
            if pad is not None:
                pad.quit()      # pygame keeps its file open otherwise
                self._down.clear()
                self._held.clear()
                self.pressed.append("pad gone")

    def _point(self, place, arrow=True):
        self.pointer = min(SCREEN_W - 1, max(0, place[0])), min(SCREEN_H - 1, max(0, place[1]))
        self.moved, self.arrow = 0.0, arrow
        if self.touched != (not arrow):
            self.used = "finger" if not arrow else "keys"

    def _touch(self, event):
        """All fingers on a touch screen, or on the page of Pi Home that shows the display. The first one is a mouse with its button held as well."""
        number, x, y = event.finger_id, event.x * SCREEN_W, event.y * SCREEN_H
        if event.type == pygame.FINGERDOWN:
            for other in [other for other, (silent, _) in self._fingers.items() if silent > LOST]:
                self._lift(other, *self._fingers[other][1])
            self._finger = number if self._finger is None else self._finger
        elif number not in self._fingers:
            return
        self._fingers[number] = 0.0, (x, y)
        self.moved = 0.0
        if event.type == pygame.FINGERUP:
            self._lift(number, x, y)
            return
        self._touches.append(("down" if event.type == pygame.FINGERDOWN else "move", number, x, y))
        if number != self._finger:
            return
        self._point((x, y), arrow=False)
        if event.type == pygame.FINGERDOWN:
            self._press("mouse", finger=True)
        else:
            self.drags.append((*self.pointer, event.dx * SCREEN_W, event.dy * SCREEN_H))

    def _lift(self, number, x, y):
        del self._fingers[number]
        self._touches.append(("up", number, x, y))
        if number == self._finger:
            self._point((x, y), arrow=False)
            self._finger = None
            self._release("mouse")

    def _has_mouse(self):
        now = time.monotonic()
        if now - self._checked > 2:
            self._mouse, self._checked = has_mouse(), now
        return self._mouse

    def _press(self, name, *, finger=False):
        if name:
            self.used = "finger" if finger else "pad" if name.startswith(("pad", "stick")) else "keys"
            if name == "mouse":
                self.began = self.pointer
            self.pressed.append(name)
            self._down[name] = 0.0
            if name in HOLDS:
                self._held[name] = -FIRST

    def _release(self, name):
        self._down.pop(name, None)
        self._held.pop(name, None)

    def _move(self, event):
        """A stick or trigger is somewhere else. A short press may be over before the next picture, so each place on its way counts."""
        if event.instance_id in self.pads and event.axis in LEANS:
            others = (_place(pad.get_axis(event.axis)) for number, pad in self.pads.items() if number != event.instance_id)
            self._lean(event.axis, max((_place(event.value), *others), key=abs))

    def _lean(self, axis, much):
        """The triggers are buttons, and the left stick presses directions."""
        for name, way, on, off in LEANS[axis]:
            if much * way > on and name not in self._down:
                self._press(name)
            elif much * way < off:
                self._release(name)

    def _plug(self, index):
        try:
            pad = controller.Controller(index)
            number = pad.as_joystick().get_instance_id()
        except pygame.error as error:
            log.warning("cannot use a controller: %s", error)
            return
        if number in self.pads:
            pad.quit()          # SDL tells about those that were there at the start twice
        else:
            self.pads[number], self.used = pad, "pad"
            log.info("controller: %s", pad.name)
            self.pressed.append("pad new")

    # -- for each frame ----------------------------------------------------------------
    def update(self, dt):
        """Repeat what is held down, and let the left stick press directions and the triggers be buttons."""
        self.moved += dt
        self._fingers = {number: (silent + dt, place) for number, (silent, place) in self._fingers.items()}
        for axis in LEANS:
            self._lean(axis, self.stick(axis))
        for name in self._down:
            self._down[name] += dt
        for name in self._held:
            self._held[name] += dt
            if self._held[name] >= AGAIN:
                self._held[name] = 0.0
                self.pressed.append(name)

    def stick(self, axis):
        """Where a stick or trigger is. Among several controllers, the one that moves it most."""
        return max((_place(pad.get_axis(axis)) for pad in self.pads.values()), key=abs, default=0.0)

    def held(self, less, more):
        """-1, 0 or 1 for a pair of keys."""
        return (more in self._down) - (less in self._down)

    def long(self, name, seconds):
        """Whether something has been held down for so long."""
        return self._down.get(name, 0.0) >= seconds

    @property
    def holding(self):
        """Whether anything is pressed, pushed or touched now."""
        return bool(self._down or self._fingers) or any(map(self.stick, range(4)))

    def hush(self):
        """What is held down now does not repeat before it is pressed again."""
        self._held = dict.fromkeys(self._held, -math.inf)

    def take(self):
        """(what was pressed, the text, strokes of the mouse, turns of its wheel) since the last call. ``touches`` has the same time."""
        self.touches, self._touches = self._touches, []
        news = self.pressed, self.typed, self.drags, self.wheel
        self.pressed, self.typed, self.drags, self.wheel = [], "", [], 0
        return news

    @property
    def touched(self):
        """Whether a finger was the last that did something."""
        return self.used == "finger"

    @property
    def by_pad(self):
        """Whether hints name the buttons of a controller."""
        return self.used == "pad" and bool(self.pads)

    def say(self, pad, keys, finger=""):
        """Of three hints, the one for what somebody works with."""
        return finger if self.touched else pad if self.by_pad else keys

    def told(self, about):
        """An explanation in the words for what somebody works with."""
        return FOR_BUTTONS.sub(lambda found: FINGER[found[0]], about) if self.touched else about

    @property
    def playstation(self):
        """Whether the newest controller has crosses and circles instead of letters."""
        name = next(reversed(self.pads.values())).name.lower() if self.pads else ""
        return any(word in name for word in ("ps3", "ps4", "ps5", "playstation", "dualshock", "dualsense", "sony"))

    @property
    def home(self):
        """What the button in the middle is called. Pi Home listens to it as well, and takes over if it is held."""
        name = next(reversed(self.pads.values())).name.lower() if self.pads else ""
        return "PS button" if self.playstation else "Steam button" if "steam" in name or "valve" in name else "Xbox button" if "xbox" in name else "Home button"

    def close(self):
        self.pads.clear()
        controller.quit()
