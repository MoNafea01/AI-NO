"""The local edition, as a user starts it: a real server process and its worker."""

import os
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from .flow import Flow

SRC = Path(__file__).parents[2]
CLOUD_ONLY = ("POSTGRES_", "CELERY_", "ARTIFACT_DIR", "FILE_STORAGE_PATH", "TEST_DATABASE_URL")


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, data_dir: Path, env: dict | None = None):
        self.env = env or {}
        self.data_dir, self.port, self.process = data_dir, _free_port(), None
        self.log = data_dir.parent / "server.log"

    def command(self):
        options = ["--port", str(self.port), "--data-dir", str(self.data_dir), "--no-browser"]
        return [sys.executable, "-m", "app.local", *options]

    def start(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(CLOUD_ONLY)}
        env |= {"PYTHONPATH": str(SRC), "RELEASES_URL": "", **self.env}
        with self.log.open("a") as log:
            self.process = subprocess.Popen(
                self.command(), cwd=self.data_dir.parent, env=env, stdout=log, stderr=log
            )
        for _ in range(240):
            try:
                if httpx.get(f"{self.url}/api/v1/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            assert self.process.poll() is None, self.log.read_text(errors="replace")
            time.sleep(0.25)
        raise AssertionError(self.log.read_text(errors="replace"))

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def kill(self):
        """Pull the plug: the server gets no chance to clean up."""
        self.process.kill()
        self.process.wait(10)


@pytest.fixture(autouse=True)
def _clean_tables():
    """Overrides the shared fixture: the server under test has its own database."""


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    server = Server(tmp_path_factory.mktemp("local") / "my data")
    server.start()
    yield server
    server.kill()


@pytest_asyncio.fixture
async def flow(server):
    async with httpx.AsyncClient(base_url=server.url, timeout=30) as client:
        pid = (await client.post("/api/v1/projects/", json={"name": "P"})).json()["id"]
        wid = (await client.post(f"/api/v1/workflows/{pid}/", json={"name": "W"})).json()["id"]
        yield Flow(client, {}, pid, wid)


async def _until(flow, run_id, expected, seconds=60):
    for _ in range(seconds * 5):
        status, steps = await flow.status(run_id)
        if status == expected:
            return steps
        if status not in ("pending", "running", "cancelling"):
            break
        time.sleep(0.2)
    raise AssertionError(f"run is {status}, expected {expected}: {steps}")


async def _train(flow, **params):
    """Start a run of a small workflow and return its id."""
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("model", "random_forest_classifier", params=params)
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("load", "X", "fit", "X"), ("load", "y", "fit", "y"), ("model", "model", "fit", "Model")
    )
    return (await flow.start())["run_id"]


async def _retrain(flow, **params):
    stored = (await flow.get("model"))["params"]
    await flow.put("model", params={**stored, **params})
    return (await flow.start())["run_id"]


async def test_everything_works_without_an_account(server, flow):
    c = flow.c
    health = (await c.get("/api/v1/health")).json()
    assert health["mode"] == "local"
    assert len((await c.get("/api/v1/components/")).json()) > 50
    assert (await c.post("/api/v1/auth/login", data={})).status_code == 404
    assert (await c.get("/docs")).status_code == 200

    files = {"file": ("d.csv", b"a,b\n1,2\n", "text/csv")}
    assert (await c.post("/api/v1/files/", params={"project_id": flow.pid}, files=files)).is_success
    assert (await c.get("/api/v1/projects/not-an-id")).status_code == 422

    run_id = await _train(flow, n_estimators=5)
    steps = await _until(flow, run_id, "completed")
    assert {s for s, _ in steps.values()} == {"completed"}
    assert (await flow.result("load"))["outputs"]
    assert list((server.data_dir / "artifacts" / flow.pid).rglob("*.pkl"))


@pytest.mark.parametrize(
    "headers, status",
    [
        ({"Host": "evil.example:8900"}, 403),
        ({"Origin": "https://evil.example"}, 403),
        ({"Origin": "null"}, 403),
        ({"Origin": "http://localhost:3000"}, 200),
        ({}, 200),
    ],
)
def test_other_websites_cannot_use_it(server, headers, status):
    r = httpx.get(f"{server.url}/api/v1/projects/", headers=headers)
    assert r.status_code == status, r.text
    if not headers:
        own = {"Origin": server.url}
        assert httpx.get(f"{server.url}/api/v1/projects/", headers=own).status_code == 200


