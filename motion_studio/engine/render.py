"""Batched GLES2 renderer.

Nothing is drawn at once. Every call writes vertices into one buffer and notes
a command, and draws that follow each other with the same image become one. At
the end of the frame the buffer is sent in one piece and the commands run:

* ``quad`` places a single image. ``sprites``, ``points`` and ``mesh`` take
  NumPy arrays and put hundreds of objects into one draw call.
* ``fullscreen`` runs a shader over the whole picture, ``globe`` over a sphere,
  ``grid`` over a net of points that may bend an image.
* ``draw_to`` directs drawing to an offscreen image. These run before anything
  on the display, because the Pi pays dearly for every change of target.

The recorded commands also repeat the picture at 160 x 90 for the tracking.

All colors are premultiplied. A vertex alpha of zero with a non-zero color is
therefore additive light, so glows and solid sprites can share a batch.
"""

import ctypes as C
from itertools import repeat
import logging
import math
import struct

import numpy as np
import pygame

from . import gl as G

log = logging.getLogger(__name__)

SCREEN_W, SCREEN_H = 1280, 720
READ_W, READ_H = 160, 90
MAX_QUADS, MAX_POINTS = 16000, 8000  # in one frame; 16-bit indices allow 16384 quads
UNITS = 8                            # images that a shader can use at once, as t0 to t7
FEW = 12                             # up to here, single quads are quicker than arrays

_QUAD = struct.Struct("<" + "4f4B" * 4)
_POINT_SIZE = 16
_CORNERS_X = np.array([-0.5, 0.5, -0.5, 0.5], np.float32)
_CORNERS_Y = np.array([-0.5, -0.5, 0.5, 0.5], np.float32)
_WHITE = (255, 255, 255)
_QUADS, _POINTS, _FULL, _GLOBE, _GRID = range(5)  # kinds of commands

