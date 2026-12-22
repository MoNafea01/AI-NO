"""Every palette entry must work with the defaults the catalog advertises."""

import json
from pathlib import Path

import numpy as np
import pytest

CATALOG = json.loads(
    (Path(__file__).parents[2] / "app" / "core" / "components.json").read_text(encoding="utf-8")
)
ENTRIES = {c["name"]: c for items in CATALOG.values() for c in items}


def _defaults(name):
    return {p["name"]: p["default"] for p in ENTRIES[name].get("parameters") or []}


_PARAM_TYPES = {
    "int": int,
    "float": (int, float),
    "bool": bool,
    "str": str,
    "path": str,
    "path_file": str,
    "path_folder": str,
    "tuple": list,
    "list_int": list,
    "list_str": list,
}


def test_every_node_is_described_completely():
    """components.json is the only description of a node, so nothing may be missing."""
    from app.services.node_service import NODE_CLASS_REGISTRY

    ids = [c["component_id"] for c in ENTRIES.values()]
    assert len(set(ids)) == len(ids), "two nodes share a component_id"
    assert sum(len(items) for items in CATALOG.values()) == len(ENTRIES), "a name is used twice"
    for name, entry in ENTRIES.items():
        assert name == name.strip() and name, entry
        assert entry["type"] in NODE_CLASS_REGISTRY, f"{name}: no engine class"
        for field in ("display_name", "description", "family", "task"):
            assert isinstance(entry.get(field), str) and entry[field].strip(), f"{name}: {field}"
        for side in ("inputs", "outputs"):
            types = {}
            for group in entry[side] or []:
                keys = [port["key"] for port in group["ports"]]
                assert len(set(keys)) == len(keys), (
                    f"{name}: a key is used twice in {group['name']}"
                )
                for port in group["ports"]:
                    assert port["key"] == port["key"].strip() and port["key"], f"{name}: {port}"
                    assert port["name"].strip(), f"{name}: {port}"
                    assert types.setdefault(port["key"], port["type"]) == port["type"], (
                        f"{name}: {port['key']} has two types"
                    )
        for param in entry.get("parameters") or []:
            where = f"{name}.{param.get('name')}"
            assert param["name"] == param["name"].strip() and param["name"], where
            assert param["type"] in _PARAM_TYPES, f"{where}: unknown type {param['type']!r}"
            assert "default" in param, f"{where}: no default"
            assert isinstance(param.get("advanced", False), bool), f"{where}: advanced"
            default = param["default"]
            if default is not None:
                assert isinstance(default, _PARAM_TYPES[param["type"]]), f"{where}: {default!r}"
                if param["type"] == "int":
                    assert not isinstance(default, bool), where
            choices = param.get("choices")
            if choices and default is not None:
                values = default if isinstance(default, list) else [default]
                assert set(values) <= set(choices), f"{where}: default is not a choice"


def test_the_engine_reads_every_node_from_the_catalog():
    from app.engine.configs.registry import NODE_REGISTRY

    assert set(NODE_REGISTRY) == set(ENTRIES)
    for name, entry in ENTRIES.items():
        registered = NODE_REGISTRY[name]
        assert registered["node_type"] == entry["type"]
        assert (registered["category"], registered["task"]) == (entry["family"], entry["task"])
        assert registered["defaults"] == _defaults(name)


async def test_every_model_fits_with_catalog_defaults(make_flow):
    flow = await make_flow()
    names = [c["name"] for c in CATALOG["Models"]]
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    for name in names:
        await flow.add(name, name, params=_defaults(name))
        await flow.add(f"fit {name}", "model_fitter")
    edges = []
    for name in names:
        fit = f"fit {name}"
        edges += [
            (name, "model", fit, "Model"),
            ("load", "X", fit, "X"),
            ("load", "y", fit, "y"),
        ]
    await flow.wire(*edges)
    status, steps = await flow.run()
    assert status == "completed", {k: v for k, v in steps.items() if v[0] != "completed"}


