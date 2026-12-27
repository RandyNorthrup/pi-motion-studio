"""The room behind the shapes of the Mapping page: live video of a camera at the Raspberry Pi, or a picture of it, or a photo.

A camera gives finished JPEGs. They are handed on as they are, because the Raspberry Pi has no time to open and to pack each of
them. There is one reader for all who look, and it stops soon after the last one has left. The page itself bends the picture so
that the projection fits its canvas. For that it needs to know where the camera sees the four corners of the projection. The
projector shows its markers for a moment, and they tell. Where that does not work, somebody drags the corners into place.
"""

from contextlib import contextmanager
from io import BytesIO
import logging
import socket
import threading
import time

import numpy as np
from PIL import Image

from .. import config
from ..lightshow import finder
from ..lightshow.mapping import Mistake, convex

log = logging.getLogger(__name__)

WIDE, HIGH, EACH = 1280, 720, 0.095     # the size that a camera is asked for, and the seconds between two of its pictures
REST = 4.0                  # seconds without anybody who looks until the camera is free again
SILENT = 6.0                # seconds without a picture until those who look give up
LARGEST_PICTURE = 6_000_000
LARGEST_PHOTO = 30_000_000
KEPT = 96 * 1024            # bytes that the system may hold back for a slow device. More would only make the video late
MOST_VIEWERS = 8
PATIENCE, TRIES = 0.6, 4.0  # seconds until a camera has got used to the light, and how long it may look for the markers
LIGHT, AGAIN = 60.0, 12.0   # seconds that the room is lit at most, and without a page that still asks for it
PHOTO_TIME, FRAME_TIME = 600.0, 180.0   # seconds that the markers wait for a photo, and the bright border for somebody who drags corners
FLAT = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]     # the corners of the projection in a picture that shows nothing else
LIVE = "only the show may appear on the projection now. Change that first: System, In front of people"
BOUNDARY = b"next-picture"


def _tables():
    """The Huffman tables that every JPEG has unless it says something else. Many cameras leave them out, and not every browser knows them."""
    file, found, at = BytesIO(), b"", 2
    Image.new("RGB", (16, 16)).save(file, "JPEG")
    data = file.getvalue()
    while data[at + 1] != 0xDA:
        size = 2 + int.from_bytes(data[at + 2:at + 4], "big")
        found += data[at:at + size] if data[at + 1] == 0xC4 else b""
        at += size
    return found


TABLES = _tables()


def whole(data):
    """A JPEG of a camera as every browser understands it, or None if it is none."""
    end = data.rfind(b"\xff\xd9")
    if data[:2] != b"\xff\xd8" or end < 0 or end > LARGEST_PICTURE:
        return None
    at = 2
    while data[at + 1] != 0xDA:         # the parts before the picture itself
        if data[at + 1] == 0xC4:
            return data[:end + 2]
        at += 2 + int.from_bytes(data[at + 2:at + 4], "big")
        if at + 4 > end or data[at] != 0xFF:
            return None
    return data[:at] + TABLES + data[at:end + 2]


class Webcam:
    """A camera that gives JPEGs. One that cannot do that is asked for small pictures, which are packed here."""

    def __init__(self, number):
        finder.load()
        cv2 = finder.cv2
        self.camera, self.due = finder.Camera(number), 0.0      # opened as for the finder, which knows what cameras need
        self.reader = self.camera.reader
        self.reader.set(cv2.CAP_PROP_FPS, 10)
        self.reader.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        self.packs = False

    def read(self):
        """The next picture. This waits for the camera, and leaves out what comes too often."""
        cv2 = finder.cv2
        until = time.monotonic() + SILENT
        while (now := time.monotonic()) < until:
            if not self.reader.grab():
                raise OSError("The camera gives no picture any more. Is it still connected?")
            if now < self.due:
                continue
            good, frame = self.reader.retrieve()
            self.due = max(now, self.due + EACH) if self.due else now + EACH
            if not good or frame is None:
                continue
            if not self.packs:
                picture = whole(frame.tobytes()) if frame.dtype == np.uint8 and frame.size < LARGEST_PICTURE and 1 in frame.shape[:2] else None
                if picture:
                    return picture
                if frame.ndim < 3 or frame.shape[2] != 3:       # it does not give JPEGs, so OpenCV has to translate
                    self.packs = True
                    self.reader.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                    self.reader.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                    self.reader.set(cv2.CAP_PROP_CONVERT_RGB, 1)
                    continue
            good, picture = cv2.imencode(".jpg", frame, (cv2.IMWRITE_JPEG_QUALITY, 75))
            if good:
                return picture.tobytes()
        raise OSError("The camera gives pictures that nobody can read.")

    def close(self):
        self.camera.close()


