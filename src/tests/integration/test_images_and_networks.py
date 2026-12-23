"""Image datasets, where networks are trained, and networks combined with classic models."""

import asyncio
import io
import zipfile

import numpy as np
from PIL import Image

from app.core.storage import uploads_dir


def _images_zip(per_class=12) -> bytes:
    """Three classes that differ in colour, with some noise."""
    rng = np.random.default_rng(0)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for channel, label in enumerate(("red", "green", "blue")):
            for i in range(per_class):
                pixels = rng.integers(0, 120, (20, 20, 3), dtype=np.uint8)
                pixels[..., channel] += 120
                content = io.BytesIO()
                Image.fromarray(pixels).save(content, "PNG")
                archive.writestr(f"{label}/{i}.png", content.getvalue())
    return buffer.getvalue()


async def _with_images(client, flow, **params):
    response = await client.post(
        f"/api/v1/files/?project_id={flow.pid}",
        files={"file": ("shots.zip", _images_zip(), "application/zip")},
        headers=flow.h,
    )
    assert response.status_code == 201, response.text
    await flow.add(
        "load", "data_loader", params={"dataset_path": "shots.zip", "image_size": 16, **params}
    )


async def _network(flow):
    """conv → pool → flatten → dense → dense, trained on the loaded images."""
    layers = [
        ("input", "input_layer", {"shape": [16, 16, 3]}),
        ("conv", "conv2d_layer", {"filters": 8}),
        ("norm", "batchnorm_layer", {}),
        ("pool", "maxpool2d_layer", {}),
        ("flat", "flatten_layer", {}),
        ("hidden", "dense_layer", {"units": 10}),
        ("out", "dense_layer", {"units": 3, "activation": "softmax"}),
    ]
    for key, name, params in layers:
        await flow.add(key, name, params=params)
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 15, "batch_size": 8})
    keys = [key for key, *_ in layers] + ["net"]
    return [(a, "layer", b, "layer") for a, b in zip(keys, keys[1:])] + [
        ("net", "model", "compile", "model"),
        ("compile", "compiled_model", "fit", "model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    ]


async def test_hybrid_of_a_network_and_a_support_vector_classifier(client, make_flow):
    flow = await make_flow()
    await _with_images(client, flow)
    edges = await _network(flow)
    await flow.add("features", "feature_extractor")
    await flow.add("wide", "feature_extractor", params={"layer": "flatten"})
    await flow.add("svc", "svc")
    await flow.add("fit svc", "model_fitter")
    await flow.add("eval", "evaluator")
    await flow.add("eval net", "evaluator")
    await flow.wire(
        *edges,
        ("fit", "fitted_model", "features", "Fitted Model"),
        ("load", "X", "features", "X"),
        ("fit", "fitted_model", "wide", "Fitted Model"),
        ("fit", "X", "wide", "X"),
        ("svc", "model", "fit svc", "Model"),
        ("features", "features", "fit svc", "X"),
        ("load", "y", "fit svc", "y"),
        ("fit svc", "fitted_model", "eval", "Model"),
        ("features", "features", "eval", "X"),
        ("load", "y", "eval", "y"),
        ("fit", "fitted_model", "eval net", "Model"),
        ("load", "X", "eval net", "X"),
        ("load", "y", "eval net", "y"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    assert flow.data("features").shape == (36, 10)
    assert flow.data("wide").shape == (36, 7 * 7 * 8)
    assert flow.data("eval") > 0.9 and flow.data("eval net") > 0.9

    loaded = await flow.result("load")
    assert loaded["message"] == "36 images: 0 = blue, 1 = green, 2 = red"
    assert loaded["outputs"][0]["shape"] == [36, 16, 16, 3]
    trained = (await flow.result("fit"))["outputs"][0]
    assert trained["kind"] == "network" and trained["parameters"] > 0
    assert [x["class"] for x in trained["layers"]][:2] == ["Conv2D", "BatchNormalization"]
    assert trained["training"]["device"] == "CPU"
    assert len(trained["training"]["epochs"]) == 15
    assert trained["training"]["rows"] == 29  # a fifth is kept aside


async def test_classic_models_and_scalers_accept_images(client, make_flow):
    flow = await make_flow()
    await _with_images(client, flow, images_per_class=10)
    for key, name in [
        ("svc", "svc"),
        ("fit", "model_fitter"),
        ("predict", "predictor"),
        ("eval", "evaluator"),
        ("scaler", "standard_scaler"),
        ("scale", "fit_transform_preprocessor"),
    ]:
        await flow.add(key, name)
    await flow.wire(
        ("svc", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
        ("fit", "fitted_model", "predict", "Fitted Model"),
        ("load", "X", "predict", "X"),
        ("fit", "fitted_model", "eval", "Model"),
        ("load", "X", "eval", "X"),
        ("load", "y", "eval", "y"),
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("load", "X", "scale", "Data"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    assert flow.data("eval") > 0.9 and len(flow.data("predict")) == 30
    assert flow.data("scale")["0:1"].shape == (30, 16 * 16 * 3)


async def test_a_broken_zip_is_explained(client, make_flow):
    flow = await make_flow()
    await client.post(
        f"/api/v1/files/?project_id={flow.pid}",
        files={"file": ("bad.zip", b"not a zip", "application/zip")},
        headers=flow.h,
    )
    await flow.add("load", "data_loader", params={"dataset_path": "bad.zip"})
    _, steps = await flow.run()
    assert steps["load"][0] == "failed" and "zip" in steps["load"][1].lower()


async def test_files_in_a_zip_cannot_leave_their_folder(client, make_flow):
    """Archives are read in memory, so a name like ../../x is only a name."""
    import os

    flow = await make_flow()
    picture = io.BytesIO()
    Image.new("RGB", (8, 8)).save(picture, "PNG")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../evil/a.png", picture.getvalue())
    await client.post(
        f"/api/v1/files/?project_id={flow.pid}",
        files={"file": ("slip.zip", buffer.getvalue(), "application/zip")},
        headers=flow.h,
    )
    await flow.add("load", "data_loader", params={"dataset_path": "slip.zip", "image_size": 8})
    assert (await flow.run())[0] == "completed"
    assert os.listdir(uploads_dir(flow.pid)) == ["slip.zip"]


async def test_a_result_that_cannot_be_read_is_explained(make_flow, monkeypatch):
    import app.engine.repositories.execution as execution

    flow = await make_flow()
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("d", "dense_layer")
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler")
    await flow.wire(
        ("input", "layer", "d", "layer"),
        ("d", "layer", "net", "layer"),
        ("net", "model", "compile", "model"),
    )
    assert (await flow.run())[0] == "completed"

    def damaged(path):
        raise EOFError

    monkeypatch.setattr(execution.joblib, "load", damaged)
    await flow.put(
        "compile", params={"loss": "mean_squared_error", "optimizer": "sgd", "metrics": ["mse"]}
    )
    _, steps = await flow.run("compile")
    assert steps["compile"][0] == "failed"
    assert "cannot be read. Run that node again" in steps["compile"][1]


async def test_the_server_tells_what_its_worker_can_use(app, client, user_a, monkeypatch):
    from server import compute

    async def told():
        r = await client.get("/api/v1/compute/", headers=user_a["headers"])
        synced = await client.get("/api/v1/sync/projects", headers=user_a["headers"])
        assert r.json() == synced.json()["compute"]
        return r.json()

    assert (await client.get("/api/v1/compute/")).status_code == 401
    assert "not started" in (await told())["reason"]
    # The worker starts, and later again with a GPU.
    for found in ({"gpu": None, "reason": "No driver"}, {"gpu": "Some GPU", "reason": None}):
        monkeypatch.setattr(compute, "gpu_of_this_computer", lambda found=found: found)
        await asyncio.to_thread(compute.record_gpu)
        assert await told() == found

    monkeypatch.setattr(compute.settings, "ALLOW_RUNS", False)
    assert (await told())["gpu"] is None


async def test_a_computer_tells_its_own_gpu(monkeypatch):
    from app.api.v1.endpoints import compute

    found = {"gpu": "Some GPU", "reason": None}
    monkeypatch.setattr(compute, "gpu_of_this_computer", lambda: found)
    assert (await compute.gpu_of_runs()).model_dump() == found


def test_the_worker_tries_again_until_the_tables_are_there(monkeypatch):
    from server import compute

    tries = []

    def record():
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("no such table")

    monkeypatch.setattr(compute, "record_gpu", record)
    compute._keep_trying(tries=5, wait=0)
    assert len(tries) == 3


async def test_one_setting_says_what_all_networks_run_on(client, user_b, make_flow, monkeypatch):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    url, look = "/api/v1/compute/device", "/api/v1/preferences/"
    flow = await make_flow()

    async def choose(device):
        r = await client.put(url, json={"device": device}, headers=flow.h)
        assert r.is_success, r.text

    assert (await client.get(url, headers=flow.h)).json() == {"device": "auto"}
    await choose("gpu")
    # The look is kept in the same place, and neither replaces the other.
    body = {"appearance": {"theme": "metro"}, "updated_at": "2026-12-20T10:00:00Z"}
    assert (await client.put(look, json=body, headers=flow.h)).is_success
    assert (await client.get(url, headers=flow.h)).json() == {"device": "gpu"}
    assert (await client.get(url, headers=user_b["headers"])).json() == {"device": "auto"}
    r = await client.put(url, json={"device": "tpu"}, headers=flow.h)
    assert r.status_code == 422
    assert (await client.get(url)).status_code == 401

    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("input", "input_layer", params={"shape": [4]})
    await flow.add("out", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 1})
    await flow.wire(
        ("input", "layer", "out", "layer"),
        ("out", "layer", "net", "layer"),
        ("net", "model", "compile", "model"),
        ("compile", "compiled_model", "fit", "model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    )
    _, steps = await flow.run()
    assert steps["fit"][0] == "failed" and "in the settings" in steps["fit"][1]
    await choose("cpu")
    status, steps = await flow.run()
    assert status == "completed", steps
    # Another choice does not make the result old.
    await choose("auto")
    _, steps = await flow.run()
    assert "fit" not in steps
    assert (await client.get(look, headers=flow.h)).json()["appearance"] == {"theme": "metro"}
