"""Inference flows on a server that runs workflows: several users, over HTTP."""

import asyncio

import pytest
import pytest_asyncio

from app.api.v1.endpoints import endpoint as endpoint_module
from app.core.config import settings
from app.services.inference.monitoring import monitor
from app.services.inference.serving import serving

from .conftest import DB_URL
from .flow import Flow
from .test_inference_draft import _create, _iris

SETOSA, VIRGINICA = [5.1, 3.5, 1.4, 0.2], [6.7, 3.0, 5.2, 2.3]


@pytest_asyncio.fixture
async def app(db_client, sync_db, monkeypatch):
    """The application of ``server/serving.py``, with its process for the models."""
    from server.model_process import run as real
    from server.security import limiter
    from server.serving import app
    from server.tasks import execute_workflow

    from .serving_process import run as with_sqlite

    limiter.enabled = False
    app.state.db_client = db_client
    monkeypatch.setattr(execute_workflow, "apply_async", lambda *a, **kw: None)
    monkeypatch.setattr(settings, "SERVES_MODELS", True)
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.setattr(serving, "target", with_sqlite if "sqlite" in DB_URL else real)
    serving.start({})
    yield app
    await asyncio.to_thread(serving.stop)
    monitor._new.clear()


async def _trained(client, user, name="Iris", net=False) -> Flow:
    h = user["headers"]
    pid = (await client.post("/api/v1/projects/", json={"name": name}, headers=h)).json()["id"]
    w = await client.post(f"/api/v1/workflows/{pid}/", json={"name": "W"}, headers=h)
    training = Flow(client, h, pid, w.json()["id"])
    await _iris(training, net=net)
    return training


async def _publish(flow, **body):
    at = f"/api/v1/inference/{flow.pid}/publish"
    r = await flow.c.post(at, json=body, headers=flow.h)
    assert r.status_code == 201, r.text
    return r.json()["endpoint"], r.json()["key"]


async def _turn(flow, running):
    at = f"/api/v1/inference/{flow.pid}/endpoint"
    return await flow.c.patch(at, json={"running": running}, headers=flow.h)


async def _ask(client, name, key, rows=(SETOSA,)):
    headers = {"Authorization": f"Bearer {key}"}
    return await client.post(f"/api/v1/predict/{name}", json={"rows": rows}, headers=headers)


@pytest.mark.parametrize("net", [False, True], ids=["svc", "network"])
async def test_what_was_trained_there_answers_programs(client, user_a, net):
    health = (await client.get("/api/v1/health")).json()
    assert health["mode"] == "cloud" and health["can_serve"] is True
    flow = await _create(await _trained(client, user_a, net=net), "predict", name="Iris")
    shown, key = await _publish(flow)
    assert shown["running"] and shown["path"] == "/api/v1/predict/iris"

    r = await _ask(client, "iris", key, [SETOSA, VIRGINICA])
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1 and len(r.json()["predictions"]) == 2
    assert (await _ask(client, "iris", "aino_wrong")).status_code == 401
    r = await client.get(f"/api/v1/inference/{flow.pid}/endpoint/monitoring", headers=flow.h)
    assert r.json()["total"]["rows"] == 2 and r.json()["total"]["errors"] == {"key": 1}


async def test_users_do_not_meet(client, user_a, user_b):
    a = await _create(await _trained(client, user_a), "predict", name="Same")
    b = await _create(await _trained(client, user_b), "predict", name="Same")
    (mine, key_a), (theirs, key_b) = await _publish(a), await _publish(b, note="B")
    assert mine["name"] == theirs["name"] == "same" and key_a != key_b  # the key says whose
    await _turn(b, False)
    assert (await _ask(client, "same", key_a)).status_code == 200
    assert (await _ask(client, "same", key_b)).status_code == 409
    # Nobody knows whose endpoint this was for, so neither is told of it.
    assert (await _ask(client, "same", "aino_wrong")).status_code == 401
    r = await client.get(f"/api/v1/inference/{a.pid}/endpoint/monitoring", headers=a.h)
    assert r.json()["total"]["errors"] == {}

    at, h = f"/api/v1/inference/{a.pid}", user_b["headers"]
    for path in ("/endpoint", "/endpoint/monitoring", "/versions", "/check", "/examples"):
        assert (await client.get(at + path, headers=h)).status_code == 404, path
    assert (await client.post(f"{at}/endpoint/key", headers=h)).status_code == 404
    r = await client.post(f"{at}/endpoint/try", json={"rows": [SETOSA]}, headers=h)
    assert r.status_code == 404
    assert [f["id"] for f in (await client.get("/api/v1/inference/", headers=h)).json()] == [b.pid]


async def test_only_so_many_endpoints_run(client, user_a, user_b, monkeypatch):
    monkeypatch.setattr(settings, "ENDPOINTS_PER_USER", 1)
    training = await _trained(client, user_a)
    first = await _create(training, "predict", name="First")
    second = await _create(training, "predict", name="Second")
    assert (await _publish(first))[0]["running"]
    shown, key = await _publish(second)
    assert not shown["running"] and key
    r = await _turn(second, True)
    assert r.status_code == 409 and "at most 1 endpoints" in r.json()["detail"]
    assert (await _turn(first, True)).status_code == 200  # it runs already
    await _turn(first, False)
    assert (await _turn(second, True)).status_code == 200
    assert (await _ask(client, "second", key)).status_code == 200
    # Those of others do not count.
    other = await _create(await _trained(client, user_b), "predict", name="First")
    assert (await _publish(other))[0]["running"]


async def test_one_endpoint_does_not_take_every_place(client, user_a, monkeypatch):
    monkeypatch.setattr(settings, "REQUESTS_PER_ENDPOINT", 2)
    flow = await _create(await _trained(client, user_a), "predict", name="Busy")
    _, key = await _publish(flow)
    answers = await asyncio.gather(*(_ask(client, "busy", key) for _ in range(6)))
    assert sorted({r.status_code for r in answers}) == [200, 503]
    refused = next(r for r in answers if r.status_code == 503)
    assert "at most 2 requests" in refused.json()["detail"] and refused.headers["Retry-After"]
    assert (await _ask(client, "busy", key)).status_code == 200
    assert not endpoint_module._at_once


async def test_a_deleted_flow_is_forgotten(client, app, user_a, monkeypatch):
    from server import serving as server_serving

    flow = await _create(await _trained(client, user_a), "predict", name="Gone")
    _, key = await _publish(flow)
    # By another process, which does not hold the models.
    await client.delete(f"/api/v1/projects/{flow.pid}", headers=flow.h)
    assert (await _ask(client, "gone", key)).status_code == 401
    assert serving.flows() == [flow.pid]
    monkeypatch.setattr(server_serving, "_LOOKS", 0)
    looking = asyncio.create_task(server_serving._forget_deleted(app))
    for _ in range(100):
        await asyncio.sleep(0.05)
        if not serving.flows():
            break
    looking.cancel()
    assert serving.flows() == []


@pytest.mark.parametrize("runs, serves", [(False, True), (True, False)])
def test_only_where_models_can_run(runs, serves):
    from server.config import ServerSettings

    made = ServerSettings(_env_file=None, ALLOW_RUNS=runs, SERVES_MODELS=serves)
    assert made.can_serve is False
