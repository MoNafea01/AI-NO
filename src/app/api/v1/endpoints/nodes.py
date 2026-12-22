"""Node CRUD + I/O endpoints."""

import asyncio
import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from app.core.auth import get_current_user
from app.core.ids import Id, parse_id
from app.core.ownership import get_owned_project, require_node, require_project
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.node_template import NodeTemplateRepository

from ...schemas.request import (
    NodeCreate,
    NodeLoadRequest,
    NodeSaveRequest,
    NodeTemplateLoadRequest,
    NodeTemplateSaveRequest,
    NodeUpdate,
)
from ...schemas.response import (
    MessageResponse,
    NodeResponse,
    NodeResultResponse,
    NodeTemplateResponse,
    SavedResponse,
)
from ._helpers import create_pending_node, node_response, node_result

nodes_router = APIRouter(prefix="/nodes", tags=["nodes"])


def _get_repo(request: Request) -> NodeRepository:
    return NodeRepository(request.app.state.db_client)


async def _check_workflow(request: Request, workflow_id: Id | None, project_id: Id) -> None:
    if workflow_id and not await _get_repo(request).workflow_in_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")


def _artifact_path(project_id: Id, node_path: str) -> str:
    """Resolve a caller-named artifact file inside the project's artifact dir."""
    from app.core.paths import safe_join
    from app.engine.configs.const_ import SAVING_DIR

    return safe_join(SAVING_DIR, str(project_id), node_path)


# ── CRUD ─────────────────────────────────────────────────────────────────


@nodes_router.get("/", response_model=list[NodeResponse])
async def list_nodes(
    request: Request,
    project_id: Id,
    workflow_id: Id | None = None,
    skip: int = 0,
    limit: int = 1000,
    _project=Depends(require_project),
):
    repo = _get_repo(request)
    if workflow_id is not None:
        nodes = await repo.get_by_workflow(
            workflow_id=workflow_id, project_id=project_id, skip=skip, limit=limit
        )
    else:
        nodes = await repo.get_by_project(project_id=project_id, skip=skip, limit=limit)
    return [node_response(n) for n in nodes]


@nodes_router.post("/", response_model=NodeResponse, status_code=status.HTTP_201_CREATED)
async def create_node(
    request: Request,
    body: NodeCreate,
    project_id: Id,
    workflow_id: Id | None = None,
    _project=Depends(require_project),
):
    """Unified node creation — resolves type/defaults/metadata from registry."""
    workflow_id = workflow_id or body.workflow_id
    await _check_workflow(request, workflow_id, project_id)

    result = await create_pending_node(
        request, body.node_name, body.model_dump(), project_id=project_id, workflow_id=workflow_id
    )
    return result


# ── Static paths BEFORE /{node_pk} to avoid route shadowing ──


@nodes_router.delete("/clear-project/", response_model=MessageResponse)
async def clear_project_nodes(
    request: Request,
    project_id: Id,
    with_files: bool = False,
    _project=Depends(require_project),
):
    repo = _get_repo(request)
    if with_files:
        count = await repo.clear_project_with_files(project_id)
    else:
        count = await repo.clear_project_nodes(project_id)
    return MessageResponse(message=f"Cleared {count} nodes from project {project_id}")


@nodes_router.delete("/clear-workflow/", response_model=MessageResponse)
async def clear_workflow_nodes(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    with_files: bool = False,
    _project=Depends(require_project),
):
    repo = _get_repo(request)
    if with_files:
        count = await repo.clear_workflow_with_files(workflow_id, project_id)
    else:
        count = await repo.clear_workflow_nodes(workflow_id, project_id)
    return MessageResponse(message=f"Cleared {count} nodes from workflow {workflow_id}")


# ── I/O endpoints (moved from io.py) ──


