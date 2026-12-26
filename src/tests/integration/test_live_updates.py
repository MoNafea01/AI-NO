"""Following a run live, reading all results at once, and serving the web UI."""

import asyncio
import json
import os

import pytest

from app.api.v1.endpoints import workflows
from app.core import web


@pytest.fixture
def fast_stream(monkeypatch):
    monkeypatch.setattr(workflows, "_STREAM_INTERVAL_SECONDS", 0.02)


async def _states(app, run_id):
    """The states a client receives; read from the generator, as httpx does not stream ASGI."""
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    repo = WorkflowRunRepository(app.state.db_client)
    async for event in workflows._run_updates(repo, await repo.get_with_steps(run_id)):
        if event.startswith("data: "):
            assert event.endswith("\n\n")
            yield json.loads(event[6:])


async def test_stream_follows_a_run_to_its_end(app, make_flow, fast_stream):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("model", "logistic_regression", params={"max_iter": 500})
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("model", "model", "fit", "Model"),
        ("split", "x_train", "fit", "X"),
        ("split", "y_train", "fit", "y"),
    )
    args = await flow.start()

    execution, seen = None, []
    async with asyncio.timeout(60):
        async for state in _states(app, args["run_id"]):
            seen.append(state)
            execution = execution or asyncio.create_task(flow.execute(args))
    await execution

    assert seen[0]["status"] == "pending" and seen[0]["steps"] == []
    assert seen[-1]["status"] == "completed"
    # The last state has every node's final step, and agrees with the nodes.
    final = {s["node_id"]: s["status"] for s in seen[-1]["steps"]}
    assert final == {node_id: "completed" for node_id in flow.ids.values()}
    for key in flow.ids:
        assert (await flow.get(key))["status"] == "completed", key
    assert all(a != b for a, b in zip(seen, seen[1:], strict=False)), "unchanged state was repeated"


async def test_idle_stream_stays_alive_and_ends_when_the_run_is_deleted(
    app, make_flow, fast_stream, monkeypatch
):
    from app.db.sql.repositories.workflow import WorkflowRepository, WorkflowRunRepository

    monkeypatch.setattr(workflows, "_STREAM_HEARTBEAT_SECONDS", 0.04)
    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    repo = WorkflowRunRepository(app.state.db_client)
    updates = workflows._run_updates(repo, await repo.get_with_steps(args["run_id"]))
    async with asyncio.timeout(20):
        assert (await anext(updates)).startswith("data: ")
        assert (await anext(updates)).startswith(":")
        await WorkflowRepository(app.state.db_client).delete(flow.wid)
        assert not [u async for u in updates if u.startswith("data")]


async def test_stream_and_results_belong_to_their_owner(client, make_flow, user_b):
    flow = await make_flow()
    await flow.add("m", "ridge")
    await flow.add("bad", "model_fitter")
    args = await flow.start()
    await flow.execute(args)
    stream = f"/api/v1/workflows/runs/{args['run_id']}/stream"
    results = f"/api/v1/workflows/{flow.pid}/{flow.wid}/results"

    r = await client.get(stream, headers=flow.h)
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-accel-buffering"] == "no"
    assert json.loads(r.text.removeprefix("data: "))["status"] == "completed_with_errors"

    listed = (await client.get(results, headers=flow.h)).json()
    assert sorted(listed, key=str) == sorted(
        [await flow.result("m"), await flow.result("bad")], key=str
    )
    for url in (stream, results):
        assert (await client.get(url, headers=user_b["headers"])).status_code == 404
        assert (await client.get(url)).status_code in (401, 403)


