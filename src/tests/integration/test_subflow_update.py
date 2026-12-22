"""Subflows made from nodes, moved to newer versions where they are used, and deleted."""

import pytest_asyncio

from .test_subflow_use import _nodes, _shape, _use, used  # noqa: F401 - a fixture
from .test_subflows import _publish, drawn  # noqa: F401 - a fixture


@pytest_asyncio.fixture
async def plain(make_flow):
    """An ordinary workflow: digits, a model trained on them, its score."""
    f = await make_flow()
    await f.add("data", "data_loader", params={"dataset_name": "digits"}, displayed_name="Digits")
    await f.add("lr", "logistic_regression", displayed_name="Model", location_x=300, location_y=200)
    await f.add("fit", "model_fitter", displayed_name="Train", location_x=600, location_y=100)
    await f.add("test", "evaluator", params={"metric": "accuracy"}, displayed_name="Test")
    await f.wire(
        ("data", "0:0", "fit", "X"),
        ("data", "0:1", "fit", "y"),
        ("lr", "0:0", "fit", "Model"),
        ("fit", "0:0", "test", "Model"),
        ("data", "0:0", "test", "X"),
        ("data", "0:1", "test", "y"),
        out_ports=False,
    )
    return f


async def _reused(f, key):
    url = f"/api/v1/workflows/{f.pid}/{f.wid}/runs"
    latest = (await f.c.get(url, headers=f.h)).json()[0]["id"]
    run = (await f.c.get(f"/api/v1/workflows/runs/{latest}", headers=f.h)).json()
    return next(s["reused"] for s in run["steps"] if s["node_id"] == f.ids[key])


async def _fold(f, *keys, **body):
    url = f"/api/v1/subflows/from-nodes?project_id={f.pid}&workflow_id={f.wid}"
    body = {"name": "Trainer", "node_ids": [f.ids[k] for k in keys], **body}
    return await f.c.post(url, json=body, headers=f.h)


async def test_nodes_become_a_subflow_and_keep_their_results(plain):
    f = plain
    await f.run()
    score = await f.result("test")
    r = await _fold(f, "lr", "fit", description="Fits")
    assert r.status_code == 201, r.text
    subflow = r.json()
    assert subflow["version"]["number"] == 1
    assert [p["name"] for p in subflow["version"]["inputs"]] == ["X", "y"]
    assert [(p["name"], p["type"]) for p in subflow["version"]["outputs"]] == [
        ("fitted model", "fitted_model")
    ]
    nodes = await _nodes(f)
    assert _shape(nodes) == {
        "Digits": (None, {}),
        "Trainer": (None, {}),
        "Model": ("Trainer", {}),
        "X": ("Trainer", {"Value": "Digits:0:0"}),
        "y": ("Trainer", {"Value": "Digits:0:1"}),
        "Train": ("Trainer", {"Model": "Model:0:0", "X": "X:0:0", "y": "y:0:0"}),
        "fitted model": ("Trainer", {"Value": "Train:0:0"}),
        "Test": (None, {"Model": "fitted model:0:0", "X": "Digits:0:0", "y": "Digits:0:1"}),
    }
    frame = next(n for n in nodes if n["id"] == subflow["node_id"])
    assert (frame["gui_meta"]["location_x"], frame["gui_meta"]["location_y"]) == (600, 100)
    assert (await f.get("fit"))["status"] == "completed"

    f.ids |= {n["gui_meta"]["displayed_name"]: n["id"] for n in nodes}
    status, _ = await f.run()
    assert status == "completed"
    assert await _reused(f, "Train")  # it was not trained again
    assert (await f.result("test"))["outputs"] == score["outputs"]

    # The subflow has the same nodes, and nothing of the workflow's data.
    url = f"/api/v1/subflows/{subflow['id']}"
    detail = (await f.c.get(url, headers=f.h)).json()
    assert (detail["changed"], detail["problems"], detail["left_out"]) == (False, [], [])


