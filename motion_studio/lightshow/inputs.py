"""Game controllers, keyboard and mouse at the studio, for the light show.

SDL knows the buttons of Xbox, PlayStation and many other controllers and gives
all of them the same names. Here they become words such as "pad a" or "space";
what they do is decided in ``desk``.
"""

import logging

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
TRIGGERS = {pygame.CONTROLLER_AXIS_TRIGGERLEFT: "pad l2", pygame.CONTROLLER_AXIS_TRIGGERRIGHT: "pad r2"}
PULLED, LOOSE = 0.2, 0.06   # from where a trigger counts as pressed, and below which as let go. That is half and a third of its way
KEYS = {
    pygame.K_KP_ENTER: "return", pygame.K_KP_PLUS: "+", pygame.K_EQUALS: "+", pygame.K_PLUS: "+", pygame.K_KP_MINUS: "-", pygame.K_MINUS: "-",
}
MOUSE = {1: "mouse", 2: "mouse middle", 3: "mouse right", 6: "mouse back", 7: "mouse forward"}  # SDL counts the wheel as 4 and 5
HOLDS = {"up", "down", "left", "right", "pad up", "pad down", "pad left", "pad right", "stick up", "stick down", "stick left", "stick right", "backspace"}
FIRST, AGAIN = 0.4, 0.11  # seconds until a held button counts again
TAP = 0.8               # seconds until the button in the middle counts as held. That belongs to Pi Home, and a short press to the help
REST = 0.16             # how far a stick may be off its middle at rest
FULL = 32767


def _stick(pad, axis):
    """Position of a stick or trigger from -1 to 1, with a calm middle and fine control around it."""
    value = max(-1.0, min(1.0, pad.get_axis(axis) / FULL))
    much = max(0.0, abs(value) - REST) / (1 - REST)
    return much ** 1.6 * (1 if value > 0 else -1)


class Inputs:
    def __init__(self):
        self.pads = {}                  # instance id: controller
        self.pressed = []               # what was pressed since ``take``
        self.typed = ""                 # the text since then
        self.pointer = None             # place of the mouse, once it has moved
        self.moved = 0.0                # seconds since then
        self.drags = []                 # x, y, dx, dy of the mouse while its button was held
        self.wheel = 0
        self._held, self._down = {}, {}         # names and seconds: until they count again, and since they were pressed
        controller.init()

    # -- events ---------------------------------------------------------------------
    def handle(self, event):
        kind = event.type
        if kind == pygame.CONTROLLERBUTTONDOWN:
            if event.button == pygame.CONTROLLER_BUTTON_GUIDE:
                self._down["pad home"] = 0.0
            else:
                self._press(BUTTONS.get(event.button))
        elif kind == pygame.CONTROLLERBUTTONUP and event.button == pygame.CONTROLLER_BUTTON_GUIDE:
            if self._down.pop("pad home", TAP) < TAP:
                self.pressed.append("pad home")
        elif kind == pygame.CONTROLLERBUTTONUP:
            self._release(BUTTONS.get(event.button))
        elif kind == pygame.KEYDOWN:
            self.typed += event.unicode if event.unicode.isprintable() else ""
            self._press(KEYS.get(event.key) or pygame.key.name(event.key))
        elif kind == pygame.KEYUP:
            self._release(KEYS.get(event.key) or pygame.key.name(event.key))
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
            if self.pads.pop(event.instance_id, None) is not None:
                self._down.clear()
                self._held.clear()
                self.pressed.append("pad gone")

    def _point(self, place):
        self.pointer = min(SCREEN_W - 1, max(0, place[0])), min(SCREEN_H - 1, max(0, place[1]))
        self.moved = 0.0

    def _press(self, name):
        if name:
            self.pressed.append(name)
            self._down[name] = 0.0
            if name in HOLDS:
                self._held[name] = -FIRST

    def _release(self, name):
        self._down.pop(name, None)
        self._held.pop(name, None)

    def _plug(self, index):
        try:
            pad = controller.Controller(index)
            number = pad.as_joystick().get_instance_id()
        except pygame.error as error:
            log.warning("cannot use a controller: %s", error)
            return
        if number not in self.pads:
            self.pads[number] = pad
            log.info("controller: %s", pad.name)
            self.pressed.append("pad new")

    # -- for each frame ----------------------------------------------------------------
    def update(self, dt):
        """Repeat what is held down, and let the left stick press directions and the triggers be buttons."""
        self.moved += dt
        x, y = self.stick(pygame.CONTROLLER_AXIS_LEFTX), self.stick(pygame.CONTROLLER_AXIS_LEFTY)
        for name, much in (("stick left", -x), ("stick right", x), ("stick up", -y), ("stick down", y)):
            if much > 0.5 and name not in self._held:
                self._press(name)
            elif much < 0.25:
                self._release(name)
        for axis, name in TRIGGERS.items():
            much = self.stick(axis)
            if much > PULLED and name not in self._down:
                self._press(name)
            elif much < LOOSE:
                self._release(name)
        for name in self._down:
            self._down[name] += dt
        for name in self._held:
            self._held[name] += dt
            if self._held[name] >= AGAIN:
                self._held[name] = 0.0
                self.pressed.append(name)

    def stick(self, axis):
        """Where a stick or trigger is. Among several controllers, the one that moves it most."""
        return max((_stick(pad, axis) for pad in self.pads.values()), key=abs, default=0.0)

    def held(self, less, more):
        """-1, 0 or 1 for a pair of keys."""
        return (more in self._down) - (less in self._down)

    def long(self, name, seconds):
        """Whether something has been held down for so long."""
        return self._down.get(name, 0.0) >= seconds

    def take(self):
        """(what was pressed, the text, strokes of the mouse, turns of its wheel) since the last call."""
        news = self.pressed, self.typed, self.drags, self.wheel
        self.pressed, self.typed, self.drags, self.wheel = [], "", [], 0
        return news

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
