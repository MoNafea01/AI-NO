"""Projects in the database: their designs for synchronising, and deleting them.

A design is known by its *fingerprint*, made of its content.  Whoever sends a design names the
fingerprint it started from; if the one here is another by now, somebody else changed it and
nothing is written.  No endpoint that edits a project has to do anything for this.
"""

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.catalog import SUBFLOW_FRAME
from app.core.storage import remove_project_files
from app.db.sql.models.deleted_project import DeletedProject
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.db.sql.repositories.node import remove_artifact
from app.db.sql.repositories.project import ProjectRepository
from app.services.subflows.update import let_go

from .design import (
    Design,
    DesignError,
    design_of,
    fingerprint,
    node_part,
    plain,
    shared,
    version_part,
    with_my_paths,
)

_PARTS = ((Workflow, "workflows"), (Node, "nodes"), (SubflowVersion, "versions"))
_AT_ONCE = 10_000  # ids in one query; databases take about 32,000 values


class ChangedError(Exception):
    """The project is not what the sender started from. ``fingerprint`` is what it is now."""

    def __init__(self, fingerprint: str | None = None):
        super().__init__("The project was changed somewhere else")
        self.fingerprint = fingerprint


class OtherAccountError(DesignError):
    """The project is somebody else's."""

    def __init__(self):
        super().__init__("This project is synced with another account")


class DeletedError(Exception):
    """The project was deleted here since."""


# ── Reading ──


async def rows_of(session: AsyncSession, projects: Any, lock: bool = False) -> list[list]:
    """Workflows, nodes and versions of the projects that ``projects`` selects."""
    found = []
    for model in (Workflow, Node, SubflowVersion):
        query = select(model).where(model.project_id.in_(projects)).order_by(model.id)
        if model is Node:
            query = query.where(Node.workflow_id.is_not(None))  # others cannot be seen
        found.append(list(await session.scalars(query.with_for_update() if lock else query)))
    return found


async def designs(session_factory, user_id: str, *project_ids: str) -> dict[str, dict]:
    """The user's projects and subflows, or only these of them, by id.

    Not the inference flows: what they use was trained on this computer, and is not synced.
    """
    mine = [Project.user_id == user_id, Project.kind != "inference"]
    if project_ids:
        mine.append(Project.id.in_(project_ids))
    async with session_factory() as session:
        projects = list(await session.scalars(select(Project).where(*mine).order_by(Project.id)))
        parts = await rows_of(session, select(Project.id).where(*mine))
    sorted_out: dict[str, tuple] = {p.id: ([], [], []) for p in projects}
    for place, rows in enumerate(parts):
        for row in rows:
            if row.project_id in sorted_out:
                sorted_out[row.project_id][place].append(row)
    return {p.id: shared(design_of(p, *sorted_out[p.id])) for p in projects}


async def stamps(session_factory, user_id: str, settled: bool = False) -> dict[str, str]:
    """Something that is another text whenever the project was changed, by project.

    Much cheaper than the fingerprints, as it reads no designs. It can also change when they do not.
    ``settled``: without the projects edited just now. Another edit in the same second would not
    show, as SQLite keeps no parts of a second.
    """
    mine = select(Project.id).where(Project.user_id == user_id)
    async with session_factory() as session:
        rows = await session.execute(
            select(Project.id, Project.updated_at).where(Project.user_id == user_id)
        )
        found, last = {}, {}
        for pid, at in rows:
            found[pid], last[pid] = [at.isoformat()], at
        for model in (Workflow, Node, SubflowVersion):
            query = select(model.project_id, model.id, model.updated_at)
            rows = await session.execute(query.where(model.project_id.in_(mine)).order_by(model.id))
            for pid, row, at in rows:
                if pid in found:
                    found[pid].append(f"{row} {at.isoformat()}")
                    last[pid] = max(last[pid], at)
    if settled:
        limit = datetime.now(UTC) - timedelta(seconds=2)
        found = {pid: parts for pid, parts in found.items() if last[pid] < limit}
    return {pid: hashlib.sha256("\n".join(p).encode()).hexdigest()[:12] for pid, p in found.items()}


async def deleted_projects(session_factory, user_id: str) -> list[str]:
    async with session_factory() as session:
        query = select(DeletedProject.project_id).where(DeletedProject.user_id == user_id)
        return list(await session.scalars(query.order_by(DeletedProject.project_id)))