class Video:
    """The newest picture of one camera, for everybody who looks at it."""

    def __init__(self, opened=Webcam, rest=REST):
        self.opened, self.rest = opened, rest
        self.camera, self.problem = "", ""
        self._news, self._thread, self._picture, self._number = threading.Condition(), None, None, 0
        self._viewers, self._left, self._over = 0, 0.0, False

    @property
    def on(self):
        """The number of the camera that is in use, or ""."""
        return self.camera if self._thread is not None else ""

    @contextmanager
    def look(self, camera):
        """A function that waits for the next picture and returns it, or None if there will be none. Another camera takes the place of the one before."""
        with self._news:
            if self._viewers >= MOST_VIEWERS:
                raise OSError("Too many devices are looking already.")
            if self._thread is not None and (self.camera != camera or self._over):
                self._leave()
                if self._thread is not None:
                    raise OSError("The camera is still busy. Try again in a moment.")
            if self._thread is None:
                self.camera, self.problem, self._picture, self._over = camera, "", None, False
                self._thread = threading.Thread(target=self._read, daemon=True, name="camera")
                self._thread.start()
            self._viewers += 1
            mine = self._thread
        seen = 0

        def following(younger=0.0):
            """The next picture that was taken at least ``younger`` seconds after this call."""
            nonlocal seen
            until = time.monotonic() + younger
            with self._news:
                self._news.wait_for(lambda: self._thread is not mine or self._picture is not None and self._number > seen and self._picture[1] >= until, SILENT + younger)
                if self._thread is not mine or self._picture is None or self._number <= seen:
                    if self.problem and self._thread is None:
                        raise OSError(self.problem)
                    return None
                seen = self._number
                return self._picture[0]
        try:
            yield following
        finally:
            with self._news:
                self._viewers, self._left = self._viewers - 1, time.monotonic()

    def leave(self):
        """Make the camera free for somebody else, and wait until it is."""
        with self._news:
            self._leave()

    def _leave(self):
        self._over = True
        self._news.wait_for(lambda: self._thread is None, 8.0)

    def _read(self):
        source = None
        try:
            source = self.opened(self.camera)
            while not self._over:
                picture = source.read()
                with self._news:
                    self._picture, self._number = (picture, time.monotonic()), self._number + 1
                    self._news.notify_all()
                    if not self._viewers and time.monotonic() - self._left > self.rest:
                        self._over = True       # whoever comes now needs a new reader
        except (OSError, ValueError) as error:
            log.warning("camera %s: %s", self.camera, error)
            self.problem = str(error)
        except Exception:  # whatever the camera sends must not stop the studio
            log.exception("camera %s", self.camera)
            self.problem = "The camera does not work here."
        finally:
            if source is not None:
                source.close()
            with self._news:
                self._thread = self._picture = None
                self._news.notify_all()