@nodes_router.post("/save")
async def save_node(
    request: Request,
    body: NodeSaveRequest,
    project_id: Id,
    _project=Depends(require_project),
):
    """Save a node payload to disk (inside the project's artifact directory)."""
    from app.engine.repositories.execution import EnginePersistence

    payload = body.node
    raw_path = body.params.get("node_path", "")
    if not raw_path:
        return {"message": "Path is required", "error": True}
    path = _artifact_path(project_id, raw_path)

    if isinstance(payload, str):
        success, payload = await asyncio.to_thread(
            EnginePersistence.load_node_data, node_id=payload, project_id=project_id
        )
        if not success:
            return {"message": payload, "error": True}
        if payload.get("node_data") is None:
            return {"message": "This node has no result yet. Run it first.", "error": True}
    elif not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="node must be a node id or an object")

    # Only a file is written. The payload may come from the caller, so it must
    # never reach the nodes table, where its ids could name someone else's node.
    return await asyncio.to_thread(
        EnginePersistence.save_result,
        {**payload, "project_id": project_id},
        path=path,
        to_db=False,
    )


@nodes_router.post("/load")
async def load_node(
    request: Request,
    body: NodeLoadRequest,
    project_id: Id,
    _project=Depends(require_project),
):
    """Add a node that outputs a file previously written by ``/nodes/save``."""
    await _check_workflow(request, body.workflow_id, project_id)
    raw_path = body.params.get("node_path", "")
    if not raw_path:
        return {"message": "Path is required", "error": True}
    path = _artifact_path(project_id, raw_path)

    if not os.path.isfile(path):
        return {"message": f"Saved node not found: {raw_path}", "error": True}

    node = await create_pending_node(
        request,
        "node_loader",
        {"params": {"node_path": raw_path}, "displayed_name": os.path.basename(raw_path)},
        project_id=project_id,
        workflow_id=body.workflow_id,
    )
    return {**node.model_dump(), "node_id": node.id}


# ── What Node Savers wrote ──


def _saved_file(project_id: Id, path: str) -> str | None:
    """The file behind an entry of the saved list, or None if it cannot be reached."""
    from app.core.config import settings

    if os.path.isabs(path):  # only the local edition saves outside the project
        return path if settings.is_local else None
    try:
        return _artifact_path(project_id, path)
    except HTTPException:
        return None


@nodes_router.get("/saved", response_model=list[SavedResponse])
async def list_saved(project_id: Id, _project=Depends(require_project)):
    """What this project's Node Savers wrote, newest first."""
    from app.engine.repositories import saved

    def exists(path: str) -> bool:
        file = _saved_file(project_id, path)
        return bool(file) and os.path.isfile(file)

    return await asyncio.to_thread(saved.listing, project_id, exists=exists)


@nodes_router.get("/saved/download", response_class=FileResponse)
async def download_saved(project_id: Id, path: str, _project=Depends(require_project)):
    """One file of the saved list."""
    from app.engine.repositories import saved

    def find() -> str | None:
        listed = any(e["path"] == path for e in saved.listing(project_id, exists=lambda _: True))
        file = _saved_file(project_id, path) if listed else None
        return file if file and os.path.isfile(file) else None

    file = await asyncio.to_thread(find)
    if not file:
        raise HTTPException(status_code=404, detail="Not in the saved list")
    return FileResponse(file, filename=os.path.basename(file))


@nodes_router.delete("/saved", response_model=MessageResponse)
async def forget_saved(project_id: Id, path: str, _project=Depends(require_project)):
    """Take a file off the list. A file inside the project is deleted too; one elsewhere is kept."""
    from app.engine.repositories import saved

    if not await asyncio.to_thread(saved.forget, project_id, path):
        raise HTTPException(status_code=404, detail="Not in the saved list")
    file = _saved_file(project_id, path)
    if file and not os.path.isabs(path) and os.path.isfile(file):
        await asyncio.to_thread(os.remove, file)
    return MessageResponse(message=f"Removed {path}")


# ── Templates ──


@nodes_router.get("/templates", response_model=list[NodeTemplateResponse])
async def list_templates(
    request: Request, skip: int = 0, limit: int = 100, user: dict = Depends(get_current_user)
):
    """List the caller's own templates."""
    repo = NodeTemplateRepository(request.app.state.db_client)
    return await repo.get_all(user_id=user["id"], skip=skip, limit=limit)


@nodes_router.delete("/templates/{template_id}", response_model=MessageResponse)
async def delete_template(
    request: Request, template_id: Id, user: dict = Depends(get_current_user)
):
    from app.engine.repositories.templates import delete_template_file

    repo = NodeTemplateRepository(request.app.state.db_client)
    if not await repo.delete(template_id, user_id=user["id"]):
        raise HTTPException(status_code=404, detail="Template not found")
    delete_template_file(template_id)
    return MessageResponse(message="Template deleted")


