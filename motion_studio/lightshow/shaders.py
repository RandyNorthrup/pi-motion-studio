"""Translates the pixel shaders of MilkDrop 2 presets for the graphics chip of the Raspberry Pi.

They are written in HLSL, the shader language of DirectX 9. The Pi understands
GLSL ES 1.00, which has no implicit conversions, no rest of a division, no
matrices with unequal sides, and no volume textures. So the translator knows the
type of every expression and writes each conversion out.

A matrix of HLSL is kept with its rows in the columns of a GLSL matrix. Indexing
and construction then look the same in both, and only products change sides.
"""

from collections import defaultdict
from dataclasses import dataclass, field
import math
import re

from .eel import EelError

WARP, COMP = "warp", "comp"

# Where the numbers from the engine are in the uniform array k. See ``numbers`` in canvas.py.
K = ("rand_frame", "rand_preset", "clock", "sound", "sound_att", "blur_a", "blur_b", "blur_c", "texsize", "roam_cos", "roam_sin",
     "slow_roam_cos", "slow_roam_sin", *(f"q{c}" for c in "abcdefgh"), "hue0", "hue1", "hue2", "hue3")
_K = {name: f"k[{i}]" for i, name in enumerate(K)}
TURNS = tuple(f"rot_{kind}{i}" for kind in ("s", "d", "f", "vf", "uf", "rand") for i in range(1, 5))
NOISE = {"noise_lq": 256, "noise_lq_lite": 32, "noise_mq": 256, "noise_hq": 256}
VOLUMES = ("noisevol_lq", "noisevol_hq")
BLURS = ("blur1", "blur2", "blur3")
MOST_TEXTURES = 8
MOST_TURNS = 255            # of a loop, like in shader model 3
UNKNOWN_TURNS = 12          # guess for the cost of a loop when nobody can tell


class ShaderError(EelError):
    """The code makes no sense, or it wants something that is not possible here."""


# -- types ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Type:
    base: str               # float, int, bool, void or sampler
    size: int = 1           # numbers in a vector, or in a row of a matrix
    rows: int = 0           # of a matrix
    items: int = 0          # of an array

    @property
    def glsl(self):
        if self.rows:
            return f"mat{max(self.rows, self.size)}"
        if self.size == 1:
            return self.base
        return {"float": "vec", "int": "ivec", "bool": "bvec"}[self.base] + str(self.size)

    @property
    def count(self):
        return self.size * max(1, self.rows)

    def of(self, base):
        return Type(base, self.size, self.rows)


FLOAT, INT, BOOL, VOID, SAMPLER = Type("float"), Type("int"), Type("bool"), Type("void"), Type("sampler")


def vec(n):
    return Type("float", n)


@dataclass(eq=False)
class Var:
    text: str
    type: Type
    fixed: bool = False                 # nobody may assign to it
    value: object = None                # what it was set to last, if that is a plain number
    writes: list = field(default_factory=list)  # by how much each assignment moves it, or None
    depth: int = 0


@dataclass(eq=False)
class Ex:
    """An expression that is already translated."""

    text: str
    type: Type
    cost: float = 0
    value: object = None                # if it is a plain number
    var: Var | None = None              # if it is nothing but a variable
    place: bool = False                 # may stand on the left side of an assignment
    root: Var | None = None             # the variable that an assignment changes
    step: tuple | None = None           # (variable, number that is added to it)
    test: tuple | None = None           # (left, operator, right) of a comparison
    sampler: str = ""


@dataclass
class Function:
    text: str
    type: Type
    parameters: list                    # (type, how it is passed)
    cost: float


@dataclass(frozen=True)
class Shader:
    """A translated shader."""

    code: str
    textures: tuple                     # what belongs into the units t0, t1, ...
    turns: tuple                        # names of the rotations in the uniform array r
    cost: float                         # simple calculations for every point of the picture, roughly


# -- reading ----------------------------------------------------------------------------
_TOKEN = re.compile(r"""
    \s+ | (?P<number>0[xX][0-9a-fA-F]+[uUlL]* | (?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?[fFhHlLuU]*)
    | (?P<name>[A-Za-z_]\w*) | (?P<sign><<=|>>=|\+\+|--|&&|\|\||\#\#|<<|>>|[-+*/%<>=!&|^]=|[-+*/%<>=!&|^~?:;,.(){}\[\]\#]) | (?P<string>"[^"\n]*")
""", re.X)
_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)|//[^\n]*", re.S)


def tokens(text):
    result, at = [], 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None:
            raise ShaderError(f"unexpected {text[at]!r}")
        at = match.end()
        if match.lastgroup:
            result.append(match.group(match.lastgroup))
    return result


def _is_name(token):
    return token[0].isalpha() or token[0] == "_"


class Macros:
    """The part of the preprocessor that presets use."""

    def __init__(self):
        self.known = {}                 # name: (parameters or None, tokens)

    def run(self, text):
        """All tokens of the program, with macros replaced."""
        result, pending, conditions = [], [], []
        for line in _COMMENT.sub(" ", text).replace("\\\n", " ").split("\n"):
            match = re.match(r"\s*#\s*(\w+)\s*(.*)", line)
            if match is None:
                if all(conditions):
                    pending += tokens(line)
                continue
            word, rest = match.groups()
            if word in ("if", "ifdef", "ifndef"):
                conditions.append(all(conditions) and self._true(word, rest))
                if len(conditions) > 1 and not all(conditions[:-1]):
                    conditions[-1] = None   # neither this part nor its other parts count
            elif word in ("else", "elif"):
                if not conditions:
                    raise ShaderError(f"#{word} without #if")
                if conditions[-1] is not None:
                    conditions[-1] = (None if conditions[-1] else word == "else" or self._true("if", rest))
            elif word == "endif":
                if not conditions:
                    raise ShaderError("#endif without #if")
                conditions.pop()
            elif all(conditions) and word in ("define", "undef"):
                result += self.expand(pending)
                pending = []
                self._define(word, rest)
        return result + self.expand(pending)

    def _true(self, word, rest):
        if word != "if":
            return (rest.split()[0] in self.known) == (word == "ifdef") if rest.split() else False
        text = " ".join(token if not _is_name(token) else "0" for token in self.expand(tokens(rest)))
        if not re.fullmatch(r"[\d\s.+\-*/<>=!&|()]*", text):
            raise ShaderError("#if is too difficult")
        parser = Parser(tokens(text) or ["0"], COMP, None)
        return bool(parser.expression().value)

    def _define(self, word, rest):
        match = re.match(r"([A-Za-z_]\w*)(\(([^)]*)\))?\s*(.*)", rest)
        if match is None:
            raise ShaderError("#define without a name")
        name, call, parameters, body = match.groups()
        if word == "undef":
            self.known.pop(name, None)
        else:
            self.known[name] = [p.strip() for p in parameters.split(",") if p.strip()] if call else None, tokens(body)

    def expand(self, items, hidden=frozenset(), depth=0):
        if depth > 40:
            raise ShaderError("a macro never ends")
        result, i = [], 0
        while i < len(items):
            token = items[i]
            i += 1
            if token not in self.known or token in hidden:
                result.append(token)
                continue
            parameters, body = self.known[token]
            if parameters is not None:
                if i >= len(items) or items[i] != "(":
                    result.append(token)
                    continue
                arguments, i = self._arguments(items, i + 1)
                if len(arguments) != len(parameters) and not (not parameters and arguments == [[]]):
                    raise ShaderError(f"wrong number of values for {token}")
                values = {name: self.expand(value, hidden, depth + 1) for name, value in zip(parameters, arguments)}  # noqa: B905
                body = [part for word in body for part in values.get(word, (word,))]
            if "##" in body:
                body = self._glue(body)
            if len(result) + len(body) > 200_000:
                raise ShaderError("the program is too long")
            result += self.expand(body, hidden | {token}, depth + 1)
        return result

    @staticmethod
    def _arguments(items, i):
        arguments, level = [[]], 0
        while i < len(items):
            word = items[i]
            i += 1
            if word == ")" and level == 0:
                return arguments, i
            level += (word in "([{") - (word in ")]}")
            if word == "," and level == 0:
                arguments.append([])
            else:
                arguments[-1].append(word)
        raise ShaderError("a macro call has no end")

    @staticmethod
    def _glue(body):
        result = []
        for token in body:
            if len(result) > 1 and result[-1] == "##":
                result.pop()
                result[-1] += token
            else:
                result.append(token)
        return result


