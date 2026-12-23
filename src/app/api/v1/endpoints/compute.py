"""What training can run on, and what the user chose."""

import asyncio

from fastapi import APIRouter, Depends, Request

from app.core.auth import get_current_user
from app.core.config import settings
from app.db.sql.repositories.user import UserRepository
from app.engine.compute import gpu_of_this_computer

from ...schemas.response import ComputeResponse, DeviceChoice

compute_router = APIRouter(prefix="/compute", tags=["compute"])


@compute_router.get("/", response_model=ComputeResponse)
async def get_compute(_user: dict = Depends(get_current_user)):
    """The GPU that networks can train on, or why there is none (local edition)."""
    if not settings.is_local:  # runs happen on another machine
        return ComputeResponse()
    # The first call takes seconds, because it starts PyTorch in a process of its own.
    return ComputeResponse(**await asyncio.to_thread(gpu_of_this_computer))


@compute_router.get("/device", response_model=DeviceChoice)
async def get_device(request: Request, user: dict = Depends(get_current_user)):
    """What all of the user's networks train and predict on."""
    found = await UserRepository(request.app.state.db_client).get_by_id(user["id"])
    return DeviceChoice(device=((found and found.preferences) or {}).get("device") or "auto")


@compute_router.put("/device", response_model=DeviceChoice)
async def put_device(body: DeviceChoice, request: Request, user: dict = Depends(get_current_user)):
    """Takes effect with the next run.  Results that are there stay."""
    repo = UserRepository(request.app.state.db_client)
    found = await repo.get_by_id(user["id"])
    kept = (found and found.preferences) or {}
    await repo.update(user["id"], preferences={**kept, "device": body.device})
    return body
