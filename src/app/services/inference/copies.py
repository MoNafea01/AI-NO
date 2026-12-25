"""A new inference flow made from a published version of another one, with an endpoint of its own."""

from app.core import catalog
from app.core.ids import new_id
from app.core.ports import remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.db.sql.models.workflow import Workflow
from app.engine.exceptions import SavedNodeError
from app.engine.repositories import saved
from app.engine.repositories.db import get_sync_session

from . import examples
from .draft import discard
from .publish import PublishError, publish
from .versions import as_saved, copy_files, find


def copy_version(flow_id: str, number: int, name: str, description: str) -> tuple[str, str]:
    """Make the flow and publish it, so it answers as the version does. Returns the ids of both."""
    made_id, canvas_id = new_id(), new_id()
    files: list[tuple[str, SavedNode]] = []
    with get_sync_session() as session:
        version = find(session, flow_id, number)
        user_id = session.get(Project, flow_id).user_id
        ids = {n["id"]: new_id() for n in version.nodes}
        nodes, rows, names = [], [], set()
        for n in version.nodes:
            params = dict(n["params"])
            if n["node_name"] == catalog.TRAINED:
                file, row = as_saved(session, version, n, names, made_id, user_id)
                rows.append(row)
                files.append((file, row))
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
        copy_files(targets)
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
