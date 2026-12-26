"""One project on several computers, through the server."""

import asyncio
import copy
from contextlib import contextmanager

import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.core.ids import new_id
from app.services.projects.design import fingerprint, plain, with_my_paths, without_paths

from .test_subflow_use import used  # noqa: F401 - a fixture
from .test_subflows import drawn  # noqa: F401 - a fixture

SYNC = "/api/v1/sync/projects"


class Server:
    def __init__(self, client, headers):
        self.c, self.h = client, headers

    async def state(self):
        found = (await self.c.get(SYNC, headers=self.h)).json()
        del found["compute"]  # see test_images_and_networks.py
        assert found.pop("can_run") is True
        assert found.pop("can_serve") is False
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


async def test_savers_and_loaders_of_an_older_version_keep_their_cables(server):
    """AI-NO 0.5.0 had two ports on each, and may still be on another computer."""
    pid, sent = new_id(), _project()
    loader, saver = sent["nodes"]
    loader |= {"node_name": "node_loader", "params": {"node_path": "x.csv"}}
    saver |= {"node_name": "node_saver", "params": {}, "in_ports": {"Data": f"{loader['id']}:data"}}
    inside = [
        {k: n[k] for k in ("id", "node_name", "params", "in_ports", "gui_meta")}
        for n in sent["nodes"]
    ]
    sent["versions"] = [
        {"id": new_id(), "number": 1, "note": "", "nodes": inside, "inputs": [], "outputs": []}
    ]
    status, first = await server.put(pid, copy.deepcopy(sent))
    assert status == 200, first
    fingerprint, kept = await server.get(pid)
    assert fingerprint == first["fingerprint"]
    new = {"Result": f"{loader['id']}:result"}
    assert kept["nodes"][1]["in_ports"] == kept["versions"][0]["nodes"][1]["in_ports"] == new
    # What is new already stays as it is.
    assert (await server.put(pid, kept, fingerprint))[1]["fingerprint"] == fingerprint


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
    assert (await b.put(pid, _project(), base))[0] == 403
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
    sent = without_paths(mine)
    assert sent == {"dataset_path": "data.csv", "files": {"a": "x.csv"}, "k": 1}
    assert with_my_paths({**sent, "k": 2}, mine) == {**mine, "k": 2}
    assert with_my_paths({**sent, "dataset_path": "new.csv"}, mine)["dataset_path"] == "new.csv"
    assert without_paths({"dataset_path": "folder/data.csv"})["dataset_path"] == "folder/data.csv"


def test_a_number_is_the_same_however_it_is_written():
    assert fingerprint({"a": [2.0, {"b": 1}]}) == fingerprint({"a": [2, {"b": 1.0}]})
    assert fingerprint({"a": True}) != fingerprint({"a": 1})
    assert plain(0.5) == 0.5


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


@contextmanager
def _queries():
    found = []

    def note(connection, cursor, statement, *_):
        found.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        yield found
    finally:
        event.remove(Engine, "before_cursor_execute", note)


async def test_many_are_stored_together_and_a_wrong_one_alone_is_refused(server, user_b):
    async def send(*projects):
        projects = [{"id": p, "design": d, "base": b} for p, d, b in projects]
        r = await server.c.post(SYNC, json={"projects": projects}, headers=server.h)
        return r.status_code, r.json()

    old, first = new_id(), _project()
    base = (await server.put(old, first))[1]["fingerprint"]
    foreign = new_id()
    other = Server(server.c, user_b["headers"])
    assert (await other.put(foreign, _project()))[0] == 200

    good, twin, unknown, path, gone = (new_id() for _ in range(5))
    sent = _project(name="Good")
    wrong, on_disk = _project(), _project()
    wrong["nodes"][0]["node_name"] = "nothing"
    on_disk["nodes"][0]["params"]["dataset_path"] = "C:/mine/a.csv"
    status, answers = await send(
        (good, sent, None),
        (twin, sent, None),  # with the ids of the one before
        (unknown, wrong, None),
        (path, on_disk, None),
        (gone, _project(), "something"),
        (foreign, _project(), None),
        (old, {**first, "name": "Mine"}, "something older"),
    )
    assert status == 200
    assert [a["status"] for a in answers] == [200, 400, 422, 400, 410, 403, 412]
    assert answers[2]["detail"].endswith("Unknown node: 'nothing'")
    assert answers[6]["fingerprint"] == base
    assert {p["name"] for p in (await server.state())["projects"]} == {"Good", first["name"]}
    assert (await server.get(good))[0] == answers[0]["fingerprint"]

    status, answers = await send((old, {**first, "name": "Mine"}, base), (good, sent, None))
    assert [a["status"] for a in answers] == [200, 200]
    assert (await server.get(old))[1]["name"] == "Mine"
    assert (await send((old, first, base), (old, first, base)))[0] == 400
    assert (await send(*[(new_id(), first, None)] * 51))[0] == 422

    with _queries() as one:
        await send((new_id(), _project(), None))
    with _queries() as many:
        status, answers = await send(*[(new_id(), _project(), None) for _ in range(50)])
    assert {a["status"] for a in answers} == {200} and len(many) <= len(one) + 2


async def test_what_did_not_change_is_not_read_again(server):
    pid, other = new_id(), new_id()
    sent = _project()
    await server.put(pid, sent)
    await server.put(other, _project())
    await asyncio.sleep(3.1)  # just edited is not remembered yet
    before = await server.state()
    with _queries() as asked:
        assert await server.state() == before
    assert not [q for q in asked if "nodes.params" in q]

    node = sent["nodes"][0]["id"]
    for method, url, body in (
        ("PUT", f"/nodes/{node}", {"location_x": 41}),
        ("PUT", f"/nodes/{node}", {"location_x": 42}),  # in the same second
        ("DELETE", f"/nodes/{node}", None),
        ("PUT", f"/projects/{pid}", {"description": "New"}),
    ):
        r = await server.c.request(method, f"/api/v1{url}", json=body, headers=server.h)
        assert r.status_code == 200, r.text
        now = {p["id"]: p["fingerprint"] for p in (await server.state())["projects"]}
        assert now[pid] == (await server.get(pid))[0]
        assert now[other] == {p["id"]: p["fingerprint"] for p in before["projects"]}[other]
    assert await server.delete(pid, now[pid]) == 204
    assert [p["id"] for p in (await server.state())["projects"]] == [other]
