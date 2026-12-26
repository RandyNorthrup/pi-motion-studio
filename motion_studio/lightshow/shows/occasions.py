"""Ready shows for occasions: birthdays, weddings and holidays.

Every drawing gets the words that somebody has typed, and has to look finished
without any. See ``parts.py`` for the stage and the ways to move.
"""

import colorsys
from datetime import date

from . import visuals
from .parts import ball, effect, fade, orbit, pulse, scene, slow, spin, sway, swing, through, turns
from .show import Field, collected

OCCASIONS = []
show = collected(OCCASIONS, "occasion")

NAME = Field("name", "Name", most=30)
HEBREW = Field("hebrew", "Hebrew", options=(("yes", "With Hebrew letters"), ("no", "Without")))
MAZEL_TOV = "\u05de\u05d6\u05dc \u05d8\u05d5\u05d1"
HAPPY_HANUKKAH = "\u05d7\u05e0\u05d5\u05db\u05d4 \u05e9\u05de\u05d7"


def _this_year():
    return str(date.today().year)


def _next_year():
    """The year that begins at the next New Year's Eve. A party in January still means the present one."""
    today = date.today()
    return str(today.year + (today.month > 1))


def _tinted(color, light=0.6):
    """The effect that puts a visual into a color, given as "ff8800"."""
    hue, strong, _ = colorsys.rgb_to_hsv(*(part / 255 for part in bytes.fromhex(color)))
    return effect("tint", hue, strong, light)


def _rising(x, high, *, seconds, lead):
    """From below the stage to above it, a little to the left and to the right on the way."""
    return {"x": x, "y": 9.1 + high / 2, "high": high, "move": through((0.5, -3.2), (-0.3, -6.4), (0.4, -9.4 - high), curved=True, seconds=seconds, lead=lead)}


# -- birthdays ------------------------------------------------------------------------------------
@show("birthday", "Birthday", "Balloons rise past a cake and the name, over golden light. With an age, the number and the cake take turns.", NAME, Field("age", "Age", most=3, digits=True))
def birthday(draft, name, age):
    light = draft.visuals("Light", scene("Welcome", visuals.GOLD, every=60, minutes=30), scene("Party", visuals.PARTY, every=45, minutes=60), opacity=0.6)
    pink, yellow, sky = (draft.color(called, color, fade(dark=0.45, angle=55)) for called, color in (("Pink", "ff2f7d"), ("Yellow", "ffc21f"), ("Sky blue", "18a8ff")))
    dark = draft.black("Quiet place", opacity=0.8)
    words = draft.color("Words", "fffaf0", fade(turn=-0.02, dark=0.18))
    accent = draft.color("Name", "ffe14a", fade(turn=-0.2, dark=0.0))
    cake = draft.color("Cake", "ffe46a", fade(turn=-0.22, dark=0.05), **({"move": turns(40)} if age else {}))
    number = draft.color("Age", "ffe14a", fade(turn=-0.2, dark=0.0), move=turns(40, lead=0.5)) if age else ""
    draft.everything(light, "Light")
    draft.figure("garland", pink, 8, 0.62, 1.24, wide=16)
    draft.figure("garland", yellow, 8.8, 0.62, 1.24, wide=16)
    draft.quiet(dark, 10.9, 5.0, 12.5, 7.4)
    for x, high, color, seconds, lead in ((0.9, 3.0, sky, 23, 0.1), (6.0, 2.4, yellow, 29, 0.55), (15.3, 3.2, pink, 21, 0.4)):
        draft.figure("balloon", color, **_rising(x, high, seconds=seconds, lead=lead))
    draft.figure("cake", cake, 3.2, 5.2, 5.6)
    if age:
        draft.line(age, number, 3.2, 5.2, 4.8, 4.2, name="Age")
    if name:
        draft.line("Happy Birthday", words, 10.9, 3.1, 9.0, 1.5, name="Happy Birthday")
        draft.words(name, accent, 10.9, 5.9, 9.0, 2.6, name="Name")
    else:
        draft.words("Happy Birthday", words, 10.9, 5.0, 9.0, 4.4, name="Happy Birthday")


