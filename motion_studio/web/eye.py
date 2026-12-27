"""What is on the projection right now, as a video for the page.

Pi Home makes it (see its pi_home_eye), once for everybody who looks. This only lets people in and
hands it on. Without Pi Home there is none, and the page shows the small picture of the visual.
"""

import json
import logging
from pathlib import Path
import socket

log = logging.getLogger(__name__)

EYES = Path("/run/pi-home-eye-small.sock"), Path("/run/pi-home-eye.sock")        # the small picture leaves the graphics chip to the show. An older Pi Home only has the large one
START = 15.0            # seconds that the video may take to begin
CHUNK = 65_536
KEPT = 96 * 1024        # bytes that the system may hold back for a slow device. More would only make the video late


def there():
    return any(path.exists() for path in EYES)


def look():
    """A line to the video."""
    line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        line.settimeout(START)
        line.connect(str(next((path for path in EYES if path.exists()), EYES[0])))
    except OSError:
        line.close()
        raise
    return line


def _facts(line):
    """What comes before the video, and the beginning of it."""
    head = b""
    while b"\n" not in head:
        piece = line.recv(CHUNK)
        if not piece or len(head) > CHUNK:
            raise ValueError("it says nothing")
        head += piece
    facts, _, rest = head.partition(b"\n")
    return json.loads(facts)["codecs"], rest


def get_eye(handler, _query):
    """Hand the video on until the page is closed, or the studio."""
    if handler.command == "HEAD":
        handler.refuse(405, "Ask for the video itself")
        return
    try:
        line = look()
    except (OSError, AttributeError) as error:      # Windows has no such lines
        log.info("no video of the projection: %s", error)
        handler.refuse(503, "There is no video at the moment")
        return
    with line:
        try:
            facts = _facts(line)
        except (OSError, ValueError, KeyError) as error:
            log.info("no video of the projection: %s", error)
            facts = None
        if facts:
            _hand_on(handler, line, *facts)
    if not facts:       # only now, because the page may ask again at once, and by then the line has to be free
        handler.refuse(503, "There is no video at the moment")


def _hand_on(handler, line, codecs, piece):
    handler.close_connection = True
    handler.send_response(200)
    for name, value in ("Content-Type", f'video/mp4; codecs="{codecs}"'), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close"):
        handler.send_header(name, value)
    handler.end_headers()
    out = handler.connection
    out.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    out.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, KEPT)
    try:
        out.sendall(piece)          # maybe nothing yet
        while handler.studio.running and (piece := line.recv(CHUNK)):
            out.sendall(piece)
    except OSError as error:        # the page is closed, or the network is gone
        log.debug("the video has ended: %s", error)
