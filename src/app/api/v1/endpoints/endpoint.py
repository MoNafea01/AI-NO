"""The endpoint of an inference flow, and the requests of programs to it.

On a user's computer, and on a server in ``server/serving.py`` only."""

import asyncio
import time
from collections import Counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.catalog import REQUEST
from app.core.config import settings
from app.db.sql.models.endpoint import Endpoint
from app.db.sql.repositories.endpoint import EndpointError, EndpointRepository
from app.services.inference.monitoring import monitor, shown
from app.services.inference.public import WRONG_KEY, public
from app.services.inference.serving import (
    StoppedError,
    UnavailableError,
    WrongRequestError,
    serving,
)
from app.services.local_edition import PREDICT

from ...schemas.request import EndpointUpdate, PredictRequest
from ...schemas.response import (
    EndpointKeyResponse,
    EndpointResponse,
    MonitoringResponse,
    PredictResponse,
)
from ._helpers import read_body
from .inference import require_flow

endpoint_router = APIRouter(prefix="/inference/{flow_id}/endpoint", tags=["inference"])
predict_router = APIRouter(prefix="/predict", tags=["predict"])

MAX_ROWS = 1000
_MAX_BYTES = 200 * 1024 * 1024
# What `_answer` reads, for the page with the documentation of the API.
_TAKES = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": PredictRequest.model_json_schema()},
            "image/*": {"schema": {"type": "string", "format": "binary"}},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "image": {"type": "array", "items": {"type": "string", "format": "binary"}}
                    },
                }
            },
        },
    }
}


def _repo(request: Request) -> EndpointRepository:
    return EndpointRepository(request.app.state.db_client)


async def _shown(request: Request, flow_id: str) -> EndpointResponse | None:
    found = await _repo(request).of_flow(flow_id)
    if found is None:
        return None
    endpoint, version = found
    nodes = version.nodes if version else []
    takes = next((n["params"] for n in nodes if n["node_name"] == REQUEST), {})
    state, problem = serving.state(flow_id) if endpoint.running else ("stopped", None)
    return EndpointResponse(
        name=endpoint.name,
        path=PREDICT + endpoint.name,
        running=endpoint.running,
        version=version.number if version else None,
        state=state,
        problem=problem,
        columns=takes.get("columns", []),
        sample=takes.get("sample", []),
    )


async def _follow(request: Request, flow_id: str) -> None:
    """Let the serving process do what the database says."""
    endpoint, _ = await _repo(request).of_flow(flow_id)
    if endpoint.running and endpoint.version_id:
        await asyncio.to_thread(serving.use, flow_id, endpoint.version_id)
    else:
        public.forget(flow_id)
        await asyncio.to_thread(serving.forget, flow_id)


async def use_version(request: Request, flow, version_id: str) -> dict:
    """Answer with a version that was just published, if the endpoint is not stopped."""
    _, key = await _repo(request).published(flow, version_id)
    await _follow(request, flow.id)
    return {"endpoint": await _shown(request, flow.id), "key": key}


@endpoint_router.get("", response_model=EndpointResponse | None)
async def get_endpoint(request: Request, flow=Depends(require_flow)):
    """Null until the flow is published."""
    return await _shown(request, flow.id)


@endpoint_router.patch("", response_model=EndpointResponse)
async def update_endpoint(request: Request, body: EndpointUpdate, flow=Depends(require_flow)):
    """Rename it, stop it, start it again, or answer with another version."""
    try:
        await _repo(request).change(flow, body.name, body.running, body.version)
    except EndpointError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    await _follow(request, flow.id)
    return await _shown(request, flow.id)


@endpoint_router.post("/key", response_model=EndpointKeyResponse)
async def make_key(request: Request, flow=Depends(require_flow)):
    """A new key. The one before stops working at once."""
    try:
        return {"key": await _repo(request).new_key(flow.id)}
    except EndpointError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@endpoint_router.post("/try", response_model=PredictResponse, openapi_extra=_TAKES)
async def try_endpoint(request: Request, flow=Depends(require_flow)):
    """The same answer as ``/predict``, for the user on the page of the endpoint, who has no key there."""
    found = await _repo(request).of_flow(flow.id)
    if found is None:
        raise HTTPException(status_code=409, detail="Publish a version first")
    return await _answer(request, found[0])


