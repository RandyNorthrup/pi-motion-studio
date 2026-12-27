"""Ready shows for festivals and concerts, one for each style of music.

They count in bars, so they move with the music at every tempo. All of them can
show the name of an act, and none needs one.
"""

import math

from . import visuals
from .parts import ball, effect, fade, music, orbit, pulse, scene, slow, spin, sway, swing, through
from .show import Field, collected

STAGES = []
show = collected(STAGES, "stage")

ACT = Field("act", "Name on the screen", most=40)


def _beam(draft, name, light, x, y, *, long, wide, lean, **time):
    """A beam of a stage light that hangs at (x, y) and swings to both sides."""
    middle = y + long / 2
    draft.polygon(name, light, [(x - 0.06, y), (x + 0.06, y), (x + wide / 2, y + long), (x - wide / 2, y + long)], middle=(x, middle), move=swing(long / 2, lean, **time), soft=0.35)


@show("house", "House", "Five tall windows look out on one warm evening light, and dance up and down in a wave.", ACT)
def house(draft, act):
    wall = draft.color("Evening", "ff7a2a", fade(turn=-0.18, dark=0.35), opacity=0.55)
    light = draft.visuals("Evening light", scene("Warm up", visuals.WARM, every=32, bars=128), scene("Groove", visuals.PINK, every=16, bars=128), scene("Late", visuals.VIOLET, every=32, bars=128))
    dark, words = draft.black("Shadow"), draft.color("Words", "fff4e0", fade(turn=-0.03, dark=0.1))
    for place in range(5):
        draft.figure("arch", [wall, light], 2.3 + place * 2.85, 4.9 if act else 5.3, 6.2 if act else 6.6, wide=2.45, name=f"Window {place + 1}", fit="window", move=sway(0, -1.0, bars=1, lead=place * 0.1))
    if act:
        draft.shaded(act, words, dark, 8, 7.7, 13.0, 1.3, name="Name")


@show("techno", "Techno", "Black and white frames turn against each other around one red light that beats. A line of light scans the room.", ACT)
def techno(draft, act):
    white = draft.color("White", "ffffff", opacity=0.3)
    lines = draft.visuals("Lines", scene("Start", visuals.MONO, every=32, bars=128), scene("Peak", visuals.ENERGY, every=16, bars=128), effects=[effect("mono", 0.62)])
    red = draft.color("Red", "ff1a1a", ball(), move=pulse(2, 0.25, 1.0, shape="down"))
    scan = draft.color("Scan", "ffffff", opacity=0.9)
    plate = draft.black("Plate")
    words = draft.color("Words", "ffffff")
    for place, (size, bars) in enumerate(((14.6, 32), (7.6, 16), (3.95, 8))):        # each one is small enough to turn inside the next
        draft.figure("square", [white, lines], 8, 4.5, size, name=f"Frame {place + 1}", fit="window", move=spin(bars=bars, back=place % 2 == 1))
    draft.box("Scan", scan, -0.3, 4.5, 0.1, 9.4, move=through((16.6, 0), bars=4))
    if act:
        draft.box("Plate", plate, 8, 4.5, 16.2, 2.3)
        draft.words(act, words, 8, 4.5, 14.6, 1.6, name="Name")
    else:
        draft.round("Red light", red, 8, 4.5, 1.5)


@show("trance", "Trance", "A great triangle between beams that swing over the room. Its heart fills with light for sixteen bars, and then it all begins again.", ACT)
def trance(draft, act):
    body = draft.color("Triangle", "3a5bff", fade(turn=0.22, dark=0.2), opacity=0.55)
    cold, warm = draft.color("Beams", "20d8ff", fade(dark=0.75), opacity=0.8), draft.color("Beams 2", "e040ff", fade(dark=0.75), opacity=0.8)
    sky = draft.visuals("Sky", scene("Rise", visuals.ICE, every=32, bars=128), scene("Peak", visuals.VIOLET, every=16, bars=128), scene("Morning", visuals.BLUE, every=32, bars=128))
    hole = draft.black("Dark")
    rise = draft.color("Rising light", "ffffff", fade(turn=0.0, dark=0.1), move=pulse(64, 0.0, 1.0, shape="up"))
    words = draft.color("Words", "ffffff", fade(turn=0.0, dark=0.12))
    draft.everything(sky, "Sky", opacity=0.3)
    for x, light, lead in ((2.0, cold, 0.0), (5.6, warm, 0.25), (10.4, warm, 0.75), (14.0, cold, 0.5)):
        _beam(draft, "Beam", light, x, -0.4, long=11.5, wide=1.5, lean=24, bars=4, lead=lead)
    draft.figure("triangle", [body, sky], 8, 3.75 if act else 4.6, 6.4 if act else 7.6, fit="window")
    draft.figure("triangle", hole, 8, 4.25 if act else 5.15, 3.9 if act else 4.7, name="Inside")
    draft.figure("triangle", rise, 8, 4.4 if act else 5.35, 2.45 if act else 3.0, name="Heart")
    if act:
        draft.words(act, words, 8, 8.1, 14.0, 1.1, name="Name")


