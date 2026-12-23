"""The places that use a subflow: moving them to another version, and what its deletion leaves.

A use keeps the rows of nodes that are in both versions, so what did not change keeps its
result.  Nodes, and the subflow's inputs and outputs, are the same if they come from the same node
of the subflow, or else have the same name: restoring the subflow's history gives its nodes new ids.
"""

import asyncio
from dataclasses import dataclass

from sqlalchemy import select

from app.core import catalog
from app.core.catalog import SUBFLOW_FRAME, SUBFLOW_INPUT, SUBFLOW_OUTPUT
from app.core.ids import new_id
from app.core.ports import ref_node_id, remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow, WorkflowRun
from app.db.sql.repositories.node import remove_artifact
from app.db.sql.repositories.workflow import ACTIVE_RUN
from app.engine.connections import given_kind
from app.services.subflows.blueprint import title
from app.services.subflows.use import files_of, params_here, unpack


class RunningError(Exception):
    """A workflow cannot change under its run."""

    def __init__(self, places: list[str]):
        super().__init__(f"Running now: {', '.join(places)}. Wait until it ends, or stop it")


@dataclass
class Use:
    node_id: str
    version: int
    project_id: str
    project: str
    workflow_id: str
    workflow: str
    running: bool

    @property
    def place(self) -> str:
        return f"{self.project} / {self.workflow}"


async def uses_of(session_factory, subflow_id: str, user_id: str) -> list[Use]:
    """Every place where the user's workflows use the subflow."""
    async with session_factory() as session:
        rows = await session.execute(
            select(Node, Project.name, Workflow.name)
            .join(Project, Node.project_id == Project.id)
            .join(Workflow, Node.workflow_id == Workflow.id)
            .where(Project.user_id == user_id, Node.node_name == SUBFLOW_FRAME)
            .order_by(Project.name, Workflow.name, Node.id)
        )
        found = [r for r in rows if (r[0].params or {}).get("subflow_id") == subflow_id]
        active = await session.execute(
            select(WorkflowRun.workflow_id).where(
                WorkflowRun.workflow_id.in_({n.workflow_id for n, _, _ in found}),
                WorkflowRun.status.in_(ACTIVE_RUN),
            )
        )
        running = set(active.scalars())
        return [
            Use(
                node_id=n.id,
                version=n.params.get("version") or 0,
                project_id=n.project_id,
                project=project,
                workflow_id=n.workflow_id,
                workflow=workflow,
                running=n.workflow_id in running,
            )
            for n, project, workflow in found
        ]


def _match(here: list[Node], version: SubflowVersion) -> dict[str, Node]:
    """Which node of the use each node of the version is."""
    found = {}
    left = list(here)

    def pair(same) -> None:
        for node in version.nodes:
            if node["id"] in found:
                continue
            row = next(
                (r for r in left if r.node_name == node["node_name"] and same(r, node)), None
            )
            if row:
                found[node["id"]] = row
                left.remove(row)

    pair(lambda row, node: row.origin_id == node["id"])
    pair(
        lambda row, node: (
            title(row) == catalog.title(node["node_name"], node["gui_meta"].get("displayed_name"))
        )
    )
    return found


def _wanted(node: Node, key: str, nodes: dict[str, Node], seen=()) -> list[str]:
    """The kinds needed at an input, also beyond the inputs and outputs of other subflows."""
    if node.node_name not in (SUBFLOW_INPUT, SUBFLOW_OUTPUT):
        port = catalog.input_port(node.node_name, key)
        return [port["type"]] if port else []
    if node.id in seen:
        return []
    return [
        kind
        for n in nodes.values()
        for k, ref in (n.in_ports or {}).items()
        if ref and ref_node_id(ref) == node.id
        for kind in _wanted(n, k, nodes, (*seen, node.id))
    ]


