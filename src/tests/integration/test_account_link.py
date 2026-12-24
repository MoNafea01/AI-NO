"""The app on the user's computer signs in to a real server, over HTTP."""

import socket
import sys
import threading
import time

import pytest
import uvicorn

from app.core.config import settings
from app.services import account, offline
from app.services.account import AccountError, AccountLink
from app.services.credentials import _FileStore
from app.services.credentials import credentials as system_store

EMAIL, PASSWORD = "desktop@test.com", "secret123"
RECOVERY = ("First pet?", "Luna", "Nour", "Adel")  # and the name


class _Memory(dict):
    read = dict.get
    write = dict.__setitem__

    def delete(self, name):
        self.pop(name, None)


@pytest.fixture
def store(monkeypatch):
    memory = _Memory()
    monkeypatch.setattr(account, "credentials", memory)
    monkeypatch.setattr(account, "_CHECK_EVERY", -1)  # ask every time
    return memory


@pytest.fixture
def server(app, store, monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # Not uvloop, which uvicorn takes on Linux: it is set for the whole process, also for the test's own loop.
    config = uvicorn.Config(app, port=port, lifespan="off", log_level="error", loop="asyncio")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.02)
    monkeypatch.setattr(account, "_server_url", lambda: f"http://127.0.0.1:{port}")

    def stop():
        running.should_exit = True
        thread.join(10)

    running.stop = stop
    yield running
    stop()


def _who(link):
    state = link.state()
    return state["email"], state["online"]


def test_sign_up_restart_and_sign_out(server, store):
    link = AccountLink()
    assert _who(link) == (None, None)
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    assert _who(link) == (EMAIL, True)
    assert PASSWORD not in str(store)

    before = str(store)
    link = AccountLink()  # AI-NO was closed and opened again
    assert _who(link) == (EMAIL, True)
    assert str(store) != before  # the old token has been used

    link.sign_out()
    assert _who(link) == (None, None) and not store
    assert _who(AccountLink()) == (None, None)


def test_two_devices_stay_signed_in(server, store):
    first = AccountLink()
    first.sign_up(EMAIL, PASSWORD, *RECOVERY)
    kept = dict(store)
    store.clear()
    AccountLink().sign_in(EMAIL, PASSWORD)
    store.clear()
    store.update(kept)
    assert _who(AccountLink()) == (EMAIL, True)


def test_a_token_that_ran_out_is_renewed(server, store):
    link = AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    who = link.who()
    assert link.request(who, "GET", "/sync/projects")[0] == 200
    link._access = "ran.out.now"
    assert link.request(who, "GET", "/sync/projects")[0] == 200
    with pytest.raises(AccountError):  # somebody else signed in meanwhile
        link.request(("other@test.com", who[1]), "GET", "/sync/projects")
    link._access, link._session["refresh_token"] = None, "used up"
    with pytest.raises(AccountError):
        link.request(who, "GET", "/sync/projects")
    assert link.who() is None and "Sign in again" in link.state()["notice"]


def test_a_forgotten_password(server):
    AccountLink().sign_up(EMAIL, PASSWORD, *RECOVERY)
    link = AccountLink()
    link.sign_out()
    with pytest.raises(AccountError, match="no account"):
        link.recovery_question("nobody@test.com")
    assert link.recovery_question(EMAIL) == "First pet?"
    with pytest.raises(AccountError, match="not the right answer"):
        link.reset_password(EMAIL, "Rex", "new-secret")
    assert _who(link) == (None, None)
    link.reset_password(EMAIL, "luna", "new-secret")
    assert _who(link) == (EMAIL, True)


def test_what_goes_wrong_is_said(server):
    link = AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    with pytest.raises(AccountError, match="already exists") as e:
        link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    assert e.value.status == 409
    with pytest.raises(AccountError, match="Incorrect email or password"):
        link.sign_in(EMAIL, "wrong-password")
    with pytest.raises(AccountError, match="email"):
        link.sign_up("nobody", PASSWORD, *RECOVERY)
    assert _who(link) == (EMAIL, True)  # none of it ended the session


def test_offline_keeps_the_session_and_an_ended_one_is_forgotten(server, store):
    link = AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    kept = dict(store)
    AccountLink().state()  # uses up the token that is in ``kept``
    store.clear()
    store.update(kept)
    ended = AccountLink()
    assert _who(ended) == (None, None) and "Sign in again" in ended.state()["notice"]
    assert not store

    link.sign_in(EMAIL, PASSWORD)
    server.stop()
    assert _who(link) == (EMAIL, False)
    assert _who(AccountLink()) == (EMAIL, False)
    link.sign_out()
    assert _who(link) == (None, None) and not store