@show("dnb", "Drum and bass", "Two rows of arrows race past each other, above and below a band of light.", ACT)
def dnb(draft, act):
    lime, cyan = draft.color("Lime", "b6ff1a", fade(turn=0.06, dark=0.3), opacity=0.7), draft.color("Cyan", "12e0ff", fade(turn=0.1, dark=0.3), opacity=0.7)
    rush = draft.visuals("Rush", scene("Roll", visuals.GREEN, every=32, bars=128), scene("Drop", visuals.ENERGY, every=16, bars=64))
    dark, words = draft.black("Shadow"), draft.color("Words", "ffffff")
    for place in range(4):
        draft.figure("chevron", [lime, rush], -2.4, 1.75, 2.7, name=f"Right {place + 1}", fit="window", move=through((20.8, 0), bars=4, lead=place / 4))
    for place in range(4):
        draft.figure("chevron", [cyan, rush], 18.4, 7.25, 2.7, degrees=180, name=f"Left {place + 1}", fit="window", move=through((-20.8, 0), bars=4, lead=place / 4 + 0.125))
    draft.box("Band", rush, 8, 4.5, 16, 1.9, fit="window")
    if act:
        draft.shaded(act, words, dark, 8, 4.5, 14.8, 1.35, name="Name")


@show("dubstep", "Dubstep", "Seven cells of a honeycomb breathe apart and snap together, and the bass bends the light in them.", ACT)
def dubstep(draft, act):
    cell, core = draft.color("Cells", "7a2cff", fade(turn=-0.1, dark=0.35), opacity=0.55), draft.color("Core", "a8ff2a", fade(turn=0.06, dark=0.35), move=pulse(4, 0.3, 1.0, shape="down"))
    light = draft.visuals("Light", scene("Build", visuals.VIOLET, every=32, bars=64), scene("Drop", visuals.ENERGY, every=16, bars=64), effects=[effect("bulge", 0.5, 0.5, 0.5, 0.9, moves=[(3, music("bass", 0.4, 0.95, calm=0.5))])])
    dark, words = draft.black("Shadow"), draft.color("Words", "ffffff")
    y, size, down_too = (3.45, 2.25, 0.35) if act else (4.5, 2.9, 0.55)
    for place in range(6):
        turn = math.radians(60 * place + 30)
        across, down = math.cos(turn), math.sin(turn)
        draft.figure("hexagon", [cell, light], 8 + across * size * 1.04, y + down * size * 1.04, size, name=f"Cell {place + 1}", fit="window", move=sway(across * 1.1, down * down_too, bars=2))
    draft.figure("hexagon", core, 8, y, size, name="Core")
    if act:
        draft.shaded(act, words, dark, 8, 8.1, 14.0, 1.1, name="Name")


@show("hiphop", "Hip-hop", "Two golden records turn at both sides of a boombox under a crown.", ACT)
def hiphop(draft, act):
    disc = draft.color("Records", "7a5210", fade(dark=0.3))
    shine = draft.visuals("Shine", scene("Intro", visuals.VEINS, every=32, bars=128), scene("Verse", visuals.GOLD, every=16, bars=128), effects=[effect("tint", 0.115, 0.78, 0.55)])
    label = draft.color("Labels", "e0122a", ball())
    dark = draft.black("Shadow")
    street, crown = draft.color("Boombox", "ffd24a", fade(turn=-0.06, dark=0.2)), draft.color("Crown", "fff0b0", fade(turn=-0.04, dark=0.15))
    draft.everything(shine, "Glow", opacity=0.22)
    for x in (3.0, 13.0):
        draft.figure("record", [disc, shine], x, 4.3, 6.4, move=spin(bars=8))
        draft.figure("record", label, x, 4.3, 2.0, name="Label", move=spin(bars=8))
    draft.box("Shadow", dark, 8, 5.5, 6.1, 3.1)
    draft.figure("boombox", street, 8, 5.0, 4.0)
    draft.figure("crown", crown, 8, 1.8, 1.9)
    if act:
        draft.shaded(act, crown, dark, 8, 8.05, 13.4, 1.15, name="Name")


