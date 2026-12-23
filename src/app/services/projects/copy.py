"""New projects made of what is already there: a copy, an imported file, a copied subflow.

Everything gets new ids, and uploaded files are copied too, so the new project shares nothing with
where it came from.  It is all made in one transaction, or nothing is.
"""

import asyncio
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.catalog import SUBFLOW_FRAME
from app.core.ids import new_id
from app.core.ports import remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.engine.configs.registry import resolve_node
from app.services.subflows.blueprint import blueprint, same
from app.services.subflows.update import unpack_strays
from app.services.subflows.use import params_here

from .design import Design, DesignError, design_of
from .store import rows_of

# Changes with what a design is; only files of this one can be imported.
_FORMAT = 4


def _of_copy(params: dict, ids: dict[str, str]) -> dict:
    """The parameters of a subflow's frame, for the copy of that subflow if ``ids`` has one."""
    if params.get("subflow_id") not in ids:
        return params
    files = {ids.get(key, key): name for key, name in (params.get("files") or {}).items()}
    return {**params, "subflow_id": ids[params["subflow_id"]], "files": files}


async def _add(
    session: AsyncSession,
    design: dict,
    project: Project,
    files_of: str | None = None,
    ids: dict[str, str] | None = None,
) -> list[SubflowVersion]:
    """Put the design in ``project`` with new ids; returns its versions.

    ``files_of`` is the project whose uploaded files the nodes name.  ``ids`` are the new ids of
    the subflows that were copied before, and of what is in them; those of this one are added.
    """
    ids = {} if ids is None else ids
    drawings = [design["nodes"], *(v["nodes"] for v in design["versions"])]
    ids |= {p["id"]: new_id() for part in (design["workflows"], *drawings) for p in part}

    async def moved(nodes: list[dict]) -> list[dict]:
        params = {n["id"]: n["params"] for n in nodes}
        if files_of:
            params = await asyncio.to_thread(params_here, nodes, files_of, project.id)
        return [
            {
                **n,
                "id": ids[n["id"]],
                "params": _of_copy(params[n["id"]], ids),
                "in_ports": remap_port_refs(n["in_ports"], ids),
            }
            for n in nodes
        ]

    session.add(project)
    await session.flush()
    session.add_all(
        Workflow(**{**w, "id": ids[w["id"]]}, project_id=project.id) for w in design["workflows"]
    )
    await session.flush()
    nodes = await moved(design["nodes"])
    for inside in (False, True):  # a subflow's frame first: the nodes in it refer to it
        session.add_all(
            Node(
                **{
                    **n,
                    "workflow_id": ids[n["workflow_id"]],
                    "parent_id": ids.get(n["parent_id"]),
                    "origin_id": ids.get(n.get("origin_id"), n.get("origin_id")),
                },
                project_id=project.id,
                status="pending",
            )
            for n in nodes
            if bool(n["parent_id"]) == inside
        )
        await session.flush()
    versions = [
        SubflowVersion(
            project_id=project.id,
            number=v["number"],
            note=v["note"],
            nodes=await moved(v["nodes"]),
            inputs=[{**p, "id": ids[p["id"]]} for p in v["inputs"]],
            outputs=[{**p, "id": ids[p["id"]]} for p in v["outputs"]],
        )
        for v in design["versions"]
    ]
    session.add_all(versions)
    await session.flush()
    return versions


async def _copy(session: AsyncSession, project_id: str, name: str | None, ids: dict) -> str:
    old = await session.get(Project, project_id)
    design = design_of(old, *await rows_of(session, [project_id]))
    made = Project(
        id=new_id(),
        user_id=old.user_id,
        kind=old.kind,
        name=name or f"{old.name[:240]} (copy)",
        description=old.description,
        deleted_version=old.deleted_version,
    )
    await _add(session, design, made, files_of=project_id, ids=ids)
    ids[project_id] = made.id
    return made.id


async def copy_project(session_factory, project_id: str, name: str) -> str:
    async with session_factory() as session:
        made = await _copy(session, project_id, name, {})
        await session.commit()
        return made


