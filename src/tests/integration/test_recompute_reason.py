"""A node that is computed again says what changed."""

import os

import pytest


async def _reasons(flow, *changed):
    args = await flow.start(*changed)
    await flow.execute(args)
    run = (await flow.c.get(f"/api/v1/workflows/runs/{args['run_id']}", headers=flow.h)).json()
    names = {v: k for k, v in flow.ids.items()}
    return {names[s["node_id"]]: "reused" if s["reused"] else s["reason"] for s in run["steps"]}


@pytest.fixture
async def flow(make_flow):
    from app.core.config import settings

    os.makedirs(settings.FILE_STORAGE_PATH, exist_ok=True)
    path = os.path.join(settings.FILE_STORAGE_PATH, "reasons.csv")
    with open(path, "w") as f:
        f.write("a,b,y\n" + "".join(f"{i},{i * 2},{i % 2}\n" for i in range(20)))
    flow = await make_flow()
    flow.path = path
    await flow.add("load", "data_loader", params={"dataset_path": path}, displayed_name="My data")
    await flow.add("split", "train_test_splitter", params={"test_size": 0.2, "random_state": 1})
    await flow.add("ridge", "ridge", params={"alpha": 1.0})
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("split", "x_train", "fit", "X"),
        ("split", "y_train", "fit", "y"),
        ("ridge", "model", "fit", "Model"),
    )
    # The first time there is nothing to explain.
    assert await _reasons(flow) == dict.fromkeys(("load", "split", "ridge", "fit"))
    return flow


async def _set(flow, key, **params):
    await flow.put(key, params={**(await flow.get(key))["params"], **params})


async def test_nothing_changed(flow):
    assert set((await _reasons(flow, *flow.ids)).values()) == {"reused"}


async def test_a_parameter_and_what_follows_from_it(flow):
    await _set(flow, "split", test_size=0.5)
    assert await _reasons(flow) == {
        "split": "test_size changed from 0.2 to 0.5",
        "fit": "Train Test Split changed",
    }
    await _set(flow, "split", test_size=0.25, random_state=None)
    await _set(flow, "ridge", alpha=3.0)
    assert await _reasons(flow) == {
        "split": "random_state changed from 1 to empty; test_size changed from 0.5 to 0.25",
        "ridge": "alpha changed from 1.0 to 3.0",
        "fit": "Ridge Regression changed; Train Test Split changed",
    }


async def test_a_new_version_of_the_file(flow):
    with open(flow.path, "a") as f:
        f.write("100,200,1\n")
    reasons = await _reasons(flow, "load")
    assert reasons["load"] == "reasons.csv has a new version"
    assert reasons["split"] == "My data changed"


async def test_connections_and_lost_files(flow):
    ports = (await flow.get("fit"))["in_ports"]
    await flow.put(
        "fit", in_ports={**ports, "X": f"{flow.ids['load']}:X", "y": f"{flow.ids['load']}:y"}
    )
    assert await _reasons(flow) == {"fit": "Its connections changed"}
    os.remove((await flow.get("ridge"))["payload"]["node_data"])
    # Made again from the same inputs, so what follows can be kept.
    assert await _reasons(flow) == {"ridge": "Its result file was missing", "fit": "reused"}


async def test_after_a_failure_the_last_good_run_is_compared(flow):
    await _set(flow, "split", test_size=7.5)
    failed = await _reasons(flow)
    assert failed["split"] == "test_size changed from 0.2 to 7.5"
    await _set(flow, "split", test_size=0.2)
    assert (await _reasons(flow))["split"] == "Its last run did not finish"


async def test_a_saver_runs_every_time_and_the_inputs_stay_private(flow):
    await flow.add("save", "node_saver")
    await flow.wire(("fit", "fitted_model", "save", "Result"))
    assert await _reasons(flow) == {"save": None}
    assert await _reasons(flow, "save") == {"save": "It saves a file every time it runs"}
    assert "exec_inputs" not in (await flow.get("split"))["payload"]
