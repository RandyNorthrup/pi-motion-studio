"""The light show: the language of MilkDrop presets, the engine, the collection and the controls."""

import contextlib
from dataclasses import asdict, replace
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import math
import sqlite3
import threading
import time
from types import SimpleNamespace
import zipfile

import numpy as np
from PIL import Image
import pygame
import pytest

from motion_studio import overlays
from motion_studio.app import Show
from motion_studio.engine.render import Texture
from motion_studio.lightshow import download, ears, finder, inputs, library as collection, player as lightshow_player, presets, shaders, shapes
from motion_studio.lightshow.canvas import Canvas, Effects, noise
from motion_studio.lightshow.desk import Desk
from motion_studio.lightshow.mapdesk import ROW, STRIP
from motion_studio.lightshow.mapping import Mapping
from motion_studio.lightshow.eel import EelError
from motion_studio.lightshow.library import Entry, Library
from motion_studio.lightshow.native import EngineError, Look, Sheet, engine
from motion_studio.lightshow.player import SIZES, scaled
from motion_studio.lightshow.show import LightShow
from motion_studio.lightshow.sources import Input
from motion_studio.lightshow.steer import Steer
from motion_studio.lightshow.sync.hub import Sync
from scripts import import_presets

ROOM = 4000


@pytest.fixture(scope="module")
def eng():
    return engine()


def preset(**code):
    """The text of a preset: numbers as they are, code by the name of its part."""
    lines = []
    for name, value in code.items():
        if isinstance(value, str):
            lines += [f"{name}{i}={line}" for i, line in enumerate(value.split("\n"), 1)]
        else:
            lines.append(f"{name}={value}")
    return "\n".join(["zoom=1", *lines])


def perform(eng, text, frames=1, sound=None):
    """Run a preset. Returns it with the grid and the quads of the last frame."""
    data = text if isinstance(text, bytes) else presets.translate(text, eng.names, eng.operations).data
    eng.start(5)
    running, quads = eng.open(data), np.zeros((ROOM, 20), np.float32)
    for i in range(frames):
        if sound is not None:
            eng.hear(sound(i / 60), 100, 60)
        look = eng.frame(running, 1.5 + i / 60, 60, 0, quads.ctypes.data, ROOM)
    return SimpleNamespace(running=running, grid=eng.grid.copy(), quads=quads[:look.quads], look=look)


def tone(hertz, loud, at=0.0):
    t = at + np.arange(1024) / 44100
    return np.repeat((np.sin(2 * np.pi * hertz * t) * loud * 32767).astype("<i2"), 2).tobytes()


# -- the language -----------------------------------------------------------------------------
@pytest.mark.parametrize("code, result", [
    ("q1=1+2*3;", 7), ("q1=10-4-3;", 3), ("q1=2*7%4;", 2), ("q1=-2*3+1", -5), ("q1=if(above(2,1),5,6);", 5), ("q1=if(0,5,if(1,7,8));", 7),
    ("x=3;q1=x*x;", 9), ("q1=pow(2,3)+sqr(3);", 17), ("q1 = 5/0;", 0), ("q1=time*2;", 3), ("t=5; loop(4, t=t+1; ); q1=t;", 9),
    ("i=0;while(exec2(i=i+1, below(i,7)));q1=i;", 7), ("megabuf(3)=4;megabuf(3)+=1;q1=megabuf(3)*2;", 10), ("reg05=8;q1=reg05/2;", 4),
    ("q1=1;q1+=2;q1*=3;", 9), ("q1=(a=2;a+1);", 3), ("q1=min(3,2)+max(1,4);", 6), ("q1=$PI;", math.pi), ("q1=2>1&&0||1;", 1),
    ("q1=int(-2.7)+int(2.7);", 0), ("q1 = equal(1,1)+bnot(0)+band(1,0)+bor(1,0);", 3), ("a=5;//b\nq1=a // c\n+1;", 6), ("assign(q1,4*2);", 8),
    ("q1=1?2:3;", 2), ("a=b=c=4;q1=a+b+c", 12), ("q1=if(1,x=5,x=6)+x;", 10), ("q1=sin(0.5)+cos(0.25);", math.sin(0.5) + math.cos(0.25)),
    ("q1=5&3|8;", 9), ("Q1=ABS(-3);", 3),
])
def test_code_of_presets_is_understood(eng, code, result):
    done = perform(eng, preset(per_frame_=code))
    assert done.running.number(eng.names.index("q1")) == pytest.approx(result, abs=1e-4)


def test_variables_last_from_frame_to_frame_but_q_variables_begin_anew(eng):
    text = preset(per_frame_init_="q1=10;", per_frame_="n=n+1; q2=n; q1=q1+1;")
    done = perform(eng, text, frames=5)
    assert [done.running.number(eng.names.index(name)) for name in ("q2", "q1")] == [5, 11]


@pytest.mark.parametrize("code", ["q1=foo(1);", "q1=(1;", "q1=;", "sin=3;", "q1=1 2;", "loop(3;"])
def test_code_that_makes_no_sense_stays_out_and_the_rest_runs(eng, code):
    translated = presets.translate(preset(per_frame_=code, per_pixel_="zoom=2;"), eng.names, eng.operations)
    assert translated.mistakes and translated.mistakes[0].startswith("per_frame_")
    assert perform(eng, translated.data).grid.std() > 0


def test_a_file_that_is_no_preset_is_refused(eng):
    with pytest.raises(EelError):
        presets.translate("<html><body>Not found</body></html>", eng.names, eng.operations)


@pytest.mark.parametrize("pixel", [
    "zoom=1+0.1*sin(rad*5+time)*cos(ang*3); rot=rot+0.1*rad;",
    "d=if(above(x,0.5),if(below(y,0.4),1,2),3); dx=0.01*d; dy=0.02*(d%2);",
    "a=int(x*8)+floor(y*4); sx=1+0.05*a; b=pow(abs(x-0.5),1.5)-sqrt(y); cx=0.5+0.1*b;",
    "k=atan2(y-0.5,x-0.5)+asin(x*0.5)+exp(-rad)+log(1+y); warp=k; zoomexp=1+0.1*sign(k);",
    "c=(x>0.3&&y<0.7)||x==0; dx=c*0.03; rot=min(x,y)-max(x,0.2); dy=sigmoid(x,3)*0.01+(5&3|(x*9))*0.001;",
    "t=x*q1; t=t+1; dx=t*0.01; if(above(x,0.5), dy=0.03, dy=-0.03);",
])
def test_many_points_at_once_give_the_same_as_one_by_one(eng, monkeypatch, pixel):
    text = preset(per_frame_="q1=0.7;", per_pixel_=pixel, warp=0)
    together = presets.translate(text, eng.names, eng.operations)
    monkeypatch.setattr(presets, "POINTS", {})
    single = presets.translate(text, eng.names, eng.operations)
    assert not together.slow and together.data != single.data
    np.testing.assert_allclose(perform(eng, together.data).grid, perform(eng, single.data).grid, atol=2e-3)


def test_code_that_builds_on_the_point_before_runs_one_by_one(eng):
    translated = presets.translate(preset(per_pixel_="n=n+1; dx=n*0.0001;", warp=0), eng.names, eng.operations)
    assert translated.slow == ["per_pixel_"]
    u = perform(eng, translated.data).grid[:, 2]
    assert len(np.unique(np.round(np.diff(u.reshape(eng.rows + 1, -1), axis=1), 5))) < 6  # grows evenly


@pytest.mark.parametrize("code", ["while(1);", "loop(1000000, loop(1000000, x=x+1));", "while(megabuf(x)=x+1);"])
def test_endless_code_cannot_stop_the_show(eng, code):
    started = time.perf_counter()
    for part in "per_frame_", "per_pixel_", "per_frame_init_":
        perform(eng, preset(**{part: code}))
    assert time.perf_counter() - started < 5


def test_damaged_presets_never_crash_the_engine(eng):
    good = presets.translate((collection.OWN / "Petal Clock.milk").read_text(), eng.names, eng.operations).data
    random, opened = np.random.default_rng(4), 0
    for i in range(400):
        data = bytearray(good[:random.integers(len(good))] if i % 4 == 0 else good)
        for _ in range(random.integers(1, 12)):
            if data:
                data[random.integers(len(data))] = random.integers(256)
        try:
            look = perform(eng, bytes(data), 2).look
        except EngineError:
            continue
        opened += 1
        assert 0 <= look.quads <= ROOM
    assert opened > 20
    with pytest.raises(EngineError):
        eng.open(b"")


# -- listening ----------------------------------------------------------------------------------
def test_levels_rise_with_a_beat_and_rest_in_a_quiet_room(eng):
    text = preset(per_frame_="q1=bass; q2=treb;")
    noise = np.random.default_rng(1)
    quiet = perform(eng, text, 240, lambda t: (noise.normal(0, 0.003, 2048) * 32767).astype("<i2").tobytes())
    assert 0.7 < quiet.look.bass < 1.5 and 0.6 < quiet.look.treb < 1.6
    beat = perform(eng, text, 241, lambda t: tone(60, 0.5 if t > 3.95 else 0.05, t))
    assert beat.look.bass > 2 > beat.look.treb


