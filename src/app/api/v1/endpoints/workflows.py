"""Workflow endpoints — CRUD, clone, execution, snapshots, and cache invalidation.

All endpoints are scoped under ``/workflows/{project_id}`` since workflows
belong to a project.  ``require_project`` enforces that the project — and thus
every workflow, node, run and snapshot beneath it — belongs to the caller.
"""

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.core.auth import get_current_user
from app.core.ids import Id, new_id
from app.core.ownership import require_project
from app.core.ports import remap_port_refs
from app.core.security import RATE_LIMIT_DEFAULT, limiter
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.project import ProjectRepository
from app.db.sql.repositories.snapshot import (
    SnapshotCapacityReachedError,
    WorkflowSnapshotRepository,
)
from app.db.sql.repositories.workflow import (
    RunInProgressError,
    WorkflowRepository,
    WorkflowRunRepository,
)
from app.engine.repositories.execution import EnginePersistence
from app.engine.workflow_executor import DispatchError, WorkflowExecutor
from app.services.flow_update import unpack_strays

from ...schemas.request import WorkflowCreate, WorkflowUpdate
from ...schemas.response import (
    MessageResponse,
    NodeResultResponse,
    WorkflowDetailResponse,
    WorkflowResponse,
)
from ._helpers import node_response, node_result

workflow_router = APIRouter(prefix="/workflows", tags=["workflows"])

_STREAM_INTERVAL_SECONDS = 0.3
_STREAM_HEARTBEAT_SECONDS = 15


def _build_snapshot(node) -> dict:
    """Build a snapshot entry from a Node, excluding execution data."""
    return {
        "id": node.id,
        "node_name": node.node_name,
        "params": node.params or {},
        "in_ports": node.in_ports or {},
        "out_ports": node.out_ports or {},
        "gui_meta": node.gui_meta or {},
        "parent_id": node.parent_id,
        "origin_id": node.origin_id,
    }


def _count(snapshot: list[dict] | None) -> int:
    """The nodes on the canvas: a flow counts as one."""
    return sum(1 for entry in snapshot or [] if not entry.get("parent_id"))


