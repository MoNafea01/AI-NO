"""Inference flows: what happens to a request, using what was trained elsewhere.

One is a project of kind ``"inference"``.  Its canvas is edited, run, renamed and deleted with the
endpoints of projects, workflows and nodes; these add what only an inference flow has.
"""

import asyncio
import shutil

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.auth import get_current_user
from app.core.catalog import REQUEST, TRAINED, title
from app.core.config import settings
from app.core.ids import Id
from app.core.ownership import get_owned_project, require_project
from app.db.sql.repositories.endpoint import EndpointRepository
from app.db.sql.repositories.inference import InferenceRepository
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.workflow import WorkflowRepository

from ...schemas.request import (
    InferenceCreate,
    InferenceFromTraining,
    InferencePublish,
    InferenceSource,
    InferenceUpdate,
)
from ...schemas.response import (
    InferenceCheckResponse,
    InferenceCopyResponse,
    InferenceDraftResponse,
    InferenceFlowResponse,
    InferencePublishResponse,
    InferenceVersionResponse,
    MessageResponse,
    ProjectResponse,
    SampleImageResponse,
    SavedIdResponse,
    TrainedResponse,
)
from ._helpers import (
    engine_call,
    nodes_in_use,
    read_body,
    replace_canvas,
    require_not_running,
    running_error,
)

inference_router = APIRouter(prefix="/inference", tags=["inference"])


def _repo(request: Request) -> InferenceRepository:
    return InferenceRepository(request.app.state.db_client)


async def require_flow(request: Request, flow_id: Id, user: dict = Depends(get_current_user)):
    flow = await get_owned_project(request, flow_id, user)
    if flow.kind != "inference":
        raise HTTPException(status_code=404, detail="Inference flow not found")
    return flow


@inference_router.get("/", response_model=list[InferenceFlowResponse])
async def list_flows(request: Request, user: dict = Depends(get_current_user)):
    return [
        InferenceFlowResponse.model_validate(flow).model_copy(
            update={"version": number, "running": running}
        )
        for flow, number, running in await _repo(request).flows(user["id"])
    ]


@inference_router.post("/", response_model=ProjectResponse, status_code=201)
async def create_flow(
    request: Request, body: InferenceCreate, user: dict = Depends(get_current_user)
):
    """A new flow with a Request and a Response."""
    return await _repo(request).create_flow(user["id"], body.name, body.description)


@inference_router.get("/trained", response_model=list[TrainedResponse])
async def list_trained(
    request: Request, flow_id: Id | None = None, user: dict = Depends(get_current_user)
):
    """The saved models and preprocessors that a flow can use, of all the user's projects.

    With ``flow_id`` also those in its versions, and which version has which.
    """
    from app.engine.repositories import saved
    from app.services.inference import versions

    if flow_id is None:
        return await asyncio.to_thread(saved.trained, user["id"])
    flow = await require_flow(request, flow_id, user)
    return await asyncio.to_thread(versions.trained, user["id"], flow.id)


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
    from app.services.torch_process import torch_processes

    made = await engine_call(draft.preview, project.user_id, project.id, workflow_id, body.node_id)
    if made["has_network"]:  # making it opens the network
        await asyncio.to_thread(torch_processes.warm_up)
    return made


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

    flow = await require_flow(request, body.flow_id, user)
    if await nodes_in_use(request, flow.id):
        raise running_error()
    await engine_call(draft.update, project.user_id, project.id, workflow_id, body.node_id, flow.id)
    return flow


@inference_router.post("/{flow_id}/sample-image", response_model=SampleImageResponse)
async def make_sample_image(request: Request, flow=Depends(require_flow)):
    """The image in the body, made small enough to be the sample of the Request."""
    from app.engine.images import sample_of_file

    body = await read_body(request, 50 * 1024 * 1024)
    try:
        return {"sample": await asyncio.to_thread(sample_of_file, body)}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"This cannot be used: {e}") from None


# ── Publishing ──


async def _shown(request: Request, flow_id: str) -> list[dict]:
    """What the user is shown of the versions, newest first."""
    from app.services.inference import examples
    from app.services.inference.versions import results

    versions = await _repo(request).versions(flow_id)
    mine = await asyncio.to_thread(examples.of_flow, flow_id)
    found = await asyncio.to_thread(results, versions, mine)
    return [_version(v) | made for v, made in zip(versions, found, strict=True)]


def _version(version) -> dict:
    nodes = version.nodes
    params = next(n["params"] for n in nodes if n["node_name"] == REQUEST)
    trained = [n for n in nodes if n["node_name"] == TRAINED]
    return {
        "number": version.number,
        "note": version.note,
        "created_at": version.created_at,
        "columns": [c["name"] for c in params["columns"]],
        "takes_image": params["columns"][0]["type"] == "image",
        "trained": [title(TRAINED, n["gui_meta"].get("displayed_name")) for n in trained],
    }


@inference_router.get("/{flow_id}/check", response_model=InferenceCheckResponse)
async def check_flow(flow=Depends(require_flow)):
    """What publishing would say. It answers the sample row, so it opens what was trained."""
    from app.services.inference import publish

    return await engine_call(publish.preview, flow.id)


