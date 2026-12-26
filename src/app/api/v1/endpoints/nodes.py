"""Node CRUD + I/O endpoints."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.core.auth import get_current_user
from app.core.catalog import DATA_LOADER, REQUEST, RESPONSE, SUBFLOW_FRAME, title, why_not_in
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_node, require_project
from app.core.storage import resolve_dataset_path
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.project import ProjectRepository
from app.db.sql.repositories.subflow import SubflowRepository
from app.services.subflows.update import Use, reset_params, use_version, uses_of, what_it_loses
from app.services.subflows.use import unpack

from ...schemas.request import (
    NodeCreate,
    NodeEdit,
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
from ._helpers import (
    create_pending_node,
    engine_call,
    node_response,
    node_result,
    nodes_in_use,
    require_not_running,
    running_error,
)

nodes_router = APIRouter(prefix="/nodes", tags=["nodes"])


def _get_repo(request: Request) -> NodeRepository:
    return NodeRepository(request.app.state.db_client)


async def _check_workflow(request: Request, workflow_id: Id | None, project_id: Id) -> None:
    if workflow_id and not await _get_repo(request).workflow_in_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")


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
    project=Depends(require_project),
):
    """Unified node creation — resolves type/defaults/metadata from registry."""
    workflow_id = workflow_id or body.workflow_id
    await _check_workflow(request, workflow_id, project_id)
    if problem := why_not_in(project.kind, body.node_name):
        raise HTTPException(status_code=400, detail=problem)
    if body.node_name in (REQUEST, RESPONSE):
        there = await _get_repo(request).get_by_project(project_id=project_id)
        if any(n.node_name == body.node_name for n in there):
            name = title(body.node_name)
            raise HTTPException(status_code=400, detail=f"An inference flow has only one {name}")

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


# ── Saved results ──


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

    return await engine_call(saved.listing, user["id"], project_id, workflow_id)


@nodes_router.post("/saved", response_model=SavedResponse, status_code=status.HTTP_201_CREATED)
async def save_result(request: Request, body: SavedCreate, user: dict = Depends(get_current_user)):
    """Keep the result of a node that has run. ``node`` is ``node_id[:key of an output]``.

    ``ports`` are several outputs of the node, to keep together.
    A name already used at that level is a 409: ``replace`` it, or use another name if a Node
    Saver keeps it up to date (``by_saver``).
    """
    from app.engine.repositories import saved

    await _check_place(request, body, user)
    saved_id = await engine_call(
        saved.save,
        body.project_id,
        body.node,
        body.name,
        level=body.level,
        workflow_id=body.workflow_id,
        description=body.description,
        replace=body.replace,
        ports=body.ports,
    )
    listed = await engine_call(saved.listing, user["id"], body.project_id, body.workflow_id)
    return next(s for s in listed if s["id"] == saved_id)


@nodes_router.get("/saved/{saved_id}/download", response_class=FileResponse)
async def download_saved(saved_id: Id, user: dict = Depends(get_current_user)):
    from app.engine.repositories import saved

    file, name, temporary = await engine_call(saved.download, user["id"], saved_id)
    after = BackgroundTask(saved.remove_files, [file]) if temporary else None
    return FileResponse(file, filename=name, background=after)


@nodes_router.post("/saved/{saved_id}/move", response_model=SavedResponse)
async def move_saved(
    request: Request, saved_id: Id, body: SavedPlace, user: dict = Depends(get_current_user)
):
    """Change its level. 409 if something outside the new one uses it."""
    from app.engine.repositories import saved

    await _check_place(request, body, user)
    return await engine_call(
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
    return await engine_call(
        saved.copy, user["id"], saved_id, body.name, body.level, body.project_id, body.workflow_id
    )


@nodes_router.delete("/saved/{saved_id}", response_model=MessageResponse)
async def delete_saved(saved_id: Id, user: dict = Depends(get_current_user)):
    """Forget it. Its file goes too, unless it is in a folder of the user's own."""
    from app.engine.repositories import saved

    await engine_call(saved.delete, user["id"], saved_id)
    return MessageResponse(message="Saved result deleted")


# ── Dynamic paths AFTER static paths ──


@nodes_router.get("/{node_pk}", response_model=NodeResponse)
async def get_node(request: Request, node_pk: Id, node=Depends(require_node)):
    return node_response(node)


@nodes_router.get("/{node_pk}/result", response_model=NodeResultResponse)
async def get_node_result(request: Request, node_pk: Id, node=Depends(require_node)):
    """What the node last produced: a bounded preview per output port, never the full data."""
    return await node_result(request, node)


