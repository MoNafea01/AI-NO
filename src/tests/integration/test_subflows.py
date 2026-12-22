"""Subflows: made on their own page, with inputs and outputs, and published in versions."""

import pytest_asyncio

from .flow import Flow


@pytest_asyncio.fixture
async def drawn(make_flow):
    """A subflow that trains a model on two inputs, tried with the iris data."""
    project = await make_flow()
    client, headers = project.c, project.h
    r = await client.post("/api/v1/subflows/", json={"name": "Trainer"}, headers=headers)
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    workflows = await client.get(f"/api/v1/workflows/{fid}/", headers=headers)
    (workflow,) = workflows.json()
    f = Flow(client, headers, fid, workflow["id"])
    nodes = (await client.get(f"/api/v1/nodes/?project_id={fid}", headers=headers)).json()
    f.ids = {
        {"subflow_input": "X", "subflow_output": "out"}[n["node_name"]]: n["id"] for n in nodes
    }
    await f.put("X", displayed_name="Features")
    await f.add("y", "subflow_input", displayed_name="Target")
    await f.add("iris", "data_loader", params={"dataset_name": "iris"}, displayed_name="Iris")
    await f.add("lr", "logistic_regression", displayed_name="Model")
    await f.add("fit", "model_fitter", displayed_name="Train")
    await f.wire(
        ("iris", "X", "X", "Value"),
        ("iris", "y", "y", "Value"),
        ("lr", "model", "fit", "Model"),
        ("X", "Value", "fit", "X"),
        ("y", "Value", "fit", "y"),
        ("fit", "fitted_model", "out", "Value"),
    )
    return f


def _url(f):
    return f"/api/v1/subflows/{f.pid}"


async def _publish(f, **body):
    return await f.c.post(f"{_url(f)}/publish", json=body, headers=f.h)


async def _subflow(f):
    return (await f.c.get(_url(f), headers=f.h)).json()


async def test_a_subflow_runs_with_its_test_data_and_publishes_without_it(drawn):
    f = drawn
    early = await _publish(f)
    assert early.status_code == 409
    assert "Train" in early.json()["detail"]["untested"]

    status, steps = await f.run()
    assert status == "completed", steps
    assert (await _subflow(f))["untested"] == []

    r = await _publish(f, note=" First ")
    assert r.status_code == 201, r.text
    version = r.json()
    assert (version["number"], version["note"]) == (1, "First")
    assert {(p["id"], p["name"], p["type"]) for p in version["inputs"]} == {
        (f.ids["X"], "Features", "data"),
        (f.ids["y"], "Target", "data"),
    }
    assert [(p["name"], p["type"]) for p in version["outputs"]] == [("Output 1", "fitted_model")]

    subflow = await _subflow(f)
    assert subflow["left_out"] == ["Iris"] and subflow["changed"] is False
    assert subflow["version"]["number"] == 1


async def test_a_new_version_needs_a_change_and_leaves_the_old_one(drawn):
    f = drawn
    assert (await _publish(f, untested=True)).status_code == 201
    await f.put("lr", location_x=900)  # where a node is does not matter
    assert (await _publish(f, untested=True)).status_code == 400
    await f.put("X", displayed_name="Table")
    assert (await _subflow(f))["changed"] is True
    assert (await _publish(f, untested=True)).json()["number"] == 2
    new, old = (await _subflow(f))["versions"]
    assert "Table" in {p["name"] for p in new["inputs"]}
    assert "Features" in {p["name"] for p in old["inputs"]}


async def test_a_change_before_a_node_leaves_it_untested(drawn):
    f = drawn
    await f.run()
    await f.put("lr", params={"C": 0.5})
    assert set((await _subflow(f))["untested"]) == {"Model", "Train", "Output 1"}


