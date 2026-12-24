"""Connections of the wrong kind, kinds of saved results, and results lost from the disk."""

import os

import pytest

from app.core import catalog


def test_every_port_has_a_known_kind():
    kinds = {"data", "model", "fitted_model", "preprocessor", "fitted_preprocessor", "layer"}
    kinds |= {"network", "node", "any"}
    for item in catalog.components():
        for side in ("inputs", "outputs"):
            for port in (p for g in item[side] or [] for p in g["ports"]):
                assert port["type"] in kinds, (item["name"], port)
                assert ("accepts" in port) == (side == "inputs")


async def _with_data(flow):
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("ridge", "ridge")
    await flow.add("imputer", "simple_imputer", displayed_name="My imputer")


@pytest.mark.parametrize(
    "source, node_name, key, data, message",
    [
        ("imputer", "model_fitter", "Model", ("X", "y"),
         "'My node' needs a model, but 'My imputer' gives a preprocessor"),
        ("ridge", "predictor", "Fitted Model", ("X",),
         "'My node' needs a trained model, but 'Ridge Regression' gives an untrained model"),
        ("ridge", "fit_transform_preprocessor", "Fitted Preprocessor", ("Data",),
         "'My node' needs a preprocessor, but 'Ridge Regression' gives an untrained model"),
        ("imputer", "preprocessor_transformer", "Fitted Preprocessor", ("Data",),
         "'My node' needs a fitted preprocessor, but 'My imputer' gives a preprocessor"),
        ("load", "model_fitter", "Model", ("X", "y"),
         "'My node' needs a model, but 'Data Loader' gives data"),
        ("ridge", "nn_fitter", "model", ("X", "y"),
         "'My node' needs a neural network, but 'Ridge Regression' gives an untrained model"),
    ],
)  # fmt: skip
async def test_a_connection_of_the_wrong_kind_is_named(
    make_flow, source, node_name, key, data, message
):
    flow = await make_flow()
    await _with_data(flow)
    await flow.add("n", node_name, displayed_name="My node")
    data_ports = {"X": "X", "y": "y", "Data": "X"}
    given = {"imputer": "preprocessor", "ridge": "model", "load": "X"}[source]
    await flow.wire(
        (source, given, "n", key),
        *(("load", data_ports[k], "n", k) for k in data),
    )
    _, steps = await flow.run()
    assert steps["n"] == ("failed", message)


async def test_a_preprocessor_that_learns_nothing_needs_no_fitting(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("norm", "normalizer")
    await flow.add("t", "preprocessor_transformer")
    await flow.wire(
        ("norm", "preprocessor", "t", "Fitted Preprocessor"), ("load", "X", "t", "Data")
    )
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_a_loaded_node_is_what_was_saved(make_flow):
    flow = await make_flow()
    await _with_data(flow)
    await flow.add("fit", "model_fitter")
    await flow.add("save", "node_saver", params={"file_name": "trained"})
    await flow.add("save2", "node_saver", params={"file_name": "imputer"})
    await flow.wire(
        ("ridge", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
        ("fit", "fitted_model", "save", "Result"),
        ("imputer", "preprocessor", "save2", "Result"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    listed = await flow.c.get(f"/api/v1/nodes/saved?project_id={flow.pid}", headers=flow.h)
    saved = {s["name"]: s for s in listed.json()}
    kinds = {name: s["port_type"] for name, s in saved.items()}
    assert kinds == {"trained": "fitted_model", "imputer": "preprocessor"}

    for name in saved:
        await flow.add(name, "node_loader", params={"saved_id": saved[name]["id"]})
        await flow.add(f"predict_{name}", "predictor")
        await flow.wire(
            (name, "result", f"predict_{name}", "Fitted Model"),
            ("load", "X", f"predict_{name}", "X"),
        )
    _, steps = await flow.run()
    assert steps["predict_trained"][0] == "completed", steps
    assert steps["predict_imputer"][0] == "failed"
    assert "gives a preprocessor" in steps["predict_imputer"][1]


@pytest.mark.parametrize("only_the_last", [False, True])
async def test_a_result_deleted_from_the_disk_is_made_again(make_flow, only_the_last):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))
    assert (await flow.run())[0] == "completed"
    os.remove((await flow.get("load"))["payload"]["node_data"])
    status, steps = await flow.run(*(["split"] if only_the_last else []))
    assert status == "completed" and set(steps) == {"load", "split"}


async def test_a_damaged_result_names_its_node(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"}, displayed_name="Flowers")
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))
    await flow.run("load")
    with open((await flow.get("load"))["payload"]["node_data"], "w") as f:
        f.write("Error: something")
    await flow.put("split", params={"test_size": 0.5})  # or its own result would be reused
    _, steps = await flow.run("split")
    assert steps["split"] == (
        "failed", "Flowers: its saved result cannot be read. Run that node again",
    )  # fmt: skip
