"""Reads MilkDrop presets (.milk files) and packs them for the engine."""

from dataclasses import dataclass, field
import re
import struct

from . import shaders
from .eel import EelError, Lanes, OneByOne, Program

FRAME, PIXEL, WAVE, POINT, SHAPE = range(5)
# What the engine sets anew for every point of the grid, of a wave, and for every copy of a shape. The first few differ between them.
MOTION = ("zoom", "zoomexp", "rot", "warp", "cx", "cy", "dx", "dy", "sx", "sy")
POINTS = {
    PIXEL: (("x", "y", "rad", "ang"), MOTION),
    POINT: (("sample", "value1", "value2", "x", "y"), ("r", "g", "b", "a")),
    SHAPE: (("instance",), ("x", "y", "rad", "ang", "r", "g", "b", "a", "r2", "g2", "b2", "a2", "border_r", "border_g", "border_b", "border_a",
                            "sides", "thick", "textured", "additive", "num_inst", "tex_ang", "tex_zoom",
                            *(f"q{i}" for i in range(1, 33)), *(f"t{i}" for i in range(1, 9)))),
}
FEW = 6  # copies of a shape that are not worth to be computed together
NUMBER = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)", re.I)
MOST_UNITS = 16  # waves, and shapes; MilkDrop 2 has four of each

# Our name: (name in the file, value if it is missing)
BASE = {
    "zoom": ("zoom", 1), "zoomexp": ("fzoomexponent", 1), "rot": ("rot", 0), "warp": ("warp", 1), "cx": ("cx", 0.5), "cy": ("cy", 0.5),
    "dx": ("dx", 0), "dy": ("dy", 0), "sx": ("sx", 1), "sy": ("sy", 1),
    "decay": ("fdecay", 0.98), "gamma": ("fgammaadj", 2), "echo_zoom": ("fvideoechozoom", 2), "echo_alpha": ("fvideoechoalpha", 0),
    "echo_orient": ("nvideoechoorientation", 0),
    "wave_a": ("fwavealpha", 0.8), "wave_r": ("wave_r", 1), "wave_g": ("wave_g", 1), "wave_b": ("wave_b", 1), "wave_x": ("wave_x", 0.5),
    "wave_y": ("wave_y", 0.5), "wave_mystery": ("fwaveparam", 0), "wave_mode": ("nwavemode", 0), "wave_usedots": ("bwavedots", 0),
    "wave_thick": ("bwavethick", 0), "wave_additive": ("badditivewaves", 0), "wave_brighten": ("bmaximizewavecolor", 1),
    "ob_size": ("ob_size", 0.01), "ob_r": ("ob_r", 0), "ob_g": ("ob_g", 0), "ob_b": ("ob_b", 0), "ob_a": ("ob_a", 0),
    "ib_size": ("ib_size", 0.01), "ib_r": ("ib_r", 0.25), "ib_g": ("ib_g", 0.25), "ib_b": ("ib_b", 0.25), "ib_a": ("ib_a", 0),
    "mv_x": ("nmotionvectorsx", 12), "mv_y": ("nmotionvectorsy", 9), "mv_dx": ("mv_dx", 0), "mv_dy": ("mv_dy", 0), "mv_l": ("mv_l", 0.9),
    "mv_r": ("mv_r", 1), "mv_g": ("mv_g", 1), "mv_b": ("mv_b", 1), "mv_a": ("mv_a", 0),
    "wrap": ("btexwrap", 1), "darken_center": ("bdarkencenter", 0), "brighten": ("bbrighten", 0), "darken": ("bdarken", 0),
    "solarize": ("bsolarize", 0), "invert": ("binvert", 0),
    "blur1_min": ("b1n", 0), "blur1_max": ("b1x", 1), "blur2_min": ("b2n", 0), "blur2_max": ("b2x", 1), "blur3_min": ("b3n", 0),
    "blur3_max": ("b3x", 1), "blur1_edge_darken": ("b1ed", 0.25),
    ".wave_scale": ("fwavescale", 1), ".wave_smoothing": ("fwavesmoothing", 0.75), ".wave_by_volume": ("bmodwavealphabyvolume", 0),
    ".wave_volume_low": ("fmodwavealphastart", 0.75), ".wave_volume_high": ("fmodwavealphaend", 0.95),
    ".warp_speed": ("fwarpanimspeed", 1), ".warp_scale": ("fwarpscale", 1), ".shade": ("fshader", 0),
}
WAVES = {
    "samples": ("samples", 512), "r": ("r", 1), "g": ("g", 1), "b": ("b", 1), "a": ("a", 1), "thick": ("bdrawthick", 0),
    "additive": ("badditive", 0), ".sep": ("sep", 0), ".scaling": ("scaling", 1), ".smoothing": ("smoothing", 0.5),
    ".spectrum": ("bspectrum", 0), ".dots": ("busedots", 0),
}
SHAPES = {
    "x": ("x", 0.5), "y": ("y", 0.5), "rad": ("rad", 0.1), "ang": ("ang", 0), "r": ("r", 1), "g": ("g", 0), "b": ("b", 0), "a": ("a", 1),
    "r2": ("r2", 0), "g2": ("g2", 1), "b2": ("b2", 0), "a2": ("a2", 0), "border_r": ("border_r", 1), "border_g": ("border_g", 1),
    "border_b": ("border_b", 1), "border_a": ("border_a", 0.1), "sides": ("sides", 4), "thick": ("thickoutline", 0),
    "textured": ("textured", 0), "additive": ("additive", 0), "num_inst": ("num_inst", 1), "tex_ang": ("tex_ang", 0),
    "tex_zoom": ("tex_zoom", 1),
}


