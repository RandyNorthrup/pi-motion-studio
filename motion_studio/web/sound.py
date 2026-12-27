"""The sound mixer for the page: what somebody changes there, and the meters."""

import json
import socket
import time

METERS = 1 / 14         # seconds between two looks at the meters
LONGEST = 600.0         # seconds until the page has to ask again
KEPT = 4096             # bytes that the system may hold back for a slow device. More would only make the meters late


class Refused(ValueError):
    """What somebody wants is not possible, and why. ``code`` is for the browser: 409 if it would be right at another time."""

    def __init__(self, why, code=400):
        super().__init__(why)
        self.code = code


def _known(things, number):
    if number not in things:
        raise Refused("This is not there any more")
    return number


def _switch(data):
    if not isinstance(data.get("on"), bool):
        raise Refused("on must be true or false")
    return data["on"]


def _changes(data):
    if not isinstance(data.get("set"), dict):
        raise Refused("There is nothing to set")
    return data["set"]


def _act(studio, data):  # noqa: C901, PLR0912 (a table of what there is)
    """Do what the page asks for. Returns what to tell somebody who may not expect all of it, or nothing."""
    ears, sounds, action, number = studio.ears, studio.sounds, data.get("action"), str(data.get("id", ""))
    devices = [speaker.id for speaker in ears.speakers]
    channels = {one["id"]: one for one in ears.channels()}
    if action == "auto":
        return ears.lead(_switch(data) if "on" in data else True)
    if action == "picture":
        return ears.show(_known(channels, number), _switch(data))
    if action == "mend":
        ears.mend()
    elif action == "set":
        sounds.set(_known(channels, number), **_changes(data))
    elif action == "only":          # this one alone
        names = {sound.id: sound.name for sound in ears.found}
        studio.choose_input(_known(names, number), names[number])
    elif action == "use":           # a computer that nobody has chosen before
        names = {sound.id: sound.name for sound in ears.found}
        studio.know(_known(names, number), names[number])
        ears.look()
    elif action == "default":
        sounds.restore(_known(channels, number))
    elif action == "remove":
        if channels[_known(channels, number)]["there"]:
            raise Refused("Unplug it first", 409)
        sounds.forget(number)
    elif action == "output":
        sounds.switch(_known(devices, number), _switch(data), ears.speakers)
    elif action == "usual":
        sounds.play_to(None)
    elif action == "way":
        sounds.set_way(_known(devices, number), **_changes(data))
    elif action == "master":
        sounds.set_master(data.get("level"))
    elif action == "test":
        if not ears.test(number and _known(devices, number)):
            raise Refused("This output is busy, or nothing is connected to it", 409)
    elif action == "click":
        ears.click(_switch(data))
    elif action == "scan":
        ears.look(again=True)
    elif action == "visible":
        if not (ears.bluetooth and ears.bluetooth.show(_switch(data))):
            raise Refused("Bluetooth is not available", 409)
    elif action == "forget":
        if not (ears.bluetooth and ears.bluetooth.forget(number)):
            raise Refused("This is not there any more")
        sounds.forget(f"phone:{number}")
        ears.look()
    else:
        raise Refused("Unknown action")
    return ""


def post_audio(handler, data):
    try:
        said = _act(handler.studio, data)
    except (ValueError, TypeError, OverflowError) as error:
        handler.refuse(getattr(error, "code", 400), str(error) or "That is not possible")
        return
    handler.json({"ok": True, "says": said})


def get_meters(handler, _query):
    """One line for each look, until the page is closed. That needs a fraction of what a question for each of them would."""
    if handler.command == "HEAD":
        handler.refuse(405, "Ask for the meters themselves")
        return
    handler.close_connection = True
    handler.send_response(200)
    for name, value in ("Content-Type", "application/x-ndjson"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close"):
        handler.send_header(name, value)
    handler.end_headers()
    studio, until = handler.studio, time.monotonic() + LONGEST
    try:
        handler.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, KEPT)
        while studio.running and time.monotonic() < until:
            handler.wfile.write(json.dumps(studio.ears.meters(), separators=(",", ":")).encode() + b"\n")
            time.sleep(METERS)
    except OSError:
        pass            # the page is closed
