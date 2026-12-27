"""Finds out where the light of the projector lands, and proposes zones for what is there.

With a camera at the Raspberry Pi the projector shows stripes that number its
columns and rows (Gray code). From these every point of the camera picture knows
which point of the projector it sees, whatever stands in front of the wall. With
a phone the projector shows markers, and one photo of them tells where a flat
wall is. Both end in the same thing: a picture of the room as the projector sees
it, on which outlines are found and zones can be drawn exactly.

This needs OpenCV, which takes seconds and much memory to load. So it is only
loaded when somebody looks for zones.
"""

import importlib.util
from io import BytesIO
import logging
import math
from pathlib import Path
import sys
import threading
import time

import numpy as np
from PIL import Image, ImageOps

from ..engine.render import SCREEN_H, SCREEN_W, Texture

cv2 = None      # see ``load``
log = logging.getLogger(__name__)

CELL = 4                        # points of the projector that share a number
GRID = SCREEN_W // CELL, SCREEN_H // CELL
FINE = 2                        # sizes of stripes that may be too fine for the camera
CONTRAST = 14                   # levels of 255 by which the projector has to brighten a point of the camera picture
SETTLE = 0.28                   # seconds until a camera shows what is on the wall
PATIENCE = 600                  # seconds that the markers wait for a photo
MOST = 16                       # zones that are proposed
STANDS_OUT = 2.5                # points of the camera picture by which it sees something elsewhere than on the wall
SMALLEST, LARGEST = 0.004, 0.85  # share of the projection that a proposal may cover
FEW, MANY = 8, 12               # corners of an outline: as many as a person would draw, and the most
RIM = 14                        # points beside the end of the light that belong to it
MARKERS = 5, 4                  # across and down, only along the border: a marker hides what is under it
MARKER = 96                     # points of the side of a marker
FRAME, ROOM_LIGHT = 14, 153     # points of the bright border around the projection, and how bright it is while it only lights the room
NO_OPENCV = "This needs OpenCV on the Raspberry Pi: sudo apt install python3-opencv"


def works():
    """Whether OpenCV is installed."""
    return importlib.util.find_spec("cv2") is not None


def load():
    """Get OpenCV ready. Raises ValueError if that does not work."""
    global cv2
    if cv2 is None:
        try:
            cv2 = importlib.import_module("cv2")
            cv2.aruco.DICT_4X4_50  # noqa: B018, some builds have no markers
        except (ImportError, AttributeError) as error:
            cv2 = None
            raise ValueError(NO_OPENCV) from error


# -- patterns -----------------------------------------------------------------------------------------
def _gray(numbers):
    return numbers ^ (numbers >> 1)


def patterns():
    """Pictures for the projector, one point for each cell: black, white, then the bits of the columns and of the rows, each with its opposite."""
    columns, rows = GRID
    found = [np.zeros((rows, columns), np.uint8), np.full((rows, columns), 255, np.uint8)]
    for codes, count in ((_gray(np.arange(columns))[None, :], columns), (_gray(np.arange(rows))[:, None], rows)):
        for bit in reversed(range(_bits(count))):
            stripes = np.broadcast_to((codes >> bit & 1).astype(np.uint8) * 255, (rows, columns))
            found += [np.ascontiguousarray(stripes), np.ascontiguousarray(255 - stripes)]
    return found


def _bits(count):
    return (count - 1).bit_length()


def decode(photos):
    """What the camera has seen of ``patterns``, as gray pictures: (column, row, known) for each of its points."""
    photos = [np.asarray(photo, np.float32) for photo in photos]
    lit = photos[1] - photos[0]
    known = lit > max(CONTRAST, 0.12 * float(np.percentile(lit, 99)))
    place, result = 2, []
    for count in GRID:
        code = np.zeros(lit.shape, np.int32)
        for bit in reversed(range(_bits(count))):
            difference = photos[place] - photos[place + 1]
            code = code << 1 | (difference > 0)
            if bit >= FINE:     # A mistake in the finer stripes moves a point by three cells at most, which ``rectify`` evens out.
                known &= np.abs(difference) > lit * 0.12
            place += 2
        number, shift = code.copy(), code >> 1
        while shift.any():
            number ^= shift
            shift >>= 1
        known &= number < count
        result.append(number)
    return *result, known


