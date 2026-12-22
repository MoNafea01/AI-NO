"""Node CRUD + I/O endpoints."""

import asyncio
import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse

from app.core.auth import get_current_user
from app.core.catalog import SUBFLOW_FRAME
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_node, require_project
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.project import ProjectRepository
from app.db.sql.repositories.subflow import SubflowRepository
from app.services.subflow_update import Use, reset_params, use_version, uses_of, what_it_loses
from app.services.subflow_use import unpack

from ...schemas.request import (
    NodeCreate,
    NodeEdit,
    NodeLoadRequest,
    NodeSaveRequest,
    NodeUpdate,
    ParamsReset,
    SavedCopy,
    SavedCreate,
    SavedPlace,
    SubflowUpdate,
)
from ...schemas.response import (
    MessageResponse,
    NodeResponse,
    NodeResultResponse,
    NodesUpdated,
    SavedResponse,
    SubflowUpdateResponse,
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


# ── Saved nodes ──


async def _saved(call, *args, **kwargs):
    """Run one of the engine's saved-node functions; what is wrong becomes a response."""
    from app.engine.exceptions import EngineError, SavedNodeError
    from app.engine.repositories.saved import NameTakenError, UsedElsewhereError

    try:
        return await asyncio.to_thread(call, *args, **kwargs)
    except SavedNodeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UsedElsewhereError as exc:
        detail = {"message": str(exc), "used_in": exc.used_in}
        raise HTTPException(status_code=409, detail=jsonable_encoder(detail)) from exc
    except NameTakenError as exc:
        detail = {"message": str(exc), "by_saver": exc.by_saver, "suggestion": exc.suggestion}
        raise HTTPException(status_code=409, detail=detail) from exc
    except EngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _check_place(request: Request, body: SavedPlace, user: dict) -> None:
    if body.project_id is None:
        raise HTTPException(status_code=400, detail="project_id is required")
    await get_owned_project(request, body.project_id, user)
    await _check_workflow(request, body.workflow_id, body.project_id)


@nodes_router.get("/saved", response_model=list[SavedResponse])
async def list_saved(
    request: Request,
    project_id: Id,
    workflow_id: Id | None = None,
    user: dict = Depends(get_current_user),
    _project=Depends(require_project),
):
    """What can be used in a workflow, newest first: its own, its project's and the user's.

    Without a workflow, what belongs to any workflow of the project is listed too.
    """
    from app.engine.repositories import saved

    return await _saved(saved.listing, user["id"], project_id, workflow_id)


@nodes_router.post("/saved", response_model=SavedResponse, status_code=status.HTTP_201_CREATED)
async def save_result(request: Request, body: SavedCreate, user: dict = Depends(get_current_user)):
    """Keep the result of a node that has run. ``node`` is ``node_id[:key of an output]``.

    A name already used at that level is a 409: ``replace`` it, or use another name if a Node
    Saver keeps it up to date (``by_saver``).
    """
    from app.engine.repositories import saved

    await _check_place(request, body, user)
    saved_id = await _saved(
        saved.save,
        body.project_id,
        body.node,
        body.name,
        level=body.level,
        workflow_id=body.workflow_id,
        description=body.description,
        replace=body.replace,
    )
    listed = await _saved(saved.listing, user["id"], body.project_id, body.workflow_id)
    return next(s for s in listed if s["id"] == saved_id)


@nodes_router.get("/saved/{saved_id}/download", response_class=FileResponse)
async def download_saved(saved_id: Id, user: dict = Depends(get_current_user)):
    from app.engine.repositories import saved

    file, name = await _saved(saved.download, user["id"], saved_id)
    return FileResponse(file, filename=f"{name}.pkl")


@nodes_router.post("/saved/{saved_id}/move", response_model=SavedResponse)
async def move_saved(
    request: Request, saved_id: Id, body: SavedPlace, user: dict = Depends(get_current_user)
):
    """Change its level. 409 if something outside the new one uses it."""
    from app.engine.repositories import saved

    await _check_place(request, body, user)
    return await _saved(
        saved.move, user["id"], saved_id, body.level, body.project_id, body.workflow_id
    )


@nodes_router.post(
    "/saved/{saved_id}/copy", response_model=SavedResponse, status_code=status.HTTP_201_CREATED
)
async def copy_saved(
    request: Request, saved_id: Id, body: SavedCopy, user: dict = Depends(get_current_user)
):
    from app.engine.repositories import saved

    await _check_place(request, body, user)
    return await _saved(
        saved.copy, user["id"], saved_id, body.name, body.level, body.project_id, body.workflow_id
    )


@nodes_router.delete("/saved/{saved_id}", response_model=MessageResponse)
async def delete_saved(saved_id: Id, user: dict = Depends(get_current_user)):
    """Forget it. Its file goes too, unless it is in a folder of the user's own."""
    from app.engine.repositories import saved

    await _saved(saved.delete, user["id"], saved_id)
    return MessageResponse(message="Saved node deleted")


# ── Dynamic paths AFTER static paths ──


@nodes_router.get("/{node_pk}", response_model=NodeResponse)
async def get_node(request: Request, node_pk: Id, node=Depends(require_node)):
    return node_response(node)


@nodes_router.get("/{node_pk}/result", response_model=NodeResultResponse)
async def get_node_result(request: Request, node_pk: Id, node=Depends(require_node)):
    """What the node last produced: a bounded preview per output port, never the full data."""
    return await node_result(request, node)


_GUI_FIELDS = {
    "location_x",
    "location_y",
    "displayed_name",
    "message",
    "input_group",
    "output_group",
    "direction",
}


def _node_changes(node, body: NodeUpdate) -> dict:
    """The columns of the node that an edit changes."""
    kwargs = body.model_dump(exclude_unset=True, exclude={"id"})
    gui_updates = {k: kwargs.pop(k) for k in list(kwargs) if k in _GUI_FIELDS}
    selected_output = kwargs.pop("selected_output", None)
    if gui_updates:
        kwargs["gui_meta"] = {**(node.gui_meta or {}), **gui_updates}
    if selected_output is not None:
        kwargs["params"] = {**(node.params or {}), "selected_output": selected_output}

    # A node whose inputs changed has to run again before anything can use it.
    if any(k in kwargs and kwargs[k] != getattr(node, k) for k in ("params", "in_ports")):
        kwargs["status"] = "pending"
    return kwargs


@nodes_router.put("/", response_model=NodesUpdated)
async def update_nodes(
    request: Request, body: list[NodeEdit], project_id: Id, _project=Depends(require_project)
):
    """Save edits of several nodes of a project at once."""
    updated = await _get_repo(request).update_many(
        project_id, {edit.id: edit for edit in body}, _node_changes
    )
    return {"updated": updated}


@nodes_router.put("/{node_pk}", response_model=NodeResponse)
async def update_node(request: Request, node_pk: Id, body: NodeUpdate, node=Depends(require_node)):
    result = await _get_repo(request).update(node_pk, **_node_changes(node, body))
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


@nodes_router.post("/{node_pk}/unpack", response_model=MessageResponse)
async def unpack_subflow(request: Request, node_pk: Id, node=Depends(require_node)):
    """Turn a subflow used in a workflow into ordinary nodes, which no longer follow the subflow."""
    if node.node_name != SUBFLOW_FRAME:
        raise HTTPException(status_code=400, detail="This node is not a subflow")
    await unpack(request.app.state.db_client, node)
    return MessageResponse(message="Its nodes are now part of the workflow")


async def _use_of(request: Request, node) -> Use:
    """This use of a subflow, for its owner."""
    if node.node_name != SUBFLOW_FRAME:
        raise HTTPException(status_code=400, detail="This node is not a subflow")
    db = request.app.state.db_client
    project = await ProjectRepository(db).get_by_id(node.project_id)
    subflow_id = (node.params or {}).get("subflow_id")
    found = await uses_of(db, subflow_id, project.user_id)
    return next(u for u in found if u.node_id == node.id)


@nodes_router.post("/{node_pk}/reset-params", response_model=NodeResponse)
async def reset_node_params(
    request: Request, body: ParamsReset, node_pk: Id, node=Depends(require_node)
):
    """In a used subflow: make parameters that were changed here follow the subflow again."""
    result = await reset_params(request.app.state.db_client, node.id, set(body.params))
    if result is None:
        raise HTTPException(status_code=400, detail="This node is not part of a subflow")
    return node_response(result)


@nodes_router.get("/{node_pk}/subflow-update", response_model=SubflowUpdateResponse)
async def get_subflow_update(request: Request, node_pk: Id, node=Depends(require_node)):
    """What using the subflow's latest version here would change."""
    use = await _use_of(request, node)
    db = request.app.state.db_client
    versions = await SubflowRepository(db).versions(node.params["subflow_id"])
    if not versions:
        raise HTTPException(status_code=404, detail="The subflow was deleted")
    return {
        "version": versions[0].number,
        "notes": [v for v in versions if v.number > use.version],
    } | await what_it_loses(db, node.id, versions[0])


@nodes_router.post("/{node_pk}/subflow-update", response_model=MessageResponse)
async def update_subflow(
    request: Request, body: SubflowUpdate, node_pk: Id, node=Depends(require_node)
):
    """Use another version of the subflow here."""
    use = await _use_of(request, node)
    if use.running:
        raise HTTPException(status_code=409, detail="Wait until the run ends, or stop it")
    db = request.app.state.db_client
    versions = await SubflowRepository(db).versions(node.params["subflow_id"])
    version = next((v for v in versions if v.number == body.version), None)
    if version is None:
        raise HTTPException(status_code=404, detail=f"There is no version {body.version}")
    await use_version(db, node.id, version)
    return MessageResponse(message=f"Now uses version {version.number}")
