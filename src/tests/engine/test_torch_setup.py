"""Installing, swapping and removing PyTorch in an installed copy, without downloading it."""

import hashlib
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.engine import compute
from app.services import torch_setup as module
from app.services.local_runner import local_runner
from app.services.torch_setup import TorchSetup, TorchSetupError

SRC = Path(__file__).parents[2]

# Stands for pip: says which files there are, and later leaves a tiny "torch" in the folder.
FAKE_PIP = """
import os, shutil, sys
code, report, *args = sys.argv[1:]
if "--dry-run" in args:
    shutil.copy(report, args[args.index("--report") + 1])
    sys.exit()
if int(code):
    sys.exit(int(code))
folder = args[args.index("--target") + 1]
assert [os.path.getsize(f) for f in args if f.endswith(".whl")] == [3_000_000, 1_000_000]
os.makedirs(os.path.join(folder, "torch"))
open(os.path.join(folder, "torch", "__init__.py"), "w").write("here = True")
"""
WHEELS = {"/torch-1%2Bx.whl": b"t" * 3_000_000, "/cuda-1.whl": b"c" * 1_000_000}


class _Files(http.server.BaseHTTPRequestHandler):
    def do_HEAD(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", str(len(WHEELS[self.path])))
        self.end_headers()

    def do_GET(self):  # noqa: N802
        content, how = WHEELS[self.path], self.server.how
        start = int(self.headers.get("Range", "bytes=0-")[6:-1])
        how["asked"].append((self.path, start))
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(content) - start))
        self.end_headers()
        stop = how["stops"].pop(0) if how["stops"] else len(content)
        self.wfile.write(content[start:stop])
        self.wfile.flush()
        if stop < len(content):
            how["free"].wait(how["seconds"])  # then the connection is closed

    def log_message(self, *_):
        pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("AINO_TORCH_DIR", str(tmp_path / "torch"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    how = {"code": 0, "asked": [], "stops": [], "seconds": 0, "free": threading.Event()}
    server.how = how
    threading.Thread(target=server.serve_forever, daemon=True).start()
    report = tmp_path / "files.json"

    def offer(damaged=False):
        wheels = []
        for path, content in WHEELS.items():
            digest = hashlib.sha256(b"other" if damaged else content).hexdigest()
            url = f"http://127.0.0.1:{server.server_port}{path}"
            wheels.append(
                {"download_info": {"url": url, "archive_info": {"hashes": {"sha256": digest}}}}
            )
        report.write_text(json.dumps({"install": wheels}))

    offer()
    monkeypatch.setattr(
        module,
        "_pip",
        lambda *a: [sys.executable, "-c", FAKE_PIP, str(how["code"]), str(report), *a],
    )
    monkeypatch.setattr(module, "_WAIT", 0)
    renewed = []
    monkeypatch.setattr(local_runner, "renew_workers", lambda: renewed.append(1))
    made = TorchSetup()
    made.how, made.offer, made.renewed, made.root = how, offer, renewed, tmp_path / "torch"
    yield made
    how["free"].set()
    server.shutdown()
    server.server_close()


def _until(ready, seconds=20):
    for _ in range(seconds * 20):
        if ready():
            return
        time.sleep(0.05)
    raise AssertionError("it took too long")


def _wait(setup):
    _until(lambda: not setup.state()["installing"])


def test_install_swap_and_remove(setup):
    assert setup.state()["version"] is None
    setup.install("cpu")
    _wait(setup)
    assert setup.state() == {
        "version": "cpu",
        "changeable": True,
        "installing": None,
        "percent": None,
        "error": None,
    }
    setup.install("gpu")
    _wait(setup)
    assert setup.state()["version"] == "gpu" and len(setup.renewed) == 2
    folders = [p.name for p in setup.root.iterdir() if p.is_dir()]  # nor what was downloaded
    assert folders == [f"gpu-{module.VERSION}"]  # the other one is gone
    assert not (setup.root / "wanted.txt").exists()

    setup.remove()
    assert setup.state()["version"] is None and not any(p.is_dir() for p in setup.root.iterdir())


def test_a_failed_or_cancelled_download_keeps_the_version_that_works(setup):
    setup.install("cpu")
    _wait(setup)
    setup.how["code"] = 1
    setup.install("gpu")
    _wait(setup)
    state = setup.state()
    assert state["version"] == "cpu" and state["error"] == module._FAILED
    assert (setup.root / "wanted.txt").read_text() == "gpu"  # tried again at the next start

    setup.install("cpu")  # already there
    module.shutil.rmtree(setup.root / "downloads")
    setup.how.update(code=0, seconds=3, stops=[2_000_000])
    setup.install("gpu")
    _until(lambda: setup.state()["percent"] == 50)  # of all files together
    assert setup.state()["installing"] == "gpu"
    with pytest.raises(TorchSetupError, match="already"):
        setup.install("cpu")
    setup.cancel()
    _wait(setup)
    state = setup.state()
    assert (state["version"], state["error"]) == ("cpu", None)
    assert not (setup.root / "wanted.txt").exists() and not (setup.root / "downloads").exists()


def test_a_download_goes_on_where_it_stopped(setup):
    setup.how.update(seconds=3, stops=[2_000_000])
    setup.install("gpu")
    _until(lambda: setup.state()["percent"] == 50)
    setup.pause()  # AI-NO is closed, or updated
    _wait(setup)
    assert (setup.root / "wanted.txt").read_text() == "gpu"

    setup.how.update(seconds=0, asked=[], stops=[2_500_000])  # and the connection breaks once
    again = TorchSetup()
    again.resume()
    _wait(again)
    torch, cuda = WHEELS
    assert setup.how["asked"] == [(torch, 2_000_000), (torch, 2_500_000), (cuda, 0)]
    assert again.state()["version"] == "gpu" and not (setup.root / "downloads").exists()


def test_files_that_are_complete_are_not_fetched_again(setup):
    setup.how["code"] = 1  # pip can't unpack them
    setup.install("gpu")
    _wait(setup)
    setup.how.update(code=0, asked=[])
    setup.install("gpu")
    _wait(setup)
    assert setup.state()["version"] == "gpu" and setup.how["asked"] == []


def test_no_connection_and_a_damaged_file(setup):
    setup.how["stops"] = [0] * module._TRIES
    setup.install("gpu")
    _wait(setup)
    assert "internet connection" in setup.state()["error"]
    setup.offer(damaged=True)
    setup.install("gpu")
    _wait(setup)
    assert "damaged" in setup.state()["error"] and setup.state()["version"] is None
    assert not list((setup.root / "downloads").rglob("*.whl*"))


def test_windows_finds_the_libraries_of_nvidia(tmp_path, monkeypatch):
    """cuDNN ends the process if its parts are not in PATH, which importing PyTorch does not show."""
    place = tmp_path / "nvidia" / "cudnn" / "bin"
    place.mkdir(parents=True)
    (place / "cudnn64_9.dll").touch()
    monkeypatch.setenv("PATH", "before")
    monkeypatch.setattr(compute.os, "add_dll_directory", lambda path: path, raising=False)
    compute._add_cuda(str(tmp_path / "nvidia"))
    compute._add_cuda(str(tmp_path / "nvidia"))
    assert os.environ["PATH"].split(os.pathsep) == [str(place), "before"]


def test_the_choice_of_the_installer_is_fetched_at_the_first_start(setup):
    setup.root.mkdir()
    (setup.root / "wanted.txt").write_text("cpu\r\n")
    (setup.root / "gpu.part").mkdir()  # an interrupted download
    setup.resume()
    _wait(setup)
    assert setup.state()["version"] == "cpu" and not (setup.root / "gpu.part").exists()
    setup.resume()
    assert not setup.state()["installing"]


def test_a_full_disk_is_said_before_the_download(setup, monkeypatch):
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: type("U", (), {"free": 10}))
    with pytest.raises(TorchSetupError, match="6 GB of free disk space"):
        setup.install("gpu")
    assert not setup.state()["installing"]


def test_a_copy_that_was_not_installed_keeps_its_own_torch(monkeypatch):
    monkeypatch.delenv("AINO_TORCH_DIR", raising=False)
    assert compute.installed_torch() in ("cpu", "gpu")
    assert not TorchSetup().state()["changeable"] and not module.may_quit()
    with pytest.raises(TorchSetupError):
        TorchSetup().install("cpu")


def test_everything_but_networks_works_without_torch(tmp_path):
    code = '''
import sys


class NoTorch:
    """As if it were not installed. A None in sys.modules is something else: SciPy trips over it."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name.partition(".")[0] == "torch":
            raise ModuleNotFoundError("No module named 'torch'", name="torch")


sys.meta_path.insert(0, NoTorch)
import app.engine.runner
from app.engine.compute import describe_gpu
from app.engine.repositories.formats import read_file
from app.services.node_service import NodeService
print(NodeService.execute_node("dense", {"units": 1})["message"])
try:
    read_file(sys.argv[1])
except Exception as e:
    print(e)
print(describe_gpu()["reason"])
from sklearn.linear_model import LogisticRegression
print(LogisticRegression().fit([[0.0], [1.0]], [0, 1]).predict([[1.0]]))
'''
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "x.pth")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    lines = done.stdout.splitlines()
    assert len(lines) == 4, done.stderr
    assert all("PyTorch, which is not installed. Install it in Settings" in x for x in lines[:2])
    assert lines[2:] == ["PyTorch is not installed", "[1]"]


def test_running_scikit_learn_does_not_load_torch():
    code = "import sys, app.engine.runner, app.services.node_service; print('torch' in sys.modules)"
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60
    )
    assert done.stdout.strip() == "False", done.stderr


def test_the_installer_has_the_versions_that_are_tested():
    def pins(path):
        found = re.findall(r"^([\w.-]+)(?:\[.*\])?==([\w.]+)", path.read_text("utf-8"), re.M)
        return {name.lower(): version for name, version in found}

    tested = pins(SRC / "requirements.txt")
    shipped = pins(SRC.parent / "installer" / "requirements.txt")
    assert shipped["scikit-learn"] and "torch" not in shipped
    assert {n: v for n, v in shipped.items() if tested.get(n, v) != v} == {}
    assert module.VERSION == tested["torch"]