@show("rock", "Rock", "An electric guitar in flames under five swinging stage lights, with lightning at both sides.", ACT)
def rock(draft, act):
    amber, white = draft.color("Amber lights", "ff9a1a", fade(dark=0.8), opacity=0.75), draft.color("White lights", "fff2dc", fade(dark=0.8), opacity=0.6)
    fire = draft.visuals("Fire", scene("Opening", visuals.FIRE, every=32, bars=128), scene("Main set", visuals.RED, every=16, bars=128), effects=[effect("tint", 0.03, 0.9, 0.5, amount=0.6)])
    dark = draft.black("Shadow")
    body = draft.color("Guitar", "ff3a1a", fade(turn=0.06, dark=0.2))
    bolt = draft.color("Lightning", "ffe25a", fade(turn=-0.05, dark=0.1), move=pulse(8, 0.45, 1.0, shape="down"))
    words = draft.color("Words", "fff6e6", fade(turn=-0.02, dark=0.12))
    draft.everything(fire, "Fire", opacity=0.55)
    for x, light, lead in ((1.6, amber, 0.0), (4.8, white, 0.2), (8.0, amber, 0.4), (11.2, white, 0.6), (14.4, amber, 0.8)):
        _beam(draft, "Stage light", light, x, -0.3, long=9.0, wide=2.0, lean=20, bars=4, lead=lead)
    draft.figure("guitar", dark, 8.12, 4.35 if act else 4.72, 7.0 if act else 7.8, degrees=12, name="Shadow of the guitar")
    draft.figure("guitar", body, 8, 4.2 if act else 4.6, 7.0 if act else 7.8, degrees=12)
    draft.figure("bolt", bolt, 2.7, 4.4, 4.0)
    draft.figure("bolt", bolt, 13.3, 4.4, 4.0)
    if act:
        draft.shaded(act, words, dark, 8, 7.9, 14.0, 1.3, name="Name")


@show("metal", "Metal", "Steel saw blades turn into each other in front of fire, and the core glows with the bass.", ACT)
def metal(draft, act):
    fire = draft.visuals("Fire", scene("Intro", visuals.FIRE, every=32, bars=128), scene("Main set", visuals.RED, every=16, bars=128), effects=[effect("tint", 0.03, 0.9, 0.5, amount=0.6)])
    dark = draft.black("Shadow")
    steel, iron = draft.color("Steel", "dfe6ee", fade(turn=0.0, dark=0.6)), draft.color("Iron", "8e98a4", fade(turn=0.0, dark=0.6))
    core = draft.color("Core", "ff3a0a", ball(), move=music("bass", 0.3, 1.0, calm=0.6))
    plate = draft.black("Plate")
    words = draft.color("Words", "ffffff", fade(turn=0.0, dark=0.35))
    draft.everything(fire, "Fire", opacity=0.8)
    for x, y, size, light, bars, back in ((1.7, 7.0, 5.6, iron, 6, True), (14.3, 2.0, 5.6, iron, 6, True), (8, 4.5, 8.2, steel, 9, False)):
        draft.round("Shadow", dark, x, y, size * 0.98)
        draft.figure("saw", light, x, y, size, move=spin(bars=bars, back=back))
    draft.round("Core", core, 8, 4.5, 2.0)
    if act:
        draft.box("Plate", plate, 8, 7.95, 16.2, 2.2)
        draft.words(act, words, 8, 7.9, 14.4, 1.35, name="Name")


@show("pop", "Pop", "Four bright panels with a heart, a star, a note and a flower that jump in turns, like a poster that dances.", ACT)
def pop(draft, act):
    grounds = [draft.color(called, color, fade(turn=turn, dark=0.15)) for called, color, turn in (("Pink", "ff2f92", -0.05), ("Sky blue", "12b4ff", 0.06), ("Yellow", "ffd400", -0.05), ("Violet", "7a3cff", 0.05))]
    inks = [draft.color(f"{called} shape", color, fade(turn=turn, dark=0.0)) for called, color, turn in (("Yellow", "fff04a", -0.05), ("Pink", "ff5fae", 0.0), ("Blue", "2a5cff", 0.05), ("Mint", "5affc0", 0.0))]
    dots = draft.visuals("Colors", scene("Hits", visuals.RAINBOW, every=16, bars=128), scene("Finale", visuals.PARTY, every=16, bars=64), opacity=0.35)
    dark, words = draft.black("Shadow"), draft.color("Words", "ffffff")
    places = (4, 2.25), (12, 2.25), (4, 6.75), (12, 6.75)
    for place, (ground, (x, y)) in enumerate(zip(grounds, places, strict=True)):
        draft.box(f"Panel {place + 1}", [ground, dots], x, y, 7.9, 4.4, fit="window")
    for place, (key, ink, (x, y)) in enumerate(zip(("heart", "star", "note", "flower"), inks, places, strict=True)):
        middle, high, jump = (y + (-0.2 if place < 2 else 0.75), 2.2, 0.5) if act else (y + 0.35, 3.0, 0.7)
        draft.figure(key, ink, x, middle, high, move=sway(0, -jump, bars=1, lead=0.5 * (place in (1, 2))))
    if act:
        draft.box("Plate", dark, 8, 4.5, 16.2, 1.7)
        draft.words(act, words, 8, 4.5, 14.8, 1.15, name="Name")