def test_soft_and_loud_music_end_up_equally_strong(eng):
    def strength(loud):
        loudness = ears.Loudness()
        for i in range(600):
            sound = tone(200, loud, i / 60)
            gain = loudness.gain(eng.loudness(sound), 1 / 60)
        return gain * eng.loudness(sound), loudness.level

    (soft, low), (loud, high) = strength(0.05), strength(0.8)
    assert soft == pytest.approx(loud, rel=0.05) and soft == pytest.approx(ears.LOUD, rel=0.05)
    assert low < high <= 1
    assert strength(0.0005)[0] < ears.LOUD / 10  # a quiet room is not made loud


def test_sound_of_the_wrong_length_is_refused(eng):
    with pytest.raises(ValueError):
        eng.hear(b"123", 1, 60)


# -- the collection ------------------------------------------------------------------------------
def make(path, eng, *entries):
    base = collection.create(path, eng)
    for entry in entries:
        collection.add(base, entry)
    base.commit()
    base.close()
    return path


def simple(eng, name, number, **facts):
    text = preset(per_frame_=f"q1={number};")
    return Entry(name, text, presets.translate(text, eng.names, eng.operations), b"picture of " + name.encode(), **facts)


def shaded(eng, name, comp, **facts):
    """An entry with shaders. Their image is called sky."""
    text = preset(warp_="shader_body {\nret = tex2D(sampler_main, uv).xyz * 0.9;\n}", comp_=f"shader_body {{\n{comp}\n}}")
    translated = presets.translate(text, eng.names, eng.operations, lambda wanted: ("sky", 64, 32))
    return Entry(name, text, translated, b"picture", images={"rand00": "sky"}, **facts)


@pytest.fixture()
def shelf(eng, tmp_path):
    """A collection with one good, one poor and one strobing picture."""
    return make(tmp_path / "a #1.db", eng, simple(eng, "Good 100%", 1, score=2), simple(eng, "poor_one", 2, score=0.5),
                simple(eng, "Strobe", 3, score=1.5, flashes=9))


def test_the_studio_brings_pictures_of_its_own(eng, tmp_path):
    own = Library(eng, tmp_path / "none.db")
    assert own.own and len(own.ids()) >= 6
    for number in own.ids():
        picture = own.picture(number)
        assert own.thumb(number)[:2] == b"\xff\xd8"
        source = (collection.OWN / f"{picture.name}.milk").read_text()
        assert presets.translate(source, eng.names, eng.operations).mistakes == []
        assert perform(eng, picture.data, 30).look.quads > 0


def test_pools_and_search(eng, shelf):
    shown = Library(eng, shelf)
    assert (shown.ids(), shown.ids("all"), shown.ids("all", calm=False), shown.ids(calm=False)) == ([1], [1, 2], [1, 3, 2], [1, 3])
    assert [p["name"] for p in shown.search("100% good")[0]] == ["Good 100%"]
    assert shown.search("r_o")[1] == 1 and shown.search("%")[1] == 1 and shown.search("'; DROP TABLE pictures; --")[1] == 0
    pictures, count = shown.search()
    assert count == 3 and [p["name"] for p in pictures] == ["Good 100%", "Strobe", "poor_one"] and pictures[1]["strobe"]
    assert shown.search("", "all", 1) == ([], 3)
    assert shown.picture(99) is None and shown.thumb(99) is None and shown.opinion(99) is None and not shown.judge(99, liked=True)


def test_opinions_outlast_a_new_collection(eng, shelf):
    first = Library(eng, shelf)
    assert first.judge(2, liked=True) and first.judge(1, hidden=True) and first.judge(1, liked=True)
    assert first.ids("liked") == [2] and first.ids("hidden") == [1] and first.ids("all") == [2]
    first.close()
    shelf.unlink()
    make(shelf, eng, simple(eng, "New", 7), simple(eng, "other name of poor_one", 2))
    later = Library(eng, shelf)
    assert [p["name"] for p in later.search("", "liked")[0]] == ["other name of poor_one"]
    later.judge(2, liked=False)
    assert later.ids("liked") == []


def test_two_people_judge_the_same_visual_at_once(eng, shelf):
    library, start = Library(eng, shelf), threading.Barrier(2)

    def judge(**opinion):
        start.wait()
        library.judge(2, **opinion)

    for _ in range(150):
        library.judge(2, liked=False, hidden=False)
        both = [threading.Thread(target=judge, kwargs=opinion) for opinion in ({"liked": True}, {"hidden": True})]
        for one in both:
            one.start()
        for one in both:
            one.join()
        assert library.opinion(2) == (True, True), "neither of them undoes what the other one has done"


def test_the_same_preset_gets_in_once(eng, tmp_path):
    base = collection.create(tmp_path / "x.db", eng)
    one = simple(eng, "a", 1)
    copy = replace(one, name="copy of a", source="[preset00]\nfRating=5\n" + one.source.replace("zoom=1", "zoom = 1.000").replace("q1=1", "q1 = 1"))
    assert collection.add(base, one) and not collection.add(base, copy) and collection.add(base, simple(eng, "a", 2))


def test_an_older_collection_is_translated_again(eng, shelf, monkeypatch):
    fresh = Library(eng, shelf).picture(1).data
    monkeypatch.setattr(collection, "version", lambda _engine: "another")
    assert Library(eng, shelf).picture(1).data == fresh


def test_shaders_and_their_images_are_kept(eng, tmp_path, monkeypatch):
    base = collection.create(tmp_path / "s.db", eng)
    entry = shaded(eng, "s", "ret = tex2D(sampler_rand00, uv).xyz + GetBlur2(uv) * rot_s1[0].xyz;")
    collection.add(base, entry)
    file = io.BytesIO()
    Image.new("RGB", (16, 8), (250, 10, 10)).save(file, "JPEG")
    collection.add_image(base, "sky", 64, 32, file.getvalue())
    base.commit()
    base.close()
    for _ in range(2):  # as it was stored, and then translated again for another engine
        picture = Library(eng, tmp_path / "s.db").picture(1)
        assert (picture.warp, picture.comp) == (entry.preset.warp, entry.preset.comp) and picture.cost > 10
        assert picture.comp.textures == ("sky", "blur2") and picture.comp.turns == ("rot_s1",)
        assert picture.images["sky"].shape == (8, 16, 3) and picture.images["sky"][4, 4, 0] > 200
        monkeypatch.setattr(collection, "version", lambda _engine: "another")


# -- shaders ----------------------------------------------------------------------------------------
def run_shader(gfx, body, before="", kind=shaders.COMP, look=None):
    """The color that a shader gives in the middle of the picture."""
    text = f"{before}\nshader_body\n{{\n{body}\n}}"
    shader = shaders.translate(text, kind, lambda name: (name, 64, 64))
    picture = collection.Picture(1, "", "", b"", None, shader, {name: np.full((4, 4, 3), 51, np.uint8) for name in shader.textures if name == "sky"})
    effects = Effects(gfx.ren, picture, {})
    while not effects.finish():
        pass
    canvas = Canvas(gfx.ren, (64, 32), effects)
    if look is None:
        look = Look(gamma=1, decay=1, echo_zoom=1, bass=0.25, mid=0.5, treb=0.75)
        look.blur[:] = 0, 1, 0, 1, 0, 1, 0
        look.q[:] = [i / 40 for i in range(32)]
    gfx.ren.clear()
    for target in canvas.last, canvas.next:
        gfx.ren.draw_to(target, (102, 153, 204, 255))
    gfx.ren.draw_to(None)
    grid = np.array([(x, y, x / 1280, y / 720) for y in (0, 720) for x in (0, 1280)], np.float32)
    canvas.draw(SimpleNamespace(look=look, grid=grid, columns=1, draws=[]), 5.0, age=2.0, fps=60, frame=7, progress=0.5)
    canvas.show()
    color = gfx.ren.screenshot()[360, 640] / 255
    gfx.ren.clear()
    return color


