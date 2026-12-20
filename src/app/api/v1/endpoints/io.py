"""I/O endpoints (project export/import).

Export/import operate only on JSON.  The legacy ``.ainoprj`` binary format
depended on a ``jsonAinoConverter.py`` helper that is not part of this
repository, so requesting it returns 400 rather than a 500.

All filesystem access is confined to ``ARTIFACT_DIR`` via ``safe_join`` — a
caller may choose a filename, never a location — and every project lookup is
scoped to the authenticated user.
"""

import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from app.core.auth import get_current_user
from app.core.ownership import get_owned_project
from app.core.paths import safe_join
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.workflow import WorkflowRepository
from app.engine.configs.const_ import SAVING_DIR
from app.services.project_transfer import ImportDataError, build_export
from app.services.project_transfer import import_project as import_project_data

from ...schemas.request import (
    ExportProjectRequest,
    ImportProjectRequest,
)

io_router = APIRouter(prefix="/io", tags=["io"])


def _io_dir(user: dict) -> str:
    """Server-side export/import directory — private to each user."""
    return os.path.join(SAVING_DIR, "_io", str(user["id"]))


@io_router.post("/export-project")
async def export_project(
    request: Request,
    body: ExportProjectRequest,
    user: dict = Depends(get_current_user),
):
    """Export a project to JSON."""
    if (body.format or "json").lower() != "json":
        raise HTTPException(status_code=400, detail="Only 'json' export is supported")

    project = await get_owned_project(request, body.project_id, user)

    node_repo = NodeRepository(request.app.state.db_client)
    nodes = await node_repo.get_by_project(body.project_id)
    workflows = await WorkflowRepository(request.app.state.db_client).get_by_project(project.id)
    export_data = build_export(project, workflows, nodes)

    json_str = json.dumps(export_data, indent=4)
    file_name = (body.file_name or project.name.replace(" ", "_") + "_export").removesuffix(".json")

    if body.folder_path:
        save_path = safe_join(_io_dir(user), body.folder_path, file_name + ".json")
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        with open(save_path, "w", encoding="utf-8") as f:
            f.write(json_str)
        return {"message": f"Exported to {save_path}", "path": save_path}

    return Response(
        content=json_str,
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={file_name}.json"},
    )


def _read_export(user: dict, body: ImportProjectRequest):
    if not body.path:
        raise HTTPException(status_code=400, detail="Either 'data' or 'path' is required")
    extension = os.path.splitext(body.path.lower())[1].lstrip(".")
    if (extension if body.format == "auto" else body.format) != "json":
        raise HTTPException(status_code=400, detail="Only 'json' import is supported")
    file_path = safe_join(_io_dir(user), body.path)
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Import file not found")
    try:
        with open(file_path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="The file is not valid JSON") from exc


@io_router.post("/import-project")
async def import_project(
    request: Request,
    body: ImportProjectRequest,
    user: dict = Depends(get_current_user),
):
    """Import an exported project, sent in ``data`` or stored in the I/O directory.

    Everything is created anew, in a new project unless ``project_id`` is given.
    """
    if body.project_id:
        await get_owned_project(request, body.project_id, user)

    data, name = body.data, body.name
    if data is None:
        data = _read_export(user, body)
        name = name or os.path.splitext(os.path.basename(body.path))[0]

    try:
        result = await import_project_data(
            request.app.state.db_client,
            data,
            user_id=user["id"],
            project_id=body.project_id,
            name=name,
            description=body.description,
        )
    except ImportDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "success": True,
        "message": f"Imported {result['nodes_imported']} nodes into '{result['project_name']}'",
        **result,
    }
