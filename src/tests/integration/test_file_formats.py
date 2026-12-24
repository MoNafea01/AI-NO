"""What the user saves gets the format of its kind, with the names of a table's columns."""

import io
import zipfile

import joblib
import numpy as np
import pandas as pd
import torch

NODES = "/api/v1/nodes"


async def _saved(flow):
    r = await flow.c.get(f"{NODES}/saved", params={"project_id": flow.pid}, headers=flow.h)
    return {s["name"]: s for s in r.json()}


async def _download(flow, item):
    r = await flow.c.get(f"{NODES}/saved/{item['id']}/download", headers=flow.h)
    assert r.status_code == 200, r.text
    assert f".{item['format']}" in r.headers["content-disposition"]
    return io.BytesIO(r.content)


async def test_tables_keep_their_column_names(make_flow, tmp_path):
    from app.engine.configs.const_ import SAVING_DIR

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("scaler", "standard_scaler")
    await flow.add("scale", "fit_transform_preprocessor")
    await flow.add("onehot", "onehot_encoder")
    await flow.add("encode", "fit_transform_preprocessor")
    for key in ("scaled", "labels", "encoded"):
        await flow.add(key, "node_saver", params={"file_name": key})
    await flow.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("split", "x_train", "scale", "Data"),
        ("scale", "transformed_data", "scaled", "Result"),
        ("split", "y_test", "labels", "Result"),
        ("onehot", "preprocessor", "encode", "Fitted Preprocessor"),
        ("split", "x_test", "encode", "Data"),
        ("encode", "transformed_data", "encoded", "Result"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    saved = await _saved(flow)
    assert (saved["scaled"]["format"], saved["scaled"]["path"]) == ("csv", "saved/scaled.csv")
    table = pd.read_csv(await _download(flow, saved["scaled"]))
    assert list(table.columns)[0] == "sepal length (cm)" and len(table) == 105
    assert list(pd.read_csv(await _download(flow, saved["labels"])).columns) == ["target"]
    assert saved["encoded"]["format"] in ("csv", "npz")
    folder = f"{SAVING_DIR}/_saved"
    import os

    assert not [f for f in os.listdir(folder) if f.startswith(".")]  # made only to be sent

    # Loaded again it is exactly what was saved, and still knows its names.
    await flow.add("back", "node_loader", params={"saved_id": saved["scaled"]["id"]})
    await flow.add("again", "node_saver", params={"file_name": "again"})
    await flow.wire(("back", "result", "again", "Result"))
    status, steps = await flow.run()
    assert status == "completed", steps
    again = pd.read_csv(await _download(flow, (await _saved(flow))["again"]))
    pd.testing.assert_frame_equal(again, table)
    r = (await flow.get("back"))["payload"]
    assert "columns" not in r


async def test_a_network_is_saved_as_pth_and_replaces_what_the_saver_had(make_flow):
    import os

    from app.engine.configs.const_ import SAVING_DIR

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("out", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("save", "node_saver", params={"file_name": "mine.joblib"})
    await flow.wire(
        ("input", "layer", "out", "layer"),
        ("out", "layer", "net", "layer"),
        ("net", "model", "save", "Result"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    first = (await _saved(flow))["mine"]
    assert (first["format"], first["path"], first["port_type"]) == (
        "pth",
        "saved/mine.pth",
        "network",
    )
    content = torch.load(await _download(flow, first), weights_only=True)
    assert content["input_shape"] == [4]

    await flow.add("back", "node_loader", params={"saved_id": first["id"]})
    status, steps = await flow.run()
    assert status == "completed", steps
    x = np.ones((2, 4))
    np.testing.assert_array_equal(flow.data("back").predict(x), flow.data("net").predict(x))

    # The saver is connected to a table now: one entry, one file, another format.
    await flow.put("save", in_ports={"Result": f"{flow.ids['load']}:X"})
    status, steps = await flow.run()
    assert status == "completed", steps
    second = (await _saved(flow))["mine"]
    assert second["id"] == first["id"] and second["format"] == "csv"
    mine = [f for f in os.listdir(f"{SAVING_DIR}/_saved") if f.startswith(first["id"])]
    assert mine == [f"{first['id']}.joblib"]


async def test_a_loader_is_not_connected_where_its_file_does_not_fit(make_flow):
    flow = await make_flow()
    await flow.add("table", "node_loader", params={"node_path": "C:\\x\\table.csv"})
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("predict", "predictor")
    await flow.wire(("table", "result", "predict", "Fitted Model"), ("load", "X", "predict", "X"))
    from app.db.sql.repositories.node import NodeRepository
    from app.engine.connections import wrong_inputs

    nodes = {n.id: n for n in NodeRepository.sync_get_by_workflow(flow.pid, flow.wid)}
    problem = wrong_inputs(nodes[flow.ids["predict"]], nodes, flow.pid)
    assert problem and problem.endswith("gives data")


async def test_a_result_is_downloaded_without_saving_it(make_flow, user_b):
    import os

    from app.engine.configs.const_ import SAVING_DIR

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("model", "ridge", params={"alpha": 3.0}, displayed_name="نموذج")
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))

    async def get(key, port="", headers=None):
        url = f"{NODES}/{flow.ids[key]}/download"
        return await flow.c.get(url, params={"port": port}, headers=headers or flow.h)

    assert (await get("split", "x_test")).status_code == 400  # it has not run yet
    status, steps = await flow.run()
    assert status == "completed", steps
    r = await get("split", "x_test")
    assert r.status_code == 200 and r.headers["content-disposition"].rstrip('"').endswith(".csv")
    table = pd.read_csv(io.BytesIO(r.content))
    assert list(table.columns)[0] == "sepal length (cm)" and len(table) == 45
    r = await get("model", "model")
    assert joblib.load(io.BytesIO(r.content)).alpha == 3.0
    assert r.headers["content-disposition"].endswith(".joblib")
    assert (await get("model", "nothing")).status_code == 400
    assert (await get("model", "model", user_b["headers"])).status_code == 404

    r = await get("split", ["x_test", "y_test", "x_test"])
    assert r.status_code == 200 and r.headers["content-disposition"].rstrip('"').endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(r.content)) as together:
        assert together.namelist() == ["x_test.csv", "y_test.csv", "outputs.json"]
        assert together.read("x_test.csv") == (await get("split", "x_test")).content
    assert (await get("split", ["x_test", "nothing"])).status_code == 400
    folder = f"{SAVING_DIR}/_saved"
    assert not [f for f in os.listdir(folder) if f.startswith(".")]
    assert not await _saved(flow)


async def test_a_network_that_is_not_trained(make_flow, tmp_path, monkeypatch):
    """What a builder and a compiler give can be trained later, but gives no predictions."""
    from app.core.config import settings

    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("out", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 2})
    await flow.add("save", "node_saver", params={"file_name": "mine"})
    await flow.wire(
        ("input", "layer", "out", "layer"),
        ("out", "layer", "net", "layer"),
        ("net", "model", "compile", "model"),
        ("compile", "compiled_model", "fit", "model"),
        ("compile", "compiled_model", "save", "Result"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps

    saved = (await _saved(flow))["mine"]
    file = tmp_path / "mine.pth"
    file.write_bytes((await _download(flow, saved)).read())
    monkeypatch.setattr(type(settings), "is_local", True)
    await flow.add("back", "node_loader", params={"saved_id": saved["id"]})
    await flow.add("later", "nn_fitter", params={"epochs": 2})
    await flow.add("file", "node_loader", params={"node_path": str(file)})
    await flow.add("predict", "predictor")
    await flow.wire(
        ("back", "result", "later", "model"),
        ("load", "X", "later", "X"),
        ("load", "y", "later", "y"),
        ("file", "result", "predict", "Fitted Model"),
        ("load", "X", "predict", "X"),
    )
    _, steps = await flow.run()
    assert steps["later"][0] == "completed", steps
    x = np.ones((2, 4))
    trained = [flow.data(key) for key in ("fit", "later")]
    trained = [t["0:0"] if isinstance(t, dict) else t for t in trained]
    np.testing.assert_array_equal(trained[0].predict(x), trained[1].predict(x))
    assert steps["predict"][0] == "failed" and "not trained yet" in steps["predict"][1]
