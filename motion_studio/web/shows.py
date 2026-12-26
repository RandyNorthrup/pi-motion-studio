"""The part of the API for the ready shows: what there is to choose from, starting one, and going back."""

from ..lightshow.mapping import Mistake
from ..lightshow.shows import CATALOG, GROUPS, PICTURES

FILES = {f"/ready/{key}.jpg": PICTURES / f"{key}.jpg" for key in CATALOG}


def _field(field, value):
    return {"key": field.key, "label": field.label, "value": value, "usual": field.usual(), "most": field.most, "digits": field.digits, "options": field.options}


def get_ready(handler, _query):
    """All shows, with the words that somebody has typed for them the last time."""
    shows = handler.studio.shows
    found = []
    for number, (key, show) in enumerate(CATALOG.items(), 1):
        words = shows.words(key)
        found.append({"key": key, "number": number, "title": show.title, "about": show.about, "group": show.group, "fields": [_field(field, words[field.key]) for field in show.fields]})
    handler.json({"groups": GROUPS, "shows": found})


def post_ready(handler, data):
    """Start a show, or bring back what was there before it."""
    shows, action = handler.studio.shows, data.get("action")
    if action == "start":
        words = data.get("words")
        if not isinstance(words, dict):
            words = None        # those of the last time
        try:
            shows.start(data.get("show") if isinstance(data.get("show"), str) else "", words)
        except Mistake as error:
            said = str(error)
            handler.refuse(409, said[:1].upper() + said[1:])
            return
    elif action == "undo":
        if not shows.back():
            handler.refuse(409, "Something has been changed since then. Undo on the Mapping page goes back step by step.")
            return
    else:
        handler.refuse(400, "Unknown action")
        return
    handler.json({"ok": True, **shows.state()})


def get_picture(handler, path):
    """The picture of a show. False if there is none."""
    try:
        handler.send(FILES[path].read_bytes(), "image/jpeg", cache="max-age=3600")
    except (KeyError, OSError):
        handler.refuse(404, "No such picture")