def _cut(
    frame: Node, nodes: dict[str, Node], kept: dict[str, Node], version: SubflowVersion
) -> list[tuple[Node, str, dict]]:
    """The connections the version has no place for: where each arrives, and what to call it."""
    here = [n for n in nodes.values() if n.parent_id == frame.id]
    kinds = {
        kept[p["id"]].id: p["type"] for p in (*version.inputs, *version.outputs) if p["id"] in kept
    }
    found = []
    for port in here:
        if port.node_name == SUBFLOW_INPUT and (ref := (port.in_ports or {}).get("Value")):
            source = nodes.get(ref_node_id(ref))
            if source is None:
                continue
            kind, _ = given_kind(ref, nodes, frame.project_id)
            if port.id not in kinds or (kind and kind not in catalog.accepts(kinds[port.id])):
                found.append((port, "Value", {"source": title(source), "target": title(port)}))
        if port.node_name == SUBFLOW_OUTPUT:
            gone = port.id not in kinds
            for user in nodes.values():
                for key, ref in (user.in_ports or {}).items():
                    if not ref or ref_node_id(ref) != port.id or user.parent_id == frame.id:
                        continue
                    wanted = [] if gone else _wanted(user, key, nodes)
                    if gone or any(kinds[port.id] not in catalog.accepts(w) for w in wanted):
                        names = {"source": title(port), "target": title(user)}
                        found.append((user, key, names))
    return found


async def _loaded(session, frame_id: str) -> tuple[Node, dict[str, Node]]:
    frame = await session.get(Node, frame_id)
    rows = await session.execute(
        select(Node).where(Node.workflow_id == frame.workflow_id).order_by(Node.id)
    )
    return frame, {n.id: n for n in rows.scalars()}


def _changed(params: dict | None, original: dict) -> set[str]:
    """The parameters that the user changed where the subflow is used."""
    params = params or {}
    return {
        k
        for k in params.keys() | original.keys()
        if (k in params) != (k in original) or params.get(k) != original.get(k)
    }


def _with(new: dict, params: dict | None, names: set[str]) -> dict:
    """The new parameters, but with these as they are in ``params``."""
    params = params or {}
    kept = {k: v for k, v in new.items() if k not in names}
    return kept | {k: params[k] for k in names if k in params}


async def _changes(session, frame: Node, here: list[Node]) -> dict[str, set[str]]:
    """What the user changed in each node of this use, compared with the version it uses."""
    used = frame.params or {}
    nodes = await session.scalar(
        select(SubflowVersion.nodes).where(
            SubflowVersion.project_id == used.get("subflow_id"),
            SubflowVersion.number == used.get("version"),
        )
    )
    files = used.get("files") or {}
    original = {
        n["id"]: n["params"] | ({"dataset_path": files[n["id"]]} if n["id"] in files else {})
        for n in nodes or []
    }
    return {
        n.id: _changed(n.params, original[n.origin_id]) if n.origin_id in original else set()
        for n in here
    }


async def reset_params(session_factory, node_id: str, names: set[str]) -> Node | None:
    """Make these parameters of a node in a used subflow follow the subflow again."""
    async with session_factory() as session:
        node = await session.get(Node, node_id)
        frame = await session.get(Node, node.parent_id) if node.parent_id else None
        if frame is None:
            return None
        version = await session.scalar(
            select(SubflowVersion).where(
                SubflowVersion.project_id == frame.params["subflow_id"],
                SubflowVersion.number == frame.params["version"],
            )
        )
        origin = next((n for n in version.nodes if n["id"] == node.origin_id), None)
        if origin is None:
            return None
        wanted = {**origin, "params": {k: v for k, v in origin["params"].items() if k in names}}
        found = await asyncio.to_thread(params_here, [wanted], version.project_id, node.project_id)
        params = _with(node.params or {}, found[node.origin_id], names)
        files = (frame.params.get("files") or {}) | files_of(found)
        frame.params = {**frame.params, "files": files}
        if params != node.params:
            node.params, node.status = params, "pending"
        await session.commit()
        await session.refresh(node)
        return node