async def copy_together(
    session_factory, project_ids: list[str], users: list[str]
) -> tuple[list[str], list[str]]:
    """Copy projects with the subflows that they use, which come first in ``project_ids``.

    The copies use the copied subflows, and so do the projects ``users`` from now on.
    Returns the copies, and which of ``users`` were changed.
    """
    ids: dict[str, str] = {}
    async with session_factory() as session:
        made = [await _copy(session, pid, None, ids) for pid in project_ids]
        query = select(Node).where(Node.project_id.in_(users))
        nodes = list(await session.scalars(query))
        frames = {
            n.id: n
            for n in nodes
            if n.node_name == SUBFLOW_FRAME and (n.params or {}).get("subflow_id") in ids
        }
        for node in nodes:
            if node.id in frames:
                node.params = _of_copy(node.params, ids)
            elif node.parent_id in frames:
                node.origin_id = ids.get(node.origin_id, node.origin_id)
        await session.commit()
        return made, sorted({n.project_id for n in frames.values()})


async def copy_subflow(
    session_factory,
    subflow: Project,
    nodes: list[dict],
    versions: list[SubflowVersion],
    name: str,
    description: str,
) -> tuple[Project, SubflowVersion | None]:
    """A new subflow with these nodes on its canvas.  ``versions`` are the original's.

    If what it gives is what one of them gives, it was already found good, so the copy is
    published as version 1 and can be used at once.  Otherwise the user publishes it.
    """
    keys = ("id", "node_name", "params", "in_ports", "gui_meta")
    drawn = [Node(**{k: n[k] for k in keys}, status="pending") for n in nodes]
    gives = (await asyncio.to_thread(blueprint, drawn, subflow.id)).nodes
    published = next((v for v in versions if same(gives, v.nodes)), None)

    canvas = {"id": new_id(), "name": "Subflow", "description": ""}
    here = {"workflow_id": canvas["id"], "parent_id": None}
    design = {
        "workflows": [canvas],
        "nodes": [{**{k: n[k] for k in keys}, **here} for n in nodes],
        "versions": [],
    }
    if published:
        ports = {"inputs": published.inputs, "outputs": published.outputs}
        design["versions"] = [{"number": 1, "note": "", "nodes": published.nodes, **ports}]
    made = Project(
        id=new_id(), user_id=subflow.user_id, name=name, description=description, kind="subflow"
    )
    async with session_factory() as session:
        version = (await _add(session, design, made, files_of=subflow.id) or [None])[0]
        await session.commit()
        await session.refresh(made)
        if version:
            await session.refresh(version)
    return made, version


# ── Files ──


async def export_project(session_factory, project: Project) -> dict:
    """The design as a file, for :func:`import_project`.  Uploaded files are not in it."""
    if project.kind != "project":
        raise DesignError("Only a project can be exported")
    async with session_factory() as session:
        return {"format_version": _FORMAT} | design_of(
            project, *await rows_of(session, [project.id])
        )


def _read(data: Any) -> dict:
    if not isinstance(data, dict) or data.get("format_version") != _FORMAT:
        raise DesignError("This is not a project exported by this version of AI-NO")
    try:
        design = Design.model_validate({k: v for k, v in data.items() if k != "format_version"})
    except ValidationError as e:
        [error, *_] = e.errors()
        place = ".".join(map(str, error["loc"]))
        text = error["msg"].removeprefix("Value error, ")
        raise DesignError(f"{place}: {text}" if place else text) from None
    if design.kind != "project" or design.versions:
        raise DesignError("Only a project can be imported")
    if not design.nodes:
        raise DesignError("There are no nodes in the file")
    found = design.model_dump()
    for node in found["nodes"]:
        entry = resolve_node(node["node_name"])  # none for a subflow's frame
        node["params"] |= entry["metadata"] if entry else {}
    return found


async def import_project(
    session_factory,
    data: Any,
    user_id: str,
    project_id: str | None = None,
    name: str | None = None,
    description: str | None = None,
) -> dict:
    """Import into ``project_id`` (already checked to be the user's) or a new project."""
    design = _read(data)
    async with session_factory() as session:
        project = project_id and await session.get(Project, project_id)
        if not project:
            project = Project(
                id=new_id(),
                name=str(name or design["name"])[:255],
                description=str(description or design["description"]),
                user_id=user_id,
            )
        await _add(session, design, project)
        await session.commit()
        result = {
            "project_id": project.id,
            "project_name": project.name,
            "workflows_imported": len(design["workflows"]),
            "nodes_imported": len(design["nodes"]),
        }
    if any(n["node_name"] == SUBFLOW_FRAME for n in design["nodes"]):
        await unpack_strays(session_factory, result["project_id"])
    return result
