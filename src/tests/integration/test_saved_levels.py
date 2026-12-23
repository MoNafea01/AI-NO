"""Saved nodes and their levels: a workflow, a project, or all of the user's projects."""

import os

import pytest

from .flow import Flow

NODES = "/api/v1/nodes"


async def _listed(flow, workflow=True):
    query = {"project_id": flow.pid} | ({"workflow_id": flow.wid} if workflow else {})
    r = await flow.c.get(f"{NODES}/saved", params=query, headers=flow.h)
    assert r.status_code == 200, r.text
    return {s["name"]: s for s in r.json()}


async def _post(flow, end="", **body):
    body = {"project_id": flow.pid, "workflow_id": flow.wid, **body}
    return await flow.c.post(f"{NODES}/saved{end}", json=body, headers=flow.h)


async def _workflow(flow):
    """Another workflow of the same project."""
    r = await flow.c.post(f"/api/v1/workflows/{flow.pid}/", json={"name": "W2"}, headers=flow.h)
    return Flow(flow.c, flow.h, flow.pid, r.json()["id"])


async def _project(flow):
    r = await flow.c.post("/api/v1/projects/", json={"name": "P2"}, headers=flow.h)
    other = Flow(flow.c, flow.h, r.json()["id"], None)
    r = await flow.c.post(f"/api/v1/workflows/{other.pid}/", json={"name": "X"}, headers=flow.h)
    other.wid = r.json()["id"]
    return other


@pytest.fixture
async def flow(make_flow):
    """A ridge kept by a Node Saver as "model"."""
    flow = await make_flow()
    await flow.add("m", "ridge", params={"alpha": 1.0})
    await flow.add("save", "node_saver", params={"file_name": "model"})
    await flow.wire(("m", "model", "save", "Node"))
    status, steps = await flow.run()
    assert status == "completed", steps
    return flow


async def _alpha(flow, value):
    await flow.put("m", params={**(await flow.get("m"))["params"], "alpha": value})
    status, steps = await flow.run()
    assert status == "completed", steps


async def _load(flow, saved_id, key="use"):
    await flow.add(key, "node_loader", params={"saved_id": saved_id})
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_each_level_is_seen_where_it_should_be(flow):
    second, elsewhere = await _workflow(flow), await _project(flow)
    model = (await _listed(flow))["model"]
    assert (model["level"], model["port_type"], model["kind"]) == ("workflow", "model", "model")

    async def seen():
        return ["model" in await _listed(f) for f in (flow, second, elsewhere)]

    assert await seen() == [True, False, False]
    assert "model" in await _listed(second, workflow=False)  # the whole project's
    for level, expected in (
        ("project", [True, True, False]),
        ("user", [True, True, True]),
        ("workflow", [True, False, False]),
    ):
        r = await _post(flow, f"/{model['id']}/move", level=level)
        assert r.status_code == 200 and r.json()["level"] == level, r.text
        assert await seen() == expected, level


async def test_a_saver_replaces_only_its_own_and_loaders_keep_their_result(flow):
    model = (await _listed(flow))["model"]
    await _post(flow, f"/{model['id']}/move", level="user")
    assert (await flow.get("save"))["params"]["level"] == "user"  # or the next run would lower it
    other = await _project(flow)
    await _load(other, model["id"])

    await _alpha(flow, 2.0)
    now = (await _listed(flow))["model"]
    assert (now["id"], now["level"]) == (model["id"], "user")
    await other.run()
    assert other.data("use").alpha == 1.0
    await other.run("use")
    assert other.data("use").alpha == 2.0

    # Another saver with the same name does not touch it.
    await flow.add("m2", "ridge", params={"alpha": 7.0})
    await flow.add("save2", "node_saver", params={"file_name": "model", "level": "user"})
    await flow.wire(("m2", "model", "save2", "Node"))
    await flow.run()
    await other.run("use")
    assert other.data("use").alpha == 2.0


async def test_the_level_is_a_setting_of_the_saver(flow):
    model = (await _listed(flow))["model"]
    other = await _project(flow)

    async def rerun(level):
        await flow.put("save", params={"file_name": "model", "level": level})
        return (await flow.run())[1]["save"]

    assert (await rerun("user"))[0] == "completed"
    assert (await _listed(other))["model"]["id"] == model["id"]
    await _load(other, model["id"])
    status, error = await rerun("workflow")
    assert status == "failed" and "P2 / X" in error
    assert (await _listed(flow))["model"]["level"] == "user"
    assert "Choose one of these levels" in (await rerun("planet"))[1]


async def test_a_node_used_elsewhere_is_not_lowered_but_can_be_copied(flow):
    model = (await _listed(flow))["model"]
    await _post(flow, f"/{model['id']}/move", level="user")
    other = await _project(flow)
    await _load(other, model["id"])
    await _load(flow, model["id"])

    for level in ("project", "workflow"):
        r = await _post(flow, f"/{model['id']}/move", level=level)
        assert r.status_code == 409
        assert "P2 / X" in r.json()["detail"]["message"]
        assert [u["project"] for u in r.json()["detail"]["used_in"]] == ["P2"]
    assert {u["project"] for u in (await _listed(flow))["model"]["used_in"]} == {"P", "P2"}

    r = await _post(flow, f"/{model['id']}/copy", level="workflow", name="mine")
    assert r.status_code == 201, r.text
    await _alpha(flow, 5.0)
    await _load(flow, r.json()["id"], "copy")
    assert flow.data("copy").alpha == 1.0  # the saver only replaces its own

    await other.c.delete(f"{NODES}/{other.ids['use']}", headers=flow.h)
    assert (await _post(flow, f"/{model['id']}/move", level="project")).status_code == 200


