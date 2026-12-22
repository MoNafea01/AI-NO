"""Running from one node: what it needs runs before it."""

import pytest_asyncio


@pytest_asyncio.fixture
async def flow(make_flow):
    """Two models trained and measured on the same data."""
    f = await make_flow()
    await f.add("load", "data_loader", params={"dataset_name": "iris"}, displayed_name="Iris")
    await f.add("split", "train_test_splitter", displayed_name="Split")
    edges = [("load", "X", "split", "X"), ("load", "y", "split", "y")]
    for k in ("a", "b"):
        await f.add(f"model {k}", "ridge_classifier")
        await f.add(f"fit {k}", "model_fitter", displayed_name=f"Fit {k}")
        await f.add(f"predict {k}", "predictor")
        edges += [
            (f"model {k}", "model", f"fit {k}", "Model"),
            ("split", "x_train", f"fit {k}", "X"),
            ("split", "y_train", f"fit {k}", "y"),
            (f"fit {k}", "fitted_model", f"predict {k}", "Fitted Model"),
            ("split", "x_test", f"predict {k}", "X"),
        ]
    await f.wire(*edges)
    return f


NEEDED = {"load", "split", "model a", "fit a", "predict a"}


async def _statuses(f):
    return {k: (await f.get(k))["status"] for k in f.ids}


async def test_what_it_needs_runs_first(flow):
    status, steps = await flow.run("fit a")
    assert (status, set(steps)) == ("completed", NEEDED), steps
    assert {k for k, s in (await _statuses(flow)).items() if s == "completed"} == NEEDED


async def test_what_the_nodes_after_it_need_runs_too(flow):
    status, steps = await flow.run("model a")
    assert (status, set(steps)) == ("completed", NEEDED), steps


async def test_what_is_ready_does_not_run_again(flow):
    await flow.run()
    _, steps = await flow.run("fit a")
    assert set(steps) == {"fit a", "predict a"}
    assert set((await _statuses(flow)).values()) == {"completed"}


async def test_other_nodes_after_a_changed_one_are_out_of_date(flow):
    await flow.run()
    await flow.put("load", params={"dataset_name": "digits"})
    status, steps = await flow.run("fit a")
    assert (status, set(steps)) == ("completed", NEEDED - {"model a"}), steps
    waiting = {k for k, s in (await _statuses(flow)).items() if s == "pending"}
    assert waiting == {"fit b", "predict b"}
    _, steps = await flow.run()
    assert set(steps) == waiting


async def test_a_skipped_node_leaves_the_others_alone(flow):
    await flow.run()
    for bad, good, alpha in (("a", "b", 2.0), ("b", "a", 3.0)):  # whichever comes first
        for k, value in ((bad, None), (good, alpha)):
            params = (await flow.get(f"model {k}"))["params"] | {"alpha": value}
            await flow.put(f"model {k}", params=params)
        _, steps = await flow.run()
        # Whether the model is refused as it is made or as it is fitted.
        assert "failed" in (steps[f"model {bad}"][0], steps[f"fit {bad}"][0]), steps
        assert steps[f"predict {bad}"][1] == f"Skipped: upstream did not complete: Fit {bad}"
        assert steps[f"predict {good}"][0] == "completed", steps