@nodes_router.post("/save-template", response_model=NodeTemplateResponse)
async def save_template(
    request: Request,
    body: NodeTemplateSaveRequest,
    user: dict = Depends(get_current_user),
):
    """Save a node that has run as a reusable template.

    ``node`` is the node's id; ``params`` takes ``name`` and ``description``.
    Saving under an existing name replaces that template.
    """
    from app.engine.exceptions import EngineError
    from app.engine.repositories.templates import save_template as save

    if body.project_id is None:
        raise HTTPException(status_code=400, detail="project_id is required")
    await get_owned_project(request, body.project_id, user)

    try:
        template_id = await asyncio.to_thread(
            save,
            body.project_id,
            str(body.node),
            body.params.get("name"),
            body.params.get("description"),
        )
    except EngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await NodeTemplateRepository(request.app.state.db_client).get_by_id(template_id)


@nodes_router.post("/load-template", response_model=NodeResponse)
async def load_template(
    request: Request,
    body: NodeTemplateLoadRequest,
    user: dict = Depends(get_current_user),
):
    """Add a node to a project that outputs a template's saved result."""
    if body.project_id is None:
        raise HTTPException(status_code=400, detail="project_id is required")
    await get_owned_project(request, body.project_id, user)
    await _check_workflow(request, body.workflow_id, body.project_id)

    template_id = parse_id(body.params.get("template_id"))
    if not template_id:
        raise HTTPException(status_code=400, detail="params.template_id is required")
    repo = NodeTemplateRepository(request.app.state.db_client)
    template = await repo.get_by_id(template_id, user_id=user["id"])
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return await create_pending_node(
        request,
        "node_loader",
        {"params": {"template_id": template.id}, "displayed_name": template.name},
        project_id=body.project_id,
        workflow_id=body.workflow_id,
    )


# ── Dynamic paths AFTER static paths ──


@nodes_router.get("/{node_pk}", response_model=NodeResponse)
async def get_node(request: Request, node_pk: Id, node=Depends(require_node)):
    return node_response(node)


@nodes_router.get("/{node_pk}/result", response_model=NodeResultResponse)
async def get_node_result(request: Request, node_pk: Id, node=Depends(require_node)):
    """What the node last produced: a bounded preview per output port, never the full data."""
    return await node_result(request, node)


@nodes_router.put("/{node_pk}", response_model=NodeResponse)
async def update_node(request: Request, node_pk: Id, body: NodeUpdate, node=Depends(require_node)):
    repo = _get_repo(request)
    kwargs = body.model_dump(exclude_unset=True)

    gui_keys = {
        "location_x",
        "location_y",
        "displayed_name",
        "message",
        "input_group",
        "output_group",
        "direction",
    }
    gui_updates = {k: kwargs.pop(k) for k in list(kwargs) if k in gui_keys}
    selected_output = kwargs.pop("selected_output", None)

    if gui_updates or selected_output is not None:
        if gui_updates:
            current_gui = dict(node.gui_meta or {})
            current_gui.update(gui_updates)
            kwargs["gui_meta"] = current_gui
        if selected_output is not None:
            current_params = dict(node.params or {})
            current_params["selected_output"] = selected_output
            kwargs["params"] = current_params

    # A node whose inputs changed has to run again before anything can use it.
    if any(k in kwargs and kwargs[k] != getattr(node, k) for k in ("params", "in_ports")):
        kwargs["status"] = "pending"

    result = await repo.update(node_pk, **kwargs)
    if not result:
        raise HTTPException(status_code=404, detail="Node not found")
    return node_response(result)


@nodes_router.delete("/{node_pk}", response_model=MessageResponse)
async def delete_node(
    request: Request, node_pk: Id, with_files: bool = False, node=Depends(require_node)
):
    repo = _get_repo(request)
    if with_files:
        deleted = await repo.delete_with_files(node_pk)
    else:
        deleted = await repo.delete(node_pk)
    if not deleted:
        raise HTTPException(status_code=404, detail="Node not found")
    return MessageResponse(message="Node deleted")
