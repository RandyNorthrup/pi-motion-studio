"""Translates the small programs inside of MilkDrop presets into steps for the engine.

The language is called EEL. It knows numbers, variables, the usual operators and
some functions, and separates statements with semicolons:

    zoom = zoom + 0.1*sin(time); q1 = if(above(bass,1.2), 1, q1*0.9);

``Program`` collects the code of one unit of a preset, such as "one shape", whose
parts share their variables. ``Lanes`` translates code that runs for many points in
a way that lets the engine compute a whole row of them at once, which is many times
faster. engine.c has the other half: what each step does.
"""

import math
import re
import struct

TOKEN = re.compile(r"\s*(?:(\d+\.?\d*|\.\d+)|(\$x[0-9a-f]+|\$'.'|\$pi|\$e|\$phi|[a-z_][\w]*)|"
                   r"(\+=|-=|\*=|/=|%=|\|=|&=|\^=|==|!=|<=|>=|<<|>>|&&|\|\||[-+*/%|&^=<>!?:;,()\[\]]))")
COMMENTS = re.compile(r"/\*.*?\*/|(?://|\\\\)[^\n]*", re.S)
REGISTER = re.compile(r"reg\d\d$")
# From weak to strong. All of them work from left to right.
LEVELS = (("||",), ("&&",), ("==", "!=", "<", ">", "<=", ">="), ("|",), ("&",), ("<<", ">>"), ("+", "-"), ("*", "/", "%"))
BINARY = {
    "+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "%": "MOD", "|": "BITOR", "&": "BITAND", "^": "POW", "<<": "SHL", ">>": "SHR",
    "==": "EQUAL", "!=": "NOTEQUAL", ">": "ABOVE", "<": "BELOW", ">=": "ATLEAST", "<=": "ATMOST",
}
SETTING = {"=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^="}
ONE = {"sin", "cos", "tan", "asin", "acos", "atan", "sqr", "sqrt", "invsqrt", "exp", "log", "log10", "abs", "sign", "rand", "int",
       "floor", "ceil", "bnot"}
TWO = {"pow", "atan2", "min", "max", "sigmoid", "bor", "band", "equal", "above", "below"}
MEMORY = {"megabuf": ("LOAD", "STORE"), "gmegabuf": ("GLOAD", "GSTORE")}
FIXED = {"$pi": math.pi, "$e": math.e, "$phi": (1 + math.sqrt(5)) / 2}
MOST_REGISTERS = 60000


class EelError(ValueError):
    """The code of a preset makes no sense."""


class OneByOne(Exception):
    """This code cannot run for several points at once: a point needs to know what the one before it has done."""


def words(text):
    """Split code into numbers (float), names and operators (str)."""
    text = COMMENTS.sub("", text).replace("\r", "").rstrip().lower()
    found, at = [], 0
    while at < len(text):
        match = TOKEN.match(text, at)
        if not match:
            raise EelError(f"unexpected character {text[at:at + 10].strip()[:1]!r}")
        number, name, sign = match.groups()
        if number:
            found.append(float(number))
        elif name and name[0] == "$":
            found.append(FIXED[name] if name in FIXED else float(int(name[2:], 16)) if name[1] == "x" else float(ord(name[2])))
        else:
            found.append(name or sign)
        at = match.end()
    return found


