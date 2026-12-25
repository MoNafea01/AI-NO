"""What a project is, without what belongs to one computer or one run: its *design*.

A project with its workflows, nodes and, for a subflow, its published versions, all with their
own ids.  Results and history are not part of it.  Synchronising, exporting, importing and copying
a project all use this one form; a new column that is part of the design is added here.
"""

import hashlib
import json
import math
from pathlib import PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.catalog import SUBFLOW_FRAME, why_not_in
from app.core.ids import Id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.engine.configs.registry import resolve_node

from .one_port import one_port


class DesignError(ValueError):
    """The design is unusable; the message is safe to show to the user."""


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
            if problem := why_not_in(self.kind, node.node_name):
                raise ValueError(problem)
            if node.workflow_id not in workflows:
                raise ValueError("A node is in a workflow that is not in the project")
            if node.parent_id and (
                node.id in frames or frames.get(node.parent_id) != node.workflow_id
            ):
                raise ValueError("A node is in a subflow that is not in its workflow")
        _check_storable(self.model_dump())
        return self

    @model_validator(mode="after")
    def _as_now(self) -> "Design":
        for workflow in self.workflows:
            nodes = [n for n in self.nodes if n.workflow_id == workflow.id]
            new = one_port([n.model_dump() for n in nodes])
            for node in nodes:
                for key, value in new.get(node.id, {}).items():
                    setattr(node, key, value)
        for version in self.versions:
            new = one_port(version.nodes)
            version.nodes = [{**n, **new.get(n.get("id"), {})} for n in version.nodes]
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


def without_paths(params: dict | None) -> dict:
    found = dict(params or {})
    for key in _PATHS:
        if key in found:
            found[key] = _file_name(found[key])
    if isinstance(found.get("files"), dict):  # of a subflow's frame
        found["files"] = {k: _file_name(v) for k, v in found["files"].items()}
    return found


def with_my_paths(params: dict, mine: dict | None) -> dict:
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


# ── From the rows ──


def _workflow_part(row: Workflow) -> dict:
    return {"id": row.id, "name": row.name, "description": row.description or ""}


def node_part(row: Node) -> dict:
    return {
        "id": row.id,
        "node_name": row.node_name,
        "workflow_id": row.workflow_id,
        "parent_id": row.parent_id,
        "origin_id": row.origin_id,
        "params": row.params or {},
        "in_ports": row.in_ports or {},
        "gui_meta": row.gui_meta or {},
    }


def version_part(row: SubflowVersion) -> dict:
    return {
        "id": row.id,
        "number": row.number,
        "note": row.note,
        "nodes": row.nodes,
        "inputs": row.inputs,
        "outputs": row.outputs,
    }


def shared(part: dict) -> dict:
    """A design, or a part of one, as others may have it: without the paths of this computer."""
    found = dict(part)
    if "params" in found:
        found["params"] = without_paths(found["params"])
    for key in ("nodes", "versions"):
        if key in found:
            found[key] = [shared(p) for p in found[key]]
    return found


def plain(value: Any) -> Any:
    """The same for 2 and 2.0: browsers and databases do not keep them apart."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def design_of(project: Project, workflows: list, nodes: list, versions: list) -> dict:
    """What :class:`Design` describes, but still with the paths of this computer, see :func:`shared`."""
    return {
        "kind": project.kind,
        "name": project.name,
        "description": project.description or "",
        "deleted_version": project.deleted_version,
        "workflows": [_workflow_part(w) for w in workflows],
        "nodes": [node_part(n) for n in nodes],
        "versions": [version_part(v) for v in versions],
    }


def fingerprint(design: dict) -> str:
    text = json.dumps(plain(design), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
