"""Workflow execution against a real DB — the Celery task body is run in-process."""

import os

import pytest

from .flow import Flow


async def _pipeline(flow):
    await flow.add(
        "load",
        "data_loader",
        params={"dataset_name": "iris"},
        location_x=111,
        location_y=222,
        displayed_name="My data",
    )
    await flow.add("split", "train_test_splitter")
    await flow.add("model", "logistic_regression", params={"max_iter": 500})
    await flow.add("fit", "model_fitter")
    await flow.add("eval", "evaluator")
    await flow.wire(
        ("load", "0:0", "split", "X"),
        ("load", "0:1", "split", "y"),
        ("split", "0:0", "fit", "X"),
        ("split", "0:2", "fit", "y"),
        ("model", "0:0", "fit", "Model"),
        ("fit", "0:0", "eval", "Model"),
        ("split", "0:1", "eval", "X"),
        ("split", "0:3", "eval", "y"),
    )
    return flow


async def test_run_keeps_node_identity_and_can_be_rerun(make_flow):
    flow = await _pipeline(await make_flow())
    fields = ("node_name", "type", "task", "params", "gui_meta", "in_ports", "out_ports")
    before = {k: await flow.get(k) for k in flow.ids}

    status, steps = await flow.run()
    assert status == "completed", steps
    assert len(steps) == 5
    for key in flow.ids:
        after = await flow.get(key)
        assert {f: after[f] for f in fields} == {f: before[key][f] for f in fields}

    await flow.put("load", params={"dataset_name": "digits"})
    status, steps = await flow.run("load")
    assert status == "completed", steps
    assert set(steps) == {"load", "split", "fit", "eval"}
    assert flow.data("split")["0:0"].shape[1] == 64


async def test_clone_and_restored_snapshot_run(client, make_flow):
    flow = await _pipeline(await make_flow())
    await flow.run()
    base = f"/api/v1/workflows/{flow.pid}"

    snap = (await client.post(f"{base}/{flow.wid}/snapshots", headers=flow.h)).json()
    clone = (
        await client.post(f"{base}/{flow.wid}/clone", json={"name": "copy"}, headers=flow.h)
    ).json()
    await client.post(f"{base}/{flow.wid}/snapshots/{snap['id']}/restore", headers=flow.h)

    for wid in (clone["id"], flow.wid):
        nodes = (
            await client.get(
                f"/api/v1/nodes/?project_id={flow.pid}&workflow_id={wid}", headers=flow.h
            )
        ).json()
        loader = next(n for n in nodes if n["node_name"] == "data_loader")
        assert loader["gui_meta"]["location_x"] == 111
        assert loader["gui_meta"]["displayed_name"] == "My data"
        assert not loader["payload"]  # artifacts are never shared between copies

        copy = Flow(client, flow.h, flow.pid, wid)
        copy.ids = {n["node_name"]: n["id"] for n in nodes}
        status, steps = await copy.run()
        assert status == "completed", steps
        assert len(steps) == 5