class Program:
    """The variables and the steps of one unit. ``known`` are the numbers that the engine shares with it, in its order."""

    together = 0  # mark for the engine

    def __init__(self, known, operations):
        self.slots = {name: i for i, name in enumerate(known)}
        self.known, self.codes = len(known), {name: i for i, name in enumerate(operations)}
        self.numbers, self.parts, self.deepest = {}, [], 0
        self.used = set()  # names that occur
        self.silent = {self.codes[name] for name in ("JUMP", "UNLESS", "WHEN", "COUNT", "RSTORE", "MASK")}  # steps without a result

    # -- reading ------------------------------------------------------------------
    def add(self, text):
        """Translate one more part. Parts run separately, but share the variables."""
        self.list, self.at, self.steps, self.depth, self.landings = words(text), 0, [], 0, set()
        try:
            while self.at < len(self.list):
                if not self._skip(";"):
                    self._expression()
                    self.depth = 0
                    if self.at < len(self.list):
                        self._expect(";")
        except RecursionError:
            raise EelError("too deeply nested") from None
        if self.steps:
            self._emit("END", 0)
        self.parts.append(self.steps)

    def _peek(self):
        return self.list[self.at] if self.at < len(self.list) else None

    def _skip(self, sign):
        if self._peek() == sign:
            self.at += 1
            return True
        return False

    def _expect(self, sign):
        if not self._skip(sign):
            raise EelError(f"expected {sign!r} instead of {self._peek()!r}")

    # -- writing ------------------------------------------------------------------
    # Registers are ("v", slot), ("n", number) or ("t", depth) until everything is known.
    def _emit(self, operation, target, a=0, b=0):
        self.steps.append([self.codes[operation], target, a, b, False])
        return target

    def _temporary(self):
        self.depth += 1
        self.deepest = max(self.deepest, self.depth)
        return "t", self.depth - 1

    def _variable(self, name):
        self.used.add(name)
        return "v", self.slots.setdefault(name, len(self.slots))

    def _number(self, value):
        self.numbers.setdefault(value, len(self.numbers))
        return "n", value

    def _put(self, register, target):
        """Make sure that a result is in ``target``."""
        if register != target:
            last = self.steps[-1] if self.steps else None
            # The step that has just made a temporary result can write it to its place directly.
            if register[0] == "t" and last and last[1] == register and last[0] not in self.silent and len(self.steps) not in self.landings:
                last[1] = target
            else:
                self._emit("MOV", target, register, register)
        return target

    def _jump(self, operation, register, place=None):
        """A jump. Without a place it returns a label to be set later with ``_land``."""
        label = [place]
        self._emit(operation, register, label)
        return label

    def _land(self, label):
        label[0] = len(self.steps)
        self.landings.add(len(self.steps))

    # -- the grammar ----------------------------------------------------------------
    def _block(self, *ends):
        """Statements up to one of ``ends``. The last one counts."""
        result = None
        while self._peek() not in ends:
            if self._peek() is None:
                raise EelError("a bracket is not closed")
            if not self._skip(";"):
                result = self._expression()
        if result is None:
            raise EelError("something is missing")
        return result

    def _expression(self):
        name = self._peek()
        after = self.list[self.at + 1] if self.at + 1 < len(self.list) else None
        # An assignment to a variable or to memory
        if isinstance(name, str) and (name[0].isalpha() or name[0] == "_"):
            if after in SETTING:
                self.at += 2
                return self._assign(name, after)
            if name in MEMORY and after == "(":
                sign = self._after_brackets()
                if sign in SETTING:
                    self.at += 2
                    place = self._put(self._argument(")"), self._temporary())
                    self.at += 1
                    value = self._expression()
                    if sign != "=":
                        now = self._emit(MEMORY[name][0], self._temporary(), place, place)
                        value = self._emit(BINARY[sign[0]], self._temporary(), now, value)
                    return self._emit(MEMORY[name][1], self._temporary(), place, value)
        return self._choice()

    def _after_brackets(self):
        """What follows a call that begins here."""
        open_brackets = 0
        for at in range(self.at + 1, len(self.list)):
            open_brackets += (self.list[at] == "(") - (self.list[at] == ")")
            if open_brackets == 0:
                return self.list[at + 1] if at + 1 < len(self.list) else None
        raise EelError("a bracket is not closed")

    def _assign(self, name, sign):
        if name in ONE or name in TWO or name in MEMORY or name in ("if", "loop", "while"):
            raise EelError(f"{name} cannot be set")
        shared = REGISTER.match(name)
        value = self._expression()
        if sign != "=":
            value = self._emit(BINARY[sign[0]], self._temporary(), self._read(name), value)
        if shared:
            value = self._put(value, self._temporary())
            self._emit("RSTORE", value, int(name[3:]))
            return value
        return self._put(value, self._variable(name))

    def _read(self, name):
        if REGISTER.match(name):
            return self._emit("RLOAD", self._temporary(), int(name[3:]))
        return self._variable(name)

    def _choice(self):
        condition = self._binary(0)
        if not self._skip("?"):
            return condition
        return self._either(condition, lambda: self._block(":"), lambda: self._expect(":") or self._expression())

    def _either(self, condition, yes, no):
        result = self._temporary()
        otherwise = self._jump("UNLESS", condition)
        self._put(yes(), result)
        done = self._jump("JUMP", ("v", 0))
        self._land(otherwise)
        self._put(no(), result)
        self._land(done)
        return result

    def _binary(self, level):
        if level == len(LEVELS):
            return self._power()
        left = self._binary(level + 1)
        while self._peek() in LEVELS[level]:
            sign = self._peek()
            self.at += 1
            if sign in ("&&", "||"):
                left = self._logic(sign, left, lambda: self._binary(level + 1))
                continue
            left = self._join(BINARY[sign], left, self._binary(level + 1))
        return left

    def _logic(self, sign, left, right):
        """The right side only runs if it matters."""
        result = self._temporary()
        self._emit("BAND", result, left, left)
        label = self._jump("UNLESS" if sign == "&&" else "WHEN", result)
        right = right()
        self._emit("BAND", result, right, right)
        self._land(label)
        return result

    def _join(self, operation, left, right):
        if left[0] == right[0] == "n":
            a, b = left[1], right[1]
            value = {"ADD": a + b, "SUB": a - b, "MUL": a * b, "DIV": a / b if b else 0.0}.get(operation)
            if value is not None:
                return self._number(value)
        return self._emit(operation, self._temporary(), left, right)

    def _power(self):
        left = self._sign()
        while self._skip("^"):
            left = self._emit("POW", self._temporary(), left, self._sign())
        return left

    def _sign(self):
        if self._skip("-"):
            value = self._sign()
            return self._number(-value[1]) if value[0] == "n" else self._emit("NEG", self._temporary(), value, value)
        if self._skip("+"):
            return self._sign()
        if self._skip("!"):
            value = self._sign()
            return self._emit("BNOT", self._temporary(), value, value)
        return self._atom()

    def _atom(self):
        word = self._peek()
        self.at += 1
        if isinstance(word, float):
            return self._number(word)
        if word == "(":
            result = self._block(")")
            self.at += 1
            return result
        if word is None or not (word[0].isalpha() or word[0] == "_"):
            raise EelError(f"unexpected {word!r}")
        if self._skip("("):
            return self._call(word)
        if word in ONE or word in TWO or word in MEMORY or word == "if":
            raise EelError(f"{word} without brackets")
        return self._read(word)

    # -- functions ----------------------------------------------------------------------
    def _arguments(self, count):
        values = []
        for i in range(count):
            values.append(self._block("," if i < count - 1 else ")"))
            self.at += 1
        return values

    def _call(self, name):
        if name in ONE:
            a, = self._arguments(1)
            return self._emit(name.upper(), self._temporary(), a, a)
        if name in TWO:
            a, b = self._arguments(2)
            if name == "pow" and b == ("n", 2.0):
                return self._emit("MUL", self._temporary(), a, a)
            return self._emit(name.upper(), self._temporary(), a, b)
        if name in MEMORY:
            place, = self._arguments(1)
            return self._emit(MEMORY[name][0], self._temporary(), place, place)
        if name == "if":
            condition = self._argument(",")
            return self._either(condition, lambda: self._argument(","), lambda: self._argument(")"))
        if name in ("exec2", "exec3"):
            return self._arguments(int(name[4]))[-1]
        if name == "assign":
            target = self._peek()
            if not isinstance(target, str) or not target[0].isalpha():
                raise EelError("only variables can be set")
            self.at += 1
            self._expect(",")
            self.list.insert(self.at, "(")  # so that the value reads like a term in brackets
            return self._assign_to(target)
        if name == "loop":
            left = self._put(self._argument(","), self._temporary())
            again = len(self.steps)
            self.landings.add(again)
            done = self._jump("COUNT", left)
            self._argument(")")
            self._jump("JUMP", ("v", 0), again)
            self._land(done)
            return left
        if name == "while":
            again = len(self.steps)
            self.landings.add(again)
            value = self._argument(")")
            self._jump("WHEN", value, again)
            return value
        raise EelError(f"unknown function {name}")

    def _argument(self, end):
        value = self._block(end)
        self.at += 1
        return value

    def _assign_to(self, name):
        value = self._atom()
        if REGISTER.match(name):
            value = self._put(value, self._temporary())
            self._emit("RSTORE", value, int(name[3:]))
            return value
        return self._put(value, self._variable(name))

    # -- the result -------------------------------------------------------------------------
    def pack(self, kind, values):
        """Bytes for ``preset_open``. ``values`` are the numbers that the unit begins every frame with, by name."""
        numbers = len(self.slots)
        first = numbers + len(self.numbers)
        registers = first + self.deepest
        if registers > MOST_REGISTERS:
            raise EelError("too many variables")
        image = [0.0] * numbers + list(self.numbers)
        for name, value in values.items():
            image[self.slots[name]] = value

        def index(register):
            if isinstance(register, int):
                return register
            where, which = register
            return which if where == "v" else first + which if where == "t" else numbers + self.numbers[which]

        packed = []
        for part in self.parts:
            for operation, target, a, b, lanes in part:
                a, b = (a[0] & 0xFFFF, a[0] >> 16) if isinstance(a, list) else (index(a), index(b))
                packed.append(struct.pack("<4H", operation | lanes << 15, index(target), a, b))
        counts = [len(part) for part in self.parts]
        return struct.pack("<5i", kind | self.together, registers, first, *counts) + struct.pack(f"<{first}d", *image) + b"".join(packed)