# -- what the language brings along ---------------------------------------------------------
def _numbers(name, text, *letters):
    return {part: Var(f"{text}.{letter}", FLOAT, True) for part, letter in zip(letters, "xyzw", strict=False)} | {name: Var(text, vec(4), True)}


def _known():
    known = {name: Var(_K[name], vec(4), True) for name in ("rand_frame", "rand_preset", "texsize", "roam_cos", "roam_sin", "slow_roam_cos", "slow_roam_sin")}
    known |= _numbers("_c2", _K["clock"], "time", "fps", "frame", "progress")
    known |= _numbers("_c3", _K["sound"], "bass", "mid", "treb", "vol")
    known |= _numbers("_c4", _K["sound_att"], "bass_att", "mid_att", "treb_att", "vol_att")
    known |= _numbers("_c5", _K["blur_a"])
    known |= _numbers("_c6", _K["blur_b"], "", "", "blur1_min", "blur1_max")
    known |= _numbers("_c13", _K["blur_c"], "blur2_min", "blur2_max", "blur3_min", "blur3_max")
    for i, c in enumerate("abcdefgh"):
        known |= _numbers(f"_q{c}", _K[f"q{c}"], *(f"q{i * 4 + j}" for j in range(1, 5)))
    known.pop("", None)
    known |= {"_c7": known["texsize"], "_c8": known["roam_cos"], "_c9": known["roam_sin"], "_c10": known["slow_roam_cos"], "_c11": known["slow_roam_sin"]}
    known["aspect"] = known["_c0"] = Var("vec4(1.0, 0.5625, 1.0, 1.7777778)", vec(4), True)
    mip = f"log2({_K['texsize']}.x)"
    known |= {name: Var(mip, FLOAT, True) for name in ("mip_x", "mip_y", "mip_avg")}
    known["mouse"] = Var("vec4(0.5, 0.5, 0.0, 0.0)", vec(4), True)      # of some later MilkDrops
    known["mip_xy"] = Var(f"vec2({mip})", vec(2), True)
    for name, value in ("M_PI", 3.14159265359), ("M_PI_2", 6.28318530718), ("M_INV_PI_2", 0.159154943091895):
        known[name] = Var(repr(value), FLOAT, True, value)
    return known


_KNOWN = _known()

# Local variables of the program that begin with a meaning. Text: how they are computed.
_GIVEN = {
    WARP: {
        "uv": (vec(2), "uv"), "uv_orig": (vec(2), "spot"), "_uv": (vec(4), "vec4(uv, spot)"),
        "rad": (FLOAT, "length((spot * 2.0 - 1.0) * vec2(1.0, 0.5625))"),
        "ang": (FLOAT, "atan((1.0 - spot.y * 2.0) * 0.5625, spot.x * 2.0 - 1.0)"),
        "_vDiffuse": (vec(4), "vec4(1.0)"),
    },
    COMP: {
        "uv": (vec(2), "uv"), "uv_orig": (vec(2), "uv"), "_uv": (vec(2), "uv"),
        "rad": (FLOAT, "length((uv * 2.0 - 1.0) * vec2(0.8715755, 0.4902612))"),
        "ang": (FLOAT, "around((uv.y * 2.0 - 1.0) * 0.5625, uv.x * 2.0 - 1.0)"),
        "hue_shader": (vec(3), f"mix(mix({_K['hue0']}, {_K['hue1']}, uv.x), mix({_K['hue2']}, {_K['hue3']}, uv.x), uv.y).rgb"),
    },
}
_GIVEN_COST = {"rad": 8, "ang": 30, "hue_shader": 27}

_TYPE = re.compile(r"(float|half|double|int|uint|bool|dword|fixed|min16float)([1-4])?(?:x([1-4]))?")
_BASE = {"int": "int", "uint": "int", "dword": "int", "bool": "bool"}
_QUALIFIERS = {"const", "static", "uniform", "extern", "shared", "volatile", "precise", "nointerpolation", "row_major", "column_major", "inline",
               "in", "out", "inout"}
_SAMPLERS = {"sampler", "sampler1D", "sampler2D", "sampler3D", "samplerCUBE", "texture", "texture2D", "texture3D", "Texture", "Texture2D"}
_LETTERS = {letter: i for letters in ("xyzw", "rgba") for i, letter in enumerate(letters)}

# HLSL name: (GLSL name, cost of a number). All values get the same shape.
_EACH = {
    "abs": ("abs", 0.5), "sin": ("sin", 8), "cos": ("cos", 8), "tan": ("tan", 18), "asin": ("asin", 14), "acos": ("acos", 14), "atan": ("atan", 16),
    "exp": ("exp", 3), "exp2": ("exp2", 2), "floor": ("floor", 1), "ceil": ("ceil", 2), "frac": ("fract", 1), "min": ("min", 1), "max": ("max", 1),
    "clamp": ("clamp", 2), "lerp": ("mix", 3), "step": ("step", 2), "smoothstep": ("smoothstep", 9), "sign": ("sign", 3), "radians": ("radians", 1),
    "degrees": ("degrees", 1), "atan2": ("atan", 25), "ddx": ("dFdx", 2), "ddy": ("dFdy", 2),
}
_COUNT = {"min": 2, "max": 2, "clamp": 3, "lerp": 3, "step": 2, "smoothstep": 3, "atan2": 2, "fmod": 2, "pow": 2}
_WHOLE = {"abs", "min", "max", "clamp", "sign"}      # stay whole numbers if all their values are
# HLSL name: text with {0}, {1} for the values, cost of a number
_FORMED = {
    "saturate": ("clamp({0}, 0.0, 1.0)", 1), "sqrt": ("sqrt(abs({0}))", 3), "rsqrt": ("inversesqrt(abs({0}))", 2), "log": ("log(abs({0}))", 3),
    "log2": ("log2(abs({0}))", 2), "log10": ("(log2(abs({0})) * 0.30103)", 3), "round": ("floor({0} + 0.5)", 2), "sinh": ("((exp({0}) - exp(-{0})) * 0.5)", 8),
    "cosh": ("((exp({0}) + exp(-{0})) * 0.5)", 8), "tanh": ("(1.0 - 2.0 / (exp(2.0 * {0}) + 1.0))", 7), "trunc": ("(sign({0}) * floor(abs({0})))", 5),
    "rcp": ("(1.0 / {0})", 1), "mad": ("({0} * {1} + {2})", 2), "fwidth": ("(abs(dFdx({0})) + abs(dFdy({0})))", 5), "ldexp": ("({0} * exp2({1}))", 3),
}
_FORMED_COUNT = {"mad": 3, "ldexp": 2}
_TYPES = ("float", "vec2", "vec3", "vec4")


def _for_each_type(text):
    return "\n".join(text.replace("T", name) for name in _TYPES)


_HELPERS = {
    "rest": _for_each_type("T rest(T a, T b) { T q = a / b; return (q - sign(q) * floor(abs(q))) * b; }"),
    "power2": _for_each_type("T power2(T a) { return a * a; }"),
    "power3": _for_each_type("T power3(T a) { return a * a * a; }"),
    "power4": _for_each_type("T power4(T a) { a *= a; return a * a; }"),
    "power5": _for_each_type("T power5(T a) { T b = a * a; return b * b * a; }"),
    "power6": _for_each_type("T power6(T a) { a *= a; return a * a * a; }"),
    "around": "float around(float y, float x) { float a = atan(y, x); return a < 0.0 ? a + 6.2831853 : a; }",
    # 32 slices, each with a border, in 8 columns of 4
    "volume": """vec4 volume(sampler2D t, vec3 p) {
  p = fract(p); float z = p.z * 32.0 - 0.5; float f = floor(z); vec2 n = mod(vec2(f, f + 1.0), 32.0); vec2 row = floor(n * 0.125);
  vec2 at = (p.xy * 32.0 + 1.0) * vec2(1.0 / 272.0, 1.0 / 136.0); vec4 place = vec4(n - row * 8.0, row) * vec4(0.125, 0.125, 0.25, 0.25);
  return mix(texture2D(t, at + place.xz), texture2D(t, at + place.yw), z - f);
}""",
    "flip2": "mat2 flip2(mat2 m) { return mat2(m[0][0], m[1][0], m[0][1], m[1][1]); }",
    "flip3": "mat3 flip3(mat3 m) { return mat3(m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]); }",
    "flip4": "mat4 flip4(mat4 m) { return mat4(m[0][0], m[1][0], m[2][0], m[3][0], m[0][1], m[1][1], m[2][1], m[3][1], "
             "m[0][2], m[1][2], m[2][2], m[3][2], m[0][3], m[1][3], m[2][3], m[3][3]); }",
    "cut": "void cut(float a) { if (a < 0.0) discard; }",
}


