"""Inference flows: what happens to a request, using what was trained elsewhere.

One is a project of kind ``"inference"``.  Its canvas is edited, run, renamed and deleted with the
endpoints of projects, workflows and nodes; these add what only an inference flow has.
"""

import asyncio

from fastapi import APIRouter, Depends, Request

from app.core.auth import get_current_user
from app.db.sql.repositories.inference import InferenceRepository

from ...schemas.request import InferenceCreate
from ...schemas.response import ProjectResponse, TrainedResponse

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