class Lanes(Program):
    """Translates code for many points at once.

    There are no jumps, because the points may go different ways: both ways are
    computed, and every point picks its results. ``changing`` are the numbers that
    differ between the points. Everything that is the same for all of them is only
    computed once, and with more digits.
    """

    together = 256

    def __init__(self, known, operations, changing, given):
        super().__init__(known, operations)
        self.changing = {("v", self.slots[name]) for name in changing}
        self.sure = {self.slots[name] for name in given}  # variables that got their value during the present point
        self.doubtful, self.set, self.mask, self.stored = set(), set(), None, set()

    def add(self, text):
        super().add(text)
        if self.doubtful & self.set:
            raise OneByOne

    # -- writing ------------------------------------------------------------------
    def _emit(self, operation, target, a=0, b=0):
        lanes = operation == "RAND" or a in self.changing or b in self.changing or operation == "PICK" and self.steps[-1][1] in self.changing
        if operation == "MASK":
            lanes = target in self.changing
        elif not isinstance(target, int):
            (self.changing.add if lanes else self.changing.discard)(target)
        self.steps.append([self.codes[operation], target, a, b, bool(lanes)])
        return target

    def _put(self, register, target):
        lanes = register in self.changing
        super()._put(register, target)
        (self.changing.add if lanes else self.changing.discard)(target)
        return target

    def _jump(self, operation, register, place=None):
        raise OneByOne

    def _pick(self, mask, yes, no):
        self._emit("MASK", mask)
        return self._emit("PICK", self._temporary(), yes, no)

    # -- the grammar, where it matters which way a point goes -------------------------
    def _variable(self, name):
        register = super()._variable(name)
        if register[1] not in self.sure:
            self.doubtful.add(register[1])
        return register

    def _read(self, name):
        if name in self.stored:
            raise OneByOne
        return super()._read(name)

    def _assign(self, name, sign):
        if REGISTER.match(name):
            raise OneByOne
        if name in ONE or name in TWO or name in MEMORY or name in ("if", "loop", "while"):
            raise EelError(f"{name} cannot be set")
        value = self._expression()
        if sign != "=":
            value = self._emit(BINARY[sign[0]], self._temporary(), self._read(name), value)
        return self._set(name, value)

    def _assign_to(self, name):
        if REGISTER.match(name):
            raise OneByOne
        return self._set(name, self._atom())

    def _set(self, name, value):
        slot = super()._variable(name)[1]
        if self.mask is not None:
            value = self._pick(self.mask, value, ("v", slot))
        self.sure.add(slot)
        self.set.add(slot)
        return self._put(value, ("v", slot))

    def _guarded(self, mask, part):
        """Translate ``part`` for the points where ``mask`` holds."""
        outer, sure = self.mask, set(self.sure)
        self.mask = mask if outer is None else self._emit("BAND", self._temporary(), outer, mask)
        value = part()
        reached, self.mask, self.sure = self.sure, outer, sure
        return value, reached

    def _either(self, condition, yes, no):
        mask = self._emit("BAND", self._temporary(), condition, condition)
        first, after_yes = self._guarded(mask, yes)
        first = self._put(first, self._temporary())
        second, after_no = self._guarded(self._emit("BNOT", self._temporary(), mask, mask), no)
        self.sure |= after_yes & after_no
        return self._pick(mask, first, second)

    def _logic(self, sign, left, right):
        left = self._emit("BAND" if sign == "&&" else "BNOT", self._temporary(), left, left)
        value, _ = self._guarded(left, right)
        if sign == "&&":
            return self._emit("BAND", self._temporary(), left, value)
        return self._emit("BOR", self._temporary(), self._emit("BNOT", self._temporary(), left, left), value)

    def _call(self, name):
        if name in MEMORY or name in ("loop", "while"):
            raise OneByOne
        return super()._call(name)

    def _expression(self):
        if self._peek() in MEMORY:
            raise OneByOne
        return super()._expression()
