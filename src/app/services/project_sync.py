"""The same project in two places: on the user's computer, and on the server.

What is kept the same is the *design*: a project with its workflows, nodes and, for a subflow,
its published versions, all with their own ids.  Results, history, files and paths of one
computer are not part of it.

A design is known by its *fingerprint*, made of its content.  Whoever sends a design names the
fingerprint it started from; if the one here is another by now, somebody else changed it and
nothing is written.  No endpoint that edits a project has to do anything for this.
"""

import asyncio
import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import PureWindowsPath
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.catalog import SUBFLOW_FRAME
from app.core.ids import Id, new_id
from app.core.ports import remap_port_refs
from app.db.sql.models.deleted_project import DeletedProject
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.db.sql.repositories.node import remove_artifact
from app.engine.configs.registry import resolve_node

_PARTS = ((Workflow, "workflows"), (Node, "nodes"), (SubflowVersion, "versions"))
_AT_ONCE = 10_000  # ids in one query; databases take about 32,000 values


class DesignError(ValueError):
    """The design is unusable; the message is safe to show to the user."""


class ChangedError(Exception):
    """The project is not what the sender started from. ``fingerprint`` is what it is now."""

    def __init__(self, fingerprint: str | None = None):
        super().__init__("The project was changed somewhere else")
        self.fingerprint = fingerprint


class DeletedError(Exception):
    """The project was deleted here since."""


# ── What a design looks like ──


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DesignWorkflow(_Part):
    id: Id
    name: str = Field(max_length=255)
    description: str = ""


class DesignNode(_Part):
    id: Id
    node_name: str
    workflow_id: Id
    parent_id: Id | None = None
    origin_id: Id | None = None
    params: dict[str, Any]
    in_ports: dict[str, Any]
    gui_meta: dict[str, Any]


class DesignVersion(_Part):
    id: Id
    number: int = Field(ge=1, le=2**31 - 1)
    note: str = ""
    nodes: list[dict[str, Any]]
    inputs: list[dict[str, Any]]
    outputs: list[dict[str, Any]]


class Design(_Part):
    kind: Literal["project", "subflow"]
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    deleted_version: int = Field(0, ge=0, le=2**31 - 1)
    workflows: list[DesignWorkflow] = Field(max_length=500)
    nodes: list[DesignNode] = Field(max_length=5000)
    versions: list[DesignVersion] = Field([], max_length=1000)

    @model_validator(mode="after")
    def _fits_together(self) -> "Design":
        workflows = {w.id for w in self.workflows}
        frames = {n.id: n.workflow_id for n in self.nodes if n.node_name == SUBFLOW_FRAME}
        for part in (self.workflows, self.nodes, self.versions):
            if len({p.id for p in part}) != len(part):
                raise ValueError("An id is there twice")
        if len({v.number for v in self.versions}) != len(self.versions):
            raise ValueError("A version is there twice")
        for node in self.nodes:
            if node.node_name != SUBFLOW_FRAME and not resolve_node(node.node_name):
                raise ValueError(f"Unknown node: '{node.node_name}'")
            if node.workflow_id not in workflows:
                raise ValueError("A node is in a workflow that is not in the project")
            if node.parent_id and (
                node.id in frames or frames.get(node.parent_id) != node.workflow_id
            ):
                raise ValueError("A node is in a subflow that is not in its workflow")
        _check_storable(self.model_dump())
        return self


def _check_storable(value: Any) -> None:
    """PostgreSQL refuses these in JSON."""
    if isinstance(value, dict):
        for item in value.items():
            _check_storable(item)
    elif isinstance(value, list | tuple):
        for item in value:
            _check_storable(item)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("A number is not finite")
    elif isinstance(value, str) and "\0" in value:
        raise ValueError("A text has a character that cannot be stored")


# ── Paths belong to one computer ──

_PATHS = ("dataset_path", "node_path")


def _file_name(path: Any) -> Any:
    """The name alone of a file or folder anywhere on a computer; others stay as they are."""
    if not isinstance(path, str):
        return path
    parts = PureWindowsPath(path)  # reads the paths of every system
    return parts.name if parts.drive or parts.root else path


def _without_paths(params: dict | None) -> dict:
    found = dict(params or {})
    for key in _PATHS:
        if key in found:
            found[key] = _file_name(found[key])
    if isinstance(found.get("files"), dict):  # of a subflow's frame
        found["files"] = {k: _file_name(v) for k, v in found["files"].items()}
    return found


def _with_my_paths(params: dict, mine: dict | None) -> dict:
    """``params`` from elsewhere, where a file that is still the same keeps its place here."""
    mine = mine or {}
    found = dict(params)
    for key in _PATHS:
        if key in found and key in mine and _file_name(mine[key]) == found[key]:
            found[key] = mine[key]
    if isinstance(found.get("files"), dict) and isinstance(mine.get("files"), dict):
        found["files"] = {
            k: mine["files"][k] if _file_name(mine["files"].get(k)) == v else v
            for k, v in found["files"].items()
        }
    return found


# ── Reading ──


def _version_nodes(nodes: list[dict]) -> list[dict]:
    return [{**n, "params": _without_paths(n.get("params"))} for n in nodes]


def _workflow_part(row: Workflow) -> dict:
    return {"id": row.id, "name": row.name, "description": row.description or ""}


def _node_part(row: Node) -> dict:
    return {
        "id": row.id,
        "node_name": row.node_name,
        "workflow_id": row.workflow_id,
        "parent_id": row.parent_id,
        "origin_id": row.origin_id,
        "params": _without_paths(row.params),
        "in_ports": row.in_ports or {},
        "gui_meta": row.gui_meta or {},
    }