def test_starting_it_twice_is_harmless(server):
    again = subprocess.run(
        server.command(), cwd=SRC, capture_output=True, text=True, timeout=60, check=True
    )
    assert "already running" in again.stdout

    other = Server(server.data_dir)  # another port, same data
    with pytest.raises(AssertionError, match="already running with this data directory"):
        other.start()


async def test_saving_to_a_folder_of_this_computer(server, flow, tmp_path):
    folder = tmp_path / "My results"
    folder.mkdir()
    (folder / "notes.txt").write_text("x")
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    params = {"node_path": str(folder), "file_name": "iris x"}
    await flow.add("save", "node_saver", params=params)
    await flow.wire(("load", "X", "save", "Result"))
    await _until(flow, (await flow.start())["run_id"], "completed")
    file = folder / "iris_x.csv"
    assert file.is_file()
    saved = (await flow.c.get("/api/v1/nodes/saved", params={"project_id": flow.pid})).json()
    assert [(s["path"], s["kind"]) for s in saved] == [(str(file), "data")]

    # The folder browser finds it, and a loader in another project can read it.
    look = {"path": str(folder), "extensions": "csv"}
    seen = (await flow.c.get("/api/v1/folders/", params=look)).json()
    assert seen["files"] == ["iris_x.csv"] and seen["parent"] == str(tmp_path)
    assert (
        "My results"
        in (await flow.c.get("/api/v1/folders/", params={"path": seen["parent"]})).json()["folders"]
    )
    home = (await flow.c.get("/api/v1/folders/")).json()
    assert home["path"] == home["places"][0]
    for bad in ("not/full", str(folder / "gone")):
        assert (await flow.c.get("/api/v1/folders/", params={"path": bad})).status_code == 404

    await flow.add("back", "node_loader", params={"node_path": str(file)})
    await flow.add("far", "node_loader", params={"node_path": r"\\evil.example\share\x.pkl"})
    steps = await _until(flow, (await flow.start())["run_id"], "completed_with_errors")
    assert steps["back"][0] == "completed"
    assert steps["far"][0] == "failed" and "network" in steps["far"][1]
    assert (await flow.result("back"))["outputs"][0]["shape"] == [150, 4]

    # Taking it off the list leaves the user's own file alone.
    assert (await flow.c.delete(f"/api/v1/nodes/saved/{saved[0]['id']}")).is_success
    assert file.is_file()


async def test_a_downloaded_zip_of_outputs_is_loaded_again(server, flow, tmp_path):
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await _until(flow, (await flow.start())["run_id"], "completed")
    url = f"/api/v1/nodes/{flow.ids['load']}/download"
    file = tmp_path / "Iris.zip"
    file.write_bytes((await flow.c.get(url, params={"port": ["X", "y"]})).content)
    r = await flow.c.get("/api/v1/folders/outputs", params={"path": str(file)})
    assert [(p["key"], p["type"]) for p in r.json()] == [("X", "data"), ("y", "data")]
    await flow.add("back", "node_loader", params={"node_path": str(file), "outputs": r.json()})
    await _until(flow, (await flow.start())["run_id"], "completed")
    shapes = [(o["port"], o["shape"]) for o in (await flow.result("back"))["outputs"]]
    assert shapes[0] == ("X", [150, 4]) and shapes[1][0] == "y"

    file.write_bytes(b"x")
    for path, status in ((str(file), 400), ("Iris.zip", 404), (r"\\evil.example\x.zip", 404)):
        r = await flow.c.get("/api/v1/folders/outputs", params={"path": path})
        assert r.status_code == status, r.text
    with zipfile.ZipFile(file, "w") as images:
        images.writestr("cats/1.png", b"x")
    r = await flow.c.get("/api/v1/folders/outputs", params={"path": str(file)})
    assert r.status_code == 400 and "with a Data Loader" in r.json()["detail"]


async def test_an_installed_copy_closes_itself(tmp_path):
    copy = Server(tmp_path / "data", {"AINO_TORCH_DIR": str(tmp_path / "torch")})
    copy.start()
    async with httpx.AsyncClient(base_url=f"{copy.url}/api/v1/installation", timeout=30) as client:
        state = (await client.get("/")).json()
        assert state["can_quit"] and state["torch"]["changeable"]
        assert state["torch"]["version"] is None
        assert (await client.put("/torch", json={"version": "tpu"})).status_code == 422
        assert (await client.post("/quit")).status_code == 202
    assert copy.process.wait(20) == 0, copy.log.read_text(errors="replace")