@endpoint_router.get("/monitoring", response_model=MonitoringResponse)
async def get_monitoring(hours: Literal["24", "168", "720"] = "24", flow=Depends(require_flow)):
    """How the endpoint did in the last hours. Not with what was tried on its page."""
    return await asyncio.to_thread(shown, flow.id, int(hours))


# ── What programs call ──

_KINDS = {409: "stopped", 413: "wrong", 422: "wrong", 503: "unavailable"}


async def _require_key(
    request: Request,
    name: str,
    given: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
) -> Endpoint:
    endpoint = await _repo(request).by_key(name, given.credentials) if given else None
    if endpoint is None:  # not which of the two is wrong
        if flow_id := await _repo(request).flow_of(name):
            monitor.failed(flow_id, "key")
        raise HTTPException(
            status_code=401,
            detail=WRONG_KEY,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return endpoint


@predict_router.post("/{name}", response_model=PredictResponse, openapi_extra=_TAKES)
async def predict(request: Request, endpoint: Endpoint = Depends(_require_key)):
    """One prediction for each row. Images can also be sent as they are: one as the whole body, or
    any number as the files of a form."""
    began = time.perf_counter()
    try:
        answer = await _answer(request, endpoint)
    except HTTPException as e:
        monitor.failed(endpoint.project_id, _KINDS.get(e.status_code, "other"))
        raise
    except RequestValidationError:
        monitor.failed(endpoint.project_id, "wrong")
        raise
    except Exception:
        monitor.failed(endpoint.project_id, "other")
        raise
    monitor.answered(endpoint.project_id, answer, time.perf_counter() - began)
    return answer


async def _files(request: Request, body: bytes) -> list:
    """The files of a form, whatever their fields are called."""

    async def once():
        yield body

    try:
        form = await MultiPartParser(request.headers, once(), max_files=MAX_ROWS).parse()
    except (MultiPartException, KeyError, ValueError) as e:  # KeyError: there is no boundary
        raise HTTPException(status_code=422, detail=f"This form cannot be read: {e}") from None
    try:
        files = [value for _, value in form.multi_items() if not isinstance(value, str)]
        if not files:
            raise HTTPException(status_code=422, detail="The form has no file. Send an image")
        return [[await file.read()] for file in files]
    finally:
        await form.close()


def _is_text(body: bytes) -> bool:
    try:
        body.decode()
    except UnicodeDecodeError:
        return False
    return True


async def _rows(request: Request) -> list:
    body = await read_body(request, _MAX_BYTES)
    kind = request.headers.get("content-type", "").lower()
    if kind.startswith("multipart/form-data"):
        return await _files(request, body)
    # Some programs send a file without saying what it is. JSON is always text, and an image never is.
    if kind.startswith("image/") or not _is_text(body):
        return [[body]]
    try:
        return PredictRequest.model_validate_json(body).rows
    except ValidationError as e:
        problems = e.errors(include_url=False, include_context=False, include_input=False)
        raise RequestValidationError(problems) from None


_at_once: Counter = Counter()  # flow -> requests


async def _answer(request: Request, endpoint: Endpoint) -> dict:
    if not endpoint.running:
        raise HTTPException(status_code=409, detail="The endpoint is stopped")
    flow_id, most = endpoint.project_id, settings.REQUESTS_PER_ENDPOINT
    if most and _at_once[flow_id] >= most:
        detail = (
            f"The endpoint takes at most {most} requests at the same time. Try again in a moment"
        )
        raise HTTPException(status_code=503, detail=detail, headers={"Retry-After": "1"})
    _at_once[flow_id] += 1
    try:
        return await _answer_now(request, flow_id)
    finally:
        _at_once[flow_id] -= 1
        if not _at_once[flow_id]:
            del _at_once[flow_id]


async def _answer_now(request: Request, flow_id: str) -> dict:
    rows = await _rows(request)
    if len(rows) > MAX_ROWS:
        raise HTTPException(status_code=413, detail=f"Send at most {MAX_ROWS} rows at once")
    if not rows:
        raise HTTPException(status_code=422, detail="Send at least one row")
    try:
        return await serving.answer(flow_id, rows)
    except StoppedError:
        raise HTTPException(status_code=409, detail="The endpoint is stopped") from None
    except WrongRequestError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except UnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e), headers={"Retry-After": "5"}) from None
