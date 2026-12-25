"""Publishing an inference flow: what is refused, what it warns about, and what a version keeps."""

import os
import pickle

import numpy as np
import pytest

from app.core.storage import versions_dir
from app.db.sql.models.inference_version import InferenceVersion
from app.engine.exceptions import ValidationError
from app.engine.repositories.db import get_sync_session

from .test_inference import COLUMNS, SETOSA, _build, _save, _train, make_inference  # noqa: F401
from .test_inference_draft import _create, _iris, _raw_test_rows


async def _check(flow):
    r = await flow.c.get(f"/api/v1/inference/{flow.pid}/check", headers=flow.h)
    assert r.status_code == 200, r.text
    return r.json()


async def _publish(flow, **body):
    return await flow.c.post(f"/api/v1/inference/{flow.pid}/publish", json=body, headers=flow.h)


async def _versions(flow):
    return (await flow.c.get(f"/api/v1/inference/{flow.pid}/versions", headers=flow.h)).json()


def _opened(flow, number=1):
    from app.services.inference.versions import opened

    with get_sync_session() as session:
        found = session.query(InferenceVersion).filter_by(project_id=flow.pid, number=number)
        return opened(found.one())


@pytest.mark.parametrize("net", [False, True], ids=["svc", "network"])
async def test_a_version_answers_as_the_training_and_outlives_it(client, make_flow, net):
    training = await make_flow()
    await _iris(training, net=net)
    want = np.asarray(training.data("predict"))
    rows = [[float(v) for v in row] for row in _raw_test_rows(training)]
    flow = await _create(training, "predict")
    found = await _check(flow)
    assert found == {
        "next_version": 1,
        "changed": True,
        "problems": [],
        "warnings": [],
        "tried": None,
    }
    r = await _publish(flow, note=" first ")
    assert r.status_code == 201, r.text
    made = r.json()
    assert (made["number"], made["note"], len(made["columns"])) == (1, "first", 4)
    assert "Standard Scaler" in made["trained"]
    [listed] = (await client.get("/api/v1/inference/", headers=flow.h)).json()
    assert listed["version"] == 1

    # Neither the training, what was saved, nor the canvas is needed any more.
    await client.delete(f"/api/v1/projects/{training.pid}", headers=flow.h)
    for saved in (await client.get("/api/v1/inference/trained", headers=flow.h)).json():
        await client.delete(f"/api/v1/nodes/saved/{saved['id']}", headers=flow.h)
    await client.delete(f"/api/v1/nodes/{flow.ids['Model Predictor']}", headers=flow.h)
    np.testing.assert_allclose(_opened(flow).answer(rows), want, atol=1e-5)

    folder = versions_dir(flow.pid)
    assert os.path.isdir(folder)
    await client.delete(f"/api/v1/projects/{flow.pid}", headers=flow.h)
    assert not os.path.exists(folder)


async def test_it_must_be_whole(make_flow, make_inference):  # noqa: F811
    training, flow = await make_flow(), await make_inference()

    async def refused(*texts):
        problems = (await _check(flow))["problems"]
        for text in texts:
            assert any(text in p for p in problems), problems
        r = await _publish(flow, anyway=True)
        assert r.status_code == 400 and r.json()["detail"]["problems"] == problems

    await refused("Response has nothing connected to Answer")
    await _build(flow, *await _train(training))
    await flow.add("spare", "inference_trained")
    await refused("Trained is not used")
    await flow.c.delete(f"/api/v1/nodes/{flow.ids['spare']}", headers=flow.h)
    await flow.put("request", params={"columns": COLUMNS})
    await refused("Fill in the sample row")
    await flow.put("request", params={"columns": COLUMNS[:3], "sample": SETOSA[:3]})
    await refused("Data Transformer: ", "expecting 4 features")
    await flow.put("request", params={})
    await refused("Add the columns")
    await flow.put("request", params={"columns": COLUMNS, "sample": SETOSA})
    await flow.put("model", params={})
    await refused("Choose what Trained holds")
    await flow.wire(("scale", "transformed_data", "response", "Value"))
    await refused("Trained is not used", "Model Predictor is not used")
    await flow.c.delete(f"/api/v1/nodes/{flow.ids['request']}", headers=flow.h)
    await refused("Add a Request")
    assert await _versions(flow) == []


