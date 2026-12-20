"""Saving and loading node templates (sync, engine layer).

A template's result is a pickle the engine wrote itself, kept under
``ARTIFACT_DIR/_templates``.  It is only ever opened for the template's owner.
"""

import os
from typing import Any

import joblib

from app.core.ids import parse_id
from app.db.sql.models.node_template import NodeTemplate
from app.db.sql.models.project import Project
from app.engine.configs.const_ import SAVING_DIR
from app.engine.exceptions import DataLoadError, TemplateError, ValidationError

from .db import get_sync_session
from .execution import EnginePersistence, write_pickle


def template_path(template_id: str) -> str:
    return os.path.join(SAVING_DIR, "_templates", f"{template_id}.pkl")


def load_source(port_ref: str, project_id: str) -> tuple[dict, Any]:
    """Return ``(node metadata, result)`` for ``"node_id[:group:port]"``.

    With a port, only that output of a multi-output node is returned.
    """
    node_id, _, port = str(port_ref).partition(":")
    if not parse_id(node_id):
        raise ValidationError([f"Invalid node reference: {port_ref}"])
    success, node = EnginePersistence.load_node_data(node_id=node_id, project_id=project_id)
    if not success:
        raise DataLoadError(str(node))
    data = node.pop("node_data")
    if data is None:
        raise DataLoadError("This node has no result yet. Run it first.")
    if port:
        data = EnginePersistence.load_output(port_ref, project_id)
    return node, data


def _owner_id(session, project_id: str) -> str:
    owner = session.query(Project.user_id).filter_by(id=project_id).scalar()
    if owner is None:
        raise ValidationError(["Project not found"])
    return owner


def save_template(project_id: str, port_ref: str, name: str, description: str = "") -> str:
    """Save a node's result as a template of the project's owner; returns its id.

    Saving again under the same name replaces the previous version.
    """
    name = str(name or "").strip()
    if not name or len(name) > 255:
        raise ValidationError(["A template name of 1 to 255 characters is required"])
    node, data = load_source(port_ref, project_id)

    with get_sync_session() as session:
        user_id = _owner_id(session, project_id)
        template = session.query(NodeTemplate).filter_by(user_id=user_id, name=name).first()
        if template is None:
            template = NodeTemplate(user_id=user_id, name=name)
            session.add(template)
        template.description = str(description or "")
        template.node_name = node["node_name"]
        template.type = node["node_type"]
        template.params = node["params"]
        session.flush()
        write_pickle(data, template_path(template.id))
        session.commit()
        return template.id


def load_template(project_id: str, template_id: str) -> Any:
    """Return the saved result, provided the project's owner also owns the template."""
    # Also keeps the id from being used to escape the templates directory.
    template_id = parse_id(template_id)
    if not template_id:
        raise ValidationError(["Invalid template id"])
    with get_sync_session() as session:
        user_id = _owner_id(session, project_id)
        if not session.query(NodeTemplate.id).filter_by(id=template_id, user_id=user_id).first():
            raise TemplateError("Template not found")
    path = template_path(template_id)
    if not os.path.exists(path):
        raise TemplateError("Template file is missing")
    return joblib.load(path)


def delete_template_file(template_id: str) -> None:
    path = template_path(template_id)
    if os.path.exists(path):
        os.remove(path)