async def test_every_preprocessor_runs_with_catalog_defaults(make_flow):
    flow = await make_flow()
    names = [c["name"] for c in CATALOG["Preprocessors"]]
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    edges = []
    for name in names:
        await flow.add(name, name, params=_defaults(name))
        await flow.add(f"fit {name}", "fit_transform_preprocessor")
        port = "y" if name.startswith("label_") else "X"
        edges += [
            (name, "preprocessor", f"fit {name}", "Fitted Preprocessor"),
            ("load", port, f"fit {name}", "Data"),
        ]
    await flow.wire(*edges)
    status, steps = await flow.run()
    assert status == "completed", {k: v for k, v in steps.items() if v[0] != "completed"}


async def test_list_params_are_accepted_for_ranges(make_flow):
    """JSON has no tuples, but scikit-learn insists on them for these."""
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("mm", "minmax_scaler", params={"feature_range": [-1, 1]})
    await flow.add("fit", "fit_transform_preprocessor")
    await flow.wire(
        ("mm", "preprocessor", "fit", "Fitted Preprocessor"), ("load", "X", "fit", "Data")
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    assert flow.data("fit")["0:1"].min() == -1


@pytest.mark.parametrize("name", ["make_regression", "make_classification"])
async def test_generated_datasets_load(make_flow, name):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": name})
    status, steps = await flow.run()
    assert status == "completed", steps
    features, y = flow.data("load")["0:0"], flow.data("load")["0:1"]
    assert len(features) == len(y) == 100


async def test_a_seed_reaches_the_data_and_the_model(make_flow):
    flow = await make_flow()
    for seed in (1, 2):
        await flow.add(f"load {seed}", "data_loader",
                       params={"dataset_name": "make_classification", "random_state": seed})  # fmt: skip
    await flow.add("forest", "random_forest_classifier", params={"random_state": 5})
    await flow.add("fit", "model_fitter")
    await flow.wire(("forest", "model", "fit", "Model"), ("load 1", "X", "fit", "X"),
                    ("load 1", "y", "fit", "y"))  # fmt: skip
    status, steps = await flow.run()
    assert status == "completed", steps
    assert not (flow.data("load 1")["0:0"] == flow.data("load 2")["0:0"]).all()
    assert flow.data("fit").random_state == 5


@pytest.mark.parametrize("dataset", ["iris", "make_classification"])
async def test_classification_metrics(make_flow, dataset):
    flow = await make_flow()
    metrics = ["accuracy", "f1", "precision", "recall", "log_loss"]
    await flow.add("load", "data_loader", params={"dataset_name": dataset})
    await flow.add("model", "logistic_regression", params={"max_iter": 500})
    await flow.add("fit", "model_fitter")
    edges = [
        ("model", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    ]
    for metric in metrics:
        await flow.add(metric, "evaluator", params={"metric": metric})
        edges += [
            ("fit", "fitted_model", metric, "Model"),
            ("load", "X", metric, "X"),
            ("load", "y", metric, "y"),
        ]
    await flow.wire(*edges)
    status, steps = await flow.run()
    assert status == "completed", steps
    assert all(0.8 < flow.data(m) <= 1 for m in metrics[:-1])

    from sklearn.metrics import log_loss

    features, y = flow.data("load")["0:0"], flow.data("load")["0:1"]
    expected = log_loss(y, flow.data("fit").predict_proba(features))
    assert flow.data("log_loss") == pytest.approx(expected, abs=1e-3)


def test_metric_inputs_for_network_outputs():
    from app.engine.model.evaluator import compute_metric

    y = np.array([0, 1, 1, 0])
    sigmoid = np.array([[0.1], [0.9], [0.8], [0.4]], dtype="float32")
    assert compute_metric("accuracy", y, sigmoid) == 1
    assert compute_metric("f1", y, sigmoid) == 1
    assert 0 < compute_metric("log_loss", y, sigmoid) < 1

    softmax = np.array([[0.7, 0.2, 0.1], [0.1, 0.8, 0.1], [0.1, 0.1, 0.8]])
    assert compute_metric("recall", np.array([0, 1, 2]), softmax) == 1
    # A class missing from this split must not break log loss.
    assert compute_metric("log_loss", np.array([0, 1, 1]), softmax) > 0
    # Two classes that are not 0/1 have no implied "positive" one.
    assert compute_metric("f1", np.array(["a", "b"]), np.array(["a", "b"])) == 1
