"""Keeps the projects that the user chose the same as on the server (local edition).

``base`` is what a project was when both sides were last the same. A side that is something else
now has changed since; if both have, nothing is overwritten and the user chooses. See
``projects/design.py`` for what is compared.
"""

import asyncio
import json
import logging
import time
from collections.abc import Iterable

from pydantic import ValidationError
from sqlalchemy import delete, select

from app.core.catalog import SUBFLOW_FRAME
from app.core.ids import new_id
from app.db.sql.models.deleted_project import DeletedProject
from app.db.sql.models.project import Project
from app.db.sql.models.synced_project import SyncedProject
from app.db.sql.models.workflow import Workflow
from app.db.sql.repositories.user import UserRepository
from app.db.sql.repositories.workflow import WorkflowRunRepository
from app.services import offline
from app.services.account import AccountError, account_link
from app.services.projects.copy import copy_project, copy_together
from app.services.projects.design import Design, DesignError, fingerprint
from app.services.projects.store import ChangedError, delete_projects, designs, put_design
from app.services.subflows.update import RunningError

logger = logging.getLogger(__name__)

_QUIET = 1  # seconds without an edit before sending
_LONGEST = 15  # seconds of editing after which it is sent anyway
_AGAIN = 30  # seconds, when something is left to do; longer each time it still is
# Seconds, to see what other computers changed. Seldom, as each time wakes up the server.
_IDLE = 1800
# Unless somebody is looking at AI-NO: a page asks for the state every few seconds.
_LOOK = 3
_WATCHED = 5  # seconds since a page asked

# Together in one request: Vercel takes 4.5 MB. The server takes 50 projects.
_MANY = 50
_SIZE = 3_500_000

_CONFLICTS = ("changed", "deleted")
_OTHER_ACCOUNT = "other_account"  # it is on the server already, and belongs to somebody else
# In the user's preferences: since which id every new project is synced, by account.
_SYNC_NEW = "sync_new_since"


