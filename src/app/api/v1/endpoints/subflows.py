"""Subflows: groups of nodes with inputs and outputs, published in numbered versions.

A subflow is a project of kind ``"subflow"``.  Its canvas is edited, run, renamed and deleted with
the endpoints of projects, workflows and nodes; these add what only a subflow has.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError

from app.core.auth import get_current_user
from app.core.catalog import SUBFLOW_FRAME, why_not_in
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_project
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.snapshot import WorkflowSnapshotRepository
from app.db.sql.repositories.subflow import SubflowRepository
from app.db.sql.repositories.workflow import WorkflowRepository
from app.services.projects.copy import copy_subflow
from app.services.subflows.blueprint import blueprint, same
from app.services.subflows.fold import FoldError, make_subflow, ports_of
from app.services.subflows.update import use_version, uses_of, what_it_loses
from app.services.subflows.use import use_subflow

from ...schemas.request import (
    SubflowCopy,
    SubflowCreate,
    SubflowFromNodes,
    SubflowNodes,
    SubflowPublish,
    SubflowUpdate,
    SubflowUse,
)
from ...schemas.response import (
    MessageResponse,
    NodeResponse,
    SubflowDetailResponse,
    SubflowFromNodesResponse,
    SubflowPortsResponse,
    SubflowResponse,
    SubflowsUpdatedResponse,
    SubflowUseResponse,
    SubflowVersionNodes,
    SubflowVersionResponse,
)
from ._helpers import build_snapshot, node_response, require_not_running

subflows_router = APIRouter(prefix="/subflows", tags=["subflows"])


def _repo(request: Request) -> SubflowRepository:
    return SubflowRepository(request.app.state.db_client)


async def require_subflow(request: Request, subflow_id: Id, user: dict = Depends(get_current_user)):
    subflow = await get_owned_project(request, subflow_id, user)
    if subflow.kind != "subflow":
        raise HTTPException(status_code=404, detail="Subflow not found")
    return subflow


def _require_project_kind(project) -> None:
    detail = why_not_in(project.kind, SUBFLOW_FRAME)
    if project.kind == "subflow":
        detail = "A subflow cannot be used inside another subflow yet"
    if detail:
        raise HTTPException(status_code=400, detail=detail)


async def _drawn(request: Request, subflow):
    """The canvas as it is now, and what publishing it would give."""
    nodes = await NodeRepository(request.app.state.db_client).get_by_project(subflow.id)
    return await asyncio.to_thread(blueprint, nodes, subflow.id)


async def get_version(request: Request, subflow_id: str, number: int):
    versions = await _repo(request).versions(subflow_id)
    version = next((v for v in versions if v.number == number), None)
    if version is None:
        raise HTTPException(status_code=404, detail=f"There is no version {number}")
    return version


def _next_number(subflow, versions) -> int:
    return max(subflow.deleted_version, versions[0].number if versions else 0) + 1


def _subflow(subflow, version) -> dict:
    fields = ("id", "name", "description", "created_at")
    return {f: getattr(subflow, f) for f in fields} | {"version": version}


@subflows_router.get("/", response_model=list[SubflowResponse])
async def list_subflows(request: Request, user: dict = Depends(get_current_user)):
    """The user's subflows, each with its latest version."""
    return [
        _subflow(subflow, version) for subflow, version in await _repo(request).subflows(user["id"])
    ]


@subflows_router.post("/", response_model=SubflowResponse, status_code=201)
async def create_subflow(
    request: Request, body: SubflowCreate, user: dict = Depends(get_current_user)
):
    subflow = await _repo(request).create_subflow(user["id"], body.name, body.description)
    return _subflow(subflow, None)


@subflows_router.post("/from-nodes", response_model=SubflowFromNodesResponse, status_code=201)
async def make_subflow_from_nodes(
    request: Request, body: SubflowFromNodes, workflow_id: Id, project=Depends(require_project)
):
    """Make a subflow of nodes in a workflow, published as version 1."""
    _require_project_kind(project)
    await require_not_running(request, project.id, set(body.node_ids))
    try:
        subflow, version, node_id = await make_subflow(
            request.app.state.db_client,
            project.user_id,
            project.id,
            workflow_id,
            body.node_ids,
            body.name,
            body.description,
            body.replace,
        )
    except FoldError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return _subflow(subflow, version) | {"node_id": node_id}


@subflows_router.post("/from-nodes/ports", response_model=SubflowPortsResponse)
async def ports_from_nodes(
    request: Request, body: SubflowNodes, workflow_id: Id, project=Depends(require_project)
):
    """The inputs and outputs that ``/from-nodes`` would give, and why. Changes nothing."""
    try:
        return await ports_of(request.app.state.db_client, project.id, workflow_id, body.node_ids)
    except FoldError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


@subflows_router.get("/{subflow_id}", response_model=SubflowDetailResponse)
async def get_subflow(request: Request, subflow=Depends(require_subflow)):
    """Its versions, and what publishing what is drawn now would say."""
    versions = await _repo(request).versions(subflow.id)
    drawn = await _drawn(request, subflow)
    changed = not versions or not same(drawn.nodes, versions[0].nodes)
    return _subflow(subflow, versions[0] if versions else None) | {
        "versions": versions,
        "next_version": _next_number(subflow, versions),
        "changed": changed,
        "problems": drawn.problems,
        "untested": drawn.untested,
        "left_out": drawn.left_out,
    }