@inference_router.get("/{flow_id}/classes", response_model=dict[str, str])
async def list_classes(flow=Depends(require_flow)):
    """What the model of the flow can answer, each with its name in the training data or ""."""
    from app.services.inference import publish

    return await engine_call(publish.classes, flow.id)


@inference_router.get("/{flow_id}/versions", response_model=list[InferenceVersionResponse])
async def list_versions(request: Request, flow=Depends(require_flow)):
    return await _shown(request, flow.id)


@inference_router.post("/{flow_id}/versions/{number}/try", response_model=InferenceVersionResponse)
async def try_version(request: Request, number: int, flow=Depends(require_flow)):
    """Try a version with the examples it has not been tried with, and give it with its new score."""
    from app.services.inference import versions

    await engine_call(versions.try_version, flow.id, number)
    found = next((v for v in await _shown(request, flow.id) if v["number"] == number), None)
    if found is None:  # deleted meanwhile
        raise HTTPException(status_code=404, detail=f"There is no version {number}")
    return found


@inference_router.post("/{flow_id}/versions/{number}/open", response_model=MessageResponse)
async def open_version(request: Request, number: int, flow=Depends(require_flow)):
    """Put a version in the place of what is on the canvas, with what was trained for it."""
    from app.services.inference import versions

    canvas = (await WorkflowRepository(request.app.state.db_client).get_by_project(flow.id))[0]
    there = await NodeRepository(request.app.state.db_client).get_by_project(flow.id)
    await require_not_running(request, flow.id, {n.id for n in there})
    nodes = await engine_call(versions.canvas_of, flow.id, number)
    # Under their own ids, so that nothing has changed since it was published.
    await replace_canvas(request, flow.id, canvas.id, nodes, {n["id"]: n["id"] for n in nodes})
    await WorkflowRepository(request.app.state.db_client).update(canvas.id, current_version=None)
    return {"message": f"Version {number} is on the canvas"}


@inference_router.post(
    "/{flow_id}/versions/{number}/trained/{node_id}", response_model=SavedIdResponse
)
async def take_trained(number: int, node_id: Id, flow=Depends(require_flow)):
    """Make what a Trained node of a version holds a saved result, which the canvas can use."""
    from app.services.inference import versions

    return {"id": (await engine_call(versions.take, flow.id, number, node_id))[node_id]}


@inference_router.post(
    "/{flow_id}/publish", response_model=InferencePublishResponse, status_code=201
)
async def publish_flow(request: Request, body: InferencePublish, flow=Depends(require_flow)):
    """Keep the flow as its next version, with its own copies of what was trained.

    400 with ``problems`` if it cannot work, and 409 with ``warnings`` if it does not prepare the
    data as the training did, unless ``anyway`` is true in the request.
    """
    from app.services.inference import publish

    try:
        version_id = await engine_call(publish.publish, flow.id, body.note.strip(), body.anyway)
    except publish.PublishError as e:
        detail = {"message": ". ".join(e.messages), e.what: e.messages}
        code = 400 if e.what in ("problems", "unchanged") else 409
        raise HTTPException(status_code=code, detail=detail) from None
    return await _published(request, flow, version_id)


async def _published(request: Request, flow, version_id: str) -> dict:
    """A version that was just made, which the endpoint answers with from now on."""
    [version] = [v for v in await _repo(request).versions(flow.id) if v.id == version_id]
    made = next(v for v in await _shown(request, flow.id) if v["number"] == version.number)
    if settings.can_serve:
        from .endpoint import use_version

        made |= await use_version(request, flow, version_id)
    return made


@inference_router.post(
    "/{flow_id}/versions/{number}/copy", response_model=InferenceCopyResponse, status_code=201
)
async def copy_version(
    request: Request,
    number: int,
    body: InferenceCreate,
    flow=Depends(require_flow),
    user: dict = Depends(get_current_user),
):
    """A new flow from a published version, which is published too: it has its own address and key."""
    from app.services.inference import copies

    made_id, version_id = await engine_call(
        copies.copy_version, flow.id, number, body.name, body.description
    )
    made = await get_owned_project(request, made_id, user)
    return {"id": made_id, **await _published(request, made, version_id)}


@inference_router.delete("/{flow_id}/versions/{number}", response_model=MessageResponse)
async def delete_version(request: Request, number: int, flow=Depends(require_flow)):
    """Delete a published version and its copies. Its number is not used again."""
    from app.engine import seen
    from app.services.inference.versions import version_dir

    versions = await _repo(request).versions(flow.id)
    version = next((v for v in versions if v.number == number), None)
    if version is None:
        raise HTTPException(status_code=404, detail=f"There is no version {number}")
    used = await EndpointRepository(request.app.state.db_client).of_flow(flow.id)
    if used and used[0].running and used[0].version_id == version.id:
        detail = f"The endpoint answers with version {number}. Stop it or publish another one first"
        raise HTTPException(status_code=409, detail=detail)
    await _repo(request).delete_version(version)
    await asyncio.to_thread(shutil.rmtree, version_dir(version), ignore_errors=True)
    await asyncio.to_thread(seen.remove_unused)
    return {"message": f"Version {number} deleted"}
