"""A workflow of the user's computer runs on the server, over HTTP."""

import asyncio
import io

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.api.v1.endpoints import runs_there as endpoint
from app.core.ids import new_id
from app.core.storage import uploads_dir
from app.engine.repositories import db
from app.services.account import AccountLink
from app.services.runs_there import FilesMissingError, RunsThere
from app.services.sync import SyncError

from .test_account_link import EMAIL, PASSWORD, RECOVERY, server, store  # noqa: F401 - fixtures
from .test_sync import _project
from .test_sync_here import Computer

CSV = "a,b,target\n" + "".join(f"{i},{i % 7},{i * 2}\n" for i in range(40))


class Laptop(Computer):
    """With a real connection, and its own folder for data."""

    def __init__(self, folder, url):
        super().__init__(folder / "laptop.db", AccountLink())
        self.there = RunsThere(self.link, self.sync)
        self.folder, self.url = folder / "data", url

    async def start(self, pid, wid, nodes=(), send=False):
        self.use()
        return await self.there.start(self.db, pid, wid, list(nodes), send)


@pytest_asyncio.fixture
async def laptop(server, tmp_path, monkeypatch):  # noqa: F811
    from app.services import runs_there as module
    from app.services.local_edition import prepare_local_content

    of_server = db._SyncSessionLocal
    monkeypatch.setattr(db, "_SyncSessionLocal", of_server)
    laptop = Laptop(tmp_path, None)
    laptop.server_session = of_server
    laptop.folder.mkdir()
    # The two would share one folder otherwise.
    monkeypatch.setattr(module, "resolve_dataset_path", lambda name, pid: str(laptop.folder / name))
    await prepare_local_content(laptop.db)
    await asyncio.to_thread(laptop.link.sign_up, EMAIL, PASSWORD, *RECOVERY)
    yield laptop
    await laptop.engine.dispose()
    laptop.sync_engine.dispose()


async def _flow(laptop, **params):
    design = _project()
    design["nodes"][1] |= {"node_name": "train_test_splitter"}
    design["nodes"][1]["in_ports"]["y"] = f"{design['nodes'][0]['id']}:y"
    design["nodes"][0]["params"] = params or {"dataset_name": "iris", "random_state": 42}
    pid, wid = new_id(), design["workflows"][0]["id"]
    await laptop.put(pid, design)
    await laptop.sync.switch(pid, True)
    return pid, wid, [n["id"] for n in design["nodes"]]


async def _execute(laptop, pid, wid, run_id, changed=()):
    from server.tasks import execute_workflow

    db._SyncSessionLocal = laptop.server_session
    job = dict(run_id=run_id, project_id=pid, workflow_id=wid, changed_node_ids=list(changed))
    await asyncio.to_thread(execute_workflow.apply, kwargs=job)
    status, run = await laptop.there.ask("GET", f"/workflows/runs/{run_id}")
    assert status == 200
    return run


@pytest.fixture(autouse=True)
def no_worker(monkeypatch):
    from server.tasks import execute_workflow

    monkeypatch.setattr(execute_workflow, "apply_async", lambda *a, **kw: None)


async def test_a_run_there_and_its_results(laptop):
    pid, wid, (data, split) = await _flow(laptop)
    status, answer = await laptop.start(pid, wid)
    assert status == 200, answer
    assert (await laptop.sync.state())["server_runs"] is True
    run = await _execute(laptop, pid, wid, answer["run_id"])
    assert run["status"] == "completed", run

    _, results = await laptop.there.ask("GET", f"/workflows/{pid}/{wid}/results")
    assert {r["node_id"]: r["status"] for r in results} == {data: "completed", split: "completed"}
    assert {n["id"] for n in (await laptop.all())[pid]["nodes"]} == {data, split}

    status, recent = await laptop.there.ask("GET", "/workflows/runs/recent")
    assert status == 200 and [r["project_id"] for r in recent["runs"]] == [pid]
    assert endpoint._ALLOWED.fullmatch("GET workflows/runs/recent")

    into = io.BytesIO()
    status, named = await laptop.there.download(f"/nodes/{data}/download?port=X", into)
    assert status == 200 and "attachment" in named and into.getvalue()
    path = f"/nodes/{split}/download?port=x_train&port=y_test"
    status, named = await laptop.there.download(path, io.BytesIO())
    assert status == 200 and ".zip" in named
    status, why = await laptop.there.download(f"/nodes/{new_id()}/download?port=X", io.BytesIO())
    assert status == 404 and why == "Node not found"