@pytest.mark.parametrize("body, color", [
    ("ret = float3(1, 2, 3) / 4;", (0.25, 0.5, 0.75)), ("ret = 3 / 2 * 0.5;", 0.5), ("int n = 7; ret = (n % 4) / 4.0;", 0.75),
    ("ret = float4(.1, .2, .3, .4);", (0.1, 0.2, 0.3)), ("ret = float2(.3, .6).yxx;", (0.6, 0.3, 0.3)), ("float a = .4; ret = a.xxx;", 0.4),
    ("ret.xy = mul(float2(1, 2), float2x2(.1, .2, .3, .4));", (0.7, 1, 0)), ("ret = mul(float2x2(.1, .2, .3, .4), float2(1, 2)).xyx * .5;", (0.25, 0.55, 0.25)),
    ("ret = mul(float2(1, 1), float2x3(.1, .2, .3, .4, .5, .6));", (0.5, 0.7, 0.9)), ("ret = transpose(float2x3(.1, .2, .3, .4, .5, .6))[1].xyy;", (0.2, 0.5, 0.5)),
    ("float3x3 m = float3x3(.1, 0, 0, 0, .2, 0, 0, 0, .3); ret = mul(m, mul(m, float3(9, 9, 9))); ret.x += m._m11;", (0.29, 0.36, 0.81)),
    ("float2x2 a = float2x2(1, 2, 3, 4), b = float2x2(0, 1, 1, 0); ret = mul(a, b)[0].xyy / 4;", (0.5, 0.25, 0.25)),
    ("ret = (float3(1, 0, 1) > 0.5) * 0.5;", (0.5, 0, 0.5)), ("ret = float3(.2, .8, .5) > .4 ? .3 : float3(.6, .7, .8);", (0.6, 0.3, 0.3)),
    ("ret = (1 > 2 || uv.x < 2) && !(uv.y > 3);", 1), ("float a = 0; for (int i = 0; i < 5; i++) a += .1; ret = a + i * .1;", 1),
    ("int n = 0; while (n < 3) { ret += .1; n = n + 1; }", 0.3), ("int n = 0; do { ret += .2; n++; } while (n < 2);", 0.4),
    ("for (int i = 0; i < 9; i++) { if (i == 4) break; ret += .1; }", 0.4), ("ret = fmod(-5, 3) + 2.5;", 0.5), ("ret = frac(-.25);", 0.75),
    ("ret = pow(-.5, 2) + pow(-.5, 3) + pow(.25, .5) - .125;", 0.5), ("ret = (float3)0.5;", 0.5), ("ret = lerp(.2, float3(1, .6, .2), .5);", (0.6, 0.4, 0.2)),
    ("float s, c; sincos(0.5, s, c); ret = float3(s, c, 0);", (0.479, 0.878, 0)), ("float w; ret = modf(2.75, w); ret.x = w / 4;", (0.5, 0.75, 0.75)),
    ("ret = max(.2, min(int(2.9), .7)) + lum(1) - 1.1;", 0.7), ("q1 = .5; ret = q1; ret.y = q9;", (0.5, 0.2, 0.5)), ("ret = float3(bass, mid, treb);", (0.25, 0.5, 0.75)),
    ("ret = GetPixel(uv);", (0.4, 0.6, 0.8)), ("ret = tex2D(sampler_fc_main, uv * 9).zyx;", (0.8, 0.6, 0.4)), ("ret = GetBlur1(uv) * GetBlur3(uv);", (0.16, 0.36, 0.64)),
    ("ret = tex2Dlod(sampler_pw_main, float4(uv, 0, 0)).xxx;", 0.4), ("ret = tex2D(sampler_sky, uv).xyz * texsize_sky.x / 128;", 0.1),
    ("ret = progress; ret.x = frame / 10; ret.y = time / 4;", (0.7, 0.5, 0.5)), ("uv = uv.yx + .1; ret = float3(uv, uv_orig.x);", (0.6, 0.6, 0.5)),
    ("ret = float3(rad, ang / 7, aspect.y) * float3(1, 0, 1);", (0.02, 0, 0.5625)), ("ret = texsize.x * texsize.z * .5;", 0.5),
    ("ret = 0.3; if (uv.x > .9) ret = 1; else if (uv.y > .2) { ret *= 2; }", 0.6), ("float3 a = .2, b = a * 2; ret = a + b; ret.b -= .1;", (0.6, 0.6, 0.5)),
    ("ret = any(float2(0, 1)) * .4 + all(float2(0, 1));", 0.4), ("ret = -(-0.25) - -.5;", 0.75), ("half4 h = half4(uv, .3, 1); ret = h.zzz * h.a;", 0.3),
])
def test_shaders_calculate_what_directx_would(gfx, body, color):
    near = 0.03 if "uv" in body and "rad" not in body else 0.012
    np.testing.assert_allclose(run_shader(gfx, body), np.broadcast_to(color, 3), atol=near)


@pytest.mark.parametrize("before, body, color", [
    ("#define half_of(x) ((x) * .5)\n#define ONE 1", "ret = half_of(half_of(ONE) + ONE);", 0.75),
    ("#define DARK\n#ifdef DARK\n#define LIGHT .2\n#else\n#define LIGHT .9\n#endif", "ret = LIGHT;", 0.2),
    ("#if 2 > 3\nfloat x = .1;\n#elif 1\nstatic float x = .3;\n#endif", "x += .1; ret = x;", 0.4),
    ("float twice(float a) { return a * 2; }\nfloat3 twice(float3 a, float b) { a.x = b; return a * 2; }", "ret = twice(float3(0, .1, .2), twice(.1));", (0.4, 0.2, 0.4)),
    ("void swap(inout float a, inout float b, out float c) { float d = a; a = b; b = d; c = .5; }", "ret = float3(.1, .9, 0); swap(ret.x, ret.y, ret.z);", (0.9, 0.1, 0.5)),
    ("static const float steps[3] = {.1, .3, .6};", "for (int i = 0; i < 3; i++) ret[i] = steps[i];", (0.1, 0.3, 0.6)),
    ("static const int most = 4; // comment\n/* another\none */ sampler2D sampler_fw_noise_lq;", "for (int i = 0; i < most; i++) ret += .1;", 0.4),
    ("float early(float a) { if (a > .5) { return .2; } }", "ret = early(.9);", 0.2),
    ("sampler sampler_mine = sampler_state { Texture = <foo>; };", "float mix = .2, texture2D_ = .1, sample = mix; ret = sample + texture2D_;", 0.3),
])
def test_programs_in_front_of_the_body(gfx, before, body, color):
    np.testing.assert_allclose(run_shader(gfx, body, before), np.broadcast_to(color, 3), atol=0.012)


def test_noise_is_soft_and_has_no_seams(gfx):
    for name in (*shaders.NOISE, *shaders.VOLUMES):
        pixels = noise(name).astype(int)
        assert 90 < pixels.mean() < 165 and pixels.std() > 25
        if name in ("noise_mq", "noise_hq"):
            assert np.abs(np.diff(pixels, axis=0, append=pixels[:1])).mean() < 35
    assert noise("noisevol_hq").shape == (136, 272, 4)
    shades = [run_shader(gfx, f"ret = tex3D(sampler_noisevol_hq, float3(.3, .7, {z})).xyz;") for z in (0.4999, 0.5001, 1.5, 0.75)]
    np.testing.assert_allclose(shades[0], shades[1], atol=0.03)
    np.testing.assert_allclose(shades[1], shades[2], atol=0.03)
    assert np.abs(shades[0] - shades[3]).max() > 0.03


@pytest.mark.parametrize("body", [
    "ret = 1", "ret = foo;", "ret = foo(1);", "ret = float2(1, 2);", "ret = float3(1, 2);", "ret = sin(1, 2);", "ret = tex2D(sampler_main);", "ret = 1 / 0;",
    "bass.x.y = 1; 5 = 6;", "float a[2]; ret = a[7];", "ret = uv.z;", "struct x { float a; };", "ret = (1;", "int i = 5 << 1;", "ret = tex2D(uv, uv);", "ret = 1 ? ;", "@",
])
def test_shaders_that_make_no_sense_are_refused(body):
    with pytest.raises(shaders.ShaderError):
        shaders.translate(f"shader_body {{ {body} }}", shaders.COMP)


def test_no_shader_can_stop_the_graphics_chip(gfx):
    assert run_shader(gfx, "while (uv.x > -5) ret += .001;")[0] == pytest.approx(0.255, abs=0.01)
    endless = shaders.translate("shader_body { for (int i = 0; i < 5; i--) { ret += 1; } }", shaders.COMP)
    known = shaders.translate("shader_body { for (int i = 0; i < 5; i++) { ret += 1; } }", shaders.COMP)
    assert "guard" in endless.code and "guard" not in known.code and known.cost < endless.cost
    for text in "#define a a b\n" * 3 + "#define b a a\nshader_body { ret = b; }", "shader_body {" + "(" * 5000, "#define f(x) f(x) f(x)\nshader_body { f(1) }":
        with pytest.raises(shaders.ShaderError):
            shaders.translate(text, shaders.COMP)


def test_the_warp_shader_bends_the_picture_and_the_other_one_shows_it(gfx, studio, eng, tmp_path):
    entries = [shaded(eng, "red", "ret = float3(1, 0, 0) * saturate(.5 + GetBlur1(uv)) + tex2D(sampler_rand00, uv).xyz * .01;", score=3), simple(eng, "plain", 1, score=2),
               shaded(eng, "green", "ret = float3(0, .8, 0);", score=1)]
    entries.insert(1, Entry("damaged", "x", presets.Preset(entries[0].preset.data, {}, comp=shaders.Shader("no shader", (), (), 1)), score=2.5))
    path = make(tmp_path / "lightshow.db", eng, *entries)
    studio.apply({"show_order": "loop", "show_seconds": 600, "show_pool": "all"})
    lights = LightShow(studio, gfx.ren, studio.ears, path=path)

    def play(name, more=0.0):
        until = time.monotonic() + 30
        while (lights.picture is None or lights.picture.name != name or more > 0) and time.monotonic() < until:
            if lights.picture is not None and lights.picture.name == name:
                more -= 1 / 60
            gfx.ren.present()
            gfx.ren.clear()
            lights.frame(1 / 60)
            if lights._coming is not None:
                time.sleep(0.005)
        assert lights.picture.name == name
        return gfx.ren.screenshot()[300, 400].astype(int)

    red = play("red", 3)
    assert red[0] > 100 and red[1] < 20
    studio.show_wish = "next"
    play("plain", 0.2)
    assert lights.old.picture.name == "red" and lights.melt is not None and len(lights._broken) == 1
    frames = lights.old.frames
    play("plain", 0.5)
    assert lights.old.frames > frames + 10          # the last visual still moves while it leaves
    play("plain", 3)
    assert lights.old is None and lights.melt is None and lights.now.canvas.effects is None
    studio.show_wish = "next"
    assert abs(play("green", 3) - (0, 204, 0)).max() < 4
    studio.show_wish = "back"
    play("plain")
    lights.close()