@show("disco", "Disco and funk", "A mirror ball throws colored lights around the room, over a dance floor that lights up in squares.", ACT)
def disco(draft, act):
    silver = draft.color("Mirror ball", "8f9ab4", fade(turn=0.0, dark=0.5, angle=60))
    floor = draft.visuals("Dance floor", scene("Groove", visuals.RAINBOW, every=16, bars=128), scene("Fever", visuals.PARTY, every=16, bars=128), effects=[effect("pixels", 0.62)])
    spots = [draft.color(called, color, opacity=0.85) for called, color in (("Pink light", "ff3fa4"), ("Blue light", "3a8cff"), ("Gold light", "ffc23a"))]
    glitter = draft.color("Glitter", "ffffff", move=pulse(4, 0.15, 0.5))
    dark, words = draft.black("Shadow"), draft.color("Words", "ffffff", fade(turn=0.0, dark=0.1))
    draft.flat("Dance floor", floor, [(4.0, 6.0), (12.0, 6.0), (17.2, 9.2), (-1.2, 9.2)], fit="stretch")
    for place in range(6):
        draft.box("Light", spots[place % 3], 14.6, 3.5, 1.5, 1.1, shape="ellipse", soft=0.45, move=orbit((8, 3.4), high=0.42, bars=8, lead=place / 6))
    draft.figure("disco", [silver, floor, glitter], 8, 2.5, 5.2, fit="window")
    if act:
        draft.shaded(act, words, dark, 8, 7.4, 12.6, 1.2, name="Name")


@show("reggae", "Reggae", "Red, gold and green, a slow sun, and two palm trees that sway in the warm wind.", ACT)
def reggae(draft, act):
    red, gold, green = (draft.color(called, color, fade(turn=turn, dark=0.3)) for called, color, turn in (("Red", "e8202a", 0.02), ("Gold", "ffc21a", -0.03), ("Green", "12a04a", 0.03)))
    haze = draft.visuals("Haze", scene("Easy", visuals.CANDLE, every=32, bars=128), scene("Dub", visuals.SMOKE, every=32, bars=128), opacity=0.45)
    sun = draft.color("Sun", "fff2a8", fade(turn=-0.03, dark=0.05))
    palm = draft.black("Palm trees")
    words = draft.color("Words", "fffbe8")
    draft.box("Red", red, 8, 1.5, 16, 3.04)
    draft.box("Gold", gold, 8, 4.5, 16, 3.04)
    draft.box("Green", green, 8, 7.5, 16, 3.04)
    draft.everything(haze, "Haze")
    draft.figure("sun", sun, 8, 4.1, 5.6, move=spin(bars=32))
    for x, high, lead in ((2.3, 8.4, 0.0), (13.8, 7.4, 0.4)):
        draft.figure("palm", palm, x, 9.3 - high / 2, high, move=swing(-high / 2, 2.5, bars=4, lead=lead))
    if act:
        draft.box("Plate", palm, 8, 8.05, 16.2, 1.9)
        draft.words(act, words, 8, 8.0, 13.6, 1.1, name="Name")