async def test_a_forgotten_scaler(make_flow, make_inference):  # noqa: F811
    training, flow = await make_flow(), await make_inference()
    scaler, model = await _train(training)
    await _build(flow, scaler, model)
    assert (await _check(flow))["warnings"] == []

    # Another scaler of the same kind, which was fitted on other data.
    other = await make_flow()
    await other.add("load", "data_loader", params={"dataset_name": "iris"})
    await other.add("split", "train_test_splitter", params={"test_size": 0.5, "random_state": 3})
    await other.add("scaler", "standard_scaler")
    await other.add("scale", "preprocessor_fitter")
    await other.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("split", "x_train", "scale", "Data"),
    )
    status, steps = await other.run()
    assert status == "completed", steps
    wrong = await _save(other, "scale", "fitted_preprocessor", "scaler")
    await flow.put("scaler", params={"saved_id": wrong})
    [warning] = (await _check(flow))["warnings"]
    assert warning.endswith("trained on data from Standard Scaler, but this flow uses another one")

    for key in ("scale", "scaler"):
        await flow.c.delete(f"/api/v1/nodes/{flow.ids[key]}", headers=flow.h)
    await flow.wire(
        ("request", "rows", "predict", "X"), ("model", "result", "predict", "Fitted Model")
    )
    found = await _check(flow)
    assert found["problems"] == []
    assert found["warnings"] == [
        "Trained was trained on data from Standard Scaler, but this flow does not use it"
    ]
    r = await _publish(flow)
    assert r.status_code == 409 and r.json()["detail"]["warnings"] == found["warnings"]
    assert await _versions(flow) == []
    assert (await _publish(flow, anyway=True)).status_code == 201


