"""What kinds of settings there are. Each knows its default, and turns what comes from outside into a value that is allowed, or refuses it."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Choice:
    default: str
    options: tuple
    keep: bool = True

    def read(self, value):
        if value not in self.options:
            raise ValueError(f"must be one of {', '.join(self.options)}")
        return value


@dataclass(frozen=True)
class Number:
    default: int
    low: int
    high: int
    keep: bool = True

    def read(self, value):
        value = type(self.default)(value)
        return max(self.low, min(self.high, value))


@dataclass(frozen=True)
class Switch:
    default: bool
    keep: bool = True

    def read(self, value):
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