_SPRITE_VS = """
attribute vec2 a_pos; attribute vec2 a_uv; attribute vec4 a_rgba;
uniform vec4 u_view; varying vec2 uv; varying vec4 rgba;
void main() { uv = a_uv; rgba = a_rgba; gl_Position = vec4(a_pos * u_view.xy + u_view.zw, 0.0, 1.0); }
"""
_SPRITE_FS = """
precision mediump float; varying vec2 uv; varying vec4 rgba; uniform sampler2D t0;
void main() { gl_FragColor = texture2D(t0, uv) * rgba; }
"""
_POINT_VS = """
attribute vec3 a_pos; attribute vec4 a_rgba; uniform vec4 u_view; uniform float u_scale; varying vec4 rgba;
void main() { rgba = a_rgba; gl_PointSize = a_pos.z * u_scale; gl_Position = vec4(a_pos.xy * u_view.xy + u_view.zw, 0.0, 1.0); }
"""
_POINT_FS = """
precision mediump float; varying vec4 rgba; uniform sampler2D t0;
void main() { gl_FragColor = texture2D(t0, gl_PointCoord) * rgba; }
"""
_FULL_VS = """
attribute vec2 a_pos; uniform float u_flip; uniform vec2 u_rows; varying vec2 uv;
void main() {
  uv = vec2(a_pos.x * 0.5 + 0.5, mix(u_rows.x, u_rows.y, 0.5 - 0.5 * a_pos.y));
  gl_Position = vec4(a_pos.x, (1.0 - 2.0 * uv.y) * u_flip, 0.0, 1.0);
}
"""
_GLOBE_VS = """
attribute vec3 a_pos; attribute vec2 a_uv; varying vec2 uv; varying vec3 normal;
uniform vec3 row0; uniform vec3 row1; uniform vec3 row2; uniform vec4 u_place; uniform float u_flip;
void main() {
  vec3 p = vec3(dot(row0, a_pos), dot(row1, a_pos), dot(row2, a_pos)); normal = p; uv = a_uv;
  vec2 at = u_place.xy + p.xy * u_place.zw * (3.6 / (3.6 - p.z));
  gl_Position = vec4(at.x, at.y * u_flip, 0.0, 1.0);
}
"""
_GRID_VS = """
attribute vec2 a_pos; attribute vec2 a_uv; uniform vec4 u_view; varying vec2 uv; varying vec2 spot;
void main() { uv = a_uv; spot = a_pos / vec2(1280.0, 720.0); gl_Position = vec4(a_pos * u_view.xy + u_view.zw, 0.0, 1.0); }
"""
GLOBE_EYE = 3.6  # distance of the eye in globe radii, as in the shader above
_COPY_FS = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform vec3 u_tint;
void main() { gl_FragColor = vec4(texture2D(t0, uv).rgb * u_tint, 1.0); }
"""


def _pointer(array):
    return array.ctypes.data_as(C.c_void_p)


def corners(uv):
    """Texture coordinates of the four corners, for ``sprites``, from (..., 4) rows of u0, v0, u1, v1."""
    uv = np.asarray(uv, np.float32)
    return uv[..., (0, 1, 2, 1, 0, 3, 2, 3)].reshape(*uv.shape[:-1], 4, 2)


def each(value, n):
    """The value for each of n objects, as plain numbers."""
    if isinstance(value, np.ndarray):
        return value.tolist() if value.ndim and len(value) == n else repeat(value.item())
    return value if isinstance(value, list) else repeat(value)


def each_color(color, n):
    """The color for each of n objects."""
    if isinstance(color, np.ndarray):
        return color.tolist() if color.ndim == 2 else repeat(color.tolist())
    return repeat(color)


class Shader:
    """A linked program with cached uniform locations. With an ``owner``, it goes when nobody holds it any more."""

    def __init__(self, gl, vertex, fragment, attributes=("a_pos", "a_uv", "a_rgba"), owner=None):
        self.gl, self.owner = gl, owner
        self.program = gl.glCreateProgram()
        for kind, source in ((G.VERTEX_SHADER, vertex), (G.FRAGMENT_SHADER, fragment)):
            shader = gl.glCreateShader(kind)
            text = C.c_char_p(source.strip().encode("ascii"))
            gl.glShaderSource(shader, 1, C.byref(text), None)
            gl.glCompileShader(shader)
            self._check(gl.glGetShaderiv, gl.glGetShaderInfoLog, shader, G.COMPILE_STATUS)
            gl.glAttachShader(self.program, shader)
            gl.glDeleteShader(shader)
        for index, name in enumerate(attributes):
            gl.glBindAttribLocation(self.program, index, name.encode())
        gl.glLinkProgram(self.program)
        self._check(gl.glGetProgramiv, gl.glGetProgramInfoLog, self.program, G.LINK_STATUS)
        self._locations = {}
        gl.glUseProgram(self.program)
        for unit in range(UNITS):
            gl.glUniform1i(self.location(f"t{unit}"), unit)

    @staticmethod
    def _check(query, log, name, status):
        ok = C.c_int()
        query(name, status, C.byref(ok))
        if not ok.value:
            text = C.create_string_buffer(4096)
            log(name, 4096, None, text)
            raise G.GLError(text.value.decode(errors="replace"))

    def location(self, name):
        if name not in self._locations:
            self._locations[name] = self.gl.glGetUniformLocation(self.program, name.encode())
        return self._locations[name]

    def set(self, **uniforms):
        for name, value in uniforms.items():
            where = self.location(name)
            if isinstance(value, np.ndarray):  # (n, 4) vectors or (n, 4, 4) matrices, column by column
                if value.ndim == 2:
                    self.gl.glUniform4fv(where, len(value), _pointer(value))
                else:
                    self.gl.glUniformMatrix4fv(where, len(value), 0, _pointer(value))
            elif isinstance(value, (tuple, list)):
                getattr(self.gl, f"glUniform{len(value)}f")(where, *value)
            else:
                self.gl.glUniform1f(where, value)

    def __del__(self):
        if getattr(self, "owner", None) is not None:
            self.owner.discard_program(self.program)


class Texture:
    """An image on the graphics chip."""

    uv = (0.0, 0.0, 1.0, 1.0)
    corners = corners(uv)

    def __init__(self, renderer, width, height, fmt=G.RGBA, *, mipmap=False, repeat=False, smooth=True):
        self.ren, self.width, self.height, self.fmt = renderer, width, height, fmt
        self.mipmap, self.repeat, self.smooth = mipmap, repeat, smooth
        # Streaming textures rotate through several names. Updating a name the
        # GPU still reads would stall the frame until it has finished.
        self._names, self._sized = [renderer.gl.one(renderer.gl.glGenTextures)], set()
        self.name, self.whole = self._names[0], self

    @classmethod
    def from_array(cls, renderer, pixels, *, mipmap=False, repeat=False, smooth=True):
        """Upload bytes: (h, w) gray, (h, w, 2) premultiplied gray and alpha, (h, w, 3) RGB or (h, w, 4) premultiplied RGBA."""
        pixels = np.ascontiguousarray(pixels, np.uint8)
        fmt = G.LUMINANCE if pixels.ndim == 2 else (G.LUMINANCE_ALPHA, G.RGB, G.RGBA)[pixels.shape[2] - 2]
        tex = cls(renderer, pixels.shape[1], pixels.shape[0], fmt, mipmap=mipmap, repeat=repeat, smooth=smooth)
        tex._upload(pixels)
        return tex

    def _upload(self, pixels):
        gl = self.ren.gl
        self.ren.bind(0, self.name)
        if self.name in self._sized:
            gl.glTexSubImage2D(G.TEXTURE_2D, 0, 0, 0, self.width, self.height, self.fmt, G.UNSIGNED_BYTE, _pointer(pixels))
        else:
            wrap = G.REPEAT if self.repeat else G.CLAMP
            plain = G.LINEAR if self.smooth else G.NEAREST
            for key, value in ((G.MIN_FILTER, G.LINEAR_MIPMAP_NEAREST if self.mipmap else plain),
                               (G.MAG_FILTER, plain), (G.WRAP_S, wrap), (G.WRAP_T, wrap)):
                gl.glTexParameteri(G.TEXTURE_2D, key, value)
            gl.glTexImage2D(G.TEXTURE_2D, 0, self.fmt, self.width, self.height, 0, self.fmt, G.UNSIGNED_BYTE, _pointer(pixels))
            self._sized.add(self.name)
        if self.mipmap:
            gl.glGenerateMipmap(G.TEXTURE_2D)

    def update(self, pixels):
        """Replace the whole image, at most once per frame."""
        pixels = np.ascontiguousarray(pixels, np.uint8)
        if pixels.shape[:2] != (self.height, self.width):
            raise ValueError("the update must keep the size")
        if len(self._names) < 3:
            self._names.append(self.ren.gl.one(self.ren.gl.glGenTextures))
        self.name = self._names[(self._names.index(self.name) + 1) % len(self._names)]
        self._upload(pixels)

    def __del__(self):
        ren = getattr(self, "ren", None)
        if ren is not None:
            ren.discard(self._names)


class Region:
    """A part of an image that never changes, usable like a texture. Neighbors in one image share draw calls."""

    def __init__(self, tex, uv, width, height, whole=None):
        self.tex, self.name, self.uv, self.corners = tex, tex.name, uv, corners(uv)
        self.width, self.height = width, height
        self.whole = whole  # the same image on its own, for ``points``


class Target:
    """An offscreen image that can be drawn to and then used as a texture."""

    def __init__(self, renderer, width, height, *, repeat=False):
        self.ren = renderer
        self.tex = Texture(renderer, width, height, G.RGBA, repeat=repeat)
        self.tex._upload(np.zeros((height, width, 4), np.uint8))
        gl = renderer.gl
        self.fbo = gl.one(gl.glGenFramebuffers)
        gl.glBindFramebuffer(G.FRAMEBUFFER, self.fbo)
        gl.glFramebufferTexture2D(G.FRAMEBUFFER, G.COLOR_ATTACHMENT0, G.TEXTURE_2D, self.tex.name, 0)
        status = gl.glCheckFramebufferStatus(G.FRAMEBUFFER)
        gl.glBindFramebuffer(G.FRAMEBUFFER, 0)
        if status != G.FRAMEBUFFER_COMPLETE:
            raise G.GLError(f"framebuffer status {status:#x}")

    def __del__(self):
        if hasattr(self, "fbo"):
            self.ren.discard([self.fbo], framebuffer=True)


class Renderer:
    def __init__(self, *, hidden=False, vsync=True):
        self.gl = gl = G.open_context(SCREEN_W, SCREEN_H, hidden=hidden, vsync=vsync)
        self.draw_calls = 0
        self.description = gl.glGetString(G.RENDERER).decode(errors="replace")
        self._dead, self._dead_targets, self._dead_programs = [], [], []
        self._bound = {}
        self._program = None
        self._attributes = 0
        # One buffer for all quads of a frame and one for all points, seen as bytes, numbers and colors.
        self._quads, self._points = bytearray(MAX_QUADS * _QUAD.size), bytearray(MAX_POINTS * _POINT_SIZE)
        self._quad_floats = np.frombuffer(self._quads, np.float32).reshape(MAX_QUADS, 4, 5)
        self._quad_colors = np.frombuffer(self._quads, np.uint32).reshape(MAX_QUADS, 4, 5)[:, :, 4]
        self._quad_rows = np.frombuffer(self._quads, np.uint32).reshape(MAX_QUADS, 20)
        self._point_floats = np.frombuffer(self._points, np.float32).reshape(MAX_POINTS, 4)
        self._point_colors = np.frombuffer(self._points, np.uint32).reshape(MAX_POINTS, 4)[:, 3:]
        self._sources_at = _pointer(self._quad_floats), _pointer(self._point_floats)
        self._used = [0, 0]                    # quads, points
        self._last = None                      # the command that the next draw may extend
        self._unit = 0
        gl.glPixelStorei(G.UNPACK_ALIGNMENT, 1)
        gl.glPixelStorei(G.PACK_ALIGNMENT, 1)
        gl.glBlendFunc(G.ONE, G.ONE_MINUS_SRC_ALPHA)
        self._sprite = Shader(gl, _SPRITE_VS, _SPRITE_FS)
        self._point = Shader(gl, _POINT_VS, _POINT_FS, ("a_pos", "a_unused", "a_rgba"))
        self._effects = {}
        self._sphere, self._grids = None, {}
        self._copy = self.shader(_COPY_FS)
        self._full_vbo, self._index = gl.one(gl.glGenBuffers), gl.one(gl.glGenBuffers)
        self._buffers = gl.one(gl.glGenBuffers), gl.one(gl.glGenBuffers)
        self._waiting = [[None, None, []]]     # passes to run: target, clear color, commands
        self._shown = []                       # commands of this frame that already are on the display
        self._background = (0, 0, 0, 255)
        corners = np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32)
        gl.glBindBuffer(G.ARRAY_BUFFER, self._full_vbo)
        gl.glBufferData(G.ARRAY_BUFFER, corners.nbytes, _pointer(corners), G.STATIC_DRAW)
        order = np.arange(MAX_QUADS, dtype=np.uint32)[:, None] * 4 + np.array([0, 1, 2, 2, 1, 3], np.uint32)
        order = order.astype(np.uint16).ravel()
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, self._index)
        gl.glBufferData(G.ELEMENT_ARRAY_BUFFER, order.nbytes, _pointer(order), G.STATIC_DRAW)
        # The scene is also copied to a tiny image. Vision predicts the camera
        # view from it. Reading a copy two frames old never waits for the GPU.
        self._reads = [Target(self, READ_W, READ_H) for _ in range(3)]
        self._read_serial = 0
        self._read_pixels = np.zeros((READ_H, READ_W, 4), np.uint8)
        self._target(None)

    # -- state ---------------------------------------------------------------
    def _compile(self, *source, owner=None):
        self._program = None                   # compiling a shader also selects it
        return Shader(self.gl, *source, owner=owner)

    def shader(self, fragment):
        """Compile a full-screen effect. It receives ``uv`` with v down, and t0..t3."""
        if fragment not in self._effects:
            self._effects[fragment] = self._compile(_FULL_VS, fragment, ("a_pos",))
        return self._effects[fragment]

    def globe_shader(self, fragment):
        """Compile a globe effect. It receives ``uv``, the view-space ``normal``, and t0..t3."""
        if fragment not in self._effects:
            self._effects[fragment] = self._compile(_GLOBE_VS, fragment, ("a_pos", "a_uv"))
        return self._effects[fragment]

    def quad_shader(self, fragment):
        """Compile an effect for quads. It receives ``uv``, the color ``rgba`` of the corners, and t0."""
        if fragment not in self._effects:
            self._effects[fragment] = self._compile(_SPRITE_VS, fragment)
        return self._effects[fragment]

    def grid_shader(self, fragment):
        """Compile an effect for ``grid``. It receives ``uv`` and t0..t3."""
        if fragment not in self._effects:
            self._effects[fragment] = self._compile(_GRID_VS, fragment, ("a_pos", "a_uv"))
        return self._effects[fragment]

    def own_shader(self, fragment, *, grid=False):
        """Compile an effect for ``fullscreen`` or ``grid`` that is not kept for others. For a grid, ``spot`` is the place in the picture."""
        return self._compile(_GRID_VS if grid else _FULL_VS, fragment, ("a_pos", "a_uv") if grid else ("a_pos",), owner=self)

    def bind(self, unit, name):
        if self._unit != unit:
            self.gl.glActiveTexture(G.TEXTURE0 + unit)
            self._unit = unit
        if self._bound.get(unit) != name:
            self.gl.glBindTexture(G.TEXTURE_2D, name)
            self._bound[unit] = name

    def _use(self, shader):
        if self._program is not shader:
            self.gl.glUseProgram(shader.program)
            self._program = shader

    def _arrays(self, mask):
        changed = mask ^ self._attributes
        for index in range(3):
            if changed >> index & 1:
                (self.gl.glEnableVertexAttribArray if mask >> index & 1 else self.gl.glDisableVertexAttribArray)(index)
        self._attributes = mask

    def _target(self, target):
        """Direct drawing to the display, or to an offscreen image with row 0 on top."""
        gl = self.gl
        if target is None:
            gl.glBindFramebuffer(G.FRAMEBUFFER, 0)
            size, self._flip = pygame.display.get_window_size(), 1.0
        else:
            gl.glBindFramebuffer(G.FRAMEBUFFER, target.fbo)
            size, self._flip = (target.tex.width, target.tex.height), -1.0
        gl.glViewport(0, 0, *size)
        self._point_scale = size[0] / SCREEN_W
        self._view = (2 / SCREEN_W, -2 / SCREEN_H * self._flip, -1.0, self._flip)

    def target(self, width, height, *, repeat=False):
        return Target(self, width, height, repeat=repeat)

    def draw_to(self, target, clear=None):
        """Direct what follows to an offscreen target, or back to the display with None."""
        self._waiting.append([target, clear, []])
        self._last = None

    def discard(self, names, framebuffer=False):
        (self._dead_targets if framebuffer else self._dead).extend(names)

    def discard_program(self, name):
        self._dead_programs.append(name)

    # -- recording ---------------------------------------------------------------
    def _reserve(self, kind, name, n, effect=None):
        """Room for n more objects, as the index of the first, or None when the frame is full.

        ``effect`` is a shader other than the usual one, with its values.
        """
        first = self._used[kind]
        if first + n > (MAX_QUADS if kind == _QUADS else MAX_POINTS):
            log.warning("too many objects in one frame, some are missing")
            return None
        self._used[kind] = first + n
        last = self._last
        if last is not None and last[0] == kind and last[1] == name and last[4] is effect:
            last[3] += n
        else:
            self._last = last = [kind, name, first, n, effect]
            self._waiting[-1][2].append(last)
            self.draw_calls += 1
        return first

    def _note(self, *command):
        self._waiting[-1][2].append(command)
        self._last = None
        self.draw_calls += 1

    def quad(self, tex, cx, cy, w, h, angle=0.0, uv=None, color=_WHITE, alpha=1.0, additive=False):
        """Draw one image around its center, with the angle in radians."""
        a = 255 if alpha >= 1 else int(255 * alpha)
        if a <= 0:
            return
        at = self._reserve(_QUADS, tex.name, 1)
        if at is None:
            return
        r, g, b = int(color[0] * a) // 255, int(color[1] * a) // 255, int(color[2] * a) // 255
        if additive:
            a = 0
        hw, hh = w * 0.5, h * 0.5
        if angle:
            c, s = math.cos(angle), math.sin(angle)
            ax, ay, bx, by = hw * c, hw * s, -hh * s, hh * c
        else:
            ax, ay, bx, by = hw, 0.0, 0.0, hh
        u0, v0, u1, v1 = uv or tex.uv
        _QUAD.pack_into(
            self._quads, at * 80,
            cx - ax - bx, cy - ay - by, u0, v0, r, g, b, a,
            cx + ax - bx, cy + ay - by, u1, v0, r, g, b, a,
            cx - ax + bx, cy - ay + by, u0, v1, r, g, b, a,
            cx + ax + bx, cy + ay + by, u1, v1, r, g, b, a,
        )

    def sprites(self, tex, x, y, w, h=None, angle=0.0, *, color=_WHITE, alpha=1.0, corners=None, additive=0.0, shear=None):
        """Draw arrays of images around their centers.

        ``angle`` is in radians. ``color`` is one RGB triple or an (n, 3) array.
        ``corners`` are (n, 4, 2) texture coordinates for images that share a texture.
        """
        x = np.asarray(x, np.float32)
        n = len(x)
        if n == 0:
            return
        if h is None:
            h = w * (tex.height / tex.width)
        if n <= FEW and shear is None and corners is None:
            for values in zip(x.tolist(), each(y, n), each(w, n), each(h, n), each(angle, n), each(alpha, n), each_color(color, n),
                              strict=False):
                self.quad(tex, *values[:5], None, values[6], values[5], bool(additive))
            return
        first = self._reserve(_QUADS, tex.name, n)
        if first is None:
            return
        v = self._quad_floats[first:first + n]
        px, py = self._column(w) * _CORNERS_X, self._column(h) * _CORNERS_Y
        if isinstance(angle, np.ndarray) or angle:
            angle = self._column(angle)
            c, s = np.cos(angle), np.sin(angle)
            px, py = px * c - py * s, px * s + py * c
        if shear is not None:
            # Lean the top edge while the base stays put, for plants in wind.
            px = px - (_CORNERS_Y - 0.5) * self._column(shear)
        v[:, :, 0] = px + x[:, None]
        v[:, :, 1] = py + self._column(y)
        v[:, :, 2:4] = tex.corners if corners is None else corners
        self._quad_colors[first:first + n] = self.tint(n, color, alpha, additive)

    @staticmethod
    def _column(value):
        """An array as a column, to be combined with the four corners. Single numbers stay."""
        return value[:, None] if isinstance(value, np.ndarray) and value.ndim else value

    @staticmethod
    def tint(n, color, alpha, additive=0.0):
        """Premultiplied colors as one number, or as a column of n numbers."""
        many = isinstance(color, np.ndarray) and color.ndim == 2
        if not many and not isinstance(alpha, np.ndarray) and not isinstance(additive, np.ndarray):
            a = max(0.0, min(1.0, alpha))
            r, g, b = (max(0, min(255, int(c * a))) for c in color)
            return r | g << 8 | b << 16 | int(255 * a * (1 - additive)) << 24
        a = np.minimum(np.maximum(np.asarray(alpha, np.float32), 0), 1)
        out = np.empty((n, 4), np.float32)
        out[:, :3] = np.asarray(color, np.float32) * (a[:, None] if a.ndim else a)
        out[:, 3] = 255.0 * a * (1.0 - additive)
        return np.minimum(np.maximum(out, 0), 255).astype(np.uint8).view(np.uint32)

    def keep(self, paint):
        """Draw with ``paint`` and return a copy of its quads for ``repeat``. It must draw nothing else."""
        commands = self._waiting[-1][2]
        start, self._last = len(commands), None
        paint()
        return [(name, self._quad_rows[first:first + n].copy()) for _, name, first, n, _ in commands[start:]]

    def repeat(self, kept):
        """Draw the result of ``keep`` again, which costs next to nothing."""
        for name, rows in kept:
            first = self._reserve(_QUADS, name, len(rows))
            if first is not None:
                self._quad_rows[first:first + len(rows)] = rows

    def points(self, tex, x, y, size, *, color=_WHITE, alpha=1.0, additive=1.0):
        """Draw unrotated square particles. This is the cheapest path on the Pi."""
        n = len(x)
        first = self._reserve(_POINTS, tex.whole.name, n) if n else None
        if first is None:
            return
        v = self._point_floats[first:first + n]
        v[:, 0], v[:, 1], v[:, 2] = x, y, size
        self._point_colors[first:first + n] = self.tint(n, color, alpha, additive)

    def patches(self, tex, x, y, shape, color, alpha=1.0, scale=1.0):
        """Draw a fixed group of quads around (x, y), from an (n, 4, 4) array of corners (x, y, u, v).

        ``color`` may be the result of an earlier ``tint``, which then includes the transparency.
        """
        n = len(shape)
        first = self._reserve(_QUADS, tex.name, n)
        if first is None:
            return
        if scale != 1:
            shape = shape * np.array((scale, scale, 1, 1), np.float32)
        self._quad_floats[first:first + n, :, :4] = shape + np.array((x, y, 0, 0), np.float32) if x or y else shape
        ready = isinstance(color, np.ndarray) and color.dtype == np.uint32
        self._quad_colors[first:first + n] = color if ready else self.tint(n, color, alpha)

    def mesh(self, tex, pos, uv, color=_WHITE, alpha=1.0):
        """Draw free triangles: (n, 3, 2) screen positions and texture coordinates."""
        n = len(pos)
        first = self._reserve(_QUADS, tex.name, n) if n else None
        if first is None:
            return
        # A quad with two equal corners is a triangle.
        v = self._quad_floats[first:first + n]
        v[:, :3, 0:2], v[:, 3, 0:2] = pos, pos[:, 2]
        v[:, :3, 2:4], v[:, 3, 2:4] = uv, uv[:, 2]
        self._quad_colors[first:first + n] = self.tint(n, color, alpha, 0.0)

    def lend(self, most):
        """Memory for quads that other code writes: the address of the first, and for how many there is room.

        A quad has 80 bytes: four corners with x, y, u, v as numbers and four bytes of color. ``taken`` draws them.
        """
        first = self._used[_QUADS]
        return self._quad_floats.ctypes.data + first * _QUAD.size, min(most, MAX_QUADS - first)

    def taken(self, count, tex, effect=None):
        """Draw the next ``count`` quads from ``lend``. ``effect`` is a pair: a ``quad_shader`` and a dictionary of its values."""
        self._reserve(_QUADS, (tex.tex if isinstance(tex, Target) else tex).name, count, effect)

    def grid(self, shader, points, columns, *textures, **uniforms):
        """Draw a net of (rows + 1) x (columns + 1) points, each with x, y, u, v. It covers what was there."""
        self._note(_GRID, shader, points, columns, self._sources(textures), uniforms)

    def fullscreen(self, shader, *textures, blend=False, rows=(0.0, 1.0), **uniforms):
        """Run a full-screen effect over up to eight textures, or only between two ``rows`` (0 top, 1 bottom)."""
        self._note(_FULL, shader, self._sources(textures), blend, {**uniforms, "u_rows": rows})

    def backdrop(self, tex, tint=(1.0, 1.0, 1.0), rows=(0.0, 1.0)):
        """Copy an opaque image over the frame without blending."""
        self.fullscreen(self._copy, tex, rows=rows, u_tint=tint)

    def globe(self, shader, cx, cy, radius, rotation, *textures, **uniforms):
        """Draw a sphere. ``rotation`` is a 3 x 3 matrix from globe to view space (x right, y up, z to the eye)."""
        rows = {f"row{i}": tuple(float(v) for v in rotation[i]) for i in range(3)}
        place = (cx * 2 / SCREEN_W - 1, 1 - cy * 2 / SCREEN_H, radius * 2 / SCREEN_W, radius * 2 / SCREEN_H)
        self._note(_GLOBE, shader, self._sources(textures), {**rows, "u_place": place, **uniforms})

    @staticmethod
    def _sources(textures):
        return tuple((tex.tex if isinstance(tex, Target) else tex).name for tex in textures)

    # -- drawing -----------------------------------------------------------------
    def flush(self):
        """Run everything that was recorded: offscreen images first, then the display in one go."""
        gl = self.gl
        passes, self._waiting, self._last = self._waiting, [[None, None, []]], None
        for used, size, data, name in zip(self._used, (_QUAD.size, _POINT_SIZE), self._sources_at, self._buffers, strict=True):
            if used:
                gl.glBindBuffer(G.ARRAY_BUFFER, name)
                gl.glBufferData(G.ARRAY_BUFFER, used * size, data, G.STREAM_DRAW)
        for target, clear, commands in passes:
            if target is not None:
                self._target(target)
                self._clear(clear)
                self._run(commands)
        self._target(None)
        for target, clear, commands in passes:
            if target is None:
                self._clear(clear)
                self._run(commands)
                self._shown += commands

    def _clear(self, color):
        if color is not None:
            self.gl.glClearColor(*(c / 255 for c in color))
            self.gl.glClear(G.COLOR_BUFFER_BIT)

    def _run(self, commands):
        gl = self.gl
        elements, arrays, bound = gl.glDrawElements, gl.glDrawArrays, self._bound
        ready = None
        for command in commands:
            kind = command[0]
            if kind <= _POINTS:
                _, texture, first, count, effect = command
                if ready != (kind, effect):
                    self._begin(kind, effect)
                    ready = kind, effect
                if self._unit or bound.get(0) != texture:
                    self.bind(0, texture)
                if kind == _QUADS:
                    elements(G.TRIANGLES, count * 6, G.UNSIGNED_SHORT, first * 12)
                else:
                    arrays(G.POINTS, first, count)
            else:
                ready = None
                {_FULL: self._run_fullscreen, _GLOBE: self._run_globe, _GRID: self._run_grid}[kind](*command[1:])

    def _begin(self, kind, effect=None):
        """Set up the state shared by all quads, or by all points."""
        gl = self.gl
        gl.glEnable(G.BLEND)
        gl.glBindBuffer(G.ARRAY_BUFFER, self._buffers[kind])
        if kind == _QUADS:
            shader, values = effect or (self._sprite, {})
            self._use(shader)
            shader.set(u_view=self._view, **values)
            self._arrays(0b111)
            gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 20, None)
            gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 20, 8)
            gl.glVertexAttribPointer(2, 4, G.UNSIGNED_BYTE, 1, 20, 16)
            gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, self._index)
        else:
            self._use(self._point)
            self._point.set(u_view=self._view, u_scale=self._point_scale)
            self._arrays(0b101)
            gl.glVertexAttribPointer(0, 3, G.FLOAT, 0, 16, None)
            gl.glVertexAttribPointer(2, 4, G.UNSIGNED_BYTE, 1, 16, 12)

    def _run_fullscreen(self, shader, textures, blend, uniforms):
        gl = self.gl
        self._use(shader)
        shader.set(u_flip=self._flip, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        (gl.glEnable if blend else gl.glDisable)(G.BLEND)
        gl.glBindBuffer(G.ARRAY_BUFFER, self._full_vbo)
        self._arrays(0b001)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 0, None)
        gl.glDrawArrays(G.TRIANGLE_STRIP, 0, 4)

    def _run_globe(self, shader, textures, uniforms):
        gl = self.gl
        if self._sphere is None:
            self._build_sphere()
        self._use(shader)
        shader.set(u_flip=self._flip, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        gl.glDisable(G.BLEND)
        gl.glEnable(G.CULL_FACE)
        gl.glFrontFace(G.COUNTERCLOCKWISE if self._flip > 0 else G.CLOCKWISE)
        vertices, order, count = self._sphere
        gl.glBindBuffer(G.ARRAY_BUFFER, vertices)
        self._arrays(0b011)
        gl.glVertexAttribPointer(0, 3, G.FLOAT, 0, 20, None)
        gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 20, 12)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, order)
        gl.glDrawElements(G.TRIANGLES, count, G.UNSIGNED_SHORT, None)
        gl.glDisable(G.CULL_FACE)

    def _run_grid(self, shader, points, columns, textures, uniforms):
        gl = self.gl
        if (len(points), columns) not in self._grids:
            self._build_grid(len(points), columns)
        self._use(shader)
        shader.set(u_view=self._view, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        gl.glDisable(G.BLEND)
        vertices, order, count = self._grids[len(points), columns]
        gl.glBindBuffer(G.ARRAY_BUFFER, vertices)
        gl.glBufferData(G.ARRAY_BUFFER, points.nbytes, _pointer(points), G.STREAM_DRAW)
        self._arrays(0b011)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 16, None)
        gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 16, 8)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, order)
        gl.glDrawElements(G.TRIANGLES, count, G.UNSIGNED_SHORT, None)

    def _build_grid(self, points, columns):
        gl, rows = self.gl, points // (columns + 1) - 1
        at = (np.arange(rows)[:, None] * (columns + 1) + np.arange(columns)).reshape(-1, 1)
        order = np.ascontiguousarray((at + np.array([0, 1, columns + 1, columns + 1, 1, columns + 2])).astype(np.uint16).ravel())
        name = gl.one(gl.glGenBuffers)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, name)
        gl.glBufferData(G.ELEMENT_ARRAY_BUFFER, order.nbytes, _pointer(order), G.STATIC_DRAW)
        self._grids[points, columns] = gl.one(gl.glGenBuffers), name, len(order)

    def _build_sphere(self, columns=96, rows=48):
        gl = self.gl
        lon, lat = np.meshgrid(np.linspace(-np.pi, np.pi, columns + 1), np.linspace(np.pi / 2, -np.pi / 2, rows + 1))
        v = np.stack((np.cos(lat) * np.sin(lon), np.sin(lat), np.cos(lat) * np.cos(lon),
                      lon / (2 * np.pi) + 0.5, 0.5 - lat / np.pi), -1).astype(np.float32).reshape(-1, 5)
        at = (np.arange(rows)[:, None] * (columns + 1) + np.arange(columns)).reshape(-1, 1)
        order = np.ascontiguousarray((at + np.array([0, columns + 1, 1, 1, columns + 1, columns + 2])).astype(np.uint16).ravel())
        buffers = gl.one(gl.glGenBuffers), gl.one(gl.glGenBuffers)
        for kind, name, data in zip((G.ARRAY_BUFFER, G.ELEMENT_ARRAY_BUFFER), buffers, (v, order), strict=True):
            gl.glBindBuffer(kind, name)
            gl.glBufferData(kind, data.nbytes, _pointer(data), G.STATIC_DRAW)
        self._sphere = *buffers, len(order)

    # -- frames --------------------------------------------------------------------
    def clear(self, color=(0, 0, 0, 255)):
        """Begin a frame."""
        if len(self._waiting) > 1 or self._waiting[0][2]:
            self.flush()
        self.collect()
        self._shown.clear()
        self._used, self.draw_calls, self._last = [0, 0], 0, None
        self._waiting = [[None, color, []]]
        self._background = color

    def present(self):
        self.flush()
        pygame.display.flip()

    # -- frame capture -------------------------------------------------------------
    def sample_scene(self):
        """Repeat this frame at 160 x 90 and return an earlier such image.

        Call it after the last draw and before ``present``. The result is
        (age in calls, RGBA array), or None until enough frames are in flight.
        """
        self.flush()
        gl = self.gl
        self._read_serial += 1
        self._target(self._reads[self._read_serial % 3])
        self._clear(self._background)
        self._run(self._shown)
        ready = None
        if self._read_serial > 2:
            gl.glBindFramebuffer(G.FRAMEBUFFER, self._reads[(self._read_serial + 1) % 3].fbo)
            gl.glReadPixels(0, 0, READ_W, READ_H, G.RGBA, G.UNSIGNED_BYTE, _pointer(self._read_pixels))
            ready = 2, self._read_pixels
        self._target(None)
        return ready

    def screenshot(self):
        """Return the current back buffer as an RGB array, top row first."""
        self.flush()
        w, h = pygame.display.get_window_size()
        pixels = np.zeros((h, w, 4), np.uint8)
        self.gl.glReadPixels(0, 0, w, h, G.RGBA, G.UNSIGNED_BYTE, _pointer(pixels))
        return pixels[::-1, :, :3].copy()

    def collect(self):
        """Free the graphics memory of images and programs that nobody holds any more."""
        while self._dead_programs:
            self.gl.glDeleteProgram(self._dead_programs.pop())
            self._program = None
        if self._dead_targets:
            dead, self._dead_targets = self._dead_targets, []
            self.gl.glDeleteFramebuffers(len(dead), (C.c_uint * len(dead))(*dead))
        if self._dead:
            dead, self._dead = self._dead, []
            self.gl.glDeleteTextures(len(dead), (C.c_uint * len(dead))(*dead))
            self._bound = {unit: name for unit, name in self._bound.items() if name not in dead}