# -- the show ---------------------------------------------------------------------------------------
@pytest.fixture()
def stage(gfx, studio, tmp_path, monkeypatch):
    """A studio with visuals of its own, and a function that lets time pass."""
    monkeypatch.setattr(collection, "PATH", tmp_path / "lightshow.db")
    show, now = Show(studio, gfx, studio.ears), time.monotonic()

    def run(seconds, until=None):
        nonlocal now
        for _ in range(round(seconds * 60)):
            now += 1 / 60
            show.frame(1 / 60, now)
            gfx.ren.present()
            if until and until():
                return True
            if show.lights.picture is None or show.lights._coming is not None:
                time.sleep(0.005)  # the visuals come from another thread
        return False

    yield SimpleNamespace(show=show, studio=studio, run=run, gfx=gfx)
    show.close()


def begin(stage):
    assert stage.run(60, until=lambda: stage.show.lights.picture is not None), stage.show.lights.problem
    return stage.show.lights


def test_the_show_begins_and_moves(stage):
    lights = begin(stage)
    stage.run(3)
    first = stage.gfx.ren.screenshot().astype(int)
    stage.run(1)
    second = stage.gfx.ren.screenshot().astype(int)
    assert first.max() > 60 and np.abs(first - second).mean() > 0.2
    assert stage.studio.show["id"] == lights.picture.id and stage.studio.show["own"]


def test_hard_visuals_are_computed_on_another_core(stage, monkeypatch):
    monkeypatch.setattr(lightshow_player, "HARD", 0.0)
    lights = begin(stage)
    assert not lights.now.ahead
    stage.run(1)
    first = lights.now
    assert first.ahead and first._next is not None and lights.computed > 0
    before = stage.gfx.ren.screenshot().astype(int)
    stage.run(1)
    assert np.abs(before - stage.gfx.ren.screenshot().astype(int)).mean() > 0.2, "it still moves"
    for _ in range(3):      # two of them at once, and one is dropped while a frame of it is still computed
        number = lights.picture.id
        stage.studio.show_wish = "next"
        assert stage.run(10, until=lambda number=number: lights.picture.id != number)
        stage.run(0.3)
    stage.run(4)
    assert lights.old is None and not lights._broken

    def damaged(*_):
        raise EngineError("damaged")

    monkeypatch.setattr(lights.house.engine, "_frame", damaged)
    with pytest.raises(EngineError):
        stage.run(1)


def test_the_size_of_a_picture_is_measured_and_not_guessed(stage, monkeypatch):
    lights, costs = begin(stage), {}
    monkeypatch.setattr(lights, "_watch", lambda now: None)     # the chip of whoever runs this test does not matter

    def measure(work, *arguments):
        act = lights.now
        work(*arguments)
        return 5.0 if work == lights.show else scaled(costs.get(act.picture.id, 5.0), act.canvas.size, SIZES[0])

    monkeypatch.setattr(lights, "_measure", measure)
    lights.house.heavy.clear()
    lights._display.clear()
    light, medium, heavy = [number for number in lights.library.ids() if number != lights.picture.id][:3]
    # Milliseconds for the largest size. The guess before says the opposite.
    costs.update({light: 8.0, medium: 15.0, heavy: 90.0})
    monkeypatch.setattr(collection.Picture, "cost", property(lambda picture: 9999 if picture.id == light else 0))
    for number, first, level in (light, 3, 0), (medium, 0, 1), (heavy, 0, len(SIZES) - 1):
        stage.studio.show_wish = number
        assert stage.run(10, until=lambda number=number: lights.picture.id == number)
        assert lights.now.level == first
        assert stage.run(2, until=lambda number=number: number in lights.house.heavy) and lights.change < 1, "while it is still faint"
        assert lights.now.level == level and lights.now.canvas.size == SIZES[level] and lights.house.heavy[number] == level
        stage.run(6)
    # Once it is known, nothing is measured again.
    monkeypatch.setattr(lights, "_measure", None)
    stage.studio.show_wish = light
    assert stage.run(10, until=lambda: lights.picture.id == light) and lights.now.level == 0
    stage.run(1)


def test_one_visual_stays_for_good_and_after_a_restart(stage):
    lights = begin(stage)
    stage.studio.show_wish = number = lights.library.ids()[3]
    assert stage.run(5, until=lambda: lights.picture.id == number)
    lights.now.age = 1e6
    stage.run(3)
    assert lights.picture.id == number and stage.studio.show_order == "one"
    stage.show.close()
    stage.show._begin()
    assert begin(stage).picture.id == number


def test_blackout_is_black_and_the_show_goes_on_behind_it(stage):
    lights = begin(stage)
    stage.studio.set_toast("A note", seconds=60)
    stage.run(1)
    stage.studio.apply({"blackout": True})
    stage.run(0.1)
    assert 0 < stage.show.dark < 1, "it fades"
    stage.run(0.5)
    frames = lights.now.frames
    stage.run(0.1)
    assert stage.gfx.ren.screenshot().max() == 0 and lights.now.frames > frames
    stage.studio.apply({"blackout": False})
    stage.run(0.5)
    assert stage.gfx.ren.screenshot().max() > 60


def test_an_audience_sees_no_notes(stage):
    lights = begin(stage)
    stage.run(0.2)
    shown = []
    stage.show.messages._note = lambda text, *_: shown.append(text)
    stage.studio.set_toast("Connected", seconds=60)
    stage.run(0.1)
    assert shown and lights.now
    stage.studio.apply({"live": True})
    shown.clear()
    stage.run(0.1)
    assert not shown


@pytest.mark.parametrize("hotspot", [True, False])
def test_the_card_for_phones(stage, hotspot, monkeypatch):
    begin(stage)
    network = {"ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.1.20", "ap_enabled": hotspot}
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: dict(network))
    stage.studio.first_password, stage.studio.show_qr_overlay = "abc-def", True
    stage.run(0.1)
    seen = stage.gfx.ren.screenshot().astype(int)
    assert abs(seen[360, 640] - (23, 22, 20)).max() < 4, "a dark card in the middle"
    for left, there in (300, hotspot), (750, True):
        code = seen[200:440, left:left + 160]
        assert ((code.min(2) > 250).mean() > 0.3 and (code.max(2) < 5).mean() > 0.3) == there
    card = stage.show.connect.picture
    stage.studio.first_password = ""
    stage.run(0.1)
    assert stage.show.connect.picture is card and stage.show.connect.shown == ""


def test_the_card_follows_the_network(stage, monkeypatch):
    begin(stage)
    network = {"ssid": "TestNet", "password": "example-password", "portal_url": "http://192.168.4.1", "eth_url": "http://192.168.1.20", "ap_enabled": True}
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: dict(network))
    card, words = stage.show.connect, []
    monkeypatch.setattr(card, "LOOK", 0.0)
    text = card.gfx.text
    monkeypatch.setattr(card.gfx, "text", lambda line, *rest, **more: (words.append(line), text(line, *rest, **more)))
    stage.studio.show_qr_overlay = True
    stage.run(0.1)
    assert "TestNet" in words and "192.168.4.1" in words and not any("192.168.1.20" in word for word in words)
    words.clear()
    stage.run(0.1)
    assert "TestNet" not in words, "it is painted once"
    network |= {"wifi": "Home", "addresses": ["http://192.168.1.20"]}
    stage.run(0.1)
    assert "In Home:  192.168.1.20" in words and "192.168.4.1" in words
    words.clear()
    network["ap_enabled"] = False
    stage.run(0.1)
    assert "Home" in words and "192.168.1.20" in words and "TestNet" not in words and "In Home:  192.168.1.20" not in words


def test_new_visuals_are_used_without_a_restart(stage, monkeypatch):
    lights = begin(stage)
    monkeypatch.setattr(stage.studio.download, "taken", lambda: stage.show.lights is lights)
    stage.run(0.1)
    assert stage.show.lights is not lights and begin(stage).picture


@pytest.mark.parametrize("order", ["loop", "shuffle"])
def test_visuals_change_after_the_chosen_time(stage, order):
    lights = begin(stage)
    stage.studio.apply({"show_order": order, "show_seconds": 5})
    everything = lights.library.ids()
    seen, last = [lights.picture.id], []
    for _ in range(len(everything) * 2 - 1):
        on = lights.picture.id
        assert not stage.run(max(0.0, 4.8 - lights.now.age), until=lambda on=on: lights.picture.id != on)
        assert stage.run(4, until=lambda on=on: lights.picture.id != on)
        seen.append(lights.picture.id)
    first, last = seen[:len(everything)], seen[len(everything):]
    assert sorted(first) == sorted(everything)
    if order == "loop":
        assert first == last and first == everything[everything.index(seen[0]):] + everything[:everything.index(seen[0])]
    else:
        assert all(a != b for a, b in zip(seen, seen[1:], strict=False))


def test_changes_wait_for_the_bar_if_the_beat_is_known(stage, monkeypatch):
    lights, clock = begin(stage), SimpleNamespace(tempo=120.0, bar=7, bar_position=2.0)
    monkeypatch.setattr(stage.studio, "clock", clock)
    stage.studio.apply({"show_order": "loop", "show_seconds": 5})
    on = lights.picture.id
    assert not stage.run(9, until=lambda: lights.picture.id != on), "the bar goes on"
    clock.bar_position = 0.1
    assert stage.run(0.1, until=lambda: lights.picture.id != on)
    # A computer that draws slowly may miss the first beat.
    on = lights.picture.id
    clock.bar_position = 2.0
    assert not stage.run(9, until=lambda: lights.picture.id != on)
    clock.bar = 8
    assert stage.run(0.1, until=lambda: lights.picture.id != on)
    # Nobody who asks has to wait, and without a tempo there is nothing to wait for.
    on = lights.picture.id
    stage.studio.show_wish = "next"
    assert stage.run(4, until=lambda: lights.picture.id != on)
    on, clock.tempo = lights.picture.id, None
    assert stage.run(9, until=lambda: lights.picture.id != on)