@show("kids", "Kids' birthday", "A blue sky, a sun that turns with the age in it, and a rainbow. Below the rainbow all colors dance to the music.", NAME, Field("age", "Age", most=2, digits=True))
def kids(draft, name, age):
    sky = draft.color("Sky", "3fa0ff", fade(turn=0.04, dark=0.35, angle=270))
    bows = [draft.color(called, color, fade(turn=0.0, dark=0.22)) for called, color in (("Red", "ff3b3b"), ("Orange", "ff9a1f"), ("Yellow", "ffe03a"), ("Green", "2fd46a"))]
    hole = draft.color("Below the rainbow", "1a5fe0", fade(dark=0.3))
    dance = draft.visuals("Dance", scene("Dance", visuals.RAINBOW, every=45, minutes=60), blend="normal", opacity=0.7)
    cloud, sun = draft.color("Clouds", "ffffff", fade(dark=0.18)), draft.color("Sun", "ffdc2a", fade(turn=-0.04, dark=0.0))
    dark, words = draft.color("Shadow", "0a2a78"), draft.color("Words", "ffffff")
    number = draft.color("Age", "e8461e")
    draft.everything(sky, "Sky")
    for place, lights in enumerate((*bows, [hole, dance])):
        size = 13.4 - place * 1.35
        draft.figure("half", lights, 11.2, 9.3 - size / 4, size / 2, name="Rainbow" if place < 4 else "Below the rainbow")
    draft.figure("sun", sun, 2.9, 2.8, 5.0, move=spin(seconds=40))
    if age:
        draft.line(age, number, 2.9, 2.8, 1.8, 1.5, name="Age")
    draft.figure("cloud", cloud, 14.0, 1.4, 1.9, move=sway(-6.6, 0.1, seconds=120, lead=0.05))
    draft.shaded(name or "Happy Birthday", words, dark, 8, 6.7, 14.4, 2.6 if name else 1.9, name="Words")


@show("sweet", "Sweet 16 / Quincea\u00f1era", "A tiara over the name, large flowers that turn slowly, and butterflies, in rose and gold.",
      Field("kind", "Party", options=(("sixteen", "Sweet 16"), ("quince", "Quincea\u00f1era"))), NAME)
def sweet(draft, kind, name):
    title = "Mis XV A\u00f1os" if kind == "quince" else "Sweet 16"
    light = draft.visuals("Rose light", scene("Welcome", visuals.ROSE, every=90, minutes=45), scene("Dance", visuals.PINK, every=45, minutes=60), effects=[effect("tint", 0.9, 0.7, 0.5, amount=0.65)], opacity=0.75)
    petals = draft.color("Flowers", "ff6fa0", fade(turn=-0.05, dark=0.3))
    pale = draft.color("Pale flowers", "ffc4d8", fade(turn=-0.03, dark=0.35))
    dark = draft.black("Quiet place", opacity=0.75)
    gold = draft.color("Gold", "ffe9b0", fade(turn=-0.02, dark=0.12))
    words, wings = draft.color("Words", "fff5f8", fade(turn=0.0, dark=0.1)), draft.color("Butterflies", "ffe0ec", fade(turn=-0.12, dark=0.1))
    draft.everything(light, "Light")
    for x, y, size, color, back, seconds in ((0.7, 8.3, 6.6, petals, False, 60), (15.3, 8.3, 6.6, petals, True, 60), (15.6, 0.6, 4.4, pale, False, 80), (0.4, 0.6, 4.4, pale, True, 80)):
        draft.figure("flower", color, x, y, size, move=spin(seconds=seconds, back=back))
    draft.quiet(dark, 8, 5.0, 14.6, 6.6)
    draft.figure("tiara", gold, 8, 1.5, 2.3)
    draft.line(title, words, 8, 4.3 if name else 5.0, 9.6, 1.75 if name else 2.1, name=title)
    if name:
        draft.words(name, gold, 8, 6.9, 7.6, 2.0, name="Name")
    draft.figure("butterfly", wings, 1.6, 4.2, 1.5, degrees=-18, move=through((0.4, -0.9), (1.2, -1.9), (0.2, -1.6), (-0.5, -0.6), way="loop", curved=True, seconds=26))
    draft.figure("butterfly", wings, 14.2, 4.0, 1.2, degrees=16, move=through((0.5, -1.0), (-0.4, -1.5), (-0.9, -0.6), (-0.5, 0.5), way="loop", curved=True, seconds=33))