def _file(item):
    from app.engine.configs.const_ import SAVING_DIR

    return os.path.join(SAVING_DIR, "_saved", f"{item['id']}.{item['format']}")


async def test_deleting_a_workflow_deletes_or_raises_what_was_saved_in_it(flow):
    model = (await _listed(flow))["model"]
    second = await _workflow(flow)
    r = await _post(flow, node=f"{flow.ids['m']}:model", name="gone", level="workflow")
    assert r.status_code == 201, r.text
    await _post(flow, f"/{model['id']}/move", level="project")
    url = f"/api/v1/workflows/{flow.pid}"
    assert os.path.isfile(_file(r.json()))
    assert (await flow.c.delete(f"{url}/{flow.wid}", headers=flow.h)).is_success
    assert set(await _listed(second)) == {"model"}  # the project's stays
    assert not os.path.exists(_file(r.json()))

    r = await _post(second, f"/{model['id']}/move", level="workflow")
    assert r.json()["level"] == "workflow"
    bad = await flow.c.delete(f"{url}/{second.wid}?keep_saved=workflow", headers=flow.h)
    assert bad.status_code == 422
    third = await _workflow(flow)
    r = await flow.c.delete(f"{url}/{second.wid}?keep_saved=project", headers=flow.h)
    assert r.is_success and (await _listed(third))["model"]["level"] == "project"


@pytest.mark.parametrize("keep", [False, True])
async def test_deleting_a_project(flow, keep):
    model = (await _listed(flow))["model"]
    other = await _project(flow)
    url = f"/api/v1/projects/{flow.pid}" + ("?keep_saved=user" if keep else "")
    assert (await flow.c.delete(url, headers=flow.h)).is_success
    assert ("model" in await _listed(other)) == keep
    assert os.path.exists(_file(model)) == keep
    if keep:
        await _load(other, model["id"])
        assert other.data("use").alpha == 1.0


async def test_a_project_with_only_saved_nodes_is_not_empty(flow):
    await flow.c.delete(f"{NODES}/{flow.ids['m']}", headers=flow.h)
    await flow.c.delete(f"{NODES}/{flow.ids['save']}", headers=flow.h)
    await flow.c.delete("/api/v1/projects/delete-empty", headers=flow.h)
    assert "model" in await _listed(flow)


async def test_a_result_saved_by_hand_is_private_to_its_owner(client, user_b, flow):
    ref = {"node": f"{flow.ids['m']}:model", "name": "Mine", "level": "user", "description": "d"}
    made = (await _post(flow, **ref)).json()
    assert (made["port_type"], made["description"]) == ("model", "d")
    await flow.run("m")
    assert (await _post(flow, **ref)).status_code == 409  # the name is taken
    for bad in ({"name": "  "}, {"node": "x"}, {"node": "x/../y:model"}):
        assert (await _post(flow, **(ref | bad))).status_code == 400
    await flow.add("new", "ridge")
    r = await _post(flow, **(ref | {"node": f"{flow.ids['new']}:model"}))
    assert r.status_code == 400 and "Run it first" in r.text

    b = user_b["headers"]
    pid = (await client.post("/api/v1/projects/", json={"name": "B"}, headers=b)).json()["id"]
    r = await client.post(f"/api/v1/workflows/{pid}/", json={"name": "W"}, headers=b)
    bob = Flow(client, b, pid, r.json()["id"])
    assert await _listed(bob) == {}
    await bob.add("use", "node_loader", params={"saved_id": made["id"]})
    _, steps = await bob.run()
    assert steps["use"][0] == "failed"

    await _load(flow, made["id"])
    assert flow.data("use").alpha == 1.0
    assert (await client.delete(f"{NODES}/saved/{made['id']}", headers=flow.h)).is_success
    _, steps = await flow.run("use")
    assert "was deleted" in steps["use"][1]


async def test_a_name_is_saved_by_hand_once_at_each_level(flow):
    async def save(name, level="workflow", **body):
        r = await _post(flow, node=f"{flow.ids['m']}:model", name=name, level=level, **body)
        return r.status_code, r.json()

    async def names():
        query = {"project_id": flow.pid, "workflow_id": flow.wid}
        rows = (await flow.c.get(f"{NODES}/saved", params=query, headers=flow.h)).json()
        return sorted((s["name"], s["updates"]) for s in rows)

    # The Node Saver would write over it.
    for replace in (False, True):
        status, body = await save("model", replace=replace)
        assert status == 409 and "Node Saver" in body["detail"]["message"]
        assert body["detail"]["by_saver"] and body["detail"]["suggestion"] == "model 2"
    assert await names() == [("model", True)]

    status, mine = await save("model 2")
    assert status == 201 and not mine["updates"]
    assert (await save("model"))[1]["detail"]["suggestion"] == "model 3"
    assert (await save("model 2", level="project"))[0] == 201  # another level

    await _load(flow, mine["id"])
    await _alpha(flow, 5.0)
    status, body = await save("model 2")
    assert status == 409 and not body["detail"]["by_saver"]
    assert "It is used in" in body["detail"]["message"]
    status, again = await save("model 2", replace=True)
    assert status == 201 and again["id"] == mine["id"]
    await flow.run("use")
    assert flow.data("use").alpha == 5.0
    assert await names() == [("model", True), ("model 2", False), ("model 2", False)]

    # What a saver kept under its earlier name is not updated any more, so it can be replaced.
    await flow.put("save", params={"file_name": "other"})
    await flow.run()
    assert ("model", False) in await names() and ("other", True) in await names()
    assert (await save("model"))[1]["detail"]["by_saver"] is False
    assert (await save("model", replace=True))[0] == 201