def test_next_back_and_hidden_ones(stage):
    lights = begin(stage)
    first = lights.picture.id
    stage.studio.show_wish = "next"
    assert stage.run(5, until=lambda: lights.picture.id != first)
    stage.studio.show_wish = "back"
    assert stage.run(5, until=lambda: lights.picture.id == first)
    keep = lights.library.ids()[0]
    for number in lights.library.ids()[1:]:
        lights.library.judge(number, hidden=True)
    assert {lights._next() for _ in range(5)} == {keep}
    lights.library.judge(keep, hidden=True)
    assert lights._next() is None and "hidden" in lights.problem
    lights.library.judge(keep, hidden=False)
    assert lights._next() == keep and not lights.problem


def test_what_strobes_stays_out_even_if_nothing_else_is_left(stage, monkeypatch):
    lights = begin(stage)
    everything, asked = lights.library.ids(), lights.library.ids
    monkeypatch.setattr(lights.library, "ids", lambda pool="best", calm=True: [] if calm else asked(pool, calm))
    lights._list_of = None
    assert stage.studio.show_calm and lights._next() is None and "strobe" in lights.problem
    stage.studio.apply({"show_calm": False})
    assert lights._next() in everything and not lights.problem


def test_a_collection_that_cannot_be_read(stage, monkeypatch):
    lights = begin(stage)
    on = lights.picture.id

    def broken(*_args):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(lights.library, "picture", broken)
    stage.studio.show_wish = "next"
    assert stage.run(5, until=lambda: "Copy it" in lights.problem)
    frames = lights.now.frames
    stage.run(1)
    assert lights.picture.id == on and lights.now.frames > frames, "the show goes on with what it has"


def test_favorites_only(stage):
    lights = begin(stage)
    stage.studio.apply({"show_pool": "liked", "show_order": "loop"})
    assert lights._next() in lights.library.ids()  # without favorites there is something to see anyway
    chosen = lights.library.ids()[1::2]
    for number in chosen:
        lights.library.judge(number, liked=True)
    lights.now = None
    assert lights._next() == chosen[0]


def test_favorites_stay_in_their_places(stage):
    """Somebody learns where they are on a tablet."""
    library, studio = begin(stage).library, stage.studio
    a, b, c, *_ = library.ids()
    for number in b, c, a:
        library.judge(number, liked=True)
    assert [number for number, *_ in library.favorites(9)] == [b, c, a] and library.favorites(9)[0][1:] == (library.picture(b).key, library.picture(b).name, False)
    assert len(library.favorites(2)) == 2 and [studio.board.place(number) for number in (a, b, c, None)] == [3, 1, 2, 0]
    studio.show_wish = b
    assert stage.run(5, until=lambda: stage.show.lights.picture.id == b)
    stage.run(0.1)
    studio.parameters.set("/show/liked", 1)
    assert stage.run(30, until=lambda: studio.parameters.get("/show/liked").get() is True)
    assert [number for number, *_ in library.favorites(9)] == [b, c, a] and studio.parameters.get("/show/liked").get() is True
    studio.parameters.set("/show/liked", 0)
    assert stage.run(30, until=lambda: studio.parameters.get("/show/liked").get() is False)     # the show tells it a few times a second
    assert [number for number, *_ in library.favorites(9)] == [c, a]
    assert studio.parameters.get("/show/play").get() == 0
    studio.parameters.set("/show/play", 2)
    assert stage.run(5, until=lambda: stage.show.lights.picture.id == a)
    assert stage.run(30, until=lambda: studio.parameters.get("/show/play").get() == 2)


def test_a_random_visual_leaves_the_sequence_alone(stage):
    lights, studio = begin(stage), stage.studio
    studio.apply({"show_order": "loop", "show_pool": "all"})
    count, first = len(lights.library.ids("all", True)), lights.picture.id
    chance = [lights._next(lights._random) for _ in range(count - 1)]
    assert len(set(chance)) == count - 1 and first not in chance, "each comes once before one comes twice"
    studio.parameters.set("/show/random", 1)
    assert stage.run(5, until=lambda: lights.picture.id != first)
    on = lights.picture.id
    assert studio.show_order == "loop" and lights._next() == lights.list[(lights.list.index(on) + 1) % count]


def test_transitions_of_the_show(stage):
    lights, studio = begin(stage), stage.studio
    stage.run(2)
    for way in "cut", "fade", "black", "melt":
        studio.apply({"show_change": way, "show_seconds": 600})
        on, studio.show_wish = lights.picture.id, "next"
        assert stage.run(5, until=lambda on=on: lights.picture.id != on)
        assert lights._way == way
        darkest, steps = 255, 0
        while lights.change < 1:
            stage.show.frame(1 / 60, time.monotonic())
            darkest, steps = min(darkest, stage.gfx.ren.screenshot().max()), steps + 1
            stage.gfx.ren.present()
        assert (steps == 0) == (way == "cut") and (darkest < 25) == (way == "black")
        stage.run(1)


def test_a_slow_fade_and_a_blackout(stage):
    begin(stage)
    stage.run(2)

    def light():
        stage.show.frame(0, time.monotonic())
        pixels = stage.gfx.ren.screenshot().astype(int)
        stage.gfx.ren.present()
        return pixels.mean()

    full = light()
    stage.studio.apply({"fade": True})
    stage.studio.set_toast("Nobody shall read this in the dark", seconds=60)
    stage.run(2.5)
    assert 0.2 * full < light() < 0.8 * full
    stage.studio.apply({"blackout": True})
    stage.run(0.5)
    assert light() == 0
    stage.run(2.5)
    stage.studio.apply({"blackout": False})
    stage.run(1)
    assert light() == 0, "it was faded out in the meantime"
    stage.studio.apply({"fade": False})
    stage.studio.set_toast("")
    stage.run(5.2)
    assert light() > 0.5 * full


def test_a_broken_collection_is_reported(gfx, studio, tmp_path):
    broken = tmp_path / "lightshow.db"
    broken.write_bytes(b"this is no database" * 100)
    lights = LightShow(studio, gfx.ren, studio.ears, path=broken)
    for _ in range(500):
        if lights.failed:
            break
        time.sleep(0.02)
    assert "cannot be opened" in lights.problem and not lights.frame(1 / 60)
    lights.close()


def test_a_frame_from_another_core_is_the_same(eng):
    data = presets.translate((collection.OWN / "Petal Clock.milk").read_text(), eng.names, eng.operations).data
    expected = perform(eng, data, 3)
    eng.start(5)
    running, sheet, room = eng.open(data), Sheet(eng.columns, eng.rows, ROOM), np.zeros((ROOM, 20), np.float32)
    jobs = [eng.ahead(sheet, running, 1.5 + i / 60, 60, 0, ROOM) for i in range(3)]
    eng.hear(bytes(4096), 1, 60)                    # nobody hears anything before all of them are done
    assert all(job.done() and job.result() > 0 for job in jobs) and sheet.time == 1.5 + 2 / 60
    np.testing.assert_array_equal(sheet.grid, expected.grid)
    sheet.lay(room.ctypes.data, ROOM)
    np.testing.assert_array_equal(room[:sheet.look.quads], expected.quads)
    drawn = sheet.look.quads
    assert drawn > 9 and sum(draw.count for draw in sheet.draws[:sheet.look.draws]) == drawn
    sheet.lay(room.ctypes.data, 5)
    assert sum(draw.count for draw in sheet.draws[:sheet.look.draws]) == 5


def test_a_damaged_picture_is_left_out(gfx, studio, eng, tmp_path):
    path = make(tmp_path / "lightshow.db", eng, Entry("broken", "zoom=1", presets.Preset(b"nonsense", {}), score=3), simple(eng, "fine", 1))
    studio.apply({"show_order": "loop"})
    lights = LightShow(studio, gfx.ren, studio.ears, path=path)
    until = time.monotonic() + 30
    while lights.picture is None and time.monotonic() < until:
        gfx.ren.clear()
        lights.frame(1 / 60)
        gfx.ren.present()
        time.sleep(0.005)
    assert lights.picture.name == "fine"
    lights.close()


# -- game controller, keyboard and mouse ----------------------------------------------------------------
@pytest.mark.parametrize("hand, start, end", [
    ({"push_x": 1}, (400, 300), (634, 300)), ({"push_y": 1}, (400, 300), (400, 534)),       # right, and down
    ({"zoom": 1}, (860, 360), (984, 360)), ({"turn": 1}, (860, 360), (830, 471)),            # larger, and clockwise
    ({"swirl": 1}, (740, 360), (673, 455)),
])
def test_the_picture_follows_the_hand(gfx, eng, hand, start, end):
    """A bright spot in a visual that does not move by itself."""
    eng.start(5)
    running = eng.open(presets.translate(preset(fDecay=1.0, warp=0.0, rot=0.0, fWaveAlpha=0.0, fGammaAdj=1.0), eng.names, eng.operations).data)
    steer, canvas = Steer(), Canvas(gfx.ren)
    y, x = np.mgrid[:360, :640] * 2
    spot = (255 * np.exp(-((x - start[0]) ** 2 + (y - start[1]) ** 2) / 800)).astype(np.uint8)
    canvas.feed(Texture.from_array(gfx.ren, np.repeat(spot[:, :, None], 3, axis=2)))
    steer.__dict__.update(hand)
    for i in range(30):
        address, room = canvas.lend()
        eng.frame(running, i / 60, 60, 0, address, room)
        steer.advance(1 / 60)
        steer.bend(eng.grid, 1 / 60)
        canvas.draw(eng, i / 60)
        gfx.ren.present()
        gfx.ren.clear()
    canvas.show()
    seen = gfx.ren.screenshot()[:, :, 1].astype(float)
    gfx.ren.present()
    seen[seen < seen.max() * 0.6] = 0
    yy, xx = np.mgrid[:720, :1280]
    assert np.hypot((xx * seen).sum() / seen.sum() - end[0], (yy * seen).sum() / seen.sum() - end[1]) < 6