class Room:
    """What the page can show behind the shapes. ``still`` is the last picture: its JPEG, a number that tells it from others, and the corners of the projection in it."""

    def __init__(self, studio, opened=Webcam, cameras=None):
        self.studio, self.cameras = studio, cameras or finder.cameras
        self.video = Video(opened)
        self.still, self.number, self.still_corners = None, 0, None
        self._light, self._lit, self._asked = None, 0.0, 0.0        # the white picture while the room is lit, since when, and when a page has last asked for it
        studio.finder.free = self.video.leave
        self.corners = {str(name): corners for name, corners in (config.load().get("camera_corners") or {}).items() if _good(corners)}

    # -- cameras -------------------------------------------------------------------------------------
    @staticmethod
    def _names(found):
        """How each camera is called in the settings file, by its number. Two of the same kind also have their number there."""
        names = [camera["name"] for camera in found]
        return {camera["id"]: camera["name"] if names.count(camera["name"]) == 1 else f"{camera['name']} {camera['id']}" for camera in found}

    def _name(self, camera):
        name = self._names(self.cameras()).get(camera)
        if name is None:
            raise Mistake("this camera is not there any more")
        return name

    def report(self):
        found = self.cameras()
        names = self._names(found)
        return {"works": finder.works(), "cameras": [{**camera, "corners": self.corners.get(names[camera["id"]])} for camera in found],
                "camera": self.video.on, "still": self.number, "corners": self.still_corners, "light": round(self.lit())}

    def keep(self, camera, corners):
        """Remember where a camera sees the corners of the projection."""
        self.corners[self._name(camera)] = corners
        config.update(camera_corners=self.corners)

    # -- what the projection shows meanwhile ------------------------------------------------------------
    def _free(self):
        """Raise Mistake if the projection belongs to the audience, or to the finder."""
        if self.studio.live:
            raise Mistake(LIVE)
        if self.studio.finder.state:
            raise Mistake("the studio is looking for shapes at the moment")

    def show(self, pattern, seconds):
        self._free()
        self._light = None
        self.studio.finder.put(pattern, seconds)

    def dark(self):
        """Back to the show."""
        self._light = None
        self.studio.finder.put(None)

    def lit(self):
        """For how many seconds the room is still lit."""
        ours = self._light is not None and self.studio.finder._put is self._light
        return max(0.0, self._lit + LIGHT - time.monotonic()) if ours else 0.0

    def light(self, on):
        """Light the room, or go on with that. It ends by itself, also if the page goes away without a word."""
        if not on:
            if self.lit():
                self.dark()
            return
        if not self.lit():
            self._free()
            self._light, self._lit = finder.light(), time.monotonic()
        self.studio.finder.put(self._light, min(AGAIN, self._lit + LIGHT - time.monotonic()))

    # -- lining up, and pictures ----------------------------------------------------------------------------
    def line_up(self, camera):
        """Let the camera find the corners of the projection by itself."""
        self._name(camera)
        self._free()
        finder.load()
        pattern, found = finder.markers(), None
        with self.video.look(camera) as following:
            if following() is None:
                raise Mistake("the camera gives no picture")
            self.show(pattern, 15.0)
            try:
                if not self.studio.finder.has(pattern):
                    raise Mistake("the projection does not show the markers. Perhaps somebody has pressed a button there")
                began = wait = time.monotonic()
                while found is None and wait - began < TRIES:
                    picture = following(PATIENCE if wait == began else 0.0)
                    if picture is None:
                        raise Mistake("the camera gives no picture any more")
                    try:
                        found = finder.edges_of_light(finder.read_photo(picture))
                    except ValueError as error:
                        log.info("camera %s: %s", camera, error)
                    wait = time.monotonic()
            finally:
                self.dark()
        if found is None:
            raise Mistake("the camera does not see enough of the markers. It has to see the whole projection")
        self.keep(camera, found)

    def take(self, camera):
        """One picture of a camera, with light in the room if the projection is free for that."""
        name, pattern = self._name(camera), None
        if not self.studio.live and not self.studio.finder.state and not self.lit():
            pattern = finder.light()
        with self.video.look(camera) as following:
            if following() is None:
                raise Mistake("the camera gives no picture")
            if pattern is not None:
                self.show(pattern, 8.0)
                self.studio.finder.has(pattern)
            try:
                picture = following(0.0 if pattern is None else PATIENCE * 2)
            finally:
                if pattern is not None:
                    self.dark()
        if picture is None:
            raise Mistake("the camera gives no picture any more")
        self._keep_still(picture, self.corners.get(name))

    def photo(self, data):
        """A photo of a phone or a tablet. If it shows the markers, it is bent to what the projector sees, and the markers are taken out."""
        photo, corners = finder.read_photo(data), None
        try:
            finder.load()
            photo, corners = finder.flatten(photo)[0], FLAT
        except ValueError as error:
            log.info("photo: %s", error)
        self.dark()
        file, image = BytesIO(), Image.fromarray(photo)
        image.thumbnail((1600, 1600))
        image.save(file, "JPEG", quality=85)
        self._keep_still(file.getvalue(), corners)

    def _keep_still(self, picture, corners):
        self.still, self.still_corners = picture, corners
        self.number += 1


