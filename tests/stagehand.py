"""Helpers for tests of a running show: somebody with a controller, a keyboard, a mouse and a touch screen."""

from types import SimpleNamespace

import pygame

from motion_studio.engine.render import SCREEN_H, SCREEN_W


def begin(stage):
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None), stage.show.lights.problem
    return stage.show.lights


class Pad:
    """A controller as pygame shows it."""

    plugged = [("Xbox Series X Controller", 7)]

    def __init__(self, index):
        self.name, self.number = self.plugged[index]
        self.axes, self.open = {}, True

    def quit(self):
        self.open = False

    def as_joystick(self):
        return SimpleNamespace(get_instance_id=lambda: self.number)

    def get_axis(self, axis):
        return self.axes.get(axis, 900)  # no stick rests exactly in the middle


class Player:
    """Somebody with a controller, a keyboard, a mouse and a touch screen."""

    def __init__(self, stage):
        self.desk, self.stage = stage.show.desk, stage
        self.fingers = {}               # number: where it is

    def send(self, kind, **facts):
        self.desk.inputs.handle(SimpleNamespace(type=kind, **facts))

    def press(self, *buttons, seconds=0.05):
        for button in buttons:
            self.send(pygame.CONTROLLERBUTTONDOWN, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))
            self.stage.run(seconds)
            self.send(pygame.CONTROLLERBUTTONUP, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))
            self.stage.run(0.02)        # the button in the middle counts when it is let go

    def pull(self, trigger):
        """Pull a trigger, and let it go."""
        pad = next(iter(self.desk.inputs.pads.values()))
        for place in 32767, 0:
            pad.axes[getattr(pygame, f"CONTROLLER_AXIS_{trigger}")] = place
            self.stage.run(0.05)

    def type(self, *keys):
        for key in keys:
            code = getattr(pygame, f"K_{key}")
            self.send(pygame.KEYDOWN, key=code, unicode=key if len(key) == 1 else " " if key == "SPACE" else "")
            self.stage.run(0.05)
            self.send(pygame.KEYUP, key=code)

    def point(self, x, y, click=0, rel=(0, 0), held=0):
        self.send(pygame.MOUSEMOTION, pos=(x, y), rel=rel, buttons=(held, 0, 0))
        if click:
            self.send(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=click)
        self.stage.run(0.05)

    def finger(self, number, *place):
        """Put a finger down, move it, or lift it if there is no place."""
        kind = pygame.FINGERUP if not place else pygame.FINGERMOTION if number in self.fingers else pygame.FINGERDOWN
        before = self.fingers.pop(number, place)
        x, y = place or before
        if place:
            self.fingers[number] = place
        self.send(kind, finger_id=number, touch_id=1, x=x / SCREEN_W, y=y / SCREEN_H, dx=(x - before[0]) / SCREEN_W, dy=(y - before[1]) / SCREEN_H)

    def tap(self, x, y):
        self.finger(1, x, y)
        self.stage.run(0.05)
        self.finger(1)
        self.stage.run(0.05)

    def swipe(self, x, y, dx, dy, steps=10):
        """A finger goes down, along, and up again."""
        for step in range(steps + 1):
            self.finger(1, x + dx * step / steps, y + dy * step / steps)
            self.stage.run(0.02)
        self.finger(1)
        self.stage.run(0.05)
