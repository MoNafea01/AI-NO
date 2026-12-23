"""The AI-NO of a developer and the installed one, on the same computer."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import local
from app.core.config import Settings


def test_each_has_its_own_folder_and_server(monkeypatch):
    for name in ("LOCAL_DATA_DIR", "SERVER_URL", "AINO_TORCH_DIR"):
        monkeypatch.setenv(name, "")  # so that it is put back afterwards
        monkeypatch.delenv(name)
    mine = Settings()
    local._use_installed_settings()
    installed = Settings()
    home = os.path.expanduser("~")
    assert mine.local_data_dir == os.path.join(home, ".aino-dev")
    assert mine.SERVER_URL == "http://localhost:8000"
    assert installed.local_data_dir == os.path.join(home, ".aino")
    assert installed.SERVER_URL.startswith("https://")


def test_a_chosen_folder_is_kept_when_installed(monkeypatch, tmp_path):
    monkeypatch.setenv("AINO_TORCH_DIR", "")
    monkeypatch.setenv("SERVER_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("LOCAL_DATA_DIR", str(tmp_path))
    local._use_installed_settings()
    assert Settings().local_data_dir == str(tmp_path)
    assert Settings().SERVER_URL == "http://127.0.0.1:1"


@pytest.mark.parametrize("installed", [True, False])
def test_the_other_one_is_not_taken_for_this_one(monkeypatch, installed):
    class Health(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"service": "AI-NO", "installed": installed}).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Health) as other:
        threading.Thread(target=other.serve_forever, daemon=True).start()
        port = other.server_port
        monkeypatch.setattr(local, "_PORTS", range(port, 65535))
        assert local._find_port(installed) == (port, True)
        found, running = local._find_port(not installed)
        other.shutdown()
    assert found > port and not running
