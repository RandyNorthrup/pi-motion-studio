"""The renderer, checked by looking at the pixels it produces."""

import gc
import threading
import time

import numpy as np
import pygame
import pytest

from motion_studio import overlays
from motion_studio.engine import gl as G
from motion_studio.gfx import GfxEngine
from motion_studio.engine.render import READ_H, READ_W, Texture, numbers
from motion_studio.auth import load_wifi_info, portal_address
from motion_studio.overlays import ConnectCard, Messages


@pytest.fixture(autouse=True)
def no_errors(gfx):
    yield
    gfx.ren.present()
    assert gfx.ren.gl.glGetError() == 0


@pytest.fixture()
def quarters(gfx):
    """An image with four different corners."""
    pixels = np.zeros((64, 64, 3), np.uint8)
    pixels[:32, :32], pixels[:32, 32:], pixels[32:, :32], pixels[32:, 32:] = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)
    return Texture.from_array(gfx.ren, pixels, smooth=False)


def close(pixel, color, by=3):
    return np.abs(np.asarray(pixel, int) - color).max() <= by


def test_an_image_lands_where_it_should_and_the_right_way_up(gfx, quarters):
    gfx.ren.clear((10, 20, 30, 255))
    gfx.picture(quarters, 300, 200, 200, 100)
    shot = gfx.ren.screenshot()
    assert shot.shape == (720, 1280, 3)
    for (x, y), color in {(220, 170): (255, 0, 0), (380, 170): (0, 255, 0), (220, 230): (0, 0, 255), (380, 230): (255, 255, 0),
                          (195, 200): (10, 20, 30), (405, 200): (10, 20, 30), (300, 145): (10, 20, 30)}.items():
        assert close(shot[y, x], color), (x, y)


def test_color_and_transparency(gfx):
    gfx.ren.clear((100, 100, 100, 255))
    gfx.rect(100, 300, 20, 20, (200, 0, 0), 0.5)
    gfx.plate(400, 300, 100, 60, (0, 200, 0), 1.0)
    shot = gfx.ren.screenshot()
    assert close(shot[310, 110], (150, 50, 50)) and close(shot[300, 400], (0, 200, 0)) and close(shot[271, 351], (100, 100, 100), 40), "corners are round"


def test_offscreen_images_keep_row_zero_on_top(gfx, quarters):
    target = gfx.ren.target(320, 180)
    gfx.ren.clear()
    gfx.ren.draw_to(target, (0, 0, 0, 0))
    gfx.picture(quarters, 640, 360, 1280, 720)
    gfx.ren.draw_to(None)
    gfx.ren.backdrop(target)
    shot = gfx.ren.screenshot()
    for (x, y), color in {(100, 100): (255, 0, 0), (1200, 100): (0, 255, 0), (100, 600): (0, 0, 255), (1200, 600): (255, 255, 0)}.items():
        assert close(shot[y, x], color), (x, y)


def test_a_new_offscreen_image_is_empty(gfx):
    for _ in range(3):
        target = gfx.ren.target(64, 40)
        assert not gfx.ren.read(target).any()
        gfx.ren.clear()
        gfx.ren.draw_to(target, (255, 200, 100, 255))   # the next one may get the same memory
        gfx.ren.draw_to(None)
        gfx.ren.present()
        assert gfx.ren.read(target).all()
        del target
        gfx.ren.collect()


def test_quads_on_some_rows_of_an_offscreen_image(gfx):
    ren, target = gfx.ren, gfx.ren.target(80, 40)
    shader = ren.grid_shader("precision mediump float; varying vec2 uv; void main() { gl_FragColor = vec4(uv.y); }")
    whole = np.array([[(0, 0, 0, 0), (1280, 0, 0, 0), (0, 720, 0, 1), (1280, 720, 0, 1)]], np.float32)
    ren.clear()
    ren.draw_to(target)
    ren.quads(shader, whole, blend="add", rows=(10, 20))
    ren.quads(shader, whole[:, (2, 3, 0, 1)] * (1, 1, 0, 1) + (0, 0, 0, 1), blend="invert", rows=(30, 40))
    ren.draw_to(None)
    gfx.rect(0, 0, 1280, 720, (0, 90, 0))
    shot, seen = ren.screenshot(), ren.read(target)[:, 40, 3].astype(int)
    assert not seen[:10].any() and not seen[20:30].any() and np.allclose(seen[10:20], (np.arange(10, 20) + 0.5) / 40 * 255, atol=1), "row 0 is on top"
    assert (seen[30:] == 255).all() and close(shot[700, 600], (0, 90, 0)) and close(shot[5, 600], (0, 90, 0)), "and the display is drawn as before"
    assert ren.gl.glGetError() == 0