@show("latin", "Latin", "Great flowers open and turn under rows of paper flags, and two maracas shake with the beat.", ACT)
def latin(draft, act):
    red, orange = draft.color("Red flower", "d81c4c", fade(turn=0.05, dark=0.25)), draft.color("Orange flowers", "e07408", fade(turn=0.06, dark=0.25))
    heat = draft.visuals("Heat", scene("Salsa", visuals.FIESTA, every=16, bars=128), scene("Fiesta", visuals.WARM, every=16, bars=128))
    dark = draft.black("Shadow")
    teal, yellow = draft.color("Turquoise", "12d6c0", fade(dark=0.2)), draft.color("Yellow", "ffd21a", fade(turn=-0.05, dark=0.2))
    words = draft.color("Words", "fffbe8", fade(turn=-0.02, dark=0.1))
    draft.everything(heat, "Heat", opacity=0.3)
    y = 4.2 if act else 5.0
    draft.figure("flower", [orange, heat], 2.6, y + 0.4, 4.6, move=spin(bars=16, back=True))
    draft.figure("flower", [orange, heat], 13.4, y + 0.4, 4.6, move=spin(bars=16))
    draft.figure("flower", [red, heat], 8, y, 5.8 if act else 6.4, move=spin(bars=24))
    draft.figure("garland", teal, 8, 0.65, 1.3, wide=16.4, move=sway(0.0, 0.12, bars=2))
    draft.figure("garland", yellow, 8.8, 0.65, 1.3, wide=16.4, move=sway(0.0, 0.12, bars=2, lead=0.5))
    for x, lean, lead in ((5.0, 24, 0.0), (11.0, -24, 0.5)):
        draft.figure("maraca", teal, x, 7.0 if not act else 5.8, 3.6, degrees=-lean, move=sway(0.0, -0.35, bars=0.5, lead=lead))
    if act:
        draft.shaded(act, words, dark, 8, 8.0, 13.6, 1.2, name="Name")


@show("jazz", "Jazz and lounge", "Cut paper in teal, mustard and brick, a saxophone and piano keys, with slow smoke in the light.", ACT)
def jazz(draft, act):
    teal, brick, mustard = draft.color("Teal", "0f6f78", fade(dark=0.3)), draft.color("Brick", "c8442a", fade(dark=0.3)), draft.color("Mustard", "e8a81e", fade(turn=-0.02, dark=0.2))
    ink, cream = draft.black("Ink"), draft.color("Cream", "fff0d2", fade(turn=-0.01, dark=0.12))
    smoke = draft.visuals("Smoke", scene("First set", visuals.SMOKE, every=32, bars=128, seconds=6), scene("Late set", visuals.CANDLE, every=32, bars=128, seconds=6), opacity=0.38)
    draft.polygon("Teal paper", teal, [(-0.5, -0.5), (6.4, -0.5), (4.6, 9.5), (-0.5, 9.5)], middle=(3, 4.5), move=sway(0.5, 0, bars=16))
    draft.polygon("Brick paper", brick, [(9.4, -0.5), (16.5, -0.5), (16.5, 5.2), (10.4, 4.4)], middle=(13, 2.2), move=sway(-0.4, 0.2, bars=12, lead=0.3))
    draft.round("Spotlight", mustard, 6.3, 4.4, 6.6, move=sway(0.6, 0, bars=24, lead=0.5))
    draft.figure("piano", cream, 12.3, 7.0 if not act else 6.0, 2.6, wide=8.6, degrees=-7, name="Piano keys")
    draft.figure("sax", ink, 6.5, 4.4, 7.4, degrees=-4, move=swing(-6, 3, bars=4))
    draft.everything(smoke, "Smoke")
    if act:
        plate, words = draft.black("Plate"), draft.color("Words", "fff0d2", fade(turn=-0.01, dark=0.12))
        draft.box("Plate", plate, 8, 8.15, 16.2, 1.8)
        draft.words(act, words, 8, 8.2, 13.6, 1.05, name="Name")


@show("ambient", "Ambient", "Large soft lights drift through each other so slowly that one hardly sees them move.", ACT)
def ambient(draft, act):
    colors = [draft.color(called, color, opacity=0.6) for called, color in (("Deep blue", "1c4ae0"), ("Teal", "0ab8a8"), ("Violet", "7a34e8"))]
    water = draft.visuals("Water", scene("Drift", visuals.DEEP, every=240, minutes=60, seconds=12), opacity=0.7)
    words = draft.color("Words", "eaf6ff", move=slow(60, 0.35, 1.0))
    for place, (x, y, size, seconds, across, down) in enumerate(((3.4, 3.2, 10.0, 110, 3.6, 1.4), (12.2, 5.6, 11.0, 140, -4.2, -1.2), (8.0, 1.8, 7.6, 90, 1.0, 5.0), (1.8, 7.6, 7.0, 120, 7.0, -0.8), (14.6, 1.4, 7.2, 100, -4.0, 3.0))):
        draft.round(f"Light {place + 1}", [colors[place % 3], water], x, y, size, soft=0.9, fit="window", move=sway(across, down, seconds=seconds, lead=place * 0.21))
    if act:
        draft.words(act, words, 8, 4.5, 11.6, 1.6, name="Name")
