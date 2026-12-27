"""The part of the API for mappings: zones, layers, setlists, files of the user, and finding zones."""

from functools import lru_cache
import json
import time
from urllib.parse import parse_qs, unquote, urlparse

from ..lightshow import drive, effects, finder, forms, media
from ..lightshow.mapping import Content, Mistake, Setlist, adjusted, dressed, edited, reformed, rewired, sent, with_form

LARGEST_PHOTO = 30_000_000
POINT = 2.5             # seconds that the projection marks what somebody touches on the page


def report(studio):
    """Everything that the page needs."""
    return {**studio.plans.report(), "media": media.files(), "films": media.films_work(), "finder": studio.finder.report()}


# -- actions: each takes the studio and what was sent, and raises Mistake with the reason if it cannot be done ---------------
def _change(studio, make, gesture=""):
    """Go on with what ``make`` turns the mapping into. Everything else stays as somebody else may just have set it."""
    plans = studio.plans
    with plans.lock:
        fresh = make(plans.mapping)
        why = studio.refusal(fresh)
        if why:
            raise Mistake(why)
        plans.change(fresh, gesture)


def _edit(studio, data):
    """Change parts of the mapping. The page asks for a ``brief`` answer while somebody is dragging something."""
    plans, edits = studio.plans, data.get("edits")
    with plans.lock:
        before = plans.revision
        _change(studio, lambda mapping: adjusted(mapping, edits) or edited(mapping, edits), str(data.get("gesture") or "")[:40])
        return {"before": before, **plans.state()} if data.get("brief") is True else None


def _effect(studio, data):
    """Change the effects of a layer, or those of everything. The answer is short, because somebody may be turning a knob."""
    made, plans = [], studio.plans

    def make(mapping):
        fresh, number = rewired(mapping, data.get("layer") or "", data.get("do"), data)
        made.append(number)
        return fresh
    with plans.lock:
        before = plans.revision
        _change(studio, make, str(data.get("gesture") or "")[:40])
        return {"made": made[-1], "before": before, **plans.state()}


def _mix(studio, data):
    """Let the crossfader go to one of its sides by itself."""
    if data.get("to") not in ("a", "b"):
        raise Mistake("a side is a or b")
    studio.mix_goal = int(data["to"] == "b")


def _facts(data):
    """The shape that somebody has chosen: its kind, and which ready shape or text it is."""
    return {name: str(data[name]) for name in ("shape", "figure", "text") if data.get(name) is not None}


def _form(studio, data):
    """One more zone, with a ready shape, a letter or a word. The answer tells its number."""
    made = []

    def make(mapping):
        fresh, number = with_form(mapping, _facts(data), data.get("beside"))
        made.append(number)
        return fresh
    _change(studio, make)
    return {"made": made[-1]}


def _reform(studio, data):
    _change(studio, lambda mapping: reformed(mapping, data.get("zone"), _facts(data)))


def _travel(studio, data):
    """Send a zone along a ready path, or let it stay."""
    _change(studio, lambda mapping: sent(mapping, data.get("zone"), data.get("kind")))


def _dress(studio, data):
    """Let one zone show something of its own."""
    content = Content.read(data.get("content"))
    _change(studio, lambda mapping: dressed(mapping, data.get("zone"), content))


def _switch(studio, data):
    if not isinstance(data.get("on"), bool):
        raise Mistake("on must be true or false")
    with studio.plans.lock:
        before = studio.plans.revision
        studio.plans.switch(data["on"])
        return {"before": before, **studio.plans.state()} if data.get("brief") is True else None


def _undo(studio, data):
    """One step back or on. If a whole ready show comes or goes with it, all phones are told."""
    said = studio.shows.step(data["action"] == "undo")
    if said is None:
        raise Mistake("there is nothing left to undo" if data["action"] == "undo" else "there is nothing to do again")
    if said:
        studio.set_toast(said, quiet=True)


def _setlist(studio, data):
    studio.plans.put_setlist(data.get("name"), Setlist.read(data.get("setlist")), str(data.get("old") or ""))


def _wish(studio, data):
    what = data.get("what")
    if not studio.plans.on:
        raise Mistake("turn the mapping on first")
    if not (what in ("next", "back", "pause", "go on") or type(what) is int and 0 <= what < 1000):
        raise Mistake("unknown wish")
    studio.layer_wishes.append((data.get("layer"), what))


def _point(studio, data):
    corner = data.get("corner")
    studio.pointing = (str(data.get("zone")), corner if type(corner) is int else None, time.monotonic() + POINT)