def test_a_backdrop_can_cover_some_rows(gfx, quarters):
    gfx.ren.clear((9, 9, 9, 255))
    gfx.ren.backdrop(quarters, rows=(0.0, 0.25))
    shot = gfx.ren.screenshot()
    assert close(shot[100, 100], (255, 0, 0)) and close(shot[400, 100], (9, 9, 9))


def test_there_is_a_small_copy_of_an_earlier_frame(gfx):
    ages = []
    for level in (40, 80, 120, 160, 200):
        gfx.ren.clear((0, 0, 0, 255))
        gfx.rect(0, 0, 1280, 360, (level, level, level))
        sample = gfx.ren.sample_scene()
        if sample is not None:
            age, pixels = sample
            assert pixels.shape == (READ_H, READ_W, 4) == (90, 160, 4)
            ages.append((level, int(pixels[10, 80, 0]), int(pixels[80, 80, 0]), age))
        gfx.ren.present()
    assert ages[-1] == (200, 120, 0, 2), "the upper half was lit two frames ago"


def test_an_updated_image_shows_the_new_pixels(gfx):
    tex = Texture.from_array(gfx.ren, np.full((8, 8, 3), 50, np.uint8))
    for level in (90, 130, 170, 210):
        tex.update(np.full((8, 8, 3), level, np.uint8))
        gfx.ren.clear()
        gfx.picture(tex, 640, 360, 100, 100)
        assert close(gfx.ren.screenshot()[360, 640], (level,) * 3)
        gfx.ren.present()
    with pytest.raises(ValueError, match="size"):
        tex.update(np.zeros((9, 8, 3), np.uint8))


def test_too_many_objects_do_not_crash(gfx, caplog):
    shape = np.zeros((9000, 4, 4), np.float32)
    for _ in range(3):
        gfx.ren.clear()
        for _ in range(3):
            gfx.ren.patches(gfx.white, 0, 0, shape, (255, 255, 255))
        gfx.ren.present()
    assert "too many objects" in caplog.text


def test_text_is_as_wide_as_announced_and_centered(gfx):
    for text, size in (("Sequence", 60), ("9", 38), ("São Tomé", 40)):
        gfx.ren.clear()
        gfx.text(text, 640, 360, size)
        yy, xx = np.nonzero(gfx.ren.screenshot().max(axis=2) > 60)
        wide = xx.max() - xx.min() + 1
        assert -2 <= gfx.width(text, size) - wide <= size * 0.2, text  # there is some room
        assert (xx.max() + xx.min()) / 2 == pytest.approx(640, abs=size * 0.08), text
        assert (yy.max() + yy.min()) / 2 == pytest.approx(360, abs=size * 0.25), text


def test_a_menu_is_painted_once_and_then_repeated(gfx, quarters):
    painted = []

    def paint():
        painted.append(1)
        gfx.plate(300, 300, 200, 80, (200, 40, 40), 0.8)
        gfx.text("Zones", 300, 300, 40)
        gfx.picture(quarters, 700, 300, 128, 128)

    def frame(key, first=0):
        gfx.ren.clear()
        for x in range(first):              # what comes before may differ
            gfx.rect(x * 10, 600, 5, 5, (0, 0, 255))
        gfx.keep("menu", key, paint)
        gfx.rect(0, 0, 50, 50, (0, 255, 0))
        return gfx.ren.screenshot().astype(int)

    first, again = frame("a"), frame("a")
    assert len(painted) == 1 and first.max() > 200
    np.testing.assert_array_equal(first, again)
    np.testing.assert_array_equal(first[:590], frame("a", 7)[:590])
    assert len(painted) == 1
    frame("b")
    assert len(painted) == 2


