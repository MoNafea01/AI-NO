"""A published subflow used as one node of a workflow."""

import pytest_asyncio

from .flow import Flow
from .test_subflows import _publish, drawn  # noqa: F401 - a fixture


async def _use(f, subflow_id, **body):
    r = await f.c.post(
        f"/api/v1/subflows/{subflow_id}/use?project_id={f.pid}&workflow_id={f.wid}",
        json=body,
        headers=f.h,
    )
    assert r.status_code == 201, r.text
    frame, *inside = r.json()
    assert frame["node_name"] == "subflow" and frame["parent_id"] is None
    assert {n["parent_id"] for n in inside} == {frame["id"]}
    return frame, {n["gui_meta"]["displayed_name"]: n["id"] for n in inside}


async def _nodes(f, wid=None):
    url = f"/api/v1/nodes/?project_id={f.pid}&workflow_id={wid or f.wid}"
    return (await f.c.get(url, headers=f.h)).json()


@pytest_asyncio.fixture
async def used(drawn, make_flow, user_a):  # noqa: F811
    """A workflow that trains with the subflow on digits and evaluates what it gives."""
    assert (await _publish(drawn, untested=True)).status_code == 201
    h = user_a["headers"]
    p = (await drawn.c.post("/api/v1/projects/", json={"name": "User"}, headers=h)).json()
    url = f"/api/v1/workflows/{p['id']}/"
    w = (await drawn.c.post(url, json={"name": "W"}, headers=h)).json()
    f = Flow(drawn.c, h, p["id"], w["id"])
    f.subflow_id = drawn.pid
    frame, inside = await _use(f, drawn.pid, location_x=100, location_y=50)
    f.ids = {"frame": frame["id"], **inside}
    await f.add("digits", "data_loader", params={"dataset_name": "digits"}, displayed_name="Digits")
    await f.add("test", "evaluator", params={"metric": "accuracy"}, displayed_name="Test")
    await f.wire(
        ("digits", "0:0", "Features", "Value"),
        ("digits", "0:1", "Target", "Value"),
        ("Output 1", "0:0", "test", "Model"),
        ("digits", "0:0", "test", "X"),
        ("digits", "0:1", "test", "y"),
        out_ports=False,
    )
    return f


async def test_it_runs_as_part_of_the_workflow(used):
    f = used
    assert "Iris" not in f.ids  # the subflow's test data stays with the subflow
    status, steps = await f.run()
    assert status == "completed", steps
    assert "frame" not in steps and steps["Train"] == ("completed", None)
    assert (await f.result("test"))["outputs"][0]["value"] > 0.8

    # Starting from the subflow runs what is in it, and what comes after.
    _, steps = await f.run("frame")
    assert set(steps) == set(f.ids) - {"frame", "digits"}


async def test_two_uses_do_not_share_anything(used):
    f = used
    await f.run()
    _, second = await _use(f, f.subflow_id)
    assert not set(second.values()) & set(f.ids.values())
    f.ids["other"] = second["Features"]
    _, steps = await f.run()
    assert steps["other"] == ("failed", "Connect Features before running it")
    assert (await f.get("Train"))["status"] == "completed"


async def test_a_wrong_connection_is_found_through_the_subflow(used):
    f = used
    await f.put(
        "test", in_ports={**(await f.get("test"))["in_ports"], "X": f"{f.ids['Output 1']}:0:0"}
    )
    _, steps = await f.run()
    assert steps["test"][1] == "'Test' needs data, but 'Train' gives a trained model"


async def test_a_new_version_does_not_change_a_use(used, drawn):  # noqa: F811
    await drawn.put("lr", params={"C": 0.25})
    assert (await _publish(drawn, untested=True)).json()["number"] == 2
    assert (await used.get("Model"))["params"].get("C") != 0.25
    frame, inside = await _use(used, used.subflow_id)
    assert frame["params"]["version"] == 2
    used.ids["new"] = inside["Model"]
    assert (await used.get("new"))["params"]["C"] == 0.25
    frame, _ = await _use(used, used.subflow_id, version=1)
    assert frame["params"]["version"] == 1