def rectify(photo, column, row, known):
    """The room as the projector sees it. Returns (the picture of the projection, which part of it the camera sees, where in the photo each cell is)."""
    height, width = known.shape
    at = (row * GRID[0] + column)[known]
    count = np.bincount(at, minlength=GRID[0] * GRID[1])
    y, x = np.nonzero(known)
    place = [(np.bincount(at, weights=values, minlength=len(count)) / np.maximum(count, 1)).reshape(GRID[1], GRID[0]).astype(np.float32) for values in (x, y)]
    there = count.reshape(GRID[1], GRID[0]) > 0
    # Points that lie far from those around them were read wrongly.
    usual = [cv2.medianBlur(values, 5) for values in _fill(place, there, 5)[0]]
    there &= np.hypot(place[0] - usual[0], place[1] - usual[1]) < max(width, height) * 0.01
    place, there = _fill(place, there, 5)
    place, there = _fill([cv2.medianBlur(values, 5) for values in place], there, 9)
    maps = [cv2.resize(values, (SCREEN_W, SCREEN_H), interpolation=cv2.INTER_LINEAR) for values in place]
    mask = cv2.resize(there.astype(np.uint8), (SCREEN_W, SCREEN_H), interpolation=cv2.INTER_NEAREST) > 0
    picture = cv2.remap(photo, *maps, cv2.INTER_LINEAR)
    picture[~mask] = 0
    return picture, mask, place


def _fill(place, there, size):
    """Give cells that nobody has seen the mean of those around them, if there are enough. Returns (the places, which cells have one now)."""
    share = there.astype(np.float32)
    near = cv2.blur(share, (size, size))
    filled = [np.where(there, values, cv2.blur(values * share, (size, size)) / np.maximum(near, 1e-6)).astype(np.float32) for values in place]
    small = cv2.morphologyEx(np.pad(there, size, mode="edge").astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))[size:-size, size:-size] > 0
    return filled, there | (small & (near > 0.12))


