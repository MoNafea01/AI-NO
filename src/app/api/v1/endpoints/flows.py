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
from app.services.flow_use import use_flow
from app.services.flows import blueprint, same

from ...schemas.request import FlowCreate, FlowPublish, FlowUse
from ...schemas.response import (
    FlowDetailResponse,
    FlowResponse,
    FlowVersionResponse,
    NodeResponse,
)
from ._helpers import node_response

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
    version = next((v for v in versions if body.version in (None, v.number)), None)
    if version is None:
        raise HTTPException(status_code=404, detail=f"There is no version {body.version}")
    place = (body.location_x, body.location_y)
    nodes = await use_flow(db, flow, version, project.id, workflow_id, place)
    return [node_response(n) for n in nodes]
