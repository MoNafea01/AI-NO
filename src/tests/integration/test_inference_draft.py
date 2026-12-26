"""Making an inference flow from a training workflow."""

import numpy as np
import pytest

from app.db.sql.models.node import Node
from app.engine.repositories.db import get_sync_session

from .flow import Flow


def _here(flow, tail=""):
    return f"/api/v1/inference/from-training{tail}?project_id={flow.pid}&workflow_id={flow.wid}"


async def _preview(flow, key):
    body = {"node_id": flow.ids[key]}
    return await flow.c.post(_here(flow, "/preview"), json=body, headers=flow.h)


async def _open(flow, pid) -> Flow:
    """An inference flow, with its nodes by what they are called."""
    [canvas] = (await flow.c.get(f"/api/v1/workflows/{pid}/", headers=flow.h)).json()
    made = type(flow)(flow.c, flow.h, pid, canvas["id"])  # it runs where the training did
    nodes = (await flow.c.get(f"/api/v1/nodes/?project_id={pid}", headers=flow.h)).json()
    made.ids = {n["gui_meta"]["displayed_name"]: n["id"] for n in nodes}
    assert len(made.ids) == len(nodes), "two nodes have one name"
    return made


async def _create(flow, key, name="Answers") -> Flow:
    body = {"node_id": flow.ids[key], "name": name}
    r = await flow.c.post(_here(flow), json=body, headers=flow.h)
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "inference"
    return await _open(flow, r.json()["id"])


async def _answers(made, rows):
    """What the flow gives for some rows, one after the other."""
    params = (await made.get("Request"))["params"]
    given = []
    for row in rows:
        await made.put("Request", params={**params, "sample": [float(v) for v in row]})
        status, steps = await made.run()
        assert status == "completed", steps
        given.append(np.ravel(made.data("Response")).tolist())
    return given


async def _iris(flow, *, whole=False, net=False, separate=False, test_size=0.2):
    """Iris split, scaled and trained; ``whole`` scales before the split."""
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add(
        "split", "train_test_splitter", params={"test_size": test_size, "random_state": 1}
    )
    await flow.add("scaler", "standard_scaler")
    wires = [("load", "y", "split", "y")]
    if separate:  # fitted in one node, used in another
        await flow.add("scale", "preprocessor_fitter")
        await flow.add("scale_train", "preprocessor_transformer")
        train = ("scale_train", "transformed_data")
        wires += [("scale", "fitted_preprocessor", "scale_train", "Fitted Preprocessor")]
        wires += [("split", "x_train", "scale_train", "Data")]
    else:
        await flow.add("scale", "fit_transform_preprocessor")
        train = ("scale", "transformed_data")
    wires += [("scaler", "preprocessor", "scale", "Fitted Preprocessor")]
    if whole:
        wires += [("load", "X", "scale", "Data"), ("scale", "transformed_data", "split", "X")]
        train, test = ("split", "x_train"), ("split", "x_test")
    else:
        await flow.add("scale_test", "preprocessor_transformer")
        test = ("scale_test", "transformed_data")
        wires += [
            ("load", "X", "split", "X"),
            ("split", "x_train", "scale", "Data"),
            ("scale", "fitted_preprocessor", "scale_test", "Fitted Preprocessor"),
            ("split", "x_test", "scale_test", "Data"),
        ]
    if net:
        await flow.add("in", "input_layer", params={"shape": [4]})
        await flow.add("dense", "dense_layer", params={"units": 3, "activation": "softmax"})
        await flow.add("net", "sequential_model")
        await flow.add(
            "compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"}
        )
        await flow.add("fit", "nn_fitter", params={"epochs": 2})
        wires += [
            ("in", "layer", "dense", "layer"),
            ("dense", "layer", "net", "layer"),
            ("net", "model", "compile", "model"),
            ("compile", "compiled_model", "fit", "model"),
        ]
    else:
        await flow.add("svc", "svc")
        await flow.add("fit", "model_fitter")
        wires += [("svc", "model", "fit", "Model")]
    await flow.add("predict", "predictor")
    wires += [
        (*train, "fit", "X"),
        ("split", "y_train", "fit", "y"),
        ("fit", "fitted_model", "predict", "Fitted Model"),
        (*test, "predict", "X"),
    ]
    await flow.wire(*wires)
    status, steps = await flow.run()
    assert status == "completed", steps


