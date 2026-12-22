"""Project export and import as JSON.

An export carries the design only — workflows, nodes, params, connections and
layout — never results or server paths.  An import always creates new rows with
new ids, inside one transaction: it either succeeds completely or changes nothing.
"""

import datetime
from typing import Any

from app.core.catalog import SUBFLOW_FRAME
from app.core.ids import new_id, parse_id
from app.core.ports import remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow
from app.engine.configs.registry import resolve_node
from app.services.subflow_update import unpack_strays


class ImportDataError(ValueError):
    """The import data is unusable; the message is safe to show to the user."""


# Changes with what an export looks like; only files of this one can be imported.
_FORMAT = 3


def build_export(project: Project, workflows: list[Workflow], nodes: list[Node]) -> dict:
    return {
        "format_version": _FORMAT,
        "project_id": project.id,
        "project_name": project.name,
        "project_description": project.description or "",
        "export_date": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "model": project.model or "",
        "dataset": project.dataset or "",
        "workflows": [
            {"id": w.id, "name": w.name, "description": w.description or ""} for w in workflows
        ],
        "nodes": [
            {
                "id": n.id,
                "node_name": n.node_name,
                "params": n.params or {},
                "task": n.task,
                "type": n.type,
                "workflow_id": n.workflow_id,
                "parent_id": n.parent_id,
                "origin_id": n.origin_id,
                "gui_meta": n.gui_meta or {},
                "in_ports": n.in_ports or {},
            }
            for n in nodes
            if n.workflow_id  # others can be neither seen nor run
        ],
    }


def _old_id(value: Any, what: str) -> str:
    """An id inside the file, which only links its parts."""
    found = parse_id(value)
    if not found:
        raise ImportDataError(f"{what} must be an id, got {value!r}")
    return found


def _dict(node: dict, key: str, index: int) -> dict:
    value = node.get(key) or {}
    if not isinstance(value, dict):
        raise ImportDataError(f"Node {index}: '{key}' must be an object")
    return value


def _ports(node: dict, key: str, index: int) -> dict[str, str]:
    return {str(k): str(v) for k, v in _dict(node, key, index).items()}


def _parse_nodes(items: Any) -> list[dict]:
    if not isinstance(items, list) or not items:
        raise ImportDataError("No nodes found in import data")
    parsed, seen = [], set()
    for index, node in enumerate(items, 1):
        if not isinstance(node, dict):
            raise ImportDataError(f"Node {index} is not an object")
        name = node.get("node_name")
        entry = resolve_node(name) if isinstance(name, str) else None
        if not entry and name != SUBFLOW_FRAME:
            raise ImportDataError(f"Node {index}: unknown node '{name}'")
        old_id = _old_id(node.get("id"), f"Node {index}: id")
        if old_id in seen:
            raise ImportDataError(f"Node {index}: duplicate id {old_id}")
        seen.add(old_id)
        parsed.append(
            {
                "old_id": old_id,
                "workflow_id": _old_id(node.get("workflow_id"), f"Node {index}: workflow_id"),
                "node_name": name,
                "parent_id": _old_id(node["parent_id"], f"Node {index}: parent_id")
                if node.get("parent_id") is not None
                else None,
                "origin_id": parse_id(node.get("origin_id")),
                "params": {**_dict(node, "params", index), **(entry["metadata"] if entry else {})},
                "gui_meta": _dict(node, "gui_meta", index),
                "in_ports": _ports(node, "in_ports", index),
            }
        )
    return parsed


def _parse_workflows(items: Any, nodes: list[dict]) -> dict[str, dict]:
    """Map each old workflow id to its name."""
    if not isinstance(items, list):
        raise ImportDataError("'workflows' must be a list")
    workflows: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            raise ImportDataError("Each workflow must be an object")
        workflows[_old_id(item.get("id"), "Workflow id")] = {
            "name": str(item.get("name") or "Untitled")[:255],
            "description": str(item.get("description") or ""),
        }
    for index, node in enumerate(nodes, 1):
        if node["workflow_id"] not in workflows:
            raise ImportDataError(f"Node {index} is in a workflow that is not in the file")
    return workflows


async def import_project(
    session_factory,
    data: Any,
    user_id: str,
    project_id: str | None = None,
    name: str | None = None,
    description: str | None = None,
) -> dict:
    """Import into ``project_id`` (already checked to be the user's) or a new project."""
    if not isinstance(data, dict) or data.get("format_version") != _FORMAT:
        raise ImportDataError("This is not a project exported by this version of AI-NO")
    nodes = _parse_nodes(data.get("nodes"))
    workflows = _parse_workflows(data.get("workflows") or [], nodes)

    async with session_factory() as session:
        if project_id is not None:
            project = await session.get(Project, project_id)
        else:
            project = Project(
                name=str(name or data.get("project_name") or "Imported project")[:255],
                description=str(description or data.get("project_description") or ""),
                model=str(data.get("model") or "")[:255],
                dataset=str(data.get("dataset") or "")[:255],
                user_id=user_id,
            )
            session.add(project)
            await session.flush()

        rows = {
            old_id: Workflow(project_id=project.id, **fields)
            for old_id, fields in workflows.items()
        }
        session.add_all(rows.values())
        await session.flush()

        new_ids = [new_id() for _ in nodes]
        mapping = {n["old_id"]: i for n, i in zip(nodes, new_ids)}
        frames = {n["old_id"]: n["workflow_id"] for n in nodes if n["node_name"] == SUBFLOW_FRAME}
        # A subflow's frame goes first, as the nodes in it refer to it.
        ordered = sorted(
            zip(nodes, new_ids), key=lambda pair: pair[0]["node_name"] != SUBFLOW_FRAME
        )
        for node, node_id in ordered:
            frame_id = node["parent_id"]
            inside = frame_id in frames and frames[frame_id] == node["workflow_id"]
            inside = inside and node["node_name"] != SUBFLOW_FRAME
            session.add(
                Node(
                    id=node_id,
                    node_name=node["node_name"],
                    params=node["params"],
                    gui_meta=node["gui_meta"],
                    in_ports=remap_port_refs(node["in_ports"], mapping),
                    project_id=project.id,
                    workflow_id=rows[node["workflow_id"]].id,
                    parent_id=mapping[frame_id] if inside else None,
                    origin_id=node["origin_id"] if inside else None,
                    status="pending",
                )
            )
            if node["node_name"] == SUBFLOW_FRAME:
                await session.flush()
        await session.commit()
        result = {
            "project_id": project.id,
            "project_name": project.name,
            "workflows_imported": len(rows),
            "nodes_imported": len(nodes),
        }
    if frames:
        await unpack_strays(session_factory, result["project_id"])
    return result