def _number(value, type_=FLOAT):
    """A plain number as GLSL."""
    if type_.base == "bool":
        return "true" if value else "false"
    if type_.base == "int":
        text = str(int(value))
    else:
        value = float(value)
        if not math.isfinite(value):
            raise ShaderError("a number is too large")
        text = f"{value:.9g}"
        if "e" in text:
            text = text if "." in text else text.replace("e", ".0e")
        elif "." not in text:
            text += ".0"
    return f"({text})" if text.startswith("-") else text


def _plain(value, type_, cost=0.0):
    return Ex(_number(value, type_), type_, cost, value)


# -- translating ----------------------------------------------------------------------------
class Parser:
    """Reads the tokens once and writes GLSL on the way. ``picture`` finds a texture by its name."""

    def __init__(self, items, kind, picture):
        self.items, self.at, self.kind, self.picture = items, 0, kind, picture
        self.scopes, self.functions = [{}], defaultdict(list)
        self.samplers, self.textures, self.turns, self.helpers, self.given = {}, [], [], set(), []
        self.first = []                 # assignments to global variables, at the beginning of the program
        self.globals, self.bodies = [], []
        self.names = defaultdict(int)
        self.returns = None             # result type of the present function
        self.depth = self.guards = 0
        self.derivatives = False

    # -- tokens
    @property
    def next(self):
        return self.items[self.at] if self.at < len(self.items) else ""

    def peek(self, ahead=1):
        return self.items[self.at + ahead] if self.at + ahead < len(self.items) else ""

    def take(self, word=None):
        found = self.next
        if word is not None and found != word or not found:
            raise ShaderError(f"expected {word or 'more'!r}, found {' '.join(self.items[self.at:self.at + 6]) or 'the end'!r}")
        self.at += 1
        return found

    def maybe(self, word):
        if self.next == word:
            self.at += 1
            return True
        return False

    # -- names
    def fresh(self, name):
        """A name that GLSL does not know and that nobody has used."""
        name = "x_" + name.replace("__", "_0_").strip("_")
        self.names[name] += 1
        return name if self.names[name] == 1 else f"{name}_v{self.names[name]}"

    def find(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        given = _GIVEN[self.kind].get(name)
        if given and self.returns is None:
            if name == "ang":
                self.helpers.add("around")
            var = Var(f"g_{name.strip('_')}", given[0])
            self.scopes[0][name] = var
            self.given.append((var, given[1], _GIVEN_COST.get(name, 0)))
            return var
        if name.startswith("texsize_"):
            return Var(self.texture_size(name[8:]), vec(4), True)
        if name in TURNS:
            if name not in self.turns:
                self.turns.append(name)
            return Var(f"r[{self.turns.index(name)}]", Type("float", 3, 4), True)
        return _KNOWN.get(name)

    def _copy(self, left):
        """Some programs change numbers that come from outside. That needs a variable of its own."""
        name = next((name for name, var in _KNOWN.items() if var is left.root and name[0] != "_"), None)
        if name is None:
            raise ShaderError(f"nothing can be assigned to {left.text}")
        var = Var(self.fresh(name), left.root.type)
        self.scopes[0][name] = var
        self.given.append((var, left.root.text, 0))
        return Ex(var.text + left.text[len(left.root.text):], left.type, left.cost, place=True, root=var, var=var if left.var else None)

    # -- textures
    def _texture(self, name):
        """Splits a sampler name into (the texture, "f" or "p" for the filter, "w" or "c" for the edge)."""
        name = self.samplers.get(name, name)
        name = name[8:] if name.lower().startswith("sampler_") else name
        way = ""
        if name[2:3] == "_" and {*name[:2].lower()} in ({"f", "w"}, {"f", "c"}, {"p", "w"}, {"p", "c"}):
            way, name = name[:2].lower(), name[3:]
        return name, "p" if "p" in way else "f", "c" if "c" in way else "w" if way or name not in BLURS else ""

    def unit(self, name):
        if name not in self.textures:
            if len(self.textures) == MOST_TEXTURES:
                raise ShaderError("too many textures")
            self.textures.append(name)
        return f"t{self.textures.index(name)}"

    def _stored(self, name):
        """(stored name, width, height) of a texture that is a file."""
        found = self.picture(name) if self.picture else None
        if found is None:
            raise ShaderError("a picture is missing")
        return found

    def texture_size(self, name):
        name = self._texture(name)[0]
        if name == "main":
            return _K["texsize"]
        if name in BLURS:
            part = _number(0.25 / 2 ** BLURS.index(name))
            return f"({_K['texsize']} * vec4(vec2({part}), vec2(1.0 / {part})))"
        if name in NOISE or name in VOLUMES:
            width = height = NOISE.get(name, 32)
        else:
            _, width, height = self._stored(name)
        return f"vec4({_number(width)}, {_number(height)}, {_number(1 / width)}, {_number(1 / height)})"

    def sample(self, sampler, at, more="", cost=0.0):
        """Look up a texture at an expression with two numbers."""
        name, way, edge = self._texture(sampler)
        if name in VOLUMES:
            raise ShaderError("a volume with two coordinates")
        place = self.fit(at, vec(2))
        size = self.texture_size(name) if way == "p" or edge == "c" else ""
        stored = name if name == "main" or name in BLURS or name in NOISE else self._stored(name)[0]
        text, cost = place.text, place.cost + 5 + cost
        if way == "p":
            text, cost = f"((floor({text} * {size}.xy) + 0.5) * {size}.zw)", cost + 6
        if edge == "c" and name not in BLURS:
            text, cost = f"clamp({text}, 0.5 * {size}.zw, 1.0 - 0.5 * {size}.zw)", cost + 4
        elif edge == "w" and name in BLURS:
            text, cost = f"fract({text})", cost + 2
        return Ex(f"texture2D({self.unit(stored)}, {text}{more})", vec(4), cost)

    # -- conversions
    def fit(self, ex, type_, *, cast=False):
        """The expression as another type. Vectors lose their last numbers, plain numbers spread out."""
        own = ex.type
        if own == type_:
            return ex
        if own.base in ("void", "sampler") or type_.base in ("void", "sampler") or own.items or type_.items:
            raise ShaderError("a value of the wrong kind")
        if ex.value is not None and type_.count == 1:
            value = ex.value
            return _plain(value if type_.base == "float" else int(value) if type_.base == "int" else bool(value), type_)
        if type_.rows:
            if own.count == 1:
                n = max(type_.rows, type_.size)
                one = self.fit(ex, FLOAT)
                if n * n == type_.count:
                    return Ex(f"{type_.glsl}({', '.join([f'vec{n}({one.text})'] * n)})", type_, ex.cost)
            if (own.size, type_.rows, type_.size, own.rows) == (4, 2, 2, 0) and cast:
                return Ex(f"mat2({self.fit(ex, vec(4)).text})", type_, ex.cost)
            if own.rows >= type_.rows and own.size >= type_.size:
                n, m = max(type_.rows, type_.size), max(own.rows, own.size)
                if n == m:
                    return Ex(ex.text, type_, ex.cost)
                part = "xyzw"[:n]
                return Ex(f"{type_.glsl}({', '.join(f'{ex.text}[{i}].{part}' for i in range(n))})", type_, ex.cost)
            raise ShaderError(f"no {type_.glsl} from {own.glsl}")
        if own.rows:
            if own.count == type_.count and cast:
                return Ex(f"{type_.glsl}({', '.join(f'{ex.text}[{i}]' for i in range(own.rows))})", type_, ex.cost)
            if type_.count == 1:
                return self.fit(Ex(f"{ex.text}[0][0]", FLOAT, ex.cost), type_)
            raise ShaderError(f"no {type_.glsl} from {own.glsl}")
        if own.size == 1:
            one = ex if ex.value is None else _plain(ex.value, type_.of(type_.base) if type_.size == 1 else Type(type_.base))
            return Ex(f"{type_.glsl}({one.text})", type_, ex.cost)
        if own.size < type_.size:
            raise ShaderError(f"no {type_.glsl} from {own.glsl}")
        text = ex.text if own.size == type_.size else f"{ex.text}.{'xyzw'[:type_.size]}"
        return Ex(text if own.base == type_.base else f"{type_.glsl}({text})", type_, ex.cost)

    @staticmethod
    def shape(*types, base=None):
        """The type that values take before an operation joins them."""
        base = base or ("float" if any(t.base == "float" for t in types) else "int")
        matrices = [t for t in types if t.rows]
        if matrices:
            return Type(base, min(t.size for t in matrices), min(t.rows for t in matrices))
        return Type(base, min((t.size for t in types if t.size > 1), default=1))

    # -- expressions
    def expression(self):
        left = self.assignment()
        while self.maybe(","):
            right = self.assignment()
            left = Ex(f"({left.text}, {right.text})", right.type, left.cost + right.cost)
        return left

    def assignment(self):
        left = self.choice()
        op = self.next
        if op not in ("=", "+=", "-=", "*=", "/=", "%="):
            return left
        self.take()
        right = self.assignment()
        return self.assign(left, op, right)

    def assign(self, left, op, right):
        if left.root is None or not left.place and not left.root.fixed:
            raise ShaderError(f"nothing can be assigned to {left.text}")
        if left.root.fixed:
            left = self._copy(left)
        var, step, value = left.root, None, None
        if left.var is var and right.value is not None and op in ("+=", "-="):
            step = right.value if op == "+=" else -right.value
        elif left.var is var and op == "=":
            value = right.value
            if right.step and right.step[0] is var:
                step = right.step[1]
        var.writes.append(step)
        var.value = value if self.depth == var.depth else None
        type_, cost = left.type, left.cost + right.cost
        if op != "=":
            native = type_.base == "float" and op != "%=" and not (type_.rows and op != "+=" and op != "-=" and right.type.count > 1)
            if not native:
                right, op = self.arithmetic(op[0], left, right), "="
            else:
                cost += type_.count * (2 if op == "/=" else 1)
                if right.type.count == 1:
                    return Ex(f"{left.text} {op} {self.fit(right, FLOAT).text}", type_, cost)
        return Ex(f"{left.text} {op} {self.fit(right, type_).text}", type_, cost)

    def choice(self):
        test = self.binary(0)
        if not self.maybe("?"):
            return test
        one = self.assignment()
        self.take(":")
        two = self.assignment()
        cost = test.cost + one.cost + two.cost
        type_ = one.type if one.type == two.type else self.shape(one.type, two.type)
        if test.type.count > 1 and not test.type.rows:
            type_ = self.shape(test.type, *(t for t in (type_,) if t.size > 1), base=type_.base)
            as_float = type_.of("float")
            weight = self.fit(self.fit(test, Type("bool", type_.size)), as_float)
            mixed = Ex(f"mix({self.fit(two, as_float).text}, {self.fit(one, as_float).text}, {weight.text})", as_float, cost + type_.count * 2)
            return self.fit(mixed, type_)
        return Ex(f"({self.fit(test, BOOL).text} ? {self.fit(one, type_).text} : {self.fit(two, type_).text})", type_, cost + type_.count)

    _LEVELS = (("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", ">", "<=", ">="), ("<<", ">>"), ("+", "-"), ("*", "/", "%"))

    def binary(self, level):
        if level == len(self._LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.next in self._LEVELS[level]:
            op = self.take()
            right = self.binary(level + 1)
            if op in ("||", "&&"):
                left = self.logic(op, left, right)
            elif op in ("==", "!=", "<", ">", "<=", ">="):
                left = self.compare(op, left, right)
            elif op in ("+", "-", "*", "/", "%"):
                left = self.arithmetic(op, left, right)
            else:
                raise ShaderError(f"{op} needs a better graphics chip")
        return left

    def logic(self, op, left, right):
        type_ = self.shape(left.type, right.type, base="bool")
        cost = left.cost + right.cost + type_.count
        if type_.count == 1:
            a, b = self.fit(left, BOOL), self.fit(right, BOOL)
            value = None
            if a.value is not None and b.value is not None:
                value = a.value or b.value if op == "||" else a.value and b.value
            return Ex(f"({a.text} {op} {b.text})", BOOL, cost, value)
        a, b = (self.fit(self.fit(ex, Type("bool", type_.size) if ex.type.size > 1 else BOOL), vec(type_.size)) for ex in (left, right))
        return Ex(f"notEqual({a.text} {'+' if op == '||' else '*'} {b.text}, {vec(type_.size).glsl}(0.0))", type_, cost + type_.count)

    def compare(self, op, left, right):
        type_ = self.shape(left.type, right.type)
        cost, test = left.cost + right.cost + type_.count, (left, op, right)
        if type_.rows:
            raise ShaderError("matrices are compared")
        a, b = self.fit(left, type_), self.fit(right, type_)
        if type_.size == 1:
            value = None
            if a.value is not None and b.value is not None:
                value = {"==": a.value == b.value, "!=": a.value != b.value, "<": a.value < b.value, ">": a.value > b.value,
                         "<=": a.value <= b.value, ">=": a.value >= b.value}[op]
            return Ex(f"({a.text} {op} {b.text})", BOOL, cost, value, test=test)
        name = {"==": "equal", "!=": "notEqual", "<": "lessThan", ">": "greaterThan", "<=": "lessThanEqual", ">=": "greaterThanEqual"}[op]
        return Ex(f"{name}({a.text}, {b.text})", Type("bool", type_.size), cost)

    def arithmetic(self, op, left, right):
        type_ = self.shape(left.type, right.type)
        cost = left.cost + right.cost + type_.count * (2 if op == "/" else 1)
        if left.value is not None and right.value is not None:
            return self._calculate(op, left.value, right.value, type_)
        # A plain number goes together with every type.
        a, b = (self.fit(ex, Type(type_.base) if ex.type.count == 1 and (op in "*/" or not type_.rows) else type_) for ex in (left, right))
        if op == "%":
            a, b = self.fit(left, type_), self.fit(right, type_)
            if type_.base == "int":
                return Ex(f"({a.text} - {b.text} * ({a.text} / {b.text}))", type_, cost + 6 * type_.count)
            self.helpers.add("rest")
            return Ex(f"rest({a.text}, {b.text})", type_, cost + 6 * type_.count)
        if op in "*/" and a.type.rows and b.type.rows:
            if op == "/":
                raise ShaderError("a matrix is divided")
            return Ex(f"matrixCompMult({a.text}, {b.text})", type_, cost)
        step = None
        if op in "+-" and left.var and right.value is not None:
            step = left.var, right.value if op == "+" else -right.value
        elif op == "+" and right.var and left.value is not None:
            step = right.var, left.value
        return Ex(f"({a.text} {op} {b.text})", type_, cost, step=step)

    @staticmethod
    def _calculate(op, a, b, type_):
        if type_.base == "int":
            a, b = int(a), int(b)
        if op in "/%" and b == 0:
            if type_.base == "int":
                raise ShaderError("a number is divided by nothing")
            return Ex(f"({_number(a)} / 0.0)", type_)
        if op == "/":
            value = a / b if type_.base == "float" else int(a / b)
        elif op == "%":
            value = math.fmod(a, b)
        else:
            value = a + b if op == "+" else a - b if op == "-" else a * b
        return _plain(int(value) if type_.base == "int" else value, type_)

    def unary(self):
        op = self.next
        if op == "(" and self.peek(2) == ")" and (type_ := self.type_name(self.peek())) is not None:
            self.at += 3
            return self.fit(self.unary(), type_, cast=True)
        if op in ("-", "+", "!"):
            self.take()
            ex = self.unary()
            if op == "!":
                if ex.type.size > 1:
                    return Ex(f"not({self.fit(ex, Type('bool', ex.type.size)).text})", Type("bool", ex.type.size), ex.cost + ex.type.count)
                ex = self.fit(ex, BOOL)
                return Ex(f"(!{ex.text})", BOOL, ex.cost + 1, None if ex.value is None else not ex.value)
            if ex.type.base == "bool":
                ex = self.fit(ex, ex.type.of("int"))
            if op == "+":
                return Ex(ex.text, ex.type, ex.cost, ex.value)
            if ex.type.base == "sampler":
                raise ShaderError("a value of the wrong kind")
            return _plain(-ex.value, ex.type) if ex.value is not None else Ex(f"(-{ex.text})", ex.type, ex.cost + ex.type.count * 0.5)
        if op in ("++", "--"):
            self.take()
            return self.count(self.unary(), op, True)
        if op == "~":
            raise ShaderError("~ needs a better graphics chip")
        return self.postfix(self.primary())

    def count(self, ex, op, before):
        if not ex.place or ex.root is None or ex.root.fixed or ex.type.base == "bool":
            raise ShaderError(f"{ex.text} cannot be counted")
        ex.root.writes.append((1 if op == "++" else -1) if ex.var else None)
        ex.root.value = None
        return Ex(f"{op}{ex.text}" if before else f"{ex.text}{op}", ex.type, ex.cost + ex.type.count)

    def postfix(self, ex):
        while True:
            if self.next == ".":
                self.take()
                ex = self.part(ex, self.take())
            elif self.next == "[":
                self.take()
                index = self.expression()
                self.take("]")
                ex = self.element(ex, index)
            elif self.next in ("++", "--"):
                ex = self.count(ex, self.take(), False)
            else:
                return ex

    def element(self, ex, index):
        own, cost = ex.type, ex.cost + index.cost
        index = self.fit(index, INT)
        if own.items:
            type_, most = Type(own.base, own.size, own.rows), own.items
        elif own.rows:
            type_, most = vec(own.size), own.rows
        elif own.size > 1:
            type_, most = Type(own.base), own.size
        else:
            raise ShaderError("a number has no parts")
        if index.value is not None and not 0 <= index.value < most:
            raise ShaderError("there is no such part")
        text = f"{ex.text}[{index.text}]"
        if own.rows > own.size and not own.items or own.rows and own.size < own.rows:
            text += "." + "xyzw"[:own.size]
        return Ex(text, type_, cost + (0 if index.value is not None else 2), place=ex.place, root=ex.root)

    def part(self, ex, name):
        own = ex.type
        if own.items or own.base in ("void", "sampler"):
            raise ShaderError(f"no .{name} here")
        if own.rows:
            places = re.fullmatch(r"(?:_m([0-3])([0-3]))+|(?:_([1-4])([1-4]))+", name)
            if places is None:
                raise ShaderError(f"no .{name} in a matrix")
            found = re.findall(r"_m(\d)(\d)", name) or [(int(a) - 1, int(b) - 1) for a, b in re.findall(r"_(\d)(\d)", name)]
            texts = [f"{ex.text}[{int(a)}][{int(b)}]" for a, b in found]
            if len(texts) == 1:
                return Ex(texts[0], FLOAT, ex.cost, place=ex.place, root=ex.root)
            return Ex(f"vec{len(texts)}({', '.join(texts)})", vec(len(texts)), ex.cost)
        try:
            letters = [_LETTERS[letter] for letter in name]
        except KeyError:
            raise ShaderError(f"no .{name} here") from None
        if not 1 <= len(letters) <= 4 or max(letters) >= own.size:
            raise ShaderError(f"no .{name} in {own.glsl}")
        type_, place = Type(own.base, len(letters)), ex.place and len(set(letters)) == len(letters)
        if own.size == 1:
            text = ex.text if type_.size == 1 else f"{type_.glsl}({ex.text})"
            return Ex(text, type_, ex.cost, place=place, root=ex.root, var=ex.var if type_.size == 1 else None)
        text = "".join("xyzw"[i] for i in letters)
        if letters == list(range(own.size)):
            return Ex(ex.text, type_, ex.cost, place=place, root=ex.root)
        return Ex(f"{ex.text}.{text}", type_, ex.cost, place=place, root=ex.root)

    def primary(self):
        word = self.take()
        if word == "(":
            ex = self.expression()
            self.take(")")
            return Ex(ex.text if ex.text.startswith("(") and ex.text.endswith(")") and ex.value is None and not ex.place else ex.text if ex.place else f"({ex.text})",
                      ex.type, ex.cost, ex.value, ex.var, ex.place, ex.root, ex.step, ex.test, ex.sampler)
        if word[0].isdigit() or word[0] == "." and len(word) > 1:
            return self.number(word)
        if not _is_name(word):
            raise ShaderError(f"unexpected {word!r}")
        if word in ("true", "false"):
            return _plain(word == "true", BOOL)
        if self.next == "(":
            type_ = self.type_name(word)
            self.take()
            arguments = []
            while not self.maybe(")"):
                arguments.append(self.assignment())
                if self.next != ")":
                    self.take(",")
            return self.construct(type_, arguments) if type_ else self.call(word, arguments)
        var = self.find(word)
        if var is not None:
            value = var.value if var.fixed else None
            return Ex(var.text, var.type, 0, value, var=var, place=not var.fixed, root=var)
        if word in self.samplers or word.lower().startswith("sampler_"):
            return Ex(word, SAMPLER, sampler=word)
        raise ShaderError(f"nobody knows {word}")

    @staticmethod
    def number(word):
        if word[:2].lower() == "0x":
            return _plain(int(word.rstrip("uUlL"), 16), INT)
        text = word.rstrip("fFhHlLuU")
        if text.isdigit() and word[-1] not in "fFhH":
            return _plain(int(text), INT)
        return _plain(float(text), FLOAT)

    def construct(self, type_, arguments):
        """float3(a, b, c) and its relatives."""
        cost = sum(ex.cost for ex in arguments)
        if len(arguments) == 1:
            return self.fit(arguments[0], type_, cast=True)
        total = sum(ex.type.count for ex in arguments)
        if any(ex.type.rows or ex.type.items or ex.type.base in ("void", "sampler") for ex in arguments) or total != type_.count:
            raise ShaderError(f"wrong number of values for {type_.glsl}")
        values = [self.fit(ex, Type("float" if type_.rows else type_.base, ex.type.size)).text for ex in arguments]
        n = max(type_.rows, type_.size)
        if not type_.rows or type_.rows == type_.size:
            return Ex(f"{type_.glsl}({', '.join(values)})", type_, cost)
        # A matrix with unequal sides lives in a larger one.
        rows, row, filled = [], [], 0
        for ex, text in zip(arguments, values, strict=True):
            row.append(text)
            filled += ex.type.size
            if filled > type_.size:
                raise ShaderError("a matrix is put together strangely")
            if filled == type_.size:
                rows.append(f"vec{n}({', '.join(row + ['0.0'] * (n - filled))})")
                row, filled = [], 0
        rows += [f"vec{n}(0.0)"] * (n - len(rows))
        return Ex(f"mat{n}({', '.join(rows)})", type_, cost)

    # -- functions
    def call(self, name, arguments):
        if name in self.functions:
            return self._own(name, arguments)
        cost = sum(ex.cost for ex in arguments)
        special = getattr(self, f"_call_{name.lower()}", None)
        if special is not None:
            try:
                return special(*arguments)
            except TypeError as error:
                raise ShaderError(f"wrong number of values for {name}") from error
        if name in _EACH:
            glsl, price = _EACH[name]
            self._need(name, arguments, _COUNT.get(name, 1))
            type_ = self.shape(*(ex.type for ex in arguments), base="float")
            if type_.rows:
                raise ShaderError(f"{name} of a matrix")
            self.derivatives |= glsl.startswith("dF")
            result = Ex(f"{glsl}({', '.join(self.fit(ex, type_).text for ex in arguments)})", type_, cost + price * type_.count)
            whole = name in _WHOLE and all(ex.type.base == "int" for ex in arguments)
            return self.fit(result, type_.of("int")) if whole else result
        if name in _FORMED:
            form, price = _FORMED[name]
            self._need(name, arguments, _FORMED_COUNT.get(name, 1))
            type_ = self.shape(*(ex.type for ex in arguments), base="float")
            if type_.rows:
                raise ShaderError(f"{name} of a matrix")
            self.derivatives |= "dF" in form
            return Ex(form.format(*(self.fit(ex, type_).text for ex in arguments)), type_, cost + price * type_.count)
        raise ShaderError(f"nobody knows {name}()")

    @staticmethod
    def _need(name, arguments, count):
        if len(arguments) != count:
            raise ShaderError(f"wrong number of values for {name}")

    def _own(self, name, arguments):
        """Call a function of the preset."""
        best = None
        for function in self.functions[name]:
            if len(function.parameters) != len(arguments):
                continue
            misfit = sum((have.type != want) + 3 * (have.type.count != want.count) for have, (want, _) in zip(arguments, function.parameters, strict=True))
            if best is None or misfit < best[0]:
                best = misfit, function
        if best is None:
            raise ShaderError(f"wrong number of values for {name}")
        function, texts = best[1], []
        for ex, (type_, way) in zip(arguments, function.parameters, strict=True):
            if way != "in":
                if not ex.place or ex.root is None or ex.type != type_ or ex.root.fixed:
                    raise ShaderError(f"{name} cannot give a result to {ex.text}")
                ex.root.writes.append(None)
                ex.root.value = None
            texts.append(self.fit(ex, type_).text)
        return Ex(f"{function.text}({', '.join(texts)})", function.type, sum(ex.cost for ex in arguments) + function.cost)

    def _vectors(self, *arguments):
        """The same shape for all, at least with one number."""
        type_ = self.shape(*(ex.type for ex in arguments), base="float")
        if type_.rows:
            raise ShaderError("a matrix instead of a vector")
        return type_, [self.fit(ex, type_) for ex in arguments], sum(ex.cost for ex in arguments)

    def _together(self, name, arguments, price, one=True):
        type_, fitted, cost = self._vectors(*arguments)
        return Ex(f"{name}({', '.join(ex.text for ex in fitted)})", FLOAT if one else type_, cost + price * type_.count)

    def _call_dot(self, a, b):
        return self._together("dot", (a, b), 2)

    def _call_length(self, a):
        return self._together("length", (a,), 3)

    def _call_distance(self, a, b):
        return self._together("distance", (a, b), 4)

    def _call_normalize(self, a):
        return self._together("normalize", (a,), 4, False)

    def _call_reflect(self, a, b):
        return self._together("reflect", (a, b), 5, False)

    def _call_faceforward(self, a, b, c):
        return self._together("faceforward", (a, b, c), 4, False)

    def _call_refract(self, a, b, eta):
        type_, (a, b), cost = self._vectors(a, b)
        return Ex(f"refract({a.text}, {b.text}, {self.fit(eta, FLOAT).text})", type_, cost + eta.cost + 9 * type_.count)

    def _call_cross(self, a, b):
        return Ex(f"cross({self.fit(a, vec(3)).text}, {self.fit(b, vec(3)).text})", vec(3), a.cost + b.cost + 9)

    def _call_pow(self, a, b):
        type_, (a, b_), cost = self._vectors(a, b)
        if b.value in (1, 2, 3, 4, 5, 6):
            # The chip has no power of negative numbers, but these are products.
            n = int(b.value)
            if n == 1:
                return a
            self.helpers.add(f"power{n}")
            return Ex(f"power{n}({a.text})", type_, cost + 2 * type_.count)
        if b.value == 0.5:
            return Ex(f"sqrt(abs({a.text}))", type_, cost + 3 * type_.count)
        return Ex(f"pow(abs({a.text}), {b_.text})", type_, cost + 5 * type_.count)

    def _call_fmod(self, a, b):
        return self.arithmetic("%", self.fit(a, a.type.of("float")), self.fit(b, b.type.of("float")))

    def _call_any(self, a):
        return self._bools("any", a)

    def _call_all(self, a):
        return self._bools("all", a)

    def _bools(self, name, a):
        if a.type.size == 1:
            return self.fit(a, BOOL)
        return Ex(f"{name}({self.fit(a, Type('bool', a.type.size)).text})", BOOL, a.cost + a.type.count)

    def _call_isnan(self, a):
        return Ex(f"({self.fit(a, FLOAT).text} != {self.fit(a, FLOAT).text})", BOOL, a.cost + 1)

    def _call_clip(self, a):
        self.helpers.add("cut")
        a = self.fit(a, a.type.of("float"))
        least = a.text
        if a.type.size > 1:
            least = f"min({a.text}.x, {a.text}.y)"
            for letter in "zw"[:a.type.size - 2]:
                least = f"min({least}, {a.text}.{letter})"
        return Ex(f"cut({least})", VOID, a.cost + a.type.count)

    def _gives(self, ex, type_):
        """An argument that receives a result."""
        if not ex.place or ex.root is None or ex.root.fixed or ex.type != type_:
            raise ShaderError(f"{ex.text} cannot receive a result")
        ex.root.writes.append(None)
        ex.root.value = None
        return ex.text

    def _call_sincos(self, a, sine, cosine):
        a = self.fit(a, a.type.of("float"))
        one, two = self._gives(sine, sine.type), self._gives(cosine, cosine.type)
        parts = [Ex(f"{name}({a.text})", a.type) for name in ("sin", "cos")]
        return Ex(f"({one} = {self.fit(parts[0], sine.type).text}, {two} = {self.fit(parts[1], cosine.type).text})", cosine.type, a.cost + 16 * a.type.count)

    def _call_modf(self, a, whole):
        a = self.fit(a, a.type.of("float"))
        text = self._gives(whole, whole.type)
        cut = self.fit(Ex(f"(sign({a.text}) * floor(abs({a.text})))", a.type), whole.type)
        return Ex(f"({a.text} - ({text} = {cut.text}))" if whole.type == a.type else f"({a.text} - {a.type.glsl}({text} = {cut.text}))",
                  a.type, a.cost * 3 + 6 * a.type.count)

    def _call_mul(self, a, b):
        cost = a.cost + b.cost
        if a.type.count == 1 or b.type.count == 1:
            return self.arithmetic("*", a, b)
        if not a.type.rows and not b.type.rows:
            return self._call_dot(a, b)
        n = max(max(ex.type.rows, ex.type.size) for ex in (a, b) if ex.type.rows)
        if a.type.rows and b.type.rows:
            if max(a.type.rows, a.type.size) != max(b.type.rows, b.type.size) or a.type.size != b.type.rows:
                raise ShaderError("matrices that do not go together")
            return Ex(f"({b.text} * {a.text})", Type("float", b.type.size, a.type.rows), cost + 2 * n * n * n)
        matrix, vector = (a, b) if a.type.rows else (b, a)
        side = matrix.type.size if matrix is a else matrix.type.rows
        result = matrix.type.rows if matrix is a else matrix.type.size
        vector = self.fit(vector, vec(min(side, vector.type.size)))
        have = vector.type.size
        full = vector.text if have == n else f"vec{n}({', '.join([vector.text, *['0.0'] * (n - have)])})"
        product = f"({full} * {matrix.text})" if matrix is a else f"({matrix.text} * {full})"
        return self.fit(Ex(product, vec(n), cost + 2 * have * result), vec(result))

    def _call_transpose(self, a):
        n = max(a.type.rows, a.type.size)
        if not a.type.rows:
            raise ShaderError("only a matrix can be transposed")
        self.helpers.add(f"flip{n}")
        return Ex(f"flip{n}({a.text})", Type("float", a.type.rows, a.type.size), a.cost)

    def _call_determinant(self, a):
        if (a.type.rows, a.type.size) == (2, 2):
            return Ex(f"({a.text}[0][0] * {a.text}[1][1] - {a.text}[0][1] * {a.text}[1][0])", FLOAT, a.cost * 4 + 3)
        if (a.type.rows, a.type.size) == (3, 3):
            return Ex(f"dot({a.text}[0], cross({a.text}[1], {a.text}[2]))", FLOAT, a.cost * 3 + 14)
        raise ShaderError("the determinant of a large matrix")

    # -- functions that look at textures
    def _name(self, ex):
        if ex.type.base != "sampler":
            raise ShaderError("a texture is missing")
        return ex.sampler

    def _call_tex2d(self, sampler, at, *slopes):
        if len(slopes) not in (0, 2):
            raise ShaderError("wrong number of values for tex2D")
        if self._texture(self._name(sampler))[0] in VOLUMES:
            return self._call_tex3d(sampler, at)
        return self.sample(self._name(sampler), at)

    def _call_tex2dlod(self, sampler, at):
        return self.sample(self._name(sampler), at)

    def _call_tex2dgrad(self, sampler, at, _x, _y):
        return self.sample(self._name(sampler), at)

    def _call_tex2dbias(self, sampler, at):
        return self.sample(self._name(sampler), at, f", {self.fit(at, vec(4)).text}.w", at.cost)

    def _call_tex2dproj(self, sampler, at):
        at = self.fit(at, vec(4))
        return self.sample(self._name(sampler), Ex(f"({at.text}.xy / {at.text}.w)", vec(2), at.cost * 2 + 3))

    def _call_tex3d(self, sampler, at, *slopes):
        name = self._texture(self._name(sampler))[0]
        if name not in VOLUMES or len(slopes) not in (0, 2):
            raise ShaderError("a flat texture with three coordinates")
        self.helpers.add("volume")
        at = self.fit(at, vec(3))
        return Ex(f"volume({self.unit(name)}, {at.text})", vec(4), at.cost + 45)

    def _call_tex3dlod(self, sampler, at):
        return self._call_tex3d(sampler, at)

    def _call_tex3dbias(self, sampler, at):
        return self._call_tex3d(sampler, at)

    def _call_getmain(self, at):
        return self.fit(self.sample("main", at), vec(3))

    _call_getpixel = _call_getmain

    def _blur(self, i, at):
        name, scale, start = (("blur_a", "x", "y"), ("blur_a", "z", "w"), ("blur_b", "x", "y"))[i]
        got = self.fit(self.sample(BLURS[i], at), vec(3))
        return Ex(f"({got.text} * {_K[name]}.{scale} + {_K[name]}.{start})", vec(3), got.cost + 6)

    def _call_getblur1(self, at):
        return self._blur(0, at)

    def _call_getblur2(self, at):
        return self._blur(1, at)

    def _call_getblur3(self, at):
        return self._blur(2, at)

    def _call_lum(self, a):
        a, weights = (self.fit(a, vec(3)), "vec3(0.32, 0.49, 0.29)") if a.type.size != 2 else (self.fit(a, vec(2)), "vec2(0.32, 0.49)")
        return Ex(f"dot({a.text}, {weights})", FLOAT, a.cost + 6)

    # -- types and declarations
    @staticmethod
    def type_name(word):
        if word == "void":
            return VOID
        if word in _SAMPLERS:
            return SAMPLER
        match = _TYPE.fullmatch(word)
        if match is None:
            return {"vector": vec(4), "matrix": Type("float", 4, 4)}.get(word)
        base, a, b = match.groups()
        base = _BASE.get(base, "float")
        if b is None:
            return Type(base, int(a or 1))
        a, b = int(a), int(b)
        if min(a, b) == 1:
            return Type(base, max(a, b))
        return Type("float", b, a)

    def at_declaration(self):
        """Whether a type comes next, behind any number of qualifiers."""
        i = self.at
        while i < len(self.items) and self.items[i] in _QUALIFIERS:
            i += 1
        return i > self.at or i < len(self.items) and self.type_name(self.items[i]) is not None and self.items[i + 1:i + 2] != ["("]

    def qualifiers(self):
        found = set()
        while self.next in _QUALIFIERS:
            found.add(self.take())
        return found

    def type(self):
        word = self.take()
        type_ = self.type_name(word)
        if type_ is None:
            raise ShaderError(f"{word} is not a type")
        if self.next == "<" and word in ("vector", "matrix"):
            self.take()
            parts = []
            while not self.maybe(">"):
                parts.append(self.take())
            type_ = self.type_name(parts[0] + "x".join(part for part in parts[1:] if part != ","))
            if type_ is None:
                raise ShaderError("a strange type")
        return type_

    def semantic(self):
        if self.maybe(":"):
            self.take()
            if self.maybe("("):
                while self.take() != ")":
                    pass

    def _skip(self, first, last):
        level = 0
        while True:
            word = self.take()
            level += (word == first) - (word == last)
            if level == 0:
                return

    def declarations(self, everywhere=False):
        """One or more variables. Returns GLSL statements and their cost."""
        qualifiers, type_ = self.qualifiers(), self.type()
        lines, cost = [], 0
        while True:
            name = self.take()
            if not _is_name(name):
                raise ShaderError(f"{name!r} is not a name")
            if type_ == SAMPLER:
                self._sampler(name)
            else:
                texts, price = self._variable(name, type_, "const" in qualifiers, everywhere)
                lines += texts
                cost += price
            if not self.maybe(","):
                break
        self.take(";")
        return lines, cost

    def _sampler(self, name):
        self.semantic()
        if self.next == "<":
            self._skip("<", ">")
        self.samplers[name] = name
        if self.maybe("="):
            if self.next == "sampler_state":
                self.take()
                self._skip("{", "}")
            else:
                other = self.take()
                self.samplers[name] = self.samplers.get(other, other)

    def _variable(self, name, type_, fixed, everywhere):
        items = 0
        if self.maybe("["):
            if self.next != "]":
                size = self.fit(self.expression(), INT)
                if size.value is None or not 0 < size.value <= 256:
                    raise ShaderError("an array without a size")
                items = size.value
            else:
                items = -1
            self.take("]")
        self.semantic()
        values, cost = [], 0
        if self.maybe("="):
            values = self._values() if self.next == "{" else [self.assignment()]
            cost = sum(ex.cost for ex in values)
        if items:
            step = type_.count
            total = sum(ex.type.count for ex in values)
            items = total // step if items < 0 else items
            if items <= 0 or values and total != items * step:
                raise ShaderError("an array with a wrong number of values")
        elif len(values) > 1:
            values = [self.construct(type_, values)]
        var = Var(self.fresh(name), Type(type_.base, type_.size, type_.rows, items), depth=self.depth)
        lines = []
        if items:
            head = [f"{type_.glsl} {var.text}[{items}];"]
            for i in range(items if values else 0):
                some, have = [], 0
                while have < type_.count:
                    if not values:
                        raise ShaderError("an array with values that do not fit")
                    some.append(values.pop(0))
                    have += some[-1].type.count
                one = self.construct(type_, some) if len(some) > 1 else self.fit(some[0], type_)
                lines.append(f"{var.text}[{i}] = {one.text};")
        else:
            start = self.fit(values[0], type_) if values else None
            if start is not None:
                var.value = start.value
            text = start.text if start else f"{type_.glsl}({_number(0, Type(type_.base))})" if type_.count > 1 else _number(0, type_)
            # Only its own beginning may be written to a variable that is fixed.
            var.fixed = fixed and start is not None and start.value is not None and not type_.rows
            if everywhere:
                head, lines = [f"{type_.glsl} {var.text};"], [f"{var.text} = {text};"]
            else:
                head = [f"{type_.glsl} {var.text} = {text};"]
        self.scopes[-1][name] = var
        if everywhere:
            self.globals += head
            return lines, cost
        return head + lines, cost

    def _values(self):
        """The values between braces, also nested ones."""
        self.take("{")
        result = []
        while not self.maybe("}"):
            result += self._values() if self.next == "{" else [self.assignment()]
            if self.next != "}":
                self.take(",")
        return result

    # -- statements. Each returns its GLSL lines and its cost.
    def block(self):
        """What is between two braces."""
        self.take("{")
        self.scopes.append({})
        lines, cost = [], 0
        while not self.maybe("}"):
            more, price = self.statement()
            lines += more
            cost += price
        self.scopes.pop()
        return lines, cost

    def _inner(self):
        """A statement that may not run, or several times."""
        self.depth += 1
        self.scopes.append({})
        lines, cost = self.block() if self.next == "{" else self.statement()
        self.scopes.pop()
        self.depth -= 1
        return ["  " + line for line in lines], cost

    def statement(self):
        word = self.next
        if word == "{":
            lines, cost = self.block()
            return ["{", *("  " + line for line in lines), "}"], cost
        if word == ";":
            self.take()
            return [], 0
        if word == "[":
            self._skip("[", "]")
            return self.statement()
        if word in ("if", "for", "while", "do", "return"):
            self.take()
            return getattr(self, f"_{word}")()
        if word in ("break", "continue", "discard"):
            self.take()
            self.take(";")
            return [f"{word};"], 1
        if word in ("struct", "switch", "goto", "typedef"):
            raise ShaderError(f"{word} is not known here")
        if self.at_declaration():
            return self.declarations()
        ex = self.expression()
        self.take(";")
        return [f"{ex.text};"], ex.cost

    def _return(self):
        if self.returns is None:
            raise ShaderError("return in the main program")
        if self.maybe(";"):
            return ["return;"], 1
        ex = self.expression()
        self.take(";")
        if self.returns == VOID:
            raise ShaderError("a result that nobody wants")
        return [f"return {self.fit(ex, self.returns).text};"], ex.cost

    def _if(self):
        test = self.primary() if self.next in ("(", "lum") else self.take("(")  # lum brings its own parentheses
        lines, cost = self._inner()
        result = [f"if ({self.fit(test, BOOL).text}) {{", *lines, "}"]
        if self.maybe("else"):
            lines, more = self._inner()
            result[-1] = "} else {"
            result += [*lines, "}"]
            cost += more
        return result, test.cost + cost + 1

    def _for(self):
        self.take("(")
        lines, cost = [], 0
        if self.at_declaration():
            lines, cost = self.declarations()       # the variable stays known behind the loop
        elif not self.maybe(";"):
            ex = self.expression()
            lines, cost = [f"{ex.text};"], ex.cost
            self.take(";")
        marks = self._marks()
        test = Ex("true", BOOL) if self.next == ";" else self.expression()
        self.take(";")
        self.depth += 1
        step = Ex("", VOID) if self.next == ")" else self.expression()
        self.depth -= 1
        self.take(")")
        more, price = self._loop(marks, test, step)
        return lines + more, cost + price

    def _while(self):
        self.take("(")
        marks = self._marks()
        test = self.expression()
        self.take(")")
        return self._loop(marks, test, Ex("", VOID))

    def _do(self):
        marks = self._marks()
        lines, cost = self._inner()
        self.take("while")
        self.take("(")
        test = self.expression()
        self.take(")")
        self.take(";")
        turns, guard = self._turns(marks, test, True)
        head, check = self._guard(guard)
        return [*head, "for (;;) {", *check, *lines, f"  if (!{self.fit(test, BOOL).text}) break;", "}"], (cost + test.cost + 1) * turns

    def _loop(self, marks, test, step):
        lines, cost = self._inner()
        turns, guard = self._turns(marks, test, False)
        head, check = self._guard(guard)
        return ([*head, f"for (; {self.fit(test, BOOL).text}; {step.text}) {{", *check, *lines, "}"],
                (cost + test.cost + step.cost + 1) * turns + test.cost)

    def _guard(self, wanted):
        """No loop may run forever, because that would stop the graphics chip."""
        if not wanted:
            return [], []
        self.guards += 1
        name = f"guard{self.guards}"
        return [f"int {name} = 0;"], [f"  if (++{name} > {MOST_TURNS}) break;"]

    def _marks(self):
        """What is known about all variables in front of a loop."""
        return {id(var): (var.value, len(var.writes)) for scope in self.scopes for var in scope.values()}

    def _turns(self, marks, test, at_least_once):
        """How often a loop runs, and whether it needs a guard."""
        def look(ex):
            """The value of one side in front of the loop, and by how much it moves with every turn."""
            if ex.value is not None:
                return ex.value, 0
            value, writes = marks.get(id(ex.var), (None, 0)) if ex.var else (None, 0)
            if value is None:
                return None
            steps = ex.var.writes[writes:]
            return (value, steps[0] if steps else 0) if len(steps) < 2 and None not in steps else None

        if test.test:
            left, right = look(test.test[0]), look(test.test[2])
            if left and right:
                (a, da), (b, db), op = left, right, test.test[1]
                turns = 1 if at_least_once else 0
                if at_least_once:
                    a, b = a + da, b + db
                while turns <= MOST_TURNS and {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "==": a == b, "!=": a != b}[op]:
                    turns, a, b = turns + 1, a + da, b + db
                return turns, turns > MOST_TURNS
        return UNKNOWN_TURNS, True

    # -- the whole program
    def program(self):
        while self.next and self.next != "shader_body":
            if self.maybe(";"):
                continue
            if self._at_function():
                self.function()
            else:
                self.first += self.declarations(True)[0]
        if not self.next:
            raise ShaderError("there is no program")
        self.take("shader_body")
        ret = Var("ret", vec(3))
        self.scopes.append({"ret": ret})
        lines, cost = self.block()
        for name in "blur1", "blur2", "blur3":
            if name in self.textures:
                cost += 8
        return self._write(lines), cost + sum(price for _, _, price in self.given)

    def _at_function(self):
        i = self.at
        while i < len(self.items) and self.items[i] in _QUALIFIERS:
            i += 1
        return i + 2 < len(self.items) and _is_name(self.items[i + 1]) and self.items[i + 2] == "("

    def function(self):
        self.qualifiers()
        self.returns = self.type()
        name = self.take()
        self.take("(")
        scope, parameters, heads = {}, [], []
        while not self.maybe(")"):
            if self.next == "void" and self.peek() == ")":
                self.take()
                continue
            ways, type_, own = self.qualifiers(), self.type(), self.take()
            if type_.base in ("sampler", "void"):
                raise ShaderError("a function wants a texture")
            self.semantic()
            if self.next in ("=", "["):
                raise ShaderError("a function with strange parameters")
            way = "inout" if "inout" in ways or {"in", "out"} <= ways else "out" if "out" in ways else "in"
            var = Var(self.fresh(own), type_)
            scope[own] = var
            parameters.append((type_, way))
            heads.append(f"{way + ' ' if way != 'in' else ''}{type_.glsl} {var.text}")
            if self.next != ")":
                self.take(",")
        self.semantic()
        if self.maybe(";"):                         # only announced
            self.returns = None
            return
        self.scopes.append(scope)
        lines, cost = self.block()
        self.scopes.pop()
        if self.returns != VOID and not (lines and lines[-1].startswith("return")):
            lines.append(f"return {self.fit(_plain(0, FLOAT), self.returns).text};")
        function = Function(self.fresh(name), self.returns, parameters, cost)
        self.bodies += [f"{self.returns.glsl if self.returns != VOID else 'void'} {function.text}({', '.join(heads)}) {{", *("  " + line for line in lines), "}"]
        self.functions[name].append(function)
        self.returns = None

    def _write(self, lines):
        head = ["#extension GL_OES_standard_derivatives : enable"] if self.derivatives else []
        head += ["precision highp float;", f"varying vec2 uv;{' varying vec2 spot;' if self.kind == WARP else ''} uniform vec4 k[{len(K)}];"]
        if self.turns:
            head.append(f"uniform mat4 r[{len(self.turns)}];")
        if self.textures:
            head.append(f"uniform sampler2D {', '.join(f't{i}' for i in range(len(self.textures)))};")
        helpers = [_HELPERS[name] for name in sorted(self.helpers)]
        # Functions of the preset may use what the program begins with only as global variables.
        body = [f"  {var.text} = {text};" for var, text, _ in self.given]
        own = [f"{var.type.glsl} {var.text};" for var, _, _ in self.given]
        return "\n".join([*head, *helpers, *own, *self.globals, *self.bodies, "void main() {", *body, *("  " + line for line in self.first),
                          "  vec3 ret = vec3(0.0);", *("  " + line for line in lines), "  gl_FragColor = vec4(ret, 1.0);", "}"]) + "\n"


def translate(text, kind, picture=None):
    """Turn a ``warp_`` or ``comp_`` program of a preset into a ``Shader``.

    ``picture`` is asked for textures from files: it gets a name and returns the name under which
    the picture is stored, its width and its height, or None.
    """
    items = Macros().run(text.replace("\r", "\n").replace("\x01", "\n"))
    if "shader_body" not in items:
        raise ShaderError("there is no program")
    parser = Parser(items, kind, picture)
    try:
        code, cost = parser.program()
    except RecursionError as error:
        raise ShaderError("the program is too deeply nested") from error
    return Shader(code, tuple(parser.textures), tuple(parser.turns), round(cost, 1))