# -- weddings and anniversaries ------------------------------------------------------------------------
@show("wedding", "Wedding", "Two names in ivory over champagne light. The names and a pair of rings take turns, and small hearts rise at both sides. Next leads from the welcome to dinner, the first dance and the party.",
      Field("names", "Names", most=40), Field("date", "Date", most=24))
def wedding(draft, names, date):
    light = draft.visuals("Light", scene("Welcome", visuals.CHAMPAGNE, every=120), scene("Dinner", visuals.CANDLE, every=240, seconds=6), scene("First dance", visuals.ROSE, every=120, seconds=6), scene("Party", visuals.PARTY, every=45))
    shade = draft.black("Quiet middle", opacity=0.92)
    rings = draft.color("Rings", "fff0c0", fade(turn=-0.03, dark=0.2), move=turns(80, lead=0.5))
    hearts = draft.color("Hearts", "ffd0c0", fade(turn=-0.03, dark=0.2), opacity=0.9)
    words = draft.color("Names", "fffdf5", fade(turn=0.0, dark=0.1), move=turns(80))
    gold = draft.color("Date", "ffe39a", fade(turn=-0.03, dark=0.1), move=turns(80))
    draft.everything(light, "Light")
    draft.quiet(shade, 8, 4.5, 16.4, 8.6)
    for x, high, seconds, lead in ((0.9, 0.9, 26, 0.0), (1.9, 0.55, 34, 0.45), (15.1, 0.9, 28, 0.3), (14.1, 0.55, 36, 0.8)):
        draft.figure("heart", hearts, **_rising(x, high, seconds=seconds, lead=lead))
    draft.figure("rings", rings, 8, 4.4, 5.6)
    if names:
        draft.words(names, words, 8, 4.0, 11.4, 3.4, name="Names")
    else:
        draft.words("Just Married", words, 8, 4.0, 10.6, 3.6, name="Just Married")
    if date:
        draft.line(date, gold, 8, 6.9, 7.0, 0.75, name="Date")
    else:
        draft.figure("heart", gold, 8, 6.9, 0.95)


JUBILEES = {"10": "cfd8e6", "15": "bfe9ff", "20": "f4f7ff", "25": "dfe8f5", "30": "fff3e4", "35": "ff8a6b", "40": "ff2d46", "45": "3f7bff", "50": "ffc23a", "55": "2fdc8a", "60": "c9f0ff",
            "65": "7fb2ff", "70": "e9eef7", "75": "d8f4ff"}      # silver, ruby, gold, diamond and what else belongs to these years


@show("anniversary", "Anniversary", "The years in large numbers full of light, and hearts that come out behind them and go around. The color is that of the years: silver for 25, ruby for 40, gold for 50, diamond for 60.",
      Field("names", "Names", most=40), Field("years", "Years", most=3, digits=True))
def anniversary(draft, names, years):
    tone = JUBILEES.get(years, "ff7a8c")
    red, green, blue = bytes.fromhex(tone)
    far, near = draft.color("Small hearts", "8c1a34", ball()), draft.color("Hearts", "ff4468", ball())
    body = draft.color("Years", bytes(int(part * 0.62) for part in (red, green, blue)).hex(), fade(dark=0.35))
    shine = draft.visuals("Shine", scene("Evening", visuals.VEINS, every=90, minutes=60), effects=[_tinted(tone, 0.5)])
    words = draft.color("Words", "fff6ea", fade(turn=-0.02, dark=0.12))
    draft.everything(shine, "Glow", opacity=0.22)
    for place in range(3):
        draft.figure("heart", far, 13.6, 3.0, 0.9, move=orbit((8, 3.0), high=0.3, seconds=40, lead=place / 3))
        draft.figure("heart", near, 14.6, 4.2, 1.25, move=orbit((8, 4.2), high=0.22, seconds=40, lead=place / 3 + 1 / 6))
    if years:
        draft.line(years, [body, shine], 8, 3.9, 10.0, 4.4, name="Years")
    else:
        draft.figure("heart", [body, shine], 8, 3.8, 5.6)
    draft.words(names or "Happy Anniversary", words, 8, 7.75, 14.0, 1.8 if len(names) > 24 else 1.25 if names else 1.1, name="Words")


