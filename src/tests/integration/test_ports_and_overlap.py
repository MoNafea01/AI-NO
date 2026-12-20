"""Output groups beyond the first, run time limits, and overlapping runs."""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import update

from app.db.sql.models.workflow import WorkflowRun
from app.engine.repositories.execution import EnginePersistence

CATALOG = json.loads(
    (Path(__file__).parents[2] / "app" / "core" / "components.json").read_text(encoding="utf-8")
)


def _port(flow, key, port):
    return EnginePersistence.load_port(f"{flow.ids[key]}:{port}", flow.pid)


# ── Output ports ──────────────────────────────────────────────────────────


def test_every_catalog_output_port_is_resolvable():
    from app.engine.configs.ports import resolve_output
    from app.engine.configs.registry import NODE_REGISTRY

    for entry in (c for items in CATALOG.values() for c in items):
        node_type = NODE_REGISTRY[entry["name"]]["node_type"]
        for g, group in enumerate(entry["outputs"] or []):
            for p, _ in enumerate(group["ports"]):
                assert resolve_output(node_type, f"{g}:{p}"), (entry["name"], g, p)


async def test_every_output_group_returns_its_own_data(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("model", "logistic_regression", params={"max_iter": 500})
    await flow.add("fit", "model_fitter")
    await flow.add("predict", "predictor")
    await flow.add("eval", "evaluator")
    await flow.add("scaler", "standard_scaler")
    await flow.add("fit scaler", "preprocessor_fitter")
    await flow.add("transform", "preprocessor_transformer")
    await flow.wire(
        ("load", "1:0", "split", "X"),  # "X only"
        ("load", "2:0", "split", "y"),  # "y only"
        ("split", "2:0", "fit", "X"),
        ("split", "3:0", "fit", "y"),
        ("model", "0:0", "fit", "Model"),
        ("fit", "1:0", "predict", "Fitted Model"),
        ("split", "2:1", "predict", "X"),
        ("predict", "1:0", "eval", "Model"),
        ("predict", "1:1", "eval", "X"),
        ("split", "3:1", "eval", "y"),
        ("scaler", "0:0", "fit scaler", "Fitted Preprocessor"),
        ("load", "1:0", "fit scaler", "Data"),
        ("fit scaler", "1:0", "transform", "Fitted Preprocessor"),
        ("fit scaler", "1:1", "transform", "Data"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps

    assert _port(flow, "load", "1:0").shape == (150, 4)
    assert _port(flow, "load", "2:0").shape == (150,)
    x_train, y_train = _port(flow, "split", "1:0")
    assert len(x_train) == len(y_train) == 105
    np.testing.assert_array_equal(_port(flow, "fit", "1:1"), x_train)
    np.testing.assert_array_equal(_port(flow, "fit", "1:2"), y_train)
    np.testing.assert_array_equal(_port(flow, "predict", "1:2"), _port(flow, "predict", "0:0"))
    assert type(_port(flow, "transform", "1:0")).__name__ == "StandardScaler"
    assert abs(_port(flow, "transform", "1:1").mean()) < 1e-9
    assert _port(flow, "eval", "1:1") == _port(flow, "eval", "0:0") > 0.8


async def test_unknown_output_port_is_an_error(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "7:0", "split", "X"))
    _, steps = await flow.run()
    assert steps["split"][0] == "failed"


async def test_evaluating_without_x_is_an_error(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("model", "gaussian_nb")
    await flow.add("eval", "evaluator")
    await flow.wire(("model", "0:0", "eval", "Model"), ("load", "0:1", "eval", "y"))
    _, steps = await flow.run()
    assert steps["eval"][0] == "failed"
    assert "X" in steps["eval"][1]


# ── Time limit ────────────────────────────────────────────────────────────


async def test_run_over_the_time_limit_is_reported_as_failed(make_flow, monkeypatch):
    from app.core.config import settings
    from app.services.node_service import NodeService

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "0:0", "split", "X"))
    args = await flow.start()

    original, at_deadline = NodeService.execute_node, []

    def slow(node_type, data):
        # What the user sees while this node is still stuck, past the deadline.
        time.sleep(4)
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            at_deadline.append(session.get(WorkflowRun, args["run_id"]).status)
        return {"message": "gave up", "error": True}

    monkeypatch.setattr(settings, "CELERY_TASK_TIME_LIMIT", 2)
    monkeypatch.setattr(NodeService, "execute_node", staticmethod(slow))
    await flow.execute(args)

    assert at_deadline == ["failed"]
    status, steps = await flow.status(args["run_id"])
    assert status == "failed" and set(steps) == {"load"}
    assert steps["load"][0] == "failed"
    run = (await flow.c.get(f"/api/v1/workflows/runs/{args['run_id']}", headers=flow.h)).json()
    assert "time limit" in run["error"]

    monkeypatch.setattr(settings, "CELERY_TASK_TIME_LIMIT", 600)
    monkeypatch.setattr(NodeService, "execute_node", staticmethod(original))
    assert (await flow.run())[0] == "completed"


async def test_run_whose_worker_died_expires(db_client, make_flow):
    from app.db.sql.repositories.node import NodeRepository
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    assert WorkflowRunRepository.sync_start(args["run_id"])
    NodeRepository.sync_set_status(flow.ids["m"], "running")
    assert (await flow.status(args["run_id"]))[0] == "running"

    async with db_client() as session:
        await session.execute(
            update(WorkflowRun).values(updated_at=datetime.now(timezone.utc) - timedelta(hours=1))
        )
        await session.commit()
    assert (await flow.status(args["run_id"]))[0] == "failed"
    assert (await flow.get("m"))["status"] == "pending"
    assert (await flow.run())[0] == "completed"


# ── Overlapping runs ──────────────────────────────────────────────────────


async def test_only_one_run_per_workflow_at_a_time(make_flow):
    flow, other = await make_flow(), await make_flow()
    await flow.add("m", "ridge")
    await other.add("m", "ridge")
    url = f"/api/v1/workflows/{flow.pid}/{flow.wid}/run"

    replies = await asyncio.gather(*[flow.c.post(url, json=[], headers=flow.h) for _ in range(5)])
    assert sorted(r.status_code for r in replies) == [200, 409, 409, 409, 409]
    run_id = next(r.json()["run_id"] for r in replies if r.status_code == 200)
    assert str(run_id) in next(r.json()["detail"] for r in replies if r.status_code == 409)
    assert (await other.run())[0] == "completed"  # other workflows are unaffected

    await flow.c.post(f"/api/v1/workflows/runs/{run_id}/cancel", headers=flow.h)
    assert (await flow.run())[0] == "completed"


async def test_retry_of_a_failed_run_yields_to_a_newer_one(make_flow):
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    flow = await make_flow()
    await flow.add("m", "ridge")
    first = await flow.start()
    assert WorkflowRunRepository.sync_start(first["run_id"])
    WorkflowRunRepository.sync_finish(first["run_id"], "failed", error="boom")
    second = await flow.start()

    await flow.execute(first)  # Celery's automatic retry arrives late
    assert await flow.status(first["run_id"]) == ("failed", {})
    await flow.execute(second)
    assert (await flow.status(second["run_id"]))[0] == "completed"

    WorkflowRunRepository._sync_transition(first["run_id"], ("failed",), "failed")
    assert WorkflowRunRepository.sync_start(first["run_id"])  # nothing else is active now


async def test_node_outliving_its_run_changes_nothing(make_flow, monkeypatch):
    from app.db.sql.repositories.node import NodeRepository
    from app.db.sql.repositories.workflow import WorkflowRunRepository
    from app.services.node_service import NodeService

    flow = await make_flow()
    await flow.add("m", "ridge")
    args = await flow.start()
    original = NodeService.execute_node

    def ends_meanwhile(node_type, data):
        WorkflowRunRepository.sync_finish(args["run_id"], "failed", error="time limit")
        NodeRepository.sync_set_status(flow.ids["m"], "running")  # by a newer run
        return original(node_type, data)

    monkeypatch.setattr(NodeService, "execute_node", staticmethod(ends_meanwhile))
    await flow.execute(args)
    node = await flow.get("m")
    assert node["status"] == "running"
    assert not (node["payload"] or {}).get("node_data")


# ── The editor's choices ──────────────────────────────────────────────────


async def test_a_loader_can_be_placed_before_its_data_is_chosen(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader")
    status, steps = await flow.run()
    assert status == "completed_with_errors"
    assert "Choose a built-in dataset" in steps["load"][1]


async def test_chosen_ports_and_direction_are_kept_and_need_no_new_run(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.run()
    url = f"/api/v1/nodes/{flow.ids['load']}"

    async def call(method, path=url, **kwargs):
        return await flow.c.request(method, path, headers=flow.h, **kwargs)

    r = await call("PUT", json={"output_group": 1, "direction": "down"})
    assert r.status_code == 200, r.text
    assert (await call("PUT", json={"output_group": -1})).status_code == 422
    assert (await call("PUT", json={"direction": "sideways"})).status_code == 422
    node = (await call("GET")).json()
    assert node["gui_meta"]["direction"] == "down"
    assert node["gui_meta"]["output_group"] == 1
    assert node["status"] == "completed"

    await flow.run()
    assert (await call("GET")).json()["gui_meta"]["output_group"] == 1

    r = await call("POST", f"/api/v1/workflows/{flow.pid}/{flow.wid}/clone", json={"name": "Copy"})
    copy = r.json()["id"]
    path = f"/api/v1/nodes/?project_id={flow.pid}&workflow_id={copy}"
    copied = (await call("GET", path)).json()[0]["gui_meta"]
    assert (copied["output_group"], copied["direction"]) == (1, "down")
