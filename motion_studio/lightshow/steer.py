"""Hands in the picture: bends what a visual shows, on top of the movement it has by itself.

Every frame of a visual begins with the frame before, drawn on a grid that tells
where each point comes from. Moving these places a little moves everything that
is on display, and the visual goes on from there.
"""

import numpy as np

from ..engine.render import SCREEN_H, SCREEN_W

SPEED = 0.45            # widths of the picture in a second, with a stick at its end
TURN, SWIRL = 1.3, 3.2  # radians in a second
GROW = 1.1              # the picture grows by e times this in a second
SOFT = 9.0              # how quickly the picture follows the hand
BRUSH = 0.085           # reach of a stroke, as share of the width
WAVE, WAVE_SECONDS = 0.9, 0.7  # how far the ring of a splash runs, in widths in a second, and for how long
TALL = SCREEN_H / SCREEN_W


class Steer:
    def __init__(self):
        self.push_x = self.push_y = self.turn = self.zoom = self.swirl = 0.0  # what the hand wants, each from -1 to 1
        self._now = np.zeros(5)
        self._strokes, self._splashes = [], []

    def stroke(self, x, y, dx, dy):
        """Drag the picture at a point. All numbers are pixels of the display."""
        self._strokes.append((x / SCREEN_W, y / SCREEN_W, dx / SCREEN_W, dy / SCREEN_W))

    def splash(self, x=SCREEN_W / 2, y=SCREEN_H / 2):
        """Let a ring run through the picture from a point."""
        self._splashes = [*self._splashes[-7:], [x / SCREEN_W, y / SCREEN_W, 0.0]]

    def advance(self, dt):
        """Follow the hand. Call it once for every frame of the display, before ``bend``."""
        self._now += (np.array((self.push_x, self.push_y, self.turn, self.zoom, self.swirl)) - self._now) * min(1.0, dt * SOFT)
        self._now[np.abs(self._now) < 1e-3] = 0
        for splash in self._splashes:
            splash[2] += dt
        self._splashes = [splash for splash in self._splashes if splash[2] < WAVE_SECONDS]

    def bend(self, grid, seconds):
        """Change the grid of a frame: rows of x, y in pixels and u, v from 0 to 1. ``seconds`` have passed since the last one."""
        strokes, self._strokes = self._strokes, []
        if not (strokes or self._splashes or self._now.any()):
            return
        # In widths of the picture, so that a turn is a turn.
        x, y = grid[:, 0] / SCREEN_W, grid[:, 1] / SCREEN_W
        u, v = grid[:, 2] - 0.5, (grid[:, 3] - 0.5) * TALL
        push_x, push_y, turn, zoom, swirl = self._now * seconds
        if turn or zoom or swirl:
            far = u * u + v * v
            angle = -turn * TURN - swirl * SWIRL * np.exp(far * -9)
            cos, sin, size = np.cos(angle), np.sin(angle), np.exp(-zoom * GROW)
            u, v = (u * cos - v * sin) * size, (u * sin + v * cos) * size
        u, v = u - push_x * SPEED, v - push_y * SPEED
        for at_x, at_y, dx, dy in strokes:
            near = np.exp(((x - at_x) ** 2 + (y - at_y) ** 2) * (-0.5 / BRUSH ** 2))
            u, v = u - dx * near, v - dy * near
        for at_x, at_y, age in self._splashes:
            out_x, out_y = x - at_x, y - at_y
            far = np.sqrt(out_x * out_x + out_y * out_y) + 1e-3
            force = np.exp(((far - age * WAVE) / 0.06) ** 2 * -0.5) * (1 - age / WAVE_SECONDS) * seconds * 1.1 / far
            u, v = u - out_x * force, v - out_y * force
        grid[:, 2], grid[:, 3] = u + 0.5, v / TALL + 0.5
