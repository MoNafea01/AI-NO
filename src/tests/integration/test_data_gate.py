"""NaN and infinite values: refused by training and prediction."""

import os

import pytest

ROWS = ["1,2,0", ",3,1", "3,4,0", "4,5,1", "5,6,0", "6,7,1"]


@pytest.fixture
def dataset():
    from app.core.config import settings

    os.makedirs(settings.FILE_STORAGE_PATH, exist_ok=True)

    def write(name, rows=ROWS):
        path = os.path.join(settings.FILE_STORAGE_PATH, name)
        with open(path, "w") as f:
            f.write("a,b,y\n" + "\n".join(rows) + "\n")
        return path

    return write


async def test_training_and_prediction_refuse_missing_values(make_flow, dataset):
    flow = await make_flow()
    await flow.add("bad", "data_loader", params={"dataset_path": dataset("gate_bad.csv")})
    await flow.add("good", "data_loader", params={"dataset_path": dataset("gate_ok.csv", ROWS[2:])})
    await flow.add("m", "ridge")
    await flow.add("fit_bad", "model_fitter")
    await flow.add("fit", "model_fitter")
    await flow.add("predict", "predictor")
    await flow.add("score", "evaluator", params={"metric": "mse"})
    await flow.wire(
        ("m", "0:0", "fit_bad", "Model"),
        ("bad", "0:0", "fit_bad", "X"),
        ("bad", "0:1", "fit_bad", "y"),
        ("m", "0:0", "fit", "Model"),
        ("good", "0:0", "fit", "X"),
        ("good", "0:1", "fit", "y"),
        ("fit", "0:0", "predict", "Fitted Model"),
        ("bad", "0:0", "predict", "X"),
        ("fit", "0:0", "score", "Model"),
        ("bad", "0:0", "score", "X"),
        ("bad", "0:1", "score", "y"),
    )
    _, steps = await flow.run()
    assert steps["fit"][0] == "completed", steps
    for key in ("fit_bad", "predict", "score"):
        assert steps[key][0] == "failed"
        assert "X has 1 missing value (NaN)" in steps[key][1]
        assert "Simple Imputer" in steps[key][1]


async def test_networks_refuse_missing_values(make_flow, dataset):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_path": dataset("gate_nn.csv")})
    await flow.add("input", "input_layer", params={"shape": [2]})
    await flow.add("d", "dense_layer", params={"units": 2, "activation": "softmax"})
    await flow.add("net", "sequential_model")
    await flow.add("compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"})
    await flow.add("fit", "nn_fitter", params={"epochs": 1})
    await flow.wire(
        ("input", "0:0", "d", "layer"),
        ("d", "0:0", "net", "layer"),
        ("net", "0:0", "compile", "model"),
        ("compile", "0:0", "fit", "model"),
        ("load", "0:0", "fit", "X"),
        ("load", "0:1", "fit", "y"),
    )
    _, steps = await flow.run()
    assert steps["fit"][0] == "failed" and "Simple Imputer" in steps["fit"][1]


async def test_a_forest_trains_and_predicts_with_missing_values(make_flow, dataset):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_path": dataset("gate_forest.csv")})
    await flow.add("m", "random_forest_classifier")
    await flow.add("fit", "model_fitter")
    await flow.add("predict", "predictor")
    await flow.wire(
        ("m", "0:0", "fit", "Model"),
        ("load", "0:0", "fit", "X"),
        ("load", "0:1", "fit", "y"),
        ("fit", "0:0", "predict", "Fitted Model"),
        ("load", "0:0", "predict", "X"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