async def test_edit_in_this_workflow_keeps_connections_and_results(used):
    f = used
    await f.run()
    before = await f.result("test")
    r = await f.c.post(f"/api/v1/nodes/{f.ids['frame']}/unpack", headers=f.h)
    assert r.status_code == 200, r.text
    left = {n["gui_meta"]["displayed_name"]: n for n in await _nodes(f)}
    assert set(left) == {"Model", "Train", "Digits", "Test"}
    assert all(n["parent_id"] is None and n["status"] == "completed" for n in left.values())
    digits, train = f.ids["digits"], f.ids["Train"]
    assert left["Train"]["in_ports"] == {
        "Model": f"{f.ids['Model']}:0:0",
        "X": f"{digits}:0:0",
        "y": f"{digits}:0:1",
    }
    assert left["Test"]["in_ports"]["Model"] == f"{train}:0:0"
    gui = [n["gui_meta"] for n in (left["Model"], left["Train"])]
    assert (min(g["location_x"] for g in gui), min(g["location_y"] for g in gui)) == (100, 50)
    f.ids = {k: v for k, v in f.ids.items() if k in ("Model", "Train", "digits", "test")}
    status, _ = await f.run("Model")
    assert status == "completed"
    assert (await f.result("test"))["outputs"] == before["outputs"]


def _shape(nodes):
    """Nodes by name with what they are connected to, whatever their ids."""
    names = {n["id"]: n["gui_meta"]["displayed_name"] for n in nodes}
    return {
        names[n["id"]]: (
            names.get(n["parent_id"]),
            {k: names[v.split(":")[0]] + v[v.index(":") :] for k, v in n["in_ports"].items()},
        )
        for n in nodes
    }


async def test_copies_versions_and_exports_keep_the_subflow_together(used):
    f = used
    here = f"/api/v1/workflows/{f.pid}/{f.wid}"
    expected = _shape(await _nodes(f))
    assert expected["Train"][0] == "Trainer"

    clone = (await f.c.post(f"{here}/clone", json={"name": "C"}, headers=f.h)).json()
    assert _shape(await _nodes(f, clone["id"])) == expected

    saved = (await f.c.post(f"{here}/snapshots", headers=f.h)).json()
    assert saved["node_count"] == 3  # a subflow counts as one
    await f.c.delete(f"/api/v1/nodes/{f.ids['frame']}", headers=f.h)
    assert len(await _nodes(f)) == 2  # everything in it went too
    r = await f.c.post(f"{here}/snapshots/{saved['id']}/restore", headers=f.h)
    assert r.status_code == 200, r.text
    restored = await _nodes(f)
    assert _shape(restored) == expected
    assert all(n["origin_id"] for n in restored if n["parent_id"])

    exported = await f.c.post(
        "/api/v1/io/export-project", json={"project_id": f.pid, "format": "json"}, headers=f.h
    )
    r = await f.c.post(
        "/api/v1/io/import-project", json={"data": exported.json(), "name": "I"}, headers=f.h
    )
    assert r.status_code in (200, 201), r.text
    pid = r.json()["project_id"]
    nodes = (await f.c.get(f"/api/v1/nodes/?project_id={pid}", headers=f.h)).json()
    for wid in {n["workflow_id"] for n in nodes}:
        assert _shape([n for n in nodes if n["workflow_id"] == wid]) == expected


async def test_files_of_the_subflow_come_along(drawn, make_flow):  # noqa: F811
    async def upload(f, text):
        files = {"file": ("table.csv", text.encode())}
        url = f"/api/v1/files/?project_id={f.pid}"
        assert (await f.c.post(url, files=files, headers=f.h)).status_code == 201

    await upload(drawn, "a,b\n1,2\n3,4\n")
    await drawn.add("table", "data_loader", params={"dataset_path": "table.csv"})
    await drawn.add("rows", "subflow_output", displayed_name="Rows")
    await drawn.wire(("table", "0:0", "rows", "Value"), out_ports=False)
    assert (await _publish(drawn, untested=True)).status_code == 201

    f = await make_flow()
    await upload(f, "other\n1\n")
    for _ in range(2):  # used twice, it is copied once
        _, inside = await _use(f, drawn.pid)
    names = [
        x["name"] for x in (await f.c.get(f"/api/v1/files/?project_id={f.pid}", headers=f.h)).json()
    ]
    assert names == ["table (2).csv", "table.csv"]
    f.ids["rows"] = inside["Rows"]
    await f.run()
    assert (await f.get("rows"))["status"] == "completed"


async def test_what_cannot_be_used(drawn, make_flow, user_b):  # noqa: F811
    f = await make_flow()

    async def use(pid=f.pid, wid=f.wid, headers=f.h, **body):
        url = f"/api/v1/subflows/{drawn.pid}/use?project_id={pid}&workflow_id={wid}"
        return (await f.c.post(url, json=body, headers=headers)).status_code

    assert await use() == 400  # not published
    await _publish(drawn, untested=True)
    assert await use(version=7) == 404
    assert await use(headers=user_b["headers"]) == 404
    assert await use(wid=drawn.wid) == 404
    assert await use(pid=drawn.pid, wid=drawn.wid) == 400  # a subflow in a subflow
    await f.add("lr", "logistic_regression")
    assert (await f.c.post(f"/api/v1/nodes/{f.ids['lr']}/unpack", headers=f.h)).status_code == 400
