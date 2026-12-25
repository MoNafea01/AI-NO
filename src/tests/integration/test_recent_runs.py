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

    # A later run does not change what an earlier one came to, and one with nothing to do is no news.
    await first.put("score", params={"metric": "f1"})
    await first.run()
    await first.run()
    assert [r["scores"][0]["name"] for r in await _recent(first)] == ["f1", "accuracy"]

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
    WorkflowStepRepository.sync_progress(args["run_id"], flow.ids["load"], progress)
    [run] = await _recent(flow)
    assert (run["status"], run["node"], run["progress"]) == ("running", "Data", progress)
    assert run["over"] == 0 and run["seconds"] is None and run["started_at"]


async def test_a_network_without_an_evaluator_says_how_it_trained(make_flow):
    flow = await make_flow()
    await make_network(flow)
    await flow.run()
    [run] = await _recent(flow)
    assert [s["name"] for s in run["scores"]] == ["val_accuracy"]
