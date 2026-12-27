"""Batched GLES2 renderer.

Nothing is drawn at once. Every call writes vertices into one buffer and notes
a command, and draws that follow each other with the same image become one. At
the end of the frame the buffer is sent in one piece and the commands run:

* ``quad`` places a single image. ``patches`` and ``lend`` put hundreds of
  them into one draw call.
* ``fullscreen`` runs a shader over the whole picture, and ``grid`` over a net
  of points that may bend an image. ``patch`` draws a rectangle that looks at
  an image in perspective, with one of several ways to mix it with what is there.
  ``quads`` draws any number of quads at once, or only the rows of them that
  there is time for.
* ``draw_to`` directs drawing to an offscreen image. These run before anything
  on the display, because the Pi pays dearly for every change of target.

The recorded commands also repeat the picture at 160 x 90, to find out whether
it has gone dark.

All colors are premultiplied. A corner with a color but without opacity is
therefore additive light.
"""

import ctypes as C
import logging
import struct

import numpy as np
import pygame

from . import gl as G

log = logging.getLogger(__name__)

SCREEN_W, SCREEN_H = 1280, 720
WIDEST = 1 << 14         # no image is wider. An offscreen image may well be wider than the display.
READ_W, READ_H = 160, 90
MAX_QUADS = 16000        # in one frame; 16-bit indices allow 16384 quads
UNITS = 8                # images that a shader can use at once, as t0 to t7

_QUAD = struct.Struct("<" + "4f4B" * 4)
_WHITE, _BLACK = (255, 255, 255), (0, 0, 0, 255)
_QUADS, _FULL, _GRID, _PATCH, _SHAPES = range(5)  # kinds of commands
BLENDS = {               # how the colors of a patch and those behind it are weighed
    "normal": (G.ONE, G.ONE_MINUS_SRC_ALPHA), "add": (G.ONE, G.ONE), "screen": (G.ONE, G.ONE_MINUS_SRC_COLOR),
    "multiply": (G.DST_COLOR, G.ONE_MINUS_SRC_ALPHA),
    "exclusion": (G.ONE_MINUS_DST_COLOR, G.ONE_MINUS_SRC_COLOR),
    "subtract": (G.ONE, G.ONE), "lighten": (G.ONE, G.ONE), "darken": (G.ONE, G.ONE),     # with one of EQUATIONS
    "invert": (G.ONE_MINUS_DST_COLOR, G.ONE_MINUS_SRC_COLOR),  # white turns everything over, and gray does it in part
    "empty": (G.ZERO, G.ZERO),       # nothing is left of either
    "least": (G.ZERO, G.SRC_COLOR),  # the darker one of both, or their product where the graphics chip cannot compare
}

EQUATIONS = {"subtract": G.FUNC_REVERSE_SUBTRACT, "lighten": G.MAX, "darken": G.MIN}
INSTEAD = {"lighten": "screen", "darken": "multiply"}    # where the graphics chip cannot compare