class SyncError(Exception):
    """Why it cannot be done, for the user, with the HTTP status that says the same."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class _LaterError(Exception):
    """Not now, as with a project that is running."""


def _reason(answer) -> str:
    detail = answer.get("detail") if isinstance(answer, dict) else None
    if isinstance(detail, list) and detail:
        detail = detail[0].get("msg")
    return detail if isinstance(detail, str) else "The server did not take this project"


def _subflows_in(design: dict) -> set[str]:
    return {
        n["params"].get("subflow_id") for n in design["nodes"] if n["node_name"] == SUBFLOW_FRAME
    } - {None}


class ProjectSync:
    def __init__(self, link=account_link):
        self._link = link
        self._db = None
        self._task: asyncio.Task | None = None
        self._woken = asyncio.Event()
        self._busy = asyncio.Lock()
        self._watched = float("-inf")  # when a page asked last
        self._stamps: dict | None = None  # see ``projects/store.py``
        self._error: str | None = None  # why the server could not be asked
        self._again = False
        self._there: dict[str, dict] = {}  # what the server had last, by id
        self._compute: dict | None = None  # what runs of the server can use
        self._can_run = False  # the server, for its users
        self._can_serve = False  # and answer programs with their models
        self._version = 0  # goes up when something here was changed from there
        self._received: dict[str, int] = {}  # the same for one project

    def start(self, session_factory) -> None:
        self._db = session_factory
        self._woken.set()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def nudge(self) -> None:
        self._woken.set()

    def signed_in(self) -> None:
        """The server answered just now, so an old error says nothing any more."""
        self._error = None
        self.nudge()

    async def _loop(self) -> None:
        again, last = _AGAIN, time.monotonic()
        while True:
            try:
                await asyncio.wait_for(self._woken.wait(), _LOOK)
                again = _AGAIN
            except TimeoutError:
                passed = time.monotonic() - last
                if self._again and passed >= again:
                    again = min(again * 2, _IDLE)
                elif self._again and self._error:  # it could not be asked, so not so soon
                    continue
                elif (passed < _IDLE or not self._is_watched) and not await self._changed_there():
                    continue
            first = time.monotonic()
            while self._woken.is_set() and time.monotonic() - first < _LONGEST:
                self._woken.clear()
                await asyncio.sleep(_QUIET)
            self._woken.clear()
            try:
                await self.run()
            except Exception:
                self._again = True
                logger.exception("Synchronising failed")
            last = time.monotonic()

    @property
    def _is_watched(self) -> bool:
        """Nobody who is not looking needs what is new, and each question wakes up the server."""
        return time.monotonic() - self._watched <= _WATCHED

    async def _changed_there(self) -> bool:
        """Whether a page is open, and the server has something that it did not have before."""
        if not self._is_watched or offline.is_on():
            return False
        try:
            who = await asyncio.to_thread(self._link.who)
            if not who:
                return False
            status, answer = await self._ask(who, "GET", "/sync/changes")
        except AccountError as e:
            self._error, self._again = str(e), True
            return False
        except Exception:  # must not end the loop
            self._again = True
            logger.exception("Could not ask the server for changes")
            return False
        before, self._stamps = self._stamps, answer if status == 200 else None
        return before != self._stamps

    # ── What the user sees and chooses ──

    async def state(self) -> dict:
        self._watched = time.monotonic()
        who = await asyncio.to_thread(self._link.who)
        rows = await self._rows(who)
        found = await designs(self._db, await self._user()) if rows else {}
        on = {pid: row for pid, row in rows.items() if row.on}
        needed = self._needed(on, found)
        projects = []
        for pid, row in on.items():
            if pid not in found:
                continue
            status = "waiting"
            if row.problem:
                known = row.problem in (*_CONFLICTS, _OTHER_ACCOUNT)
                status = row.problem if known else "problem"
            elif row.base and row.base == fingerprint(found[pid]):
                status = "synced"
            projects.append(
                {
                    "id": pid,
                    "status": status,
                    "problem": row.problem if status == "problem" else None,
                    "needed": pid in needed,
                    "received": self._received.get(pid, 0),
                }
            )
        elsewhere = [
            {"id": pid, "name": p["name"], "kind": p["kind"]}
            for pid, p in self._there.items()
            if who and pid in rows and not rows[pid].on and pid not in found
        ]
        coming = {pid for pid in on if pid in self._there and pid not in found}
        if coming:  # not those that are deleted here, and not there yet
            async with self._db() as session:
                coming -= set(await session.scalars(select(DeletedProject.project_id)))
        return {
            "signed_in": bool(who),
            "error": self._error if who and not offline.is_on() else None,
            "version": self._version,
            "projects": projects,
            "coming": len(coming),
            "elsewhere": elsewhere,
            "only_here": await self._only_here(on) if who else [],
            "sync_new": bool(who and await self._new_since(who)),
            "server_compute": self._compute if who else None,
            "server_runs": bool(who and self._can_run and not offline.is_on()),
            "server_serves": bool(who and self._can_serve and not offline.is_on()),
        }

    async def send_now(self, project_id: str) -> None:
        """Returns once the project is the same on the server."""
        await self.run()
        who = await self._signed_in()
        row = (await self._rows(who)).get(project_id)
        mine = (await designs(self._db, await self._user(), project_id)).get(project_id)
        if row is None or not row.on or mine is None:
            raise SyncError("Sync this project first, so that the server has it")
        if self._error:
            raise SyncError(self._error, 503)
        if row.problem in _CONFLICTS:
            raise SyncError("It was changed here and on the server. Choose which one to keep first")
        if row.problem == _OTHER_ACCOUNT:
            raise SyncError("Another account has this project on the server. Sync a copy first")
        if row.problem:
            raise SyncError(row.problem)
        if row.base != fingerprint(mine):
            raise SyncError(
                "The server has not taken your last changes. It takes none while this runs there"
            )

    async def switch(self, project_id: str, on: bool) -> None:
        """Keep a project the same as on the server from now on, or no longer."""
        async with self._busy:
            who = await self._signed_in()
            rows = await self._rows(who)
            row = rows.get(project_id)
            found = await designs(self._db, await self._user())
            if row is None and project_id not in found:
                raise SyncError("Project not found", 404)
            if not on:
                if row is None:
                    return
                if project_id in self._needed({p: r for p, r in rows.items() if r.on}, found):
                    raise SyncError("It is used in a project that is synced")
                await self._keep(who, project_id, on=False, problem=None)
                return
            status, answer = await self._ask(who, "GET", f"/sync/projects/{project_id}")
            if status not in (200, 404):
                raise SyncError(_reason(answer), 502)
            values = {"on": True, "problem": None}
            if (
                status == 404
            ):  # it was deleted while it was off here, which is no reason to do so too
                values["base"] = None
                if project_id not in found:
                    raise SyncError("It is not on the server any more", 404)
            await self._forget_deletion(project_id)
            await self._keep(who, project_id, **values)

    async def switch_new(self, on: bool) -> None:
        """Sync every project made from now on. Those that are here stay as they are."""
        async with self._busy:
            who = await self._signed_in()
            users = UserRepository(self._db)
            user = await users.only_one()
            kept = user.preferences or {}
            since = {**kept.get(_SYNC_NEW, {})}
            since.pop(" ".join(who), None)
            if on:
                since[" ".join(who)] = new_id()  # sorting by id is sorting by creation
            await users.update(user.id, preferences={**kept, _SYNC_NEW: since})

    async def switch_all(self) -> None:
        """Sync everything on this computer, also what the user had switched off."""
        async with self._busy:
            who = await self._signed_in()
            status, answer = await self._ask(who, "GET", "/sync/projects")
            if status != 200:
                raise SyncError(_reason(answer), 502)
            there = {p["id"] for p in answer["projects"]}
            on = {pid for pid, row in (await self._rows(who)).items() if row.on}
            values = {}
            for project in await self._only_here(on):
                # Deleted there while it was off here: that is no reason to do so too.
                forget = {} if project["id"] in there else {"base": None}
                values[project["id"]] = {"on": True, "problem": None, **forget}
            await self._keep_many(who, values)

    async def resolve(self, project_id: str, keep: str) -> None:
        """``keep``: "here", "server" or "both", after a project was changed on both sides."""
        async with self._busy:
            who = await self._signed_in()
            row = (await self._rows(who)).get(project_id)
            user = await self._user()
            mine = (await designs(self._db, user, project_id)).get(project_id)
            if row is None or mine is None or row.problem not in _CONFLICTS:
                raise SyncError("There is nothing to choose any more")
            status, answer = await self._ask(who, "GET", f"/sync/projects/{project_id}")
            if status not in (200, 404):
                raise SyncError(_reason(answer), 502)
            there = answer if status == 200 else None
            try:
                if keep == "here":
                    base = there["fingerprint"] if there else None
                    await self._keep(who, project_id, base=base, problem=None)
                elif there is None:
                    await self._delete_here(who, user, project_id, fingerprint(mine))
                else:
                    await self._require_no_run(project_id)
                    design = self._read(there["design"])
                    if keep == "both":
                        name = f"{mine['name'][:230]} (from this computer)"
                        await copy_project(self._db, project_id, name)
                        self._version += 1
                    base = await self._write(user, project_id, design, fingerprint(mine))
                    await self._keep(who, project_id, base=base, problem=None)
            except _LaterError:
                raise SyncError("It is running. Wait until it ends, or stop it") from None
            except ChangedError:
                raise SyncError("It was changed just now. Try again") from None
            except DesignError as e:
                raise SyncError(str(e)) from None

    async def copy(self, project_id: str) -> None:
        """For a project that another account has: sync a copy of it with this one.

        Its subflows that belong to the other account are copied too.  The projects that are
        synced with this account use those copies from now on.
        """
        async with self._busy:
            who = await self._signed_in()
            on = {pid: row for pid, row in (await self._rows(who)).items() if row.on}
            found = await designs(self._db, await self._user())
            theirs = {p for p, r in on.items() if r.problem == _OTHER_ACCOUNT and p in found}
            if project_id not in theirs:
                raise SyncError("There is nothing to choose any more")
            if project_id in self._needed(theirs, found):
                raise SyncError("Sync a copy of the project that uses it. It goes along")
            old = [*sorted(self._needed({project_id}, found) & theirs), project_id]
            made, changed = await copy_together(self._db, old, sorted(on.keys() - theirs))
            values = {pid: {"on": False, "problem": None} for pid in old}
            await self._keep_many(who, values | {pid: {"on": True} for pid in made})
            for pid in changed:
                self._received[pid] = self._received.get(pid, 0) + 1
            self._version += 1

    # ── One round ──

    async def run(self) -> None:
        """Send what changed here, and fetch what changed there."""
        async with self._busy:
            who = await asyncio.to_thread(self._link.who)
            self._error, self._again = None, False
            if offline.is_on():
                return
            if not who:
                self._there, self._compute = {}, None
                self._can_run = self._can_serve = False
                return
            try:
                await self._round(who)
            except AccountError as e:
                self._error, self._again = str(e), True

    async def _round(self, who) -> None:
        status, answer = await self._ask(who, "GET", "/sync/projects")
        if status != 200:
            raise AccountError(_reason(answer))
        there = self._there = {p["id"]: p for p in answer["projects"]}
        self._compute, self._can_run = answer.get("compute"), answer.get("can_run", False)
        self._can_serve = answer.get("can_serve", False)
        gone = set(answer["deleted"])
        user = await self._user()
        found = await designs(self._db, user)
        async with self._db() as session:
            deleted_here = set(await session.scalars(select(DeletedProject.project_id)))
        rows = await self._rows(who)
        on = there.keys() - rows.keys()
        if since := await self._new_since(who):
            on |= {pid for pid in found.keys() - rows.keys() if pid > since}
        rows |= await self._keep_many(who, {pid: {"on": True} for pid in on})
        # A project needs its subflows on the other computers too.
        for pid in self._needed({p: r for p, r in rows.items() if r.on}, found):
            if (pid not in rows or not rows[pid].on) and (pid in found or pid in there):
                rows[pid] = await self._keep(who, pid, on=True)

        def is_subflow(pid: str) -> bool:
            return (found.get(pid) or there.get(pid) or {}).get("kind") == "subflow"

        deleting, sending = [], []
        for pid in sorted((p for p, r in rows.items() if r.on), key=lambda p: not is_subflow(p)):
            if pid not in found and pid in deleted_here or pid not in there and pid in gone:
                deleting.append(pid)  # after what uses them
                continue
            await self._guard(
                who, pid, self._one(who, user, rows[pid], found.get(pid), there, sending)
            )
        await self._send(who, sending)
        sending = []
        for pid in sorted(deleting, key=is_subflow):
            deletion = self._deletion(who, user, rows[pid], found.get(pid), there.get(pid), sending)
            await self._guard(who, pid, deletion)
        await self._send(who, sending)

    async def _guard(self, who, pid: str, step) -> None:
        """One project that can't be synced must not keep the others from it."""
        try:
            await step
        except DesignError as e:
            await self._keep(who, pid, problem=str(e))  # tried again after the next edit
        except (_LaterError, ChangedError):
            self._again = True

    async def _one(self, who, user: str, row, design: dict | None, there: dict, sending: list):
        """What has to be sent is put in ``sending``."""
        pid = row.project_id
        theirs = there[pid]["fingerprint"] if pid in there else None
        mine = fingerprint(design) if design else None
        if mine is None and theirs is None:
            await self._drop(who, pid)
        elif mine == theirs:
            if row.base != mine or row.problem:
                await self._keep(who, pid, base=mine, problem=None)
        elif mine is None or (mine == row.base and theirs is not None):
            await self._fetch(who, user, pid, mine)
        elif theirs is None or theirs == row.base:
            sending.append({"id": pid, "base": theirs, "design": design})
        else:
            await self._keep(who, pid, problem="changed")

    async def _deletion(
        self, who, user: str, row, design: dict | None, there: dict | None, sending: list
    ):
        pid = row.project_id
        if design is None:  # deleted here
            if there is None:
                await self._drop(who, pid)
            elif there["fingerprint"] == row.base:
                path = f"/sync/projects/{pid}?base={row.base}"
                status, answer = await self._ask(who, "DELETE", path)
                if status in (409, 412):
                    raise _LaterError
                if status != 204:
                    raise AccountError(_reason(answer))
                await self._drop(who, pid)
                self._there.pop(pid, None)
            else:  # it was edited on another computer since, and that is not lost
                await self._fetch(who, user, pid, None)
        elif row.base is None:  # it was sent never, or is wanted again
            sending.append({"id": pid, "base": None, "design": design})
        elif fingerprint(design) == row.base:
            await self._delete_here(who, user, pid, row.base)
        else:
            await self._keep(who, pid, problem="deleted")

    async def _send(self, who, projects: list[dict]) -> None:
        """Many in one request. What was stored is kept in mind after each, also for the page."""
        batch, size = [], 0
        for project in projects:
            more = len(json.dumps(project))
            if batch and (len(batch) == _MANY or size + more > _SIZE):
                await self._send_batch(who, batch)
                batch, size = [], 0
            batch.append(project)
            size += more
        if batch:
            await self._send_batch(who, batch)

    async def _send_batch(self, who, batch: list[dict]) -> None:
        status, answer = await self._ask(who, "POST", "/sync/projects", {"projects": batch})
        if status == 413:
            if len(batch) > 1:  # the server takes less than others do
                for project in batch:
                    await self._send_batch(who, [project])
                return
            answer = [{"id": batch[0]["id"], "status": status, **answer}]
        elif status in (404, 405):
            raise AccountError("The server is an older version. It has to be updated first")
        elif status != 200:
            raise AccountError(_reason(answer))
        values = {}
        for stored in answer:
            if stored["status"] == 200:
                values[stored["id"]] = {"base": stored["fingerprint"], "problem": None}
            elif stored["status"] in (409, 410, 412):
                self._again = True
            elif stored["status"] == 403:
                values[stored["id"]] = {"problem": _OTHER_ACCOUNT}
            else:  # tried again after the next edit
                values[stored["id"]] = {"problem": _reason(stored)}
        await self._keep_many(who, values)

    async def _fetch(self, who, user: str, pid: str, mine: str | None) -> None:
        await self._require_no_run(pid)
        status, answer = await self._ask(who, "GET", f"/sync/projects/{pid}")
        if status != 200:
            raise _LaterError
        base = await self._write(user, pid, self._read(answer["design"]), mine)
        await self._keep(who, pid, base=base, problem=None)
        self._again = True  # it can use subflows that are not here

    # ── Inside ──

    async def _write(self, user: str, pid: str, design: Design, mine: str | None) -> str:
        result = await put_design(self._db, user, pid, design, mine)
        self._version += 1
        self._received[pid] = self._received.get(pid, 0) + 1
        return result

    async def _delete_here(self, who, user: str, pid: str, mine: str) -> None:
        """What was saved in it was never sent, so it stays with the user."""
        await self._require_no_run(pid)
        now = (await designs(self._db, user, pid)).get(pid)
        if now is not None and fingerprint(now) != mine:
            raise ChangedError
        try:
            await delete_projects(self._db, user, [pid], "user")
        except RunningError:
            raise _LaterError from None
        await self._drop(who, pid)
        self._version += 1

    @staticmethod
    def _read(design: dict) -> Design:
        try:
            return Design.model_validate(design)
        except ValidationError:
            raise DesignError(
                "It has something that this version of AI-NO does not know. Update AI-NO"
            ) from None

    @staticmethod
    def _needed(on: Iterable[str], found: dict[str, dict]) -> set[str]:
        """The subflows that these projects use, and those that they use themselves."""
        needed: set[str] = set()
        looking = [pid for pid in on if pid in found and found[pid]["kind"] == "project"]
        while looking:
            new = _subflows_in(found[looking.pop()]) - needed
            needed |= new
            looking += [pid for pid in new if pid in found]
        return needed

    async def _require_no_run(self, pid: str) -> None:
        if await WorkflowRunRepository(self._db).running_in(Workflow.project_id == pid):
            raise _LaterError

    async def _user(self) -> str:
        return (await UserRepository(self._db).only_one()).id

    async def _signed_in(self):
        who = await asyncio.to_thread(self._link.who)
        if not who:
            raise SyncError("Sign in first", 401)
        return who

    async def _ask(self, who, method: str, path: str, body: dict | None = None):
        return await asyncio.to_thread(self._link.request, who, method, path, body)

    async def _new_since(self, who) -> str | None:
        user = await UserRepository(self._db).only_one()
        return (user.preferences or {}).get(_SYNC_NEW, {}).get(" ".join(who))

    async def _only_here(self, on) -> list[dict]:
        """The projects that are not synced."""
        query = select(Project.id, Project.name, Project.kind).order_by(Project.id)
        async with self._db() as session:
            query = query.where(Project.user_id == await self._user(), Project.kind != "inference")
            rows = await session.execute(query)
            return [{"id": i, "name": n, "kind": k} for i, n, k in rows if i not in on]

    async def _rows(self, who) -> dict[str, SyncedProject]:
        """For a guest: of whoever was signed in, to show that they wait."""
        query = select(SyncedProject)
        if who:
            query = query.where(SyncedProject.account == " ".join(who))
        else:  # it waits for the account that has it
            query = query.where(SyncedProject.problem.is_distinct_from(_OTHER_ACCOUNT))
        async with self._db() as session:
            return {row.project_id: row for row in await session.scalars(query)}

    async def _keep(self, who, pid: str, **values) -> SyncedProject:
        return (await self._keep_many(who, {pid: values}))[pid]

    async def _keep_many(self, who, values: dict[str, dict]) -> dict[str, SyncedProject]:
        if not values:
            return {}
        account = " ".join(who)
        async with self._db() as session:
            query = select(SyncedProject).where(SyncedProject.account == account)
            query = query.where(SyncedProject.project_id.in_(list(values)))
            rows = {row.project_id: row for row in await session.scalars(query)}
            for pid, changes in values.items():
                if pid not in rows:
                    rows[pid] = SyncedProject(project_id=pid, account=account, on=True)
                    session.add(rows[pid])
                for key, value in changes.items():
                    setattr(rows[pid], key, value)
            await session.commit()
            return rows

    async def _drop(self, who, pid: str) -> None:
        async with self._db() as session:
            await session.execute(
                delete(SyncedProject).where(
                    SyncedProject.project_id == pid, SyncedProject.account == " ".join(who)
                )
            )
            await session.commit()

    async def _forget_deletion(self, pid: str) -> None:
        async with self._db() as session:
            await session.execute(delete(DeletedProject).where(DeletedProject.project_id == pid))
            await session.commit()


sync = ProjectSync()