@subflows_router.post(
    "/{subflow_id}/publish", response_model=SubflowVersionResponse, status_code=201
)
async def publish_subflow(request: Request, body: SubflowPublish, subflow=Depends(require_subflow)):
    """Keep what is drawn as the next version.

    400 with ``problems`` if it cannot work, and 409 with ``untested`` if part of it has not
    run since it changed, unless ``untested`` is true in the request.
    """
    drawn = await _drawn(request, subflow)
    if drawn.problems:
        raise HTTPException(
            status_code=400,
            detail={"message": ". ".join(drawn.problems), "problems": drawn.problems},
        )
    versions = await _repo(request).versions(subflow.id)
    if versions and same(drawn.nodes, versions[0].nodes):
        raise HTTPException(
            status_code=400, detail=f"Nothing has changed since version {versions[0].number}"
        )
    if drawn.untested and not body.untested:
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"Not run since the last change: {', '.join(drawn.untested)}",
                "untested": drawn.untested,
            },
        )
    try:
        return await _repo(request).create(
            project_id=subflow.id,
            number=_next_number(subflow, versions),
            note=body.note.strip(),
            nodes=drawn.nodes,
            inputs=drawn.inputs,
            outputs=drawn.outputs,
        )
    except IntegrityError:  # published twice at once
        raise HTTPException(status_code=409, detail="This subflow was just published") from None


@subflows_router.get("/{subflow_id}/versions/{number}", response_model=SubflowVersionNodes)
async def show_version(request: Request, number: int, subflow=Depends(require_subflow)):
    """A published version with its nodes: what a use of it is compared with."""
    return await get_version(request, subflow.id, number)


@subflows_router.delete("/{subflow_id}/versions/{number}", response_model=MessageResponse)
async def delete_version(request: Request, number: int, subflow=Depends(require_subflow)):
    """Delete a published version, or 409 if a workflow uses it. Its number is not used again."""
    version = await get_version(request, subflow.id, number)
    uses = await uses_of(request.app.state.db_client, subflow.id, subflow.user_id)
    if places := list(dict.fromkeys(u.place for u in uses if u.version == number)):
        raise HTTPException(
            status_code=409, detail=f"Version {number} is used in {', '.join(places)}"
        )
    await _repo(request).delete_version(version)
    return {"message": f"Version {number} deleted"}


@subflows_router.post("/{subflow_id}/copy", response_model=SubflowResponse, status_code=201)
async def copy_a_subflow(request: Request, body: SubflowCopy, subflow=Depends(require_subflow)):
    """A new, independent subflow: of what is drawn now, a ``version``, or a ``snapshot_id``.

    It is published as version 1 if it gives what a published version of the original gives.
    """
    db = request.app.state.db_client
    if body.version is not None:
        nodes = (await get_version(request, subflow.id, body.version)).nodes
    elif body.snapshot_id is not None:
        saved = await WorkflowSnapshotRepository(db).get_by_id(body.snapshot_id)
        if not saved or not await WorkflowRepository(db).get_for_project(
            saved.workflow_id, subflow.id
        ):
            raise HTTPException(status_code=404, detail="Snapshot not found")
        nodes = saved.snapshot
    else:
        nodes = [build_snapshot(n) for n in await NodeRepository(db).get_by_project(subflow.id)]
    versions = await _repo(request).versions(subflow.id)
    return _subflow(*await copy_subflow(db, subflow, nodes, versions, body.name, body.description))


@subflows_router.post("/{subflow_id}/use", response_model=list[NodeResponse], status_code=201)
async def use_subflow_here(
    request: Request,
    body: SubflowUse,
    workflow_id: Id,
    project=Depends(require_project),
    subflow=Depends(require_subflow),
):
    """Add a version of the subflow to a workflow: its "subflow" node, then the nodes in it."""
    _require_project_kind(project)
    db = request.app.state.db_client
    if not await NodeRepository(db).workflow_in_project(workflow_id, project.id):
        raise HTTPException(status_code=404, detail="Workflow not found")
    versions = await _repo(request).versions(subflow.id)
    if not versions:
        raise HTTPException(status_code=400, detail=f"'{subflow.name}' has not been published yet")
    version = versions[0]
    if body.version is not None:
        version = await get_version(request, subflow.id, body.version)
    place = (body.location_x, body.location_y)
    nodes = await use_subflow(db, subflow, version, project.id, workflow_id, place)
    return [node_response(n) for n in nodes]


@subflows_router.get("/{subflow_id}/uses", response_model=list[SubflowUseResponse])
async def list_uses(request: Request, subflow=Depends(require_subflow)):
    """Where the subflow is used, and what the latest version would cut there."""
    db = request.app.state.db_client
    versions = await _repo(request).versions(subflow.id)
    found = []
    for use in await uses_of(db, subflow.id, subflow.user_id):
        behind = versions and use.version < versions[0].number
        lost = await what_it_loses(db, use.node_id, versions[0]) if behind else {}
        found.append(vars(use) | {"cut": [], "lost": []} | lost)
    return found


@subflows_router.post("/{subflow_id}/update-uses", response_model=SubflowsUpdatedResponse)
async def update_uses(request: Request, body: SubflowUpdate, subflow=Depends(require_subflow)):
    """Move every use of an older version to this one, except in workflows that are running."""
    db = request.app.state.db_client
    version = await get_version(request, subflow.id, body.version)
    behind = [
        u for u in await uses_of(db, subflow.id, subflow.user_id) if u.version < version.number
    ]
    for use in behind:
        if not use.running:
            await use_version(db, use.node_id, version)
    running = [u.place for u in behind if u.running]
    return {"updated": len(behind) - len(running), "running": running}