async def test_a_subflow_can_be_made_without_touching_the_workflow(plain):
    before = _shape(await _nodes(plain))
    r = await _fold(plain, "data", "lr", "fit", replace=False)
    assert r.json()["node_id"] is None
    assert _shape(await _nodes(plain)) == before
    version = r.json()["version"]
    assert version["inputs"] == []
    assert [p["name"] for p in version["outputs"]] == ["fitted model", "X", "y"]
    _, inside = await _use(plain, r.json()["id"])
    assert set(inside) == {"Digits", "Model", "Train", "fitted model", "X", "y"}


async def test_what_cannot_become_a_subflow(plain, used):  # noqa: F811
    await plain.put("fit", in_ports={})
    r = await _fold(plain, "lr", "fit")
    assert r.status_code == 400 and "nothing connected" in r.json()["detail"]
    assert len(await _nodes(plain)) == 4
    r = await _fold(used, "frame", "test")
    assert r.status_code == 400 and "another subflow" in r.json()["detail"]


async def _update(f, version, key="frame"):
    url = f"/api/v1/nodes/{f.ids[key]}/subflow-update"
    seen = (await f.c.get(url, headers=f.h)).json()
    r = await f.c.post(url, json={"version": version}, headers=f.h)
    assert r.status_code == 200, r.text
    return seen


async def test_a_new_version_keeps_what_did_not_change(used, drawn):  # noqa: F811
    f = used
    await f.run()
    await drawn.put("lr", params={**(await drawn.get("lr"))["params"], "C": 0.25})
    await drawn.put("fit", displayed_name="Fit")
    await _publish(drawn, untested=True, note="Weaker")
    kept = {k: f.ids[k] for k in ("Features", "Target", "Model", "Train", "Output 1")}

    seen = await _update(f, 2)
    assert (seen["version"], seen["cut"]) == (2, [])
    assert [(v["number"], v["note"]) for v in seen["notes"]] == [(2, "Weaker")]
    nodes = {n["id"]: n for n in await _nodes(f)}
    assert nodes[f.ids["frame"]]["params"]["version"] == 2
    assert nodes[kept["Model"]]["params"]["C"] == 0.25
    assert nodes[kept["Train"]]["gui_meta"]["displayed_name"] == "Fit"
    status = {k: nodes[i]["status"] for k, i in kept.items()}
    assert status.pop("Model") == "pending"
    assert set(status.values()) == {"completed"}
    status, steps = await f.run()
    assert status == "completed", steps
    assert steps["Train"][0] == "completed"  # trained again, with the new setting


async def test_a_new_version_says_what_it_cuts(used, drawn):  # noqa: F811
    f = used
    # The target now comes from inside, and the output gives data instead of the model.
    await drawn.add("guess", "predictor", displayed_name="Guess")
    await drawn.wire(
        ("lr", "0:0", "fit", "Model"),
        ("X", "0:0", "fit", "X"),
        ("iris", "0:1", "fit", "y"),
        ("fit", "0:0", "guess", "Fitted Model"),
        ("X", "0:0", "guess", "X"),
        ("guess", "0:0", "out", "Value"),
        out_ports=False,
    )
    r = await _publish(drawn, untested=True)
    assert r.status_code == 201, r.text
    cut = [
        {"source": "Digits", "target": "Target"},
        {"source": "Output 1", "target": "Test"},
    ]
    uses = await f.c.get(f"/api/v1/subflows/{f.subflow_id}/uses", headers=f.h)
    (use,) = uses.json()
    assert (use["project"], use["workflow"], use["version"]) == ("User", "W", 1)
    assert sorted(use["cut"], key=str) == cut
    assert sorted((await _update(f, 2))["cut"], key=str) == cut
    shape = _shape(await _nodes(f))
    assert "Target" not in shape and "Iris" in shape and "Guess" in shape
    assert shape["Test"][1] == {"X": "Digits:0:0", "y": "Digits:0:1"}
    assert shape["Features"][1] == {"Value": "Digits:0:0"}


async def test_restored_history_of_the_subflow_still_matches(used, drawn):  # noqa: F811
    here = f"/api/v1/workflows/{drawn.pid}/{drawn.wid}/snapshots"
    saved = (await drawn.c.post(here, headers=drawn.h)).json()
    await drawn.c.post(f"{here}/{saved['id']}/restore", headers=drawn.h)
    assert (await _publish(drawn, untested=True)).json()["number"] == 2
    ids = {n["id"] for n in await _nodes(used)}
    assert (await _update(used, 2))["cut"] == []
    assert {n["id"] for n in await _nodes(used)} == ids