def test_strokes_and_splashes_stay_where_they_are():
    y, x = np.mgrid[:28, :49]
    flat = np.stack((x * 1280 / 48, y * 720 / 27, x / 48, y / 27), -1).reshape(-1, 4).astype(np.float32)
    steer, grid = Steer(), flat.copy()
    steer.bend(grid, 1 / 60)
    assert np.array_equal(grid, flat)
    steer.stroke(640, 360, 64, 0)
    steer.bend(grid, 1 / 60)
    moved = np.hypot(*(grid - flat)[:, 2:].T).reshape(28, 49)
    assert moved[13:15, 24].max() == pytest.approx(0.05, abs=0.003) and moved[:, :8].max() < 1e-3
    steer.splash(320, 180)
    grid = flat.copy()
    steer.advance(0.1)
    steer.bend(grid, 1 / 60)
    moved = np.hypot(*(grid - flat)[:, 2:].T).reshape(28, 49)
    assert moved[:, :20].max() > 0.005 > moved[:, 30:].max()
    steer.advance(1.0)
    grid = flat.copy()
    steer.bend(grid, 1 / 60)
    assert np.array_equal(grid, flat), "it is over"


class Pad:
    """A controller as pygame shows it."""

    plugged = [("Xbox Series X Controller", 7)]

    def __init__(self, index):
        self.name, self.number = self.plugged[index]
        self.axes = {}

    def as_joystick(self):
        return SimpleNamespace(get_instance_id=lambda: self.number)

    def get_axis(self, axis):
        return self.axes.get(axis, 900)  # no stick rests exactly in the middle


class Player:
    """Somebody with a controller, a keyboard and a mouse."""

    def __init__(self, stage):
        self.desk, self.stage = stage.show.desk, stage

    def send(self, kind, **facts):
        self.desk.inputs.handle(SimpleNamespace(type=kind, **facts))

    def press(self, *buttons, seconds=0.05):
        for button in buttons:
            self.send(pygame.CONTROLLERBUTTONDOWN, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))
            self.stage.run(seconds)
            self.send(pygame.CONTROLLERBUTTONUP, button=getattr(pygame, f"CONTROLLER_BUTTON_{button}"))

    def type(self, *keys):
        for key in keys:
            code = getattr(pygame, f"K_{key}")
            self.send(pygame.KEYDOWN, key=code, unicode=key if len(key) == 1 else "")
            self.stage.run(0.05)
            self.send(pygame.KEYUP, key=code)

    def point(self, x, y, click=0, rel=(0, 0), held=0):
        self.send(pygame.MOUSEMOTION, pos=(x, y), rel=rel, buttons=(held, 0, 0))
        if click:
            self.send(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=click)
        self.stage.run(0.05)


@pytest.fixture()
def player(stage, monkeypatch):
    monkeypatch.setattr(inputs.controller, "Controller", Pad)
    begin(stage)
    found = Player(stage)
    found.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    stage.run(0.05)
    return found


def test_a_controller_changes_visuals_and_moves_them(stage, player):
    lights, studio, desk = stage.show.lights, stage.studio, player.desk
    assert "Menu" in studio.toast[0]
    first = lights.picture.id
    player.press("A")
    assert stage.run(5, until=lambda: lights.picture.id != first)
    player.press("B")
    assert stage.run(5, until=lambda: lights.picture.id == first)
    player.press("Y")
    assert stage.run(5, until=lambda: first in lights.library.liked)
    player.press("RIGHTSHOULDER")
    assert studio.show_sensitivity == 125 and "125" in studio.toast[0]
    assert not lights.steer._now.any(), "a stick at rest moves nothing"
    pad = desk.inputs.pads[7]
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    stage.run(0.5)
    assert lights.steer._now[0] > 0.9 and not desk.open
    # The same controller plugged in again, and unplugged.
    player.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    player.send(pygame.CONTROLLERDEVICEREMOVED, instance_id=7)
    stage.run(0.5)
    assert not desk.inputs.pads and abs(lights.steer._now[0]) < 0.05 and "disconnected" in studio.toast[0]


def test_the_bar_sets_everything_and_closes_by_itself(stage, player):
    studio, desk = stage.studio, player.desk
    player.press("START")
    assert desk.open == "bar"
    player.press("DPAD_RIGHT", "DPAD_RIGHT", "DPAD_RIGHT")
    assert desk.buttons[desk.focus].caption == "Sequence"
    player.press("A")
    assert studio.show_order == "loop"
    player.press("DPAD_RIGHT", "DPAD_UP")
    assert studio.show_seconds == 45
    player.press("DPAD_DOWN", seconds=1.5)
    assert studio.show_seconds == 5, "holding it repeats"
    # The left stick finds its way through the bar, and does not push the picture meanwhile.
    desk.inputs.pads[7].axes[pygame.CONTROLLER_AXIS_LEFTX] = 30000
    stage.run(0.1)
    desk.inputs.pads[7].axes.clear()
    stage.run(0.1)
    assert desk.buttons[desk.focus].caption == "Play from" and not stage.show.lights.steer._now[0]
    stage.run(13)
    assert not desk.open


def test_pictures_are_found_with_the_keyboard(stage, player):
    lights, desk = stage.show.lights, player.desk
    everything = lights.library.ids()
    player.type("l")
    assert desk.open == "list" and stage.run(5, until=lambda: desk.count == len(everything)) and desk.text == ""
    assert [entry["id"] for entry in desk.entries] == everything
    assert stage.run(5, until=lambda: all(isinstance(picture, Texture) for picture in desk._pictures.values()))
    last = lights.library.search(size=100)[0][-1]
    word = next(word for word in last["name"].lower().split() if word.isalpha() and lights.library.search(word)[1] < len(everything))
    player.type(*word)
    wanted = [entry["id"] for entry in lights.library.search(word)[0]]
    assert desk.text == word and stage.run(5, until=lambda: [entry["id"] for entry in desk.entries] == wanted)
    player.type("F2")
    assert stage.run(5, until=lambda: wanted[0] in lights.library.liked)
    player.type("RETURN")
    assert not desk.open and stage.run(5, until=lambda: lights.picture.id == wanted[0])
    player.type("l", "x", "x", "x", "x")
    assert stage.run(5, until=lambda: desk.count == 0 and not desk.entries)
    player.type("RETURN", "RIGHT", "DOWN", "ESCAPE")
    assert not desk.open and stage.studio.running, "it only closes the list"


def test_the_mouse_draws_and_points(stage, player):
    lights, studio, desk = stage.show.lights, stage.studio, player.desk
    player.point(600, 300, rel=(20, 0), held=1)
    assert not desk.open and not lights.steer._strokes, "the visual has already taken it"
    player.point(600, 300, click=1)
    assert len(lights.steer._splashes) == 1
    assert stage.run(5, until=lambda: not lights.steer._splashes), "the ring runs out"
    player.point(600, 710)
    assert desk.open == "bar"
    captions = [button.caption for button in desk.buttons]
    player.point(round(desk._bar_x(captions.index("Sequence"))), 640, click=1)
    assert studio.show_order == "loop" and desk.open == "bar"
    player.send(pygame.MOUSEWHEEL, y=1)
    stage.run(0.05)
    assert studio.show_order == "shuffle"
    player.point(round(desk._bar_x(captions.index("Library"))), 640, click=1)
    assert desk.open == "list" and stage.run(5, until=lambda: desk.entries)
    player.point(*desk._card_at(1), click=1)
    assert not desk.open and stage.run(5, until=lambda: lights.picture.id == desk.entries[1]["id"])
    player.point(300, 300, click=3)
    assert desk.open == "bar"
    player.point(300, 300, click=1)
    assert not desk.open and len(lights.steer._splashes) == 0


def test_the_help_names_the_buttons_of_the_controller(stage, player, monkeypatch):
    shown = []
    text = stage.gfx.text
    monkeypatch.setattr(stage.gfx, "text", lambda words, *place, **more: (shown.append(words), text(words, *place, **more)))
    stage.studio.set_toast("Added to the favorites")
    player.type("h")
    assert player.desk.open == "help" and "LB, RB" in shown
    assert not stage.studio.toast[0]
    player.type("h")
    assert not player.desk.open
    monkeypatch.setattr(Pad, "plugged", [("DualSense Wireless Controller", 9)])
    player.send(pygame.CONTROLLERDEVICEADDED, device_index=0)
    shown.clear()
    player.type("h")
    assert "Triangle" in shown and "L1, R1" in shown