# ── Writing ──


async def _owners(session: AsyncSession, model, parts: list) -> dict[str, str]:
    """In which project each of these parts is, for those that are here."""
    ids, found = [p.id for p in parts], {}
    for i in range(0, len(ids), _AT_ONCE):
        query = select(model.id, model.project_id).where(
            model.id.in_(ids[i : i + _AT_ONCE]), model.project_id.is_not(None)
        )
        found |= dict((await session.execute(query)).tuples().all())
    return found


def _put_nodes(session: AsyncSession, project_id: str, here: dict[str, Node], nodes: list) -> None:
    for node in nodes:
        theirs = node.model_dump()
        row = here.get(node.id)
        if row is None:
            session.add(Node(project_id=project_id, status="pending", **theirs))
            continue
        mine = shared(node_part(row))
        if plain(mine) == plain(theirs):
            continue
        if any(plain(mine[k]) != plain(theirs[k]) for k in ("node_name", "params", "in_ports")):
            row.status = "pending"  # it has to run again before anything can use it
        theirs["params"] = with_my_paths(theirs["params"], row.params)
        for key, value in theirs.items():
            setattr(row, key, value)


def _put_versions(session, project_id: str, here: dict[str, SubflowVersion], versions: list):
    for version in versions:
        theirs = version.model_dump()
        row = here.get(version.id)
        if row is None:
            session.add(SubflowVersion(project_id=project_id, **theirs))
        elif plain(shared(version_part(row))) != plain(theirs):
            mine = {n.get("id"): n.get("params") for n in row.nodes}
            theirs["nodes"] = [
                {**n, "params": with_my_paths(n.get("params") or {}, mine.get(n.get("id")))}
                for n in theirs["nodes"]
            ]
            for key, value in theirs.items():
                setattr(row, key, value)


async def _delete(session: AsyncSession, model, ids: list[str]) -> None:
    for i in range(0, len(ids), _AT_ONCE):
        await session.execute(
            delete(model)
            .where(model.id.in_(ids[i : i + _AT_ONCE]))
            .execution_options(synchronize_session=False)
        )


async def put_design(
    session_factory, user_id: str, project_id: str, design: Design, base: str | None
) -> str:
    """:func:`put_designs` for one, which raises what is wrong with it."""
    [result] = await put_designs(session_factory, user_id, [Sent(project_id, design, base)])
    if isinstance(result, Exception):
        raise result
    return result


class Sent(NamedTuple):
    project_id: str
    design: Design
    # The fingerprint the sender started from, None for a project that is new here.
    base: str | None


def _fingerprint_of(design: Design) -> str:
    """From how it will be read again, not from how it was sent."""
    wanted = design.model_dump()
    for part in ("workflows", "nodes", "versions"):
        wanted[part].sort(key=lambda p: p["id"])
    if shared(wanted) != wanted:
        raise DesignError("The project names a file by its place on one computer")
    return fingerprint(wanted)