def things(place, mask):
    """What stands in front of the wall or sticks out of it, as proposals.

    A flat wall is seen by the camera in a way that a few of its points tell for all.
    Whatever is nearer than the wall appears somewhere else. That begins suddenly at its
    border. A lens that bends the picture moves the wall as well, but slowly.
    """
    there = cv2.resize(mask.astype(np.uint8), GRID, interpolation=cv2.INTER_NEAREST) > 0
    y, x = np.nonzero(there)
    cells, seen = np.stack((x, y), 1).astype(np.float32), np.stack([values[there] for values in place], 1)
    some = np.random.default_rng(1).permutation(len(x))[:4000]
    wall = cv2.findHomography(cells[some], seen[some], cv2.RANSAC, STANDS_OUT)[0] if len(some) > 100 else None
    if wall is None:
        return []
    off = np.zeros((GRID[1], GRID[0], 2), np.float32)
    off[there] = seen - cv2.perspectiveTransform(cells[:, None], wall)[:, 0]
    far = np.hypot(off[:, :, 0], off[:, :, 1])
    least = max(STANDS_OUT, 4 * float(np.median(far[there])))
    # Where the distance changes suddenly, one thing ends and another begins.
    square = np.ones((5, 5), np.uint8)
    sudden = (cv2.dilate(off, square) - cv2.erode(off, square)).max(2) > least
    count, parts, facts, _ = cv2.connectedComponentsWithStats((there & (far > least) & ~sudden).astype(np.uint8), connectivity=4)
    if count < 2:
        return []
    # The same without the places that nobody has seen, because it says nothing that one of them is next to a cell.
    step = (cv2.dilate(np.where(there[:, :, None], off, -1e6), square) - cv2.erode(np.where(there[:, :, None], off, 1e6), square)).max(2) > least
    step, inner = cv2.dilate(step.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, cv2.erode(there.astype(np.uint8), np.ones((7, 7), np.uint8), borderValue=0) > 0
    # What lies between belongs to the nearest one.
    distance, nearest = cv2.distanceTransformWithLabels((parts == 0).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    owner = np.zeros(nearest.max() + 1, np.int32)
    owner[nearest[parts > 0]] = parts[parts > 0]
    owner = np.where(distance < 5, owner[nearest], 0)
    found = []
    for part in range(1, count):
        if facts[part, cv2.CC_STAT_AREA] < SMALLEST * far.size / 2:
            continue
        own = there & (owner == part) & (far > np.median(far[parts == part]) / 2)
        if not SMALLEST * far.size < own.sum() < LARGEST * far.size:
            continue
        border = own & (cv2.erode(own.astype(np.uint8), np.ones((3, 3), np.uint8), borderValue=1) == 0)
        known = border & inner
        if known.sum() < 0.2 * border.sum() or step[known].mean() < 0.5:
            continue
        large = cv2.GaussianBlur(cv2.resize(own.astype(np.float32), (SCREEN_W, SCREEN_H), interpolation=cv2.INTER_LINEAR), (0, 0), 4)
        contour = max(cv2.findContours((large > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
        found.append({**_simplest(contour), "border": 1.0, "thing": True})
    return found


def _simplest(contour):
    """Four corners or an ellipse if one of them is close to an outline, otherwise a few corners."""
    guesses = [("rectangle", _four_corners(contour))]
    (x, y), (a, b), angle = cv2.fitEllipse(contour)
    guesses.append(("ellipse", in_order(cv2.boxPoints(((x, y), (a, b), 0 if max(a, b) < 1.1 * min(a, b) else angle)))))
    meant = _covered({"shape": "polygon", "points": contour.reshape(-1, 2)})
    best, close = None, 0.9
    for shape, points in guesses:
        if points is not None:
            cover = _covered({"shape": shape, "points": points})
            alike = (cover & meant).sum() / max(1, (cover | meant).sum())
            if alike > close:
                best, close = {"shape": shape, "points": np.float32(points)}, alike
    if best is not None:
        return best
    corners = _few_corners(contour)
    if corners is None:
        length, exact = cv2.arcLength(contour, True), 0.008
        while len(corners := cv2.approxPolyDP(contour, exact * length, True).reshape(-1, 2)) > MANY:
            exact *= 1.3
    return {"shape": "polygon", "points": np.float32(corners)}


def _few_corners(contour):
    """The corners that a person would draw around an outline, or None if that needs too many."""
    whole = np.zeros((SCREEN_H // 2, SCREEN_W // 2), np.uint8)
    cv2.fillPoly(whole, [np.int32(contour.reshape(-1, 2) / 2)], 255)
    smooth = cv2.findContours((cv2.GaussianBlur(whole, (0, 0), 5) > 127).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    if not smooth:
        return None
    contour = max(smooth, key=cv2.contourArea) * 2
    meant, length, exact, found = _covered({"shape": "polygon", "points": contour.reshape(-1, 2)}), cv2.arcLength(contour, True), 0.006, None
    while True:
        corners = cv2.approxPolyDP(contour, exact * length, True).reshape(-1, 2)
        cover = _covered({"shape": "polygon", "points": corners})
        if len(corners) < 3 or (cover & meant).sum() < 0.9 * (cover | meant).sum():
            return found
        if len(corners) <= MANY:
            found = corners if found is None or len(corners) < len(found) else found
        if len(corners) <= FEW:
            return corners
        exact *= 1.2


def _four_corners(contour):
    """The four sides that fit an outline best, as corners, or None. Round corners and small dents do not matter."""
    corners = cv2.convexHull(contour).reshape(-1, 2).astype(np.float64)
    if len(corners) < 4:
        return None
    while len(corners) > 4:     # without the corner that matters least
        one, other = corners - np.roll(corners, 1, 0), np.roll(corners, -1, 0) - corners
        corners = np.delete(corners, np.argmin(np.abs(one[:, 0] * other[:, 1] - one[:, 1] * other[:, 0])), 0)
    points, sides = contour.reshape(-1, 2).astype(np.float32), []
    ends = np.roll(corners, -1, 0)
    along = ((points[:, None] - corners) * (ends - corners)).sum(2) / ((ends - corners) ** 2).sum(1).clip(1e-6)
    away = np.hypot(*np.moveaxis(points[:, None] - corners - along.clip(0, 1)[:, :, None] * (ends - corners), 2, 0))
    for side in range(4):
        own = points[(away.argmin(1) == side) & (np.abs(along[:, side] - 0.5) < 0.38)]
        if len(own) < 8:
            return None
        dx, dy, x, y = cv2.fitLine(own, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        sides.append((dy, -dx, dy * x - dx * y))    # a x + b y = c
    found = []
    for one, other in zip([sides[-1], *sides[:-1]], sides, strict=True):
        turn = one[0] * other[1] - one[1] * other[0]
        if abs(turn) < 0.2:
            return None     # these sides hardly meet
        found.append(((one[2] * other[1] - one[1] * other[2]) / turn, (one[0] * other[2] - one[2] * other[0]) / turn))
    return in_order(np.clip(found, 0, (SCREEN_W, SCREEN_H)))


# -- outlines -------------------------------------------------------------------------------------------------
def outlines(picture, mask=None, known=()):
    """Flat things in a picture of the projection, as zones without a number: {"shape", "points"}, the largest first. ``known`` are proposals from elsewhere."""
    whole = SCREEN_W * SCREEN_H
    across, down = _slopes(cv2.bilateralFilter(picture, 7, 40, 7))
    if mask is not None:    # the end of what the camera sees is not the edge of a thing
        inside = cv2.erode(mask.astype(np.uint8), np.ones((9, 9), np.uint8), borderValue=1) > 0
        across, down = across * inside, down * inside
    rest = _rest_of_the_wall(picture, mask)
    proposals = list(known)
    for low, high in ((60, 150), (30, 75), (15, 35)):
        edges = cv2.Canny(across, down, low, high, L2gradient=True)
        near = cv2.dilate(edges, np.ones((15, 15), np.uint8)) > 0
        for gap in 7, 21:   # small gaps keep things apart that are close together, large ones hold a faint outline together
            closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((gap, gap), np.uint8))
            for contour in cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]:
                hull = cv2.convexHull(contour)
                if SMALLEST * whole < cv2.contourArea(hull) < LARGEST * whole:
                    proposals += _shapes(contour, hull, near)
    chosen, taken = [], np.zeros((SCREEN_H // 8, SCREEN_W // 8), bool)
    for proposal in sorted(proposals, key=lambda each: (-_quality(each), -each["border"])):
        cover, thing = _covered(proposal), proposal.get("thing", False)
        if not cover.any() or (mask is not None and mask[4::8, 4::8][cover].mean() < 0.6) or not thing and rest(proposal, cover):
            continue
        if proposal["shape"] == "polygon" and not thing and taken[cover].mean() > 0.5:
            continue            # edges on a thing or around several of them
        if all(np.logical_and(cover, other).sum() < (0.6 if of.get("thing") else 0.8) * np.logical_or(cover, other).sum() for other, of in chosen):
            chosen.append((cover, proposal))
            taken |= cover & thing
        if len(chosen) == MOST:
            break
    chosen.sort(key=lambda item: -item[0].sum())
    return [{"shape": proposal["shape"], "points": [[round(float(x) / SCREEN_W, 5), round(float(y) / SCREEN_H, 5)] for x, y in proposal["points"]]} for _, proposal in chosen]


def _rest_of_the_wall(picture, mask):
    """A function that tells whether a flat proposal is only a part of the wall that ends where the light ends, or where a shadow lies."""
    lit = np.ones((SCREEN_H, SCREEN_W), np.uint8) if mask is None else mask.astype(np.uint8)
    inner = cv2.erode(cv2.morphologyEx(lit, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), np.ones((2 * RIM + 1, 2 * RIM + 1), np.uint8), borderValue=0) > 0
    small, seen = cv2.resize(picture, (SCREEN_W // 8, SCREEN_H // 8), interpolation=cv2.INTER_AREA).astype(np.float32), lit[4::8, 4::8] > 0
    wall = np.median(small[seen], 0) if seen.any() else np.zeros(3, np.float32)

    def rest(proposal, cover):
        color = np.median(small[cover & seen], 0) if (cover & seen).any() else wall
        tint, bright = np.abs(color / max(1.0, color.sum()) - wall / max(1.0, wall.sum())).max() < 0.03, (color.sum() + 1) / (wall.sum() + 1)
        if proposal["shape"] == "polygon" and tint and 0.2 < bright < 1:
            return True         # a shadow
        return (~_along(proposal, inner)).mean() > 0.2 and (proposal["shape"] == "polygon" or tint and 0.5 < bright < 1.8)
    return rest


def _slopes(picture):
    """How steeply the picture changes across and down, at each point in the color that changes most there.

    A red poster on a gray wall can be exactly as bright as the wall.
    """
    across, down = cv2.Sobel(picture, cv2.CV_16S, 1, 0), cv2.Sobel(picture, cv2.CV_16S, 0, 1)
    steepest = (np.abs(across).astype(np.int32) + np.abs(down)).argmax(2)[:, :, None]
    return tuple(np.ascontiguousarray(np.take_along_axis(slope, steepest, 2)[:, :, 0]) for slope in (across, down))


def _quality(proposal):
    """What stands out is surely a thing. Otherwise four corners are worth more than an ellipse, and that more than many corners."""
    return {"rectangle": 2, "ellipse": 1, "polygon": 0}[proposal["shape"]] + proposal.get("thing", False) * 3


def _shapes(contour, hull, near):
    """The simplest shape for an outline, if there is an edge almost everywhere along its border. The outline itself may have gaps."""
    length, size = cv2.arcLength(hull, True), cv2.contourArea(hull)
    for exact in (0.015, 0.025, 0.04):
        corners = cv2.approxPolyDP(hull, exact * length, True).reshape(-1, 2)
        if len(corners) == 4 and cv2.contourArea(corners) > 0.9 * size:
            found = _proposal("rectangle", in_order(corners), near)
            if found["border"] > 0.85:
                return [found]
    if len(hull) >= 8:
        (x, y), (a, b), angle = cv2.fitEllipse(hull)
        if max(a, b) < 1.1 * min(a, b):
            angle = 0       # a circle stands upright
        if min(a, b) > 0 and abs(math.pi * a * b / 4 - size) < 0.08 * size:
            found = _proposal("ellipse", in_order(cv2.boxPoints(((x, y), (a, b), angle))), near)
            if found["border"] > 0.85:
                return [found]
    if abs(cv2.contourArea(contour)) < 0.55 * size:
        return []           # an open line
    corners = _few_corners(contour)
    return [] if corners is None else [_proposal("polygon", corners, near)]


def _proposal(shape, points, near):
    """A shape, and which part of its border lies on edges."""
    proposal = {"shape": shape, "points": np.asarray(points, np.float32)}
    proposal["border"] = _along(proposal, near).mean()
    return proposal


def _along(proposal, picture):
    """The values of a picture along the border of a shape."""
    line = _line(proposal)
    ends = np.roll(line, -1, 0)
    sides = np.hypot(*(ends - line).T)
    steps = [np.linspace(0, 1, max(2, int(side / 8)), endpoint=False)[:, None] for side in sides]
    along = np.concatenate([a + (b - a) * step for a, b, step in zip(line, ends, steps, strict=True)]).round().astype(int)
    return picture[along[:, 1].clip(0, SCREEN_H - 1), along[:, 0].clip(0, SCREEN_W - 1)]


def _line(proposal):
    """The border of a shape as corners."""
    points = proposal["points"]
    if proposal["shape"] != "ellipse":
        return points
    middle, right, bottom = points.mean(0), (points[1] - points[0]) / 2, (points[3] - points[0]) / 2
    turn = np.linspace(0, 2 * math.pi, 40, endpoint=False)[:, None]
    return middle + right * np.cos(turn) + bottom * np.sin(turn)


def _covered(proposal):
    """Which part of the projection a shape covers, coarsely."""
    small = np.zeros((SCREEN_H // 8, SCREEN_W // 8), np.uint8)
    cv2.fillPoly(small, [np.int32(_line(proposal) / 8)], 1)
    return small.astype(bool)


def in_order(corners):
    """Four corners as top left, top right, bottom right, bottom left."""
    corners = np.asarray(corners, np.float64).reshape(4, 2)
    middle = corners.mean(0)
    around = corners[np.argsort(np.arctan2(corners[:, 1] - middle[1], corners[:, 0] - middle[0]))]
    return np.roll(around, -int(np.argmin(around.sum(1))), 0)


# -- a photo of a phone ----------------------------------------------------------------------------------------------
def _marker_places():
    """The middle of each marker on the projection, by its number."""
    across, down = MARKERS
    edge, wide, high = MARKER * 0.7, SCREEN_W - MARKER * 1.4, SCREEN_H - MARKER * 1.4
    return {row * across + column: (edge + wide * column / (across - 1), edge + high * row / (down - 1))
            for row in range(down) for column in range(across) if row in (0, down - 1) or column in (0, across - 1)}


def _dictionary():
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def _marker(number):
    """The picture of a marker."""
    make = getattr(cv2.aruco, "generateImageMarker", None) or cv2.aruco.drawMarker  # the name before OpenCV 4.7
    return make(_dictionary(), number, MARKER)


def _detect(photo):
    """The corners and the numbers of the markers in a photo."""
    gray = cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY)
    if hasattr(cv2.aruco, "ArucoDetector"):
        return cv2.aruco.ArucoDetector(_dictionary(), cv2.aruco.DetectorParameters()).detectMarkers(gray)[:2]
    return cv2.aruco.detectMarkers(gray, _dictionary())[:2]


def markers():
    """The picture with markers for the projector, gray."""
    picture, half = np.full((SCREEN_H, SCREEN_W), 255, np.uint8), MARKER // 2
    for number, (x, y) in _marker_places().items():
        picture[round(y) - half:round(y) + half, round(x) - half:round(x) + half] = _marker(number)
    return picture


def frame():
    """A picture for the projector that shows how far its light reaches: a bright border, and enough light in it to see the room."""
    picture = np.full((SCREEN_H, SCREEN_W), 255, np.uint8)
    picture[FRAME:-FRAME, FRAME:-FRAME] = 48
    return picture


def light():
    """White for the whole room, but not as bright as the projector can: somebody may be looking into it."""
    return np.full((9, 16), ROOM_LIGHT, np.uint8)


def edges_of_light(photo):
    """Where a photo of the markers shows the corners of the projection, as parts of its width and height. Raises ValueError if it does not show enough."""
    matrix, _ = _located(photo)
    whole = np.float32([[0, 0], [SCREEN_W, 0], [SCREEN_W, SCREEN_H], [0, SCREEN_H]])[:, None]
    corners = cv2.perspectiveTransform(whole, np.linalg.inv(matrix))[:, 0] / (photo.shape[1], photo.shape[0])
    if not np.isfinite(corners).all() or np.abs(corners - 0.5).max() > 1.5 or cv2.contourArea(np.float32(corners)) < 0.01:
        raise ValueError("The markers do not lie on one surface in this photo. Try again from another place.")
    return [[round(float(x), 5), round(float(y), 5)] for x, y in corners]


def _located(photo):
    """(what brings a photo to the projection, the corners of each marker in it by its number)."""
    corners, numbers = _detect(photo)
    meant = _marker_corners()
    seen = {int(np.ravel(number)[0]): found.reshape(4, 2) for found, number in zip(corners, numbers if numbers is not None else (), strict=False)}
    seen = {number: found for number, found in seen.items() if number in meant}
    if len(seen) < 3:
        raise ValueError("The photo shows too few of the markers. Stand further back, so that the whole projection is in the picture, and hold the phone still.")
    matrix, good = cv2.findHomography(np.concatenate(list(seen.values())), np.concatenate([meant[number] for number in seen]), cv2.RANSAC, 6.0)
    if matrix is None or good.sum() < 12:
        raise ValueError("The markers do not lie on one surface in this photo. Try again from another place.")
    return matrix, seen


def _marker_corners():
    """The corners of each marker on the projection, by its number."""
    half = MARKER / 2
    return {number: np.float32([(x + dx * half, y + dy * half) for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]) for number, (x, y) in _marker_places().items()}


def flatten(photo):
    """(the photo as the projector sees the wall, the part of the projection it shows). Raises ValueError with what to do better."""
    matrix, seen = _located(photo)
    flat = cv2.warpPerspective(photo, matrix, (SCREEN_W, SCREEN_H))
    mask = cv2.warpPerspective(np.ones(photo.shape[:2], np.uint8), matrix, (SCREEN_W, SCREEN_H)) > 0
    # Where a marker is black there is no light. Its white parts show the room. On something that
    # stands in front of the wall it lies elsewhere than on the wall.
    dark = np.zeros((SCREEN_H, SCREEN_W), np.uint8)
    corner = np.float32([[0, 0], [MARKER, 0], [MARKER, MARKER], [0, MARKER]])
    for number, nominal in _marker_corners().items():
        there = cv2.perspectiveTransform(seen[number][:, None], matrix)[:, 0] if number in seen else nominal
        black = (_marker(number) < 128).astype(np.uint8)
        dark |= cv2.warpPerspective(black, cv2.getPerspectiveTransform(corner, np.float32(there)), (SCREEN_W, SCREEN_H), flags=cv2.INTER_NEAREST)
    dark, half_size = cv2.dilate(dark, np.ones((9, 9), np.uint8)), (SCREEN_W // 2, SCREEN_H // 2)
    small = cv2.inpaint(cv2.resize(flat, half_size, interpolation=cv2.INTER_AREA), cv2.resize(dark, half_size, interpolation=cv2.INTER_NEAREST), 3, cv2.INPAINT_TELEA)
    return np.where(dark[:, :, None] > 0, cv2.resize(small, (SCREEN_W, SCREEN_H)), flat), mask


def read_photo(data):
    """The pixels of a photo, upright and not larger than needed."""
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 120_000_000:
                raise ValueError("The photo has too many points")
            image.draft("RGB", (2560, 1920))
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((2560, 2560))
            return np.asarray(image)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("This photo cannot be read") from error


# -- cameras -------------------------------------------------------------------------------------------------------------
def cameras():
    """The cameras at this computer as {"id", "name"}."""
    if not works():
        return []
    if not sys.platform.startswith("linux"):
        return [{"id": "0", "name": "Camera"}]
    found = []
    for device in sorted(Path("/sys/class/video4linux").glob("video*"), key=lambda path: int(path.name[5:])):
        try:
            if (device / "index").read_text(encoding="ascii").strip() == "0" and "/usb" in str((device / "device").resolve()):
                found.append({"id": device.name[5:], "name": (device / "name").read_text(encoding="utf-8", errors="replace").strip().split(":")[0]})
        except OSError:
            continue
    return found


class Camera:
    """Takes pictures of what is there now. Many cameras lack some of the controls, and then simply go on without them."""

    def __init__(self, number):
        self.reader = cv2.VideoCapture(int(number), cv2.CAP_V4L2 if sys.platform.startswith("linux") else cv2.CAP_ANY)
        for key, value in ((cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")), (cv2.CAP_PROP_FRAME_WIDTH, 1280), (cv2.CAP_PROP_FRAME_HEIGHT, 720), (cv2.CAP_PROP_BUFFERSIZE, 1)):
            self.reader.set(key, value)
        if not self.reader.isOpened():
            raise OSError("The camera cannot be opened. Perhaps another program uses it.")
        self._adapt()       # the last program may have left it with a brightness of its own

    def _adapt(self):
        """Let the camera choose brightness and white balance. Each kind of camera and system has another number for that."""
        exposure = any(self.reader.set(cv2.CAP_PROP_AUTO_EXPOSURE, automatic) for automatic in (3, 0.75))
        return exposure, self.reader.set(cv2.CAP_PROP_AUTO_WB, 1)

    def fix(self):
        """Keep the brightness as it is now. A camera that adapts to every pattern would hide them."""
        usual, exposure = self.take().mean(), self.reader.get(cv2.CAP_PROP_EXPOSURE)
        fixed = any(self.reader.set(cv2.CAP_PROP_AUTO_EXPOSURE, manual) for manual in (1, 0.25))
        balanced = self.reader.set(cv2.CAP_PROP_AUTO_WB, 0)
        log.info("camera: exposure %s, fixed: %s, white balance fixed: %s", exposure, fixed, balanced)
        if not fixed or exposure <= 0 or not self.reader.set(cv2.CAP_PROP_EXPOSURE, exposure):
            return
        # Some cameras do not tell which exposure they have chosen, but the last one that somebody has set.
        for _ in range(4):
            seen = self.take().mean()
            if abs(seen - usual) < 0.15 * usual + 2:
                break
            exposure = max(1.0, exposure * min(4.0, max(0.25, usual / max(seen, 1.0))))
            log.info("camera: brightness %.0f instead of %.0f, now exposure %.0f", seen, usual, exposure)
            self.reader.set(cv2.CAP_PROP_EXPOSURE, exposure)

    def take(self, wait=SETTLE):
        """A picture that is at least ``wait`` seconds younger than this call, as RGB."""
        until = time.monotonic() + wait
        while True:
            began = time.monotonic()
            good, frame = self.reader.read()
            if not good:
                raise OSError("The camera gives no picture")
            if began >= until:
                return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def close(self):
        # Leave it as other programs expect it.
        self._adapt()
        self.reader.release()


# -- the whole thing ---------------------------------------------------------------------------------------------------------
class Finder:
    """Runs in the background. The display loop asks ``screen`` what it should show, and tells with ``shown`` that it did."""

    def __init__(self, camera=Camera, settle=SETTLE):
        self.camera, self.settle = camera, settle
        self.state, self.progress, self.problem = "", 0.0, ""       # "", "camera", "photo" or "working"
        self.proposals, self.picture, self.revision = [], None, 0   # the last result: zones, and a JPEG of the projection
        self.free = lambda: None        # makes everybody else leave the camera
        self._screen, self._number, self._texture, self._of = None, 0, None, None
        self._put, self._until = None, 0.0      # a picture for the projection from somebody who looks at the room, see ``put``
        self._seen, self._over, self._since = threading.Condition(), False, 0.0

    # -- for the display loop -------------------------------------------------------------------------------
    def screen(self, ren):
        """The picture for the projector as a texture, or None if the show goes on."""
        if self.state == "photo" and time.monotonic() - self._since > PATIENCE:
            self.stop()
        if self._put is not None and time.monotonic() > self._until:
            self.put(None)
        pattern = self._put if self._screen is None else self._screen
        if pattern is None:
            self._texture = self._of = None
            return None
        if pattern is not self._of:
            self._texture, self._of = Texture.from_array(ren, np.repeat(pattern[:, :, None], 3, 2), smooth=False), pattern
        return self._texture

    def shown(self):
        """A frame has been given to the display."""
        if self._of is not None:
            with self._seen:
                self._number += 1
                self._seen.notify_all()

    def _show(self, pattern):
        """Put a picture on the projection and wait until it is there."""
        with self._seen:
            self._screen, target = pattern, self._number + 3
            if not self._seen.wait_for(lambda: self._over or self._number >= target, 5.0):
                raise OSError("The projection does not follow")
        if self._over:
            raise InterruptedError

    def put(self, pattern, seconds=0.0):
        """Keep a picture on the projection for some seconds, for somebody who looks at the room. The next one takes its place, None ends it, and patterns go first."""
        with self._seen:
            self._put, self._until = pattern, time.monotonic() + seconds
            self._seen.notify_all()

    def has(self, pattern):
        """Wait until the projection shows what has just been ``put`` there. False: nobody draws, or somebody has ended it."""
        with self._seen:
            target = self._number + 3
            return self._seen.wait_for(lambda: self._put is not pattern or self._number >= target, 5.0) and self._put is pattern

    # -- for the controls --------------------------------------------------------------------------------------
    def report(self):
        return {"works": works(), "state": self.state, "progress": round(self.progress, 2), "problem": self.problem, "proposals": self.proposals, "revision": self.revision}

    def start(self, camera):
        """Look with a camera. Returns whether that is possible now."""
        if self.state:
            return False
        self.state, self.progress, self.problem, self._over = "camera", 0.0, "", False
        threading.Thread(target=self._run, args=(self._look, camera), daemon=True, name="finder").start()
        return True

    def show_markers(self):
        """Get ready for a photo of a phone. Raises ValueError without OpenCV."""
        if self.state:
            return False
        load()
        self.state, self.problem, self._over, self._since = "photo", "", False, time.monotonic()
        self._screen = markers()
        return True

    def photo(self, data):
        """Work out a photo of the markers."""
        if self.state != "photo":
            return False
        self.state, self.progress = "working", 0.5
        threading.Thread(target=self._run, args=(self._work_out, data), daemon=True, name="finder").start()
        return True

    def stop(self):
        with self._seen:
            self._over, self._put = True, None
            self._seen.notify_all()
        if self.state == "photo":
            self.state, self._screen = "", None

    def _run(self, work, *arguments):
        keep = False
        try:
            work(*arguments)
        except InterruptedError:
            pass
        except (OSError, ValueError) as error:
            self.problem = str(error)
            keep = work == self._work_out   # the markers stay for another photo
        except Exception:  # a riddle for the picture functions must not stop the studio
            log.exception("cannot find zones")
            self.problem = "That did not work. Try again with more light from the projector and less in the room."
        finally:
            self.state = "photo" if keep and not self._over else ""
            if not self.state:
                self._screen = None

    def _look(self, number):
        load()
        steps, photos, color = patterns(), [], None
        self.free()
        camera = self.camera(number)
        try:
            self._show(steps[1])
            camera.take(self.settle * 6)    # until the camera has adapted to all the light, so that white things are not too bright for it
            camera.fix()
            for place, pattern in enumerate(steps):
                self._show(pattern)
                photo = camera.take(self.settle)
                color = photo if place == 1 else color
                photos.append(cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY))
                self.progress = (place + 1) / (len(steps) + 2)
        finally:
            camera.close()
        self.state = "working"
        column, row, known = decode(photos)
        if known.mean() < 0.005:
            raise ValueError("The camera does not see the projection. Point it at the wall, and make the room darker.")
        picture, mask, place = rectify(color, column, row, known)
        self._finish(picture, mask, things(place, mask))

    def _work_out(self, data):
        picture, mask = flatten(read_photo(data))
        self._finish(picture, mask)

    def _finish(self, picture, mask, known=()):
        light = float(np.percentile(picture[mask], 97)) if mask.any() else 255.0
        bright = np.clip(picture.astype(np.float32) * (235 / max(light, 20)), 0, 255).astype(np.uint8)
        self.proposals = outlines(bright, mask, known)
        file = BytesIO()
        Image.fromarray(bright).save(file, "JPEG", quality=82)
        self.picture, self.progress = file.getvalue(), 1.0
        self.revision += 1
