"""What was trained on the user's computer becomes an inference flow on the server, over HTTP."""

import json
import zipfile

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.api.v1.endpoints import flows_there as endpoint
from app.core.auth import get_current_user
from app.core.config import settings
from app.db.sql.models.saved_node import SavedNode
from app.engine.repositories import db
from app.services.inference import sending

from .test_account_link import server, store  # noqa: F401 - fixtures
from .test_flows_there import _training
from .test_runs_there import laptop  # noqa: F401 - a fixture
from .test_server_inference import SETOSA, _create, app  # noqa: F401 - a fixture


@pytest_asyncio.fixture
async def page(laptop, app, monkeypatch):  # noqa: F811
    """The page of a computer that trained the same: here both have one database."""
    monkeypatch.setattr(endpoint, "runs_there", laptop.there)
    db._SyncSessionLocal = laptop.server_session
    local = FastAPI()
    local.state.db_client = app.state.db_client
    local.include_router(endpoint.flows_there_router)

    async def owner():
        return {"id": page.owner}

    local.dependency_overrides[get_current_user] = owner
    transport = httpx.ASGITransport(local)
    async with httpx.AsyncClient(transport=transport, base_url="http://x/on-server") as page:
        yield page


async def _start(client, page):
    training = await _training(client)
    from app.db.sql.models.project import Project

    with db.get_sync_session() as session:
        page.owner = session.get(Project, training.pid).user_id
    where = f"?project_id={training.pid}&workflow_id={training.wid}"
    return training, where


