"""What training can run on."""

import asyncio

from fastapi import APIRouter, Depends

from app.core.auth import get_current_user
from app.core.config import settings
from app.engine.compute import gpu_of_this_computer

from ...schemas.response import ComputeResponse

compute_router = APIRouter(prefix="/compute", tags=["compute"])


@compute_router.get("/", response_model=ComputeResponse)
async def get_compute(_user: dict = Depends(get_current_user)):
    """The GPU that networks can train on, or why there is none (local edition)."""
    if not settings.is_local:  # runs happen on another machine
        return ComputeResponse()
    # The first call takes seconds, because it starts PyTorch in a process of its own.
    return ComputeResponse(**await asyncio.to_thread(gpu_of_this_computer))
