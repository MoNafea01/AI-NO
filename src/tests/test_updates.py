"""An installed copy finds, downloads and starts the installer of a newer version."""

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import app
from app.core.config import settings
from app.services import offline
from app.services import updates as module
from app.services.updates import UpdateError, Updates

SETUP = b"an installer" * 100_000


@pytest.fixture
def github(tmp_path, monkeypatch):
    """Answers like GitHub: change ``release`` to publish something else."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = SETUP if self.path == "/setup.exe" else json.dumps(self.server.release).encode()
            self.send_response(200 if self.server.release else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}"
    server.release = {
        "tag_name": "v0.10.0",
        "body": "Faster",
        "assets": [
            {
                "name": "AI-NO-Setup-0.10.0.exe",
                "browser_download_url": f"{url}/setup.exe",
                "size": len(SETUP),
                "digest": f"sha256:{hashlib.sha256(SETUP).hexdigest()}",
            }
        ],
    }
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(app, "__version__", "0.9.0")
    monkeypatch.setattr(settings, "RELEASES_URL", url)
    monkeypatch.setattr(settings, "LOCAL_DATA_DIR", str(tmp_path))
    yield server
    server.shutdown()


def _download(updates):
    updates.download()
    for _ in range(200):
        if updates.state()["percent"] is None:
            return updates.state()
        time.sleep(0.05)
    raise AssertionError("still downloading")


def test_a_newer_version_is_downloaded_and_installed(github, tmp_path, monkeypatch):
    updates = Updates()
    updates.check()
    state = updates.state()
    assert (state["current"], state["latest"], state["notes"]) == ("0.9.0", "0.10.0", "Faster")
    with pytest.raises(UpdateError):
        updates.install()

    assert _download(updates)["ready"]
    setup = tmp_path / "updates" / "AI-NO-Setup-0.10.0.exe"
    assert setup.read_bytes() == SETUP
    started = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda command, cwd: started.append(command))
    updates.install()
    assert started[0][0] == str(setup) and "/OPEN=1" in started[0]


@pytest.mark.parametrize("tag", ["v0.9.0", "v0.8.12", "nightly"])
def test_only_a_newer_version_is_offered(github, tag):
    github.release["tag_name"] = tag
    updates = Updates()
    updates.check()
    assert updates.state()["latest"] is None
    with pytest.raises(UpdateError):
        updates.download()


def test_a_release_without_an_installer_or_none_at_all_is_no_update(github):
    updates = Updates()
    github.release["assets"][0]["digest"] = None
    updates.check()
    assert updates.state()["latest"] is None
    github.release = None
    updates.check()
    assert updates.state()["latest"] is None


def test_a_damaged_download_is_not_installed(github, tmp_path):
    github.release["assets"][0]["digest"] = "sha256:" + "0" * 64
    updates = Updates()
    updates.check()
    state = _download(updates)
    assert not state["ready"] and "damaged" in state["error"]
    assert not (tmp_path / "updates").exists()


def test_no_connection(monkeypatch):
    monkeypatch.setattr(settings, "RELEASES_URL", "http://127.0.0.1:9")
    with pytest.raises(UpdateError, match="internet connection"):
        Updates().check()


def test_nothing_is_looked_for_by_itself_while_working_offline(github):
    updates = Updates()
    offline.switch(True)
    updates.start()
    time.sleep(0.2)
    assert updates.state()["latest"] is None and not updates.state()["checking"]
    offline.switch(False)
    updates.look()  # what the start left out
    for _ in range(100):
        if updates.state()["latest"]:
            break
        time.sleep(0.05)
    assert updates.state()["latest"] == "0.10.0"


def test_the_user_can_update_while_working_offline(github):
    updates = Updates()
    offline.switch(True)
    updates.start()
    updates.check()
    assert updates.state()["latest"] == "0.10.0"
    updates.download()
    for _ in range(100):
        if updates.state()["ready"]:
            break
        time.sleep(0.05)
    assert updates.state()["ready"] and offline.is_on()


def test_a_copy_that_is_not_installed_does_not_look(github):
    updates = Updates()
    updates.look()
    assert not updates.state()["checking"]