def values(text):
    """The entries of a preset file. The first of several with the same name counts, as in MilkDrop."""
    found = {}
    for line in text.replace("\r", "\n").split("\n"):
        name, equals, value = line.partition("=")
        if equals:
            found.setdefault(name.strip().lower(), value)
    return found


def code(entries, name):
    """The numbered lines of one program, joined."""
    lines = []
    while (line := entries.get(f"{name}{len(lines) + 1}")) is not None:
        lines.append(line[1:] if line.startswith("`") else line)
    return "\n".join(lines)


def _numbers(entries, table, prefix=""):
    result = {}
    for name, (key, default) in table.items():
        match = NUMBER.match(entries.get(prefix + key, ""))
        result[name] = float(match.group(1)) if match else float(default)
    return result


def _enabled(entries, name):
    match = NUMBER.match(entries.get(name, ""))
    return match is not None and int(float(match.group(1))) != 0


@dataclass
class Preset:
    data: bytes                       # for ``preset_open``
    base: dict                        # the numbers from the file
    waves: int = 0
    shapes: int = 0
    mistakes: list = field(default_factory=list)  # parts of the code that make no sense and stay out, as in MilkDrop
    slow: list = field(default_factory=list)      # parts that the engine has to run point by point
    warp: shaders.Shader | None = None            # its own way to bend the last picture
    comp: shaders.Shader | None = None            # and to show the finished one


def _shader(entries, kind, picture):
    """A program of the preset for the graphics chip, which came with MilkDrop 2. None if it has none."""
    text = code(entries, f"{kind}_")

    def number(name, default):
        match = NUMBER.match(entries.get(name, ""))
        return float(match.group(1)) if match else default

    general = number("psversion", 2)
    if not text.strip() or number("milkdrop_preset_version", 200) < 200 or number(f"psversion_{kind}", general) < 1:
        return None
    return shaders.translate(text, kind, picture)


def translate(text, known, operations, picture=None):
    """Turn the text of a preset file into what the engine opens. For ``picture`` see shaders.py."""
    entries = values(text)
    if not entries.keys() & {"fdecay", "zoom", "per_frame_1", "nwavemode"}:
        raise EelError("this is not a preset")
    base = _numbers(entries, BASE)
    if "mv_a" not in entries:
        base["mv_a"] = float(_enabled(entries, "bmotionvectorson"))
    preset, units = Preset(b"", base), []

    def unit(kind, numbers, start, main):
        if kind in POINTS and not (kind == SHAPE and numbers["num_inst"] < FEW):
            changing, given = POINTS[kind]
            lanes = Lanes(known, operations, changing, changing + given)
            try:
                if kind == SHAPE and code(entries, start).strip():
                    raise OneByOne  # numbers from the start would be missing
                lanes.add("")
                lanes.add(code(entries, main))
                units.append(lanes.pack(kind, numbers))
                return
            except OneByOne:
                preset.slow.append(main)
            except EelError:
                pass  # is reported below
        program = Program(known, operations)
        for name in start, main:
            try:
                program.add(code(entries, name) if name else "")
            except EelError as error:
                preset.mistakes.append(f"{name}: {error}")
                program.steps = []
                program.parts.append([])
        units.append(program.pack(kind, numbers))

    unit(FRAME, base, "per_frame_init_", "per_frame_")
    if code(entries, "per_pixel_").strip():
        unit(PIXEL, {}, None, "per_pixel_")
    for i in range(MOST_UNITS):
        if _enabled(entries, f"shapecode_{i}_enabled"):
            preset.shapes += 1
            unit(SHAPE, _numbers(entries, SHAPES, f"shapecode_{i}_"), f"shape_{i}_init", f"shape_{i}_per_frame")
        if _enabled(entries, f"wavecode_{i}_enabled"):
            preset.waves += 1
            unit(WAVE, _numbers(entries, WAVES, f"wavecode_{i}_"), f"wave_{i}_init", f"wave_{i}_per_frame")
            unit(POINT, {}, None, f"wave_{i}_per_point")
    preset.warp, preset.comp = (_shader(entries, kind, picture) for kind in (shaders.WARP, shaders.COMP))
    preset.data = struct.pack("<2i", len(known), len(units)) + b"".join(units)
    return preset