def test_the_audience_never_sees_a_menu_by_accident(stage, player):
    studio, desk = stage.studio, player.desk
    studio.apply({"live": True})
    player.press("START", "DPAD_UP")
    player.type("l", "h", "i", "RETURN")
    player.point(600, 710)
    assert not desk.open and not studio.show_qr_overlay
    player.send(pygame.MOUSEBUTTONDOWN, pos=(600, 710), button=3)
    stage.run(0.1)
    player.send(pygame.MOUSEBUTTONUP, pos=(600, 710), button=3)
    stage.run(1.3)
    assert not desk.open, "a short click is not a long one"
    player.press("START", seconds=1.1)
    assert desk.open == "bar"
    desk.focus = next(number for number, button in enumerate(desk.buttons) if button.caption == "Projection")
    player.press("A")
    assert not studio.live and not desk.open


def test_blackout_works_from_everywhere(stage, player):
    for menu in ("", "bar", "list", "help", "map"):
        player.desk.open = menu
        player.press("BACK")
        assert stage.studio.blackout and player.desk.open == menu
        player.press("BACK")
        assert not stage.studio.blackout
    player.desk.open = ""
    player.type("PERIOD")
    assert stage.studio.blackout


# -- the mapping at the projection -------------------------------------------------------------------
def corners(stage, number=0):
    return np.array(stage.studio.plans.mapping.zones[number].points)


def test_a_controller_moves_zones_and_corners(stage, player):
    plans, desk = stage.studio.plans, player.desk
    player.type("m")
    assert desk.open == "map" and plans.on
    pad, before = desk.inputs.pads[7], corners(stage)
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    stage.run(0.5)
    pad.axes.clear()
    moved = corners(stage) - before
    assert 0.1 < moved[0, 0] < 0.15 and np.ptp(moved, 0).max() < 1e-6 and abs(moved[0, 1]) < 1e-6 and not stage.show.lights.steer._now[0]
    player.press("X")
    assert desk.map.corner == 0
    pad.axes[pygame.CONTROLLER_AXIS_LEFTY] = 32767
    time.sleep(0.9)     # a rest ends what one undo takes back
    stage.run(0.3)
    pad.axes.clear()
    assert corners(stage)[0, 1] > 0.1 and (corners(stage)[1:, 1] == before[1:, 1]).all()
    player.type("z")
    assert corners(stage)[0, 1] == 0 and corners(stage)[0, 0] > 0.1
    player.type("z")
    np.testing.assert_allclose(corners(stage), before)
    desk.map.corner = None
    pad.axes[pygame.CONTROLLER_AXIS_RIGHTY] = 32767
    stage.run(0.5)
    pad.axes.clear()
    size = np.ptp(corners(stage), 0)
    assert 0.5 < size[0] < 0.8 and size[0] == pytest.approx(size[1])
    pad.axes[pygame.CONTROLLER_AXIS_RIGHTX] = 32767
    stage.run(0.5)
    pad.axes.clear()
    assert corners(stage)[0, 0] != pytest.approx(corners(stage)[3, 0], abs=0.02)
    player.press("B")
    assert not desk.open


def test_keys_begin_slowly_and_no_shape_breaks(stage, player):
    player.type("m", "c")
    player.type("d")
    assert 0 < corners(stage)[0, 0] < 0.004, "a short press is a small step"
    player.send(pygame.KEYDOWN, key=pygame.K_d, unicode="d")
    stage.run(9)
    player.send(pygame.KEYUP, key=pygame.K_d)
    assert 0.5 < corners(stage)[0, 0] < 1 and shapes.convex(corners(stage)), "it stops before the outline folds over"


def test_the_mouse_takes_hold_of_corners(stage, player):
    desk, plans = player.desk, stage.studio.plans
    player.type("m", "n")
    assert len(plans.mapping.zones) == 2 and desk.map.number == "z2"
    x, y = (corners(stage, 1)[0] * (1280, 720)).tolist()
    player.point(round(x) + 6, round(y) + 4, click=1)
    assert desk.map.corner == 0
    player.point(round(x) - 34, round(y) + 34, rel=(-40, 30), held=1)
    np.testing.assert_allclose(corners(stage, 1)[0] * (1280, 720), (x - 40, y + 30), atol=0.01)
    player.point(640, 320, click=1)
    player.point(660, 320, rel=(20, 0), held=1)
    assert desk.map.corner is None and corners(stage, 1)[2, 0] * 1280 == pytest.approx(0.65 * 1280 + 20)
    player.point(20, 20, click=1)
    assert desk.map.zone.id == "z1"
    player.point(300, 588, click=1)
    assert desk.map.page == 2
    player.point(20, 20, click=3)
    assert not desk.open


def test_every_button_of_the_editor_works(stage, player, monkeypatch):
    desk, studio = player.desk, stage.studio
    monkeypatch.setattr(finder, "cameras", list)
    player.type("m")
    for page in range(3):
        for number, button in enumerate(desk.map.pages[page][1]):
            for what in "ok", "up", "down":
                desk.map.page, desk.map.focus = page, number
                desk.map.press(what)
                stage.run(0.04)
                assert Mapping.read(asdict(studio.plans.mapping)) == studio.plans.mapping, button.caption
                desk.open = "map"
            assert isinstance(button.value(), str)
    desk.map.page = 0
    for _ in range(2):
        for _zone in studio.plans.mapping.zones:
            desk.map.press("delete")
            desk.map.press("delete")
    assert not studio.plans.mapping.zones
    for number in range(13):
        desk.map.focus = number
        desk.map.press("up")
        if number not in (9, 12):
            desk.map.press("ok")
    stage.run(0.1)


def test_a_visual_for_a_layer_comes_from_the_library(stage, player):
    desk, studio = player.desk, stage.studio
    player.type("m")
    desk.map.page = 1
    desk.map._choose_visual()
    assert desk.open == "list" and stage.run(5, until=lambda: desk.entries)
    entry = desk.entries[2]
    desk.spot = 2
    player.press("A")
    content = studio.plans.mapping.layers[0].content
    assert desk.open == "map" and (content.kind, content.key) == ("visual", entry["key"]) and studio.show_wish is None
    desk.map._choose_visual()
    player.press("B")
    assert desk.open == "map" and not desk.pick


def test_the_audience_never_sees_the_editor(stage, player):
    desk, studio = player.desk, stage.studio
    player.type("m")
    studio.apply({"live": True})
    stage.run(0.1)
    assert not desk.open
    player.type("m")
    desk.do("map")
    assert not desk.open
    studio.pointing = ("z1", 0, time.monotonic() + 5)
    drawn = []
    desk.map.mark = lambda *what: drawn.append(what)
    stage.run(0.1)
    assert not drawn
    studio.apply({"live": False})
    stage.run(0.1)
    assert drawn[0][:2] == ("z1", 0)


def test_the_strip_gets_out_of_the_way(stage, player):
    editor = player.desk.map
    player.type("m", "n")
    assert editor.top == 720 - STRIP
    stage.studio.plans.change(stage.studio.plans.mapping.with_zone("z2", points=((0.3, 0.85), (0.6, 0.85), (0.6, 0.98), (0.3, 0.98))))
    stage.run(0.05)
    assert editor.top == 0 and editor.under(editor._at(3), ROW) == 3


def test_shapes_that_were_found_become_zones(stage, player, monkeypatch):
    desk, studio = player.desk, stage.studio
    looking = studio.finder
    monkeypatch.setattr(finder, "cameras", lambda: [{"id": "0", "name": "Test"}])
    monkeypatch.setattr(finder, "works", lambda: True)

    def start(_camera):
        looking.state, looking._screen = "camera", np.zeros((180, 320), np.uint8)
        return True

    monkeypatch.setattr(looking, "start", start)
    player.type("m")
    desk.map._find()
    stage.run(0.1)
    assert not stage.gfx.ren.screenshot().any(), "nothing but the pattern"
    looking.state, looking._screen, looking.revision = "", None, 1
    looking.proposals = [{"shape": "rectangle", "points": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.5], [0.1, 0.5]]}, {"shape": "ellipse", "points": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.4], [0.5, 0.4]]}]
    stage.run(0.1)
    assert desk.open == "map" and desk.map.page == 3 and desk.map.taken == {0, 1}
    player.point(770, 180, click=1)
    assert desk.map.taken == {0}
    desk.map._take()
    zones = studio.plans.mapping.zones
    assert [(zone.id, zone.name, zone.layers) for zone in zones] == [("z1", "Rectangle 1", ("l1",))] and desk.map.page == 0


def test_any_button_ends_the_patterns(stage, player):
    pytest.importorskip("cv2")
    looking = stage.studio.finder
    assert looking.show_markers()
    stage.run(0.1)
    shown = stage.gfx.ren.screenshot()
    assert shown[360, 640].min() > 240 and shown[22:32, 40:90].max() < 20, "the border of the first marker"
    player.press("A")
    assert not looking.state and looking._screen is None


def test_the_bar_leads_to_the_home_screen_if_there_is_one(stage, player):
    assert player.desk.buttons[-1].caption == "Controls"
    stage.studio.home = True
    desk = Desk(stage.studio, stage.gfx, stage.show.lights)
    desk._show("bar")
    assert desk.buttons[-1].value() == "Home" and 0 < desk._bar_x(0) - desk.place / 2 and desk._bar_x(len(desk.buttons) - 1) + desk.place / 2 < 1280
    stage.gfx.ren.clear()
    desk.draw(1)
    last = len(desk.buttons) - 1
    assert desk._under(desk._bar_x(last), 652) == last
    desk.focus = last
    desk._in_bar("ok")
    assert not stage.studio.running
    desk._worker.shutdown()