def _raw_test_rows(flow):
    from sklearn.datasets import load_iris

    iris = load_iris().data
    fitted = flow.data("scale")["0:0"] if isinstance(flow.data("scale"), dict) else None
    fitted = fitted or flow.data("scale")
    from app.engine.repositories.execution import EnginePersistence

    node = next(n for n in ("scale_test", "split") if n in flow.ids)
    port = "transformed_data" if node == "scale_test" else "x_test"
    seen = np.asarray(EnginePersistence.load_output(f"{flow.ids[node]}:{port}", flow.pid))
    scaled = np.asarray(fitted.transform(iris))
    return [iris[np.abs(scaled - row).sum(1).argmin()] for row in seen]


@pytest.mark.parametrize("start", ["predict", "fit"])
@pytest.mark.parametrize(
    "made_with",
    [{}, {"whole": True}, {"separate": True}, {"net": True}, {"net": True, "whole": True}],
    ids=lambda how: "-".join(how) or "plain",
)
async def test_it_answers_raw_rows_as_the_training_did(make_flow, made_with, start):
    flow = await make_flow()
    await _iris(flow, **made_with)
    made = await _create(flow, start)

    name = "Neural network" if made_with.get("net") else "SVC"
    transform = "Data Transformer"
    assert set(made.ids) == {
        "Request", "Response", "Standard Scaler", name, transform, "Model Predictor",
    }  # fmt: skip
    params = (await made.get("Request"))["params"]
    assert [c["name"] for c in params["columns"]][0] == "sepal length (cm)"
    assert params["sample"] == [5.1, 3.5, 1.4, 0.2]

    want = np.asarray(flow.data("predict"))
    rows = _raw_test_rows(flow)
    given = await _answers(made, rows[:3])
    np.testing.assert_allclose(given, [np.ravel(w) for w in want[:3]], atol=1e-4)


async def test_what_is_left_out(make_flow):
    flow = await make_flow()
    await _iris(flow)
    await flow.add("score", "evaluator")
    r = await _preview(flow, "predict")
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["steps"] == ["Data Transformer", "Model Predictor"]
    assert sorted(found["trained"]) == ["SVC", "Standard Scaler"]
    assert len(found["columns"]) == 4 and found["flows"] == []
    left = {n["name"]: n["reason"] for n in found["left_out"]}
    assert set(left) == {"Train Test Split", "Model Evaluator"}, left
    assert "splits" in left["Train Test Split"]
    assert "does not lead" in left["Model Evaluator"]
    assert not any(n["open"] for n in found["left_out"])

    # From the fitter: what uses its results in the training is in the draft, so not left out.
    found = (await _preview(flow, "fit")).json()
    assert found["steps"] == ["Data Transformer", "Model Predictor"]
    assert {n["name"] for n in found["left_out"]} == set(left)


async def test_the_training_must_be_up_to_date(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    await flow.put("svc", params={"C": 5.0})
    for tail in ("/preview", ""):
        body = {"node_id": flow.ids["predict"], "name": "x"}
        r = await client.post(_here(flow, tail), json=body, headers=flow.h)
        assert r.status_code == 400 and "SVC has changed or has not run" in r.json()["detail"]
    assert (await client.get("/api/v1/inference/", headers=flow.h)).json() == []

    r = await _preview(flow, "load")
    assert r.status_code == 400 and "Choose a Model Predictor" in r.json()["detail"]
    await flow.add("alone", "predictor")
    r = await _preview(flow, "alone")
    assert r.status_code == 400 and "Connect Fitted Model" in r.json()["detail"]


async def test_a_node_that_no_request_can_pass(make_flow, monkeypatch):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("svc", "svc")
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("load", "X", "fit", "X"), ("load", "y", "fit", "y"), ("svc", "model", "fit", "Model")
    )
    await flow.run()
    await flow.add("join", "joiner")
    await flow.add("cut", "splitter")
    await flow.add("predict", "predictor")
    await flow.wire(
        ("load", "X", "join", "1"),
        ("load", "X", "join", "2"),
        ("join", "data", "cut", "data"),
        ("cut", "data_1", "predict", "X"),
        ("fit", "fitted_model", "predict", "Fitted Model"),
    )
    found = (await _preview(flow, "predict")).json()
    assert found["columns"] == []
    [gap] = [n for n in found["left_out"] if n["open"]]
    assert "Model Predictor is not connected to the Request" in gap["reason"]
    made = await _create(flow, "predict")
    assert set((await made.get("Model Predictor"))["in_ports"]) == {"Fitted Model"}
    assert (await made.get("Request"))["params"] == {}


