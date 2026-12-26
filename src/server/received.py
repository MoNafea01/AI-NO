"""Inference flows that are made here of what was trained on a user's computer: ``/api/v1/received``.

The computer sends one file, see ``app/services/inference/sending.py``.
"""

import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Any, Literal

import pydantic
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from app.api.schemas.base import BaseSchema
from app.api.schemas.request import InferenceCreate
from app.api.schemas.response import EarlierFlow, ProjectResponse
from app.api.v1.endpoints._helpers import engine_call, nodes_in_use, running_error
from app.api.v1.endpoints.inference import require_flow
from app.core.auth import get_current_user
from app.core.config import settings
from app.core.ids import Id
from app.core.ownership import get_owned_project

from .security import limiter

logger = logging.getLogger(__name__)

_FLOW_SIZE = 20 * 1024 * 1024
_OPENING_TIME = 180  # seconds
_opening = threading.BoundedSemaphore(2)


async def _require_serving(user: dict = Depends(get_current_user)) -> None:
    if not settings.can_serve:
        raise HTTPException(403, "This server does not run models")


received_router = APIRouter(
    prefix="/received", tags=["inference"], dependencies=[Depends(_require_serving)]
)

Ref = Field(..., pattern=r"^[0-9a-f-]{36}:\w{1,60}$")


class SentStep(BaseSchema):
    node_name: Literal["predictor", "feature_extractor", "preprocessor_transformer"]
    title: str = Field(..., max_length=255)
    params: dict[str, Any]
    trained: str = Ref


class PassedStep(BaseSchema):
    name: str = Field(..., max_length=255)
    node_name: str = Field(..., max_length=100)
    fingerprint: str = Field(..., max_length=100)


class SentAnswers(BaseSchema):
    mean: float | None = Field(None, allow_inf_nan=False)
    classes: dict[str, int] | None = Field(None, max_length=100)


class SentLineage(BaseSchema):
    """See ``app/engine/lineage.py::trained_on``."""

    steps: list[PassedStep] = Field(..., max_length=100)
    whole: bool
    classes: list[str] | None = Field(None, max_length=10_000)
    answers: SentAnswers | None = None


class SentResult(BaseSchema):
    ref: str = Ref
    name: str = Field(..., min_length=1, max_length=250)
    kind: Literal["fitted_model", "fitted_preprocessor"]
    node_name: str = Field(..., max_length=100)
    params: dict[str, Any]
    trained_on: SentLineage | None
    file: str = Field(..., pattern=r"^\d{1,3}\.(skops|pth)$")
    seen: bool


class SentFlow(BaseSchema):
    name: str
    description: str
    flow_id: Id | None
    request: dict[str, Any]
    has_data: bool
    steps: list[SentStep] = Field(..., min_length=1, max_length=100)
    trained: list[SentResult] = Field(..., min_length=1, max_length=100)
    answer: list[Any] | None
    made_with: str = Field(..., max_length=50)

    @pydantic.model_validator(mode="after")
    def _fits(self):
        refs = {t.ref for t in self.trained}
        if len(refs) != len(self.trained) or len({t.file for t in self.trained}) != len(refs):
            raise ValueError("a result is there twice")
        if {s.trained for s in self.steps} != refs:
            raise ValueError("the steps do not use these results")
        if self.flow_id is None:
            InferenceCreate(name=self.name, description=self.description)
        return self


class Refused(Exception):  # noqa: N818
    pass


def _no_constant(name: str):
    raise ValueError(f"{name} is not JSON")


def _unpack(file: str, folder: str) -> SentFlow:
    from app.services.inference.sending import FLOW

    from .opening import MOST

    try:
        with zipfile.ZipFile(file) as together:
            if together.getinfo(FLOW).file_size > _FLOW_SIZE:
                raise Refused("The description of this flow is too large")
            text = together.read(FLOW).decode()
            if "\\u0000" in text:  # PostgreSQL cannot keep it
                raise ValueError("a text has a character that cannot be kept")
            flow = SentFlow.model_validate(json.loads(text, parse_constant=_no_constant))
            files = [t.file for t in flow.trained]
            files += [f"{Path(t.file).stem}.npy" for t in flow.trained if t.seen]
            if sum(together.getinfo(name).file_size for name in files) > MOST:
                raise Refused(f"This is larger than {MOST // 1024**2} MB")
            for name in (FLOW, *files):  # no other name is used
                together.extract(name, folder)
    except (zipfile.BadZipFile, KeyError, ValueError, RecursionError, NotImplementedError) as e:
        logger.info("Refused what was sent: %s", e)
        raise Refused("This is not a flow that this version of the server can read") from None
    return flow


