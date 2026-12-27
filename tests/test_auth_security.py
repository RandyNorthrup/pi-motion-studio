"""The password, sessions and protection against guessing."""

import json

import pytest

from motion_studio import auth as auth_module
from motion_studio.auth import RATE_LIMIT_MAX_FAILS, AuthManager

HERE = "127.0.0.1"


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "auth.json"


def test_the_first_password_is_strong_and_never_on_the_memory_card(path):
    auth = AuthManager(path)
    password = auth.first_password
    assert password and len(password) >= 9 and password not in path.read_text(encoding="utf-8")
    assert auth.sign_in(password, HERE)[0] and not auth.sign_in(password + "x", HERE)[0]


def test_the_first_password_changes_until_somebody_has_used_it(path):
    lost = AuthManager(path).first_password
    auth = AuthManager(path)
    assert auth.first_password not in (None, lost), "nobody read the first one before the plug was pulled"
    assert not auth.sign_in(lost, HERE)[0]
    password = auth.first_password
    assert auth.sign_in(password, HERE)[0]
    again = AuthManager(path)
    assert again.first_password is None and again.sign_in(password, HERE)[0]


def test_sessions_cannot_be_forged(path):
    auth = AuthManager(path)
    token, csrf = auth.issue_session()
    session = auth.verify_session(token)
    assert session and auth.verify_csrf(session, csrf) and not auth.verify_csrf(session, "wrong") and not auth.verify_csrf(None, csrf)
    for forged in (token[:-4] + ("0000" if not token.endswith("0000") else "ffff"), "", None, "a.b", token.split(".")[0]):
        assert auth.verify_session(forged) is None


def test_a_new_password_ends_all_sessions(path):
    auth = AuthManager(path)
    token, _ = auth.issue_session()
    assert not auth.change_password("short")[0] and auth.verify_session(token)
    assert auth.change_password("a longer one")[0] and auth.verify_session(token) is None
    assert auth.sign_in("a longer one", HERE)[0] and AuthManager(path).sign_in("a longer one", HERE)[0]


def test_guessing_is_stopped_for_the_one_who_guesses(path):
    auth = AuthManager(path)
    for _ in range(RATE_LIMIT_MAX_FAILS):
        assert not auth.sign_in("wrong", "192.168.4.55")[0]
    good, message = auth.sign_in(auth.first_password, "192.168.4.55")
    assert not good and "wait" in message
    assert auth.sign_in(auth.first_password, "192.168.4.56")[0]


# -- the network -----------------------------------------------------------------------------------
def test_which_addresses_are_here():
    assert auth_module.is_here("127.0.0.1") and not auth_module.is_here("192.0.2.1")


def test_pi_home_tells_where_the_network_is(tmp_path, monkeypatch):
    """The file of the old hotspot may still be there. It does not count any more."""
    old, told = tmp_path / "old.json", tmp_path / "told.json"
    old.write_text(json.dumps({"ssid": "Old", "password": "12345678", "ap_enabled": True}), encoding="utf-8")
    monkeypatch.setattr(auth_module, "WIFI_META_FILE", old)
    monkeypatch.setattr(auth_module, "LOCAL_WIFI_META_FILE", tmp_path / "none.json")
    monkeypatch.delenv("PI_HOME_NETWORK", raising=False)
    there = ["192.168.4.1"]
    monkeypatch.setattr(auth_module, "is_here", lambda address: address in there)
    monkeypatch.setattr(auth_module, "network_address", lambda: "192.168.1.9")
    wifi = auth_module.load_wifi_info()
    assert wifi["ssid"] == "Old" and wifi["ap_enabled"] and wifi["addresses"] == ["http://192.168.1.9:8080"]
    there.clear()
    assert not auth_module.load_wifi_info()["ap_enabled"], "the file stays while the hotspot is off"
    monkeypatch.setenv("PI_HOME_NETWORK", str(told))
    assert not auth_module.load_wifi_info()["ap_enabled"], "Pi Home knows nothing yet"
    assert auth_module.load_wifi_info()["bluetooth"] == "", "older versions of Pi Home do not tell about it"
    facts = {"ssid": "Pi Home", "password": "EXAMPLE234", "portal_url": "http://192.168.4.1", "ap_enabled": False, "addresses": ["http://192.168.1.20", "http://10.0.0.2"], "wifi": "Home", "bluetooth": "http://192.168.5.1"}
    told.write_text(json.dumps(facts), encoding="utf-8")
    wifi = auth_module.load_wifi_info()
    assert (wifi["ssid"], wifi["ap_enabled"], wifi["eth_url"], wifi["wifi"]) == ("Pi Home", False, "http://192.168.1.20", "Home")
    assert wifi["bluetooth"] == "http://192.168.5.1"
    told.write_text(json.dumps({**facts, "ap_enabled": True, "addresses": []}), encoding="utf-8")
    wifi = auth_module.load_wifi_info()
    assert wifi["ap_enabled"] and wifi["eth_url"].endswith(".local")
    for broken in "", "[]", "{":
        told.write_text(broken, encoding="utf-8")
        assert not auth_module.load_wifi_info()["ap_enabled"]
