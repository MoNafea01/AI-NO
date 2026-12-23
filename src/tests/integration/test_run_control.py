"""Cancelling runs, an unreachable broker, and sign-in hardening."""

import asyncio
import time

import pytest


async def _cancel(flow, run_id, headers=None):
    return await flow.c.post(f"/api/v1/workflows/runs/{run_id}/cancel", headers=headers or flow.h)


async def test_cancel_before_start_means_nothing_runs(user_b, make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    assert (await _cancel(flow, args["run_id"], user_b["headers"])).status_code == 404
    r = await _cancel(flow, args["run_id"])
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    await flow.execute(args)
    assert await flow.status(args["run_id"]) == ("cancelled", {})
    assert (await flow.get("m"))["status"] == "pending"
    assert (await _cancel(flow, args["run_id"])).status_code == 409


async def test_finished_run_cannot_be_cancelled(make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    await flow.execute(args)
    assert (await _cancel(flow, args["run_id"])).status_code == 409
    assert (await flow.status(args["run_id"]))[0] == "completed"


async def test_cancel_stops_before_the_next_node(make_flow, monkeypatch):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))

    from app.services.node_service import NodeService

    original, entered = NodeService.execute_node, asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow(node_type, data):
        loop.call_soon_threadsafe(entered.set)
        time.sleep(1.5)
        return original(node_type, data)

    monkeypatch.setattr(NodeService, "execute_node", staticmethod(slow))
    args = await flow.start()
    task = asyncio.create_task(flow.execute(args))
    await asyncio.wait_for(entered.wait(), 60)
    r = await _cancel(flow, args["run_id"])
    assert r.json()["status"] == "cancelling"
    await task

    status, steps = await flow.status(args["run_id"])
    assert status == "cancelled"
    assert steps == {"load": ("completed", None)}
    assert (await flow.get("split"))["status"] == "pending"

    monkeypatch.setattr(NodeService, "execute_node", staticmethod(original))
    status, steps = await flow.run()  # picks up where it stopped
    assert status == "completed" and set(steps) == {"split"}


async def test_cancel_interrupts_network_training(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("d", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 100_000})
    await flow.wire(
        ("input", "layer", "d", "layer"),
        ("d", "layer", "net", "layer"),
        ("net", "model", "compile", "model"),
        ("compile", "compiled_model", "fit", "model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    )
    args = await flow.start()
    task = asyncio.create_task(flow.execute(args))
    for _ in range(300):
        if (await flow.get("fit"))["status"] == "running":
            break
        await asyncio.sleep(0.2)
    await asyncio.sleep(2)
    assert not task.done()
    await _cancel(flow, args["run_id"])
    await asyncio.wait_for(task, 20)
    status, steps = await flow.status(args["run_id"])
    assert status == "cancelled"
    assert steps["fit"][0] == "cancelled"
    assert (await flow.get("fit"))["status"] == "pending"


async def test_second_cancel_releases_a_run_whose_worker_died(make_flow):
    from app.db.sql.repositories.node import NodeRepository
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    assert WorkflowRunRepository.sync_start(args["run_id"])
    NodeRepository.sync_set_status(flow.ids["m"], "running")  # … and the worker dies here

    assert (await _cancel(flow, args["run_id"])).json()["status"] == "cancelling"
    assert (await _cancel(flow, args["run_id"])).json()["status"] == "cancelled"
    assert (await flow.get("m"))["status"] == "pending"
    # A redelivered task must not bring it back.
    await flow.execute(args)
    assert (await flow.status(args["run_id"]))[0] == "cancelled"


async def test_unreachable_broker_fails_fast_without_blocking(client, user_a, make_flow):
    flow = await make_flow(patch_dispatch=False)
    await flow.add("m", "ridge")

    from server.celery_app import celery_app

    old = celery_app.conf.broker_url
    celery_app.conf.broker_url = celery_app.conf.broker_write_url = (
        "amqp://guest:guest@127.0.0.1:1//"
    )
    celery_app.amqp.__dict__.pop("producer_pool", None)
    celery_app.amqp._producer_pool = None
    celery_app._pool = None
    try:
        t = time.perf_counter()
        request = asyncio.create_task(
            client.post(f"/api/v1/workflows/{flow.pid}/{flow.wid}/run", json=[], headers=flow.h)
        )
        await asyncio.sleep(0.2)
        h = time.perf_counter()
        assert (await client.get("/api/v1/health")).status_code == 200
        assert time.perf_counter() - h < 1
        r = await asyncio.wait_for(request, 15)
        assert r.status_code == 503, r.text
        assert time.perf_counter() - t < 12
    finally:
        celery_app.conf.broker_url = celery_app.conf.broker_write_url = old
        celery_app.amqp._producer_pool = None
        celery_app._pool = None
    runs = (
        await client.get(f"/api/v1/workflows/{flow.pid}/{flow.wid}/runs", headers=flow.h)
    ).json()
    assert runs[0]["status"] == "failed" and runs[0]["error"]


async def test_password_rules(client, user_a):
    for bad in ("", "short", "x" * 73, "é" * 40):
        r = await client.post(
            "/api/v1/auth/register", json={"email": "c@test.com", "password": bad}
        )
        assert r.status_code == 422, bad
    r = await client.post(
        "/api/v1/auth/login", data={"username": user_a["email"], "password": "x" * 100}
    )
    assert r.status_code == 401


@pytest.fixture
def limits(monkeypatch):
    from server import security

    monkeypatch.setattr(security.limiter, "enabled", True)
    now = [60_000_000.0]
    monkeypatch.setattr(security.time, "time", lambda: now[0])
    return now


async def _login(client, **headers):
    data = {"username": "n@test.com", "password": "wrong"}
    return (await client.post("/api/v1/auth/login", data=data, headers=headers)).status_code


async def test_a_header_of_the_caller_does_not_reset_the_login_limit(client, limits):
    names = {"X-API-Key", "X-Forwarded-For"}
    codes = [await _login(client, **{n: str(i) for n in names}) for i in range(11)]
    assert codes == [401] * 10 + [429]
    r = await client.post("/api/v1/auth/recovery/question", json={"email": "n@test.com"})
    assert r.status_code == 404  # each has a count of its own
    limits[0] += 60
    assert await _login(client) == 401


async def test_behind_a_proxy_each_caller_has_a_limit(client, limits, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "CLIENT_ADDRESS_HEADER", "X-Forwarded-For")
    codes = [await _login(client, **{"X-Forwarded-For": "1.1.1.1"}) for _ in range(11)]
    assert codes[-1] == 429
    assert await _login(client, **{"X-Forwarded-For": "2.2.2.2"}) == 401


async def test_starting_too_many_runs_is_refused(client, limits):
    url = "/api/v1/workflows/{0}/{0}/run".format("0192f0c1-2b3a-7c4d-8e5f-000000000001")
    codes = [(await client.post(url, json=[])).status_code for _ in range(31)]
    assert codes[-1] == 429


@pytest.mark.parametrize("variable", ["ENV", "environment"])
def test_both_environment_names_trigger_the_production_guard(monkeypatch, variable):
    from server.config import ServerSettings as Settings

    for name in ("ENV", "ENVIRONMENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(variable, "production")
    monkeypatch.setenv("SECRET_KEY", "change_me_in_production")
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(_env_file=None)
