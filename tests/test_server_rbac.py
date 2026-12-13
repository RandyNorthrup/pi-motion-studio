"""End-to-end HTTP integration tests for Captive Portal, RBAC isolation, CSRF & path safety."""

import http.cookiejar
import json
import threading
import urllib.error
import urllib.request

import pytest

from motion_studio.auth import AuthManager
from motion_studio.web.server import start_studio_server


class _DummyState:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.paused = False
        self.scene_id = "soccer"
        self.play_mode = "1p"
        self.cam_exposure = "auto"
        self.view_mode = "wall"
        self.track_mode = "motion"
        self.screen_scale = "small"
        self.threshold = 26
        self.bright_threshold = 225
        self.min_area = 34
        self.smoothing = 30
        self.game_speed = 1.0
        self.mirror_alpha = 38
        self.flip_h = True
        self.floor_rotate_180 = False
        self.show_aura = True
        self.minimal_hud = False
        self.show_grid = False
        self.show_qr_overlay = False
        self.audio_on = True
        self.setup_complete = False
        self.calib_status = "Not calibrated"
        self.calibrations = {}
        self.homography = None
        self.cam_quad = None
        self.calib_request = False
        self.cam_fps = 29.5
        self.game_fps = 60.0
        self.latest_blobs = []
        self.debug_jpeg = b""
        self.last_web_activity = 0.0
        self.score = 0
        self.combo = 0
        self.best = 0
        self.temp_str = "46.0 C"
        self.power_ok = True
        self.reset_scene_req = False
        self.clear_canvas_req = False
        self.screen_cam_id = "cam0"
        self.player_cam_id = "cam1"
        self.active_cam_id = "cam0"
        self.detected_cameras = []

    def set_toast(self, text, color=(34, 211, 238), dur=2.2):
        pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@pytest.fixture()
def live_server(tmp_path):
    state = _DummyState()
    auth = AuthManager(auth_path=tmp_path / "auth.json")
    catalog = [
        {"id": "soccer", "name": "Stadium Soccer", "category": "sports", "accent": [52, 211, 153], "uses_score": True, "description": "Soccer", "thumb": "/thumb/soccer.jpg"},
        {"id": "world_paris", "name": "Paris", "category": "world", "accent": [251, 191, 36], "uses_score": False, "description": "Paris", "thumb": "/thumb/world_paris.jpg"},
    ]
    srv = start_studio_server(state, catalog, auth, vision=None, port=0, host="127.0.0.1")
    base_url = f"http://127.0.0.1:{srv.server_port}"
    yield base_url, state, auth
    srv.shutdown()
    srv.server_close()


def test_captive_portal_probes_redirect(live_server):
    base, _, _ = live_server
    op = urllib.request.build_opener(_NoRedirect())
    for probe in ("/generate_204", "/hotspot-detect.html", "/connecttest.txt"):
        with pytest.raises(urllib.error.HTTPError) as exc:
            op.open(base + probe)
        assert exc.value.code == 302
        assert "captive=1" in (exc.value.headers.get("Location") or "")


def test_rbac_player_vs_admin_isolation_and_csrf(live_server):
    base, state, auth = live_server

    # Unauthenticated cannot POST /api/play or /api/config
    for ep in ("/api/play", "/api/config"):
        req = urllib.request.Request(base + ep, data=b"{}", method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 401

    # Player login (guest)
    cj_p = http.cookiejar.CookieJar()
    op_p = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_p))
    login_req = urllib.request.Request(
        base + "/api/auth/login",
        data=json.dumps({"role": "player"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    res_p = json.loads(op_p.open(login_req).read())
    assert res_p["role"] == "player"
    csrf_p = res_p["csrf"]

    # Missing CSRF rejected
    no_csrf = urllib.request.Request(
        base + "/api/play",
        data=json.dumps({"scene": "world_paris"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        op_p.open(no_csrf)
    assert exc.value.code == 403

    # Valid player /api/play works (including 2P Versus toggle!)
    ok_play = urllib.request.Request(
        base + "/api/play",
        data=json.dumps({"scene": "world_paris", "play_mode": "2p"}).encode(),
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf_p},
    )
    assert json.loads(op_p.open(ok_play).read())["ok"] is True
    assert state.scene_id == "world_paris"
    assert state.play_mode == "2p"

    # Player blocked from admin endpoints (403 Forbidden)
    for ep in ("/api/config", "/api/calibrate", "/api/admin/cameras"):
        req = urllib.request.Request(
            base + ep,
            data=b"{}",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf_p},
            method="POST" if ep != "/api/admin/cameras" else "GET",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            op_p.open(req)
        assert exc.value.code == 403

    # Admin login unlocks /api/config & /api/admin/cameras
    cj_a = http.cookiejar.CookieJar()
    op_a = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_a))
    adm_login = urllib.request.Request(
        base + "/api/auth/login",
        data=json.dumps({"role": "admin", "password": auth.first_boot_admin_password}).encode(),
        headers={"Content-Type": "application/json"},
    )
    res_a = json.loads(op_a.open(adm_login).read())
    assert res_a["role"] == "admin"
    cfg_req = urllib.request.Request(
        base + "/api/config",
        data=json.dumps({"view_mode": "mirror", "threshold": 32, "cam_exposure": "monitor"}).encode(),
        headers={"Content-Type": "application/json", "X-CSRF-Token": res_a["csrf"]},
    )
    assert json.loads(op_a.open(cfg_req).read())["ok"] is True
    assert state.view_mode == "mirror"
    assert state.threshold == 32
    assert state.cam_exposure == "monitor"


def test_thumbnail_and_security_headers(live_server):
    base, _, _ = live_server
    resp = urllib.request.urlopen(base + "/thumb/soccer.jpg")
    assert resp.status == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert len(resp.read()) > 1000

    # Path traversal attempt must fail cleanly with 404
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(base + "/thumb/..%2F..%2Fetc%2Fpasswd.jpg")
    assert exc.value.code == 404