async def test_a_table_with_text_and_gaps(client, make_flow):
    from app.services.inference import draft

    flow = await make_flow()
    table = np.array([["Cairo", None, 1], ["Giza", 2.5, 2]], dtype=object)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(draft.EnginePersistence, "load_output", lambda ref, pid: table)
        m.setattr(draft, "columns_of", lambda ref, pid: ["city", "size", "n"])
        found = draft.request_of(flow.pid, "x:X")
        assert [c["type"] for c in found["columns"]] == ["text", "number", "number"]
        assert found["sample"] == ["Giza", 2.5, 2]  # the first row without a gap
        m.setattr(draft, "columns_of", lambda ref, pid: ["a", "a", "b"])
        assert draft.request_of(flow.pid, "x:X")["columns"][2]["name"] == "column 3"
        m.setattr(draft.EnginePersistence, "load_output", lambda ref, pid: np.zeros((2, 8, 8, 3)))
        params = draft.request_of(flow.pid, "x:X")
        assert params["columns"] == [{"name": "image", "type": "image", "shape": [8, 8, 3]}]
        for wrong in (np.zeros((2, 8, 8)), np.full((2, 8, 8, 3), 2.0), np.zeros((2, 8, 8, 5))):
            m.setattr(draft.EnginePersistence, "load_output", lambda ref, pid: wrong)
            with pytest.raises(Exception, match="shape|from 0 to 1|only take"):
                draft.request_of(flow.pid, "x:X")


async def test_a_new_training_updates_the_flow_made_before(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "predict")
    other = await _create(flow, "predict", "Other")
    await made.put("Request", displayed_name="My request")
    old = {n: (await made.get(n))["params"]["saved_id"] for n in ("SVC", "Standard Scaler")}
    # The other flow uses a copy of the first one, which must then not change under it.
    await other.put("SVC", params={"saved_id": old["SVC"]})
    status, steps = await made.run()
    assert status == "completed", steps

    await flow.put("svc", params={**(await flow.get("svc"))["params"], "C": 7.0})
    status, steps = await flow.run()
    assert status == "completed", steps
    r = await _preview(flow, "predict")
    assert r.status_code == 200, r.text
    found = r.json()["flows"]
    assert {f["name"]: f["missing"] for f in found} == {"Answers": [], "Other": ["SVC"]}
    body = {"node_id": flow.ids["predict"], "flow_id": made.pid}
    r = await client.put(_here(flow), json=body, headers=flow.h)
    assert r.status_code == 200, r.text

    new = {n: (await made.get(n))["params"]["saved_id"] for n in old}
    assert new["Standard Scaler"] == old["Standard Scaler"] and new["SVC"] != old["SVC"]
    assert (await made.get("SVC"))["status"] == "pending"
    assert (await made.get("Request"))["gui_meta"]["displayed_name"] == "My request"
    for one, wanted in ((made, 7.0), (other, 1.0)):
        status, steps = await one.run()
        assert status == "completed", steps
        assert one.data("SVC").C == wanted

    r = await client.put(_here(flow), json={**body, "flow_id": flow.pid}, headers=flow.h)
    assert r.status_code == 404


async def test_the_flow_outlives_the_training_and_takes_its_copies_along(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "fit")
    offered = (await client.get("/api/v1/inference/trained", headers=flow.h)).json()
    assert {t["project"] for t in offered} == {"Answers"} and len(offered) == 2
    await client.delete(f"/api/v1/projects/{flow.pid}", headers=flow.h)
    status, steps = await made.run()
    assert status == "completed", steps
    await client.delete(f"/api/v1/projects/{made.pid}", headers=flow.h)
    assert (await client.get("/api/v1/inference/trained", headers=flow.h)).json() == []