async def test_choosing_what_the_server_trains_on(laptop, monkeypatch):
    from app.engine.compute import device_of

    monkeypatch.setattr(endpoint, "runs_there", laptop.there)
    app = FastAPI()
    app.include_router(endpoint.runs_there_router)
    pid, _, _ = await _flow(laptop)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://x") as page:
        assert (await page.get("/server/compute/device")).json() == {"device": "auto"}
        r = await page.put("/server/compute/device", json={"device": "cpu"})
        assert r.status_code == 200 and r.json() == {"device": "cpu"}
        assert (await page.get("/server/compute/device")).json() == {"device": "cpu"}
        r = await page.put("/server/compute/device", json={"device": "tpu"})
        assert r.status_code == 422
        assert (await page.get("/server/preferences/")).status_code == 404
    await laptop.sync.send_now(pid)
    laptop.use()
    assert device_of(pid) is None  # this computer keeps its own choice
    db._SyncSessionLocal = laptop.server_session
    assert device_of(pid) == "cpu"  # what the worker asks for


async def test_the_project_has_to_be_there(laptop):
    design = _project()
    pid = new_id()
    await laptop.put(pid, design)
    with pytest.raises(SyncError, match="Sync this project first"):
        await laptop.start(pid, design["workflows"][0]["id"])


async def test_an_edit_goes_there_before_the_run(laptop):
    pid, wid, _ = await _flow(laptop)
    _, first = await laptop.start(pid, wid)
    await laptop.edit(pid, lambda d: d.update(name="Just now"))
    with pytest.raises(SyncError, match="last changes"):  # the first still runs there
        await laptop.start(pid, wid)
    await laptop.there.ask("POST", f"/workflows/runs/{first['run_id']}/cancel")
    await laptop.there.ask("POST", f"/workflows/runs/{first['run_id']}/cancel")
    status, _ = await laptop.start(pid, wid)
    assert status == 200
    _, there = await laptop.there.ask("GET", f"/projects/{pid}")
    assert there["name"] == "Just now"
    assert (await laptop.start(pid, wid))[0] == 409  # nothing to send, and it runs already


async def test_data_is_sent_only_if_the_user_agrees(laptop):
    (laptop.folder / "mine.csv").write_bytes(CSV.encode())
    pid, wid, (data, _) = await _flow(laptop, dataset_path="mine.csv")
    with pytest.raises(FilesMissingError) as refused:
        await laptop.start(pid, wid)
    assert refused.value.files == [{"name": "mine.csv", "size": len(CSV)}]
    _, listed = await laptop.there.ask("GET", f"/files/?project_id={pid}")
    assert listed == []

    status, answer = await laptop.start(pid, wid, send=True)
    assert status == 200, answer
    with open(f"{uploads_dir(pid)}/mine.csv") as sent:
        assert sent.read() == CSV
    run = await _execute(laptop, pid, wid, answer["run_id"])
    assert run["status"] == "completed", run

    # The same file is not asked for again. Another one with its name is, and what reads it runs again.
    status, answer = await laptop.start(pid, wid)
    assert status == 200
    await _execute(laptop, pid, wid, answer["run_id"])
    (laptop.folder / "mine.csv").write_bytes(CSV.replace("1,1,2", "9,1,2").encode())
    with pytest.raises(FilesMissingError):
        await laptop.start(pid, wid)
    status, answer = await laptop.start(pid, wid, send=True)
    run = await _execute(laptop, pid, wid, answer["run_id"], [data])
    assert {s["node_id"] for s in run["steps"]} >= {data}


async def test_the_page_reaches_only_what_runs_need(monkeypatch):
    asked = []

    async def ask(method, path, body=None):
        asked.append((method, path))
        return 200, []

    monkeypatch.setattr(endpoint.runs_there, "ask", ask)
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(endpoint.runs_there_router)
    a, b = new_id(), new_id()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as c:
        assert (await c.get(f"/server/workflows/{a}/{b}/runs?limit=2")).status_code == 200
        assert (await c.post(f"/server/workflows/runs/{a}/cancel")).status_code == 200
        for method, path in [
            ("GET", "auth/me"),
            ("DELETE", f"projects/{a}"),
            ("GET", f"workflows/{a}/{b}/results/../../../auth/me"),
        ]:
            assert (await c.request(method, f"/server/{path}")).status_code == 404, path
    assert asked == [
        ("GET", f"/workflows/{a}/{b}/runs?limit=2"),
        ("POST", f"/workflows/runs/{a}/cancel"),
    ]
