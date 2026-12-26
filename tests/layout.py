"""Finds what overlaps, sticks out or gets too small on the screens at the projection."""

from collections import namedtuple
from contextlib import contextmanager

from motion_studio.engine.render import SCREEN_H as H, SCREEN_W as W

Box = namedtuple("Box", "kind left top right bottom what size whole", defaults=("", 0.0, ""))      # ``whole`` is the text before it was cut
OPAQUE = 0.9            # from here on something hides what lies under it
CAPITALS = 0.72         # how high a capital letter is, as a share of the size of the text
SMALLEST = 14.5         # size of text that somebody can still read
EDGE = 6                # points that text keeps from the edge of the picture


def cut(a, b):
    """How far two boxes reach into each other: (across, down). Both are above zero if they do."""
    return min(a.right, b.right) - max(a.left, b.left), min(a.bottom, b.bottom) - max(a.top, b.top)


@contextmanager
def watched(gfx):
    """Notes the boxes of everything that is drawn meanwhile, also of what would only be repeated."""
    boxes, real = [], {name: getattr(gfx, name) for name in ("text", "plate", "rect", "keep", "picture")}

    def text(words, x, y, size=40, *color, align=0.5, alpha=1.0, fit=None):
        whole = str(words)
        words, scale = gfx.fitted(str(words), size, fit) if hasattr(gfx, "fitted") else (str(words), min(1.0, fit / gfx.width(words, size)) if fit else 1.0)
        wide = gfx.width(words, size) - 4 * size / 40
        if str(words).strip() and alpha > 0.05:
            left, high = x - align * wide * scale, size * scale * CAPITALS / 2
            boxes.append(Box("text", left, y - high, left + wide * scale, y + high, words, size * scale, whole))
        real["text"](whole, x, y, size, *color, align=align, alpha=alpha, fit=fit)

    def around(name):
        def draw(first, *rest, **more):
            x, y, w, h = (first, *rest[:3]) if name == "plate" else rest[:4]
            if name == "plate" and h > 200:
                hide(Box("rect", x - w / 2, y - h / 2, x + w / 2, y + h / 2), more.get("alpha", rest[4] if len(rest) > 4 else 0.94))
            boxes.append(Box(name, x - w / 2, y - h / 2, x + w / 2, y + h / 2))
            real[name](first, *rest, **more)
        return draw

    def hide(cover, alpha):
        """What is completely under a wall cannot be in the way of anything."""
        if alpha >= OPAQUE and cover.bottom - cover.top > 60:
            boxes[:] = [box for box in boxes if min(cut(box, cover)) <= 0 or box.top < cover.top - 1 and box.kind != "text"]

    def rect(x, y, w, h, color, alpha=1.0):
        hide(Box("rect", x, y, x + w, y + h), alpha)
        boxes.append(Box("rect", x, y, x + w, y + h))
        real["rect"](x, y, w, h, color, alpha)

    gfx.text, gfx.plate, gfx.picture, gfx.rect = text, around("plate"), around("picture"), rect
    gfx.keep = lambda _name, _key, paint, *_: paint()
    try:
        yield boxes
    finally:
        for name in real:
            delattr(gfx, name)


def faults(boxes, names=()):
    """What is wrong with a screen, in words. Only ``names``, which somebody has given, may be too long for their place."""
    texts, plates = [box for box in boxes if box.kind == "text"], [box for box in boxes if box.kind == "plate"]
    for number, box in enumerate(texts):
        if box.left < EDGE or box.right > W - EDGE or box.top < EDGE or box.bottom > H - EDGE:
            yield f'"{box.what}" leaves the picture'
        if box.size < SMALLEST:
            yield f'"{box.what}" is too small: {box.size:.1f}'
        if box.what != box.whole and not any(name in box.whole for name in names):
            yield f'"{box.whole}" is cut off'
        for other in texts[number + 1:]:
            across, down = cut(box, other)
            if across > 1 and down > 1:
                yield f'"{box.what}" and "{other.what}" overlap by {across:.0f} x {down:.0f}'
        x, y = (box.left + box.right) / 2, (box.top + box.bottom) / 2
        under = [plate for plate in plates if plate.left < x < plate.right and plate.top < y < plate.bottom]
        if under:
            plate = min(under, key=lambda plate: plate.right - plate.left)
            if box.left < plate.left + 2 or box.right > plate.right - 2 or box.top < plate.top or box.bottom > plate.bottom:
                yield f'"{box.what}" is wider than its button'
        for plate in plates:        # text of one place that runs into the button beside it
            across, down = cut(box, plate)
            if across > 1 and down > 1 and plate not in under:
                yield f'"{box.what}" runs into a button by {across:.0f} x {down:.0f}'
    for number, plate in enumerate(plates):
        for other in plates[number + 1:]:
            across, down = cut(plate, other)
            inside = plate.left + plate.right == other.left + other.right and plate.top + plate.bottom == other.top + other.bottom or any(a.left <= b.left and a.right >= b.right and a.top <= b.top and a.bottom >= b.bottom for a, b in ((plate, other), (other, plate)))
            if across > 1 and down > 1 and not inside:
                yield f"two buttons overlap by {across:.0f} x {down:.0f} at {plate.left:.0f}, {plate.top:.0f}"