async def _sent(page, where, node, **body):
    r = await page.post(f"/from-here{where}", json={"node_id": node, "name": "Iris", **body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _publish(page, fid, **body):
    r = await page.post(f"/inference/{fid}/publish", json=body)
    assert r.status_code == 201, r.text
    r = await page.post(f"/inference/{fid}/endpoint/try", json={"rows": [SETOSA]})
    assert r.status_code == 200, r.text
    return r.json()["predictions"]


async def test_from_a_result_here_to_answers_there(client, page):
    training, where = await _start(client, page)
    node = training.ids["predict"]
    preview = (await page.post(f"/from-here/preview{where}", json={"node_id": node})).json()
    assert preview["flows"] == [] and preview["keeps_rows"] == ["SVC"]
    fid = await _sent(page, where, node)

    [canvas] = (await page.get(f"/workflows/{fid}/")).json()
    nodes = (await page.get(f"/nodes/?project_id={fid}&workflow_id={canvas['id']}")).json()
    same = await _create(training, "predict", name="Same")
    with db.get_sync_session() as session:
        rows = {
            flow: {r.name: r for r in session.query(SavedNode).filter_by(project_id=flow)}
            for flow in (fid, same.pid)
        }
    assert rows[fid].keys() == rows[same.pid].keys() and len(rows[fid]) == 2
    for name, row in rows[fid].items():
        other = rows[same.pid][name]
        for key in ("trained_on", "port_type", "node_name", "params", "format", "kind", "level"):
            assert getattr(row, key) == getattr(other, key), key
    assert sorted(n["node_name"] for n in nodes) == sorted(
        n["node_name"]
        for n in (
            await client.get(f"/api/v1/nodes/?project_id={same.pid}", headers=training.h)
        ).json()
    )

    [first] = await _publish(page, fid)  # without a warning: it is known what was done to the data
    assert first["value"] == 0

    preview = (await page.post(f"/from-here/preview{where}", json={"node_id": node})).json()
    assert {f["id"] for f in preview["flows"]} == {fid, same.pid}
    r = await page.put(f"/from-here{where}", json={"node_id": node, "flow_id": fid})
    assert r.status_code == 200 and r.json()["id"] == fid, r.text
    with db.get_sync_session() as session:
        after = session.query(SavedNode).filter_by(project_id=fid).all()
    assert {r.id for r in after} == {r.id for r in rows[fid].values()}  # replaced, not added
    assert all(r.saved_at > rows[fid][r.name].saved_at for r in after)


async def test_a_network(client, page, monkeypatch):
    from . import test_flows_there

    trained = test_flows_there._trained
    monkeypatch.setattr(test_flows_there, "_trained", lambda c, u: trained(c, u, net=True))
    training, where = await _start(client, page)
    fid = await _sent(page, where, training.ids["fit"])
    [answer] = await _publish(page, fid, anyway=True)
    assert len(answer["probabilities"]) == 3


# ── What the server refuses ──


@pytest.fixture
def pack(monkeypatch):
    """Changes the file before it is sent."""

    def change(edit):
        real = sending.pack

        def packed(*args):
            path = real(*args)
            with zipfile.ZipFile(path) as file:
                parts = {name: file.read(name) for name in file.namelist()}
            flow = json.loads(parts["flow.json"])
            edit(flow, parts)
            parts["flow.json"] = json.dumps(flow).encode() if flow else b"[]"
            with zipfile.ZipFile(path, "w") as file:
                for name, part in parts.items():
                    file.writestr(name, part)
            return path

        monkeypatch.setattr(sending, "pack", packed)

    yield change


async def _refused(client, page, status=422):
    training, where = await _start(client, page)
    body = {"node_id": training.ids["predict"], "name": "Iris"}
    r = await page.post(f"/from-here{where}", json=body)
    assert r.status_code == status, r.text
    assert (await page.get("/inference/")).json() == []
    return r.json()["detail"]


async def test_what_can_run_code(client, page, pack):
    def edit(flow, parts):
        import skops.io
        from sklearn.preprocessing import FunctionTransformer

        parts["0.skops"] = skops.io.dumps(FunctionTransformer(print))

    pack(edit)
    assert "does not take" in await _refused(client, page)


async def test_what_crashes_the_process(client, page, pack, monkeypatch):
    import subprocess
    import sys

    real = subprocess.run
    crash = [sys.executable, "-c", "import os; os.abort()"]
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: real(crash, **kw))
    assert "safely" in await _refused(client, page)


async def test_another_answer_than_on_the_computer(client, page, pack):
    pack(lambda flow, parts: flow["answer"][0].update(value=2) or flow.update(made_with="0.1"))
    detail = await _refused(client, page)
    assert "same answer" in detail and "0.1" in detail


async def test_what_does_not_fit(client, page, pack):
    edits = [
        lambda flow, parts: flow.clear(),
        lambda flow, parts: flow["trained"][0].update(file="../../0.skops"),
        lambda flow, parts: flow["steps"][0].update(node_name="data_loader"),
        lambda flow, parts: flow["steps"].pop(),
        lambda flow, parts: flow.update(name=""),
        lambda flow, parts: flow.update(description="\0"),
        lambda flow, parts: flow["request"].update(sample=[float("nan")]),
        lambda flow, parts: parts.pop("0.skops"),
        lambda flow, parts: parts.update({k: b"x" for k in parts if k.endswith("npy")}),
    ]
    training, where = await _start(client, page)
    body = {"node_id": training.ids["predict"], "name": "Iris"}
    now = []
    pack(lambda flow, parts: now[0](flow, parts))
    for i, edit in enumerate(edits):
        now[:] = [edit]
        r = await page.post(f"/from-here{where}", json=body)
        assert r.status_code == 422 and "can read" in r.json()["detail"], (i, r.text)
        assert (await page.get("/inference/")).json() == []


async def test_limits(client, page, monkeypatch):
    monkeypatch.setattr(settings, "FILE_MAX_SIZE_MB", 0)
    assert "larger" in await _refused(client, page, 413)
    monkeypatch.setattr(settings, "SERVES_MODELS", False)
    r = await client.post("/api/v1/received/", content=b"x")
    assert r.status_code == 401


async def test_the_flow_of_somebody_else(client, page, user_b, pack):
    h = user_b["headers"]
    other = (await client.post("/api/v1/inference/", json={"name": "Theirs"}, headers=h)).json()[
        "id"
    ]
    training, where = await _start(client, page)
    body = {"node_id": training.ids["predict"], "flow_id": other}
    assert (await page.put(f"/from-here{where}", json=body)).status_code == 404
    page_free = httpx.ASGITransport(client._transport.app)
    async with httpx.AsyncClient(transport=page_free, base_url="http://x") as nobody:
        assert (await nobody.post("/api/v1/received/", content=b"x")).status_code == 401
        assert (await nobody.post("/api/v1/received/flows", json={})).status_code == 401


async def test_an_older_server(client, page, laptop, monkeypatch):  # noqa: F811
    async def pass_on(*what):
        return 404, {}, b'{"detail":"Not Found"}'

    monkeypatch.setattr(laptop.there, "pass_on", pass_on)
    training, where = await _start(client, page)
    r = await page.post(f"/from-here/preview{where}", json={"node_id": training.ids["predict"]})
    assert r.status_code == 404 and "older version" in r.json()["detail"]
