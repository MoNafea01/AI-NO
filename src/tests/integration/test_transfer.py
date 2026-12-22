"""Project export/import and saved nodes."""

import json

import pytest

from app.core.ids import new_id

from .flow import Flow

IO = "/api/v1/io"
NODES = "/api/v1/nodes"


async def _small_flow(make_flow):
    flow = await make_flow()
    await flow.add(
        "load", "data_loader", params={"dataset_name": "iris"}, location_x=12, displayed_name="Iris"
    )
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))
    assert (await flow.run())[0] == "completed"
    return flow


async def _open(client, headers, pid):
    """Wrap an existing project's single workflow in a Flow."""
    wfs = (await client.get(f"/api/v1/workflows/{pid}/", headers=headers)).json()
    flow = Flow(client, headers, pid, wfs[0]["id"])
    nodes = (
        await client.get(f"{NODES}/?project_id={pid}&workflow_id={flow.wid}", headers=headers)
    ).json()
    flow.ids = {n["node_name"]: n["id"] for n in nodes}
    return flow, wfs, {n["node_name"]: n for n in nodes}


@pytest.mark.parametrize("how", ["body", "server_file"])
async def test_exported_project_can_be_imported_and_run(client, user_b, make_flow, how):
    flow = await _small_flow(make_flow)
    body = {"project_id": flow.pid}
    r = await client.post(f"{IO}/export-project", json=body, headers=flow.h)
    exported = r.json()
    assert "payload" not in exported["nodes"][0]
    assert "artifacts" not in r.text

    if how == "body":
        headers, payload = user_b["headers"], {"data": exported}
    else:
        saved = {**body, "folder_path": "x", "file_name": "e"}
        await client.post(f"{IO}/export-project", json=saved, headers=flow.h)
        headers, payload = flow.h, {"path": "x/e.json"}
    r = await client.post(f"{IO}/import-project", json=payload, headers=headers)
    assert r.status_code == 200, r.text
    result = r.json()
    assert (result["nodes_imported"], result["workflows_imported"]) == (2, 1)
    assert result["project_id"] != flow.pid

    copy, wfs, nodes = await _open(client, headers, result["project_id"])
    assert wfs[0]["name"] == "W"
    assert nodes["data_loader"]["gui_meta"]["displayed_name"] == "Iris"
    assert not set(copy.ids.values()) & set(flow.ids.values())
    status, steps = await copy.run()
    assert status == "completed", steps
    assert len(steps) == 2


async def test_bad_import_is_rejected_and_creates_nothing(client, user_a):
    w, n = new_id(), new_id()
    node = {"id": n, "node_name": "ridge", "workflow_id": w}
    good = {"format_version": 3, "workflows": [{"id": w, "name": "W"}], "nodes": [node]}
    bad = [
        {**good, "format_version": 2},
        {k: v for k, v in good.items() if k != "format_version"},
        {**good, "workflows": []},
        *(
            {**good, "nodes": nodes}
            for nodes in (
                [],
                ["x"],
                {"a": 1},
                [{**node, "node_name": None}],
                [node, {**node, "id": new_id(), "node_name": "no_such_node"}],
                [node, node],
                [{**node, "id": 1}],
                [{**node, "workflow_id": None}],
                [{**node, "params": [1]}],
            )
        ),
    ]
    url, headers = f"{IO}/import-project", user_a["headers"]
    for data in bad:
        r = await client.post(url, json={"data": data}, headers=headers)
        assert r.status_code == 400, (data, r.text)
    assert (await client.get("/api/v1/projects/", headers=headers)).json() == []
    # Never what only the engine may write.
    node["payload"] = {"node_data": "C:/secret"}
    r = await client.post(url, json={"data": good}, headers=headers)
    assert r.status_code == 200, r.text
    _, _, nodes = await _open(client, headers, r.json()["project_id"])
    assert not nodes["ridge"]["payload"]


async def test_import_needs_a_source(client, user_a):
    r = await client.post(f"{IO}/import-project", json={}, headers=user_a["headers"])
    assert r.status_code == 400


# ── Saved nodes: levels are in test_saved_levels.py ──


async def test_node_saver_and_loader_nodes(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("save", "node_saver", params={"node_path": "exports"})
    await flow.wire(("load", "y", "save", "Data"))
    status, steps = await flow.run()
    assert status == "completed", steps
    assert flow.data("save").startswith("exports/")
    r = await flow.c.get(f"{NODES}/saved?project_id={flow.pid}", headers=flow.h)

    await flow.add("back", "node_loader", params={"saved_id": r.json()[0]["id"]})
    await flow.add("escape", "node_loader", params={"node_path": "../../x.pkl"})
    status, steps = await flow.run()
    assert steps["back"][0] == "completed", steps
    assert flow.data("back").shape == (150,)
    assert steps["escape"][0] == "failed"


async def test_loaded_node_is_runnable(client, user_b, make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge", params={"alpha": 3.0})
    await flow.run()
    before = (await flow.get("m"))["payload"]
    url = f"project_id={flow.pid}"
    r = await client.post(
        f"{NODES}/save?{url}",
        json={"node": flow.ids["m"], "params": {"node_path": "kept"}},
        headers=flow.h,
    )
    assert r.status_code == 200 and not r.json().get("error"), r.text
    assert (await flow.get("m"))["payload"] == before  # still points at its own artifact

    body = {"params": {"node_path": f"kept/ridge_{flow.ids['m']}.pkl"}, "workflow_id": flow.wid}
    r = await client.post(f"{NODES}/load?{url}", json=body, headers=flow.h)
    assert r.status_code == 200 and not r.json().get("error"), r.text
    flow.ids["loaded"] = r.json()["node_id"]
    status, steps = await flow.run("loaded")
    assert status == "completed", steps
    assert flow.data("loaded").alpha == 3.0

    foreign = {**body, "workflow_id": "0192f0c1-2b3a-7c4d-8e5f-000000000001"}
    assert (
        await client.post(f"{NODES}/load?{url}", json=foreign, headers=flow.h)
    ).status_code == 404


async def test_saving_a_node_cannot_write_to_another_project(client, user_b, make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge")
    await flow.run()
    before = (await flow.get("m"))["payload"]
    b = user_b["headers"]
    pid = (await client.post("/api/v1/projects/", json={"name": "B"}, headers=b)).json()["id"]
    evil = {"node_id": flow.ids["m"], "project_id": flow.pid, "node_name": "x", "node_data": "evil"}
    await client.post(
        f"{NODES}/save?project_id={pid}",
        json={"node": evil, "params": {"node_path": "x"}},
        headers=b,
    )
    assert (await flow.get("m"))["payload"] == before
    assert json.dumps(before)
