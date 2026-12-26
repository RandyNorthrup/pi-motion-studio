"""Checks what comes from a file, a phone or the network, before anything uses it."""

import math


class Mistake(ValueError):
    """Something that somebody has sent makes no sense. The text says what."""


def text(value, most=60):
    if not isinstance(value, str):
        raise Mistake("a name has to be text")
    return "".join(c for c in " ".join(value.split()) if c.isprintable())[:most]


def number(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Mistake(f"{what} has to be a number")
    return round(min(high, max(low, float(value))), 5)


def one(value, options, what):
    if value not in options:
        raise Mistake(f"{what} has to be one of {', '.join(options)}")
    return value


def yes(value, what):
    if not isinstance(value, bool):
        raise Mistake(f"{what} has to be true or false")
    return value


def id_of(value):
    if not (isinstance(value, str) and 0 < len(value) <= 16 and value.isascii() and value.isalnum()):
        raise Mistake("this has no valid number")
    return value


def list_of(value, most, what):
    if not isinstance(value, (list, tuple)):
        raise Mistake(f"{what} have to be a list")
    if len(value) > most:
        raise Mistake(f"no more than {most} {what} are possible")
    return value


def pair(value, what):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise Mistake(f"{what} has to be a pair")
    return value


def table(value, what):
    if not isinstance(value, dict):
        raise Mistake(f"{what} cannot be read")
    return value


def unique(things, what):
    if len({thing.id for thing in things}) != len(things):
        raise Mistake(f"two {what} have the same number")
    return things
