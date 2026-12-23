"""Installing, swapping and removing PyTorch in an installed copy, without downloading it."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.engine import compute
from app.services import torch_setup as module
from app.services.local_runner import local_runner
from app.services.torch_setup import TorchSetup, TorchSetupError

SRC = Path(__file__).parents[2]

# Stands for pip: says how far it is, and leaves a tiny "torch" in the folder.
FAKE_PIP = """
import os, sys, time
folder, seconds, code = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
print("Progress 50000000 of 100000000", flush=True)
time.sleep(seconds)
if code:
    sys.exit(code)
os.makedirs(os.path.join(folder, "torch"))
open(os.path.join(folder, "torch", "__init__.py"), "w").write("here = True")
"""


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("AINO_TORCH_DIR", str(tmp_path / "torch"))
    how = {"seconds": 0.0, "code": 0}

    def command(version, folder):
        return [sys.executable, "-c", FAKE_PIP, folder, str(how["seconds"]), str(how["code"])]

    monkeypatch.setattr(module, "_command", command)
    renewed = []
    monkeypatch.setattr(local_runner, "renew_workers", lambda: renewed.append(1))
    made = TorchSetup()
    made.how, made.renewed, made.root = how, renewed, tmp_path / "torch"
    return made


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
    folders = [p.name for p in setup.root.iterdir() if p.is_dir()]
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
    assert state["version"] == "cpu" and "internet connection" in state["error"]
    assert (setup.root / "wanted.txt").read_text() == "gpu"  # tried again at the next start

    setup.how.update(code=0, seconds=30)
    setup.install("gpu")
    _until(lambda: setup.state()["percent"] == 50)
    assert setup.state()["installing"] == "gpu"
    with pytest.raises(TorchSetupError, match="already"):
        setup.install("cpu")
    setup.cancel()
    _wait(setup)
    state = setup.state()
    assert (state["version"], state["error"]) == ("cpu", None)
    assert not (setup.root / "wanted.txt").exists()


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
