"""The interaction field: where people are and how they move, as arrays.

A blob list suits one or two hands. A floor full of children needs every leaf
and balloon to feel whichever body is next to it, so scenes sample this field
for all of their objects at once. The vision process works it out and shares the
finished arrays, which leaves more of each frame to the scene.
"""

import cv2
import numpy as np

W, H = 160, 90
CELL = 8.0  # screen pixels per field cell
COARSE_W, COARSE_H = W // 2, H // 2  # the soft surroundings need no detail
_SPOTS_X, _SPOTS_Y = np.array([0, 1, -1, 0, 0], np.float32), np.array([0, 0, 0, 1, -1], np.float32)
# The arrays of a field, as they travel between the processes.
SHARED = np.dtype([("occupied", "<f4", (H, W)), ("heat", "<f4", (H, W)), ("fresh", "<f4", (H, W)), ("flow", "<f4", (H, W, 2)),
                   ("_pressure", "<f4", (COARSE_H, COARSE_W)), ("_push", "<f4", (COARSE_H, COARSE_W, 2)),
                   ("coverage", "<f8"), ("activity", "<f8")])


class Field:
    def __init__(self):
        self.occupied = np.zeros((H, W), np.float32)   # 0..1, smoothed
        self.heat = np.zeros((H, W), np.float32)       # occupancy that fades over a second
        self.fresh = np.zeros((H, W), np.float32)      # occupancy that was not there a moment ago
        self._usual = np.zeros((H, W), np.float32)
        self.flow = np.zeros((H, W, 2), np.float32)    # screen pixels per second
        self._pressure = np.zeros((COARSE_H, COARSE_W), np.float32)
        self._push = np.zeros((COARSE_H, COARSE_W, 2), np.float32)
        self.coverage = 0.0
        self.activity = 0.0
        self._calm = True

    def update(self, mask, flow, dt):
        """Take a uint8 player mask at any size, and optical flow in px/s or None."""
        if mask is None:
            now = np.zeros((H, W), np.float32)
        else:
            if mask.shape != (H, W):
                mask = cv2.resize(mask, (W, H), interpolation=cv2.INTER_AREA)
            now = mask.astype(np.float32) * (1 / 255)
        # Rise at once, so a stomp is never late. Fall over two or three frames.
        self.occupied = cv2.max(now, self.occupied * max(0.0, 1 - 14 * dt))
        self.heat = cv2.max(now, self.heat - 1.1 * dt)
        # A foot that comes down is fresh. One that stays there soon is not.
        self.fresh = cv2.max(self.occupied - self._usual * 1.15, 0)
        self._usual += (self.occupied - self._usual) * min(1.0, 1.6 * dt)
        if flow is None:
            self.flow = self.flow * max(0.0, 1 - 8 * dt)
        else:
            self.flow = cv2.resize(flow, (W, H), interpolation=cv2.INTER_LINEAR)
        coarse = cv2.resize(self.occupied, (COARSE_W, COARSE_H), interpolation=cv2.INTER_AREA)
        self._pressure = cv2.blur(cv2.blur(coarse, (7, 7)), (5, 5))
        self._push = cv2.merge((cv2.Sobel(self._pressure, cv2.CV_32F, 1, 0, ksize=3, scale=-1),
                                cv2.Sobel(self._pressure, cv2.CV_32F, 0, 1, ksize=3, scale=-1)))
        self._calm = False
        self.coverage = float(now.mean())
        self.activity = float(np.abs(self.flow).mean()) if self.coverage else 0.0

    def share(self, record):
        """Copy the results into a ``SHARED`` record."""
        for name in SHARED.names:
            record[name] = getattr(self, name)

    def adopt(self, record):
        """Use the results in a ``SHARED`` record, without a copy. They are never changed in place."""
        for name in SHARED.names[:-2]:
            setattr(self, name, record[name])
        self.coverage, self.activity = float(record["coverage"]), float(record["activity"])
        self._calm = False

    def fade(self, dt):
        """Without tracking everybody disappears within a few frames, and nothing counts as a touch."""
        if self._calm:
            return
        keep = max(0.0, 1 - 14 * dt)
        self.fresh = np.zeros((H, W), np.float32)
        for name in ("occupied", "flow", "_pressure", "_push"):
            setattr(self, name, getattr(self, name) * keep)
        self.heat = cv2.max(self.occupied, self.heat - 1.1 * dt)
        self.coverage = self.activity = 0.0
        self._calm = not self.heat.any()

    @staticmethod
    def _cells(x, y, scale=1):
        # Limit before converting. A far away float does not fit an integer.
        # Two ufuncs are quicker than np.clip on the short arrays scenes use.
        share = 1 / (CELL * scale)
        column = np.minimum(np.maximum(np.multiply(x, share, dtype=np.float32), 0), W // scale - 1).astype(np.intp)
        row = np.minimum(np.maximum(np.multiply(y, share, dtype=np.float32), 0), H // scale - 1).astype(np.intp)
        return row, column

    def at(self, x, y):
        """Occupancy 0..1 under each point."""
        return self.occupied[self._cells(x, y)]

    def hit(self, x, y, radius):
        """Strongest fresh occupancy inside each disc: a stomp, a grab or a slap."""
        r = np.asarray(radius, np.float32) * 0.62
        spots = self._cells(np.multiply.outer(_SPOTS_X, np.ones_like(x, np.float32)) * r + x,
                            np.multiply.outer(_SPOTS_Y, np.ones_like(y, np.float32)) * r + y)
        return self.fresh[spots].max(0)

    def near(self, x, y):
        """Softer occupancy that already rises about 80 px away from a body."""
        return np.minimum(1.0, self._pressure[self._cells(x, y, 2)] * 2.4)

    def velocity(self, x, y):
        """Flow (vx, vy) in px/s under each point."""
        v = self.flow[self._cells(x, y)]
        return v[..., 0], v[..., 1]

    def push(self, x, y):
        """Unit-scale vectors pointing away from the nearest body."""
        v = self._push[self._cells(x, y, 2)] * 1.1
        return v[..., 0], v[..., 1]

    def covers(self, x, y, radius):
        """Share of a disc that is occupied, for buttons and tiles."""
        r = max(1, int(radius / CELL))
        cx, cy = int(x / CELL), int(y / CELL)
        patch = self.occupied[max(0, cy - r):max(0, cy + r + 1), max(0, cx - r):max(0, cx + r + 1)]
        return float(patch.mean()) if patch.size else 0.0

    def grid(self, columns, rows):
        """Mean occupancy of each tile of a (rows, columns) grid over the screen."""
        return cv2.resize(self.occupied, (columns, rows), interpolation=cv2.INTER_AREA)
