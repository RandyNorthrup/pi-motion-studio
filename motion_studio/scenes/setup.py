"""The test picture for aiming the camera and checking what it sees."""

import cv2
import numpy as np

from ..engine.render import Texture
from ..stage import GOLD, GREEN, RED, H, Scene, W


class CameraCheck(Scene):
    id, name, category = "camera_check", "Camera Check", "setup"
    camera = "any"
    description = "Shows where the camera sees people. Use it to aim the camera, before and after calibration."
    accent = (92, 214, 124)
    music = ""

    def build(self):
        self.seen = Texture.from_array(self.ren, np.zeros((90, 160, 3), np.uint8))
        self.problem = ""

    def update(self, dt, room):
        self.problem = room.problem

    def draw(self, room):
        f = room.field
        level = cv2.merge((f.fresh * 255, f.occupied * 190 + 18, f.heat * 120 + 40))
        self.seen.update(np.clip(level, 0, 255).astype(np.uint8))
        self.gfx.draw(self.seen, W / 2, H / 2, W, H)
        self.gfx.draw_alignment_grid(room.blobs)
        for x, y, ax, ay in ((60, 60, 0, 0), (W - 60, 60, 1, 0), (60, H - 60, 0, 1), (W - 60, H - 60, 1, 1)):
            self.gfx.draw(self.gfx.disc, x, y, 60, color=GOLD)
            self.gfx.text("1234"[ax + 2 * ay], x, y, 34)
        good = not self.problem
        text = self.problem or "Camera and picture match. Bright shapes show what is tracked."
        self.gfx.plate(W / 2, H / 2, min(W - 80, self.gfx.width(text, 32, edge=None) + 90), 84, (20, 60, 40) if good else (90, 24, 30), 0.92, 42)
        self.gfx.text(text, W / 2, H / 2, 32, GREEN if good else RED, edge=None, fit=W - 140)


SCENES = (CameraCheck,)
