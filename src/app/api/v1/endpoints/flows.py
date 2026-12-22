"""Flows: groups of nodes with inputs and outputs, published in numbered versions.

A flow is a project of kind ``"flow"``.  Its canvas is edited, run, renamed and deleted with
the endpoints of projects, workflows and nodes; these add what only a flow has.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError

from app.core.auth import get_current_user
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_project
from app.db.sql.repositories.flow import FlowRepository
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.snapshot import WorkflowSnapshotRepository
from app.db.sql.repositories.workflow import WorkflowRepository
from app.services.flow_copy import copy_flow
from app.services.flow_fold import FoldError, make_flow
from app.services.flow_update import use_version, uses_of, what_it_cuts
from app.services.flow_use import use_flow
from app.services.flows import blueprint, same

from ...schemas.request import FlowCopy, FlowCreate, FlowFromNodes, FlowPublish, FlowUpdate, FlowUse
from ...schemas.response import (
    FlowDetailResponse,
    FlowFromNodesResponse,
    FlowResponse,
    FlowsUpdatedResponse,
    FlowUseResponse,
    FlowVersionResponse,
    NodeResponse,
)
from ._helpers import build_snapshot, node_response

flows_router = APIRouter(prefix="/flows", tags=["flows"])


def _repo(request: Request) -> FlowRepository:
    return FlowRepository(request.app.state.db_client)


async def require_flow(request: Request, flow_id: Id, user: dict = Depends(get_current_user)):
    flow = await get_owned_project(request, flow_id, user)
    if flow.kind != "flow":
        raise HTTPException(status_code=404, detail="Flow not found")
    return flow


async def _drawn(request: Request, flow):
    """The canvas as it is now, and what publishing it would give."""
    nodes = await NodeRepository(request.app.state.db_client).get_by_project(flow.id)
    return await asyncio.to_thread(blueprint, nodes, flow.id)


async def get_version(request: Request, flow_id: str, number: int):
    versions = await _repo(request).versions(flow_id)
    version = next((v for v in versions if v.number == number), None)
    if version is None:
        raise HTTPException(status_code=404, detail=f"There is no version {number}")
    return version


def _flow(flow, version) -> dict:
    fields = ("id", "name", "description", "created_at")
    return {f: getattr(flow, f) for f in fields} | {"version": version}


@flows_router.get("/", response_model=list[FlowResponse])
async def list_flows(request: Request, user: dict = Depends(get_current_user)):
    """The user's flows, each with its latest version."""
    return [_flow(flow, version) for flow, version in await _repo(request).flows(user["id"])]


@flows_router.post("/", response_model=FlowResponse, status_code=201)
async def create_flow(request: Request, body: FlowCreate, user: dict = Depends(get_current_user)):
    flow = await _repo(request).create_flow(user["id"], body.name, body.description)
    return _flow(flow, None)


@flows_router.post("/from-nodes", response_model=FlowFromNodesResponse, status_code=201)
async def make_flow_from_nodes(
    request: Request, body: FlowFromNodes, workflow_id: Id, project=Depends(require_project)
):
    """Make a flow of nodes in a workflow, published as version 1."""
    if project.kind == "flow":
        raise HTTPException(status_code=400, detail="A flow cannot be used inside another flow yet")
    try:
        flow, version, node_id = await make_flow(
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
    return _flow(flow, version) | {"node_id": node_id}


@flows_router.get("/{flow_id}", response_model=FlowDetailResponse)
async def get_flow(request: Request, flow=Depends(require_flow)):
    """Its versions, and what publishing what is drawn now would say."""
    versions = await _repo(request).versions(flow.id)
    drawn = await _drawn(request, flow)
    changed = not versions or not same(drawn.nodes, versions[0].nodes)
    return _flow(flow, versions[0] if versions else None) | {
        "versions": versions,
        "changed": changed,
        "problems": drawn.problems,
        "untested": drawn.untested,
        "left_out": drawn.left_out,
    }


@flows_router.post("/{flow_id}/publish", response_model=FlowVersionResponse, status_code=201)
async def publish_flow(request: Request, body: FlowPublish, flow=Depends(require_flow)):
    """Keep what is drawn as the next version.

    400 with ``problems`` if it cannot work, and 409 with ``untested`` if part of it has not
    run since it changed, unless ``untested`` is true in the request.
    """
    drawn = await _drawn(request, flow)
    if drawn.problems:
        raise HTTPException(
            status_code=400,
            detail={"message": ". ".join(drawn.problems), "problems": drawn.problems},
        )
    versions = await _repo(request).versions(flow.id)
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
            project_id=flow.id,
            number=versions[0].number + 1 if versions else 1,
            note=body.note.strip(),
            nodes=drawn.nodes,
            inputs=drawn.inputs,
            outputs=drawn.outputs,
        )
    except IntegrityError:  # published twice at once
        raise HTTPException(status_code=409, detail="This flow was just published") from None


