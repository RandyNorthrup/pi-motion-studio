"""The password, sessions and protection against guessing."""

import pytest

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