def test_a_menu_that_fades_in_is_painted_only_once(gfx):
    painted = []

    def paint(alpha=1.0, down=0):
        painted.append(alpha)
        gfx.screen((90, 90, 90), 0.5 * alpha)
        gfx.plate(300, 300 + down, 200, 80, (200, 40, 40), 0.8 * alpha)
        gfx.text("Zones", 300, 300 + down, 40, alpha=alpha)

    def frame(draw):
        gfx.ren.clear((0, 60, 0, 255))
        gfx.rect(300, 280, 300, 40, (0, 0, 255))        # what lies below shines through
        draw()
        gfx.rect(0, 0, 50, 50, (0, 255, 0))             # and what comes later is left alone
        return gfx.ren.screenshot().astype(int)

    frames = [frame(lambda alpha=alpha: gfx.keep("fading", "a", paint, alpha, 8 * (1 - alpha))) for alpha in (0.25, 0.5, 1.0, 0.5)]
    assert painted == [1.0]
    np.testing.assert_array_equal(frames[1], frames[3], "fading leaves nothing behind")
    for alpha, seen in zip((0.25, 0.5, 1.0), frames, strict=False):
        by_hand = frame(lambda alpha=alpha: paint(alpha, 8 * (1 - alpha)))[60:]
        assert np.abs(seen[60:] - by_hand).max() <= 4, "as if everything in it had less opacity"


def test_text_can_be_limited_and_aligned(gfx):
    def extent(**options):
        gfx.ren.clear()
        gfx.text("Aurora Tunnel", 640, 360, 60, **options)
        columns = np.nonzero(gfx.ren.screenshot().max(axis=(0, 2)) > 60)[0]
        return columns.min(), columns.max()

    left, right = extent(fit=150)
    assert 130 < right - left <= 152
    assert abs(extent(align=0)[0] - 640) < 8 and abs(extent(align=1)[1] - 640) < 8
    gfx.text("", 0, 0)


def test_unused_images_leave_graphics_memory(gfx, request):
    request.addfinalizer(gc.enable)
    gc.disable()  # it runs too seldom to rely on: many visuals would fill the memory until then
    tex = Texture.from_array(gfx.ren, np.zeros((8, 8, 3), np.uint8))
    name = tex.name
    target = gfx.ren.target(64, 64)
    gfx.ren.clear()
    gfx.ren.backdrop(tex)
    gfx.ren.present()
    del tex, target
    assert name in gfx.ren._dead
    gfx.ren.collect()
    assert not gfx.ren._dead and not gfx.ren._dead_targets


def test_a_broken_shader_says_why(gfx):
    with pytest.raises(G.GLError):
        gfx.ren.shader("precision mediump float; void main() { gl_FragColor = nonsense; }")


def follow(card, address):
    """Draw the card until it shows this address. Another thread finds it."""
    until = time.monotonic() + 5
    while not (there := any(address in way.code for way in card.ways)) and time.monotonic() < until:
        card.draw()
        time.sleep(0.01)
    return there


def test_codes_are_made_beside_the_show(gfx, monkeypatch):
    wifi, makers, real = [{"ap_enabled": False, "eth_url": "http://10.0.0.2:8080", "addresses": []}], [], overlays.make_qr_matrix
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: dict(wifi[0]))
    monkeypatch.setattr(overlays, "make_qr_matrix", lambda text: makers.append((threading.current_thread().name, text)) or real(text))
    card = ConnectCard(gfx)
    card.LOOK = 0.05
    assert follow(card, "http://10.0.0.2:8080") and len(card.codes) == 1
    first = card.codes
    for _ in range(20):
        card.draw()
        time.sleep(0.01)
    assert card.codes is first, "nothing has changed"
    wifi[0] = {**wifi[0], "eth_url": "http://10.0.0.3:8080", "ap_enabled": True, "portal_url": "http://192.168.4.1", "ssid": "Studio", "password": "12345678"}
    assert follow(card, "http://192.168.4.1") and len(card.codes) == 2
    assert {name for name, _ in makers} == {"codes"} and {text for _, text in makers} == {"http://10.0.0.2:8080", "WIFI:T:WPA;S:Studio;P:12345678;;", "http://192.168.4.1"}
    card._drawn -= 10
    card.draw()
    assert not card.current, "a card that comes back does not begin with the network of long ago"
    until = time.monotonic() + 5
    while not card.current and time.monotonic() < until:
        card.draw()
        time.sleep(0.01)
    assert card.current and card.ways[0].line == "Studio"


def test_the_code_signs_in_one_device_and_then_there_is_a_new_one(gfx, monkeypatch):
    seen, words, real = [], ["first"], overlays.make_qr_matrix
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: {"ap_enabled": False, "eth_url": "http://10.0.0.2:8080", "addresses": []})
    monkeypatch.setattr(overlays, "make_qr_matrix", lambda text: seen.append(text) or real(text))
    card = ConnectCard(gfx, lambda: words[-1])
    card.LOOK = 0.05
    assert follow(card, "http://10.0.0.2:8080") and set(seen) == {"http://10.0.0.2:8080/?in=first"}
    first = card.codes
    words.append("second")
    until = time.monotonic() + 5
    while card.codes is first and time.monotonic() < until:
        card.draw()
        time.sleep(0.01)
    assert card.codes is not first and seen[-1] == "http://10.0.0.2:8080/?in=second"


