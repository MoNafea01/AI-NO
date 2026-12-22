"""A subflow inside a workflow.

Using a subflow adds a ``subflow`` node, which is only its frame, and a copy of every node of the
version with ``parent_id`` naming the frame.  The copies are ordinary nodes: they run, keep
their results and are connected like any other.  What is outside connects to the copies of
the subflow's ``subflow_input`` and ``subflow_output`` nodes, so a run needs to know nothing of frames.

``origin_id`` is the node of the version that a copy was made from.
"""

import asyncio
import filecmp
import os
import shutil
import uuid

from sqlalchemy import delete, select

from app.core.catalog import SUBFLOW_FRAME, SUBFLOW_INPUT, SUBFLOW_OUTPUT
from app.core.ids import new_id
from app.core.paths import is_within
from app.core.ports import remap_port_refs, without_subflow_ports
from app.core.storage import resolve_dataset_path, uploads_dir
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.repositories.node import remove_artifact


def _bring_file(path: str, from_id: str, project_id: str) -> str:
    """Copy a file uploaded to one project, or subflow, into another; returns its name there."""
    try:
        source = resolve_dataset_path(path, from_id)
    except (PermissionError, FileNotFoundError):
        return path  # the node says so when it runs
    if not is_within(uploads_dir(from_id), source):
        return path  # one that every project can read
    folder = uploads_dir(project_id)
    os.makedirs(folder, exist_ok=True)
    stem, extension = os.path.splitext(os.path.basename(source))
    name, number = stem + extension, 2
    while os.path.exists(target := os.path.join(folder, name)):
        if filecmp.cmp(source, target, shallow=False):
            return name
        name, number = f"{stem} ({number}){extension}", number + 1
    partial = os.path.join(folder, f".{uuid.uuid4().hex[:12]}.tmp")
    try:
        shutil.copyfile(source, partial)
        os.replace(partial, target)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    return name


def params_here(nodes: list[dict], from_id: str, project_id: str) -> dict[str, dict]:
    """Each node's parameters, naming the project's own copies of the files."""
    found = {}
    for node in nodes:
        params = dict(node["params"])
        if params.get("dataset_path"):
            params["dataset_path"] = _bring_file(str(params["dataset_path"]), from_id, project_id)
        found[node["id"]] = params
    return found


def files_of(params: dict[str, dict]) -> dict[str, str]:
    """The files that a subflow's nodes were given here, which can have other names than there.

    The frame keeps them, so that choosing another file can be told from having the subflow's.
    """
    return {key: p["dataset_path"] for key, p in params.items() if p.get("dataset_path")}


async def use_subflow(
    session_factory,
    subflow: Project,
    version: SubflowVersion,
    project_id: str,
    workflow_id: str,
    place: tuple[float, float],
) -> list[Node]:
    """Add the subflow to a workflow; returns its frame, then the nodes in it."""
    params = await asyncio.to_thread(params_here, version.nodes, subflow.id, project_id)
    ids = {n["id"]: new_id() for n in version.nodes}
    here = {"project_id": project_id, "workflow_id": workflow_id, "status": "pending"}
    frame = Node(
        id=new_id(),
        node_name=SUBFLOW_FRAME,
        params={
            "subflow_id": subflow.id,
            "version": version.number,
            "files": files_of(params),
        },
        gui_meta={"displayed_name": subflow.name, "location_x": place[0], "location_y": place[1]},
        in_ports={},
        out_ports={},
        **here,
    )
    inner = [
        Node(
            id=ids[n["id"]],
            node_name=n["node_name"],
            params=params[n["id"]],
            gui_meta=n["gui_meta"],
            in_ports=remap_port_refs(n["in_ports"], ids),
            out_ports={},
            parent_id=frame.id,
            origin_id=n["id"],
            **here,
        )
        for n in version.nodes
    ]
    async with session_factory() as session:
        session.add(frame)
        await session.flush()  # the others refer to it
        session.add_all(inner)
        await session.commit()
        for node in (frame, *inner):
            await session.refresh(node)
    return [frame, *inner]


async def unpack(session_factory, frame: Node) -> None:
    """Turn a subflow in a workflow into ordinary nodes, connected to the rest as before.

    Results stay: every node still gets the same values.
    """
    async with session_factory() as session:
        rows = await session.execute(select(Node).where(Node.workflow_id == frame.workflow_id))
        nodes = list(rows.scalars().all())
        inner = [n for n in nodes if n.parent_id == frame.id]
        ports = {n.id: n for n in inner if n.node_name in (SUBFLOW_INPUT, SUBFLOW_OUTPUT)}

        for node in nodes:
            found = without_subflow_ports(node.in_ports, ports)
            if node.id not in ports and found != (node.in_ports or {}):
                node.in_ports = found

        kept = [n for n in inner if n.id not in ports]
        places = [
            ((n.gui_meta or {}).get("location_x", 0), (n.gui_meta or {}).get("location_y", 0))
            for n in kept
        ]
        gui = frame.gui_meta or {}
        dx = gui.get("location_x", 0) - min((x for x, _ in places), default=0)
        dy = gui.get("location_y", 0) - min((y for _, y in places), default=0)
        for node, (x, y) in zip(kept, places):
            node.parent_id = node.origin_id = None
            node.gui_meta = {**(node.gui_meta or {}), "location_x": x + dx, "location_y": y + dy}
        await session.flush()  # before the frame takes what is still in it along
        payloads = [n.payload for n in ports.values()]
        await session.execute(delete(Node).where(Node.id.in_([*ports, frame.id])))
        await session.commit()
    for payload in payloads:
        await asyncio.to_thread(remove_artifact, payload)
