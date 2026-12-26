"""Questions for services on the system bus, with ``busctl``, which is a part of every Raspberry Pi OS.

``busctl`` could answer in JSON as well, but not with what many Bluetooth devices
tell about themselves: it then ends with an error instead.
"""

import logging
import re
import subprocess

log = logging.getLogger(__name__)

WORDS = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)', re.DOTALL)
ESCAPES = re.compile(rb"\\(?:x([0-9a-fA-F]{2})|([0-7]{3})|(.))", re.DOTALL)
LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}


def ask(*words):
    """The answer of a service as a list of values, or None if there is none."""
    try:
        answer = subprocess.run(["busctl", "--timeout=3", *words], capture_output=True, encoding="utf-8", errors="replace", timeout=6, check=False)
        if answer.returncode:
            log.debug("busctl %s: %s", words, answer.stderr.strip())
            return None
        return read(answer.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, StopIteration) as error:
        log.debug("busctl %s: %r", words, error)
        return None


def objects(service, root):
    """What a service knows, as {path: {interface: {property: value}}}."""
    data = ask("call", service, root, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
    return data[0] if data else {}


def read(text):
    """The values that busctl writes: their types, and then one after another."""
    kinds, _, rest = text.strip().partition(" ")
    words = (_plain(found[1]) if found[1] is not None else found[2] for found in WORDS.finditer(rest))
    values = []
    while kinds:
        kind, kinds = _first(kinds)
        values.append(_value(kind, words))
    return values


def _first(kinds):
    """The first complete type, and the others."""
    end = 0
    while kinds[end] == "a":
        end += 1
    depth = 0
    while True:
        depth += (kinds[end] in "({") - (kinds[end] in ")}")
        end += 1
        if not depth:
            return kinds[:end], kinds[end:]


def _value(kind, words):
    if kind[0] == "v":
        return _value(next(words), words)
    if kind[:2] == "a{":
        key, value = _first(kind[2:-1])
        return {_value(key, words): _value(value, words) for _ in range(int(next(words)))}
    if kind[0] == "a":
        return [_value(kind[1:], words) for _ in range(int(next(words)))]
    if kind[0] == "(":
        found, kinds = [], kind[1:-1]
        while kinds:
            one, kinds = _first(kinds)
            found.append(_value(one, words))
        return tuple(found)
    word = next(words)
    return word if kind in "sog" else word == "true" if kind == "b" else float(word) if kind == "d" else int(word)


def _plain(text):
    """Without the marks that busctl puts before special letters."""
    if "\\" not in text:
        return text
    return ESCAPES.sub(lambda found: bytes([int(found[1], 16)]) if found[1] else bytes([int(found[2], 8)]) if found[2] else LETTERS.get(found[3], found[3]),
                       text.encode()).decode("utf-8", "replace")