async def test_a_preprocessor_the_training_did_not_have(make_flow, make_inference):  # noqa: F811
    training, flow = await make_flow(), await make_inference()
    await training.add("load", "data_loader", params={"dataset_name": "iris"})
    await training.add("scaler", "standard_scaler")
    await training.add("scale", "preprocessor_fitter")
    await training.add("svc", "svc")
    await training.add("fit", "model_fitter")
    await training.add("join", "joiner")
    await training.wire(
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("load", "X", "scale", "Data"),
        ("svc", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
    )
    status, steps = await training.run("load", "scaler", "svc")
    assert steps["fit"][0] == steps["scale"][0] == "completed", steps
    scaler = await _save(training, "scale", "fitted_preprocessor", "scaler")
    model = await _save(training, "fit", "fitted_model", "model")
    await _build(flow, scaler, model)
    [warning] = (await _check(flow))["warnings"]
    assert "which the training did not" in warning


async def test_a_model_of_unknown_origin_is_said_so(make_flow, make_inference):  # noqa: F811
    from app.db.sql.models.saved_node import SavedNode

    training, flow = await make_flow(), await make_inference()
    scaler, model = await _train(training)
    await _build(flow, scaler, model)
    with get_sync_session() as session:  # as those saved before this was kept
        session.query(SavedNode).filter_by(id=model).update({"trained_on": None})
        session.commit()
    [warning] = (await _check(flow))["warnings"]
    assert "does not know all that was done" in warning


async def test_versions_go_on_from_the_last(client, make_flow):
    training = await make_flow()
    await _iris(training)
    flow = await _create(training, "predict")
    assert (await _publish(flow)).status_code == 201
    r = await _publish(flow)
    assert r.status_code == 400 and "since version 1" in r.json()["detail"]["message"]
    await flow.put("SVC", location_x=5, displayed_name="Mine")
    assert not (await _check(flow))["changed"]

    # A new training in the same place: the same saved result, with something else in it.
    svc = (await training.get("svc"))["params"]
    await training.put("svc", params={**svc, "C": 0.01})
    await training.run()
    body = {"node_id": training.ids["predict"], "flow_id": flow.pid}
    here = f"project_id={training.pid}&workflow_id={training.wid}"
    r = await client.put(f"/api/v1/inference/from-training?{here}", json=body, headers=flow.h)
    assert r.status_code == 200, r.text
    assert await _check(flow) == {
        "next_version": 2, "changed": True, "problems": [], "warnings": [],
        "tried": None,
    }  # fmt: skip
    assert (await _publish(flow)).json()["number"] == 2
    assert [_opened(flow, n).steps[-1][2].C for n in (1, 2)] == [1.0, 0.01]

    at = f"/api/v1/inference/{flow.pid}/versions"
    folder = versions_dir(flow.pid)
    assert len(os.listdir(folder)) == 2
    assert (await client.delete(f"{at}/2", headers=flow.h)).status_code == 200
    assert (await client.delete(f"{at}/2", headers=flow.h)).status_code == 404
    assert len(os.listdir(folder)) == 1
    assert (await _check(flow))["next_version"] == 3
    assert [v["number"] for v in await _versions(flow)] == [1]


async def test_examples_are_not_tried_again_right_after(make_flow, monkeypatch, tmp_path):
    from app.services.inference import examples, publish

    training = await make_flow()
    await _iris(training)
    flow = await _create(training, "predict")
    names = [c["name"] for c in (await flow.get("Request"))["params"]["columns"]]
    rows = [",".join(map(str, row)) for row in _raw_test_rows(training)[:12]]

    def add(some):
        content = "\n".join([",".join([*names, "kind"]), *(f"{row},0" for row in some)])
        (tmp_path / "a.csv").write_text(content)
        publish.add_examples(flow.pid, str(tmp_path / "a.csv"), ".csv", "")

    add(rows[:10])
    judge, tries = examples.judge, []
    monkeypatch.setattr(examples, "judge", lambda *a: tries.append(1) or judge(*a))
    shown = (await _check(flow))["tried"]["now"]
    r = await _publish(flow, anyway=True)
    assert r.status_code == 201 and r.json()["score"] == shown and len(tries) == 1

    publish.try_examples(flow.pid)  # the version it is compared with keeps its answers
    assert len(tries) == 2
    add(rows[10:])
    tries.clear()  # adding them tries them too
    assert publish.try_examples(flow.pid)["now"]["total"] == shown["total"] + 2
    assert len(tries) == 2


async def test_every_version_is_tried_with_the_examples_of_now(make_flow, monkeypatch, tmp_path):
    from app.services.inference import examples, publish

    training = await make_flow()
    await _iris(training)
    flow = await _create(training, "predict")
    names = [c["name"] for c in (await flow.get("Request"))["params"]["columns"]]
    rows = [",".join(map(str, row)) for row in _raw_test_rows(training)[:12]]

    def add(some, answer=0):
        content = "\n".join([",".join([*names, "kind"]), *(f"{row},{answer}" for row in some)])
        (tmp_path / "a.csv").write_text(content)
        publish.add_examples(flow.pid, str(tmp_path / "a.csv"), ".csv", "")

    async def post(tail):
        return await flow.c.post(f"/api/v1/inference/{flow.pid}/versions/{tail}", headers=flow.h)

    await _publish(flow)
    [version] = await _versions(flow)
    assert (version["score"], version["problem"], version["untried"]) == (None, None, False)
    add(rows[:10])
    [version] = await _versions(flow)
    assert version["score"] is None and version["untried"]

    judge, tried = examples.judge, []
    monkeypatch.setattr(
        examples, "judge", lambda a, mine: tried.append(len(mine)) or judge(a, mine)
    )
    r = await post("1/try")
    assert r.status_code == 200, r.text
    score = r.json()["score"]
    assert score["total"] == 10 and not r.json()["untried"] and [r.json()] == await _versions(flow)
    add(rows[10:])
    tried.clear()
    assert (await _versions(flow))[0]["untried"]
    assert (await post("1/try")).json()["score"]["total"] == 12
    assert (await post("1/try")).json()["score"]["total"] == 12 and tried == [2]

    # Deleting one needs no trying at all.
    examples.delete(flow.pid, examples.of_flow(flow.pid)[-1].id)
    [version] = await _versions(flow)
    assert version["score"]["total"] == 11 and not version["untried"]

    def broken(*_):
        raise ValidationError(["It cannot"])

    add(rows[11:])
    monkeypatch.setattr(examples, "judge", broken)
    shown = (await post("1/try")).json()
    assert (shown["score"], shown["problem"], shown["untried"]) == (None, "It cannot", False)
    assert (await post("9/try")).status_code == 404


async def test_going_back_to_a_version(make_flow):
    training = await make_flow()
    await _iris(training)
    flow = await _create(training, "predict")
    assert (await _publish(flow, anyway=True)).status_code == 201
    first = {n["id"]: n for n in await _nodes(flow)}
    here = f"/api/v1/inference/from-training?project_id={training.pid}&workflow_id={training.wid}"
    body = {"node_id": training.ids["predict"], "flow_id": flow.pid}

    async def offered():
        url = f"/api/v1/inference/trained?flow_id={flow.pid}"
        return (await flow.c.get(url, headers=flow.h)).json()

    async def post(tail):
        return await flow.c.post(f"/api/v1/inference/{flow.pid}/versions/{tail}", headers=flow.h)

    assert all(t["id"] and t["versions"] == [1] and t["here"] for t in await offered())
    kept = len(await offered())
    # Another training takes the place of the results, which are then only left in the version.
    await training.put("split", params={"test_size": 0.9, "random_state": 1})
    await training.run()
    assert (await flow.c.put(here, json=body, headers=flow.h)).status_code == 200
    now = await offered()
    assert [bool(t["id"]) for t in now] == [True] * kept + [False] * kept
    assert [t["versions"] for t in now] == [[]] * kept + [[1]] * kept
    assert {t["name"] for t in now[:kept]} == {t["name"] for t in now[kept:]}
    assert (await _publish(flow, anyway=True)).json()["number"] == 2
    second = {n["id"]: n["params"].get("saved_id") for n in await _nodes(flow)}

    # One of them for a node, which is copied once.
    model = next(t for t in now if t["port_type"] == "fitted_model" and not t["id"])
    r = await post(f"1/trained/{model['node']}")
    assert r.status_code == 200, r.text
    assert (await post(f"1/trained/{model['node']}")).json() == r.json()
    assert (await post(f"1/trained/{flow.ids['Request']}")).status_code == 404

    r = await post("1/open")
    assert r.status_code == 200, r.text
    drawn = {n["id"]: n for n in await _nodes(flow)}
    assert drawn.keys() == first.keys()
    for node_id, node in drawn.items():
        assert node["in_ports"] == first[node_id]["in_ports"]
        assert node["gui_meta"] == first[node_id]["gui_meta"]
    assert drawn[model["node"]]["params"]["saved_id"] == r_id(await offered(), 1, "fitted_model")
    status, steps = await flow.run()
    assert status == "completed", steps
    assert (await _check(flow))["changed"]  # version 2 is the latest

    # What version 2 uses is still there, so that going back again copies nothing.
    many = len(await offered())
    assert (await post("2/open")).status_code == 200
    assert not (await _check(flow))["changed"] and len(await offered()) == many
    assert {n["id"]: n["params"].get("saved_id") for n in await _nodes(flow)} == second
    assert (await post("7/open")).status_code == 404


def r_id(offered, version, kind):
    return next(t["id"] for t in offered if version in t["versions"] and t["port_type"] == kind)


async def _nodes(flow):
    return (await flow.c.get(f"/api/v1/nodes/?project_id={flow.pid}", headers=flow.h)).json()


async def test_only_the_owner_and_only_an_inference_flow(client, user_b, make_flow, make_inference):  # noqa: F811
    flow, training = await make_inference(), await make_flow()
    for method, tail in (("get", "check"), ("get", "versions"), ("post", "publish"), ("delete", "versions/1"), ("post", "versions/1/open"), ("post", "versions/1/try")):  # fmt: skip
        body = {"json": {}} if method == "post" else {}
        for who, where in ((user_b["headers"], flow), (flow.h, training)):
            r = await client.request(
                method, f"/api/v1/inference/{where.pid}/{tail}", headers=who, **body
            )
            assert r.status_code == 404, (method, tail)


def test_an_error_reads_the_same_from_another_process():
    error = pickle.loads(pickle.dumps(ValidationError(["one", "two"])))
    assert str(error) == "one; two" and error.errors == ["one", "two"]


async def test_a_server_makes_no_endpoint(client, user_a):
    h = user_a["headers"]
    flow = (await client.post("/api/v1/inference/", json={"name": "F"}, headers=h)).json()
    r = await client.get(f"/api/v1/inference/{flow['id']}/endpoint", headers=h)
    assert r.status_code == 404
    assert (
        await client.post("/api/v1/predict/f", json={"rows": [[1]]}, headers=h)
    ).status_code == 404


async def test_what_was_trained_on_is_kept_while_it_is_used(make_flow, monkeypatch, tmp_path):
    """One file for all that was trained on the same rows, until the last of them is deleted."""
    from app.engine import seen
    from app.services.inference import examples

    monkeypatch.setattr(seen, "SAVING_DIR", str(tmp_path / "kept"))
    training = await make_flow()
    await _iris(training)
    flow = await _create(training, "predict")
    assert (await _publish(flow)).status_code == 201
    [file] = (tmp_path / "kept" / "_seen").iterdir()
    assert len(seen.read(file.stem)) > 100
    monkeypatch.setattr(seen, "_NEW", -1)
    seen.remove_unused()
    assert file.exists()

    # An image that was taken from the training before AI-NO kept what it was made from.
    old = examples.InferenceExample(id=flow.pid, project_id=flow.pid, name="Image 3 of the data")
    assert examples.seen_in([seen.read(file.stem)], [old], []) is None

    r = await flow.c.delete(f"/api/v1/projects/{flow.pid}", headers=flow.h)
    assert r.status_code == 200, r.text
    assert not file.exists()