# -- on the way through life ------------------------------------------------------------------------------
@show("mitzvah", "Bar / Bat Mitzvah", "A Star of David full of blue light in a ring of lights that circles like a dance, with Mazel Tov, also in Hebrew.",
      Field("kind", "Celebration", options=(("bar", "Bar Mitzvah"), ("bat", "Bat Mitzvah"), ("bnai", "B'nai Mitzvah"))), NAME, HEBREW)
def mitzvah(draft, kind, name, hebrew):
    title = {"bar": "Bar Mitzvah", "bat": "Bat Mitzvah", "bnai": "B'nai Mitzvah"}[kind]
    body = draft.color("Star", "1238c8", fade(turn=0.03, dark=0.3))
    light = draft.visuals("Blue light", scene("Welcome", visuals.BLUE, every=90, minutes=45), scene("Dance", visuals.ICE, every=45, minutes=60))
    lamps = draft.color("Ring of lights", "ffd98a")
    luck = draft.color("Mazel Tov", "ffffff", fade(turn=0.0, dark=0.1), **({"move": turns(24)} if hebrew == "yes" else {}))
    written = draft.color("In Hebrew", "ffffff", fade(turn=0.0, dark=0.1), move=turns(24, lead=0.5)) if hebrew == "yes" else ""
    words, gold = draft.color("Words", "9fc4ff"), draft.color("Name", "ffe9a8", fade(turn=-0.03, dark=0.1))
    draft.everything(light, "Glow", opacity=0.25)
    draft.figure("david", [body, light], 4.25, 4.5, 5.6)
    for place in range(6):
        draft.round("Light", lamps, 7.85, 4.5, 0.6, soft=0.5, move=orbit((4.25, 4.5), bars=16, lead=place / 6))
    draft.line("Mazel Tov", luck, 12.0, 2.5 if name else 3.5, 6.6, 1.7, name="Mazel Tov")
    if written:
        draft.line(MAZEL_TOV, written, 12.0, 2.5 if name else 3.5, 6.6, 1.7, name="Mazel Tov in Hebrew")
    if name:
        draft.words(name, gold, 12.0, 4.9, 6.6, 2.4, name="Name")
    draft.line(title, words, 12.0, 7.2 if name else 5.9, 6.6, 0.85, name=title)


COLORS = {"blue": ("Blue", "2f6bff"), "red": ("Red", "f0283c"), "green": ("Green", "18b05a"), "purple": ("Purple", "8a3df0"), "orange": ("Orange", "ff7a1a"), "gold": ("Gold", "ffb81c")}


@show("graduation", "Graduation", "Caps fly up and tumble down behind the class year, in the color of the school.",
      NAME, Field("year", "Year", _this_year, most=4, digits=True), Field("color", "School color", options=tuple((key, name) for key, (name, _) in COLORS.items())))