async def test_what_cannot_work_is_not_published(drawn):
    f = drawn

    async def problem():
        r = await _publish(f, untested=True)
        assert r.status_code == 400, r.text
        return r.json()["detail"]["message"]

    await f.put("y", displayed_name="Features")
    assert "2 Subflow Inputs are called 'Features'" in await problem()
    await f.put("y", displayed_name="Target")

    ids = f.ids
    await f.put(
        "fit",
        in_ports={"Model": f"{ids['y']}:Value", "X": f"{ids['X']}:Value", "y": f"{ids['y']}:Value"},
    )
    assert "'Target' is used for different kinds: data, model" in await problem()

    await f.put("fit", in_ports={"Model": f"{ids['lr']}:model", "X": f"{ids['X']}:Value"})
    assert "'Train' has nothing connected to y" in await problem()

    await f.put(
        "fit",
        in_ports={"Model": f"{ids['iris']}:X", "X": f"{ids['X']}:Value", "y": f"{ids['y']}:Value"},
    )
    assert "'Train' needs a model, but 'Iris' gives data" in await problem()

    await f.c.delete(f"/api/v1/nodes/{ids['out']}", headers=f.h)
    assert "Add a Subflow Output" in await problem()


async def test_an_input_takes_the_strictest_kind_its_users_need(drawn):
    f = drawn
    await f.add("m", "subflow_input", displayed_name="Some model")
    await f.add("predict", "predictor")
    await f.add("out2", "subflow_output", displayed_name="Predictions")
    await f.wire(
        ("m", "Value", "predict", "Fitted Model"),
        ("X", "Value", "predict", "X"),
        ("predict", "predictions", "out2", "Value"),
    )
    ids = f.ids
    await f.put(
        "fit",
        in_ports={"Model": f"{ids['m']}:Value", "X": f"{ids['X']}:Value", "y": f"{ids['y']}:Value"},
    )
    r = await _publish(f, untested=True)
    assert r.status_code == 201, r.text
    assert {p["name"]: p["type"] for p in r.json()["inputs"]}["Some model"] == "fitted_model"


async def test_test_data_of_the_wrong_kind_fails_in_the_run(drawn):
    f = drawn
    await f.put(
        "fit", in_ports={**(await f.get("fit"))["in_ports"], "Model": f"{f.ids['X']}:Value"}
    )
    status, steps = await f.run()
    assert steps["fit"] == ("failed", "'Train' needs a model, but 'Iris' gives data")


async def test_subflows_are_not_among_the_projects(client, user_a, user_b, drawn):
    f = drawn
    auth_headers, other_headers = user_a["headers"], user_b["headers"]
    projects = (await client.get("/api/v1/projects/", headers=auth_headers)).json()
    assert f.pid not in {p["id"] for p in projects}
    assert (await client.get(f"/api/v1/projects/{f.pid}", headers=auth_headers)).json()[
        "kind"
    ] == "subflow"
    for key in list(f.ids):
        await client.delete(f"/api/v1/nodes/{f.ids[key]}", headers=auth_headers)
    await client.delete("/api/v1/projects/delete-empty", headers=auth_headers)
    listed = (await client.get("/api/v1/subflows/", headers=auth_headers)).json()
    assert [(x["id"], x["version"]) for x in listed] == [(f.pid, None)]

    assert (await client.get("/api/v1/subflows/", headers=other_headers)).json() == []
    assert (await client.get(_url(f), headers=other_headers)).status_code == 404
    assert (
        await client.post(f"{_url(f)}/publish", json={}, headers=other_headers)
    ).status_code == 404


async def test_a_project_is_not_a_subflow_and_deleting_a_subflow_removes_its_versions(
    client, user_a, drawn
):
    auth_headers = user_a["headers"]
    r = await client.post("/api/v1/projects/", json={"name": "P"}, headers=auth_headers)
    assert (
        await client.get(f"/api/v1/subflows/{r.json()['id']}", headers=auth_headers)
    ).status_code == 404
    assert (await _publish(drawn, untested=True)).status_code == 201
    url = f"/api/v1/projects/{drawn.pid}"
    assert (await client.delete(url, headers=auth_headers)).status_code == 200
    assert (await client.get(_url(drawn), headers=auth_headers)).status_code == 404
