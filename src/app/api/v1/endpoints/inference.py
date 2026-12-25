"""Inference flows: what happens to a request, using what was trained elsewhere.

One is a project of kind ``"inference"``.  Its canvas is edited, run, renamed and deleted with the
endpoints of projects, workflows and nodes; these add what only an inference flow has.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.auth import get_current_user
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_project
from app.db.sql.repositories.inference import InferenceRepository

from ...schemas.request import (
    InferenceCreate,
    InferenceFromTraining,
    InferenceSource,
    InferenceUpdate,
)
from ...schemas.response import InferenceDraftResponse, ProjectResponse, TrainedResponse
from ._helpers import engine_call, nodes_in_use, running_error

inference_router = APIRouter(prefix="/inference", tags=["inference"])


@inference_router.get("/", response_model=list[ProjectResponse])
async def list_flows(request: Request, user: dict = Depends(get_current_user)):
    return await InferenceRepository(request.app.state.db_client).flows(user["id"])


@inference_router.post("/", response_model=ProjectResponse, status_code=201)
async def create_flow(
    request: Request, body: InferenceCreate, user: dict = Depends(get_current_user)
):
    """A new flow with a Request and a Response."""
    repo = InferenceRepository(request.app.state.db_client)
    return await repo.create_flow(user["id"], body.name, body.description)


@inference_router.get("/trained", response_model=list[TrainedResponse])
async def list_trained(user: dict = Depends(get_current_user)):
    """The saved models and preprocessors that a flow can use, of all the user's projects."""
    from app.engine.repositories import saved

    return await asyncio.to_thread(saved.trained, user["id"])


async def _require_training(project=Depends(require_project)):
    if project.kind != "project":
        raise HTTPException(
            status_code=400, detail="An inference flow is made from a workflow of a project"
        )
    return project


@inference_router.post("/from-training/preview", response_model=InferenceDraftResponse)
async def preview_from_training(
    body: InferenceSource, workflow_id: Id, project=Depends(_require_training)
):
    """What ``/from-training`` would make and leave out. Changes nothing."""
    from app.services.inference import draft

    return await engine_call(draft.preview, project.user_id, project.id, workflow_id, body.node_id)


@inference_router.post("/from-training", response_model=ProjectResponse, status_code=201)
async def create_from_training(
    request: Request,
    body: InferenceFromTraining,
    workflow_id: Id,
    project=Depends(_require_training),
    user: dict = Depends(get_current_user),
):
    """A new flow with only what a request needs, and copies of what was trained."""
    from app.services.inference import draft

    flow_id = await engine_call(
        draft.create,
        project.user_id,
        project.id,
        workflow_id,
        body.node_id,
        body.name,
        body.description,
    )
    return await get_owned_project(request, flow_id, user)


@inference_router.put("/from-training", response_model=ProjectResponse)
async def update_from_training(
    request: Request,
    body: InferenceUpdate,
    workflow_id: Id,
    project=Depends(_require_training),
    user: dict = Depends(get_current_user),
):
    """Give a flow that was made here the results of a new training, and change nothing else."""
    from app.services.inference import draft

    flow = await get_owned_project(request, body.flow_id, user)
    if flow.kind != "inference":
        raise HTTPException(status_code=404, detail="Inference flow not found")
    if await nodes_in_use(request, flow.id):
        raise running_error()
    await engine_call(draft.update, project.user_id, project.id, workflow_id, body.node_id, flow.id)
    return flow