def _version_part(row: SubflowVersion) -> dict:
    return {
        "id": row.id,
        "number": row.number,
        "note": row.note,
        "nodes": _version_nodes(row.nodes),
        "inputs": row.inputs,
        "outputs": row.outputs,
    }


def _plain(value: Any) -> Any:
    """The same for 2 and 2.0: browsers and databases do not keep them apart."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def fingerprint(design: dict) -> str:
    text = json.dumps(_plain(design), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _rows(session: AsyncSession, projects: Any, lock: bool = False) -> list[list]:
    """Workflows, nodes and versions of the projects that ``projects`` selects."""
    found = []
    for model in (Workflow, Node, SubflowVersion):
        query = select(model).where(model.project_id.in_(projects)).order_by(model.id)
        if model is Node:
            query = query.where(Node.workflow_id.is_not(None))  # others cannot be seen
        found.append(list(await session.scalars(query.with_for_update() if lock else query)))
    return found


def _design(project: Project, workflows: list, nodes: list, versions: list) -> dict:
    return {
        "kind": project.kind,
        "name": project.name,
        "description": project.description or "",
        "deleted_version": project.deleted_version,
        "workflows": [_workflow_part(w) for w in workflows],
        "nodes": [_node_part(n) for n in nodes],
        "versions": [_version_part(v) for v in versions],
    }


async def designs(session_factory, user_id: str, *project_ids: str) -> dict[str, dict]:
    """The user's projects and subflows, or only these of them, by id."""
    mine = [Project.user_id == user_id]
    if project_ids:
        mine.append(Project.id.in_(project_ids))
    async with session_factory() as session:
        projects = list(await session.scalars(select(Project).where(*mine).order_by(Project.id)))
        parts = await _rows(session, select(Project.id).where(*mine))
    sorted_out: dict[str, tuple] = {p.id: ([], [], []) for p in projects}
    for place, rows in enumerate(parts):
        for row in rows:
            if row.project_id in sorted_out:
                sorted_out[row.project_id][place].append(row)
    return {p.id: _design(p, *sorted_out[p.id]) for p in projects}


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
        mine = _node_part(row)
        if _plain(mine) == _plain(theirs):
            continue
        if any(_plain(mine[k]) != _plain(theirs[k]) for k in ("node_name", "params", "in_ports")):
            row.status = "pending"  # it has to run again before anything can use it
        theirs["params"] = _with_my_paths(theirs["params"], row.params)
        for key, value in theirs.items():
            setattr(row, key, value)


def _put_versions(session, project_id: str, here: dict[str, SubflowVersion], versions: list):
    for version in versions:
        theirs = version.model_dump()
        row = here.get(version.id)
        if row is None:
            session.add(SubflowVersion(project_id=project_id, **theirs))
        elif _plain(_version_part(row)) != _plain(theirs):
            mine = {n.get("id"): n.get("params") for n in row.nodes}
            theirs["nodes"] = [
                {**n, "params": _with_my_paths(n.get("params") or {}, mine.get(n.get("id")))}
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
    in_versions = [n for v in wanted["versions"] for n in v["nodes"]]
    if any(
        n.get("params") != _without_paths(n.get("params")) for n in wanted["nodes"] + in_versions
    ):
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
            for place, rows in enumerate(await _rows(session, list(here), lock=True)):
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
                return foreign
            if project is None and item.base is not None:
                return DeletedError()
            if project is not None:
                rows = [list(p.values()) for p in parts[item.project_id]]
                current = fingerprint(_design(project, *rows))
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


async def copy_project(session_factory, project_id: str, name: str) -> str:
    """The project again, with ids of its own and its own copies of the uploaded files."""
    from app.services.subflow_use import params_here

    async with session_factory() as session:
        old = await session.get(Project, project_id)
        workflows, nodes, versions = await _rows(session, [project_id])
        made = Project(
            id=new_id(),
            user_id=old.user_id,
            kind=old.kind,
            name=name,
            description=old.description,
            deleted_version=old.deleted_version,
        )
        drawn = [{"id": n.id, "params": n.params or {}} for n in nodes]
        published = [{**n, "params": n.get("params") or {}} for v in versions for n in v.nodes]
        params = await asyncio.to_thread(params_here, drawn, project_id, made.id)
        of_versions = await asyncio.to_thread(params_here, published, project_id, made.id)
        ids = {row.id: new_id() for row in [*workflows, *nodes]}
        for node in published:  # most are on the canvas too, with the same id
            ids.setdefault(node["id"], new_id())

        session.add(made)
        await session.flush()
        session.add_all(
            Workflow(id=ids[w.id], project_id=made.id, name=w.name, description=w.description)
            for w in workflows
        )
        await session.flush()
        for inside in (False, True):  # a subflow's frame first
            session.add_all(
                Node(
                    id=ids[n.id],
                    project_id=made.id,
                    workflow_id=ids[n.workflow_id],
                    parent_id=ids.get(n.parent_id),
                    origin_id=n.origin_id,
                    node_name=n.node_name,
                    params=params[n.id],
                    in_ports=remap_port_refs(n.in_ports, ids),
                    gui_meta=n.gui_meta,
                    status="pending",
                )
                for n in nodes
                if bool(n.parent_id) == inside
            )
            await session.flush()
        for version in versions:
            session.add(
                SubflowVersion(
                    project_id=made.id,
                    number=version.number,
                    note=version.note,
                    nodes=[
                        {
                            **n,
                            "id": ids[n["id"]],
                            "params": of_versions[n["id"]],
                            "in_ports": remap_port_refs(n.get("in_ports"), ids),
                        }
                        for n in version.nodes
                    ],
                    inputs=[{**p, "id": ids[p["id"]]} for p in version.inputs],
                    outputs=[{**p, "id": ids[p["id"]]} for p in version.outputs],
                )
            )
        await session.commit()
        return made.id
