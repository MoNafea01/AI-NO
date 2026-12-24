"""Two computers of one user that keep their projects the same through the server."""

import asyncio
import copy
import os

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from starlette.testclient import TestClient

from app.core.ids import new_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow, WorkflowRun
from app.db.sql.setup import make_async_engine, make_engine, prepare_local_database
from app.engine.repositories import db
from app.services import offline
from app.services import sync as sync_module
from app.services.account import AccountError
from app.services.local_edition import prepare_local_content
from app.services.projects.copy import copy_project
from app.services.projects.design import Design, fingerprint
from app.services.projects.store import delete_projects, designs, put_design
from app.services.sync import ProjectSync, SyncError

from .test_sync import SYNC, Server, _project


class Link:
    """In place of ``AccountLink``: straight to the server under test."""

    def __init__(self, app, headers):
        self.client, self.headers, self.away, self.email = TestClient(app), headers, False, "a@b.c"
        self.asked = []

    def who(self):
        return (self.email, "http://test") if self.email else None

    def request(self, who, method, path, body=None):
        if self.away:
            raise AccountError("The AI-NO server can't be reached", 503)
        self.asked.append(method)
        r = self.client.request(method, f"/api/v1{path}", json=body, headers=self.headers)
        return r.status_code, r.json() if r.content else None


class Computer:
    def __init__(self, file, link):
        url = f"sqlite:///{file.as_posix()}"
        prepare_local_database(url)
        self.engine = make_async_engine(
            url.replace("sqlite", "sqlite+aiosqlite"), poolclass=NullPool
        )
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)
        self.sync_engine = make_engine(url, poolclass=NullPool)
        self.link, self.sync = link, ProjectSync(link)
        self.sync._db = self.db

    def use(self):
        db._SyncSessionLocal = sessionmaker(
            bind=self.sync_engine, autoflush=False, expire_on_commit=False
        )

    async def round(self):
        self.use()
        for _ in range(3):  # as it does by itself while something is left
            await self.sync.run()
            if not self.sync._again:
                break

    async def all(self):
        return await designs(self.db, await self.sync._user())

    async def put(self, pid, design, base=None):
        found = Design.model_validate(design)
        return await put_design(self.db, await self.sync._user(), pid, found, base)

    async def edit(self, pid, change):
        design = copy.deepcopy((await self.all())[pid])
        base = fingerprint(design)
        change(design)
        await self.put(pid, design, base)

    async def rename(self, pid, name):
        await self.edit(pid, lambda d: d.update(name=name))

    async def names(self):
        return sorted(d["name"] for d in (await self.all()).values())

    async def delete(self, pid):
        self.use()
        await delete_projects(self.db, await self.sync._user(), [pid])

    async def status(self, pid):
        state = await self.sync.state()
        return next((p["status"] for p in state["projects"] if p["id"] == pid), None)


