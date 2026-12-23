"""One project on several computers, through the server."""

import asyncio
import copy

import pytest_asyncio

from app.core.ids import new_id
from app.services import project_sync
from app.services.project_sync import _with_my_paths, _without_paths, fingerprint

from .test_subflow_use import used  # noqa: F401 - a fixture
from .test_subflows import drawn  # noqa: F401 - a fixture

SYNC = "/api/v1/sync/projects"


class Server:
    def __init__(self, client, headers):
        self.c, self.h = client, headers

    async def state(self):
        found = (await self.c.get(SYNC, headers=self.h)).json()
        del found["compute"]  # see test_images_and_networks.py
        return found

    async def get(self, pid):
        r = await self.c.get(f"{SYNC}/{pid}", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()["fingerprint"], r.json()["design"]

    async def put(self, pid, design, base=None):
        r = await self.c.put(f"{SYNC}/{pid}", json={"base": base, "design": design}, headers=self.h)
        return r.status_code, r.json()

    async def delete(self, pid, base):
        r = await self.c.delete(f"{SYNC}/{pid}?base={base}", headers=self.h)
        return r.status_code


@pytest_asyncio.fixture
async def server(client, user_a):
    return Server(client, user_a["headers"])


def _project(**changes):
    w, a, b = new_id(), new_id(), new_id()
    node = {"workflow_id": w, "parent_id": None, "origin_id": None}
    return {
        "kind": "project",
        "name": "From my computer",
        "description": "",
        "deleted_version": 0,
        "workflows": [{"id": w, "name": "Main", "description": ""}],
        "nodes": [
            {
                "id": a,
                "node_name": "data_loader",
                "params": {"dataset_name": "iris", "random_state": 42},
                "in_ports": {},
                "gui_meta": {"displayed_name": "Data", "location_x": 0.0, "location_y": 12.5},
                **node,
            },
            {
                "id": b,
                "node_name": "splitter",
                "params": {"test_size": 0.25},
                "in_ports": {"X": f"{a}:X"},
                "gui_meta": {"displayed_name": "Split \u0645\u0631\u062d\u0628\u0627"},
                **node,
            },
        ],
        "versions": [],
        **changes,
    }


async def test_a_project_keeps_its_ids_and_goes_on_from_computer_to_computer(server):
    pid, sent = new_id(), _project()
    status, first = await server.put(pid, sent)
    assert status == 200, first
    assert await server.get(pid) == (first["fingerprint"], sent)
    state = await server.state()
    assert [(p["id"], p["fingerprint"]) for p in state["projects"]] == [(pid, first["fingerprint"])]
    # The answer was lost, so it is sent again.
    assert await server.put(pid, sent) == (200, first)

    # Another computer takes a node away, changes one, and adds a workflow with a node.
    other = copy.deepcopy(sent)
    del other["nodes"][0]
    other["nodes"][0]["in_ports"] = {}
    other["workflows"].append({"id": new_id(), "name": "Second", "description": ""})
    other["nodes"].append(
        {**copy.deepcopy(sent["nodes"][0]), "id": new_id()}
        | {"workflow_id": other["workflows"][1]["id"]}
    )
    status, second = await server.put(pid, other, first["fingerprint"])
    assert status == 200 and await server.get(pid) == (second["fingerprint"], other)

    # The first computer did not know: nothing of the other's is lost.
    status, answer = await server.put(pid, {**sent, "name": "Mine"}, first["fingerprint"])
    assert status == 412 and answer["detail"]["fingerprint"] == second["fingerprint"]
    assert (await server.put(pid, {**sent, "name": "Mine"}))[0] == 412
    assert await server.get(pid) == (second["fingerprint"], other)


async def test_every_edit_on_the_website_is_noticed(server):
    pid, sent = new_id(), _project()
    base = (await server.put(pid, sent))[1]["fingerprint"]
    wid, node = sent["workflows"][0]["id"], sent["nodes"][0]["id"]
    seen = {base}
    for method, url, body in (
        ("PUT", f"/nodes/{node}", {"location_x": 40}),
        ("PUT", f"/nodes/{node}", {"params": {"dataset_name": "wine"}}),
        ("PUT", f"/workflows/{pid}/{wid}", {"name": "Renamed"}),
        ("PUT", f"/projects/{pid}", {"name": "Renamed"}),
        ("DELETE", f"/nodes/{node}", None),
    ):
        r = await server.c.request(method, f"/api/v1{url}", json=body, headers=server.h)
        assert r.status_code == 200, r.text
        now, _ = await server.get(pid)
        assert now not in seen, url
        seen.add(now)
        assert (await server.put(pid, {**sent, "name": "Mine"}, base))[0] == 412


async def test_what_was_deleted_does_not_come_back(server):
    pid, sent = new_id(), _project()
    base = (await server.put(pid, sent))[1]["fingerprint"]
    assert await server.delete(pid, "something older") == 412
    assert await server.delete(pid, base) == 204
    assert await server.delete(pid, base) == 204  # again, as the first answer was lost
    assert await server.state() == {"projects": [], "deleted": [pid]}
    assert (await server.put(pid, {**sent, "name": "Late"}, base))[0] == 410
    # Unless the user wants it back.
    assert (await server.put(pid, sent))[0] == 200
    assert (await server.state())["deleted"] == []

    # Every way of deleting on the website leaves a mark too.
    empty = new_id()
    await server.put(empty, _project(nodes=[]))
    await server.c.delete("/api/v1/projects/delete-empty", headers=server.h)
    await server.c.post("/api/v1/projects/bulk-delete", json={"ids": [pid]}, headers=server.h)
    assert await server.state() == {"projects": [], "deleted": sorted([pid, empty])}


async def test_another_account_sees_and_changes_nothing(server, client, user_b):
    pid, sent = new_id(), _project()
    base = (await server.put(pid, sent))[1]["fingerprint"]
    b = Server(client, user_b["headers"])
    assert await b.state() == {"projects": [], "deleted": []}
    assert (await client.get(f"{SYNC}/{pid}", headers=b.h)).status_code == 404
    assert (await b.put(pid, _project(), base))[0] == 400
    assert await b.delete(pid, base) == 204  # as for one that is not there
    # Nor with parts that have the ids of somebody else's.
    assert (await b.put(new_id(), sent))[0] == 400
    stolen = _project()
    stolen["nodes"][0]["id"] = sent["nodes"][0]["id"]
    assert (await b.put(new_id(), stolen))[0] == 400
    assert await server.get(pid) == (base, sent)
    assert await b.state() == {"projects": [], "deleted": []}


async def test_a_design_that_cannot_be_stored_is_refused(server):
    def broken(change):
        design = _project()
        change(design, design["nodes"][0])
        return design

    for change in (
        lambda d, n: n.update(node_name="no_such_node"),
        lambda d, n: n.update(workflow_id=new_id()),
        lambda d, n: n.update(parent_id=d["nodes"][1]["id"]),
        lambda d, n: n.update(id=d["nodes"][1]["id"]),
        lambda d, n: n["params"].update(note="a\0b"),
        lambda d, n: n.update(result="pickled"),
    ):
        assert (await server.put(new_id(), broken(change)))[0] == 422
    for path in (r"C:\Users\me\data.csv", "/home/me/data.csv"):
        design = broken(lambda d, n: n["params"].update(dataset_path=path))
        assert (await server.put(new_id(), design))[0] == 400
    assert (await server.state())["projects"] == []


async def test_results_stay_where_nothing_changed(server, used):  # noqa: F811
    f = used
    before, _ = await server.get(f.pid)
    status, steps = await f.run()
    assert status == "completed", steps
    base, design = await server.get(f.pid)
    assert base == before  # a run changes nothing of the design

    for node in design["nodes"]:
        if node["id"] == f.ids["test"]:
            node["params"] = {**node["params"], "metric": "f1"}
        if node["id"] == f.ids["digits"]:
            node["gui_meta"]["location_x"] = 999
    status, answer = await server.put(f.pid, design, base)
    assert status == 200, answer
    assert (await f.get("digits"))["status"] == "completed"
    assert (await f.get("test"))["status"] == "pending"


async def test_a_subflow_goes_along_with_its_versions(server, used, client, user_b):  # noqa: F811
    """Everything of one account, sent to an empty one: the ids are new, all else is the same."""
    import json

    f = used
    state = await server.state()
    assert {p["kind"] for p in state["projects"]} == {"project", "subflow"}
    found = {p["id"]: (await server.get(p["id"]))[1] for p in state["projects"]}
    assert found[f.subflow_id]["versions"][0]["number"] == 1

    text = json.dumps(found)
    ids = {
        part["id"]
        for d in found.values()
        for k in ("workflows", "nodes", "versions")
        for part in d[k]
    }
    ids |= {n["id"] for d in found.values() for v in d["versions"] for n in v["nodes"]}
    for old in ids | set(found):
        text = text.replace(old, new_id())
    b = Server(client, user_b["headers"])
    for pid, design in json.loads(text).items():
        for part in ("workflows", "nodes", "versions"):
            design[part].sort(key=lambda p: p["id"])
        status, answer = await b.put(pid, design)
        assert status == 200, answer
        assert await b.get(pid) == (answer["fingerprint"], design)
        if any(n["node_name"] == "subflow" for n in design["nodes"]):
            # The frame leaves, and what was in it stays, as when the user unpacks it.
            frame = next(n["id"] for n in design["nodes"] if n["node_name"] == "subflow")
            design["nodes"] = [n for n in design["nodes"] if n["id"] != frame]
            for node in design["nodes"]:
                node["parent_id"] = node["origin_id"] = None
            status, answer = await b.put(pid, design, answer["fingerprint"])
            assert status == 200, answer
            assert await b.get(pid) == (answer["fingerprint"], design)


async def test_a_running_project_is_not_changed(make_flow, server):
    f = await make_flow()
    await f.add("data", "data_loader", params={"dataset_name": "iris"})
    base, design = await server.get(f.pid)
    r = await f.c.post(f"/api/v1/workflows/{f.pid}/{f.wid}/run", json=[], headers=f.h)
    assert r.status_code == 200
    assert (await server.put(f.pid, {**design, "name": "New"}, base))[0] == 409


def test_paths_stay_on_their_computer():
    mine = {"dataset_path": r"C:\Users\me\data.csv", "files": {"a": "/home/me/x.csv"}, "k": 1}
    sent = _without_paths(mine)
    assert sent == {"dataset_path": "data.csv", "files": {"a": "x.csv"}, "k": 1}
    assert _with_my_paths({**sent, "k": 2}, mine) == {**mine, "k": 2}
    assert _with_my_paths({**sent, "dataset_path": "new.csv"}, mine)["dataset_path"] == "new.csv"
    assert _without_paths({"dataset_path": "folder/data.csv"})["dataset_path"] == "folder/data.csv"


def test_a_number_is_the_same_however_it_is_written():
    assert fingerprint({"a": [2.0, {"b": 1}]}) == fingerprint({"a": [2, {"b": 1.0}]})
    assert fingerprint({"a": True}) != fingerprint({"a": 1})
    assert project_sync._plain(0.5) == 0.5


async def test_changes_are_seen_without_reading_the_projects(client, server, user_b):
    async def changes(headers=server.h):
        r = await client.get("/api/v1/sync/changes", headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    assert (await client.get("/api/v1/sync/changes")).status_code == 401
    pid, other, design = new_id(), new_id(), _project()
    _, answer = await server.put(pid, design)
    await server.put(other, _project())
    before = await changes()
    assert before.keys() == {pid, other} and before == await changes()
    assert await changes(user_b["headers"]) == {}

    await asyncio.sleep(1.1)  # SQLite keeps no parts of a second
    moved = copy.deepcopy(design)
    moved["nodes"][0]["gui_meta"] = {"location_x": 5, "location_y": 5}
    assert (await server.put(pid, moved, answer["fingerprint"]))[0] == 200
    after = await changes()
    assert after[pid] != before[pid] and after[other] == before[other]
