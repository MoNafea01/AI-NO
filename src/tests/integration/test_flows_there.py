"""The inference flows of the server, used from the user's computer, over HTTP."""

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.api.v1.endpoints import flows_there as endpoint
from app.api.v1.endpoints.endpoint import _at_once
from app.core.config import settings
from app.core.ids import new_id
from app.engine.repositories import db
from app.services.sync import SyncError

from .test_account_link import EMAIL, PASSWORD, server, store  # noqa: F401 - fixtures
from .test_runs_there import laptop  # noqa: F401 - a fixture
from .test_server_inference import SETOSA, _trained, app  # noqa: F401 - a fixture


@pytest_asyncio.fixture
async def page(laptop, monkeypatch):  # noqa: F811
    """What the page of the local edition asks, without the rest of that edition."""
    monkeypatch.setattr(endpoint, "runs_there", laptop.there)
    db._SyncSessionLocal = laptop.server_session
    local = FastAPI()
    local.include_router(endpoint.flows_there_router)
    transport = httpx.ASGITransport(local)
    async with httpx.AsyncClient(transport=transport, base_url="http://x/on-server") as page:
        yield page


@pytest.fixture
def sent(laptop, monkeypatch):  # noqa: F811
    """The projects that were sent first. The one of the test is on the server already."""
    sent = []

    async def send_now(pid):
        sent.append(pid)

    monkeypatch.setattr(laptop.there, "send_now", send_now)
    return sent


async def _training(client):
    login = {"username": EMAIL, "password": PASSWORD}
    token = (await client.post("/api/v1/auth/login", data=login)).json()["access_token"]
    return await _trained(client, {"headers": {"Authorization": f"Bearer {token}"}})


async def test_from_a_result_there_to_answers(client, page, sent, laptop, monkeypatch):  # noqa: F811
    training = await _training(client)
    made_from = f"/inference/from-training?project_id={training.pid}&workflow_id={training.wid}"
    source = {"node_id": training.ids["predict"]}
    preview = made_from.replace("?", "/preview?")
    r = await page.post(preview, json=source)
    assert r.status_code == 200, r.text
    r = await page.post(made_from, json={**source, "name": "Iris"})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert sent == [training.pid] * 2
    assert fid not in await laptop.all()  # it is only there

    r = await page.get("/inference/")
    assert [f["id"] for f in r.json()] == [fid]
    assert r.headers["content-type"] == "application/json"
    [canvas] = (await page.get(f"/workflows/{fid}/")).json()
    nodes = (await page.get(f"/nodes/?project_id={fid}&workflow_id={canvas['id']}")).json()
    edit = [{"id": nodes[0]["id"], "displayed_name": "Mine"}]
    r = await page.put(f"/nodes/?project_id={fid}", json=edit)
    assert r.json() == {"updated": [nodes[0]["id"]]}

    r = await page.post(f"/inference/{fid}/publish", json={})
    assert r.status_code == 201, r.text
    assert r.json()["endpoint"]["running"] and r.json()["key"]
    r = await page.post(f"/inference/{fid}/endpoint/try", json={"rows": [SETOSA]})
    assert r.status_code == 200 and len(r.json()["predictions"]) == 1

    # A form with a file goes through as it is.
    columns = [c["name"] for c in (await page.get(f"/inference/{fid}/endpoint")).json()["columns"]]
    table = ",".join([*columns, "answer"]) + "\n" + ",".join([*map(str, SETOSA), "0"])
    form = {"file": ("mine.csv", table, "text/csv")}
    r = await page.post(f"/inference/{fid}/examples?answer=answer", files=form)
    assert r.status_code == 201, r.text
    assert len((await page.get(f"/inference/{fid}/examples")).json()) == 1

    # The server is there, and says itself why it does not answer.
    monkeypatch.setattr(settings, "REQUESTS_PER_ENDPOINT", 1)
    monkeypatch.setitem(_at_once, fid, 1)
    r = await page.post(f"/inference/{fid}/endpoint/try", json={"rows": [SETOSA]})
    assert r.status_code == 503 and "at most 1 requests" in r.json()["detail"]
    assert r.headers["Retry-After"]

    assert (await page.delete(f"/projects/{fid}")).status_code == 200
    assert (await page.get("/inference/")).json() == []


async def test_only_what_a_flow_needs(page):
    for method, path in (
        ("GET", "/auth/me"),
        ("GET", "/sync/projects"),
        ("GET", "/projects/"),
        ("POST", "/io/import-project"),
        ("DELETE", "/nodes/clear-project/"),
        ("GET", f"/inference/{new_id()}/../../auth/me"),
        ("GET", f"/inference/{new_id()}/%2e%2e/%2e%2e/auth/me"),
    ):
        assert (await page.request(method, path)).status_code == 404, path


async def test_a_project_that_is_not_there(page):
    path = f"/inference/from-training?project_id={new_id()}&workflow_id={new_id()}"
    r = await page.post(path, json={"node_id": new_id(), "name": "X"})
    assert r.status_code == SyncError("").status and "Sync this project" in r.json()["detail"]


async def test_signed_out(page, laptop):  # noqa: F811
    laptop.link.sign_out()
    r = await page.get("/inference/")
    assert r.status_code == 401 and r.json() == {"detail": "Sign in first"}


async def test_the_page_is_told_that_the_server_can(page, laptop):  # noqa: F811
    await laptop.round()
    assert (await laptop.sync.state())["server_serves"] is True
    settings.SERVES_MODELS = False  # put back by the fixture
    await laptop.round()
    assert (await laptop.sync.state())["server_serves"] is False
