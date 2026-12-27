"""A table of parameters like that of the studio, only much smaller."""

import math


class Parameter:
    def __init__(self, path, kind, label, get, set, low=0.0, high=1.0, choices=(), unit="", named=True, text=True):  # noqa: A002
        self.path, self.kind, self.label, self.get, self.set, self.low, self.high, self.choices = path, kind, label, get, set, low, high, tuple(choices)
        self.unit, self.named, self.text = unit, named, text

    def read(self, value):
        if self.kind == "choice":
            if value not in self.choices:
                raise ValueError("no such choice")
            return value
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("not a number")
        if self.kind in ("bool", "trigger"):
            return value >= 0.5
        value = min(self.high, max(self.low, value))
        return round(value) if self.kind == "int" else float(value)


class Registry:
    def __init__(self):
        self._all, self._known, self._stamp = {}, {}, 0

    def add(self, parameter):
        assert parameter.path not in self._all
        self._all[parameter.path] = parameter

    def get(self, path):
        return self._all.get(path)

    def __iter__(self):
        return iter(self._all.values())

    def set(self, path, value):
        parameter = self._all[path]
        value = parameter.read(value)
        if parameter.kind != "trigger" or value:
            parameter.set(value)

    def changed(self, since=0):
        self._stamp += 1
        for path, parameter in self._all.items():
            if parameter.kind != "trigger" and (path not in self._known or self._known[path][0] != parameter.get()):
                self._known[path] = parameter.get(), self._stamp
        return self._stamp, {path: value for path, (value, when) in self._known.items() if when > since}


def table(values=None, layers=4):
    """(registry, values): a registry in the style of the real one, that keeps everything in a dictionary."""
    values, registry = {} if values is None else values, Registry()

    def add(path, kind, label, start=None, *more, **others):
        if kind == "trigger":
            values[path] = 0
            registry.add(Parameter(path, kind, label, lambda: None, lambda _value: values.__setitem__(path, values[path] + 1)))
        else:
            values[path] = start
            registry.add(Parameter(path, kind, label, lambda: values[path], lambda value: values.__setitem__(path, value), *more, **others))

    add("/show/next", "trigger", "Next")
    add("/show/back", "trigger", "Back")
    add("/show/blackout", "bool", "Blackout", False)
    add("/show/brightness", "float", "Brightness", 1.0)
    add("/show/live", "bool", "Live", False)
    add("/show/sequence", "choice", "Sequence", "one", choices=("one", "loop", "shuffle"))
    add("/show/pool", "choice", "Play from", "all", choices=("all", "best", "liked"))
    add("/show/seconds", "int", "Change every", 30, 5, 600)
    add("/show/sensitivity", "int", "Sensitivity", 100, 25, 400)
    add("/show/favorite", "trigger", "Favorite")
    add("/show/splash", "trigger", "Splash")
    for name, label in {"push_x": "Push sideways", "push_y": "Push up and down", "turn": "Turn", "zoom": "Zoom", "swirl": "Swirl"}.items():
        add(f"/hand/{name}", "float", label, 0.0, -1.0, 1.0)
    add("/mapping/on", "bool", "Mapping", False)
    add("/mapping/undo", "trigger", "Undo")
    add("/mapping/redo", "trigger", "Redo")
    for number in range(1, 13):
        add(f"/mapping/load/{number}", "trigger", "Main stage" if number == 1 else "Empty")
    for number in range(1, layers + 1):
        add(f"/layer/{number}/opacity", "float", f"Layer {number}", 1.0 if number < 3 else None)
        add(f"/layer/{number}/on", "bool", f"Layer {number} on", True if number < 3 else None)
        add(f"/layer/{number}/blend", "choice", f"Layer {number} blend", "normal" if number < 3 else None, choices=("normal", "add", "screen", "multiply"))
        add(f"/layer/{number}/next", "trigger", "Next")
        add(f"/layer/{number}/back", "trigger", "Back")
        add(f"/layer/{number}/entry", "int", "Entry of the setlist", 1 if number < 3 else None, 1, 200)
    for number in range(1, 17):
        add(f"/zone/{number}/opacity", "float", f"Zone {number}", 1.0 if number < 5 else None)
        add(f"/zone/{number}/on", "bool", f"Zone {number} on", True if number < 5 else None)
        add(f"/zone/{number}/soft", "float", f"Zone {number} soft edge", 0.0 if number < 5 else None)
    return registry, values