async def test_reverting_a_param_does_not_serve_a_stale_artifact(make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge", params={"alpha": 1.0})
    for alpha in (1.0, 2.0, 1.0):
        params = (await flow.get("m"))["params"]
        await flow.put("m", params={**params, "alpha": alpha})
        assert (await flow.run("m"))[0] == "completed"
        assert flow.data("m").alpha == alpha


async def test_unchanged_node_is_served_from_cache(make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge")
    await flow.run("m")
    path = (await flow.get("m"))["payload"]["node_data"]
    written = os.stat(path).st_mtime_ns
    assert (await flow.run("m"))[0] == "completed"
    assert os.stat(path).st_mtime_ns == written

    os.remove(path)  # a cache entry without its artifact must not count as a hit
    assert (await flow.run("m"))[0] == "completed"
    assert flow.data("m").alpha == 1.0


async def test_a_run_says_which_results_it_reused(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"))

    async def reused(*changed):
        args = await flow.start(*changed)
        await flow.execute(args)
        run = (await flow.c.get(f"/api/v1/workflows/runs/{args['run_id']}", headers=flow.h)).json()
        names = {v: k for k, v in flow.ids.items()}
        return {names[s["node_id"]]: s["reused"] for s in run["steps"]}

    assert await reused() == {"load": False, "split": False}
    assert await reused("load", "split") == {"load": True, "split": True}
    await flow.put("split", params={"test_size": 0.5, "random_state": 42})
    assert await reused("split") == {"split": False}  # the loader is not run at all


async def test_clearing_runs_keeps_saved_versions_and_can_keep_the_good_runs(make_flow, user_b):
    flow = await make_flow()
    await flow.add("m", "ridge")
    await flow.add("bad", "model_fitter")  # nothing connected: it fails
    await flow.run()
    await flow.run("m")
    base = f"/api/v1/workflows/{flow.pid}/{flow.wid}"
    saved = await flow.c.post(f"{base}/snapshots?label=keep", headers=flow.h)
    assert saved.status_code in (200, 201), saved.text

    async def statuses():
        return [r["status"] for r in (await flow.c.get(f"{base}/runs", headers=flow.h)).json()]

    assert await statuses() == ["completed", "completed_with_errors"]
    other = await flow.c.delete(f"{base}/runs", headers=user_b["headers"])
    assert other.status_code == 404  # not their workflow
    r = await flow.c.delete(f"{base}/runs?only=with_errors", headers=flow.h)
    assert r.json() == {"deleted": 1} and await statuses() == ["completed"]
    r = await flow.c.delete(f"{base}/runs", headers=flow.h)
    assert r.json() == {"deleted": 1} and await statuses() == []
    versions = (await flow.c.get(f"{base}/snapshots", headers=flow.h)).json()
    assert [v["label"] for v in versions] == ["keep"]


async def test_a_node_missing_inputs_says_what_to_connect(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("fit", "model_fitter")
    await flow.add("score", "evaluator")
    await flow.wire(("load", "0:0", "fit", "X"), ("fit", "0:0", "score", "Model"))
    status, steps = await flow.run()
    assert steps["fit"] == ("failed", "Connect Model and y before running it")
    assert steps["score"][0] == "skipped"


def test_the_inputs_still_needed_follow_the_editor():
    from app.engine.connections import missing_inputs

    assert missing_inputs("model_fitter", {}, {}) == ["Model", "X", "y"]
    assert missing_inputs("model_fitter", {"Model": "a:0:0", "X": "b:0:0", "y": "b:0:1"}, {}) == []
    assert (
        missing_inputs("model_fitter", {"X": "b:0:0", "y": "b:0:1"}, {"model_path": "m.pkl"}) == []
    )
    assert missing_inputs("model_compiler", {"nn_model": "a:0:0"}, {}) == []  # an older name
    # These take part of their inputs, or explain the problem themselves.
    assert missing_inputs("node_saver", {}, {}) == missing_inputs("joiner", {"1": "a"}, {}) == []
    assert missing_inputs("dense_layer", {}, {}) == missing_inputs("data_loader", {}, {}) == []


async def test_identical_nodes_each_get_an_artifact(make_flow):
    flow = await make_flow()
    await flow.add("a", "lasso")
    await flow.add("b", "lasso")
    await flow.run()
    assert type(flow.data("a")).__name__ == type(flow.data("b")).__name__ == "Lasso"


async def test_edited_dataset_file_is_reloaded(make_flow):
    from app.core.config import settings

    path = os.path.join(settings.FILE_STORAGE_PATH, "edited.csv")
    os.makedirs(settings.FILE_STORAGE_PATH, exist_ok=True)
    with open(path, "w") as f:
        f.write("a,y\n1,0\n2,1\n")
    flow = await make_flow()
    await flow.add("d", "data_loader", params={"dataset_path": path})
    await flow.run()
    with open(path, "a") as f:
        f.write("3,0\n")
    await flow.run("d")
    assert flow.data("d")["0:0"].shape == (3, 1)


async def test_failure_skips_dependents_even_with_old_artifacts(make_flow):
    flow = await _pipeline(await make_flow())
    assert (await flow.run())[0] == "completed"

    await flow.put("load", params={"dataset_name": "nope"})
    status, steps = await flow.run("load", "model")
    assert status == "completed_with_errors"
    assert steps["load"][0] == "failed"
    assert steps["model"][0] == "completed"  # independent branch is unaffected
    for key in ("split", "fit", "eval"):
        assert steps[key][0] == "skipped"
    assert steps["split"][1] == "Skipped: upstream did not complete: My data"

    # Running only a dependent must not silently use the old upstream artifact.
    status, steps = await flow.run("split")
    assert (steps["load"][0], steps["split"][0]) == ("failed", "skipped")

    # An empty run picks failed + skipped nodes up again.
    await flow.put("load", params={"dataset_name": "iris"})
    status, steps = await flow.run()
    assert status == "completed", steps
    assert set(steps) == {"load", "split", "fit", "eval"}


async def test_in_ports_alone_define_the_order(make_flow):
    flow = await make_flow()
    await flow.add("split", "train_test_splitter")
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"), out_ports=False)
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_split_honours_params_and_keeps_rows_aligned(make_flow):
    from sklearn.datasets import load_iris

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter", params={"test_size": 0.5, "random_state": None})
    await flow.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"))
    status, steps = await flow.run()
    assert status == "completed", steps
    out = flow.data("split")
    assert len(out["0:0"]) == len(out["0:2"]) == 75

    labels: dict = {}
    for row, label in zip(*load_iris(return_X_y=True)):
        labels.setdefault(tuple(row), set()).add(label)
    assert all(y in labels[tuple(x)] for x, y in zip(out["0:0"], out["0:2"]))


async def test_params_do_not_leak_between_nodes(make_flow):
    flow = await make_flow()
    await flow.add("a", "svc", params={"C": 77.0, "probability": True})
    await flow.add("s", "standard_scaler", params={"with_mean": False})
    await flow.run()
    await flow.add("b", "svc")
    await flow.run()
    assert flow.data("a").probability is True
    assert flow.data("b").probability is False

    from app.engine.configs.defaults import MODELS, PREPROCESSORS

    assert MODELS["svc"]["params"] == {"C": 1.0, "kernel": "rbf"}
    assert PREPROCESSORS["standard_scaler"]["params"] == {"with_mean": True, "with_std": True}


@pytest.mark.parametrize("compile_port", ["model", "nn_model"])
async def test_neural_network_trains(make_flow, compile_port):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("d1", "dense_layer", params={"units": 8})
    await flow.add("d2", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 1})
    await flow.add("eval", "evaluator")
    await flow.wire(
        ("input", "0:0", "d1", "layer"),
        ("d1", "0:0", "d2", "layer"),
        ("d2", "0:0", "net", "layer"),
        ("net", "0:0", "compile", compile_port),
        ("compile", "0:0", "fit", "model"),
        ("load", "0:0", "fit", "X"),
        ("load", "0:1", "fit", "y"),
        ("fit", "0:0", "eval", "Model"),
        ("load", "0:0", "eval", "X"),
        ("load", "0:1", "eval", "y"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    assert 0 <= flow.data("eval") <= 1


async def test_network_must_start_with_an_input_layer(make_flow):
    flow = await make_flow()
    await flow.add("d", "dense_layer")
    await flow.add("net", "sequential_model")
    await flow.wire(("d", "0:0", "net", "layer"))
    _, steps = await flow.run()
    assert steps["net"][0] == "failed"
    assert "Input layer" in steps["net"][1]


async def test_convolutional_network_builds(make_flow):
    flow = await make_flow()
    await flow.add("input", "input_layer", params={"shape": [8, 8, 1]})
    chain = ["conv2d_layer", "maxpool2d_layer", "flatten_layer", "dropout_layer", "dense_layer"]
    previous, edges = "input", []
    for name in chain:
        await flow.add(name, name, params={"units": 16} if name == "dense_layer" else {})
        edges.append((previous, "0:0", name, "layer"))
        previous = name
    await flow.add("net", "sequential_model")
    await flow.wire(*edges, (previous, "0:0", "net", "layer"))
    status, steps = await flow.run()
    assert status == "completed", steps["net"]
    assert flow.data("net").output_shape == (None, 16)
