"""The password of the controls, signed sessions, protection against forged requests, and a limit for guessing.

There is no built-in secret. The first password and the signing key are made at
the first start and stored so that only the user of the studio can read them.
"""

from collections import deque
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import threading
import time

AUTH_FILE = Path.home() / ".motion_studio_auth.json"
WIFI_META_FILE = Path("/etc/motion_studio/wifi.json")
LOCAL_WIFI_META_FILE = Path.home() / ".motion_studio_wifi.json"

SESSION_COOKIE = "ms_session"
SESSION_TTL_SEC = 60 * 60 * 24 * 30     # a month, so that a tablet for the stage stays signed in. A new password ends all of them.
INVITED_SEC = 90.0                      # how long a code stays good after it was last on the projection
RATE_LIMIT_WINDOW = 60.0
RATE_LIMIT_MAX_FAILS = 6


def _hash_secret(plaintext: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.scrypt(
        plaintext.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32
    )
    return salt.hex(), dk.hex()


def _verify_secret(plaintext: str, salt_hex: str, expected_hex: str) -> bool:
    if not plaintext or not salt_hex or not expected_hex:
        return False
    try:
        _, got_hex = _hash_secret(plaintext, salt_hex)
        return hmac.compare_digest(got_hex, expected_hex)
    except Exception:
        return False


def generate_readable_password() -> str:
    """Generate a strong yet easy-to-type initial Admin password (e.g., K7M9-P4X2Q)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    p1 = "".join(secrets.choice(alphabet) for _ in range(4))
    p2 = "".join(secrets.choice(alphabet) for _ in range(5))
    return f"{p1}-{p2}"


def network_address() -> str:
    """Where the studio is in its network, or its name there if it cannot tell."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # an address that nobody has. This only looks up the way and sends nothing
            return probe.getsockname()[0]
        except OSError:
            return f"{socket.gethostname()}.local"


def is_here(address: str) -> bool:
    """Whether this computer has that address at the moment. The file about a hotspot stays also while it is off."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((address, 0))
            return True
        except OSError:
            return False


def _from_pi_home() -> dict | None:
    """What Pi Home says about the network, if it has started this program and looks after the network. None if not."""
    path = os.environ.get("PI_HOME_NETWORK")
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {"ap_enabled": False}
    addresses = [address for address in data.pop("addresses", None) or [] if isinstance(address, str)]
    # Without any other network this is the only guess, and nobody sees it while the hotspot is on.
    return {**data, "addresses": addresses, "eth_url": addresses[0] if addresses else f"http://{socket.gethostname()}.local"}


def load_wifi_info() -> dict:
    """The hotspot, if there is one, and the addresses of the controls. Pi Home may change them at any time."""
    default = {
        "ssid": os.environ.get("MS_WIFI_SSID", "MotionStudio"),
        "password": os.environ.get("MS_WIFI_PASS", ""),
        "portal_url": os.environ.get("MS_PORTAL_URL", "http://192.168.4.1"),
        "ap_enabled": False,
        "wifi": "",         # the name of the Wi-Fi that the Raspberry Pi has joined, if anybody knows it
        "addresses": [],    # of the controls in the networks of others
        "bluetooth": "",    # the address of the controls for paired phones and tablets, if they can come in that way
    }
    managed = _from_pi_home()
    if managed is not None:
        return default | managed
    for path in (WIFI_META_FILE, LOCAL_WIFI_META_FILE):
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    default.update(data)
                    break
            except Exception:
                pass
    own, portal = network_address(), str(default["portal_url"]).split("//")[-1].split("/")[0].split(":")[0]
    default["ap_enabled"] = bool(default["ap_enabled"]) and is_here(portal)
    default["eth_url"] = f"http://{own}:8080"
    default["addresses"] = [] if own == portal or own.endswith(".local") else [default["eth_url"]]
    return default


def portal_address(wifi, own=""):
    """Of the controls. ``own``: the address that a phone has used to get here. It can only use one in the same network."""
    if own:
        for address in wifi.get("addresses") or ():
            if address.split("//")[-1].split(":")[0] == own:
                return address
    return wifi["portal_url"] if wifi.get("ap_enabled") else wifi["eth_url"]


class AuthManager:
    def __init__(self, auth_path: Path | None = None):
        self.path = auth_path or AUTH_FILE
        self.lock = threading.Lock()
        self._failures: dict[str, deque[float]] = {}
        self.first_password: str | None = None  # until somebody has signed in with it
        self._invitation, self._invited = "", 0.0   # the word in the code on the projection, and until when it is good
        self._data = self._load_or_init()

    def _load_or_init(self) -> dict:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                # A first password that nobody has used yet may never have been read. Show a new one.
                if "signing_key" in data and "admin_hash" in data and data.get("admin_seen", True):
                    return data
            except Exception:
                pass

        password = os.environ.get("MS_ADMIN_PASSWORD") or generate_readable_password()
        salt_hex, hash_hex = _hash_secret(password)
        data = {"signing_key": secrets.token_hex(32), "admin_salt": salt_hex, "admin_hash": hash_hex, "admin_seen": False}
        self.first_password = password
        self._persist(data)
        return data

    def _persist(self, data: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Written aside and then moved, so that pulling the plug cannot leave half a file.
        fresh = self.path.with_suffix(".new")
        fresh.unlink(missing_ok=True)
        with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        fresh.replace(self.path)

    def is_rate_limited(self, client_ip: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self._failures.get(client_ip)
            if not q:
                return False
            while q and (now - q[0]) > RATE_LIMIT_WINDOW:
                q.popleft()
            return len(q) >= RATE_LIMIT_MAX_FAILS

    def _record_failure(self, client_ip: str):
        now = time.monotonic()
        with self.lock:
            q = self._failures.setdefault(client_ip, deque())
            q.append(now)
            while q and (now - q[0]) > RATE_LIMIT_WINDOW:
                q.popleft()

    def _clear_failures(self, client_ip: str):
        with self.lock:
            self._failures.pop(client_ip, None)

    def sign_in(self, password: str, client_ip: str) -> tuple[bool, str]:
        if self.is_rate_limited(client_ip):
            return False, "Too many attempts. Please wait a minute."
        with self.lock:
            salt, expected = self._data["admin_salt"], self._data["admin_hash"]
        if not _verify_secret(password, salt, expected):
            self._record_failure(client_ip)
            return False, "This is not the password"
        self._clear_failures(client_ip)
        with self.lock:
            self.first_password = None
            if not self._data.get("admin_seen", True):
                self._data["admin_seen"] = True
                self._persist(self._data)
        return True, ""

    def invite(self) -> str:
        """A word for the code on the projection. It signs in one device, which then needs no password."""
        now = time.monotonic()
        with self.lock:
            if not self._invitation or now > self._invited:
                self._invitation = secrets.token_urlsafe(9)
            self._invited = now + INVITED_SEC
            return self._invitation

    def accept(self, word: str, client_ip: str) -> tuple[bool, str]:
        """Whether a device has read the code. Then the next device needs a new one."""
        if self.is_rate_limited(client_ip):
            return False, "Too many attempts. Please wait a minute."
        with self.lock:
            good = bool(self._invitation) and time.monotonic() <= self._invited and hmac.compare_digest(self._invitation.encode(), word.encode("utf-8", "replace"))
            if good:
                self._invitation, self.first_password = "", None
                if not self._data.get("admin_seen", True):
                    self._data["admin_seen"] = True
                    self._persist(self._data)
        if not good:
            self._record_failure(client_ip)
            return False, "This code has been used, or is too old. Show a new one on the projection, or enter the password."
        self._clear_failures(client_ip)
        return True, ""

    def change_password(self, new_password: str) -> tuple[bool, str]:
        password = (new_password or "").strip()
        if len(password) < 6:
            return False, "Use at least 6 characters"
        salt_hex, hash_hex = _hash_secret(password)
        with self.lock:
            # A new signing key ends all sessions, also the one of whoever knew the old password.
            self._data |= {"admin_salt": salt_hex, "admin_hash": hash_hex, "admin_seen": True, "signing_key": secrets.token_hex(32)}
            self.first_password = None
            self._persist(self._data)
        return True, ""

    def issue_session(self) -> tuple[str, str]:
        """Return (signed_cookie_token, csrf_token)."""
        csrf = secrets.token_urlsafe(24)
        payload = {"role": "admin", "csrf": csrf, "exp": int(time.time()) + SESSION_TTL_SEC, "jti": secrets.token_hex(8)}
        raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
        with self.lock:
            key = bytes.fromhex(self._data["signing_key"])
        sig = hmac.new(key, raw.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{raw}.{sig}", csrf

    def verify_session(self, token: str | None) -> dict | None:
        if not token or "." not in token:
            return None
        try:
            raw, sig = token.split(".", 1)
            with self.lock:
                key = bytes.fromhex(self._data["signing_key"])
            expected = hmac.new(key, raw.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return None
            payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            if payload.get("role") != "admin":
                return None
            return payload
        except Exception:
            return None

    def verify_csrf(self, session: dict | None, header_token: str | None) -> bool:
        if not session or not header_token:
            return False
        expected = session.get("csrf", "")
        return bool(expected) and hmac.compare_digest(expected.encode(), header_token.encode("utf-8", "replace"))