def _find(studio, data):
    how, looking = data.get("how"), studio.finder
    if how == "stop":
        looking.stop()
        return
    if not finder.works():
        raise Mistake(finder.NO_OPENCV)
    if studio.live:
        raise Mistake("the search needs patterns on the projection, and only the show may appear there now. Change that first: System, In front of people")
    if how == "camera":
        if data.get("camera") not in {camera["id"] for camera in finder.cameras()}:
            raise Mistake("this camera is not there any more")
        good = looking.start(data["camera"])
    else:
        try:
            good = how == "phone" and looking.show_markers()
        except ValueError as error:
            raise Mistake(str(error)) from error
    if not good:
        raise Mistake("the studio is already looking")


def _forget(_studio, data):
    if not media.delete(str(data.get("key") or "")):
        raise Mistake("there is no such file")


ACTIONS = {
    "edit": _edit, "effect": _effect, "mix": _mix, "form": _form, "reform": _reform, "dress": _dress, "travel": _travel, "switch": _switch, "undo": _undo, "redo": _undo, "setlist": _setlist, "wish": _wish,
    "point": _point, "find": _find, "forget": _forget, "start over": lambda studio, _data: studio.plans.start_over(),
    "save": lambda studio, data: studio.plans.save_as(data.get("name")), "load": lambda studio, data: studio.plans.load(data.get("name")),
    "delete": lambda studio, data: studio.plans.delete(data.get("name")), "delete setlist": lambda studio, data: studio.plans.delete_setlist(data.get("name")),
}
QUIET = {"wish", "point", "mix", "effect"}      # after these the page does not have to read everything again


# -- requests ----------------------------------------------------------------------------------------------------------------
def get_mapping(handler, _query):
    handler.json({**report(handler.studio), "cameras": finder.cameras()})


def post_mapping(handler, data):
    action = data.get("action")
    if action not in ACTIONS:
        handler.refuse(400, "Unknown action")
        return
    try:
        more = ACTIONS[action](handler.studio, data)
    except Mistake as error:
        said = str(error)
        handler.refuse(409, said[:1].upper() + said[1:])
        return
    handler.json({"ok": True, **(more or {})} if action in QUIET or data.get("brief") is True else {**report(handler.studio), **(more or {})})


def _drawn(rings, proportion):
    """An outline for the page: lines in the unit square, and how many times as wide as high it is."""
    return {"lines": [ring.round(4).tolist() for ring in rings], "wide": round(proportion, 4)}


def get_forms(handler, _query):
    """All ready shapes, and the letters that there are."""
    handler.json({"figures": {key: {"name": name, **_drawn(*forms.figure(key))} for key, name in forms.FIGURES.items()},
                  "letters": "".join(sorted(forms.LETTERS)), "most": forms.MOST_LETTERS})


@lru_cache(maxsize=1)
def _catalog():
    """All effects and what can move a knob. This never changes, so it is only written down once."""
    return json.dumps({"most": effects.MOST, "groups": effects.GROUPS, "kinds": effects.catalog(), "sources": drive.SOURCES, "shapes": drive.SHAPES, "lengths": drive.LENGTHS}).encode()


def get_effects(handler, _query):
    handler.send(_catalog(), "application/json; charset=utf-8")


def get_word(handler, query):
    """The outline of a text."""
    text = query.get("text", [""])[0].strip()
    if not text or len(text) > forms.MOST_LETTERS or forms.missing(text):
        handler.refuse(404, "There is no outline for this")
    else:
        handler.json(_drawn(*forms.word(text)))


def get_found(handler, _query):
    """The room as the projector sees it."""
    picture = handler.studio.finder.picture
    if picture is None:
        handler.refuse(404, "Nobody has looked yet")
    else:
        handler.send(picture, "image/jpeg")


def get_media(handler, path):
    picture = media.thumb(unquote(path))
    if picture is None:
        handler.refuse(404, "No such file")
    else:
        handler.send(picture, "image/jpeg", cache="max-age=3600")


def _length(handler):
    try:
        return int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        return 0


def post_file(handler):
    """A picture or a film. It goes straight to the memory card, because it may be larger than the memory."""
    name = parse_qs(urlparse(handler.path).query).get("name", [""])[0]
    try:
        key = media.add(name, handler.rfile, _length(handler))
    except (OSError, ValueError) as error:
        handler.close_connection = True     # the rest of the file is still on its way
        handler.refuse(400, str(error) if isinstance(error, ValueError) else "The file cannot be saved")
        return
    handler.json({"key": key, "kind": media.kind_of(key), **report(handler.studio)})


def post_photo(handler):
    """A photo of the markers."""
    length = _length(handler)
    if not 0 < length <= LARGEST_PHOTO or handler.studio.finder.state != "photo":
        handler.close_connection = True
        handler.refuse(409, "The projection does not show the markers any more. Begin again." if 0 < length <= LARGEST_PHOTO else "The photo is too large")
        return
    if not handler.studio.finder.photo(handler.rfile.read(length)):
        handler.refuse(409, "Begin again")
        return
    handler.json(report(handler.studio))


UPLOADS = {"/api/file": post_file, "/api/photo": post_photo}