async def test_what_was_trained_says_who_uses_it_and_can_be_deleted(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "fit")
    offered = (await client.get("/api/v1/inference/trained", headers=flow.h)).json()
    assert [[u["project_id"] for u in t["used_in"]] for t in offered] == [[made.pid]] * 2
    gone = offered[0]["id"]
    r = await client.delete(f"/api/v1/nodes/saved/{gone}", headers=flow.h)
    assert r.status_code == 200, r.text
    left = (await client.get("/api/v1/inference/trained", headers=flow.h)).json()
    assert [t["id"] for t in left] == [offered[1]["id"]]


async def test_nothing_stays_if_it_cannot_be_made(client, make_flow, monkeypatch):
    from app.services.inference import draft

    flow = await make_flow()
    await _iris(flow)

    def broken(*args):
        raise draft.ValidationError(["no room"])

    monkeypatch.setattr(draft, "drawn", broken)
    body = {"node_id": flow.ids["predict"], "name": "x"}
    r = await client.post(_here(flow), json=body, headers=flow.h)
    assert r.status_code == 400, r.text
    assert (await client.get("/api/v1/inference/", headers=flow.h)).json() == []
    assert (await client.get("/api/v1/inference/trained", headers=flow.h)).json() == []


async def test_only_the_owner_and_only_from_a_project(client, user_b, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "predict")
    body = {"node_id": flow.ids["predict"], "name": "x", "flow_id": made.pid}
    for method, tail in (("post", "/preview"), ("post", ""), ("put", "")):
        r = await client.request(method, _here(flow, tail), json=body, headers=user_b["headers"])
        assert r.status_code == 404, (method, tail)
        r = await client.request(method, _here(made, tail), json=body, headers=flow.h)
        assert r.status_code == 400, (method, tail)


async def test_names_of_the_classes_follow_the_training(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "predict")
    iris = {"0": "setosa", "1": "versicolor", "2": "virginica"}
    assert (await made.get("Response"))["params"]["names"] == iris
    await made.put("Response", params={"names": {**iris, "1": "", "2": "My flower"}})
    body = {"node_id": flow.ids["predict"], "flow_id": made.pid}

    async def updated():
        r = await client.put(_here(flow), json=body, headers=flow.h)
        assert r.status_code == 200, r.text
        return (await made.get("Response"))["params"]["names"]

    assert await updated() == {**iris, "2": "My flower"}

    # The numbers now stand for something else.
    from app.engine.columns import class_names_of

    def loaded(message, classes=None):
        with get_sync_session() as session:
            node = session.get(Node, flow.ids["load"])
            node.payload = {**node.payload, "message": message, "classes": classes}
            session.commit()

    loaded("30 images: 0 = blue, sea, 1 = versicolor, 2 = red (2 could not be read)")
    assert class_names_of(f"{flow.ids['split']}:y_train", flow.pid) == [
        "blue, sea", "versicolor", "red",
    ]  # fmt: skip
    assert await updated() == {"0": "blue, sea", "1": "versicolor", "2": "red"}
    loaded("data loaded: my.csv")
    assert await updated() == {"0": "blue, sea", "1": "versicolor", "2": "red"}
    assert class_names_of(f"{flow.ids['scale']}:transformed_data", flow.pid) is None


async def test_the_request_follows_the_columns_of_the_training(client, make_flow):
    flow = await make_flow()
    await _iris(flow)
    made = await _create(flow, "predict")
    params = (await made.get("Request"))["params"]
    mine = [{**c, "name": f"my {i}"} for i, c in enumerate(params["columns"])]
    await made.put("Request", params={**params, "columns": mine})
    body = {"node_id": flow.ids["predict"], "flow_id": made.pid}

    async def updated():
        r = await client.put(_here(flow), json=body, headers=flow.h)
        assert r.status_code == 200, r.text
        return (await made.get("Request"))["params"]

    # The names are the user's own while the columns are the same.
    assert await updated() == {**params, "columns": mine}

    await flow.put("load", params={"dataset_name": "digits"})
    status, steps = await flow.run()
    assert status == "completed", steps
    params = await updated()
    assert len(params["columns"]) == len(params["sample"]) == 64
    status, steps = await made.run()
    assert status == "completed", steps