def graduation(draft, name, year, color):
    tone = COLORS[color][1]
    rays = draft.visuals("Rays", scene("Ceremony", visuals.BURSTS, every=60, minutes=30), scene("Party", visuals.ENERGY, every=45, minutes=60), effects=[_tinted(tone, 0.6)], opacity=0.85)
    edge, caps = draft.color("Edge of the caps", "ffffff"), draft.color("Caps", tone, fade(dark=0.4))
    dark = draft.black("Quiet place", opacity=0.7)
    words, gold = draft.color("Words", "ffffff", fade(dark=0.12)), draft.color("Year", "fff0b8", fade(turn=-0.04, dark=0.08))
    draft.everything(rays, "Rays")
    draft.quiet(dark, 8, 4.6, 15.6, 9.4)
    draft.line("Class of", words, 8, 1.4, 8.0, 0.95, name="Class of")
    draft.line(year, gold, 8, 4.1, 12.0, 3.0, name="Year")
    draft.words(name or "Congratulations!", words, 8, 7.4, 12.6, 1.6 if name else 1.3, name="Name")
    for x, high, seconds, lead, top, drift in ((0.9, 2.3, 9, 0.0, 9.4, 2.4), (15.1, 2.6, 11, 0.35, 9.2, -2.2)):
        toss = through((drift * 0.25, -top * 0.62), (drift * 0.5, -top), (drift * 0.75, -top * 0.62), (drift, 0.0), curved=True, seconds=seconds, lead=lead, facing="spin")
        draft.figure("cap", edge, x, 10.4, high * 1.09, move=toss, name="Edge of a cap")
        draft.figure("cap", caps, x, 10.4, high, move=toss)


@show("baby", "Baby shower", "A mobile with a moon, a star, a cloud and a heart swings over a quiet sky.",
      Field("line", "Words", "Welcome, little one", most=40), Field("color", "Color", options=(("sun", "Soft yellow"), ("sky", "Sky blue"), ("rose", "Rose"), ("mint", "Mint"))))
def baby(draft, line, color):
    night, tone = {"sun": ("4a4f9a", "ffe08a"), "sky": ("235a9c", "a8dcff"), "rose": ("7a3f78", "ffbcd2"), "mint": ("1f6b70", "b0f0d0")}[color]
    sky = draft.color("Sky", night, fade(turn=-0.03, dark=0.6, angle=270))
    stars = draft.visuals("Stars", scene("Afternoon", visuals.STARS, every=180, minutes=90, seconds=6), effects=[_tinted(tone, 0.45)], opacity=0.6)
    white, soft = draft.color("White", "fffaf0", fade(dark=0.12)), draft.color("Color", tone, fade(turn=-0.02, dark=0.12))
    words = draft.color("Words", "fffaf0", fade(dark=0.08))
    draft.everything([sky, stars], "Sky")
    draft.box("Bar of the mobile", white, 8, 0.32, 12.4, 0.22)
    for place, (key, light, high, wide) in enumerate((("moon", soft, 4.7, 5), ("star", white, 3.9, 6), ("cloud", white, 5.0, 4), ("heart", soft, 4.2, 6))):
        draft.figure(f"hanging {key}", light, 2.9 + place * 3.4, 0.4 + high / 2, high, move=swing(high / 2, wide, seconds=8 + place * 1.3, lead=place * 0.23))
    draft.words(line, words, 8, 7.1, 14.0, 2.6, name="Words")


# -- through the year -------------------------------------------------------------------------------------
@show("newyear", "New Year's Eve", "The new year in giant numbers full of golden light. Rockets burst around it in time with the music, over two glasses of champagne.",
      Field("year", "Year", _next_year, most=4, digits=True), Field("line", "Words", "Happy New Year", most=30))
def newyear(draft, year, line):
    body = draft.color("Year", "8a5a10", fade(turn=-0.02, dark=0.4))
    bursts = [draft.color(f"Rocket {place + 1}", color, move=pulse(16, 0.0, 1.0, shape="down", lead=place / 4)) for place, color in enumerate(("ff6a4a", "5ac0ff", "ffe070", "d27aff"))]
    fire = draft.visuals("Fireworks", scene("Evening", visuals.GOLD, every=60, minutes=60), scene("Midnight", visuals.BURSTS, every=20, minutes=20), scene("Party", visuals.PARTY, every=45, minutes=60))
    words, gold = draft.color("Words", "fffaf0", fade(dark=0.1)), draft.color("Glasses", "ffe9a8", fade(turn=-0.03, dark=0.15))
    draft.everything(fire, "Sky", opacity=0.35)
    for color, (x, y, size) in zip(bursts, ((1.75, 1.8, 3.9), (13.6, 7.35, 3.6), (14.35, 1.6, 3.5), (2.5, 7.3, 3.5)), strict=True):
        draft.figure("firework", color, x, y, size, move=spin(seconds=90))
    draft.words(line, words, 8, 1.35, 8.6, 1.1, name="Words")
    draft.line(year, [body, fire], 8, 4.35, 13.6, 3.7, name="Year")
    draft.figure("glasses", gold, 8, 7.75, 2.3)


