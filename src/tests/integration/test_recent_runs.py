"""The runs of all projects of a user, for the bell on top of the page."""

from .test_live_updates import make_network


async def _recent(flow, headers=None, **query):
    at = "/api/v1/workflows/runs/recent"
    r = await flow.c.get(at, params=query, headers=headers or flow.h)
    assert r.status_code == 200, r.text
    return r.json()["runs"]


async def _trained(flow):
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("svc", "svc")
    await flow.add("fit", "model_fitter")
    await flow.add("score", "evaluator", params={"metric": "accuracy"}, displayed_name="Score")
    await flow.wire(
        ("svc", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
        ("fit", "fitted_model", "score", "Model"),
        ("load", "X", "score", "X"),
        ("load", "y", "score", "y"),
    )


async def test_how_runs_ended(make_flow, user_b):
    first, second = await make_flow(), await make_flow()
    await _trained(first)
    status, steps = await first.run()
    assert status == "completed", steps
    [run] = await _recent(first)
    assert (run["project_id"], run["workflow_id"]) == (first.pid, first.wid)
    assert (run["status"], run["to_run"], run["over"], run["failed"]) == ("completed", 4, 4, 0)
    assert run["seconds"] > 0 and run["finished_at"] and run["node"] is None
    [score] = run["scores"]
    assert (score["node"], score["name"]) == ("Score", "accuracy") and score["value"] > 0.9

    # The node itself says how it does with each class, by its name.
    at = f"/api/v1/nodes/{first.ids['score']}/result?project_id={first.pid}"
    [shown] = (await first.c.get(at, headers=first.h)).json()["outputs"]
    groups = shown["by_class"]["groups"]
    assert {g["answer"] for g in groups} == {"setosa", "versicolor", "virginica"}
    assert round(sum(g["right"] for g in groups) / 150, 3) == shown["value"]

    # A later run does not change what an earlier one came to, and one with nothing to do is no news.
    await first.put("score", params={"metric": "f1"})
    await first.run()
    await first.run()
    assert [r["scores"][0]["name"] for r in await _recent(first)] == ["f1", "accuracy"]
    # The history of the workflow says the same, and which run had nothing to compute.
    at = f"/api/v1/workflows/{first.pid}/{first.wid}/runs"
    history = (await first.c.get(at, headers=first.h)).json()
    assert history[0]["to_run"] == 0
    assert [r["scores"][0]["name"] for r in history if r["to_run"]] == ["f1", "accuracy"]

    await second.add("fit", "model_fitter", displayed_name="My fitter")
    await second.run()
    latest = (await _recent(second))[0]
    assert (latest["status"], latest["failed"]) == ("completed_with_errors", 1)
    assert latest["node"] == "My fitter" and "Connect" in latest["error"]
    assert latest["scores"] == []

    assert len(await _recent(first, limit=1)) == 1
    assert await _recent(first, headers=user_b["headers"]) == []


async def test_a_run_that_goes_on(make_flow):
    from app.db.sql.repositories.workflow import WorkflowRunRepository, WorkflowStepRepository

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"}, displayed_name="Data")
    args = await flow.start()
    assert [(r["status"], r["node"]) for r in await _recent(flow)] == [("pending", None)]
    WorkflowRunRepository.sync_start(args["run_id"])
    WorkflowStepRepository.sync_create(args["run_id"], flow.ids["load"], "x", starts=True)
    progress = {"done": 3, "total": 9, "unit": "images"}
    # The list is asked for again and again, so what only a chart needs is left out.
    kept = {**progress, "history": {"at": [1], "epochs": [{"loss": 1.0}]}}
    WorkflowStepRepository.sync_progress(args["run_id"], flow.ids["load"], kept)
    [run] = await _recent(flow)
    assert (run["status"], run["node"], run["progress"]) == ("running", "Data", progress)
    assert run["over"] == 0 and run["seconds"] is None and run["started_at"]


async def test_a_network_without_an_evaluator_says_how_it_trained(make_flow):
    flow = await make_flow()
    await make_network(flow)
    await flow.run()
    [run] = await _recent(flow)
    assert [s["name"] for s in run["scores"]] == ["val_accuracy"]


async def test_only_the_last_runs_are_kept(make_flow, monkeypatch):
    """And the reason of a node that failed before those, while it is still failed."""
    from app.db.sql.models.workflow import WorkflowRun, WorkflowStep
    from app.db.sql.repositories import workflow
    from app.engine.repositories.db import get_sync_session

    monkeypatch.setattr(workflow, "KEPT_RUNS", 3)
    flow, other = await make_flow(), await make_flow()
    await other.add("load", "data_loader", params={"dataset_name": "iris"})
    await other.run()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("fit", "model_fitter")
    await flow.run()

    async def runs(flow):
        r = await flow.c.get(f"/api/v1/workflows/{flow.pid}/{flow.wid}/runs", headers=flow.h)
        assert r.status_code == 200, r.text
        return [run["id"] for run in r.json()]

    [failed] = await runs(flow)
    for _ in range(5):
        await flow.run("load")
    kept = await runs(flow)
    assert len(kept) == 4 and kept[-1] == failed
    r = await flow.c.get(
        f"/api/v1/nodes/{flow.ids['fit']}/result?project_id={flow.pid}", headers=flow.h
    )
    assert "Connect" in r.json()["error"], r.text
    with get_sync_session() as session:
        assert session.query(WorkflowRun).count() == 5  # with the one of the other workflow
        there = {run_id for (run_id,) in session.query(WorkflowStep.run_id)}
        assert there <= {*kept, *await runs(other)}

    await flow.run("fit")  # it fails again, so the first reason is not needed
    assert failed not in await runs(flow) and len(await runs(flow)) == 3