@pytest_asyncio.fixture
async def computers(app, client, user_a, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_SyncSessionLocal", db._SyncSessionLocal)  # put back afterwards
    found = [Computer(tmp_path / f"{n}.db", Link(app, user_a["headers"])) for n in "ab"]
    for computer in found:
        await prepare_local_content(computer.db)
    yield found
    for computer in found:
        await computer.engine.dispose()
        computer.sync_engine.dispose()


@pytest_asyncio.fixture
async def shared(computers):
    """A project that is the same on both."""
    a, b = computers
    pid = new_id()
    await a.put(pid, _project())
    await a.sync.switch(pid, True)
    await a.round()
    await b.round()
    assert await a.all() == await b.all() != {}
    assert await a.status(pid) == await b.status(pid) == "synced"
    return pid


async def test_nothing_is_sent_without_being_asked(computers, client, user_a):
    a, _ = computers
    await a.put(new_id(), _project())
    await a.round()
    assert set(a.link.asked) == {"GET"}
    assert (await a.sync.state())["projects"] == []
    assert "not started" in (await a.sync.state())["server_compute"]["reason"]
    a.link.email = None
    a.link.asked.clear()
    await a.round()
    assert a.link.asked == []  # nobody is signed in
    with pytest.raises(SyncError):
        await a.sync.switch(new_id(), True)


async def test_edits_go_to_the_other_computer_and_back(computers, shared):
    a, b = computers
    await a.rename(shared, "From A")
    assert await a.status(shared) == "waiting"
    await a.round()
    await b.round()
    assert await b.names() == ["From A"]
    before = (await b.sync.state())["projects"][0]["received"]
    await b.edit(shared, lambda d: d["nodes"].pop(0) and d["nodes"][0].update(in_ports={}))
    await b.round()
    assert (await b.sync.state())["projects"][0]["received"] == before  # its own edit
    await a.round()
    assert await a.all() == await b.all()
    # With nothing new, nothing is written on either side.
    a.link.asked.clear()
    await a.round()
    assert a.link.asked == ["GET"]


async def test_edits_without_the_server_are_sent_later(computers, shared):
    a, b = computers
    a.link.away = True
    await a.rename(shared, "On the train")
    await a.round()
    state = await a.sync.state()
    assert state["error"] and await a.status(shared) == "waiting"
    a.link.away = False
    await a.round()
    await b.round()
    assert await b.names() == ["On the train"] and await a.status(shared) == "synced"
    assert not (await a.sync.state())["error"]


@pytest.mark.parametrize("keep", ["here", "server", "both"])
async def test_a_change_on_both_sides_is_for_the_user_to_choose(computers, shared, keep):
    a, b = computers
    await a.rename(shared, "From A")
    await b.rename(shared, "From B")
    await a.round()
    await b.round()
    await b.round()
    assert await b.status(shared) == "changed"
    assert await b.names() == ["From B"]  # nothing was overwritten
    b.use()
    await b.sync.resolve(shared, keep)
    await b.round()
    await a.round()
    assert await b.status(shared) == await a.status(shared) == "synced"
    name = {"here": "From B", "server": "From A", "both": "From A"}[keep]
    assert await a.names() == [name]
    mine = ["From B (from this computer)"] if keep == "both" else []
    assert await b.names() == [name, *mine]
    with pytest.raises(SyncError):
        await b.sync.resolve(shared, keep)


async def test_deleting_everywhere(computers, shared):
    a, b = computers
    await a.delete(shared)
    await a.round()
    await b.round()
    assert await b.all() == {} == await a.all()
    assert (await b.sync.state())["projects"] == []


async def test_a_deletion_does_not_take_away_newer_edits(computers, shared):
    a, b = computers
    await b.rename(shared, "Still needed")
    await a.delete(shared)
    await a.round()
    await b.round()
    assert await b.status(shared) == "deleted" and await b.names() == ["Still needed"]
    await b.sync.resolve(shared, "here")
    await b.round()
    await a.round()
    assert await a.names() == ["Still needed"]

    # The other way round: the edit was there first.
    await b.rename(shared, "Edited first")
    await b.round()
    await a.delete(shared)
    await a.round()
    assert await a.names() == ["Edited first"]


async def test_deleting_on_this_computer_only(computers, shared):
    a, b = computers
    await a.sync.switch(shared, False)
    await a.delete(shared)
    await a.round()
    await b.rename(shared, "Goes on")
    await b.round()
    await a.round()
    assert await a.all() == {}
    assert [p["id"] for p in (await a.sync.state())["elsewhere"]] == [shared]
    await a.sync.switch(shared, True)
    await a.round()
    assert await a.names() == ["Goes on"]


async def test_stopping_and_starting_again(computers, shared):
    a, b = computers
    await a.sync.switch(shared, False)
    await a.rename(shared, "Only here")
    await a.round()
    await b.round()
    assert await b.names() == ["From my computer"] and await a.status(shared) is None
    await a.sync.switch(shared, True)
    await a.round()
    await b.round()
    assert await b.names() == ["Only here"]
    # Deleted everywhere while it was off here: starting again brings it back, it is not lost here.
    await a.sync.switch(shared, False)
    await b.delete(shared)
    await b.round()
    await a.round()
    await a.sync.switch(shared, True)
    await a.round()
    await b.round()
    assert await a.names() == await b.names() == ["Only here"]


async def _with_subflow(a):
    """A project that uses a subflow with two versions."""
    sub, pid = new_id(), new_id()
    w, n = new_id(), new_id()
    node = {"id": n, "node_name": "splitter", "params": {}, "in_ports": {}, "gui_meta": {}}
    version = {
        "id": new_id(),
        "number": 1,
        "note": "",
        "nodes": [node],
        "inputs": [],
        "outputs": [],
    }
    changed = {**node, "params": {"test_size": 0.4}}
    second = {**version, "id": new_id(), "number": 2, "nodes": [changed]}
    await a.put(
        sub,
        _project(
            kind="subflow",
            name="Steps",
            workflows=[{"id": w, "name": "Subflow", "description": ""}],
            nodes=[{**node, "workflow_id": w}],
            versions=[version, second],
        ),
    )
    design = _project()
    place = {"workflow_id": design["workflows"][0]["id"], "in_ports": {}, "gui_meta": {}}
    frame = new_id()
    params = {"subflow_id": sub, "version": 1, "files": {}}
    design["nodes"] += [
        {"id": frame, "node_name": "subflow", "params": params, **place},
        {"id": new_id(), "node_name": "splitter", "params": {}, "parent_id": frame, "origin_id": n}
        | place,
    ]
    await a.put(pid, design)
    return sub, pid, n


async def test_a_project_brings_its_subflows(computers, client, user_a):
    a, b = computers
    sub, pid, _ = await _with_subflow(a)
    await a.sync.switch(pid, True)
    await a.round()
    await b.round()
    assert await b.all() == await a.all() and len(await b.all()) == 2
    needed = {p["id"]: p["needed"] for p in (await b.sync.state())["projects"]}
    assert needed == {sub: True, pid: False}
    with pytest.raises(SyncError):
        await a.sync.switch(sub, False)

    # Both of a copy's versions and frames are its own.
    b.use()
    for old in (sub, pid):
        copied = await copy_project(b.db, old, "Copy")
        made = (await b.all())[copied]
        old = (await b.all())[old]
        assert [len(made[k]) for k in ("nodes", "versions")] == [
            len(old[k]) for k in ("nodes", "versions")
        ]
        assert not {x["id"] for x in made["nodes"]} & {x["id"] for x in old["nodes"]}
        assert {v["number"]: v["nodes"][0]["params"] for v in made["versions"]} == {
            v["number"]: v["nodes"][0]["params"] for v in old["versions"]
        }

    # Deleting the subflow everywhere leaves its nodes in the project, on both.
    await a.delete(sub)
    await a.round()
    await b.round()
    assert await a.status(pid) == await b.status(pid) == "synced"
    assert (await a.all())[pid] == (await b.all())[pid]
    assert not any(x["node_name"] == "subflow" for x in (await b.all())[pid]["nodes"])
    assert (await client.get(SYNC, headers=user_a["headers"])).json()["deleted"] == [sub]


async def test_a_running_project_waits(computers, shared):
    a, b = computers
    await a.rename(shared, "New")
    await a.round()
    async with b.db() as session:
        wid = (await b.all())[shared]["workflows"][0]["id"]
        run = WorkflowRun(id=new_id(), workflow_id=wid, status="running")
        session.add(run)
        await session.commit()
        await b.round()
        assert await b.names() == ["From my computer"] and b.sync._again
        await session.delete(run)
        await session.commit()
    await b.round()
    assert await b.names() == ["New"]


async def test_files_keep_their_place_and_results_stay(computers, shared):
    a, b = computers
    here = os.path.abspath("data.csv")
    async with a.db() as session:
        node = next(
            n for n in await session.scalars(Node.__table__.select().with_only_columns(Node.id))
        )
        row = await session.get(Node, node)
        row.params = {**row.params, "dataset_path": here}
        row.status = "completed"
        await session.commit()
    await a.round()
    await b.round()
    sent = next(n for n in (await b.all())[shared]["nodes"] if n["id"] == node)
    assert sent["params"]["dataset_path"] == "data.csv"
    await b.rename(shared, "Moved")
    await b.round()
    await a.round()
    async with a.db() as session:
        row = await session.get(Node, node)
        assert (row.params["dataset_path"], row.status) == (here, "completed")
        assert (await session.get(Project, shared)).name == "Moved"
        assert (await session.get(Workflow, row.workflow_id)).name == "Main"


async def test_one_project_that_is_refused_does_not_stop_the_others(computers, shared, monkeypatch):
    a, b = computers
    bad = new_id()
    await a.put(bad, _project(name="Bad"))
    await a.sync.switch(bad, True)
    ask = a.link.request

    def refusing(who, method, path, body=None):
        for project in body["projects"] if method == "POST" else []:
            if project["id"] == bad:
                project["design"]["nodes"][0]["node_name"] = "nothing"
        return ask(who, method, path, body)

    monkeypatch.setattr(a.link, "request", refusing)
    await a.rename(shared, "Good")
    await a.round()
    state = {p["id"]: p for p in (await a.sync.state())["projects"]}
    assert (state[bad]["status"], state[bad]["problem"]) == (
        "problem",
        "Unknown node: 'nothing'",
    )
    assert state[shared]["status"] == "synced"
    monkeypatch.undo()
    a.use()
    await a.round()
    assert await a.status(bad) == "synced"


async def test_what_the_website_makes_comes_here(computers, client, user_a):
    server = Server(client, user_a["headers"])
    pid = new_id()
    await server.put(pid, _project(name="On the website"))
    a, _ = computers
    await a.round()
    assert await a.names() == ["On the website"] and await a.status(pid) == "synced"


async def test_an_open_page_sees_changes_from_elsewhere_by_itself(computers, shared, monkeypatch):
    a, b = computers
    monkeypatch.setattr(sync_module, "_LOOK", 0.1)
    monkeypatch.setattr(sync_module, "_QUIET", 0.01)
    b.use()
    b.sync.start(b.db)
    try:
        await asyncio.sleep(0.5)  # its first round

        async def rename(name):
            await asyncio.sleep(1.1)  # SQLite keeps no parts of a second
            await a.rename(shared, name)
            await a.sync.run()

        async def arrives(name, looking):
            for _ in range(20):
                if looking:
                    await b.sync.state()
                if name in await b.names():
                    return True
                await asyncio.sleep(0.1)
            return False

        await rename("seen")
        assert await arrives("seen", looking=True)
        b.sync._watched = float("-inf")
        b.link.asked.clear()
        await rename("not looked for")
        assert not await arrives("not looked for", looking=False)
        assert b.link.asked == []  # the server is left alone
    finally:
        await b.sync.stop()


async def test_new_projects_are_synced_by_themselves(computers, shared):
    a, b = computers
    old = new_id()
    await a.put(old, _project(name="Old"))
    await a.round()
    assert not (await a.sync.state())["sync_new"]
    await a.sync.switch_new(True)
    assert (await a.sync.state())["sync_new"]
    new = new_id()
    await a.put(new, _project(name="New"))
    await a.round()
    await b.round()
    assert await a.status(new) == "synced" and await a.status(old) is None
    assert "New" in await b.names() and "Old" not in await b.names()

    await a.sync.switch(new, False)  # one can still be stopped
    await a.round()
    assert await a.status(new) is None

    a.link.email = "other@b.c"  # who did not choose it
    assert not (await a.sync.state())["sync_new"]
    a.link.email = "a@b.c"
    await a.sync.switch_new(False)
    later = new_id()
    await a.put(later, _project(name="Later"))
    await a.round()
    assert await a.status(later) is None
    a.link.email = None
    with pytest.raises(SyncError):
        await a.sync.switch_new(True)


async def test_everything_here_is_synced_at_once(computers, shared):
    a, b = computers
    stopped, never = new_id(), new_id()
    await a.put(stopped, _project(name="Stopped"))
    await a.sync.switch(stopped, True)
    await a.round()
    await b.round()
    await a.sync.switch(stopped, False)
    await b.delete(stopped)  # from the server too
    await b.round()
    await a.put(never, _project(name="Never"))
    await a.round()
    assert [p["name"] for p in (await a.sync.state())["only_here"]] == ["Stopped", "Never"]
    a.link.away = True
    with pytest.raises(AccountError):
        await a.sync.switch_all()
    a.link.away = False
    await a.sync.switch_all()
    await a.round()
    await b.round()
    state = await a.sync.state()
    assert state["only_here"] == [] and {p["status"] for p in state["projects"]} == {"synced"}
    assert await a.names() == await b.names() and {"Stopped", "Never"} <= set(await b.names())


async def test_many_projects_need_few_requests(computers, monkeypatch):
    a, _ = computers
    for i in range(7):
        await a.put(new_id(), _project(name=f"Number {i}"))
    monkeypatch.setattr(sync_module, "_MANY", 3)
    await a.sync.switch_all()
    ask, seen = a.link.request, []

    def counting(who, method, path, body=None):
        if method == "POST":
            seen.append(len(body["projects"]))
            if len(seen) == 3:
                raise AccountError("The AI-NO server can't be reached", 503)
        return ask(who, method, path, body)

    async def synced():
        found = (await a.sync.state())["projects"]
        return sum(p["status"] == "synced" for p in found), len(found)

    monkeypatch.setattr(a.link, "request", counting)
    await a.round()
    assert seen[:3] == [3, 3, 1] and (await a.sync.state())["error"] is None
    assert seen[3:] == [1] and await synced() == (7, 7)  # it went on where it was

    # A server that takes less than others: each alone, and one of them is still too large.
    big = [new_id(), new_id()]
    for pid in big:
        await a.put(pid, _project(name="Big"))
        await a.sync.switch(pid, True)

    def small(who, method, path, body=None):
        if method == "POST" and (len(body["projects"]) > 1 or body["projects"][0]["id"] == big[1]):
            return 413, {"detail": "This project is too large for the server"}
        return ask(who, method, path, body)

    monkeypatch.setattr(a.link, "request", small)
    await a.round()
    assert await synced() == (8, 9) and await a.status(big[1]) == "problem"

    monkeypatch.setattr(sync_module, "_SIZE", 1)  # as large as a request may be
    seen.clear()
    monkeypatch.setattr(a.link, "request", counting)
    await a.rename(big[0], "Bigger")
    await a.round()
    assert seen == [1, 1] and await synced() == (9, 9)


async def test_what_is_still_on_its_way_is_counted(computers, monkeypatch):
    a, b = computers
    pids = [new_id() for _ in range(3)]
    for pid in pids:
        await a.put(pid, _project())
    await a.sync.switch_all()
    await a.round()
    b.use()
    ask, seen = b.link.request, []

    def one_only(who, method, path, body=None):
        if path.startswith("/sync/projects/"):
            seen.append(path)
            if len(seen) > 1:
                raise AccountError("The AI-NO server can't be reached", 503)
        return ask(who, method, path, body)

    monkeypatch.setattr(b.link, "request", one_only)
    await b.round()
    state = await b.sync.state()
    assert (len(state["projects"]), state["coming"]) == (1, 2)
    monkeypatch.setattr(b.link, "request", ask)
    await b.round()
    state = await b.sync.state()
    assert (len(state["projects"]), state["coming"]) == (3, 0)
    await b.delete(pids[0])
    assert (await b.sync.state())["coming"] == 0


async def test_an_older_server_is_named_as_the_reason(computers, monkeypatch):
    a, _ = computers
    await a.put(new_id(), _project())
    await a.sync.switch_all()
    ask = a.link.request
    monkeypatch.setattr(
        a.link,
        "request",
        lambda who, method, *rest: (405, {}) if method == "POST" else ask(who, method, *rest),
    )
    await a.round()
    assert "older version" in (await a.sync.state())["error"]


async def test_working_offline(computers, shared):
    a, b = computers
    other = new_id()
    await a.put(other, _project(name="Other"))
    await a.sync.switch(other, True)
    await a.round()
    await b.round()

    offline.switch(True)
    a.link.asked.clear()
    await a.rename(shared, "Edited offline")
    await a.rename(other, "Edited offline too")
    await a.round()
    await a.sync.state()
    assert not await a.sync._changed_there()
    assert a.link.asked == []
    state = await a.sync.state()
    assert state["error"] is None and await a.status(shared) == "waiting"

    offline.switch(False)
    await b.rename(other, "Edited elsewhere")
    await b.round()
    await a.round()
    await b.round()
    assert await a.status(shared) == "synced" and "Edited offline" in await b.names()
    assert await a.status(other) == "changed"  # for the user to choose


async def test_nobody_looking_means_no_questions(computers, shared, monkeypatch):
    a, _ = computers
    for name, value in (("_LOOK", 0.05), ("_QUIET", 0.01), ("_IDLE", 0.2)):
        monkeypatch.setattr(sync_module, name, value)
    a.use()
    a.sync.start(a.db)
    try:
        while not a.link.asked:  # its first round
            await asyncio.sleep(0.05)
        a.sync._watched = float("-inf")
        asked = -1
        while asked != len(a.link.asked):  # what had begun before ends
            asked = len(a.link.asked)
            await asyncio.sleep(0.5)
        a.link.asked.clear()
        await asyncio.sleep(1)
        assert a.link.asked == []
    finally:
        await a.sync.stop()


async def test_a_guest_who_signs_in_can_sync_what_is_here(computers):
    a, _ = computers
    a.link.email = None
    pid = new_id()
    await a.put(pid, _project())
    await a.round()
    a.link.email = "a@b.c"
    await a.sync.switch(pid, True)
    await a.round()
    assert await a.status(pid) == "synced"


async def test_a_project_of_another_account_is_copied_for_this_one(computers, user_b):
    a, _ = computers
    first = dict(a.link.headers)

    def sign_in(email, headers):
        a.link.email, a.link.headers = email, headers

    def uses(design):
        return next(n["params"] for n in design["nodes"] if n["node_name"] == "subflow")

    sub, pid, inner = await _with_subflow(a)
    await a.sync.switch(pid, True)
    await a.round()
    before = await a.all()
    # One that only the second account syncs, but with the subflow of the first.
    other = await copy_project(a.db, pid, "Mine")

    sign_in("second@b.c", user_b["headers"])
    for project in (pid, other):
        await a.sync.switch(project, True)
    await a.round()
    assert await a.status(pid) == await a.status(sub) == "other_account"
    assert await a.status(other) == "synced"
    for wrong in (other, sub):  # not another account's; and it goes along with the project
        with pytest.raises(SyncError):
            await a.sync.copy(wrong)
    a.link.email = None
    assert await a.status(pid) == await a.status(sub) == "synced"  # for a guest: of the first
    sign_in("second@b.c", user_b["headers"])

    await a.sync.copy(pid)
    await a.round()
    state = await a.sync.state()
    assert {p["status"] for p in state["projects"]} == {"synced"} and len(state["projects"]) == 3
    assert {p["id"] for p in state["only_here"]} == {sub, pid}
    now = await a.all()
    assert {k: now[k] for k in before} == before  # those of the first account are as they were
    made = {d["name"]: (k, d) for k, d in now.items()}
    new_sub, new_net = made["Steps (copy)"]
    origins = {n["id"] for v in new_net["versions"] for n in v["nodes"]}
    for name in ("From my computer (copy)", "Mine"):
        design = made[name][1]
        assert uses(design)["subflow_id"] == new_sub
        assert {n["origin_id"] for n in design["nodes"] if n["parent_id"]} == origins != {inner}
    with pytest.raises(SyncError):
        await a.sync.copy(pid)

    # The first account goes on with its own.
    sign_in("a@b.c", first)
    await a.rename(pid, "Still the first's")
    await a.round()
    assert await a.status(pid) == await a.status(sub) == "synced"


async def test_a_subflow_of_another_account_can_be_copied_alone(computers, user_b):
    a, _ = computers
    sub, pid, _ = await _with_subflow(a)
    await a.sync.switch(pid, True)
    await a.round()
    mine = await copy_project(a.db, pid, "Mine")
    a.link.email, a.link.headers = "second@b.c", user_b["headers"]
    await a.sync.switch(mine, True)
    await a.round()
    assert await a.status(sub) == "other_account" and await a.status(mine) == "synced"
    await a.sync.copy(sub)
    await a.round()
    state = await a.sync.state()
    assert {p["status"] for p in state["projects"]} == {"synced"} and len(state["projects"]) == 2