def _open(folder: str) -> None:
    """Has the files opened and checked, in a process that may crash."""
    from .opening import RESULT

    source = str(Path(__file__).parents[1])
    env = {**os.environ, "PYTHONPATH": source, "CUDA_VISIBLE_DEVICES": "-1", "OMP_NUM_THREADS": "2"}
    failed = "The server could not open this safely, so it did not take it"
    with _opening:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "server.opening", folder],
                env=env, capture_output=True, timeout=_OPENING_TIME,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise Refused("The server took too long to open this") from None
    result = os.path.join(folder, RESULT)
    if done.returncode or not os.path.exists(result):
        logger.warning(
            "Opening what was sent ended with %s: %s",
            done.returncode,
            done.stderr.decode(errors="replace")[-2000:],
        )
        raise Refused(failed)
    with open(result, encoding="utf-8") as file:
        if error := json.load(file)["error"]:
            raise Refused(error)


def _marks(folder: str, sent: SentResult) -> str | None:
    """Kept under the name that they have here: another one could be that of another user's."""
    import numpy as np

    from app.engine import seen

    if not sent.seen:
        return None
    marks = np.load(os.path.join(folder, f"{Path(sent.file).stem}.npy"), allow_pickle=False)
    if marks.dtype != np.uint64 or marks.ndim != 1:
        raise ValueError("not fingerprints")
    return seen.keep(marks)


def _make(user_id: str, flow: SentFlow, folder: str) -> str:
    from app.engine.repositories import saved
    from app.services.inference import draft

    trace = draft.Trace(
        steps=[draft.Step(s.node_name, s.title, s.params, s.trained) for s in flow.steps],
        trained={t.ref: t.name for t in flow.trained},
        kinds={t.ref: t.kind for t in flow.trained},
        data="sent" if flow.has_data else None,
    )
    sent = {t.ref: t for t in flow.trained}

    def keep(flow_id: str, ref: str, name: str, replace: bool = False) -> str:
        each = sent[ref]
        known = each.trained_on and each.trained_on.model_dump(exclude_none=True)
        try:
            marks = _marks(folder, each)
        except (ValueError, OSError, EOFError):
            raise Refused("This is not a flow that this version of the server can read") from None
        if known and marks:
            known["seen"] = marks
        ending = "pth" if each.file.endswith(".pth") else "joblib"
        return saved.receive(
            flow_id, name, os.path.join(folder, f"opened-{each.file}.{ending}"), replace=replace,
            node_name=each.node_name, params=each.params, port_type=each.kind, trained_on=known,
        )  # fmt: skip

    if flow.flow_id is None:
        return draft.make(user_id, trace, flow.request, keep, flow.name, flow.description)

    held = draft.held_by(flow.flow_id, trace)
    return draft.renew(
        user_id, flow.flow_id, trace, flow.request, held,
        lambda ref, name, replace: keep(flow.flow_id, ref, name, replace),
    )  # fmt: skip


async def _store(request: Request, file) -> None:
    limit, size = settings.FILE_MAX_SIZE_MB * 1024 * 1024, 0
    async for part in request.stream():
        size += len(part)
        if size > limit:
            raise HTTPException(413, f"This is larger than {settings.FILE_MAX_SIZE_MB} MB")
        await asyncio.to_thread(file.write, part)


@received_router.post(
    "/",
    response_model=ProjectResponse,
    status_code=201,
    dependencies=[Depends(limiter.per_minute("received", 10))],
)
async def receive(request: Request, user: dict = Depends(get_current_user)):
    """Make the flow that the body has, or give one that was made before what is trained now."""
    with tempfile.TemporaryDirectory(prefix="aino-received-") as folder:
        file = os.path.join(folder, "sent.zip")
        with open(file, "wb") as target:
            await _store(request, target)
        try:
            flow = await asyncio.to_thread(_unpack, file, folder)
            if flow.flow_id:
                await require_flow(request, flow.flow_id, user)
                if await nodes_in_use(request, flow.flow_id):
                    raise running_error()
            await asyncio.to_thread(_open, folder)
            flow_id = await engine_call(_make, user["id"], flow, folder)
        except Refused as e:
            raise HTTPException(422, str(e)) from None
    return await get_owned_project(request, flow_id, user)


@received_router.post("/flows", response_model=list[EarlierFlow])
async def list_earlier(trained: dict[str, str], user: dict = Depends(get_current_user)):
    """The flows here that have any of these results: ``{where it is in the training: name}``."""
    from app.services.inference import draft

    return await asyncio.to_thread(draft.flows_with, user["id"], trained)
