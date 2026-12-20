"""The local edition, as a user starts it: a real server process and its worker."""

import os
import subprocess
import sys
import time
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
    def __init__(self, data_dir: Path):
        self.data_dir, self.port, self.process = data_dir, _free_port(), None
        self.log = data_dir.parent / "server.log"

    def command(self):
        options = ["--port", str(self.port), "--data-dir", str(self.data_dir), "--no-browser"]
        return [sys.executable, "-m", "app.local", *options]

    def start(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(CLOUD_ONLY)}
        env["PYTHONPATH"] = str(SRC)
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
        ("load", "0:0", "fit", "X"), ("load", "0:1", "fit", "y"), ("model", "0:0", "fit", "Model")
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