@pytest.mark.skipif(sys.platform != "win32", reason="for the Windows installer")
def test_the_installer_waits_until_every_process_has_ended(tmp_path, monkeypatch):
    """The files of a process that is still ending are locked, and an update would leave them."""
    from app import local

    copy = Server(tmp_path / "data", {"AINO_TORCH_DIR": str(tmp_path / "torch")})
    copy.start()
    assert local._is_running(copy.url, installed=True)
    waited = []
    wait = local._wait_for_end
    monkeypatch.setattr(local, "_PORTS", [copy.port])
    monkeypatch.setattr(local, "_wait_for_end", lambda found: (waited.extend(found), wait(found)))
    local._stop()
    running = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True)
    assert len(waited) == 2  # the server and its worker
    assert not [pid for pid in waited if f'"{pid}"' in running.stdout]
    assert copy.process.wait(5) == 0, copy.log.read_text(errors="replace")


def _no_window(url, connection):
    raise SystemExit("WebView2 is not installed")


def _some_window(url, connection):
    while connection.recv() == "show":
        connection.send("shown")


def _closing_window(url, connection):
    connection.recv()


def test_the_browser_is_used_where_no_window_can_be_shown(monkeypatch):
    from app.services import window

    opened = []
    monkeypatch.setattr(window, "_window_main", _no_window)
    monkeypatch.setattr(window, "_wait_until_ready", lambda url: opened.append("waited"))
    monkeypatch.setattr(window.webbrowser, "open", opened.append)
    app_window = window.AppWindow()
    app_window.open("http://127.0.0.1:1")
    for _ in range(400):
        if len(opened) == 2:
            break
        time.sleep(0.1)
    assert opened == ["waited", "http://127.0.0.1:1"]
    assert not app_window.show() and not app_window.is_closing()


def test_starting_it_again_shows_the_window_that_is_there(monkeypatch):
    from app.services import window

    stopped, opened = [], []
    monkeypatch.setattr(window.signal, "raise_signal", stopped.append)
    monkeypatch.setattr(window.webbrowser, "open", opened.append)
    assert not window.AppWindow().show()
    for target, shown in ((_some_window, True), (_closing_window, False)):
        monkeypatch.setattr(window, "_window_main", target)
        app_window = window.AppWindow()
        app_window.open("http://127.0.0.1:1")
        assert app_window.show() is shown
        if shown:
            app_window.close()
    # The second was closed by the user, which closes AI-NO. The first was not.
    for _ in range(400):
        if stopped:
            break
        time.sleep(0.1)
    assert stopped == [signal.SIGINT] and not opened


async def test_a_copy_started_by_hand_is_not_closed(server, flow):
    assert (await flow.c.post("/api/v1/installation/quit")).status_code == 409
    state = (await flow.c.get("/api/v1/installation/")).json()
    assert state["torch"]["version"] in ("cpu", "gpu") and not state["torch"]["changeable"]
    r = await flow.c.put("/api/v1/installation/torch", json={"version": "gpu"})
    assert r.status_code == 409


def test_another_program_on_the_usual_port_is_no_problem(monkeypatch):
    import socket

    from app import local

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        monkeypatch.setattr(local, "_PORTS", range(busy.getsockname()[1], 65535))
        port, running = local._find_port(installed=False)
    assert port > local._PORTS[0] and not running


async def test_stuck_run_can_be_released(flow):
    """Fitting this forest takes minutes and cannot be interrupted from Python."""
    run_id = await _train(flow, n_estimators=300_000)
    await _until(flow, run_id, "running")
    for _ in range(50):
        if (await flow.get("fit"))["status"] == "running":
            break
        time.sleep(0.2)
    for expected in ("cancelling", "cancelled"):
        r = await flow.c.post(f"/api/v1/workflows/runs/{run_id}/cancel")
        assert r.json()["status"] == expected

    second = await _retrain(flow, n_estimators=5)
    steps = await _until(flow, second, "completed")  # on a fresh worker process
    assert steps["fit"][0] == "completed"
    assert (await flow.status(run_id))[0] == "cancelled"


async def test_closing_the_server_mid_run_keeps_data_and_ends_the_run(server, flow):
    run_id = await _train(flow, n_estimators=300_000)
    await _until(flow, run_id, "running")
    server.kill()
    server.start()
    assert (await flow.c.get(f"/api/v1/projects/{flow.pid}")).json()["name"] == "P"
    run = (await flow.c.get(f"/api/v1/workflows/runs/{run_id}")).json()
    assert run["status"] == "failed" and "closed" in run["error"]
    assert "running" not in {(await flow.get(k))["status"] for k in flow.ids}

    second = await _retrain(flow, n_estimators=5)
    await _until(flow, second, "completed")
