"""Unit tests for QR Code payloads, optical-flow sampling, and homography helpers."""

import numpy as np

from motion_studio.qr_util import build_wifi_qr_payload, make_qr_matrix, make_qr_png
from motion_studio.vision import FLOW_H, FLOW_W, MotionBlob, sample_flow_at, split_player_blobs


def test_wifi_qr_payload_escaping_and_png():
    payload = build_wifi_qr_payload("MotionStudio", "PASS;123:ABC")
    assert payload == r"WIFI:T:WPA;S:MotionStudio;P:PASS\;123\:ABC;;"
    mat = make_qr_matrix(payload)
    assert mat is not None
    assert mat.ndim == 2 and mat.shape[0] == mat.shape[1] and mat.shape[0] >= 21
    png = make_qr_png(payload, 220)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_sample_flow_bounds_and_average():
    flow = np.zeros((FLOW_H, FLOW_W, 2), dtype=np.float32)
    flow[:, :, 0] = 420.0
    flow[:, :, 1] = -180.0
    vx, vy = sample_flow_at(flow, 640.0, 360.0, 80.0)
    assert abs(vx - 420.0) < 1e-3
    assert abs(vy - (-180.0)) < 1e-3
    # Edge / out-of-bounds coordinates should never crash
    vx2, vy2 = sample_flow_at(flow, -50.0, 9999.0, 40.0)
    assert abs(vx2 - 420.0) < 1e-3 and abs(vy2 - (-180.0)) < 1e-3
    assert sample_flow_at(None, 100.0, 100.0) == (0.0, 0.0)


def test_split_player_blobs_left_and_right():
    blobs = [
        MotionBlob(180.0, 320.0, 40.0, 90.0, 200.0, 0.0, 200.0),
        MotionBlob(960.0, 340.0, 42.0, 100.0, -250.0, 20.0, 251.0),
        MotionBlob(640.0, 400.0, 35.0, 80.0, 0.0, 0.0, 0.0),
    ]
    left, right = split_player_blobs(blobs)
    assert len(left) == 1 and left[0].x == 180.0
    assert len(right) == 2 and right[0].x == 960.0
