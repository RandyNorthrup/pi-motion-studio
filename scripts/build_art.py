#!/usr/bin/env python3
"""Turn source art into the images the scenes load. Run on a workstation, not on the Pi.

    build_art.py SOURCE_DIR [name ...]

SOURCE_DIR holds bg_*.png and card_*.png (16:9 paintings) and the sprite
sheets listed below (transparent grids of separate cutouts). Each cutout is
found by its outline, because painted grids are never exact.
"""

import json
from pathlib import Path
import sys

import cv2
import numpy as np

ASSETS = Path(__file__).resolve().parent.parent / "motion_studio" / "assets"
SCREEN = (1280, 720)
# name: (columns, rows, cell size, rows are motion cycles)
SHEETS = {
    "party": (3, 3, 256, False), "pond": (3, 3, 256, False), "flowers": (3, 3, 192, False), "beach": (4, 3, 256, True), "farm": (4, 3, 256, True),
    "moles": (3, 3, 384, False), "bugs": (4, 3, 256, True), "fruit": (3, 3, 256, False), "leaves": (3, 3, 160, False),
    "koi": (4, 3, 320, True), "reef": (4, 3, 256, True), "butterflies": (4, 3, 160, True), "arctic": (4, 3, 256, True),
    "critters": (4, 3, 256, True), "sport": (3, 2, 256, False), "bowling": (2, 1, 256, False), "pinball": (3, 3, 256, False), "candies": (3, 3, 224, False),
    "robots": (3, 2, 400, False), "drums": (3, 3, 384, False), "planets": (3, 3, 256, False), "landmarks": (4, 3, 288, False),
    "animals": (4, 3, 256, False), "ui": (3, 3, 224, False), "safari": (4, 3, 320, True), "savanna": (4, 3, 256, True),
    "players": (4, 3, 256, True), "picnic": (4, 2, 288, True),
}


