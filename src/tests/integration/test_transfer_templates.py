"""Project export/import, saved nodes and per-user templates."""

import json

import pytest

from .flow import Flow

IO = "/api/v1/io"
NODES = "/api/v1/nodes"


async def _small_flow(make_flow):
    flow = await make_flow()
    await flow.add(
        "load", "data_loader", params={"dataset_name": "iris"}, location_x=12, displayed_name="Iris"
    )
    await flow.add("split", "train_test_splitter")
    await flow.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"))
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


async def test_legacy_export_without_workflow_list_is_importable(client, user_a):
    node = {
        "id": 5,
        "node_name": "ridge",
        "type": "loader",  # types saved by old versions are unreliable
        "workflow_id": 77,
        "payload": {"node_data": "C:/secret"},
    }
    r = await client.post(
        f"{IO}/import-project", json={"data": [node], "name": "Old"}, headers=user_a["headers"]
    )
    assert r.status_code == 200, r.text
    _, wfs, nodes = await _open(client, user_a["headers"], r.json()["project_id"])
    assert len(wfs) == 1
    assert nodes["ridge"]["type"] == "create_model"
    assert not nodes["ridge"]["payload"]


@pytest.mark.parametrize(
    "data",
    [
        {"nodes": []},
        {"nodes": ["x"]},
        {"nodes": [{"id": 1}]},
        {"nodes": [{"id": 1, "node_name": "ridge"}, {"id": 2, "node_name": "no_such_node"}]},
        {"nodes": [{"id": [1], "node_name": "ridge"}]},
        {"nodes": [{"id": 1, "node_name": "ridge", "params": [1]}]},
        {"nodes": {"a": 1}},
    ],
)
async def test_bad_import_is_rejected_and_creates_nothing(client, user_a, data):
    r = await client.post(f"{IO}/import-project", json={"data": data}, headers=user_a["headers"])
    assert r.status_code == 400, r.text
    assert (await client.get("/api/v1/projects/", headers=user_a["headers"])).json() == []


async def test_import_needs_a_source(client, user_a):
    r = await client.post(f"{IO}/import-project", json={}, headers=user_a["headers"])
    assert r.status_code == 400


# ── Templates ──


async def _save_template(flow, key, name="My model"):
    return await flow.c.post(
        f"{NODES}/save-template",
        json={
            "node": flow.ids[key],
            "params": {"name": name, "description": "d"},
            "project_id": flow.pid,
        },
        headers=flow.h,
    )


async def test_template_round_trip_is_private_to_its_owner(client, user_b, make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge", params={"alpha": 7.0})
    assert (await _save_template(flow, "m")).status_code == 400  # nothing to save before it ran
    await flow.run()
    r = await _save_template(flow, "m")
    assert r.status_code == 200, r.text
    template = r.json()
    assert (template["name"], template["node_name"]) == ("My model", "ridge")
    assert (await _save_template(flow, "m")).json()["id"] == template["id"]  # same name: updated

    listed = (await client.get(f"{NODES}/templates", headers=flow.h)).json()
    assert [t["id"] for t in listed] == [template["id"]]
    assert listed[0]["params"]["alpha"] == 7.0

    r = await client.post(
        f"{NODES}/load-template",
        json={
            "params": {"template_id": template["id"]},
            "project_id": flow.pid,
            "workflow_id": flow.wid,
        },
        headers=flow.h,
    )
    assert r.status_code == 200, r.text
    flow.ids["copy"] = r.json()["id"]
    status, steps = await flow.run()
    assert status == "completed", steps
    assert flow.data("copy").alpha == 7.0

    # Bob can neither see, use nor delete it.
    b = user_b["headers"]
    assert (await client.get(f"{NODES}/templates", headers=b)).json() == []
    assert (
        await client.delete(f"{NODES}/templates/{template['id']}", headers=b)
    ).status_code == 404
    pid = (await client.post("/api/v1/projects/", json={"name": "B"}, headers=b)).json()["id"]
    wid = (await client.post(f"/api/v1/workflows/{pid}/", json={"name": "W"}, headers=b)).json()[
        "id"
    ]
    load = {"params": {"template_id": template["id"]}, "project_id": pid, "workflow_id": wid}
    assert (await client.post(f"{NODES}/load-template", json=load, headers=b)).status_code == 404
    bob = Flow(client, b, pid, wid)
    await bob.add("steal", "node_loader", params={"template_id": template["id"]})
    status, steps = await bob.run()
    assert steps["steal"][0] == "failed"

    r = await client.delete(f"{NODES}/templates/{template['id']}", headers=flow.h)
    assert r.status_code == 200
    assert (await client.get(f"{NODES}/templates", headers=flow.h)).json() == []


async def test_template_saver_node_updates_the_template(client, make_flow):
    flow = await make_flow()
    await flow.add("m", "ridge", params={"alpha": 1.0})
    await flow.add("save", "node_template_saver", params={"name": "T"})
    await flow.wire(("m", "0:0", "save", "node"))
    status, steps = await flow.run()
    assert status == "completed", steps
    template = (await client.get(f"{NODES}/templates", headers=flow.h)).json()[0]

    await flow.add("use", "node_loader", params={"template_id": template["id"]})
    await flow.run("use")
    assert flow.data("use").alpha == 1.0

    params = (await flow.get("m"))["params"]
    await flow.put("m", params={**params, "alpha": 2.0})
    await flow.run("m")
    status, steps = await flow.run("use")  # same params, but the template itself changed
    assert status == "completed", steps
    assert flow.data("use").alpha == 2.0


async def test_node_saver_and_loader_nodes(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("save", "node_saver", params={"node_path": "exports"})
    await flow.wire(("load", "0:1", "save", "Data"))
    status, steps = await flow.run()
    assert status == "completed", steps
    path = flow.data("save")
    assert path.startswith("exports/")

    await flow.add("back", "node_loader", params={"node_path": path})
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