_SPRITE_VS = """
attribute vec2 a_pos; attribute vec2 a_uv; attribute vec4 a_rgba;
uniform vec4 u_view; varying vec2 uv; varying vec4 rgba;
void main() { uv = a_uv; rgba = a_rgba; gl_Position = vec4(a_pos * u_view.xy + u_view.zw, 0.0, 1.0); }
"""
_SPRITE_FS = """
precision mediump float; varying vec2 uv; varying vec4 rgba; uniform sampler2D t0;
void main() { gl_FragColor = texture2D(t0, uv) * rgba; }
"""
# ``a_pull`` is 0 unless there is a net.
_FULL_VS = """
attribute vec2 a_pos; attribute vec2 a_pull; uniform float u_flip; uniform vec2 u_rows; varying vec2 uv;
void main() {
  uv = vec2(a_pos.x * 0.5 + 0.5, mix(u_rows.x, u_rows.y, 0.5 - 0.5 * a_pos.y));
  gl_Position = vec4(a_pos.x, (1.0 - 2.0 * uv.y) * u_flip, 0.0, 1.0);
  uv += a_pull;
}
"""
_FULL_IN, _PULL = ("a_pos", "a_uv", "a_rgba", "a_pull"), 3
_GRID_VS = """
attribute vec2 a_pos; attribute vec2 a_uv; uniform vec4 u_view; varying vec2 uv; varying vec2 spot;
void main() { uv = a_uv; spot = a_pos / vec2(1280.0, 720.0); gl_Position = vec4(a_pos * u_view.xy + u_view.zw, 0.0, 1.0); }
"""
_PATCH_VS = """
attribute vec2 a_pos; uniform vec4 u_view; uniform vec4 u_box; uniform vec3 u_x; uniform vec3 u_y; uniform vec3 u_1;
varying vec2 uv; varying vec3 spot;
void main() {
  uv = a_pos * 0.5 + 0.5; vec2 at = mix(u_box.xy, u_box.zw, uv);
  spot = u_x * at.x + u_y * at.y + u_1; gl_Position = vec4(at * u_view.xy + u_view.zw, 0.0, 1.0);
}
"""
_COPY_FS = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform vec3 u_tint;
void main() { gl_FragColor = vec4(texture2D(t0, uv).rgb * u_tint, 1.0); }
"""


def numbers(vectors):
    """Room for so many vectors of four numbers that a shader gets in one go. ``struct`` can write to it."""
    return (C.c_float * (4 * vectors))()


def columns_of(warp):
    """A 3 x 3 matrix as a patch shader wants it."""
    return {name: tuple(map(float, column)) for name, column in zip(("u_x", "u_y", "u_1"), np.transpose(warp), strict=True)}


def _pointer(array):
    return array.ctypes.data_as(C.c_void_p)


class Shader:
    """A linked program that remembers its values. With an ``owner``, it goes when nobody holds it any more."""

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
        self._locations, self._sent = {}, {}
        self._ways = None, gl.glUniform1f, gl.glUniform2f, gl.glUniform3f, gl.glUniform4f      # for so many numbers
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
        """Give the program these values: a number, up to four of them, vectors as an array of (n, 4) or as ``numbers``, or matrices as (n, 4, 4), column by column.

        A program keeps its values, so only those that are new go to the graphics chip.
        """
        sent = self._sent
        for name, value in uniforms.items():
            if isinstance(value, C.Array):
                self.gl.glUniform4fv(self.location(name), len(value) // 4, value)
            elif isinstance(value, np.ndarray):
                if value.ndim == 2:
                    self.gl.glUniform4fv(self.location(name), len(value), _pointer(value))
                else:
                    self.gl.glUniformMatrix4fv(self.location(name), len(value), 0, _pointer(value))
            else:
                if isinstance(value, list):     # somebody may change it later
                    value = tuple(value)
                if name in sent and sent[name] == value:
                    continue
                sent[name] = value
                if isinstance(value, tuple):
                    self._ways[len(value)](self.location(name), *value)
                else:
                    self.gl.glUniform1f(self.location(name), value)

    def __del__(self):
        if getattr(self, "owner", None) is not None:
            self.owner.discard_program(self.program)


class Texture:
    """An image on the graphics chip."""

    uv = (0.0, 0.0, 1.0, 1.0)
    clear = False           # whether an offscreen image has clear parts, for those who care

    def __init__(self, renderer, width, height, fmt=G.RGBA, *, mipmap=False, repeat=False, smooth=True):
        self.ren, self.width, self.height, self.fmt = renderer, width, height, fmt
        self.mipmap, self.repeat, self.smooth = mipmap, repeat, smooth
        # Streaming textures rotate through several names. Updating a name the
        # GPU still reads would stall the frame until it has finished.
        self._names, self._sized = [renderer.gl.one(renderer.gl.glGenTextures)], set()
        self.name = self._names[0]

    @classmethod
    def from_array(cls, renderer, pixels, *, mipmap=False, repeat=False, smooth=True):
        """Upload bytes: (h, w) gray, (h, w, 2) premultiplied gray and alpha, (h, w, 3) RGB or (h, w, 4) premultiplied RGBA."""
        pixels = np.ascontiguousarray(pixels, np.uint8)
        fmt = G.LUMINANCE if pixels.ndim == 2 else (G.LUMINANCE_ALPHA, G.RGB, G.RGBA)[pixels.shape[2] - 2]
        tex = cls(renderer, pixels.shape[1], pixels.shape[0], fmt, mipmap=mipmap, repeat=repeat, smooth=smooth)
        tex._upload(pixels)
        return tex

    def _upload(self, pixels):
        """Send the pixels, or with None only find room for them."""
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
            gl.glTexImage2D(G.TEXTURE_2D, 0, self.fmt, self.width, self.height, 0, self.fmt, G.UNSIGNED_BYTE, None if pixels is None else _pointer(pixels))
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

    def __init__(self, tex, uv, width, height):
        self.tex, self.name, self.uv = tex, tex.name, uv
        self.width, self.height = width, height


class Target:
    """An offscreen image that can be drawn to and then used as a texture. It is empty at first, unless somebody promises to draw all of it."""

    def __init__(self, renderer, width, height, *, repeat=False, empty=True):
        self.ren = renderer
        self.tex = Texture(renderer, width, height, G.RGBA, repeat=repeat)
        self.tex._upload(None)
        gl = renderer.gl
        self.fbo = gl.one(gl.glGenFramebuffers)
        gl.glBindFramebuffer(G.FRAMEBUFFER, self.fbo)
        gl.glFramebufferTexture2D(G.FRAMEBUFFER, G.COLOR_ATTACHMENT0, G.TEXTURE_2D, self.tex.name, 0)
        status = gl.glCheckFramebufferStatus(G.FRAMEBUFFER)
        # The graphics chip does this in no time. Sending zeros took it up to 9 ms on a Raspberry Pi 3.
        if empty and status == G.FRAMEBUFFER_COMPLETE:
            gl.glClearColor(0, 0, 0, 0)
            gl.glClear(G.COLOR_BUFFER_BIT)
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
        # One buffer for all quads of a frame, seen as bytes, numbers and colors.
        self._quads = bytearray(MAX_QUADS * _QUAD.size)
        self._quad_floats = np.frombuffer(self._quads, np.float32).reshape(MAX_QUADS, 4, 5)
        self._quad_colors = np.frombuffer(self._quads, np.uint32).reshape(MAX_QUADS, 4, 5)[:, :, 4]
        self._quad_lights = np.frombuffer(self._quads, np.uint8).reshape(MAX_QUADS, 4, 20)[:, :, 16:]
        self._used = 0                         # quads of this frame
        self._last = None                      # the command that the next draw may extend
        self._unit = 0
        gl.glPixelStorei(G.UNPACK_ALIGNMENT, 1)
        gl.glPixelStorei(G.PACK_ALIGNMENT, 1)
        gl.glBlendFunc(G.ONE, G.ONE_MINUS_SRC_ALPHA)
        gl.glGetError()
        gl.glBlendEquation(G.MIN)
        self.compares = not gl.glGetError()    # an extension of ES 2 that nearly every graphics chip has
        gl.glBlendEquation(G.FUNC_ADD)
        self._sprite = Shader(gl, _SPRITE_VS, _SPRITE_FS)
        self._effects = {}
        self._grids = {}
        self._copy = self.shader(_COPY_FS)
        self._full_vbo, self._index = gl.one(gl.glGenBuffers), gl.one(gl.glGenBuffers)
        self._buffer, self._shapes = gl.one(gl.glGenBuffers), gl.one(gl.glGenBuffers)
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
        # The scene is also copied to a tiny image, which tells how bright it is.
        # Reading a copy two frames old never waits for the GPU.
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
            self._effects[fragment] = self._compile(_FULL_VS, fragment, _FULL_IN)
        return self._effects[fragment]

    def compiled(self, fragment):
        """Whether an effect is there already. Compiling one takes a moment."""
        return fragment in self._effects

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

    def patch_shader(self, fragment):
        """Compile an effect for ``patch``. It receives ``uv`` in the rectangle and ``spot``, the place in the image times its z."""
        if fragment not in self._effects:
            self._effects[fragment] = self._compile(_PATCH_VS, fragment, ("a_pos",))
        return self._effects[fragment]

    def own_shader(self, fragment, *, grid=False):
        """Compile an effect for ``fullscreen`` or ``grid`` that is not kept for others. For a grid, ``spot`` is the place in the picture."""
        return self._compile(_GRID_VS if grid else _FULL_VS, fragment, ("a_pos", "a_uv") if grid else _FULL_IN, owner=self)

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
        self._view = (2 / SCREEN_W, -2 / SCREEN_H * self._flip, -1.0, self._flip)

    def target(self, width, height, **facts):
        return Target(self, width, height, **facts)

    def draw_to(self, target, clear=None):
        """Direct what follows to an offscreen target, or back to the display with None."""
        self._waiting.append([target, clear, []])
        self._last = None

    def discard(self, names, framebuffer=False):
        (self._dead_targets if framebuffer else self._dead).extend(names)

    def discard_program(self, name):
        self._dead_programs.append(name)

    # -- recording ---------------------------------------------------------------
    def _reserve(self, name, n, effect=None):
        """Room for n more quads, as the index of the first, or None when the frame is full.

        ``effect`` is a shader other than the usual one, with its values.
        """
        first = self._used
        if first + n > MAX_QUADS:
            log.warning("too many objects in one frame, some are missing")
            return None
        self._used = first + n
        last = self._last
        if last is not None and last[1] == name and last[4] is effect:
            last[3] += n
        else:
            self._last = last = [_QUADS, name, first, n, effect]
            self._waiting[-1][2].append(last)
            self.draw_calls += 1
        return first

    def _note(self, *command):
        self._waiting[-1][2].append(command)
        self._last = None
        self.draw_calls += 1

    def quad(self, tex, cx, cy, w, h, color=_WHITE, alpha=1.0):
        """Draw one image around its center."""
        a = 255 if alpha >= 1 else int(255 * alpha)
        at = self._reserve(tex.name, 1) if a > 0 else None
        if at is None:
            return
        r, g, b = (int(c * a) // 255 for c in color)
        left, top, right, bottom = cx - w * 0.5, cy - h * 0.5, cx + w * 0.5, cy + h * 0.5
        u0, v0, u1, v1 = tex.uv
        _QUAD.pack_into(self._quads, at * _QUAD.size, left, top, u0, v0, r, g, b, a, right, top, u1, v0, r, g, b, a,
                        left, bottom, u0, v1, r, g, b, a, right, bottom, u1, v1, r, g, b, a)

    @staticmethod
    def tint(color, alpha):
        """A premultiplied color as one number."""
        a = max(0.0, min(1.0, alpha))
        r, g, b = (max(0, min(255, int(c * a))) for c in color)
        return r | g << 8 | b << 16 | int(255 * a) << 24

    def patches(self, tex, x, y, shape, color, alpha=1.0, scale=1.0):
        """Draw a fixed group of quads around (x, y), from an (n, 4, 4) array of corners (x, y, u, v)."""
        n = len(shape)
        first = self._reserve(tex.name, n)
        if first is None:
            return
        if scale != 1:
            shape = shape * np.array((scale, scale, 1, 1), np.float32)
        self._quad_floats[first:first + n, :, :4] = shape + np.array((x, y, 0, 0), np.float32)
        self._quad_colors[first:first + n] = self.tint(color, alpha)

    def record(self, paint, alpha=1.0, down=0.0):
        """Draw with ``paint``, which may only use ``quad`` and ``patches``, and return what ``repeat`` needs to draw the same again.

        Only what is drawn now is faded and moved, not what is returned.
        """
        first, commands, self._last = self._used, self._waiting[-1][2], None
        before = len(commands)
        paint()
        self._last = None
        recorded = bytes(self._quads[first * _QUAD.size:self._used * _QUAD.size]), [(command[1], command[3]) for command in commands[before:]]
        self._fade(first, alpha, down)
        return recorded

    def repeat(self, recorded, alpha=1.0, down=0.0):
        """Draw what was recorded, with less opacity or so many points further down. The images have to be there still."""
        quads, draws = recorded
        first = self._used
        start = first * _QUAD.size
        if start + len(quads) <= len(self._quads):
            self._quads[start:start + len(quads)] = quads
            for name, count in draws:
                self._reserve(name, count)
            self._fade(first, alpha, down)

    def mark(self):
        """Where the recording is now, for ``undo``."""
        last = self._last
        return self._waiting, len(self._waiting), len(self._waiting[-1][2]), self._used, self.draw_calls, last, last and last[3]

    def undo(self, mark):
        """Forget what has been recorded since then. Whatever has gone to the graphics chip meanwhile stays."""
        waiting, passes, commands, used, calls, last, count = mark
        if self._waiting is not waiting:
            return
        del waiting[passes:]
        del waiting[-1][2][commands:]
        self._used, self.draw_calls, self._last = used, calls, last
        if last:
            last[3] = count     # what came after it may have become a part of it

    def _fade(self, first, alpha, down):
        """Change all quads from the ``first`` on. Their colors are premultiplied, so this is all that opacity does to them."""
        if alpha < 1:
            lights = self._quad_lights[first:self._used]
            lights[...] = lights * max(0.0, alpha)
        if down:
            self._quad_floats[first:self._used, :, 1] += down

    def lend(self, most):
        """Memory for quads that other code writes: the address of the first, and for how many there is room.

        A quad has 80 bytes: four corners with x, y, u, v as numbers and four bytes of color. ``taken`` draws them.
        """
        first = self._used
        return self._quad_floats.ctypes.data + first * _QUAD.size, min(most, MAX_QUADS - first)

    def taken(self, count, tex, effect=None):
        """Draw the next ``count`` quads from ``lend``. ``effect`` is a pair: a ``quad_shader`` and a dictionary of its values."""
        self._reserve((tex.tex if isinstance(tex, Target) else tex).name, count, effect)

    def grid(self, shader, points, columns, *textures, **uniforms):
        """Draw a net of (rows + 1) x (columns + 1) points, each with x, y, u, v. It covers what was there."""
        self._note(_GRID, shader, points, columns, self._sources(textures), uniforms)

    def fullscreen(self, shader, *textures, blend=False, rows=(0.0, 1.0), net=None, **uniforms):
        """Run a full-screen effect over up to eight textures, or only between two ``rows`` (0 top, 1 bottom).

        A ``net`` bends what it shows: the number of its columns, and for each of its points x and y from -1 to 1, with y up, and how much is added to ``uv`` there.
        """
        self._note(_FULL, shader, self._sources(textures), blend, net, {**uniforms, "u_rows": rows})

    def patch(self, shader, box, warp, *textures, blend="normal", **uniforms):
        """Draw the rectangle ``box`` (left, top, right, bottom).

        ``warp`` is the 3 x 3 matrix from places on the display to places in an image, or what ``columns_of`` has made of it.
        """
        columns = warp if isinstance(warp, dict) else columns_of(warp)
        self._note(_PATCH, shader, self._sources(textures), self.blend(blend), {**uniforms, **columns, "u_box": tuple(map(float, box))})

    def blend(self, name):
        """The one of BLENDS that this graphics chip uses for a patch."""
        return name if self.compares else INSTEAD.get(name, name)

    def quads(self, shader, corners, *textures, blend="normal", rows=None, **uniforms):
        """Draw quads with a ``grid_shader``, from an (n, 4, 4) array of corners (x, y, u, v). ``rows`` of an offscreen image limits that to a first and a last one."""
        self._note(_SHAPES, shader, np.ascontiguousarray(corners, np.float32), self._sources(textures), blend, rows, uniforms)

    def backdrop(self, tex, tint=(1.0, 1.0, 1.0), rows=(0.0, 1.0)):
        """Copy an opaque image over the frame without blending."""
        self.fullscreen(self._copy, tex, rows=rows, u_tint=tint)

    @staticmethod
    def _sources(textures):
        return tuple(0 if tex is None else (tex.tex if isinstance(tex, Target) else tex).name for tex in textures)

    # -- drawing -----------------------------------------------------------------
    def flush(self):
        """Run everything that was recorded: offscreen images first, then the display in one go."""
        gl = self.gl
        passes, self._waiting, self._last = self._waiting, [[None, None, []]], None
        if self._used:
            gl.glBindBuffer(G.ARRAY_BUFFER, self._buffer)
            gl.glBufferData(G.ARRAY_BUFFER, self._used * _QUAD.size, _pointer(self._quad_floats), G.STREAM_DRAW)
        for target, clear, commands in passes:
            if target is not None:
                self._target(target)
                self._clear(_BLACK if clear is None and self._covered(commands) else clear)
                self._run(commands)
        self._target(None)
        for target, clear, commands in passes:
            if target is None:
                self._clear(clear)
                self._run(commands)
                self._shown += commands

    def finish(self):
        """Run everything and wait for the graphics chip, to learn how long it takes."""
        self.flush()
        self.gl.glFinish()

    @staticmethod
    def _covered(commands):
        """Whether the first command draws over the whole image. A chip that works in tiles fetches the old one for nothing then, unless it is cleared."""
        if not commands or commands[0][0] not in (_GRID, _FULL):
            return False
        kind, _, _, blend, *_, uniforms = commands[0]
        return kind == _GRID or not blend and uniforms["u_rows"] == (0.0, 1.0)

    def _clear(self, color):
        if color is not None:
            self.gl.glClearColor(*(c / 255 for c in color))
            self.gl.glClear(G.COLOR_BUFFER_BIT)

    def _run(self, commands):
        gl = self.gl
        ready = False  # whether the state is the one for quads with this effect
        shown = None
        for command in commands:
            kind = command[0]
            if kind == _QUADS:
                _, texture, first, count, effect = command
                if not ready or effect is not shown:
                    self._begin(effect)
                    ready, shown = True, effect
                if self._unit or self._bound.get(0) != texture:
                    self.bind(0, texture)
                gl.glDrawElements(G.TRIANGLES, count * 6, G.UNSIGNED_SHORT, first * 12)
            else:
                ready = False
                (self._run_fullscreen if kind == _FULL else self._run_grid if kind == _GRID else self._run_patch if kind == _PATCH else self._run_shapes)(*command[1:])

    def _begin(self, effect):
        """Set up the state shared by all quads."""
        gl = self.gl
        gl.glEnable(G.BLEND)
        gl.glBindBuffer(G.ARRAY_BUFFER, self._buffer)
        shader, values = effect or (self._sprite, {})
        self._use(shader)
        shader.set(u_view=self._view, **values)
        self._arrays(0b111)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 20, None)
        gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 20, 8)
        gl.glVertexAttribPointer(2, 4, G.UNSIGNED_BYTE, 1, 20, 16)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, self._index)

    def _run_fullscreen(self, shader, textures, blend, net, uniforms):
        gl = self.gl
        self._use(shader)
        shader.set(u_flip=self._flip, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        (gl.glEnable if blend else gl.glDisable)(G.BLEND)
        if net is not None:
            self._run_net(*net)
            return
        gl.glBindBuffer(G.ARRAY_BUFFER, self._full_vbo)
        self._arrays(0b001)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 0, None)
        gl.glDrawArrays(G.TRIANGLE_STRIP, 0, 4)

    def _run_net(self, columns, points):
        """Draw with the effect that is set up, on a net instead of two triangles."""
        gl, count = self.gl, self._send_net(points, columns)
        self._arrays(0b001)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 16, None)
        gl.glEnableVertexAttribArray(_PULL)
        gl.glVertexAttribPointer(_PULL, 2, G.FLOAT, 0, 16, 8)
        gl.glDrawElements(G.TRIANGLES, count, G.UNSIGNED_SHORT, None)
        gl.glDisableVertexAttribArray(_PULL)
        gl.glVertexAttrib2f(_PULL, 0.0, 0.0)    # nobody knows what is left of it otherwise

    def _run_patch(self, shader, textures, blend, uniforms):
        gl = self.gl
        self._use(shader)
        shader.set(u_view=self._view, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        gl.glEnable(G.BLEND)
        gl.glBlendFunc(*BLENDS[blend])
        if blend in EQUATIONS:
            gl.glBlendEquation(EQUATIONS[blend])
        gl.glBindBuffer(G.ARRAY_BUFFER, self._full_vbo)
        self._arrays(0b001)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 0, None)
        gl.glDrawArrays(G.TRIANGLE_STRIP, 0, 4)
        if blend in EQUATIONS:
            gl.glBlendEquation(G.FUNC_ADD)
        gl.glBlendFunc(*BLENDS["normal"])

    def _run_grid(self, shader, points, columns, textures, uniforms):
        gl = self.gl
        self._use(shader)
        shader.set(u_view=self._view, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        gl.glDisable(G.BLEND)
        count = self._send_net(points, columns)
        self._arrays(0b011)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 16, None)
        gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 16, 8)
        gl.glDrawElements(G.TRIANGLES, count, G.UNSIGNED_SHORT, None)

    def _send_net(self, points, columns):
        """Give the graphics chip the points of a net, each with four numbers, and what connects them. Returns the number of indices."""
        gl = self.gl
        if (len(points), columns) not in self._grids:
            self._build_grid(len(points), columns)
        vertices, order, count = self._grids[len(points), columns]
        gl.glBindBuffer(G.ARRAY_BUFFER, vertices)
        gl.glBufferData(G.ARRAY_BUFFER, points.nbytes, _pointer(points), G.STREAM_DRAW)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, order)
        return count

    def _run_shapes(self, shader, corners, textures, blend, rows, uniforms):
        gl, compare = self.gl, blend == "least" and self.compares
        self._use(shader)
        shader.set(u_view=self._view, **uniforms)
        for unit, texture in enumerate(textures):
            self.bind(unit, texture)
        gl.glEnable(G.BLEND)
        gl.glBlendFunc(*BLENDS[blend])
        if compare:
            gl.glBlendEquation(G.MIN)
        if rows:
            gl.glEnable(G.SCISSOR_TEST)
            gl.glScissor(0, rows[0], WIDEST, rows[1] - rows[0])
        gl.glBindBuffer(G.ARRAY_BUFFER, self._shapes)
        gl.glBufferData(G.ARRAY_BUFFER, corners.nbytes, _pointer(corners), G.STREAM_DRAW)
        self._arrays(0b011)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 16, None)
        gl.glVertexAttribPointer(1, 2, G.FLOAT, 0, 16, 8)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, self._index)
        gl.glDrawElements(G.TRIANGLES, len(corners) * 6, G.UNSIGNED_SHORT, None)
        if rows:
            gl.glDisable(G.SCISSOR_TEST)
        if compare:
            gl.glBlendEquation(G.FUNC_ADD)
        gl.glBlendFunc(*BLENDS["normal"])

    def _build_grid(self, points, columns):
        gl, rows = self.gl, points // (columns + 1) - 1
        at = (np.arange(rows)[:, None] * (columns + 1) + np.arange(columns)).reshape(-1, 1)
        order = np.ascontiguousarray((at + np.array([0, 1, columns + 1, columns + 1, 1, columns + 2])).astype(np.uint16).ravel())
        name = gl.one(gl.glGenBuffers)
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, name)
        gl.glBufferData(G.ELEMENT_ARRAY_BUFFER, order.nbytes, _pointer(order), G.STATIC_DRAW)
        self._grids[points, columns] = gl.one(gl.glGenBuffers), name, len(order)

    # -- frames --------------------------------------------------------------------
    def clear(self, color=(0, 0, 0, 255)):
        """Begin a frame."""
        if len(self._waiting) > 1 or self._waiting[0][2]:
            self.flush()
        self.collect()
        self._shown.clear()
        self._used, self.draw_calls, self._last = 0, 0, None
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

    def read(self, target):
        """The pixels of an offscreen image, as (rows, columns, 4). Drawing to it has to be long over, or this waits."""
        pixels = np.zeros((target.tex.height, target.tex.width, 4), np.uint8)
        self.gl.glBindFramebuffer(G.FRAMEBUFFER, target.fbo)
        self.gl.glReadPixels(0, 0, target.tex.width, target.tex.height, G.RGBA, G.UNSIGNED_BYTE, _pointer(pixels))
        self._target(None)
        return pixels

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