@show("halloween", "Halloween", "Bats fly past a full moon, two pumpkins glow in the fog, and a web hangs in the corner.", Field("line", "Words", "Happy Halloween", most=30))
def halloween(draft, line):
    fog = draft.visuals("Fog", scene("Evening", visuals.SMOKE, every=90, minutes=90), effects=[effect("tint", 0.77, 0.75, 0.5)], opacity=0.9)
    moon = draft.color("Moon", "fff2c4", ball())
    web = draft.color("Web", "a9a4c8")
    glow = draft.color("Glow", "ff6a00", fade(turn=-0.03, dark=0.2), opacity=0.4, move=slow(9, 0.2, 0.42, shape="wander"))
    hill = draft.black("Hill")
    skin = draft.color("Pumpkins", "ff8a14", fade(turn=-0.03, dark=0.45))
    bats = draft.black("Bats")
    words = draft.color("Words", "ffb02e", fade(turn=-0.05, dark=0.0))
    draft.everything(fog, "Fog")
    draft.round("Moon", moon, 11.6, 3.3, 5.6)
    draft.figure("web", web, 1.9, 1.9, 3.8)
    draft.box("Glow", glow, 8, 7.4, 19, 5.0, shape="ellipse", soft=0.9)
    draft.polygon("Hill", hill, [(-0.2, 9.2), (-0.2, 7.5), (2.5, 7.0), (5.5, 6.9), (8.5, 7.25), (11.5, 7.4), (14, 7.0), (16.2, 6.7), (16.2, 9.2)])
    for x, y, size in ((1.9, 7.1, 2.9), (14.3, 7.3, 2.4)):
        draft.figure("pumpkin", skin, x, y, size)
    for x, y, size, seconds, lead in ((6.0, 3.9, 0.9, 13, 0.0), (17.0, 2.2, 1.2, 17, 0.3)):
        way = 1 if x < 8 else -1
        draft.figure("bat", bats, x, y, size, move=through((way * 3.2, -1.3), (way * 5.4, 0.2), (way * 8.0, -1.0), (way * 12.0, 0.4), curved=True, seconds=seconds, lead=lead, way="back" if way > 0 else "again"))
    draft.words(line, words, 8.2, 8.15, 8.6, 1.0, name="Words")


@show("winter", "Winter holidays", "Snowflakes turn as they fall past fir trees, under curtains of northern light.",
      Field("greeting", "Greeting", options=(("holidays", "Happy Holidays"), ("christmas", "Merry Christmas"), ("season", "Season's Greetings"), ("snow", "Let It Snow"))), Field("name", "Name", most=30))
