"""Examples with known answers, which an inference flow is tried with (where they can answer programs)."""

import asyncio
import json
import os
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from app.core.config import settings
from app.core.ids import Id

from ...schemas.response import (
    ExampleAnswersResponse,
    ExampleResponse,
    ExamplesAddedResponse,
    ExamplesTriedResponse,
    MessageResponse,
)
from ._helpers import engine_call
from .files import store_upload
from .inference import require_flow

examples_router = APIRouter(prefix="/inference/{flow_id}/examples", tags=["inference"])


@examples_router.get("", response_model=list[ExampleResponse])
async def list_examples(flow=Depends(require_flow)):
    from app.services.inference import examples

    return await asyncio.to_thread(examples.of_flow, flow.id)


@examples_router.post("", response_model=ExamplesAddedResponse, status_code=201)
async def add_examples(file: UploadFile = File(...), answer: str = "", flow=Depends(require_flow)):
    """Add those of a file: a table with a column for the right ``answer``, or a zip with a folder
    of images for each answer. What the flow cannot be tried with is refused."""
    from app.services.inference import publish

    extension = os.path.splitext(file.filename or "")[1].lower()
    if extension not in (".csv", ".tsv", ".xlsx", ".zip"):
        raise HTTPException(400, "Choose a CSV, TSV or Excel file, or a zip file with images")
    with tempfile.TemporaryDirectory(prefix="aino-") as folder:
        most = settings.FILE_MAX_SIZE_MB * 1024 * 1024
        await asyncio.to_thread(store_upload, file.file, folder, "examples", most)
        path = os.path.join(folder, "examples")
        return await engine_call(publish.add_examples, flow.id, path, extension, answer.strip())


@examples_router.post("/held-out", response_model=ExamplesAddedResponse, status_code=201)
async def add_held_out(flow=Depends(require_flow)):
    """Add those that the Train Test Splitter of the training kept apart from the model."""
    from app.services.inference import publish

    return await engine_call(publish.add_held_out_examples, flow.id)


@examples_router.get("/answers", response_model=ExampleAnswersResponse)
async def list_answers(flow=Depends(require_flow)):
    """What the version in use can answer with."""
    from app.services.inference import publish

    return {"classes": await engine_call(publish.right_answers, flow.id)}


@examples_router.post("/one", response_model=ExamplesAddedResponse, status_code=201)
async def add_example(
    answer: str = Form(max_length=1000),
    row: str = Form(""),
    file: UploadFile | None = File(None),
    flow=Depends(require_flow),
):
    """Add what was sent to the endpoint: a ``row``, as a JSON list, or the ``file`` of an image."""
    from app.engine.images import MAX_FILE_BYTES
    from app.services.inference import publish

    if file:
        sent = await file.read(MAX_FILE_BYTES + 1)
        if len(sent) > MAX_FILE_BYTES:
            raise HTTPException(413, "The image is too large")
    else:
        try:
            sent = json.loads(row)
        except ValueError:
            sent = None
        if not isinstance(sent, list):
            raise HTTPException(422, "The row must be a JSON list")
    name = (file and file.filename) or ""
    return await engine_call(publish.add_tried_example, flow.id, sent, name, answer)


@examples_router.get("/tried", response_model=ExamplesTriedResponse)
async def try_examples(flow=Depends(require_flow)):
    """What the flow as it is now answers, compared with the version in use."""
    from app.services.inference import publish

    return await engine_call(publish.try_examples, flow.id)


@examples_router.get("/{example_id}/image", response_class=Response)
async def show_image(example_id: Id, flow=Depends(require_flow)):
    """A small copy of the image."""
    from app.services.inference import examples

    image = await asyncio.to_thread(examples.small_image, flow.id, example_id)
    if image is None:
        raise HTTPException(404, "This example has no image")
    headers = {"Cache-Control": "private, max-age=86400, immutable"}
    return Response(image, media_type="image/jpeg", headers=headers)


@examples_router.delete("/{example_id}", response_model=MessageResponse)
async def delete_example(example_id: Id, flow=Depends(require_flow)):
    from app.services.inference import examples

    if not await asyncio.to_thread(examples.delete, flow.id, example_id):
        raise HTTPException(404, "Example not found")
    return {"message": "Example deleted"}


@examples_router.delete("", response_model=MessageResponse)
async def delete_examples(flow=Depends(require_flow)):
    """Delete all of them."""
    from app.services.inference import examples

    return {"message": f"{await asyncio.to_thread(examples.delete, flow.id)} examples deleted"}