async def _require_run_owner(request: Request, run_id: Id, user: dict):
    """Load a run and confirm its workflow's project belongs to ``user``."""
    run_repo = WorkflowRunRepository(request.app.state.db_client)
    run = await run_repo.get_with_steps(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_by_id(run.workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Run not found")

    proj_repo = ProjectRepository(request.app.state.db_client)
    if not await proj_repo.get_by_id(wf.project_id, user_id=user.get("id")):
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def _run_state(run) -> dict:
    return {
        "id": run.id,
        "workflow_id": run.workflow_id,
        "status": run.status,
        "changed_node_ids": run.changed_node_ids,
        "error": run.error,
        "steps": [
            {
                "id": s.id,
                "node_id": s.node_id,
                "node_type": s.node_type,
                "status": s.status,
                "error": s.error,
                "reused": bool(isinstance(s.result, dict) and s.result.get("reused")),
                "reason": s.result.get("reason") if isinstance(s.result, dict) else None,
            }
            for s in (run.steps or [])
        ],
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }


async def _current_run(repo: WorkflowRunRepository, run):
    """The run itself, marked as failed first if its worker must be gone."""
    if run.status in ("running", "cancelling"):
        await repo.expire_stale(run.workflow_id)
        return await repo.get_with_steps(run.id)
    return run


@workflow_router.get("/runs/{run_id}")
async def get_run_status(request: Request, run_id: Id, user: dict = Depends(get_current_user)):
    """Get the current status of a workflow run."""
    run = await _require_run_owner(request, run_id, user)
    repo = WorkflowRunRepository(request.app.state.db_client)
    return _run_state(await _current_run(repo, run))


async def _run_updates(repo: WorkflowRunRepository, run):
    """Server-sent events: the whole state now, and again after every change.

    Sending state rather than individual events means a client that reconnects
    has missed nothing.
    """
    run = await _current_run(repo, run)
    last, silent = None, 0.0
    while run is not None:
        state = json.dumps(_run_state(run))
        if state != last:
            yield f"data: {state}\n\n"
            last, silent = state, 0.0
        elif silent >= _STREAM_HEARTBEAT_SECONDS:
            yield ": still here\n\n"  # keeps proxies from closing an idle connection
            run, silent = await _current_run(repo, run), 0.0
            continue
        if run.status not in ("pending", "running", "cancelling"):
            return
        await asyncio.sleep(_STREAM_INTERVAL_SECONDS)
        silent += _STREAM_INTERVAL_SECONDS
        run = await repo.get_with_steps(run.id)


@workflow_router.get("/runs/{run_id}/stream")
async def stream_run(request: Request, run_id: Id, user: dict = Depends(get_current_user)):
    """Follow a run live (``text/event-stream``); ends when the run does."""
    run = await _require_run_owner(request, run_id, user)
    return StreamingResponse(
        _run_updates(WorkflowRunRepository(request.app.state.db_client), run),
        media_type="text/event-stream",
        # The second header tells nginx to pass each event on immediately.
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@workflow_router.post("/runs/{run_id}/cancel")
async def cancel_run(request: Request, run_id: Id, user: dict = Depends(get_current_user)):
    """Cancel a run.

    A run that has started becomes ``cancelling`` and stops before its next node
    or training batch.  Calling this again while it is ``cancelling`` releases it
    immediately, for when its worker has died.
    """
    await _require_run_owner(request, run_id, user)
    status = await WorkflowRunRepository(request.app.state.db_client).cancel(run_id)
    if not status:
        raise HTTPException(status_code=409, detail="This run has already finished")
    return {"id": run_id, "status": status}


@workflow_router.get("/{project_id}/", response_model=list[WorkflowResponse])
async def list_workflows(request: Request, project_id: Id, _project=Depends(require_project)):
    """List all workflow tabs for a project."""
    repo = WorkflowRepository(request.app.state.db_client)
    workflows = await repo.get_by_project(project_id)
    return [w.__dict__ for w in workflows]


@workflow_router.post("/{project_id}/", response_model=WorkflowResponse, status_code=201)
async def create_workflow(
    request: Request,
    project_id: Id,
    body: WorkflowCreate,
    _project=Depends(require_project),
):
    """Create a new workflow tab."""
    repo = WorkflowRepository(request.app.state.db_client)
    return await repo.create(project_id=project_id, name=body.name, description=body.description)


@workflow_router.get("/{project_id}/{workflow_id}", response_model=WorkflowDetailResponse)
async def get_workflow(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    include_nodes: int = 0,
    _project=Depends(require_project),
):
    """Get workflow details including its nodes."""
    repo = WorkflowRepository(request.app.state.db_client)
    wf = await repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    data = WorkflowDetailResponse.model_validate(wf)

    if include_nodes:
        node_repo = NodeRepository(request.app.state.db_client)
        nodes = await node_repo.get_by_workflow(workflow_id=workflow_id, project_id=project_id)
        data.content = [node_response(n) for n in nodes]

    return data


@workflow_router.put("/{project_id}/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    body: WorkflowUpdate,
    _project=Depends(require_project),
):
    """Update workflow name/description."""
    repo = WorkflowRepository(request.app.state.db_client)
    wf = await repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    kwargs = {}
    if body.name is not None:
        kwargs["name"] = body.name
    if body.description is not None:
        kwargs["description"] = body.description
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    return await repo.update(workflow_id, **kwargs)


@workflow_router.delete("/{project_id}/{workflow_id}")
async def delete_workflow(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    keep_saved: Literal["project", "user"] | None = None,
    project=Depends(require_project),
):
    """Delete a workflow and its associated nodes + cache entries.

    What was saved in it is deleted too, or moves up to the level ``keep_saved``.
    """
    from app.engine.repositories import saved

    repo = WorkflowRepository(request.app.state.db_client)
    wf = await repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    files = await asyncio.to_thread(
        saved.release, project.user_id, workflow_id=workflow_id, keep=keep_saved
    )
    await asyncio.to_thread(EnginePersistence.cache_invalidate_workflow, workflow_id)
    await repo.delete(workflow_id)
    await asyncio.to_thread(saved.remove_files, files)
    return MessageResponse(message="Workflow deleted")


@workflow_router.post("/{project_id}/{workflow_id}/clone")
async def clone_workflow(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    body: WorkflowCreate = None,
    _project=Depends(require_project),
):
    """Deep-copy a workflow with all its nodes."""
    repo = WorkflowRepository(request.app.state.db_client)
    wf = await repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    description = body.description if body and "description" in body.model_fields_set else None
    new_wf = await repo.clone_workflow(
        workflow_id, new_name=body.name if body else None, new_description=description
    )
    return {
        "id": new_wf.id,
        "project_id": new_wf.project_id,
        "name": new_wf.name,
        "description": new_wf.description,
    }


@workflow_router.get("/{project_id}/{workflow_id}/results", response_model=list[NodeResultResponse])
async def list_results(
    request: Request, project_id: Id, workflow_id: Id, _project=Depends(require_project)
):
    """What every node of the workflow last produced, as in ``GET /nodes/{id}/result``."""
    nodes = await NodeRepository(request.app.state.db_client).get_by_workflow(
        workflow_id=workflow_id, project_id=project_id
    )
    return [await node_result(request, n) for n in nodes]


# ── Execution ──────────────────────────────────────────────────────────────


@workflow_router.post("/{project_id}/{workflow_id}/run")
@limiter.limit(RATE_LIMIT_DEFAULT)
async def run_workflow(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    changed_node_ids: list[Id] = [],
    _project=Depends(require_project),
):
    """Execute a workflow.

    * Empty ``changed_node_ids`` → runs every node that has not completed
      (pending, failed or skipped) and its dependents, in DAG order.
    * Specific node IDs → re-runs those nodes + their downstream dependents.
    Returns the ``run_id`` immediately.  Follow it with
    ``GET /workflows/runs/{run_id}/stream`` or poll ``GET /workflows/runs/{run_id}``.
    Returns 409 while another run of this workflow is active.
    """
    wf_repo = WorkflowRepository(request.app.state.db_client)
    if not await wf_repo.get_for_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")

    executor = WorkflowExecutor()
    try:
        run_id = await executor.run_workflow(
            workflow_id=workflow_id,
            project_id=project_id,
            changed_node_ids=changed_node_ids,
            db_client=request.app.state.db_client,
        )
    except RunInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except DispatchError:
        raise HTTPException(
            status_code=503, detail="Workflows cannot be run right now. Try again shortly."
        ) from None
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "project_id": project_id,
        "status": "pending",
        "message": "Workflow execution started. Poll GET /workflows/runs/{run_id} for status.",
    }


_WITH_ERRORS = ("completed_with_errors", "failed")


@workflow_router.delete("/{project_id}/{workflow_id}/runs")
async def clear_runs(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    only: Literal["all", "with_errors"] = "all",
    _project=Depends(require_project),
):
    """Forget finished runs: all of them, or those that went wrong. Saved versions stay."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    if not await wf_repo.get_for_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")
    repo = WorkflowRunRepository(request.app.state.db_client)
    deleted = await repo.clear_finished(
        workflow_id, _WITH_ERRORS if only == "with_errors" else None
    )
    return {"deleted": deleted}


@workflow_router.get("/{project_id}/{workflow_id}/runs")
async def list_runs(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    limit: int = 50,
    _project=Depends(require_project),
):
    """List all runs for a workflow."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    if not await wf_repo.get_for_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")

    repo = WorkflowRunRepository(request.app.state.db_client)
    await repo.expire_stale(workflow_id)
    runs = await repo.get_by_workflow(workflow_id, limit=limit)
    return [
        {
            "id": r.id,
            "status": r.status,
            "changed_node_ids": r.changed_node_ids,
            "error": r.error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in runs
    ]


@workflow_router.post("/{project_id}/{workflow_id}/snapshots")
async def save_snapshot(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    label: str = None,
    evict_id: Id = None,
    _project=Depends(require_project),
):
    """Save current workflow architecture without removing earlier versions."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    node_repo = NodeRepository(request.app.state.db_client)
    nodes = await node_repo.get_by_project(project_id)
    workflow_nodes = [n for n in nodes if n.workflow_id == workflow_id]

    snapshot_data = [_build_snapshot(n) for n in workflow_nodes]

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    try:
        entry = await snap_repo.create_snapshot(
            workflow_id=workflow_id,
            snapshot=snapshot_data,
            label=label,
            evict_snapshot_id=evict_id,
        )
    except SnapshotCapacityReachedError as exc:
        candidate = exc.candidate
        raise HTTPException(
            status_code=409,
            detail={
                "code": "snapshot_limit",
                "message": "This workflow already has 10 saved versions.",
                "candidate": {
                    "id": candidate.id,
                    "version": candidate.version,
                    "label": candidate.label,
                    "last_used_at": candidate.last_used_at.isoformat()
                    if candidate.last_used_at
                    else None,
                },
            },
        ) from exc
    return {
        "id": entry.id,
        "version": entry.version,
        "label": entry.label,
        "node_count": _count(snapshot_data),
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "last_used_at": entry.last_used_at.isoformat() if entry.last_used_at else None,
    }


@workflow_router.get("/{project_id}/{workflow_id}/snapshots")
async def list_snapshots(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    _project=Depends(require_project),
):
    """List all saved checkpoints for a workflow."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    snapshots = await snap_repo.get_by_workflow(workflow_id)
    current = wf.current_version
    return [
        {
            "id": s.id,
            "version": s.version,
            "label": s.label,
            "is_current": s.version == current,
            "node_count": _count(s.snapshot),
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None,
        }
        for s in snapshots
    ]


@workflow_router.delete("/{project_id}/{workflow_id}/snapshots/{snapshot_id}")
async def delete_snapshot(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    snapshot_id: Id,
    _project=Depends(require_project),
):
    """Delete one saved workflow version."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    if not await wf_repo.get_for_project(workflow_id, project_id):
        raise HTTPException(status_code=404, detail="Workflow not found")

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    if not await snap_repo.delete_snapshot(workflow_id, snapshot_id):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return {"message": "Saved version deleted"}


@workflow_router.post("/{project_id}/{workflow_id}/snapshots/{snapshot_id}/restore")
async def restore_snapshot(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    snapshot_id: Id,
    _project=Depends(require_project),
):
    """Restore workflow to a checkpoint and update current_version."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    snap = await snap_repo.get_by_id(snapshot_id)
    if not snap or snap.workflow_id != workflow_id:
        raise HTTPException(status_code=404, detail="Snapshot not found")

    return await _apply_snapshot(request, wf_repo, project_id, workflow_id, snap)


@workflow_router.post("/{project_id}/{workflow_id}/snapshots/undo")
async def undo_snapshot(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    _project=Depends(require_project),
):
    """Undo: restore the previous snapshot version."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    if not wf.current_version or wf.current_version <= 1:
        raise HTTPException(status_code=400, detail="Nothing to undo")

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    snap = await snap_repo.get_previous(workflow_id, wf.current_version)
    if not snap:
        raise HTTPException(status_code=404, detail="Previous snapshot not found")

    return await _apply_snapshot(request, wf_repo, project_id, workflow_id, snap)


@workflow_router.post("/{project_id}/{workflow_id}/snapshots/redo")
async def redo_snapshot(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    _project=Depends(require_project),
):
    """Redo: restore the next snapshot version."""
    wf_repo = WorkflowRepository(request.app.state.db_client)
    wf = await wf_repo.get_for_project(workflow_id, project_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    if not wf.current_version:
        raise HTTPException(status_code=400, detail="Nothing to redo")

    snap_repo = WorkflowSnapshotRepository(request.app.state.db_client)
    snap = await snap_repo.get_next(workflow_id, wf.current_version)
    if not snap:
        raise HTTPException(status_code=400, detail="Nothing to redo")

    return await _apply_snapshot(request, wf_repo, project_id, workflow_id, snap)


async def _apply_snapshot(request, wf_repo, project_id, workflow_id, snap):
    """Replace a workflow's nodes with a snapshot's, remapping ids and ports.

    Shared by restore / undo / redo.  Deletes the current nodes (and their
    ``.pkl`` files), recreates each snapshot entry with a fresh id, rewrites
    port references through the id map, bumps ``current_version`` and drops the
    execution cache.
    """
    node_repo = NodeRepository(request.app.state.db_client)
    nodes = await node_repo.get_by_project(project_id)
    workflow_nodes = [n for n in nodes if n.workflow_id == workflow_id]
    for node in workflow_nodes:
        await node_repo.delete_with_files(node.id, project_id)

    old_to_new = {entry["id"]: new_id() for entry in snap.snapshot}

    # A flow's frame goes first, as the nodes in it refer to it.
    for entry in sorted(snap.snapshot, key=lambda e: e.get("parent_id") is not None):
        await node_repo.create(
            id=old_to_new[entry["id"]],
            node_name=entry["node_name"],
            params=entry.get("params", {}),
            project_id=project_id,
            workflow_id=workflow_id,
            in_ports=remap_port_refs(entry.get("in_ports", {}), old_to_new),
            out_ports=remap_port_refs(entry.get("out_ports", {}), old_to_new),
            gui_meta=entry.get("gui_meta", {}),
            parent_id=old_to_new.get(entry.get("parent_id")),
            origin_id=entry.get("origin_id"),
            status="pending",
        )
    await unpack_strays(request.app.state.db_client, project_id)

    await wf_repo.update(workflow_id, current_version=snap.version)
    await asyncio.to_thread(EnginePersistence.cache_invalidate_workflow, workflow_id)
    await WorkflowSnapshotRepository(request.app.state.db_client).mark_used(snap.id)

    return {
        "message": f"Restored from version {snap.version}",
        "restored_from_version": snap.version,
        "current_version": snap.version,
        "node_count": _count(snap.snapshot),
    }