async def put_designs(session_factory, user_id: str, sent: list[Sent]) -> list[str | Exception]:
    """Make each project its design; gives its fingerprint, or why it was left as it is.

    Sending the same again changes nothing and is not an error: the first answer may be lost.
    All are checked and written together, so that many need no more queries than one.
    """
    results: dict[str, str | Exception] = {}
    for item in sent:
        try:
            results[item.project_id] = _fingerprint_of(item.design)
        except DesignError as e:
            results[item.project_id] = e

    removed: list[dict | None] = []
    async with session_factory() as session:
        query = select(Project).where(Project.id.in_(list(results))).order_by(Project.id)
        here = {p.id: p for p in await session.scalars(query.with_for_update())}
        parts: dict[str, list[dict]] = {i.project_id: [{}, {}, {}] for i in sent}
        if here:
            for place, rows in enumerate(await rows_of(session, list(here), lock=True)):
                for row in rows:
                    parts[row.project_id][place][row.id] = row
        owners = {}
        for model, name in _PARTS:
            found = [p for i in sent for p in getattr(i.design, name)]
            owners[name] = await _owners(session, model, found)

        def refusal(item: Sent) -> Exception | None:
            project = here.get(item.project_id)
            foreign = DesignError("The project has parts that belong to another project")
            if project is not None and project.user_id != user_id:
                return OtherAccountError()
            if project is None and item.base is not None:
                return DeletedError()
            if project is not None:
                rows = [list(p.values()) for p in parts[item.project_id]]
                current = fingerprint(shared(design_of(project, *rows)))
                if current == results[item.project_id]:
                    return None
                if current != item.base:
                    return ChangedError(current)
                if project.kind != item.design.kind:
                    return DesignError("A project cannot become a subflow, or the other way round")
            for name, owner in owners.items():
                for part in getattr(item.design, name):
                    # Also taken by what is written together with it.
                    if owner.setdefault(part.id, item.project_id) != item.project_id:
                        return foreign
            return None

        accepted = []
        for item in sent:
            if isinstance(results[item.project_id], Exception):
                continue
            if refused := refusal(item):
                results[item.project_id] = refused
            else:
                accepted.append(item)
        try:
            removed = await _write(session, user_id, accepted, here, parts)
            await session.commit()
        except IntegrityError:  # somebody else made the same rows meanwhile
            await session.rollback()
            if len(sent) == 1:
                return [ChangedError()]
            accepted = None
    if accepted is None:  # one of them must not keep the others from being stored
        return [(await put_designs(session_factory, user_id, [item]))[0] for item in sent]
    for payload in removed:
        await asyncio.to_thread(remove_artifact, payload)
    return [results[item.project_id] for item in sent]


async def _write(session: AsyncSession, user_id: str, sent: list[Sent], here: dict, parts: dict):
    """Returns the results of the nodes that are gone, whose files can be removed."""
    new = [i for i in sent if i.project_id not in here]
    for item in new:
        here[item.project_id] = Project(id=item.project_id, user_id=user_id, kind=item.design.kind)
        session.add(here[item.project_id])
    for item in sent:
        project = here[item.project_id]
        project.name = item.design.name
        project.description = item.design.description
        project.deleted_version = item.design.deleted_version
    if new:
        await session.execute(
            delete(DeletedProject).where(
                DeletedProject.project_id.in_([i.project_id for i in new]),
                DeletedProject.user_id == user_id,
            )
        )
    await session.flush()
    for project_id, design, _ in sent:
        workflows = parts[project_id][0]
        for workflow in design.workflows:
            row = workflows.get(workflow.id)
            if row is None:
                session.add(Workflow(project_id=project_id, **workflow.model_dump()))
            else:
                row.name, row.description = workflow.name, workflow.description
    await session.flush()
    # A subflow's frame first: the nodes in it refer to it.
    for frames in (True, False):
        for project_id, design, _ in sent:
            nodes = [n for n in design.nodes if (n.node_name == SUBFLOW_FRAME) is frames]
            _put_nodes(session, project_id, parts[project_id][1], nodes)
        await session.flush()
    # What is deleted takes along what is in it, so everything has moved before.
    removed = []
    for place in (1, 0, 2):
        model, name = _PARTS[place]
        gone = []
        for project_id, design, _ in sent:
            rows = parts[project_id][place]
            missing = rows.keys() - {p.id for p in getattr(design, name)}
            gone += missing
            if model is Node:
                removed += [rows[id_].payload for id_ in missing]
        await _delete(session, model, gone)
    for project_id, design, _ in sent:
        _put_versions(session, project_id, parts[project_id][2], design.versions)
    return removed


# ── Deleting ──


async def delete_projects(
    session_factory, user_id: str, project_ids: list[str], keep_saved: str | None = None
) -> list[str]:
    """Returns the ids of those that were there. None of them may be running.

    What was saved in them goes too, unless ``keep_saved`` says where it moves to.
    Raises ``RunningError`` if a place that uses one of them (a subflow) is running.
    """
    from app.engine.repositories import saved

    for project_id in project_ids:  # places that use a subflow keep its nodes
        await let_go(session_factory, project_id, user_id)
    files = await asyncio.to_thread(
        saved.release, user_id, project_ids=project_ids, keep=keep_saved
    )
    deleted = await ProjectRepository(session_factory).delete_owned(project_ids, user_id=user_id)
    await asyncio.to_thread(remove_project_files, deleted)
    await asyncio.to_thread(saved.remove_files, files)
    return deleted