async def what_it_loses(session_factory, frame_id: str, version: SubflowVersion) -> dict:
    """What using this version would lose: connections, and parameters that the user changed."""
    async with session_factory() as session:
        frame, nodes = await _loaded(session, frame_id)
        here = [n for n in nodes.values() if n.parent_id == frame.id]
        kept = _match(here, version)
        cut = await asyncio.to_thread(_cut, frame, nodes, kept, version)
        changes = await _changes(session, frame, here)
        staying = {row.id for row in kept.values()}
        return {
            "cut": [names for _, _, names in cut],
            "lost": [
                {"node": title(n), "params": sorted(changes[n.id])}
                for n in here
                if n.id not in staying and changes[n.id]
            ],
        }


async def use_version(session_factory, frame_id: str, version: SubflowVersion) -> None:
    """Make a use of the subflow like this version; what did not change keeps its result.

    Parameters that the user changed here stay as they are.
    """
    async with session_factory() as session:
        frame, nodes = await _loaded(session, frame_id)
        here = [n for n in nodes.values() if n.parent_id == frame.id]
        kept = _match(here, version)
        cut = await asyncio.to_thread(_cut, frame, nodes, kept, version)
        params = await asyncio.to_thread(
            params_here, version.nodes, version.project_id, frame.project_id
        )
        changes = await _changes(session, frame, here)
        for node, key, _ in cut:
            node.in_ports = {k: r for k, r in node.in_ports.items() if k != key}
            node.status = "pending"

        ids = {n["id"]: kept[n["id"]].id if n["id"] in kept else new_id() for n in version.nodes}
        for node in version.nodes:
            in_ports = remap_port_refs(node["in_ports"], ids)
            row = kept.get(node["id"])
            wanted = params[node["id"]]
            if row is not None:
                wanted = _with(wanted, row.params, changes[row.id])
            if row is None:
                row = Node(
                    id=ids[node["id"]],
                    node_name=node["node_name"],
                    project_id=frame.project_id,
                    workflow_id=frame.workflow_id,
                    parent_id=frame.id,
                    status="pending",
                )
                session.add(row)
            elif node["node_name"] == SUBFLOW_INPUT:
                in_ports = row.in_ports or {}  # what this workflow connected
            elif (row.params or {}, row.in_ports or {}) != (wanted, in_ports):
                row.status = "pending"
            row.params, row.in_ports = wanted, in_ports
            gui = node["gui_meta"]
            if node["node_name"] == SUBFLOW_INPUT:
                # The cable to it is of this workflow, so how it is drawn is too.
                gui = {**gui, "marked_inputs": (row.gui_meta or {}).get("marked_inputs") or []}
            row.gui_meta, row.origin_id = gui, node["id"]

        staying = {row.id for row in kept.values()}
        gone = [n for n in here if n.id not in staying]
        payloads = [n.payload for n in gone]
        for node in gone:
            await session.delete(node)
        frame.params = {
            **frame.params,
            "version": version.number,
            "files": files_of(params),
        }
        await session.commit()
    for payload in payloads:
        await asyncio.to_thread(remove_artifact, payload)


async def let_go(session_factory, subflow_id: str, user_id: str) -> None:
    """Before a subflow is deleted: the places that use it get nodes of their own."""
    uses = await uses_of(session_factory, subflow_id, user_id)
    if running := [u.place for u in uses if u.running]:
        raise RunningError(running)
    for use in uses:
        async with session_factory() as session:
            frame = await session.get(Node, use.node_id)
        await unpack(session_factory, frame)


async def unpack_strays(session_factory, project_id: str) -> None:
    """Do the same for uses of subflows that are not there: history and imports can bring them."""
    async with session_factory() as session:
        project = await session.get(Project, project_id)
        rows = await session.execute(
            select(Node).where(Node.project_id == project_id, Node.node_name == SUBFLOW_FRAME)
        )
        frames = list(rows.scalars())
        known = await session.execute(
            select(SubflowVersion.project_id, SubflowVersion.number)
            .join(Project, SubflowVersion.project_id == Project.id)
            .where(Project.user_id == project.user_id)
        )
        versions = {tuple(row) for row in known}
    for frame in frames:
        params = frame.params or {}
        if (params.get("subflow_id"), params.get("version")) not in versions:
            await unpack(session_factory, frame)
