"""Helpers for tests of a running show: somebody with a controller, a keyboard and a mouse."""

from types import SimpleNamespace

import pygame


def begin(stage):
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None), stage.show.lights.problem
    return stage.show.lights


class Pad:
    """A controller as pygame shows it."""

    plugged = [("Xbox Series X Controller", 7)]

    def __init__(self, index):
        self.name, self.number = self.plugged[index]
        self.axes = {}

    def as_joystick(self):
        return SimpleNamespace(get_instance_id=lambda: self.number)

    def get_axis(self, axis):
        return self.axes.get(axis, 900)  # no stick rests exactly in the middle


class Player:
    """Somebody with a controller, a keyboard and a mouse."""

    def __init__(self, stage):
        self.desk, self.stage = stage.show.desk, stage

    def send(self, kind, **facts):
        self.desk.inputs.handle(SimpleNamespace(type=kind, **facts))

    def press(self, *buttons, seconds=0.05):
        for button in buttons:
            self.send(pygame.CONTROLLERBUTTONDOWN, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))
            self.stage.run(seconds)
            self.send(pygame.CONTROLLERBUTTONUP, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))
            self.stage.run(0.02)        # the button in the middle counts when it is let go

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