def _good(corners):
    """Whether these can be the four corners of the projection in a picture."""
    try:
        points = [(float(x), float(y)) for x, y in corners]
    except (TypeError, ValueError):
        return False
    return len(points) == 4 and all(-1 <= value <= 2 for point in points for value in point) and convex(points)


# -- requests -----------------------------------------------------------------------------------------------------------------
def _by_hand(room, data):
    corners = data.get("corners")
    if not _good(corners):
        raise Mistake("the corners do not lie on a flat surface")
    corners = [[round(float(x), 5), round(float(y), 5)] for x, y in corners]
    if data.get("camera"):
        room.keep(data["camera"], corners)
    elif room.still is None:
        raise Mistake("there is no picture yet")
    else:
        room.still_corners = corners
    room.dark()


def _markers(room, _data):
    """Get ready for a photo of a phone."""
    finder.load()
    room.show(finder.markers(), PHOTO_TIME)


ACTIONS = {
    "line up": lambda room, data: room.line_up(str(data.get("camera"))), "take": lambda room, data: room.take(str(data.get("camera"))),
    "corners": _by_hand, "markers": _markers, "frame": lambda room, _data: room.show(finder.frame(), FRAME_TIME),
    "light": lambda room, data: room.light(data.get("on") is True), "dark": lambda room, _data: room.dark(),
}


def get_camera(handler, _query):
    handler.json(handler.room.report())


def post_camera(handler, data):
    room, action = handler.room, ACTIONS.get(data.get("do"))
    if action is None:
        handler.refuse(400, "Unknown action")
        return
    try:
        action(room, data)
    except (Mistake, OSError, ValueError) as error:
        said = str(error)
        handler.refuse(409, said[:1].upper() + said[1:])
        return
    handler.json(room.report())


def get_still(handler, _query):
    if handler.room.still is None:
        handler.refuse(404, "There is no picture yet")
    else:
        handler.send(handler.room.still, "image/jpeg")


def post_room(handler):
    """A photo to draw on."""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if not 0 < length <= LARGEST_PHOTO:
        handler.close_connection = True
        handler.refuse(413 if length > 0 else 400, "The photo is too large" if length > 0 else "There is no photo")
        return
    try:
        handler.room.photo(handler.rfile.read(length))
    except ValueError as error:
        handler.refuse(409, str(error))
        return
    handler.json(handler.room.report())


def get_video(handler, query):
    """The pictures of a camera one after the other, until the page is closed, the camera is gone, or somebody wants another one."""
    room, camera = handler.room, query.get("id", [""])[0]
    if handler.command == "HEAD":
        handler.refuse(405, "Ask for the video itself")
        return
    try:
        room._name(camera)
        if handler.studio.finder.state == "camera":
            raise Mistake("the studio is looking for shapes with the camera at the moment")
        with room.video.look(camera) as following:
            picture = following()
            if picture is None:
                raise Mistake("the camera gives no picture")
            _hand_on(handler, following, picture)
    except (Mistake, OSError) as error:
        if not handler.close_connection:
            said = str(error)
            handler.refuse(503, said[:1].upper() + said[1:])
        else:
            log.debug("the video of a camera has ended: %s", error)


def _hand_on(handler, following, picture):
    handler.close_connection = True
    handler.send_response(200)
    for name, value in ("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY.decode()}"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close"):
        handler.send_header(name, value)
    handler.end_headers()
    out = handler.connection
    out.settimeout(8.0)
    out.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    out.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, KEPT)
    out.sendall(b"--" + BOUNDARY)
    while picture is not None and handler.studio.running:
        # The line that ends a picture goes out with it, or a browser would wait for the next one before it shows this one.
        out.sendall(b"\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%b\r\n--%b" % (len(picture), picture, BOUNDARY))
        picture = following()


UPLOADS = {"/api/room": post_room}
