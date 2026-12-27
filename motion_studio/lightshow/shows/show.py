"""What a ready show is: a name, what somebody may type for it, and how it is drawn."""

from collections.abc import Callable
from dataclasses import dataclass

from ..checks import Mistake
from .parts import Draft, cleaned

GROUPS = {"occasion": "Occasions", "stage": "Festival and concert"}
MOST = 40               # letters of a text. From 25 on they take two lines


@dataclass(frozen=True)
class Field:
    """Something that somebody may type or choose. What nobody has typed is ``start``, and without one it is left out."""

    key: str
    label: str
    start: str | Callable = ""
    options: tuple = ()         # (value, name) of what can be chosen
    most: int = 24
    digits: bool = False        # for the keys at the projection

    def usual(self):
        """What is shown if nobody types anything."""
        return self.start() if callable(self.start) else self.start or (self.options[0][0] if self.options else "")

    def read(self, value):
        """What somebody has sent, ready to be drawn."""
        if value is None or value == "":
            return self.usual()
        if not isinstance(value, str):
            raise Mistake(f"{self.label} has to be text")
        if self.options:
            if value not in dict(self.options):
                raise Mistake(f"{self.label} has to be one of {', '.join(name for _, name in self.options)}")
            return value
        text = cleaned(value)
        if len(text) > self.most:
            raise Mistake(f"{self.label}: there is room for {self.most} letters.")
        return text or self.usual()


@dataclass(frozen=True)
class Show:
    key: str
    title: str
    about: str
    draw: Callable
    fields: tuple = ()
    group: str = "occasion"

    def words(self, typed=None):
        """All words of the show, from what somebody has typed for some of them."""
        typed = typed if isinstance(typed, dict) else {}
        return {field.key: field.read(typed.get(field.key)) for field in self.fields}

    def build(self, typed=None):
        """(the mapping, {name: setlist}), checked like everything that comes from a phone."""
        draft = Draft(self.title)
        self.draw(draft, **self.words(typed))
        return draft.read()


def collected(shows, group):
    """A decorator that puts a drawing into a list of shows."""
    def show(key, title, about, *fields):
        def keep(draw):
            shows.append(Show(key, title, about, draw, fields, group))
            return draw
        return keep
    return show