@nodes_router.get("/{node_pk}/download", response_class=FileResponse)
async def download_result(
    node_pk: Id,
    port: Annotated[list[str], Query(max_length=20)] = [],
    node=Depends(require_node),
):
    """What the node last produced, whole, in the format that suits it.

    ``port`` is an output. Several of them come together in a zip file.
    """
    from app.engine.repositories import saved

    name = (node.gui_meta or {}).get("displayed_name") or node.node_name
    file, name = await engine_call(saved.download_result, node.project_id, node.id, port, name)
    return FileResponse(file, filename=name, background=BackgroundTask(saved.remove_files, [file]))


@nodes_router.get("/{node_pk}/images")
async def get_images(
    node_pk: Id,
    of: Annotated[str | None, Query(max_length=1000)] = None,
    start: Annotated[int, Query(ge=0)] = 0,
    node=Depends(require_node),
):
    """The images that a Data Loader is set to read, made small: a few of each class, or a page ``of`` one.

    They come from the file itself, so the node need not have run.
    """
    from app.engine import gallery

    if of is None:
        return await _look(node, gallery.classes_of)
    return await _look(node, gallery.images_of, of, start)


@nodes_router.get("/{node_pk}/table")
async def get_table(node_pk: Id, node=Depends(require_node)):
    """What is in each column of the file that a Data Loader is set to read.

    It comes from the file itself, so the node need not have run.
    """
    from app.engine import table

    return await _look(node, table.summary_of)


@nodes_router.get("/{node_pk}/table/rows")
async def get_table_rows(
    node_pk: Id, start: Annotated[int, Query(ge=0)] = 0, node=Depends(require_node)
) -> list[list[str | None]]:
    """A page of the rows of that file, as they are written in it."""
    from app.engine import table

    return await _look(node, table.rows_of, start)


async def _look(node, read, *args):
    """``read`` the file that a Data Loader is set to read."""
    given = (node.params or {}).get("dataset_path")
    if node.node_name != DATA_LOADER or not given:
        raise HTTPException(status_code=400, detail="This node does not read a file")
    try:
        path = resolve_dataset_path(str(given), node.project_id)
        return await asyncio.to_thread(read, path, *args)
    except OSError as exc:
        detail = "The file is missing, or AI-NO may not read it"
        raise HTTPException(status_code=400, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


_GUI_FIELDS = {
    "location_x",
    "location_y",
    "displayed_name",
    "message",
    "input_group",
    "output_group",
    "direction",
    "input_order",
    "output_order",
    "marked_inputs",
}


def _node_changes(node, body: NodeUpdate) -> dict:
    """The columns of the node that an edit changes."""
    kwargs = body.model_dump(exclude_unset=True, exclude={"id"})
    gui_updates = {k: kwargs.pop(k) for k in list(kwargs) if k in _GUI_FIELDS}
    selected_output = kwargs.pop("selected_output", None)
    if gui_updates:
        gui = {**(node.gui_meta or {}), **gui_updates}
        # Null takes a setting away, so that the editor chooses again.
        kwargs["gui_meta"] = {k: v for k, v in gui.items() if v is not None}
    if selected_output is not None:
        kwargs["params"] = {**(node.params or {}), "selected_output": selected_output}

    # A node whose inputs changed has to run again before anything can use it.
    if any(k in kwargs and kwargs[k] != getattr(node, k) for k in ("params", "in_ports")):
        kwargs["status"] = "pending"
    return kwargs


def _changes_result(changes: dict) -> bool:
    """Whether an edit is about more than how the node looks."""
    return "status" in changes or "node_name" in changes


@nodes_router.put("/", response_model=NodesUpdated)
async def update_nodes(
    request: Request, body: list[NodeEdit], project_id: Id, _project=Depends(require_project)
):
    """Save edits of several nodes of a project at once."""
    in_use = await nodes_in_use(request, project_id)

    def changes(node, edit) -> dict:
        values = _node_changes(node, edit)
        if node.id in in_use and _changes_result(values):
            raise running_error()
        return values

    updated = await _get_repo(request).update_many(
        project_id, {edit.id: edit for edit in body}, changes
    )
    return {"updated": updated}


@nodes_router.put("/{node_pk}", response_model=NodeResponse)
async def update_node(request: Request, node_pk: Id, body: NodeUpdate, node=Depends(require_node)):
    changes = _node_changes(node, body)
    if _changes_result(changes):
        await require_not_running(request, node.project_id, {node.id})
    result = await _get_repo(request).update(node_pk, **changes)
    if not result:
        raise HTTPException(status_code=404, detail="Node not found")
    return node_response(result)


@nodes_router.delete("/{node_pk}", response_model=MessageResponse)
async def delete_node(
    request: Request, node_pk: Id, with_files: bool = False, node=Depends(require_node)
):
    await require_not_running(request, node.project_id, {node.id})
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
    await require_not_running(request, node.project_id, {node.id})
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
    await require_not_running(request, node.project_id, {node.id})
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