@pytest.mark.parametrize("url", ["http://example.com", "ftp://localhost", "example.com"])
def test_a_password_is_not_sent_unencrypted(store, monkeypatch, url):
    monkeypatch.setattr(account, "_server_url", lambda: url)
    with pytest.raises(AccountError, match="https"):
        AccountLink().sign_in(EMAIL, PASSWORD)


@pytest.mark.parametrize("store", [system_store, _FileStore()])
def test_the_places_that_keep_the_session(store, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_DATA_DIR", str(tmp_path / "not made yet"))
    name = "AI-NO test, may be deleted"
    try:
        store.write(name, "s\u00e9cret")
        assert store.read(name) == "s\u00e9cret"
        for file in tmp_path.rglob("*.secret"):
            assert sys.platform == "win32" or file.stat().st_mode & 0o777 == 0o600
    finally:
        store.delete(name)
    assert store.read(name) is None
    store.delete(name)


def test_what_is_too_large_for_the_server_is_said(store, monkeypatch):
    link = AccountLink()
    link._url, link._session = "https://server.test", {"email": EMAIL, "user_id": "1"}
    link._access = "token"
    monkeypatch.setattr(link, "who", lambda: "1")
    monkeypatch.setattr(link, "_open", lambda *a: (413, b"Request Entity Too Large"))
    status, answer = link.request("1", "PUT", "/sync/x", {})
    assert status == 413 and "too large" in answer["detail"]


@pytest.mark.parametrize(
    ("server", "asked"),
    [
        ("http://localhost:8000", "http://127.0.0.1:8000"),
        ("https://localhost.example.com", "https://localhost.example.com"),
    ],
)
def test_localhost_is_asked_by_its_number(store, monkeypatch, server, asked):
    opened = []

    def urlopen(request, timeout):
        opened.append(request.full_url)
        raise OSError

    monkeypatch.setattr(account.urllib.request, "urlopen", urlopen)
    link = AccountLink()
    link._url = server
    with pytest.raises(account._OfflineError):
        link._open("GET", "/health", None, {})
    assert opened == [f"{asked}/api/v1/health"]


def _name(link):
    state = link.state()
    return state["first_name"], state["last_name"]


def test_the_name_is_the_same_everywhere(server, store):
    link = AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    assert _name(link) == ("Nour", "Adel")
    link.set_name("  Nora ")
    assert _name(link) == ("Nora", None)
    assert _name(AccountLink()) == ("Nora", None)  # opened again
    with pytest.raises(AccountError) as e:
        link.set_name("   ")
    assert e.value.status == 422
    link.sign_out()
    assert _name(link) == (None, None)
    with pytest.raises(AccountError, match="Sign in"):
        link.set_name("Nora")
    link.sign_in(EMAIL, PASSWORD)
    assert _name(link) == ("Nora", None)


def test_password_and_question_are_changed_from_here(server, store):
    link, other = AccountLink(), AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    store.clear()  # another computer has its own
    other.sign_in(EMAIL, PASSWORD)

    with pytest.raises(AccountError, match="current password") as e:
        link.change_password("wrong-one", "new-secret")
    assert e.value.status == 403
    assert _who(link) == (EMAIL, True)  # a wrong password does not sign out

    link.change_password(PASSWORD, "new-secret")
    assert _who(link) == (EMAIL, True)
    assert _who(AccountLink()) == (EMAIL, True)  # opened again, with the new token

    link.change_recovery("new-secret", "First street?", "Nile")
    assert link.recovery_question(EMAIL) == "First street?"


def test_the_version_of_the_server_is_known(server):
    link = AccountLink()
    assert link.state()["server_version"] is None
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    assert link.state()["server_version"] == settings.app_version


def test_working_offline_leaves_the_server_alone(server, store, monkeypatch):
    link = AccountLink()
    link.sign_up(EMAIL, PASSWORD, *RECOVERY)
    offline.switch(True)
    asked = []
    real = account.urllib.request.urlopen
    monkeypatch.setattr(
        account.urllib.request, "urlopen", lambda *a, **kw: asked.append(a) or real(*a, **kw)
    )
    assert _who(link) == (EMAIL, None) and link.state()["offline"]
    assert _who(AccountLink()) == (EMAIL, None)  # also after a restart
    for change in (
        lambda: link.set_name("Nour"),
        lambda: link.sign_in(EMAIL, PASSWORD),
        lambda: link.request(link.who(), "GET", "/sync/projects"),
    ):
        with pytest.raises(AccountError, match="working offline"):
            change()
    assert not asked

    offline.switch(False)
    link.back_online()
    assert _who(link) == (EMAIL, True) and asked
    offline.switch(True)
    asked.clear()
    link.sign_out()
    assert _who(link) == (None, None) and not store and not asked
