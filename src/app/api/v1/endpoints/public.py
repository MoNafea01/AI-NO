"""Which inference flows programs on other computers can ask (local edition only)."""

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from app.db.sql.repositories.endpoint import EndpointRepository
from app.services.inference.public import PublicError, public

from ...schemas.request import MakePublic
from ...schemas.response import PublicResponse
from .inference import require_flow

public_router = APIRouter(prefix="/public", tags=["public"])


async def _state() -> dict:
    return {
        "address": public.address,
        "has_token": await asyncio.to_thread(public.has_token),
        "flows": {
            flow_id: datetime.fromtimestamp(until, timezone.utc)
            for flow_id, until in public.flows().items()
        },
    }


@public_router.get("/", response_model=PublicResponse)
async def get_public():
    return await _state()


@public_router.put("/flows/{flow_id}", response_model=PublicResponse)
async def make_public(request: Request, body: MakePublic, flow=Depends(require_flow)):
    """For some hours. With ``token``, that one of ngrok is used and kept."""
    found = await EndpointRepository(request.app.state.db_client).of_flow(flow.id)
    if found is None or not found[0].running:
        raise HTTPException(status_code=409, detail="Start the endpoint first")
    try:
        token = body.token.get_secret_value().strip() if body.token else None
        await public.turn_on(flow.id, token)
    except PublicError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await _state()


@public_router.delete("/flows/{flow_id}", response_model=PublicResponse)
async def make_private(flow=Depends(require_flow)):
    await public.turn_off(flow.id)
    return await _state()


@public_router.delete("/token", response_model=PublicResponse)
async def forget_token():
    """Nothing stays public with a token that was given up."""
    await public.stop()
    await asyncio.to_thread(public.forget_token)
    return await _state()