@flows_router.post("/{flow_id}/copy", response_model=FlowResponse, status_code=201)
async def copy_a_flow(request: Request, body: FlowCopy, flow=Depends(require_flow)):
    """A new, independent flow: of what is drawn now, a ``version``, or a ``snapshot_id``.

    It is published as version 1 if it gives what a published version of the original gives.
    """
    db = request.app.state.db_client
    if body.version is not None:
        nodes = (await get_version(request, flow.id, body.version)).nodes
    elif body.snapshot_id is not None:
        saved = await WorkflowSnapshotRepository(db).get_by_id(body.snapshot_id)
        if not saved or not await WorkflowRepository(db).get_for_project(
            saved.workflow_id, flow.id
        ):
            raise HTTPException(status_code=404, detail="Snapshot not found")
        nodes = saved.snapshot
    else:
        nodes = [build_snapshot(n) for n in await NodeRepository(db).get_by_project(flow.id)]
    versions = await _repo(request).versions(flow.id)
    return _flow(*await copy_flow(db, flow, nodes, versions, body.name, body.description))


@flows_router.post("/{flow_id}/use", response_model=list[NodeResponse], status_code=201)
async def use_flow_here(
    request: Request,
    body: FlowUse,
    workflow_id: Id,
    project=Depends(require_project),
    flow=Depends(require_flow),
):
    """Add a version of the flow to a workflow: its "flow" node, then the nodes in it."""
    if project.kind == "flow":
        raise HTTPException(status_code=400, detail="A flow cannot be used inside another flow yet")
    db = request.app.state.db_client
    if not await NodeRepository(db).workflow_in_project(workflow_id, project.id):
        raise HTTPException(status_code=404, detail="Workflow not found")
    versions = await _repo(request).versions(flow.id)
    if not versions:
        raise HTTPException(status_code=400, detail=f"'{flow.name}' has not been published yet")
    version = versions[0]
    if body.version is not None:
        version = await get_version(request, flow.id, body.version)
    place = (body.location_x, body.location_y)
    nodes = await use_flow(db, flow, version, project.id, workflow_id, place)
    return [node_response(n) for n in nodes]


@flows_router.get("/{flow_id}/uses", response_model=list[FlowUseResponse])
async def list_uses(request: Request, flow=Depends(require_flow)):
    """Where the flow is used, and what the latest version would cut there."""
    db = request.app.state.db_client
    versions = await _repo(request).versions(flow.id)
    found = []
    for use in await uses_of(db, flow.id, flow.user_id):
        behind = versions and use.version < versions[0].number
        cut = await what_it_cuts(db, use.node_id, versions[0]) if behind else []
        found.append(vars(use) | {"cut": cut})
    return found


@flows_router.post("/{flow_id}/update-uses", response_model=FlowsUpdatedResponse)
async def update_uses(request: Request, body: FlowUpdate, flow=Depends(require_flow)):
    """Move every use of an older version to this one, except in workflows that are running."""
    db = request.app.state.db_client
    version = await get_version(request, flow.id, body.version)
    behind = [u for u in await uses_of(db, flow.id, flow.user_id) if u.version < version.number]
    for use in behind:
        if not use.running:
            await use_version(db, use.node_id, version)
    running = [u.place for u in behind if u.running]
    return {"updated": len(behind) - len(running), "running": running}