async def test_update_everywhere_leaves_running_workflows(used, drawn, make_flow):  # noqa: F811
    other = await make_flow()
    await _use(other, used.subflow_id)
    await drawn.put("lr", params={**(await drawn.get("lr"))["params"], "C": 0.25})
    await _publish(drawn, untested=True)
    await other.start()
    url = f"/api/v1/subflows/{used.subflow_id}"
    r = await used.c.post(f"{url}/update-uses", json={"version": 2}, headers=used.h)
    assert r.json() == {"updated": 1, "running": ["P / W"]}
    uses = (await used.c.get(f"{url}/uses", headers=used.h)).json()
    assert {(u["project"], u["version"], u["running"]) for u in uses} == {
        ("User", 2, False),
        ("P", 1, True),
    }
    # Nor can the subflow be deleted under it.
    r = await used.c.delete(f"/api/v1/projects/{used.subflow_id}", headers=used.h)
    assert r.status_code == 409 and "P / W" in r.json()["detail"]


async def test_deleting_the_subflow_leaves_its_nodes_where_it_was_used(used, drawn):  # noqa: F811
    f = used
    await f.run()
    before = await f.result("test")
    here = f"/api/v1/workflows/{f.pid}/{f.wid}/snapshots"
    saved = (await f.c.post(here, headers=f.h)).json()
    exported = await f.c.post(
        "/api/v1/io/export-project", json={"project_id": f.pid, "format": "json"}, headers=f.h
    )
    r = await f.c.delete(f"/api/v1/projects/{f.subflow_id}", headers=f.h)
    assert r.status_code == 200, r.text
    expected = _shape(await _nodes(f))
    assert set(expected) == {"Model", "Train", "Digits", "Test"}
    assert expected["Test"] == (None, {"Model": "Train:0:0", "X": "Digits:0:0", "y": "Digits:0:1"})
    assert (await f.result("test"))["outputs"] == before["outputs"]

    # A version of the workflow or a file from before it was deleted cannot bring the subflow back.
    r = await f.c.post(f"{here}/{saved['id']}/restore", headers=f.h)
    assert r.status_code == 200, r.text
    assert _shape(await _nodes(f)) == expected
    r = await f.c.post(
        "/api/v1/io/import-project", json={"data": exported.json(), "name": "I"}, headers=f.h
    )
    url = f"/api/v1/nodes/?project_id={r.json()['project_id']}"
    assert _shape((await f.c.get(url, headers=f.h)).json()) == expected


async def test_what_a_use_loads_outlives_the_subflow(drawn, make_flow):  # noqa: F811
    await drawn.run()
    r = await drawn.c.post(
        "/api/v1/nodes/saved",
        json={
            "node": drawn.ids["fit"],
            "name": "Kept",
            "level": "project",
            "project_id": drawn.pid,
        },
        headers=drawn.h,
    )
    assert r.status_code in (200, 201), r.text
    saved_id = r.json()["id"]
    await drawn.add("load", "node_loader", params={"saved_id": saved_id})
    await drawn.wire(("load", "0:0", "out", "Value"), out_ports=False)
    assert (await _publish(drawn, untested=True)).status_code == 201
    f = await make_flow()
    await _use(f, drawn.pid)
    assert (await f.c.delete(f"/api/v1/projects/{drawn.pid}", headers=f.h)).status_code == 200
    (loader,) = await _nodes(f)
    assert loader["parent_id"] is None
    status, _ = await f.run()
    assert status == "completed"


async def test_other_accounts_see_none_of_it(used, user_b):  # noqa: F811
    h = user_b["headers"]
    subflow, node = f"/api/v1/subflows/{used.subflow_id}", f"/api/v1/nodes/{used.ids['frame']}"
    for method, url, body in (
        ("GET", f"{subflow}/uses", None),
        ("POST", f"{subflow}/update-uses", {"version": 1}),
        ("GET", f"{node}/subflow-update", None),
        ("POST", f"{node}/subflow-update", {"version": 1}),
    ):
        assert (await used.c.request(method, url, json=body, headers=h)).status_code == 404