def test_the_bar_and_the_keys_tap_and_move_the_beat(stage, player):
    studio = stage.studio
    assert all(callable(button.caption) is False for button in player.desk.buttons), "there is no clock"
    player.type("t", "LEFTBRACKET")
    assert studio.sync_offset == 0
    studio.sync = Sync(studio, network=False)
    studio.clock = studio.sync.clock
    desk = Desk(studio, stage.gfx, stage.show.lights)
    try:
        button = desk.buttons[9]
        assert (button.caption(), button.value()) == ("Tempo", "Tap")
        assert 0 < desk._bar_x(0) - desk.place / 2 and desk._bar_x(len(desk.buttons) - 1) + desk.place / 2 < 1280
        for beat in range(4):
            studio.clock.tick(100 + beat / 2)
            studio.clock.tap(100 + beat / 2)
        studio.clock.tick(101.6)
        assert (button.caption(), button.value()) == ("Tapped", "120")
        desk._show("bar")
        for focus in (0, 9):
            desk.focus = focus
            stage.gfx.ren.clear()
            desk.draw(1)
        for key, offset in (("earlier", 10), ("earlier", 20), ("later", 10)):
            desk.do(key)
            assert studio.sync_offset == offset and f"+{offset} ms" in studio.toast[0]
        # Up and down go through the sources that are there, and to "whatever is best".
        studio.clock.report("link", 1.0, 128.0, now=101.6)
        seen = []
        for _ in range(4):
            button.change(1)
            seen.append(studio.sync_source)
        assert set(seen) == {"auto", "link", "tap"} and seen[0] == seen[3] and "beat" in studio.toast[0].lower()
        desk.do("tap")
        assert studio.clock._taps
    finally:
        desk._worker.shutdown()
        studio.sync.close()
        studio.sync = studio.clock = None


def test_the_bar_goes_through_the_audio_inputs(stage, player):
    ears, desk = stage.studio.ears, player.desk
    desk._listen(1)
    assert stage.studio.input == "", "there is nothing to choose from"
    ears.found = [Input("line", "TASCAM", "line"), Input("webcam", "Webcam with a very long name", "camera")]
    desk._listen(1)
    assert stage.studio.input == "line"
    ears.source = SimpleNamespace(input=ears.found[0], close=lambda: None)
    desk._listen(1)
    assert stage.studio.input == "webcam" and "Webcam" in stage.studio.toast[0]
    ears.source = SimpleNamespace(input=ears.found[1], close=lambda: None)
    desk._listen(1)
    assert stage.studio.input == "line"
    ears.source = None


# -- the importer --------------------------------------------------------------------------------------
def test_flashes_are_counted_as_the_guideline_says():
    fps, areas = 30, 144
    t = np.arange(fps * 4) / fps

    def count(light, part=1.0):
        picture = np.zeros((len(t), areas))
        picture[:, :round(areas * part)] = light[:, None]
        return import_presets.flashes(picture, fps)

    blink = (t * 10 % 1 < 0.5) * 0.5
    assert count(blink) == pytest.approx(10, abs=1)
    assert count(blink, 0.2) == 0                       # too small to matter
    assert count(blink * 0.15) == 0                     # too weak
    assert count(0.85 + blink * 0.25) == 0              # its darker side is bright
    assert count((t * 1 % 1 < 0.5) * 0.5) <= 1.5        # a slow beat
    assert count(t / 4) <= 0.5                          # it only gets brighter


def test_dull_pictures_are_sorted_out():
    colors = np.random.default_rng(2).integers(0, 255, (6, 90, 160, 3), dtype=np.uint8)
    for frames, why in ((np.zeros_like(colors), "dark"), (np.full_like(colors, 255), "white"), (np.full_like(colors, 90), "empty"),
                        (np.repeat(colors[:1], 6, 0), "still"), (colors, "")):
        assert import_presets.fault(import_presets.looks(frames)) == why


def test_an_archive_becomes_a_collection(gfx, eng, tmp_path):
    """Uses processes of its own, as on the PC of an admin. Needs ``gfx`` only to know that there is OpenGL ES."""
    good = (collection.OWN / "Beat Rings.milk").read_text()
    with zipfile.ZipFile(tmp_path / "pack.zip", "w") as archive:
        for name, text in {"a/Rings.milk": good, "a/Rings copy (2).milk": good + "fRating=2\n", "b/shader.milk": good + "warp_1=`ret = 1;\n", "readme.txt": "hello",
                           "b/dark.milk": "zoom=1\nfWaveAlpha=0\n", "b/page.milk": "<html>", "b/broken.milk": good + "per_frame_init_1=zoom = ;\n",
                           "b/heavy.milk": good + "comp_1=`shader_body { for (int i = 0; i < 200; i++) ret += sin(uv.x * i); }\n",
                           "b/Clouds.milk": good + "comp_1=`shader_body { ret = tex2D(sampler_rand02_cl, uv + time * .1) * tex2D(sampler_gone, uv + 1).x + GetPixel(uv); }\n"}.items():
            archive.writestr(name, text)
        for name, color in ("textures/clouds.png", (90, 200, 90)), ("textures/other.jpg", (9, 9, 9)):
            file = io.BytesIO()
            Image.new("RGB", (100, 30), color).save(file, "PNG" if name.endswith("png") else "JPEG")
            archive.writestr(name, file.getvalue())
        archive.writestr("textures/bad.jpg", "no picture")
    counts = import_presets.collect([str(tmp_path / "pack.zip")], tmp_path / "out.db", jobs=1)
    assert dict(counts) == {"copy": 1, "has shaders with mistakes": 1, "needs a stronger graphics chip": 1, "has mistakes": 1, "dark": 1,
                            "this is not a preset": 1, "in the collection": 2, "of them with strobing light": counts["of them with strobing light"]}
    made = Library(eng, tmp_path / "out.db")
    pictures = {picture.name: picture for picture in map(made.picture, made.ids("all", calm=False))}
    assert set(pictures) == {"Rings", "Clouds"} and made.thumb(1)[:2] == b"\xff\xd8" and not (tmp_path / "out.part").exists()
    assert {name: pixels.shape for name, pixels in pictures["Clouds"].images.items()} == {"clouds": (32, 128, 3), "nothing": (1, 1, 3)}


def test_a_stopped_import_goes_on_where_it_was(eng, tmp_path):
    path = tmp_path / "out.part"
    with contextlib.closing(collection.create(path, eng)):
        pass                                                    # stopped right at the beginning, before anything was written
    with contextlib.closing(import_presets.unfinished(path)) as base:
        base.execute("INSERT INTO tried VALUES ('a', 'dark')")
        base.commit()
    with contextlib.closing(import_presets.unfinished(path)) as base:
        assert base.execute("SELECT * FROM tried").fetchall() == [("a", "dark")]
        base.execute("UPDATE engine SET version = 'older'")
        base.commit()
    with contextlib.closing(import_presets.unfinished(path)) as base:
        assert not base.execute("SELECT * FROM tried").fetchall()


# -- fetching the collection ------------------------------------------------------------
class Depot(BaseHTTPRequestHandler):
    """A server with one file. It can send a part of it, and break off."""

    file, sent_at_most, asked = b"", 10**9, []

    def do_GET(self):
        start = int(self.headers["Range"].removeprefix("bytes=").removesuffix("-"))
        self.asked.append(start)
        self.send_response(206)
        self.send_header("Content-Length", str(len(self.file) - start))
        self.end_headers()
        self.wfile.write(self.file[start:start + self.sent_at_most])

    def log_message(self, *_):
        pass


@pytest.fixture
def depot():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Depot)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Depot.file, Depot.sent_at_most, Depot.asked = bytes(range(256)) * 9000, 10**9, []
    yield f"http://127.0.0.1:{server.server_port}/lightshow.db"
    server.shutdown()
    server.server_close()


def fetched(path, url, checksum=None):
    """A download that has come to its end."""
    job = download.Download(path, url, 5, len(Depot.file), checksum or hashlib.sha256(Depot.file).hexdigest())
    assert job.start()
    while job.state in ("loading", "checking"):
        time.sleep(0.01)
    return job


def test_the_collection_is_fetched_and_goes_on_after_an_interruption(depot, tmp_path):
    path = tmp_path / "new" / "lightshow.db"
    Depot.sent_at_most = 1_500_000
    job = fetched(path, depot)
    assert "connected to the internet" in job.problem and not path.exists() and not job.taken()
    Depot.sent_at_most = 10**9
    job = fetched(path, depot)
    assert path.read_bytes() == Depot.file and Depot.asked[0] == 0 and Depot.asked[1] > 0
    assert job.report()["done"] == 1 and not job.start(), "it is there already"
    assert job.taken() and not job.taken()
    assert [file.name for file in path.parent.iterdir()] == ["lightshow.db"]


def test_a_wrong_file_never_replaces_the_collection(depot, tmp_path):
    path = tmp_path / "lightshow.db"
    path.write_bytes(b"the old one")
    job = fetched(path, depot, checksum="0" * 64)
    assert "damaged" in job.problem and path.read_bytes() == b"the old one"
    assert len(list(tmp_path.iterdir())) == 1, "the next try begins from the start"


def test_a_full_memory_card_is_noticed_before_the_download(depot, tmp_path, monkeypatch):
    monkeypatch.setattr(download.shutil, "disk_usage", lambda _: SimpleNamespace(free=1000))
    assert "memory card" in fetched(tmp_path / "lightshow.db", depot).problem and not Depot.asked


def test_nothing_is_offered_without_a_file():
    assert not download.Download(size=0).start()