WIFI = {"ap_enabled": True, "eth_url": "http://10.0.0.2:8080", "addresses": ["http://10.0.0.2:8080"], "wifi": "Home", "portal_url": "http://192.168.4.1", "ssid": "Studio", "password": "12345678"}


def test_there_is_only_one_code_at_a_time():
    home, join, controls = overlays.ways(WIFI, "abc")
    assert (home.code, home.line, home.detail) == ("http://10.0.0.2:8080/?in=abc", "10.0.0.2:8080", "In the Wi-Fi Home") and "right" in home.hint
    assert join.code.startswith("WIFI:") and join.line == "Studio" and join.joins and "12345678" in join.detail
    assert controls.code == "http://192.168.4.1/?in=abc" and not controls.joins
    assert [way.title for way in overlays.ways({**WIFI, "addresses": []})] == [join.title, controls.title], "nothing but the hotspot"
    alone, = overlays.ways({**WIFI, "ap_enabled": False})
    assert alone.code == "http://10.0.0.2:8080" and not alone.hint


def test_the_card_goes_on_when_a_device_has_joined_the_hotspot(gfx, monkeypatch):
    monkeypatch.setattr(overlays, "load_wifi_info", lambda: dict(WIFI))
    card = ConnectCard(gfx)
    assert follow(card, "10.0.0.2")
    card.draw(joined=time.monotonic())
    assert card.page == 0, "somebody in the other network does not care"
    card.turn(1)
    card.draw(joined=time.monotonic() - 9)
    assert card.ways[card.page].joins
    card.draw(joined=time.monotonic() + 1)
    assert card.ways[card.page].code == "http://192.168.4.1"
    card.turn(1)
    assert card.page == 0
    card.turn(-1)
    assert card.page == 2


def test_a_shader_only_gets_the_values_that_are_new(gfx):
    """Each of them is a call to the driver, and there may be hundreds in a frame."""
    ren = gfx.ren
    shader = ren.shader("precision mediump float; uniform float a; uniform vec3 b; uniform vec4 c[2]; void main() { gl_FragColor = vec4(b * a, 1.0) + c[1]; }")
    sent, ways = [], shader._ways

    def color(**values):
        sent.clear()
        ren.clear()
        ren.fullscreen(shader, **values)
        seen = tuple(ren.screenshot()[300, 300])
        ren.present()
        return seen

    shader._ways = tuple(way and (lambda *numbers, way=way: sent.append(numbers[1:]) or way(*numbers)) for way in ways)
    more = numbers(2)
    assert color(a=1.0, b=(0.2, 0.4, 0.6), c=more) == (51, 102, 153) and (0.2, 0.4, 0.6) in sent
    assert color(a=1.0, b=(0.2, 0.4, 0.6), c=more) == (51, 102, 153) and not sent
    more[4] = 0.4
    assert color(a=1.0, b=[0.2, 0.4, 0.0], c=more) == (153, 102, 0) and sent == [(0.2, 0.4, 0.0)]
    shader._ways = ways


def test_messages_and_the_connect_card_draw(gfx):
    messages, card = Messages(gfx), ConnectCard(gfx)
    assert follow(card, portal_address(load_wifi_info()))
    for draw in (lambda: messages.draw(1.0, ("Hello", (120, 200, 255), 3.0), "No audio input."), messages.loading, card.draw, lambda: card.draw("ABCD-EFGHJ")):
        gfx.ren.clear()
        draw()
        assert gfx.ren.screenshot().std() > 2
        gfx.ren.present()


def test_the_arrow_of_the_system_is_gone_before_there_is_a_window(monkeypatch):
    """With an arrow that moves while the display is off, the graphics driver of the Raspberry Pi crashes in the kernel."""
    seen = []

    def stop(**_more):
        seen.append(pygame.mouse.get_visible())
        raise RuntimeError("no window here")
    monkeypatch.setattr("motion_studio.gfx.Renderer", stop)
    pygame.display.init()
    pygame.mouse.set_visible(True)
    with pytest.raises(RuntimeError):
        GfxEngine(hidden=True)
    assert seen == [False]
