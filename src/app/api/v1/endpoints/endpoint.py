"""The endpoint of an inference flow, and the requests of programs to it (local edition only)."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db.sql.models.endpoint import Endpoint
from app.db.sql.repositories.endpoint import EndpointError, EndpointRepository
from app.services.inference.serving import (
    StoppedError,
    UnavailableError,
    WrongRequestError,
    serving,
)
from app.services.local_edition import PREDICT

from ...schemas.request import EndpointUpdate, PredictRequest
from ...schemas.response import EndpointKeyResponse, EndpointResponse, PredictResponse
from .inference import require_flow

endpoint_router = APIRouter(prefix="/inference/{flow_id}/endpoint", tags=["inference"])
predict_router = APIRouter(prefix="/predict", tags=["predict"])

MAX_ROWS = 1000


def _repo(request: Request) -> EndpointRepository:
    return EndpointRepository(request.app.state.db_client)


async def _shown(request: Request, flow_id: str) -> EndpointResponse | None:
    found = await _repo(request).of_flow(flow_id)
    if found is None:
        return None
    endpoint, number = found
    state, problem = serving.state(flow_id) if endpoint.running else ("stopped", None)
    return EndpointResponse(
        name=endpoint.name,
        path=PREDICT + endpoint.name,
        running=endpoint.running,
        version=number,
        state=state,
        problem=problem,
    )


async def _follow(request: Request, flow_id: str) -> None:
    """Let the serving process do what the database says."""
    endpoint, _ = await _repo(request).of_flow(flow_id)
    if endpoint.running and endpoint.version_id:
        await asyncio.to_thread(serving.use, flow_id, endpoint.version_id)
    else:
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
    """Rename it, stop it, or start it again."""
    try:
        await _repo(request).change(flow, body.name, body.running)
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


# ── What programs call ──


async def _require_key(
    request: Request,
    name: str,
    given: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
) -> Endpoint:
    endpoint = await _repo(request).by_key(name, given.credentials) if given else None
    if endpoint is None:  # not which of the two is wrong
        raise HTTPException(
            status_code=401,
            detail="The key is wrong, or there is no endpoint of this name",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return endpoint


@predict_router.post("/{name}", response_model=PredictResponse)
async def predict(body: PredictRequest, endpoint: Endpoint = Depends(_require_key)):
    """One prediction for each row."""
    if not endpoint.running:
        raise HTTPException(status_code=409, detail="The endpoint is stopped")
    if len(body.rows) > MAX_ROWS:
        raise HTTPException(status_code=413, detail=f"Send at most {MAX_ROWS} rows at once")
    if not body.rows:
        raise HTTPException(status_code=422, detail="Send at least one row")
    try:
        return await serving.answer(endpoint.project_id, body.rows)
    except StoppedError:
        raise HTTPException(status_code=409, detail="The endpoint is stopped") from None
    except WrongRequestError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except UnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e), headers={"Retry-After": "5"}) from None