async def test_web_ui_is_served_next_to_the_api(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    (tmp_path / "web" / "assets").mkdir(parents=True)
    (tmp_path / "web" / "index.html").write_text("the app")
    (tmp_path / "web" / "assets" / "a-1.js").write_text("code")
    (tmp_path / "secret.txt").write_text("secret")
    monkeypatch.setattr(web, "WEB_DIR", tmp_path / "web")
    app = FastAPI()
    app.get("/api/v1/thing")(lambda: "thing")
    web.mount_web_ui(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for path in ("/", "/projects/1/2", "/%2e%2e/secret.txt"):
            r = await c.get(path)
            assert r.text == "the app" and r.headers["cache-control"] == "no-cache"
        # On Vercel another version has the same file time, and can have the same size.
        page = tmp_path / "web" / "index.html"
        before = page.stat()
        page.write_text("the new")
        os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert (await c.get("/")).headers["etag"] != r.headers["etag"]

        r = await c.get("/assets/a-1.js")
        assert r.text == "code" and "immutable" in r.headers["cache-control"]
        for path in ("/api/v1/nope", "/assets/nope.js", "/assets/%2e%2e/%2e%2e/secret.txt"):
            assert (await c.get(path)).status_code == 404
        assert (await c.post("/api/v1/nope")).json() == {"detail": "Not Found"}
        assert (await c.post("/api/v1/thing")).status_code == 405

    monkeypatch.setattr(web, "WEB_DIR", tmp_path / "missing")
    bare = FastAPI()
    web.mount_web_ui(bare)  # the API works without a built UI
    async with AsyncClient(transport=ASGITransport(app=bare), base_url="http://test") as c:
        assert (await c.get("/")).status_code == 404


async def make_network(flow):
    """A small network that trains on Iris."""
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("d", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 3, "batch_size": 40})
    await flow.wire(
        ("input", "layer", "d", "layer"),
        ("d", "layer", "net", "layer"),
        ("net", "model", "compile", "model"),
        ("compile", "compiled_model", "fit", "model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    )


async def test_times_and_progress(make_flow, monkeypatch):
    from app.db.sql.repositories.workflow import WorkflowStepRepository
    from app.engine.nets import fit
    from app.engine.progress import progress_report

    seen = []
    keep = WorkflowStepRepository.sync_progress
    monkeypatch.setattr(
        WorkflowStepRepository,
        "sync_progress",
        staticmethod(lambda *args: (keep(*args), seen.append(args))),
    )
    monkeypatch.setattr(fit, "progress_report", lambda: progress_report(0))

    flow = await make_flow()
    await make_network(flow)

    async def run(*changed):
        args = await flow.start(*changed)
        await flow.execute(args)
        r = await flow.c.get(f"/api/v1/workflows/runs/{args['run_id']}", headers=flow.h)
        return r.json()

    async def result(key):
        at = f"/api/v1/nodes/{flow.ids[key]}/result"
        return (await flow.c.get(at, headers=flow.h)).json()

    done = await run()
    assert done["status"] == "completed", done
    assert done["to_run"] == len(done["steps"]) == 6
    assert done["seconds"] > 0 and done["started_at"] < done["now"]
    for step in done["steps"]:
        assert 0 <= step["seconds"] <= done["seconds"] and step["progress"] is None

    # 120 rows are 3 batches, and the 30 kept aside are one more, in each of 3 epochs.
    assert {node for _, node, _ in seen} == {flow.ids["fit"]}
    said = [p for *_, p in seen]
    assert [p["done"] for p in said] == list(range(1, 13)) and {p["total"] for p in said} == {12}
    assert [p["epoch"] for p in said] == [1] * 4 + [2] * 4 + [3] * 4
    assert said[3]["left"] is None and said[3]["scores"] is None
    assert said[4]["left"] >= 0 and "val_accuracy" in said[4]["scores"]
    assert said[-1]["left"] == 0
    assert said[3]["history"] is None
    assert said[-1]["history"]["at"] == [1, 2] and len(said[-1]["history"]["epochs"]) == 2

    took = (await result("fit"))["seconds"]
    assert took > 0
    # What is reused took no time in this run, but still says how long it once took.
    again = await run("fit")
    [step] = [s for s in again["steps"] if s["node_id"] == flow.ids["fit"]]
    assert step["reused"] and step["seconds"] is None and step["started_at"] is None
    assert (await result("fit"))["seconds"] == took

    listed = await flow.c.get(f"/api/v1/workflows/{flow.pid}/{flow.wid}/runs", headers=flow.h)
    assert [r["seconds"] for r in listed.json()] == [again["seconds"], done["seconds"]]
