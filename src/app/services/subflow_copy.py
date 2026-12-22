"""Copying a subflow: as it is drawn now, or as one of its published or saved versions was."""

import asyncio
from types import SimpleNamespace

from app.core.ids import new_id
from app.core.ports import remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.services.subflow_use import params_here
from app.services.subflows import blueprint, same


def _drawing(nodes: list[dict]) -> list[SimpleNamespace]:
    """A saved canvas, as if its nodes were rows."""
    return [
        SimpleNamespace(
            id=n["id"],
            node_name=n["node_name"],
            params=n.get("params") or {},
            in_ports=n.get("in_ports") or {},
            gui_meta=n.get("gui_meta") or {},
            status="pending",
        )
        for n in nodes
    ]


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
    drawn = await asyncio.to_thread(blueprint, _drawing(nodes), subflow.id)
    published = next((v for v in versions if same(drawn.nodes, v.nodes)), None)

    made = Project(
        id=new_id(), user_id=subflow.user_id, name=name, description=description, kind="subflow"
    )
    canvas = Workflow(id=new_id(), project_id=made.id, name="Subflow")
    files = await asyncio.to_thread(params_here, nodes, subflow.id, made.id)
    ids = {n["id"]: new_id() for n in nodes}

    def moved(node: dict) -> dict:
        return {
            "id": ids[node["id"]],
            "node_name": node["node_name"],
            "params": files[node["id"]],
            "in_ports": remap_port_refs(node["in_ports"], ids),
            "gui_meta": node["gui_meta"],
        }

    rows = [
        Node(**moved(n), project_id=made.id, workflow_id=canvas.id, out_ports={}, status="pending")
        for n in nodes
    ]
    version = published and SubflowVersion(
        project_id=made.id,
        number=1,
        note="",
        nodes=[moved(n) for n in published.nodes],
        inputs=[{**p, "id": ids[p["id"]]} for p in published.inputs],
        outputs=[{**p, "id": ids[p["id"]]} for p in published.outputs],
    )
    async with session_factory() as session:
        for step in ([made], [canvas], [*rows, version] if version else rows):
            session.add_all(step)
            await session.flush()
        await session.commit()
        await session.refresh(made)
        if version:
            await session.refresh(version)
    return made, version
