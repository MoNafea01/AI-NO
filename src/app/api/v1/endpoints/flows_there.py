"""Inference flows that are on the server: ``/api/v1/on-server`` (local edition only).

They are only there: nothing of them is kept on this computer. What follows the prefix is the same as
here, so the page opens such a flow with the pages it has, and puts the prefix in front.

``/from-here`` makes one of what was trained on this computer: it is packed, and the server gets a copy.
"""

import asyncio
import json
import os
import re
from io import BytesIO
from tempfile import SpooledTemporaryFile

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.schemas.request import InferenceFromTraining, InferenceSource, InferenceUpdate
from app.api.schemas.response import InferenceDraftResponse, ProjectResponse
from app.core.ids import Id
from app.services.account import AccountError
from app.services.runs_there import runs_there
from app.services.sync import SyncError

from ._helpers import engine_call
from .inference import require_training

flows_there_router = APIRouter(prefix="/on-server", tags=["server"])

_ID = "[0-9a-f-]{36}"
# What the pages of a flow need. Accounts, syncing and the rest of the server stay out of reach.
_ALLOWED = re.compile(
    rf"(GET|POST) inference/|GET inference/trained|(POST|PUT) inference/from-training"
    rf"|POST inference/from-training/preview|(GET|POST|PATCH|DELETE) inference/{_ID}/[\w/-]+"
    rf"|(GET|PUT|DELETE) projects/{_ID}"
    rf"|(GET|POST) workflows/{_ID}/|(GET|PUT) workflows/{_ID}/{_ID}"
    rf"|GET workflows/{_ID}/{_ID}/(results|runs|snapshots)|DELETE workflows/{_ID}/{_ID}/runs"
    rf"|POST workflows/{_ID}/{_ID}/(run|snapshots)"
    rf"|POST workflows/{_ID}/{_ID}/snapshots/{_ID}/restore"
    rf"|DELETE workflows/{_ID}/{_ID}/snapshots/{_ID}"
    rf"|GET workflows/runs/{_ID}|POST workflows/runs/{_ID}/cancel"
    rf"|(GET|POST|PUT) nodes/|DELETE nodes/{_ID}|GET nodes/{_ID}/download"
    rf"|GET nodes/saved|DELETE nodes/saved/{_ID}"
)
_IN_MEMORY = 8 * 1024 * 1024  # a larger body, such as a zip file of examples, waits on the disk


def _type_of(said: str) -> str:
    """A page of the server must not be shown as one of this computer."""
    kind = said.split(";")[0].strip().lower()
    if kind in ("application/json", "image/jpeg", "image/png"):
        return kind
    return "application/octet-stream"


async def _asked(path: str, body, content_type: str):
    try:
        status, _, answer = await runs_there.pass_on("POST", path, body, content_type)
    except (AccountError, SyncError) as e:
        raise HTTPException(e.status, str(e)) from None
    answer = json.loads(answer or b"null")
    if status == 404 and answer == {"detail": "Not Found"}:
        raise HTTPException(
            404, "The server is an older version, which can't take what is trained here"
        )
    if status >= 400:
        raise HTTPException(status, answer["detail"])
    return answer


@flows_there_router.post("/from-here/preview", response_model=InferenceDraftResponse)
async def preview_from_here(
    body: InferenceSource, workflow_id: Id, project=Depends(require_training)
):
    """What ``/from-here`` would make and leave out. Sends only which results it is about."""
    from app.services.inference import sending

    made = await engine_call(sending.preview, project.id, workflow_id, body.node_id)
    refs = BytesIO(json.dumps(made.pop("refs")).encode())
    return {**made, "flows": await _asked("/received/flows", refs, "application/json")}


async def _send(*what):
    from app.services.inference import sending

    file = await engine_call(sending.pack, *what)
    try:
        with open(file, "rb") as body:
            return await _asked("/received/", body, "application/zip")
    finally:
        await asyncio.to_thread(os.remove, file)


@flows_there_router.post("/from-here", response_model=ProjectResponse, status_code=201)
async def create_from_here(
    body: InferenceFromTraining, workflow_id: Id, project=Depends(require_training)
):
    return await _send(project.id, workflow_id, body.node_id, body.name, body.description)


@flows_there_router.put("/from-here", response_model=ProjectResponse)
async def update_from_here(
    body: InferenceUpdate, workflow_id: Id, project=Depends(require_training)
):
    return await _send(project.id, workflow_id, body.node_id, "", "", body.flow_id)


@flows_there_router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def pass_on(request: Request, path: str):
    if not _ALLOWED.fullmatch(f"{request.method} {path}"):
        raise HTTPException(404, "Not Found")
    query = f"?{request.url.query}" if request.url.query else ""
    try:
        if path.startswith("inference/from-training"):
            # It is made from the canvas there, which must be the one that the user sees.
            await runs_there.send_now(request.query_params.get("project_id", ""))
        with SpooledTemporaryFile(_IN_MEMORY) as body:
            async for piece in request.stream():
                body.write(piece)
            status, headers, answer = await runs_there.pass_on(
                request.method, f"/{path}{query}", body, request.headers.get("content-type")
            )
    except (AccountError, SyncError) as e:
        raise HTTPException(e.status, str(e)) from None
    kept = {k: headers[k] for k in ("content-disposition", "retry-after") if headers.get(k)}
    kept["X-Content-Type-Options"] = "nosniff"
    media = _type_of(headers.get("content-type") or "") if answer else None
    return Response(answer, status, kept, media)
