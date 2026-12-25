"""QR codes for the Wi-Fi and for the address of the controls."""

from io import BytesIO

import numpy as np
from PIL import Image


def _escape(text):
    for mark in ("\\", ";", ",", ":", '"'):
        text = text.replace(mark, "\\" + mark)
    return text


def build_wifi_qr_payload(ssid, password=""):
    """The text of a code with which phones join a Wi-Fi."""
    return f"WIFI:T:WPA;S:{_escape(ssid)};P:{_escape(password)};;" if password else f"WIFI:T:nopass;S:{_escape(ssid)};;"


def make_qr_matrix(text):
    """The code as rows of True for black, with a quiet zone, or None without the package qrcode."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1, border=3)
    code.add_data(text)
    code.make(fit=True)
    return np.array(code.get_matrix(), dtype=bool)


def make_qr_png(text, size):
    """The code as a PNG that is about ``size`` pixels wide, or nothing without the package qrcode."""
    modules = make_qr_matrix(text)
    if modules is None:
        return b""
    scale = max(2, size // len(modules))
    pixels = np.where(modules, 12, 255).astype(np.uint8).repeat(scale, axis=0).repeat(scale, axis=1)
    out = BytesIO()
    Image.fromarray(pixels).save(out, format="PNG", optimize=True)
    return out.getvalue()
