"""Inference flows: their nodes, what they refuse, and what they use of a training."""

import pytest

from app.engine.exceptions import ValidationError
from app.engine.other.inference import as_table

from .flow import Flow

COLUMNS = [{"name": n, "type": "number"} for n in ("sepal l", "sepal w", "petal l", "petal w")]
SETOSA = [5.1, 3.5, 1.4, 0.2]


@pytest.fixture
def make_inference(client, user_a, make_flow, monkeypatch):
    from server.tasks import execute_workflow

    async def make():
        monkeypatch.setattr(execute_workflow, "apply_async", lambda *a, **kw: None)
        made = await client.post(
            "/api/v1/inference/", json={"name": "Iris"}, headers=user_a["headers"]
        )
        assert made.status_code == 201, made.text
        pid = made.json()["id"]
        h = user_a["headers"]
        [canvas] = (await client.get(f"/api/v1/workflows/{pid}/", headers=h)).json()
        flow = Flow(client, h, pid, canvas["id"])
        nodes = (await client.get(f"/api/v1/nodes/?project_id={pid}", headers=h)).json()
        flow.ids = {n["node_name"].removeprefix("inference_"): n["id"] for n in nodes}
        return flow

    return make


async def _train(flow):
    """Iris, scaled and classified. Returns the saved scaler and model."""
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("scaler", "standard_scaler")
    await flow.add("scale", "fit_transform_preprocessor")
    await flow.add("svc", "svc")
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("load", "X", "scale", "Data"),
        ("svc", "model", "fit", "Model"),
        ("scale", "transformed_data", "fit", "X"),
        ("load", "y", "fit", "y"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    return (
        await _save(flow, "scale", "fitted_preprocessor", "scaler"),
        await _save(flow, "fit", "fitted_model", "model"),
    )


async def _save(flow, key, port, name):
    place = {"level": "workflow", "project_id": flow.pid, "workflow_id": flow.wid}
    r = await flow.c.post(
        "/api/v1/nodes/saved",
        json={"node": f"{flow.ids[key]}:{port}", "name": name, **place},
        headers=flow.h,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _build(flow, scaler, model):
    await flow.put("request", params={"columns": COLUMNS, "sample": SETOSA})
    await flow.add("scaler", "inference_trained", params={"saved_id": scaler})
    await flow.add("model", "inference_trained", params={"saved_id": model})
    await flow.add("scale", "preprocessor_transformer")
    await flow.add("predict", "predictor")
    await flow.wire(
        ("request", "rows", "scale", "Data"),
        ("scaler", "result", "scale", "Fitted Preprocessor"),
        ("scale", "transformed_data", "predict", "X"),
        ("model", "result", "predict", "Fitted Model"),
        ("predict", "predictions", "response", "Value"),
    )


async def test_a_flow_answers_its_sample_row_as_the_training_would(make_flow, make_inference):
    training, flow = await make_flow(), await make_inference()
    await _build(flow, *await _train(training))

    status, steps = await flow.run()
    assert status == "completed", steps
    assert list(flow.data("response")) == [0]

    await flow.put("request", params={"columns": COLUMNS, "sample": [6.7, 3.0, 5.2, 2.3]})
    status, steps = await flow.run()
    assert status == "completed", steps
    assert list(flow.data("response")) == [2]
    shown = (await flow.result("request"))["outputs"][0]
    assert shown["port"] == "rows"


async def test_only_nodes_that_cannot_learn(client, user_a, make_flow, make_inference):
    training, flow = await make_flow(), await make_inference()
    components = (await client.get("/api/v1/components/", headers=user_a["headers"])).json()
    allowed = {c["name"] for c in components if c["in_inference"]}
    ends = {"inference_request", "inference_response"}
    assert allowed == ends | {
        "inference_trained", "preprocessor_transformer", "predictor", "feature_extractor",
    }  # fmt: skip

    async def refusal(where, name):
        r = await client.post(
            f"/api/v1/nodes/?project_id={where.pid}&workflow_id={where.wid}",
            json={"node_name": name},
            headers=where.h,
        )
        return None if r.status_code == 201 else r.json()["detail"]

    for c in components:
        name = c["name"]
        if name in ends:
            assert "only one" in await refusal(flow, name)
        elif name in allowed:
            assert await refusal(flow, name) is None
        else:
            assert "cannot be used in an inference flow" in await refusal(flow, name), name
        if name.startswith("inference_"):
            assert "only be used in an inference flow" in await refusal(training, name)


async def test_ways_around_the_rule(client, user_a, make_flow, make_inference):
    """A subflow, an import and another canvas would bring other nodes in."""
    h, training, flow = user_a["headers"], await make_flow(), await make_inference()
    subflow = (await client.post("/api/v1/subflows/", json={"name": "S"}, headers=h)).json()["id"]
    here = f"project_id={flow.pid}&workflow_id={flow.wid}"
    r = await client.post(f"/api/v1/subflows/{subflow}/use?{here}", json={}, headers=h)
    assert r.status_code == 400 and "subflow cannot be used in an inference" in r.json()["detail"]
    body = {"name": "x", "node_ids": [flow.ids["request"]]}
    r = await client.post(f"/api/v1/subflows/from-nodes?{here}", json=body, headers=h)
    assert r.status_code == 400, r.text

    await training.add("load", "data_loader")
    r = await client.post("/api/v1/io/export-project", json={"project_id": training.pid}, headers=h)
    design = r.json()
    r = await client.post(
        "/api/v1/io/import-project", json={"data": design, "project_id": flow.pid}, headers=h
    )
    assert r.status_code == 400, r.text
    design["nodes"][0]["node_name"] = "inference_request"
    r = await client.post("/api/v1/io/import-project", json={"data": design}, headers=h)
    assert r.status_code == 400 and "only be used in an inference" in r.json()["detail"]

    for path in (f"{flow.pid}/", f"{flow.pid}/{flow.wid}/clone"):
        r = await client.post(f"/api/v1/workflows/{path}", json={"name": "2"}, headers=h)
        assert r.status_code == 400, path


async def test_it_is_listed_apart_and_is_its_owners(client, user_a, user_b, make_inference):
    flow = await make_inference()

    async def ids(path, who):
        return [p["id"] for p in (await client.get(f"/api/v1/{path}/", headers=who)).json()]

    assert await ids("inference", user_a["headers"]) == [flow.pid]
    assert await ids("inference", user_b["headers"]) == []
    assert await ids("projects", user_a["headers"]) == []
    assert await ids("subflows", user_a["headers"]) == []
    r = await client.get(f"/api/v1/projects/{flow.pid}", headers=user_a["headers"])
    assert r.json()["kind"] == "inference"


async def test_it_is_not_synced(db_client, user_a, make_flow, make_inference):
    from app.services.projects.store import designs

    training, _ = await make_flow(), await make_inference()
    owner = (await training.c.get(f"/api/v1/projects/{training.pid}", headers=training.h)).json()
    assert owner["kind"] == "project"
    from app.db.sql.models.project import Project

    async with db_client() as session:
        user_id = (await session.get(Project, training.pid)).user_id
    assert list(await designs(db_client, user_id)) == [training.pid]


async def test_trained_offers_only_what_was_trained(
    client, user_a, user_b, make_flow, make_inference
):
    training, flow = await make_flow(), await make_inference()
    scaler, model = await _train(training)
    data = await _save(training, "load", "X", "rows")
    untrained = await _save(training, "svc", "model", "untrained")

    offered = (await client.get("/api/v1/inference/trained", headers=user_a["headers"])).json()
    assert {o["id"]: o["port_type"] for o in offered} == {
        scaler: "fitted_preprocessor",
        model: "fitted_model",
    }
    assert all(o["project"] for o in offered)
    r = await client.get("/api/v1/inference/trained", headers=user_b["headers"])
    assert r.json() == []

    await flow.add("none", "inference_trained")
    await flow.add("data", "inference_trained", params={"saved_id": data})
    await flow.add("untrained", "inference_trained", params={"saved_id": untrained})
    _, steps = await flow.run()
    assert "Choose a trained model" in steps["none"][1]
    for key in ("data", "untrained"):
        assert "is not a trained model" in steps[key][1], steps[key]


async def test_the_wrong_kind_of_trained_thing(make_flow, make_inference):
    training, flow = await make_flow(), await make_inference()
    scaler, model = await _train(training)
    await _build(flow, model, scaler)  # the other way round
    _, steps = await flow.run()
    assert "needs a fitted preprocessor" in steps["scale"][1]


async def test_deleting_the_training_leaves_the_flow_working(client, make_flow, make_inference):
    training, flow = await make_flow(), await make_inference()
    scaler, model = await _train(training)
    unused = await _save(training, "fit", "fitted_model", "unused")
    await _build(flow, scaler, model)
    assert (
        await client.delete(f"/api/v1/projects/{training.pid}", headers=training.h)
    ).status_code == 200

    offered = (await client.get("/api/v1/inference/trained", headers=flow.h)).json()
    assert {o["id"] for o in offered} == {scaler, model} and unused not in offered
    assert {o["project"] for o in offered} == {None}
    status, steps = await flow.run()
    assert status == "completed", steps


@pytest.mark.parametrize(
    "params, problem",
    [
        ({}, "Add the columns"),
        ({"columns": COLUMNS}, "Fill in the sample row"),
        ({"columns": COLUMNS, "sample": [None] * 4}, "Fill in the sample row"),
        ({"columns": COLUMNS, "sample": [1, 2]}, "needs 4 values"),
        ({"columns": COLUMNS, "sample": [1, "x", 3, 4]}, "sepal w must be a number"),
        ({"columns": COLUMNS[:1] * 2, "sample": [1, 2]}, "Two columns are called sepal l"),
        ({"columns": [{"name": " ", "type": "number"}], "sample": [1]}, "needs a name"),
    ],
)
async def test_what_is_wrong_with_a_request(make_inference, params, problem):
    flow = await make_inference()
    await flow.put("request", params=params)
    _, steps = await flow.run()
    assert problem in steps["request"][1]


def test_rows_become_the_table_a_data_loader_gives():
    kinds = [{"name": "age", "type": "number"}, {"name": "city", "type": "text"}]
    table = as_table(kinds, [[30, "Cairo"], [None, None]])
    assert table.shape == (2, 2) and table.dtype == object
    assert table[0].tolist() == [30.0, "Cairo"]
    assert table[1][0] != table[1][0] and table[1][1] is None
    assert as_table(kinds[:1], [[1], [2]]).dtype == float
    for bad in (True, "1", float("inf"), 10**400):
        with pytest.raises(ValidationError, match="Row 2: age must be a number"):
            as_table(kinds[:1], [[1], [bad]])
    with pytest.raises(ValidationError, match="city must be text"):
        as_table(kinds, [[1, 5]])
