"""A new inference flow made from a published version of another one, with an endpoint of its own."""

import os
import shutil
from datetime import datetime, timezone

from app.core import catalog
from app.core.ids import new_id
from app.core.ports import ref_node_id, remap_port_refs
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.db.sql.models.workflow import Workflow
from app.engine.exceptions import SavedNodeError
from app.engine.lineage import PREPROCESSOR
from app.engine.repositories import formats, saved
from app.engine.repositories.db import get_sync_session

from . import examples
from .draft import discard
from .publish import PublishError, publish, version_dir


def _facts(session, node: dict, format: str) -> dict:
    """What is known of a trained result in a version. Those from before 0.8.0 did not keep it."""
    if kept := node.get("saved"):
        return kept
    saved_id = node["params"].get("saved_id")
    row = session.get(SavedNode, saved_id) if saved_id else None
    if row and row.saved_at.isoformat() == node.get("saved_at"):
        return {"node_name": row.node_name, "params": row.params, "trained_on": row.trained_on}
    maker = "nn_fitter" if format == "pth" else "model_fitter"
    return {"node_name": maker, "params": {}, "trained_on": None}


def _port_type(nodes: list[dict], holder: str) -> str:
    """By what it is connected to: a version only has nodes that are used."""
    keys = {k for n in nodes for k, ref in n["in_ports"].items() if ref_node_id(ref) == holder}
    return "fitted_preprocessor" if PREPROCESSOR in keys else "fitted_model"


def copy_version(flow_id: str, number: int, name: str, description: str) -> tuple[str, str]:
    """Make the flow and publish it, so it answers as the version does. Returns the ids of both."""
    made_id, canvas_id = new_id(), new_id()
    files: list[tuple[str, SavedNode]] = []
    with get_sync_session() as session:
        found = session.query(InferenceVersion).filter_by(project_id=flow_id, number=number)
        version = found.first()
        if version is None:
            raise SavedNodeError(f"There is no version {number}")
        user_id = session.get(Project, flow_id).user_id
        ids = {n["id"]: new_id() for n in version.nodes}
        nodes, rows, names = [], [], set()
        for n in version.nodes:
            params = dict(n["params"])
            title = catalog.title(n["node_name"], n["gui_meta"].get("displayed_name"))
            if n["node_name"] == catalog.TRAINED:
                format = formats.extension(n["file"])
                called, i = title, 2
                while called in names:
                    called, i = f"{title[:245]} {i}", i + 1
                names.add(called)
                row = SavedNode(
                    id=new_id(),
                    user_id=user_id,
                    project_id=made_id,
                    name=called,
                    description="",
                    kind="model",
                    port_type=_port_type(version.nodes, n["id"]),
                    format=format,
                    saved_at=datetime.now(timezone.utc),
                    **_facts(session, n, format),
                )
                rows.append(row)
                files.append((os.path.join(version_dir(version), n["file"]), row))
                params["saved_id"] = row.id
            nodes.append(
                Node(
                    id=ids[n["id"]],
                    project_id=made_id,
                    workflow_id=canvas_id,
                    node_name=n["node_name"],
                    params=params,
                    gui_meta=n["gui_meta"],
                    in_ports=remap_port_refs(n["in_ports"], ids),
                    status="pending",
                )
            )
        was = session.get(Project, flow_id).name
        session.add(
            Project(
                id=made_id, user_id=user_id, name=name, description=description, kind="inference"
            )
        )
        session.flush()
        session.add(Workflow(id=canvas_id, project_id=made_id, name="Inference"))
        session.flush()
        session.add_all([*nodes, *rows])
        session.commit()
        targets = [(source, saved.file_of(row)) for source, row in files]
    try:
        for source, target in targets:
            formats.written(target, lambda part, source=source: shutil.copyfile(source, part))
        examples.copy(flow_id, made_id)
        # It was good enough to publish before, so what it warns about is known.
        note = f"Copied from {was}, version {number}"
        return made_id, publish(made_id, note[:2000], anyway=True)
    except BaseException as e:
        discard(user_id, made_id)
        if isinstance(e, PublishError):
            raise SavedNodeError(". ".join(e.messages)) from None
        if isinstance(e, FileNotFoundError):
            raise SavedNodeError("What this version was made with is missing") from None
        raise