def cut_out(image, columns, rows):
    """Return the pixels of each cell with everything that belongs to a neighbor removed."""
    h, w = image.shape[:2]
    solid = (image[:, :, 3] > 40).astype(np.uint8)
    count, labels, stats, centers = cv2.connectedComponentsWithStats(solid, connectivity=8)
    owner = np.zeros(count, int) - 1
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] >= 30:
            owner[i] = min(rows - 1, int(centers[i][1] / h * rows)) * columns + min(columns - 1, int(centers[i][0] / w * columns))
        if stats[i, cv2.CC_STAT_WIDTH] > 1.45 * w / columns or stats[i, cv2.CC_STAT_HEIGHT] > 1.45 * h / rows:
            raise ValueError("two cutouts touch each other")
    # Soft edge pixels go with the nearest solid part.
    _, nearest = cv2.distanceTransformWithLabels(1 - solid, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    lookup = np.zeros(nearest.max() + 1, int)
    lookup[nearest[solid > 0]] = labels[solid > 0]
    cell_of = owner[lookup[nearest]]
    for cell in range(columns * rows):
        part = image.copy()
        part[cell_of != cell] = 0
        if not part[:, :, 3].any():
            raise ValueError(f"cell {cell} is empty")
        yield part


def fit(part, center, reach, size):
    """Resample a square around a center to the cell size, in premultiplied color."""
    scale = size / (2 * reach)
    if scale < 0.5:
        part = cv2.GaussianBlur(part, (0, 0), 0.35 / scale)
    matrix = np.array([[scale, 0, size / 2 - center[0] * scale], [0, scale, size / 2 - center[1] * scale]], np.float32)
    cell = cv2.warpAffine(part, matrix, (size, size), flags=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    # A soft glow may be wider than its cell. Let it end gently instead of at a straight edge.
    ramp = np.minimum(1, (size / 2 - np.abs(np.arange(size) + 0.5 - size / 2) - 0.5) / (size * 0.02)).astype(np.float32)
    return cell * np.outer(ramp, ramp)[:, :, None]


def build_sheet(source, name):
    columns, rows, size, cycles = SHEETS[name]
    image = cv2.imread(str(source), cv2.IMREAD_UNCHANGED).astype(np.float32)
    image[:, :, 3] = np.maximum(image[:, :, 3] - 16, 0) * (255 / 239)  # drop faint leftovers of a removed background
    image[:, :, :3] *= image[:, :, 3:] / 255
    parts, boxes = [], []
    for part in cut_out(image, columns, rows):
        ys, xs = np.nonzero(part[:, :, 3] > 40)
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        if cycles:
            # Follow the body, not a waving limb, and keep one scale for the row.
            weight = part[:, :, 3]
            center = (weight.sum(0) @ np.arange(weight.shape[1]) / weight.sum(), weight.sum(1) @ np.arange(weight.shape[0]) / weight.sum())
        else:
            center = ((x0 + x1) / 2, (y0 + y1) / 2)
        reach = max(center[0] - x0, x1 - center[0], center[1] - y0, y1 - center[1]) * 1.04 + 1
        parts.append(part)
        boxes.append([center, reach])
    if cycles:
        for row in range(rows):
            group = boxes[row * columns:(row + 1) * columns]
            reach = max(b[1] for b in group)
            for b in group:
                b[1] = reach
    sheet = np.zeros((rows * size, columns * size, 4), np.float32)
    for i, (part, (center, reach)) in enumerate(zip(parts, boxes, strict=True)):
        r, c = divmod(i, columns)
        sheet[r * size:(r + 1) * size, c * size:(c + 1) * size] = fit(part, center, reach, size)
    alpha = np.clip(sheet[:, :, 3:], 0, 255)
    sheet[:, :, :3] = np.where(alpha > 0, sheet[:, :, :3] * 255 / np.maximum(alpha, 1), 0)
    out = np.dstack((np.clip(sheet[:, :, :3], 0, 255), alpha)).round().astype(np.uint8)
    cv2.imwrite(str(ASSETS / "sheets" / f"{name}.png"), out, [cv2.IMWRITE_PNG_COMPRESSION, 9])


def describe(name):
    """Grid of a sheet, and the painted share of each cell around its center."""
    columns, rows, size, _ = SHEETS[name]
    alpha = cv2.imread(str(ASSETS / "sheets" / f"{name}.png"), cv2.IMREAD_UNCHANGED)[:, :, 3]
    away = np.abs(np.arange(size) + 0.5 - size / 2) + 0.5
    fill = []
    for i in range(columns * rows):
        r, c = divmod(i, columns)
        paint = alpha[r * size:(r + 1) * size, c * size:(c + 1) * size] > 10  # less is not visible
        # A few pixels more, for the smaller versions of the image.
        reach = [(away[paint.any(axis)].max(initial=0) + 3) * 2 / size for axis in (0, 1)]
        fill.append([round(min(share, 1 - 2 / size), 3) for share in reach])
    return {"columns": columns, "rows": rows, "fill": fill}


def main(source, names):
    for folder in ("bg", "sheets"):
        (ASSETS / folder).mkdir(parents=True, exist_ok=True)
    failed = []
    for path in sorted(source.glob("*.png")):
        name = path.stem
        if names and name not in names:
            continue
        if name.startswith(("bg_", "card_")):
            image = cv2.resize(cv2.imread(str(path)), SCREEN, interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(ASSETS / "bg" / f"{name.removeprefix('bg_')}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 90])
        elif name in SHEETS:
            try:
                build_sheet(path, name)
            except ValueError as problem:
                failed.append(f"{name}: {problem}")
    layout = {name: describe(name) for name in sorted(SHEETS) if (ASSETS / "sheets" / f"{name}.png").exists()}
    lines = ",\n".join(f"  {json.dumps(name)}: {json.dumps(sheet)}" for name, sheet in layout.items())
    (ASSETS / "sheets.json").write_text(f"{{\n{lines}\n}}\n", encoding="utf-8")
    print(len(layout), "sheets")
    if failed:
        sys.exit("\n".join(failed))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), sys.argv[2:])