def winter(draft, greeting, name):
    text = {"holidays": "Happy Holidays", "christmas": "Merry Christmas", "season": "Season's Greetings", "snow": "Let It Snow"}[greeting]
    sky = draft.visuals("Northern light", scene("Evening", visuals.AURORA, every=120, minutes=90, seconds=6))
    far, near = draft.color("Trees behind", "0d5a4a", fade(dark=0.4)), draft.color("Trees", "18a070", fade(turn=0.03, dark=0.5))
    ground, flakes = draft.color("Snow", "f4f9ff", fade(turn=0.0, dark=0.18)), draft.color("Snowflakes", "9fd0ff")
    dark, words = draft.black("Quiet place", opacity=0.6), draft.color("Words", "ffffff", fade(dark=0.1))
    gold = draft.color("Name", "ffe39a", fade(turn=-0.03, dark=0.1))
    draft.everything(sky, "Sky")
    draft.figure("tree", far, 3.9, 6.5, 4.2)
    draft.figure("tree", far, 13.3, 6.5, 3.8)
    draft.figure("tree", near, 1.6, 6.3, 5.4)
    draft.figure("tree", near, 14.9, 6.5, 4.6)
    draft.polygon("Snow", ground, [(-0.2, 9.2), (-0.2, 8.05), (2, 7.95), (4.5, 7.9), (7.5, 8.15), (10.5, 8.05), (13.5, 7.85), (16.2, 7.75), (16.2, 9.2)])
    draft.quiet(dark, 8, 3.6, 15.0, 6.0)
    draft.line(text, words, 8, 2.7 if name else 3.4, 11.0, 1.6, name=text)
    if name:
        draft.line(name, gold, 8, 4.9, 7.6, 1.2, name="Name") if len(name) <= 24 else draft.words(name, gold, 8, 5.0, 6.6, 1.9, name="Name")
    for x, size, seconds, lead in ((2.6, 1.5, 21, 0.1), (8.2, 1.1, 29, 0.6), (13.6, 1.3, 25, 0.35)):
        draft.figure("snowflake", flakes, x, -size, size, move=through((0.6, 3.5), (-0.4, 7.0), (0.3, 9.6 + size), curved=True, seconds=seconds, lead=lead, facing="spin"))


def _dark(night):
    """The candles that do not burn yet, as (first, last), counted from the one in the middle, which lights the others and always burns.

    The candle of the first night is the last one at the right, and each new one comes to the left of it.
    """
    left = (-4, -1) if night <= 4 else (-4, 3 - night)
    return [block for block in (left, (1, 4 - night)) if block[0] <= block[1]]


@show("hanukkah", "Hanukkah", "A menorah with a flame for every night so far, two dreidels, and the greeting, also in Hebrew. The first candle stands at the right.",
      Field("night", "Night", "8", options=tuple((str(night), f"Night {night}") for night in range(8, 0, -1))), HEBREW)
def hanukkah(draft, night, hebrew):
    body = draft.color("Menorah", "2f62e8", fade(turn=0.0, dark=0.35))
    light = draft.visuals("Blue light", scene("Evening", visuals.BLUE, every=120, minutes=90, seconds=6))
    fire = draft.color("Flames", "fff0a0", fade(turn=-0.08, dark=0.0), opacity=0.9, move=slow(5, 0.82, 1.0, shape="wander"))
    out = draft.black("Not lit yet")
    words = draft.color("Words", "ffffff", fade(dark=0.1), **({"move": turns(30)} if hebrew == "yes" else {}))
    written = draft.color("In Hebrew", "ffffff", fade(dark=0.1), move=turns(30, lead=0.5)) if hebrew == "yes" else ""
    tops = draft.color("Dreidels", "ffd36a", fade(turn=-0.05, dark=0.25))
    x, y, step = 5.0, 5.1, 6.4 / 107       # the drawing of the menorah is 107 steps high, and its candles are 15.5 of them apart
    draft.figure("menorah", [body, light], x, y, 107 * step)
    draft.figure("flames", fire, x, y - 57 * step, 26.2 * step)
    for first, last in _dark(int(night)):
        draft.box("Not lit yet", out, x + (first + last) / 2 * 15.5 * step, y - 51.5 * step, ((last - first) * 15.5 + 11) * step, 17 * step)
    draft.words("Happy Hanukkah", words, 12.55, 3.0, 5.8, 3.0, name="Happy Hanukkah")
    if written:
        draft.line(HAPPY_HANUKKAH, written, 12.55, 3.0, 5.8, 1.7, name="Happy Hanukkah in Hebrew")
    for place, (left, high, lean) in enumerate(((10.9, 2.6, 9), (13.9, 2.1, 11))):
        draft.figure("dreidel", tops, left, 6.9, high, move=swing(-high / 2, lean, seconds=3.4 + place * 0.7, lead=place * 0.4))

